"""书籍来源清册、页索引与页路由（S28）。

边界（与任务书 S28、K01 一致）：
- 只访问私有配置（``reflib.config.load_config`` 显式读取）列出的根；
  符号链接/ junction 解析后越出根的条目只登记类别，不读取内容；
- 枚举筛查顺序：云占位（文件名后缀链或 Windows 离线属性，不触发下载）、
  超限（沿用 sources 的 256 MiB 守卫，stat 后即拒、不读全文哈希）、
  空文件、加密、损坏；其余可读 PDF 按 SHA-256 建稳定来源 ID
  （``book_contracts.book_source_id``，与文件名无关）；
- 页索引：物理页从 1 起；印刷页码（页面上可见的页脚/页眉号码）与
  PDF 标签分列，任一未见都留 ``None``，不互相冒充；
- 页块坐标：显示坐标系（左上原点、单位 pt、已应用页面旋转），
  存 bbox、旋转、阅读次序、图号/表号、标题与跨页引用；
  原页坐标到裁剪图像素的变换由 ``crop_transform`` 给出；
- 页处置状态严格使用共享契约 ``PAGE_STATUSES`` 并互斥，
  合计必须等于清册总页数（``validate_inventory_totals`` 硬校验）；
  原生层判断标记（``no_text_layer``/``chart_candidate``/
  ``order_uncertain``）另存 ``flags``，不被处理状态覆盖；
- 隐私：本模块返回的完整清册含相对路径与逐页文本，只能写本机
  私有工作区；``public_inventory_summary`` 白名单输出聚合计数，
  永不含路径、文件名、书名、目录标题与正文。

后端：优先 pypdfium2（与任务书逐页盘点同源、速度可控），
不可用时回退 pypdf（visitor 近似坐标并显式标注 ``bbox_approx``）。
加密/损坏探针统一走 pypdf（只打开结构，不读页内容、不解密）。
"""

from __future__ import annotations

import copy
import os
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from ..ingest.indexer import sha256_file
from ..reflib.config import LibraryConfig, ReferenceRoot
from ..reflib.indexer import SKIP_DIR_NAMES, is_placeholder_name
from ..workflow.state import is_link_or_junction
from .book_contracts import (
    BOOK_CONTRACT_VERSION,
    block_id,
    book_source_id,
    page_id,
    page_status_counts,
)
from .sources import MAX_SOURCE_SIZE_BYTES

BOOK_INVENTORY_VERSION = "book-inventory/1"
# 与 sources.MAX_SOURCE_SIZE_BYTES 同值；模块级常量便于测试 monkeypatch 调小。
MAX_BOOK_SIZE_BYTES = MAX_SOURCE_SIZE_BYTES
DEFAULT_EXTENSIONS: tuple[str, ...] = (".pdf",)
# 邻页路由传播的最远距离（页）；超出则该页保持未路由，不猜测。
NEIGHBOR_ROUTE_MAX_GAP = 25
SAMPLE_CATEGORIES: tuple[str, ...] = (
    "body",
    "two_column",
    "caption",
    "table",
    "formula",
    "low_res",
    "blank",
)


class BookRoutingError(RuntimeError):
    """书籍清册/路由错误，``code`` 为稳定机器码（沿用契约错误码命名）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _size_limit() -> int:
    """生效的大小上限：模块常量被 monkeypatch 调小即生效。"""
    value = globals().get("MAX_BOOK_SIZE_BYTES", MAX_SOURCE_SIZE_BYTES)
    return int(value)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _round2(value: float) -> float:
    return round(float(value), 2)


def _is_offline_placeholder(path: Path) -> bool:
    """Windows 云文件离线属性（FILE_ATTRIBUTE_OFFLINE=0x1000）只读探测。"""
    try:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & 0x1000)


# ---------------------------------------------------------------------------
# 基础信号与纯函数（合成夹具可直接验证，不依赖真实 PDF）
# ---------------------------------------------------------------------------

def count_alnum(text: str) -> int:
    """Unicode 字母/数字计数（与基线盘点口径一致，忽略标点空白）。"""
    return sum(1 for ch in text or "" if ch.isalnum())


def garbled_text_layer(text: str) -> bool:
    """原生文字层乱码判据：替换字符或控制字符占比过高。

    只判「层不可信、需重识别」，不修复文本；阈值与占比在 docs 记录。
    """
    content = text or ""
    if not content.strip():
        return False
    replacement = content.count("\ufffd")
    control = sum(
        1
        for ch in content
        if unicodedata.category(ch) == "Cc" and ch not in "\n\r\t"
    )
    total = max(len(content), 1)
    return replacement > max(2, 0.03 * total) or control > 0.03 * total


_FIGURE_NO_RE = re.compile(r"(?:图|Figure|Fig\.?)\s*([0-9]+(?:[.\-][0-9]+)*)", re.IGNORECASE)
_TABLE_NO_RE = re.compile(r"(?:表|Table)\s*([0-9]+(?:[.\-][0-9]+)*)", re.IGNORECASE)
_CAPTION_RE = re.compile(
    r"^\s*(?:图|表|Figure|Fig\.?|Table)\s*[0-9]+(?:[.\-][0-9]+)*\b", re.IGNORECASE
)
_REF_RE = re.compile(
    r"(?:参见|如图|如表|按图|按表|见|及|、)\s*(图|表)\s*([0-9]+(?:[.\-][0-9]+)*)"
)
_FORMULA_CHARS = set("±≤≥√∑∫ΦπφΔμ×÷αβγ")
_CHAPTER_HEADING_RE = re.compile(
    r"^第\s*[一二三四五六七八九十百0-9]+\s*[章节篇部].{0,60}$"
)
_NUMBERED_HEADING_RE = re.compile(r"^\d+(?:\.\d+){0,3}\s+\S.{0,58}$")


def extract_figure_no(text: str) -> str | None:
    match = _FIGURE_NO_RE.search(text or "")
    return match.group(1) if match else None


def extract_table_no(text: str) -> str | None:
    match = _TABLE_NO_RE.search(text or "")
    return match.group(1) if match else None


def is_caption_text(text: str) -> bool:
    stripped = (text or "").strip()
    return bool(stripped) and len(stripped) <= 140 and bool(_CAPTION_RE.search(stripped))


def is_formula_text(text: str) -> bool:
    """公式候选：数学符号较多且含数字，不认定公式语义。"""
    stripped = (text or "").strip()
    if not stripped or len(stripped) > 160:
        return False
    symbol_hits = sum(1 for ch in stripped if ch in _FORMULA_CHARS)
    has_digit = any(ch.isdigit() for ch in stripped)
    has_operator = bool(re.search(r"[=<>+\-*/]", stripped))
    return has_digit and has_operator and (symbol_hits >= 1 or "=" in stripped)


def looks_like_table_row(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped:
        return False
    if stripped.count("|") >= 2:
        return True
    if "\t" in stripped:
        return True
    # 连续两个以上空格分隔的 3 列以上短字段（合成/原生层常见排表方式）
    parts = [p for p in re.split(r"\s{2,}", stripped) if p]
    return len(parts) >= 3 and all(len(p) <= 30 for p in parts)


def classify_block_kind(text: str, *, font_size_est: float | None, median_font_size: float | None) -> str:
    """行级块分类（确定性启发，只给候选类型，不认定语义）。"""
    stripped = (text or "").strip()
    if not stripped:
        return "paragraph"
    if is_caption_text(stripped):
        return "caption"
    if _CHAPTER_HEADING_RE.match(stripped) or _NUMBERED_HEADING_RE.match(stripped):
        return "heading"
    if (
        font_size_est
        and median_font_size
        and font_size_est >= 1.4 * median_font_size
        and len(stripped) <= 60
    ):
        return "heading"
    if is_formula_text(stripped):
        return "formula"
    if looks_like_table_row(stripped):
        return "table_row"
    return "paragraph"


def classify_page_signals(
    *,
    alnum_chars: int,
    text_chars: int,
    garbled: bool,
    extract_failed: bool,
    image_count: int,
    image_area_ratio: float,
    order_uncertain: bool,
    chart_candidate: bool,
    has_caption: bool,
    has_figure_ref: bool,
    needs_review: bool = False,
) -> tuple[str, list[str], list[str]]:
    """页处置分类（互斥）。返回 (status, reasons, flags)。

    优先级：失败 > 待复核信号 > 无字 > 乱码 > 缺图注 > 混排多栏 >
    图重短文本（图版/待识别）> 原生通过。``flags`` 保留 pdf.py 原判断，
    与状态分列存储。低清、无图注区域等局部信号只进 reasons/flags，
    整页状态由上述规则决定（局部待识别在 reasons 中以
    ``local_pending:*`` 标明，供 S29 按区域补识别）。
    """
    flags: list[str] = []
    if alnum_chars == 0 and not extract_failed:
        flags.append("no_text_layer")
    if chart_candidate:
        flags.append("chart_candidate")
    if order_uncertain:
        flags.append("order_uncertain")

    if extract_failed:
        return "failed", ["extract_failed"], flags
    if needs_review:
        return "review_required", ["upstream_review_signal"], flags
    if alnum_chars == 0:
        if image_count > 0:
            # 无字有图像：可能是扫描正文或图版，未识别前不冒充空白/图版
            return "ocr_pending", ["no_text_with_images"], flags
        # 无文本、无图像对象：疑似空白（判据保留，抽样时复核）
        return "blank", ["suspected_blank:no_text_no_image"], flags
    if garbled:
        return "ocr_pending", ["garbled_text_layer", "local_pending:full_page"], flags
    missing_caption = (
        image_count > 0 and image_area_ratio >= 0.10 and has_figure_ref and not has_caption
    )
    if missing_caption:
        return "ocr_pending", ["missing_caption", "local_pending:caption_region"], flags
    if order_uncertain:
        return "ocr_pending", ["order_uncertain_multicolumn", "local_pending:layout"], flags
    if alnum_chars < 80 and image_area_ratio >= 0.35:
        if has_caption:
            return "image_plate", ["chart_with_caption"], flags
        return "ocr_pending", ["mixed_text_image_no_caption", "local_pending:image_region"], flags
    reasons = ["short_text"] if alnum_chars < 80 else []
    return "native_ok", reasons, flags


_PRINTED_TOKEN_RE = re.compile(r"^\[?((?:\d{1,4})|(?:[ivxlcdm]{1,6}))\]?$", re.IGNORECASE)


def extract_printed_page(lines: list[tuple[str, dict | None]], page_height: float) -> str | None:
    """从页眉/页脚孤立号码行提取印刷页码；无可见号码留 ``None``。

    ``lines`` 为 (文本, bbox)；bbox 为 None（无坐标后端）时不猜测位置，
    只接受整页文本的首/末行且为孤立号码。
    """
    if not lines or not page_height:
        return None
    indexed = list(enumerate(lines))
    # 先看底部、再看顶部（多数书籍页码在页脚）
    candidates: list[tuple[str, dict | None]] = []
    head_text, head_bbox = lines[0]
    tail_text, tail_bbox = lines[-1]
    candidates.append((tail_text, tail_bbox))
    if len(lines) > 1:
        candidates.append((head_text, head_bbox))
    for text, bbox in candidates:
        match = _PRINTED_TOKEN_RE.match((text or "").strip())
        if not match:
            continue
        if bbox is not None:
            top = float(bbox.get("top", 0))
            bottom = float(bbox.get("bottom", top))
            near_edge = top <= 0.12 * page_height or bottom >= 0.88 * page_height
            if not near_edge:
                continue
        return match.group(1)
    return None


def crop_transform(
    page_size_pt: tuple[float, float],
    rotation: int,
    crop_bbox: dict,
    dpi: int = 200,
) -> dict:
    """原页显示坐标（左上原点 pt）到裁剪图像素的变换。

    渲染器须先按页面 ``rotation`` 生成显示方向页面，再按本矩阵裁剪；
    矩阵为 [a,b,c,d,e,f]（x' = a*x + c*y + e，y' = b*x + d*y + f）。
    """
    scale = float(dpi) / 72.0
    x0 = float(crop_bbox["x0"])
    top = float(crop_bbox["top"])
    x1 = float(crop_bbox["x1"])
    bottom = float(crop_bbox["bottom"])
    return {
        "space": "display_pt_top_left",
        "rotation": int(rotation) % 360,
        "dpi": int(dpi),
        "scale": _round2(scale) if scale == round(scale, 2) else scale,
        "page_width_pt": float(page_size_pt[0]),
        "page_height_pt": float(page_size_pt[1]),
        "crop_bbox": {"x0": x0, "top": top, "x1": x1, "bottom": bottom},
        "matrix": [scale, 0.0, 0.0, scale, -x0 * scale, -top * scale],
        "inverse_matrix": [1.0 / scale, 0.0, 0.0, 1.0 / scale, x0, top],
        "crop_width_px": round((x1 - x0) * scale, 2),
        "crop_height_px": round((bottom - top) * scale, 2),
    }


def page_point_to_crop_pixel(point: tuple[float, float], transform: dict) -> tuple[float, float]:
    a, b, c, d, e, f = (float(v) for v in transform["matrix"])
    x, y = point
    return (a * x + c * y + e, b * x + d * y + f)


def crop_pixel_to_page_point(pixel: tuple[float, float], transform: dict) -> tuple[float, float]:
    a, b, c, d, e, f = (float(v) for v in transform["inverse_matrix"])
    x, y = pixel
    return (a * x + c * y + e, b * x + d * y + f)


# ---------------------------------------------------------------------------
# 路由关键词表（专业 / 分部分项 / 部位 / 工序）与匹配
# ---------------------------------------------------------------------------

DISCIPLINE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "建筑工程": ("建筑工程", "建筑设计", "房建", "民用建筑", "建筑施工"),
    "结构工程": ("结构工程", "混凝土结构", "砌体结构", "结构设计", "钢结构"),
    "给排水": ("给排水", "给水工程", "排水工程"),
    "暖通空调": ("暖通", "空调工程", "通风工程", "HVAC"),
    "电气工程": ("电气工程", "建筑电气", "配电工程"),
    "消防工程": ("消防工程", "消防设施", "灭火系统"),
    "装饰装修": ("装饰装修", "装修工程", "幕墙工程"),
    "岩土与地基基础": ("地基与基础", "岩土工程", "基坑工程", "边坡工程"),
}
DIVISION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "地基与基础分部": ("地基与基础", "基础工程", "基坑工程"),
    "主体结构分部": ("主体结构",),
    "屋面工程分部": ("屋面工程", "屋面防水", "防水工程", "roof waterproofing", "roofing"),
    "装饰装修分部": ("装饰装修分部", "装修工程分部"),
    "给排水及采暖分部": ("给排水及采暖",),
    "通风与空调分部": ("通风与空调",),
    "建筑电气分部": ("建筑电气分部",),
    "消防工程分部": ("消防工程分部",),
    "钢结构分部": ("钢结构工程", "steel structure"),
}
LOCATION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "屋面": ("屋面", "屋顶", "roof"),
    "地下室": ("地下室", "地下工程"),
    "外墙": ("外墙", "外立面"),
    "墙体": ("墙体", "砌体墙"),
    "楼地面": ("楼地面", "地面工程"),
    "卫生间": ("卫生间", "浴室"),
    "厨房": ("厨房",),
    "基础": ("条形基础", "筏板基础", "桩基础"),
    "楼板": ("楼板", "现浇板"),
    "门窗洞口": ("门窗洞口", "门窗工程"),
}
PROCESS_KEYWORDS: dict[str, tuple[str, ...]] = {
    "基层处理": ("基层处理", "基层清理", "找平层施工"),
    "防水施工": ("防水层施工", "涂刷防水", "卷材铺贴", "附加层", "防水施工", "waterproofing"),
    "混凝土施工": ("混凝土浇筑", "浇筑混凝土", "混凝土振捣", "concrete pouring"),
    "钢筋施工": ("钢筋绑扎", "钢筋加工", "钢筋安装", "rebar fixing"),
    "砌筑施工": ("砌筑施工", "砌体施工"),
    "抹灰施工": ("抹灰施工",),
    "焊接施工": ("焊接施工", "焊接作业"),
    "吊装施工": ("吊装施工", "起重吊装"),
    "预留预埋": ("预留预埋", "预埋件施工"),
    "回填施工": ("土方回填", "回填施工"),
    "检查与验收": ("检查验收", "质量检查", "验收要求"),
}


def _match_keywords(text: str, table: dict[str, tuple[str, ...]]) -> tuple[list[str], list[str]]:
    """返回 (命中的类别, 命中的关键词)。ASCII 关键词大小写不敏感。"""
    haystack = text or ""
    lowered = haystack.lower()
    categories: list[str] = []
    keywords: list[str] = []
    for category, words in table.items():
        for word in words:
            if word.isascii():
                hit = word.lower() in lowered
            else:
                hit = word in haystack
            if hit:
                categories.append(category)
                keywords.append(word)
                break
    return categories, keywords


# ---------------------------------------------------------------------------
# 目录解析、书目身份、跨页引用（纯函数部分）
# ---------------------------------------------------------------------------

_TOC_LINE_RE = re.compile(
    r"^\s*(?P<title>.{2,80}?)\s*(?:[.·…]{2,}\s*|\s+)(?P<page>\d{1,4}|[ivxlcdm]{1,6})\s*$",
    re.IGNORECASE,
)
_CHINESE_NUM = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_EDITION_RE = re.compile(r"第\s*([一二三四五六七八九十\d]+)\s*版")
_YEAR_RE = re.compile(r"((?:19|20)\d{2})\s*年")


def parse_toc_lines(page_texts: dict[int, str]) -> list[dict]:
    """从目录页文本行解析条目（标题 + 印刷页码），无物理页时留 None 待标签映射。"""
    entries: list[dict] = []
    for page_no in sorted(page_texts):
        for line in (page_texts[page_no] or "").splitlines():
            match = _TOC_LINE_RE.match(line)
            if not match:
                continue
            title = match.group("title").strip(" .-")
            if len(title) < 2 or title.lower() in {"目录", "contents"}:
                continue
            entries.append(
                {
                    "title": title,
                    "printed_page": match.group("page"),
                    "physical_page": None,
                    "source_page_no": page_no,
                    "source": "toc_text",
                }
            )
    return entries


def _edition_value(token: str) -> str:
    token = token.strip()
    if token.isdigit():
        return f"第{int(token)}版"
    if token in _CHINESE_NUM:
        return f"第{_CHINESE_NUM[token]}版"
    if len(token) == 2 and token[0] in _CHINESE_NUM and token[1] == "十":
        return f"第{10 + _CHINESE_NUM.get(token[0], 0) - 1 if token[0] != '一' else 10}版"
    return f"第{token}版"


def extract_book_identity(
    pages_blocks: dict[int, list[dict]],
    metadata: dict,
    file_name: str,
    toc_entries: list[dict],
) -> dict:
    """从封面/版权页/目录/元数据提取书目候选；冲突并列，不强行选一。

    只记录实际见到的值：封面取第 1 页最大字号行，版权取第 2–4 页
    版次/年份表述，目录标题供专业与章节范围，元数据与文件名仅作
    候选来源（文件名来源标记为 hint，不冒充书内事实）。
    """
    candidates: dict[str, list[dict]] = {"title": [], "edition": [], "year": []}

    def add(field: str, value: str, source: str, page_no: int | None) -> None:
        value = (value or "").strip()
        if not value:
            return
        item = {"value": value, "source": source, "page_no": page_no}
        if item not in candidates[field]:
            candidates[field].append(item)

    # 封面：接近第 1 页最大字号的最早短行（同字号时不选末行噪声）
    cover_blocks = pages_blocks.get(1) or []
    cover_candidates = []
    for block in cover_blocks:
        text = (block.get("text") or "").strip()
        size = float(block.get("font_size_est") or 0)
        if text and len(text) <= 80 and count_alnum(text) >= 2:
            cover_candidates.append((text, size))
    cover_title = None
    if cover_candidates:
        max_size = max(size for _text, size in cover_candidates)
        threshold = max_size * 0.9 if max_size > 0 else 0.0
        for text, size in cover_candidates:
            if size >= threshold:
                cover_title = text
                break
    if cover_title:
        add("title", cover_title, "cover", 1)

    # 版权页：第 2–4 页
    for page_no in (2, 3, 4):
        text_all = "\n".join(str(b.get("text") or "") for b in (pages_blocks.get(page_no) or []))
        for match in _EDITION_RE.finditer(text_all):
            add("edition", _edition_value(match.group(1)), "copyright", page_no)
        if "修订版" in text_all:
            add("edition", "修订版", "copyright", page_no)
        for match in _YEAR_RE.finditer(text_all):
            add("year", match.group(1), "copyright", page_no)

    meta_title = str((metadata or {}).get("Title") or "").strip()
    if meta_title:
        add("title", meta_title, "metadata", None)
    stem = Path(file_name or "").stem
    for suffix in (".baiduyun",):
        while stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
    stem = re.split(r"\.[^.]+$", stem)[0] if "." in stem else stem
    if stem.strip():
        add("title", stem.strip(), "file_name_hint", None)

    conflicts = []
    for field, items in candidates.items():
        values = []
        for item in items:
            # 文件名提示不参与冲突判定（不是书内事实）
            if item["source"] == "file_name_hint":
                continue
            if item["value"] not in values:
                values.append(item["value"])
        if len(values) > 1:
            conflicts.append({"field": field, "values": values})

    def primary(field: str) -> str | None:
        items = candidates[field]
        for source in ("cover", "copyright", "metadata"):
            for item in items:
                if item["source"] == source:
                    return item["value"]
        return items[0]["value"] if items else None

    toc_titles = [entry["title"] for entry in toc_entries]
    discipline_text = " ".join([primary("title") or "", *toc_titles])
    disciplines, _ = _match_keywords(discipline_text, DISCIPLINE_KEYWORDS)
    # 分部分项命中时按固定对照补专业候选（如屋面工程分部 -> 建筑工程）
    division_to_discipline = {
        "地基与基础分部": "岩土与地基基础",
        "主体结构分部": "结构工程",
        "屋面工程分部": "建筑工程",
        "装饰装修分部": "装饰装修",
        "给排水及采暖分部": "给排水",
        "通风与空调分部": "暖通空调",
        "建筑电气分部": "电气工程",
        "消防工程分部": "消防工程",
        "钢结构分部": "结构工程",
    }
    matched_divisions, _ = _match_keywords(discipline_text, DIVISION_KEYWORDS)
    for division in matched_divisions:
        mapped = division_to_discipline.get(division)
        if mapped and mapped not in disciplines:
            disciplines.append(mapped)

    suspicions: list[str] = []
    if not toc_entries:
        suspicions.append("未解析到目录条目（目录页可能为扫描版或无文本层）")
    if not [c for c in candidates["edition"] if c["source"] == "copyright"]:
        suspicions.append("版权页未见明确版次表述")
    if not [c for c in candidates["year"] if c["source"] == "copyright"]:
        suspicions.append("版权页未见明确出版年份表述")

    return {
        "title": primary("title"),
        "title_candidates": candidates["title"],
        "edition": primary("edition"),
        "edition_candidates": candidates["edition"],
        "year": primary("year"),
        "year_candidates": candidates["year"],
        "conflicts": conflicts,
        "disciplines": disciplines,
        "chapter_scope": toc_titles,
        "suspicions": suspicions,
    }


def annotate_cross_page_refs(pages: list[dict]) -> None:
    """标注跨页引用：图/表引用指向定义页、续接候选、续表候选。"""
    figure_pages: dict[str, list[int]] = defaultdict(list)
    table_pages: dict[str, list[int]] = defaultdict(list)
    for page in pages:
        for block in page.get("blocks") or []:
            if block.get("figure_no"):
                figure_pages[str(block["figure_no"])].append(int(page["page_no"]))
            if block.get("table_no"):
                table_pages[str(block["table_no"])].append(int(page["page_no"]))

    terminal = "。！？.!?：:；;，,、"
    for page in pages:
        refs: list[dict] = []
        page_no = int(page["page_no"])
        for block in page.get("blocks") or []:
            text = block.get("text") or ""
            for kind_char, number in _REF_RE.findall(text):
                number_str = str(number)
                targets = figure_pages.get(number_str) if kind_char == "图" else table_pages.get(number_str)
                refs.append(
                    {
                        "type": "figure_reference" if kind_char == "图" else "table_reference",
                        "no": number_str,
                        "from_block_id": block.get("block_id"),
                        "target_pages": sorted(set(targets or [])),
                        "unresolved": not bool(targets),
                    }
                )
            if block.get("table_no") and block.get("kind") == "table_row":
                previous = table_pages.get(str(block["table_no"]), [])
                if any(p < page_no for p in previous):
                    refs.append(
                        {
                            "type": "table_continuation",
                            "no": str(block["table_no"]),
                            "from_block_id": block.get("block_id"),
                            "target_pages": [max(previous)],
                        }
                    )
                    break
        blocks = page.get("blocks") or []
        if blocks:
            last_text = (blocks[-1].get("text") or "").rstrip()
            if last_text and last_text[-1] not in terminal and page_no + 1 <= len(pages):
                refs.append(
                    {"type": "possible_continuation", "target_pages": [page_no + 1]}
                )
        page["cross_page_refs"] = refs
        if refs:
            page.setdefault("flags_extra", []).append("cross_page_candidate")


def route_pages(pages: list[dict], toc_entries: list[dict]) -> list[dict]:
    """按目录范围 > 页标题 > 页内关键词 > 邻页传播归类专业/分部分项/部位/工序。

    目录条目优先用物理页范围；仅有印刷页时经页的 ``printed_page`` /
    ``pdf_label`` 映射到物理页。无文本页在目录范围外时只从最近的
    已路由邻页传播（上限 ``NEIGHBOR_ROUTE_MAX_GAP`` 页），仍无则未路由。
    """
    by_no = {int(p["page_no"]): p for p in pages}
    # 印刷页/标签 -> 物理页（首个出现，重复标签不覆盖）
    printed_to_physical: dict[str, int] = {}
    for page in pages:
        for key in ("printed_page", "pdf_label"):
            value = page.get(key)
            if value is not None and str(value) not in printed_to_physical:
                printed_to_physical[str(value)] = int(page["page_no"])

    toc_ranges: list[tuple[int, str]] = []
    for entry in toc_entries or []:
        physical = entry.get("physical_page")
        if physical is None and entry.get("printed_page") is not None:
            physical = printed_to_physical.get(str(entry["printed_page"]))
        if physical is not None:
            toc_ranges.append((int(physical), str(entry.get("title") or "")))
    toc_ranges = sorted(set(toc_ranges))

    def chapter_for(page_no: int) -> str | None:
        chapter = None
        for start, title in toc_ranges:
            if start <= page_no:
                chapter = title
            else:
                break
        return chapter

    routed: dict[int, dict] = {}
    current_chapter: str | None = None
    for page in sorted(pages, key=lambda p: int(p["page_no"])):
        page_no = int(page["page_no"])
        blocks = page.get("blocks") or []
        heading_texts = [
            str(b.get("text") or "")
            for b in blocks
            if b.get("kind") == "heading" or (b.get("flags") or []) and "title" in (b.get("flags") or [])
        ]
        page_title = page.get("title") or (heading_texts[0] if heading_texts else None)
        if page_title and (_CHAPTER_HEADING_RE.match(str(page_title).strip()) or _NUMBERED_HEADING_RE.match(str(page_title).strip())):
            current_chapter = str(page_title).strip()
        chapter = chapter_for(page_no) or current_chapter

        evidence_texts: list[str] = []
        if chapter:
            evidence_texts.append(chapter)
        if page_title:
            evidence_texts.append(str(page_title))
        evidence_texts.extend(heading_texts)
        evidence_texts.extend(
            str(b.get("text") or "") for b in blocks if b.get("kind") in ("caption", "heading")
        )
        # 原生正文页再加正文（截断，避免整页长文本噪声主导）
        body_text = "\n".join(str(b.get("text") or "") for b in blocks)
        if body_text.strip():
            evidence_texts.append(body_text[:4000])
        evidence = "\n".join(evidence_texts)

        routing: dict = {
            "chapter": chapter,
            "discipline": [],
            "division": [],
            "location": [],
            "process": [],
            "evidence_keywords": [],
            "source": "none",
        }
        matched_any = False
        for field, table in (
            ("discipline", DISCIPLINE_KEYWORDS),
            ("division", DIVISION_KEYWORDS),
            ("location", LOCATION_KEYWORDS),
            ("process", PROCESS_KEYWORDS),
        ):
            categories, keywords = _match_keywords(evidence, table)
            routing[field] = categories
            routing["evidence_keywords"].extend(keywords)
            matched_any = matched_any or bool(categories)
        has_heading_block = any(b.get("kind") == "heading" for b in blocks)
        title_is_heading = bool(
            page_title
            and (
                has_heading_block
                or _CHAPTER_HEADING_RE.match(str(page_title).strip())
                or _NUMBERED_HEADING_RE.match(str(page_title).strip())
            )
        )
        if chapter and not matched_any:
            # 目录命中但关键词表未命中：章节本身即证据，专业留空待 S30 复核
            routing["source"] = "toc"
            matched_any = True
        elif matched_any:
            if chapter_for(page_no) and title_is_heading:
                routing["source"] = "toc+heading"
            elif chapter_for(page_no):
                routing["source"] = "toc"
            elif title_is_heading:
                routing["source"] = "heading"
            else:
                routing["source"] = "keywords"
        routing["evidence_keywords"] = sorted(set(routing["evidence_keywords"]))
        page["routing"] = routing
        if matched_any or chapter:
            routed[page_no] = routing

    # 无文本/未命中页：邻页传播（限距离）
    for page in pages:
        routing = page.get("routing") or {}
        if routing.get("source") not in (None, "none") or routing.get("chapter"):
            continue
        page_no = int(page["page_no"])
        found = None
        found_distance = None
        for distance in range(1, NEIGHBOR_ROUTE_MAX_GAP + 1):
            for candidate_no in (page_no - distance, page_no + distance):
                if candidate_no in routed:
                    found = routed[candidate_no]
                    found_distance = distance
                    break
            if found is not None:
                break
        if found is not None:
            propagated = dict(found)
            propagated["source"] = "neighbor"
            propagated["evidence_keywords"] = []
            propagated["_neighbor_distance"] = found_distance
            page["routing"] = propagated
    return pages


# ---------------------------------------------------------------------------
# 重复 / 换版关系与清册对账
# ---------------------------------------------------------------------------

_VOLUME_RE = re.compile(
    r"(?:第\s*([一二三四五六七八九十\d]+)\s*[册卷分册]|vol(?:ume)?\.?\s*(\d+)|分册\s*([一二三四五六七八九十\d]+))",
    re.IGNORECASE,
)


def _normalized_stem(name: str) -> str:
    stem = Path(name or "").stem
    for suffix in (".baiduyun",):
        while stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
    stem = re.split(r"\.[^.]+$", stem)[0] if "." in stem else stem
    stem = _VOLUME_RE.sub("", stem)
    stem = re.sub(r"[-_\s]*[vV]?\d+(?:\.\d+)*$", "", stem)
    stem = re.sub(r"\d{4,}.*$", "", stem)
    return re.sub(r"[\s\-_()（）\[\]【】]+", "", stem).lower()


def _volume_number(text: str) -> int | None:
    match = _VOLUME_RE.search(text or "")
    if not match:
        return None
    token = next(g for g in match.groups() if g)
    if token.isdigit():
        return int(token)
    return _CHINESE_NUM.get(token)


def _book_group_stem(book: dict) -> str:
    """同族分组名：优先文件名归一名（与 reflib 同口径）。

    封面标题候选可能是正文行误判，文件名（含系列+卷册）更稳定；
    文件名无字母信息（如纯编号名）时才退回书名。
    """
    file_stem = _normalized_stem(str(book.get("file_name") or ""))
    if len(file_stem) >= 2 and any(ch.isalpha() for ch in file_stem):
        return file_stem
    return _normalized_stem(str(book.get("title") or ""))


def _book_volume_number(book: dict) -> int | None:
    return _volume_number(str(book.get("file_name") or "")) or _volume_number(str(book.get("title") or ""))


def analyze_book_relations(books: list[dict]) -> None:
    """精确重复（同哈希）、版本候选（同归一化名异哈希）、分册缺册疑点。"""
    import hashlib

    by_hash: dict[str, list[dict]] = defaultdict(list)
    by_stem: dict[str, list[dict]] = defaultdict(list)
    for book in books:
        if book.get("sha256"):
            by_hash[book["sha256"]].append(book)
        stem = _book_group_stem(book)
        book["_stem"] = stem
        if stem:
            by_stem[stem].append(book)

    for book in books:
        sha = book.get("sha256")
        if sha and len(by_hash.get(sha, [])) > 1:
            book["exact_duplicate_group"] = "exact-" + sha[:10]
            book["duplicate_kind"] = "exact_hash"
        else:
            book["exact_duplicate_group"] = None
            book["duplicate_kind"] = ""
        stem = book.pop("_stem", "")
        group = by_stem.get(stem, []) if stem else []
        hashes = {b.get("sha256") for b in group if b.get("sha256")}
        if len(group) > 1 and len(hashes) > 1:
            gid = "near-" + hashlib.sha256(stem.encode("utf-8")).hexdigest()[:10]
            book["near_duplicate_group"] = gid
            if not book["duplicate_kind"]:
                book["duplicate_kind"] = "near_name_version"
        else:
            book["near_duplicate_group"] = None

    # 分册缺册疑点：同族内卷册号不连续
    families: dict[str, list[dict]] = defaultdict(list)
    for book in books:
        stem = _book_group_stem(book)
        if stem:
            families[stem].append(book)
    for stem, group in families.items():
        volumes = sorted(
            {v for b in group if (v := _book_volume_number(b)) is not None}
        )
        if len(volumes) >= 2:
            missing = [n for n in range(min(volumes), max(volumes) + 1) if n not in volumes]
            if missing:
                note = f"同族分册卷册号 {volumes} 不连续，疑缺第 {'、'.join(str(m) for m in missing)} 册（待人工核对全集目录）"
                for book in group:
                    suspicions = book.setdefault("suspicions", [])
                    if note not in suspicions:
                        suspicions.append(note)


def diff_inventories(previous: dict, current: dict) -> dict:
    """增删改/重复/换版对账（按来源 ID 与根内相对路径双键）。

    返回含私有相对路径的明细（只许写私有区）；公开面只取计数。
    不用硬编码基线数量掩盖差异：基线由调用方以参数传入时才对账。
    """
    prev_books = {b.get("source_id"): b for b in (previous or {}).get("books", []) if b.get("source_id")}
    cur_books = {b.get("source_id"): b for b in (current or {}).get("books", []) if b.get("source_id")}
    added_ids = sorted(set(cur_books) - set(prev_books))
    removed_ids = sorted(set(prev_books) - set(cur_books))

    def _rel_key(book: dict) -> tuple[str, str]:
        return (str(book.get("root_id") or ""), str(book.get("rel_path") or ""))

    prev_by_rel = {_rel_key(b): b for b in (previous or {}).get("books", []) if b.get("sha256")}
    modified: list[dict] = []
    renamed: list[dict] = []
    unchanged = 0
    for book in (current or {}).get("books", []):
        prev = prev_by_rel.get(_rel_key(book))
        if prev is not None:
            if prev.get("sha256") == book.get("sha256"):
                unchanged += 1
            else:
                modified.append(
                    {
                        "root_id": book.get("root_id"),
                        "rel_path": book.get("rel_path"),
                        "old_source_id": prev.get("source_id"),
                        "new_source_id": book.get("source_id"),
                        "kind": "replaced_or_edition_changed",
                    }
                )
        elif book.get("source_id") in prev_books:
            old = prev_books[book["source_id"]]
            renamed.append(
                {
                    "source_id": book.get("source_id"),
                    "old_rel_path": old.get("rel_path"),
                    "new_rel_path": book.get("rel_path"),
                    "kind": "renamed_same_content",
                }
            )
    exact_groups = {
        b.get("exact_duplicate_group") for b in (current or {}).get("books", []) if b.get("exact_duplicate_group")
    }
    near_groups = {
        b.get("near_duplicate_group") for b in (current or {}).get("books", []) if b.get("near_duplicate_group")
    }
    categories = Counter(b.get("category") for b in (current or {}).get("books", []))
    return {
        "added": {"count": len(added_ids), "source_ids": added_ids},
        "removed": {"count": len(removed_ids), "source_ids": removed_ids},
        "modified": {"count": len(modified), "items": modified},
        "renamed": {"count": len(renamed), "items": renamed},
        "unchanged": unchanged,
        "exact_duplicate_groups": len(exact_groups),
        "exact_duplicate_files": sum(
            1 for b in (current or {}).get("books", []) if b.get("duplicate_kind") == "exact_hash"
        ),
        "version_candidate_groups": len(near_groups),
        "version_candidate_files": sum(
            1 for b in (current or {}).get("books", []) if b.get("duplicate_kind") == "near_name_version"
        ),
        "current_categories": dict(categories),
    }


def reconcile_expected(summary: dict, expected_files: int | None, expected_pages: int | None) -> dict:
    """与基线计数对账；基线未传时返回未对账，不硬编码数量。"""
    totals = (summary or {}).get("totals") or {}
    files = totals.get("files")
    pages = totals.get("pages")
    return {
        "expected_files": expected_files,
        "actual_files": files,
        "files_delta": (files - expected_files) if (expected_files is not None and files is not None) else None,
        "expected_pages": expected_pages,
        "actual_pages": pages,
        "pages_delta": (pages - expected_pages) if (expected_pages is not None and pages is not None) else None,
        "reconciled": (
            expected_files is not None
            and expected_pages is not None
            and files == expected_files
            and pages == expected_pages
        ),
    }


def validate_inventory_totals(inventory: dict) -> dict:
    """硬校验：页状态合计 == 清册总页数、页 ID 不重、状态合法。"""
    pages = inventory.get("pages") or []
    statuses = [str(p.get("status")) for p in pages]
    counts = page_status_counts(statuses)  # 未知状态在此抛错
    total = sum(counts.values())
    declared = (inventory.get("summary") or {}).get("totals", {}).get("pages")
    if declared is not None and declared != total:
        raise BookRoutingError(
            "book_page_status_invalid",
            f"页状态合计 {total} 与清册总页数 {declared} 不一致",
            {"status_total": total, "declared_pages": declared},
        )
    ids = [p.get("page_id") for p in pages]
    if len(set(ids)) != len(ids):
        raise BookRoutingError("book_page_status_invalid", "清册存在重复 page_id")
    return counts


# ---------------------------------------------------------------------------
# 抽样清单（K02 口径：每根 12 页、至少两册、覆盖七类，缺类如实登记）
# ---------------------------------------------------------------------------

def page_sample_categories(page: dict) -> list[str]:
    categories: list[str] = []
    blocks = page.get("blocks") or []
    flags = page.get("flags") or []
    if page.get("status") == "native_ok" and int(page.get("alnum_chars") or 0) >= 80:
        categories.append("body")
    if "order_uncertain" in flags:
        categories.append("two_column")
    if any(b.get("kind") == "caption" or b.get("figure_no") for b in blocks):
        categories.append("caption")
    if any(b.get("kind") == "table_row" or b.get("table_no") for b in blocks):
        categories.append("table")
    if any(b.get("kind") == "formula" or is_formula_text(str(b.get("text") or "")) for b in blocks):
        categories.append("formula")
    if page.get("low_res_image"):
        categories.append("low_res")
    if page.get("status") == "blank":
        categories.append("blank")
    elif page.get("status") == "ocr_pending" and int(page.get("alnum_chars") or 0) == 0:
        # 疑似空白候选：单独标记，未验证前不当真空白
        categories.append("blank_candidate")
    return categories


def build_sample(inventory: dict, per_root_target: int = 12) -> dict:
    """确定性抽样：根内按册轮转，逐类填充，返回脱敏条目（不含文本/路径）。

    每根目标 ``per_root_target`` 页；有两册以上时前两页强制来自不同册。
    某类无候选或目标先满时记入 ``unfilled_categories``，绝不虚构。
    """
    pages_by_root: dict[str, list[dict]] = defaultdict(list)
    for page in (inventory or {}).get("pages") or []:
        pages_by_root[str(page.get("root_id") or "")].append(page)

    roots_out: dict[str, dict] = {}
    total_selected = 0
    for root_id in sorted(pages_by_root):
        root_pages = sorted(
            pages_by_root[root_id],
            key=lambda p: (str(p.get("source_id") or ""), int(p.get("page_no") or 0)),
        )
        books_present = sorted({str(p.get("source_id") or "") for p in root_pages})
        by_category: dict[str, list[dict]] = defaultdict(list)
        for page in root_pages:
            for category in page_sample_categories(page):
                by_category[category].append(page)

        selected: list[dict] = []
        selected_ids: set[str] = set()
        assigned: dict[str, str] = {}

        def _take(page: dict, category: str) -> None:
            pid = str(page.get("page_id"))
            if pid in selected_ids:
                assigned.setdefault(pid, category)
                return
            selected_ids.add(pid)
            assigned[pid] = category
            selected.append(
                {
                    "page_id": pid,
                    "source_id": page.get("source_id"),
                    "root_id": root_id,
                    "page_no": page.get("page_no"),
                    "status": page.get("status"),
                    "category": category,
                    "categories": page_sample_categories(page),
                }
            )

        # 先按类轮转选取，同一类的候选按册轮转排序保证至少两册
        unfilled: list[str] = []
        # 确保至少两册：每类候选排序按 (册序, 页号) 交错
        book_rank = {sid: i for i, sid in enumerate(books_present)}

        def _interleave(candidates: list[dict]) -> list[dict]:
            buckets: dict[str, list[dict]] = defaultdict(list)
            for page in candidates:
                buckets[str(page.get("source_id") or "")].append(page)
            ordered: list[dict] = []
            max_len = max((len(v) for v in buckets.values()), default=0)
            for i in range(max_len):
                for sid in sorted(buckets, key=lambda s: book_rank.get(s, 999)):
                    if i < len(buckets[sid]):
                        ordered.append(buckets[sid][i])
            return ordered

        # 类别轮转：每轮每类至多取一页新页，保证目标内先覆盖多样类别，
        # 再以正文候选补满；稀有类别（候选少）排在每轮前面。
        ordered_categories = sorted(
            (c for c in SAMPLE_CATEGORIES if c != "blank"),
            key=lambda c: len(by_category.get(c, [])),
        ) + ["blank"]

        def _candidates_for(category: str) -> tuple[list[dict], str]:
            if category == "blank":
                candidates = by_category.get("blank", [])
                if candidates:
                    return _interleave(candidates), "blank"
                return _interleave(by_category.get("blank_candidate", [])), "blank_candidate_unverified"
            return _interleave(by_category.get(category, [])), category

        pointers: dict[str, int] = {category: 0 for category in ordered_categories}
        candidate_cache: dict[str, tuple[list[dict], str]] = {
            category: _candidates_for(category) for category in ordered_categories
        }
        for category in ordered_categories:
            if not candidate_cache[category][0]:
                unfilled.append(category)
        while len(selected) < per_root_target:
            progressed = False
            for category in ordered_categories:
                if len(selected) >= per_root_target:
                    break
                candidates, assigned_category = candidate_cache[category]
                idx = pointers[category]
                # 同一页可属多类：已选中的候选只推进指针，不重复计数
                while idx < len(candidates) and str(candidates[idx].get("page_id")) in selected_ids:
                    idx += 1
                pointers[category] = idx
                if idx >= len(candidates):
                    continue
                _take(candidates[idx], assigned_category)
                pointers[category] = idx + 1
                progressed = True
            if not progressed:
                break
        # 未被目标收纳的类别（目标先满）记未填充
        covered = {item["category"] for item in selected}
        for category in SAMPLE_CATEGORIES:
            if category == "blank":
                if "blank" not in covered and "blank_candidate_unverified" not in covered and "blank" not in unfilled:
                    unfilled.append("blank")
            elif category not in covered and category not in unfilled:
                # 有候选但没选上是目标限制，如实列出
                if by_category.get(category):
                    unfilled.append(category)
        books_covered = sorted({item["source_id"] for item in selected if item.get("source_id")})
        roots_out[root_id] = {
            "target": per_root_target,
            "selected_count": len(selected),
            "books_available": len(books_present),
            "books_covered": len(books_covered),
            "meets_two_books": len(books_covered) >= 2 if len(books_present) >= 2 else None,
            "unfilled_categories": sorted(set(unfilled)),
            "selected": selected,
        }
        total_selected += len(selected)

    return {
        "version": BOOK_INVENTORY_VERSION,
        "contract_version": BOOK_CONTRACT_VERSION,
        "per_root_target": per_root_target,
        "total_selected": total_selected,
        "roots": roots_out,
    }


# ---------------------------------------------------------------------------
# 公开脱敏汇总（白名单聚合，绝不带出路径/文件名/标题/正文）
# ---------------------------------------------------------------------------

def public_inventory_summary(inventory: dict) -> dict:
    books = (inventory or {}).get("books") or []
    pages = (inventory or {}).get("pages") or []
    roots_info: dict[str, dict] = {}
    for book in books:
        root_id = str(book.get("root_id") or "")
        entry = roots_info.setdefault(
            root_id, {"root_id": root_id, "files": 0, "pages": 0, "by_category": Counter()}
        )
        entry["files"] += 1
        entry["by_category"][str(book.get("category") or "")] += 1
    # 根页数按唯一来源页计（与 totals.pages 口径一致，不按文件页数重复累加）
    for page in pages:
        root_id = str(page.get("root_id") or "")
        entry = roots_info.setdefault(
            root_id, {"root_id": root_id, "files": 0, "pages": 0, "by_category": Counter()}
        )
        entry["pages"] += 1
    for root in (inventory or {}).get("roots") or []:
        rid = str(root.get("root_id") or "")
        if rid not in roots_info:
            roots_info[rid] = {
                "root_id": rid,
                "files": 0,
                "pages": 0,
                "by_category": Counter(),
                "status": root.get("status"),
            }
        elif root.get("status") not in (None, "ok"):
            roots_info[rid]["status"] = root.get("status")

    status_counts = page_status_counts([str(p.get("status")) for p in pages])
    categories = Counter(str(b.get("category") or "") for b in books)
    routing_by_field: dict[str, Counter] = {
        field: Counter() for field in ("discipline", "division", "location", "process")
    }
    routed_pages = 0
    for page in pages:
        routing = page.get("routing") or {}
        if routing.get("source") not in (None, "none") or routing.get("chapter"):
            routed_pages += 1
        for field in routing_by_field:
            for value in routing.get(field) or []:
                routing_by_field[field][str(value)] += 1

    exact_groups = {b.get("exact_duplicate_group") for b in books if b.get("exact_duplicate_group")}
    near_groups = {b.get("near_duplicate_group") for b in books if b.get("near_duplicate_group")}
    summary_in = (inventory or {}).get("summary") or {}
    return {
        "version": inventory.get("version"),
        "contract_version": inventory.get("contract_version"),
        "generated_at": inventory.get("generated_at"),
        "roots": [
            {
                "root_id": info["root_id"],
                "status": info.get("status", "ok"),
                "files": info["files"],
                "pages": info["pages"],
                "by_category": dict(info["by_category"]),
            }
            for _rid, info in sorted(roots_info.items())
        ],
        "totals": {
            "files": len(books),
            "pages": len(pages),
            "by_category": dict(categories),
            "page_status_counts": status_counts,
            "anomalies": {
                name: categories.get(name, 0)
                for name in ("placeholder", "encrypted", "corrupt", "too_large", "symlink_escape", "empty")
            },
            "exact_duplicate_groups": len(exact_groups),
            "exact_duplicate_files": sum(1 for b in books if b.get("duplicate_kind") == "exact_hash"),
            "version_candidate_groups": len(near_groups),
            "version_candidate_files": sum(1 for b in books if b.get("duplicate_kind") == "near_name_version"),
            "reused_files": summary_in.get("reused_files", 0),
            "rescanned_files": summary_in.get("rescanned_files", 0),
            "toc_books": sum(1 for b in books if b.get("toc_entries")),
            "conflict_books": sum(1 for b in books if b.get("conflicts")),
        },
        "routing": {
            "routed_pages": routed_pages,
            "unrouted_pages": len(pages) - routed_pages,
            "by_field": {field: dict(counter) for field, counter in routing_by_field.items()},
        },
    }


# ---------------------------------------------------------------------------
# PDF 扫描后端
# ---------------------------------------------------------------------------

def _norm_rotation(value: object) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    if number in (1, 2, 3):
        number *= 90
    return number % 360


def _line_bbox_to_top_left(bounds: tuple[float, float, float, float], page_height: float) -> dict:
    left, bottom, right, top = (float(v) for v in bounds)
    return {
        "x0": _round2(left),
        "top": _round2(page_height - top),
        "x1": _round2(right),
        "bottom": _round2(page_height - bottom),
    }


def _is_multicolumn_lines(lines: list[dict], page_width: float) -> bool:
    """中央空带 + 左右行垂直重叠 => 多栏存疑（沿用 pdf.py 判据的行版）。"""
    if not lines or not page_width:
        return False
    lo, hi = page_width * 0.47, page_width * 0.53
    if any(float(ln["bbox"]["x0"]) < hi and float(ln["bbox"]["x1"]) > lo for ln in lines if ln.get("bbox")):
        return False
    left = [ln for ln in lines if float(ln["bbox"]["x1"]) <= lo]
    right = [ln for ln in lines if float(ln["bbox"]["x0"]) >= hi]
    if not left or not right:
        return False
    for left_line in left:
        lb = left_line["bbox"]
        for right_line in right:
            rb = right_line["bbox"]
            if float(lb["top"]) < float(rb["bottom"]) and float(rb["top"]) < float(lb["bottom"]):
                return True
    return False


def _is_multicolumn_fragments(fragments: list[dict], page_width: float) -> bool:
    """片段级多栏判据（与 pdf.py 词级口径一致）。

    同一基线的左右栏片段聚行后会跨中央空带、行级判据失效，故扫描时
    以片段并集判定；任一片段穿越中央空带则不判多栏。
    """
    if not fragments or not page_width or len(fragments) < 4:
        return False
    lo, hi = page_width * 0.47, page_width * 0.53
    boxes = [f["bbox"] for f in fragments if f.get("bbox")]
    if any(float(b["x0"]) < hi and float(b["x1"]) > lo for b in boxes):
        return False
    left = [b for b in boxes if float(b["x1"]) <= lo]
    right = [b for b in boxes if float(b["x0"]) >= hi]
    if not left or not right:
        return False
    for lb in left:
        for rb in right:
            if float(lb["top"]) < float(rb["bottom"]) and float(rb["top"]) < float(lb["bottom"]):
                return True
    return False


def _group_fragments_to_lines(fragments: list[dict]) -> list[dict]:
    """片段按垂直重叠/邻近聚行，行内按 x 排序，CJK 边界不加空格。"""
    ordered = sorted(fragments, key=lambda f: (float(f["bbox"]["top"]), float(f["bbox"]["x0"])))
    lines: list[list[dict]] = []
    for frag in ordered:
        placed = False
        if lines:
            current = lines[-1]
            first = current[0]
            overlap = min(float(frag["bbox"]["bottom"]), float(first["bbox"]["bottom"])) - max(
                float(frag["bbox"]["top"]), float(first["bbox"]["top"])
            )
            height = max(float(first["bbox"]["bottom"]) - float(first["bbox"]["top"]), 1.0)
            if overlap > 0.4 * height or abs(float(frag["bbox"]["top"]) - float(first["bbox"]["top"])) <= 3.0:
                current.append(frag)
                placed = True
        if not placed:
            lines.append([frag])
    result: list[dict] = []
    for line_frags in lines:
        line_frags.sort(key=lambda f: float(f["bbox"]["x0"]))
        parts: list[str] = []
        prev: dict | None = None
        for frag in line_frags:
            text = str(frag.get("text") or "")
            if not text:
                continue
            if prev is not None:
                gap = float(frag["bbox"]["x0"]) - float(prev["bbox"]["x1"])
                prev_text = parts[-1] if parts else ""
                both_ascii_word = bool(
                    prev_text
                    and text
                    and prev_text[-1].isascii()
                    and text[0].isascii()
                    and (prev_text[-1].isalnum() or prev_text[-1] == " ")
                    and (text[0].isalnum())
                )
                if gap > 1.0 and both_ascii_word and not prev_text.endswith(" "):
                    parts.append(" ")
            parts.append(text)
            prev = frag
        text_all = "".join(parts).strip()
        if not text_all:
            continue
        bbox = {
            "x0": _round2(min(float(f["bbox"]["x0"]) for f in line_frags)),
            "top": _round2(min(float(f["bbox"]["top"]) for f in line_frags)),
            "x1": _round2(max(float(f["bbox"]["x1"]) for f in line_frags)),
            "bottom": _round2(max(float(f["bbox"]["bottom"]) for f in line_frags)),
        }
        heights = [float(f["bbox"]["bottom"]) - float(f["bbox"]["top"]) for f in line_frags]
        result.append(
            {
                "text": text_all,
                "bbox": bbox,
                "font_size_est": _round2(sorted(heights)[len(heights) // 2]) if heights else None,
            }
        )
    return result


def _probe_with_pypdf(path: Path) -> dict:
    """pypdf 探针：加密/损坏/标签/大纲/元数据。只打开结构，不读页文本。"""
    import logging

    logger = logging.getLogger("pypdf")
    old_disabled = logger.disabled
    logger.disabled = True
    try:
        from pypdf import PdfReader

        try:
            reader = PdfReader(str(path))
        except Exception as exc:  # noqa: BLE001
            return {"category": "corrupt", "detail": f"PDF 打开失败（{type(exc).__name__}）"}
        if reader.is_encrypted:
            return {"category": "encrypted", "detail": "PDF 已加密，未尝试解密"}
        try:
            page_count = len(reader.pages)
        except Exception as exc:  # noqa: BLE001
            return {"category": "corrupt", "detail": f"PDF 页数读取失败（{type(exc).__name__}）"}
        labels: list[str | None] = []
        try:
            labels = [str(x) if x is not None else None for x in reader.page_labels]
        except Exception:  # noqa: BLE001
            labels = [None] * page_count
        metadata: dict = {}
        try:
            meta = reader.metadata
            if meta:
                metadata = {str(k): str(v) for k, v in dict(meta).items() if v not in (None, "")}
        except Exception:  # noqa: BLE001
            metadata = {}
        outline_entries: list[dict] = []
        try:
            def _walk(items: list) -> None:
                for item in items:
                    if isinstance(item, list):
                        _walk(item)
                    else:
                        title = getattr(item, "title", None)
                        if title:
                            try:
                                dest = reader.get_destination_page_number(item)
                            except Exception:  # noqa: BLE001
                                dest = None
                            outline_entries.append(
                                {
                                    "title": str(title).strip(),
                                    "printed_page": None,
                                    "physical_page": (dest + 1) if dest is not None else None,
                                    "source_page_no": None,
                                    "source": "outline",
                                }
                            )

            _walk(list(reader.outline or []))
        except Exception:  # noqa: BLE001
            outline_entries = []
        return {
            "category": "readable",
            "page_count": page_count,
            "labels": labels,
            "metadata": metadata,
            "outline_entries": outline_entries[:200],
        }
    finally:
        logger.disabled = old_disabled


def _image_px_size(obj: object, page: object) -> tuple[int | None, int | None]:
    """尝试读图像对象像素尺寸（pdfium 原始接口），失败留 None。"""
    try:
        from ctypes import byref

        from pypdfium2.raw import FPDFImageObj_GetImageMetadata, struct_FPDF_IMAGEOBJ_METADATA

        meta = struct_FPDF_IMAGEOBJ_METADATA()
        raw_obj = getattr(obj, "raw", None)
        raw_page = getattr(page, "raw", None)
        if raw_obj is None or raw_page is None:
            return None, None
        if FPDFImageObj_GetImageMetadata(raw_obj, raw_page, byref(meta)):
            return int(meta.width), int(meta.height)
    except Exception:  # noqa: BLE001 - 像素尺寸可选，失败不否定页
        return None, None
    return None, None


def _scan_pages_pdfium(path: Path, source_id: str, root_id: str, probe: dict) -> list[dict]:
    import pypdfium2 as pdfium

    labels = probe.get("labels") or []
    pages: list[dict] = []
    doc = pdfium.PdfDocument(str(path))
    try:
        for idx in range(len(doc)):
            page_no = idx + 1
            pid = page_id(source_id, page_no)
            extract_failed = False
            text_all = ""
            fragments: list[dict] = []
            image_blocks_raw: list[dict] = []
            image_area_ratio = 0.0
            low_res_image = False
            rotation = 0
            disp_w = disp_h = 0.0
            mediabox_w = mediabox_h = 0.0
            label = None
            try:
                label_val = doc.get_page_label(idx)
                label = label_val if label_val else None
            except Exception:  # noqa: BLE001
                label = labels[idx] if idx < len(labels) else None
            page = doc[idx]
            try:
                rotation = _norm_rotation(page.get_rotation())
                disp_w, disp_h = (float(v) for v in page.get_size())
                try:
                    mb = page.get_mediabox()
                    mediabox_w = abs(float(mb[2]) - float(mb[0]))
                    mediabox_h = abs(float(mb[3]) - float(mb[1]))
                except Exception:  # noqa: BLE001
                    mediabox_w, mediabox_h = disp_w, disp_h
                textpage = page.get_textpage()
                try:
                    text_all = textpage.get_text_range() or ""
                    char_count = 0
                    try:
                        char_count = int(textpage.count_chars())
                    except Exception:  # noqa: BLE001
                        char_count = 0
                    if char_count:
                        rect_count = int(textpage.count_rects(0, char_count))
                        for ridx in range(rect_count):
                            left, bottom, right, top = (float(v) for v in textpage.get_rect(ridx))
                            if right <= left or top <= bottom:
                                continue
                            frag_text = textpage.get_text_bounded(left, bottom, right, top) or ""
                            if not frag_text.strip():
                                continue
                            fragments.append(
                                {
                                    "text": frag_text,
                                    "bbox": _line_bbox_to_top_left((left, bottom, right, top), disp_h),
                                }
                            )
                except Exception:  # noqa: BLE001 - 单页提取异常独立标记
                    extract_failed = True
                    text_all = ""
                    fragments = []
                finally:
                    try:
                        textpage.close()
                    except Exception:  # noqa: BLE001
                        pass
                # 图像对象（类型 3）
                page_area = mediabox_w * mediabox_h or (disp_w * disp_h) or 1.0
                try:
                    objects = list(page.get_objects())
                except Exception:  # noqa: BLE001
                    objects = []
                    if not extract_failed:
                        # 对象枚举失败不整页判失败，记入 reasons 由调用方保留
                        pass
                for obj in objects:
                    if int(getattr(obj, "type", -1)) != 3:
                        continue
                    try:
                        bounds = obj.get_bounds()
                    except Exception:  # noqa: BLE001
                        continue
                    bbox = _line_bbox_to_top_left(tuple(float(v) for v in bounds), disp_h)  # type: ignore[arg-type]
                    area = max(0.0, bbox["x1"] - bbox["x0"]) * max(0.0, bbox["bottom"] - bbox["top"])
                    image_area_ratio += area / page_area if page_area else 0.0
                    px_w, px_h = _image_px_size(obj, page)
                    if px_w is not None and px_h is not None and (px_w < 800 or px_h < 600):
                        low_res_image = True
                    image_blocks_raw.append({"bbox": bbox, "px_width": px_w, "px_height": px_h})
            except Exception:  # noqa: BLE001
                extract_failed = True
            finally:
                try:
                    page.close()
                except Exception:  # noqa: BLE001
                    pass

            lines = _group_fragments_to_lines(fragments) if fragments and not extract_failed else []
            median_font = None
            if lines:
                sizes = sorted(float(ln["font_size_est"]) for ln in lines if ln.get("font_size_est"))
                if sizes:
                    median_font = sizes[len(sizes) // 2]
            multicolumn = (
                _is_multicolumn_lines(lines, disp_w) or _is_multicolumn_fragments(fragments, disp_w)
            ) if lines else False
            page_text_joined = "\n".join(ln["text"] for ln in lines) if lines else text_all
            alnum = count_alnum(page_text_joined)
            has_caption = any(is_caption_text(ln["text"]) for ln in lines)
            has_figure_ref = any(_REF_RE.search(ln["text"]) for ln in lines)
            chart_candidate = bool(image_blocks_raw) and (
                len(page_text_joined.strip()) < 200 or image_area_ratio > 0.25
            )
            status, reasons, flags = classify_page_signals(
                alnum_chars=alnum,
                text_chars=len(page_text_joined.strip()),
                garbled=garbled_text_layer(page_text_joined),
                extract_failed=extract_failed,
                image_count=len(image_blocks_raw),
                image_area_ratio=image_area_ratio,
                order_uncertain=multicolumn,
                chart_candidate=chart_candidate,
                has_caption=has_caption,
                has_figure_ref=has_figure_ref,
            )
            if extract_failed and "extract_failed" not in flags:
                flags.append("extract_failed")

            # 组块：文本行 + 图像块按几何阅读序统一编号
            raw_blocks: list[dict] = []
            for line in lines:
                kind = classify_block_kind(
                    line["text"], font_size_est=line.get("font_size_est"), median_font_size=median_font
                )
                block_flags = list(flags) if kind != "image" else (["chart_candidate"] if chart_candidate else [])
                # 行级只保留与该行相关的原判断，避免整页标记淹没逐行
                block_flags = []
                if multicolumn:
                    block_flags.append("order_uncertain")
                if chart_candidate and kind == "image":
                    block_flags.append("chart_candidate")
                raw_blocks.append(
                    {
                        "kind": kind,
                        "text": line["text"],
                        "bbox": line["bbox"],
                        "font_size_est": line.get("font_size_est"),
                        "flags": block_flags,
                    }
                )
            for img in image_blocks_raw:
                raw_blocks.append(
                    {
                        "kind": "image",
                        "text": "",
                        "bbox": img["bbox"],
                        "flags": ["chart_candidate"] if chart_candidate else [],
                        "px_width": img.get("px_width"),
                        "px_height": img.get("px_height"),
                    }
                )
            raw_blocks.sort(key=lambda b: (float(b["bbox"]["top"]), float(b["bbox"]["x0"])))
            blocks: list[dict] = []
            for ordinal, raw in enumerate(raw_blocks, start=1):
                text_val = raw.get("text") or ""
                blocks.append(
                    {
                        "block_id": block_id(source_id, page_no, ordinal),
                        "kind": raw["kind"],
                        "text": text_val,
                        "bbox": raw["bbox"],
                        "rotation": rotation,
                        "reading_order": ordinal,
                        "figure_no": extract_figure_no(text_val) if raw["kind"] == "caption" else None,
                        "table_no": extract_table_no(text_val) if raw["kind"] == "caption" else None,
                        "font_size_est": raw.get("font_size_est"),
                        "flags": list(raw.get("flags") or []),
                        "px_width": raw.get("px_width"),
                        "px_height": raw.get("px_height"),
                    }
                )
            # 图号也可出现在非图注行（如正文「图3所示」），补记定义候选
            for block in blocks:
                if block["kind"] != "caption" and block.get("text"):
                    if block.get("figure_no") is None:
                        m = re.match(r"^\s*(?:图|Figure|Fig\.?)\s*([0-9]+(?:[.\-][0-9]+)*)", block["text"], re.IGNORECASE)
                        if m:
                            block["figure_no"] = m.group(1)
                    if block.get("table_no") is None:
                        m = re.match(r"^\s*(?:表|Table)\s*([0-9]+(?:[.\-][0-9]+)*)", block["text"], re.IGNORECASE)
                        if m:
                            block["table_no"] = m.group(1)

            heading_blocks = [b for b in blocks if b["kind"] == "heading"]
            title = None
            if heading_blocks:
                title = heading_blocks[0]["text"][:120]
            elif lines:
                title = lines[0]["text"][:120]

            printed = extract_printed_page(
                [(ln["text"], ln["bbox"]) for ln in lines], disp_h
            )
            pages.append(
                {
                    "page_id": pid,
                    "source_id": source_id,
                    "root_id": root_id,
                    "page_no": page_no,
                    "printed_page": printed,
                    "pdf_label": label,
                    "status": status,
                    "status_reasons": reasons,
                    "flags": flags,
                    "rotation": rotation,
                    "page_size": {
                        "width_pt": _round2(disp_w),
                        "height_pt": _round2(disp_h),
                        "mediabox_width_pt": _round2(mediabox_w),
                        "mediabox_height_pt": _round2(mediabox_h),
                    },
                    "text_chars": len(page_text_joined.strip()),
                    "alnum_chars": alnum,
                    "image_count": len(image_blocks_raw),
                    "image_area_ratio": _round2(image_area_ratio * 100) / 100.0 if image_area_ratio <= 1 else _round2(image_area_ratio),
                    "low_res_image": low_res_image,
                    "title": title,
                    "blocks": blocks,
                    "crop_transform_template": {
                        "space": "display_pt_top_left",
                        "rotation": rotation,
                        "dpi_default": 200,
                        "scale": round(200 / 72.0, 4),
                        "width_pt": _round2(disp_w),
                        "height_pt": _round2(disp_h),
                    },
                }
            )
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass
    return pages


def _scan_pages_pypdf_fallback(path: Path, source_id: str, root_id: str, probe: dict) -> list[dict]:
    """pypdf 回退后端：文本 + visitor 近似行框（显式标注 approx）。"""
    import logging

    logger = logging.getLogger("pypdf")
    old_disabled = logger.disabled
    logger.disabled = True
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        labels = probe.get("labels") or []
        pages: list[dict] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_no = idx
            pid = page_id(source_id, page_no)
            rotation = _norm_rotation(getattr(page, "rotation", 0))
            try:
                mb = page.mediabox
                mediabox_w, mediabox_h = float(mb.width), float(mb.height)
            except Exception:  # noqa: BLE001
                mediabox_w = mediabox_h = 0.0
            disp_w, disp_h = (
                (mediabox_h, mediabox_w) if rotation in (90, 270) else (mediabox_w, mediabox_h)
            )
            fragments_raw: list[tuple[float, float, str, float]] = []
            extract_failed = False
            text_all = ""
            try:
                def _visitor(text, cm, tm, font_dict, font_size, _f=fragments_raw):
                    if text and text.strip():
                        _f.append((float(tm[4]), float(tm[5]), text.strip(), float(font_size or 0)))

                page.extract_text(visitor_text=_visitor)
                text_all = "\n".join(f[2] for f in fragments_raw)
            except Exception:  # noqa: BLE001
                extract_failed = True
                fragments_raw = []
            images: list[object] = []
            try:
                images = list(page.images or [])
            except Exception:  # noqa: BLE001
                images = []
            image_count = len(images)
            low_res_image = False
            for img in images:
                px_w = getattr(img, "width", None)
                px_h = getattr(img, "height", None)
                if isinstance(px_w, int) and isinstance(px_h, int) and (px_w < 800 or px_h < 600):
                    low_res_image = True
            fragments: list[dict] = []
            for x, y, text_val, fsize in fragments_raw:
                est_h = fsize or 12.0
                est_w = max(len(text_val) * est_h * 0.55, 1.0)
                bbox = {
                    "x0": _round2(x),
                    "top": _round2(max(mediabox_h - y - est_h, 0.0)),
                    "x1": _round2(x + est_w),
                    "bottom": _round2(max(mediabox_h - y, 0.0)),
                }
                fragments.append({"text": text_val, "bbox": bbox})
            lines = _group_fragments_to_lines(fragments) if fragments else []
            multicolumn = (
                _is_multicolumn_lines(lines, disp_w) or _is_multicolumn_fragments(fragments, disp_w)
            ) if lines else False
            joined = "\n".join(ln["text"] for ln in lines) if lines else text_all
            alnum = count_alnum(joined)
            has_caption = any(is_caption_text(ln["text"]) for ln in lines)
            has_figure_ref = any(_REF_RE.search(ln["text"]) for ln in lines)
            chart_candidate = bool(images) and len(joined.strip()) < 200
            status, reasons, flags = classify_page_signals(
                alnum_chars=alnum,
                text_chars=len(joined.strip()),
                garbled=garbled_text_layer(joined),
                extract_failed=extract_failed,
                image_count=image_count,
                image_area_ratio=0.5 if chart_candidate and image_count else 0.0,
                order_uncertain=multicolumn,
                chart_candidate=chart_candidate,
                has_caption=has_caption,
                has_figure_ref=has_figure_ref,
            )
            sizes = sorted(float(ln["font_size_est"]) for ln in lines if ln.get("font_size_est"))
            median_font = sizes[len(sizes) // 2] if sizes else None
            blocks: list[dict] = []
            for ordinal, line in enumerate(lines, start=1):
                kind = classify_block_kind(
                    line["text"], font_size_est=line.get("font_size_est"), median_font_size=median_font
                )
                blocks.append(
                    {
                        "block_id": block_id(source_id, page_no, ordinal),
                        "kind": kind,
                        "text": line["text"],
                        "bbox": line["bbox"],
                        "bbox_approx": True,
                        "rotation": rotation,
                        "reading_order": ordinal,
                        "figure_no": extract_figure_no(line["text"]) if kind == "caption" else None,
                        "table_no": extract_table_no(line["text"]) if kind == "caption" else None,
                        "font_size_est": line.get("font_size_est"),
                        "flags": ["order_uncertain"] if multicolumn else [],
                    }
                )
            printed = extract_printed_page([(ln["text"], ln["bbox"]) for ln in lines], disp_h)
            pages.append(
                {
                    "page_id": pid,
                    "source_id": source_id,
                    "root_id": root_id,
                    "page_no": page_no,
                    "printed_page": printed,
                    "pdf_label": labels[idx - 1] if idx - 1 < len(labels) else None,
                    "status": status,
                    "status_reasons": reasons,
                    "flags": flags,
                    "rotation": rotation,
                    "page_size": {
                        "width_pt": _round2(disp_w),
                        "height_pt": _round2(disp_h),
                        "mediabox_width_pt": _round2(mediabox_w),
                        "mediabox_height_pt": _round2(mediabox_h),
                    },
                    "text_chars": len(joined.strip()),
                    "alnum_chars": alnum,
                    "image_count": image_count,
                    "image_area_ratio": 0.5 if chart_candidate and image_count else 0.0,
                    "low_res_image": low_res_image,
                    "title": (lines[0]["text"][:120] if lines else None),
                    "blocks": blocks,
                    "backend": "pypdf-fallback",
                    "crop_transform_template": {
                        "space": "display_pt_top_left",
                        "rotation": rotation,
                        "dpi_default": 200,
                        "scale": round(200 / 72.0, 4),
                        "width_pt": _round2(disp_w),
                        "height_pt": _round2(disp_h),
                    },
                }
            )
        return pages
    finally:
        logger.disabled = old_disabled


def _scan_pages(path: Path, source_id: str, root_id: str, probe: dict) -> list[dict]:
    try:
        import pypdfium2  # noqa: F401
    except ImportError:
        return _scan_pages_pypdf_fallback(path, source_id, root_id, probe)
    return _scan_pages_pdfium(path, source_id, root_id, probe)


# ---------------------------------------------------------------------------
# 枚举与清册构建
# ---------------------------------------------------------------------------

def _iter_root_files(root: ReferenceRoot, extensions: tuple[str, ...]) -> tuple[list[tuple[Path, str, str]], dict]:
    """只读遍历授权根（不跟随符号链接目录）。

    返回 ([(路径, 根内相对POSIX路径, 特殊状态)], 统计)。
    特殊状态 ``symlink_escape`` 表示解析后越出根——调用方只登记不读取。
    """
    root_path = Path(root.path).expanduser()
    summary = {
        "skipped_dirs": 0,
        "symlink_dirs_skipped": 0,
        "outside_root_files": 0,
        "files_seen": 0,
        "non_pdf_seen": 0,
    }
    try:
        root_resolved = root_path.resolve()
    except OSError:
        return [], summary
    exts = {e.lower() for e in extensions}
    found: list[tuple[Path, str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        kept: list[str] = []
        for dirname in dirnames:
            full = Path(dirpath) / dirname
            if dirname in SKIP_DIR_NAMES:
                summary["skipped_dirs"] += 1
                continue
            # R2.3.11：junction 剪枝 + resolve() 不越出授权根校验。
            if is_link_or_junction(full):
                summary["symlink_dirs_skipped"] += 1
                continue
            try:
                full.resolve().relative_to(root_resolved)
            except (ValueError, OSError):
                summary["symlink_dirs_skipped"] += 1
                continue
            kept.append(dirname)
        dirnames[:] = kept
        for name in filenames:
            summary["files_seen"] += 1
            path = Path(dirpath) / name
            suffix = path.suffix.lower()
            # 云占位后缀链（x.pdf.baiduyun）底层仍是目标格式，须枚举再登记占位
            underlying = ""
            if is_placeholder_name(name):
                parts = [p for p in name.lower().split(".") if p != "baiduyun"]
                underlying = f".{parts[-1]}" if len(parts) > 1 else ""
            if suffix not in exts and underlying not in exts:
                summary["non_pdf_seen"] += 1
                continue
            try:
                rel = path.relative_to(root_path).as_posix()
            except ValueError:
                summary["outside_root_files"] += 1
                continue
            try:
                resolved = path.resolve()
                resolved.relative_to(root_resolved)
                special = ""
            except (ValueError, OSError):
                special = "symlink_escape"
            found.append((path, rel, special))
    found.sort(key=lambda item: item[1])
    return found, summary


def _scan_one_book(
    path: Path,
    rel_posix: str,
    root_id: str,
    special: str,
) -> tuple[dict, list[dict]]:
    """筛查并扫描单册；返回 (书记录, 页记录列表)。书记录含私有路径/文本。"""
    record: dict = {
        "root_id": root_id,
        "rel_path": rel_posix,
        "file_name": path.name,
        "source_id": None,
        "sha256": None,
        "size_bytes": None,
        "mtime_ns": None,
        "category": "readable",
        "page_count": 0,
        "metadata": {},
        "toc_entries": [],
    }
    if special == "symlink_escape":
        record.update(category="symlink_escape", detail="链接解析后越出授权根，未读取内容")
        return record, []

    # 云占位：文件名后缀链或离线属性，绝不触发下载/读取
    if is_placeholder_name(path.name) or _is_offline_placeholder(path):
        record.update(category="placeholder", detail="云同步占位文件，未触发下载、未读取内容")
        return record, []

    try:
        stat = path.stat()
    except OSError as exc:
        record.update(category="corrupt", detail=f"无法 stat（{type(exc).__name__}）")
        return record, []
    record["size_bytes"] = stat.st_size
    record["mtime_ns"] = stat.st_mtime_ns

    limit = _size_limit()
    if stat.st_size > limit:
        record.update(
            category="too_large",
            detail=f"文件超过 {limit} 字节上限，未读取全文",
            size_limit=limit,
        )
        return record, []

    if stat.st_size == 0:
        record.update(category="empty", detail="零字节文件")
        return record, []

    try:
        digest = sha256_file(path)
    except OSError as exc:
        record.update(category="corrupt", detail=f"读取失败（{type(exc).__name__}）")
        return record, []
    record["sha256"] = digest
    record["source_id"] = book_source_id(digest)

    probe = _probe_with_pypdf(path)
    if probe.get("category") in ("encrypted", "corrupt"):
        record.update(category=probe["category"], detail=probe.get("detail", ""))
        return record, []

    record["metadata"] = probe.get("metadata") or {}
    try:
        pages = _scan_pages(path, record["source_id"], root_id, probe)
    except Exception as exc:  # noqa: BLE001 - 打开/扫描异常归为损坏，保留哈希身份
        record.update(category="corrupt", detail=f"页面扫描失败（{type(exc).__name__}）")
        return record, []

    record["page_count"] = len(pages)
    record["backend"] = "pypdfium2" if pages and "backend" not in pages[0] else (
        pages[0].get("backend", "pypdfium2") if pages else "pypdfium2"
    )

    # 目录：先大纲条目，后目录页文本行（大纲已给出物理页时优先）
    toc_entries: list[dict] = list(probe.get("outline_entries") or [])
    if len(toc_entries) < 2:
        page_texts = {
            int(p["page_no"]): "\n".join(str(b.get("text") or "") for b in (p.get("blocks") or []))
            for p in pages[:60]
        }
        # 只在含「目录」标题附近的页解析，避免正文编号行误报
        toc_like = {
            no: text for no, text in page_texts.items() if "目录" in text[:2000]
        }
        if toc_like:
            toc_entries = parse_toc_lines(toc_like)
    record["toc_entries"] = toc_entries[:500]

    pages_blocks = {
        int(p["page_no"]): list(p.get("blocks") or []) for p in pages if int(p["page_no"]) <= 6
    }
    identity = extract_book_identity(pages_blocks, record["metadata"], path.name, record["toc_entries"])
    record.update(identity)

    annotate_cross_page_refs(pages)
    return record, pages


def build_inventory(
    cfg: LibraryConfig,
    previous: dict | None = None,
    *,
    reuse_unchanged: bool = True,
    extensions: tuple[str, ...] = DEFAULT_EXTENSIONS,
) -> dict:
    """四根（或配置任意根）清册：筛查 + 哈希 + 逐页扫描 + 路由。

    ``previous`` 为上次私有清册 dict：同根同相对路径且 size/mtime_ns
    未变、或同 SHA-256 已扫过时复用页记录（只重算变化文件）；
    ``reuse_unchanged=False`` 时强制全量。返回完整私有清册（含路径
    与逐页文本），只能写私有工作区，公开面经 ``public_inventory_summary``。
    """
    enabled = cfg.enabled_roots()
    if not enabled:
        raise BookRoutingError("book_root_unavailable", "配置中没有启用的书籍根")

    prev_books_by_rel: dict[tuple[str, str], dict] = {}
    prev_pages_by_source: dict[str, list[dict]] = defaultdict(list)
    if previous:
        for book in previous.get("books") or []:
            if book.get("rel_path"):
                prev_books_by_rel[(str(book.get("root_id") or ""), str(book["rel_path"]))] = book
        for page in previous.get("pages") or []:
            if page.get("source_id"):
                prev_pages_by_source[str(page["source_id"])].append(page)

    books: list[dict] = []
    pages_all: list[dict] = []
    roots_out: list[dict] = []
    reused = 0
    rescanned = 0
    unavailable = 0

    for root in enabled:
        root_path = Path(root.path).expanduser()
        root_info: dict = {"root_id": root.id, "status": "ok"}
        if not root_path.is_dir():
            root_info["status"] = "book_root_unavailable"
            root_info["detail"] = "授权根不存在或不可达（路径见私有配置）"
            roots_out.append(root_info)
            unavailable += 1
            continue
        files, enum_summary = _iter_root_files(root, extensions)
        root_info["enum"] = enum_summary
        root_info["pdf_seen"] = len(files)
        for path, rel_posix, special in files:
            # 增量复用：同根同路径 size+mtime 未变，或同哈希已扫过
            reused_pages: list[dict] | None = None
            reused_book: dict | None = None
            if reuse_unchanged and previous and special == "":
                try:
                    stat = path.stat()
                except OSError:
                    stat = None
                if stat is not None:
                    prev = prev_books_by_rel.get((root.id, rel_posix))
                    if (
                        prev is not None
                        and prev.get("category") == "readable"
                        and prev.get("size_bytes") == stat.st_size
                        and prev.get("mtime_ns") == stat.st_mtime_ns
                        and prev.get("source_id") in prev_pages_by_source
                    ):
                        reused_book = prev
                        reused_pages = prev_pages_by_source[str(prev["source_id"])]
                    elif prev is not None and prev.get("sha256") and prev.get("category") in (
                        "placeholder", "encrypted", "corrupt", "too_large", "empty", "symlink_escape",
                    ) and prev.get("size_bytes") == stat.st_size and prev.get("mtime_ns") == stat.st_mtime_ns:
                        reused_book = prev
                        reused_pages = []
            if reused_book is not None:
                # 深拷贝后刷新根/路径归属（改名复用时 rel_path 更新）
                book = copy.deepcopy(reused_book)
                book["root_id"] = root.id
                book["rel_path"] = rel_posix
                book["file_name"] = path.name
                book["category"] = reused_book.get("category") or "readable"
                copied_pages = copy.deepcopy(reused_pages or [])
                for page in copied_pages:
                    page["root_id"] = root.id
                books.append(book)
                pages_all.extend(copied_pages)
                reused += 1
                continue

            # R3.10：同哈希复用先算哈希——命中 prev_pages_by_source
            # 时直接复用页记录，跳过 _scan_one_book 的逐页重扫
            # （旧实现先扫完再丢弃扫描结果，白做一遍 PDF 解析）。
            _hash_reused = False
            if reuse_unchanged and previous and special == "":
                try:
                    _digest = sha256_file(path)
                except OSError:
                    _digest = None
                if _digest:
                    for _prev_book in prev_books_by_rel.values():
                        if _prev_book.get("sha256") == _digest and _prev_book.get("category") == "readable":
                            _src_id = str(_prev_book.get("source_id") or "")
                            if _src_id in prev_pages_by_source:
                                book = copy.deepcopy(_prev_book)
                                book["root_id"] = root.id
                                book["rel_path"] = rel_posix
                                book["file_name"] = path.name
                                pages = copy.deepcopy(prev_pages_by_source[_src_id])
                                for page in pages:
                                    page["root_id"] = root.id
                                books.append(book)
                                pages_all.extend(pages)
                                reused += 1
                                _hash_reused = True
                            break
            if _hash_reused:
                continue
            book, pages = _scan_one_book(path, rel_posix, root.id, special)
            rescanned += 1
            books.append(book)
            pages_all.extend(pages)
        root_info["file_count"] = sum(1 for b in books if b.get("root_id") == root.id)
        roots_out.append(root_info)

    if unavailable == len(enabled):
        raise BookRoutingError(
            "book_root_unavailable", "全部书籍根不可用（不存在或不可达）；请核对私有配置中的授权根路径"
        )

    analyze_book_relations(books)

    # 精确重复文件共享同一来源页：页清单按 page_id 去重（首见保留），
    # 书记录仍逐件保留 page_count；总页数以唯一来源页计，状态合计据此对账
    seen_page_ids: set[str] = set()
    unique_pages: list[dict] = []
    for page in pages_all:
        pid = str(page.get("page_id") or "")
        if pid in seen_page_ids:
            continue
        seen_page_ids.add(pid)
        unique_pages.append(page)
    pages_all = unique_pages

    # 按册路由（目录范围/标题/关键词/邻页）
    pages_by_source: dict[str, list[dict]] = defaultdict(list)
    for page in pages_all:
        pages_by_source[str(page.get("source_id") or "")].append(page)
    book_by_source = {str(b.get("source_id")): b for b in books if b.get("source_id")}
    for source_id, book_pages in pages_by_source.items():
        book = book_by_source.get(source_id)
        route_pages(book_pages, (book or {}).get("toc_entries") or [])

    pages_all.sort(key=lambda p: (str(p.get("root_id") or ""), str(p.get("source_id") or ""), int(p.get("page_no") or 0)))

    status_counts = page_status_counts([str(p.get("status")) for p in pages_all])
    categories = Counter(str(b.get("category") or "") for b in books)
    inventory: dict = {
        "version": BOOK_INVENTORY_VERSION,
        "contract_version": BOOK_CONTRACT_VERSION,
        "generated_at": _utc_now(),
        "roots": roots_out,
        "books": books,
        "pages": pages_all,
        "summary": {
            "totals": {
                "files": len(books),
                "pages": len(pages_all),
                "by_category": dict(categories),
                "page_status_counts": status_counts,
            },
            "reused_files": reused,
            "rescanned_files": rescanned,
        },
    }
    validate_inventory_totals(inventory)
    return inventory


__all__ = [
    "BOOK_INVENTORY_VERSION",
    "BookRoutingError",
    "DEFAULT_EXTENSIONS",
    "DISCIPLINE_KEYWORDS",
    "DIVISION_KEYWORDS",
    "LOCATION_KEYWORDS",
    "MAX_BOOK_SIZE_BYTES",
    "NEIGHBOR_ROUTE_MAX_GAP",
    "PROCESS_KEYWORDS",
    "SAMPLE_CATEGORIES",
    "analyze_book_relations",
    "annotate_cross_page_refs",
    "build_inventory",
    "build_sample",
    "classify_block_kind",
    "classify_page_signals",
    "count_alnum",
    "crop_pixel_to_page_point",
    "crop_transform",
    "diff_inventories",
    "extract_book_identity",
    "extract_figure_no",
    "extract_printed_page",
    "extract_table_no",
    "garbled_text_layer",
    "is_caption_text",
    "is_formula_text",
    "looks_like_table_row",
    "page_point_to_crop_pixel",
    "page_sample_categories",
    "parse_toc_lines",
    "public_inventory_summary",
    "reconcile_expected",
    "route_pages",
    "validate_inventory_totals",
]
