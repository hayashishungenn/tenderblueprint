"""score 命令：评分规则、封顶/互斥与报告。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.evaluation.report import EvaluationError, build_scoring_report
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, rules: dict | None = None) -> Path:
    init_project(tmp_path, name="评分测试")
    write_json(
        tmp_path / "data" / "criteria.json",
        [
            {"criterion_id": "a", "rule_text": "方案完整性", "max_score": 5, "kind": "subjective", "group": "g", "score_low": 4, "score_high": 4, "evidence_ids": ["ev-1"], "status": "scored"},
            {"criterion_id": "b", "rule_text": "工程针对性", "max_score": 5, "kind": "subjective", "group": "g", "score_low": 5, "score_high": 5, "evidence_ids": ["ev-2"], "status": "scored"},
        ],
    )
    source = tmp_path / "input" / "sample.txt"
    source.write_text("合成资料", encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    write_json(tmp_path / "data" / "sources.json", [
        {"source_id": "s", "path": "input/sample.txt", "type": "txt", "sha256": digest}
    ])
    write_json(tmp_path / "data" / "evidence.json", [
        {"evidence_id": eid, "source_id": "s", "locator": {"page": 1},
         "review_status": "verified", "source_sha256": digest}
        for eid in ("ev-1", "ev-2")
    ])
    if rules is not None:
        write_json(tmp_path / "data" / "scoring_rules.json", rules)
    return tmp_path


def test_group_max_total(tmp_path) -> None:
    project = make_project(
        tmp_path,
        {"declared_total": 5, "groups": [{"group_id": "g", "mode": "max"}]},
    )
    report = build_scoring_report(project)
    assert report["total_max"] == 5
    assert report["certain_score"] == 5
    assert report["blockers"] is False
    assert (project / "review" / "scoring-report.json").is_file()
    assert load_state(project)["stages"]["evaluation"]["status"] == "in_progress"


def test_total_mismatch_blocks(tmp_path) -> None:
    project = make_project(
        tmp_path,
        {"declared_total": 10, "groups": [{"group_id": "g", "mode": "max"}]},
    )
    report = build_scoring_report(project)
    assert report["blockers"] is True
    assert any(i["code"] == "total_mismatch" for i in report["issues"])
    assert load_state(project)["stages"]["evaluation"]["status"] == "needs_review"


def test_missing_criteria_rejected(tmp_path) -> None:
    init_project(tmp_path)
    (tmp_path / "data" / "criteria.json").unlink()
    with pytest.raises(EvaluationError) as exc:
        build_scoring_report(tmp_path)
    assert exc.value.code == "file_missing"


def test_invalid_rules_schema(tmp_path) -> None:
    project = make_project(tmp_path, {"declared_total": -1})
    with pytest.raises(EvaluationError) as exc:
        build_scoring_report(project)
    assert exc.value.code == "rules_schema"


def test_score_cli_strict(tmp_path, capsys) -> None:
    project = make_project(
        tmp_path,
        {"declared_total": 10, "groups": [{"group_id": "g", "mode": "max"}]},
    )
    assert main(["score", "--project", str(project), "--json"]) == 0
    capsys.readouterr()
    assert main(["score", "--project", str(project), "--strict"]) == 1


@pytest.mark.parametrize("case", [
    "unknown_id", "no_evidence", "rejected", "unverified", "no_source", "unparseable",
    "new_source", "needs_evidence", "unknown", "mixed",
])
def test_unverified_claim_not_certain(tmp_path, case) -> None:
    project = make_project(tmp_path)
    data = project / "data"
    b = json.loads((data / "criteria.json").read_text(encoding="utf-8"))[1]
    ev = json.loads((data / "evidence.json").read_text(encoding="utf-8"))
    src = json.loads((data / "sources.json").read_text(encoding="utf-8"))
    if case == "unknown_id":
        b.update(status="needs_evidence", evidence_ids=["not-found"])
    elif case == "no_evidence":
        b.pop("evidence_ids")
    elif case == "rejected":
        ev[1]["review_status"] = "rejected"
    elif case == "unverified":
        ev[1].pop("review_status")
    elif case == "no_source":
        src.clear()
    elif case == "unparseable":
        src[0]["status"] = "unparseable"
    elif case == "new_source":
        src[0]["sha256"] = "0" * 64
    elif case == "mixed":
        b["evidence_ids"].append("ev-1")
        ev[0]["review_status"] = "needs_check"
    else:
        b["status"] = case
    write_json(data / "criteria.json", [b])
    write_json(data / "evidence.json", ev)
    write_json(data / "sources.json", src)
    result = build_scoring_report(project)
    assert result["certain_score"] == result["conservative_low"] == result["coverage"] == 0
    assert result["optimistic_high"] == 5
    assert result["unknown_ids"] == ["b"]
    assert result["criteria"]["b"]["status"] == "needs_review"
    assert result["blockers"] and result["issues"][0]["code"] == "criterion_needs_review"
    assert main(["score", "--project", str(project), "--strict"]) == 1


@pytest.mark.parametrize("use_members", [False, True])
def test_group_cap_from_criteria(tmp_path, use_members) -> None:
    rules = {"groups": [{"group_id": "g", "members": ["a", "b"]}]} if use_members else {}
    path = make_project(tmp_path, rules) / "data" / "criteria.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    for item in items:
        item.update(group_cap=6, score_low=5, score_high=5)
        if use_members:
            item.pop("group")
    write_json(path, items)
    report = build_scoring_report(tmp_path)
    assert report["total_max"] == report["certain_score"] == report["optimistic_high"] == 6
    assert report["coverage"] == 1 and not report["blockers"]


@pytest.mark.parametrize("rule", [True, False])
def test_conflicting_group_cap_from_criteria(tmp_path, rule) -> None:
    rules = {"groups": [{"group_id": "g", "cap": 7}]} if rule else {}
    path = make_project(tmp_path, rules) / "data" / "criteria.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    items[0]["group_cap"] = 6
    items[1]["group_cap"] = 6 if rule else 7
    write_json(path, items)
    with pytest.raises(EvaluationError) as caught:
        build_scoring_report(tmp_path)
    assert caught.value.code == "conflicting_group_cap"


def test_explicit_zero_precision(tmp_path) -> None:
    path = make_project(tmp_path, {"precision": 0}) / "data" / "criteria.json"
    item = json.loads(path.read_text(encoding="utf-8"))[0]
    item.update(score_low=3.5, score_high=3.5)
    write_json(path, [item])
    result = build_scoring_report(tmp_path)
    assert result["certain_score"] == result["optimistic_high"] == 4


def test_unknown_draft_keeps_full_interval_without_coverage(tmp_path) -> None:
    path = make_project(tmp_path) / "data" / "criteria.json"
    item = json.loads(path.read_text(encoding="utf-8"))[0]
    item.update(status="unknown", evidence_ids=[], score_low=0, score_high=5)
    write_json(path, [item])
    report = build_scoring_report(tmp_path)
    assert report["coverage"] == 0 and report["unknown_ids"] == ["a"]
    assert report["criteria"]["a"]["score_low"] == 0
    assert report["criteria"]["a"]["score_high"] == 5
    assert report["issues"][0]["severity"] == "warning"


def test_zero_group_cap_is_enforced(tmp_path) -> None:
    path = make_project(tmp_path) / "data" / "criteria.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    items[0]["group_cap"] = 0
    write_json(path, items)
    report = build_scoring_report(tmp_path)
    assert report["total_max"] == report["certain_score"] == report["optimistic_high"] == 0


def test_invalid_empty_rules_array_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(project / "data" / "scoring_rules.json", [])
    with pytest.raises(EvaluationError) as caught:
        build_scoring_report(project)
    assert caught.value.code == "rules_schema"
