"""补遗/答疑候选来源识别（T19，最小生产切片）。

仅做来源级识别：从既有资料索引 `analysis/index.json` 中找出文件名/路径
或首段文本命中补遗类关键词的源，输出候选清单与页码文本引用
（`analysis/addendum-sources.json`），供 Agent 抽取语义条目后交给
T09 `requirements/addendum.py` 校验。

明确边界：
- 不做语义补遗条目抽取，不生成 `data/requirements` 等登记条目；
- 不判定补遗与原招标文件之间的优先级（依据招标约定，不固定假设）；
- 不做 OCR：无文本页仅按文件名/路径命中列为候选并标
  `text_unavailable`/`needs_ocr`；索引中已有的 OCR 文本按正常文本处理。
- 候选状态恒为 `candidate` 且 `needs_review=true`，
  不把命中关键词的普通文件表述为已确认补遗。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..workflow.state import (
    ProjectError,
    ProjectLock,
    atomic_write_json,
    safe_project_path,
    utc_now,
)

__all__ = [
    "AddendumExtractError",
    "extract_addendum_candidates",
    "ADDENDUM_KEYWORDS",
    "ADDENDUM_TERMS",
    "KEYWORDS",
    "NOT_IMPLEMENTED",
]

ADDENDUM_KEYWORDS = (
    "补遗",
    "答疑",
    "澄清",
    "修改通知",
    "补充通知",
    "变更公告",
    "招标文件澄清",
    "补遗书",
)
# 兼容别名
ADDENDUM_TERMS = ADDENDUM_KEYWORDS
KEYWORDS = ADDENDUM_KEYWORDS

NOT_IMPLEMENTED = [
    "semantic_entry_extraction",
    "automatic_priority_resolution",
    "ocr_of_unindexed_pages",
]

# 处理type：有文本层/可经索引文本定位的源。md 为 markdown 的兼容写法。
ELIGIBLE_TYPES = {
    "pdf",
    "docx",
    "pptx",
    "txt",
    "markdown",
    "md",
    "csv",
    "image",
}

# 首段文本扫描上限（字符）：分页源取第一段有文本页，单文件源取文档开头。
FIRST_TEXT_CHARS = 4000
# first_page_excerpt 上限（字符），禁止超长。
EXCERPT_CHARS = 500

NOTE = (
    "候选来源，仅供 Agent 抽取语义补遗条目后交 T09 addendum.py 校验；"
    "本模块不生成 requirements 条目、不判定优先级，命中不代表已确认补遗。"
)

# indexer 对非分页源写出的约定文本文件名（按类型优先）。
_CONVENTIONAL_TEXT = {
    "docx": ("document.txt", "source.txt", "slides.txt"),
    "pptx": ("slides.txt", "document.txt", "source.txt"),
    "txt": ("source.txt", "document.txt"),
    "markdown": ("source.txt", "document.txt"),
    "md": ("source.txt", "document.txt"),
    "csv": ("source.txt", "document.txt"),
    "image": ("image.ocr.txt", "source.txt"),
    "pdf": (),
}


class AddendumExtractError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _coerce_positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def _resolve_text_path(root: Path, raw: object) -> tuple[Path | None, str]:
    """把索引 text_path 解析为项目内路径，返回 (绝对路径, 项目内 posix 相对路径)。

    相对路径走 safe_project_path；绝对路径仅在位于项目根内时接受
    （兼容人工构造索引时的写法），越界时返回 (None, "")。
    """
    if not isinstance(raw, str) or not raw.strip():
        return None, ""
    text = raw.strip()
    candidate = Path(text)
    if candidate.is_absolute() or candidate.drive:
        resolved = candidate.resolve()
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            return None, ""
        return resolved, rel.as_posix()
    try:
        resolved = safe_project_path(root, text)
    except ProjectError:
        return None, ""
    return resolved, resolved.relative_to(root).as_posix()


def _read_segment_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _error_record(source_id: str, path: str, code: str, message: str) -> dict:
    return {
        "source_id": source_id,
        "path": path,
        "code": code,
        "message": message,
    }


def _collect_segments(
    root: Path,
    entry: dict,
    source_id: str,
    rel_path: str,
    type_name: str,
) -> tuple[list[dict], list[int], list[dict]]:
    """收集一个源的文本段，每段含 page/text_path/text/ocr。

    分页源（pages）按页号排序；无分页时依次尝试索引的 text_path 与
    indexer 约定文本文件（document.txt/slides.txt/source.txt 等）。
    返回 (segments, ocr_pages, errors)；无文本页（扫描件）segments 为空，
    不记错误（仅文件名命中时才成为 text_unavailable 候选）。
    """
    errors: list[dict] = []
    segments: list[dict] = []

    pages_raw = entry.get("pages")
    if pages_raw is not None and not isinstance(pages_raw, list):
        errors.append(
            _error_record(
                source_id,
                rel_path,
                "source_pages_invalid",
                "索引 pages 字段不是数组，该源文本页不可用",
            )
        )
        pages_raw = None

    if isinstance(pages_raw, list) and pages_raw:
        for position, page_entry in enumerate(pages_raw, 1):
            if not isinstance(page_entry, dict):
                errors.append(
                    _error_record(
                        source_id,
                        rel_path,
                        "source_page_invalid",
                        f"索引第 {position} 个 pages 条目不是对象，跳过该页",
                    )
                )
                continue
            raw_text_path = page_entry.get("text_path")
            if raw_text_path is None:
                # 扫描/无文本页：indexer 不写 text_path，正常跳过。
                continue
            page_no = page_entry.get("page")
            if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
                errors.append(
                    _error_record(
                        source_id,
                        rel_path,
                        "source_page_invalid",
                        "索引 pages 条目缺少合法 page 页码，跳过该页",
                    )
                )
                continue
            resolved, rel_text = _resolve_text_path(root, raw_text_path)
            if resolved is None:
                errors.append(
                    _error_record(
                        source_id,
                        rel_path,
                        "text_unreadable",
                        f"第 {page_no} 页 text_path 越出项目目录或不合法: {raw_text_path}",
                    )
                )
                continue
            if not resolved.is_file():
                errors.append(
                    _error_record(
                        source_id,
                        rel_path,
                        "text_unreadable",
                        f"第 {page_no} 页文本文件不存在: {rel_text}",
                    )
                )
                continue
            try:
                text = _read_segment_text(resolved)
            except OSError as exc:
                errors.append(
                    _error_record(
                        source_id,
                        rel_path,
                        "text_unreadable",
                        f"第 {page_no} 页文本读取失败: {exc}",
                    )
                )
                continue
            if not text.strip():
                continue
            segments.append(
                {
                    "page": page_no,
                    # 证据页保留索引登记的 text_path 原值（indexer 写绝对路径、
                    # 人工索引多为项目内相对路径），读取时已做项目内解析校验。
                    "text_path": str(raw_text_path).replace("\\", "/"),
                    "text": text,
                    "ocr": page_entry.get("ocr") is True,
                }
            )
        segments.sort(key=lambda s: s["page"])

    if not segments:
        # 单文件源：优先索引 text_path，其次 indexer 约定文件。
        single_page = entry.get("page")
        if isinstance(single_page, bool) or not isinstance(single_page, int) or single_page < 1:
            single_page = 1
        single_ocr = (
            entry.get("ocr") is True or entry.get("status") == "ocr_text"
        )
        raw_text_path = entry.get("text_path")
        candidates: list[object] = []
        if raw_text_path is not None:
            candidates.append(raw_text_path)
        sid_dir = root / "analysis" / "text" / source_id
        for filename in _CONVENTIONAL_TEXT.get(type_name, ()):
            candidates.append((sid_dir / filename).relative_to(root).as_posix())

        seen: set[str] = set()
        for candidate_index, raw_candidate in enumerate(candidates):
            key = str(raw_candidate)
            if key in seen:
                continue
            seen.add(key)
            is_explicit = candidate_index == 0 and raw_text_path is not None
            resolved, rel_text = _resolve_text_path(root, raw_candidate)
            if resolved is None:
                if is_explicit:
                    errors.append(
                        _error_record(
                            source_id,
                            rel_path,
                            "text_unreadable",
                            f"索引 text_path 越出项目目录或不合法: {raw_candidate}",
                        )
                    )
                continue
            if not resolved.is_file():
                if is_explicit:
                    errors.append(
                        _error_record(
                            source_id,
                            rel_path,
                            "text_unreadable",
                            f"索引 text_path 指向的文本文件不存在: {rel_text}",
                        )
                    )
                continue
            try:
                text = _read_segment_text(resolved)
            except OSError as exc:
                errors.append(
                    _error_record(
                        source_id,
                        rel_path,
                        "text_unreadable",
                        f"文本文件读取失败: {exc}",
                    )
                )
                continue
            if not text.strip():
                continue
            segments.append(
                {
                    "page": single_page,
                    "text_path": str(raw_candidate).replace("\\", "/")
                    if is_explicit
                    else rel_text,
                    "text": text,
                    "ocr": single_ocr,
                }
            )
            break

    ocr_pages: list[int] = []
    raw_ocr_pages = entry.get("ocr_pages")
    if isinstance(raw_ocr_pages, list):
        for value in raw_ocr_pages:
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                ocr_pages.append(value)
    if not ocr_pages:
        ocr_pages = sorted({s["page"] for s in segments if s["ocr"]})
    else:
        ocr_pages = sorted(set(ocr_pages))
    return segments, ocr_pages, errors


def _fallback_page_count(entry: dict, segments: list[dict]) -> int | None:
    page_count = _coerce_positive_int(entry.get("page_count"))
    if page_count is not None:
        return page_count
    pages_raw = entry.get("pages")
    if isinstance(pages_raw, list) and pages_raw:
        valid = [
            p["page"]
            for p in pages_raw
            if isinstance(p, dict)
            and isinstance(p.get("page"), int)
            and not isinstance(p.get("page"), bool)
        ]
        if valid:
            return max(valid)
    if segments:
        return max(s["page"] for s in segments)
    return None


def extract_addendum_candidates(
    project_dir: Path,
    write_report: bool = True,
) -> dict:
    """识别补遗/答疑候选来源并返回报告（可选写入 analysis/addendum-sources.json）。

    命中规则：索引源的路径/文件名，或首段文本（分页源为第一段有文本页、
    单文件源为文档开头，均截取前 FIRST_TEXT_CHARS 字符），命中
    ADDENDUM_KEYWORDS 至少一个即候选。扫描/无文本页源仅在路径命中时
    列候选，标 text_unavailable=true、needs_ocr=true。
    """
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="extract-addendum-candidates"):
        index_path = root / "analysis" / "index.json"
        if not index_path.is_file():
            raise AddendumExtractError(
                "index_missing",
                f"缺少资料索引 {index_path}，请先运行 ingest 生成索引后再识别补遗候选",
                {"index_path": str(index_path)},
            )
        try:
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise AddendumExtractError(
                "index_invalid",
                f"资料索引无法读取: {exc}",
                {"index_path": str(index_path), "error": str(exc)},
            ) from exc
        index_sources = index_data.get("sources") if isinstance(index_data, dict) else None
        if not isinstance(index_sources, list):
            raise AddendumExtractError(
                "index_invalid",
                "资料索引缺少 sources 数组，请重新运行 ingest",
                {"index_path": str(index_path)},
            )

        def sort_key(entry: object) -> tuple[str, str]:
            if isinstance(entry, dict):
                return (
                    str(entry.get("path") or "").replace("\\", "/"),
                    str(entry.get("source_id") or ""),
                )
            return ("", "")

        candidates: list[dict] = []
        errors: list[dict] = []

        for entry in sorted(index_sources, key=sort_key):
            if not isinstance(entry, dict):
                errors.append(
                    _error_record("", "", "source_invalid", "索引 sources 条目不是对象，跳过该源")
                )
                continue
            raw_source_id = entry.get("source_id")
            raw_path = entry.get("path")
            raw_type = entry.get("type")
            if not (
                isinstance(raw_source_id, str)
                and raw_source_id.strip()
                and isinstance(raw_path, str)
                and raw_path.strip()
                and isinstance(raw_type, str)
                and raw_type.strip()
            ):
                errors.append(
                    _error_record(
                        str(raw_source_id or ""),
                        str(raw_path or "").replace("\\", "/"),
                        "source_fields_missing",
                        "来源缺少 source_id/path/type 必填字段，跳过该源",
                    )
                )
                continue

            source_id = raw_source_id.strip()
            rel_path = raw_path.strip().replace("\\", "/")
            type_name = raw_type.strip().lower()

            if type_name not in ELIGIBLE_TYPES and not (
                entry.get("pages") or entry.get("text_path")
            ):
                # 不在处理域内且无可读文本引用：只计入 indexed_sources。
                continue

            segments, ocr_pages, source_errors = _collect_segments(
                root, entry, source_id, rel_path, type_name
            )
            errors.extend(source_errors)

            filename_terms = [t for t in ADDENDUM_KEYWORDS if t in rel_path]
            first_text = segments[0]["text"] if segments else ""
            scan_text = first_text[:FIRST_TEXT_CHARS]
            text_terms = [t for t in ADDENDUM_KEYWORDS if t in scan_text]
            matched_set = set(filename_terms) | set(text_terms)
            if not matched_set:
                continue
            matched_terms = [t for t in ADDENDUM_KEYWORDS if t in matched_set]

            match_locations: list[str] = []
            if filename_terms:
                match_locations.append("filename")
            if text_terms:
                match_locations.append("text")

            has_text = bool(segments)
            text_chars = _coerce_positive_int(entry.get("text_chars"))
            if text_chars is None:
                text_chars = sum(len(s["text"]) for s in segments)
            raw_sha = entry.get("sha256")

            candidates.append(
                {
                    "source_id": source_id,
                    "path": rel_path,
                    "type": type_name,
                    "sha256": raw_sha if isinstance(raw_sha, str) else "",
                    "page_count": _fallback_page_count(entry, segments),
                    "text_chars": text_chars,
                    "matched_terms": matched_terms,
                    "match_locations": match_locations,
                    "evidence_pages": [
                        {"page": s["page"], "text_path": s["text_path"]}
                        for s in segments
                    ],
                    "first_page_excerpt": first_text.strip()[:EXCERPT_CHARS]
                    if has_text
                    else "",
                    "ocr_pages": ocr_pages,
                    "text_unavailable": not has_text,
                    "needs_ocr": not has_text,
                    "status": "candidate",
                    "needs_review": True,
                    "note": NOTE,
                }
            )

        candidates.sort(key=lambda c: (c["path"], c["source_id"]))
        summary = {
            "indexed_sources": len(index_sources),
            "candidates": len(candidates),
            "text_unavailable": sum(
                1 for c in candidates if c["text_unavailable"]
            ),
            "errors": len(errors),
        }
        report = {
            "generated_at": utc_now(),
            "summary": summary,
            "sources": candidates,
            "errors": errors,
            "not_implemented": list(NOT_IMPLEMENTED),
        }

        if write_report:
            report_path = root / "analysis" / "addendum-sources.json"
            report_path.parent.mkdir(parents=True, exist_ok=True)
            # 清理旧报告，避免失败/旧候选残留被误当本次结果（原子写入替换）。
            try:
                if report_path.is_file() or report_path.is_symlink():
                    report_path.unlink()
            except OSError:
                pass
            atomic_write_json(report_path, report)
        return report
