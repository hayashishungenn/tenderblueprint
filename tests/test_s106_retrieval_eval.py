"""S106 检索评测扩展与抽取检查点测试（全部合成数据、离线）。

覆盖：Hit@k/Recall@k/MRR 公式、未标注显式计数且不计入指标、阈值未达
显式失败（不静默放行）、来源引用保留、既有键语义不变；检查点同内容/
范围/版本续跑不重做、内容/范围/版本变更错续拒绝、单件变更拒绝、
重复 mark_done 拒绝、损坏文件显式报错。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill.extraction_checkpoint import (
    ExtractionCheckpoint,
    ExtractionCheckpointError,
    digest_input,
    digest_item,
)
from tenderblueprint.distill.retrieval import (
    RetrievalError,
    RetrievalIndex,
    build_index,
    evaluate_index,
)


def _seg(seg_id: str, text: str, *, source_id: str = "src-a", family: str = "fam-a",
         title: str = "合成章节", page: int = 1, para: int = 1) -> dict:
    return {
        "segment_id": seg_id, "source_id": source_id, "family": family,
        "project_id": "proj-s106", "title": title,
        "chapter_path": ["第一章 施工组织", title], "text": text,
        "page": page, "paragraph_no": para, "synthetic": True,
        "review_status": "verified", "scope": "合成房建工程",
    }


def _build(tmp_path: Path, segments: list[dict]) -> RetrievalIndex:
    return RetrievalIndex(build_index(segments, tmp_path / "idx")["index_dir"])


def _corpus(tmp_path: Path) -> RetrievalIndex:
    return _build(tmp_path, [
        _seg("a", "混凝土浇筑采用泵送工艺控制坍落度", para=1),
        _seg("b", "模板工程采用盘扣式支撑体系", para=2),
        _seg("c", "临时用电采用三相五线制TN-S系统", para=3),
    ])


class _StubIndex:
    """可控排名的替身索引：按预置顺序返回 hits。"""

    def __init__(self, order: list[dict]):
        self._order = order

    def search(self, query, **kwargs):
        return {"hits": list(self._order)}


def _hit(seg_id: str, **kw) -> dict:
    base = {"segment_id": seg_id, "source_id": "src-a",
            "source_digest": "d-" + seg_id, "chapter_path": ["合成章"],
            "page": 1, "paragraph_no": 1, "coverage": 1.0,
            "has_context": True, "merged_segment_ids": [seg_id],
            "text": "合成正文", "family": "fam-a"}
    base.update(kw)
    return base


# ---------------- 评测公式：Hit@k / Recall@k / MRR ----------------

def test_formulas_with_stub() -> None:
    idx = _StubIndex([_hit("x"), _hit("a"), _hit("b")])
    report = evaluate_index(idx, [
        {"id": "q1", "text": "混凝土", "relevant": ["a", "b"]},
        {"id": "q2", "text": "模板", "relevant": ["a"]},
    ], limit=3, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    # q1: rank=2 → hit, recall=2/2, rr=1/2; q2: rank=2 → hit, recall=1/1, rr=1/2
    assert report["hit_at_k"] == 1.0
    assert report["recall_at_k"] == 1.0
    assert report["mrr"] == 0.5
    assert report["k"] == 3 and report["limit"] == 3
    q1, q2 = report["per_query"]
    assert q1["first_relevant_rank"] == 2
    assert q1["relevant_hit_count"] == 2 and q1["relevant_count"] == 2
    assert q1["recall_at_k"] == 1.0 and q1["reciprocal_rank"] == 0.5
    assert q2["reciprocal_rank"] == 0.5
    assert report["passed"] is True and report["failures"] == []


def test_recall_counts_merged_and_limit_truncates() -> None:
    idx = _StubIndex([_hit("a", merged_segment_ids=["a", "a2"]), _hit("b")])
    report = evaluate_index(idx, [
        {"id": "q1", "text": "t", "relevant": ["a2", "b", "z"]},
    ], limit=2, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    assert report["per_query"][0]["relevant_hit_count"] == 2
    assert report["per_query"][0]["recall_at_k"] == pytest.approx(2 / 3, abs=1e-4)
    assert report["recall_at_k"] == pytest.approx(2 / 3, abs=1e-4)
    # rank 超出 limit 视为未命中：relevant 仅在第 3 位、第 1 位均未命中
    idx2 = _StubIndex([_hit("x"), _hit("y"), _hit("a")])
    report2 = evaluate_index(idx2, [
        {"id": "q2", "text": "t", "relevant": ["a"]},
    ], limit=2, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    assert report2["per_query"][0]["hit_at_k"] is False
    assert report2["per_query"][0]["reciprocal_rank"] == 0.0
    assert report2["hit_at_k"] == 0.0 and report2["mrr"] == 0.0


def test_evidence_source_refs_retained() -> None:
    idx = _StubIndex([_hit("a")])
    report = evaluate_index(idx, [
        {"id": "q1", "text": "t", "relevant": ["a"]},
    ], limit=5, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    ev = report["per_query"][0]["evidence"]
    assert ev == [{"segment_id": "a", "source_id": "src-a",
                   "source_digest": "d-a", "chapter_path": ["合成章"],
                   "page": 1, "paragraph_no": 1}]


# ---------------- 反例：未标注冒充通过 / 阈值静默放行 ----------------

def test_unannotated_explicit_and_blocks_pass() -> None:
    idx = _StubIndex([_hit("a")])
    report = evaluate_index(idx, [
        {"id": "q1", "text": "t", "relevant": ["a"]},
        {"id": "q2", "text": "unlabelled"},
    ], limit=5, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    assert report["annotated_count"] == 1
    assert report["unannotated_count"] == 1
    assert report["annotated"] is True
    # 未标注不计入指标分母，指标本身满分；但 passed 因未标注显式失败
    assert report["hit_at_k"] == 1.0 and report["recall_at_k"] == 1.0
    assert report["passed"] is False
    assert "unannotated_present:1" in report["failures"]
    assert report["threshold_met"] is False
    q2 = report["per_query"][1]
    assert q2["annotated"] is False and q2["hit_at_k"] is None
    assert q2["recall_at_k"] is None and q2["reciprocal_rank"] is None


def test_no_annotation_metrics_none_and_fail() -> None:
    idx = _StubIndex([_hit("a")])
    report = evaluate_index(idx, [{"id": "q1", "text": "t"}], limit=5)
    assert report["annotated"] is False
    assert report["hit_at_k"] is None and report["recall_at_k"] is None
    assert report["mrr"] is None
    assert report["passed"] is False
    assert "no_solvable_annotations" in report["failures"]
    assert report["threshold_met"] is None
    assert report["unannotated_count"] == 1 and report["annotated_count"] == 0


def test_threshold_miss_fails_loudly() -> None:
    idx = _StubIndex([_hit("a")])
    report = evaluate_index(idx, [
        {"id": "q1", "text": "t", "relevant": ["a"]},
        {"id": "q2", "text": "t", "relevant": ["z"]},
    ], limit=5)  # 默认阈值 0.9：hit/recall/mrr 均为 0.5
    assert report["hit_at_k"] == 0.5
    assert report["recall_at_k"] == 0.5
    assert report["mrr"] == 0.5
    assert report["passed"] is False
    assert any(f.startswith("hit_at_k_below_threshold") for f in report["failures"])
    assert any(f.startswith("recall_at_k_below_threshold") for f in report["failures"])
    assert any(f.startswith("mrr_below_threshold") for f in report["failures"])
    assert report["thresholds"] == {"hit_at_k": 0.9, "recall_at_k": 0.9, "mrr": 0.9}
    assert report["target_hit_at_k"] == 0.9 and report["target_met"] is False


def test_custom_thresholds_and_invalid() -> None:
    idx = _StubIndex([_hit("a")])
    ok = evaluate_index(idx, [{"id": "q1", "text": "t", "relevant": ["a"]}],
                        limit=5, hit_threshold=1.0, recall_threshold=1.0,
                        mrr_threshold=1.0)
    assert ok["passed"] is True
    with pytest.raises(RetrievalError) as exc:
        evaluate_index(idx, [], hit_threshold=1.5)
    assert exc.value.code == "threshold_invalid"
    with pytest.raises(RetrievalError):
        evaluate_index(idx, [], mrr_threshold=-0.1)


def test_passed_includes_forbidden_and_nosolution_adoption() -> None:
    # 禁用采纳：top 命中 forbidden → passed=false（与 --strict 同 verdict）
    idx = _StubIndex([_hit("a")])
    report = evaluate_index(idx, [
        {"id": "q1", "text": "t", "relevant": ["z"], "forbidden": ["a"]},
    ], limit=5, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    assert report["forbidden_adopted_count"] == 1
    assert report["passed"] is False
    assert "forbidden_adopted_present:1" in report["failures"]
    # 无解误采纳：relevant 为空但 top 被采纳 → passed=false
    report2 = evaluate_index(idx, [
        {"id": "q2", "text": "t", "relevant": []},
    ], limit=5, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    assert report2["nosolution_misadopted_count"] == 1
    assert report2["passed"] is False
    assert "nosolution_misadopted_present:1" in report2["failures"]


def test_existing_keys_semantics_unchanged(tmp_path: Path) -> None:
    idx = _corpus(tmp_path)
    report = evaluate_index(idx, [
        {"id": "q1", "text": "混凝土泵送坍落度", "relevant": ["a"]},
    ], limit=5, hit_threshold=0.0, recall_threshold=0.0, mrr_threshold=0.0)
    assert report["format"] == "tenderblueprint-retrieval-eval"
    assert report["hit_at_k"] == 1.0
    assert report["solvable_count"] == 1
    assert report["forbidden_adopted_count"] == 0
    assert report["nosolution_count"] == 0
    assert report["per_query"][0]["first_relevant_rank"] == 1
    assert report["per_query"][0]["evidence"][0]["segment_id"] == "a"


# ---------------- 抽取检查点 ----------------

_ITEMS = [
    {"item_id": "i1", "content": "合成段落一"},
    {"item_id": "i2", "content": "合成段落二"},
    {"item_id": "i3", "content": "合成段落三"},
]


def _binding(**over) -> dict:
    base = {"input_digest": digest_input("合成输入语料v1"),
            "scope": "合成标段A", "extractor_version": "extract-v1"}
    base.update(over)
    return base


def _marked(tmp_path: Path) -> tuple[ExtractionCheckpoint, Path]:
    path = tmp_path / "checkpoint.json"
    cp = ExtractionCheckpoint.load_or_create(path, **_binding())
    for item in _ITEMS[:2]:
        cp.mark_done(item["item_id"], item_digest=digest_item(item["content"]),
                     result_digest="r-" + item["item_id"])
    return cp, path


def test_checkpoint_resume_skips_done(tmp_path: Path) -> None:
    _cp, path = _marked(tmp_path)
    resumed = ExtractionCheckpoint.load(path, **_binding())
    pending = resumed.pending(_ITEMS)
    assert [p["item_id"] for p in pending] == ["i3"]
    assert resumed.is_done("i1") and resumed.is_done("i2")
    assert resumed.summary()["done_count"] == 2
    assert resumed.summary()["done_ids"] == ["i1", "i2"]


def test_checkpoint_mismatch_refuses_wrong_resume(tmp_path: Path) -> None:
    _cp, path = _marked(tmp_path)
    for over in ({"input_digest": digest_input("改后的输入")},
                 {"scope": "合成标段B"},
                 {"extractor_version": "extract-v2"}):
        with pytest.raises(ExtractionCheckpointError) as exc:
            ExtractionCheckpoint.load(path, **_binding(**over))
        assert exc.value.code == "checkpoint_mismatch"
    # 篡改文件中绑定字段同样被拒（即便调用方参数与篡改后一致也由摘要口径拦截，
    # 此处仅验证 mismatch 码）。
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["scope"] = "被篡改的范围"
    path.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ExtractionCheckpointError) as exc:
        ExtractionCheckpoint.load(path, **_binding())
    assert exc.value.code == "checkpoint_mismatch"


def test_checkpoint_item_changed_refused(tmp_path: Path) -> None:
    _cp, path = _marked(tmp_path)
    resumed = ExtractionCheckpoint.load(path, **_binding())
    changed = [dict(_ITEMS[0], content="改过的段落一"), _ITEMS[1], _ITEMS[2]]
    with pytest.raises(ExtractionCheckpointError) as exc:
        resumed.pending(changed)
    assert exc.value.code == "checkpoint_item_changed"
    # 用显式 item_digest 字段变更同样拦截
    changed2 = [dict(_ITEMS[0], item_digest="0" * 64), _ITEMS[1], _ITEMS[2]]
    with pytest.raises(ExtractionCheckpointError) as exc2:
        resumed.pending(changed2)
    assert exc2.value.code == "checkpoint_item_changed"


def test_checkpoint_duplicate_mark_refused(tmp_path: Path) -> None:
    cp, _path = _marked(tmp_path)
    with pytest.raises(ExtractionCheckpointError) as exc:
        cp.mark_done("i1", item_digest=digest_item(_ITEMS[0]["content"]))
    assert exc.value.code == "checkpoint_duplicate"
    assert cp.summary()["done_count"] == 2


def test_checkpoint_corrupt_and_missing(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint.json"
    with pytest.raises(ExtractionCheckpointError) as exc:
        ExtractionCheckpoint.load(path, **_binding())
    assert exc.value.code == "checkpoint_missing"
    path.write_text("{不是合法JSON", encoding="utf-8")
    with pytest.raises(ExtractionCheckpointError) as exc2:
        ExtractionCheckpoint.load_or_create(path, **_binding())
    assert exc2.value.code == "checkpoint_invalid"
    path.write_text(json.dumps({"format": "wrong", "done": {}}), encoding="utf-8")
    with pytest.raises(ExtractionCheckpointError) as exc3:
        ExtractionCheckpoint.load(path, **_binding())
    assert exc3.value.code == "checkpoint_invalid"


def test_checkpoint_binding_required(tmp_path: Path) -> None:
    for over in ({"input_digest": ""}, {"scope": ""}, {"extractor_version": ""}):
        with pytest.raises(ExtractionCheckpointError) as exc:
            ExtractionCheckpoint.load_or_create(
                tmp_path / "c.json", **_binding(**over))
        assert exc.value.code == "checkpoint_binding_missing"


def test_digest_stability() -> None:
    assert digest_input("合成") == digest_input("合成")
    assert digest_input({"b": 1, "a": 2}) == digest_input({"a": 2, "b": 1})
    assert digest_input("a") != digest_input("b")
    assert digest_item("x") == digest_input("x")
