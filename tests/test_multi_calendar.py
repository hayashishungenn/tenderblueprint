"""T21 多日历排程测试（手算样本）。

日期锚点：2026-12-07 周一，12 月 11 日周五，12 日周六，13 日周日，14 日周一。
口径见 ADR-0035 / planning.multi_calendar 模块说明。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from tenderblueprint.planning.cpm import Activity, Dependency, DependencyType
from tenderblueprint.planning.multi_calendar import (
    MultiCalendarError,
    _forward_candidate_start,
    compute_multi_calendar,
    finish_from_start,
    shift_workdays,
    workdays_between,
)
from tenderblueprint.planning.plan import PlanError, build_plan
from tenderblueprint.planning.work_calendar import WorkCalendar
from tenderblueprint.workflow.state import init_project

FIVE = WorkCalendar(
    calendar_id="five", workweek=frozenset({1, 2, 3, 4, 5}), name="五天周"
)
SIX = WorkCalendar(
    calendar_id="six",
    workweek=frozenset({1, 2, 3, 4, 5, 6}),
    name="六天周",
)
CALS = {"five": FIVE, "six": SIX}
MON = date(2026, 12, 7)


def act(aid, dur, cal, preds=(), milestone=False):
    return Activity(
        id=aid,
        duration=dur,
        predecessors=tuple(
            Dependency(predecessor_id=p, type=t, lag=lag) for p, t, lag in preds
        ),
        milestone=milestone,
        calendar_id=cal,
    )


def run(activities, start=MON, default="five"):
    return compute_multi_calendar(activities, CALS, start, default)


def dates(result):
    return {
        aid: (t.start_date.isoformat(), t.finish_date.isoformat())
        for aid, t in result.activities.items()
    }


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- 日历原语 ----------


def test_shift_and_workdays_between():
    assert shift_workdays(FIVE, date(2026, 12, 11), 1) == date(2026, 12, 14)
    assert shift_workdays(FIVE, date(2026, 12, 14), -1) == date(2026, 12, 11)
    assert shift_workdays(SIX, date(2026, 12, 11), 1) == date(2026, 12, 12)
    assert shift_workdays(SIX, date(2026, 12, 12), 0) == date(2026, 12, 12)
    assert workdays_between(FIVE, date(2026, 12, 11), date(2026, 12, 14)) == 1
    assert workdays_between(SIX, date(2026, 12, 11), date(2026, 12, 14)) == 2
    assert workdays_between(FIVE, date(2026, 12, 14), date(2026, 12, 11)) == -1


# ---------- FS 链（5 天 vs 6 天）与后推时差 ----------


def test_fs_chain_five_six_five_and_backward_float():
    result = run(
        [
            act("A", 3, "five"),
            act("B", 2, "six", [("A", "FS", 0)]),
            act("C", 1, "five", [("B", "FS", 0)]),
        ]
    )
    d = dates(result)
    assert d["A"] == ("2026-12-07", "2026-12-09")
    assert d["B"] == ("2026-12-10", "2026-12-11")
    assert d["C"] == ("2026-12-14", "2026-12-14")
    assert result.project_finish_date.isoformat() == "2026-12-14"
    # B 可在六天周上滑到周六（12 日完成、后继周一仍可开始），本历总时差 1
    assert result.activities["B"].total_float_days == 1
    assert result.activities["B"].critical is False
    # A 亦可单独后滑 1 个五天周工作日（08 开始、10 完成，B 仍可 11 日开始），总时差 1
    assert result.activities["A"].total_float_days == 1
    assert result.activities["C"].total_float_days == 0
    assert set(result.critical_activities) == {"C"}
    assert result.activities["A"].free_float_days == 0
    assert result.activities["B"].free_float_days == 1
    # 最迟日期
    assert result.activities["B"].late_finish_date.isoformat() == "2026-12-12"
    assert result.activities["B"].late_start_date.isoformat() == "2026-12-11"


def test_holiday_and_extra_workday_in_own_calendar():
    five_h = WorkCalendar(
        calendar_id="five",
        workweek=frozenset({1, 2, 3, 4, 5}),
        holidays=frozenset({date(2026, 12, 9)}),
        extra_workdays=frozenset({date(2026, 12, 12)}),
    )
    result = compute_multi_calendar(
        [
            act("A", 3, "five"),
            act("B", 1, "six", [("A", "FS", 0)]),
            act("C", 1, "five", [("B", "FS", 0)]),
        ],
        {"five": five_h, "six": SIX},
        MON,
        "five",
    )
    d = dates(result)
    # 五天周跳过 9 日假、含 12 日调休补班：A = 7,8,10,11 中前 3 个? 工期 3 → 7,8,10
    # 注：finish = start 推进 duration-1 个工作日 = 10 日
    assert d["A"] == ("2026-12-07", "2026-12-10")
    # B（六天周）FS：严格晚于 10 日的六天周工作日 = 11 日
    assert d["B"] == ("2026-12-11", "2026-12-11")
    # C（五天周，含 12 日补班）FS：严格晚于 B 完成日 11 日的五天周工作日 = 12 日（补班）
    assert d["C"] == ("2026-12-12", "2026-12-12")


def test_milestone_duration_zero():
    result = run(
        [
            act("A", 2, "five"),
            act("M", 0, "six", [("A", "FS", 0)], milestone=True),
            act("B", 1, "five", [("M", "FS", 0)]),
        ]
    )
    d = dates(result)
    assert d["A"] == ("2026-12-07", "2026-12-08")
    assert d["M"] == ("2026-12-09", "2026-12-09")
    assert d["B"] == ("2026-12-10", "2026-12-10")
    assert result.activities["M"].total_float_days == 0
    assert set(result.critical_activities) == {"A", "M", "B"}


# ---------- FS/SS/FF/SF 与正负 lag ----------


def test_fs_positive_and_negative_lag():
    # FS lag +1：A 完成 09 日，六历移 +1 = 10 日，严格晚于 10 日的第一工作日 = 11 日开始，六历 11、12 日完成
    result = run([act("A", 3, "five"), act("B", 2, "six", [("A", "FS", 1)])])
    assert dates(result)["B"] == ("2026-12-11", "2026-12-12")
    # FS lag -1：shift 六历 (9日,-1)=8日，严格晚于 8 日 = 9 日开始
    result = run([act("A", 3, "five"), act("B", 2, "six", [("A", "FS", -1)])])
    assert dates(result)["B"] == ("2026-12-09", "2026-12-10")


@pytest.mark.parametrize("kind", ["FS", "SS", "FF", "SF"])
def test_lag_allows_saturday_predecessor_before_monday(kind):
    sat = date(2026, 12, 12)
    result = run([act("A", 1, "six"), act("B", 1, "five", [("A", kind, 1)])], sat)
    a, b = result.activities["A"], result.activities["B"]
    assert b.start_date == date(2026, 12, 15 if kind == "FS" else 14)
    assert a.start_date == a.late_start_date == a.free_latest_start_date == sat
    assert a.total_float_days == a.free_float_days == 0
    assert all(issue["severity"] == "info" for issue in result.issues)


@pytest.mark.parametrize("kind", list(DependencyType))
@pytest.mark.parametrize("lag", [-2, -1, 0, 1, 2])
def test_backward_bounds_match_forward_enumeration(kind, lag):
    # 以前推逐日穷举独立核对最迟可行日，覆盖休息日、补班日和两种时差。
    special = WorkCalendar(
        calendar_id="special",
        workweek=FIVE.workweek,
        holidays=frozenset({date(2026, 12, 14)}),
        extra_workdays=frozenset({date(2026, 12, 13)}),
    )
    result = compute_multi_calendar(
        [act("A", 2, "six"), act("B", 3, "special", [("A", kind, lag)]),
         act("C", 8, "six")],
        {"six": SIX, "special": special}, date(2026, 12, 11), "six",
    )
    a, b = result.activities["A"], result.activities["B"]
    for limit, expected in (
        (b.start_date, a.free_latest_start_date),
        (b.late_start_date, a.late_start_date),
    ):
        feasible = []
        start = a.start_date
        while start <= result.project_finish_date:
            finish = finish_from_start(SIX, start, a.duration)
            candidate = _forward_candidate_start(kind, lag, start, finish, special, b.duration)
            if finish <= result.project_finish_date and candidate <= limit:
                feasible.append(start)
            start = shift_workdays(SIX, start, 1)
        assert expected == max(feasible)


def test_multiple_calendars_free_float_respects_project_finish():
    result = run([act("A", 10, "six"), act("B", 1, "five", [("A", "SS", -2)])])
    a = result.activities["A"]
    assert a.critical and a.free_float_days == a.total_float_days == 0
    assert a.free_latest_start_date == a.start_date


def test_ss_lag():
    # SS lag +1（六历）：前置 P 周五历开始 7 日，+1 六历工作日 = 8 日
    result = run([act("P", 4, "five"), act("S", 2, "six", [("P", "SS", 1)])])
    assert dates(result)["S"] == ("2026-12-08", "2026-12-09")
    # SS lag -2：P 经 A 后于 10 日开始，六历回退 2 = 8 日
    result = run(
        [
            act("A", 3, "five"),
            act("P", 4, "five", [("A", "FS", 0)]),
            act("S", 2, "six", [("P", "SS", -2)]),
        ]
    )
    assert dates(result)["P"] == ("2026-12-10", "2026-12-15")
    assert dates(result)["S"] == ("2026-12-08", "2026-12-09")


def test_ff_lag():
    # FF lag +1（六历）：P 完成 9 日，+1=10 日为 S 最早完成 → S 工期 3 反推开始 8 日
    result = run([act("P", 3, "five"), act("S", 3, "six", [("P", "FF", 1)])])
    assert dates(result)["S"] == ("2026-12-08", "2026-12-10")


def test_sf_positive_and_negative_lag():
    # SF lag +2（六历）：P 开始 7 日 +2 = 9 日为 S 最早完成，工期 2 反推开始 8 日
    result = run([act("P", 3, "five"), act("S", 2, "six", [("P", "SF", 2)])])
    assert dates(result)["S"] == ("2026-12-08", "2026-12-09")
    # SF lag -1（六历）：P 开始 9 日 -1 = 8 日为 S 最早完成，反推开始 7 日
    result = run(
        [
            act("A", 2, "five"),
            act("P", 3, "five", [("A", "FS", 0)]),
            act("S", 2, "six", [("P", "SF", -1)]),
        ]
    )
    assert dates(result)["P"] == ("2026-12-09", "2026-12-11")
    assert dates(result)["S"] == ("2026-12-07", "2026-12-08")


def test_independent_activity_float_and_project_start_adjustment():
    result = run([act("A", 4, "five"), act("X", 1, "six")])
    assert result.project_finish_date.isoformat() == "2026-12-10"
    assert result.activities["A"].total_float_days == 0
    # X 独立：ES 7 日（六历），LF = 项目完成日 10 日在本历对齐 → LS 10 日，时差=10-7 六历步数 3
    assert result.activities["X"].total_float_days == 3
    assert result.activities["X"].critical is False
    # 请求日为周日：五历顺延至周一并告警
    result = run([act("A", 1, "five")], start=date(2026, 12, 13))
    assert dates(result)["A"] == ("2026-12-14", "2026-12-14")
    assert any(
        w["code"] == "start_date_adjusted" and w["calendar_id"] == "five"
        for w in result.warnings
    )


def test_unknown_calendar_and_missing_default_unit():
    with pytest.raises(MultiCalendarError) as exc:
        compute_multi_calendar(
            [act("A", 1, "ghost")], CALS, MON, "five", {"A": "ghost"}
        )
    assert exc.value.code == "calendar_not_found"
    with pytest.raises(MultiCalendarError) as exc:
        compute_multi_calendar([act("A", 1, "five")], CALS, MON, "")
    assert exc.value.code == "calendar_required"


# ---------- plan 集成 ----------

FIVE_JSON = {"calendar_id": "five", "name": "五天周", "workweek": [1, 2, 3, 4, 5]}
SIX_JSON = {
    "calendar_id": "six",
    "name": "六天周",
    "workweek": [1, 2, 3, 4, 5, 6],
}


def make_multi_project(tmp_path: Path, activities, calendars=None) -> Path:
    init_project(tmp_path, name="多日历测试")
    write_json(tmp_path / "data" / "activities.json", activities)
    write_json(
        tmp_path / "data" / "calendars.json",
        calendars if calendars is not None else [FIVE_JSON, SIX_JSON],
    )
    return tmp_path


CHAIN = [
    {"id": "A", "name": "甲", "duration_days": 3, "calendar_id": "five"},
    {
        "id": "B",
        "name": "乙",
        "duration_days": 2,
        "calendar_id": "six",
        "predecessors": [{"id": "A", "type": "FS"}],
    },
    {
        "id": "C",
        "name": "丙",
        "duration_days": 1,
        "predecessors": [{"id": "B", "type": "FS"}],
    },
]


def test_plan_multi_calendar_output(tmp_path):
    project = make_multi_project(tmp_path, CHAIN)
    report = build_plan(project, start_date="2026-12-07", calendar_id="five")
    assert report["multi_calendar"] is True
    assert report["index_scope"] == "project_default_calendar"
    assert report["index_calendar_id"] == "five"
    assert report["lag_scope"] == "successor_calendar"
    assert isinstance(report["calendar_info"], list)
    assert {c["calendar_id"] for c in report["calendar_info"]} == {"five", "six"}
    # calendar 仍为默认日历对象（兼容 CLI 打印），内含 calendars 列表
    assert report["calendar"]["calendar_id"] == "five"
    assert report["calendar"]["project_finish_date"] == "2026-12-14"
    rows = {row["id"]: row for row in report["activities"]}
    assert rows["A"]["calendar_id"] == "five"
    assert rows["C"]["calendar_id"] == "five"  # 未标注 → --calendar 默认历
    assert rows["B"]["calendar_id"] == "six"
    assert (rows["A"]["start_date"], rows["A"]["finish_date"]) == (
        "2026-12-07",
        "2026-12-09",
    )
    assert (rows["B"]["start_date"], rows["B"]["finish_date"]) == (
        "2026-12-10",
        "2026-12-11",
    )
    assert (rows["C"]["start_date"], rows["C"]["finish_date"]) == (
        "2026-12-14",
        "2026-12-14",
    )
    assert rows["B"]["total_float_days"] == 1
    assert rows["B"]["late_start_date"] == "2026-12-11"
    assert rows["B"]["late_finish_date"] == "2026-12-12"
    # 整数索引为项目默认（five）口径：A es=0/ef=3，C es=5/ef=6
    assert (rows["A"]["es"], rows["A"]["ef"]) == (0, 3)
    assert (rows["C"]["es"], rows["C"]["ef"]) == (5, 6)
    assert report["project_duration_workdays"] == 6
    assert set(report["critical_activities"]) == {"C"}
    schedule = json.loads((project / "plans" / "schedule.json").read_text("utf-8"))
    assert schedule["multi_calendar"] is True
    csv_text = (project / "plans" / "schedule.csv").read_text(encoding="utf-8-sig")
    assert "calendar_id" in csv_text and "total_float_days" in csv_text


def test_plan_multi_missing_default_calendar_required(tmp_path):
    activities = [
        {"id": "A", "duration_days": 1, "calendar_id": "five"},
        {
            "id": "B",
            "duration_days": 1,
            "calendar_id": "six",
            "predecessors": [{"id": "A", "type": "FS"}],
        },
    ]
    project = make_multi_project(tmp_path, activities)
    with pytest.raises(PlanError) as exc:
        build_plan(project, start_date="2026-12-07")
    assert exc.value.code == "calendar_required"


def test_plan_multi_default_calendar_id_named_default(tmp_path):
    calendars = [
        {"calendar_id": "default", "name": "默认五天", "workweek": [1, 2, 3, 4, 5]},
        SIX_JSON,
    ]
    activities = [
        {"id": "A", "duration_days": 1, "calendar_id": "default"},
        {
            "id": "B",
            "duration_days": 1,
            "calendar_id": "six",
            "predecessors": [{"id": "A", "type": "FS"}],
        },
    ]
    project = make_multi_project(tmp_path, activities, calendars)
    report = build_plan(project, start_date="2026-12-07")
    assert report["multi_calendar"] is True
    assert report["index_calendar_id"] == "default"


def test_plan_unknown_activity_calendar(tmp_path):
    activities = [{"id": "A", "duration_days": 1, "calendar_id": "ghost"}]
    project = make_multi_project(tmp_path, activities)
    with pytest.raises(PlanError) as exc:
        build_plan(project, start_date="2026-12-07", calendar_id="five")
    assert exc.value.code == "calendar_not_found"


def test_plan_multi_resources_by_calendar_date(tmp_path):
    project = make_multi_project(
        tmp_path,
        [
            {"id": "A", "duration_days": 3, "calendar_id": "five"},
            {
                "id": "B",
                "duration_days": 3,
                "calendar_id": "six",
                "predecessors": [{"id": "A", "type": "SS", "lag_days": 2}],
            },
        ],
    )
    write_json(
        project / "data" / "resource_assignments.json",
        [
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
        ],
    )
    report = build_plan(project, start_date="2026-12-07", calendar_id="five")
    summary = report["resource_summary"]
    assert summary["resource_calendar_scope"] == "calendar_date"
    # A: 7,8,9 日(5人)；B SS+2 六历开始 9 日至 11 日(3人)；重叠日 9 日峰值 8
    assert summary["peaks"]["labor"]["peak"] == 8
    assert summary["peaks"]["labor"]["peak_date"] == "2026-12-09"
    assert summary["totals"]["labor"]["quantity_days"] == 5 * 3 + 3 * 3
    resource = json.loads((project / "plans" / "resource-plan.json").read_text("utf-8"))
    assert resource["resource_calendar_scope"] == "calendar_date"
    assert any(
        row.get("date") == "2026-12-09" and row["quantity"] == 8.0
        for row in resource["series"]
    )


def test_plan_multi_leveling_not_implemented(tmp_path):
    project = make_multi_project(tmp_path, CHAIN)
    with pytest.raises(PlanError) as exc:
        build_plan(
            project,
            start_date="2026-12-07",
            calendar_id="five",
            level_resources=True,
        )
    assert exc.value.code == "multi_calendar_leveling_not_implemented"


def test_plan_multi_repeat_run_deterministic(tmp_path):
    project = make_multi_project(tmp_path, CHAIN)
    first = build_plan(project, start_date="2026-12-07", calendar_id="five")
    second = build_plan(project, start_date="2026-12-07", calendar_id="five")
    for key in ("activities", "critical_activities", "calendar", "calendar_info"):
        assert first[key] == second[key]
    on_disk = json.loads((project / "plans" / "schedule.json").read_text("utf-8"))
    assert on_disk["activities"] == second["activities"]


def test_plan_multi_start_on_weekend_adjusted_per_calendar(tmp_path):
    # 请求周六 12 日：five 顺延至周一 14 日，six 当日即工作日
    project = make_multi_project(
        tmp_path,
        [
            {"id": "A", "duration_days": 1, "calendar_id": "five"},
            {"id": "B", "duration_days": 1, "calendar_id": "six"},
        ],
    )
    report = build_plan(project, start_date="2026-12-12", calendar_id="five")
    rows = {row["id"]: row for row in report["activities"]}
    assert rows["A"]["start_date"] == "2026-12-14"
    assert rows["B"]["start_date"] == "2026-12-12"
    adjusted = [w for w in report["calendar_warnings"] if w["code"] == "start_date_adjusted"]
    assert {w["calendar_id"] for w in adjusted} == {"five"}
