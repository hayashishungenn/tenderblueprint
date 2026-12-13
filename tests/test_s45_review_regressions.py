"""S45 审查反例：公开预览不泄漏相邻私有段、禁用过滤与候选守卫。"""

from __future__ import annotations

import pytest

from tenderblueprint.distill.retrieval import (
    RetrievalError,
    build_preview,
    make_reuse_candidate,
)
from tests.test_s45_retrieval import build, seg


def test_public_preview_hides_private_neighbors(tmp_path) -> None:
    a = seg("a", "私有前段原文。", synthetic=False)
    b = seg("b", "私有命中段原文。", synthetic=False)
    b["prev_segment_id"] = "a"
    c = seg("c", "私有后段原文。", synthetic=False)
    b["next_segment_id"] = "c"
    index = build(tmp_path, [a, b, c])
    hits = index.search("私有命中段").get("hits") or []
    assert hits
    preview = build_preview(
        hits,
        segments_by_id={x["segment_id"]: x for x in index.segments()},
        mode="public",
    )
    text = preview["chapters"][0]["items"][0]
    assert text["redacted_public"] is True
    assert text["original_text"] is None
    assert text["context"]["prev_text"] == ""
    assert text["context"]["next_text"] == ""


def test_forbidden_negated_mention_is_not_filtered(tmp_path) -> None:
    compliant = seg("ok", "本工程禁止采用卷材，采用涂膜施工。", material="涂膜")
    positive = seg("bad", "屋面采用卷材热熔铺贴。", material="卷材")
    index = build(tmp_path, [compliant, positive])
    result = index.search("禁止采用卷材")
    ids = [h["segment_id"] for h in result["hits"]]
    assert "ok" in ids
    assert "bad" not in ids


def test_missing_metadata_fails_hard_filter(tmp_path) -> None:
    item = seg("missing", "屋面防水施工。", scope="")
    index = build(tmp_path, [item])
    result = index.search("屋面防水", scope="合成房建工程")
    assert not result["hits"]
    assert any("scope_missing" in str(item) for item in result.get("excluded", [])) or result.get(
        "filtered", []
    )


def test_candidate_blocks_rejected_or_conflicted_segment() -> None:
    with pytest.raises(RetrievalError) as exc:
        make_reuse_candidate({"text": "合成正文。", "review_status": "rejected"})
    assert exc.value.code == "candidate_review_blocked"

    with pytest.raises(RetrievalError) as exc:
        make_reuse_candidate({"text": "合成正文。", "conflict_group_id": "cg-1"})
    assert exc.value.code == "candidate_conflict_blocked"

    with pytest.raises(RetrievalError) as exc:
        make_reuse_candidate({"text": "采用卷材。", "forbidden": ["卷材"]})
    assert exc.value.code == "candidate_forbidden_blocked"
