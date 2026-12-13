"""S44 标准记录构建与校验。

四类记录：标准版本（StandardVersion）、变更事件（StandardChange）、
条文证据（StandardClause）、项目决定（ProjectStandardDecision）。
字段与必填项见 docs/requirements/2026-12-13-s42-s48/S44.md 数据分层；
状态字典一律取 tenderblueprint.contracts，不在此复制字符串常量表。

约定：
- 日期为 YYYY-MM-DD 字符串；未知日期存 None 并在 unresolved 说明，
  不猜测、不以本机日期代填。
- expiry_date 为失效首日（不含当日）：版本在 [effective_date, expiry_date)
  区间内有效，与替代事件的 effective_date 对齐。
- 校验返回结构化问题列表，每项含 severity（error/pending）、field、message。
  error 表示记录本身不合法；pending 表示记录合法但条件未核实，
  调用方据此输出待核（pending），不得猜测数值或日期。
- 只存元数据、定位与核查摘要，不存标准全文（excerpt_summary 为摘要级记录）。
"""

from __future__ import annotations

import re
from datetime import date

from tenderblueprint.contracts import (
    REVIEW_STATUSES,
    STANDARD_DECISION_STATUSES,
    STANDARD_EVENT_TYPES,
    stable_id,
)

MANDATORY_KINDS = ("mandatory", "recommended", "contains_mandatory_clauses", "unknown")
DOCUMENT_STATUSES = ("registered", "draft_consultation", "pending_code_conflict")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_YEAR_SUFFIX = re.compile(r"-\d{4}$")


def family_of_code(code: str) -> str:
    """由原始编号派生系列基号（去掉末尾 -YYYY）；无年份后缀时原样返回。"""
    return _YEAR_SUFFIX.sub("", str(code).strip())


def parse_date(value: object) -> date | None:
    """严格解析 YYYY-MM-DD；非法格式返回 None（由校验器报告）。"""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _issue(severity: str, field: str, message: str) -> dict:
    return {"severity": severity, "field": field, "message": message}


def _check_date(rec: dict, field: str, issues: list[dict], *, required: bool) -> date | None:
    value = rec.get(field)
    if value is None:
        if required:
            issues.append(_issue("pending", field, f"{field} 缺失（无日期时输出 pending，不猜）"))
        return None
    parsed = parse_date(value)
    if parsed is None:
        issues.append(_issue("error", field, f"{field} 日期格式非法: {value!r}（应为 YYYY-MM-DD）"))
    return parsed


def make_version(
    *,
    code: str,
    name: str,
    issuer: str,
    region: str,
    mandatory_kind: str = "unknown",
    publish_date: str | None = None,
    effective_date: str | None = None,
    expiry_date: str | None = None,
    source_url: str | None = None,
    checked_at: str | None = None,
    document_status: str = "registered",
    registration_kind: str = "sample",
    disciplines: list[str] | None = None,
    applicable_uses: list[str] | None = None,
    alternate_codes: list[str] | None = None,
    summary: str = "",
    unresolved: list[str] | None = None,
    family: str | None = None,
) -> dict:
    """构建标准版本记录；standard_id 由原始编号经 stable_id 派生。"""
    unresolved = list(unresolved or [])
    if publish_date is None and "发布日期待核实" not in unresolved:
        unresolved.append("发布日期待核实")
    if effective_date is None and document_status == "registered" and "实施日期待核实" not in unresolved:
        unresolved.append("实施日期待核实")
    return {
        "standard_id": stable_id("STD", code),
        "code": code,
        "name": name,
        "issuer": issuer,
        "region": region,
        "mandatory_kind": mandatory_kind,
        "publish_date": publish_date,
        "effective_date": effective_date,
        "expiry_date": expiry_date,
        "source_url": source_url,
        "checked_at": checked_at,
        "family": family or family_of_code(code),
        "document_status": document_status,
        "registration_kind": registration_kind,
        "disciplines": list(disciplines or []),
        "applicable_uses": list(applicable_uses or []),
        "alternate_codes": list(alternate_codes or []),
        "summary": summary,
        "unresolved": unresolved,
    }


def make_change(
    *,
    event_type: str,
    new_code: str | None = None,
    old_code: str | None = None,
    affected_clauses: list[str] | None = None,
    effective_date: str | None = None,
    announcement_url: str | None = None,
    note: str = "",
    condition: dict | None = None,
    condition_key: str | None = None,
) -> dict:
    """构建变更事件；新旧版本以 code 关联（无版本记录时 id 为 None）。"""
    return {
        "event_id": stable_id(
            "STDEVT", event_type, old_code or "", new_code or "", effective_date or ""
        ),
        "event_type": event_type,
        "new_standard_id": stable_id("STD", new_code) if new_code else None,
        "new_code": new_code,
        "old_standard_id": stable_id("STD", old_code) if old_code else None,
        "old_code": old_code,
        "affected_clauses": list(affected_clauses or []),
        "effective_date": effective_date,
        "announcement_url": announcement_url,
        "note": note,
        "condition": condition,
        "condition_key": condition_key,
    }


def make_clause(
    *,
    standard: dict,
    clause_no: str,
    discipline: str,
    process: str,
    project_types: list[str] | None = None,
    include_conditions: dict | None = None,
    exclude_conditions: dict | None = None,
    page: int | str | None = None,
    printed_page: int | str | None = None,
    unit: str | None = None,
    value: object = None,
    excerpt_summary: str = "",
    review_status: str = "pending_review",
    chapter: str | None = None,
) -> dict:
    """构建条文证据；摘要级登记（page/value 未核实时为 None 并标待核）。"""
    return {
        "clause_id": stable_id("STDCL", standard.get("standard_id", ""), clause_no),
        "standard_id": standard.get("standard_id"),
        "standard_code": standard.get("code"),
        "clause_no": clause_no,
        "chapter": chapter,
        "discipline": discipline,
        "process": process,
        "project_types": list(project_types or []),
        "include_conditions": dict(include_conditions or {}),
        "exclude_conditions": dict(exclude_conditions or {}),
        "page": page,
        "printed_page": printed_page,
        "unit": unit,
        "value": value,
        "excerpt_summary": excerpt_summary,
        "review_status": review_status,
    }


def make_decision(
    *,
    project_id: str,
    lot_id: str | None,
    standard: dict | None = None,
    standard_id: str | None = None,
    code: str | None = None,
    status: str = "pending",
    decision_date: str | None = None,
    check_stage: str | None = None,
    reason: str = "",
    unresolved: list[str] | None = None,
    affected_block_ids: list[str] | None = None,
    affected_chart_ids: list[str] | None = None,
    clause_refs: list[dict] | None = None,
) -> dict:
    """构建项目决定；同一标准在不同标段/时点可有不同决定。"""
    sid = standard_id if standard_id is not None else (standard or {}).get("standard_id")
    scode = code if code is not None else (standard or {}).get("code")
    return {
        "decision_id": stable_id(
            "STDDEC", project_id, lot_id or "", sid or scode or "", decision_date or check_stage or ""
        ),
        "project_id": project_id,
        "lot_id": lot_id,
        "standard_id": sid,
        "code": scode,
        "family": (standard or {}).get("family") if standard else None,
        "status": status,
        "decision_date": decision_date,
        "check_stage": check_stage,
        "reason": reason,
        "unresolved": list(unresolved or []),
        "affected_block_ids": list(affected_block_ids or []),
        "affected_chart_ids": list(affected_chart_ids or []),
        "clause_refs": list(clause_refs or []),
    }


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

def validate_version(rec: dict) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(rec, dict):
        return [_issue("error", "<record>", "标准版本记录必须是对象")]
    for field in ("standard_id", "code", "name", "issuer", "region"):
        if not isinstance(rec.get(field), str) or not rec.get(field, "").strip():
            issues.append(_issue("error", field, f"必填字段缺失或为空: {field}"))
    if rec.get("mandatory_kind") not in MANDATORY_KINDS:
        issues.append(_issue("error", "mandatory_kind", f"强制属性非法: {rec.get('mandatory_kind')!r}"))
    if rec.get("document_status", "registered") not in DOCUMENT_STATUSES:
        issues.append(_issue("error", "document_status", f"文档状态非法: {rec.get('document_status')!r}"))
    publish = _check_date(rec, "publish_date", issues, required=False)
    if rec.get("publish_date") is None:
        issues.append(_issue("pending", "publish_date", "发布日期待核实"))
    draft = rec.get("document_status") == "draft_consultation"
    effective = _check_date(rec, "effective_date", issues, required=not draft)
    expiry = _check_date(rec, "expiry_date", issues, required=False)
    if publish and effective and publish > effective:
        issues.append(_issue("error", "publish_date", "发布日期晚于实施日期"))
    if effective and expiry and expiry <= effective:
        issues.append(_issue("error", "expiry_date", "失效日必须晚于实施日（expiry_date 为失效首日）"))
    if publish and expiry and expiry <= publish:
        issues.append(_issue("error", "expiry_date", "失效日必须晚于发布日期"))
    if not rec.get("source_url"):
        issues.append(_issue("pending", "source_url", "来源链接待核实"))
    _check_date(rec, "checked_at", issues, required=False)
    if rec.get("checked_at") is None:
        issues.append(_issue("pending", "checked_at", "核查日期待核实"))
    if rec.get("document_status") == "pending_code_conflict":
        issues.append(_issue("pending", "code", "编号冲突（前缀不一致），待主管部门资料复核"))
    expected_id = stable_id("STD", rec.get("code", "")) if rec.get("code") else None
    if expected_id and rec.get("standard_id") not in (None, expected_id):
        issues.append(_issue("error", "standard_id", "standard_id 与原始编号派生的稳定 ID 不一致"))
    return issues


def validate_change(rec: dict) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(rec, dict):
        return [_issue("error", "<record>", "变更事件必须是对象")]
    etype = rec.get("event_type")
    if etype not in STANDARD_EVENT_TYPES:
        issues.append(_issue("error", "event_type", f"事件类型非法: {etype!r}（应取 STANDARD_EVENT_TYPES）"))
        return issues
    if etype in ("publish", "revision", "partial_repeal", "replace") and not rec.get("new_code"):
        issues.append(_issue("error", "new_code", f"{etype} 事件须关联新版本编号"))
    if etype == "replace":
        if not rec.get("old_code"):
            issues.append(_issue("error", "old_code", "整本替代事件须关联旧版本编号"))
    if etype == "revision" and not rec.get("old_code"):
        issues.append(_issue("pending", "old_code", "修订事件旧版本编号待核实"))
    if etype == "partial_repeal":
        if not rec.get("old_code"):
            issues.append(_issue("error", "old_code", "局部废止事件须指明被废止条文所属旧版本"))
        if not rec.get("affected_clauses"):
            issues.append(_issue("error", "affected_clauses", "局部废止事件须列明受影响条号（精确到条）"))
    if etype == "transition":
        if not rec.get("condition") and not rec.get("note", "").strip():
            issues.append(_issue("pending", "condition", "过渡条件未知，按待核处理"))
        elif not rec.get("condition"):
            issues.append(_issue("pending", "condition", "过渡条件仅有说明无结构化条件，项目命中情况待核"))
    _check_date(rec, "effective_date", issues, required=etype not in ("publish",))
    if not rec.get("announcement_url"):
        issues.append(_issue("pending", "announcement_url", "公告依据链接待核实"))
    if not str(rec.get("note", "")).strip():
        issues.append(_issue("pending", "note", "变更说明待核实"))
    return issues


def validate_clause(rec: dict) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(rec, dict):
        return [_issue("error", "<record>", "条文证据必须是对象")]
    for field in ("standard_id", "standard_code", "clause_no", "discipline", "process"):
        if not isinstance(rec.get(field), str) or not str(rec.get(field, "")).strip():
            issues.append(_issue("error", field, f"必填字段缺失或为空: {field}"))
    if not str(rec.get("excerpt_summary", "")).strip():
        issues.append(_issue("error", "excerpt_summary", "原文摘要缺失"))
    if rec.get("review_status") not in REVIEW_STATUSES:
        issues.append(_issue("error", "review_status", f"复核状态非法: {rec.get('review_status')!r}"))
    if rec.get("page") is None:
        issues.append(_issue("pending", "page", "页码待核实（仅有摘要时输出 pending，不写具体数值）"))
    if rec.get("review_status") != "verified":
        issues.append(_issue("pending", "review_status", "条文未复核（review_status 非 verified）"))
    if rec.get("value") is not None and not rec.get("unit"):
        issues.append(_issue("error", "unit", "条文数值须同时给出单位"))
    return issues


def validate_decision(rec: dict) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(rec, dict):
        return [_issue("error", "<record>", "项目决定必须是对象")]
    if not isinstance(rec.get("project_id"), str) or not rec.get("project_id", "").strip():
        issues.append(_issue("error", "project_id", "必填字段缺失: project_id"))
    if rec.get("status") not in STANDARD_DECISION_STATUSES:
        issues.append(_issue("error", "status", f"决定状态非法: {rec.get('status')!r}（应取 STANDARD_DECISION_STATUSES）"))
        return issues
    _check_date(rec, "decision_date", issues, required=rec.get("status") == "selected")
    if not str(rec.get("reason", "")).strip():
        issues.append(_issue("error", "reason", "采用理由/排除理由缺失"))
    if rec.get("status") == "pending" and not rec.get("unresolved"):
        issues.append(_issue("error", "unresolved", "pending 决定须保留未解决问题原因"))
    if not isinstance(rec.get("affected_block_ids"), list):
        issues.append(_issue("error", "affected_block_ids", "引用块列表必须是数组"))
    if not isinstance(rec.get("affected_chart_ids"), list):
        issues.append(_issue("error", "affected_chart_ids", "受影响图表列表必须是数组"))
    return issues


def has_errors(issues: list[dict]) -> bool:
    return any(i["severity"] == "error" for i in issues)


def pending_messages(issues: list[dict]) -> list[str]:
    return [i["message"] for i in issues if i["severity"] == "pending"]


__all__ = [
    "DOCUMENT_STATUSES",
    "MANDATORY_KINDS",
    "family_of_code",
    "has_errors",
    "make_change",
    "make_clause",
    "make_decision",
    "make_version",
    "parse_date",
    "pending_messages",
    "validate_change",
    "validate_clause",
    "validate_decision",
    "validate_version",
]
