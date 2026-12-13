"""S45 历史原文检索测试：全部合成数据，覆盖版本化索引/过滤/别名召回/去重冲突/
三种复用候选/预览公开脱敏/摘要核验与撤销重建/评测脚本指标。"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tenderblueprint.contracts import REUSE_CANDIDATE_KINDS
from tenderblueprint.distill.retrieval import (
    CATEGORIES42,
    RetrievalError,
    RetrievalIndex,
    apply_variable_bindings,
    build_index,
    build_preview,
    evaluate_index,
    find_alias_hits,
    list_versions,
    make_reuse_candidate,
    normalize_revoked,
    tokenize,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "s45"
EVAL_SCRIPT = ROOT / "scripts" / "retrieval_eval.py"


def seg(seg_id: str, text: str, *, source_id: str = "src-a", family: str = "fam-a",
        title: str = "屋面防水", chapter=None, page=1, para=1, synthetic=True,
        review="verified", version="", published="", scope="合成房建工程",
        material="", part="", methods=None, forbidden=None, project="proj-a", figures=None):
    return {
        "segment_id": seg_id, "source_id": source_id, "family": family, "project_id": project,
        "title": title, "chapter_path": chapter if chapter is not None else ["第一章 施工组织", title],
        "text": text, "page": page, "paragraph_no": para, "synthetic": synthetic,
        "review_status": review, "source_version": version, "published_at": published,
        "scope": scope, "material_system": material, "part": part,
        "applicable_methods": methods or [], "forbidden": forbidden or [],
        "figure_refs": figures or [],
    }


def build(tmp_path: Path, segments: list[dict], name: str = "idx") -> RetrievalIndex:
    manifest = build_index(segments, tmp_path / name)
    return RetrievalIndex(manifest["index_dir"])


# ---------------- 分词与别名 ----------------

def test_tokenize_bigrams_phrase_and_alias() -> None:
    toks = tokenize("冬施期间采用商混浇筑混凝土")
    assert "冬施" in toks  # 二元组
    assert "混凝土" in toks  # 短语/整词
    assert "商混" in toks
    hits = find_alias_hits("冬施期间采用商混浇筑混凝土")
    pairs = {(h["alias"], h["canonical"]) for h in hits}
    assert ("商混", "混凝土") in pairs
    assert ("冬施", "冬期施工") in pairs


def test_reuse_kinds_match_contract() -> None:
    assert set(REUSE_CANDIDATE_KINDS) == {"verbatim", "variable", "reference"}


# ---------------- 版本化构建（只读原件、新目录不覆盖） ----------------

def test_build_from_text_headings_and_versions(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    doc = corpus / "施工组织设计.txt"
    content = (
        "# 第一章 施工组织\n\n"
        "施工准备阶段应完成临设搭设与测量放线，并复核图纸会审记录。\n\n"
        "## 屋面防水\n\n"
        "屋面防水卷材热熔铺贴后须压实密封，复核搭接宽度。\n\n"
        "混凝土浇筑前须复核配合比与坍落度，并做好养护安排。\n"
    )
    doc.write_text(content, encoding="utf-8")
    before = (doc.read_bytes(), doc.stat().st_mtime_ns)
    root = tmp_path / "versions"
    m1 = build_index(corpus, root)
    assert (doc.read_bytes(), doc.stat().st_mtime_ns) == before  # 原件只读
    assert m1["segment_count"] == 3 and m1["source_count"] == 1
    assert m1["format_version"] == "1.0"
    first_dir = Path(m1["index_dir"])
    assert (first_dir / "manifest.json").is_file() and (first_dir / "index.sqlite3").is_file()
    snap = {p.name: p.read_bytes() for p in first_dir.iterdir()}

    idx = RetrievalIndex(first_dir)
    segs = idx.segments()
    roof = [s for s in segs if "屋面防水" in s["text"]][0]
    assert roof["chapter_path"] == ["第一章 施工组织", "屋面防水"]
    assert roof["prev_segment_id"] == segs[0]["segment_id"]
    assert segs[0]["next_segment_id"] == roof["segment_id"]
    assert roof["source_digest"] == hashlib.sha256(doc.read_bytes()).hexdigest()

    m2 = build_index(corpus, root)
    assert m2["index_dir"] != m1["index_dir"]
    assert {p.name: p.read_bytes() for p in first_dir.iterdir()} == snap  # 旧版不覆盖
    assert len(list_versions(root)) == 2
    assert m2["index_version"].startswith("v0002")


def test_build_inline_does_not_mutate_input(tmp_path: Path) -> None:
    items = [seg("s1", "屋面防水卷材热熔铺贴施工应复核搭接宽度。")]
    frozen = copy.deepcopy(items)
    build_index(items, tmp_path / "idx")
    assert items == frozen


def test_build_from_legacy_sqlite_readonly(tmp_path: Path) -> None:
    db = tmp_path / "legacy.db"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE ref (origin TEXT, refid TEXT, source TEXT, loc TEXT, k TEXT)")
    con.execute("CREATE TABLE material (k TEXT, body TEXT)")
    con.execute("INSERT INTO material VALUES ('k1', '屋面防水涂膜施工应按遍数复核厚度并留存记录。')")
    con.execute("INSERT INTO ref VALUES ('g', 'ref-1', '合成来源', 'p1', 'k1')")
    con.commit()
    con.close()
    before = db.read_bytes()
    idx = RetrievalIndex(build_index(db, tmp_path / "idx")["index_dir"])
    assert db.read_bytes() == before  # 已有 SQLite 未修改
    assert idx.search("屋面防水涂膜")["hits"][0]["text"].startswith("屋面防水涂膜")


def test_normalize_revoked_package_format() -> None:
    assert normalize_revoked({"revocations": [{"module_id": "m1"}, {"source_id": "s2"}]}) == {"m1", "s2"}
    assert normalize_revoked(["a", "b"]) == {"a", "b"}


# ---------------- 检索：别名/过滤/禁用/语义降级 ----------------

def _filter_corpus(tmp_path: Path) -> RetrievalIndex:
    return build(tmp_path, [
        seg("roof-membrane", "屋面防水卷材热熔铺贴施工，防水卷材搭接密封后复核宽度。",
            source_id="src-membrane", family="fam-m", material="防水卷材", part="屋面"),
        seg("roof-coating", "屋面防水涂膜施工，涂膜防水按遍数刷涂并复核厚度。",
            source_id="src-coating", family="fam-c", material="涂膜防水", part="屋面", methods=["涂膜"]),
        seg("kitchen", "厨房防水涂料施工，厨房部位涂膜防水须重点复核管根节点。",
            source_id="src-kitchen", family="fam-k", title="厨房防水", material="涂膜防水", part="厨房"),
    ])


def test_search_alias_and_reasons(tmp_path: Path) -> None:
    idx = _filter_corpus(tmp_path)
    result = idx.search("冬季施工测温")  # 无冬期段落时不应误报为命中理由来源
    assert result["semantic"]["status"] == "disabled"  # 默认关闭
    winter = build(tmp_path, [seg("w1", "冬期施工应做好混凝土测温与保温覆盖安排。", title="冬期施工")], "idx2")
    hits = winter.search("冬施测温")["hits"]
    assert hits and hits[0]["segment_id"] == "w1"
    assert any(str(r).startswith("alias:") for r in hits[0]["reasons"])
    assert hits[0]["freshness"]["source_digest"]
    assert "coverage" in hits[0]["applicability"]


def test_search_filters_scope_material_part_forbidden(tmp_path: Path) -> None:
    idx = _filter_corpus(tmp_path)
    by_material = idx.search("屋面防水", material_system="涂膜防水")
    mat_ids = [h["segment_id"] for h in by_material["hits"]]
    assert "roof-coating" in mat_ids and "roof-membrane" not in mat_ids
    by_part = idx.search("屋面防水", part="厨房")
    assert [h["segment_id"] for h in by_part["hits"]] == ["kitchen"]
    forb = idx.search("屋面防水禁止采用防水卷材", forbidden_terms=["防水卷材"])
    assert "roof-membrane" not in [h["segment_id"] for h in forb["hits"]]
    assert any(e["reason"].startswith("forbidden:") for e in forb["excluded"])
    auto = idx.search("屋面防水禁止采用防水卷材")
    assert "roof-membrane" not in [h["segment_id"] for h in auto["hits"]]
    assert "防水卷材" in auto["filters"]["auto_forbidden_terms"]
    assert idx.search("屋面防水", scope="市政道路工程")["hits"] == []  # 工程范围不符全排除


def test_semantic_degraded_and_fused(tmp_path: Path) -> None:
    idx = _filter_corpus(tmp_path)
    degraded = idx.search("屋面防水", semantic=True, semantic_model=None)
    assert degraded["semantic"]["status"] == "degraded_no_model"
    assert degraded["hits"]
    def fake_model(_q, texts):
        return [float(t.count("涂膜")) for t in texts]
    fused = idx.search("屋面防水", semantic=True, semantic_model=fake_model)
    assert fused["semantic"]["status"] == "ok"
    assert all("fused_score" in h for h in fused["hits"])
    assert any("fusion:rrf_keyword_semantic" in h["reasons"] for h in fused["hits"])
    def bad_model(_q, _texts):
        raise RuntimeError("no model")
    assert idx.search("屋面防水", semantic=True, semantic_model=bad_model)["semantic"]["status"] == "degraded_semantic_error"


def test_search_revoked_excluded_and_recorded(tmp_path: Path) -> None:
    idx = _filter_corpus(tmp_path)
    result = idx.search("屋面防水", revoked_sources={"src-membrane"})
    assert "roof-membrane" not in [h["segment_id"] for h in result["hits"]]
    assert any(e["reason"] == "revoked" for e in result["excluded"])


# ---------------- 去重与冲突 ----------------

def test_exact_duplicates_merged_same_family_counts_once(tmp_path: Path) -> None:
    text = "混凝土浇筑前须复核配合比与坍落度，浇筑后按规定留置试块并做好养护记录。"
    idx = build(tmp_path, [
        seg("c1", text, source_id="src-c1", family="proj-same", version="v1", review="unreviewed"),
        seg("c2", text, source_id="src-c2", family="proj-same", version="v2", review="verified"),
        seg("c3", text, source_id="src-c3", family="proj-same", version="v3", review="pending_review"),
    ])
    result = idx.search("混凝土浇筑配合比")
    assert len(result["hits"]) == 1
    rep = result["hits"][0]
    assert set(rep["merged_segment_ids"]) == {"c1", "c2", "c3"}
    assert result["family_count"] == 1  # 同一项目多版本按一个来源族计


def test_same_title_different_projects_not_one_family(tmp_path: Path) -> None:
    idx = build(tmp_path, [
        seg("p1", "混凝土浇筑养护应覆盖洒水并留置同条件试块，浇筑记录完整归档。", source_id="s-p1", family="proj-one", project="proj-one"),
        seg("p2", "混凝土泵送坍落度入模前检测，泵送管路冲洗后方可继续泵送施工。", source_id="s-p2", family="proj-two", project="proj-two"),
    ])
    result = idx.search("混凝土浇筑泵送")
    ids = {h["segment_id"] for h in result["hits"]}
    assert ids == {"p1", "p2"}
    assert result["family_count"] == 2


def test_exact_duplicate_across_families_counts_both(tmp_path: Path) -> None:
    text = "混凝土浇筑前须复核配合比与坍落度，浇筑后按规定留置试块并做好养护记录。"
    idx = build(tmp_path, [
        seg("x1", text, source_id="src-x1", family="proj-one", project="proj-one"),
        seg("x2", text, source_id="src-x2", family="proj-two", project="proj-two"),
    ])
    result = idx.search("混凝土浇筑配合比")
    assert len(result["hits"]) == 1
    assert set(result["hits"][0]["provenance_families"]) == {"proj-one", "proj-two"}
    assert result["family_count"] == 2


def test_near_duplicate_without_risk_merges(tmp_path: Path) -> None:
    idx = build(tmp_path, [
        seg("m1", "混凝土浇筑前须复核配合比与坍落度，并做好养护记录安排与复核。", source_id="src-m1"),
        seg("m2", "混凝土浇筑前须核查配合比与坍落度，并做好养护记录安排与复核。", source_id="src-m2", family="fam-m2"),
    ])
    result = idx.search("混凝土浇筑配合比坍落度")
    assert len(result["hits"]) == 1
    assert set(result["hits"][0]["merged_segment_ids"]) == {"m1", "m2"}
    assert result["conflicts"] == []


def test_conflict_number_unit_negation_order_retained_both(tmp_path: Path) -> None:
    a = "防水卷材厚度为3mm，热熔铺贴后不得出现空鼓，卷材搭接宽度为100mm并压实密封处理完成。"
    b = "防水卷材厚度为5mm，热熔铺贴后不得出现空鼓，卷材搭接宽度为100mm并压实密封处理完成。"
    idx = build(tmp_path, [seg("n1", a), seg("n2", b, source_id="src-b", family="fam-b")])
    result = idx.search("防水卷材厚度热熔铺贴")
    assert {h["segment_id"] for h in result["hits"]} == {"n1", "n2"}  # 冲突保留双方
    assert result["conflicts"] and result["conflicts"][0]["disposition"] == "retain_both_no_splice"
    diffs = result["conflicts"][0]["pairs"][0]["differences"]
    assert diffs["numbers"] is True

    idx2 = build(tmp_path, [
        seg("u1", "防水卷材厚度为3mm，热熔铺贴搭接压实后复核密封并留存检验记录。", source_id="src-u1"),
        seg("u2", "防水卷材厚度为3cm，热熔铺贴搭接压实后复核密封并留存检验记录。", source_id="src-u2", family="fam-u2"),
    ], "idx-u")
    res2 = idx2.search("防水卷材厚度热熔铺贴")
    assert res2["conflicts"][0]["pairs"][0]["differences"]["units"] is True

    idx3 = build(tmp_path, [
        seg("g1", "施工人员进入深基坑作业前不得擅自拆除支护，须经安全员确认后方可进入基坑内作业。",
            source_id="src-g1", title="作业风险"),
        seg("g2", "施工人员进入深基坑作业前可以擅自拆除支护，须经安全员确认后方可进入基坑内作业。",
            source_id="src-g2", family="fam-g2", title="作业风险"),
    ], "idx-g")
    res3 = idx3.search("深基坑作业支护")
    assert res3["conflicts"][0]["pairs"][0]["differences"]["negation"] is True

    idx4 = build(tmp_path, [
        seg("o1", "首先清理基层，其次涂刷底油，然后铺贴卷材，最后压实密封处理完成。", source_id="src-o1"),
        seg("o2", "其次清理基层，首先涂刷底油，然后铺贴卷材，最后压实密封处理完成。", source_id="src-o2", family="fam-o2"),
    ], "idx-o")
    res4 = idx4.search("清理基层涂刷底油铺贴卷材")
    assert res4["conflicts"][0]["pairs"][0]["differences"]["order"] is True


def test_new_old_standard_conflict_freshness_separate(tmp_path: Path) -> None:
    old = "屋面防水卷材厚度不得小于3mm，热熔铺贴搭接宽度不得小于100mm并压实密封。"
    new = "屋面防水卷材厚度不得小于4mm，热熔铺贴搭接宽度不得小于100mm并压实密封。"
    idx = build(tmp_path, [
        seg("old1", old, source_id="src-old", family="fam-std", version="2020版", published="2020"),
        seg("new1", new, source_id="src-new", family="fam-std", version="2024版", published="2024"),
    ])
    result = idx.search("屋面防水卷材厚度")
    assert {h["segment_id"] for h in result["hits"]} == {"old1", "new1"}
    versions = {h["freshness"]["source_version"] for h in result["hits"]}
    assert versions == {"2020版", "2024版"}  # 新旧信息保留，不因新就自动合并/优先
    assert result["conflicts"][0]["pairs"][0]["differences"]["version"] is True
    # 无第三种拼接正文：命中文本恰为两段原文
    assert {h["text"] for h in result["hits"]} == {old, new}


# ---------------- 缺上下文只给线索 ----------------

def test_missing_context_hint_only(tmp_path: Path) -> None:
    orphan = seg("orphan", "屋面防水卷材热熔铺贴应复核搭接宽度与密封质量记录完整。", title="", chapter=[], page=None, para=0)
    idx = build(tmp_path, [orphan,
                           seg("full1", "屋面防水施工应复核基层含水率并做好成品保护安排。", para=2)])
    hits = idx.search("屋面防水卷材热熔")["hits"]
    orphan_hit = [h for h in hits if h["segment_id"] == "orphan"][0]
    assert orphan_hit["has_context"] is False
    assert "chapter_path" in orphan_hit["missing_context"]
    for kind in ("verbatim", "variable", "reference"):
        with pytest.raises(RetrievalError) as exc:
            make_reuse_candidate(orphan_hit, kind)
        assert exc.value.code == "candidate_context_missing"
    preview = build_preview(hits, segments_by_id=idx.segment_by_id())
    item = [i for c in preview["chapters"] for i in c["items"] if i["segment_id"] == "orphan"][0]
    assert item["retrieval_hint_only"] is True and item["original_text"].endswith("…")


# ---------------- 三种复用候选与变量绑定 ----------------

def _candidate_segment() -> dict:
    return {
        "segment_id": "cand1", "text": "混凝土保护层厚度为3mm，钢筋间距为3mm，浇筑时复核3mm偏差并留存记录。",
        "source_id": "src-cand", "family": "fam-cand", "source_digest": "d1", "text_hash": "h1",
        "chapter_path": ["第一章"], "page": 2, "paragraph_no": 3, "review_status": "verified",
        "permission": "private", "source_version": "v1", "published_at": "2024",
    }


def test_variable_binding_occurrence_not_global() -> None:
    text = _candidate_segment()["text"]
    new_text, records = apply_variable_bindings(text, [
        {"fact_id": "fact-spacing-001", "old_text": "3mm", "new_text": "5mm", "occurrence": 1},
    ])
    assert "厚度为3mm" in new_text and "间距为5mm" in new_text and new_text.count("3mm") == 2
    assert records[0]["fact_id"] == "fact-spacing-001" and records[0]["start"] > 0

    cand = make_reuse_candidate(_candidate_segment(), "variable", bindings=[
        {"fact_id": "fact-spacing-001", "old_text": "3mm", "new_text": "5mm", "occurrence": 1},
    ])
    assert cand["kind"] == "variable" and cand["candidate_text"] == new_text
    assert "-混凝土保护层厚度为3mm" in cand["diff"]["unified_diff"]
    assert "+混凝土保护层厚度为3mm" in cand["diff"]["unified_diff"]
    assert cand["diff"]["after"] == new_text

    with pytest.raises(RetrievalError) as exc:
        apply_variable_bindings(text, [{"old_text": "3mm", "new_text": "5mm", "occurrence": 0}])
    assert exc.value.code == "binding_fact_missing"
    with pytest.raises(RetrievalError) as exc2:
        apply_variable_bindings(text, [{"fact_id": "f1", "old_text": "99mm", "new_text": "5mm", "occurrence": 0}])
    assert exc2.value.code == "binding_miss"


def test_verbatim_and_rewritten_downgrade() -> None:
    clean = make_reuse_candidate(_candidate_segment(), "verbatim")
    assert clean["kind"] == "verbatim" and clean["is_verbatim"] is True and clean["rewritten"] is False
    changed = make_reuse_candidate(_candidate_segment(), "verbatim", edited_text="改写后的正文。")
    assert changed["kind"] != "verbatim" and changed["is_verbatim"] is False and changed["rewritten"] is True
    assert any("改标" in w for w in changed["warnings"])
    ref = make_reuse_candidate(_candidate_segment(), "reference")
    assert ref["kind"] == "reference"
    with pytest.raises(RetrievalError) as exc:
        make_reuse_candidate(_candidate_segment(), "bogus")
    assert exc.value.code == "reuse_kind_invalid"


def test_residual_forbidden_term_blocks_candidate() -> None:
    with pytest.raises(RetrievalError) as exc:
        make_reuse_candidate(_candidate_segment(), "verbatim",
                             edited_text="由合成姓名甲负责复核混凝土浇筑记录。", forbidden_terms=["合成姓名甲"])
    assert exc.value.code == "residual_blocked"


# ---------------- 预览：公开只留合成、原件断开重建 ----------------

def test_preview_private_public_and_project_values(tmp_path: Path) -> None:
    idx = build(tmp_path, [
        seg("pub1", "屋面防水涂膜施工应按遍数复核厚度。", source_id="src-pub", synthetic=True, para=1, figures=["图-节点示意"]),
        seg("priv1", "屋面防水卷材热熔铺贴应复核搭接宽度。", source_id="src-priv", synthetic=False, para=2),
    ])
    hits = idx.search("屋面防水")["hits"]
    by_id = idx.segment_by_id()
    priv = build_preview(hits, segments_by_id=by_id, mode="private",
                         project_values=[{"fact_id": "fact-1", "value": "100mm", "segment_id": "priv1"}])
    priv_items = {i["segment_id"]: i for c in priv["chapters"] for i in c["items"]}
    assert priv_items["priv1"]["original_text"] and priv_items["priv1"]["project_values"][0]["fact_id"] == "fact-1"
    assert priv_items["pub1"]["evidence"]["source_digest"]
    assert priv_items["pub1"]["evidence"]["figure_refs"] == ["图-节点示意"]

    pub = build_preview(hits, segments_by_id=by_id, mode="public")
    pub_items = {i["segment_id"]: i for c in pub["chapters"] for i in c["items"]}
    assert pub_items["pub1"]["original_text"]
    assert pub_items["priv1"]["original_text"] is None and pub_items["priv1"]["redacted_public"] is True


def test_verify_digest_change_and_rebuild_after_disconnect(tmp_path: Path) -> None:
    corpus = tmp_path / "one.txt"
    content = "屋面防水卷材热熔铺贴施工应复核搭接宽度。\n\n混凝土浇筑前须复核坍落度。\n"
    corpus.write_text(content, encoding="utf-8")
    idx = RetrievalIndex(build_index(corpus, tmp_path / "idx")["index_dir"])
    ok = idx.verify_sources(lambda _sid, _label: corpus.read_bytes())
    assert ok and ok[0]["status"] == "ok"
    changed = idx.verify_sources(lambda _sid, _label: b"changed-bytes")
    assert changed[0]["status"] == "changed"  # 原件摘要变化可检出
    missing = idx.verify_sources(lambda _sid, _label: None)
    assert missing[0]["status"] == "missing"

    # 撤销一个来源后重建：新版本不含该来源，旧版本完好。
    idx2 = build(tmp_path, [
        seg("r1", "屋面防水卷材热熔铺贴应复核搭接宽度。", source_id="src-keep"),
        seg("r2", "屋面防水涂膜施工应复核涂膜厚度。", source_id="src-revoke"),
    ], "idx-revoke")
    old_dir = idx2.version_dir
    old_manifest = (old_dir / "manifest.json").read_bytes()
    rebuilt = idx2.rebuild(tmp_path / "idx-revoke-root", revocations={"src-revoke"})
    assert rebuilt["parent_index_version"] == idx2.index_version
    assert rebuilt["revoked_applied"] == ["src-revoke"]
    assert rebuilt["segment_count"] == 1
    assert (old_dir / "manifest.json").read_bytes() == old_manifest
    new_idx = RetrievalIndex(rebuilt["index_dir"])
    assert new_idx.search("屋面防水")["hits"][0]["segment_id"] == "r1"
    assert new_idx.verify_sources(revocations={"src-keep"})[0]["status"] == "revoked"


# ---------------- 评测：标注指标与无标注运行结果 ----------------

def _fixture_queries() -> list[dict]:
    doc = json.loads((FIXTURES / "queries.json").read_text(encoding="utf-8"))
    return doc["queries"]


@pytest.mark.parametrize("fields", [
    {"page": None, "paragraph_no": 0}, {"chapter_path": [" "]},
    {"source_digest": ""}, {"source_id": None},
])
def test_candidate_requires_context(fields) -> None:
    with pytest.raises(RetrievalError) as exc:
        make_reuse_candidate({**_candidate_segment(), "has_context": True, **fields})
    assert exc.value.code == "candidate_context_missing"


def test_forbidden_adoption_counts_only_top_including_merged_and_unsolved() -> None:
    class Index:
        def search(self, query, **kwargs):
            return {"hits": [
                {"segment_id": "a", "merged_segment_ids": ["a", "b"], "coverage": 1.0},
                {"segment_id": "c", "coverage": 0.9},
            ]}

    result = evaluate_index(Index(), [
        {"relevant": ["a"], "forbidden": ["c"]},
        {"relevant": [], "forbidden": ["a"]},
        {"relevant": ["c"], "forbidden": ["b"]},
    ])
    assert [q["forbidden_adopted"] for q in result["per_query"]] == [False, True, True]
    assert result["forbidden_hits_in_topk"] == 3
    assert result["forbidden_adopted_count"] == 2
    assert result["nosolution_misadopted_count"] == 1


def test_eval_fixtures_hit_rate_and_zero_forbidden(tmp_path: Path) -> None:
    idx = RetrievalIndex(build_index(FIXTURES / "corpus.json", tmp_path / "eval-idx")["index_dir"])
    report = evaluate_index(idx, _fixture_queries(), limit=5)
    assert report["annotated"] is True
    assert report["hit_at_k"] is not None and report["hit_at_k"] >= 0.9
    assert report["forbidden_adopted_count"] == 0
    assert report["nosolution_misadopted_count"] == 0
    assert report["coverage_gaps_below_two"] == []
    assert report["split_leakage_families"] == []
    for name in CATEGORIES42:
        assert report["per_category"][name]["count"] >= 2, name
    types = {q["type"] for q in report["per_query"]}
    assert {"abbrev", "synonym", "negative", "nosolution"} <= types


def test_eval_without_annotations_reports_runtime_only(tmp_path: Path) -> None:
    idx = RetrievalIndex(build_index(FIXTURES / "corpus.json", tmp_path / "eval-idx2")["index_dir"])
    queries = [{k: v for k, v in q.items() if k not in ("relevant", "forbidden")}
               for q in _fixture_queries()[:6]]
    report = evaluate_index(idx, queries, limit=5)
    assert report["annotated"] is False
    assert report["hit_at_k"] is None and report["target_met"] is None
    assert report["forbidden_adopted_count"] is None and report["nosolution_misadopted_count"] is None
    assert "未测" in report["note"]
    assert report["query_count"] == 6 and report["runtime_hit_count"] >= 0


def test_eval_script_cli_strict(tmp_path: Path) -> None:
    manifest = build_index(FIXTURES / "corpus.json", tmp_path / "cli-idx")
    proc = subprocess.run(
        [sys.executable, str(EVAL_SCRIPT), "--index", str(manifest["index_dir"]),
         "--queries", str(FIXTURES / "queries.json"), "--strict"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["hit_at_k"] >= 0.9 and report["forbidden_adopted_count"] == 0
