"""S48 分步状态、断点比较、局部失效与三方冲突测试（合成状态）。"""

import pytest

from tenderblueprint.skill.state import (
    STEPS,
    SkillStateError,
    build_status_message,
    invalidate_affected,
    load_last_good,
    load_state,
    mark_completed,
    new_state,
    record_failure,
    record_manual_edit,
    register_evidence,
    register_signoff,
    resolve_three_way,
    resume_compare,
    save_state,
    set_page_index,
    three_way_diff,
)


def _completed() -> dict:
    digests = {cat: f"v1-{cat}" for cat in (
        "inputs", "templates", "rules", "standards",
        "requirements", "scoring", "material_policy", "page_limit",
    )}
    state = new_state("SYN-P1", digests)
    for step in STEPS:
        mark_completed(state, step, outputs=[f"{step}.out"])
    register_evidence(state, "EV-SCORE", ["scoring"])
    register_evidence(state, "EV-MAT", ["material_policy"])
    register_signoff(state, "SO-DELIVERY", "delivery_record", ["scoring", "page_limit"])
    set_page_index(state, [
        {"step": "outline_and_length", "page": 2, "block_id": "b2"},
        {"step": "content_and_figures", "page": 3, "block_id": "b3"},
    ])
    record_manual_edit(state, "content_and_figures", "manual-v1", "合成人工修改")
    return state


def test_resume_without_digest_change_keeps_completed():
    state = _completed()
    report = resume_compare(state, dict(state["digests"]))
    assert report["changed_categories"] == []
    assert report["resume_from"] is None
    assert state["steps"]["delivery_record"]["status"] == "completed"


def test_lost_digest_and_failed_review_expire_signoff():
    state = _completed()
    state["formal_authorized"] = True
    assert build_status_message(state)["formal_ready"]
    assert not build_status_message(state, must_confirm=["待复核"])["formal_ready"]
    record_failure(state, "compile_review", "compile_error", "合成失败")
    status = build_status_message(state)
    assert status["next_step"] == "compile_review"
    assert status["draft"] and not status["formal_ready"]
    assert state["steps"]["delivery_record"]["status"] == "stale"
    for step in STEPS[-2:]:
        mark_completed(state, step)
    assert not build_status_message(state)["formal_ready"]
    assert state["signoffs"][0]["status"] == "expired"

    state = _completed()
    state["formal_authorized"] = True
    report = resume_compare(state, {"inputs": None})
    assert report["resume_from"] == "input_registration"
    assert report["expired_signoff_ids"] == ["SO-DELIVERY"]
    assert not build_status_message(state)["formal_ready"]


def test_template_change_only_invalidates_outline_downstream():
    state = _completed()
    report = resume_compare(state, {**state["digests"], "templates": "v2-templates"})
    assert report["invalidated_steps"] == [
        "outline_and_length", "content_and_figures", "compile_review", "delivery_record",
    ]
    assert "material_selection" in report["preserved_steps"]
    assert report["stale_pages"] == [2, 3]
    assert report["preserved_manual_edits"] == ["content_and_figures"]
    assert state["manual_edits"]["content_and_figures"]["digest"] == "manual-v1"
    assert report["resume_from"] == "outline_and_length"


def test_scoring_change_expires_evidence_and_signoff():
    state = _completed()
    report = invalidate_affected(state, {"scoring": "v2"}, reason="改分")
    assert "material_selection" in report["invalidated_steps"]
    assert "standard_check" in report["preserved_steps"]
    assert report["expired_evidence_ids"] == ["EV-SCORE"]
    assert report["expired_signoff_ids"] == ["SO-DELIVERY"]


def test_page_limit_change_preserves_material_selection():
    state = _completed()
    report = invalidate_affected(state, {"page_limit": 40}, reason="变更页限")
    assert report["invalidated_steps"][0] == "outline_and_length"
    assert "material_selection" in report["preserved_steps"]
    assert "EV-SCORE" not in report["expired_evidence_ids"]


def test_three_way_conflict_requires_choice():
    diff = three_way_diff("base", "local", "incoming")
    assert diff["status"] == "conflict"
    assert diff["choice_required"] is True
    with pytest.raises(SkillStateError):
        resolve_three_way(diff)
    assert resolve_three_way(diff, "local") == "local"
    assert resolve_three_way(diff, "incoming") == "incoming"
    assert three_way_diff("base", "base", "incoming")["status"] == "take_incoming"
    assert three_way_diff("base", "local", "base")["status"] == "keep_local"


def test_status_message_priority_and_draft_default():
    state = _completed()
    msg = build_status_message(
        state,
        unmet_requirements=["REQ-1未响应"],
        missing_figures=["图3缺失"],
        must_confirm=["合同工期待确认"],
    )
    assert list(msg)[:4] == ["generated_files", "unmet_requirements", "missing_figures", "must_confirm"]
    assert msg["generated_files"]
    assert msg["formal_ready"] is False
    assert msg["draft"] is True


def test_save_load_corrupt_and_last_good(tmp_path):
    path = tmp_path / "state.json"
    state = _completed()
    save_state(path, state)
    assert load_state(path)["project_id"] == "SYN-P1"
    save_state(path, state)
    path.write_text("{损坏", encoding="utf-8")
    with pytest.raises(SkillStateError) as exc:
        load_state(path)
    assert exc.value.code == "state_corrupt"
    assert load_last_good(path)["project_id"] == "SYN-P1"


def test_write_failure_preserves_existing_file(tmp_path):
    path = tmp_path / "state.json"
    state = _completed()
    save_state(path, state)
    before = path.read_bytes()
    dir_target = tmp_path / "a-dir"
    dir_target.mkdir()
    with pytest.raises(OSError):
        save_state(dir_target, state)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".s48-state-*.tmp"))


def test_unreadable_state_path(tmp_path):
    with pytest.raises(SkillStateError) as exc:
        load_state(tmp_path)
    assert exc.value.code == "state_unreadable"
