"""S43 有效评分测试：10→6→删除序列、冻结隔离、分母与确定分口径。"""

from __future__ import annotations

import copy

import pytest

from tenderblueprint.evaluation.report import build_scoring_report
from tenderblueprint.requirements.effective import (
    approve_addendum_replay,
    apply_diff_in_memory,
    build_effective_report_from_project,
    normalize_candidate,
    prepare_addendum_replay,
    prepare_diff_in_memory,
)
from tenderblueprint.requirements.scoring_effect import (
    build_scoring_effect_from_project,
    compute_scoring_effect,
)
from test_s43_fixture import (
    TENDER_ID,
    gold_candidates,
    make_project,
    read_json,
    write_addendum_batch1,
    write_addendum_batch2,
    write_json,
)


def _gold_records():
    records = []
    for cand in gold_candidates():
        record, issues = normalize_candidate(cand)
        assert not [i for i in issues if i["severity"] == "error"], issues
        records.append(record)
    return records


def _project_data(root):
    return (
        read_json(root / "data" / "criteria.json"),
        read_json(root / "data" / "scoring_rules.json"),
        read_json(root / "data" / "evidence.json"),
        read_json(root / "data" / "sources.json"),
    )


def test_initial_effect_denominator_and_unverified_interval(tmp_path):
    root = make_project(tmp_path)
    criteria, rules, evidence, sources = _project_data(root)
    view = compute_scoring_effect(
        criteria_items=criteria, rules_data=rules,
        effective_reqs=_gold_records(),
        evidence_items=evidence, source_items=sources,
    )
    # 已核分母 = 施工方案10 + 进度计划20；工程质量未核只给区间
    assert view["total_max"] == 30
    assert view["certain_score"] == 30
    assert view["conservative_low"] == 30
    assert view["optimistic_high"] == 40  # 30 已知上界 + 质量区间高 10
    assert view["declared_total_effective"] == 40
    assert view["denominator"] == {
        "known_count": 2, "pending_unverified_count": 1,
        "frozen_count": 0, "deleted_count": 0,
    }
    assert view["pending_unverified"] == [{
        "criterion_id": "crit-quality", "score_range": {"low": 0, "high": 10},
        "req_ids": ["req-quality"],
    }]
    assert not any(i["code"] == "total_mismatch" for i in view["issues"])


def test_missing_evidence_certain_zero(tmp_path):
    root = make_project(tmp_path)
    criteria, rules, evidence, sources = _project_data(root)
    evidence = copy.deepcopy(evidence)
    evidence[1]["review_status"] = "unreviewed"  # 进度计划证据未核
    view = compute_scoring_effect(
        criteria_items=criteria, rules_data=rules,
        effective_reqs=_gold_records(),
        evidence_items=evidence, source_items=sources,
    )
    assert view["certain_score"] == 10  # 仅施工方案确定，进度计划缺证据为 0
    assert "crit-schedule" in view["unknown_ids"]
    assert view["total_max"] == 30
    assert view["optimistic_high"] == 40


def test_mutex_group_cap_from_rules_and_effective(tmp_path):
    root = make_project(tmp_path)
    criteria, _rules, evidence, sources = _project_data(root)
    rules = {"declared_total": 5,
             "groups": [{"group_id": "g", "mode": "mutex", "cap": 5,
                         "members": ["crit-scheme", "crit-schedule"]}]}
    # 只留两项已核评分，互斥封顶 5
    reqs = _gold_records()
    view = compute_scoring_effect(
        criteria_items=criteria[:2], rules_data=rules,
        effective_reqs=reqs, evidence_items=evidence, source_items=sources,
    )
    assert view["total_max"] == 5
    assert view["certain_score"] == 5


def test_sequence_10_to_6_to_delete_pure(tmp_path):
    root = make_project(tmp_path)
    criteria, rules, evidence, sources = _project_data(root)
    state = {"requirements": _gold_records(), "applied_batches": []}
    batch1 = {
        "batch_id": "add-1", "sequence": 1,
        "entries": [{
            "action": "replace", "target_req_id": "req-scheme",
            "new_req_id": "req-scheme-v2", "source_id": TENDER_ID,
            "excerpt": "施工方案满分由10分修改为6分",
            "new_text": "施工方案 6分", "max_score": 6,
            "criterion_id": "crit-scheme",
        }],
    }
    prepared = prepare_diff_in_memory(state, [batch1])
    frozen_view = compute_scoring_effect(
        criteria_items=criteria, rules_data=rules,
        effective_reqs=prepared["effective_after_freeze"],
        evidence_items=evidence, source_items=sources,
        pending_diff=prepared["diff"],
    )
    # 待审冻结：旧 10 分隔离，分母只剩进度计划 20，确定分同步隔离
    assert [f["criterion_id"] for f in frozen_view["frozen"]] == ["crit-scheme"]
    assert frozen_view["total_max"] == 20
    assert frozen_view["certain_score"] == 20
    assert frozen_view["declared_total_effective"] is None

    approved = apply_diff_in_memory(state, prepared, approved=True)
    view6 = compute_scoring_effect(
        criteria_items=criteria, rules_data=rules,
        effective_reqs=approved["state"]["requirements"],
        evidence_items=evidence, source_items=sources,
    )
    # 核准后上限 6（分母 26），旧 10 不计；旧确定分界 10 超新满分按待核，
    # 故确定分只剩进度计划 20、乐观上界 26+质量区间10=36
    assert view6["total_max"] == 26
    assert view6["certain_score"] == 20
    assert view6["optimistic_high"] == 36
    assert view6["declared_total_effective"] == 36
    scheme = next(c for c in view6["criteria_effective"]
                  if c["criterion_id"] == "crit-scheme")
    assert scheme["effective_max_score"] == 6

    batch2 = {
        "batch_id": "add-2", "sequence": 2,
        "entries": [{
            "action": "delete", "target_req_id": "req-scheme-v2",
            "source_id": TENDER_ID, "excerpt": "取消施工方案评分项，该项不再计分",
        }],
    }
    prepared2 = prepare_diff_in_memory(approved["state"], [batch2])
    deleted = apply_diff_in_memory(approved["state"], prepared2, approved=True)
    view_del = compute_scoring_effect(
        criteria_items=criteria, rules_data=rules,
        effective_reqs=deleted["state"]["requirements"],
        evidence_items=evidence, source_items=sources,
    )
    # 删除后退出分母：已核分母 20、声明有效总额 30（含质量待核10）
    assert view_del["total_max"] == 20
    assert view_del["certain_score"] == 20
    assert view_del["declared_total_effective"] == 30
    assert view_del["denominator"]["deleted_count"] == 1
    assert view_del["deleted"][0]["criterion_id"] == "crit-scheme"


def test_project_effect_and_report_linkage(tmp_path):
    root = make_project(tmp_path)
    build_effective_report_from_project(root)
    view = build_scoring_effect_from_project(root, write=True)
    assert view["total_max"] == 30 and view["certain_score"] == 30

    # criteria 基线被篡改回 99：报告联动以有效要求 10 覆盖纠正
    criteria = read_json(root / "data" / "criteria.json")
    criteria[0]["max_score"] = 99
    write_json(root / "data" / "criteria.json", criteria)
    report = build_scoring_report(root, use_effective=True)
    assert report["effective_requirements"]["applied"]["crit-scheme"] == {"from": 99, "to": 10}
    assert report["certain_score"] == 30
    assert any(i["code"] == "effective_score_applied" for i in report["issues"])

    # 恢复基线后走两轮补遗核准：10→6 同步 criteria，删除后退出报告
    criteria[0]["max_score"] = 10
    write_json(root / "data" / "criteria.json", criteria)
    batch1 = write_addendum_batch1(root)
    approved = approve_addendum_replay(root, prepare_addendum_replay(root, [batch1]))
    new_req_id = approved["reports"][0]["entries"][0]["new_req_id"]
    report6 = build_scoring_report(root, use_effective=True)
    assert report6["criteria"]["crit-scheme"]["max_score"] == 6
    assert report6["certain_score"] == 20  # 旧满分分界失效，方案项转待核区间

    batch2 = write_addendum_batch2(root, new_req_id)
    approve_addendum_replay(root, prepare_addendum_replay(root, [batch2]))
    report_del = build_scoring_report(root, use_effective=True)
    assert "crit-scheme" not in report_del["criteria"]
    assert report_del["total_max"] == 30  # 进度20 + 质量待核满分10（报告口径）
    assert report_del["certain_score"] == 20


def test_unverified_score_never_certain_pure():
    criteria = [{
        "criterion_id": "c1", "rule_text": "x", "max_score": 8,
        "kind": "subjective", "status": "scored",
        "score_low": 8, "score_high": 8, "evidence_ids": ["ev1"],
    }]
    reqs = [{
        "req_id": "r1", "source_id": "s", "class": "scoring",
        "criterion_refs": ["c1"], "score_value": None,
        "score_range": {"low": 0, "high": 8}, "effective": True,
    }]
    evidence = [{"evidence_id": "ev1", "source_id": "s", "review_status": "verified"}]
    sources = [{"source_id": "s", "status": "registered", "sha256": "a" * 64}]
    view = compute_scoring_effect(
        criteria_items=criteria, rules_data={"declared_total": 8},
        effective_reqs=reqs, evidence_items=evidence, source_items=sources,
    )
    assert view["certain_score"] == 0
    assert view["total_max"] == 0
    assert view["optimistic_high"] == 8
    assert view["pending_unverified"][0]["criterion_id"] == "c1"
