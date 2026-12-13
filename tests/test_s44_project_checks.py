"""标准核查与成稿绑定反例。"""

from copy import deepcopy

import pytest

from tenderblueprint.standards import check, check_project, select, selector


PROFILE = {
    "region": "江苏",
    "decision_date": "2026-12-12",
    "disciplines": ["防水"],
    "last_checked_at": "2026-12-13",
}


@pytest.mark.parametrize("stage", ["selection", "content", "formal_export"])
def test_repealed_block_without_profile_citation(stage):
    block = {"block_id": "B", "code": "GB 50300-2013", "clause_no": "5.0.8"}
    for source in ({"profile": PROFILE}, {"result": select(PROFILE)}):
        report = check(stage=stage, blocks=[block], **source)
        assert not report["passed"]
        assert any(b["code"] == "block_cites_repealed_clause" and b["block_id"] == "B"
                   for b in report["blockers"])


def test_unknown_pin_does_not_auto_select_newer_version():
    profile = dict(PROFILE, tender_pinned_codes=["DB32/T 5081-2020"])
    report = check(stage="formal_export", profile=profile)
    assert not report["passed"]
    assert any(b["code"] == "tender_pinned_unknown" for b in report["blockers"])
    assert all(d["code"] != "DB32/T 5081-2025" for d in report["selected"])


def test_export_requires_current_binding(monkeypatch):
    blocks = [{"block_id": "B", "standard_code": "GB 55030-2022"}]
    report = check_project(stage="content", profile=PROFILE, blocks=blocks)
    assert report["passed"]
    params = dict(stage="formal_export", profile=PROFILE, blocks=blocks)
    assert not check_project(**params)["passed"]
    params["expected_digest"] = report["digest"]
    assert check_project(**params)["passed"]
    changed = deepcopy(selector.load_seed_records())
    changed["versions"][0]["note"] = "模拟版本更新"
    monkeypatch.setattr(selector, "load_seed_records", lambda: changed)
    stale = check_project(**params)
    assert not stale["passed"]
    assert any(b["code"] == "standards_binding_stale" for b in stale["blockers"])


def test_missing_profile_only_skips_unreferenced_legacy_projects():
    params = dict(stage="formal_export", profile=None)
    assert check_project(**params, blocks=[])["skipped"]
    assert not check_project(**params, blocks=[{"clause_no": "5.0.8"}])["passed"]
    assert not check_project(**params, blocks=[], expected_digest="old")["passed"]
    assert not check_project(**params, blocks=[{"code": "GB 55030-2022"}])["passed"]


@pytest.mark.parametrize("stage", ["selection", "content", "formal_export"])
def test_numeric_reference_requires_located_evidence(stage):
    ref = {"code": "GB 55030-2022", "clause_no": "9.9.9", "value": 0, "unit": "mm"}
    for report in (
        check(stage=stage, profile=PROFILE, blocks=[ref]),
        check(stage=stage, profile=dict(PROFILE, cited_clauses=[ref])),
        check_project(stage=stage, profile=PROFILE, blocks=[ref]),
    ):
        assert not report["passed"]
        assert any(b["code"] == "summary_only_numeric" for b in report["blockers"])
    for fn in (check_project, check):
        report = fn(stage=stage, profile=PROFILE, blocks=[dict(ref, code="")])
        assert any(b["code"] == "standard_code_missing" for b in report["blockers"])


def test_numeric_reference_matches_evidence_and_conditions():
    standard = next(v for v in selector.load_seed_records()["versions"] if v["code"] == "GB 55030-2022")
    ref = {"code": standard["code"], "clause_no": "9.9.9", "value": 2, "unit": "mm"}
    clause = dict(ref, standard_id=standard["standard_id"], review_status="verified",
                  page=12, excerpt_summary="合成测试条文")
    params = dict(stage="content", profile=PROFILE, blocks=[ref])
    assert check(**params, clauses=[clause])["passed"]
    for overrides in ({"page": None}, {"review_status": "pending_review"}, {"value": 1},
                      {"unit": "cm"}, {"exclude_conditions": {"unknown": True}}):
        assert not check(**params, clauses=[{**clause, **overrides}])["passed"]
