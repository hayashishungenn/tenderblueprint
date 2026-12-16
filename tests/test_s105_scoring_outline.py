"""S105 评分镜像目录与流程状态合成测试。

构造全部为内存合成字典与 tmp_path 合成项目，不读私有资料、无 OCR。
正例：每有效评分项至少一目录节点带依据与章序，补遗替换后旧值退出、
新值进入有效组；反例：重复/失效 ID、无评分项、跳步、输入变化不失效
均须显式报错或待核。
"""

from __future__ import annotations

import copy

import pytest

from tenderblueprint.requirements.authoring_progress import (
    STEPS,
    AuthoringProgressError,
    confirm_step,
    invalidate_stale,
    new_progress,
    progress_summary,
    reject_step,
    resume_step,
)
from tenderblueprint.requirements.scoring_outline import (
    ScoringOutlineError,
    build_scoring_outline,
)


def _scoring_req(req_id, cid, *, score_value=10, state_group="requirements",
                 page=3, **extra):
    rec = {
        "req_id": req_id,
        "source_id": "src-tender",
        "source_version": "v1",
        "locator": {"page": page, "table": "scoring-t1", "row": 1},
        "excerpt": f"{req_id} 评分条目原文摘录足够长",
        "text": f"{req_id} 评分条目原文摘录足够长",
        "class": "scoring",
        "obligation": "must",
        "object": cid,
        "scope": "技术标",
        "exceptions": [],
        "criterion_refs": [cid] if cid else [],
        "review_status": "verified",
        "score_value": score_value,
        "score_range": {"low": score_value, "high": score_value} if score_value is not None else {"low": 0, "high": 10},
        "target_section": "",
        "chapters": [],
        "effective": True,
        "evidence_ids": [],
    }
    rec.update(extra)
    return rec


def _criteria(*cids):
    return [
        {"criterion_id": c, "rule_text": c, "max_score": 10, "kind": "subjective",
         "chapter_id": f"CH{c}"}
        for c in cids
    ]


def _codes(outline):
    return [i["code"] for i in outline["issues"]]


def test_positive_every_scoring_item_has_node_with_basis_and_seq():
    report = {"requirements": [_scoring_req("req-a", "crit-a"), _scoring_req("req-b", "crit-b")]}
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a", "crit-b"))
    assert outline["summary"]["outline_ready"] is True
    assert outline["summary"]["effective"] == 2
    nodes = {n["criterion_id"]: n for n in outline["nodes"]}
    assert nodes["crit-a"]["chapter_seq"] == 1 and nodes["crit-b"]["chapter_seq"] == 2
    for node in nodes.values():
        assert node["state"] == "effective"
        assert node["basis"]["source_id"] == "src-tender"
        assert node["basis"]["locator"]["page"] >= 1
        assert node["chapter_id"]


def test_replace_addendum_superseded_old_value_out_of_denominator():
    # 补遗 replace：旧版进 history + 新版进有效组（6 分覆盖旧 10 分）
    new_rec = _scoring_req("req-a2", "crit-a", score_value=6, page=1)
    new_rec["supersedes"] = "req-a"
    old_rec = _scoring_req("req-a", "crit-a", score_value=10)
    old_rec["effective"] = False
    old_rec["superseded_by"] = "req-a2"
    report = {
        "requirements": [new_rec],
        "history": [old_rec],
    }
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a"))
    node = outline["nodes"][0]
    assert node["state"] == "effective"
    assert node["req_ids"] == ["req-a2"]
    assert node["superseded_req_ids"] == ["req-a"]
    assert node["score_value"] == 6
    assert "stale_criterion_ref" not in _codes(outline)


def test_delete_addendum_marks_node_deleted():
    deleted = _scoring_req("req-a", "crit-a")
    deleted["effective"] = False
    deleted["deleted"] = True
    deleted["deleted_by_addendum"] = "add-2"
    report = {"requirements": [], "history": [deleted]}
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a"))
    # 删除后节点退出正文，留作废区历史
    assert outline["nodes"] == []
    assert outline["void_nodes"][0]["state"] == "deleted"
    assert outline["summary"]["effective"] == 0
    assert outline["summary"]["outline_ready"] is False
    assert "criterion_deleted" in _codes(outline)
    assert "no_scoring_items" in _codes(outline)


def test_frozen_pending_addendum_marks_node_frozen():
    frozen = _scoring_req("req-a", "crit-a")
    frozen["frozen"] = True
    frozen["effective"] = False
    report = {"requirements": [], "frozen": [frozen]}
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a"))
    assert outline["nodes"] == []
    assert outline["void_nodes"][0]["state"] == "frozen"
    assert "criterion_frozen" in _codes(outline)


def test_unverified_scoring_req_not_in_body():
    rec = _scoring_req("req-a", "crit-a", review_status="pending_review")
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=_criteria("crit-a"))
    assert outline["nodes"] == []
    assert outline["void_nodes"][0]["state"] == "unverified"
    assert "criterion_unverified" in _codes(outline)
    assert outline["summary"]["outline_ready"] is False


def test_score_zero_and_multi_chapter_disposed():
    rec = _scoring_req("req-a", "crit-a", score_value=0)
    crits = _criteria("crit-a")
    crits[0].update(max_score=0, chapter_id="甲章", chapter_ids=["乙章", "丙章"])
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=crits)
    assert "score_zero" in _codes(outline)
    node = outline["nodes"][0]
    assert node["chapter_id"] == "甲章"
    assert node["secondary_chapter_refs"] == ["乙章", "丙章"]
    assert "chapter_secondary_refs" in _codes(outline)


def test_duplicate_criterion_id_blocked():
    report = {"requirements": [_scoring_req("req-a", "crit-a")]}
    crits = _criteria("crit-a") + _criteria("crit-a")
    outline = build_scoring_outline(report, criteria_items=crits)
    assert "duplicate_criterion_id" in _codes(outline)
    assert outline["summary"]["outline_ready"] is False


def test_stale_criterion_ref_blocked():
    # 有效评分要求指向登记中不存在的评分项（失效 ID）
    report = {"requirements": [_scoring_req("req-a", "crit-ghost")]}
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a"))
    assert "stale_criterion_ref" in _codes(outline)
    assert outline["summary"]["outline_ready"] is False
    # crit-a 无要求链到 → 悬空
    assert "criterion_without_requirement" in _codes(outline)


def test_no_scoring_items_blocked():
    outline = build_scoring_outline({"requirements": []}, criteria_items=[])
    assert "no_scoring_items" in _codes(outline)
    assert outline["summary"]["outline_ready"] is False
    assert outline["nodes"] == []


def test_scoring_requirement_without_criterion_ref_blocked():
    rec = _scoring_req("req-a", "")
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=_criteria("crit-a"))
    assert "requirement_without_criterion" in _codes(outline)


def test_missing_basis_blocked():
    rec = _scoring_req("req-a", "crit-a")
    rec["locator"] = {}
    rec["excerpt"] = ""
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=_criteria("crit-a"))
    assert "criterion_without_basis" in _codes(outline)


def test_duplicate_req_id_reported():
    rec = _scoring_req("req-a", "crit-a")
    report = {"requirements": [rec, copy.deepcopy(rec)]}
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a"))
    assert "duplicate_req_id" in _codes(outline)


def test_void_nodes_do_not_occupy_chapter_seq():
    report = {"requirements": [_scoring_req("req-a", "crit-a"), _scoring_req("req-b", "crit-b")]}
    frozen = _scoring_req("req-c", "crit-c")
    frozen["frozen"] = True
    frozen["effective"] = False
    report["frozen"] = [frozen]
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-a", "crit-b", "crit-c"))
    assert [n["chapter_seq"] for n in outline["nodes"]] == [1, 2]
    assert outline["void_nodes"][0]["chapter_seq"] is None


def test_basis_requires_source_version_and_min_excerpt():
    rec = _scoring_req("req-a", "crit-a")
    rec["source_version"] = ""
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=_criteria("crit-a"))
    assert "criterion_without_basis" in _codes(outline)
    rec2 = _scoring_req("req-a", "crit-a", excerpt="短")
    outline2 = build_scoring_outline({"requirements": [rec2]}, criteria_items=_criteria("crit-a"))
    assert "criterion_without_basis" in _codes(outline2)


def test_conflicting_score_and_out_of_range_blocked():
    r1 = _scoring_req("req-a1", "crit-a", score_value=10)
    r2 = _scoring_req("req-a2", "crit-a", score_value=6)
    outline = build_scoring_outline({"requirements": [r1, r2]}, criteria_items=_criteria("crit-a"))
    assert "conflicting_effective_score" in _codes(outline)
    r3 = _scoring_req("req-b", "crit-b", score_value=99)
    r3["score_range"] = {"low": 0, "high": 10}
    outline2 = build_scoring_outline({"requirements": [r3]}, criteria_items=_criteria("crit-b"))
    assert "score_out_of_range" in _codes(outline2)


def test_unlocated_blocks_outline_ready():
    # 反例E 收口：unlocated 正文节点不得 outline_ready（seq=null 且 ready=false）
    rec = _scoring_req("req-a", "crit-a")
    crits = _criteria("crit-a")
    crits[0]["location_status"] = "unlocated"
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=crits)
    assert outline["summary"]["unlocated"] == 1
    assert outline["summary"]["outline_ready"] is False


def test_split_digests_independent():
    # 反例B/G：requirements 与 scoring 双摘要独立，重算后单类变化只变对应摘要
    base = build_scoring_outline({"requirements": [_scoring_req("req-a", "crit-a")]},
                                 criteria_items=_criteria("crit-a"))
    changed_score = build_scoring_outline({"requirements": [_scoring_req("req-a", "crit-a", score_value=99)]},
                                          criteria_items=_criteria("crit-a"))
    assert changed_score["digests"]["scoring"] != base["digests"]["scoring"]
    assert changed_score["digests"]["requirements"] == base["digests"]["requirements"]
    assert changed_score["input_digest"] != base["input_digest"]


def test_chapter_source_and_unlocated_seq():
    rec = _scoring_req("req-a", "crit-a")
    crits = _criteria("crit-a")
    crits[0]["location_status"] = "unlocated"
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=crits)
    node = outline["nodes"][0]
    assert node["chapter_source"] == "registry"
    assert node["chapter_seq"] is None
    assert node["excluded_from_denominator"] is False


def test_void_excluded_from_denominator_flag():
    frozen = _scoring_req("req-a", "crit-a")
    frozen["frozen"] = True
    frozen["effective"] = False
    outline = build_scoring_outline({"requirements": [], "frozen": [frozen]},
                                    criteria_items=_criteria("crit-a"))
    assert outline["void_nodes"][0]["excluded_from_denominator"] is True


def test_steps_and_stage_map_pinned():
    from tenderblueprint.requirements.authoring_progress import STEP_STAGE_MAP, STEPS
    from tenderblueprint.workflow.state import STAGES as WF_STAGES
    assert len(STEPS) == 9
    assert set(STEP_STAGE_MAP) == set(STEPS)
    assert set(STEP_STAGE_MAP.values()) <= set(WF_STAGES)


def test_synthetic_not_confirmable():
    prog = new_progress()
    with pytest.raises(AuthoringProgressError) as exc:
        confirm_step(prog, "ingest", reviewer="rev-1", synthetic=True)
    assert exc.value.code == "synthetic_not_confirmable"


def test_chapter_conflict_effective_wins():
    # 章标签真源：有效要求 target_section 优先于 criteria chapter_id，
    # 两侧不一致记 chapter_conflict(warning) 且保留两侧取值。
    rec = _scoring_req("req-a", "crit-a", target_section="乙章")
    crits = _criteria("crit-a")
    crits[0]["chapter_id"] = "甲章"
    outline = build_scoring_outline({"requirements": [rec]}, criteria_items=crits)
    node = outline["nodes"][0]
    assert node["chapter_id"] == "乙章"
    conflict = next(i for i in outline["issues"] if i["code"] == "chapter_conflict")
    assert conflict["severity"] == "warning"
    assert "甲章" in conflict["message"] and "乙章" in conflict["message"]


def test_chapter_seq_follows_effective_order_not_registry():
    # 登记序 b,a 而有效要求序 a 在先时，seq 按有效要求首次出现序。
    report = {"requirements": [_scoring_req("req-a", "crit-a"), _scoring_req("req-b", "crit-b")]}
    outline = build_scoring_outline(report, criteria_items=_criteria("crit-b", "crit-a"))
    nodes = {n["criterion_id"]: n for n in outline["nodes"]}
    assert nodes["crit-a"]["chapter_seq"] == 1
    assert nodes["crit-b"]["chapter_seq"] == 2


def test_invalid_structure_raises():
    with pytest.raises(ScoringOutlineError):
        build_scoring_outline({"requirements": "not-a-list"})
    with pytest.raises(ScoringOutlineError):
        build_scoring_outline("not-a-dict")


# ---------------------------------------------------------------------------
# 流程状态：确认、驳回、断点、跳步、失效
# ---------------------------------------------------------------------------

def _confirm_n(progress, n, digest="dg-1"):
    for step in STEPS[:n]:
        # scoring_outline 步须显式传入目录真源核验结果（禁本地自证）
        ready = True if step == "scoring_outline" else None
        confirm_step(progress, step, reviewer="rev-1", input_digest=digest, outline_ready=ready)
    return progress


def test_sequential_confirm_and_resume():
    prog = new_progress("p1")
    assert resume_step(prog) == "ingest"
    confirm_step(prog, "ingest", reviewer="rev-1", input_digest="dg-1")
    assert resume_step(prog) == "parse"
    _confirm_n(prog, 9)
    assert progress_summary(prog)["completed"] is True
    assert resume_step(prog) is None


def test_outline_step_requires_directory_ready_not_self_proof():
    # 分块3 保留项收口：outline 步本地布尔不自证，真源在目录文件
    prog = new_progress()
    confirm_step(prog, "ingest", reviewer="rev-1", input_digest="dg-1")
    confirm_step(prog, "parse", reviewer="rev-1", input_digest="dg-1")
    confirm_step(prog, "baseline", reviewer="rev-1", input_digest="dg-1")
    with pytest.raises(AuthoringProgressError) as exc:
        confirm_step(prog, "scoring_outline", reviewer="rev-1", input_digest="dg-1")
    assert exc.value.code == "outline_not_ready"
    with pytest.raises(AuthoringProgressError):
        confirm_step(prog, "scoring_outline", reviewer="rev-1", input_digest="dg-1", outline_ready=False)
    confirm_step(prog, "scoring_outline", reviewer="rev-1", input_digest="dg-1", outline_ready=True)
    assert prog["outline_ready"] is True


def test_skip_blocked():
    prog = new_progress()
    with pytest.raises(AuthoringProgressError) as exc:
        confirm_step(prog, "baseline", reviewer="rev-1")
    assert exc.value.code == "step_skip"


def test_confirm_requires_reviewer():
    prog = new_progress()
    with pytest.raises(AuthoringProgressError) as exc:
        confirm_step(prog, "ingest", reviewer="  ")
    assert exc.value.code == "reviewer_required"


def test_reject_resets_downstream():
    prog = _confirm_n(new_progress(), 5)
    reject_step(prog, "risk_ledger", reason="风控台账未闭合")
    summary = progress_summary(prog)
    # risk_ledger 被驳回、draft_chapters 下游级联重置回 pending
    assert summary["rejected"] == 1
    steps = {s["step"]: s for s in prog["steps"]}
    assert steps["draft_chapters"]["status"] == "pending_review"
    assert steps["risk_ledger"]["status"] == "rejected"
    assert steps["risk_ledger"]["reject_reason"] == "风控台账未闭合"
    assert resume_step(prog) == "risk_ledger"


def test_reject_requires_reason():
    prog = new_progress()
    with pytest.raises(AuthoringProgressError) as exc:
        reject_step(prog, "ingest", reason="")
    assert exc.value.code == "reject_reason_required"


def test_digest_change_invalidates_confirmed_downstream():
    prog = _confirm_n(new_progress(), 6, digest="dg-old")
    updated = invalidate_stale(prog, current_digest="dg-new", reason="补遗已核准输入变化")
    steps = {s["step"]: s for s in updated["steps"]}
    # 最早确认步与全部下游失效，确认人清空
    assert steps["ingest"]["status"] == "pending_review"
    assert steps["ingest"]["reviewer"] == ""
    assert steps["draft_chapters"]["status"] == "pending_review"
    assert resume_step(updated) == "ingest"
    assert "补遗已核准输入变化" in steps["ingest"]["reject_reason"]


def test_digest_unchanged_keeps_confirmations():
    prog = _confirm_n(new_progress(), 3, digest="dg-1")
    updated = invalidate_stale(prog, current_digest="dg-1")
    assert progress_summary(updated)["verified"] == 3


def test_reconfirm_change_cascades_downstream():
    # 重确认换 reviewer / 改 digest：下游级联失效，不得以旧确认保持 verified。
    prog = _confirm_n(new_progress(), 4, digest="dg-1")
    confirm_step(prog, "baseline", reviewer="rev-2", input_digest="dg-1")
    steps = {s["step"]: s for s in prog["steps"]}
    assert steps["baseline"]["reviewer"] == "rev-2"
    assert steps["scoring_outline"]["status"] == "pending_review"
    assert steps["scoring_outline"]["reviewer"] == ""
    assert resume_step(prog) == "scoring_outline"
    # 同一 reviewer 改 digest 同样级联（不幂等吞掉新 digest）
    prog2 = _confirm_n(new_progress(), 4, digest="dg-1")
    confirm_step(prog2, "baseline", reviewer="rev-1", input_digest="dg-2")
    steps2 = {s["step"]: s for s in prog2["steps"]}
    assert steps2["baseline"]["input_digest"] == "dg-2"
    assert steps2["scoring_outline"]["status"] == "pending_review"
    # 完全不变时幂等：下游保持 verified
    prog3 = _confirm_n(new_progress(), 4, digest="dg-1")
    confirm_step(prog3, "baseline", reviewer="rev-1", input_digest="dg-1")
    steps3 = {s["step"]: s for s in prog3["steps"]}
    assert steps3["scoring_outline"]["status"] == "verified"


def test_unknown_step_blocked():
    prog = new_progress()
    with pytest.raises(AuthoringProgressError) as exc:
        confirm_step(prog, "publish", reviewer="rev-1")
    assert exc.value.code == "step_unknown"
