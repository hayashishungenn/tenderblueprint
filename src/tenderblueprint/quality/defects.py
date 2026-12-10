"""PDF 自动视觉缺陷机器预筛（最小切片，Python API，无 CLI）。

确定性检查：逐页渲染后的墨量、页边墨量、重复页，以及
pypdfium2 文本页字符框的越界与极小字号。
本模块只做机器预筛，输出问题列表供人工/视觉模型逐页复核；
不替代逐页人工或视觉模型审核，不把任何页面标记为已审核。
review/export 接入见 ADR-0042：正式导出要求预筛报告与当前 PDF
哈希绑定且无 error；warning/unknown/not_implemented 只列待核清单，
逐页审核仍由 visual-review 回填。

无法取得字符框时记录 ``text_box_unavailable``，不臆测字符位置；
任一页渲染失败抛显式错误，不静默跳过页。
"""

from __future__ import annotations

import hashlib
import platform
import unicodedata
from importlib import metadata as _metadata
from collections import Counter
from pathlib import Path

from .. import __version__ as _PACKAGE_VERSION
from .render import file_sha256

# 墨像素定义：灰度亮度 < 250（近白背景为 255）。写入每页 ink_ratio 口径。
_INK_LUMINANCE_LIMIT = 250
# 页边墨量占比（墨像素 / 页边带像素）超过此值记 edge_ink（warning）。
_EDGE_INK_RATIO_THRESHOLD = 0.001
# 字符框越界容差（pt），吸收渲染浮点误差。
_CHARBOX_TOLERANCE_PT = 0.5

NOT_IMPLEMENTED = [
    "overlap_detection",
    "overprint_detection",
    "font_substitution",
    "image_text_logo",
    "pdfa_validation",
]

_SEVERITIES = ("error", "warning", "info")


class VisualDefectError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _validate_parameters(
    dpi: int,
    edge_margin_pt: float,
    blank_ink_ratio: float,
    tiny_font_pt: float,
    duplicate_pages: bool,
) -> dict:
    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi < 1 or dpi > 1200:
        raise VisualDefectError(
            "invalid_parameter", f"dpi 无效: {dpi!r}（须为 1–1200 的整数）"
        )
    try:
        edge_margin = float(edge_margin_pt)
        blank_ratio = float(blank_ink_ratio)
        tiny = float(tiny_font_pt)
    except (TypeError, ValueError) as exc:
        raise VisualDefectError("invalid_parameter", f"阈值参数无效: {exc}") from exc
    if edge_margin < 0:
        raise VisualDefectError(
            "invalid_parameter", f"edge_margin_pt 无效: {edge_margin_pt!r}（须 >= 0）"
        )
    if not 0.0 <= blank_ratio <= 1.0:
        raise VisualDefectError(
            "invalid_parameter",
            f"blank_ink_ratio 无效: {blank_ink_ratio!r}（须在 0–1 之间）",
        )
    if tiny <= 0:
        raise VisualDefectError(
            "invalid_parameter", f"tiny_font_pt 无效: {tiny_font_pt!r}（须 > 0）"
        )
    if not isinstance(duplicate_pages, bool):
        raise VisualDefectError(
            "invalid_parameter", f"duplicate_pages 无效: {duplicate_pages!r}（须为布尔值）"
        )
    return {
        "dpi": dpi,
        "edge_margin_pt": edge_margin,
        "blank_ink_ratio": blank_ratio,
        "tiny_font_pt": tiny,
        "duplicate_pages": duplicate_pages,
    }


def _ink_count(gray_image) -> int:
    histogram = gray_image.histogram()
    return sum(histogram[:_INK_LUMINANCE_LIMIT])


def _is_eligible_for_tiny(char: str) -> bool:
    """极小字号判定只看有实际字形的字符。

    空格与控制字符无字形高度，标点（Unicode P 类）的字形框天然矮，
    在正常字号下也会低于阈值；纳入判定会造成系统性误报，故排除，
    口径见 ADR-0040。
    """
    if not char or char.isspace():
        return False
    category = unicodedata.category(char)
    if category.startswith("P") or category in ("Cc", "Cf", "Cs", "Zl", "Zp", "Zs"):
        return False
    return True


def _open_document(pdfium, pdf_path: Path):
    try:
        document = pdfium.PdfDocument(str(pdf_path))
        page_count = len(document)
    except Exception as exc:
        message = str(exc).lower()
        if "password" in message or "encrypt" in message:
            raise VisualDefectError(
                "pdf_encrypted", f"PDF 已加密，无法无密码渲染: {exc}"
            ) from exc
        raise VisualDefectError("pdf_unreadable", f"PDF 无法打开: {exc}") from exc
    return document, page_count


def detect_pdf_defects(
    pdf_path: Path,
    *,
    dpi: int = 150,
    edge_margin_pt: float = 18.0,
    blank_ink_ratio: float = 0.002,
    tiny_font_pt: float = 4.0,
    duplicate_pages: bool = True,
) -> dict:
    """对 PDF 做确定性机器预筛并返回报告 dict。

    返回结构::

        {
          "pdf_sha256": str,
          "page_count": int,
          "parameters": {dpi, edge_margin_pt, blank_ink_ratio, tiny_font_pt,
                         duplicate_pages},
          "pages": [{"page", "width_pt", "height_pt", "ink_ratio",
                     "edge_ink_ratio", "text_chars", "issues": [code, ...]}],
          "issues": [{"code", "severity", "page", "message", ...}],
          "summary": {...},
          "not_implemented": [...],
          "scope": "machine_prescreen_only",
          "manual_review_required": True,
        }

    本结果不代表任何页面已通过人工/视觉审核，正式交付仍须走
    review/visual-review 的逐页回填与 export 闸门（ADR-0024）。
    报告不含时间戳，同一 PDF 与参数重复运行结果完全一致。
    """
    parameters = _validate_parameters(
        dpi, edge_margin_pt, blank_ink_ratio, tiny_font_pt, duplicate_pages
    )
    pdf_path = Path(pdf_path)
    if not pdf_path.is_file():
        raise VisualDefectError("pdf_not_found", f"PDF 文件不存在: {pdf_path}")
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - 可选依赖
        raise VisualDefectError(
            "dependency_missing", "未安装 pypdfium2，无法渲染 PDF 页面"
        ) from exc
    try:
        import PIL  # noqa: F401  # pypdfium2 的 to_pil() 需要 Pillow
    except ImportError as exc:  # pragma: no cover - 可选依赖
        raise VisualDefectError(
            "dependency_missing", "未安装 Pillow，无法处理渲染位图"
        ) from exc

    pdf_sha256 = file_sha256(pdf_path)
    document, page_count = _open_document(pdfium, pdf_path)

    page_records: list[dict] = []
    issues: list[dict] = []
    render_hashes: dict[str, list[int]] = {}
    ink_by_page: dict[int, float] = {}

    def add_issue(issue: dict) -> None:
        issues.append(issue)
        page_records[issue["page"] - 1]["issues"].append(issue["code"])

    try:
        if page_count == 0:
            issues.append(
                {"code": "pdf_empty", "severity": "error", "message": "PDF 没有页面"}
            )
        scale = dpi / 72.0
        margin_px = int(round(parameters["edge_margin_pt"] * scale))
        for index in range(page_count):
            page_number = index + 1
            page = document[index]
            try:
                width_pt, height_pt = page.get_size()
                rotation = page.get_rotation()
                bitmap = page.render(scale=scale)
                rgb_image = bitmap.to_pil()
            except Exception as exc:
                raise VisualDefectError(
                    "render_page_failed",
                    f"PDF 第 {page_number} 页渲染失败: {exc}",
                    {"page": page_number},
                ) from exc
            gray_image = rgb_image if rgb_image.mode == "L" else rgb_image.convert("L")
            total_pixels = gray_image.width * gray_image.height
            ink_pixels = _ink_count(gray_image)
            ink_ratio = ink_pixels / total_pixels if total_pixels else 0.0
            ink_by_page[page_number] = ink_ratio

            has_inner = (
                margin_px > 0
                and 2 * margin_px < gray_image.width
                and 2 * margin_px < gray_image.height
            )
            if has_inner:
                inner = gray_image.crop(
                    (
                        margin_px,
                        margin_px,
                        gray_image.width - margin_px,
                        gray_image.height - margin_px,
                    )
                )
                inner_area = inner.width * inner.height
                edge_pixels = total_pixels - inner_area
                edge_ink_pixels = ink_pixels - _ink_count(inner)
            elif margin_px > 0:
                edge_pixels = total_pixels
                edge_ink_pixels = ink_pixels
            else:
                edge_pixels = 0
                edge_ink_pixels = 0
            edge_ink_ratio = edge_ink_pixels / edge_pixels if edge_pixels else 0.0

            render_sha256 = hashlib.sha256(rgb_image.tobytes()).hexdigest()
            render_hashes.setdefault(render_sha256, []).append(page_number)

            record = {
                "page": page_number,
                "width_pt": round(float(width_pt), 2),
                "height_pt": round(float(height_pt), 2),
                "ink_ratio": round(ink_ratio, 6),
                "edge_ink_ratio": round(edge_ink_ratio, 6),
                "edge_ink_pixels": edge_ink_pixels,
                "text_chars": 0,
                "render_sha256": render_sha256,
                "text_box_available": True,
                "issues": [],
            }
            page_records.append(record)

            if ink_ratio < parameters["blank_ink_ratio"]:
                add_issue(
                    {
                        "code": "blank_page",
                        "severity": "info" if ink_pixels == 0 else "warning",
                        "page": page_number,
                        "message": (
                            f"第 {page_number} 页墨量占比 {ink_ratio:.6f} 低于空白阈值 "
                            f"{parameters['blank_ink_ratio']}"
                            + (
                                "（近空白页）"
                                if ink_pixels
                                else "（空白页）"
                            )
                        ),
                        "ink_ratio": round(ink_ratio, 6),
                    }
                )
            if edge_ink_ratio > _EDGE_INK_RATIO_THRESHOLD:
                add_issue(
                    {
                        "code": "edge_ink",
                        "severity": "warning",
                        "page": page_number,
                        "message": (
                            f"第 {page_number} 页距页边 "
                            f"{parameters['edge_margin_pt']}pt 内墨量占比 "
                            f"{edge_ink_ratio:.6f} 超过阈值 {_EDGE_INK_RATIO_THRESHOLD}"
                        ),
                        "edge_ink_ratio": round(edge_ink_ratio, 6),
                        "edge_ink_pixels": edge_ink_pixels,
                        "threshold": _EDGE_INK_RATIO_THRESHOLD,
                    }
                )

            # 文本字符框：越界（error）与极小字高（warning）。
            textpage = None
            outside_examples: list[dict] = []
            tiny_examples: list[dict] = []
            tiny_count = 0
            eligible_count = 0
            min_tiny_height: float | None = None
            outside_count = 0
            try:
                textpage = page.get_textpage()
                text_chars = textpage.count_chars()
                record["text_chars"] = text_chars
                if rotation % 180 == 90:
                    bound_width, bound_height = float(height_pt), float(width_pt)
                else:
                    bound_width, bound_height = float(width_pt), float(height_pt)
                for char_index in range(text_chars):
                    char_text = textpage.get_text_range(char_index, 1)
                    char = char_text[0] if char_text else ""
                    left, bottom, right, top = (
                        float(value) for value in textpage.get_charbox(char_index)
                    )
                    if (
                        left < -_CHARBOX_TOLERANCE_PT
                        or bottom < -_CHARBOX_TOLERANCE_PT
                        or right > bound_width + _CHARBOX_TOLERANCE_PT
                        or top > bound_height + _CHARBOX_TOLERANCE_PT
                    ):
                        outside_count += 1
                        if len(outside_examples) < 5:
                            outside_examples.append(
                                {
                                    "char": char,
                                    "box_pt": [
                                        round(left, 2),
                                        round(bottom, 2),
                                        round(right, 2),
                                        round(top, 2),
                                    ],
                                }
                            )
                    if _is_eligible_for_tiny(char):
                        eligible_count += 1
                        char_height = top - bottom
                        if char_height < parameters["tiny_font_pt"]:
                            tiny_count += 1
                            if min_tiny_height is None or char_height < min_tiny_height:
                                min_tiny_height = char_height
                            if len(tiny_examples) < 5:
                                tiny_examples.append(
                                    {
                                        "char": char,
                                        "height_pt": round(char_height, 4),
                                    }
                                )
            except Exception as exc:
                record["text_box_available"] = False
                add_issue(
                    {
                        "code": "text_box_unavailable",
                        "severity": "warning",
                        "page": page_number,
                        "message": (
                            f"第 {page_number} 页无法取得文本字符框，越界与极小字号"
                            f"未检查: {exc}"
                        ),
                    }
                )
            else:
                if outside_count:
                    add_issue(
                        {
                            "code": "text_outside_page",
                            "severity": "error",
                            "page": page_number,
                            "message": (
                                f"第 {page_number} 页有 {outside_count} 个字符框"
                                "越出页面边界"
                            ),
                            "char_count": outside_count,
                            "examples": outside_examples,
                        }
                    )
                if tiny_count:
                    add_issue(
                        {
                            "code": "tiny_text",
                            "severity": "warning",
                            "page": page_number,
                            "message": (
                                f"第 {page_number} 页有 {tiny_count} 个字符高度低于 "
                                f"{parameters['tiny_font_pt']}pt"
                            ),
                            "tiny_char_count": tiny_count,
                            "eligible_char_count": eligible_count,
                            "min_height_pt": round(min_tiny_height, 4)
                            if min_tiny_height is not None
                            else None,
                            "examples": tiny_examples,
                        }
                    )
            finally:
                if textpage is not None:
                    try:
                        textpage.close()
                    except Exception:
                        pass
    finally:
        document.close()

    duplicate_groups: list[list[int]] = []
    if parameters["duplicate_pages"]:
        for render_sha256 in sorted(
            render_hashes, key=lambda digest: render_hashes[digest][0]
        ):
            pages_for_hash = render_hashes[render_sha256]
            if len(pages_for_hash) < 2:
                continue
            first_page = pages_for_hash[0]
            if ink_by_page[first_page] < parameters["blank_ink_ratio"]:
                continue
            group = sorted(pages_for_hash)
            duplicate_groups.append(group)
            for page_number in group[1:]:
                page_records[page_number - 1]["issues"].append("duplicate_page")
                issues.append(
                    {
                        "code": "duplicate_page",
                        "severity": "warning",
                        "page": page_number,
                        "message": (
                            f"第 {page_number} 页渲染内容与第 {first_page} 页完全相同"
                        ),
                        "duplicate_of": first_page,
                        "render_sha256": render_sha256,
                    }
                )
        issues.sort(key=lambda item: (item.get("page") or 0, item["code"]))

    by_severity = {severity: 0 for severity in _SEVERITIES}
    for issue in issues:
        by_severity[issue["severity"]] = by_severity.get(issue["severity"], 0) + 1
    by_code_counts = Counter(issue["code"] for issue in issues)
    pages_with_issues = sorted(
        {issue["page"] for issue in issues if isinstance(issue.get("page"), int)}
    )
    for record in page_records:
        record["issues"].sort()

    return {
        "pdf_sha256": pdf_sha256,
        "page_count": page_count,
        "parameters": parameters,
        "pages": page_records,
        "issues": issues,
        "summary": {
            "issue_count": len(issues),
            "by_severity": by_severity,
            "by_code": {code: by_code_counts[code] for code in sorted(by_code_counts)},
            "pages_with_issues": pages_with_issues,
            "blank_pages": [
                record["page"]
                for record in page_records
                if "blank_page" in record["issues"]
            ],
            "duplicate_groups": duplicate_groups,
        },
        "not_implemented": list(NOT_IMPLEMENTED),
        "scope": "machine_prescreen_only",
        "manual_review_required": True,
        "reviewed": False,
    }


# ---------------------------------------------------------------------------
# review/export 接入（ADR-0042）：跨模式报告、分类与正式导出校验
# ---------------------------------------------------------------------------

#: 缺 pypdfium2/Pillow 时的安装提示（写入 unavailable 条目的原因）。
DEPENDENCY_INSTALL_HINT = "请安装 render extra：uv sync --extra render（包含 pypdfium2 与 Pillow）"

_PARAMETER_KEYS = (
    "dpi",
    "edge_margin_pt",
    "blank_ink_ratio",
    "tiny_font_pt",
    "duplicate_pages",
)


def _default_parameters() -> dict:
    return _validate_parameters(150, 18.0, 0.002, 4.0, True)


def tool_versions() -> dict[str, str]:
    """报告工具版本：经 importlib.metadata 读取分发版本，缺失标 unknown/missing。"""
    versions: dict[str, str] = {
        "tenderblueprint": _PACKAGE_VERSION,
        "python": platform.python_version(),
    }
    for name in ("pypdfium2", "Pillow"):
        try:
            versions[name] = _metadata.version(name)
        except _metadata.PackageNotFoundError:
            versions[name] = "missing"
    return versions


def classify_issues(issues: list[dict]) -> dict[str, list[dict]]:
    """把预筛 issues 分为 error / warning / unknown 三类（info 并入 warning）。

    text_box_unavailable 表示该页越界与字号未检查，归 unknown；
    其余按 severity：error → error，warning/info → warning。
    not_implemented 是检查项清单，单独列示，不在 issues 内分类。
    """
    grouped: dict[str, list[dict]] = {"error": [], "warning": [], "unknown": []}
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if issue.get("code") == "text_box_unavailable":
            grouped["unknown"].append(issue)
        elif issue.get("severity") == "error":
            grouped["error"].append(issue)
        else:
            grouped["warning"].append(issue)
    return grouped


def run_machine_prescreen(
    root: Path, pdfs: dict[str, Path], *, generated_at: str
) -> dict:
    """对当前 document/visual PDF 生成 machine-prescreen 报告（不写文件）。

    每模式调用 detect_pdf_defects；依赖缺失记 status=unavailable、
    其他 VisualDefectError 记 status=failed，均在条目内明确原因，
    不向外抛出（review 据此生成待核清单，export 正式阻断）。
    报告固定 scope=machine_prescreen_only、manual_review_required=true、
    reviewed=false —— 机器通过绝不表示页面已审核。
    """
    root = Path(root)
    documents: dict[str, dict] = {}
    for mode, pdf_path in pdfs.items():
        path = Path(pdf_path)
        try:
            rel = path.resolve().relative_to(root.resolve()).as_posix()
        except (ValueError, RuntimeError):
            rel = path.name
        try:
            result = detect_pdf_defects(path)
        except VisualDefectError as exc:
            status = "unavailable" if exc.code == "dependency_missing" else "failed"
            message = str(exc)
            if status == "unavailable":
                message = f"{message}；{DEPENDENCY_INSTALL_HINT}"
            unknown = [
                {
                    "code": exc.code,
                    "severity": "warning",
                    "message": message,
                    "kind": "prescreen_unavailable",
                }
            ]
            documents[mode] = {
                "pdf": rel,
                "pdf_sha256": file_sha256(path) if path.is_file() else None,
                "page_count": None,
                "parameters": _default_parameters(),
                "pages": [],
                "issues": [],
                "error": [],
                "warning": [],
                "unknown": unknown,
                "not_implemented": list(NOT_IMPLEMENTED),
                "summary": {
                    "issue_count": 0,
                    "by_severity": {"error": 0, "warning": 0, "info": 0},
                    "by_code": {},
                },
                "status": status,
                "scope": "machine_prescreen_only",
                "manual_review_required": True,
                "reviewed": False,
                "error_info": {
                    "code": exc.code,
                    "message": message,
                    "details": dict(exc.details) or None,
                },
            }
            continue
        grouped = classify_issues(result["issues"])
        documents[mode] = {
            **result,
            "pdf": rel,
            "status": "ok",
            "error": grouped["error"],
            "warning": grouped["warning"],
            "unknown": grouped["unknown"],
            "error_info": None,
        }

    def _counts(entry: dict) -> dict:
        return {
            "status": entry.get("status"),
            "pdf_sha256": entry.get("pdf_sha256"),
            "page_count": entry.get("page_count"),
            "error_count": len(entry.get("error") or []),
            "warning_count": len(entry.get("warning") or []),
            "unknown_count": len(entry.get("unknown") or []),
        }

    statuses = [entry.get("status") for entry in documents.values()]
    if not documents:
        overall = "missing"
    elif "failed" in statuses:
        overall = "failed"
    elif "unavailable" in statuses:
        overall = "unavailable"
    else:
        overall = "ok"
    blocking = overall in ("failed", "unavailable") or any(
        entry.get("error") for entry in documents.values()
    )
    document_entry = documents.get("document") or {}
    return {
        "version": 1,
        "generated_at": generated_at,
        "scope": "machine_prescreen_only",
        "manual_review_required": True,
        "reviewed": False,
        "tool_versions": tool_versions(),
        "pdf_sha256": document_entry.get("pdf_sha256"),
        "parameters": document_entry.get("parameters") or _default_parameters(),
        "documents": documents,
        "summary": {
            "status": overall,
            "blocking": blocking,
            "error_count": sum(len(e.get("error") or []) for e in documents.values()),
            "warning_count": sum(
                len(e.get("warning") or []) for e in documents.values()
            ),
            "unknown_count": sum(
                len(e.get("unknown") or []) for e in documents.values()
            ),
            "not_implemented": list(NOT_IMPLEMENTED),
            "documents": {mode: _counts(entry) for mode, entry in documents.items()},
        },
    }


def _prescreen_invalid(reason: str, details: dict | None = None):
    raise VisualDefectError(
        "machine_prescreen_invalid", f"机器预筛报告结构无效: {reason}", details or {}
    )


def validate_machine_prescreen(
    report: object,
    expected_modes: dict[str, str],
    plan_summary: object = None,
) -> dict:
    """正式导出校验机器预筛报告；返回每模式计数摘要，失败抛 VisualDefectError。

    错误码（稳定）：machine_prescreen_invalid（结构/类型/reviewed 冒充）、
    machine_prescreen_scope_invalid（scope 不是 machine_prescreen_only）、
    machine_prescreen_missing（缺某模式条目）、machine_prescreen_stale
    （pdf_sha256 与当前 PDF 不一致）、machine_prescreen_unavailable
    （依赖缺失，status=unavailable）、machine_prescreen_failed、
    machine_prescreen_error（存在 severity=error 的预筛问题）。

    warning/unknown/not_implemented 不在此阻断：它们列入待核清单，
    由逐页人工/视觉审核覆盖（见 ADR-0042）。
    """
    if not isinstance(report, dict):
        _prescreen_invalid("报告必须是对象")
    if report.get("scope") != "machine_prescreen_only":
        raise VisualDefectError(
            "machine_prescreen_scope_invalid",
            f"机器预筛报告 scope 无效: {report.get('scope')!r}（须为 machine_prescreen_only）",
            {"scope": report.get("scope")},
        )
    if report.get("manual_review_required") is not True:
        _prescreen_invalid("manual_review_required 必须为 true")
    if report.get("reviewed") is not False:
        _prescreen_invalid("reviewed 必须为 false，机器预筛不得冒充人工审核")
    versions = report.get("tool_versions")
    if not isinstance(versions, dict) or not versions:
        _prescreen_invalid("tool_versions 必须是非空对象")
    documents = report.get("documents")
    if not isinstance(documents, dict):
        _prescreen_invalid("documents 必须是对象")
    if "document" in expected_modes and report.get("pdf_sha256") != expected_modes[
        "document"
    ]:
        raise VisualDefectError(
            "machine_prescreen_stale",
            "机器预筛报告 pdf_sha256 与当前 document PDF 不一致，报告已过期",
            {
                "mode": "document",
                "expected": expected_modes["document"][:12],
                "actual": str(report.get("pdf_sha256") or "")[:12],
            },
        )

    summary: dict[str, dict] = {}
    for mode, expected_sha in expected_modes.items():
        entry = documents.get(mode)
        if entry is None:
            raise VisualDefectError(
                "machine_prescreen_missing",
                f"机器预筛报告缺少 {mode} 模式条目，请重新运行 review",
                {"mode": mode},
            )
        if not isinstance(entry, dict):
            _prescreen_invalid(f"documents.{mode} 必须是对象", {"mode": mode})
        if entry.get("scope", "machine_prescreen_only") != "machine_prescreen_only":
            raise VisualDefectError(
                "machine_prescreen_scope_invalid",
                f"{mode} 条目 scope 无效: {entry.get('scope')!r}",
                {"mode": mode, "scope": entry.get("scope")},
            )
        if entry.get("reviewed") is not False:
            _prescreen_invalid(
                f"documents.{mode}.reviewed 必须为 false", {"mode": mode}
            )
        status = entry.get("status")
        if status == "unavailable":
            info = entry.get("error_info") if isinstance(entry.get("error_info"), dict) else {}
            raise VisualDefectError(
                "machine_prescreen_unavailable",
                f"{mode} 机器预筛不可用（status=unavailable）: "
                f"{info.get('message') or '依赖缺失'}；{DEPENDENCY_INSTALL_HINT}",
                {"mode": mode, "error": info or None},
            )
        if status == "failed":
            info = entry.get("error_info") if isinstance(entry.get("error_info"), dict) else {}
            raise VisualDefectError(
                "machine_prescreen_failed",
                f"{mode} 机器预筛失败（status=failed）: {info.get('message') or '未知原因'}",
                {"mode": mode, "error": info or None},
            )
        if status != "ok":
            raise VisualDefectError(
                "machine_prescreen_unavailable",
                f"{mode} 机器预筛状态未知（status={status!r}），按不可用阻断正式导出",
                {"mode": mode, "status": status},
            )
        if entry.get("pdf_sha256") != expected_sha:
            raise VisualDefectError(
                "machine_prescreen_stale",
                f"{mode} 机器预筛报告与当前 PDF 哈希不一致，报告已过期",
                {
                    "mode": mode,
                    "expected": expected_sha[:12],
                    "actual": str(entry.get("pdf_sha256") or "")[:12],
                },
            )
        parameters = entry.get("parameters")
        if not isinstance(parameters, dict) or any(
            key not in parameters for key in _PARAMETER_KEYS
        ):
            _prescreen_invalid(
                f"documents.{mode}.parameters 缺少必备阈值字段", {"mode": mode}
            )
        issues = entry.get("issues")
        if not isinstance(issues, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("code"), str)
            or item.get("severity") not in ("error", "warning", "info")
            for item in issues
        ):
            _prescreen_invalid(f"documents.{mode}.issues 结构无效", {"mode": mode})
        for key in ("error", "warning", "unknown", "not_implemented"):
            if not isinstance(entry.get(key), list):
                _prescreen_invalid(
                    f"documents.{mode}.{key} 必须是数组（分类清单）", {"mode": mode}
                )
        if not isinstance(entry.get("summary"), dict):
            _prescreen_invalid(f"documents.{mode}.summary 必须是对象", {"mode": mode})
        for tool in ("pypdfium2", "Pillow"):
            value = versions.get(tool)
            if not isinstance(value, str) or value.strip() in ("", "unknown", "missing"):
                _prescreen_invalid(
                    f"tool_versions.{tool} 缺失或不可用，预筛结果不可信",
                    {"mode": mode, "tool": tool},
                )
        grouped = classify_issues(issues)
        if grouped["error"] or entry.get("error"):
            raise VisualDefectError(
                "machine_prescreen_error",
                f"{mode} 机器预筛存在 error 级缺陷（P1 阻断待核），不能正式导出",
                {"mode": mode, "issues": grouped["error"] or entry.get("error")},
            )
        summary[mode] = {
            "status": "ok",
            "pdf_sha256": expected_sha,
            "page_count": entry.get("page_count"),
            "error_count": 0,
            "warning_count": len(grouped["warning"]),
            "unknown_count": len(grouped["unknown"]),
            "not_implemented_count": len(entry.get("not_implemented") or []),
        }

    if plan_summary is not None:
        if not isinstance(plan_summary, dict):
            _prescreen_invalid("review-plan machine_prescreen 摘要必须是对象")
        plan_documents = plan_summary.get("documents")
        if not isinstance(plan_documents, dict):
            _prescreen_invalid("review-plan machine_prescreen 缺少 documents 摘要")
        for mode, expected_sha in expected_modes.items():
            planned = plan_documents.get(mode)
            if not isinstance(planned, dict) or planned.get("pdf_sha256") != expected_sha:
                _prescreen_invalid(
                    "review-plan machine_prescreen 摘要与当前 PDF/预筛报告不一致，"
                    "请重新运行 review",
                    {"mode": mode},
                )
    return summary
