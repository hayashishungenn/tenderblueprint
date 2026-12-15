"""S74 B组合成测试：不读真实资料。"""
import json
from pathlib import Path

import pytest

from tenderblueprint.distill.cj_books import (
    CjBooksError, VERSION, block_match_keys, extract_candidates, inventory_snapshot,
    page_coverage, proof_index, proof_matches, promotion_gate,
    usable_blocks, verify_candidate,
)
from tenderblueprint.distill.cj_books_bundle import build_bundle, render_card


def _books_pages():
    books = []
    pages = []
    for root in ("b01", "b02", "b03", "b04"):
        n = {"b01": 11, "b02": 8, "b03": 6, "b04": 17}[root]
        for i in range(n):
            sid = f"dst-{root}{i:02d}"
            books.append({"source_id": sid, "root_id": root, "page_count": 2, "toc_entries": [], "conflicts": []})
            for p in (1, 2):
                pages.append({
                    "page_id": f"{sid}#p{p}", "source_id": sid, "root_id": root,
                    "page_no": p, "status": "native_ok",
                    "blocks": [{
                        "block_id": f"{sid}#p{p}#b01", "source_id": sid,
                        "text": "必须按顺序检查，先基层处理，然后验收。注意不得在禁用条件下施工。",
                        "kind": "paragraph", "ordinal": 1, "reading_order": 1, "chapter": "合成章",
                    }],
                })
    return books, pages


def test_inventory_snapshot_reconciles_synthetic():
    books, pages = _books_pages()
    snap = inventory_snapshot(books, pages, held_page_ids=set(), isolated_page_ids=set(),
                              expected_books=42, expected_pages=84, expected_holdout=0, expected_isolated=0)
    assert snap["reconciled"] is True
    assert snap["book_counts_by_root"] == {"b01": 11, "b02": 8, "b03": 6, "b04": 17}


def test_usable_blocks_exclude_held_and_isolated():
    books, pages = _books_pages()
    held = {pages[0]["page_id"]}
    iso = {pages[1]["page_id"]}
    blocks = usable_blocks(pages, books, held, iso)
    ids = {b["page_id"] for b in blocks}
    assert pages[0]["page_id"] not in ids
    assert pages[1]["page_id"] not in ids
    assert len(blocks) == 82


def test_extract_five_routes_and_verify_needs_review():
    books, pages = _books_pages()
    blocks = usable_blocks(pages, books, set(), set())
    cands = extract_candidates(blocks)
    assert set(cands) == {"framework", "principle", "case", "counter-example", "glossary"}
    assert cands["framework"] and cands["principle"] and cands["counter-example"]
    row = verify_candidate(cands["framework"][0])
    assert row["decision"] == "needs_review"
    assert row["V1_source_sufficiency"] is True


def _syn_drill():
    return {
        "candidate_id": "f001-x",
        "input": "合成新输入:屋面基层含水率达标,面积10平方米",
        "expected": "输出涂刷顺序与首遍检查项",
        "observed": "输出涂刷顺序与首遍检查项",
        "benefit": "减少漏检,统一检查口径",
        "baseline": "无卡片时仅凭经验列项",
        "plan": {"call_id": "plan-01", "response_hash": "780917e99fea6b51", "response_text": "plan-text", "actor": "planner"},
        "execution": {"call_id": "exec-01", "response_hash": "47f4a745dde721cd", "response_text": "exec-text", "actor": "executor"},
        "baseline_call": {"call_id": "base-01", "response_hash": "63110a632c1cbea4", "response_text": "base-text", "actor": "baseline"},
        "judge": {"call_id": "judge-01", "match": "yes", "response_hash": "8d51b287e41a867b", "response_text": "judge-text", "actor": "judge"},
        "reviewer": "合成复核人",
        "reviewed_at": "2026-12-15T00:00:00+08:00",
        "source_support": {"source_id": "dst-syn", "block_id": "dst-syn#p1#b01"},
    }


def test_verified_requires_per_candidate_drill_and_promotion_router():
    cand = {
        "id": "f001-x", "type": "framework", "title": "合成框架",
        "summary": "合成步骤说明", "source_id": "dst-syn", "page_id": "dst-syn#p1",
        "page_no": 1, "block_id": "dst-syn#p1#b01", "chapter": "合成章",
        "signals": {"procedure": True}, "missing_conditions": [],
    }
    # 无逐候选演练:不得 verified(封堵总开关,只凭摘要过V3禁止)
    no_drill = verify_candidate(cand)
    assert no_drill["decision"] == "needs_review"
    assert no_drill["V2_executability"] is False
    assert no_drill["V3_task_utility"] is False
    # 演练预期≠实际:降级
    bad = _syn_drill()
    bad["observed"] = "另一输出"
    assert verify_candidate(cand, drill=bad)["decision"] == "needs_review"
    # 完整演练:verified
    row = verify_candidate(cand, drill=_syn_drill())
    assert row["decision"] == "verified"
    assert row["V2_executability"] is True and row["V3_task_utility"] is True
    gate = promotion_gate(row)
    assert gate["destination"] == "router"


def test_bundle_and_card_six_sections(tmp_path: Path):
    cand = {
        "id": "f001-x", "type": "framework", "title": "合成框架",
        "summary": "合成步骤说明", "source_id": "dst-syn", "page_id": "dst-syn#p1",
        "page_no": 1, "block_id": "dst-syn#p1#b01", "chapter": "合成章",
        "missing_conditions": [],
    }
    row = verify_candidate(cand, drill=_syn_drill())
    bundle = build_bundle([row], {cand["id"]: cand})
    assert bundle["schema_version"] == 1
    assert len(bundle["capabilities"]) == 1
    card = render_card(cand, row)
    for marker in ("R — 原文", "I — 方法论骨架", "A1 — 应用示例", "A2 — 触发场景", "E — 可执行步骤", "B — 边界"):
        assert marker in card
    assert card.startswith("# ")


def test_empty_bundle_no_fabricated_capabilities():
    bundle = build_bundle([], {})
    assert bundle["capabilities"] == []


def test_empty_bundle_yaml_is_array_not_null(tmp_path: Path):
    md_root = tmp_path / "books-md"
    book = md_root / "b01" / "book0.md"
    book.parent.mkdir(parents=True, exist_ok=True)
    book.write_text(
        "<!-- pdf-page: 1 -->\n# 第一章 合成章\n必须按顺序检查，先基层处理，然后验收。\n",
        encoding="utf-8",
    )
    from scripts.cj_books_run import run_pipeline

    out = tmp_path / "out"
    result = run_pipeline(markdown_root=md_root, out_root=out, batch="syn-empty", base=tmp_path / "empty-base")
    assert result["bundle_capabilities"] == 0
    text = (out / "syn-empty" / ".cangjie" / "capabilities" / "verified.yaml").read_text(encoding="utf-8")
    assert "capabilities: []" in text
    assert "\ncapabilities:\n" not in text
    try:
        import yaml
    except ImportError:
        return
    loaded = yaml.safe_load(text)
    assert loaded["capabilities"] == []


def test_proof_index_pending_not_adopted():
    from tenderblueprint.distill.cj_books import block_match_keys
    rev = [{"source_id": "dst-syn", "root_id": "b01", "issue_type": "typo", "locator": {"page": 1, "ordinal": 1, "block_id": "dst-syn#p1#b01"}}]
    pen = [{"source_id": "dst-syn", "root_id": "b01", "issue_type": "sentence", "locator": {"page": 1, "ordinal": 2, "block_id": "dst-syn#p1#b02"}}]
    idx = proof_index(rev, pen)
    assert idx["revision_count"] == 1 and idx["pending_count"] == 1
    assert idx["auto_adopted"] is False
    keys = block_match_keys([
        {"source_id": "dst-syn", "root_id": "建筑工程细部节点做法与施工工艺图解丛书", "page_no": 1, "ordinal": 1},
        {"source_id": "dst-syn", "root_id": "b01", "page_no": 1, "ordinal": 2},
    ])
    matched = proof_matches(idx, keys)
    assert matched["revision_matched_blocks"] == 1
    assert matched["pending_matched_blocks"] == 1


def test_proof_same_page_different_books_not_confused():
    # 同根同页同序、异册:映射后不得串册(S82跨册混淆封堵)
    rev_a = [{"source_id": "pdf-book-a", "issue_type": "typo", "locator": {"page": 5, "ordinal": 2}}]
    book_map = {"pdf-book-a": "md-book-a", "pdf-book-b": "md-book-b"}
    idx = proof_index(rev_a, [], book_map=book_map)
    keys_b_only = block_match_keys([
        {"source_id": "md-book-b", "root_id": "b03", "page_no": 5, "ordinal": 2},
    ])
    assert proof_matches(idx, keys_b_only)["revision_matched_blocks"] == 0
    keys_a = block_match_keys([
        {"source_id": "md-book-a", "root_id": "b01", "page_no": 5, "ordinal": 2},
    ])
    assert proof_matches(idx, keys_a)["revision_matched_blocks"] == 1


def test_verify_reused_drill_for_other_candidate_rejected():
    # 复用他人演练:绑定到错误候选时定位不一致必须降级(伪证封堵)
    cand = {
        "id": "f002-y", "type": "framework", "title": "合成框架二",
        "summary": "异候选摘要", "source_id": "dst-syn2", "page_id": "dst-syn2#p9",
        "page_no": 9, "block_id": "dst-syn2#p9#b03", "chapter": "合成章",
        "signals": {"procedure": True}, "missing_conditions": [],
    }
    foreign = _syn_drill()
    foreign["candidate_id"] = "f001-x"
    row = verify_candidate(cand, drill=foreign)
    assert row["decision"] == "needs_review"
    assert "drill_candidate_mismatch" in row["reasons"]


def test_unreviewed_and_template_drills_never_verified():
    # 未逐条复核(无复核人/时间/支撑)与批量模板演练一律降级(S82续修)
    cand = {
        "id": "f003-z", "type": "framework", "title": "合成框架三",
        "summary": "合成步骤说明三", "source_id": "dst-syn", "page_id": "dst-syn#p2",
        "page_no": 2, "block_id": "dst-syn#p2#b01", "chapter": "合成章",
        "signals": {"procedure": True}, "missing_conditions": [],
    }
    base = _syn_drill()
    base["candidate_id"] = "f003-z"
    base["source_support"] = {"source_id": "dst-syn", "block_id": "dst-syn#p2#b01"}
    no_rev = dict(base)
    no_rev.pop("reviewer")
    row = verify_candidate(cand, drill=no_rev)
    assert row["decision"] == "needs_review"
    assert "drill_unreviewed" in row["reasons"]
    tpl = dict(base)
    tpl["expected"] = "输出:适用条件、步骤、检查项、待核清单(与上下文一致)"
    tpl["observed"] = tpl["expected"]
    row2 = verify_candidate(cand, drill=tpl)
    assert row2["decision"] == "needs_review"
    assert "drill_template_reused" in row2["reasons"]
    wrong_support = dict(base)
    wrong_support["source_support"] = {"source_id": "dst-other", "block_id": "dst-syn#p2#b01"}
    row3 = verify_candidate(cand, drill=wrong_support)
    assert row3["decision"] == "needs_review"
    assert "drill_source_mismatch" in row3["reasons"]


def test_r1929_separation_hard_gates():
    cand = {
        "id": "f001-x", "type": "framework", "title": "合成框架",
        "summary": "合成步骤说明", "source_id": "dst-syn", "page_id": "dst-syn#p1",
        "page_no": 1, "block_id": "dst-syn#p1#b01", "chapter": "合成章",
        "signals": {"procedure": True}, "missing_conditions": [],
    }
    # 缺任一段:降级
    for key in ("plan", "execution", "baseline_call", "judge"):
        d = _syn_drill()
        d.pop(key)
        row = verify_candidate(cand, drill=d)
        assert row["decision"] == "needs_review", key
    # 调用ID复用:降级
    d = _syn_drill()
    d["execution"] = {"call_id": "plan-01"}
    assert verify_candidate(cand, drill=d)["decision"] == "needs_review"
    # candidate_id为空:降级（绕过封堵）
    d = _syn_drill()
    d["candidate_id"] = ""
    row = verify_candidate(cand, drill=d)
    assert row["decision"] == "needs_review"
    assert "drill_candidate_unbound" in row["reasons"]
    # baseline为空串:降级
    d = _syn_drill()
    d["baseline"] = " "
    assert verify_candidate(cand, drill=d)["decision"] == "needs_review"
    # judge未通过:降级
    d = _syn_drill()
    d["judge"] = {"call_id": "judge-01", "match": "no"}
    assert verify_candidate(cand, drill=d)["decision"] == "needs_review"


def test_r1929_equivalence_double_gate():
    cand = {
        "id": "f001-x", "type": "framework", "title": "合成框架",
        "summary": "合成步骤说明", "source_id": "dst-syn", "page_id": "dst-syn#p1",
        "page_no": 1, "block_id": "dst-syn#p1#b01", "chapter": "合成章",
        "signals": {"procedure": True}, "missing_conditions": [],
    }
    # 同义正例:要点由规划段预定且双含+评审yes -> verified(否定词须同字)
    d = _syn_drill()
    d["expected"] = "先涂刷后检查,连墙件不得漏项"
    d["observed"] = "按顺序涂刷并复查,连墙件不得漏项"
    d["plan"] = {"call_id": "plan-01", "response_hash": "780917e99fea6b51", "response_text": "plan-text", "actor": "planner", "points": ["连墙件", "涂刷"]}
    assert verify_candidate(cand, drill=d)["decision"] == "verified"
    # 否定强度变化(不得->禁止)严比拒,不归一
    d_neg = _syn_drill()
    d_neg["expected"] = "连墙件不得漏项"
    d_neg["observed"] = "连墙件禁止漏项"
    assert verify_candidate(cand, drill=d_neg)["decision"] == "needs_review"
    # 空壳ID(无响应绑定)拒
    d_shell = _syn_drill()
    d_shell["plan"] = {"call_id": "plan-01"}
    assert verify_candidate(cand, drill=d_shell)["decision"] == "needs_review"
    # 错哈希(响应体与摘要不符)拒
    d_badhash = _syn_drill()
    d_badhash["execution"] = {"call_id": "exec-01", "response_hash": "0000000000000000", "response_text": "exec-text", "actor": "executor"}
    row_bh = verify_candidate(cand, drill=d_badhash)
    assert row_bh["decision"] == "needs_review"
    assert "response_hash_mismatch" in row_bh["reasons"][0]
    # 短输出空壳(逐字等值但过短)拒
    d_short = _syn_drill()
    d_short["expected"] = "通过"
    d_short["observed"] = "通过"
    assert verify_candidate(cand, drill=d_short)["decision"] == "needs_review"
    # 数值变化:严比拒
    d2 = _syn_drill()
    d2["expected"] = "步距1.5米"
    d2["observed"] = "步距1.8米"
    assert verify_candidate(cand, drill=d2)["decision"] == "needs_review"
    # 否定变化:严比拒
    d3 = _syn_drill()
    d3["expected"] = "连墙件不得漏项"
    d3["observed"] = "连墙件可以漏项"
    assert verify_candidate(cand, drill=d3)["decision"] == "needs_review"
    # 要点遗漏:拒
    d4 = _syn_drill()
    d4["expected"] = "包含要点甲与要点乙"
    d4["observed"] = "仅包含要点甲"
    d4["equivalence"] = {"points": ["要点甲", "要点乙"]}
    assert verify_candidate(cand, drill=d4)["decision"] == "needs_review"
    # 仅match=yes无要点:拒（禁止仅凭match）
    d5 = _syn_drill()
    d5["expected"] = "预期表述一"
    d5["observed"] = "实际表述二"
    assert verify_candidate(cand, drill=d5)["decision"] == "needs_review"


def test_page_coverage_continuous_flag():
    books, pages = _books_pages()
    rows = page_coverage(pages, set(), set())
    assert all(r["continuous"] for r in rows)
    assert {r["state"] for r in rows} == {"usable"}
