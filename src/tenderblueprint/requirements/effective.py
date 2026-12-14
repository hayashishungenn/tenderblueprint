"""有效要求与补遗重放（S43）。

本模块把已校验的招标候选/登记要求归一为 S42–S48 共享契约的
有效要求记录，并实现补遗的「冻结 → 差异待审 → 核准更新 → 失败回滚」
序列语义。语义校验（摘录字面、页码范围、目标存在、动作合法性）不
在此重写：项目级重放逐批调用既有 ``addendum.apply_addendums``，
纯内存重放只接收上游已校验（status=verified）的条目做顺序/冻结/
幂等应用。跨页表格结构抽取仍沿用 addendum 的 not_implemented 口径，
本模块只保留续表关系（continued_from）不猜测合并单元格。

契约字段（docs/architecture/s42-s48-contracts.md）：每条记录必填
req_id/source_id/source_version/locator/excerpt/class/obligation/
object/scope/exceptions/criterion_refs/review_status；class 取
contracts.REQUIREMENT_CLASSES，obligation 取 OBLIGATIONS，
review_status 取 REVIEW_STATUSES，不另造同义状态字符串。
``class=scoring`` 时 criterion_refs 非空；分值未核时 score_value
留空并保留 score_range。重放结果输出 frozen/effective/diff/rollback
四组，旧分值不与新分值同时计入有效分母（scoring_effect.py 消费）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import uuid
from pathlib import Path

from ..contracts import (
    FORMAT_VERSIONS,
    OBLIGATIONS,
    REQUIREMENT_CLASSES,
    REVIEW_STATUSES,
    is_known,
    stable_id,
)
from ..schema import RegistryError, load_registry_data
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    safe_project_path,
    utc_now,
)
from .addendum import PENDING_REL, AddendumError, _apply_addendums, _replay_lock
from .candidates import MIN_EXCERPT_CHARS, _load_index, _normalize, _read_page_texts
from .matrix import MatrixError, _active_requirements

EFFECTIVE_REL = "analysis/effective-requirements.json"

# 旧登记 category（candidates.CATEGORIES）→ 契约 class 映射。
_LEGACY_CLASS_MAP = {
    "MAND": "technical_mandatory",
    "DISQ": "disqualifying",
    "SCORE": "scoring",
    "FORMAT": "format",
    "CONTRACT": "general",
    "TPL": "general",
    "REQ": "general",
    "MILESTONE": "general",
    "EVIDENCE": "general",
    "OTHER": "general",
}
_MANDATORY_CLASSES = {"technical_mandatory", "disqualifying"}


class EffectiveError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _issue(code: str, severity: str, message: str, req_id: str = "") -> dict:
    item = {"code": code, "severity": severity, "message": message}
    if req_id:
        item["req_id"] = req_id
    return item


# ---------------------------------------------------------------------------
# 分类 / 义务归一
# ---------------------------------------------------------------------------

def normalize_class(raw_class: object = None, category: object = None) -> str:
    """新 class 直用；旧 category 按映射表转换；未知返回空串由校验报错。"""
    cls = str(raw_class or "").strip()
    if cls:
        return cls
    cat = str(category or "").strip().upper()
    return _LEGACY_CLASS_MAP.get(cat, "")


def normalize_obligation(raw: object = None, *, text: str = "", klass: str = "") -> str:
    value = str(raw or "").strip()
    if value in OBLIGATIONS:
        return value
    haystack = text or ""
    if any(token in haystack for token in ("不得", "禁止", "严禁", "不允许")):
        return "must_not"
    if any(token in haystack for token in ("必须", "应", "须")):
        return "must"
    if klass in _MANDATORY_CLASSES:
        return "must"
    return "may"


def _as_str_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


def _coerce_page(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if isinstance(value, int) and value >= 1:
        return value
    return None


def _normalize_range(raw: object) -> dict | None:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        low, high = raw
    elif isinstance(raw, dict):
        low = raw.get("low", raw.get("min"))
        high = raw.get("high", raw.get("max"))
    else:
        return None
    def num(v):
        if v is None or isinstance(v, bool):
            return None
        if isinstance(v, (int, float)) and math.isfinite(float(v)):
            return v
        return None
    return {"low": num(low), "high": num(high)}


# ---------------------------------------------------------------------------
# 来源登记（版本/摘要/可读性）
# ---------------------------------------------------------------------------

def register_input_sources(
    sources: list[dict],
    index_sources: dict[str, dict] | None = None,
    page_texts_by_source: dict[str, dict[int, str]] | None = None,
) -> list[dict]:
    """登记输入件：版本、摘要与可读性（无文本层标 needs_check，不冒充已读）。"""
    index_sources = index_sources or {}
    page_texts_by_source = page_texts_by_source or {}
    ledger: list[dict] = []
    for src in sources or []:
        sid = str(src.get("source_id") or "")
        if not sid:
            continue
        status = str(src.get("status") or "registered")
        page_count = src.get("page_count")
        if not isinstance(page_count, int) or isinstance(page_count, bool):
            idx = index_sources.get(sid) or {}
            page_count = idx.get("page_count") if isinstance(idx.get("page_count"), int) else None
        texts = page_texts_by_source.get(sid) or {}
        text_pages = sorted(p for p, t in texts.items() if str(t).strip())
        index_pages = (index_sources.get(sid) or {}).get("pages") or []
        if status in ("missing", "unparseable"):
            readability = "unreadable"
        elif text_pages:
            readability = "readable"
        elif page_texts_by_source and sid in page_texts_by_source:
            readability = "needs_check"
        elif index_pages:
            readability = "readable"
        else:
            readability = "needs_check"
        missing_pages: list[int] = []
        if page_count:
            have = set(text_pages)
            if not have and index_pages:
                have = {
                    int(p.get("page")) for p in index_pages
                    if isinstance(p, dict) and isinstance(p.get("page"), int)
                }
            missing_pages = [p for p in range(1, page_count + 1) if p not in have]
        ledger.append({
            "source_id": sid,
            "source_version": str(src.get("version") or ""),
            "sha256": str(src.get("sha256") or ""),
            "path": str(src.get("path") or ""),
            "type": str(src.get("type") or ""),
            "status": status,
            "page_count": page_count,
            "readability": readability,
            "text_pages": text_pages,
            "missing_pages": missing_pages,
        })
    return sorted(ledger, key=lambda e: e["source_id"])


def _ledger_by_id(ledger: list[dict]) -> dict[str, dict]:
    return {e["source_id"]: e for e in ledger}


# ---------------------------------------------------------------------------
# 有效要求记录构建与校验
# ---------------------------------------------------------------------------

def normalize_candidate(
    raw: dict,
    *,
    ledger: list[dict] | None = None,
    page_texts: dict[int, str] | None = None,
    previous: dict | None = None,
) -> tuple[dict, list[dict]]:
    """把候选/登记要求归一为有效要求记录，并做契约结构校验。

    ``previous`` 为同 req_id 的先前有效记录（补遗新版），其
    object/scope/exceptions/criterion_refs 在新版未显式给出时继承。
    返回 (record, issues)；issues 含 error 时记录仍返回供调用方
    统计漏提/错提，但不得当作已核有效要求。
    """
    raw = dict(raw or {})
    previous = dict(previous or {})
    issues: list[dict] = []
    ledger_map = _ledger_by_id(ledger or [])
    source_id = str(raw.get("source_id") or previous.get("source_id") or "").strip()
    source_entry = ledger_map.get(source_id) or {}
    source_version = str(
        raw.get("source_version") or source_entry.get("source_version")
        or raw.get("version") or previous.get("source_version") or ""
    ).strip()
    locator_raw = raw.get("locator") if isinstance(raw.get("locator"), dict) else {}
    locator: dict = dict(locator_raw)
    for key in ("page", "page_start", "page_end", "clause", "table", "sheet",
                "row", "col", "continued_from", "printed_page"):
        if key not in locator and raw.get(key) is not None:
            locator[key] = raw[key]
    if "continued_from" not in locator and raw.get("continued_from") is not None:
        locator["continued_from"] = raw["continued_from"]
    for key in ("page", "page_start", "page_end"):
        if key in locator:
            coerced = _coerce_page(locator[key])
            if coerced is None:
                issues.append(_issue("locator_page_invalid", "error",
                                     f"locator.{key} 必须是正整数: {locator[key]!r}"))
                locator.pop(key, None)
            else:
                locator[key] = coerced
    if "page" not in locator and "page_start" in locator:
        locator["page"] = locator["page_start"]

    excerpt = str(raw.get("excerpt") or raw.get("text") or previous.get("excerpt") or "").strip()
    text = str(raw.get("text") or excerpt or "").strip()
    klass = normalize_class(raw.get("class"), raw.get("category"))
    if not klass and previous.get("class"):
        klass = str(previous["class"])
    obligation = str(raw.get("obligation") or "").strip()
    if obligation not in OBLIGATIONS:
        obligation = normalize_obligation(
            obligation or None, text=text or excerpt, klass=klass
        )
    obj = str(raw.get("object") or raw.get("subject") or previous.get("object") or "").strip()
    if not obj:
        obj = str(raw.get("target_section") or raw.get("title") or raw.get("theme") or "").strip()
    scope = str(raw.get("scope") or previous.get("scope") or "").strip()
    exceptions_raw = raw.get("exceptions", previous.get("exceptions"))
    exceptions = _as_str_list(exceptions_raw)
    criterion_refs: list[str] = []
    for key in ("criterion_refs", "criterion_ids", "criteria_refs", "scoring_refs"):
        criterion_refs.extend(_as_str_list(raw.get(key)))
    criterion_refs.extend(_as_str_list(raw.get("criterion_id") or raw.get("criterion")))
    if not criterion_refs:
        criterion_refs = _as_str_list(previous.get("criterion_refs"))
    criterion_refs = list(dict.fromkeys(criterion_refs))

    # 分值：显式 score_value 优先，其次登记 max_score（旧 SCORE 记录）。
    if "score_value" in raw:
        score_value = raw.get("score_value")
    elif raw.get("max_score") is not None:
        score_value = raw.get("max_score")
    elif previous.get("score_value") is not None:
        score_value = previous.get("score_value")
    else:
        score_value = None
    if score_value is not None:
        if (isinstance(score_value, bool) or not isinstance(score_value, (int, float))
                or not math.isfinite(float(score_value)) or float(score_value) <= 0):
            issues.append(_issue("score_value_invalid", "error",
                                 f"score_value 必须是大于 0 的有限数: {score_value!r}"))
            score_value = None
    score_range = _normalize_range(
        raw.get("score_range") if "score_range" in raw else previous.get("score_range")
    )
    if score_value is None and score_range is None and previous.get("score_range"):
        score_range = _normalize_range(previous.get("score_range"))

    review_status = str(raw.get("review_status") or "").strip()
    if not is_known(review_status, REVIEW_STATUSES):
        review_status = str(previous.get("review_status") or "pending_review")
        if not is_known(review_status, REVIEW_STATUSES):
            review_status = "pending_review"
    if review_status == "verified" and not excerpt:
        review_status = "pending_review"

    chapters = _as_str_list(raw.get("chapters") or raw.get("chapter_ids"))
    chapter_title = str(raw.get("target_section") or raw.get("chapter_title") or "").strip()
    if chapter_title and chapter_title not in chapters:
        chapters = [chapter_title, *chapters]
    if not chapters:
        chapters = _as_str_list(previous.get("chapters"))

    req_id = str(raw.get("req_id") or "").strip()
    if not req_id:
        locator_key = "|".join(
            str(locator.get(k) or "")
            for k in ("clause", "table", "row", "col", "page")
        )
        req_id = stable_id("req", source_id, locator_key, _normalize(excerpt or text))

    mandatory_raw = raw.get("mandatory")
    if isinstance(mandatory_raw, bool):
        mandatory = mandatory_raw
    elif klass in _MANDATORY_CLASSES:
        mandatory = True
    else:
        mandatory = bool(previous.get("mandatory", False)) if previous else False

    record = {
        "req_id": req_id,
        "source_id": source_id,
        "source_version": source_version,
        "locator": locator,
        "excerpt": excerpt,
        "context": str(raw.get("context") or previous.get("context") or ""),
        "text": text,
        "class": klass,
        "obligation": obligation,
        "object": obj,
        "scope": scope,
        "exceptions": exceptions,
        "criterion_refs": criterion_refs,
        "review_status": review_status,
        "score_value": score_value,
        "score_range": score_range,
        "chapters": chapters,
        "target_section": chapter_title or (chapters[0] if chapters else ""),
        "mandatory": mandatory,
        "applicability": str(raw.get("applicability") or previous.get("applicability") or "applicable"),
        "evidence_ids": _as_str_list(raw.get("evidence_ids")) or _as_str_list(previous.get("evidence_ids")),
        "legacy_category": str(raw.get("category") or previous.get("legacy_category") or ""),
        "mutex_group": raw.get("mutex_group", previous.get("mutex_group")),
        "group_cap": raw.get("group_cap", previous.get("group_cap")),
        "supersedes": str(raw.get("supersedes") or previous.get("supersedes") or ""),
        "superseded_by": str(raw.get("superseded_by") or ""),
        "deleted_by_addendum": str(raw.get("deleted_by_addendum") or ""),
        "effective": True,
    }
    issues.extend(validate_effective_requirement(record, page_texts=page_texts))
    # 同一问题去重（归一阶段与校验阶段可能重复产生页码类问题）
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for item in issues:
        key = (item["code"], item["message"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return record, unique


def validate_effective_requirement(
    record: dict, *, page_texts: dict[int, str] | None = None
) -> list[dict]:
    """契约校验：必填字段、分类/义务字典、定位、摘录、评分联动与分值区间。"""
    issues: list[dict] = []
    req_id = str(record.get("req_id") or "")

    def err(code: str, message: str) -> None:
        issues.append(_issue(code, "error", message, req_id))

    def warn(code: str, message: str) -> None:
        issues.append(_issue(code, "warning", message, req_id))

    for field in ("req_id", "source_id", "source_version", "locator", "excerpt",
                  "class", "obligation", "object", "scope", "exceptions",
                  "criterion_refs", "review_status"):
        if field not in record:
            err("effective_field_missing", f"有效要求缺少契约必填字段: {field}")
    klass = str(record.get("class") or "")
    if klass not in REQUIREMENT_CLASSES:
        err("class_invalid", f"class 不在 contracts.REQUIREMENT_CLASSES 内: {klass!r}")
    obligation = str(record.get("obligation") or "")
    if obligation not in OBLIGATIONS:
        err("obligation_invalid", f"obligation 不在 contracts.OBLIGATIONS 内: {obligation!r}")
    review_status = str(record.get("review_status") or "")
    if not is_known(review_status, REVIEW_STATUSES):
        err("review_status_invalid",
            f"review_status 不在 contracts.REVIEW_STATUSES 内: {review_status!r}")
    if not str(record.get("object") or "").strip():
        warn("object_empty", "object 为空：旧登记派生对象待人工核对")
    if not str(record.get("scope") or "").strip():
        warn("scope_empty", "scope 为空：适用范围待人工核对")

    locator = record.get("locator") if isinstance(record.get("locator"), dict) else {}
    page = _coerce_page(locator.get("page"))
    has_table_coord = bool(
        (locator.get("table") or locator.get("sheet"))
        and locator.get("row") is not None
    )
    if page is None and not has_table_coord:
        err("locator_missing", "locator 至少须含 page 或 table/sheet+row 之一")
    if "page" in locator and page is None:
        err("locator_page_invalid", f"locator.page 必须是正整数: {locator.get('page')!r}")
    page_start = _coerce_page(locator.get("page_start"))
    page_end = _coerce_page(locator.get("page_end"))
    if page_start and page_end and page_end < page_start:
        err("locator_page_range_invalid", "locator 页码区间终点小于起点")

    excerpt = str(record.get("excerpt") or "")
    if not excerpt.strip():
        err("excerpt_missing", "缺少原文摘录 excerpt，不能追溯")
    elif len(_normalize(excerpt)) < MIN_EXCERPT_CHARS:
        err("excerpt_too_short",
            f"原文摘录少于 {MIN_EXCERPT_CHARS} 个有效字符，不能作为证据")

    if page_texts and excerpt.strip() and len(_normalize(excerpt)) >= MIN_EXCERPT_CHARS:
        from .candidates import _excerpt_in
        if page is not None and page in page_texts:
            haystack = page_texts.get(page, "")
            if haystack.strip() and not _excerpt_in(haystack, excerpt):
                elsewhere = any(
                    _excerpt_in(text, excerpt)
                    for p, text in sorted(page_texts.items()) if p != page
                )
                if elsewhere:
                    err("page_mismatch", f"摘录存在但不在声明页第 {page} 页")
                else:
                    err("excerpt_not_found", f"摘录未在来源原文中找到（声明页 {page}）")
        elif page is None:
            haystack = "\n".join(page_texts[k] for k in sorted(page_texts))
            if haystack.strip() and not _excerpt_in(haystack, excerpt):
                err("excerpt_not_found", "摘录未在来源原文中找到")

    score_value = record.get("score_value")
    score_range = record.get("score_range")
    if score_value is not None:
        if (isinstance(score_value, bool) or not isinstance(score_value, (int, float))
                or not math.isfinite(float(score_value)) or float(score_value) <= 0):
            err("score_value_invalid", f"score_value 必须是大于 0 的有限数: {score_value!r}")
    if klass == "scoring":
        if not record.get("criterion_refs"):
            err("scoring_missing_criterion_refs",
                "class=scoring 时 criterion_refs 必须非空")
        if score_value is None:
            if not isinstance(score_range, dict):
                err("scoring_unverified_without_range",
                    "分值未核时 score_value 须留空并保留 score_range 区间")
            elif score_range.get("high") is None:
                warn("score_range_open", "score_range 上界未核（high 为空），按待核区间处理")
    if isinstance(score_range, dict):
        low, high = score_range.get("low"), score_range.get("high")
        for name, val in (("low", low), ("high", high)):
            if val is not None and (
                isinstance(val, bool) or not isinstance(val, (int, float))
                or not math.isfinite(float(val)) or float(val) < 0
            ):
                err("score_range_invalid", f"score_range.{name} 无效: {val!r}")
        if low is not None and high is not None and float(high) < float(low):
            err("score_range_invalid", "score_range 上界小于下界")
        if (score_value is not None and isinstance(score_value, (int, float))
                and low is not None and high is not None
                and not (float(low) <= float(score_value) <= float(high))):
            err("score_out_of_range", "score_value 不在 score_range 内")
    return issues


def build_effective_requirements(
    candidates: list[dict] | None = None,
    *,
    sources: list[dict] | None = None,
    index_sources: dict[str, dict] | None = None,
    page_texts_by_source: dict[str, dict[int, str]] | None = None,
    rows: list[dict] | None = None,
) -> dict:
    """由候选 + 评分表结构行构建有效要求集合（纯函数，无文件 I/O）。

    candidates 可含新契约字段或旧登记字段；rows 为
    scoring_table.map_scoring_table 产出的结构行（跨页保留续表）。
    """
    ledger = register_input_sources(sources or [], index_sources, page_texts_by_source)
    records: list[dict] = []
    all_issues: list[dict] = []
    for raw in candidates or []:
        sid = str((raw or {}).get("source_id") or "")
        texts = (page_texts_by_source or {}).get(sid)
        record, issues = normalize_candidate(raw, ledger=ledger, page_texts=texts)
        records.append(record)
        all_issues.extend(issues)
    tables: list[dict] = []
    if rows:
        row_records, tables, row_issues = build_from_scoring_rows(rows, ledger=ledger)
        records.extend(row_records)
        all_issues.extend(row_issues)
    return {
        "sources": ledger,
        "requirements": records,
        "tables": tables,
        "issues": all_issues,
        "stats": _requirement_stats(records),
    }


def _requirement_stats(records: list[dict]) -> dict:
    by_class = {name: 0 for name in REQUIREMENT_CLASSES}
    for rec in records:
        if rec.get("class") in by_class:
            by_class[rec["class"]] += 1
    return {
        "total": len(records),
        "by_class": by_class,
        "scoring_unverified": sum(
            1 for r in records
            if r.get("class") == "scoring" and r.get("score_value") is None
        ),
        "separate": by_class.get("separate", 0),
    }


def build_from_scoring_rows(
    rows: list[dict], *, ledger: list[dict] | None = None
) -> tuple[list[dict], list[dict], list[dict]]:
    """评分表结构行 → scoring 有效要求；同逻辑表跨页保留 continued_from。"""
    ledger_map = _ledger_by_id(ledger or [])
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in rows or []:
        key = str(row.get("logical_table_id") or row.get("table_id") or "table")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)
    records: list[dict] = []
    tables: list[dict] = []
    all_issues: list[dict] = []
    for key in order:
        members = sorted(
            groups[key],
            key=lambda r: (
                r.get("page") if isinstance(r.get("page"), int) else 0,
                r.get("row_index") if isinstance(r.get("row_index"), int) else 0,
            ),
        )
        pages = sorted({r["page"] for r in members if isinstance(r.get("page"), int)})
        first_page = pages[0] if pages else None
        tables.append({
            "logical_table_id": key,
            "pages": pages,
            "continued": len(pages) > 1,
            "row_count": len(members),
        })
        for row in members:
            source_id = str(row.get("source_id") or "")
            criterion_text = str(row.get("criterion_text") or "").strip()
            row_index = row.get("row_index")
            criterion_id = str(row.get("criterion_id") or "").strip() or stable_id(
                "crit", key, str(row_index), criterion_text
            )
            page = row.get("page") if isinstance(row.get("page"), int) else None
            continued_from = None
            if page is not None and first_page is not None and page > first_page:
                continued_from = f"{key}@p{first_page}"
            elif row.get("continued_from"):
                continued_from = str(row["continued_from"])
            locator: dict = {"table": key, "row": row_index}
            if page is not None:
                locator["page"] = page
            if continued_from:
                locator["continued_from"] = continued_from
            score_value = row.get("score_value")
            raw_candidate = {
                "req_id": str(row.get("req_id") or "").strip() or stable_id(
                    "req", source_id, key, str(row_index), criterion_text
                ),
                "source_id": source_id,
                "source_version": (ledger_map.get(source_id) or {}).get("source_version", ""),
                "locator": locator,
                "excerpt": criterion_text,
                "context": str(row.get("rule_text") or ""),
                "text": criterion_text,
                "class": "scoring",
                "obligation": row.get("obligation") or "must",
                "object": criterion_text,
                "scope": str(row.get("rule_text") or "评分表").strip(),
                "exceptions": [],
                "criterion_refs": [criterion_id],
                "review_status": "pending_review",
                "score_value": score_value,
                "score_range": None if score_value is not None else {"low": 0, "high": None},
                "chapters": _as_str_list(row.get("chapters")),
                "target_section": str(row.get("target_section") or ""),
                "evidence_ids": _as_str_list(row.get("evidence_ids")),
            }
            record, issues = normalize_candidate(raw_candidate, ledger=ledger)
            records.append(record)
            all_issues.extend(issues)
    return records, tables, all_issues


def criterion_requirement_index(records: list[dict]) -> dict[str, list[str]]:
    """criterion → req_id 列表（一分多章/多要求同指一评分项在此汇合）。"""
    index: dict[str, list[str]] = {}
    for rec in records or []:
        for cid in rec.get("criterion_refs") or []:
            index.setdefault(str(cid), [])
            if rec.get("req_id") not in index[str(cid)]:
                index[str(cid)].append(str(rec.get("req_id")))
    return index


def compare_with_gold(records: list[dict], gold: list[dict]) -> dict:
    """候选集合与手工金标准比对：漏提（missing）、错提（extra）、页码错误。

    匹配键优先 (source_id, clause)，其次 (source_id, table, row)，
    均无时按摘录归一文本；同一键多条按出现顺序配对，重复计错提。
    页码错误指键匹配但声明页与金标准页不一致（摘录在别页情形由
    validate 的 page_mismatch 在构建期报告，两处口径一致）。
    """
    def key_of(item: dict, *, is_gold: bool) -> tuple:
        locator = item.get("locator") if isinstance(item.get("locator"), dict) else {}
        if is_gold and not locator:
            locator = {
                k: item[k] for k in ("clause", "table", "sheet", "row", "page")
                if item.get(k) is not None
            }
        sid = str(item.get("source_id") or "")
        if str(locator.get("clause") or "").strip():
            return (sid, "clause", str(locator["clause"]).strip())
        if str(locator.get("table") or locator.get("sheet") or "").strip():
            return (sid, "table",
                    str(locator.get("table") or locator.get("sheet")).strip(),
                    str(locator.get("row") or ""))
        excerpt = str(item.get("excerpt") or item.get("text") or "")
        return (sid, "excerpt", _normalize(excerpt))

    def page_of(item: dict):
        locator = item.get("locator") if isinstance(item.get("locator"), dict) else {}
        page = locator.get("page", item.get("page"))
        coerced = _coerce_page(page)
        return coerced

    def gid_of(item: dict, idx: int) -> str:
        return str(item.get("gold_id") or item.get("req_id") or item.get("id") or f"gold-{idx}")

    gold_items = list(gold or [])
    record_items = list(records or [])
    pools: dict[tuple, list[int]] = {}
    for idx, rec in enumerate(record_items):
        pools.setdefault(key_of(rec, is_gold=False), []).append(idx)
    used: set[int] = set()
    missing: list[str] = []
    page_errors: list[str] = []
    excerpt_errors: list[str] = []
    mandatory_missing: list[str] = []
    matched = 0
    for gidx, gold_item in enumerate(gold_items):
        gid = gid_of(gold_item, gidx)
        key = key_of(gold_item, is_gold=True)
        pool = pools.get(key) or []
        pick = next((i for i in pool if i not in used), None)
        if pick is None:
            missing.append(gid)
            if str(gold_item.get("class") or "") in _MANDATORY_CLASSES or \
                    str(gold_item.get("category") or "").upper() in ("MAND", "DISQ"):
                mandatory_missing.append(gid)
            continue
        used.add(pick)
        matched += 1
        rec = record_items[pick]
        if page_of(gold_item) is not None and page_of(rec) != page_of(gold_item):
            page_errors.append(gid)
        gold_excerpt = _normalize(str(gold_item.get("excerpt") or gold_item.get("text") or ""))
        rec_excerpt = _normalize(str(rec.get("excerpt") or rec.get("text") or ""))
        if gold_excerpt and rec_excerpt and gold_excerpt not in rec_excerpt \
                and rec_excerpt not in gold_excerpt:
            excerpt_errors.append(gid)
    extra = [
        str(rec.get("req_id") or f"candidate-{idx}")
        for idx, rec in enumerate(record_items) if idx not in used
    ]
    total_gold = len(gold_items)
    return {
        "total_gold": total_gold,
        "total_candidates": len(record_items),
        "matched": matched,
        "missing_ids": missing,
        "extra_ids": extra,
        "page_error_ids": page_errors,
        "excerpt_error_ids": excerpt_errors,
        "mandatory_missing_ids": mandatory_missing,
        "missing_count": len(missing),
        "extra_count": len(extra),
        "page_error_count": len(page_errors),
        "missing_rate": (len(missing) / total_gold) if total_gold else None,
        "page_error_rate": (len(page_errors) / total_gold) if total_gold else None,
    }


# ---------------------------------------------------------------------------
# 纯内存补遗重放：顺序、冻结、幂等、回滚（语义校验由 apply_addendums 上游完成）
# ---------------------------------------------------------------------------

def _entry_new_values(entry: dict, old: dict) -> dict:
    """提取条目新版字段；未给出字段从旧记录继承（改一项不丢其余字段）。"""
    new: dict = {}
    new["text"] = entry.get("new_text") or entry.get("text") or old.get("text") or ""
    for src_key, dst_key in (
        ("new_class", "class"), ("class", "class"),
        ("new_obligation", "obligation"), ("obligation", "obligation"),
        ("object", "object"), ("scope", "scope"),
        ("target_section", "target_section"),
    ):
        if entry.get(src_key):
            new[dst_key] = entry[src_key]
    if "exceptions" in entry:
        new["exceptions"] = _as_str_list(entry.get("exceptions"))
    refs: list[str] = []
    for key in ("criterion_refs", "new_criterion_refs", "criterion_ids"):
        refs.extend(_as_str_list(entry.get(key)))
    if entry.get("criterion_id") or entry.get("new_criterion_id"):
        refs.append(str(entry.get("new_criterion_id") or entry.get("criterion_id")))
    if "new_criterion_refs" in entry or "criterion_refs" in entry or refs:
        new["criterion_refs"] = list(dict.fromkeys(refs))
    if "new_score_value" in entry:
        new["score_value"] = entry.get("new_score_value")
    elif "score_value" in entry:
        new["score_value"] = entry.get("score_value")
    elif entry.get("max_score") is not None:
        new["score_value"] = entry.get("max_score")
    if "new_score_range" in entry or "score_range" in entry:
        new["score_range"] = copy.deepcopy(
            entry.get("new_score_range", entry.get("score_range"))
        )
    if entry.get("new_mutex_group") is not None or "mutex_group" in entry:
        new["mutex_group"] = entry.get("new_mutex_group", entry.get("mutex_group"))
    if entry.get("new_group_cap") is not None or "group_cap" in entry:
        new["group_cap"] = entry.get("new_group_cap", entry.get("group_cap"))
    if entry.get("locator"):
        new["locator"] = copy.deepcopy(entry["locator"])
    if entry.get("excerpt"):
        new["excerpt"] = entry["excerpt"]
    if entry.get("source_id"):
        new["source_id"] = entry["source_id"]
    if entry.get("source_version"):
        new["source_version"] = entry["source_version"]
    return new


def _check_batch_order(batches: list[dict]) -> list[tuple[str, int]]:
    """显式顺序门：每批须有整数 sequence 且严格递增，缺失/重复/乱序阻断。"""
    if not batches:
        raise EffectiveError("order_unknown", "补遗批次为空，顺序不可证明")
    order: list[tuple[str, int]] = []
    seen_ids: set[str] = set()
    prev_seq: int | None = None
    for batch in batches:
        batch_id = str(batch.get("batch_id") or batch.get("id") or batch.get("batch") or "").strip()
        seq = batch.get("sequence", batch.get("order"))
        if not batch_id:
            raise EffectiveError("order_unknown", "补遗批次缺少 batch_id，顺序不可证明")
        if batch_id in seen_ids:
            raise EffectiveError("order_unknown", f"补遗批次重复: {batch_id}")
        seen_ids.add(batch_id)
        if isinstance(seq, bool) or not isinstance(seq, int):
            raise EffectiveError(
                "order_unknown",
                f"补遗批次 {batch_id} 缺少显式 sequence（整数），执行顺序不可证明，阻断重放",
            )
        if prev_seq is not None and seq <= prev_seq:
            raise EffectiveError(
                "order_unknown",
                f"补遗批次顺序与 sequence 不一致: {batch_id} seq={seq} 前序={prev_seq}，阻断重放",
            )
        prev_seq = seq
        order.append((batch_id, seq))
    return order


def prepare_diff_in_memory(state: dict, batches: list[dict]) -> dict:
    """由已校验条目准备差异：冻结被触及旧项，输出待审 diff（不改 state）。

    state 形如 {requirements:[...], applied_batches:[...]}。条目须为
    上游校验通过的形状（action/target/new_text/max_score 等），本函数
    只做顺序与结构应用，不重写 addendum 的摘录/页码语义校验。
    已应用批次（applied_batches 含 batch_id）按条目幂等跳过。
    """
    order = _check_batch_order(list(batches or []))
    requirements = copy.deepcopy((state or {}).get("requirements") or [])
    applied = list((state or {}).get("applied_batches") or [])
    by_id = {str(r.get("req_id")): r for r in requirements}
    planned_ids: set[str] = set()
    diff_entries: list[dict] = []
    skipped_batches: list[str] = []
    batch_summaries: list[dict] = []
    for batch in batches:
        batch_id = str(batch.get("batch_id") or batch.get("id") or batch.get("batch"))
        seq = int(batch.get("sequence", batch.get("order")))
        entries = batch.get("entries") or batch.get("addendums") or batch.get("items") or []
        already = batch_id in applied
        batch_summaries.append({
            "batch_id": batch_id, "sequence": seq, "already_applied": already,
            "entry_count": len(entries),
        })
        if already:
            skipped_batches.append(batch_id)
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                raise EffectiveError("entry_invalid", f"补遗条目必须是对象: {batch_id}")
            action = str(entry.get("action") or "").strip().lower()
            if action not in ("replace", "add", "delete"):
                raise EffectiveError("action_invalid", f"补遗动作无效: {action!r}")
            target_id = str(
                entry.get("target_req_id") or entry.get("base_requirement_id")
                or entry.get("supersedes") or ""
            ).strip()
            old = by_id.get(target_id) or {}
            if action in ("replace", "delete"):
                if not target_id:
                    raise EffectiveError("target_missing", f"{action} 必须指定目标要求")
                if target_id not in by_id and target_id not in planned_ids:
                    raise EffectiveError("target_unknown", f"目标要求不存在: {target_id}")
            if action in ("replace", "add"):
                new_text = str(entry.get("new_text") or entry.get("text") or "").strip()
                if not new_text:
                    raise EffectiveError("new_text_missing", f"{action} 必须提供 new_text")
            new_values = _entry_new_values(entry, old) if action != "delete" else {}
            if action != "delete" and new_values.get("score_value") is not None:
                sv = new_values["score_value"]
                if (isinstance(sv, bool) or not isinstance(sv, (int, float))
                        or not math.isfinite(float(sv)) or float(sv) <= 0):
                    raise EffectiveError("score_value_invalid",
                                         f"新分值必须是大于 0 的有限数: {sv!r}")
            new_req_id = str(entry.get("new_req_id") or "").strip()
            if action in ("replace", "add") and not new_req_id:
                new_req_id = stable_id(
                    "req", str(entry.get("source_id") or old.get("source_id") or ""),
                    action, target_id,
                    str(new_values.get("text") or ""),
                    str(entry.get("excerpt") or ""),
                )
            if new_req_id:
                planned_ids.add(new_req_id)
            criterion_ids = new_values.get("criterion_refs") or _as_str_list(old.get("criterion_refs"))
            diff_entries.append({
                "batch_id": batch_id,
                "sequence": seq,
                "action": action,
                "target_req_id": target_id,
                "new_req_id": new_req_id if action != "delete" else "",
                "source_id": str(entry.get("source_id") or old.get("source_id") or ""),
                "excerpt": str(entry.get("excerpt") or old.get("excerpt") or ""),
                "locator": copy.deepcopy(entry.get("locator") or old.get("locator") or {}),
                "criterion_ids": list(criterion_ids),
                "old": {
                    depth_key: copy.deepcopy(old.get(depth_key))
                    for depth_key in ("req_id", "text", "class", "score_value",
                                      "score_range", "criterion_refs", "mutex_group",
                                      "group_cap", "object", "scope")
                } if old else {},
                "new": copy.deepcopy(new_values) if action != "delete" else None,
                "review_status": "pending_review",
            })
    touched = {e["target_req_id"] for e in diff_entries if e["target_req_id"]}
    touched_criteria = {cid for e in diff_entries for cid in e["criterion_ids"]}
    frozen: list[dict] = []
    effective_after: list[dict] = []
    for rec in requirements:
        rec_copy = copy.deepcopy(rec)
        linked = set(rec_copy.get("criterion_refs") or [])
        if rec_copy.get("req_id") in touched or linked & touched_criteria:
            rec_copy["frozen"] = True
            rec_copy["effective"] = False
            frozen.append(copy.deepcopy(rec_copy))
            effective_after.append(rec_copy)
        else:
            effective_after.append(rec_copy)
    diff_id = stable_id(
        "diff",
        "|".join(f"{bid}@{seq}" for bid, seq in order),
        "|".join(sorted(touched)),
    )
    return {
        "frozen": frozen,
        "effective_after_freeze": effective_after,
        "diff": {
            "diff_id": diff_id,
            "status": "pending_review",
            "batches": batch_summaries,
            "entries": diff_entries,
            "order": [{"batch_id": b, "sequence": s} for b, s in order],
            "already_applied_batches": skipped_batches,
        },
        "rollback": {
            "requirements": copy.deepcopy(requirements),
            "applied_batches": list(applied),
            "restored": False,
        },
        "order": [{"batch_id": b, "sequence": s} for b, s in order],
    }


def apply_diff_in_memory(state: dict, prepared: dict, *, approved: bool = True) -> dict:
    """应用已备差异；approved=False 时恢复旧快照（回滚），不改分。

    返回契约四组 {frozen, effective, diff, rollback} 并附 state。
    核准后旧项进 frozen 历史（effective=False），新项进 effective；
    删除项保留历史但 effective=False，不参与新分母。
    """
    diff = copy.deepcopy((prepared or {}).get("diff") or {})
    rollback_snapshot = copy.deepcopy((prepared or {}).get("rollback") or {})
    base_requirements: list[dict] = rollback_snapshot.get("requirements") or copy.deepcopy(
        (state or {}).get("requirements") or []
    )
    base_applied: list[str] = list(rollback_snapshot.get("applied_batches") or (state or {}).get("applied_batches") or [])
    if not approved:
        diff["status"] = "rejected"
        restored = {
            "requirements": copy.deepcopy(base_requirements),
            "applied_batches": list(base_applied),
        }
        return {
            "frozen": copy.deepcopy(prepared.get("frozen") or []),
            "effective": copy.deepcopy(base_requirements),
            "diff": diff,
            "rollback": {**rollback_snapshot, "restored": True, "requirements": copy.deepcopy(base_requirements)},
            "state": restored,
            "applied": False,
        }
    entries = diff.get("entries") or []
    already_batches = list(diff.get("already_applied_batches") or [])
    all_batch_ids = [b["batch_id"] for b in diff.get("batches") or []]
    by_id = {str(r.get("req_id")): copy.deepcopy(r) for r in base_requirements}
    order_ids: list[str] = []
    for rec in base_requirements:
        if str(rec.get("req_id")) not in order_ids:
            order_ids.append(str(rec.get("req_id")))
    for entry in entries:
        action = entry.get("action")
        target_id = str(entry.get("target_req_id") or "")
        if action == "delete":
            target = by_id.get(target_id)
            if target is not None:
                target["effective"] = False
                target["deleted"] = True
                target["deleted_by_addendum"] = str(entry.get("batch_id") or "")
                by_id[target_id] = target
            continue
        old = by_id.get(target_id) or {}
        new_values = entry.get("new") or {}
        record = copy.deepcopy(old)
        record.update(copy.deepcopy(new_values))
        if entry.get("locator"):
            record["locator"] = copy.deepcopy(entry["locator"])
        if entry.get("excerpt"):
            record["excerpt"] = entry["excerpt"]
        if entry.get("source_id"):
            record["source_id"] = entry["source_id"]
        record["req_id"] = str(entry.get("new_req_id") or record.get("req_id") or "")
        record["effective"] = True
        record.pop("frozen", None)
        record.pop("deleted", None)
        record.pop("deleted_by_addendum", None)
        if action == "replace" and target_id:
            record["supersedes"] = target_id
            if target_id in by_id:
                by_id[target_id] = {**by_id[target_id], "effective": False,
                                     "superseded_by": record["req_id"]}
        else:
            record.pop("supersedes", None)
            record.pop("superseded_by", None)
        if "class" not in new_values and old.get("class"):
            record["class"] = old["class"]
        if not record.get("criterion_refs") and old.get("criterion_refs"):
            record["criterion_refs"] = copy.deepcopy(old["criterion_refs"])
        by_id[record["req_id"]] = record
        if record["req_id"] not in order_ids:
            order_ids.append(record["req_id"])
    new_requirements = [by_id[rid] for rid in order_ids if rid in by_id]
    applied = list(base_applied)
    for bid in all_batch_ids:
        if bid not in applied:
            applied.append(bid)
    diff["status"] = "verified"
    is_replay = not entries and bool(all_batch_ids) and set(all_batch_ids) <= set(base_applied) | set(already_batches)
    return {
        "frozen": copy.deepcopy(prepared.get("frozen") or []),
        "effective": new_requirements,
        "diff": diff,
        "rollback": {**rollback_snapshot, "restored": False,
                     "requirements": copy.deepcopy(base_requirements)},
        "state": {"requirements": new_requirements, "applied_batches": applied},
        "applied": not is_replay,
        "already_applied": is_replay,
    }


# ---------------------------------------------------------------------------
# 项目级：有效要求报告、补遗两阶段重放（复用 addendum.apply_addendums）
# ---------------------------------------------------------------------------

def _registry_list(root: Path, filename: str, schema: str, required: bool = False) -> list[dict]:
    try:
        return load_registry_data(root / "data" / filename, schema, required=required)["items"]
    except RegistryError as exc:
        raise EffectiveError(exc.code, str(exc), exc.details) from exc


def _project_page_texts(root: Path, sources: list[dict]) -> tuple[dict[str, dict], dict[str, dict[int, str]]]:
    try:
        index = _load_index(root)
    except Exception as exc:
        raise EffectiveError(getattr(exc, "code", "index_invalid"), str(exc)) from exc
    index_sources = {
        str(s.get("source_id")): s for s in (index or {}).get("sources", [])
        if isinstance(s, dict) and s.get("source_id")
    }
    by_source: dict[str, dict[int, str]] = {}
    for src in sources:
        sid = str(src.get("source_id") or "")
        entry = index_sources.get(sid)
        if entry:
            by_source[sid] = _read_page_texts(root, entry)
    return index_sources, by_source


def _load_pending(root: Path) -> dict | None:
    path = root / PENDING_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EffectiveError("pending_invalid", f"待审差异解析失败: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("diff"), dict):
        raise EffectiveError("pending_invalid", "待审差异结构无效")
    return data


def _previous_effective_map(root: Path) -> dict[str, dict]:
    path = root / EFFECTIVE_REL
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    result: dict[str, dict] = {}
    for key in ("requirements", "history", "frozen"):
        for rec in (data.get(key) or []):
            if isinstance(rec, dict) and rec.get("req_id"):
                result.setdefault(str(rec["req_id"]), rec)
    return result


def build_effective_report_from_project(
    project_dir: Path, *, write: bool = True, _lock: ProjectLock | None = None,
) -> dict:
    """由 data/requirements.json 登记重建有效要求报告（链尾有效、删除留史）。

    替代链双向引用由 matrix._active_requirements 校验（与响应矩阵同一
    口径）；补遗未核准的 pending diff 触及项标 frozen 且不进入
    requirements 有效组。旧登记缺契约字段时按映射/继承补齐并记
    pending_review，不在本层静默冒充已核。
    """
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "effective-requirements", _lock):
        state = load_state(root)
        sources = _registry_list(root, "sources.json", "source", required=True)
        requirements_raw = _registry_list(root, "requirements.json", "requirement")
        index_sources, texts_by_source = _project_page_texts(root, sources)
        ledger = register_input_sources(sources, index_sources, texts_by_source)
        previous_map = _previous_effective_map(root)
        pending = _load_pending(root)
        try:
            active = _active_requirements(requirements_raw)
        except MatrixError as exc:
            raise EffectiveError(exc.code, str(exc), exc.details) from exc
        active_ids = {str(r.get("req_id")) for r in active}
        pending_diff = (pending or {}).get("diff") if pending else None
        pending_entries = (pending_diff or {}).get("entries") or []
        pending_targets = {str(e.get("target_req_id") or "") for e in pending_entries}
        pending_criteria = {
            str(c) for e in pending_entries for c in (e.get("criterion_ids") or [])
        }
        records: list[dict] = []
        all_issues: list[dict] = []
        for raw in sorted(requirements_raw, key=lambda r: str(r.get("req_id") or "")):
            rid = str(raw.get("req_id") or "")
            previous = previous_map.get(rid) or {}
            record, issues = normalize_candidate(
                dict(raw),
                ledger=ledger,
                page_texts=texts_by_source.get(str(raw.get("source_id") or "")),
                previous=previous,
            )
            is_deleted = bool(record.get("deleted_by_addendum")) or raw.get("status") == "missing_source"
            rec = copy.deepcopy(record)
            rec["deleted"] = is_deleted
            rec["legacy_status"] = str(raw.get("status") or "")
            is_leaf = rid in active_ids or not raw.get("superseded_by")
            touched = rid in pending_targets or bool(
                set(rec.get("criterion_refs") or []) & pending_criteria
            )
            if pending_diff and touched and is_leaf and not is_deleted:
                rec["frozen"] = True
                rec["effective"] = False
            elif is_leaf and not is_deleted:
                rec["effective"] = True
            else:
                rec["effective"] = False
            records.append(rec)
            all_issues.extend(issues)
        effective_records = [r for r in records if r.get("effective")]
        frozen_records = [r for r in records if r.get("frozen")]
        history_records = [
            r for r in records
            if not r.get("effective") and not r.get("frozen")
        ]
        stats = _requirement_stats(effective_records)
        stats.update({
            "sources_total": len(ledger),
            "requirements_total": len(records),
            "effective": len(effective_records),
            "frozen": len(frozen_records),
            "history": len(history_records),
            "deleted": sum(1 for r in records if r.get("deleted")),
            "superseded": sum(1 for r in records if r.get("superseded_by")),
        })
        report = {
            "format": "tenderblueprint-effective-requirements",
            "format_version": FORMAT_VERSIONS["effective_requirements"],
            "project_id": str(state.get("project_id") or ""),
            "generated_at": utc_now(),
            "sources": ledger,
            "requirements": effective_records,
            "frozen": frozen_records,
            "history": history_records,
            "pending_diff": pending_diff,
            "issues": all_issues,
            "stats": stats,
            "criterion_index": criterion_requirement_index(records),
        }
        if write:
            atomic_write_json(root / EFFECTIVE_REL, copy.deepcopy(report))
        return report


def _read_batch_header(path: Path) -> tuple[str, int, str]:
    try:
        raw = path.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
    except OSError as exc:
        raise EffectiveError("addendum_unreadable", "补遗文件缺失或无法读取") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EffectiveError("addendum_unreadable", f"补遗文件解析失败: {exc}") from exc
    if not isinstance(doc, dict):
        raise EffectiveError("order_unknown", "补遗批次须为含 sequence/batch 的对象，顺序不可证明")
    batch_id = str(doc.get("batch") or doc.get("batch_id") or path.stem).strip()
    seq = doc.get("sequence", doc.get("order"))
    return batch_id, seq, hashlib.sha256(raw).hexdigest()


def _json_digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _pending_id(prepared: dict) -> str:
    # 摘要覆盖整个待审对象，包含冻结项、回退快照、顺序、文件位置和校验选项。
    diff = dict(prepared["diff"])
    diff.pop("diff_id", None)
    return "diff-" + _json_digest({**prepared, "diff": diff})


_REGISTRIES = (
    "data/requirements.json", "data/evidence.json", "data/conflicts.json",
    "data/criteria.json", "data/scoring_rules.json",
)


def _baseline_digest(root: Path) -> str:
    """绑定补遗校验和评分依赖的登记、原件及提取文本，缺件也区分于空文件。"""
    relatives = {*_REGISTRIES, "data/sources.json", "analysis/index.json"}
    for source in _registry_list(root, "sources.json", "source", required=True):
        if source.get("path"):
            relatives.add(str(source["path"]))
    for source in (_load_index(root) or {}).get("sources", []):
        for entry in source.get("pages") or []:
            if entry.get("text_path"):
                relatives.add(str(entry["text_path"]))
    hashes: dict[str, str | None] = {}
    for rel in sorted(relatives):
        path = safe_project_path(root, rel)
        if path.is_file():
            with path.open("rb") as stream:
                hashes[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            hashes[rel] = None
    return _json_digest({"project_id": load_state(root)["project_id"], "files": hashes})


def _snapshot_digest(report: dict) -> str:
    """允许待审期间刷新报告的时间和冻结标记，核对所有实际要求及其继承字段。"""
    records = {
        row["req_id"]: {k: v for k, v in row.items() if k not in ("effective", "frozen")}
        for key in ("requirements", "history", "frozen")
        for row in report.get(key) or []
    }
    return _json_digest(records)


def prepare_addendum_replay(
    project_dir: Path,
    batch_paths: list[Path] | tuple[Path, ...] | Path,
    *,
    allow_needs_check: bool = False,
) -> dict:
    """两阶段重放第一阶段：校验 + 冻结旧项 + 输出待审差异（不提交登记）。

    逐批以 commit=False 调用 apply_addendums 复用其校验；任一批被拒
    整备失败且登记不变。顺序门要求每批文件顶层显式 sequence 且按
    序列递增给出，缺失/乱序直接阻断（order_unknown）。链式补遗
    （后批目标为前批新版 req_id）须逐轮 prepare→approve，本函数
    一次可备多批相互独立的目标。prepared 写入
    analysis/effective-diff-pending.json 供核准/驳回消费。
    """
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="effective-prepare") as lock:
        return _prepare_locked(lock, batch_paths, allow_needs_check)


def _prepare_locked(
    lock: ProjectLock, batch_paths: list[Path] | tuple[Path, ...] | Path, allow_needs_check: bool,
) -> dict:
    root = lock.root
    existing_pending = _load_pending(root)
    if isinstance(existing_pending, dict):
        raise EffectiveError(
            "pending_exists",
            "已有待审差异，先核准或驳回后再备妥新批次",
            {"diff_id": (existing_pending.get("diff") or {}).get("diff_id")},
        )
    paths = [Path(batch_paths)] if isinstance(batch_paths, (str, Path)) else list(batch_paths or [])
    if not paths:
        raise EffectiveError("order_unknown", "未给出补遗批次文件，顺序不可证明")
    headers: list[dict] = []
    for path in paths:
        resolved = Path(path).expanduser().resolve()
        batch_id, seq, digest = _read_batch_header(resolved)
        headers.append({"batch_id": batch_id, "sequence": seq, "file": str(resolved), "sha256": digest})
    # 顺序门（复用纯函数口径）：缺失/重复/非递增一律阻断，不提交任何一批
    _check_batch_order([
        {"batch_id": h["batch_id"], "sequence": h["sequence"]} for h in headers
    ])

    baseline = _baseline_digest(root)
    batch_reports: list[dict] = []
    for header in headers:
        try:
            report = _apply_addendums(
                root, Path(header["file"]), commit=False, allow_needs_check=allow_needs_check,
                expected_sha256=header["sha256"], _lock=lock,
            )
        except AddendumError as exc:
            raise EffectiveError(
                "replay_validation_failed",
                f"补遗批次 {header['batch_id']} 校验失败，未冻结生效: {exc}",
                {"code": exc.code, "batch_id": header["batch_id"]},
            ) from exc
        rejected = [e for e in report.get("entries") or [] if e.get("status") == "rejected"]
        if rejected:
            raise EffectiveError(
                "replay_validation_failed",
                f"补遗批次 {header['batch_id']} 含 {len(rejected)} 项被拒条目，未提交登记",
                {"batch_id": header["batch_id"],
                 "issues": [i for e in rejected for i in e.get("issues") or []]},
            )
        needs_check = [
            e for e in report.get("entries") or [] if e.get("status") == "needs_check"
        ]
        if needs_check and not allow_needs_check:
            raise EffectiveError(
                "replay_needs_check",
                f"补遗批次 {header['batch_id']} 含 {len(needs_check)} 项待核条目，未允许部分提交",
                {"batch_id": header["batch_id"],
                 "entries": [e.get("addendum_id") for e in needs_check]},
            )
        batch_reports.append({**header, "report": report})

    frozen_report = build_effective_report_from_project(root, write=False, _lock=lock)
    by_req_id: dict[str, dict] = {}
    for key in ("requirements", "frozen", "history"):
        for rec in frozen_report.get(key) or []:
            by_req_id.setdefault(str(rec.get("req_id")), rec)
    diff_entries: list[dict] = []
    batch_summaries: list[dict] = []
    for header, batch_report in zip(headers, batch_reports):
        report = batch_report["report"]
        entries = report.get("entries") or []
        already = bool(entries) and all(e.get("already_applied") for e in entries)
        batch_summaries.append({
            **header,
            "already_applied": already,
            "entry_count": len(entries),
        })
        if already:
            continue
        for entry in entries:
            if entry.get("status") == "rejected":
                continue
            old = by_req_id.get(str(entry.get("target_req_id") or "")) or {}
            klass = normalize_class(entry.get("class"), entry.get("category")) or str(old.get("class") or "")
            new_values: dict = {}
            if entry.get("action") != "delete":
                new_values = {
                    "text": entry.get("new_text") or "",
                    "class": klass,
                    "target_section": entry.get("target_section") or old.get("target_section") or "",
                }
                if entry.get("max_score") is not None:
                    new_values["score_value"] = entry["max_score"]
                elif old.get("score_value") is not None:
                    new_values["score_value"] = old.get("score_value")
                if entry.get("mutex_group") is not None:
                    new_values["mutex_group"] = entry["mutex_group"]
                if entry.get("group_cap") is not None:
                    new_values["group_cap"] = entry["group_cap"]
                if old.get("criterion_refs"):
                    new_values["criterion_refs"] = copy.deepcopy(old["criterion_refs"])
            diff_entries.append({
                "batch_id": header["batch_id"],
                "sequence": header["sequence"],
                "action": entry.get("action") or "",
                "target_req_id": entry.get("target_req_id") or "",
                "new_req_id": entry.get("new_req_id") or "",
                "addendum_id": entry.get("addendum_id") or "",
                "source_id": entry.get("source_id") or "",
                "excerpt": entry.get("excerpt") or "",
                "locator": copy.deepcopy(entry.get("locator") or {}),
                "criterion_ids": list(old.get("criterion_refs") or []),
                "old": {
                    k: copy.deepcopy(old.get(k)) for k in
                    ("req_id", "text", "class", "score_value", "score_range",
                     "criterion_refs", "mutex_group", "group_cap", "object", "scope")
                },
                "new": new_values if entry.get("action") != "delete" else None,
                "review_status": "pending_review",
            })
    already_batches = [b["batch_id"] for b in batch_summaries if b["already_applied"]]
    prepared = {
        "baseline_sha256": baseline,
        "review_id": uuid.uuid4().hex,
        "frozen": copy.deepcopy(
            [r for r in frozen_report.get("requirements") or []
             if str(r.get("req_id")) in {e["target_req_id"] for e in diff_entries}
             or set(r.get("criterion_refs") or []) & {c for e in diff_entries for c in e["criterion_ids"]}]
        ),
        "diff": {
            "status": "pending_review",
            "batches": batch_summaries,
            "entries": diff_entries,
            "order": [{"batch_id": h["batch_id"], "sequence": h["sequence"]} for h in headers],
            "already_applied_batches": already_batches,
            "allow_needs_check": allow_needs_check,
        },
        "rollback": {"effective_snapshot": frozen_report, "restored": False},
        "order": [{"batch_id": h["batch_id"], "sequence": h["sequence"]} for h in headers],
    }
    prepared["diff"]["diff_id"] = _pending_id(prepared)
    if _baseline_digest(root) != baseline:
        raise EffectiveError("baseline_changed", "备审期间项目依据发生变化，请重新备审")
    atomic_write_json(root / PENDING_REL, copy.deepcopy(prepared))
    return prepared


def _backup_files(root: Path, rel_paths: list[str]) -> dict[str, bytes | None]:
    backups: dict[str, bytes | None] = {}
    for rel in rel_paths:
        path = root / rel
        backups[rel] = path.read_bytes() if path.is_file() else None
    return backups


def _restore_files(lock: ProjectLock, backups: dict[str, bytes | None]) -> None:
    for rel, content in backups.items():
        path = lock.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if content is None:
            if path.exists():
                path.unlink()
        elif not path.is_file() or path.read_bytes() != content:
            path.write_bytes(content)


def _require_pending_match(root: Path, prepared: dict, action: str) -> dict:
    """核准/驳回前核对落盘 pending 与调用方对象一致，防止旧对象绕过状态机。"""
    pending = _load_pending(root)
    diff = (prepared or {}).get("diff") or {}
    if not isinstance(pending, dict):
        raise EffectiveError("pending_missing", f"没有待审差异，不能{action}")
    current = pending.get("diff") or {}
    if (
        _json_digest(pending) != _json_digest(prepared)
        or not current.get("diff_id")
        or current.get("status") != "pending_review"
    ):
        raise EffectiveError(
            "pending_mismatch",
            f"待审差异与落盘状态不一致，不能{action}；请重新备妥",
            {
                "expected_diff_id": diff.get("diff_id"),
                "actual_diff_id": current.get("diff_id"),
                "actual_status": current.get("status"),
            },
        )
    return pending


def approve_addendum_replay(project_dir: Path, prepared: dict) -> dict:
    """两阶段重放第二阶段：核准后逐批提交补遗并同步评分有效值。

    提交中任一步失败整套恢复备选阶段前文件字节（登记、证据、冲突、
    criteria、scoring_rules、effective/pending 与项目状态），并以
    replay_failed_rolled_back 报错；成功返回 frozen（旧快照）/
    effective（新报告）/diff（已核）/rollback（旧快照备查）四组。
    同一批次再次核准：apply_addendums 幂等返回已应用，本函数不
    重复新增有效要求。评分 criteria 同步见 scoring_effect。
    """
    root = Path(project_dir).expanduser().resolve()
    # 移除待审标记、同步评分、写报告及失败回滚均在同一把项目锁内完成。
    with ProjectLock(root, purpose="effective-approve") as lock:
        return _approve_locked(lock, prepared)


def _approve_locked(lock: ProjectLock, prepared: dict) -> dict:
    root = lock.root
    diff = (prepared or {}).get("diff") or {}
    if diff.get("status") != "pending_review":
        raise EffectiveError("diff_not_pending",
                             f"差异不在待审状态，不能核准: {diff.get('status')!r}")
    pending = _require_pending_match(root, prepared, "核准")
    diff = pending["diff"]
    if diff["diff_id"] != _pending_id(pending):
        raise EffectiveError("pending_mismatch", "待审内容已改变或缺少摘要，请驳回并重新备审")
    batches = diff.get("batches") or []
    if not batches:
        raise EffectiveError("order_unknown", "待审差异缺少批次文件，顺序不可证明")
    frozen_snapshot = pending["rollback"]["effective_snapshot"]
    if (
        pending.get("baseline_sha256") != _baseline_digest(root)
        or _snapshot_digest(frozen_snapshot)
        != _snapshot_digest(build_effective_report_from_project(root, write=False, _lock=lock))
    ):
        raise EffectiveError("baseline_changed", "项目依据已变化，请驳回并重新备审")
    rel_paths = [
        *_REGISTRIES, EFFECTIVE_REL, PENDING_REL, "project-state.json",
        "analysis/scoring-effect.json", "analysis/addendum-report.json",
    ]
    backups = _backup_files(root, rel_paths)
    reports: list[dict] = []
    try:
        for batch in batches:
            report = _apply_addendums(
                root, Path(batch["file"]),
                commit=True,
                allow_needs_check=bool(diff.get("allow_needs_check", False)),
                expected_sha256=batch["sha256"], _lock=lock,
            )
            # R2.3.13：allow_needs_check=True 已提交的 needs_check 条目
            # 属合法已应用状态，须放行；旧校验将其与未提交条目同等
            # 判失败，导致核准必败回滚。
            _allow_nc = bool(diff.get("allow_needs_check", False))
            not_applied = [
                entry
                for entry in report.get("entries") or []
                if entry.get("status") not in ("verified", "already_applied")
                and not (_allow_nc and entry.get("status") == "needs_check")
                and not entry.get("already_applied")
            ]
            if not_applied:
                raise EffectiveError(
                    "replay_not_applied",
                    f"批次 {batch['batch_id']} 存在未提交条目，整批回滚",
                    {"entries": [e.get("addendum_id") for e in not_applied]},
                )
            reports.append(report)
        _require_pending_match(root, pending, "核准")
        (root / PENDING_REL).unlink()
        effective_report = build_effective_report_from_project(root, write=True, _lock=lock)
        # 评分同步（延迟导入，避免与 scoring_effect 循环引用）
        from .scoring_effect import build_scoring_effect_from_project, sync_criteria_to_effective
        sync_summary = sync_criteria_to_effective(root, effective_report, _lock=lock)
        scoring_effect_view = build_scoring_effect_from_project(root, write=True, _lock=lock)
        diff_done = copy.deepcopy(diff)
        diff_done["status"] = "verified"
        return {
            "frozen": frozen_snapshot,
            "effective": effective_report,
            "diff": diff_done,
            "rollback": {"effective_snapshot": frozen_snapshot, "restored": False},
            "reports": reports,
            "scoring_sync": sync_summary,
            "scoring_effect": scoring_effect_view,
        }
    except Exception as exc:  # noqa: BLE001 - 整套回滚后统一报错
        _restore_files(lock, backups)
        code = getattr(exc, "code", exc.__class__.__name__)
        raise EffectiveError(
            "replay_failed_rolled_back",
            f"补遗核准失败，已恢复旧快照: {code}: {exc}",
            {"original_code": str(code), "restored": True},
        ) from exc


def reject_addendum_replay(project_dir: Path, prepared: dict | None = None) -> dict:
    """驳回待审差异：清除 pending、解冻旧项，恢复后有效报告返回。"""
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="effective-reject") as lock:
        pending = _require_pending_match(root, prepared or {}, "驳回")
        (root / PENDING_REL).unlink()
        try:
            effective_report = build_effective_report_from_project(root, write=True, _lock=lock)
        except Exception:
            atomic_write_json(root / PENDING_REL, pending)
            raise
    frozen_snapshot = (pending.get("rollback") or {}).get("effective_snapshot") or {}
    diff = pending["diff"]
    diff["status"] = "rejected"
    return {
        "frozen": frozen_snapshot,
        "effective": effective_report,
        "diff": diff,
        "rollback": {"effective_snapshot": frozen_snapshot, "restored": True},
    }


def load_effective_report(project_dir: Path) -> dict | None:
    root = Path(project_dir).expanduser().resolve()
    path = root / EFFECTIVE_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EffectiveError("effective_invalid_json", f"有效要求报告解析失败: {exc}") from exc
    return data


__all__ = [
    "EFFECTIVE_REL",
    "PENDING_REL",
    "EffectiveError",
    "apply_diff_in_memory",
    "build_effective_report_from_project",
    "build_effective_requirements",
    "build_from_scoring_rows",
    "compare_with_gold",
    "criterion_requirement_index",
    "load_effective_report",
    "normalize_candidate",
    "normalize_class",
    "normalize_obligation",
    "prepare_addendum_replay",
    "approve_addendum_replay",
    "reject_addendum_replay",
    "prepare_diff_in_memory",
    "register_input_sources",
    "validate_effective_requirement",
]
