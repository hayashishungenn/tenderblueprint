"""进度与资源计划测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.planning.plan import PlanError, build_plan
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


ACTIVITIES = [
    {"id": "A", "name": "施工准备", "duration_days": 3},
    {
        "id": "B",
        "name": "主干管安装",
        "duration_days": 2,
        "predecessors": [{"id": "A", "type": "FS"}],
    },
    {
        "id": "C",
        "name": "调试验收",
        "duration_days": 1,
        "predecessors": [{"id": "B", "type": "FS"}],
    },
    {
        "id": "D",
        "name": "预留预埋",
        "duration_days": 2,
        "predecessors": [{"id": "A", "type": "SS", "lag_days": 1}],
    },
]

ASSIGNMENTS = [
    {
        "assignment_id": "r1",
        "activity_id": "A",
        "resource_kind": "labor",
        "trade": "管道工",
        "quantity": 5,
        "unit": "人",
    },
    {
        "assignment_id": "r2",
        "activity_id": "B",
        "resource_kind": "labor",
        "trade": "管道工",
        "quantity": 3,
        "unit": "人",
    },
    {
        "assignment_id": "r3",
        "activity_id": "C",
        "resource_kind": "management",
        "trade": "调试工程师",
        "quantity": 1,
        "unit": "人",
    },
    {
        "assignment_id": "r4",
        "activity_id": "C",
        "resource_kind": "equipment",
        "trade": "调试设备",
        "quantity": 2,
        "unit": "套",
    },
]


def make_plan_project(tmp_path: Path, limit: float | None = 6) -> Path:
    init_project(tmp_path, name="计划测试")
    write_json(tmp_path / "data" / "activities.json", ACTIVITIES)
    write_json(tmp_path / "data" / "resource_assignments.json", ASSIGNMENTS)
    if limit is not None:
        write_json(
            tmp_path / "data" / "resource_limits.json",
            [
                {
                    "limit_id": "lim-1",
                    "resource_kind": "labor",
                    "max_quantity": limit,
                    "unit": "人",
                }
            ],
        )
    return tmp_path


def test_plan_outputs_cpm_and_resources(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    report = build_plan(project)
    assert report["project_duration_workdays"] == 6
    assert set(report["critical_activities"]) == {"A", "B", "C"}
    summary = report["resource_summary"]
    assert summary["peaks"]["labor"]["peak"] == 5
    assert summary["peaks"]["labor"]["peak_day"] == 1
    assert summary["peaks"]["management"]["peak"] == 1
    assert summary["totals"]["labor"]["quantity_days"] == 21
    assert summary["violations"] == []
    assert report["blockers"] is False

    assert (project / "plans" / "schedule.json").is_file()
    assert (project / "plans" / "schedule.csv").is_file()
    assert (project / "plans" / "resource-plan.json").is_file()
    assert (project / "plans" / "resource-histogram.csv").is_file()
    csv_text = (project / "plans" / "schedule.csv").read_text(encoding="utf-8-sig")
    assert "施工准备" in csv_text and "调试验收" in csv_text
    state = load_state(project)
    assert state["stages"]["planning"]["status"] == "in_progress"


def test_resource_limit_violation_blocks_strict(tmp_path, capsys) -> None:
    project = make_plan_project(tmp_path, limit=2)
    report = build_plan(project)
    assert report["blockers"] is True
    assert report["resource_summary"]["violations"][0]["code"] == "resource_limit_exceeded"
    assert load_state(project)["stages"]["planning"]["status"] == "needs_review"
    assert main(["plan", "--project", str(project), "--json"]) == 0
    capsys.readouterr()
    assert main(["plan", "--project", str(project), "--strict"]) == 1


def test_assignment_outside_activity_is_warning(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    assignments = [dict(ASSIGNMENTS[0], start_day=4, end_day=5)]
    write_json(project / "data" / "resource_assignments.json", assignments)
    report = build_plan(project)
    assert report["blockers"] is False
    codes = {w["code"] for w in report["resource_summary"]["warnings"]}
    assert "assignment_outside_activity" in codes


def test_cycle_is_rejected(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    write_json(
        project / "data" / "activities.json",
        [
            {"id": "A", "duration_days": 1, "predecessors": [{"id": "B"}]},
            {"id": "B", "duration_days": 1, "predecessors": [{"id": "A"}]},
        ],
    )
    with pytest.raises(PlanError) as exc:
        build_plan(project)
    assert exc.value.code == "cpm_cycle_detected"


def test_empty_activities_rejected(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    write_json(project / "data" / "activities.json", [])
    with pytest.raises(PlanError) as exc:
        build_plan(project)
    assert exc.value.code == "no_activities"


def test_invalid_activity_schema_rejected(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    write_json(
        project / "data" / "activities.json",
        [{"id": "A", "duration_days": "三天"}],
    )
    with pytest.raises(PlanError) as exc:
        build_plan(project)
    assert exc.value.code == "invalid_activity"


def test_plan_cli_cycle_exit_code(tmp_path, capsys) -> None:
    project = make_plan_project(tmp_path)
    write_json(
        project / "data" / "activities.json",
        [
            {"id": "A", "duration_days": 1, "predecessors": [{"id": "B"}]},
            {"id": "B", "duration_days": 1, "predecessors": [{"id": "A"}]},
        ],
    )
    assert main(["plan", "--project", str(project), "--json"]) == 1


def test_failed_replan_removes_stale_outputs(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    build_plan(project)
    assert (project / "plans" / "schedule.json").is_file()
    write_json(
        project / "data" / "activities.json",
        [
            {"id": "A", "duration_days": 1, "predecessors": [{"id": "B"}]},
            {"id": "B", "duration_days": 1, "predecessors": [{"id": "A"}]},
        ],
    )
    with pytest.raises(PlanError):
        build_plan(project)
    assert not (project / "plans" / "schedule.json").exists()
    assert not (project / "plans" / "schedule.csv").exists()
