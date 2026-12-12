"""评分汇总规则测试。"""

from __future__ import annotations

import pytest

from tenderblueprint.evaluation.scoring import (
    Criterion,
    GroupRule,
    ScoreError,
    score_criteria,
)


def test_basic_aggregation_with_unknown() -> None:
    report = score_criteria(
        [
            Criterion(id="c1", max_score=10, score=8),
            Criterion(id="c2", max_score=20, score_low=12, score_high=15),
            Criterion(id="c3", max_score=30),
        ],
        declared_total=60,
    )
    assert report.total_max == 60
    assert report.certain_score == 20
    assert report.conservative_low == 20
    assert report.optimistic_high == 53
    assert report.unknown_ids == ["c3"]
    assert report.coverage == 0.5
    assert not [i for i in report.issues if i["severity"] in ("error", "blocker")]


def test_group_cap() -> None:
    report = score_criteria(
        [
            Criterion(id="c1", max_score=20, score=20, group="g1"),
            Criterion(id="c2", max_score=10, score=10, group="g1"),
        ],
        groups=[GroupRule(group_id="g1", mode="sum", cap=25)],
        declared_total=30,
    )
    assert report.total_max == 25
    assert report.certain_score == 25
    assert report.optimistic_high == 25
    assert any(i["code"] == "group_cap_applied" for i in report.issues)
    assert any(
        i["code"] == "total_mismatch" and i["severity"] == "blocker"
        for i in report.issues
    )


def test_group_max_mode() -> None:
    report = score_criteria(
        [
            Criterion(id="c1", max_score=20, score=12, group="g1"),
            Criterion(id="c2", max_score=20, score=17, group="g1"),
        ],
        groups=[GroupRule(group_id="g1", mode="max", cap=20)],
        declared_total=20,
    )
    assert report.certain_score == 17
    assert report.optimistic_high == 17


def test_group_mutex_violation() -> None:
    report = score_criteria(
        [
            Criterion(id="c1", max_score=20, score=12, group="g1"),
            Criterion(id="c2", max_score=20, score=17, group="g1"),
        ],
        groups=[GroupRule(group_id="g1", mode="mutex")],
        declared_total=20,
    )
    assert any(i["code"] == "mutex_violation" for i in report.issues)
    assert report.optimistic_high == 17
    assert report.total_max == 20


def test_criterion_mutex_group() -> None:
    report = score_criteria(
        [
            Criterion(id="c1", max_score=10, score=5, mutex_group="m1"),
            Criterion(id="c2", max_score=10, score=3, mutex_group="m1"),
        ],
        declared_total=20,
    )
    assert any(i["code"] == "mutex_violation" for i in report.issues)


def test_parent_child_not_double_counted() -> None:
    report = score_criteria(
        [
            Criterion(id="p", max_score=30, is_summary=True),
            Criterion(id="c1", max_score=10, score=8, parent_id="p"),
            Criterion(id="c2", max_score=20, score=16, parent_id="p"),
        ],
        declared_total=30,
    )
    assert report.total_max == 30
    assert report.certain_score == 24
    assert "p" not in report.criteria


def test_parent_child_max_mismatch() -> None:
    report = score_criteria(
        [
            Criterion(id="p", max_score=30, is_summary=True),
            Criterion(id="c1", max_score=10, score=8, parent_id="p"),
            Criterion(id="c2", max_score=15, score=10, parent_id="p"),
        ],
        declared_total=30,
    )
    assert any(i["code"] == "parent_child_max_mismatch" for i in report.issues)


def test_total_mismatch_is_blocker() -> None:
    report = score_criteria(
        [Criterion(id="c1", max_score=60, score=40)],
        declared_total=100,
    )
    blocker = [i for i in report.issues if i["severity"] == "blocker"]
    assert blocker and blocker[0]["code"] == "total_mismatch"


def test_score_exceeds_max() -> None:
    report = score_criteria(
        [Criterion(id="c1", max_score=10, score=12)],
        declared_total=10,
    )
    assert any(i["code"] == "score_exceeds_max" for i in report.issues)


def test_invalid_range() -> None:
    with pytest.raises(ScoreError) as exc:
        score_criteria(
            [Criterion(id="c1", max_score=10, score_low=8, score_high=5)],
            declared_total=10,
        )
    assert exc.value.code == "invalid_range"


def test_empty_criteria() -> None:
    with pytest.raises(ScoreError):
        score_criteria([], declared_total=100)


def test_rounding_half_up() -> None:
    report = score_criteria(
        [Criterion(id="c1", max_score=10, score=3.335)],
        declared_total=10,
        precision=2,
    )
    assert report.certain_score == 3.34


def test_unknown_group_member_rejected() -> None:
    with pytest.raises(ScoreError) as exc:
        score_criteria(
            [Criterion(id="c1", max_score=10, score=1)],
            groups=[GroupRule(group_id="g1", members=("c1", "x"))],
            declared_total=10,
        )
    assert exc.value.code == "unknown_group_member"


def test_group_max_total_is_max_not_sum() -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=5, score=4, group="g"),
            Criterion(id="b", max_score=5, score=5, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode="max")],
        declared_total=5,
    )
    assert report.total_max == 5
    assert not [i for i in report.issues if i["code"] == "total_mismatch"]


def test_criterion_mutex_total_is_max() -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=10, score=5, mutex_group="m"),
            Criterion(id="b", max_score=10, score=3, mutex_group="m"),
        ],
        declared_total=10,
    )
    assert report.total_max == 10
    assert any(i["code"] == "mutex_violation" for i in report.issues)


def test_parent_cycle_rejected() -> None:
    with pytest.raises(ScoreError) as exc:
        score_criteria(
            [
                Criterion(id="a", max_score=1, parent_id="b"),
                Criterion(id="b", max_score=1, parent_id="a"),
            ],
            declared_total=1,
        )
    assert exc.value.code == "parent_cycle"


def test_non_finite_rejected() -> None:
    with pytest.raises(ScoreError) as exc:
        Criterion(id="a", max_score=float("nan"))
    assert exc.value.code == "non_finite_score"


def test_group_member_cannot_be_parent() -> None:
    with pytest.raises(ScoreError) as exc:
        score_criteria(
            [
                Criterion(id="p", max_score=10, is_summary=True),
                Criterion(id="c", max_score=10, parent_id="p"),
            ],
            groups=[GroupRule(group_id="g", members=("p",))],
            declared_total=10,
        )
    assert exc.value.code == "group_member_not_effective"


@pytest.mark.parametrize("mode", ["max", "mutex"])
def test_group_max_mutex_unknown_provides_upper_bound(mode) -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=10, score=4, group="g"),
            Criterion(id="b", max_score=10, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode=mode)],
        declared_total=10,
    )
    assert report.total_max == 10
    assert report.certain_score == 4
    assert report.conservative_low == 4
    assert report.optimistic_high == 10
    assert report.unknown_ids == ["b"]
    group = report.criteria["_groups"]["g"]
    assert group["known"] == 4
    assert group["low"] == 4
    assert group["high"] == 10
    assert not [i for i in report.issues if i["code"] == "mutex_violation"]


@pytest.mark.parametrize("mode", ["max", "mutex"])
def test_group_max_mutex_unknown_capped(mode) -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=10, score=4, group="g"),
            Criterion(id="b", max_score=10, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode=mode, cap=6)],
        declared_total=6,
    )
    assert report.total_max == 6
    assert report.certain_score == 4
    assert report.conservative_low == 4
    assert report.optimistic_high == 6
    assert report.unknown_ids == ["b"]
    group = report.criteria["_groups"]["g"]
    assert group["low"] == 4
    assert group["high"] == 6
    assert any(i["code"] == "group_cap_applied" for i in report.issues)
    assert not [i for i in report.issues if i["code"] == "mutex_violation"]


@pytest.mark.parametrize("mode", ["max", "mutex"])
def test_group_max_mutex_unknown_below_known_high(mode) -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=10, score=8, group="g"),
            Criterion(id="b", max_score=5, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode=mode)],
        declared_total=10,
    )
    assert report.certain_score == 8
    assert report.conservative_low == 8
    assert report.optimistic_high == 8
    assert report.unknown_ids == ["b"]
    group = report.criteria["_groups"]["g"]
    assert group["low"] == 8
    assert group["high"] == 8


@pytest.mark.parametrize("mode", ["max", "mutex"])
def test_group_max_mutex_range_and_all_unknown(mode) -> None:
    report = score_criteria(
        [
            Criterion(
                id="a", max_score=10, score_low=3, score_high=5, group="g"
            ),
            Criterion(id="b", max_score=10, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode=mode)],
        declared_total=10,
    )
    assert report.certain_score == 3
    assert report.conservative_low == 3
    assert report.optimistic_high == 10
    assert report.unknown_ids == ["b"]

    report_all_unknown = score_criteria(
        [
            Criterion(id="a", max_score=10, group="g"),
            Criterion(id="b", max_score=7, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode=mode)],
        declared_total=10,
    )
    assert report_all_unknown.certain_score == 0
    assert report_all_unknown.conservative_low == 0
    assert report_all_unknown.optimistic_high == 10
    assert report_all_unknown.unknown_ids == ["a", "b"]
    assert not [
        i for i in report_all_unknown.issues if i["code"] == "mutex_violation"
    ]


def test_group_sum_unknown_still_accumulates_full_score() -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=10, score=4, group="g"),
            Criterion(id="b", max_score=10, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode="sum")],
        declared_total=20,
    )
    assert report.certain_score == 4
    assert report.conservative_low == 4
    assert report.optimistic_high == 14
    assert report.unknown_ids == ["b"]
    group = report.criteria["_groups"]["g"]
    assert group["low"] == 4
    assert group["high"] == 14


def test_coverage_under_group_cap() -> None:
    report = score_criteria(
        [
            Criterion(id="a", max_score=10, score=5, group="g"),
            Criterion(id="b", max_score=10, group="g"),
        ],
        groups=[GroupRule(group_id="g", mode="sum", cap=15)],
        declared_total=15,
    )
    assert report.total_max == 15
    assert report.unknown_ids == ["b"]
    assert report.coverage == 0.6667
