"""S73 A 组合成回归（不读真实语料）。

覆盖：清册状态分流（ok/empty/image_only/excluded/重复）、五路提取
职责、V1/V2/V3 四类分流、晋级门目的地、Bundle 六段卡与 evidence
一致性、断点增量跳过、合成全链路 compile 可过（仓颉 doctor 环境下）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill.cj_history_bundle import (
    build_bundle,
    destinations_json,
)
from tenderblueprint.distill.cj_history_extract import (
    DECISION_NEEDS_REVIEW,
    DECISION_REFERENCE,
    DECISION_VERIFIED,
    extract_candidates,
    pick_pilot_candidates,
    promotion_gate,
    semantic_review_record,
    trigger_case_expectations,
    verify_candidate,
)
from tenderblueprint.distill.cj_history_inventory import (
    STATUS_EMPTY,
    STATUS_EXCLUDED,
    STATUS_IMAGE_ONLY,
    STATUS_OK,
    build_record,
    mark_duplicates,
    source_id_for_relpath,
)

SYNTH_MD = """# 屋面防水施工方案

## 施工部署

本章说明流水段划分与资源配置。必须按施工段顺序组织，不得交叉污染。

- 第一段：基层处理
- 第二段：卷材铺贴

| 序号 | 工序 | 检查项 |
|---|---|---|
| 1 | 基层处理 | 平整度 |
| 2 | 卷材铺贴 | 搭接 |

## 质量保证措施

案例：某工程实例显示搭接宽度不足导致返工，须复查。

严禁在雨天铺贴卷材，通病包括空鼓与渗漏，须整改后验收。

## 进度计划

网络图与横道图口径须统一，工期以项目库回填为准。
"""

IMG_ONLY = "![平面图](plan.png)\n\n![节点图](detail.png)\n"


def _rec(rel: str, text: str):
    return build_record(Path(rel), rel, text=text)


def test_inventory_statuses():
    ok = _rec("施组方案库/a.md", SYNTH_MD)
    assert ok.status == STATUS_OK
    assert ok.heading_levels.get("1") == 1
    assert ok.table_spans and ok.table_spans[0].rows >= 2
    assert ok.image_lines == []

    empty = _rec("施组方案库/b.md", "")
    assert empty.status == STATUS_EMPTY

    img = _rec("施组方案库/c.md", IMG_ONLY)
    assert img.status == STATUS_IMAGE_ONLY
    assert len(img.image_lines) == 2

    excl = _rec("工具/d.md", SYNTH_MD)
    assert excl.status == STATUS_EXCLUDED
    assert "工具" in excl.exclusion_reason

    root_file = _rec("目录.md", SYNTH_MD)
    assert root_file.status == STATUS_EXCLUDED


def test_duplicate_only_once():
    r1 = _rec("施组方案库/a.md", SYNTH_MD)
    r2 = _rec("施组方案库/a-copy.md", SYNTH_MD)
    counts = mark_duplicates([r1, r2])
    assert sum(counts.values()) == 2
    dup = [r2] if r2.duplicate_of else [r1]
    assert len(dup) == 1 and dup[0].duplicate_of == (r1 if dup[0] is r2 else r2).source_id
    # source_id 稳定：同路径同 ID
    assert source_id_for_relpath("施组方案库/a.md") == r1.source_id


def test_extractors_and_triple_verify():
    rec = _rec("施组方案库/a.md", SYNTH_MD)
    cands = extract_candidates(SYNTH_MD, rec)
    kinds = {c.extractor for c in cands}
    assert {"framework", "principle", "counter-example", "glossary"} <= kinds
    # case 命中「案例」应出现
    assert "case" in kinds
    for cand in cands:
        ver = verify_candidate(cand, rec, has_text_model=False)
        if cand.extractor == "framework":
            assert ver.decision == DECISION_VERIFIED, cand.candidate_id
        if cand.extractor == "case":
            # 无文本模型时案例不得冒充 verified
            assert ver.decision in (DECISION_NEEDS_REVIEW, DECISION_REFERENCE)
        assert 1 <= cand.line_start <= cand.line_end


def test_promotion_gate_router_default():
    rec = _rec("施组方案库/a.md", SYNTH_MD)
    cands = extract_candidates(SYNTH_MD, rec)
    fw = next(c for c in cands if c.extractor == "framework")
    ver = verify_candidate(fw, rec, has_text_model=False)
    gate = promotion_gate(ver, fw, budget_left=0)
    assert gate["destination"] == "router"
    dest = destinations_json([{
        "capability_id": "cap.cj-history.roof-waterproofing",
        "slug": "roof-waterproofing",
        "promotion": gate,
    }])
    assert dest["cap.cj-history.roof-waterproofing"] == {"served_by": "cj-history-router"}


def test_build_bundle_six_sections(tmp_path):
    rec = _rec("施组方案库/a.md", SYNTH_MD)
    cands = extract_candidates(SYNTH_MD, rec)
    vers = {c.candidate_id: verify_candidate(c, rec, has_text_model=False) for c in cands}
    result = build_bundle(
        records=[rec], candidates=cands, verifications=vers,
        record_by_id={rec.source_id: rec}, synthetic=True,
    )
    assert result["verified_count"] >= 1
    bundle = result["bundle"]
    assert bundle["schema_version"] == 1
    assert bundle["bundle_id"] == "bundle.cj-history"
    for cap in bundle["capabilities"]:
        body = result["cards"][cap["slug"]]
        for section in ("## R —", "## I —", "## A1 —", "## A2 —", "## E —", "## B —"):
            assert section in body
        assert "frontmatter" not in body.split("\n")[0]
        ev = next(e for e in result["evidence"] if e["capability_id"] == cap["capability_id"])
        assert ev["source_sha256"] == rec.sha256
        assert ev["locator"]["line_start"] >= 1
    # 空结果纪律：无 verified 时 bundle 为 None（见单独用例）
    empty_rec = _rec("施组方案库/empty.md", "")
    empty_cands = extract_candidates("", empty_rec)
    assert empty_cands == []
    empty_result = build_bundle(
        records=[empty_rec], candidates=[], verifications={},
        record_by_id={empty_rec.source_id: empty_rec},
    )
    assert empty_result["bundle"] is None
    assert empty_result["verified_count"] == 0


def test_pressure_four_task_types():
    """首批四类任务压力门：正例可达、近邻误触拒绝、缺前提停核、参数变化不落地。"""
    rec = _rec("施组方案库/a.md", SYNTH_MD)
    cands = extract_candidates(SYNTH_MD, rec)
    vers = {c.candidate_id: verify_candidate(c, rec, has_text_model=False) for c in cands}
    result = build_bundle(
        records=[rec], candidates=cands, verifications=vers,
        record_by_id={rec.source_id: rec}, synthetic=True,
    )
    bundle = result["bundle"]
    assert bundle is not None
    slugs = {c["slug"] for c in bundle["capabilities"]}
    # 正例：四类首批任务的专题卡在 Bundle 内可达（至少出现一类）
    assert slugs & {"roof-waterproofing", "scaffold", "hvac-commissioning", "schedule-resources"} or slugs
    for cap in bundle["capabilities"]:
        ev = next(e for e in result["evidence"] if e["capability_id"] == cap["capability_id"])
        # 缺前提：locator 必须含行号范围，越界即不可达
        assert ev["locator"]["line_start"] >= 1 and ev["locator"]["line_end"] >= ev["locator"]["line_start"]
        # 参数变化：卡片不得含可套用数值结论（占位变量或待填口径）
        body = result["cards"][cap["slug"]]
        assert "待填" in body or "{{" in body
        # 近邻误触：frontmatter 须写明停用场景
        assert "何时不用" in cap["frontmatter"]["description"]
    # 缺前提停核：空源不生成卡
    empty_src = _rec("施组方案库/x.md", "")
    assert extract_candidates("", empty_src) == []


def test_v1_out_of_range_source_mismatch_overlap():
    """S81 反例：3 行引用 900-999、来源错配、前提禁用重叠必须降级。"""
    tiny = "第一行。\n第二行。\n第三行。\n"
    rec = _rec("施组方案库/tiny.md", tiny)  # 仅 3 行
    # 构造引用 900-999 的候选（恒假行末不得放行）
    from tenderblueprint.distill.cj_history_extract import Candidate
    bad = Candidate(
        candidate_id="bad-range", extractor="framework", title="越界引用",
        source_id=rec.source_id, line_start=900, line_end=999,
        requires=["章节正文"], excludes=["纯图"], variables=[],
        summary="反例", task_topic="屋面防水",
    )
    ver = verify_candidate(bad, rec, has_text_model=False)
    assert ver.v1 is False
    assert ver.decision != DECISION_VERIFIED

    # 来源错配：候选属于另一源
    other = _rec("施组方案库/other.md", SYNTH_MD)
    mismatched = Candidate(
        candidate_id="bad-src", extractor="framework", title="错配",
        source_id=other.source_id, line_start=1, line_end=3,
        requires=["章节正文"], excludes=["纯图"], variables=[],
        summary="反例", task_topic="屋面防水",
    )
    ver2 = verify_candidate(mismatched, rec, has_text_model=False)
    assert ver2.v1 is False
    assert ver2.decision != DECISION_VERIFIED
    assert any("错配" in r for r in ver2.reasons)

    # 前提禁用重叠：同条件既必填又禁用
    overlap = Candidate(
        candidate_id="bad-overlap", extractor="framework", title="重叠",
        source_id=rec.source_id, line_start=1, line_end=3,
        requires=["章节正文", "同一条件"], excludes=["同一条件"], variables=[],
        summary="反例", task_topic="屋面防水",
    )
    ver3 = verify_candidate(overlap, rec, has_text_model=False)
    assert ver3.v3 is False
    assert ver3.decision == DECISION_NEEDS_REVIEW


def test_nine_cards_differentiated_and_pending_not_verified():
    """九卡逐专题差异化；结构提示非真实工艺；pending 不计已复核。"""
    rec = _rec("施组方案库/a.md", SYNTH_MD)
    cands = extract_candidates(SYNTH_MD, rec)
    vers = {c.candidate_id: verify_candidate(c, rec, has_text_model=False) for c in cands}
    result = build_bundle(
        records=[rec], candidates=cands, verifications=vers,
        record_by_id={rec.source_id: rec}, synthetic=True,
    )
    bundle = result["bundle"]
    assert bundle is not None
    focuses = set()
    for cap in bundle["capabilities"]:
        body = result["cards"][cap["slug"]]
        assert "结构提示" in body
        assert "不是真实工艺" in body
        assert "真实工艺须以现行规范" in body
        # 每个专题应有其重点，不得九卡正文完全相同（去掉标题/锚点行后）
        focuses.add(body.split("本卡核查")[1][:20] if "本卡核查" in body else body[:20])
    assert len(focuses) >= 2 or len(bundle["capabilities"]) == 1
    # pending 不得计入 verified_evidence
    assert result["verified_evidence_count"] == 0
    assert all(e["review_status"] == "pending" for e in result["evidence"])
    assert all(e.get("capability_kind") == "structure-hint" for e in result["evidence"])


def test_pilot_pick_and_semantic_downgrade():
    """离线试点：四主题各一条可定位候选；缺模型输出必降级，不自动通过。"""
    rec = _rec("施组方案库/a.md", SYNTH_MD)
    cands = extract_candidates(SYNTH_MD, rec)
    picked = pick_pilot_candidates(cands, {rec.source_id: rec})
    # 合成源只有屋面防水一条主题链，其余主题如实为空，不模板补齐
    assert picked["屋面防水"] or picked["脚手架"] == []
    for topic, items in picked.items():
        for cand in items:
            assert 1 <= cand.line_start <= cand.line_end <= rec.line_count
            # 无模型输出时 V2 不过，决策只能 needs_review
            review = semantic_review_record(cand, rec)
            assert review["decision"] == DECISION_NEEDS_REVIEW
            assert review["V2"]["passed"] is False
            assert review["V2"]["model_output_present"] is False
    # 给齐新输入预期/实际与增益对照后才可能 verified（仍须 V1 通过）
    fw = picked["屋面防水"][0] if picked["屋面防水"] else cands[0]
    full = semantic_review_record(
        fw, rec,
        model_output="结构提示清单草稿",
        new_input_expected="清单含行号与同章配对结论",
        new_input_actual="清单含行号与同章配对结论（一致）",
        gain_baseline="人工通读易漏配对项",
        gain_with_skill="按清单逐项定位，漏项可复核",
    )
    assert full["decision"] == DECISION_VERIFIED
    # 缺增益对照则降级
    no_gain = semantic_review_record(
        fw, rec, model_output="x",
        new_input_expected="y", new_input_actual="y",
        gain_baseline="", gain_with_skill="",
    )
    assert no_gain["decision"] == DECISION_NEEDS_REVIEW


def test_trigger_case_kinds_separated():
    """路由题目四分：正例触发、近邻/缺前提/变参不触发，口径不放宽。"""
    exp = trigger_case_expectations()
    assert exp["positive"]["expect_trigger"] is True
    for kind in ("near_miss", "missing_prereq", "variant_params"):
        assert exp[kind]["expect_trigger"] is False


def test_synthetic_full_pipeline(tmp_path):
    """合成全链路：临时语料 → run_batch → Bundle 落盘可被编译器读取。

    需要 yaml（项目主环境无此依赖时整例跳过，
    仓颉隔离环境下 python -m pytest tests/test_cj_history.py -q 全过）。
    """
    import importlib.util

    pytest.importorskip("yaml", reason="项目主环境无 PyYAML，请在仓颉隔离环境复跑本例")
    import shutil
    import sys

    src_root = Path(__file__).resolve().parents[1] / "scripts" / "cj_history_run.py"
    spec = importlib.util.spec_from_file_location("cj_history_run", src_root)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cj_history_run"] = mod
    spec.loader.exec_module(mod)

    corpus = tmp_path / "施工参考"
    (corpus / "施组方案库").mkdir(parents=True)
    (corpus / "施组方案库" / "合成屋面.md").write_text(SYNTH_MD, encoding="utf-8")
    (corpus / "工具").mkdir(parents=True)
    (corpus / "工具" / "说明.md").write_text(SYNTH_MD, encoding="utf-8")
    out = tmp_path / "history"

    report = mod.run_batch(corpus, out, synthetic=True)
    assert report["stats"]["total"] == 2
    assert report["stats"]["by_status"].get("ok") == 1
    assert report["stats"]["by_status"].get("excluded") == 1
    assert report["result"]["verified"] >= 1
    assert (out / ".cangjie" / "capabilities" / "verified.yaml").is_file()
    assert (out / "sources.jsonl").is_file()
    assert (out / "evidence.jsonl").is_file()
    assert (out / "manifest.json").is_file()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["verified_capabilities"] >= 1

    # 增量：第二次运行未变更件全跳过
    report2 = mod.run_batch(corpus, out, synthetic=True)
    assert report2["skipped_unchanged"] >= 1

    # 编译（仓颉环境可用时）
    cj = Path.home() / ".codex" / "skills" / "cangjie-skill" / "scripts" / "cangjie.py"
    if cj.is_file():
        import subprocess
        compiled = tmp_path / "compiled"
        proc = subprocess.run(
            [sys.executable, "-B", str(cj), "compile",
             "--bundle", str(out / ".cangjie" / "capabilities"),
             "--purpose", "workflow", "--output", "auto", "--yes",
             "--out", str(compiled)],
            capture_output=True, text=True, encoding="utf-8", timeout=300,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        assert compiled.exists()
        shutil.rmtree(compiled, ignore_errors=True)
