"""R01 补遗审核对象、来源与项目基线绑定。"""

from __future__ import annotations

from pathlib import Path

import pytest

from tenderblueprint.evaluation.report import build_scoring_report
from tenderblueprint.requirements import effective, scoring_effect
from tenderblueprint.requirements.addendum import AddendumError, apply_addendums
from tenderblueprint.requirements.effective import (
    PENDING_REL,
    EffectiveError,
    approve_addendum_replay,
    build_effective_report_from_project,
    prepare_addendum_replay,
    reject_addendum_replay,
)
from tenderblueprint.workflow.state import ProjectError
from tests.test_s43_fixture import (
    ADD1_ID,
    make_project,
    read_json,
    write_addendum_batch1,
    write_json,
)


def test_approval_does_not_accept_new_score_with_same_batch_and_target(tmp_path: Path):
    root = make_project(tmp_path)
    batch = write_addendum_batch1(root)
    prepared = prepare_addendum_replay(root, batch)
    assert prepared["diff"]["entries"][0]["new"]["score_value"] == 6
    old = {p: p.read_bytes() for p in [
        root / "data/criteria.json", root / "data/requirements.json",
        root / "analysis/addendum-report.json", root / PENDING_REL,
    ]}
    doc = read_json(batch)
    doc["addendums"][0]["max_score"] = 9
    write_json(batch, doc)
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, prepared)
    assert exc.value.details["original_code"] == "addendum_changed"
    assert {p: p.read_bytes() for p in old} == old
    reject_addendum_replay(root, prepared)
    assert not (root / PENDING_REL).exists()


@pytest.mark.parametrize("change", ["caller", "disk", "both", "snapshot", "path"])
def test_pending_change_rejected_even_when_diff_id_unchanged(tmp_path: Path, change: str):
    root = make_project(tmp_path)
    batch = write_addendum_batch1(root)
    prepared = prepare_addendum_replay(root, batch)
    edited = read_json(root / PENDING_REL)
    if change == "snapshot":
        edited["rollback"]["effective_snapshot"]["requirements"].clear()
    elif change == "path":
        other = root / "other.json"
        other.write_bytes(batch.read_bytes())
        edited["diff"]["batches"][0]["file"] = str(other)
    else:
        edited["diff"]["entries"][0]["new"]["score_value"] = 9
    if change != "caller":
        write_json(root / PENDING_REL, edited)
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, prepared if change == "disk" else edited)
    assert exc.value.code == "pending_mismatch"
    assert read_json(root / "data/criteria.json")[0]["max_score"] == 10
    assert (root / PENDING_REL).is_file()


@pytest.mark.parametrize("rel", [
    "data/requirements.json", "data/criteria.json", "data/scoring_rules.json",
    "data/evidence.json", "data/sources.json", "analysis/index.json",
    "input/tender.txt", f"analysis/text/{ADD1_ID}/p0001.txt",
])
def test_baseline_drift_preserves_newer_changes(tmp_path: Path, rel: str):
    root = make_project(tmp_path)
    prepared = prepare_addendum_replay(root, write_addendum_batch1(root))
    path = root / rel
    changed = path.read_bytes() + b"\n"
    path.write_bytes(changed)
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, prepared)
    assert exc.value.code == "baseline_changed"
    assert path.read_bytes() == changed
    assert read_json(root / PENDING_REL) == prepared


def test_same_batch_new_review_rejects_stale_approval(tmp_path: Path):
    root = make_project(tmp_path)
    batch = write_addendum_batch1(root)
    old = prepare_addendum_replay(root, batch)
    reject_addendum_replay(root, old)
    new = prepare_addendum_replay(root, batch)
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, old)
    assert exc.value.code == "pending_mismatch"
    assert old["diff"]["diff_id"] != new["diff"]["diff_id"]
    build_effective_report_from_project(root, write=True)
    approved = approve_addendum_replay(root, read_json(root / PENDING_REL))
    assert approved["diff"]["status"] == "verified"
    assert read_json(root / "data/criteria.json")[0]["max_score"] == 6


def test_direct_commit_and_sync_cannot_bypass_pending_review(tmp_path: Path):
    root = make_project(tmp_path)
    batch = write_addendum_batch1(root)
    prepared = prepare_addendum_replay(root, batch)
    with pytest.raises(AddendumError) as exc:
        apply_addendums(root, batch, commit=True)
    assert exc.value.code == "addendum_pending"
    with pytest.raises(scoring_effect.ScoringEffectError) as sync:
        scoring_effect.sync_criteria_to_effective(root, prepared["rollback"]["effective_snapshot"])
    assert sync.value.code == "addendum_pending"
    assert read_json(root / PENDING_REL) == prepared


def test_score_cannot_read_half_committed_or_rolling_back_project(tmp_path: Path, monkeypatch):
    root = make_project(tmp_path)
    prepared = prepare_addendum_replay(root, write_addendum_batch1(root))
    old_restore = effective._restore_files
    seen = []

    def check_locked(stage):
        with pytest.raises(ProjectError) as exc:
            build_scoring_report(root)
        assert exc.value.code == "project_locked"
        seen.append(stage)

    def failed_sync(*args, **kwargs):
        check_locked("sync")
        raise RuntimeError("合成同步失败")

    def checked_restore(*args, **kwargs):
        check_locked("rollback")
        old_restore(*args, **kwargs)

    monkeypatch.setattr(scoring_effect, "sync_criteria_to_effective", failed_sync)
    monkeypatch.setattr(effective, "_restore_files", checked_restore)
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, prepared)
    assert exc.value.code == "replay_failed_rolled_back"
    assert seen == ["sync", "rollback"]
    assert read_json(root / PENDING_REL) == prepared
    assert read_json(root / "data/criteria.json")[0]["max_score"] == 10
    reject_addendum_replay(root, prepared)
