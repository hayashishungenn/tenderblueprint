"""PDF 表格结构抽取（可选后端 pdfplumber，最小生产切片）。

仅做结构抽取：逐页框线/文本策略识别表格、还原合并单元格跨度、
合并跨页续表、识别评分表并产出结构候选行。评分语义（分值、规则、
等级）不在本模块完成，仍由 Agent 结合原文抽取并经 req-import 校验。

表头行数（T20）：默认首行表头。显式 `header_rows`（1-3）优先；
未显式指定时仅在一个受限条件下自动识别两行表头（首行存在跨列
合并、第二行非空、首两行均无纯数字单元格）。多行表头按列拼接
为规范化 `header_text`，合并单元格文本不重复。

后端为可选依赖 pdfplumber（extra: tables）。未安装时显式抛
backend_missing，不返回空结果冒充成功。核心 ingest 流程不依赖本模块。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
from pathlib import Path

from ..workflow.state import (
    ProjectError,
    ProjectLock,
    atomic_write_json,
    reset_project_output_directory,
    utc_now,
)

__all__ = [
    "TableExtractionError",
    "table_backend_available",
    "extract_tables",
    "SCORING_KEYWORDS",
    "SUPPORTED_STRATEGIES",
]

SUPPORTED_STRATEGIES = ("lines", "text")

SCORING_KEYWORDS = (
    "评分",
    "分值",
    "得分",
    "评标",
    "评审因素",
    "评分标准",
    "扣分",
    # S60.2：真实招标常见评分表列头/横幅（中英双语、权重与满分口径）
    "评审内容",
    "评审标准",
    "评审办法",
    "评价因素",
    "评价指标",
    "打分标准",
    "权重",
    "最高分",
    "满分",
    "评分细则",
    "技术标",
    "商务标",
    "评分办法",
    "评审要素",
    "考核内容",
)

# 英文评分词根（大小写无关、词边界匹配，避免普通英文子串误报）。
_EN_SCORING_RE = re.compile(
    r"\b(score|scores|scoring|weight|weights|criteria|criterion|points|evaluation|evaluations|rated|rating)\b",
    re.IGNORECASE,
)
# 数据行分值模式：数字 + 分/%/pts（组合判定用，单独出现不构成评分表）。
_SCORE_VALUE_CELL_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:分|%|pts?\b|points?\b)", re.IGNORECASE
)

_TABLE_SETTINGS = {
    "lines": {"vertical_strategy": "lines", "horizontal_strategy": "lines"},
    "text": {"vertical_strategy": "text", "horizontal_strategy": "text"},
}


class TableExtractionError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def table_backend_available() -> tuple[bool, str]:
    """检测 pdfplumber 是否可导入，返回 (可用, 版本或原因)。"""
    try:
        import pdfplumber
    except ImportError as exc:
        return False, f"未安装 pdfplumber: {exc}"
    except Exception as exc:  # pragma: no cover - 导入期异常
        return False, f"pdfplumber 导入失败: {exc}"
    version = getattr(pdfplumber, "__version__", None) or "unknown"
    return True, str(version)


def _round3(value: float) -> float:
    return round(float(value), 3)


def _bbox_dict(bbox) -> dict:
    return {
        "x0": _round3(bbox[0]),
        "top": _round3(bbox[1]),
        "x1": _round3(bbox[2]),
        "bottom": _round3(bbox[3]),
    }


def _normalize_text(text) -> str:
    if text is None:
        return ""
    return " ".join(str(text).split())


def _stable_id(prefix: str, payload: str) -> str:
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:16]}"


def _cluster_coords(values: list[float], tol: float = 1.0) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    clusters: list[list[float]] = [[ordered[0]]]
    for value in ordered[1:]:
        if value - clusters[-1][-1] <= tol:
            clusters[-1].append(value)
        else:
            clusters.append([value])
    return [sum(group) / len(group) for group in clusters]


def _span_count(coords: list[float], start: float, end: float, tol: float = 1.0) -> int:
    count = 0
    for i in range(len(coords) - 1):
        if coords[i] >= start - tol and coords[i + 1] <= end + tol:
            count += 1
    return max(count, 1)


def _row_texts(row: list[dict]) -> list[str]:
    return [cell.get("text", "") for cell in row]


def _header_key(texts: list[str]) -> str:
    return "\x1f".join(_normalize_text(t) for t in texts)


def _header_has_scoring_keyword(header_text: list[str]) -> bool:
    joined = " ".join(_normalize_text(t) for t in header_text)
    if any(keyword in joined for keyword in SCORING_KEYWORDS):
        return True
    # 英文词根按词边界匹配（避免普通英文子串误报，如 "scoreboard" 普通语境仍可疑但需人工复核）
    return bool(_EN_SCORING_RE.search(joined))


def _score_value_row_count(rows: list[list[dict]] | None) -> int:
    """数据行中含分值模式（数字+分/%/pts）单元格的行数（组合判定用）。"""
    if not rows:
        return 0
    count = 0
    for row in rows:
        if any(
            _SCORE_VALUE_CELL_RE.search(_normalize_text(cell.get("text", "")))
            for cell in row
        ):
            count += 1
    return count


def _is_scoring_header(
    header_text: list[str], rows: list[list[dict]] | None = None
) -> bool:
    """评分表头判定（S60.2 增强，向后兼容）。

    先查规范化表头关键词；未命中再结合横幅标题行/次行表头与数据行
    分值模式组合判定：横幅行为首行仅一个非空单元格且横跨多列（或全部
    文本集中一格）含评分词，或前两行任一行含评分词且至少两行数据含
    分值模式。普通设备参数表（无评分词、分值模式仅偶发）不误报。
    ``rows`` 为物理表全部行（含表头行）；缺省时仅按表头判定。
    """
    if _header_has_scoring_keyword(header_text):
        return True
    if not rows:
        return False
    # 横幅标题行：首行单个非空横幅含评分词（合并标题行场景）
    if rows:
        first_row = rows[0]
        non_empty = [c for c in first_row if _normalize_text(c.get("text", ""))]
        if len(non_empty) == 1 and _header_has_scoring_keyword(
            [non_empty[0].get("text", "")]
        ):
            return True
    # 次行表头（最多前 2 行）命中评分词 + 至少两行数据含分值模式
    for idx in range(min(2, len(rows))):
        row_texts = [_normalize_text(c.get("text", "")) for c in rows[idx]]
        if _header_has_scoring_keyword(row_texts):
            if _score_value_row_count(rows[2:]) >= 2:
                return True
    return False


_PURE_NUMBER_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


def _is_pure_number(text: str) -> bool:
    compact = _normalize_text(text).replace(",", "").replace(" ", "")
    return bool(compact) and bool(_PURE_NUMBER_RE.match(compact))


def _validate_header_rows(value: object) -> int | None:
    """校验显式表头行数参数：None 或 1-3 的整数（布尔拒绝）。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 3:
        raise TableExtractionError(
            "invalid_header_rows",
            f"表头行数必须是 1-3 的整数，收到: {value!r}",
            {"header_rows": value},
        )
    return value


def _detect_header_row_count(
    rows: list[list[dict]], explicit: int | None
) -> tuple[int, str]:
    """确定表头行数与识别方式。

    显式指定优先（``explicit``）；否则仅当首行存在跨列表头合并
    （col_span>1）、第二行非空且首两行均无纯数字单元格时自动
    识别为两行表头（``auto_two_row``）；其余默认首行
    （``default_first_row``）。显式行数超过表格行数报
    ``invalid_header_rows``，不把超出部分当作表头。
    """
    if explicit is not None:
        if explicit > len(rows):
            raise TableExtractionError(
                "invalid_header_rows",
                f"显式表头行数 {explicit} 超出表格行数 {len(rows)}",
                {"header_rows": explicit, "row_count": len(rows)},
            )
        return explicit, "explicit"
    if len(rows) >= 2:
        first_row, second_row = rows[0], rows[1]
        has_colspan = any(int(cell.get("col_span", 1) or 1) > 1 for cell in first_row)
        second_non_empty = any(_normalize_text(cell.get("text", "")) for cell in second_row)
        no_pure_number = all(
            not _is_pure_number(cell.get("text", ""))
            for row in (first_row, second_row)
            for cell in row
            if _normalize_text(cell.get("text", ""))
        )
        if has_colspan and second_non_empty and no_pure_number:
            return 2, "auto_two_row"
    return 1, "default_first_row"


def _normalized_header_text(
    rows: list[list[dict]], header_indexes: list[int], column_count: int
) -> list[str]:
    """按列拼接多行表头为规范化文本（如“评分项/子项”）。

    每列依次取各表头行该列单元格文本：空白跳过，同一列内相同
    文本只保留首次出现，合并占位格文本为空故不重复。
    """
    header_text: list[str] = []
    for col in range(column_count):
        parts: list[str] = []
        for row_idx in header_indexes:
            row = rows[row_idx] if row_idx < len(rows) else []
            text = _normalize_text(row[col].get("text", "") if col < len(row) else "")
            if text and text not in parts:
                parts.append(text)
        header_text.append("/".join(parts))
    return header_text


def _build_physical_table(
    table_obj,
    *,
    source_id: str,
    path: str,
    page_no: int,
    page_height: float,
    page_width: float,
    strategy: str,
    explicit_header_rows: int | None = None,
) -> dict | None:
    """将 pdfplumber Table 对象转换为物理表格记录（含合并还原）。"""
    try:
        extracted = table_obj.extract()
    except Exception:
        extracted = []
    row_cells_bbox: list[list] = []
    for row in table_obj.rows:
        row_cells_bbox.append(list(row.cells))
    if not extracted or not row_cells_bbox:
        return None
    # 行数以 extract 为准，对齐 bbox 行
    row_count = len(extracted)
    column_count = max((len(r) for r in extracted), default=0)
    if column_count == 0:
        return None

    table_bbox = _bbox_dict(table_obj.bbox)

    # 网格坐标：由全部非空单元格边界 + 表边界聚类得到
    xs_values: list[float] = [table_obj.bbox[0], table_obj.bbox[2]]
    ys_values: list[float] = [table_obj.bbox[1], table_obj.bbox[3]]
    for cells in row_cells_bbox:
        for cell_bbox in cells:
            if cell_bbox is None:
                continue
            xs_values.extend([cell_bbox[0], cell_bbox[2]])
            ys_values.extend([cell_bbox[1], cell_bbox[3]])
    xs = _cluster_coords(xs_values)
    ys = _cluster_coords(ys_values)

    # 先收集非空单元格位置，供 covered 定位原点
    present: list[tuple[int, int, tuple]] = []
    for r in range(row_count):
        cells_bbox = row_cells_bbox[r] if r < len(row_cells_bbox) else []
        for c in range(column_count):
            cell_bbox = cells_bbox[c] if c < len(cells_bbox) else None
            if cell_bbox is not None:
                present.append((r, c, cell_bbox))

    rows: list[list[dict]] = []
    for r in range(row_count):
        cells_bbox = row_cells_bbox[r] if r < len(row_cells_bbox) else []
        data_row = extracted[r] if r < len(extracted) else []
        out_row: list[dict] = []
        for c in range(column_count):
            cell_bbox = cells_bbox[c] if c < len(cells_bbox) else None
            raw_text = data_row[c] if c < len(data_row) else None
            text = _normalize_text(raw_text)
            if cell_bbox is None:
                # 被合并覆盖的占位格：定位原点格，文本置空避免重复
                covered_by = None
                origin_bbox = None
                if r < len(ys) - 1 and c < len(xs) - 1:
                    cx = (xs[c] + xs[c + 1]) / 2.0
                    cy = (ys[r] + ys[r + 1]) / 2.0
                    candidates = [
                        (or_, oc, ob)
                        for (or_, oc, ob) in present
                        if ob[0] - 1.0 <= cx <= ob[2] + 1.0
                        and ob[1] - 1.0 <= cy <= ob[3] + 1.0
                        and not (or_ == r and oc == c)
                    ]
                    if candidates:
                        candidates.sort(key=lambda item: (item[0], item[1]))
                        or_, oc, ob = candidates[0]
                        covered_by = [or_, oc]
                        origin_bbox = ob
                if covered_by is not None and r < len(ys) - 1 and c < len(xs) - 1:
                    sub_bbox = {
                        "x0": _round3(xs[c]),
                        "top": _round3(ys[r]),
                        "x1": _round3(xs[c + 1]),
                        "bottom": _round3(ys[r + 1]),
                    }
                elif origin_bbox is not None:
                    sub_bbox = _bbox_dict(origin_bbox)
                else:
                    sub_bbox = dict(table_bbox)
                cell = {
                    "row": r,
                    "col": c,
                    "text": "",
                    "bbox": sub_bbox,
                    "row_span": 1,
                    "col_span": 1,
                }
                if covered_by is not None:
                    cell["covered_by"] = covered_by
                out_row.append(cell)
            else:
                bbox = _bbox_dict(cell_bbox)
                col_span = _span_count(xs, cell_bbox[0], cell_bbox[2])
                row_span = _span_count(ys, cell_bbox[1], cell_bbox[3])
                out_row.append(
                    {
                        "row": r,
                        "col": c,
                        "text": text,
                        "bbox": bbox,
                        "row_span": row_span,
                        "col_span": col_span,
                    }
                )
        rows.append(out_row)

    if strategy == "text":
        # text 策略常产生全空间隔行，剔除并重排索引
        kept: list[list[dict]] = []
        old_to_new: dict[int, int] = {}
        for idx, row in enumerate(rows):
            if all(cell["text"] == "" for cell in row):
                continue
            old_to_new[idx] = len(kept)
            kept.append(row)
        if not kept:
            return None
        rows = kept
        for new_r, row in enumerate(rows):
            for cell in row:
                cell["row"] = new_r
                covered = cell.get("covered_by")
                if covered is not None:
                    if covered[0] in old_to_new:
                        cell["covered_by"] = [old_to_new[covered[0]], covered[1]]
                    else:
                        del cell["covered_by"]
        row_count = len(rows)

    header_count, header_detection = _detect_header_row_count(
        rows, explicit_header_rows
    )
    header_rows = list(range(header_count)) if rows else []
    header_text = _normalized_header_text(rows, header_rows, column_count)
    header_row_texts = [_row_texts(rows[idx]) for idx in header_rows]
    scoring = _is_scoring_header(header_text, rows)
    confidence = "high" if strategy == "lines" else "low"

    bbox_for_hash = table_bbox
    payload = "|".join(
        [
            source_id,
            str(page_no),
            f"{bbox_for_hash['x0']:.2f},{bbox_for_hash['top']:.2f},"
            f"{bbox_for_hash['x1']:.2f},{bbox_for_hash['bottom']:.2f}",
            "\x1f".join(header_text),
        ]
    )
    table_id = _stable_id("tbl", payload)

    return {
        "table_id": table_id,
        "source_id": source_id,
        "path": path,
        "page": page_no,
        "bbox": table_bbox,
        "page_height": _round3(page_height),
        "page_width": _round3(page_width),
        "strategy": strategy,
        "header_rows": header_rows,
        "header_row_count": len(header_rows),
        "header_detection": header_detection,
        "header_text": header_text,
        "header_row_texts": header_row_texts,
        "rows": rows,
        "row_count": row_count,
        "column_count": column_count,
        "scoring_table": scoring,
        "structure_confidence": confidence,
        "needs_review": strategy == "text",
        "logical_table_id": None,
        "continuation_of": None,
        "is_continuation": False,
    }


def _can_merge(prev: dict, nxt: dict) -> bool:
    if nxt["page"] != prev["page"] + 1:
        return False
    if prev["column_count"] != nxt["column_count"]:
        return False
    prev_header = _header_key(prev["header_text"])
    next_header = _header_key(nxt["header_text"])
    if not prev_header or prev_header != next_header:
        return False
    prev_h = prev.get("page_height") or 0
    next_h = nxt.get("page_height") or 0
    if not prev_h or not next_h:
        return False
    if prev["bbox"]["bottom"] < 0.82 * prev_h:
        return False
    if nxt["bbox"]["top"] > 0.18 * next_h:
        return False
    return True


def _repeated_header_count(first: dict, continuation: dict) -> int:
    header_count = first.get("header_row_count") or len(first.get("header_rows") or [0])
    header_keys = [
        _header_key(_row_texts(row)) for row in first["rows"][:header_count]
    ]
    count = 0
    for idx, row in enumerate(continuation["rows"]):
        if idx >= len(header_keys):
            break
        if _header_key(_row_texts(row)) == header_keys[idx]:
            count += 1
        else:
            break
    return count


def _build_logical_tables(physical: list[dict]) -> list[dict]:
    """按同源、页序分组并合并满足条件的相邻跨页表。"""
    by_source: dict[str, list[dict]] = {}
    for table in physical:
        by_source.setdefault(table["source_id"], []).append(table)
    for tables in by_source.values():
        tables.sort(key=lambda t: (t["page"], t["bbox"]["top"], t["bbox"]["x0"]))

    logical_tables: list[dict] = []
    for source_id in sorted(by_source):
        tables = by_source[source_id]
        groups: list[list[dict]] = []
        current: list[dict] = [tables[0]] if tables else []
        for prev, nxt in zip(tables, tables[1:]):
            # 与当前组尾比较，支持三页以上链式合并
            if _can_merge(current[-1], nxt):
                current.append(nxt)
            else:
                groups.append(current)
                current = [nxt]
            _ = prev  # 保持可读性，合并判定以组尾为准
        if current:
            groups.append(current)

        for group in groups:
            is_merged = len(group) > 1
            segment_ids = [t["table_id"] for t in group]
            logical_id = _stable_id(
                "ltbl", source_id + "|" + "|".join(segment_ids)
            )
            first = group[0]
            logical_rows: list[list[dict]] = []
            segments: list[dict] = []
            repeated_all: list[dict] = []
            for seg_idx, phys in enumerate(group):
                phys["logical_table_id"] = logical_id
                if seg_idx == 0:
                    phys["continuation_of"] = None
                    phys["is_continuation"] = False
                    skip = 0
                else:
                    phys["continuation_of"] = group[seg_idx - 1]["table_id"]
                    phys["is_continuation"] = True
                    skip = _repeated_header_count(first, phys)
                    if skip:
                        repeated_all.append(
                            {
                                "page": phys["page"],
                                "table_id": phys["table_id"],
                                "rows": list(range(skip)),
                                "physical_rows": list(range(skip)),
                            }
                        )
                row_start = len(logical_rows)
                # 物理行 -> 逻辑行映射（用于 covered_by 重映射）
                phys_to_logical: dict[int, int] = {}
                for phys_row_idx in range(skip, phys["row_count"]):
                    phys_to_logical[phys_row_idx] = len(logical_rows)
                    new_row: list[dict] = []
                    for cell in phys["rows"][phys_row_idx]:
                        copied = copy.deepcopy(cell)
                        copied["row"] = phys_to_logical[phys_row_idx]
                        copied["source_page"] = phys["page"]
                        copied["source_table_id"] = phys["table_id"]
                        copied["source_row"] = phys_row_idx
                        covered = copied.get("covered_by")
                        if covered is not None:
                            if covered[0] in phys_to_logical:
                                copied["covered_by"] = [
                                    phys_to_logical[covered[0]],
                                    covered[1],
                                ]
                            elif covered[0] < skip:
                                # 原点在被剔除的重复表头中，保留原值以便追溯
                                pass
                        new_row.append(copied)
                    logical_rows.append(new_row)
                row_end = len(logical_rows) - 1
                segments.append(
                    {
                        "page": phys["page"],
                        "table_id": phys["table_id"],
                        "bbox": copy.deepcopy(phys["bbox"]),
                        "row_start": row_start,
                        "row_end": row_end,
                    }
                )

            logical = {
                "logical_table_id": logical_id,
                "source_id": source_id,
                "path": first["path"],
                "segments": segments,
                "tables": segment_ids,
                "continuation_of": first["table_id"] if is_merged else None,
                "merged": is_merged,
                "segment_count": len(group),
                "header_rows": list(first["header_rows"]),
                "header_row_count": first["header_row_count"],
                "header_detection": first.get("header_detection", "default_first_row"),
                "header_text": list(first["header_text"]),
                "header_row_texts": copy.deepcopy(first.get("header_row_texts", [])),
                "rows": logical_rows,
                "row_count": len(logical_rows),
                "column_count": first["column_count"],
                "scoring_table": first["scoring_table"],
                "structure_confidence": first["structure_confidence"],
                "needs_review": first["needs_review"],
                "strategy": first["strategy"],
                "repeated_header_rows": repeated_all,
            }
            logical_tables.append(logical)

    logical_tables.sort(
        key=lambda t: (
            t["source_id"],
            t["segments"][0]["page"] if t["segments"] else 0,
            t["segments"][0]["bbox"]["top"] if t["segments"] else 0,
        )
    )
    return logical_tables


def _row_bbox(row: list[dict]) -> dict:
    boxes = [cell["bbox"] for cell in row if cell.get("bbox")]
    if not boxes:
        return {"x0": 0.0, "top": 0.0, "x1": 0.0, "bottom": 0.0}
    return {
        "x0": _round3(min(b["x0"] for b in boxes)),
        "top": _round3(min(b["top"] for b in boxes)),
        "x1": _round3(max(b["x1"] for b in boxes)),
        "bottom": _round3(max(b["bottom"] for b in boxes)),
    }


def _scoring_candidates(logical_tables: list[dict]) -> list[dict]:
    candidates: list[dict] = []
    for logical in logical_tables:
        if not logical["scoring_table"]:
            continue
        header_max = max(logical["header_rows"]) if logical["header_rows"] else -1
        for logical_idx, row in enumerate(logical["rows"]):
            if logical_idx <= header_max:
                continue
            texts = _row_texts(row)
            if not any(texts):
                continue
            first_cell = row[0] if row else {}
            page = first_cell.get("source_page", 0)
            table_id = first_cell.get("source_table_id", "")
            source_row = first_cell.get("source_row", logical_idx)
            locator_bbox = _row_bbox(row)
            payload = "|".join(
                [
                    logical["logical_table_id"],
                    str(logical_idx),
                    str(page),
                    f"{locator_bbox['x0']:.2f},{locator_bbox['top']:.2f},"
                    f"{locator_bbox['x1']:.2f},{locator_bbox['bottom']:.2f}",
                    "\x1f".join(texts),
                ]
            )
            candidates.append(
                {
                    "candidate_id": _stable_id("cand", payload),
                    "source_id": logical["source_id"],
                    "page": page,
                    "table_id": table_id,
                    "logical_table_id": logical["logical_table_id"],
                    "row_index": logical_idx,
                    "source_row_index": source_row,
                    "data_index": logical_idx - header_max - 1,
                    "cells": copy.deepcopy(row),
                    "texts": texts,
                    "header_text": list(logical.get("header_text", [])),
                    "header_rows": list(logical.get("header_rows", [])),
                    "header_row_count": logical.get("header_row_count", 0),
                    "header_detection": logical.get(
                        "header_detection", "default_first_row"
                    ),
                    "header_row_texts": copy.deepcopy(
                        logical.get("header_row_texts", [])
                    ),
                    "column_count": logical.get("column_count", len(texts)),
                    "locator": {"page": page, "bbox": locator_bbox},
                    "confidence": "structure_only",
                    "note": (
                        "仅结构抽取：评分语义（分值/规则/等级）须由 Agent "
                        "结合原文抽取并经 req-import 校验，本候选不代表已完成语义抽取"
                    ),
                }
            )
    return candidates


def extract_tables(
    project_dir: Path,
    sources: list[str] | None = None,
    strategy: str = "lines",
    write_report: bool = True,
    header_rows: int | None = None,
) -> dict:
    """抽取项目 PDF 的表格结构，返回报告并（可选）写入 analysis/tables/。

    sources 为 source_id 或相对路径（如 input/tender.pdf）过滤列表；
    None 表示全部符合条件的 PDF 源。header_rows 为显式表头行数
    （1-3，None 表示默认首行并启用受限自动两行识别），对本批次
    全部物理表一致生效；超过某表行数报 invalid_header_rows。
    """
    validated_header_rows = _validate_header_rows(header_rows)
    if strategy not in SUPPORTED_STRATEGIES:
        raise TableExtractionError(
            "invalid_strategy",
            f"不支持的表格抽取策略: {strategy}，支持: {', '.join(SUPPORTED_STRATEGIES)}",
            {"strategy": strategy, "supported": list(SUPPORTED_STRATEGIES)},
        )

    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="extract-tables"):
        available, version_or_reason = table_backend_available()
        if not available:
            raise TableExtractionError(
                "backend_missing",
                (
                    f"缺少可选后端 pdfplumber，无法抽取 PDF 表格（{version_or_reason}）。"
                    "请安装：pip install pdfplumber 或 uv sync --extra tables"
                ),
                {"reason": version_or_reason},
            )
        backend_version = version_or_reason
        import pdfplumber

        index_path = root / "analysis" / "index.json"
        if not index_path.is_file():
            raise TableExtractionError(
                "index_missing",
                f"缺少资料索引 {index_path}，请先运行 ingest 生成索引后再抽取表格",
                {"index_path": str(index_path)},
            )
        try:
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise TableExtractionError(
                "index_invalid",
                f"资料索引无法读取: {exc}",
                {"index_path": str(index_path), "error": str(exc)},
            ) from exc
        index_sources = index_data.get("sources") if isinstance(index_data, dict) else None
        if not isinstance(index_sources, list):
            raise TableExtractionError(
                "index_invalid",
                "资料索引缺少 sources 数组，请重新运行 ingest",
                {"index_path": str(index_path)},
            )

        # 过滤器校验：按 source_id 或相对路径匹配索引中的任一源
        wanted: set[str] | None = None
        if sources is not None:
            known_ids = {entry.get("source_id") for entry in index_sources}
            known_paths = {entry.get("path") for entry in index_sources}
            normalized: list[str] = []
            unknown: list[str] = []
            for item in sources:
                key = str(item).replace("\\", "/")
                normalized.append(key)
                if key not in known_ids and key not in known_paths:
                    unknown.append(str(item))
            if unknown:
                raise TableExtractionError(
                    "unknown_source",
                    f"未知的 sources 过滤器: {', '.join(unknown)}",
                    {"unknown": unknown},
                )
            wanted = set(normalized)

        settings = _TABLE_SETTINGS[strategy]
        physical: list[dict] = []
        report_sources: list[dict] = []
        errors: list[dict] = []

        for entry in index_sources:
            if not isinstance(entry, dict):
                continue
            if entry.get("type") != "pdf":
                continue
            source_id = entry.get("source_id") or ""
            rel_path = entry.get("path") or ""
            if wanted is not None and source_id not in wanted and rel_path not in wanted:
                continue

            detail: dict = {
                "source_id": source_id,
                "path": rel_path,
                "status": "ok",
                "tables": 0,
                "scoring_candidates": 0,
                "errors": [],
                "page_errors": [],
            }

            def record_error(code: str, message: str, page=None) -> None:
                item = {
                    "source_id": source_id,
                    "path": rel_path,
                    "page": page,
                    "code": code,
                    "message": message,
                }
                errors.append(item)
                detail["errors"].append(item)
                if page is not None:
                    detail["page_errors"].append(item)

            source_status = entry.get("source_status")
            entry_status = entry.get("status")
            notes = entry.get("notes") or ""
            if source_status != "registered":
                if entry_status == "encrypted":
                    code = "encrypted"
                    message = (
                        f"PDF 已加密，未抽取表格: {rel_path}"
                        + (f"；{notes}" if notes else "")
                    )
                elif entry_status in ("unparseable", "parser_missing"):
                    code = "unparseable"
                    message = (
                        f"PDF 无法解析，未抽取表格: {rel_path}"
                        + (f"；{notes}" if notes else "")
                    )
                else:
                    code = "source_unparseable"
                    message = (
                        f"源状态非 registered（{source_status}/{entry_status}），跳过表格抽取: {rel_path}"
                    )
                record_error(code, message)
                detail["status"] = "error"
                report_sources.append(detail)
                continue

            # 有文本层的页面集合；pages 缺失时回退到全部页面
            pages = entry.get("pages")
            allowed_pages: set[int] | None = None
            if isinstance(pages, list) and pages:
                allowed_pages = {
                    int(p["page"])
                    for p in pages
                    if isinstance(p, dict)
                    and isinstance(p.get("page"), int)
                    and int(p.get("chars") or 0) > 0
                }
                if not allowed_pages:
                    detail["status"] = "skipped"
                    report_sources.append(detail)
                    continue

            pdf_path = root / rel_path
            try:
                pdf_path.resolve().relative_to(root)
            except ValueError:
                record_error("unsafe_path", f"源路径越出项目目录: {rel_path}")
                detail["status"] = "error"
                report_sources.append(detail)
                continue
            if not pdf_path.is_file():
                record_error("source_missing", f"源文件不存在: {rel_path}")
                detail["status"] = "error"
                report_sources.append(detail)
                continue

            before_count = len(physical)
            try:
                pdf_ctx = pdfplumber.open(str(pdf_path))
            except Exception as exc:
                record_error("open_failed", f"PDF 打开失败: {exc}")
                detail["status"] = "error"
                report_sources.append(detail)
                continue

            with pdf_ctx as pdf:
                for page_idx, page in enumerate(pdf.pages, 1):
                    if allowed_pages is not None and page_idx not in allowed_pages:
                        continue
                    try:
                        table_objs = page.find_tables(settings)
                    except Exception as exc:
                        record_error(
                            "page_extract_failed",
                            f"第 {page_idx} 页表格抽取失败: {exc}",
                            page=page_idx,
                        )
                        continue
                    for table_obj in table_objs:
                        try:
                            record = _build_physical_table(
                                table_obj,
                                source_id=source_id,
                                path=rel_path,
                                page_no=page_idx,
                                page_height=float(page.height),
                                page_width=float(page.width),
                                strategy=strategy,
                                explicit_header_rows=validated_header_rows,
                            )
                        except TableExtractionError:
                            # 参数/行数类确定性错误（invalid_header_rows）整单报错，
                            # 不降级为单页失败吞没
                            raise
                        except Exception as exc:
                            record_error(
                                "page_extract_failed",
                                f"第 {page_idx} 页表格构建失败: {exc}",
                                page=page_idx,
                            )
                            continue
                        if record is not None:
                            physical.append(record)

            detail["tables"] = len(physical) - before_count
            if detail["page_errors"]:
                detail["status"] = "partial"
            report_sources.append(detail)

        logical_tables = _build_logical_tables(physical)
        candidates = _scoring_candidates(logical_tables)

        # 评分候选计数回填到各源明细
        cand_by_source: dict[str, int] = {}
        for cand in candidates:
            cand_by_source[cand["source_id"]] = cand_by_source.get(cand["source_id"], 0) + 1
        for detail in report_sources:
            detail["scoring_candidates"] = cand_by_source.get(detail["source_id"], 0)

        merged_count = sum(1 for t in logical_tables if t["merged"])
        summary = {
            "sources": len(report_sources),
            "tables": len(physical),
            "logical_tables": len(logical_tables),
            "merged": merged_count,
            "scoring_candidates": len(candidates),
            "errors": len(errors),
        }
        report = {
            "status": "ok" if not errors else "partial",
            "generated_at": utc_now(),
            "backend_version": backend_version,
            "strategy": strategy,
            "header_rows_requested": validated_header_rows,
            "summary": summary,
            "sources": report_sources,
            "tables": physical,
            "logical_tables": logical_tables,
            "scoring_candidates": candidates,
            "errors": errors,
        }

        if write_report:
            try:
                tables_dir = reset_project_output_directory(root, "analysis/tables")
            except ProjectError as exc:
                raise TableExtractionError(exc.code, str(exc), exc.details) from exc
            atomic_write_json(tables_dir / "index.json", report)
            atomic_write_json(
                tables_dir / "scoring-candidates.json",
                {
                    "generated_at": report["generated_at"],
                    "backend_version": backend_version,
                    "strategy": strategy,
                    "header_rows_requested": validated_header_rows,
                    "summary": {
                        "scoring_candidates": len(candidates),
                        "errors": summary["errors"],
                    },
                    "candidates": candidates,
                    "scoring_candidates": candidates,
                },
            )
        return report
