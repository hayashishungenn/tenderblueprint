"""文字型技术标构建：配置 + 章节 → Typst → PDF。

v4.3 最小纵向闭环：
- 读取 data/document_config.json（Style profile）
- 章节支持 .typ 与受限 Markdown 转换
- 复制模板到项目，生成 main.typ，Typst 直接编译 PDF
- 校验页数、页面尺寸、可检索文本、字体可用性与页数上限
- 明标/暗标通过公开数据投影与页眉/封面字段控制
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
import unicodedata
from html import unescape as _html_unescape
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from ..resources import resource_root
from .build_inputs import authoring_inputs, compiler_paths, project_hashes, source_inputs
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
    # 行距模式默认在 _resolve_typography 中解析（word_multiple 1.25），
    # 此处不放 line_spacing_mode/line_spacing，避免掩盖用户旧字段的来源。
    "first_line_indent_em": 2,
    "allow_cover": True,
    "allow_toc": True,
    # S47：自动图表目录与 A3 插页开关（A3 仅招标允许时启用，默认关）。
    "show_figure_index": True,
    "allow_bold": True,
    "header_text": "",
    "page_numbering": "1",
    "max_pages": None,
    "max_heading_level": 6,
}

# ---------------------------------------------------------------------------
# 字体行距校准常数（Typst 0.15.1 / Word Office16，2026-12-10 本机实测）
#
# Typst par(leading) 是行盒额外间隙：基线距(pt) = (typst_natural_em + leading_em) * 字号。
# Word 倍数行距基线距 = multiple * word_single_em * 字号。
# 故 Word 等效 leading_em = multiple * word_single_em - typst_natural_em。
# 实测锚点（pdftotext -bbox 量 yMin 差即基线距）：
# - SimSun 10.5pt：Word 1.0x 基线距约 13.62pt、1.25x 约 17.02pt；
#   Typst leading=0 基线距 7.18pt、0.65em 时 14.00pt、0.94em 时 17.05pt。
# - FangSong 12pt：Word 1.0x 约 15.57pt、1.25x 约 19.46pt；
#   Typst leading=0 基线距 8.02pt（10.5pt 时 7.01pt，两者 em 一致）。
# - Source Han Serif SC 10.5pt：Typst leading=0 基线距 7.79pt（Word 单倍未测，
#   word_multiple 模式对该字体显式报错，不外推）。
# - Noto Serif CJK SC 10.5pt：2026-12-10 Typst 0.15.1 实测 leading=0 基线距
#   7.654pt（自然行高 0.7290em），leading=0.9383em 时基线距 17.5066pt
#   （SimSun 同参数 17.0299pt）。仅供 typst_leading 模式推导目标基线距；
#   Word 单倍未测，word_multiple 模式对其显式报错，不外推，不冒充宋体校准。
# 字体缺失或未校准时不得静默套用其他字体常数。
# ---------------------------------------------------------------------------
FONT_TYPOGRAPHY_CALIBRATION: dict[str, dict[str, float | None]] = {
    "simsun": {"typst_natural_em": 0.6838, "word_single_em": 1.2977},
    "nsimsun": {"typst_natural_em": 0.6838, "word_single_em": 1.2977},
    "fangsong": {"typst_natural_em": 0.6680, "word_single_em": 1.2974},
    "source han serif sc": {"typst_natural_em": 0.7419, "word_single_em": None},
    "noto serif cjk sc": {"typst_natural_em": 0.7290, "word_single_em": None},
    # Noto Serif SC（notofonts/noto-cjk Serif2.003，Windows CI 下载包）：
    # 自然行高与 Noto Serif CJK SC 同值 0.7290em，仅供 typst_leading 模式
    # 推导目标基线距；Word 单倍未测，word_multiple 显式报错，不冒充宋体校准。
    "noto serif sc": {"typst_natural_em": 0.7290, "word_single_em": None},
}

TYPOGRAPHY_TOLERANCES_PT = {"font_size": 0.1, "pitch": 0.5, "indent": 0.5}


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
        # R2.5.26：style_profile 强制 ^[A-Za-z0-9_-]+$ 与路径包含校验，
        # 防 ../../x 穿越读取任意 .json（且不得回退到任意 fallback 路径）。
        if not re.fullmatch(r"[A-Za-z0-9_-]+", profile_name):
            raise DocumentBuildError(
                "style_profile_invalid", f"style_profile 不合法（须字母/数字/下划线/连字符）: {profile_name!r}"
            )
        profiles_root = resource_root("templates") / "document" / "profiles"
        candidate = profiles_root / f"{profile_name}.json"
        try:
            candidate_resolved = candidate.resolve()
            candidate_resolved.relative_to(profiles_root.resolve())
        except (ValueError, OSError) as exc:
            raise DocumentBuildError(
                "style_profile_invalid", f"style_profile 路径越界: {profile_name!r}"
            ) from exc
        profile_path = candidate_resolved
        if not profile_path.is_file():
            project_candidate = root / "data" / "style_profiles" / f"{profile_name}.json"
            try:
                project_resolved = project_candidate.resolve()
                project_resolved.relative_to((root / "data" / "style_profiles").resolve()
                    if (root / "data" / "style_profiles").exists() else (root / "data").resolve())
            except (ValueError, OSError):
                project_resolved = None
            profile_path = project_resolved if project_resolved is not None and project_resolved.is_file() else candidate_resolved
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
    legacy_present = (
        (profile.get("line_spacing") is not None)
        or (data.get("line_spacing") is not None)
    )
    typography = _resolve_typography(config, legacy_present=legacy_present)
    return config, typography


def _font_calibration(font: str) -> dict[str, float | None] | None:
    return FONT_TYPOGRAPHY_CALIBRATION.get(str(font).strip().lower())


def _resolve_typography(config: dict, *, legacy_present: bool) -> dict:
    """把行距配置解析为 Typst leading(em) 与目标基线距(pt)。

    规则（不静默误映射）：
    - 新旧字段同时出现：报错 typography_line_spacing_ambiguous。
    - 严格模式出现旧 line_spacing：报错 typography_legacy_line_spacing_strict
      （旧值历史语义是直接作 Typst leading，与 Word 倍数不等价）。
    - 非严格模式仅旧字段：按历史语义作 typst_leading(em) 兼容，report 显式标记。
    - 无任何行距字段：默认 word_multiple 1.25（用户默认文字型格式）。
    - word_multiple/exact 需要对应字体的校准常数，未校准显式报错。
    """
    font = str(config.get("font_body") or "SimSun")
    font_size = float(config.get("font_size_pt") or 10.5)
    strict = bool(config.get("strict_format"))
    mode_explicit = config.get("line_spacing_mode") is not None
    if legacy_present and mode_explicit:
        raise DocumentBuildError(
            "typography_line_spacing_ambiguous",
            "同时给出新行距模式（line_spacing_mode）与旧字段 line_spacing，无法确定行距语义；请删除旧字段",
            {"font_body": font},
        )
    if legacy_present and strict:
        raise DocumentBuildError(
            "typography_legacy_line_spacing_strict",
            "严格模式下不接受旧字段 line_spacing（历史语义为直接作 Typst leading，与 Word 倍数行距不等价）；请改用 line_spacing_mode 及对应字段",
            {"font_body": font},
        )
    legacy_used = False
    if mode_explicit:
        mode = str(config.get("line_spacing_mode"))
    elif legacy_present:
        mode = "typst_leading"
        legacy_used = True
    else:
        mode = "word_multiple"
    calib = _font_calibration(font)
    result: dict = {
        "mode": mode,
        "font_body": font,
        "font_size_pt": font_size,
        "strict_format": strict,
        "legacy_line_spacing_used": legacy_used,
        "calibration": None,
        "multiple": None,
        "exact_pt": None,
        "leading_em": None,
        "target_pitch_pt": None,
    }
    if mode == "word_multiple":
        multiple_raw = config.get("line_spacing_multiple")
        if multiple_raw is None:
            if mode_explicit:
                raise DocumentBuildError(
                    "typography_multiple_missing",
                    "word_multiple 模式缺少 line_spacing_multiple",
                    {"font_body": font},
                )
            multiple_raw = 1.25
        multiple = float(multiple_raw)
        if not (0 < multiple <= 5):
            raise DocumentBuildError(
                "typography_line_spacing_invalid",
                f"Word 倍数行距超出支持范围（0,5]：{multiple}",
                {"multiple": multiple},
            )
        if (
            calib is None
            or calib.get("word_single_em") is None
            or calib.get("typst_natural_em") is None
        ):
            raise DocumentBuildError(
                "typography_not_calibrated",
                f"字体「{font}」未完成 Word 倍数行距校准，拒绝静默套用其他字体常数；请改用 typst_leading，或为该字体提供校准值（Word 单倍行距 + Typst 自然行高）",
                {"font_body": font},
            )
        natural = float(calib["typst_natural_em"])  # type: ignore[arg-type]
        single = float(calib["word_single_em"])  # type: ignore[arg-type]
        leading = multiple * single - natural
        result.update(
            {
                "multiple": multiple,
                "leading_em": round(leading, 4),
                "target_pitch_pt": round(multiple * single * font_size, 2),
                "calibration": (
                    f"{font}：Word 单倍行距 {single}em、Typst 自然行高 {natural}em"
                    "（Word Office16 导出 PDF 与 Typst 0.15.1 编译样例，pdftotext -bbox 实测基线距反推）"
                ),
            }
        )
    elif mode == "exact":
        exact_raw = config.get("line_spacing_exact_pt")
        if exact_raw is None:
            raise DocumentBuildError(
                "typography_exact_missing",
                "exact 模式缺少 line_spacing_exact_pt（固定基线距 pt）",
                {"font_body": font},
            )
        exact_pt = float(exact_raw)
        if not (0 < exact_pt <= 200):
            raise DocumentBuildError(
                "typography_line_spacing_invalid",
                f"固定行距超出支持范围（0,200]pt：{exact_pt}",
                {"exact_pt": exact_pt},
            )
        if calib is None or calib.get("typst_natural_em") is None:
            raise DocumentBuildError(
                "typography_not_calibrated",
                f"字体「{font}」未校准 Typst 自然行高，无法把固定行距换算为 leading；请改用 typst_leading，或为该字体提供自然行高校准值",
                {"font_body": font},
            )
        natural = float(calib["typst_natural_em"])  # type: ignore[arg-type]
        result.update(
            {
                "exact_pt": exact_pt,
                "leading_em": round(exact_pt / font_size - natural, 4),
                "target_pitch_pt": round(exact_pt, 2),
                "calibration": f"{font}：Typst 自然行高 {natural}em（实测 leading=0 基线距反推）",
            }
        )
    elif mode == "typst_leading":
        raw = config.get("typst_leading_em")
        if raw is None and legacy_used:
            raw = config.get("line_spacing")
        if raw is None:
            raise DocumentBuildError(
                "typography_leading_missing",
                "typst_leading 模式缺少 typst_leading_em",
                {"font_body": font},
            )
        leading = float(raw)
        if not (0 <= leading <= 5):
            raise DocumentBuildError(
                "typography_line_spacing_invalid",
                f"Typst leading(em) 超出支持范围 [0,5]：{leading}",
                {"leading_em": leading},
            )
        result["leading_em"] = leading
        if calib is not None and calib.get("typst_natural_em") is not None:
            natural = float(calib["typst_natural_em"])  # type: ignore[arg-type]
            result["target_pitch_pt"] = round((natural + leading) * font_size, 2)
            result["calibration"] = f"{font}：Typst 自然行高 {natural}em（由校准常数推导目标基线距）"
    else:
        raise DocumentBuildError(
            "typography_mode_invalid",
            f"不支持的行距模式：{mode}（支持 word_multiple/exact/typst_leading）",
            {"mode": mode},
        )
    return result


def _font_check(fonts: tuple[str, ...]) -> list[str]:
    typst = shutil.which("typst")
    if not typst:
        raise DocumentBuildError("typst_missing", "未找到 typst")
    proc = subprocess.run(
        [typst, "fonts"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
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
    for ch in "#$@*_`[]<>/":
        text = text.replace(ch, "\\" + ch)
    # 行首字符需避免被 Typst 解析为列表/编号/标题标记
    if text[:1] in ("-", "+", "="):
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
            # R1.1：内容可能含反引号与 #read(...) 等注入序列。用
            # #raw(json.dumps(...)) 输出字面量字符串，禁止单反引号
            # 包裹（内部反引号会提前闭合 Typst raw span 执行代码），
            # 且不对反斜杠做替换（替换会破坏原代码内容）。
            out.append("#raw(" + json.dumps(code, ensure_ascii=False) + ")")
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
    # 斜线会开启 Typst 的行注释或块注释，普通文字和链接标题均需转义。
    if ch in "\\#$@*_`[]<>/":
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
    expected: dict[str, int], markdown_paths: list[Path]
) -> dict:
    actual = {"headings": 0, "list_items": 0, "tables": 0, "images": 0}
    if not any(int(value) for value in expected.values()):
        return {"expected": expected, "actual": actual, "mismatches": []}
    # 仅核对本轮由 Markdown 生成的章节，跳过原生 Typst 章节。
    for path in markdown_paths:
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
            if re.match(r"^\s*(?:-|\+|\d+\.)\s", line):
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
            code_text = "\n".join(body)
            safe_lang = lang if re.fullmatch(r"[A-Za-z0-9_+-]*", lang) and lang else None
            if safe_lang:
                out.append(
                    "#raw(" + json.dumps(code_text, ensure_ascii=False)
                    + ", block: true, lang: " + json.dumps(safe_lang, ensure_ascii=False) + ")"
                )
            else:
                out.append(
                    "#raw(" + json.dumps(code_text, ensure_ascii=False) + ", block: true)"
                )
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
            # S47 长表：重复表头（repeat: true）+ 保留行号首列，续页题行重现作续表标识。
            col_spec = "(" + ", ".join("1fr" for _ in range(len(aligns) + 1)) + ")"
            head = "[序号], " + ", ".join("[" + _md_inline(c, filename, lineno) + "]" for c in rows[0])
            body_rows = []
            for r_idx, row in enumerate(rows[1:], 2):
                cells = [f"[{r_idx - 1}]"] + ["[" + _md_inline(c, filename, lineno + r_idx - 1) + "]" for c in row]
                body_rows.append(", ".join(cells))
            parts = [f"table.header(repeat: true, {head})"] + body_rows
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
                assert ol is not None
                # 显式编号保留原稿的起始序号，括号分隔也转成 Typst 的数字标记。
                out.append(prefix + ol.group(2) + ". " + _md_inline(ol.group(3), filename, lineno))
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


# ---------------------------------------------------------------------------
# 首行缩进已改用 Typst 原生全段形式（R3-04，Typst 0.15.1 实测 2026-12-10）
#
# 旧逐行 #h 修补已移除。实测对比（同一文档三种写法，量 x0-页边距，目标 21pt）：
# - amount 形式（first-line-indent: 2em）：文档首段 0pt、标题后首段 0pt、二级标题后
#   首段 0pt，普通段/跨页段首行 21pt；跨页续行 0pt。
# - (amount: 2em, all: true)：文档首段/标题后首段/二级标题后首段/普通段/跨页段
#   首行全部 21pt；跨页续行 0pt；标题本身 0pt；表格单元格仍为页边距+6pt(inset)、
#   列表首行仍为页边距+12.6pt(列表缩进)、题注仍为 0pt（base.typ 的 show 重置生效）。
# - all:true 与 #h 叠加：首段/标题后首段 42pt（双倍缩进），故不得再插入 #h。
# 模板见 templates/document/base.typ 的 set par(first-line-indent: (amount: ..., all: true))。
# ---------------------------------------------------------------------------


_BOLD_MARKUP_RES = (
    re.compile(r"weight\s*:\s*[\"']?bold"),
    re.compile(r"\*\*[^*\n]+\*\*"),
    re.compile(r"(?<![A-Za-z0-9_])\*[^*\s][^*\n]*[^*\s]\*(?![A-Za-z0-9_])"),
)


def _find_bold_markup(text: str) -> str | None:
    for pattern in _BOLD_MARKUP_RES:
        match = pattern.search(text)
        if match:
            return match.group(0)[:40]
    return None


def _prepare_chapters(
    root: Path, config: dict, out_dir: Path
) -> tuple[list[str], list[str], dict, list[Path]]:
    markdown_paths: list[Path] = []
    chapters_dir = out_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    includes: list[str] = []
    warnings: list[str] = []
    totals = {"headings": 0, "list_items": 0, "tables": 0, "images": 0}
    max_heading_level = int(config.get("max_heading_level") or 6)
    allow_bold = bool(config.get("allow_bold", True))
    # 首行缩进由模板原生 (amount, all: true) 覆盖全部正文段，无逐行修补（见上）。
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
            fixed_text = source.read_text(encoding="utf-8")
            if not allow_bold:
                hit = _find_bold_markup(fixed_text)
                if hit is not None:
                    raise DocumentBuildError(
                        "typography_bold_forbidden",
                        f"章节 {rel} 含粗体标记（{hit}），当前配置 allow_bold=false，拒绝静默生成粗体",
                        {"file": rel},
                    )
            target.write_text(fixed_text, encoding="utf-8", newline="\n")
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
            # S47：Markdown 首标题与首段 sticky 绑定（原生 .typ 由 base.typ 标题规则承担）。
            from .delivery import wrap_heading_first_paragraph

            fixed_text = wrap_heading_first_paragraph(converted)
            if not allow_bold:
                hit = _find_bold_markup(fixed_text)
                if hit is not None:
                    raise DocumentBuildError(
                        "typography_bold_forbidden",
                        f"章节 {rel} 含粗体标记（{hit}），当前配置 allow_bold=false，拒绝静默生成粗体",
                        {"file": rel},
                    )
            target.write_text(fixed_text, encoding="utf-8", newline="\n")
            markdown_paths.append(target)
            warnings.extend(chapter_warnings)
        else:
            raise DocumentBuildError(
                "chapter_unsupported", f"不支持的章节格式: {rel}"
            )
        includes.append(f'#include "chapters/{target.name}"')
    return includes, warnings, totals, markdown_paths


# ---------------------------------------------------------------------------
# PDF 几何检查（R3-04 逐语义块）：pypdf 文字对象实际字号/字体/矩阵基线
# + pdftotext -bbox 词框行尾/词序。行段按基线与同行间隙聚合，再按字体、
# 满行、行距连续与跨页续行规则组块；标题/表格/列表/题注/页眉页脚单列，
# 正文块逐块量字号、块内全部行距对与首行缩进，输出偏差与 problems。
# 不再按「目标值 ±1.5pt」过滤样本后取全篇中位数：局部错误段整段进入
# 逐块核验，任一块超容差即 failed。
# 容差仅为测量误差：字号 ±0.1pt、行距 ±0.5pt、缩进 ±0.5pt，不放宽招标要求。
# 工具缺失、配置字体未出现在文字对象中或样本不足记 unverified
# （严格模式下为 blocker），不假称通过。
# ---------------------------------------------------------------------------

_WORD_BBOX_RE = re.compile(
    r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>'
)
_PAGE_BBOX_RE = re.compile(
    r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S
)


def _pdfplumber_bbox_pages(pdf_path: Path) -> tuple[list[list[dict]], list[tuple[float, float]], str | None]:
    """pdfplumber 词框兜底（S60.1）：与 Poppler -bbox 同构的词框/页尺寸。

    仅在 pdftotext 缺失或 -bbox 无词框时由 _bbox_pages 调用；
    pdfplumber 未安装、打开失败或无词框时返回 ([], [], None)，
    上层维持 unverified（fail-closed）。坐标口径与 pdftotext -bbox
    一致：xMin=x0、yMin=top、xMax=x1、yMax=bottom（自页面左上原点）。
    """
    try:
        import pdfplumber
    except Exception:
        return [], [], None
    version = getattr(pdfplumber, "__version__", None) or "unknown"
    pages: list[list[dict]] = []
    sizes: list[tuple[float, float]] = []
    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            for page in pdf.pages:
                sizes.append((float(page.width), float(page.height)))
                words: list[dict] = []
                try:
                    extracted = page.extract_words(
                        use_text_flow=True, keep_blank_chars=False
                    )
                except TypeError:
                    extracted = page.extract_words()
                for item in extracted or []:
                    text = str(item.get("text") or "")
                    words.append(
                        {
                            "xMin": float(item["x0"]),
                            "yMin": float(item["top"]),
                            "xMax": float(item["x1"]),
                            "yMax": float(item["bottom"]),
                            "text": text,
                            "order": len(words),
                        }
                    )
                pages.append(words)
    except Exception:
        return [], [], None
    if not any(pages):
        return [], [], None
    return pages, sizes, f"pdfplumber {version} (fallback)"


_PDFPLUMBER_BBOX_CALLABLE = _pdfplumber_bbox_pages


def _bbox_pages(pdf_path: Path) -> tuple[list[list[dict]], list[tuple[float, float]], str | None]:
    exe = shutil.which("pdftotext")
    if not exe:
        pages, sizes, fb_version = _PDFPLUMBER_BBOX_CALLABLE(pdf_path)
        if pages:
            return pages, sizes, fb_version
        return [], [], None
    version = None
    try:
        vproc = subprocess.run(
            [exe, "-v"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        first = ((vproc.stderr or "") + (vproc.stdout or "")).splitlines()
        version = first[0].strip() if first else None
    except Exception:
        version = None
    try:
        proc = subprocess.run(
            [exe, "-bbox", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except Exception:
        pages, sizes, fb_version = _PDFPLUMBER_BBOX_CALLABLE(pdf_path)
        if pages:
            return pages, sizes, (f"{fb_version}; pdftotext={version}" if version else fb_version)
        return [], [], version
    if proc.returncode != 0 or "<word" not in (proc.stdout or ""):
        pages, sizes, fb_version = _PDFPLUMBER_BBOX_CALLABLE(pdf_path)
        if pages:
            return pages, sizes, (f"{fb_version}; pdftotext={version}" if version else fb_version)
        return [], [], version
    pages: list[list[dict]] = []
    sizes: list[tuple[float, float]] = []
    for page_match in _PAGE_BBOX_RE.finditer(proc.stdout):
        sizes.append((float(page_match.group(1)), float(page_match.group(2))))
        words: list[dict] = []
        for word_match in _WORD_BBOX_RE.finditer(page_match.group(3)):
            x0, y0, x1, y1, text = word_match.groups()
            words.append(
                {
                    "xMin": float(x0),
                    "yMin": float(y0),
                    "xMax": float(x1),
                    "yMax": float(y1),
                    "text": text,
                    "order": len(words),
                }
            )
        pages.append(words)
    return pages, sizes, version


def _is_cjk_line(text: str) -> bool:
    return any("㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿" for ch in text)


def _group_bbox_lines(
    words: list[dict], tolerance: float
) -> list[dict]:
    lines: list[dict] = []
    for word in sorted(words, key=lambda w: (w["yMin"], w["xMin"])):
        if lines and abs(word["yMin"] - lines[-1]["y0"]) <= tolerance:
            current = lines[-1]
            current["y0"] = min(current["y0"], word["yMin"])
            current["y1"] = max(current["y1"], word["yMax"])
            current["x0"] = min(current["x0"], word["xMin"])
            current["x1"] = max(current["x1"], word["xMax"])
            current["text"] += word["text"]
            current["word_orders"].append(word.get("order"))
        else:
            lines.append(
                {
                    "y0": word["yMin"],
                    "y1": word["yMax"],
                    "x0": word["xMin"],
                    "x1": word["xMax"],
                    "text": word["text"],
                    "word_orders": [word.get("order")],
                }
            )
    lines.sort(key=lambda ln: ln["y0"])
    for line in lines:
        line["h"] = round(line["y1"] - line["y0"], 2)
        line["cjk"] = _is_cjk_line(line["text"])
        orders = [o for o in line.get("word_orders") or [] if o is not None]
        line["order"] = min(orders) if orders else None
    return lines


def _median_or_none(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 2)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 2)


def _norm_font_name(name: object) -> str:
    raw = str(name or "").strip().lstrip("/")
    if "+" in raw:
        raw = raw.split("+", 1)[1]
    return re.sub(r"[^a-z0-9]", "", raw.lower())


# PDF 子集化命名常把字重/风格拼进 BaseFont（如 NotoSerifSC-ExtraLight、
# NotoSansSC-Thin）。字族匹配只认下列已知字重/风格后缀，剩余未知后缀不匹配
# （如 SimSun-ExtB 的 extb 不在表内，不放松宋体精确口径）。
_FONT_WEIGHT_SUFFIXES = frozenset({
    "thin", "extralight", "ultralight", "light", "regular", "normal",
    "book", "medium", "semibold", "demibold", "bold", "extrabold",
    "ultrabold", "black", "heavy",
})


def _font_family_match(actual: object, expected: object) -> bool:
    """判断嵌入字体名是否属于期望字族：相等，或期望字族名 + 已知字重/风格后缀。

    CID 字体命名尾部的 Identity-H/V 后缀先剥离
    （CI 实证：NotoSerifSC-Regular-Identity-H）。仅处理字族+字重命名差异；
    未知后缀、不同字族不匹配。空名不匹配（空名一侧的兼容由调用方单独处理）。
    """
    a = str(actual or "")
    e = str(expected or "")
    if not a or not e:
        return False
    if a == e:
        return True
    if not a.startswith(e):
        return False
    remainder = a[len(e):]
    for cid in ("identityh", "identityv"):
        if remainder.endswith(cid):
            remainder = remainder[: -len(cid)]
            break
    for style in ("italic", "oblique"):
        if remainder.endswith(style):
            remainder = remainder[: -len(style)]
            break
    return remainder == "" or remainder in _FONT_WEIGHT_SUFFIXES


def _same_font_family(a: object, b: object) -> bool:
    """组块同字族判定：两嵌入名互为字族+字重后缀时视为同字族。

    任一为空时由调用方与既有空名兼容逻辑合并处理，此处只判非空字族。
    """
    return _font_family_match(a, b) or _font_family_match(b, a)


def _est_text_width(text: str, font_size_pt: float) -> float:
    """估算文字对象宽度（仅用于同行分段判间隙；行尾宽以 pdftotext 词框为准）。"""
    width = 0.0
    for ch in text:
        if ch == "\t":
            width += 2.0 * font_size_pt
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            width += font_size_pt
        elif ch == " ":
            width += 0.35 * font_size_pt
        else:
            width += 0.5 * font_size_pt
    return width


def _pypdf_spans(
    pdf_path: Path, page_heights: list[float]
) -> list[list[dict]]:
    """从 pypdf visitor_text 取实际字号、字体名与矩阵基线位置（按页返回文字对象）。"""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    pages_spans: list[list[dict]] = []
    for page_index, page in enumerate(reader.pages):
        height = float(page.mediabox.height) if page.mediabox else 0.0
        if page_index < len(page_heights) and page_heights[page_index]:
            height = page_heights[page_index]
        spans: list[dict] = []

        def _visitor(
            text, cm, tm, font_dict, font_size, _spans=spans, _height=height
        ) -> None:
            if not text or not text.strip():
                return
            tx = float(tm[4])
            ty = float(tm[5])
            x = float(cm[0]) * tx + float(cm[2]) * ty + float(cm[4])
            y_bottom = float(cm[1]) * tx + float(cm[3]) * ty + float(cm[5])
            vx = float(cm[0]) * float(tm[0]) + float(cm[2]) * float(tm[1])
            vy = float(cm[1]) * float(tm[0]) + float(cm[3]) * float(tm[1])
            scale = math.hypot(vx, vy)
            eff_size = float(font_size) * scale if scale else float(font_size)
            font_name = ""
            if font_dict:
                font_name = str(
                    font_dict.get("/BaseFont") or font_dict.get("/Name") or ""
                )
            _spans.append(
                {
                    "text": text,
                    "font_size_pt": round(eff_size, 3),
                    "font_name": font_name,
                    "font_norm": _norm_font_name(font_name),
                    "x": round(x, 2),
                    "baseline_top": round(_height - y_bottom, 2)
                    if _height
                    else round(y_bottom, 2),
                }
            )

        try:
            page.extract_text(visitor_text=_visitor)
        except Exception:
            pass
        pages_spans.append(spans)
    return pages_spans


def _weighted_median_or_none(pairs: list[tuple[float, float]]) -> float | None:
    if not pairs:
        return None
    ordered = sorted(pairs)
    total = sum(weight for _value, weight in ordered)
    if total <= 0:
        return None
    cumulative = 0.0
    for value, weight in ordered:
        cumulative += weight
        if cumulative >= total / 2:
            return round(float(value), 2)
    return round(float(ordered[-1][0]), 2)


def _dominant_by_weight(pairs: list[tuple[object, float]]) -> object | None:
    totals: dict[object, float] = {}
    for value, weight in pairs:
        if value is None:
            continue
        totals[value] = totals.get(value, 0.0) + weight
    if not totals:
        return None
    return max(totals.items(), key=lambda item: item[1])[0]


def _span_segments(
    spans: list[dict], words: list[dict], page_height: float
) -> list[dict]:
    """把 pypdf 文字对象聚成行段：同基线、同行大间隙（表格分列）处分段。"""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (s["baseline_top"], s["x"]))
    groups: list[tuple[float, list[dict]]] = []
    for span in ordered:
        if groups and abs(span["baseline_top"] - groups[-1][0]) <= 2.5:
            groups[-1][1].append(span)
        else:
            groups.append((float(span["baseline_top"]), [span]))
    segments: list[dict] = []
    for baseline, group_spans in groups:
        group_spans.sort(key=lambda s: s["x"])
        raw_segments: list[list[dict]] = [[group_spans[0]]]
        for prev_span, cur_span in zip(group_spans, group_spans[1:]):
            prev_end = float(prev_span["x"]) + _est_text_width(
                prev_span["text"], float(prev_span["font_size_pt"])
            )
            gap = float(cur_span["x"]) - prev_end
            threshold = max(
                14.0,
                1.4
                * max(
                    float(prev_span["font_size_pt"]),
                    float(cur_span["font_size_pt"]),
                ),
            )
            if gap > threshold:
                raw_segments.append([cur_span])
            else:
                raw_segments[-1].append(cur_span)
        for seg_index, seg_spans in enumerate(raw_segments):
            x0 = min(float(s["x"]) for s in seg_spans)
            dom_size = _dominant_by_weight(
                [
                    (float(s["font_size_pt"]), max(1, len(s["text"].strip())))
                    for s in seg_spans
                ]
            )
            dom_font = _dominant_by_weight(
                [
                    (s["font_norm"], max(1, len(s["text"].strip())))
                    for s in seg_spans
                    if s.get("font_norm")
                ]
            )
            next_x = (
                float(raw_segments[seg_index + 1][0]["x"])
                if seg_index + 1 < len(raw_segments)
                else None
            )
            x_max: float | None = None
            for word in words:
                if (
                    float(word["yMin"]) - 2.0 <= baseline <= float(word["yMax"]) + 2.0
                    and float(word["xMin"]) >= x0 - 3.0
                    and (next_x is None or float(word["xMin"]) < next_x - 2.0)
                ):
                    x_max = (
                        float(word["xMax"])
                        if x_max is None
                        else max(x_max, float(word["xMax"]))
                    )
            if x_max is None:
                x_max = x0 + sum(
                    _est_text_width(s["text"], float(s["font_size_pt"]))
                    for s in seg_spans
                )
            text = "".join(s["text"] for s in seg_spans)
            segments.append(
                {
                    "baseline_top": round(float(baseline), 2),
                    "x0": round(float(x0), 2),
                    "x1": round(float(x_max), 2),
                    "text": text,
                    "font_size_pt": float(dom_size or 0.0),
                    "font_norm": str(dom_font or ""),
                    "same_baseline_sibling": len(raw_segments) > 1,
                    "cjk": _is_cjk_line(text),
                    "page_height": float(page_height),
                }
            )
    segments.sort(key=lambda s: (s["baseline_top"], s["x0"]))
    return segments


def _classify_block(
    segs: list[dict],
    *,
    margin_pt: float,
    expected_fs: float,
    expected_indent_pt: float,
    body_norm: str,
    heading_norm: str,
) -> str:
    """按字体/位置/文本模式把行段块分为 heading/table/list/caption/body/other。

    分类只用字体名与版面模式（表格同基线分列、列表缩进、题注居中/编号），
    不用「接近目标字号」过滤：字号偏离的整段正文仍归 body 并在逐块核验中失败。
    """
    first = segs[0]
    dom_size = _dominant_by_weight(
        [
            (float(s["font_size_pt"]), max(1, len(s["text"].strip())))
            for s in segs
        ]
    )
    dom_font = _dominant_by_weight(
        [
            (s["font_norm"], max(1, len(s["text"].strip())))
            for s in segs
            if s.get("font_norm")
        ]
    )
    dom_size_f = float(dom_size or 0.0)
    dom_font_s = str(dom_font or "")
    has_cjk = any(s["cjk"] for s in segs)
    first_offset = float(first["x0"]) - margin_pt
    right_edge = float(first["page_width"]) - margin_pt
    first_right_gap = right_edge - float(first["x1"])
    if len(segs) > 1:
        cont_offset = _median_or_none(
            [float(s["x0"]) - margin_pt for s in segs[1:]]
        )
    else:
        cont_offset = None
    first_text = str(first["text"]).lstrip()
    stripped_all = "".join(s["text"] for s in segs).strip()
    # 页眉/页脚/页码：页面极值区单短段。
    if len(segs) == 1 and len(stripped_all) <= 6:
        if float(first["baseline_top"]) < 55.0 or (
            first["page_height"]
            and float(first["baseline_top"]) > float(first["page_height"]) - 55.0
        ):
            return "other"
        if not has_cjk:
            return "other"
    # 标题：标题字体独立时以字体名为准（嵌入名可带字重后缀，按字族匹配）；
    # 同字体配置时大字号短块为准。
    if (
        heading_norm
        and heading_norm != body_norm
        and _font_family_match(dom_font_s, heading_norm)
    ):
        return "heading"
    if (
        (not heading_norm or heading_norm == body_norm)
        and dom_size_f >= expected_fs + 1.8
        and len(segs) <= 2
    ):
        return "heading"
    # 表格：同基线分列、单元格续行贴左 inset（6pt）起排。
    if any(s.get("same_baseline_sibling") for s in segs):
        return "table"
    if cont_offset is not None and abs(cont_offset - 6.0) <= 3.0:
        return "table"
    if len(segs) == 1 and abs(first_offset - 6.0) <= 3.0:
        return "table"
    # 列表：项目符号/编号起头，或续行整体缩进（正文续行贴左页边距，列表续行不贴）。
    if first_text[:1] in ("•", "·", "●", "▪", "◦", "‣") or re.match(
        r"^\d{1,3}[.)、]\s", first_text
    ):
        return "list"
    if (
        cont_offset is not None
        and 8.0 <= cont_offset <= 40.0
        and abs(cont_offset - expected_indent_pt) > 4.0
    ):
        return "list"
    # 题注：图/表编号起头，或短块居中。
    if re.match(r"^(图|表)\s*\d", first_text) or re.match(
        r"^(Figure|Fig\.|Table)\b", first_text, re.I
    ):
        return "caption"
    if (
        len(segs) <= 3
        and first_offset > 25.0
        and first_right_gap > 25.0
        and abs(first_offset - first_right_gap) < 35.0
    ):
        return "caption"
    # 单段起排远离左缘且未触右缘：表格右列单元格续行等非正文段。
    if len(segs) == 1 and first_offset > 40.0 and first_right_gap > 30.0:
        return "table"
    if has_cjk:
        return "body"
    return "other"


def _measure_typography(
    pdf_path: Path,
    *,
    font_size_pt: float,
    indent_em: float,
    body_start_page: int,
    margin_x_cm: float,
    target_pitch_pt: float | None,
    font_body: str | None = None,
    font_heading: str | None = None,
    margin_y_cm: float | None = None,
    margin_right_cm: float | None = None,
    margin_bottom_cm: float | None = None,
) -> dict:
    """逐语义块测量最终 PDF 排版（R3-04）：pypdf 文字对象字号/基线 + pdftotext 词框行尾。

    行段按「同基线同行」聚合，再按字体一致、上一行满行、行距连续性与跨页
    续行规则组成语义块（段落），逐块输出 measured/偏差/samples/problems。
    不按目标值过滤样本：块内全部行距对进入块内中位数，任一块偏差由
    _typography_verdict 判 failed。工具缺失或无样本返回 unverified。
    """
    pages, sizes, version = _bbox_pages(pdf_path)
    _is_fallback = bool(version) and "fallback" in str(version)
    tool = (
        f"pypdf visitor_text + {version}"
        if _is_fallback and version
        else f"pypdf visitor_text + pdftotext -bbox ({version})"
        if version
        else "pypdf visitor_text + pdftotext -bbox"
    )
    if not pages:
        if _is_fallback:
            _detail = f"pdfplumber 词框兜底无输出（{version}）"
        elif shutil.which("pdftotext") is None:
            _detail = "pdftotext 工具缺失且 pdfplumber 词框兜底无输出"
        else:
            _detail = "PDF 无文本框"
        return {
            "status": "unverified",
            "tool": tool if (shutil.which("pdftotext") or _is_fallback) else None,
            "measured": {},
            "samples": {},
            "blocks": [],
            "font_found": None,
            "problems": [
                f"无法读取 PDF 词框（{_detail}），排版几何未验证"
            ],
        }
    try:
        spans_pages = _pypdf_spans(
            pdf_path, [float(h) for _w, h in sizes]
        )
    except Exception as exc:
        return {
            "status": "unverified",
            "tool": tool,
            "measured": {},
            "samples": {},
            "blocks": [],
            "font_found": None,
            "problems": [f"pypdf 文字对象读取失败（{exc}），排版几何未验证"],
        }
    fs = float(font_size_pt)
    expected_indent_pt = round(float(indent_em) * fs, 2)
    margin_pt = float(margin_x_cm) * 72.0 / 2.54
    right_pt = (margin_right_cm or margin_x_cm) * 72 / 2.54
    bottom_pt = (margin_bottom_cm or margin_y_cm or margin_x_cm) * 72 / 2.54
    margin_y_pt = (
        float(margin_y_cm) * 72.0 / 2.54
        if margin_y_cm is not None
        else margin_pt
    )
    body_norm = _norm_font_name(font_body) if font_body else ""
    heading_norm = _norm_font_name(font_heading) if font_heading else ""
    segments: list[dict] = []
    pages_checked: list[int] = []
    for page_index0, words in enumerate(pages):
        page_number = page_index0 + 1
        if page_number < body_start_page:
            continue
        page_width = sizes[page_index0][0] if page_index0 < len(sizes) else 595.28
        page_height = sizes[page_index0][1] if page_index0 < len(sizes) else 841.89
        page_spans = (
            spans_pages[page_index0] if page_index0 < len(spans_pages) else []
        )
        page_segments = _span_segments(page_spans, words, page_height)
        if page_segments:
            pages_checked.append(page_number)
        for seg in page_segments:
            baseline_top = float(seg["baseline_top"])
            # 页眉/页脚/页码位于上下页边距区，不进语义块（避免截断跨页正文块）。
            if baseline_top < margin_y_pt - 2.0 or (
                page_height and baseline_top > page_height - bottom_pt + 2.0
            ):
                continue
            seg = dict(seg)
            seg["page"] = page_number
            seg["page_width"] = float(page_width)
            seg["right_edge"] = float(page_width) - right_pt
            segments.append(seg)
    if not segments:
        return {
            "status": "unverified",
            "tool": tool,
            "measured": {},
            "samples": {"pages_checked": pages_checked},
            "blocks": [],
            "font_found": False if body_norm else None,
            "problems": ["正文页无 pypdf 文字对象样本，排版几何未验证"],
        }
    # 配置正文字体是否实际出现在文字对象中（缺字体/静默回退不得假称通过）。
    # 嵌入名可带字重后缀（NotoSerifSC-ExtraLight），按字族匹配（S01）。
    font_found: bool | None = None
    if body_norm:
        font_found = any(
            _font_family_match(s.get("font_norm"), body_norm) and s.get("cjk")
            for s in segments
        )
    # 组块：字体一致 + 上一行满行 + 行距与已建块距连续；跨页续行在页首贴左缘。
    raw_blocks: list[list[dict]] = []
    for seg in segments:
        if not raw_blocks:
            raw_blocks.append([seg])
            continue
        current = raw_blocks[-1]
        prev = current[-1]
        cur_size = _median_or_none(
            [float(s["font_size_pt"]) for s in current]
        ) or float(seg["font_size_pt"])
        cur_font = str(current[0].get("font_norm") or "")
        same_font = (
            not cur_font
            or not seg.get("font_norm")
            or _same_font_family(seg.get("font_norm"), cur_font)
        )
        prev_full = float(prev["x1"]) >= float(prev["right_edge"]) - 25.0
        append = False
        if (
            seg["page"] == prev["page"]
            and float(seg["baseline_top"]) - float(prev["baseline_top"]) > 2.5
        ):
            dy = float(seg["baseline_top"]) - float(prev["baseline_top"])
            pitches = [
                float(b["baseline_top"]) - float(a["baseline_top"])
                for a, b in zip(current, current[1:])
                if a["page"] == b["page"]
            ]
            established = _median_or_none(pitches)
            if (
                prev_full
                and abs(float(seg["font_size_pt"]) - cur_size) <= 0.3
                and same_font
            ):
                if established is None:
                    prev_text = str(prev.get("text") or "").lstrip()
                    cont_x_ok = (
                        abs(float(seg["x0"]) - margin_pt) <= 2.5
                        or abs(float(seg["x0"]) - float(prev["x0"])) <= 2.5
                        or prev_text[:1] in ("•", "·", "●", "▪", "◦", "‣")
                    )
                    if (
                        0.6 * float(seg["font_size_pt"])
                        <= dy
                        <= 3.2 * float(seg["font_size_pt"])
                        and cont_x_ok
                    ):
                        append = True
                elif abs(dy - established) <= 1.5:
                    append = True
        elif seg["page"] != prev["page"]:
            if (
                prev_full
                and abs(float(seg["font_size_pt"]) - cur_size) <= 0.3
                and same_font
                and abs(float(seg["x0"]) - margin_pt) <= 2.5
                and not seg.get("same_baseline_sibling")
            ):
                append = True
        if append:
            current.append(seg)
        else:
            raw_blocks.append([seg])
    # 逐块测量与偏差。
    tol = TYPOGRAPHY_TOLERANCES_PT
    blocks: list[dict] = []
    for index, segs in enumerate(raw_blocks, 1):
        kind = _classify_block(
            segs,
            margin_pt=margin_pt,
            expected_fs=fs,
            expected_indent_pt=expected_indent_pt,
            body_norm=body_norm,
            heading_norm=heading_norm,
        )
        size = _weighted_median_or_none(
            [
                (
                    float(s["font_size_pt"]),
                    float(max(1, len(s["text"].strip()))),
                )
                for s in segs
            ]
        )
        pitches = [
            round(float(b["baseline_top"]) - float(a["baseline_top"]), 2)
            for a, b in zip(segs, segs[1:])
            if a["page"] == b["page"]
        ]
        pitch = _median_or_none(pitches)
        if len(segs) >= 2:
            cont_x0 = _median_or_none([float(s["x0"]) for s in segs[1:]])
            indent = (
                round(float(segs[0]["x0"]) - float(cont_x0), 2)
                if cont_x0 is not None
                else None
            )
        else:
            indent = round(float(segs[0]["x0"]) - margin_pt, 2)
        deviations = {
            "font_size_pt": round(float(size) - fs, 2) if size is not None else None,
            "pitch_pt": round(float(pitch) - float(target_pitch_pt), 2)
            if (pitch is not None and target_pitch_pt is not None)
            else None,
            "indent_pt": round(float(indent) - expected_indent_pt, 2)
            if indent is not None
            else None,
        }
        problems: list[str] = []
        if kind == "body":
            if size is not None and abs(deviations["font_size_pt"] or 0.0) > tol["font_size"]:
                problems.append(
                    f"字号实测 {size}pt 与期望 {fs}pt 差超过测量容差 ±{tol['font_size']}pt"
                )
            if (
                pitch is not None
                and target_pitch_pt is not None
                and abs(deviations["pitch_pt"] or 0.0) > tol["pitch"]
            ):
                problems.append(
                    f"行基线距实测 {pitch}pt 与期望 {target_pitch_pt}pt 差超过测量容差 ±{tol['pitch']}pt"
                )
            if indent is not None and abs(deviations["indent_pt"] or 0.0) > tol["indent"]:
                problems.append(
                    f"首行缩进实测 {indent}pt 与期望 {expected_indent_pt}pt 差超过测量容差 ±{tol['indent']}pt"
                )
        pages_in_block = sorted({int(s["page"]) for s in segs})
        blocks.append(
            {
                "index": index,
                "kind": kind,
                "page": pages_in_block[0] if pages_in_block else None,
                "pages": pages_in_block,
                "text": str(segs[0]["text"]).strip()[:40],
                "lines": len(segs),
                "measured": {
                    "font_size_pt": size,
                    "pitch_pt": pitch,
                    "indent_pt": indent,
                },
                "deviations": deviations,
                "samples": {
                    "lines": len(segs),
                    "pitch_pairs": len(pitches),
                    "indent_pairs": 1 if len(segs) >= 2 else 0,
                },
                "problems": problems,
                "status": "failed" if problems else "measured",
            }
        )
    body_blocks = [b for b in blocks if b["kind"] == "body"]
    # 聚合 measured 仅供报告兼容（判定不用聚合值，见 _typography_verdict 逐块规则）。
    all_pitches = [
        p
        for b in body_blocks
        for p in [
            round(float(bb["baseline_top"]) - float(aa["baseline_top"]), 2)
            for aa, bb in zip(
                raw_blocks[int(b["index"]) - 1],
                raw_blocks[int(b["index"]) - 1][1:],
            )
            if aa["page"] == bb["page"]
        ]
    ]
    problems_top: list[str] = []
    if body_norm and font_found is False:
        problems_top.append(
            f"正文字体「{font_body}」未在 PDF 文字对象中发现（字体缺失或静默回退），排版几何未验证"
        )
    measured = {
        "font_size_pt": _weighted_median_or_none(
            [
                (
                    float(b["measured"]["font_size_pt"]),
                    float(max(1, b["lines"])),
                )
                for b in body_blocks
                if b["measured"].get("font_size_pt") is not None
            ]
        ),
        "pitch_pt": _median_or_none(all_pitches),
        "indent_pt": _median_or_none(
            [
                float(b["measured"]["indent_pt"])
                for b in body_blocks
                if b["lines"] >= 2 and b["measured"].get("indent_pt") is not None
            ]
        )
        or _median_or_none(
            [
                float(b["measured"]["indent_pt"])
                for b in body_blocks
                if b["measured"].get("indent_pt") is not None
            ]
        ),
    }
    return {
        "status": "measured",
        "tool": tool,
        "measured": measured,
        "samples": {
            "body_lines": sum(int(b["lines"]) for b in body_blocks),
            "pitch_pairs": len(all_pitches),
            "indent_pairs": sum(
                1 for b in body_blocks if int(b["lines"]) >= 2
            ),
            "pages_checked": pages_checked,
            "body_blocks": len(body_blocks),
            "blocks": len(blocks),
        },
        "blocks": blocks,
        "font_found": font_found,
        "problems": problems_top,
        "_indent_em": float(indent_em),
    }


def _typography_verdict(expected: dict, measured_block: dict) -> tuple[str, list[str]]:
    """逐块判定（R3-04）：返回 (passed/failed/unverified, problems)。

    - 任一正文块字号（±0.1pt）/行距（±0.5pt）/缩进（±0.5pt）超容差即 failed，
      不用全篇聚合中位数掩盖局部错误；
    - 配置正文字体未出现在 PDF 文字对象中、无正文块或工具不可用为 unverified；
    - 无 blocks 键的旧聚合形状保持旧阈值规则（兼容既有纯判定单测）。
    """
    problems: list[str] = []
    failed = False
    unverified = False
    tol = TYPOGRAPHY_TOLERANCES_PT
    if measured_block.get("status") == "unverified" and not measured_block.get(
        "blocks"
    ):
        return "unverified", list(
            measured_block.get("problems") or ["排版几何未验证"]
        )
    if measured_block.get("font_found") is False:
        # 配置字体未出现在 PDF 中（静默回退到其他字体）：实测块数值属于回退
        # 字体，与期望字体的校准目标不可比，直接 unverified，不得进入逐块
        # failed 判定（S01：CI 开源替代字体环境下 strict 用例须 unverified）。
        carried = [
            p for p in (measured_block.get("problems") or []) if "字体" in str(p)
        ]
        return "unverified", list(
            carried or ["配置正文字体未在 PDF 文字对象中发现，排版几何未验证"]
        )
    blocks = measured_block.get("blocks")
    if blocks is not None:
        body_blocks = [b for b in blocks if b.get("kind") == "body"]
        if not body_blocks:
            unverified = True
            problems.append("无正文块样本（正文页未识别到正文段），排版几何未验证")
        else:
            expected_pitch = expected.get("pitch_pt")
            expected_indent = expected.get("indent_pt")
            if expected_pitch is None:
                unverified = True
                problems.append("行距模式无校准目标基线距，行距未验证（仅报告实测值）")
            if expected_indent is None:
                unverified = True
                problems.append("无期望缩进值，首行缩进未验证")
            any_pitch = False
            any_indent = False
            for idx, block in enumerate(body_blocks, 1):
                measured = block.get("measured") or {}
                label = f"正文块#{idx}"
                if block.get("page") is not None:
                    label += f"(p.{block.get('page')})"
                sample_text = str(block.get("text") or "").strip()
                if sample_text:
                    label += f"「{sample_text[:16]}」"
                block_failed = False
                got_size = measured.get("font_size_pt")
                if got_size is None:
                    unverified = True
                    problems.append(f"{label}无字号样本，未验证")
                elif abs(float(got_size) - float(expected["font_size_pt"])) > tol[
                    "font_size"
                ]:
                    block_failed = True
                    failed = True
                    problems.append(
                        f"{label}字号实测 {got_size}pt 与期望 "
                        f"{expected['font_size_pt']}pt 差超过测量容差 ±{tol['font_size']}pt"
                    )
                got_pitch = measured.get("pitch_pt")
                if expected_pitch is not None and got_pitch is not None:
                    any_pitch = True
                    if abs(float(got_pitch) - float(expected_pitch)) > tol["pitch"]:
                        block_failed = True
                        failed = True
                        problems.append(
                            f"{label}行基线距实测 {got_pitch}pt 与期望 "
                            f"{expected_pitch}pt 差超过测量容差 ±{tol['pitch']}pt"
                        )
                got_indent = measured.get("indent_pt")
                if expected_indent is not None and got_indent is not None:
                    any_indent = True
                    if abs(float(got_indent) - float(expected_indent)) > tol[
                        "indent"
                    ]:
                        block_failed = True
                        failed = True
                        problems.append(
                            f"{label}首行缩进实测 {got_indent}pt 与期望 "
                            f"{expected_indent}pt 差超过测量容差 ±{tol['indent']}pt"
                        )
                # 测量层逐块 problems（如块内行距分布异常）兜底：重算未覆盖时并入。
                if (
                    not block_failed
                    and block.get("status") == "failed"
                    and block.get("problems")
                ):
                    failed = True
                    problems.extend(
                        f"{label}{item}" for item in block.get("problems") or []
                    )
            if expected_pitch is not None and not any_pitch:
                unverified = True
                problems.append(
                    "行距样本不足（所有正文块均无同段连续行对），基线距未验证"
                )
            if expected_indent is not None and not any_indent:
                unverified = True
                problems.append(
                    "首行缩进样本不足（所有正文块均无段首样本），缩进未验证"
                )
    else:
        measured = measured_block.get("measured") or {}
        samples = measured_block.get("samples") or {}
        got_size = measured.get("font_size_pt")
        if got_size is None or int(samples.get("body_lines") or 0) < 1:
            unverified = True
            problems.append("正文字号无可用样本（正文页无含汉字的正文行），未验证")
        elif abs(float(got_size) - float(expected["font_size_pt"])) > tol["font_size"]:
            failed = True
            problems.append(
                f"正文字号实测 {got_size}pt 与期望 {expected['font_size_pt']}pt 差超过测量容差 ±{tol['font_size']}pt"
            )
        expected_pitch = expected.get("pitch_pt")
        got_pitch = measured.get("pitch_pt")
        if expected_pitch is None:
            unverified = True
            problems.append("行距模式无校准目标基线距，行距未验证（仅报告实测值）")
        elif got_pitch is None or int(samples.get("pitch_pairs") or 0) < 3:
            unverified = True
            problems.append("行距样本不足（同段连续正文行对少于 3），基线距未验证")
        elif abs(float(got_pitch) - float(expected_pitch)) > tol["pitch"]:
            failed = True
            problems.append(
                f"行基线距实测 {got_pitch}pt 与期望 {expected_pitch}pt 差超过测量容差 ±{tol['pitch']}pt"
            )
        got_indent = measured.get("indent_pt")
        if got_indent is None or int(samples.get("indent_pairs") or 0) < 2:
            unverified = True
            problems.append("首行缩进样本不足（段首-次行满行对少于 2），缩进未验证")
        elif abs(float(got_indent) - float(expected["indent_pt"])) > tol["indent"]:
            failed = True
            problems.append(
                f"首行缩进实测 {got_indent}pt 与期望 {expected['indent_pt']}pt 差超过测量容差 ±{tol['indent']}pt"
            )
    if failed:
        return "failed", problems
    if unverified:
        return "unverified", problems
    return "passed", problems


def build_document(
    project_dir: Path, compile_pdf: bool = True
) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="build-document"):
        state = load_state(root)
        config, typography = _load_config(root, DEFAULTS)
        inputs = None
        for chapter in config["chapters"]:
            if chapter.get("landscape") or any(
                chapter.get(key, "a4") != "a4" for key in ("paper", "insert_paper")
            ):
                raise DocumentBuildError("paper_invalid", "章节只支持 A4 纵向", {"chapter_id": chapter.get("id")})
        if compile_pdf:
            for chapter in config["chapters"]:
                if not safe_project_path(root, chapter["path"]).is_file():
                    raise DocumentBuildError("chapter_missing", f"章节文件不存在: {chapter['path']}")
            inputs = {"version": 1, **source_inputs(root, config), "authoring": authoring_inputs(root)}
            if _load_config(root, DEFAULTS)[0] != config:
                raise DocumentBuildError("build_inputs_changed", "读取配置时输入发生变化")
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
        try:
            reset_project_output_directory(root, "typesetting/document/chapters")
        except ProjectError as exc:
            raise DocumentBuildError(exc.code, str(exc), exc.details) from exc
        includes, warnings, md_totals, markdown_paths = _prepare_chapters(root, config, out_dir)

        template = resource_root("templates") / "document" / "base.typ"
        if not template.is_file():
            raise DocumentBuildError("template_missing", "缺少文字型模板 base.typ")
        shutil.copyfile(template, out_dir / "base.typ")
        components = resource_root("templates") / "document" / "components.typ"
        if components.is_file():
            shutil.copyfile(components, out_dir / "components.typ")
        atomic_write_json(out_dir / "document.json", config)
        anonymous = config.get("bid_mode") == "anonymous"
        left = config.get("margin_left_cm", config["margin_x_cm"]) + config.get("gutter_cm", 0)
        right = config.get("margin_right_cm", config["margin_x_cm"])
        top = config.get("margin_top_cm", config["margin_y_cm"])
        bottom = config.get("margin_bottom_cm", config["margin_y_cm"])
        if left + right >= 21 or top + bottom >= 29.7:
            raise DocumentBuildError("margin_invalid", "页边距及装订线已超出 A4 可用范围")
        scope = config.get("page_count_scope", "all")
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
            f"  body-leading: {json.dumps(float(typography['leading_em']))},",
            "  first-indent: config.first_line_indent_em,",
            "  margin-x: config.margin_x_cm,",
            "  margin-y: config.margin_y_cm,",
            f"  margins: (left: {left}cm, right: {right}cm, top: {top}cm, bottom: {bottom}cm),",
            f"  hide-cover-number: {str(scope != 'all').lower()},",
            f"  restart-body: {str(config.get('restart_body', False)).lower()},",
            '  front-numbering: config.at("front_numbering", default: none),',
            "  show-cover: config.allow_cover,",
            "  show-toc: config.allow_toc,",
            f"  show-figure-index: {str(bool(config.get('show_figure_index', True))).lower()},",
            "  heading-bold: config.allow_bold,",
            ")",
            "",
        ]
        for chapter, include in zip(config["chapters"], includes):
            main.append(
                '#metadata((chapter_id: '
                + json.dumps(str(chapter.get("id") or ""), ensure_ascii=False)
                + ', title: '
                + json.dumps(str(chapter.get("title") or ""), ensure_ascii=False)
                + "))"
            )
            main.append(include)
            main.append("")
        main.append("")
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

            def compile_once() -> set[str]:
                proc = subprocess.run(
                    [typst, "compile", "--deps", "-", "--root", str(root),
                     str(out_dir / "main.typ"), str(pdf_path)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                )
                if proc.returncode:
                    raise DocumentBuildError("pdf_build_failed", "Typst 编译失败",
                                             {"stderr": (proc.stderr or "")[:1000]})
                try:
                    return compiler_paths(root, proc.stdout)
                except (KeyError, TypeError, ValueError, OSError) as exc:
                    raise DocumentBuildError("build_dependencies_invalid", "请检查 Typst 依赖及工程路径") from exc

            generated = {"typesetting/document/" + name for name in (
                "main.typ", "base.typ", "components.typ", "document.json"
            )}
            generated.update(p.relative_to(root).as_posix() for p in (out_dir / "chapters").glob("*.typ"))
            before = project_hashes(root, generated)
            used = compile_once()
            if used - generated:
                before.update(project_hashes(root, used - generated))
                if compile_once() != used:
                    raise DocumentBuildError("build_inputs_changed", "编译时依赖清单发生变化")
            if (inputs is None or inputs != {"version": 1, **source_inputs(root, config),
                                            "authoring": authoring_inputs(root)}
                    or before != project_hashes(root, before)):
                raise DocumentBuildError("build_inputs_changed", "编译时输入发生变化，请重新构建")
            inputs["compiler"] = {name: before[name] for name in sorted(used)}
            inputs["typst"] = subprocess.check_output([typst, "--version"], encoding="utf-8", timeout=10).strip()
            from pypdf import PdfReader

            reader = PdfReader(str(pdf_path))
            from .delivery import non_a4_pages

            invalid = non_a4_pages(reader)
            if invalid:
                raise DocumentBuildError("paper_invalid", "成稿含非 A4 页面", {"pages": invalid})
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
                        "--root",
                        str(root),
                        expression,
                        "--format",
                        "json",
                        "--in",
                        str(out_dir / "main.typ"),
                    ],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=90,
                )
                if proc_eval.returncode == 0:
                    try:
                        raw = json.loads(proc_eval.stdout)
                        metadata_pages = [r for r in raw if isinstance(r, dict)]
                    except json.JSONDecodeError:
                        metadata_pages = []
        chapter_pages: dict[str, int] = {}
        # 同一 block_id 可多次出现（跨页/多处引用），保留全部页码而非后写覆盖。
        block_pages: dict[str, set[int]] = {}
        for record in metadata_pages:
            value = record.get("value") or {}
            page = record.get("page")
            if not isinstance(page, int):
                continue
            if value.get("chapter_id"):
                chapter_pages.setdefault(str(value["chapter_id"]), page)
            if value.get("block_id"):
                block_pages.setdefault(str(value["block_id"]), set()).add(page)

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

        # PDF 排版几何检查：字号/基线距/首行缩进以最终 PDF 为准（非配置宣称）。
        expected_typo = {
            "font_size_pt": float(config.get("font_size_pt") or 10.5),
            "pitch_pt": typography.get("target_pitch_pt"),
            "indent_pt": round(
                float(config.get("first_line_indent_em") or 0)
                * float(config.get("font_size_pt") or 10.5),
                2,
            ),
        }
        if compile_pdf and pdf_path.is_file():
            starts = [
                int(entry["start_page"])
                for entry in page_index
                if isinstance(entry.get("start_page"), int)
            ]
            if starts:
                body_start_page = min(starts)
            else:
                body_start_page = (
                    1
                    + (1 if config.get("allow_cover", True) else 0)
                    + (1 if config.get("allow_toc", True) else 0)
                )
            measured_block = _measure_typography(
                pdf_path,
                font_size_pt=float(config.get("font_size_pt") or 10.5),
                indent_em=float(config.get("first_line_indent_em") or 0),
                body_start_page=body_start_page,
                margin_x_cm=left,
                margin_right_cm=right,
                margin_bottom_cm=bottom,
                target_pitch_pt=typography.get("target_pitch_pt"),
                font_body=str(config.get("font_body") or "SimSun"),
                font_heading=str(config.get("font_heading") or ""),
                margin_y_cm=top,
            )
            measured_block.pop("_indent_em", None)
            if measured_block.get("status") == "measured":
                verdict, problems = _typography_verdict(expected_typo, measured_block)
            else:
                verdict, problems = "unverified", list(
                    measured_block.get("problems") or ["排版几何未验证"]
                )
            typography_checks = {
                "status": verdict,
                "tool": measured_block.get("tool"),
                "mode": typography.get("mode"),
                "multiple": typography.get("multiple"),
                "exact_pt": typography.get("exact_pt"),
                "leading_em": typography.get("leading_em"),
                "legacy_line_spacing_used": bool(
                    typography.get("legacy_line_spacing_used")
                ),
                "calibration": typography.get("calibration"),
                "expected": expected_typo,
                "measured": measured_block.get("measured") or {},
                "tolerances_pt": dict(TYPOGRAPHY_TOLERANCES_PT),
                "samples": measured_block.get("samples") or {},
                "blocks": measured_block.get("blocks") or [],
                "font_found": measured_block.get("font_found"),
                "problems": problems,
            }
            if verdict == "failed":
                issues.append(
                    {
                        "code": "typography_failed",
                        "severity": "error",
                        "problems": problems,
                        "expected": expected_typo,
                        "measured": measured_block.get("measured") or {},
                        "blocks": [
                            b
                            for b in (measured_block.get("blocks") or [])
                            if b.get("problems")
                        ],
                        "message": "PDF 排版几何与配置不一致: " + "; ".join(problems),
                    }
                )
            elif verdict == "unverified":
                issues.append(
                    {
                        "code": "typography_unverified",
                        "severity": "error" if typography.get("strict_format") else "warning",
                        "problems": problems,
                        "message": "PDF 排版几何未验证: " + "; ".join(problems),
                    }
                )
        else:
            typography_checks = {
                "status": "skipped",
                "tool": None,
                "mode": typography.get("mode"),
                "multiple": typography.get("multiple"),
                "exact_pt": typography.get("exact_pt"),
                "leading_em": typography.get("leading_em"),
                "legacy_line_spacing_used": bool(
                    typography.get("legacy_line_spacing_used")
                ),
                "calibration": typography.get("calibration"),
                "expected": expected_typo,
                "measured": {},
                "tolerances_pt": dict(TYPOGRAPHY_TOLERANCES_PT),
                "samples": {},
                "blocks": [],
                "font_found": None,
                "problems": ["未编译 PDF，跳过排版几何检查"],
            }
        if typography.get("legacy_line_spacing_used"):
            issues.append(
                {
                    "code": "typography_legacy_line_spacing",
                    "severity": "warning",
                    "message": "旧字段 line_spacing 已按历史语义作 Typst leading 兼容读取（不等价于 Word 倍数），请迁移到 line_spacing_mode",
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
        reconciliation = _reconcile_markdown(md_totals, markdown_paths)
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
        counted = pages
        if pages is not None:
            excluded = int(scope == "exclude_cover" and config["allow_cover"])
            if scope == "body":
                if not chapter_pages:
                    raise DocumentBuildError("body_start_missing", "未定位首章，无法核算正文页数")
                excluded = min(chapter_pages.values()) - 1
            counted = pages - excluded
        if max_pages and counted is not None and counted > int(max_pages):
            issues.append(
                {
                    "code": "page_limit_exceeded",
                    "severity": "error",
                    "pages": pages,
                    "max_pages": int(max_pages),
                    "message": f"计入 {counted} 页，超过配置上限 {max_pages}",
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
        response = None
        if compile_pdf and (config.get("response_plan") or (root / "data/authoring.json").exists()):
            from ..requirements.response_plan import response_index

            try:
                plan = json.loads((root / "analysis/authoring-result.json").read_bytes())
                hashes = inputs["authoring"]
                if (plan["request_sha256"] != hashes["data/authoring.json"] or plan["conflicts"]
                        or plan["register"]["pending"] or not config.get("response_plan")
                        or any(hashes.get(k) != v for k, v in plan["register"]["inputs"].items())):
                    raise ValueError("组稿依据已变化或存在待核项")
                response = response_index(root, plan, block_pages, page_texts)
                if response["blockers"]:
                    issues.append({"code": "response_incomplete", "severity": "error",
                                   "message": "必答条款缺少正文、有效证据或负责人及页数预算"})
                baseline = json.loads((root / "analysis/authoring-base.json").read_bytes())
                if not baseline or not baseline.keys() <= {ch["path"] for ch in config["chapters"]}:
                    raise ValueError("组稿章节缺失")
                for rel, expected in baseline.items():
                    if safe_project_path(root, rel).read_text(encoding="utf-8") != expected:
                        issues.append({"code": "manual_revision", "severity": "error", "path": rel,
                                       "message": "人工改稿须重新核对承诺及响应依据"})
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise DocumentBuildError("response_plan_invalid", "请复核编制资料并重新组稿") from exc
        blockers = any(i["severity"] == "error" for i in issues)

        # pages/pdf_pages 为同一升序去重列表（全部出现页）；page 为最小页，
        # 保留以兼容既有消费者（benchmark、旧报告读取方）。
        block_index = [
            {
                "block_id": block_id,
                "page": min(pages),
                "pages": sorted(pages),
                "pdf_pages": sorted(pages),
            }
            for block_id, pages in sorted(block_pages.items())
            if pages
        ]
        pdf_sha256 = None
        if compile_pdf:
            with pdf_path.open("rb") as stream:
                pdf_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        report = {
            "generated_at": utc_now(),
            "pdf_sha256": pdf_sha256,
            "build_inputs": inputs,
            "response_index": response,
            "page_count_scope": scope,
            "counted_pages": counted if compile_pdf else None,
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
            "typography_checks": typography_checks,
            "issues": issues,
            "blockers": blockers,
        }
        atomic_write_json(root / "build" / "document" / "report.json", report)
        atomic_write_json(root / "build" / "document" / "page-index.json", page_index)
        atomic_write_json(
            root / "build" / "document" / "block-page-index.json", block_index
        )

        stage = state.setdefault("stages", {}).setdefault(
            "typesetting",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        _kept = [
            a for a in stage.get("artifacts", [])
            if not str(a.get("path", "")).startswith("build/document/")
            and a.get("artifact_id") != "document-main"
        ]
        _doc_artifacts = [
            {"artifact_id": "document-main", "path": "typesetting/document/main.typ"},
            {"artifact_id": "document-report", "path": "build/document/report.json"},
            {"artifact_id": "document-page-index", "path": "build/document/page-index.json"},
            {"artifact_id": "document-block-page-index", "path": "build/document/block-page-index.json"},
        ]
        if compile_pdf:
            _doc_artifacts.append(
                {"artifact_id": "document-pdf", "path": "build/document/main.pdf"}
            )
        stage["artifacts"] = _kept + _doc_artifacts
        save_state(root, state)
        return report
