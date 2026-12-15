"""XLSX 工作表结构抽取（可选后端 openpyxl，最小生产切片，仅 Python API）。

只做结构抽取：单元格坐标/值、公式与缓存值分离、合并区域与被覆盖格、
表头候选行。语义列映射（哪列是编码/名称/单位/数量）、单位推断与
BoQ 入库不在本模块完成，仍由 Agent 结合原文映射，并经后续校验使用。

后端为可选依赖 openpyxl（extra: ingest）。未安装时显式抛
backend_missing，不返回空结果冒充成功。核心 ingest 流程不依赖本模块；
本切片不新增 CLI。

关键语义（与任务书 §6.2、v4.2 §D 第 1/4 条一致）：
- 公式单元格同时保留 `formula` 原式与缓存值 `value`；只有公式没有
  缓存值时 `cached_value_null=true` 且 `value=None`，绝不记 0，
  也不把公式当计算结果。
- 合并区域值只出现在锚点格；被覆盖格输出 `covered_by`（锚点坐标）
  且 `value=None`，不重复内容。
- 空单元格默认省略（只输出非空/公式/被覆盖格），空值不当零。
- 日期/时间转 ISO 字符串；错误值保留文本并标 `data_type="error"`。
"""

from __future__ import annotations

import json
import math
import re
import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ..workflow.state import (
    ProjectError,
    ProjectLock,
    atomic_write_json,
    reset_project_output_directory,
    utc_now,
)

__all__ = [
    "SheetExtractionError",
    "sheet_backend_available",
    "extract_sheets",
    "CELL_LIMIT",
    "MERGED_COVERED_CELL_LIMIT",
    "MERGED_RANGE_CELL_LIMIT",
    "HEADER_CANDIDATE_ROWS",
    "NOT_IMPLEMENTED",
]

# 单表最多输出的单元格记录数；超限显式标记 truncated，不悄悄截断。
CELL_LIMIT = 200000
# S22e P2-6：单个合并区域面积（行数×列数）硬上限；超限不逐格展开被覆盖格，
# 仅保留合并区域元数据并显式标记 truncated/merged_truncated（测试可 monkeypatch）。
MERGED_RANGE_CELL_LIMIT = 10000
# 合并被覆盖格累计展开上限；同时受当前 CELL_LIMIT 约束（取较小者），
# 在 CELL_LIMIT 检查之前先限制展开，避免巨型合并区先逐格占用内存/CPU。
MERGED_COVERED_CELL_LIMIT = 200000
# 每表产出的表头候选行数（前若干非空行），仅候选，不声明已识别表头。
HEADER_CANDIDATE_ROWS = 5

NOT_IMPLEMENTED = (
    "semantic_column_mapping",
    "unit_inference",
    "boq_ingestion",
    "charts_and_pivot_tables",
)


class SheetExtractionError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def sheet_backend_available() -> tuple[bool, str]:
    """检测 openpyxl 是否可导入，返回 (可用, 版本或原因)。"""
    try:
        import openpyxl
    except ImportError as exc:
        return False, f"未安装 openpyxl: {exc}"
    except Exception as exc:  # pragma: no cover - 导入期异常
        return False, f"openpyxl 导入失败: {exc}"
    version = getattr(openpyxl, "__version__", None) or "unknown"
    return True, str(version)


def _json_safe(value: object) -> object:
    """把 openpyxl 单元格值转为 JSON 安全值。

    日期/时间转 ISO 字符串；布尔保布尔（先于 int 判断）；
    非有限浮点转字符串避免写出非法 JSON；其余未知类型转字符串。
    """
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        seconds = value.total_seconds()
        return int(seconds) if float(seconds).is_integer() else seconds
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _cell_text(value: object) -> str:
    """表头候选的文本表示：None/空值为空串，其余取 JSON 安全值的字符串形式。"""
    if value is None:
        return ""
    safe = _json_safe(value)
    return safe if isinstance(safe, str) else str(safe)


def _output_data_type(cell) -> str:
    """单元格输出类型：错误值统一标 "error"，其余保留 openpyxl data_type。"""
    return "error" if cell.data_type == "e" else (cell.data_type or "n")


def _extract_sheet(ws_formula, ws_cached, get_column_letter) -> dict:
    """从一对（公式簿、缓存簿）同名工作表抽取结构。异常由调用方记 sheet_failed。

    S22e P2-6：合并区域先算面积并限幅，再决定是否逐格展开被覆盖集合；
    超限区域只保留 merged_ranges 元数据（含 truncated/area 标记），
    被覆盖格不展开，并把整表显式标记 truncated（不静默）。累计展开量
    同时受 MERGED_COVERED_CELL_LIMIT 与 CELL_LIMIT 约束（取较小者），
    限制发生在逐行输出 CELL_LIMIT 检查之前。
    """
    merged_ranges: list[dict] = []
    covered: dict[tuple[int, int], str] = {}
    ranges = sorted(
        ws_formula.merged_cells.ranges,
        key=lambda r: (r.min_row, r.min_col, r.max_row, r.max_col),
    )
    merged_truncated = False
    merged_truncated_at: str | None = None
    covered_cell_budget = min(MERGED_COVERED_CELL_LIMIT, CELL_LIMIT)
    for rng in ranges:
        min_row, max_row = int(rng.min_row), int(rng.max_row)
        min_col, max_col = int(rng.min_col), int(rng.max_col)
        area = max(0, (max_row - min_row + 1) * (max_col - min_col + 1))
        anchor = f"{get_column_letter(min_col)}{min_row}"
        range_truncated = area > MERGED_RANGE_CELL_LIMIT or area - 1 > covered_cell_budget
        entry = {
            "range": str(rng.coord),
            "min_row": min_row,
            "max_row": max_row,
            "min_col": min_col,
            "max_col": max_col,
            "anchor": anchor,
        }
        if range_truncated:
            # 仅截断时附加 area/truncated，正常合并区保持既有输出形状不变。
            entry["area"] = area
            entry["truncated"] = True
        merged_ranges.append(entry)
        if range_truncated:
            merged_truncated = True
            if merged_truncated_at is None:
                merged_truncated_at = str(rng.coord)
            # 超限合并区禁止逐格展开（只留元数据与显式标记）。
            continue
        for row in range(min_row, max_row + 1):
            for col in range(min_col, max_col + 1):
                if (row, col) != (min_row, min_col):
                    if len(covered) >= covered_cell_budget:
                        range_truncated = True
                        entry["area"] = area
                        entry["truncated"] = True
                        merged_truncated = True
                        if merged_truncated_at is None:
                            merged_truncated_at = str(rng.coord)
                        break
                    covered[(row, col)] = anchor
            if entry.get("truncated"):
                break

    formula_cells: dict = ws_formula._cells
    cached_cells: dict = ws_cached._cells if ws_cached is not None else {}

    rows: list[dict] = []
    formula_count = 0
    # 合并展开截断优先显式标记（即使后续单元格未触发 CELL_LIMIT 也不静默）。
    truncated = merged_truncated
    truncated_at: str | None = merged_truncated_at

    for row, col in sorted(set(formula_cells) | set(covered)):
        coordinate = f"{get_column_letter(col)}{row}"
        cell = formula_cells.get((row, col))
        is_covered = (row, col) in covered
        raw = cell.value if cell is not None else None
        is_formula = (
            cell is not None
            and cell.data_type == "f"
            and isinstance(raw, str)
            and raw.startswith("=")
        )
        # 空单元格省略：无值、无公式、非被覆盖格不输出记录。
        if cell is None and not is_covered:
            continue
        if raw is None and not is_formula and not is_covered:
            continue
        if len(rows) >= CELL_LIMIT:
            truncated = True
            truncated_at = coordinate
            break

        number_format = (cell.number_format or "General") if cell is not None else "General"
        if is_covered:
            record = {
                "row": row,
                "column": col,
                "coordinate": coordinate,
                "value": None,
                "formula": None,
                "cached_value_null": False,
                "number_format": number_format,
                "data_type": _output_data_type(cell) if cell is not None else "n",
                "covered_by": covered[(row, col)],
            }
        elif is_formula:
            formula_count += 1
            cached_cell = cached_cells.get((row, col))
            cached_value = cached_cell.value if cached_cell is not None else None
            if cached_value is None:
                # 有公式无缓存值：value 为 null 并显式标记，禁止记 0。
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
                    "data_type": _output_data_type(cached_cell),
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
                "data_type": _output_data_type(cell),
                "covered_by": None,
            }
        rows.append(record)

    # 表头候选：前若干非空行（行号 + 按列对齐的文本列表），仅候选。
    by_row: dict[int, dict[int, dict]] = {}
    for record in rows:
        by_row.setdefault(record["row"], {})[record["column"]] = record
    max_column = int(ws_formula.max_column or 0)
    header_candidates: list[dict] = []
    for row_no in sorted(by_row):
        if len(header_candidates) >= HEADER_CANDIDATE_ROWS:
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
            if rec is None or rec["covered_by"] is not None:
                texts.append("")
            elif rec["value"] is not None:
                texts.append(_cell_text(rec["value"]))
            else:
                texts.append(rec["formula"] or "")
        header_candidates.append({"row": row_no, "texts": texts})

    return {
        "name": ws_formula.title,
        "max_row": int(ws_formula.max_row or 0),
        "max_column": max_column,
        "dimensions": str(ws_formula.dimensions),
        "merged_ranges": merged_ranges,
        "header_candidates": header_candidates,
        "rows": rows,
        "cell_count": len(rows),
        "formula_count": formula_count,
        "truncated": truncated,
        "truncated_at": truncated_at,
        "merged_truncated": merged_truncated,
        "merged_truncated_at": merged_truncated_at,
    }


def _sheet_summary(sheet: dict) -> dict:
    """index.json 中每表的摘要（不含逐格 rows 明细）。"""
    return {
        key: value
        for key, value in sheet.items()
        if key != "rows"
    }


def extract_sheets(
    project_dir: Path,
    sources: list[str] | None = None,
    write_report: bool = True,
) -> dict:
    """抽取项目 XLSX 的工作表结构，返回索引报告并（可选）写入 analysis/sheets/。

    sources 为 source_id 或相对路径（如 input/boq.xlsx）过滤列表；
    None 表示全部符合条件的 XLSX 源。
    """
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="extract-sheets"):
        available, version_or_reason = sheet_backend_available()
        if not available:
            raise SheetExtractionError(
                "backend_missing",
                (
                    f"缺少可选后端 openpyxl，无法抽取 XLSX 工作表（{version_or_reason}）。"
                    "请安装：uv sync --extra ingest"
                ),
                {"reason": version_or_reason},
            )
        backend_version = version_or_reason
        import openpyxl
        from openpyxl.utils import get_column_letter

        index_path = root / "analysis" / "index.json"
        if not index_path.is_file():
            raise SheetExtractionError(
                "index_missing",
                f"缺少资料索引 {index_path}，请先运行 ingest 生成索引后再抽取工作表",
                {"index_path": str(index_path)},
            )
        try:
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise SheetExtractionError(
                "index_invalid",
                f"资料索引无法读取: {exc}",
                {"index_path": str(index_path), "error": str(exc)},
            ) from exc
        index_sources = index_data.get("sources") if isinstance(index_data, dict) else None
        if not isinstance(index_sources, list):
            raise SheetExtractionError(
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
                raise SheetExtractionError(
                    "unknown_source",
                    f"未知的 sources 过滤器: {', '.join(unknown)}",
                    {"unknown": unknown},
                )
            wanted = set(normalized)

        report_sources: list[dict] = []
        source_details: list[dict] = []
        errors: list[dict] = []

        for entry in index_sources:
            if not isinstance(entry, dict):
                continue
            # S59：旧版 .xls 经 ingest --convert-legacy 转换后的源记录
            # type 仍为 other，但记录含 converted_path（.xlsx）；据此纳入
            # 工作表抽取，直接对转换后的 .xlsx 抽取结构与公式。
            is_converted_xlsx = (
                entry.get("type") == "other"
                and str(entry.get("converted_from") or "").lower() == ".xls"
                and str(entry.get("converted_path") or "").lower().endswith(".xlsx")
            )
            if entry.get("type") != "xlsx" and not is_converted_xlsx:
                continue
            source_id = entry.get("source_id") or ""
            rel_path = entry.get("path") or ""
            if wanted is not None and source_id not in wanted and rel_path not in wanted:
                continue

            detail: dict = {
                "source_id": source_id,
                "path": rel_path,
                "status": "ok",
                "sheets": [],
                "errors": [],
            }
            if is_converted_xlsx:
                detail["converted_from"] = entry.get("converted_from")
                detail["converted_path"] = entry.get("converted_path")
                detail["converter"] = entry.get("converter")

            def record_error(code: str, message: str, sheet: str | None = None) -> None:
                item = {
                    "source_id": source_id,
                    "path": rel_path,
                    "sheet": sheet,
                    "code": code,
                    "message": message,
                }
                errors.append(item)
                detail["errors"].append(item)

            source_status = entry.get("source_status")
            entry_status = entry.get("status")
            notes = entry.get("notes") or ""
            if source_status != "registered":
                if entry_status in ("unparseable", "parser_missing"):
                    code = "unparseable"
                    message = (
                        f"XLSX 无法解析，未抽取工作表: {rel_path}"
                        + (f"；{notes}" if notes else "")
                    )
                else:
                    code = "source_unparseable"
                    message = (
                        f"源状态非 registered（{source_status}/{entry_status}），跳过工作表抽取: {rel_path}"
                    )
                record_error(code, message)
                detail["status"] = "error"
                report_sources.append(detail)
                source_details.append(detail)
                continue

            effective_rel = (
                str(entry.get("converted_path") or "")
                if is_converted_xlsx
                else rel_path
            )
            xlsx_path = root / effective_rel
            try:
                xlsx_path.resolve().relative_to(root)
            except ValueError:
                record_error("unsafe_path", f"源路径越出项目目录: {effective_rel}")
                detail["status"] = "error"
                report_sources.append(detail)
                source_details.append(detail)
                continue
            if not xlsx_path.is_file():
                record_error("source_missing", f"源文件不存在: {effective_rel}")
                detail["status"] = "error"
                report_sources.append(detail)
                source_details.append(detail)
                continue

            # 两次加载同一工作簿：data_only=False 取公式，data_only=True 取缓存值。
            # 不使用 openpyxl 的 read_only 流式模式：该模式的 worksheet 无
            # merged_cells 与 dimensions 属性（实测 3.1.5），无法满足结构抽取。
            try:
                book_formula = openpyxl.load_workbook(str(xlsx_path), data_only=False)
            except Exception as exc:
                record_error("unparseable", f"XLSX 打开失败: {exc}")
                detail["status"] = "error"
                report_sources.append(detail)
                source_details.append(detail)
                continue
            try:
                book_cached = openpyxl.load_workbook(str(xlsx_path), data_only=True)
            except Exception as exc:
                book_formula.close()
                record_error("unparseable", f"XLSX 缓存值加载失败: {exc}")
                detail["status"] = "error"
                report_sources.append(detail)
                source_details.append(detail)
                continue

            try:
                for sheet_name in book_formula.sheetnames:
                    try:
                        ws_formula = book_formula[sheet_name]
                        ws_cached = book_cached[sheet_name]
                        sheet = _extract_sheet(ws_formula, ws_cached, get_column_letter)
                    except Exception as exc:
                        record_error(
                            "sheet_failed",
                            f"工作表 {sheet_name} 抽取失败: {exc}",
                            sheet=sheet_name,
                        )
                        continue
                    detail["sheets"].append(sheet)
            finally:
                book_formula.close()
                book_cached.close()

            if detail["errors"]:
                detail["status"] = "partial"
            report_entry = {
                "source_id": source_id,
                "path": rel_path,
                "status": detail["status"],
                "sheets": [_sheet_summary(s) for s in detail["sheets"]],
                "errors": detail["errors"],
            }
            if is_converted_xlsx:
                report_entry["converted_from"] = entry.get("converted_from")
                report_entry["converted_path"] = entry.get("converted_path")
                report_entry["converter"] = entry.get("converter")
            report_sources.append(report_entry)
            source_details.append(detail)

        all_sheets = [s for d in source_details for s in d["sheets"]]
        summary = {
            "sources": len(report_sources),
            "sheets": len(all_sheets),
            "cells": sum(s["cell_count"] for s in all_sheets),
            "formulas": sum(s["formula_count"] for s in all_sheets),
            "merged_ranges": sum(len(s["merged_ranges"]) for s in all_sheets),
            "truncated": sum(1 for s in all_sheets if s["truncated"]),
            "errors": len(errors),
        }
        report = {
            "status": "ok" if not errors else "partial",
            "generated_at": utc_now(),
            "backend_version": backend_version,
            "summary": summary,
            "sources": report_sources,
            "errors": errors,
            "not_implemented": list(NOT_IMPLEMENTED),
        }

        if write_report:
            try:
                sheets_dir = reset_project_output_directory(root, "analysis/sheets")
            except ProjectError as exc:
                raise SheetExtractionError(exc.code, str(exc), exc.details) from exc
            for detail in source_details:
                safe_id = re.sub(r"[^A-Za-z0-9_.\-]", "_", detail["source_id"]) or "source"
                atomic_write_json(sheets_dir / f"{safe_id}.json", detail)
            atomic_write_json(sheets_dir / "index.json", report)
        return report
