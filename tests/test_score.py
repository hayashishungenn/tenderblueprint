"""score 命令：评分规则、封顶/互斥与报告。"""

from __future__ import annotations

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
