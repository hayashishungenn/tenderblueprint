"""S43 组稿请求测试：事实来源、日历/工作日分列、三冲突各一条、双模式。"""

from __future__ import annotations

import copy

import pytest

from tenderblueprint.distill.compose import normalize_request
from tenderblueprint.requirements.composition_request import (
    build_composition_request,
    build_composition_requests_from_project,
    build_dual_mode_requests,
    detect_open_questions,
    validate_composition_request,
)
from tenderblueprint.requirements.effective import (
    build_effective_report_from_project,
    normalize_candidate,
)
from tenderblueprint.requirements.snapshot import (
    build_snapshot,
    build_snapshot_from_project,
    write_snapshot,
)
from test_s43_fixture import (
    GOLD,
    composition_facts,
    gold_candidates,
    make_project,
    snapshot_facts,
)


def _gold_records():
    records = []
    for cand in gold_candidates():
        record, issues = normalize_candidate(cand)
        assert not [i for i in issues if i["severity"] == "error"], issues
        records.append(record)
    return records


def _snapshot():
    return build_snapshot(
        project_id="s43-synthetic",
        facts=snapshot_facts(),
        sources=[{"source_id": "src-tender", "version": "v1"}],
    )


def test_three_conflicts_each_one_traceable_question():
    questions = detect_open_questions(
        snapshot=_snapshot(), effective_reqs=_gold_records(),
        facts=composition_facts(), preferences={"page_limit": 50},
    )
    kinds = [q["kind"] for q in questions]
    assert kinds.count("duration_unit_conflict") == 1
    assert kinds.count("roof_material_conflict") == 1
    assert kinds.count("page_limit_conflict") == 1
    assert len({q["question_id"] for q in questions}) == 3
    for question in questions:
        assert question["status"] == "open"
        assert question["blocking"] is True
        assert question["question"].strip()
    duration_q = next(q for q in questions if q["kind"] == "duration_unit_conflict")
    assert duration_q["fact_refs"]["duration_calendar_days"] == 90
    assert duration_q["fact_refs"]["duration_working_days"] == 90
    assert "req-duration" in duration_q["requirement_ids"]
    assert "ev-duration" in duration_q["evidence_ids"]
    roof_q = next(q for q in questions if q["kind"] == "roof_material_conflict")
    assert "req-roof" in roof_q["requirement_ids"]
    assert roof_q["fact_refs"]["roof_material"] == "防水卷材"
    assert {a["value"] for a in roof_q["fact_refs"]["assertions"]} == {"防水卷材", "防水涂料"}
    page_q = next(q for q in questions if q["kind"] == "page_limit_conflict")
    assert page_q["fact_refs"] == {"tender_page_limit": 30, "user_preference_page_limit": 50}
    assert "req-format" in page_q["requirement_ids"]


def test_no_conflict_no_question_and_generic_duration_question():
    clean = composition_facts()
    clean.pop("duration_working_days")
    clean.pop("assertions")
    clean["roof_material"] = "防水涂料"  # 未命中禁止表述，不产冲突
    clean["page_limit_preference"] = 30
    questions = detect_open_questions(
        snapshot=_snapshot(), effective_reqs=_gold_records(),
        facts=clean, preferences={"page_limit": 30},
    )
    assert questions == []

    generic = {"duration_days": 90}
    questions = detect_open_questions(
        snapshot=_snapshot(), effective_reqs=_gold_records(), facts=generic,
    )
    assert [q["kind"] for q in questions] == ["duration_unit_missing"]
    assert questions[0]["fact_refs"]["duration_days"] == 90


def test_dual_mode_requests_normalizable_and_facts_separated():
    requests = build_dual_mode_requests(
        snapshot=_snapshot(), effective_reqs=_gold_records(),
        facts=composition_facts(), preferences={"page_limit": 50},
        synthetic=True,
    )
    assert set(requests) == {"document", "visual", "both"}
    expected_ids = {g["req_id"] for g in GOLD if g["req_id"] != "req-personnel"}
    for mode, request in requests.items():
        normalized = normalize_request(request)
        assert normalized["mode"] == mode
        assert {r["req_id"] for r in normalized["requirements"]} == expected_ids
        assert normalized["tender"]["page_limit"] == 30
        assert normalized["tender"]["bid_mode"] == "anonymous"
        # 日历天/工作日分列、页限招标值与偏好分列，separate 只计数不入清单
        params = request["parameters"]
        assert params["duration_calendar_days"] == 90
        assert params["duration_working_days"] == 90
        assert "duration_days" not in params
        assert params["user_preference_page_limit"] == 50
        assert request["s43"]["separate_count"] == 1
        assert request["s43"]["separate_req_ids"] == ["req-personnel"]
        assert len(request["s43"]["open_questions"]) == 3
        assert validate_composition_request(
            request, snapshot=_snapshot(),
            effective_reqs=_gold_records(), facts=composition_facts(),
        ) == []
    # 双模式共用同一事实与要求：参数与要求集逐模式一致
    docs = [r["parameters"] for r in requests.values()]
    assert docs[0] == docs[1] == docs[2]


def test_conditions_only_from_facts_and_tamper_validation():
    facts = composition_facts()
    facts["conditions"] = ["装配式事实条件"]
    request = build_composition_request(
        snapshot=_snapshot(), effective_reqs=_gold_records(),
        facts=facts, preferences={"page_limit": 50}, mode="document",
        synthetic=True,
    )
    assert "装配式事实条件" in request["conditions"]
    assert "上海市" in request["conditions"]
    tampered = copy.deepcopy(request)
    tampered["conditions"] = [*tampered["conditions"], "凭空施工条件"]
    tampered["tender"]["page_limit"] = 50
    tampered["parameters"]["duration_days"] = 999
    issues = validate_composition_request(
        tampered, snapshot=_snapshot(),
        effective_reqs=_gold_records(), facts=facts,
    )
    codes = {i["code"] for i in issues}
    assert "condition_not_from_facts" in codes
    assert "page_limit_mismatch" in codes
    assert "duration_merged" in codes


def test_deleted_and_frozen_excluded_from_request():
    records = _gold_records()
    for rec in records:
        if rec["req_id"] == "req-scheme":
            rec["deleted"] = True
            rec["effective"] = False
        if rec["req_id"] == "req-schedule":
            rec["frozen"] = True
            rec["effective"] = False
    request = build_composition_request(
        snapshot=_snapshot(), effective_reqs=records,
        facts=composition_facts(), mode="visual", synthetic=True,
    )
    ids = {r["req_id"] for r in request["requirements"]}
    assert "req-scheme" not in ids and "req-schedule" not in ids


def test_from_project_dual_mode_requests(tmp_path):
    root = make_project(tmp_path)
    build_effective_report_from_project(root)
    snap = build_snapshot_from_project(root, facts=snapshot_facts())
    write_snapshot(root, snap)
    requests = build_composition_requests_from_project(
        root, facts=composition_facts(), preferences={"page_limit": 50},
    )
    assert set(requests) == {"document", "visual", "both"}
    normalized = normalize_request(requests["document"])
    assert normalized["mode"] == "document"
    assert normalized["tender"]["page_limit"] == 30
    kinds = {q["kind"] for q in requests["visual"]["s43"]["open_questions"]}
    assert kinds == {"duration_unit_conflict", "roof_material_conflict", "page_limit_conflict"}
