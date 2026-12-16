"""S105 项目级流程落盘与评分目录联测（合成项目，复用 S43 夹具）。

覆盖：项目级 confirm/reject/invalidate 落盘与重载、目录 input_digest 变化
使已确认步失效联动、补遗 replace 后目录重算新版有效、删除后节点退出。
全部合成，不读私有资料、无 OCR。
"""

from __future__ import annotations

import pytest

from tenderblueprint.requirements.authoring_progress import (
    PROGRESS_REL,
    confirm_step_in_project,
    invalidate_in_project,
    load_progress,
    reject_step_in_project,
    resume_step,
)
from tenderblueprint.requirements.effective import (
    approve_addendum_replay,
    build_effective_report_from_project,
    prepare_addendum_replay,
)
from tenderblueprint.requirements.scoring_outline import (
    build_scoring_outline_from_project,
    load_scoring_outline,
)
from test_s43_fixture import (
    make_project,
    write_addendum_batch1,
    write_addendum_batch2,
)


def _codes(outline):
    return [i["code"] for i in outline["issues"]]


def test_project_confirm_resume_and_reject(tmp_path):
    root = make_project(tmp_path)
    confirm_step_in_project(root, "ingest", reviewer="rev-9", input_digest="dg-1")
    prog = load_progress(root)
    assert resume_step(prog) == "parse"
    assert (root / PROGRESS_REL).is_file()
    reject_step_in_project(root, "ingest", reason="输入件不全")
    prog = load_progress(root)
    steps = {s["step"]: s for s in prog["steps"]}
    assert steps["ingest"]["status"] == "rejected"
    assert steps["ingest"]["reject_reason"] == "输入件不全"


def test_project_outline_from_s43_fixture(tmp_path):
    root = make_project(tmp_path)
    outline = build_scoring_outline_from_project(root)
    # S43 旧登记派生为 pending_review：按新契约未核不得进正文，
    # 三项单列作废区待核，目录正文为空显式阻断（非静默放行）。
    assert outline["summary"]["total"] == 3
    assert outline["summary"]["unverified"] == 3
    assert outline["summary"]["effective"] == 0
    assert outline["summary"]["outline_ready"] is False
    assert outline["nodes"] == []
    void = {n["criterion_id"]: n for n in outline["void_nodes"]}
    assert void["crit-schedule"]["score_value"] == 20
    assert void["crit-quality"]["score_value"] is None
    assert "criterion_unverified" in _codes(outline)
    assert "no_scoring_items" in _codes(outline)
    # 章标签来自有效要求 target_section（施工方案/进度计划/工程质量）
    assert void["crit-scheme"]["chapter_id"] == "施工方案"
    persisted = load_scoring_outline(root)
    assert persisted["input_digest"] == outline["input_digest"]


def test_supplement_replace_recomputes_outline_and_invalidates(tmp_path):
    root = make_project(tmp_path)
    before = build_scoring_outline_from_project(root)
    confirm_step_in_project(
        root, "ingest", reviewer="rev-9", input_digest=before["input_digest"]
    )
    # 补遗一：施工方案 10 → 6，分核准后目录重算
    prepared = prepare_addendum_replay(root, [write_addendum_batch1(root)])
    approve_addendum_replay(root, prepared)
    effective = build_effective_report_from_project(root)
    assert effective["stats"]["scoring_unverified"] == 1
    after = build_scoring_outline_from_project(root)
    assert after["input_digest"] != before["input_digest"]
    # 补遗核准后旧链进 history、新链为登记派生 pending_review：
    # 节点由 superseded 历史链主导仍单列作废区，未核状态见 issues/unverified 计数；
    # 有效分值取链到要求口径为 6（旧 10 已退出正文）
    scheme = next(n for n in after["void_nodes"] if n["criterion_id"] == "crit-scheme")
    assert scheme["state"] in ("superseded", "unverified")
    assert scheme["score_value"] == 6
    assert scheme["req_ids"] == []
    # 输入摘要变化 → 已确认步失效待重做
    prog = invalidate_in_project(root, current_digest=after["input_digest"], reason="补遗改分")
    steps = {s["step"]: s for s in prog["steps"]}
    assert steps["ingest"]["status"] == "pending_review"
    assert steps["ingest"]["reviewer"] == ""


def test_supplement_delete_marks_node_deleted(tmp_path):
    root = make_project(tmp_path)
    prepared = prepare_addendum_replay(root, [write_addendum_batch1(root)])
    result = approve_addendum_replay(root, prepared)
    # find new scheme req_id from effective report
    effective = build_effective_report_from_project(root)
    scheme_reqs = [
        r for r in effective["requirements"]
        if "crit-scheme" in (r.get("criterion_refs") or [])
    ]
    assert scheme_reqs, effective["requirements"]
    new_scheme_id = scheme_reqs[0]["req_id"]
    prepared2 = prepare_addendum_replay(root, [write_addendum_batch2(root, new_scheme_id)])
    approve_addendum_replay(root, prepared2)
    outline = build_scoring_outline_from_project(root)
    # 删除后节点退出正文，留作废区历史
    assert "crit-scheme" not in {n["criterion_id"] for n in outline["nodes"]}
    void = {n["criterion_id"]: n for n in outline["void_nodes"]}
    assert void["crit-scheme"]["state"] == "deleted"
    assert "criterion_deleted" in _codes(outline)


def test_empty_criteria_blocks_outline(tmp_path):
    root = make_project(tmp_path)
    import json
    (root / "data" / "criteria.json").write_text("[]", encoding="utf-8")
    outline = build_scoring_outline_from_project(root)
    assert outline["summary"]["outline_ready"] is False
    assert any(c.startswith("stale") for c in _codes(outline)) or "no_scoring_items" in _codes(outline)
