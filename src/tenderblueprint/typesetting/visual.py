"""图片型技术标构建：16:9 固定页面 → Typst → PDF。

v4.3 最小纵向闭环：
- data/visual_config.json 定义页面尺寸、字体、主题、页数上限与页面文件
- 页面文件为 Typst 片段或受限 Markdown
- 统一页面包装、字体与编号；校验页数、页面尺寸、可检索文本与页数上限
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from ..resources import resource_root
from ..schema import validate_document
from ..workflow.state import (
    ProjectError,
    ProjectLock,
    atomic_write_json,
    load_state,
    reset_project_output_directory,
    safe_project_path,
    save_state,
    utc_now,
)
from .album import resolve_visual_profile
from .document import _font_check, _markdown_to_typst

DEFAULTS = {
    "subtitle": "",
    "theme": "engineering",
    "bid_mode": "bright",
    "width_cm": 33.867,
    "height_cm": 19.05,
    "margin_cm": 1.2,
    "font_family": "Source Han Sans",
    "font_size_pt": 10,
    "page_numbering": True,
    "max_pages": None,
}


class VisualBuildError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _load_named_profile(root: Path, profile_name: str) -> dict:
    """旧名称入口：data/visual_profiles/<name>.json（名称模式与路径包含校验）。"""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", profile_name):
        raise VisualBuildError(
            "style_profile_invalid", f"style_profile 不合法（须字母/数字/下划线/连字符）: {profile_name!r}"
        )
    profiles_dir = root / "data" / "visual_profiles"
    profile_path = profiles_dir / f"{profile_name}.json"
    try:
        profile_resolved = profile_path.resolve()
        base = profiles_dir.resolve() if profiles_dir.exists() else (root / "data").resolve()
        profile_resolved.relative_to(base)
    except (ValueError, OSError) as exc:
        raise VisualBuildError(
            "style_profile_invalid", f"style_profile 路径越界: {profile_name!r}"
        ) from exc
    if not profile_resolved.is_file():
        raise VisualBuildError("style_profile_missing", f"视觉样式 profile 不存在: {profile_name}")
    return json.loads(profile_resolved.read_text(encoding="utf-8"))


def _load_config(root: Path) -> dict:
    path = root / "data" / "visual_config.json"
    if not path.is_file():
        raise VisualBuildError("config_missing", "缺少 data/visual_config.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VisualBuildError("config_invalid_json", f"配置解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise VisualBuildError("config_invalid", "配置必须是对象")
    profile: dict = {}
    profile_name = str(data.get("style_profile") or "").strip()
    if profile_name:
        profile = _load_named_profile(root, profile_name)
    # 内联 v1 profile 优先于旧名称文件（S100 共享契约）；两者同给时内联生效。
    inline_profile = data.get("profile")
    if isinstance(inline_profile, dict):
        profile = inline_profile
    config = {**DEFAULTS, **profile, **data}
    # v1 契约校验：字段存在时必须合法，缺项按契约降级并在 config 标注；
    # 旧 width_cm 等标量键与 v1 canvas/margin 并存时显式键优先（报告可见）。
    raw_profile = config.get("profile") or profile or None
    if raw_profile is not None:
        try:
            resolved = resolve_visual_profile(raw_profile if isinstance(raw_profile, dict) else {"version": raw_profile})
        except ValueError as exc:
            raise VisualBuildError("style_profile_invalid", str(exc)) from exc
        config["_profile_resolved"] = resolved
        config["_profile_degraded"] = list(resolved.get("_degraded_fields") or [])
    errors = validate_document(config, "visual_config")
    if errors:
        raise VisualBuildError(
            "config_schema", "配置未通过 schema 校验", {"errors": errors}
        )
    return config


def _prepare_pages(root: Path, config: dict, out_dir: Path) -> tuple[list[str], list[str]]:
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    includes: list[str] = []
    warnings: list[str] = []
    for index, page in enumerate(config["pages"], 1):
        rel = str(page.get("path") or "")
        source = safe_project_path(root, rel)
        if not source.is_file():
            raise VisualBuildError("page_missing", f"页面文件不存在: {rel}")
        suffix = source.suffix.lower()
        name = str(page.get("id") or f"{index:02d}")
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-") or f"{index:02d}"
        target = pages_dir / f"{index:02d}-{safe_name}.typ"
        if suffix == ".typ":
            text = source.read_text(encoding="utf-8")
            if "#set page" in text:
                warnings.append(f"{rel}: 页面文件包含 #set page，可能覆盖统一页面尺寸")
            target.write_text(text, encoding="utf-8", newline="\n")
        elif suffix in (".md", ".markdown"):
            # R2.5.26：补全图片上下文参数（此前整行图片Markdown在
            # visual 模式恒 markdown_image_context_missing）。
            converted, page_warnings = _markdown_to_typst(
                source.read_text(encoding="utf-8"),
                rel,
                root=root,
                source_dir=source.parent,
                chapters_out_dir=pages_dir,
            )
            target.write_text(converted, encoding="utf-8", newline="\n")
            warnings.extend(page_warnings)
        else:
            raise VisualBuildError("page_unsupported", f"不支持的页面格式: {rel}")
        includes.append(f'#include "pages/{target.name}"')
    return includes, warnings


def _overflow_page_starts(
    typst: str, root: Path, main: Path, expected: int, pages: int
) -> list[int | None]:
    """溢页时按 Typst 锚点定位；无法确认时留空，禁止猜页。"""
    try:
        proc = subprocess.run(
            [
                typst, "eval", "--root", str(root), "--in", str(main),
                "query(<tb-visual-page-start>).map(it => it.value)",
            ],
            capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        starts = json.loads(proc.stdout) if proc.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        starts = None
    if (
        isinstance(starts, list) and len(starts) == expected
        and all(type(n) is int and 1 <= n <= pages for n in starts)
        and starts == sorted(set(starts))
    ):
        return starts
    return [None] * expected


def build_visual(project_dir: Path, compile_pdf: bool = True) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="build-visual"):
        state = load_state(root)
        config = _load_config(root)
        out_dir = root / "typesetting" / "visual"
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale in (
            out_dir / "main.typ",
            out_dir / "base.typ",
            out_dir / "visual.json",
            root / "build" / "visual" / "main.pdf",
        ):
            if stale.exists():
                stale.unlink()
        theme_name = str(config.get("theme") or "engineering")
        # R2.5.26：theme 强制名称模式与路径包含校验。
        if not re.fullmatch(r"[A-Za-z0-9_-]+", theme_name):
            raise VisualBuildError(
                "theme_invalid", f"theme 不合法（须字母/数字/下划线/连字符）: {theme_name!r}"
            )
        themes_root = resource_root("templates") / "visual" / "themes"
        theme_path = themes_root / f"{theme_name}.typ"
        try:
            theme_resolved = theme_path.resolve()
            theme_resolved.relative_to(themes_root.resolve())
        except (ValueError, OSError) as exc:
            raise VisualBuildError("theme_invalid", f"theme 路径越界: {theme_name!r}") from exc
        if not theme_resolved.is_file():
            raise VisualBuildError("theme_missing", f"主题不存在: {theme_name}")
        theme_path = theme_resolved
        # S100：v1 profile 色值生成 theme.typ（primary/text/background 对应
        # accent/navy/light，muted 复用 text）；无 profile 时复制既有主题文件。
        _resolved_profile = config.get("_profile_resolved")
        if isinstance(_resolved_profile, dict) and _resolved_profile.get("_source") != "default":
            _colors = _resolved_profile["colors"]
            (out_dir / "theme.typ").write_text(
                "\n".join(
                    [
                        f'#let accent = rgb("{_colors["primary"]}")',
                        f'#let navy = rgb("{_colors["text"]}")',
                        f'#let light = rgb("{_colors["background"]}")',
                        f'#let muted = rgb("{_colors["text"]}")',
                        "",
                    ]
                ),
                encoding="utf-8",
                newline="\n",
            )
        else:
            shutil.copyfile(theme_path, out_dir / "theme.typ")
        try:
            reset_project_output_directory(root, "typesetting/visual/pages")
        except ProjectError as exc:
            raise VisualBuildError(exc.code, str(exc), exc.details) from exc
        includes, warnings = _prepare_pages(root, config, out_dir)
        for resource_dir in ("assets", "plans"):
            source_dir = root / resource_dir
            # 源目录已移走时也要清空旧副本，让失效引用在本轮编译中报错。
            try:
                target_dir = reset_project_output_directory(
                    root, f"typesetting/visual/{resource_dir}"
                )
            except ProjectError as exc:
                raise VisualBuildError(exc.code, str(exc), exc.details) from exc
            if source_dir.is_dir():
                shutil.copytree(source_dir, target_dir, dirs_exist_ok=True)

        template = resource_root("templates") / "visual" / "base.typ"
        if not template.is_file():
            raise VisualBuildError("template_missing", "缺少图片型模板 base.typ")
        shutil.copyfile(template, out_dir / "base.typ")
        layouts = resource_root("templates") / "visual" / "layouts.typ"
        if layouts.is_file():
            shutil.copyfile(layouts, out_dir / "layouts.typ")
        # S100：v1 profile 几何/字体映射（显式 width_cm 等标量键优先；
        # profile 单独给出时 pt→cm 换算）。显式键口径：config 中非默认
        # 标量即视为显式给出（_load_config 已按 DEFAULTS 合并，此处以
        # profile 是否含对应字段且标量仍为默认值为判据，不改旧入口语义）。
        _rp = config.get("_profile_resolved")
        _profile_applied = isinstance(_rp, dict) and _rp.get("_source") != "default"
        if _profile_applied:
            assert isinstance(_rp, dict)
            _raw_profile = config.get("profile") if isinstance(config.get("profile"), dict) else {}
            if "canvas" in _raw_profile and float(config.get("width_cm") or 0) == DEFAULTS["width_cm"]:
                config["width_cm"] = float(_rp["canvas"]["width"]) * 2.54 / 72.0
            if "canvas" in _raw_profile and float(config.get("height_cm") or 0) == DEFAULTS["height_cm"]:
                config["height_cm"] = float(_rp["canvas"]["height"]) * 2.54 / 72.0
            if "margin" in _raw_profile and float(config.get("margin_cm") or 0) == DEFAULTS["margin_cm"]:
                config["margin_cm"] = float(_rp["margin"]["left"]) * 2.54 / 72.0
            if "fonts" in _raw_profile and str(config.get("font_family")) == DEFAULTS["font_family"]:
                config["font_family"] = str(_rp["fonts"]["body"][0])
        atomic_write_json(out_dir / "visual.json", config)
        main = [
            '#let config = json("visual.json")',
            '#import "base.typ": tb-visual-page',
            '#set text(font: config.font_family, size: config.font_size_pt * 1pt, lang: "zh", region: "cn")',
            "#set par(leading: 1.2em)",
            "",
        ]
        for include in includes:
            main.extend(
                [
                    "#tb-visual-page(",
                    "  width: config.width_cm,",
                    "  height: config.height_cm,",
                    "  margin: config.margin_cm,",
                    '  number: if config.page_numbering { "1" } else { none },',
                    ")[",
                    "#context [#metadata(here().page()) <tb-visual-page-start>]",
                    include,
                    "]",
                    "",
                ]
            )
        (out_dir / "main.typ").write_text(
            "\n".join(main), encoding="utf-8", newline="\n"
        )

        missing_fonts = _font_check((str(config["font_family"]),))
        if missing_fonts:
            warnings.append("缺少字体: " + ", ".join(missing_fonts))

        pdf_path = root / "build" / "visual" / "main.pdf"
        pages = None
        size = None
        text_chars = 0
        page_texts: list[str] = []
        if compile_pdf:
            typst = shutil.which("typst")
            if not typst:
                raise VisualBuildError("typst_missing", "未找到 typst")
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                [
                    typst,
                    "compile",
                    "--root",
                    str(root),
                    str(out_dir / "main.typ"),
                    str(pdf_path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            if proc.returncode != 0:
                raise VisualBuildError(
                    "pdf_build_failed",
                    "Typst 编译失败",
                    {"stderr": (proc.stderr or "")[:1000]},
                )
            from pypdf import PdfReader

            reader = PdfReader(str(pdf_path))
            pages = len(reader.pages)
            box = reader.pages[0].mediabox
            size = [round(float(box.width), 2), round(float(box.height), 2)]
            page_texts = [(p.extract_text() or "") for p in reader.pages]
            text_chars = sum(len(text.strip()) for text in page_texts)

        issues: list[dict] = []
        # S47 九页型声明校验：未知 kind 显式报错，不静默当普通页。
        from .delivery import NINE_PAGE_KINDS

        _known_page_kinds = set(NINE_PAGE_KINDS) | {
            "cover", "toc", "section", "process", "checklist", "table", "kpi", "bigimage",
        }
        for page_cfg in config.get("pages") or []:
            declared_kind = str(page_cfg.get("kind") or page_cfg.get("page_kind") or "")
            if declared_kind and declared_kind not in _known_page_kinds:
                issues.append(
                    {
                        "code": "visual_page_kind_unknown",
                        "severity": "error",
                        "page_id": page_cfg.get("id"),
                        "kind": declared_kind,
                        "message": f"未知图册页型: {declared_kind}（支持九页型与 cover/toc/section/process/checklist/table/kpi/bigimage）",
                    }
                )
            if declared_kind in ("node_index", "site_plan") and page_cfg.get("asset") is None and not page_cfg.get("missing_assets") and not page_cfg.get("missing"):
                issues.append(
                    {
                        "code": "figure_missing_asset",
                        "severity": "error",
                        "page_id": page_cfg.get("id"),
                        "kind": declared_kind,
                        "message": f"{declared_kind} 页缺授权原图且未给出缺图清单",
                    }
                )
        expected_pages = len(config["pages"])
        starts: list[int | None] = list(range(1, expected_pages + 1))
        if pages is not None and pages != expected_pages:
            issues.append(
                {
                    "code": "visual_page_count_mismatch",
                    "severity": "error",
                    "expected": expected_pages,
                    "actual": pages,
                    "message": f"配置 {expected_pages} 页，实际生成 {pages} 页，请检查图册溢页。",
                }
            )
            starts = _overflow_page_starts(
                typst, root, out_dir / "main.typ", expected_pages, pages
            )
        page_index = []
        for index, page in enumerate(config["pages"], 1):
            title = str(page.get("title") or "").strip()
            if not title:
                continue
            normalized = re.sub(r"\s+", "", title)
            pdf_page = starts[index - 1]
            found = (
                pdf_page is not None and pdf_page <= len(page_texts)
                and normalized in re.sub(r"\s+", "", page_texts[pdf_page - 1])
            )
            page_index.append(
                {
                    "page_id": page.get("id"),
                    "title": title,
                    "pdf_page": pdf_page,
                    "title_found": found,
                }
            )
            if page_texts and not found:
                issues.append(
                    {
                        "code": "page_title_not_found",
                        "severity": "warning",
                        "page_id": page.get("id"),
                        "title": title,
                        "message": f"页面标题未在该页 PDF 文本中找到: {title}",
                    }
                )
        if missing_fonts:
            issues.append(
                {
                    "code": "font_missing",
                    "severity": "error",
                    "fonts": missing_fonts,
                    "message": "字体未安装，可能出现静默回退",
                }
            )
        if warnings:
            issues.append(
                {
                    "code": "conversion_warnings",
                    "severity": "warning",
                    "messages": warnings,
                    "message": "页面或字体存在非阻塞警告",
                }
            )
        if any("#set page" in warning for warning in warnings):
            issues.append(
                {
                    "code": "page_override_detected",
                    "severity": "error",
                    "message": "页面文件包含 #set page，破坏统一 16:9/尺寸约束",
                }
            )
        max_pages = config.get("max_pages")
        if pages is not None and max_pages and pages > int(max_pages):
            issues.append(
                {
                    "code": "page_limit_exceeded",
                    "severity": "error",
                    "pages": pages,
                    "max_pages": int(max_pages),
                    "message": f"页数 {pages} 超过配置上限 {max_pages}",
                }
            )
        if pages is not None and text_chars == 0:
            issues.append(
                {
                    "code": "pdf_no_text",
                    "severity": "error",
                    "message": "PDF 无可检索文本",
                }
            )
        expected_w = round(float(config["width_cm"]) * 28.3464567, 2)
        expected_h = round(float(config["height_cm"]) * 28.3464567, 2)
        if size is not None and (
            abs(size[0] - expected_w) > 1.0 or abs(size[1] - expected_h) > 1.0
        ):
            issues.append(
                {
                    "code": "page_size_mismatch",
                    "severity": "error",
                    "expected_pt": [expected_w, expected_h],
                    "actual_pt": size,
                    "message": "实际页面尺寸与配置不一致，页面文件可能覆盖了 #set page",
                }
            )
        # O1：profile 降级/未生效须进入报告可见（下游不得静默降级通过）。
        _rp_report = config.get("_profile_resolved")
        _profile_degraded = list(config.get("_profile_degraded") or [])
        _profile_not_applied = (
            list(_rp_report.get("_not_applied_fields") or [])
            if isinstance(_rp_report, dict)
            else []
        )
        if _profile_degraded:
            issues.append(
                {
                    "code": "profile_degraded",
                    "severity": "warning",
                    "fields": _profile_degraded,
                    "message": f"样式 profile 缺项降级（字段：{', '.join(_profile_degraded)}），几何以默认口径补齐，见报告 profile_degraded",
                }
            )
        if _profile_not_applied:
            issues.append(
                {
                    "code": "profile_not_applied",
                    "severity": "warning",
                    "fields": _profile_not_applied,
                    "message": f"样式 profile 部分字段仅校验未生效：{'；'.join(_profile_not_applied)}",
                }
            )
        blockers = any(i["severity"] == "error" for i in issues)

        pdf_sha256 = None
        if compile_pdf:
            with pdf_path.open("rb") as stream:
                pdf_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        report = {
            "generated_at": utc_now(),
            "pdf_sha256": pdf_sha256,
            "mode": "visual",
            "pdf": str(pdf_path.relative_to(root)).replace("\\", "/") if compile_pdf else None,
            "main_typ": "typesetting/visual/main.typ",
            "pages": pages,
            "page_size_pt": size,
            "text_chars": text_chars,
            "font_family": config["font_family"],
            "theme": theme_name,
            "warnings": warnings,
            "page_index": page_index,
            "issues": issues,
            "blockers": blockers,
            "profile_degraded": _profile_degraded,
            "profile_not_applied": _profile_not_applied,
            "profile_source": (
                _rp_report.get("_source") if isinstance(_rp_report, dict) else None
            ),
        }
        atomic_write_json(root / "build" / "visual" / "report.json", report)
        atomic_write_json(root / "build" / "visual" / "page-index.json", page_index)

        stage = state.setdefault("stages", {}).setdefault(
            "typesetting",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", []) if not str(a.get("path", "")).startswith("build/visual/")
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "visual-main", "path": "typesetting/visual/main.typ"},
            {"artifact_id": "visual-report", "path": "build/visual/report.json"},
            {"artifact_id": "visual-page-index", "path": "build/visual/page-index.json"},
        ]
        if compile_pdf:
            stage["artifacts"].append(
                {"artifact_id": "visual-pdf", "path": "build/visual/main.pdf"}
            )
        save_state(root, state)
        return report
