"""文字型技术标构建：配置 + 章节 → Typst → PDF。

v4.3 最小纵向闭环：
- 读取 data/document_config.json（Style profile）
- 章节支持 .typ 与受限 Markdown 转换
- 复制模板到项目，生成 main.typ，Typst 直接编译 PDF
- 校验页数、页面尺寸、可检索文本、字体可用性与页数上限
- 明标/暗标通过公开数据投影与页眉/封面字段控制
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    safe_project_path,
    save_state,
    utc_now,
)

DEFAULTS = {
    "subtitle": "",
    "tenderer": "",
    "date": "",
    "bid_mode": "bright",
    "strict_format": False,
    "paper": "a4",
    "landscape": False,
    "margin_x_cm": 2.5,
    "margin_y_cm": 2.5,
    "font_body": "SimSun",
    "font_heading": "SimHei",
    "font_size_pt": 10.5,
    "line_spacing": 1.55,
    "first_line_indent_em": 2,
    "header_text": "",
    "page_numbering": "1",
    "max_pages": None,
}


class DocumentBuildError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_config(root: Path, defaults: dict) -> dict:
    path = root / "data" / "document_config.json"
    if not path.is_file():
        raise DocumentBuildError(
            "config_missing", "缺少 data/document_config.json"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DocumentBuildError("config_invalid_json", f"配置解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise DocumentBuildError("config_invalid", "配置必须是对象")
    profile = {}
    profile_name = str(data.get("style_profile") or "").strip()
    if profile_name:
        profile_path = (
            _repo_root() / "templates" / "document" / "profiles" / f"{profile_name}.json"
        )
        if not profile_path.is_file():
            profile_path = root / "data" / "style_profiles" / f"{profile_name}.json"
        if not profile_path.is_file():
            raise DocumentBuildError(
                "style_profile_missing", f"样式 profile 不存在: {profile_name}"
            )
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
    config = {**defaults, **profile, **data}
    errors = validate_document(config, "document_config")
    if errors:
        raise DocumentBuildError(
            "config_schema", "配置未通过 schema 校验", {"errors": errors}
        )
    return config


def _font_check(fonts: tuple[str, ...]) -> list[str]:
    typst = shutil.which("typst")
    if not typst:
        raise DocumentBuildError("typst_missing", "未找到 typst")
    proc = subprocess.run(
        [typst, "fonts"], capture_output=True, text=True, timeout=60
    )
    if proc.returncode != 0:
        return list(fonts)
    available = proc.stdout or ""
    return [font for font in fonts if font not in available]


def _markdown_to_typst(text: str, filename: str) -> tuple[str, list[str]]:
    warnings: list[str] = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            warnings.append(f"{filename}: 代码块未转换，已按普通文本保留")
            out.append("```")
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            warnings.append(f"{filename}: Markdown 表格未结构化转换，请改用 .typ 章节")
            out.append(line)
            continue
        if re.match(r"^!\[", stripped):
            warnings.append(f"{filename}: Markdown 图片语法未转换，请改用 .typ 或资产引用")
            out.append(line)
            continue
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if match:
            level = len(match.group(1))
            if level <= 3:
                out.append("=" * level + " " + match.group(2).strip())
            else:
                warnings.append(f"{filename}: 超过三级的标题按三级处理")
                out.append("=== " + match.group(2).strip())
            continue
        match = re.match(r"^\s{0,3}[-*]\s+(.*)$", line)
        if match:
            out.append("- " + match.group(1).strip())
            continue
        match = re.match(r"^\s{0,3}\d+\.\s+(.*)$", line)
        if match:
            out.append("+ " + match.group(1).strip())
            continue
        line = re.sub(r"\*\*(.+?)\*\*", r"*\1*", line)
        out.append(line)
    return "\n".join(out), warnings


def _prepare_chapters(
    root: Path, config: dict, out_dir: Path
) -> tuple[list[str], list[str]]:
    chapters_dir = out_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    includes: list[str] = []
    warnings: list[str] = []
    for index, chapter in enumerate(config["chapters"], 1):
        rel = str(chapter.get("path") or "")
        source = safe_project_path(root, rel)
        if not source.is_file():
            raise DocumentBuildError(
                "chapter_missing", f"章节文件不存在: {rel}"
            )
        suffix = source.suffix.lower()
        name = str(chapter.get("id") or f"{index:02d}")
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-") or f"{index:02d}"
        target = chapters_dir / f"{index:02d}-{safe_name}.typ"
        if suffix == ".typ":
            target.write_text(
                source.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
            )
        elif suffix in (".md", ".markdown"):
            converted, chapter_warnings = _markdown_to_typst(
                source.read_text(encoding="utf-8"), rel
            )
            target.write_text(converted, encoding="utf-8", newline="\n")
            warnings.extend(chapter_warnings)
        else:
            raise DocumentBuildError(
                "chapter_unsupported", f"不支持的章节格式: {rel}"
            )
        includes.append(f'#include "chapters/{target.name}"')
    return includes, warnings


def build_document(
    project_dir: Path, compile_pdf: bool = True
) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="build-document"):
        state = load_state(root)
        config = _load_config(root, DEFAULTS)
        if not config.get("date"):
            config["date"] = str(state.get("created_at") or "")[:10]
        out_dir = root / "typesetting" / "document"
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale in (
            out_dir / "main.typ",
            out_dir / "base.typ",
            out_dir / "document.json",
            root / "build" / "document" / "main.pdf",
        ):
            if stale.exists():
                stale.unlink()
        if (out_dir / "chapters").exists():
            shutil.rmtree(out_dir / "chapters")
        includes, warnings = _prepare_chapters(root, config, out_dir)

        template = _repo_root() / "templates" / "document" / "base.typ"
        if not template.is_file():
            raise DocumentBuildError("template_missing", "缺少文字型模板 base.typ")
        shutil.copyfile(template, out_dir / "base.typ")
        components = _repo_root() / "templates" / "document" / "components.typ"
        if components.is_file():
            shutil.copyfile(components, out_dir / "components.typ")
        atomic_write_json(out_dir / "document.json", config)
        anonymous = config.get("bid_mode") == "anonymous"
        main = [
            "#let config = json(\"document.json\")",
            "#import \"base.typ\": tb-document",
            "#show: tb-document.with(",
            "  title: config.title,",
            "  subtitle: config.subtitle,",
            "  tenderer: config.tenderer,",
            "  date: config.date,",
            "  anonymous: config.bid_mode == \"anonymous\",",
            "  strict-format: config.strict_format,",
            "  header-text: config.header_text,",
            "  page-numbering: config.page_numbering,",
            "  paper: config.paper,",
            "  landscape: config.landscape,",
            "  font-body: config.font_body,",
            "  font-heading: config.font_heading,",
            "  font-size: config.font_size_pt,",
            "  line-spacing: config.line_spacing,",
            "  first-indent: config.first_line_indent_em,",
            "  margin-x: config.margin_x_cm,",
            "  margin-y: config.margin_y_cm,",
            ")",
            "",
            *[
                line
                for chapter, include in zip(config["chapters"], includes)
                for line in (
                    '#metadata((chapter_id: '
                    + json.dumps(str(chapter.get("id") or ""), ensure_ascii=False)
                    + ', title: '
                    + json.dumps(str(chapter.get("title") or ""), ensure_ascii=False)
                    + "))",
                    include,
                )
            ],
            "",
        ]
        (out_dir / "main.typ").write_text(
            "\n".join(main), encoding="utf-8", newline="\n"
        )

        missing_fonts = _font_check(
            (str(config["font_body"]), str(config["font_heading"]))
        )
        if missing_fonts:
            warnings.append("缺少字体: " + ", ".join(missing_fonts))

        pdf_path = root / "build" / "document" / "main.pdf"
        pages = None
        size = None
        text_chars = 0
        page_texts: list[str] = []
        if compile_pdf:
            typst = shutil.which("typst")
            if not typst:
                raise DocumentBuildError("typst_missing", "未找到 typst")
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
                timeout=180,
            )
            if proc.returncode != 0:
                raise DocumentBuildError(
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
            text_chars = len(
                "\n".join((p.extract_text() or "") for p in reader.pages)
            )

        issues: list[dict] = []
        metadata_pages: list[dict] = []
        if compile_pdf:
            typst_exe = shutil.which("typst")
            if typst_exe:
                expression = (
                    "query(metadata).map(it => "
                    "(value: it.value, page: it.location().page()))"
                )
                proc_eval = subprocess.run(
                    [
                        typst_exe,
                        "eval",
                        expression,
                        "--format",
                        "json",
                        "--in",
                        str(out_dir / "main.typ"),
                    ],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                if proc_eval.returncode == 0:
                    try:
                        raw = json.loads(proc_eval.stdout)
                        metadata_pages = [r for r in raw if isinstance(r, dict)]
                    except json.JSONDecodeError:
                        metadata_pages = []
        chapter_pages: dict[str, int] = {}
        block_pages: dict[str, int] = {}
        for record in metadata_pages:
            value = record.get("value") or {}
            page = record.get("page")
            if not isinstance(page, int):
                continue
            if value.get("chapter_id"):
                chapter_pages[str(value["chapter_id"])] = page
            if value.get("block_id"):
                block_pages[str(value["block_id"])] = page

        page_index = []
        for chapter in config["chapters"]:
            title = str(chapter.get("title") or "").strip()
            if not title:
                continue
            normalized = re.sub(r"\s+", "", title)
            start = chapter_pages.get(str(chapter.get("id") or ""))
            if start is None:
                for page_number, text in enumerate(page_texts, 1):
                    flat = re.sub(r"\s+", "", text)
                    if "目录" in flat:
                        continue
                    if normalized and normalized in flat:
                        start = page_number
                        break
            page_index.append(
                {
                    "chapter_id": chapter.get("id"),
                    "title": title,
                    "start_page": start,
                }
            )
            if page_texts and start is None:
                issues.append(
                    {
                        "code": "chapter_page_not_found",
                        "severity": "warning",
                        "chapter_id": chapter.get("id"),
                        "title": title,
                        "message": f"章节标题未在 PDF 中找到: {title}",
                    }
                )

        if missing_fonts:
            issues.append(
                {
                    "code": "font_missing",
                    "severity": "error",
                    "fonts": missing_fonts,
                    "message": "招标/模板字体未安装，可能出现静默回退",
                }
            )
        if warnings:
            issues.append(
                {
                    "code": "conversion_warnings",
                    "severity": "warning",
                    "messages": warnings,
                    "message": "章节或字体存在非阻塞警告",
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
                    "message": "PDF 无可检索文本，可能字体或内容异常",
                }
            )
        blockers = any(i["severity"] == "error" for i in issues)

        block_index = [
            {"block_id": block_id, "page": page}
            for block_id, page in sorted(block_pages.items())
        ]
        report = {
            "generated_at": utc_now(),
            "mode": "document",
            "pdf": str(pdf_path.relative_to(root)).replace("\\", "/") if compile_pdf else None,
            "main_typ": "typesetting/document/main.typ",
            "pages": pages,
            "page_size_pt": size,
            "text_chars": text_chars,
            "anonymous": anonymous,
            "font_body": config["font_body"],
            "font_heading": config["font_heading"],
            "warnings": warnings,
            "page_index": page_index,
            "block_page_index": block_index,
            "issues": issues,
            "blockers": blockers,
        }
        atomic_write_json(root / "build" / "document" / "report.json", report)
        atomic_write_json(root / "build" / "document" / "page-index.json", page_index)
        block_index = [
            {"block_id": block_id, "page": page}
            for block_id, page in sorted(block_pages.items())
        ]
        atomic_write_json(
            root / "build" / "document" / "block-page-index.json", block_index
        )

        stage = state.setdefault("stages", {}).setdefault(
            "typesetting",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["artifacts"] = [
            {"artifact_id": "document-main", "path": "typesetting/document/main.typ"},
            {"artifact_id": "document-report", "path": "build/document/report.json"},
            {"artifact_id": "document-page-index", "path": "build/document/page-index.json"},
            {"artifact_id": "document-block-page-index", "path": "build/document/block-page-index.json"},
        ]
        if compile_pdf:
            stage["artifacts"].append(
                {"artifact_id": "document-pdf", "path": "build/document/main.pdf"}
            )
        save_state(root, state)
        return report
