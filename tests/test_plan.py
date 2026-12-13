"""进度与资源计划测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.planning.plan import PlanError, build_plan
from tenderblueprint.schema import validate_project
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


CALENDAR = {
    "calendar_id": "std",
    "name": "标准日历",
    "workweek": [1, 2, 3, 4, 5],
    "holidays": [{"date": "2026-12-14", "name": "调休"}],
    "extra_workdays": ["2026-12-12"],
}


def test_calendar_dates_skip_holiday_and_use_extra_workday(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    write_json(project / "data" / "calendars.json", [CALENDAR])
    report = build_plan(project, start_date="2026-12-11", calendar_id="std")
    info = report["calendar"]
    assert info["project_start_date"] == "2026-12-11"
    assert info["project_finish_date"] == "2026-12-18"
    rows = {row["id"]: row for row in report["activities"]}
    assert (rows["A"]["start_date"], rows["A"]["finish_date"]) == (
        "2026-12-11",
        "2026-12-15",
    )
    assert (rows["B"]["start_date"], rows["B"]["finish_date"]) == (
        "2026-12-16",
        "2026-12-17",
    )
    assert rows["D"]["start_date"] == "2026-12-12"
    peak = report["resource_summary"]["peaks"]["labor"]
    assert peak["peak_date"] == "2026-12-11"
    assert report["resource_summary"]["totals"]["labor"]["peak_date"] == "2026-12-11"

    schedule = json.loads((project / "plans" / "schedule.json").read_text("utf-8"))
    assert schedule["calendar"]["calendar_id"] == "std"
    histogram = json.loads(
        (project / "plans" / "resource-plan.json").read_text("utf-8")
    )
    assert any(item.get("date") == "2026-12-11" for item in histogram["series"])
    csv_text = (project / "plans" / "schedule.csv").read_text(encoding="utf-8-sig")
    assert "start_date" in csv_text and "2026-12-11" in csv_text
    hist_csv = (project / "plans" / "resource-histogram.csv").read_text(
        encoding="utf-8-sig"
    )
    assert "date" in hist_csv and "2026-12-11" in hist_csv
    validation = validate_project(project)
    assert validation["valid"] is True, validation["errors"]


def test_calendar_start_adjusted_to_next_workday(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    write_json(project / "data" / "calendars.json", [CALENDAR])
    report = build_plan(project, start_date="2026-12-13", calendar_id="std")
    assert report["calendar"]["project_start_date"] == "2026-12-15"
    assert report["calendar_warnings"][0]["code"] == "start_date_adjusted"


def test_calendar_requires_start_date_and_ambiguous(tmp_path) -> None:
    project = make_plan_project(tmp_path)
    write_json(project / "data" / "calendars.json", [CALENDAR])
    with pytest.raises(PlanError) as exc:
        build_plan(project, calendar_id="std")
    assert exc.value.code == "start_date_required"

    write_json(
        project / "data" / "calendars.json",
        [CALENDAR, dict(CALENDAR, calendar_id="night")],
    )
    with pytest.raises(PlanError) as exc:
        build_plan(project, start_date="2026-12-11")
    assert exc.value.code == "calendar_ambiguous"

    # T21：std 默认 + B 使用 night（同结构日历）走多日历路径，日期与单日历一致
    activities = [dict(item) for item in ACTIVITIES]
    activities[1] = dict(activities[1], calendar_id="night")
    write_json(project / "data" / "activities.json", activities)
    report = build_plan(project, start_date="2026-12-11", calendar_id="std")
    assert report["multi_calendar"] is True
    assert isinstance(report["calendar_info"], list)
    rows = {row["id"]: row for row in report["activities"]}
    assert rows["B"]["calendar_id"] == "night"
    assert rows["A"]["calendar_id"] == "std"
    assert (rows["A"]["start_date"], rows["A"]["finish_date"]) == (
        "2026-12-11",
        "2026-12-15",
    )
    assert (rows["B"]["start_date"], rows["B"]["finish_date"]) == (
        "2026-12-16",
        "2026-12-17",
    )


def test_plan_cli_accepts_calendar(tmp_path, capsys) -> None:
    project = make_plan_project(tmp_path)
    write_json(project / "data" / "calendars.json", [CALENDAR])
    code = main(
        [
            "plan",
            "--project",
            str(project),
            "--start-date",
            "2026-12-11",
            "--calendar",
            "std",
        ]
    )
    assert code == 0
    assert "2026-12-11" in capsys.readouterr().out


def test_leveling_preserves_prior_moves_with_explicit_intervals(tmp_path) -> None:
    init_project(tmp_path, name="连续平移")
    loads = {"A": 2, "B": 4, "C": 3}
    write_json(
        tmp_path / "data" / "activities.json",
        [{"id": aid, "name": aid, "duration_days": 1} for aid in loads]
        + [{"id": "D", "name": "D", "duration_days": 2}],
    )
    write_json(
        tmp_path / "data" / "resource_assignments.json",
        [
            {"assignment_id": f"r{aid}", "activity_id": aid, "resource_kind": "labor",
             "trade": "管道工", "quantity": qty, "unit": "人", "start_day": 0, "end_day": 1}
            for aid, qty in loads.items()
        ],
    )
    write_json(
        tmp_path / "data" / "resource_limits.json",
        [{"limit_id": "max", "resource_kind": "labor", "max_quantity": 5, "unit": "人"}],
    )
    leveling = build_plan(tmp_path, level_resources=True)["resource_leveling"]
    daily = [0, 0]
    for row in leveling["activities"]:
        daily[row["leveled_start"]] += loads.get(row["id"], 0)
    # 局部搜索先后移动 A、B，只能降至 6 人，仍需如实报告 1 项超限。
    assert daily == [3, 6]
    assert leveling["leveled"]["peak_max"] == max(daily)
    assert leveling["leveled"]["violations"] == 1


def test_resource_leveling_reduces_peak_without_changing_duration(tmp_path) -> None:
    init_project(tmp_path, name="资源平衡测试")
    project = tmp_path
    write_json(
        project / "data" / "activities.json",
        [
            {"id": "A", "name": "作业 A", "duration_days": 3},
            {
                "id": "B",
                "name": "作业 B",
                "duration_days": 2,
                "predecessors": [{"id": "A", "type": "SS"}],
            },
            {"id": "C", "name": "关键作业", "duration_days": 5},
        ],
    )
    write_json(
        project / "data" / "resource_assignments.json",
        [
            {"assignment_id": "r1", "activity_id": "A", "resource_kind": "labor", "trade": "管道工", "quantity": 5, "unit": "人"},
            {"assignment_id": "r2", "activity_id": "B", "resource_kind": "labor", "trade": "管道工", "quantity": 3, "unit": "人"},
            {"assignment_id": "r3", "activity_id": "C", "resource_kind": "labor", "trade": "管道工", "quantity": 1, "unit": "人"},
        ],
    )
    write_json(
        project / "data" / "resource_limits.json",
        [{"limit_id": "lim-1", "resource_kind": "labor", "max_quantity": 6, "unit": "人"}],
    )
    report = build_plan(project, level_resources=True)
    assert report["blockers"] is True
    leveling = report["resource_leveling"]
    assert leveling["status"] == "improved"
    assert leveling["baseline"]["violations"] == 1
    assert leveling["leveled"]["violations"] == 0
    assert leveling["leveled"]["peak_max"] <= 6
    assert report["project_duration_workdays"] == 5
    moved = {item["id"]: item for item in leveling["moved_activities"]}
    assert moved["B"]["leveled_start"] == 3
    assert moved["B"]["delta"] == 3
    assert (project / "plans" / "resource-leveling.json").is_file()
    assert load_state(project)["stages"]["planning"]["artifacts"][-1]["artifact_id"] == "resource-leveling"
    assert main(["plan", "--project", str(project), "--level-resources", "--json"]) == 0
