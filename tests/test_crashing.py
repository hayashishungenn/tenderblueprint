"""工期压缩（赶工）贪婪启发式测试：手算期望与逐日重算 CPM 对照。"""

from __future__ import annotations

import copy
import math

import pytest

from tenderblueprint.planning.cpm import Activity, Dependency
from tenderblueprint.planning.crashing import CrashingError, analyze_crashing


def act(aid: str, dur: int, *deps: Dependency) -> Activity:
    return Activity(id=aid, duration=dur, predecessors=tuple(deps))


def linear_activities() -> list[Activity]:
    return [act("A", 10), act("B", 5, Dependency("A", "FS"))]


def linear_options() -> dict:
    return {
        "A": {"min_duration_days": 7, "cost_per_day": 100},
        "B": {"min_duration_days": 2, "cost_per_day": 300},
    }


def test_linear_chain_compresses_cheapest_critical_activity() -> None:
    result = analyze_crashing(
        linear_activities(), linear_options(), target_project_duration=12
    )
    assert result["status"] == "target_met"
    assert result["original_duration"] == 15
    assert result["achieved_duration"] == 12
    assert result["reduction_days"] == 3
    assert result["total_cost"] == 300
    assert result["remaining_gap"] == 0
    assert result["critical_path_before"] == ["A", "B"]
    assert result["critical_path_after"] == ["A", "B"]
    assert result["heuristic"] == "greedy_cost_slope"
    assert result["not_optimal"] is True
    assert result["steps"] == [
        {
            "activity_id": "A",
            "from_duration": 10,
            "to_duration": 9,
            "project_duration_before": 15,
            "project_duration_after": 14,
            "incremental_cost": 100,
            "cumulative_cost": 100,
        },
        {
            "activity_id": "A",
            "from_duration": 9,
            "to_duration": 8,
            "project_duration_before": 14,
            "project_duration_after": 13,
            "incremental_cost": 100,
            "cumulative_cost": 200,
        },
        {
            "activity_id": "A",
            "from_duration": 8,
            "to_duration": 7,
            "project_duration_before": 13,
            "project_duration_after": 12,
            "incremental_cost": 100,
            "cumulative_cost": 300,
        },
    ]


def test_target_reduction_days_equivalent() -> None:
    result = analyze_crashing(
        linear_activities(), linear_options(), target_reduction_days=3
    )
    assert result["status"] == "target_met"
    assert result["achieved_duration"] == 12
    assert result["total_cost"] == 300
    assert result["effective_target_duration"] == 12


def test_parallel_critical_paths_require_compressing_both_branches() -> None:
    # A、B 并行各 5 天后汇合到 C(2 天)，原始工期 7 天。
    # 手算贪婪过程：压 A 后工期仍由 B 支决定（7 天），必须再压 B；
    # 两支交替各压 2 天（A 共 200、B 共 400）后工期降至 5 天。
    activities = [
        act("A", 5),
        act("B", 5),
        act("C", 2, Dependency("A", "FS"), Dependency("B", "FS")),
    ]
    options = {
        "A": {"min_duration_days": 3, "cost_per_day": 100},
        "B": {"min_duration_days": 3, "cost_per_day": 200},
        "C": {"min_duration_days": 2, "cost_per_day": 1000},
    }
    result = analyze_crashing(activities, options, target_project_duration=5)
    assert result["status"] == "target_met"
    assert result["original_duration"] == 7
    assert result["achieved_duration"] == 5
    assert result["reduction_days"] == 2
    assert result["total_cost"] == 600
    assert result["critical_path_before"] == ["A", "B", "C"]
    assert result["critical_path_after"] == ["A", "B", "C"]
    assert [(s["activity_id"], s["project_duration_after"]) for s in result["steps"]] == [
        ("A", 7),
        ("B", 6),
        ("A", 6),
        ("B", 5),
    ]
    assert [s["cumulative_cost"] for s in result["steps"]] == [100, 300, 400, 600]


def test_cost_tie_broken_by_activity_id() -> None:
    activities = [act("A", 5), act("B", 5, Dependency("A", "FS"))]
    options = {
        "B": {"min_duration_days": 4, "cost_per_day": 50},
        "A": {"min_duration_days": 4, "cost_per_day": 50},
    }
    result = analyze_crashing(activities, options, target_project_duration=9)
    assert result["status"] == "target_met"
    assert result["steps"][0]["activity_id"] == "A"
    assert result["achieved_duration"] == 9


def test_min_duration_unreachable_is_cannot_meet() -> None:
    options = {
        "A": {"min_duration_days": 9, "cost_per_day": 100},
        "B": {"min_duration_days": 5, "cost_per_day": 300},
    }
    result = analyze_crashing(
        linear_activities(), options, target_project_duration=12
    )
    assert result["status"] == "cannot_meet"
    assert result["achieved_duration"] == 14
    assert result["remaining_gap"] == 2
    assert result["total_cost"] == 100
    assert len(result["steps"]) == 1


def test_missing_option_activity_is_not_compressible() -> None:
    # B 无 options 条目：A 压到下限后关键路径上无可压缩活动。
    options = {"A": {"min_duration_days": 9, "cost_per_day": 100}}
    result = analyze_crashing(
        linear_activities(), options, target_project_duration=12
    )
    assert result["status"] == "cannot_meet"
    assert result["achieved_duration"] == 14
    assert result["remaining_gap"] == 2


def test_max_cost_stops_before_overspend() -> None:
    result = analyze_crashing(
        linear_activities(),
        linear_options(),
        target_project_duration=12,
        max_cost=250,
    )
    assert result["status"] == "cost_limit_reached"
    assert result["achieved_duration"] == 13
    assert result["remaining_gap"] == 1
    assert result["total_cost"] == 200
    assert [s["activity_id"] for s in result["steps"]] == ["A", "A"]


def test_max_cost_exact_boundary_allows_step() -> None:
    result = analyze_crashing(
        linear_activities(),
        linear_options(),
        target_project_duration=12,
        max_cost=300,
    )
    assert result["status"] == "target_met"
    assert result["total_cost"] == 300


def test_target_already_met_without_steps() -> None:
    result = analyze_crashing(
        linear_activities(), linear_options(), target_project_duration=15
    )
    assert result["status"] == "target_met"
    assert result["achieved_duration"] == 15
    assert result["reduction_days"] == 0
    assert result["total_cost"] == 0
    assert result["steps"] == []
    assert result["remaining_gap"] == 0


@pytest.mark.parametrize(
    ("options", "kwargs"),
    [
        # min_duration 大于工期
        (
            {
                "A": {"min_duration_days": 11, "cost_per_day": 100},
                "B": {"min_duration_days": 2, "cost_per_day": 300},
            },
            {"target_project_duration": 12},
        ),
        # 负成本
        (
            {
                "A": {"min_duration_days": 7, "cost_per_day": -1},
                "B": {"min_duration_days": 2, "cost_per_day": 300},
            },
            {"target_project_duration": 12},
        ),
        # 非有限成本
        (
            {
                "A": {"min_duration_days": 7, "cost_per_day": math.inf},
                "B": {"min_duration_days": 2, "cost_per_day": 300},
            },
            {"target_project_duration": 12},
        ),
        # 未知 activity_id
        (
            {
                "A": {"min_duration_days": 7, "cost_per_day": 100},
                "Z": {"min_duration_days": 1, "cost_per_day": 10},
            },
            {"target_project_duration": 12},
        ),
        # 双目标
        (linear_options(), {"target_project_duration": 12, "target_reduction_days": 3}),
        # 负目标工期
        (linear_options(), {"target_project_duration": -1}),
        # 负削减天数
        (linear_options(), {"target_reduction_days": -1}),
        # 负 max_cost
        (linear_options(), {"target_project_duration": 12, "max_cost": -5}),
        # 无目标
        (linear_options(), {}),
    ],
)
def test_invalid_inputs_return_invalid_input(options, kwargs) -> None:
    result = analyze_crashing(linear_activities(), options, **kwargs)
    assert result["status"] == "invalid_input"
    assert result["steps"] == []
    assert result["total_cost"] == 0
    assert result["errors"]
    assert result["heuristic"] == "greedy_cost_slope"
    assert result["not_optimal"] is True


def test_dict_activities_registry_shape() -> None:
    activities = [
        {"id": "A", "duration_days": 10},
        {
            "id": "B",
            "duration_days": 5,
            "predecessors": [{"id": "A", "type": "FS", "lag_days": 0}],
        },
    ]
    snapshot = copy.deepcopy(activities)
    result = analyze_crashing(
        activities, linear_options(), target_reduction_days=3
    )
    assert result["status"] == "target_met"
    assert result["achieved_duration"] == 12
    assert result["total_cost"] == 300
    assert activities == snapshot


def test_deterministic_and_inputs_not_modified() -> None:
    activities = linear_activities()
    options = linear_options()
    activities_snapshot = copy.deepcopy(activities)
    options_snapshot = copy.deepcopy(options)
    first = analyze_crashing(
        activities, options, target_project_duration=12
    )
    second = analyze_crashing(
        activities, options, target_project_duration=12
    )
    assert first == second
    assert activities == activities_snapshot
    assert options == options_snapshot
    assert [a.duration for a in activities] == [10, 5]


def test_crashing_error_is_runtime_error() -> None:
    assert issubclass(CrashingError, RuntimeError)
    err = CrashingError("invalid_input", "示例")
    assert err.code == "invalid_input"
    assert str(err) == "示例"
