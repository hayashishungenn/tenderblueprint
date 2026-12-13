"""CPM 基准测试：固定网络与手算结果比对。"""

from __future__ import annotations

import pytest

from tenderblueprint.planning.cpm import (
    Activity,
    CPMError,
    Dependency,
    compute_cpm,
)


def act(aid: str, dur: int, *deps: Dependency, milestone: bool = False) -> Activity:
    return Activity(id=aid, duration=dur, predecessors=tuple(deps), milestone=milestone)


def test_simple_chain() -> None:
    result = compute_cpm(
        [
            act("A", 3),
            act("B", 2, Dependency("A", "FS")),
            act("C", 1, Dependency("B", "FS")),
        ]
    )
    assert result.project_duration == 6
    assert result.activities["A"].es == 0
    assert result.activities["A"].ef == 3
    assert result.activities["B"].es == 3
    assert result.activities["C"].ef == 6
    assert result.critical_activities == ["A", "B", "C"]
    for t in result.activities.values():
        assert t.total_float == 0
        assert t.free_float == 0


def test_parallel_float_and_free_float() -> None:
    result = compute_cpm(
        [
            act("A", 3),
            act("B", 2, Dependency("A")),
            act("C", 4, Dependency("A")),
            act("D", 1, Dependency("B"), Dependency("C")),
        ]
    )
    assert result.project_duration == 8
    b = result.activities["B"]
    c = result.activities["C"]
    assert (b.es, b.ef, b.ls, b.lf) == (3, 5, 5, 7)
    assert b.total_float == 2
    assert b.free_float == 2
    assert c.total_float == 0
    assert result.critical_activities == ["A", "C", "D"]


def test_ss_with_lag() -> None:
    result = compute_cpm(
        [act("A", 5), act("B", 3, Dependency("A", "SS", lag=2))]
    )
    assert result.project_duration == 5
    assert (result.activities["B"].es, result.activities["B"].ef) == (2, 5)
    assert result.activities["A"].critical
    assert result.activities["B"].critical


def test_ff_with_lag() -> None:
    result = compute_cpm(
        [act("A", 5), act("B", 2, Dependency("A", "FF", lag=1))]
    )
    assert result.project_duration == 6
    assert (result.activities["B"].es, result.activities["B"].ef) == (4, 6)
    assert result.activities["A"].critical


def test_sf_relationship() -> None:
    result = compute_cpm(
        [act("A", 5), act("B", 2, Dependency("A", "SF", lag=1))]
    )
    # B 的完成受 A 的开始约束：EF_B >= ES_A + 1 = 1，B 可最早 0 开始
    assert (result.activities["B"].es, result.activities["B"].ef) == (0, 2)
    assert result.project_duration == 5
    assert result.activities["B"].total_float == 3
    assert result.activities["A"].free_float == result.activities["A"].total_float == 0
    # 独立作业把完工期限延至第 6 天，SF 关系的 1 天余量才可使用。
    result = compute_cpm(
        [act("A", 5), act("B", 2, Dependency("A", "SF", lag=1)), act("C", 6)]
    )
    assert result.activities["A"].free_float == 1


def test_negative_ss_lag_free_float_respects_project_finish() -> None:
    result = compute_cpm([act("A", 10), act("B", 1, Dependency("A", "SS", lag=-2))])
    a = result.activities["A"]
    assert a.critical and a.free_float == a.total_float == 0


def test_negative_lag() -> None:
    result = compute_cpm(
        [act("A", 5), act("B", 2, Dependency("A", "FS", lag=-1))]
    )
    assert result.activities["B"].es == 4
    assert result.project_duration == 6
    assert result.activities["A"].critical


def test_milestone() -> None:
    result = compute_cpm(
        [
            act("A", 4),
            act("M", 0, Dependency("A"), milestone=True),
            act("B", 1, Dependency("M")),
        ]
    )
    m = result.activities["M"]
    assert m.duration == 0
    assert m.es == m.ef == 4
    assert result.project_duration == 5
    assert "M" in result.critical_activities


def test_multiple_critical_paths_flagged() -> None:
    result = compute_cpm(
        [
            act("A", 3),
            act("B", 2, Dependency("A")),
            act("C", 2, Dependency("A")),
            act("D", 1, Dependency("B"), Dependency("C")),
        ]
    )
    codes = {i["code"] for i in result.issues}
    assert "multiple_critical_paths" in codes
    assert set(result.critical_activities) == {"A", "B", "C", "D"}


def test_cycle_detected() -> None:
    with pytest.raises(CPMError) as exc:
        compute_cpm(
            [
                act("A", 1, Dependency("B")),
                act("B", 1, Dependency("A")),
            ]
        )
    assert exc.value.code == "cycle_detected"


def test_unknown_predecessor() -> None:
    with pytest.raises(CPMError) as exc:
        compute_cpm([act("A", 1, Dependency("X"))])
    assert exc.value.code == "unknown_predecessor"


def test_duplicate_activity_id() -> None:
    with pytest.raises(CPMError) as exc:
        compute_cpm([act("A", 1), act("A", 2)])
    assert exc.value.code == "duplicate_activity_id"


def test_duplicate_dependency() -> None:
    with pytest.raises(CPMError) as exc:
        compute_cpm(
            [act("A", 1), act("B", 1, Dependency("A"), Dependency("A", "FS", lag=2))]
        )
    assert exc.value.code == "duplicate_dependency"


def test_self_dependency() -> None:
    with pytest.raises(CPMError) as exc:
        compute_cpm([act("A", 1, Dependency("A"))])
    assert exc.value.code == "self_dependency"


def test_empty_network() -> None:
    with pytest.raises(CPMError) as exc:
        compute_cpm([])
    assert exc.value.code == "empty_network"


def test_invalid_duration_and_milestone() -> None:
    with pytest.raises(CPMError):
        Activity(id="A", duration=-1)
    with pytest.raises(CPMError):
        Activity(id="M", duration=1, milestone=True)
