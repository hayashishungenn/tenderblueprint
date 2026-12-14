"""XLSX 结构提取（S22b）：工作表、单元格范围、公式与缓存值、合并区域。

公式/缓存值/合并覆盖语义与 ``ingest/sheets.py``（ADR-0031）一致：
有公式无缓存时 ``cached_value=None`` 且标 ``formula_no_cache``，绝不记 0；
被合并覆盖格 ``text=""`` 且标 ``merged_covered``（值只在锚点）。

S22e P2-6 不可信输入上限：
- 用 openpyxl ``read_only=True`` 流式加载（``WorkSheetParser`` 只产出
  XML 中实际存在的行/格，不按声明维度补空、不把全表驻留内存）；
- 合并区域从工作表 XML 流式读 ``mergeCell``，先算面积限幅：超
  ``MERGED_RANGE_CELL_LIMIT`` 的合并区不逐格展开被覆盖格，只保留
  元数据并显式标 ``truncated``，整表同时标 ``merged_truncated``；
- 实际单元格收集受 ``CELL_LIMIT`` 约束，超限标 ``truncated`` 停止收集；
- 单表解析失败显式登记 ``sheet_failed``，其余表继续，不静默跳过。

历史数量只作结构参照：不推断单位、不认定工程量语义，禁止继承
为当前项目事实（结论留在 S23 的参数绑定阶段）。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from ..ingest import sheets as _sheets_module
from ..ingest.sheets import _json_safe, sheet_backend_available
from .blocks import make_block
from .sources import EXTRACTOR_VERSION, DistillError, resolve_or_validate_source

# 合并区域条数硬上限（不可信文件防护；正常工作簿远低于此）。
_MAX_MERGED_RANGES = 100000


def _limits() -> tuple[int, int, int]:
    """读取上限（运行时读 ingest.sheets 模块常量，便于 monkeypatch）。"""
    return (
        int(_sheets_module.CELL_LIMIT),
        int(_sheets_module.MERGED_RANGE_CELL_LIMIT),
        int(_sheets_module.MERGED_COVERED_CELL_LIMIT),
    )


def _read_merged_ranges(ws, get_column_letter) -> tuple[list[dict], bool, str | None, dict]:
    """流式读取工作表 XML 的 mergeCell 并建被覆盖格映射（面积先限幅）。

    返回 (merged_ranges, merged_truncated, merged_truncated_at, covered)。
    超限合并区只留元数据（area/truncated），不展开被覆盖格。
    """
    cell_limit, range_limit, covered_limit = _limits()
    covered_budget = min(covered_limit, cell_limit)
    merged_ranges: list[dict] = []
    covered: dict[tuple[int, int], str] = {}
    merged_truncated = False
    merged_truncated_at: str | None = None

    def _mark_truncated(ref: str) -> None:
        nonlocal merged_truncated, merged_truncated_at
        merged_truncated = True
        if merged_truncated_at is None:
            merged_truncated_at = ref

    src = None
    try:
        src = ws._get_source()  # ReadOnlyWorksheet 的 XML 流入口
    except Exception:  # noqa: BLE001 - 无 XML 源时显式按无合并处理并标记失败由外层捕获
        return merged_ranges, True, None, covered
    try:
        from openpyxl.utils.cell import range_boundaries

        for _event, elem in ET.iterparse(src, events=("end",)):
            if not elem.tag.endswith("mergeCell"):
                # R3.10：流式解析须清非目标元素防内存泄漏（旧实现只清
                # mergeCell，其余元素累积在树中，大表内存膨胀）。
                elem.clear()
                continue
            ref = elem.get("ref") or ""
            elem.clear()
            if len(merged_ranges) >= _MAX_MERGED_RANGES:
                _mark_truncated(ref or "?")
                break
            try:
                min_col, min_row, max_col, max_row = range_boundaries(ref)
            except Exception:  # noqa: BLE001 - 畸形 ref 跳过该条并标截断可见
                _mark_truncated(ref or "?")
                continue
            if min_col is None or min_row is None or max_col is None or max_row is None:
                _mark_truncated(ref or "?")
                continue
            anchor = f"{get_column_letter(min_col)}{min_row}"
            area = max(0, (int(max_row) - int(min_row) + 1) * (int(max_col) - int(min_col) + 1))
            range_truncated = area > range_limit or area - 1 > covered_budget
            entry = {
                "range": ref,
                "min_row": int(min_row),
                "max_row": int(max_row),
                "min_col": int(min_col),
                "max_col": int(max_col),
                "anchor": anchor,
            }
            if range_truncated:
                # 仅截断时附加 area/truncated，正常合并区保持既有输出形状。
                entry["area"] = area
                entry["truncated"] = True
            merged_ranges.append(entry)
            if range_truncated:
                _mark_truncated(ref)
                continue
            stopped = False
            for row in range(int(min_row), int(max_row) + 1):
                for col in range(int(min_col), int(max_col) + 1):
                    if (row, col) == (int(min_row), int(min_col)):
                        continue
                    if len(covered) >= covered_budget:
                        entry["area"] = area
                        entry["truncated"] = True
                        _mark_truncated(ref)
                        stopped = True
                        break
                    covered[(row, col)] = anchor
                if stopped:
                    break
    finally:
        try:
            src.close()
        except Exception:  # noqa: BLE001
            pass
    return merged_ranges, merged_truncated, merged_truncated_at, covered


def _stream_cells(ws, book, *, limit: int | None, want: set[tuple[int, int]] | None):
    """流式读取只读工作表实际存在的格子。

    want=None 时收集全部格子（至多 limit 个，超限 truncated=True 并停止）；
    want 给定时只收集坐标在 want 中的格子（缓存值格），返回
    {(row,col): (value, data_type, number_format)}。
    """
    from openpyxl.cell.read_only import ReadOnlyCell

    try:
        from openpyxl.worksheet._reader import WorkSheetParser
    except Exception:  # pragma: no cover - openpyxl 版本差异时显式失败为 sheet_failed
        from openpyxl.worksheet._read_only import WorkSheetParser  # type: ignore

    store: dict[tuple[int, int], tuple[object, str, str]] = {}
    truncated = False
    src = ws._get_source()
    try:
        parser = WorkSheetParser(
            src,
            ws._shared_strings,
            data_only=bool(getattr(book, "data_only", False)),
            epoch=book.epoch,
            date_formats=book._date_formats,
            timedelta_formats=book._timedelta_formats,
        )
        for _row_idx, row_cells in parser.parse():
            for cd in row_cells:
                coord = (int(cd.get("row") or 0), int(cd.get("column") or 0))
                if want is not None and coord not in want:
                    continue
                if want is None and limit is not None and len(store) >= limit:
                    truncated = True
                    return store, truncated
                try:
                    cell_obj = ReadOnlyCell(
                        ws,
                        coord[0],
                        coord[1],
                        cd.get("value"),
                        cd.get("data_type") or "n",
                        cd.get("style_id") or 0,
                    )
                    number_format = cell_obj.number_format or "General"
                except Exception:  # noqa: BLE001 - 样式指针畸形时降级 General，不崩整表
                    number_format = "General"
                store[coord] = (cd.get("value"), cd.get("data_type") or "n", str(number_format))
                if want is not None and len(store) >= len(want):
                    return store, truncated
    finally:
        try:
            src.close()
        except Exception:  # noqa: BLE001
            pass
    return store, truncated


def _header_candidates(rows: list[dict], max_column: int) -> list[dict]:
    """表头候选：前若干非空行（口径同 ingest/sheets，仅候选）。"""
    by_row: dict[int, dict[int, dict]] = {}
    for record in rows:
        by_row.setdefault(record["row"], {})[record["column"]] = record
    candidates: list[dict] = []
    for row_no in sorted(by_row):
        if len(candidates) >= _sheets_module.HEADER_CANDIDATE_ROWS:
            break
        row_records = by_row[row_no]
        if not any(
            rec["value"] is not None or rec["formula"] is not None
            for rec in row_records.values()
        ):
            continue
        texts: list[str] = []
        for col in range(1, max_column + 1):
            rec = row_records.get(col)
            if rec is None or rec.get("covered_by") is not None:
                texts.append("")
            elif rec["value"] is not None:
                safe = _json_safe(rec["value"])
                texts.append(safe if isinstance(safe, str) else str(safe))
            else:
                texts.append(rec["formula"] or "")
        candidates.append({"row": row_no, "texts": texts})
    return candidates


def _extract_sheet_readonly(ws_formula, book_formula, ws_cached, book_cached, get_column_letter) -> dict:
    """只读流式抽取一对同名工作表（公式簿 + 缓存簿）。"""
    cell_limit, _range_limit, _covered_limit = _limits()
    merged_ranges, merged_truncated, merged_truncated_at, covered = _read_merged_ranges(
        ws_formula, get_column_letter
    )
    actual, actual_truncated = _stream_cells(ws_formula, book_formula, limit=cell_limit, want=None)

    def _is_formula(info) -> bool:
        if info is None:
            return False
        value, data_type, _nf = info
        return data_type == "f" and isinstance(value, str) and value.startswith("=")

    formula_coords = {coord for coord, info in actual.items() if _is_formula(info)}
    cached: dict[tuple[int, int], tuple[object, str]] = {}
    if formula_coords and ws_cached is not None and book_cached is not None:
        cached_raw, _ct = _stream_cells(ws_cached, book_cached, limit=None, want=formula_coords)
        for coord, (value, data_type, _nf) in cached_raw.items():
            cached[coord] = (value, data_type)

    rows: list[dict] = []
    formula_count = 0
    truncated = bool(merged_truncated or actual_truncated)
    truncated_at: str | None = merged_truncated_at
    for row, col in sorted(set(actual) | set(covered)):
        coordinate = f"{get_column_letter(col)}{row}"
        info = actual.get((row, col))
        is_covered = (row, col) in covered
        raw = info[0] if info is not None else None
        is_formula = _is_formula(info)
        if info is None and not is_covered:
            continue
        if raw is None and not is_formula and not is_covered:
            continue
        if len(rows) >= cell_limit:
            truncated = True
            if truncated_at is None:
                truncated_at = coordinate
            break
        number_format = info[2] if info is not None else "General"
        data_type_out = ("error" if info and info[1] == "e" else (info[1] if info else "n"))
        if is_covered:
            record = {
                "row": row,
                "column": col,
                "coordinate": coordinate,
                "value": None,
                "formula": None,
                "cached_value_null": False,
                "number_format": number_format,
                "data_type": data_type_out,
                "covered_by": covered[(row, col)],
            }
        elif is_formula:
            formula_count += 1
            cached_info = cached.get((row, col))
            cached_value = cached_info[0] if cached_info is not None else None
            if cached_value is None:
                record = {
                    "row": row,
                    "column": col,
                    "coordinate": coordinate,
                    "value": None,
                    "formula": raw,
                    "cached_value_null": True,
                    "number_format": number_format,
                    "data_type": "f",
                    "covered_by": None,
                }
            else:
                record = {
                    "row": row,
                    "column": col,
                    "coordinate": coordinate,
                    "value": _json_safe(cached_value),
                    "formula": raw,
                    "cached_value_null": False,
                    "number_format": number_format,
                    "data_type": "error" if cached_info[1] == "e" else cached_info[1],
                    "covered_by": None,
                }
        else:
            record = {
                "row": row,
                "column": col,
                "coordinate": coordinate,
                "value": _json_safe(raw),
                "formula": None,
                "cached_value_null": False,
                "number_format": number_format,
                "data_type": data_type_out,
                "covered_by": None,
            }
        rows.append(record)

    try:
        max_row = int(ws_formula.max_row or 0)
    except Exception:  # noqa: BLE001
        max_row = 0
    try:
        max_column = int(ws_formula.max_column or 0)
    except Exception:  # noqa: BLE001
        max_column = 0
    if rows:
        max_row = max(max_row, max(r["row"] for r in rows))
        max_column = max(max_column, max(r["column"] for r in rows))
    try:
        dimensions = str(ws_formula.calculate_dimension())
    except Exception:  # noqa: BLE001 - 无维度时由已收集格子推导，不编造
        dimensions = (
            f"A1:{get_column_letter(max_column)}{max_row}" if max_row and max_column else ""
        )

    return {
        "name": ws_formula.title,
        "max_row": max_row,
        "max_column": max_column,
        "dimensions": dimensions,
        "merged_ranges": merged_ranges,
        "header_candidates": _header_candidates(rows, max_column),
        "rows": rows,
        "cell_count": len(rows),
        "formula_count": formula_count,
        "truncated": truncated,
        "truncated_at": truncated_at,
        "merged_truncated": merged_truncated,
        "merged_truncated_at": merged_truncated_at,
    }


def extract_xlsx(path: Path | str, root: Path | str | None = None, source: dict | None = None) -> dict:
    """提取 XLSX 结构，返回 {status, blocks, summary, source}。"""
    available, version_or_reason = sheet_backend_available()
    if not available:
        raise DistillError(
            "backend_missing",
            f"缺少可选后端 openpyxl，无法提取 XLSX 结构（{version_or_reason}）；请安装 uv sync --all-extras",
        )
    import openpyxl
    from openpyxl.utils import get_column_letter

    target = Path(path)
    record = resolve_or_validate_source(target, root=root, source=source)
    base = {
        "source_id": record["source_id"],
        "path": record["path"],
        "format": "xlsx",
        "extractor_version": EXTRACTOR_VERSION,
        "source": record,
    }
    empty_summary = {
        "backend_version": version_or_reason,
        "sheets": [],
        "sheet_count": 0,
        "cells": 0,
        "formulas": 0,
        "merged_ranges": 0,
        "truncated_sheets": 0,
        "merged_truncated_sheets": 0,
        "errors": [],
    }
    try:
        book_formula = openpyxl.load_workbook(str(target), data_only=False, read_only=True)
    except Exception as exc:  # noqa: BLE001
        return {**base, "status": "unparseable", "error": f"XLSX 打开失败（{type(exc).__name__}）", "blocks": [], "summary": empty_summary}
    try:
        book_cached = openpyxl.load_workbook(str(target), data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001
        book_formula.close()
        return {**base, "status": "unparseable", "error": f"XLSX 缓存值加载失败（{type(exc).__name__}）", "blocks": [], "summary": empty_summary}

    blocks: list[dict] = []
    sheet_summaries: list[dict] = []
    errors: list[dict] = []
    try:
        for sheet_idx, sheet_name in enumerate(book_formula.sheetnames):
            try:
                sheet = _extract_sheet_readonly(
                    book_formula[sheet_name],
                    book_formula,
                    book_cached[sheet_name] if sheet_name in book_cached.sheetnames else None,
                    book_cached,
                    get_column_letter,
                )
            except Exception as exc:  # noqa: BLE001 - 单表失败显式登记，其余表继续
                errors.append({"sheet": sheet_name, "code": "sheet_failed", "message": f"工作表抽取失败（{type(exc).__name__}）"})
                continue
            sheet_summaries.append(
                {
                    "name": sheet["name"],
                    "sheet_index": sheet_idx,
                    "max_row": sheet["max_row"],
                    "max_column": sheet["max_column"],
                    "dimensions": sheet["dimensions"],
                    "merged_ranges": sheet["merged_ranges"],
                    "header_candidates": sheet["header_candidates"],
                    "cell_count": sheet["cell_count"],
                    "formula_count": sheet["formula_count"],
                    "truncated": sheet["truncated"],
                    "truncated_at": sheet["truncated_at"],
                    "merged_truncated": sheet["merged_truncated"],
                    "merged_truncated_at": sheet["merged_truncated_at"],
                }
            )
            for rec in sheet["rows"]:
                flags: list[str] = []
                if rec.get("covered_by"):
                    flags.append("merged_covered")
                if rec.get("cached_value_null"):
                    flags.append("formula_no_cache")
                qualifiers: list[str] = []
                if rec.get("number_format") and rec["number_format"] != "General":
                    qualifiers.append(f"number_format:{rec['number_format']}")
                if rec.get("formula"):
                    kind = "formula"
                    text = str(rec["value"]) if rec.get("value") is not None else rec["formula"]
                elif rec.get("covered_by"):
                    kind = "cell"
                    text = ""
                else:
                    kind = "cell"
                    text = "" if rec.get("value") is None else str(rec["value"])
                blocks.append(
                    make_block(
                        block_id=f"xlsx-s{sheet_idx}-{rec['coordinate']}",
                        locator={
                            "sheet": sheet["name"],
                            "sheet_index": sheet_idx,
                            "coordinate": rec["coordinate"],
                            "row": rec["row"],
                            "column": rec["column"],
                        },
                        kind=kind,
                        text=text,
                        qualifiers=qualifiers,
                        flags=flags,
                        value=rec.get("value"),
                        formula=rec.get("formula"),
                        cached_value=rec.get("value") if rec.get("formula") else None,
                        cached_value_null=bool(rec.get("cached_value_null")),
                        number_format=rec.get("number_format"),
                        data_type=rec.get("data_type"),
                        covered_by=rec.get("covered_by"),
                    )
                )
    finally:
        book_formula.close()
        book_cached.close()

    summary = {
        **empty_summary,
        "sheets": sheet_summaries,
        "sheet_count": len(sheet_summaries),
        "cells": sum(s["cell_count"] for s in sheet_summaries),
        "formulas": sum(s["formula_count"] for s in sheet_summaries),
        "merged_ranges": sum(len(s["merged_ranges"]) for s in sheet_summaries),
        "truncated_sheets": sum(1 for s in sheet_summaries if s["truncated"]),
        "merged_truncated_sheets": sum(1 for s in sheet_summaries if s["merged_truncated"]),
        "errors": errors,
    }
    return {
        **base,
        "status": "ok" if not errors else "partial",
        "blocks": blocks,
        "summary": summary,
        "notes": [
            "公式与缓存值语义复用 ingest/sheets（ADR-0031），有公式无缓存时 cached_value=null 而非 0",
            "历史数量只作结构参照，不继承为当前项目事实；单位只保留数字格式原样",
            "S22e：read_only 流式读取；巨型合并区不展开被覆盖格并显式标记 truncated",
        ],
    }


__all__ = ["extract_xlsx"]
