"""OR-Tools RCPSP 求解切片测试（手算样本，无真实项目数据）。"""

from __future__ import annotations

import pytest

ortools = pytest.importorskip(
    "ortools",
    reason="未安装 solver extra（uv sync --all-extras），RCPSP 测试跳过",
)

from tenderblueprint.planning.cpm import Activity, Dependency
from tenderblueprint.planning.rcpsp import RCPSPError, rcpsp_available, solve_rcpsp

HAND_ACTIVITIES = [
    {"id": "A", "name": "作业 A", "duration_days": 2},
    {"id": "B", "name": "作业 B", "duration_days": 3},
    {
        "id": "C",
        "name": "收尾 C",
        "duration_days": 1,
        "predecessors": [
            {"id": "A", "type": "FS"},
            {"id": "B", "type": "FS"},
        ],
    },
]
HAND_ASSIGNMENTS = [
    {
        "assignment_id": "r1",
        "activity_id": "A",
        "resource_kind": "labor",
        "trade": "crew",
        "quantity": 1,
        "unit": "人",
    },
    {
        "assignment_id": "r2",
        "activity_id": "B",
        "resource_kind": "labor",
        "trade": "crew",
        "quantity": 1,
        "unit": "人",
    },
]
HAND_LIMITS = [
    {
        "limit_id": "lim-1",
        "resource_kind": "labor",
        "trade": "crew",
        "max_quantity": 1,
        "unit": "人",
    }
]


def test_rcpsp_available_reports_version() -> None:
    available, version = rcpsp_available()
    assert available is True
    assert version
    assert version[0].isdigit()
    assert version == getattr(ortools, "__version__", version)


def test_hand_computed_optimum_single_resource() -> None:
    # 手算：A(2d)、B(3d) 共享容量 1 的同一种资源，只能串行；C(1d) 依赖 A、B。
    # 下界 = 2+3+1 = 6，任一串行顺序 + C 均可达到 6，故最优 makespan = 6。
    result = solve_rcpsp(HAND_ACTIVITIES, HAND_ASSIGNMENTS, HAND_LIMITS)
    assert result["status"] == "OPTIMAL"
    assert result["makespan"] == 6
    assert result["objective_bound"] == 6.0
    assert result["objective_value"] == 6.0
    starts, finishes = result["starts"], result["finishes"]
    assert starts is not None and finishes is not None
    # A、B 不重叠且有一个在 0 开始，C 在两者都完成后开始
    assert {starts["A"], starts["B"]} == {0, 3} or (
        starts["A"] == 0 and starts["B"] == 2
    )
    assert finishes["A"] == starts["A"] + 2
    assert finishes["B"] == starts["B"] + 3
    assert starts["C"] == 5
    assert finishes["C"] == 6
    for value in list(starts.values()) + list(finishes.values()):
        assert isinstance(value, int)
    # 资源用量：每日不超过容量 1，总量 = A 1*2 + B 1*3 = 5
    usage = result["resource_usage"]["labor:crew"]
    assert len(usage) == 6
    assert max(usage) <= 1
    assert sum(usage) == 5
    # CPM 基线只读对照：无资源约束工期是 4（B->C 关键路径），不被改动
    assert result["baseline"]["project_duration"] == 4
    assert set(result["baseline"]["critical_activities"]) == {"B", "C"}
    assert result["solver_version"] == rcpsp_available()[1]
    assert result["time_limit_seconds"] == 30.0
    assert result["seed"] == 0
    assert result["wall_time_seconds"] >= 0


def test_activity_objects_input() -> None:
    activities = [
        Activity(id="A", duration=2),
        Activity(id="B", duration=3),
        Activity(
            id="C",
            duration=1,
            predecessors=(
                Dependency(predecessor_id="A", type="FS"),
                Dependency(predecessor_id="B", type="FS"),
            ),
        ),
    ]
    result = solve_rcpsp(activities, HAND_ASSIGNMENTS, HAND_LIMITS)
    assert result["status"] == "OPTIMAL"
    assert result["makespan"] == 6


def test_dependency_types_and_negative_lags() -> None:
    # resource_id/units/limit 形态；覆盖 SS、FF(负 lag)、SF 与资源不限量(10)对照 CPM。
    activities = [
        {"id": "A", "duration_days": 4},
        {
            "id": "B",
            "duration_days": 2,
            "predecessors": [{"id": "A", "type": "SS", "lag_days": 1}],
        },
        {
            "id": "C",
            "duration_days": 2,
            "predecessors": [{"id": "A", "type": "FF", "lag_days": -1}],
        },
        {
            "id": "D",
            "duration_days": 1,
            "predecessors": [{"id": "A", "type": "SF", "lag_days": 6}],
        },
    ]
    assignments = [
        {"activity_id": aid, "resource_id": "r1", "units": 1}
        for aid in ("A", "B", "C", "D")
    ]
    limits = [{"resource_id": "r1", "limit": 10}]
    result = solve_rcpsp(activities, assignments, limits)
    assert result["status"] == "OPTIMAL"
    # SF lag 6 给出下界：D 完成 >= A 开始+6；A 不晚于 0 开始时 makespan 下界 6，
    # 且 CPM 同为 6（资源限额 10 不绑定）。
    assert result["makespan"] == 6
    assert result["baseline"]["project_duration"] == 6
    starts, finishes = result["starts"], result["finishes"]
    assert starts["B"] >= starts["A"] + 1  # SS+1
    assert finishes["C"] >= finishes["A"] - 1  # FF-1（负时距不截断）
    assert finishes["D"] >= starts["A"] + 6  # SF+6
    assert max(finishes.values()) == 6
    assert result["resource_usage"]["r1"][0] >= 1  # A 占用首日


def test_fs_positive_lag_and_milestone() -> None:
    activities = [
        {"id": "A", "duration_days": 2},
        {
            "id": "M",
            "duration_days": 0,
            "milestone": True,
            "predecessors": [{"id": "A", "type": "FS", "lag_days": 2}],
        },
        {
            "id": "B",
            "duration_days": 1,
            "predecessors": [{"id": "M", "type": "FS"}],
        },
    ]
    assignments = [
        {"activity_id": "A", "resource_id": "r1", "units": 1},
        {"activity_id": "B", "resource_id": "r1", "units": 1},
    ]
    result = solve_rcpsp(activities, assignments, [{"resource_id": "r1", "limit": 10}])
    assert result["status"] == "OPTIMAL"
    assert result["starts"]["M"] == 4
    assert result["starts"]["B"] == 4
    assert result["makespan"] == 5
    assert result["baseline"]["project_duration"] == 5


def test_no_binding_resource_equals_cpm_duration() -> None:
    # 容量足够大时资源约束不绑定，RCPSP 最优工期等于 CPM 工期（允许并列最优）。
    limits = [dict(HAND_LIMITS[0], max_quantity=99)]
    result = solve_rcpsp(HAND_ACTIVITIES, HAND_ASSIGNMENTS, limits)
    assert result["status"] == "OPTIMAL"
    assert result["baseline"]["project_duration"] == 4
    assert result["makespan"] == result["baseline"]["project_duration"]


def test_infeasible_when_capacity_zero_or_demand_exceeds_limit() -> None:
    zero_cap = [dict(HAND_LIMITS[0], max_quantity=0)]
    result = solve_rcpsp(HAND_ACTIVITIES, HAND_ASSIGNMENTS, zero_cap)
    assert result["status"] == "INFEASIBLE"
    assert result["makespan"] is None
    assert result["starts"] is None
    assert result["finishes"] is None
    assert result["conflict_hint"]
    assert "超过" in result["conflict_hint"] or "容量" in result["conflict_hint"]
    # 不可行不篡改 CPM 基线
    assert result["baseline"]["project_duration"] == 4

    over_demand = [dict(HAND_ASSIGNMENTS[0], quantity=2), HAND_ASSIGNMENTS[1]]
    limit_one = [dict(HAND_LIMITS[0], max_quantity=1)]
    result2 = solve_rcpsp(HAND_ACTIVITIES, over_demand, limit_one)
    assert result2["status"] == "INFEASIBLE"
    assert result2["makespan"] is None
    assert result2["conflict_hint"]


def test_tiny_time_limit_never_fakes_success() -> None:
    # 极短时间上限：只能是 UNKNOWN（无解，保持 null）或 FEASIBLE（已有可行解），
    # 不得在未证明时把结果标成 OPTIMAL 或伪造排程。
    result = solve_rcpsp(
        HAND_ACTIVITIES, HAND_ASSIGNMENTS, HAND_LIMITS, time_limit_seconds=1e-6
    )
    assert result["status"] in {"UNKNOWN", "FEASIBLE"}
    assert result["time_limit_seconds"] == pytest.approx(1e-6)
    if result["status"] == "UNKNOWN":
        assert result["makespan"] is None
        assert result["starts"] is None
        assert result["finishes"] is None
    else:
        assert result["makespan"] is not None and result["makespan"] >= 6
        assert result["starts"] is not None


def test_input_errors_have_explicit_codes() -> None:
    cases = [
        # 未知活动
        (
            HAND_ACTIVITIES,
            [{"activity_id": "X", "resource_kind": "labor", "trade": "crew", "quantity": 1}],
            HAND_LIMITS,
            "invalid_input",
        ),
        # 负 units
        (
            HAND_ACTIVITIES,
            [{"activity_id": "A", "resource_id": "r1", "units": -1}],
            [{"resource_id": "r1", "limit": 5}],
            "invalid_input",
        ),
        # 非整数 quantity
        (
            HAND_ACTIVITIES,
            [{"activity_id": "A", "resource_kind": "labor", "trade": "crew", "quantity": 1.5}],
            HAND_LIMITS,
            "invalid_input",
        ),
        # 资源限额缺失（分配的资源没有任何限额）
        (
            HAND_ACTIVITIES,
            [{"activity_id": "A", "resource_kind": "labor", "trade": "crew", "quantity": 1}],
            [{"resource_id": "other", "limit": 5}],
            "invalid_input",
        ),
        # 未知前置活动
        (
            [
                {"id": "A", "duration_days": 1},
                {"id": "B", "duration_days": 1, "predecessors": [{"id": "Z", "type": "FS"}]},
            ],
            HAND_ASSIGNMENTS,
            HAND_LIMITS,
            "invalid_input",
        ),
        # 空活动
        ([], HAND_ASSIGNMENTS, HAND_LIMITS, "invalid_input"),
        # 无资源分配
        (HAND_ACTIVITIES, [], HAND_LIMITS, "no_resource_constraints"),
        # 无资源限额
        (HAND_ACTIVITIES, HAND_ASSIGNMENTS, [], "no_resource_constraints"),
    ]
    for activities, assignments, limits, code in cases:
        with pytest.raises(RCPSPError) as exc:
            solve_rcpsp(activities, assignments, limits)
        assert exc.value.code == code, f"{code}: {exc.value}"


def test_same_seed_reproducible() -> None:
    first = solve_rcpsp(HAND_ACTIVITIES, HAND_ASSIGNMENTS, HAND_LIMITS, seed=42)
    second = solve_rcpsp(HAND_ACTIVITIES, HAND_ASSIGNMENTS, HAND_LIMITS, seed=42)
    assert first["status"] == second["status"]
    assert first["makespan"] == second["makespan"]
    assert first["starts"] == second["starts"]
    assert first["finishes"] == second["finishes"]
    assert first["seed"] == second["seed"] == 42
