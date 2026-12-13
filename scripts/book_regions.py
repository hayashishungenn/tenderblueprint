"""S51 隔离页重识别分区：只读清点 s38、重算分区、独立结果库（计划模式）。

边界：
- 只读打开 s38 的 ``queue.sqlite``（``mode=ro``），绝不写该库、不覆盖 s38；
  结果只写独立的 ``regions.sqlite``（默认本机私有工作区 ``book-workspace/s51``，
  路径可配置）。历史 ``retry_boxes`` 仅作对照保存，新分区一律按原始页类别、
  渲染尺寸与 rotation 重算，不复用旧坐标。
- 分区是纯函数（``partition_page``）：输入页 dict + 渲染尺寸 + rotation +
  类别标志，输出区域列表（id/kind/box/reading_order/source/pending）。
  渲染图须为已按 rotation 显示方向生成的图像（与 ``book_batch.recognize``
  的渲染尺寸同口径），分区坐标即该显示图像素坐标（半开区间，左上原点）。
  双栏按左栏读完再右栏的顺序；通栏标题、跨栏表格以显式版面提示
  （layout）切成全宽横带并从栏内挖除，无法判定跨栏位置时整页标
  ``pending_layout`` 而不是猜测切分。
- 本轮只做只读清点、分区预览能力与 ``--plan-only`` 试验清单（纯元数据，
  不含页正文），不调用任何模型；真实重识别试跑由主代理另行执行。
  每页最多两轮尝试的上限、尝试留存与对照统计接口先行落地。

版面提示（layout，dict，均为 0..1 分数坐标，x0==0 且 x1==1 的横带）：
    {
      "columns": 2,                     # 栏数 1|2，缺省按类别两栏标志推断
      "split_x": 0.5,                   # 两栏中缝分数位置（0.1..0.9）
      "title_box": [0, 0, 1, 0.12],     # 通栏标题带 -> heading_full_width
      "table_box": [0, 0.5, 1, 0.7],    # 跨栏表格带 -> table_cross_column
      "caption_box": [...],             # 精确图注框（原样裁切，不挖栏）
      "figure_box": [...],              # 精确图区框
      "zones": [{"kind": "heading_full_width"|"table_cross_column"|"table"
                          |"caption"|"figure", "box": [x0, y0, x1, y1]}],
      "table": true,                    # 仅声明类别（两栏时仍需 table_box）
      "cross_column_table": true,       # 同上
    }
横带类（标题/表格）以 y 区间互不重叠为限进行栏挖除；caption/figure 为
精确区，与栏重叠时只去除完全相同的重复框并按 y 起点插入阅读顺序。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

SCHEMA = "regions/1"
PLAN_VERSION = "regions-plan/1"
MAX_ATTEMPTS_PER_PAGE = 2
MAX_TRIAL_PAGES = 40
OUTCOMES: tuple[str, ...] = ("repaired", "new_errors", "not_improved", "pending_review")
_BAND_KINDS = ("heading_full_width", "table_cross_column", "table")
_EXACT_KINDS = ("caption", "figure")
_ZONE_KINDS = _BAND_KINDS + _EXACT_KINDS

__all__ = [
    "MAX_ATTEMPTS_PER_PAGE",
    "MAX_TRIAL_PAGES",
    "OUTCOMES",
    "build_plan",
    "classify_outcome",
    "comparison_stats",
    "ensure_output_outside_repo",
    "load_attempts",
    "load_held",
    "load_isolated_records",
    "main",
    "normalize_rotation",
    "open_regions_db",
    "partition_page",
    "problem_type",
    "record_attempt",
    "render_page_image",
    "save_plan",
    "signature",
    "summarize_outcomes",
    "validate_regions",
    "validate_size",
    "write_preview_crops",
]


def signature(obj):
    """与 book_batch 相同的记录校验签名（对 [page_id, status, record] 计算）。"""
    return sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def normalize_rotation(value) -> int:
    """归一化显示旋转角（度），仅接受 90 的整数倍。

    1/2/3 式四分之一圈、45 等非 90 倍数与非整数一律拒绝；
    负角与超过 360 的角按模 360 归一（如 -90 -> 270，450 -> 90）。
    """
    if not _is_int(value):
        raise ValueError("invalid_rotation: 旋转须为整数角度")
    if value % 90:
        raise ValueError("invalid_rotation: 旋转须为 90 的倍数")
    return value % 360


def validate_size(size) -> tuple[int, int]:
    """校验渲染尺寸 (宽, 高)：正整数二元组/列表，返回 (w, h)。"""
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise ValueError("invalid_size: 渲染尺寸须为 (宽, 高) 二元组")
    width, height = size
    if not _is_int(width) or not _is_int(height) or width < 1 or height < 1:
        raise ValueError("invalid_size: 渲染尺寸须为正整数")
    return int(width), int(height)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def ensure_output_outside_repo(path, *, what: str = "输出") -> Path:
    """仓外守卫（参照 s54_trial._ensure_private_target/unsafe_output 思路）。

    目标须落在仓外且属于私有工作区（LOCALAPPDATA/TenderBlueprint）或系统
    临时目录内；仓内路径与仓外任意路径一律拒绝，错误码 ``unsafe_output``，
    在任何建表/写文件之前校验。返回规范化后的目标路径（不创建任何文件）。
    """
    target = Path(os.path.expandvars(str(path))).expanduser()
    try:
        resolved = target.resolve()
    except OSError as exc:
        raise ValueError(f"unsafe_output: {what}路径无法解析") from exc
    if _is_within(resolved, _repo_root()):
        raise ValueError(f"unsafe_output: {what}禁止落在仓库内")
    allowed: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        allowed.append((Path(local) / "TenderBlueprint").resolve())
    allowed.append(Path(tempfile.gettempdir()).resolve())
    if not any(_is_within(resolved, base) for base in allowed):
        raise ValueError(f"unsafe_output: {what}须位于私有工作区或系统临时目录")
    return resolved


def _same_file_file(path: Path, other: Path) -> bool:
    """判断两路径是否同一文件：优先 samefile，缺失时回退 st_dev+st_ino。"""
    if not path.is_file() or not other.is_file():
        return False
    try:
        return os.path.samefile(path, other)
    except OSError:
        try:
            first = path.stat()
            second = other.stat()
        except OSError:
            return False
        return (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)


def _file_identity(path: Path) -> dict | None:
    """文件身份指纹（设备+inode+规范路径），文件不存在时返回 None。"""
    target = Path(path)
    if not target.is_file():
        return None
    stat = target.stat()
    resolved = target.resolve()
    return {
        "canonical_path": str(resolved),
        "st_dev": int(stat.st_dev),
        "st_ino": int(stat.st_ino),
    }


def _issues_of(page: dict) -> list[str]:
    raw = page.get("issues") or []
    if not isinstance(raw, (list, tuple)) or not all(isinstance(x, str) for x in raw):
        raise ValueError("invalid_page: issues 须为字符串列表")
    return list(raw)


def _categories_of(page: dict, explicit=None) -> set[str]:
    """合并显式类别与页内标志：categories/sample_categories/flags/hints。"""
    found: set[str] = set()
    sources = []
    if explicit is not None:
        sources.append(explicit)
    for key in ("categories", "sample_categories", "flags", "hints"):
        value = page.get(key)
        if isinstance(value, (list, tuple, set)):
            sources.append(value)
    for source in sources:
        for item in source:
            if isinstance(item, str):
                found.add(item)
    if "order_uncertain" in found:
        found.add("two_column")
    # 完整清册页（带 blocks/status）再按 books 的抽样类别补齐。
    # 分类异常不静默吞掉：一律上抛，由 build_plan 标该页 pending（见 categories_error）。
    from tenderblueprint.distill.books import page_sample_categories

    found.update(page_sample_categories(page))
    return found


def _frac_box(box, width: int, height: int, *, full_width: bool = False) -> list[int]:
    """分数框 [x0,y0,x1,y1]（0..1）转像素框；横带须全宽（x0==0, x1==1）。"""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise ValueError("invalid_layout: 版面框须为 [x0, y0, x1, y1]")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in box):
        raise ValueError("invalid_layout: 版面框须为 0..1 的数值")
    x0, y0, x1, y1 = (float(v) for v in box)
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValueError("invalid_layout: 版面框须满足 0<=x0<x1<=1 且 0<=y0<y1<=1")
    if full_width and not (x0 == 0.0 and x1 == 1.0):
        raise ValueError("invalid_layout: 通栏/跨栏分区须全宽（x0==0 且 x1==1）")
    px = [
        max(0, min(width, round(x0 * width))),
        max(0, min(height, round(y0 * height))),
        max(0, min(width, round(x1 * width))),
        max(0, min(height, round(y1 * height))),
    ]
    if px[2] <= px[0] or px[3] <= px[1]:
        raise ValueError("invalid_layout: 版面框换算后无面积")
    return px


def _chunk_range(y0: int, y1: int, max_height, overlap: int) -> list[tuple[int, int]]:
    """把 [y0,y1) 按高度上限切块，相邻块至多 overlap 行重叠（钳制在区间内）。"""
    if y1 <= y0:
        return []
    if max_height is None:
        count = 1
    else:
        count = max(1, -(-(y1 - y0) // max_height))
    bounds = [y0 + (y1 - y0) * i // count for i in range(count + 1)]
    chunks = []
    for idx in range(count):
        top, bottom = bounds[idx], bounds[idx + 1]
        if overlap and bottom - top > 1:
            common = min(overlap, bottom - top - 1)
            if idx > 0:
                top = max(y0, top - common // 2)
            if idx < count - 1:
                bottom = min(y1, bottom + (common - common // 2))
        if bottom > top:
            chunks.append((top, bottom))
    return chunks


def validate_regions(regions, size) -> bool:
    """校验区域列表：编号连续（1..n）、框为页内正面积整数框、无重复 ID/框。"""
    width, height = validate_size(size)
    if not isinstance(regions, (list, tuple)):
        raise ValueError("invalid_region: 区域列表须为列表")
    seen_ids: set[str] = set()
    seen_boxes: set[tuple[int, int, int, int]] = set()
    orders: list[int] = []
    for region in regions:
        if not isinstance(region, dict):
            raise ValueError("invalid_region: 区域须为对象")
        for key in ("id", "kind", "box", "reading_order", "source", "pending"):
            if key not in region:
                raise ValueError(f"invalid_region: 缺少字段 {key}")
        if not isinstance(region["id"], str) or not region["id"]:
            raise ValueError("invalid_region: 区域 id 不能为空")
        if region["id"] in seen_ids:
            raise ValueError("invalid_region: 区域 id 重复")
        seen_ids.add(region["id"])
        if not _is_int(region["reading_order"]) or region["reading_order"] < 1:
            raise ValueError("invalid_region: 阅读顺序须为正整数")
        orders.append(region["reading_order"])
        box = region["box"]
        if box is None:
            if not region["pending"]:
                raise ValueError("invalid_region: 空框区域须标记 pending")
            continue
        if (not isinstance(box, (list, tuple)) or len(box) != 4
                or not all(_is_int(v) for v in box)):
            raise ValueError("invalid_region: 区域框须为整数四元组")
        x0, y0, x1, y1 = (int(v) for v in box)
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError("invalid_region: 区域框越界或无面积")
        key = (x0, y0, x1, y1)
        if key in seen_boxes:
            raise ValueError("invalid_region: 区域框重复")
        seen_boxes.add(key)
    if orders != list(range(1, len(regions) + 1)):
        raise ValueError("invalid_region: 阅读顺序须自 1 起连续")
    return True


def partition_page(page, size, rotation=None, *, categories=None, layout=None,
                   max_region_height=900, overlap_y=0) -> list[dict]:
    """按页类别、渲染尺寸与 rotation 重算单页分区（纯函数，不读旧坐标）。

    返回区域列表，每项含 id/kind/box/reading_order/source/pending；
    box 为 [x0,y0,x1,y1] 半开像素框，pending 且无法定位时 box 为 None。
    双栏左栏在前、右栏在后（各栏内自上而下）；通栏标题与跨栏表格经
    layout 横带从栏内挖除单独成区。两栏页疑似跨栏表格但无 table_box
    时整页返回一个 pending_layout 区，不猜测位置。
    rotation 缺省取 page["rotation"]（缺省 0），非 90 倍数拒绝。
    """
    if not isinstance(page, dict):
        raise ValueError("invalid_page: 页须为对象")
    width, height = validate_size(size)
    if rotation is None:
        rotation = page.get("rotation", 0)
    normalize_rotation(rotation)
    cats = _categories_of(page, categories)
    issues = _issues_of(page)
    truncated = "truncated" in issues
    if layout is None:
        layout = page.get("layout")
    layout = layout or {}
    if not isinstance(layout, dict):
        raise ValueError("invalid_layout: 版面提示须为对象")
    if max_region_height is not None and (not _is_int(max_region_height) or max_region_height < 1):
        raise ValueError("invalid_layout: 区域高度上限须为正整数或 None")
    if not _is_int(overlap_y) or overlap_y < 0:
        raise ValueError("invalid_layout: 纵向重叠须为非负整数")

    columns = layout.get("columns")
    if columns is None:
        columns = 2 if "two_column" in cats else 1
    if not _is_int(columns) or columns not in (1, 2):
        raise ValueError("invalid_layout: 本版仅支持 1|2 栏")
    wants_table = "table" in cats or layout.get("table") is True or layout.get("cross_column_table") is True
    if wants_table:
        cats.add("table")

    # 解析版面提示：横带（标题/跨栏表格）与精确区（图注/图区）。
    bands: list[tuple[str, list[int], str]] = []
    exacts: list[tuple[str, list[int], str]] = []

    def add_zone(kind: str, box, source: str) -> None:
        if kind in _BAND_KINDS:
            bands.append((kind, _frac_box(box, width, height, full_width=True), source))
        elif kind in _EXACT_KINDS:
            exacts.append((kind, _frac_box(box, width, height), source))
        else:
            raise ValueError(f"invalid_layout: 未知分区类型 {kind}")

    if layout.get("title_box") is not None:
        add_zone("heading_full_width", layout["title_box"], "layout:title_box")
    if layout.get("table_box") is not None:
        add_zone("table_cross_column" if columns == 2 else "table",
                 layout["table_box"], "layout:table_box")
    if layout.get("caption_box") is not None:
        add_zone("caption", layout["caption_box"], "layout:caption_box")
    if layout.get("figure_box") is not None:
        add_zone("figure", layout["figure_box"], "layout:figure_box")
    zones = layout.get("zones") or []
    if not isinstance(zones, (list, tuple)):
        raise ValueError("invalid_layout: zones 须为列表")
    for zone in zones:
        if not isinstance(zone, dict) or "kind" not in zone or "box" not in zone:
            raise ValueError("invalid_layout: zones 项须含 kind 与 box")
        add_zone(str(zone["kind"]), zone["box"], f"layout:zones:{zone['kind']}")
    bands.sort(key=lambda item: (item[1][1], item[1][3]))
    for prev, cur in zip(bands, bands[1:]):
        if cur[1][1] < prev[1][3]:
            raise ValueError("invalid_layout: 通栏横带纵向重叠")
    exacts.sort(key=lambda item: item[1][1])

    page_key = str(page.get("page_id") or page.get("id") or "page")
    raw: list[dict] = []

    def finish(items: list[dict]) -> list[dict]:
        # 去完全重复框（保留阅读顺序最早者），再连续编号。
        seen: set[tuple[int, ...]] = set()
        kept = []
        for item in items:
            if item["box"] is not None:
                key = tuple(item["box"])
                if key in seen:
                    continue
                seen.add(key)
            kept.append(item)
        out = []
        for idx, item in enumerate(kept, 1):
            out.append({
                "id": f"{page_key}#region-{idx:02d}",
                "kind": item["kind"],
                "box": item["box"],
                "reading_order": idx,
                "source": item["source"],
                "pending": bool(item["pending"]),
            })
        validate_regions(out, (width, height))
        return out

    has_caption_zone = any(kind == "caption" for kind, _, _ in exacts)
    needs_caption = "missing_caption" in issues and not has_caption_zone
    caption_pending = {
        "kind": "caption_pending", "box": None,
        "source": "needs_layout:missing_caption", "pending": True,
    }

    # 两栏页疑似跨栏表格却未给位置：整页待核，不按栏猜测切分。
    if columns == 2 and wants_table and not any(k.startswith("table") for k, _, _ in bands):
        pending = [{
            "kind": "pending_layout", "box": [0, 0, width, height],
            "source": "needs_layout:cross_column_table", "pending": True,
        }]
        if needs_caption:
            pending.append(caption_pending)
        return finish(pending)

    split_x = layout.get("split_x", 0.5)
    if isinstance(split_x, bool) or not isinstance(split_x, (int, float)):
        raise ValueError("invalid_layout: split_x 须为 0..1 数值")
    if not 0.1 <= float(split_x) <= 0.9:
        raise ValueError("invalid_layout: split_x 须在 0.1..0.9")
    if columns == 2:
        split_px = round(float(split_x) * width)
        if not 1 <= split_px < width:
            raise ValueError("invalid_layout: 中缝换算后无栏宽")
        col_ranges = [(0, split_px), (split_px, width)]
        base_source = f"rule:columns=2;split_x={float(split_x)}"
    else:
        col_ranges = [(0, width)]
        base_source = "rule:columns=1"

    # 表格截断：单栏表格区与跨栏表格带改用更矮切块，避免再次截断。
    col_max = max_region_height
    col_source = base_source
    if truncated and "table" in cats and columns == 1 and col_max is not None:
        col_max = max(1, col_max // 2)
        col_source += ";table_truncated_split"

    def emit_columns(y0: int, y1: int) -> None:
        if y1 <= y0:
            return
        for col_idx, (x0, x1) in enumerate(col_ranges):
            if columns == 1:
                kind = "body"
            elif col_idx == 0:
                kind = "column_left"
            else:
                kind = "column_right"
            for top, bottom in _chunk_range(y0, y1, col_max, overlap_y):
                raw.append({"kind": kind, "box": [x0, top, x1, bottom],
                            "source": col_source, "pending": False})

    cursor = 0
    for kind, box, source in bands:
        emit_columns(cursor, box[1])
        band_max = None if kind == "heading_full_width" else max_region_height
        band_source = source
        if truncated and kind.startswith("table") and band_max is not None:
            band_max = max(1, band_max // 2)
            band_source += ";table_truncated_split"
        for top, bottom in _chunk_range(box[1], box[3], band_max, overlap_y):
            raw.append({"kind": kind, "box": [0, top, width, bottom],
                        "source": band_source, "pending": False})
        cursor = box[3]
    emit_columns(cursor, height)

    # 精确区按 y 起点插入既有阅读顺序（完全重复框随后统一去除）。
    for kind, box, source in exacts:
        pos = len(raw)
        for idx, item in enumerate(raw):
            if item["box"] is not None and item["box"][1] >= box[1]:
                pos = idx
                break
        raw.insert(pos, {"kind": kind, "box": box, "source": source, "pending": False})
    if needs_caption:
        raw.append(caption_pending)
    if not raw:
        raw.append({"kind": "pending_layout", "box": [0, 0, width, height],
                    "source": "needs_layout:empty_partition", "pending": True})
    return finish(raw)


def problem_type(issues, categories=()) -> str:
    """把 OCR 问题粗分层（供按根+问题类型分层抽样），优先级固定。"""
    found = set(issues or [])
    cats = set(categories or [])
    if "empty_output" in found:
        return "empty_text"
    if "truncated" in found:
        return "table_truncated" if "table" in cats else "truncated"
    if "missing_caption" in found:
        return "missing_caption"
    if "token_repeat_limit" in found:
        return "token_repeat_limit"
    if "garbled" in found:
        return "garbled"
    if any(str(x).startswith("repeat") for x in found):
        return "repeat"
    if "malformed_body" in found:
        return "malformed"
    if "symbols_only" in found:
        return "symbols_only"
    if "abnormal_status" in found:
        return "abnormal_status"
    return str(sorted(found)[0]) if found else "other"


def classify_outcome(original_issues, attempt_issues) -> str:
    """对照结论：修复 / 新增错误 / 未改善 / 待核（四选一）。

    出现原问题之外的新问题码优先记新增错误；尝试问题为空且原有
    问题非空记修复；仍为原问题子集（含未变）记未改善；无尝试
    或原问题本就为空记待核。
    """
    if attempt_issues is None:
        return "pending_review"
    original = set(original_issues or [])
    attempt = set(attempt_issues or [])
    if attempt - original:
        return "new_errors"
    if not attempt and original:
        return "repaired"
    if attempt:
        return "not_improved"
    return "pending_review"


def summarize_outcomes(outcomes) -> dict:
    """统计四类对照计数（缺失类补 0），供计划模式空统计与库内统计共用。"""
    counts = Counter(outcomes or [])
    result = {name: int(counts.get(name, 0)) for name in OUTCOMES}
    result["total"] = int(sum(counts.values()))
    return result


# ---------------------------------------------------------------------------
# 只读清点 s38 与留验页（绝不写源库）
# ---------------------------------------------------------------------------

def load_isolated_records(queue_path) -> list[dict]:
    """只读（mode=ro）读取 s38 队列中 status=isolated 的记录。

    校验 checksum（与 book_batch 同口径），损坏直接报错；返回含原始
    record 文本与解析对象的列表，按 page_id 排序。不含任何写入。
    """
    path = Path(queue_path)
    if not path.is_file():
        raise FileNotFoundError(f"s38 队列不存在: {path.name}")
    uri = path.resolve().as_uri() + "?mode=ro"
    records = []
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pages'").fetchone() is None:
            raise ValueError("s38 队列缺少 pages 表")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(pages)")}
        if not {"id", "status", "record", "checksum"}.issubset(columns):
            raise ValueError("s38 队列 pages 表缺少 id/status/record/checksum 列")
        picked = ["id", "status", "record", "checksum"]
        picked += [c for c in ("root", "book") if c in columns]
        rows = conn.execute(
            f"SELECT {','.join(picked)} FROM pages WHERE status='isolated' ORDER BY id"
        ).fetchall()
    for row in rows:
        data = dict(zip(picked, row))
        page_id, status, raw = data["id"], data["status"], data["record"]
        checksum = data.get("checksum")
        if not isinstance(checksum, str) or not checksum:
            raise ValueError("损坏记录 " + str(page_id) + "：checksum 缺失")
        if signature([page_id, status, raw]) != checksum:
            raise ValueError("损坏记录 " + str(page_id))
        try:
            record = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("损坏记录 " + str(page_id)) from exc
        if not isinstance(record, dict):
            raise ValueError("损坏记录 " + str(page_id))
        records.append({
            "page_id": str(page_id),
            "root_id": str(data.get("root") or record.get("root_id") or record.get("root") or ""),
            "source_id": str(data.get("book") or record.get("source_id") or record.get("book") or ""),
            "status": str(status),
            "record_raw": raw,
            "checksum": checksum,
            "record": record,
        })
    return records


def load_held(held_path) -> set[str]:
    """读取留验页清单，兼容 {"jobs":[{"page_id":...}]} 与纯列表两种形状。"""
    path = Path(held_path)
    if not path.is_file():
        raise FileNotFoundError(f"留验清单不存在: {path.name}")
    data = json.loads(path.read_bytes())
    items = data.get("jobs") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("留验清单形状异常")
    held: set[str] = set()
    for item in items:
        page_id = item.get("page_id") if isinstance(item, dict) else item
        if not isinstance(page_id, str) or not page_id:
            raise ValueError("留验清单含无效 page_id")
        held.add(page_id)
    return held


# ---------------------------------------------------------------------------
# 试验计划（纯元数据，不含正文；排除留验、按根+问题类型分层、至多 40 页）
# ---------------------------------------------------------------------------

def build_plan(records, held_ids, *, limit=MAX_TRIAL_PAGES, layout_by_page=None,
               generated_at=None) -> dict:
    """由隔离记录建试验计划：排除留验页，分层选取至多 limit 页（硬上限 40）。

    每页条目只含元数据与分区框（旧 retry_boxes 坐标单列对照保存），
    不含 response 正文。非法 rotation/尺寸/版面单页标 invalid 并记
    稳定错误码，其余页继续。跨栏位置未判定者标 pending_review。
    """
    if not _is_int(limit) or limit < 0:
        raise ValueError("试验页数上限须为非负整数")
    effective_limit = min(limit, MAX_TRIAL_PAGES)
    held = set(held_ids or set())
    layouts = layout_by_page or {}
    pages: list[dict] = []
    excluded_held = 0
    seen: set[str] = set()
    for entry_in in records or []:
        page_id = str(entry_in["page_id"])
        if page_id in seen:
            raise ValueError(f"重复记录 {page_id}")
        seen.add(page_id)
        if page_id in held:
            excluded_held += 1
            continue
        record = entry_in.get("record") or {}
        raw = entry_in.get("record_raw") or json.dumps(record, ensure_ascii=False)
        checksum = entry_in.get("checksum") or signature(
            [page_id, entry_in.get("status") or "isolated", raw])
        hints = record.get("hints") if isinstance(record.get("hints"), list) else []
        issues_raw = record.get("issues") if isinstance(record.get("issues"), list) else []
        issues = [x for x in issues_raw if isinstance(x, str)]
        layout = layouts.get(page_id) or {}
        cats: set[str] = set()
        for value in hints:
            if isinstance(value, str):
                cats.add(value)
        if "order_uncertain" in cats:
            cats.add("two_column")
        for key in ("categories", "sample_categories"):
            for value in record.get(key) or []:
                if isinstance(value, str):
                    cats.add(value)
        for value in layout.get("categories") or []:
            if isinstance(value, str):
                cats.add(value)
        if layout.get("table") is True or layout.get("cross_column_table") is True:
            cats.add("table")
        if "missing_caption" in issues:
            cats.add("caption")
        notes: list[str] = []
        if issues_raw and len(issues) != len(issues_raw):
            notes.append("invalid_issues")
        if isinstance(record.get("retry_boxes"), list) and record.get("retry_boxes"):
            notes.append("old_retry_boxes_ignored")
        size_raw = record.get("size")
        rotation_raw = record.get("rotation", 0)
        synth = {"page_id": page_id, "flags": hints, "blocks": record.get("blocks") or [],
                 "status": record.get("status"), "alnum_chars": record.get("alnum_chars"),
                 "low_res_image": record.get("low_res_image"),
                 "categories": sorted(cats), "issues": issues, "layout": layout}
        try:
            regions = partition_page(synth, size_raw, rotation_raw, categories=cats, layout=layout)
            width, height = validate_size(size_raw)
            norm_rotation = normalize_rotation(rotation_raw)
            status = ("pending_review" if any(r["kind"] == "pending_layout" for r in regions)
                      else "planned")
            size_value: list[int] | None = [width, height]
        except Exception as exc:  # noqa: BLE001 - 单页分类/分区异常标该页待核，不静默
            code = str(exc).split(":", 1)[0].strip() or "invalid"
            regions = []
            if code == "categories_error" or isinstance(exc, ValueError):
                status = "invalid"
            else:
                status = "pending_review"
                code = "categories_error"
            notes.append(code)
            try:
                width, height = validate_size(size_raw)
                size_value = [width, height]
            except ValueError:
                size_value = None
            norm_rotation = rotation_raw if _is_int(rotation_raw) else None
        pages.append({
            "page_id": page_id,
            "root_id": str(entry_in.get("root_id") or ""),
            "source_id": str(entry_in.get("source_id") or ""),
            "page_no": record.get("page") if _is_int(record.get("page")) else None,
            "rotation": norm_rotation,
            "size": size_value,
            "issues": issues,
            "categories": sorted(cats),
            "problem_type": problem_type(issues, cats),
            "old_retry_boxes": record.get("retry_boxes") if isinstance(record.get("retry_boxes"), list) else [],
            "regions": regions,
            "status": status,
            "outcome": "pending_review",
            "in_trial": False,
            "trial_rank": None,
            "notes": notes,
            "original_checksum": checksum,
        })

    # 按 (根, 问题类型) 分层轮转选取：组序固定、组内按 page_id 排序，
    # 与输入顺序无关，可复跑复现同一清单。
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for entry in pages:
        if entry["status"] == "planned":
            groups[(entry["root_id"], entry["problem_type"])].append(entry)
    for group in groups.values():
        group.sort(key=lambda e: e["page_id"])
    trial_ids: list[str] = []
    keys = sorted(groups)
    while len(trial_ids) < effective_limit:
        progressed = False
        for key in keys:
            if len(trial_ids) >= effective_limit:
                break
            group = groups[key]
            if not group:
                continue
            chosen = group.pop(0)
            chosen["in_trial"] = True
            chosen["trial_rank"] = len(trial_ids) + 1
            trial_ids.append(chosen["page_id"])
            progressed = True
        if not progressed:
            break
    stamp = generated_at or datetime.now(timezone.utc).isoformat()
    core = {
        "pages": [{"page_id": e["page_id"], "status": e["status"], "regions": e["regions"],
                   "in_trial": e["in_trial"], "trial_rank": e["trial_rank"]}
                  for e in sorted(pages, key=lambda x: x["page_id"])],
        "trial_page_ids": trial_ids,
    }
    return {
        "version": PLAN_VERSION,
        "generated_at": stamp,
        "plan_signature": sha256(json.dumps(core, sort_keys=True).encode()).hexdigest(),
        "source_count": len(seen),
        "excluded_held": excluded_held,
        "candidate_count": len(pages),
        "trial_limit": effective_limit,
        "trial_page_ids": trial_ids,
        "comparison": summarize_outcomes([e["outcome"] for e in pages]),
        "pages": pages,
    }


# ---------------------------------------------------------------------------
# 独立结果库 regions.sqlite（不触碰 s38；原始记录与每次尝试只追加保留）
# ---------------------------------------------------------------------------

def _guard_source_identity(conn, source_queue=None, *, require_same: bool = False):
    """把源队列文件身份登记到 meta 并在每次打开时核对（在建表之前）。

    - 传入 source_queue 时：先做 same-file 守卫（与结果库同一文件直接拒绝，
      含别名/硬链接）；已登记过身份则核对一致，不一致拒绝换源；
      未登记则登记本次身份。
    - 未传入时：若库内已登记身份，核对源文件仍为同一文件（文件消失或
      已换文件均拒绝），防止偷换源库后继续写。
    """
    key = "source_queue_identity"
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone() is not None
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone() if has_meta else None
    registered = json.loads(row[0]) if row else None
    if source_queue is not None:
        source_path = Path(source_queue)
        identity = _file_identity(source_path)
        if identity is None:
            raise ValueError("源队列不存在，拒绝打开结果库")
        if registered is not None and registered != identity:
            raise ValueError("源队列身份变化，拒绝沿用既有结果库")
        if registered is None and has_meta:
            conn.execute("INSERT INTO meta VALUES (?, ?)",
                         (key, json.dumps(identity, ensure_ascii=False)))
            conn.commit()
        # meta 表尚未建时延迟登记：建表后 open_regions_db 会再次调用本函数落库。
        return identity
    if registered is not None:
        current = _file_identity(Path(registered["canonical_path"]))
        if current is None or current != registered:
            raise ValueError("源队列已被替换或消失，拒绝继续使用既有结果库")
        return registered
    if require_same:
        raise ValueError("结果库未登记源队列身份，拒绝打开")
    return None


def open_regions_db(path, source_queue=None):
    """打开/新建 regions.sqlite 并建表；批次配置与上限变化时拒绝继续。

    建表/写入之前先过两道守卫：(1) 结果库路径须在仓外私有区/临时区
    （unsafe_output）；(2) 与源队列同一文件（按 samefile/设备+inode 身份，
    别名与硬链接同样命中）时拒绝，且把源队列身份登记到 meta，后续每次
    打开核对，未登记身份的新库在须核源场景下拒绝打开。
    """
    target = ensure_output_outside_repo(path, what="结果库")
    if source_queue is not None:
        source_path = Path(source_queue)
        if _same_file_file(target, source_path):
            raise ValueError("结果库与源队列为同一文件，拒绝覆盖 s38")
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    try:
        config = json.dumps({"schema": SCHEMA, "max_attempts_per_page": MAX_ATTEMPTS_PER_PAGE,
                             "max_trial_pages": MAX_TRIAL_PAGES}, sort_keys=True)
        has_meta = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone() is not None
        existing = conn.execute(
            "SELECT value FROM meta WHERE key='config'").fetchone() if has_meta else None
        if existing and existing[0] != config:
            raise ValueError("regions 批次配置变化，请换新批次")
        _guard_source_identity(conn, source_queue)
    except BaseException:
        conn.close()
        raise
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS pages(
      page_id TEXT PRIMARY KEY, root_id TEXT, source_id TEXT, page_no INTEGER,
      status TEXT NOT NULL, outcome TEXT NOT NULL,
      rotation INTEGER, width INTEGER, height INTEGER,
      issues TEXT NOT NULL, categories TEXT NOT NULL, problem_type TEXT,
      old_retry_boxes TEXT NOT NULL, regions TEXT NOT NULL, notes TEXT NOT NULL,
      in_trial INTEGER NOT NULL DEFAULT 0, trial_rank INTEGER,
      original_record TEXT NOT NULL, original_checksum TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS attempts(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      page_id TEXT NOT NULL REFERENCES pages(page_id),
      round_no INTEGER NOT NULL, region_id TEXT NOT NULL,
      response TEXT NOT NULL, issues TEXT NOT NULL, elapsed REAL,
      created_at TEXT NOT NULL,
      UNIQUE(page_id, round_no, region_id));
    CREATE INDEX IF NOT EXISTS idx_attempts_page ON attempts(page_id, round_no);
    """)
    row = conn.execute("SELECT value FROM meta WHERE key='config'").fetchone()
    if row and row[0] != config:
        raise ValueError("regions 批次配置变化，请换新批次")
    if not row:
        conn.execute("INSERT INTO meta VALUES ('config', ?)", (config,))
        conn.commit()
    if source_queue is not None:
        _guard_source_identity(conn, source_queue)
    return conn


def _entry_original_raw(entry: dict) -> str:
    return entry.get("record_raw") or json.dumps(
        entry.get("record") or {}, ensure_ascii=False, sort_keys=True)


def save_plan(conn, plan, records_by_id=None) -> dict:
    """把计划页写入 regions 库；重跑时同页同校验和跳过（不覆盖原始记录）。

    来源记录校验和变化（同 page_id 异 checksum）时整笔回滚报错。
    records_by_id 传入 loader 记录映射以原样保存 record 文本（原始记录
    只入独立结果库、不进计划清单）；缺映射直接报错，不重建假记录。
    返回 inserted/skipped 计数。
    """
    inserted = skipped = 0
    with conn:
        for entry in plan["pages"]:
            page_id = entry["page_id"]
            existing = conn.execute(
                "SELECT original_checksum FROM pages WHERE page_id=?", (page_id,)).fetchone()
            if existing is not None:
                if existing[0] != entry["original_checksum"]:
                    raise ValueError(f"来源记录变化，拒绝覆盖 {page_id}")
                skipped += 1
                continue
            original_raw = ""
            if records_by_id and page_id in records_by_id:
                original_raw = records_by_id[page_id].get("record_raw") or ""
            if not original_raw:
                raise ValueError(f"缺少原始记录，拒绝入库 {page_id}")
            size = entry.get("size") or [None, None]
            conn.execute(
                "INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (page_id, entry.get("root_id", ""), entry.get("source_id", ""),
                 entry.get("page_no"), entry.get("status", "planned"),
                 entry.get("outcome", "pending_review"), entry.get("rotation"),
                 size[0], size[1], json.dumps(entry.get("issues", []), ensure_ascii=False),
                 json.dumps(entry.get("categories", []), ensure_ascii=False),
                 entry.get("problem_type"),
                 json.dumps(entry.get("old_retry_boxes", []), ensure_ascii=False),
                 json.dumps(entry.get("regions", []), ensure_ascii=False),
                 json.dumps(entry.get("notes", []), ensure_ascii=False),
                 1 if entry.get("in_trial") else 0, entry.get("trial_rank"),
                 original_raw, entry["original_checksum"]),
            )
            inserted += 1
    return {"inserted": inserted, "skipped": skipped}


def record_attempt(conn, page_id, round_no, region_id, response, issues=(), elapsed=None):
    """追加一轮（每页至多两轮）分区尝试，原始返回原样保留，禁止重复登记。

    round_no 须为 1..2；pending 区不可尝试。只有本轮全部非 pending 分区
    都已登记（含其余区先前轮次的登记）时，才按本轮问题并集刷新页 outcome
    （修复/新增错误/未改善）；未登记齐全保持 pending_review，不以单区
    结果冒充整页结论。
    """
    if not _is_int(round_no) or not 1 <= round_no <= MAX_ATTEMPTS_PER_PAGE:
        raise ValueError(f"每页最多两轮尝试（上限 {MAX_ATTEMPTS_PER_PAGE}）")
    if not isinstance(issues, (list, tuple)) or not all(isinstance(x, str) for x in issues):
        raise ValueError("尝试问题须为字符串列表")
    row = conn.execute("SELECT regions, issues FROM pages WHERE page_id=?", (page_id,)).fetchone()
    if row is None:
        raise ValueError(f"页未入计划: {page_id}")
    regions = json.loads(row[0])
    target = next((r for r in regions if r.get("id") == region_id), None)
    if target is None:
        raise ValueError(f"未知区域 {region_id}")
    if target.get("pending"):
        raise ValueError(f"待核区域不可尝试 {region_id}")
    if conn.execute("SELECT 1 FROM attempts WHERE page_id=? AND round_no=? AND region_id=?",
                    (page_id, round_no, region_id)).fetchone() is not None:
        raise ValueError(f"重复登记尝试 {page_id} 第{round_no}轮 {region_id}")
    if isinstance(response, (dict, list)):
        response_text = json.dumps(response, ensure_ascii=False)
    elif response is None:
        response_text = "null"
    else:
        response_text = str(response)
    with conn:
        conn.execute(
            "INSERT INTO attempts(page_id, round_no, region_id, response, issues, elapsed, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (page_id, round_no, region_id, response_text,
             json.dumps(list(issues), ensure_ascii=False),
             float(elapsed) if elapsed is not None else None,
             datetime.now(timezone.utc).isoformat()))
        expected = {r["id"] for r in regions if not r.get("pending")}
        covered: set[str] = set()
        round_issues: set[str] = set(issues)
        # 覆盖判定跨轮累计（第 1 轮部分区 + 第 2 轮其余区可补齐）；
        # 问题并集只取本轮，避免上一轮问题改写本轮结论。
        for rid, raw in conn.execute(
                "SELECT region_id, issues FROM attempts WHERE page_id=?",
                (page_id,)):
            covered.add(rid)
        for rid, raw in conn.execute(
                "SELECT region_id, issues FROM attempts WHERE page_id=? AND round_no=?",
                (page_id, round_no)):
            round_issues.update(json.loads(raw))
        if expected and covered >= expected:
            outcome = classify_outcome(json.loads(row[1]), sorted(round_issues))
        else:
            outcome = "pending_review"
        conn.execute("UPDATE pages SET status='attempted', outcome=? WHERE page_id=?",
                     (outcome, page_id))
    return outcome


def load_attempts(conn, page_id=None) -> list[dict]:
    """读取尝试记录（response 为入库的原始返回文本，问题为列表）。"""
    if page_id is None:
        rows = conn.execute("SELECT page_id, round_no, region_id, response, issues, elapsed, created_at"
                            " FROM attempts ORDER BY page_id, round_no, region_id").fetchall()
    else:
        rows = conn.execute("SELECT page_id, round_no, region_id, response, issues, elapsed, created_at"
                            " FROM attempts WHERE page_id=? ORDER BY round_no, region_id",
                            (page_id,)).fetchall()
    return [{"page_id": r[0], "round_no": r[1], "region_id": r[2], "response": r[3],
             "issues": json.loads(r[4]), "elapsed": r[5], "created_at": r[6]} for r in rows]


def comparison_stats(conn) -> dict:
    """从 regions 库统计对照四字段：修复 / 新增错误 / 未改善 / 待核。"""
    outcomes = [row[0] for row in conn.execute("SELECT outcome FROM pages")]
    return summarize_outcomes(outcomes)


# ---------------------------------------------------------------------------
# 分区预览（写私有目录；路径不入库，调用方须放在私有工作区且不入仓）
# ---------------------------------------------------------------------------

def write_preview_crops(image, regions, out_dir, page_id) -> dict:
    """把分区框从已渲染图像裁切为 PNG 写到 out_dir（私有目录）。

    image 为鸭子类型：需有 .size 与 .crop(box).save(path, format=...)，
    与 PIL Image 接口一致（测试可注入假图像）。pending/无框区跳过；
    完全重复框只写一次。返回 {"files": [文件名...], "skipped": n}，
    只回文件名不回全路径，落地路径由调用方保管、禁止入库与入仓。
    """
    width, height = validate_size(getattr(image, "size", None))
    target_dir = ensure_output_outside_repo(out_dir, what="预览目录")
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_page = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(page_id)).strip(".") or "page"
    seen: set[tuple[int, int, int, int]] = set()
    written: list[str] = []
    skipped = 0
    for region in sorted(regions or [], key=lambda r: (r.get("reading_order") or 0)):
        box = region.get("box")
        if box is None or region.get("pending"):
            skipped += 1
            continue
        if (not isinstance(box, (list, tuple)) or len(box) != 4
                or not all(_is_int(v) for v in box)):
            raise ValueError("invalid_region: 预览区域框须为整数四元组")
        x0, y0, x1, y1 = (int(v) for v in box)
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError("invalid_region: 预览区域框越界或无面积")
        if (x0, y0, x1, y1) in seen:
            skipped += 1
            continue
        seen.add((x0, y0, x1, y1))
        kind = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(region.get("kind") or "region"))
        filename = f"{safe_page}__r{int(region.get('reading_order') or 0):02d}_{kind}.png"
        image.crop((x0, y0, x1, y1)).save(str(target_dir / filename), format="PNG")
        written.append(filename)
    return {"files": written, "skipped": skipped}


def render_page_image(pdf_path, page_no):
    """按 book_batch.recognize 同口径渲染单页显示图（真实路径需本机依赖）。

    仅供主代理真实试跑时生成预览/分区调用；自动测试不走此路径
    （禁止读真实 PDF 与调用渲染大图）。依赖缺失时 ImportError 原样抛出。
    """
    if not _is_int(page_no) or page_no < 1:
        raise ValueError("物理页码须从 1 起")
    import pypdfium2 as pdf

    with pdf.PdfDocument(str(pdf_path)) as doc:
        page = doc[page_no - 1]
        image = page.render(scale=min(2.1, 1450 / max(page.get_size()))).to_pil().convert("RGB")
    return image


# ---------------------------------------------------------------------------
# CLI：--plan-only 只做清点与清单；真实模型调用不在本脚本内实现
# ---------------------------------------------------------------------------

def _default_base() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home()) / "TenderBlueprint"


def _load_layout_file(path) -> dict:
    data = json.loads(Path(path).read_bytes())
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise ValueError("版面提示文件须为 {page_id: layout} 对象")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    base = _default_base()
    s38_queue = base / "book-workspace" / "s38" / "queue.sqlite"
    parser.add_argument("--queue", type=Path, default=s38_queue,
                        help="只读 s38 队列路径（默认私有区 s38/queue.sqlite）")
    parser.add_argument("--held", type=Path, default=base / "distill-six" / "ocr" / "held.json",
                        help="留验页清单 held.json 路径")
    parser.add_argument("--db", "--out", dest="db", type=Path,
                        default=base / "book-workspace" / "s51" / "regions.sqlite",
                        help="独立结果库 regions.sqlite 路径")
    parser.add_argument("--plan-out", type=Path, default=None,
                        help="试验清单 JSON 路径（缺省为结果库同目录 plan.json）")
    parser.add_argument("--layout-file", type=Path, default=None,
                        help="人工版面提示 JSON（{page_id: layout}，私有区文件）")
    parser.add_argument("--limit", type=int, default=MAX_TRIAL_PAGES,
                        help="试验页上限（实际至多 40）")
    parser.add_argument("--plan-only", "--dry-run", dest="plan_only", action="store_true",
                        help="只做清点与试验清单，不调用模型（今晚唯一允许模式）")
    parser.add_argument("--stats", action="store_true",
                        help="只读输出 regions 库对照统计后退出")
    args = parser.parse_args(argv)

    if args.stats:
        if not Path(args.db).is_file():
            parser.error("结果库不存在，无法统计")
        with closing(sqlite3.connect(f"file:{Path(args.db).resolve().as_posix()}?mode=ro", uri=True)) as conn:
            print(json.dumps(comparison_stats(conn), ensure_ascii=False))
        return 0
    if not args.plan_only:
        parser.error("真实重识别试跑未在本脚本实现：请加 --plan-only 生成清单，"
                     "真实调用由主代理在首轮结束后另行执行")
    try:
        db_target = ensure_output_outside_repo(args.db, what="结果库")
        plan_target = (ensure_output_outside_repo(args.plan_out, what="试验清单")
                       if args.plan_out else db_target.parent / "plan.json")
        if _same_file_file(db_target, Path(args.queue)):
            raise ValueError("结果库与源队列为同一文件，拒绝覆盖 s38")
        if _same_file_file(plan_target, Path(args.queue)):
            raise ValueError("试验清单与源队列为同一文件，拒绝覆盖 s38")
    except ValueError as exc:
        parser.error(str(exc))

    records = load_isolated_records(args.queue)
    held = load_held(args.held)
    layouts = _load_layout_file(args.layout_file) if args.layout_file else {}
    plan = build_plan(records, held, limit=args.limit, layout_by_page=layouts)
    records_by_id = {r["page_id"]: r for r in records if r["page_id"] not in held}
    with closing(open_regions_db(db_target, source_queue=args.queue)) as conn:
        saved = save_plan(conn, plan, records_by_id=records_by_id)
    plan_path = plan_target
    Path(plan_path).parent.mkdir(parents=True, exist_ok=True)
    Path(plan_path).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "source_count": plan["source_count"],
        "excluded_held": plan["excluded_held"],
        "candidate_count": plan["candidate_count"],
        "trial_count": len(plan["trial_page_ids"]),
        "inserted": saved["inserted"],
        "skipped": saved["skipped"],
        "comparison": plan["comparison"],
        "plan_file": Path(plan_path).name,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
