"""XLSX 结构提取（S22b）：工作表、单元格范围、公式与缓存值、合并区域。

公式/缓存值/合并覆盖语义与 ``ingest/sheets.py``（ADR-0031）完全一致，
本模块直接复用其 ``_extract_sheet``（双次加载配对），不另写一份
解析逻辑，避免两套口径漂移。单元格记录映射为统一块：

- 有公式 -> ``kind="formula"``，原式在 ``formula``、缓存值在
  ``cached_value``；只有公式无缓存时 ``cached_value=None`` 且标
  ``formula_no_cache``，绝不记 0；
- 被合并覆盖格 -> ``text=""`` 且标 ``merged_covered``（值只在锚点）；
- 数字格式（含单位式样如 ``0.00"m"``）原样进 ``qualifiers``。

历史数量只作结构参照：不推断单位、不认定工程量语义，禁止继承
为当前项目事实（结论留在 S23 的参数绑定阶段）。
"""

from __future__ import annotations

from pathlib import Path

from ..ingest.sheets import _extract_sheet, sheet_backend_available
from .blocks import make_block
from .sources import EXTRACTOR_VERSION, DistillError, register_source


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
    record = source or register_source(target, root=root)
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
        "errors": [],
    }
    try:
        book_formula = openpyxl.load_workbook(str(target), data_only=False)
    except Exception as exc:  # noqa: BLE001
        return {**base, "status": "unparseable", "error": f"XLSX 打开失败（{type(exc).__name__}）", "blocks": [], "summary": empty_summary}
    try:
        book_cached = openpyxl.load_workbook(str(target), data_only=True)
    except Exception as exc:  # noqa: BLE001
        book_formula.close()
        return {**base, "status": "unparseable", "error": f"XLSX 缓存值加载失败（{type(exc).__name__}）", "blocks": [], "summary": empty_summary}

    blocks: list[dict] = []
    sheet_summaries: list[dict] = []
    errors: list[dict] = []
    try:
        for sheet_idx, sheet_name in enumerate(book_formula.sheetnames):
            try:
                sheet = _extract_sheet(book_formula[sheet_name], book_cached[sheet_name], get_column_letter)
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
        ],
    }


__all__ = ["extract_xlsx"]
