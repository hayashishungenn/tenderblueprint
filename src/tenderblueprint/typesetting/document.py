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
from html import unescape as _html_unescape
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from ..resources import resource_root
from ..schema import validate_document
from ..workflow.state import (
    ProjectError,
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
    "max_heading_level": 6,
}


class DocumentBuildError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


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
            resource_root("templates") / "document" / "profiles" / f"{profile_name}.json"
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


# ---------------------------------------------------------------------------
# Markdown -> Typst（T05/A05）
#
# 支持域（函数内逐项硬编码，超出显式报错，不静默降级）：
# - ATX 标题 1-6 级（受 max_heading_level 配置限制，超限报错）
# - 段落、嵌套有序/无序列表、任务列表（勾选标记转为文本，结构不丢失）
# - 基础管道表格（表头 + 分隔行 + 数据行；列数不一致、合并单元格、续表报错）
# - 行内：**粗**、__粗__、*斜*、_斜_、`代码`、[文字](链接)、删除线 ~~x~~
# - 本地图片 !\[题注\](路径)：仅项目目录内相对路径，支持 alt 题注
# - 围栏代码块 ``` / ~~~：未闭合报错，内容按 Typst raw 块输出
# 不支持（抛 DocumentBuildError）：
# - 远程图片/链接外链图片、data URI、路径逃逸、绝对路径图片
# - HTML 标签/块、引用块 >、Setext 标题、水平线、脚注、定义列表
# - 合并单元格（colspan/rowspan 标记或列数漂移）、跨页续表标记
# - 未闭合的代码块/行内代码/粗斜体/链接、裸露的 Typst 注入字符序列
# 正文文本中的 # $ @ * _ ` [ ] \ < > 等一律转义，禁止 Markdown 内容注入 Typst。
# ---------------------------------------------------------------------------

_MD_IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]*)\)\s*$")
_MD_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_MD_UL_RE = re.compile(r"^([ \t]*)([-*+])\s+(?:\[(?: |x|X)\]\s+)?(.*)$")
_MD_OL_RE = re.compile(r"^([ \t]*)(\d+)[.)]\s+(.*)$")
_MD_FENCE_RE = re.compile(r"^ {0,3}(```+|~~~+)(.*)$")
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_MD_HTML_BLOCK_RE = re.compile(r"^ {0,3}<[A-Za-z/!]")
_MD_UNSUPPORTED_BLOCKS = (
    (re.compile(r"^ {0,3}>\s?"), "引用块"),
    (re.compile(r"^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$"), "水平线"),
    (re.compile(r"^ {0,3}\[\^"), "脚注"),
)


def _md_escape(text: str) -> str:
    """将普通文本转义为 Typst markup：先处理反斜杠，再处理其余特殊字符。"""
    text = text.replace("\\", r"\\")
    for ch in "#$@*_`[]<>":
        text = text.replace(ch, "\\" + ch)
    # 行首字符需避免被 Typst 解析为列表/编号/标题标记
    if text[:1] in ("-", "+", "=", "/"):
        text = "\\" + text
    return text


def _md_unescape_entity(text: str) -> str:
    return _html_unescape(text)


def _md_inline(text: str, filename: str, lineno: int) -> str:
    """转换一行行内 Markdown；无法安全转换时抛 DocumentBuildError。"""
    # --- 先处理图片/链接/代码，避免被普通转义破坏 ---
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        # 行内代码 `code` 或 ``code``
        if ch == "`":
            j = 1
            while i + j < n and text[i + j] == "`":
                j += 1
            ticks = "`" * j
            end = text.find(ticks, i + j)
            if end < 0:
                raise DocumentBuildError(
                    "markdown_unclosed_inline_code",
                    f"{filename}:{lineno}: 行内代码未闭合",
                    {"file": filename, "line": lineno},
                )
            code = text[i + j : end]
            out.append("`" + code.replace("\\", "\\\\") + "`")
            i = end + j
            continue
        # 图片 ![alt](src)（仅允许整行图片由块层处理；行内图片报错）
        if text.startswith("![", i):
            raise DocumentBuildError(
                "markdown_inline_image_unsupported",
                f"{filename}:{lineno}: 行内图片不支持，请将图片单独成段并提供本地相对路径",
                {"file": filename, "line": lineno},
            )
        # 链接 [text](url)
        if ch == "[":
            m = re.match(r"\[([^\]]*)\]\(([^)]*)\)", text[i:])
            if m:
                label, url = m.group(1), m.group(2).strip()
                if not url:
                    raise DocumentBuildError(
                        "markdown_link_missing_url",
                        f"{filename}:{lineno}: 链接缺少 URL",
                        {"file": filename, "line": lineno},
                    )
                if url.lower().startswith(("javascript:", "vbscript:", "data:")):
                    raise DocumentBuildError(
                        "markdown_unsafe_link",
                        f"{filename}:{lineno}: 不允许不安全链接协议: {url[:40]}",
                        {"file": filename, "line": lineno},
                    )
                out.append(
                    '#link("' + url.replace("\\", "\\\\").replace('"', '\\"')
                    + '")[' + _md_inline_plain(label, filename, lineno) + "]"
                )
                i += m.end()
                continue
            raise DocumentBuildError(
                "markdown_unclosed_link",
                f"{filename}:{lineno}: 链接未闭合或缺少 (url)",
                {"file": filename, "line": lineno},
            )
        # 粗体 **x** / __x__
        if text.startswith(("**", "__"), i):
            marker = text[i : i + 2]
            end = text.find(marker, i + 2)
            if end < 0 or end == i + 2:
                raise DocumentBuildError(
                    "markdown_unclosed_bold",
                    f"{filename}:{lineno}: 粗体标记未闭合",
                    {"file": filename, "line": lineno},
                )
            out.append("*" + _md_inline_plain(text[i + 2 : end], filename, lineno) + "*")
            i = end + 2
            continue
        # 删除线 ~~x~~：Typst 无原生删除线，转为普通文本并显式报错（宁缺毋滥）
        if text.startswith("~~", i):
            raise DocumentBuildError(
                "markdown_strikethrough_unsupported",
                f"{filename}:{lineno}: 删除线 ~~ 不支持，请改用 .typ 章节",
                {"file": filename, "line": lineno},
            )
        # 斜体 *x* / _x_：仅在前边界成立时识别，避免 AHU_01、2*3 被误判
        if ch in ("*", "_"):
            boundary = i == 0 or text[i - 1].isspace() or text[i - 1] in "([（"
            next_ok = i + 1 < n and not text[i + 1].isspace()
            if boundary and next_ok:
                end = text.find(ch, i + 1)
                if end < 0 or end == i + 1:
                    raise DocumentBuildError(
                        "markdown_unclosed_italic",
                        f"{filename}:{lineno}: 斜体标记未闭合",
                        {"file": filename, "line": lineno},
                    )
                out.append(
                    "_" + _md_inline_plain(text[i + 1 : end], filename, lineno) + "_"
                )
                i = end + 1
                continue
            out.append(_md_escape_char(ch))
            i += 1
            continue
        # HTML 内联标签：不支持
        if ch == "<":
            m = re.match(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^>]*)?/?>", text[i:])
            if m:
                raise DocumentBuildError(
                    "markdown_html_unsupported",
                    f"{filename}:{lineno}: HTML 标签不支持（{m.group(0)[:40]}），请改用 .typ 章节",
                    {"file": filename, "line": lineno},
                )
            out.append("\\<")
            i += 1
            continue
        # 普通字符逐个转义（Typst 注入字符全部按文本）
        out.append(_md_escape_char(ch))
        i += 1
    return "".join(out)


def _md_escape_char(ch: str) -> str:
    if ch in "\\#$@*_`[]<>":
        return "\\" + ch
    return ch


def _md_inline_plain(text: str, filename: str, lineno: int) -> str:
    """粗/斜体内部纯文本：只转义 Typst 特殊字符，不再递归解析标记。"""
    return "".join(_md_escape_char(c) for c in text)


def _md_strip_inline(text: str) -> str:
    """对账用：剥离行内标记得到可比对纯文本。"""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(`+)(.+?)\1", r"\2", text)
    text = re.sub(r"(\*|_)(.+?)\1", r"\2", text)
    return _html_unescape(text).strip()


def _md_count(text: str, filename: str) -> dict:
    """统计源 Markdown 的结构数量（标题/列表项/表格/图片），供构建后对账。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    counts = {"headings": 0, "list_items": 0, "tables": 0, "images": 0}
    in_fence = False
    fence_marker = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        fence = _MD_FENCE_RE.match(line)
        if fence and (not in_fence or fence.group(1)[0] == fence_marker[0]):
            in_fence = not in_fence
            fence_marker = fence.group(1) if in_fence else ""
            i += 1
            continue
        if in_fence:
            i += 1
            continue
        if _MD_HEADING_RE.match(line):
            counts["headings"] += 1
        if _MD_UL_RE.match(line) or _MD_OL_RE.match(line):
            counts["list_items"] += 1
        if re.match(r"^!\[[^\]]*\]\([^)]*\)", stripped):
            counts["images"] += 1
        if _is_table_header(lines, i):
            counts["tables"] += 1
        i += 1
    return counts


def _reconcile_markdown(
    expected: dict[str, int], chapters_dir: Path | None
) -> dict:
    actual = {"headings": 0, "list_items": 0, "tables": 0, "images": 0}
    if not any(int(value) for value in expected.values()):
        return {"expected": expected, "actual": actual, "mismatches": []}
    if chapters_dir is not None and chapters_dir.is_dir():
        for path in sorted(chapters_dir.glob("*.typ")):
            in_fence = False
            fence_char = ""
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped.startswith(("```", "~~~")):
                    marker = stripped[:3]
                    if not in_fence:
                        in_fence = True
                        fence_char = marker[0]
                    elif marker[0] == fence_char:
                        in_fence = False
                    continue
                if in_fence:
                    continue
                if re.match(r"^=+\s", line):
                    actual["headings"] += 1
                if re.match(r"^\s*(?:-|\+)\s", line):
                    actual["list_items"] += 1
                if "#table(" in line:
                    actual["tables"] += 1
                if "#figure(image(" in line or "#image(" in line:
                    actual["images"] += 1
    mismatches = []
    for key in actual:
        if int(expected.get(key, 0)) != actual[key]:
            mismatches.append(
                f"{key}: 源 {int(expected.get(key, 0))} / 生成 {actual[key]}"
            )
    return {"expected": expected, "actual": actual, "mismatches": mismatches}


def _is_table_header(lines: list[str], idx: int) -> bool:
    if idx + 1 >= len(lines):
        return False
    head, sep = lines[idx].strip(), lines[idx + 1].strip()
    if "|" not in head or "|" not in sep:
        return False
    if not re.fullmatch(r"\|?[\s:|-]+\|?", sep):
        return False
    return "-" in sep


def _split_pipe_row(line: str) -> list[str]:
    parts = line.strip().split("|")
    if parts and parts[0].strip() == "":
        parts = parts[1:]
    if parts and parts[-1].strip() == "":
        parts = parts[:-1]
    return [p.strip() for p in parts]


def _md_image_block(
    alt: str,
    src: str,
    filename: str,
    lineno: int,
    root: Path | None,
    source_dir: Path | None,
    out_dir: Path | None,
) -> str:
    """校验并转换整行图片：仅项目目录内本地相对路径，支持 alt 题注。"""
    src = src.strip()
    if not src:
        raise DocumentBuildError(
            "markdown_image_missing_src",
            f"{filename}:{lineno}: 图片缺少路径",
            {"file": filename, "line": lineno},
        )
    lowered = src.lower()
    if lowered.startswith(("http://", "https://", "//")):
        raise DocumentBuildError(
            "markdown_image_remote_unsupported",
            f"{filename}:{lineno}: 远程图片不支持（仅允许项目目录内本地图片）: {src[:80]}",
            {"file": filename, "line": lineno},
        )
    if lowered.startswith("data:"):
        raise DocumentBuildError(
            "markdown_image_data_uri_unsupported",
            f"{filename}:{lineno}: data URI 图片不支持",
            {"file": filename, "line": lineno},
        )
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", src):
        raise DocumentBuildError(
            "markdown_image_unsafe_scheme",
            f"{filename}:{lineno}: 图片路径含不允许的 scheme: {src[:80]}",
            {"file": filename, "line": lineno},
        )
    decoded = unquote(src)
    pure = PurePosixPath(decoded.replace("\\", "/"))
    if pure.is_absolute() or (len(decoded) > 1 and decoded[1] == ":"):
        raise DocumentBuildError(
            "markdown_image_path_escape",
            f"{filename}:{lineno}: 图片绝对路径不支持（仅允许项目内相对路径）: {src[:80]}",
            {"file": filename, "line": lineno},
        )
    if root is None or source_dir is None or out_dir is None:
        raise DocumentBuildError(
            "markdown_image_context_missing",
            f"{filename}:{lineno}: Markdown 图片缺少项目根目录上下文，无法安全校验路径",
            {"file": filename, "line": lineno},
        )
    # 以源文件所在目录为基准解析，再强制限制在项目根内
    try:
        resolved = (source_dir / decoded).resolve()
        resolved.relative_to(root)
    except (ValueError, RuntimeError) as exc:
        raise DocumentBuildError(
            "markdown_image_path_escape",
            f"{filename}:{lineno}: 图片路径越出项目目录: {src[:80]}",
            {"file": filename, "line": lineno},
        ) from exc
    if resolved.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"):
        raise DocumentBuildError(
            "markdown_image_unsupported_format",
            f"{filename}:{lineno}: 不支持的图片格式（仅 png/jpg/jpeg/gif/svg/webp）: {resolved.suffix}",
            {"file": filename, "line": lineno},
        )
    if not resolved.is_file():
        raise DocumentBuildError(
            "markdown_image_missing",
            f"{filename}:{lineno}: 图片文件不存在: {src}",
            {"file": filename, "line": lineno},
        )
    caption = _md_inline(alt, filename, lineno) if alt.strip() else ""
    # Typst 按包含文件所在目录解析相对路径：从生成章节目录relpath到原图
    import os as _os

    typ_path = Path(_os.path.relpath(resolved, out_dir)).as_posix()
    typ_path = typ_path.replace('"', '\\"')
    if caption:
        return f'#figure(image("{typ_path}"), caption: [{caption}])'
    return f'#image("{typ_path}")'


def _indent_level(indent: str) -> int:
    # Tab 按 4 空格展开，与常见 Markdown 渲染一致
    expanded = indent.expandtabs(4)
    return len(expanded) // 2


def _markdown_to_typst(
    text: str,
    filename: str,
    *,
    root: Path | None = None,
    source_dir: Path | None = None,
    chapters_out_dir: Path | None = None,
    max_heading_level: int = 6,
) -> tuple[str, list[str]]:
    """将受限 Markdown 转为 Typst。

    超出支持范围的语法抛 DocumentBuildError（code 以 markdown_ 开头），
    不返回 warning 后继续。返回的 warnings 仅保留字体等非内容性提示位兼容。
    """
    if max_heading_level < 1 or max_heading_level > 6:
        raise DocumentBuildError(
            "markdown_heading_level_invalid",
            f"max_heading_level 必须为 1-6，当前为 {max_heading_level}",
            {"file": filename},
        )
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        lineno = i + 1
        stripped = line.strip()
        if not stripped:
            out.append("")
            i += 1
            continue
        # 围栏代码块
        fence = _MD_FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            lang = fence.group(2).strip()
            body: list[str] = []
            i += 1
            closed = False
            while i < n:
                closing = _MD_FENCE_RE.match(lines[i])
                if closing and closing.group(1)[0] == marker[0] and len(closing.group(1)) >= len(marker):
                    closed = True
                    i += 1
                    break
                body.append(lines[i])
                i += 1
            if not closed:
                raise DocumentBuildError(
                    "markdown_unclosed_code_block",
                    f"{filename}:{lineno}: 代码块未闭合（{marker}）",
                    {"file": filename, "line": lineno},
                )
            code = "\n".join(body).replace("\\", "\\\\").replace("`", "\\`")
            out.append("```" + (lang if re.fullmatch(r"[A-Za-z0-9_+-]*", lang) else "") + "\n" + code + "\n```")
            continue
        # 纯图片行
        img = _MD_IMAGE_RE.match(stripped)
        if img:
            out.append(
                _md_image_block(
                    img.group(1), img.group(2), filename, lineno,
                    root, source_dir, chapters_out_dir,
                )
            )
            out.append("")
            i += 1
            continue
        if stripped.startswith("!["):
            raise DocumentBuildError(
                "markdown_image_syntax_invalid",
                f"{filename}:{lineno}: 图片语法不完整（应为独立一行的 ![题注](路径））",
                {"file": filename, "line": lineno},
            )
        # 管道表格：表头 + 分隔行 + 数据行
        if "|" in line and _is_table_header(lines, i):
            header_cells = _split_pipe_row(line)
            ncol = len(header_cells)
            if ncol == 0:
                raise DocumentBuildError(
                    "markdown_table_empty",
                    f"{filename}:{lineno}: 表格无列",
                    {"file": filename, "line": lineno},
                )
            # 合并单元格/续表标记：表头单元格含 colspan/rowspan 或单元格以 <colspan 开头
            for cell in header_cells:
                if re.search(r"colspan|rowspan", cell, re.I):
                    raise DocumentBuildError(
                        "markdown_table_merged_unsupported",
                        f"{filename}:{lineno}: 合并单元格不支持（基础管道表格无合并语义），请改用 .typ 章节",
                        {"file": filename, "line": lineno},
                    )
            sep_cells = _split_pipe_row(lines[i + 1])
            if len(sep_cells) != ncol:
                raise DocumentBuildError(
                    "markdown_table_column_mismatch",
                    f"{filename}:{lineno + 1}: 表格分隔行列数（{len(sep_cells)}）与表头（{ncol}）不一致，疑似合并/续表，不支持",
                    {"file": filename, "line": lineno + 1},
                )
            aligns = []
            for cell in sep_cells:
                c = cell.strip()
                if c.startswith(":") and c.endswith(":"):
                    aligns.append("center")
                elif c.endswith(":"):
                    aligns.append("right")
                else:
                    aligns.append("left")
            rows: list[list[str]] = [header_cells]
            i += 2
            while i < n:
                row_line = lines[i]
                if not row_line.strip() or "|" not in row_line:
                    break
                if _MD_HEADING_RE.match(row_line) or _MD_FENCE_RE.match(row_line) or _MD_IMAGE_RE.match(row_line.strip()):
                    break
                cells = _split_pipe_row(row_line)
                if len(cells) != ncol:
                    raise DocumentBuildError(
                        "markdown_table_column_mismatch",
                        f"{filename}:{i + 1}: 表格行列数（{len(cells)}）与表头（{ncol}）不一致，合并单元格/续行不支持",
                        {"file": filename, "line": i + 1},
                    )
                for cell in cells:
                    if re.search(r"colspan|rowspan", cell, re.I):
                        raise DocumentBuildError(
                            "markdown_table_merged_unsupported",
                            f"{filename}:{i + 1}: 合并单元格不支持，请改用 .typ 章节",
                            {"file": filename, "line": i + 1},
                        )
                rows.append(cells)
                i += 1
            cols = ", ".join("align(left)[1fr]" if a == "left" else f"align({a})[1fr]" for a in aligns)
            # Typst table 列宽：用 (1fr, ...) 仅表达列数，对齐交给单元格内容标记的默认左对齐
            col_spec = "(" + ", ".join("1fr" for _ in aligns) + ("," if len(aligns) == 1 else "") + ")"
            head = ", ".join("[" + _md_inline(c, filename, lineno) + "]" for c in rows[0])
            body_rows = []
            for r_idx, row in enumerate(rows[1:], 2):
                body_rows.append(", ".join("[" + _md_inline(c, filename, lineno + r_idx - 1) + "]" for c in row))
            parts = [f"table.header({head})"] + body_rows
            out.append(f"#table(columns: {col_spec}, " + ", ".join(parts) + ")")
            out.append("")
            continue
        if "|" in stripped and stripped.startswith("|"):
            # 以 | 开头但不是合法表格（无分隔行）：显式报错而非原样输出
            raise DocumentBuildError(
                "markdown_table_header_missing",
                f"{filename}:{lineno}: 表格缺少分隔行（|---|---|），不支持的表格语法",
                {"file": filename, "line": lineno},
            )
        # 标题 1-6 级
        heading = _MD_HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            if level > max_heading_level:
                raise DocumentBuildError(
                    "markdown_heading_level_exceeded",
                    f"{filename}:{lineno}: 标题级别 {level} 超过配置允许的 max_heading_level={max_heading_level}，不静默压级",
                    {"file": filename, "line": lineno, "level": level},
                )
            title_text = heading.group(2).strip()
            out.append("=" * level + " " + _md_inline(title_text, filename, lineno))
            i += 1
            continue
        if re.match(r"^ {0,3}#{7,}\s", line):
            raise DocumentBuildError(
                "markdown_heading_level_invalid",
                f"{filename}:{lineno}: 标题级别超过 6 级不支持",
                {"file": filename, "line": lineno},
            )
        # 块级不支持语法
        if _MD_HTML_BLOCK_RE.match(line):
            raise DocumentBuildError(
                "markdown_html_unsupported",
                f"{filename}:{lineno}: HTML 块不支持，请改用 .typ 章节",
                {"file": filename, "line": lineno},
            )
        for pattern, label in _MD_UNSUPPORTED_BLOCKS:
            if pattern.match(line):
                raise DocumentBuildError(
                    "markdown_block_unsupported",
                    f"{filename}:{lineno}: {label}不支持，请改用 .typ 章节或普通段落",
                    {"file": filename, "line": lineno},
                )
        # Setext 标题（下一行 === / ---）不支持
        if i + 1 < n and re.match(r"^ {0,3}(=+|-+)\s*$", lines[i + 1]) and stripped:
            raise DocumentBuildError(
                "markdown_setext_heading_unsupported",
                f"{filename}:{lineno}: Setext 标题不支持，请改用 # 标题",
                {"file": filename, "line": lineno},
            )
        # 嵌套列表：按缩进层级输出 Typst 原生嵌套
        ul = _MD_UL_RE.match(line)
        ol = _MD_OL_RE.match(line)
        if ul or ol:
            indent = (ul or ol).group(1)  # type: ignore[union-attr]
            level = _indent_level(indent)
            if level > 5:
                raise DocumentBuildError(
                    "markdown_list_too_deep",
                    f"{filename}:{lineno}: 列表嵌套超过 6 层不支持",
                    {"file": filename, "line": lineno},
                )
            prefix = "  " * level
            if ul:
                # 任务列表勾选状态保留为文本，不丢失语义
                raw = line
                task = re.match(r"^[ \t]*[-*+]\s+\[( |x|X)\]\s+(.*)$", raw)
                if task:
                    checked = task.group(1).lower() == "x"
                    content = task.group(2)
                    marker = "[x] " if checked else "[ ] "
                    out.append(prefix + "- " + marker + _md_inline(content, filename, lineno))
                else:
                    out.append(prefix + "- " + _md_inline(ul.group(3), filename, lineno))
            else:
                out.append(prefix + "+ " + _md_inline(ol.group(3), filename, lineno))  # type: ignore[union-attr]
            i += 1
            continue
        # 续行（缩进段落延续上一列表项）：保持前缀缩进输出
        if line[:1] in (" ", "\t") and stripped and out and out[-1] and not out[-1].startswith("="):
            indent_len = len(line) - len(line.lstrip(" \t"))
            level = _indent_level(line[:indent_len])
            # 列表续行在 Typst 中需缩进到列表项内容下；用空格前缀近似保持层级
            out.append("  " * level + _md_inline(stripped, filename, lineno))
            i += 1
            continue
        # 普通段落（含行内格式与转义）
        out.append(_md_inline(line, filename, lineno))
        i += 1
    return "\n".join(out), []


def _prepare_chapters(
    root: Path, config: dict, out_dir: Path
) -> tuple[list[str], list[str], dict]:
    chapters_dir = out_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    includes: list[str] = []
    warnings: list[str] = []
    totals = {"headings": 0, "list_items": 0, "tables": 0, "images": 0}
    max_heading_level = int(config.get("max_heading_level") or 6)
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
            md_text = source.read_text(encoding="utf-8")
            counts = _md_count(md_text, rel)
            for key in totals:
                totals[key] += counts.get(key, 0)
            try:
                converted, chapter_warnings = _markdown_to_typst(
                    md_text,
                    rel,
                    root=root,
                    source_dir=source.parent,
                    chapters_out_dir=chapters_dir,
                    max_heading_level=max_heading_level,
                )
            except DocumentBuildError:
                raise
            target.write_text(converted, encoding="utf-8", newline="\n")
            warnings.extend(chapter_warnings)
        else:
            raise DocumentBuildError(
                "chapter_unsupported", f"不支持的章节格式: {rel}"
            )
        includes.append(f'#include "chapters/{target.name}"')
    return includes, warnings, totals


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
        includes, warnings, md_totals = _prepare_chapters(root, config, out_dir)

        template = resource_root("templates") / "document" / "base.typ"
        if not template.is_file():
            raise DocumentBuildError("template_missing", "缺少文字型模板 base.typ")
        shutil.copyfile(template, out_dir / "base.typ")
        components = resource_root("templates") / "document" / "components.typ"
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
            # 内容损失类警告已在转换阶段抛错；走到这里的仅字体等非内容提示。
            # 为失败安全（fail-closed），仍保留 warning 形态不升级为 blocker，
            # 但转换器的内容类问题不会以 warning 形式到达此处。
            issues.append(
                {
                    "code": "conversion_warnings",
                    "severity": "warning",
                    "messages": warnings,
                    "message": "章节或字体存在非阻塞警告",
                }
            )
        # 构建后对账：源 Markdown 预期结构 vs 生成 Typst 实际结构
        reconciliation = _reconcile_markdown(md_totals, out_dir / "chapters" if (out_dir / "chapters").exists() else None)
        if reconciliation["mismatches"]:
            issues.append(
                {
                    "code": "markdown_content_mismatch",
                    "severity": "error",
                    "expected": reconciliation["expected"],
                    "actual": reconciliation["actual"],
                    "mismatches": reconciliation["mismatches"],
                    "message": "Markdown 内容对账不一致: " + "; ".join(reconciliation["mismatches"]),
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
            "markdown_reconciliation": reconciliation,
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
