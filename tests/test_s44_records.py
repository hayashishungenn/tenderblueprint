"""S44 记录层测试：种子登记、schema、校验规则（合成/公开样本）。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from tenderblueprint import contracts
from tenderblueprint.contracts import stable_id
from tenderblueprint.standards import (
    load_seed_records,
    make_change,
    make_clause,
    make_decision,
    make_version,
    sample_versions,
    select,
    validate_change,
    validate_clause,
    validate_decision,
    validate_version,
)
from tenderblueprint.standards.records import family_of_code

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
SCHEMA_FILES = {
    "version": "standard-version.schema.json",
    "change": "standard-change.schema.json",
    "clause": "standard-clause.schema.json",
    "decision": "project-standard-decision.schema.json",
}


def by_code(code: str) -> dict:
    for v in load_seed_records()["versions"]:
        if v["code"] == code:
            return v
    raise AssertionError(f"seed missing {code}")


def load_schema(key: str) -> dict:
    return json.loads((SCHEMA_DIR / SCHEMA_FILES[key]).read_text(encoding="utf-8"))


# --- 种子登记（严格照 standards.md） ----------------------------------------

def test_seed_sample_counts_match_official_table() -> None:
    samples = sample_versions()
    assert len(samples) == 14
    counts = {}
    for v in samples:
        counts[v["region"]] = counts.get(v["region"], 0) + 1
    assert counts == {"CN": 4, "SH": 3, "JS": 3, "ZJ": 4}


def test_seed_dates_are_effective_dates() -> None:
    assert by_code("GB 55032-2022")["effective_date"] == "2023-03-01"
    assert by_code("GB 55030-2022")["effective_date"] == "2023-04-01"
    assert by_code("GB 55034-2022")["effective_date"] == "2023-06-01"
    assert by_code("DG/TJ08-2135-2025")["effective_date"] == "2026-07-01"
    assert by_code("DG/TJ08-113-2026")["effective_date"] == "2027-04-01"
    assert by_code("DB32/T 5081-2025")["effective_date"] == "2025-09-01"
    assert by_code("DB32/T 4301-2022")["effective_date"] == "2022-08-07"
    assert by_code("DBJ33/T 1344-2025")["effective_date"] == "2025-07-01"
    assert by_code("DB33/T 841-2023")["effective_date"] == "2023-08-22"
    # 发布日未在样本表给出时不补造
    assert by_code("GB 55032-2022")["publish_date"] is None
    assert by_code("GB 55032-2022")["checked_at"] == "2026-12-13"


def test_seed_draft_consultation_isolated_and_baseline_noted() -> None:
    draft = by_code("建筑施工组织设计标准（修订征求意见稿）征求意见通知")
    assert draft["document_status"] == "draft_consultation"
    assert draft["effective_date"] is None
    assert "GB/T 50502-2009" in draft["summary"]
    assert "待复核基线" in draft["summary"]


def test_seed_supervision_code_conflict_without_fabricated_code() -> None:
    rec = next(v for v in sample_versions() if v["name"] == "建设工程监理工作标准")
    assert rec["document_status"] == "pending_code_conflict"
    assert "待核实" in rec["code"]
    # 样本表未给出两种具体写法：不补造编号
    assert rec["alternate_codes"] == []
    assert any("前缀冲突" in u for u in rec["unresolved"])
    issues = validate_version(rec)
    assert any(i["severity"] == "pending" and "编号冲突" in i["message"] for i in issues)


def test_seed_partial_repeal_event_exact_clauses() -> None:
    changes = load_seed_records()["changes"]
    ev = next(c for c in changes if c["event_type"] == "partial_repeal")
    assert ev["old_code"] == "GB 50300-2013"
    assert ev["new_code"] == "GB 55032-2022"
    assert ev["affected_clauses"] == ["5.0.8", "6.0.6"]
    assert ev["effective_date"] == "2023-03-01"


def test_seed_clauses_are_summary_only_no_fabricated_values() -> None:
    clauses = load_seed_records()["clauses"]
    assert {c["clause_no"] for c in clauses} == {"1.0.2", "5.0.3", "5.0.5"}
    for c in clauses:
        assert c["value"] is None
        assert c["page"] is None
        assert c["review_status"] == "pending_review"
        assert c["excerpt_summary"]


def test_seed_jiangsu_recommended_and_5081_unknown_replacement() -> None:
    for code in ("DB32/T 5081-2025", "DB32/T 4301-2022", "DB32/T 4065-2021"):
        assert by_code(code)["mandatory_kind"] == "recommended"
    assert any("替代" in u for u in by_code("DB32/T 5081-2025")["unresolved"])


# --- Schema ------------------------------------------------------------------

def test_s44_schemas_are_valid_and_enums_match_contracts() -> None:
    for key in SCHEMA_FILES:
        jsonschema.Draft202012Validator.check_schema(load_schema(key))
    assert set(load_schema("change")["properties"]["event_type"]["enum"]) == set(contracts.STANDARD_EVENT_TYPES)
    assert set(load_schema("decision")["properties"]["status"]["enum"]) == set(contracts.STANDARD_DECISION_STATUSES)
    assert set(load_schema("clause")["properties"]["review_status"]["enum"]) == set(contracts.REVIEW_STATUSES)
    stages = set(load_schema("decision")["properties"]["check_stage"]["enum"]) - {None}
    assert stages == set(contracts.STANDARD_CHECK_STAGES)


def test_seed_records_pass_schemas() -> None:
    seed = load_seed_records()
    v_schema, c_schema, cl_schema = load_schema("version"), load_schema("change"), load_schema("clause")
    for v in seed["versions"]:
        jsonschema.Draft202012Validator(v_schema).validate(v)
    for ev in seed["changes"]:
        jsonschema.Draft202012Validator(c_schema).validate(ev)
    for cl in seed["clauses"]:
        jsonschema.Draft202012Validator(cl_schema).validate(cl)
    result = select({
        "project_id": "SYN-SCHEMA", "lot_id": "LOT-1", "region": "江苏",
        "decision_date": "2025-10-01", "disciplines": ["防水"],
    })
    d_schema = load_schema("decision")
    assert result["decisions"]
    for d in result["decisions"]:
        jsonschema.Draft202012Validator(d_schema).validate(d)


# --- 稳定 ID 与 family --------------------------------------------------------

def test_stable_ids_from_codes() -> None:
    a = make_version(code="GB 55032-2022", name="x", issuer="y", region="CN")
    b = make_version(code="GB 55032-2022", name="另一名称", issuer="y", region="CN")
    assert a["standard_id"] == b["standard_id"] == stable_id("STD", "GB 55032-2022")
    assert family_of_code("DG/TJ08-2135-2025") == "DG/TJ08-2135"
    assert family_of_code("DGJ32/J 184-2016") == "DGJ32/J 184"


# --- 记录校验 -----------------------------------------------------------------

def test_validate_version_date_order_and_format() -> None:
    base = by_code("GB 55032-2022")
    bad_fmt = copy.deepcopy(base)
    bad_fmt["publish_date"] = "2022-13-01"
    assert any(i["severity"] == "error" and i["field"] == "publish_date" for i in validate_version(bad_fmt))

    bad_order = copy.deepcopy(base)
    bad_order["publish_date"] = "2024-01-01"  # 晚于实施日 2023-03-01
    assert any(i["severity"] == "error" and "晚于实施日期" in i["message"] for i in validate_version(bad_order))

    bad_expiry = copy.deepcopy(base)
    bad_expiry["expiry_date"] = "2023-03-01"  # 与实施日同日：失效首日须晚于实施日
    assert any(i["severity"] == "error" and i["field"] == "expiry_date" for i in validate_version(bad_expiry))

    missing_eff = copy.deepcopy(base)
    missing_eff["effective_date"] = None
    assert any(i["severity"] == "pending" and i["field"] == "effective_date" for i in validate_version(missing_eff))


def test_validate_change_linkage_rules() -> None:
    replace_missing_old = make_change(
        event_type="replace", new_code="DG/TJ08-2135-2025", effective_date="2026-07-01",
    )
    assert any(i["severity"] == "error" and i["field"] == "old_code" for i in validate_change(replace_missing_old))

    partial_missing_clauses = make_change(
        event_type="partial_repeal", new_code="GB 55032-2022", old_code="GB 50300-2013",
    )
    assert any(i["severity"] == "error" and i["field"] == "affected_clauses" for i in validate_change(partial_missing_clauses))

    transition_unknown = make_change(event_type="transition", new_code="TEST 1-2026", old_code="TEST 1-2020")
    assert any(i["severity"] == "pending" and i["field"] == "condition" for i in validate_change(transition_unknown))

    bad_type = make_change(event_type="bogus", new_code="X")
    assert any(i["severity"] == "error" and i["field"] == "event_type" for i in validate_change(bad_type))


def test_validate_clause_page_and_review_status() -> None:
    clauses = load_seed_records()["clauses"]
    summary_only = clauses[0]
    issues = validate_clause(summary_only)
    assert any(i["severity"] == "pending" and i["field"] == "page" for i in issues)
    assert any(i["severity"] == "pending" and i["field"] == "review_status" for i in issues)
    assert not any(i["severity"] == "error" for i in issues)

    verified = copy.deepcopy(summary_only)
    verified.update(page=12, review_status="verified")
    assert validate_clause(verified) == []

    no_summary = copy.deepcopy(summary_only)
    no_summary["excerpt_summary"] = ""
    assert any(i["severity"] == "error" and i["field"] == "excerpt_summary" for i in validate_clause(no_summary))


def test_validate_decision_rules() -> None:
    dec = make_decision(
        project_id="SYN-1", lot_id="LOT-1", standard=by_code("GB 55030-2022"),
        status="pending", decision_date="2025-10-01", reason="待核",
    )
    assert any(i["severity"] == "error" and i["field"] == "unresolved" for i in validate_decision(dec))

    bad_status = make_decision(
        project_id="SYN-1", lot_id="LOT-1", status="bogus", reason="x",
    )
    assert any(i["severity"] == "error" and i["field"] == "status" for i in validate_decision(bad_status))

    ok = make_decision(
        project_id="SYN-1", lot_id="LOT-1", standard=by_code("GB 55030-2022"),
        status="selected", decision_date="2025-10-01", reason="有效区间内",
    )
    assert validate_decision(ok) == []


def test_make_clause_summary_only_builds_pending_record() -> None:
    clause = make_clause(
        standard=by_code("GB 55030-2022"), clause_no="4.1.1",
        discipline="防水", process="屋面防水", excerpt_summary="合成摘要（测试用）",
    )
    assert clause["standard_code"] == "GB 55030-2022"
    assert clause["page"] is None and clause["value"] is None
    assert any(i["severity"] == "pending" for i in validate_clause(clause))


@pytest.mark.parametrize("code", ["GB 55032-2022", "DG/TJ08-2135-2025", "DB32/T 5081-2025", "DBJ33/T 1344-2025"])
def test_seed_versions_have_no_errors(code: str) -> None:
    issues = validate_version(by_code(code))
    assert not [i for i in issues if i["severity"] == "error"], issues
