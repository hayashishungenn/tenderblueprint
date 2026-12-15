"""评分表结构候选 -> 列角色映射结构行（T20，Python API，无新增 CLI）。

消费 T14 表格抽取产出的评分结构候选（analysis/tables/scoring-candidates.json），
按表头文本把列确定性映射为角色：

- item_code 序号：序号 / 编号 / 项号
- criterion 评分项：评分项 / 评审因素 / 评审项目 / 项目 / 内容
- score 分值：分值 / 分数 / 满分 / 权重
- rule 评分标准：评分标准 / 评审标准 / 评分细则 / 评分办法 / 标准

总分列（合计 / 小计 / 总分）在映射前单独识别，不参与行映射。
同一角色命中多列时取首列并记录 ambiguous_column 警告（全部候选列）。
分值列与评分项列任一缺失时该表行标记 mapping_status="incomplete"，
不猜测补齐。

仅输出结构行（confidence="structure_mapped"）：分值解析为 Decimal
后转 JSON 数字，无法按纯数字解析置 null 并警告。本模块不生成
criteria、不判断评分语义；语义与规则须 Agent 核验并经 req-import
导入（见 not_implemented）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..workflow.state import ProjectLock, atomic_write_json, utc_now

__all__ = [
    "ScoringTableError",
    "map_scoring_table",
    "map_scoring_rows",
    "ROLE_ALIASES",
    "TOTAL_ALIASES",
    "NOT_IMPLEMENTED",
]

REPORT_NAME = "scoring-table-rows.json"
CANDIDATES_REL = "analysis/tables/scoring-candidates.json"

NOT_IMPLEMENTED = (
    "semantic_rule_validation",
    "criterion_creation",
    "total_score_reconciliation",
)

# 角色 -> 别名（按别名长度优先匹配，长别名先于短别名参与判定）
# S60.2 扩充：覆盖真实招标中英文列头；英文别名小写化存储，匹配时
# 表头先规范化（去空白/括号单位/小写），输出 header_text 仍保留原文。
ROLE_ALIASES: dict[str, tuple[str, ...]] = {
    "item_code": ("序号", "编号", "项号", "no.", "item no", "itemno", "no"),
    "criterion": (
        "评分项", "评审因素", "评审项目", "评审内容", "评审要素", "评价指标",
        "评价因素", "考核内容", "技术要求", "评分内容", "评审项目内容",
        "项目", "内容", "item", "criteria", "criterion", "evaluation item",
        "evaluation criteria", "subject", "element",
    ),
    "score": (
        "分值", "分数", "满分", "最高分", "权重", "分值权重", "得分",
        "score", "max score", "maxscore", "points", "weight", "weights",
        "marks", "mark",
    ),
    "rule": (
        "评分标准", "评审标准", "评分细则", "评分办法", "评审办法",
        "打分标准", "评价标准", "评分说明", "标准说明", "标准",
        "standard", "criteria description", "scoring criteria",
        "description", "remark", "remarks", "note",
    ),
}
TOTAL_ALIASES = ("合计", "小计", "总分")

# 同分时的角色优先级（总分列先行排除，其余按此序）
_ROLE_PRIORITY = ("score", "criterion", "rule", "item_code")

_SCORE_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


class ScoringTableError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# 表头单位括号：分值（分）/权重(%) / Score (pts) 等括号内单位先剥离再匹配。
_UNIT_PAREN_RE = re.compile(r"\([^)]*\)|（[^）]*）|\[[^\]]*\]|（[^）]*）")


def _normalize_header(text: object) -> str:
    """表头规范化：NFKC、剥离括号单位、去空白/分隔符并小写化，便于别名包含匹配。

    输出 header_text 仍保留原表头文本（见 map_scoring_table），本函数
    仅供角色判定。括号内单位如（分）/(%)/(pts) 先整体去除，
    避免「分值（分）」被误判为含「分」单字而非别名命中。
    """
    if text is None:
        return ""
    value = unicodedata.normalize("NFKC", str(text))
    value = _UNIT_PAREN_RE.sub("", value)
    value = value.lower()
    return "".join(value.split()).replace("/", "").replace("／", "")


def _role_for_header(header: str) -> tuple[str | None, str | None]:
    """单列表头 -> (角色, 命中的别名)。总分列优先于一切角色。

    R3.11：TOTAL_ALIASES 含“总分”时会抢占“分值（总分100分）”类
    评分列——含明确角色别名（分值/分数/满分/权重）时优先按角色判定，
    total 仅在无角色别名命中时生效。
    """
    token = _normalize_header(header)
    if not token:
        return None, None

    def _alias_norm(alias: str) -> str:
        return "".join(alias.split()).lower()

    def _aliases_for(role: str) -> list[tuple[str, str]]:
        return [(alias, _alias_norm(alias)) for alias in ROLE_ALIASES[role]]

    _has_role_alias = any(
        alias_norm in token
        for role in _ROLE_PRIORITY
        for _alias, alias_norm in _aliases_for(role)
    )
    if not _has_role_alias:
        for alias in TOTAL_ALIASES:
            if alias in token:
                return "total", alias
    best_role: str | None = None
    best_alias: str | None = None
    best_score = -1
    for role in _ROLE_PRIORITY:
        for alias, alias_norm in _aliases_for(role):
            if alias_norm not in token:
                continue
            score = len(alias_norm) * 10 + (5 if token == alias_norm else 0)
            if score > best_score:
                best_role, best_alias, best_score = role, alias, score
    return best_role, best_alias


def _parse_score(raw: object) -> Decimal | None:
    """纯数字分值 -> Decimal；其余（带单位/区间/文字/空）返回 None 不猜测。"""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            return None
        return value if value.is_finite() else None
    text = unicodedata.normalize("NFKC", str(raw)).strip().replace(",", "").replace(" ", "")
    if not text or not _SCORE_RE.match(text):
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() else None


def _json_number(value: Decimal) -> int | float:
    if value == 0:
        return 0
    normalized = value.normalize()
    if normalized == normalized.to_integral_value():
        return int(normalized)
    return float(normalized)


def _warning(code: str, message: str, **extra: object) -> dict:
    item: dict = {"code": code, "severity": "warning", "message": message}
    item.update(extra)
    return item


def _candidate_texts(candidate: dict) -> list[str]:
    texts = candidate.get("texts")
    if isinstance(texts, list):
        return ["" if t is None else str(t) for t in texts]
    cells = candidate.get("cells")
    if isinstance(cells, list):
        out: list[str] = []
        for cell in cells:
            if isinstance(cell, dict):
                out.append(str(cell.get("text") or ""))
            else:
                out.append("" if cell is None else str(cell))
        return out
    return []


def _candidate_cells(candidate: dict, texts: list[str]) -> list:
    cells = candidate.get("cells")
    if isinstance(cells, list) and cells:
        return copy.deepcopy(cells)
    return [{"text": t} for t in texts]


def _extract_candidates(doc: object, source_label: str) -> tuple[list[dict], dict[str, dict]]:
    """从候选报告 dict 中取出候选列表，并按 logical_table_id 索引逻辑表头。"""
    if not isinstance(doc, dict):
        raise ScoringTableError(
            "candidates_invalid",
            f"评分候选必须是 JSON 对象: {source_label}",
            {"source": source_label},
        )
    raw = doc.get("candidates")
    if raw is None:
        raw = doc.get("scoring_candidates")
    if not isinstance(raw, list):
        raise ScoringTableError(
            "candidates_invalid",
            "评分候选缺少 candidates 数组，请重新运行 ingest --tables",
            {"source": source_label},
        )
    # 逻辑表头兜底索引（旧版 scoring-candidates 候选行未带 header_text 时用）
    header_by_table: dict[str, dict] = {}
    for key in ("logical_tables", "tables"):
        entries = doc.get(key)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and entry.get("logical_table_id"):
                    header_by_table[str(entry["logical_table_id"])] = entry
    return raw, header_by_table


def _load_doc(source: Path | dict, *, missing_code: str = "candidates_missing") -> tuple[object, str]:
    if isinstance(source, dict):
        return source, "dict"
    path = Path(source)
    if not path.is_file():
        raise ScoringTableError(
            missing_code,
            f"评分结构候选不存在: {path}，请先运行 ingest --tables",
            {"path": str(path)},
        )
    try:
        return json.loads(path.read_text(encoding="utf-8")), str(path)
    except (json.JSONDecodeError, OSError) as exc:
        raise ScoringTableError(
            "candidates_invalid",
            f"评分结构候选无法读取: {exc}",
            {"path": str(path), "error": str(exc)},
        ) from exc


def _validate_candidate(candidate: object, index: int) -> dict:
    if not isinstance(candidate, dict):
        raise ScoringTableError(
            "candidates_invalid",
            f"评分候选[{index}] 必须是 JSON 对象",
            {"index": index},
        )
    return candidate


def map_scoring_table(source: Path | dict) -> dict:
    """纯映射：候选报告路径或 dict -> 结构行报告（不写文件）。

    候选须带 header_text（T20 后 T14 候选已携带规范化多行表头），
    或报告 dict 须带 logical_tables/tables 提供 header_text；
    两者皆无时该表无法映射，行标记 incomplete 并给出原因。
    候选结构本身坏（非对象/缺 texts 与 cells 等）报 candidates_invalid。
    """
    doc, label = _load_doc(source)
    raw_candidates, header_by_table = _extract_candidates(doc, label)

    # 按逻辑表分组（无 logical_table_id 时以 table_id 分组），保持首次出现顺序
    groups: dict[str, list[dict]] = {}
    group_order: list[str] = []
    for idx, raw in enumerate(raw_candidates):
        candidate = _validate_candidate(raw, idx)
        texts = _candidate_texts(candidate)
        cells_raw = candidate.get("cells")
        if not texts and not (isinstance(cells_raw, list) and cells_raw):
            raise ScoringTableError(
                "candidates_invalid",
                f"评分候选[{idx}] 缺少 texts/cells 数据行",
                {"index": idx},
            )
        key = str(
            candidate.get("logical_table_id")
            or candidate.get("table_id")
            or f"group-{idx}"
        )
        if key not in groups:
            groups[key] = []
            group_order.append(key)
        groups[key].append(candidate)

    rows_out: list[dict] = []
    tables_out: list[dict] = []

    for key in group_order:
        members = groups[key]
        first = members[0]
        header_text = first.get("header_text")
        if not (isinstance(header_text, list) and header_text):
            logical = header_by_table.get(key) or {}
            fallback = logical.get("header_text") if isinstance(logical, dict) else None
            header_text = fallback if isinstance(fallback, list) else []
        header_text = [str(h or "") for h in header_text]
        column_count = max(
            [len(header_text)]
            + [len(_candidate_texts(c)) for c in members]
            + [int(first.get("column_count") or 0)]
        )
        if len(header_text) < column_count:
            header_text = header_text + [""] * (column_count - len(header_text))
        header_text = header_text[:column_count]

        # 列角色判定
        role_candidates: dict[str, list[int]] = {
            role: [] for role in ROLE_ALIASES
        }
        total_columns: list[dict] = []
        column_roles: dict[int, str] = {}
        for col, header in enumerate(header_text):
            role, alias = _role_for_header(header)
            if role == "total":
                total_columns.append(
                    {"column": col, "header_text": header, "matched_alias": alias}
                )
            elif role is not None:
                role_candidates[role].append(col)
                column_roles[col] = role

        chosen: dict[str, int | None] = {}
        table_warnings: list[dict] = []
        for role, cols in role_candidates.items():
            chosen[role] = cols[0] if cols else None
            if len(cols) > 1:
                table_warnings.append(
                    _warning(
                        "ambiguous_column",
                        f"角色 {role} 命中多列 {cols}，取首列 {cols[0]}，其余候选仅登记不使用",
                        role=role,
                        columns=list(cols),
                        chosen=cols[0],
                    )
                )

        incomplete_reasons: list[str] = []
        if chosen["criterion"] is None:
            incomplete_reasons.append("missing_criterion_column")
        if chosen["score"] is None:
            incomplete_reasons.append("missing_score_column")
        mapping_status = "incomplete" if incomplete_reasons else "mapped"

        tables_out.append(
            {
                "logical_table_id": first.get("logical_table_id") or key,
                "table_id": first.get("table_id"),
                "source_id": first.get("source_id"),
                "page": first.get("page"),
                "header_text": list(header_text),
                "header_rows": copy.deepcopy(first.get("header_rows", [])),
                "header_detection": first.get("header_detection"),
                "column_roles": {
                    role: chosen[role] for role in ROLE_ALIASES
                },
                "role_candidates": {
                    role: list(cols) for role, cols in role_candidates.items()
                },
                "total_columns": total_columns,
                "mapping_status": mapping_status,
                "incomplete_reasons": list(incomplete_reasons),
                "warnings": copy.deepcopy(table_warnings),
            }
        )

        for candidate in members:
            texts = _candidate_texts(candidate)
            cells = _candidate_cells(candidate, texts)
            warnings: list[dict] = copy.deepcopy(table_warnings)

            def cell_text(role: str) -> str | None:
                col = chosen[role]
                if col is None:
                    return None
                return texts[col] if col < len(texts) else ""

            criterion_text = cell_text("criterion")
            item_code = cell_text("item_code")
            rule_text = cell_text("rule")
            score_raw = cell_text("score")

            score_value: int | float | None = None
            if score_raw is not None:
                parsed = _parse_score(score_raw)
                if parsed is None:
                    if score_raw.strip():
                        warnings.append(
                            _warning(
                                "score_unparsed",
                                f"分值单元格无法按纯数字解析，score_value 置 null: {score_raw!r}",
                                score_raw=score_raw,
                            )
                        )
                else:
                    score_value = _json_number(parsed)

            row_incomplete = list(incomplete_reasons)
            if row_incomplete:
                warnings.append(
                    _warning(
                        "mapping_incomplete",
                        "无法映射评分项列/分值列，结构行不完整: "
                        + ", ".join(row_incomplete),
                        reasons=list(row_incomplete),
                    )
                )

            total_values = [
                {
                    "column": tc["column"],
                    "header_text": tc["header_text"],
                    "value": texts[tc["column"]] if tc["column"] < len(texts) else "",
                }
                for tc in total_columns
            ]

            locator = candidate.get("locator")
            if not isinstance(locator, dict):
                locator = {"page": candidate.get("page")}
            else:
                locator = copy.deepcopy(locator)
                locator.setdefault("page", candidate.get("page"))

            rows_out.append(
                {
                    "source_id": candidate.get("source_id"),
                    "page": candidate.get("page"),
                    "table_id": candidate.get("table_id"),
                    "logical_table_id": candidate.get("logical_table_id"),
                    "candidate_id": candidate.get("candidate_id"),
                    "row_index": candidate.get("row_index"),
                    "source_row_index": candidate.get("source_row_index"),
                    "data_index": candidate.get("data_index"),
                    "mapping_status": mapping_status,
                    "incomplete_reasons": row_incomplete,
                    "criterion_text": criterion_text,
                    "item_code": item_code,
                    "score_raw": score_raw,
                    "score_value": score_value,
                    "rule_text": rule_text,
                    "total_values": total_values,
                    "cells": cells,
                    "texts": list(texts),
                    "header_text": list(header_text),
                    "locator": locator,
                    "warnings": warnings,
                    "confidence": "structure_mapped",
                    "note": (
                        "结构行：仅完成列角色映射与分值数字解析；"
                        "评分语义与规则须 Agent 核验并经 req-import 导入，"
                        "本行不生成 criteria、不代表评分结论"
                    ),
                }
            )

    summary = {
        "rows": len(rows_out),
        "mapped": sum(1 for r in rows_out if r["mapping_status"] == "mapped"),
        "score_parsed": sum(1 for r in rows_out if r["score_value"] is not None),
        "ambiguous": sum(
            1
            for r in rows_out
            if any(w["code"] == "ambiguous_column" for w in r["warnings"])
        ),
        "incomplete": sum(
            1 for r in rows_out if r["mapping_status"] == "incomplete"
        ),
        "tables": len(tables_out),
        "ambiguous_tables": sum(
            1
            for t in tables_out
            if any(w["code"] == "ambiguous_column" for w in t["warnings"])
        ),
        "total_columns": sum(len(t["total_columns"]) for t in tables_out),
    }
    report = {
        "generated_at": utc_now(),
        "status": "partial" if summary["incomplete"] else "ok",
        "source": label,
        "summary": summary,
        "tables": tables_out,
        "rows": rows_out,
        "not_implemented": list(NOT_IMPLEMENTED),
    }
    return report


def map_scoring_rows(project_dir: Path) -> dict:
    """读取项目 analysis/tables/scoring-candidates.json，写 analysis/scoring-table-rows.json。

    ProjectLock 内先清理旧报告（失败不保留陈旧结果），再确定性映射并原子写入。
    候选文件缺失报 candidates_missing，坏结构报 candidates_invalid。
    旧版候选行未带 header_text 时，项目内回退读取 analysis/tables/index.json
    的逻辑表头（仅补表头，不改候选行内容）。
    """
    root = Path(project_dir).expanduser().resolve()
    report_path = root / "analysis" / REPORT_NAME
    candidates_path = root / CANDIDATES_REL
    with ProjectLock(root, purpose="map-scoring-table"):
        if report_path.is_file():
            report_path.unlink()
        if not candidates_path.is_file():
            raise ScoringTableError(
                "candidates_missing",
                f"评分结构候选不存在: {CANDIDATES_REL}，请先运行 ingest --tables",
                {"path": CANDIDATES_REL},
            )
        try:
            doc = json.loads(candidates_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ScoringTableError(
                "candidates_invalid",
                f"评分结构候选无法读取: {exc}",
                {"path": CANDIDATES_REL, "error": str(exc)},
            ) from exc
        if isinstance(doc, dict) and "logical_tables" not in doc:
            index_path = root / "analysis" / "tables" / "index.json"
            if index_path.is_file():
                try:
                    index_doc = json.loads(index_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    index_doc = None
                if isinstance(index_doc, dict) and isinstance(
                    index_doc.get("logical_tables"), list
                ):
                    doc = {
                        **doc,
                        "logical_tables": index_doc["logical_tables"],
                    }
        report = map_scoring_table(doc)
        report["source"] = CANDIDATES_REL
        atomic_write_json(report_path, report)
        return report
