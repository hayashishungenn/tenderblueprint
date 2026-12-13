"""S44 审查反例：固定版本日期门、无实施日、过渡目标地域门、局部废止。"""

from __future__ import annotations

import json
from pathlib import Path

from tenderblueprint.standards import check, select
from tenderblueprint.standards.seed import load_seed_records

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "s44" / "profiles.json").read_text(encoding="utf-8")
)


def _profile(key: str, **overrides) -> dict:
    profile = dict(FIXTURES[key])
    profile.pop("note", None)
    profile.update(overrides)
    return profile


def test_pinned_version_without_decision_date_is_pending() -> None:
    profile = _profile("shanghai_decoration_after", tender_pinned_codes=["DG/TJ08-2135-2025"])
    profile.pop("decision_date", None)
    result = select(profile)
    assert not result["selected"]
    assert any(item.get("code") == "missing_decision_date" for item in result["issues"])
    assert result["pending"]
    gate = check(stage="formal_export", result=result, checked_at="2026-12-13")
    assert gate["passed"] is False


def test_version_without_effective_date_is_not_selected() -> None:
    records = load_seed_records()
    versions = [dict(item) for item in records["versions"]]
    target = next(
        item for item in versions if item.get("code") == "DG/TJ08-2135-2025"
    )
    target["effective_date"] = ""
    result = select(
        _profile("shanghai_decoration_after"),
        versions=versions,
        changes=records["changes"],
        clauses=records["clauses"],
    )
    assert "DG/TJ08-2135-2025" not in [item["code"] for item in result["selected"]]
    assert any(
        item.get("code") == "DG/TJ08-2135-2025" for item in result["pending"]
    )


def test_local_repeal_marks_selected_clause_ref() -> None:
    records = load_seed_records()
    versions = list(records["versions"])
    gb50300 = next(item for item in versions if item.get("code") == "GB 50300-2013")
    clauses = list(records["clauses"]) + [
        {
            "clause_id": f"SYN-CL-{no}",
            "standard_id": gb50300["standard_id"],
            "standard_code": gb50300["code"],
            "clause_no": no,
            "chapter": "5",
            "discipline": "质量验收",
            "process": "验收",
            "project_types": [],
            "include_conditions": {},
            "exclude_conditions": {},
            "page": 12,
            "printed_page": 10,
            "unit": None,
            "value": None,
            "excerpt_summary": "合成条文摘要",
            "review_status": "verified",
        }
        for no in ("5.0.8", "6.0.6")
    ]
    result = select(
        {
            "project_id": "SYN-QUALITY",
            "lot_id": "LOT-1",
            "region": "上海",
            "decision_date": "2024-01-01",
            "disciplines": ["质量验收"],
            "building_use": "办公楼",
            "construction_type": "新建",
        },
        versions=versions,
        changes=records["changes"],
        clauses=clauses,
    )
    refs = [
        item
        for item in result["clause_index"]
        if item.get("standard_code") == "GB 50300-2013"
        and item.get("clause_no") in ("5.0.8", "6.0.6")
    ]
    assert refs
    assert all(item["status"] == "repealed" for item in refs)
