"""review 评审计划与 P0/P1 闸门测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.evaluation.review import ReviewError, build_review_plan
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, issues: list[dict] | None = None) -> Path:
    init_project(tmp_path, name="评审测试")
    write_json(tmp_path / "data" / "issues.json", issues or [])
    return tmp_path


def add_artifacts(project: Path) -> None:
    for rel in (
        "build/document/main.pdf",
        "review/scoring-report.json",
        "analysis/response-matrix.json",
        "build/document/page-index.json",
    ):
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")


def test_review_plan_tasks(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_review_plan(project)
    assert len(report["tasks"]) == 8
    assert report["blockers"] is True  # 缺正式 PDF
    assert "document_pdf" in report["missing_artifacts"]
    assert (project / "review" / "review-plan.json").is_file()
    assert load_state(project)["stages"]["review"]["status"] == "needs_review"


def test_open_p1_blocks(tmp_path) -> None:
    project = make_project(
        tmp_path,
        [
            {
                "issue_id": "i-1",
                "priority": "P1",
                "description": "缺少设备进场路线",
                "status": "open",
            }
        ],
    )
    add_artifacts(project)
    report = build_review_plan(project)
    assert report["blockers"] is True
    assert report["blocking_issues"][0]["issue_id"] == "i-1"


def test_fixed_issues_and_artifacts_pass(tmp_path) -> None:
    project = make_project(
        tmp_path,
        [
            {
                "issue_id": "i-1",
                "priority": "P0",
                "description": "已整改",
                "status": "fixed",
            }
        ],
    )
    add_artifacts(project)
    report = build_review_plan(project)
    assert report["blockers"] is False
    assert load_state(project)["stages"]["review"]["status"] == "in_progress"


def test_invalid_issue_schema(tmp_path) -> None:
    project = make_project(tmp_path, [{"issue_id": "x"}])
    with pytest.raises(ReviewError) as exc:
        build_review_plan(project)
    assert exc.value.code == "issue_schema"


def test_review_cli_strict(tmp_path, capsys) -> None:
    project = make_project(
        tmp_path,
        [{"issue_id": "i-1", "priority": "P1", "description": "未整改", "status": "open"}],
    )
    assert main(["review", "--project", str(project), "--json"]) == 0
    capsys.readouterr()
    assert main(["review", "--project", str(project), "--strict"]) == 1
