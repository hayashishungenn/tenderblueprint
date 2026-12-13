"""S43 审查反例：核准/驳回必须绑定落盘 pending，重复备妥须先处置。"""

from __future__ import annotations

import pytest

from tenderblueprint.requirements.effective import (
    EffectiveError,
    approve_addendum_replay,
    prepare_addendum_replay,
    reject_addendum_replay,
)
from tests.test_s43_fixture import make_project, write_addendum_batch1


def test_reject_then_approve_is_rejected(tmp_path) -> None:
    root = make_project(tmp_path)
    prepared = prepare_addendum_replay(root, [write_addendum_batch1(root)])
    reject_addendum_replay(root, prepared)
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, prepared)
    assert exc.value.code == "pending_missing"


def test_approve_then_reject_is_rejected(tmp_path) -> None:
    root = make_project(tmp_path)
    prepared = prepare_addendum_replay(root, [write_addendum_batch1(root)])
    approve_addendum_replay(root, prepared)
    with pytest.raises(EffectiveError) as exc:
        reject_addendum_replay(root, prepared)
    assert exc.value.code == "pending_missing"


def test_second_prepare_requires_disposing_pending(tmp_path) -> None:
    root = make_project(tmp_path)
    batch = write_addendum_batch1(root)
    prepared = prepare_addendum_replay(root, [batch])
    with pytest.raises(EffectiveError) as exc:
        prepare_addendum_replay(root, [batch])
    assert exc.value.code == "pending_exists"
    reject_addendum_replay(root, prepared)
