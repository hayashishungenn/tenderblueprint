"""S70 合成夹具：批次导入、留验冻结、检索评测、参数替换、离线重建校验。

全部合成小样本（dst- 风格匿名 ID 与合成 sha256），不接触真实私有内容；
真实批次由 scripts/fusion_batch.py 在本机运行并单列脱敏摘要。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.distill.fusion_batch import (
    FusionError,
    aux_layer_gate,
    detect_aux_layers,
    freeze_holdout,
    load_aux_layers,
    load_batch,
    normalize_aux_row,
    normalize_card,
    normalize_source,
    validate_manifest,
)
from tenderblueprint.distill.fusion_search import (
    apply_parameter_replacement,
    build_category_report,
    evaluate_cards,
    search_cards,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_batch(tmp_path: Path, *, lane_rows_sources, lane_rows_cards, bad_sha=False):
    """写一个最小已发布批次目录（sources.jsonl/cards.jsonl + manifest）。"""
    batch = tmp_path / "batch-a"
    batch.mkdir()
    lines_s = [json.dumps(r, ensure_ascii=False) for r in lane_rows_sources]
    lines_c = [json.dumps(r, ensure_ascii=False) for r in lane_rows_cards]
    (batch / "sources.jsonl").write_text("\n".join(lines_s) + "\n", encoding="utf-8", newline="\n")
    (batch / "cards.jsonl").write_text("\n".join(lines_c) + "\n", encoding="utf-8", newline="\n")

    def _ent(rel: str, lines: list[str]):
        data = (batch / rel).read_bytes()
        sha = _sha("tampered") if bad_sha and rel == "cards.jsonl" else hashlib.sha256(data).hexdigest()
        return {"path": rel, "sha256": sha, "lines": len([ln for ln in lines if ln.strip()])}

    manifest = {
        "batch_id": "fusion-test-a",
        "status": "published",
        "files": [_ent("sources.jsonl", lines_s), _ent("cards.jsonl", lines_c)],
    }
    (batch / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return batch


def _sources() -> list[dict]:
    return [
        {"root_id": "three-root-a", "source_id": "dst-aaaa0001", "sha256": _sha("src-a1"),
         "locator": {"chapter": "s1"}, "status": "draft", "family": "synth-family-init",
         "discipline_class": "building_general"},
        {"root_id": "b03", "source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
         "locator": {"page": 12}, "status": "draft"},
    ]


def _cards() -> list[dict]:
    return [
        {"card_id": "HIST-ROOF-01", "topic": "屋面防水", "discipline": "建筑",
         "applicability": ["屋面防水工程"], "exclusions": [],
         "steps": ["基层清理后铺贴卷材", "附加层加强后大面施工"],
         "checks": ["淋水试验"], "parameters": [{"key": "lap_mm", "value": "100", "unit": "mm"}],
         "evidence": [{"root_id": "three-root-a", "source_id": "dst-aaaa0001",
                       "sha256": _sha("src-a1"), "locator": {"chapter": "s1"}}],
         "review_status": "draft"},
        {"card_id": "BOOK-ROOF-01", "topic": "屋面防水", "discipline": "建筑",
         "applicability": ["屋面防水"], "exclusions": [],
         "steps": ["基层清理后铺贴卷材", "附加层加强后大面施工"],
         "checks": ["闭水试验"], "parameters": [{"key": "lap_mm", "value": "120", "unit": "mm"}],
         "evidence": [{"root_id": "b03", "source_id": "dst-bbbb0002",
                       "sha256": _sha("src-b2"), "locator": {"page": 12}}],
         "review_status": "draft"},
        # 缺证据卡：保持 draft 且检出缺口
        {"card_id": "BAD-NOEV-01", "topic": "冬期施工", "discipline": "建筑",
         "steps": ["测温"], "evidence": [], "review_status": "draft"},
    ]


def test_load_batch_normalizes_and_maps_evidence(tmp_path):
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    loaded = load_batch(batch, lane="history")
    assert loaded["validation"]["ok"]
    by_id = {c["card_id"]: c for c in loaded["cards"]}
    assert by_id["HIST-ROOF-01"]["evidence"][0]["source_id"] == "dst-aaaa0001"
    assert by_id["BAD-NOEV-01"]["evidence"] == []
    assert any("无证据" in g for g in loaded["gaps"])


def test_load_batch_rejects_tampered_sha(tmp_path):
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards(), bad_sha=True)
    with pytest.raises(FusionError) as exc:
        load_batch(batch, lane="history")
    assert exc.value.code == "batch_validation_failed"


def test_validate_manifest_dict_form_and_complete_flag(tmp_path):
    """A/B 首批实际形态：files 为 path→{sha256,lines} 字典，status 缺失以 complete 兜底。"""
    batch = tmp_path / "batch-dict"
    batch.mkdir()
    src_lines = [json.dumps(r, ensure_ascii=False) for r in _sources()]
    card_lines = [json.dumps(r, ensure_ascii=False) for r in _cards()]
    (batch / "sources.jsonl").write_text("\n".join(src_lines) + "\n", encoding="utf-8", newline="\n")
    (batch / "cards.jsonl").write_text("\n".join(card_lines) + "\n", encoding="utf-8", newline="\n")

    def _ent(rel: str, lines: list[str]):
        data = (batch / rel).read_bytes()
        return {"sha256": hashlib.sha256(data).hexdigest(),
                "lines": len([ln for ln in lines if ln.strip()])}

    manifest = {
        "batch_id": "fusion-test-dict", "complete": True,
        "files": {"sources.jsonl": _ent("sources.jsonl", src_lines),
                  "cards.jsonl": _ent("cards.jsonl", card_lines)},
    }
    (batch / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    loaded = load_batch(batch, lane="history")
    assert loaded["validation"]["ok"]
    assert len(loaded["cards"]) == 3


def test_load_batch_skips_summary_row_not_reject_all(tmp_path):
    """A 批次含一条缺 source_id 的汇总行：登记缺口跳过，正常行照常导入。"""
    sources = _sources() + [{"status": "summary", "reason": "汇总行"}]
    batch = _write_batch(tmp_path, lane_rows_sources=sources, lane_rows_cards=_cards())
    loaded = load_batch(batch, lane="history")
    assert len(loaded["sources"]) == 2
    assert any("跳过无效行" in g for g in loaded["gaps"])


def test_validate_manifest_rejects_windows_absolute_path(tmp_path):
    """manifest 含反斜杠绝对路径时拒绝，不放行到文件系统根。"""
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "C:\\evil\\sources.jsonl"
    result = validate_manifest(manifest, batch)
    assert not result["ok"]
    assert any("路径不合法" in e for e in result["errors"])


def test_validate_manifest_detects_line_mismatch(tmp_path):
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"][0]["lines"] = 999
    result = validate_manifest(manifest, batch)
    assert not result["ok"]
    assert any("行数" in e for e in result["errors"])


def test_normalize_source_requires_locator():
    with pytest.raises(FusionError):
        normalize_source(
            {"root_id": "x", "source_id": "dst-1", "sha256": _sha("a"), "locator": None}, "history"
        )


def test_legacy_book_card_verified_requires_human_record():
    raw = {
        "capability_id": "cap-roof", "topic": "", "process": "屋面防水", "discipline": "建筑",
        "status": "reusable",
        "review": {"status": "reviewed", "reviewer": "synth-reviewer", "reviewed_at": "2026-12-15"},
        "evidence": [{"source_id": "dst-bbbb0002", "block_id": "dst-bbbb0002#p12#b01", "page_no": 12}],
    }
    card, gaps = normalize_card(raw, lane="books", sources_by_id={
        "dst-bbbb0002": {"root_id": "b03", "source_id": "dst-bbbb0002", "sha256": _sha("src-b2"), "locator": {"page": 12}}
    })
    assert card["review_status"] == "verified"
    raw2 = dict(raw)
    raw2["review"] = {"status": "reviewed", "reviewer": "", "reviewed_at": ""}
    card2, _ = normalize_card(raw2, lane="books", sources_by_id={})
    assert card2["review_status"] == "draft"


def test_freeze_holdout_picks_min_sha_and_excludes_near_dupes():
    cands = [
        {"source_id": "dst-c1", "sha256": _sha("c1"), "family": "fam-gen", "discipline_class": "building_general", "title_key": "t1"},
        {"source_id": "dst-c2", "sha256": _sha("c2"), "family": "fam-gen", "discipline_class": "building_general", "title_key": "t1"},
        {"source_id": "dst-h1", "sha256": _sha("h1"), "family": "fam-hvac", "discipline_class": "hvac", "title_key": "t2"},
        {"source_id": "dst-r1", "sha256": _sha("r1"), "family": "fam-reno", "discipline_class": "renovation", "title_key": "t3"},
        {"source_id": "dst-broken", "sha256": "not-a-hash", "discipline_class": "hvac"},
    ]
    freeze = freeze_holdout(cands, frozen_at="2026-12-15T00:00:00Z")
    assert freeze["counts"]["candidates"] == 4  # 坏哈希已剔除
    holdout_classes = {c["discipline_class"] for c in freeze["holdout"]}
    assert holdout_classes == {"building_general", "hvac", "renovation"}
    assert any(e["reason"] == "near_duplicate_of_holdout" for e in freeze["exclusions"])


def test_search_and_evaluate_positive_forbidden_and_missing_evidence(tmp_path):
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    loaded = load_batch(batch, lane="history")
    cards = loaded["cards"]
    result = search_cards(cards, "屋面防水 卷材")
    ids = {h["card_id"] for h in result["hits"]}
    assert "HIST-ROOF-01" in ids
    ev = evaluate_cards(cards, [
        {"id": "q1", "text": "屋面防水 卷材", "relevant": ["HIST-ROOF-01"]},
        {"id": "q2", "text": "屋面防水 卷材", "relevant": ["HIST-ROOF-01"], "forbidden": ["BOOK-ROOF-01"]},
        {"id": "q3", "text": "冬期施工 测温", "relevant": ["BAD-NOEV-01"]},
    ])
    assert ev["hit_rate"] == 1.0
    assert ev["forbidden_query_count"] == 1
    assert ev["missing_evidence_query_count"] >= 1


def test_search_discipline_filter_and_revoked():
    cards = [
        {"card_id": "C1", "topic": "屋面防水", "discipline": "建筑", "steps": ["铺贴"],
         "evidence": [{"source_id": "dst-aaaa0001"}], "review_status": "draft"},
        {"card_id": "C2", "topic": "屋面防水", "discipline": "安装", "steps": ["铺贴"],
         "evidence": [{"source_id": "dst-bbbb0002"}], "review_status": "draft"},
    ]
    result = search_cards(cards, "屋面防水", discipline="建筑")
    assert [h["card_id"] for h in result["hits"]] == ["C1"]
    revoked = search_cards(cards, "屋面防水", revoked_sources={"dst-aaaa0001"})
    assert [h["card_id"] for h in revoked["hits"]] == ["C2"]
    assert revoked["excluded"][0]["reason"] == "revoked_source"


def test_category_report_cross_support_and_conflict():
    hist = [{"card_id": "HIST-ROOF-01", "topic": "屋面防水", "discipline": "建筑",
             "applicability": ["屋面防水工程"], "steps": ["基层清理后铺贴卷材"],
             "evidence": [{"source_id": "dst-aaaa0001"}], "review_status": "draft"}]
    books = [{"card_id": "BOOK-ROOF-01", "topic": "屋面防水", "discipline": "建筑",
              "applicability": ["屋面防水"], "steps": ["先做附加层再铺贴"],
              "evidence": [{"source_id": "dst-bbbb0002"}], "review_status": "draft"},
             {"card_id": "BOOK-NEW-01", "topic": "新型专题甲", "discipline": "建筑",
              "applicability": [], "steps": ["试做"], "evidence": [{"source_id": "dst-bbbb0002"}],
              "review_status": "draft"}]
    report = build_category_report(hist, books)
    roof = next(u for u in report["units"] if u["unit"] == "屋面防水")
    assert roof["cross_support"] is True
    assert len(roof["conflicts"]) == 1
    assert report["summary"]["conflict_pairs"] == 1
    assert "新型专题甲" in report["extra_topics"]


def test_parameter_replacement_records_and_missing_key_errors():
    card = {"card_id": "C1", "parameters": [{"key": "lap_mm", "value": "100", "unit": "mm", "status": "pending"}]}
    updated = apply_parameter_replacement(card, {"lap_mm": "120"})
    assert updated["parameters"][0]["value"] == "120"
    assert updated["parameter_replacements"] == [{"key": "lap_mm", "old": "100", "new": "120"}]
    with pytest.raises(FusionError):
        apply_parameter_replacement(card, {"missing_key": "x"})


def test_empty_library_reports_gap_not_fabricated():
    report = build_category_report([], [])
    assert report["summary"]["candidate_cards"] == 0
    assert report["summary"]["verified_cards"] == 0
    result = search_cards([], "屋面防水")
    assert result["hits"] == []


# ---- B 组书籍校对修订层/待核层扩展点（OCR 冻结后用已有文本校对） ----

def test_aux_layers_absent_keep_frozen_behavior(tmp_path):
    """b1-inventory 当前形态（无修订/待核文件）：默认不加载，摘要行为不变。"""
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    loaded = load_batch(batch, lane="history")
    assert "aux" not in loaded
    assert detect_aux_layers(batch) == {"revision": [], "pending": []}
    with_aux = load_batch(batch, lane="history", include_aux=True)
    assert with_aux["aux"]["layers"] == {"revision": [], "pending": []}
    assert with_aux["cards"] == loaded["cards"]


def test_detect_aux_layers_only_manifest_declared(tmp_path):
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    (batch / "revisions.jsonl").write_text("", encoding="utf-8", newline="\n")
    # manifest 未声明 revisions.jsonl -> 不识别（未发布文件不当交换层）
    assert detect_aux_layers(batch, manifest=json.loads((batch / "manifest.json").read_text(encoding="utf-8")))["revision"] == []
    # 显式给声明后识别
    declared = {"revisions.jsonl": {"sha256": _sha("x"), "lines": 0}}
    assert detect_aux_layers(batch, manifest={"files": declared})["revision"] == ["revisions.jsonl"]


def test_detect_aux_layers_via_manifest_explicit_declaration(tmp_path):
    """B 可用 manifest.aux_layers 显式声明层归属，文件名不受约定限制。"""
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    (batch / "layer-a.jsonl").write_text("", encoding="utf-8", newline="\n")
    (batch / "layer-b.jsonl").write_text("", encoding="utf-8", newline="\n")
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    manifest["aux_layers"] = {"revision": "layer-a.jsonl", "pending": ["layer-b.jsonl"]}
    found = detect_aux_layers(batch, manifest=manifest)
    assert found["revision"] == ["layer-a.jsonl"]
    assert found["pending"] == ["layer-b.jsonl"]
    # 列表形态
    manifest2 = {"files": manifest["files"], "aux_layers": [
        {"kind": "revision", "path": "layer-a.jsonl"},
        {"kind": "pending", "path": "layer-b.jsonl"},
    ]}
    found2 = detect_aux_layers(batch, manifest=manifest2)
    assert found2 == {"revision": ["layer-a.jsonl"], "pending": ["layer-b.jsonl"]}


def test_aux_layer_gates_distillation_only_and_no_body_text():
    rev = aux_layer_gate("revision")
    pend = aux_layer_gate("pending")
    assert rev["distillation_only"] is True and rev["body_text_allowed"] is False
    assert pend["body_text_allowed"] is False
    with pytest.raises(FusionError) as exc:
        aux_layer_gate("unknown-layer")
    assert exc.value.code == "aux_layer_unknown"


def test_normalize_aux_revision_only_distillation_payload_no_body():
    row = {
        "source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
        "locator": {"page": 12}, "status": "confirmed",
        "original": "原字", "corrected": "正字", "text": "校对说明",
    }
    out = normalize_aux_row(row, kind="revision")
    assert out["body_text_allowed"] is False
    assert out["distillation_only"] is True
    assert out["distillation_payload"]["corrected"] == "正字"
    # 说明性 text 也不得进正文
    assert "text" in out["withheld_fields"]


def test_normalize_aux_pending_never_body_text():
    row = {
        "source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
        "locator": {"page": 12}, "status": "ambiguous",
        "text": "疑似错字待人工核", "corrected_text": "猜测的更正",
    }
    out = normalize_aux_row(row, kind="pending")
    assert out["body_text_allowed"] is False
    assert out["distillation_only"] is False
    # 待核层所有文本字段一律转入 withheld，绝不进正文/蒸馏载荷
    assert "distillation_payload" not in out
    assert out["withheld_fields"]["text"] == "疑似错字待人工核"
    assert out["withheld_fields"]["corrected_text"] == "猜测的更正"
    assert "不进正文" in out["reason"]


def test_normalize_aux_maps_b_proof_fragments_by_gate():
    """B 校对层实际字段（original_fragment/suggested_fragment/detail）按闸门归入。"""
    rev = {
        "source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
        "locator": {"page": 12, "block_id": "dst-bbbb0002#p12#b01"},
        "issue_type": "formula_unit", "code": "formula_unit_fullwidth",
        "detail": "公式中出现全角数字", "original_fragment": "１２", "suggested_fragment": "12",
    }
    out = normalize_aux_row(rev, kind="revision")
    assert out["distillation_payload"]["original_fragment"] == "１２"
    assert out["distillation_payload"]["suggested_fragment"] == "12"
    assert "detail" in out["withheld_fields"]  # 说明性字段不进蒸馏载荷
    assert out["body_text_allowed"] is False
    pend = {
        "source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
        "locator": {"page": 12}, "issue_type": "typo", "code": "typo_unknown_char",
        "detail": "发现替换符", "original_fragment": "�", "suggested_fragment": "猜测",
    }
    out_p = normalize_aux_row(pend, kind="pending")
    assert "distillation_payload" not in out_p  # 待核层零正文、零蒸馏载荷
    assert out_p["withheld_fields"]["original_fragment"] == "�"
    assert out_p["withheld_fields"]["suggested_fragment"] == "猜测"
    assert out_p["withheld_fields"]["detail"] == "发现替换符"


def test_load_batch_aux_only_batch_needs_include_aux(tmp_path):
    """仅含校对两层（无 sources/cards）的已发布批次：include_aux 才载入，否则显式报错。"""
    batch = tmp_path / "batch-proof"
    batch.mkdir()
    rev_lines = [json.dumps({"source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
                             "locator": {"page": 12}, "original_fragment": "原", "suggested_fragment": "正"},
                            ensure_ascii=False)]
    pen_lines = [json.dumps({"source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
                             "locator": {"page": 12}, "detail": "待核"}, ensure_ascii=False)]
    (batch / "revision.jsonl").write_text("\n".join(rev_lines) + "\n", encoding="utf-8", newline="\n")
    (batch / "pending.jsonl").write_text("\n".join(pen_lines) + "\n", encoding="utf-8", newline="\n")

    def _ent(rel: str, lines: list[str]):
        data = (batch / rel).read_bytes()
        return {"sha256": hashlib.sha256(data).hexdigest(), "rows": len(lines)}

    manifest = {
        "batch_id": "fusion-test-proof", "status": "published",
        "files": {"revision.jsonl": _ent("revision.jsonl", rev_lines),
                  "pending.jsonl": _ent("pending.jsonl", pen_lines)},
    }
    (batch / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    loaded = load_batch(batch, lane="books", include_aux=True)
    assert loaded["sources"] == [] and loaded["cards"] == []
    assert len(loaded["aux"]["layers"]["revision"]) == 1
    assert len(loaded["aux"]["layers"]["pending"]) == 1
    assert "distillation_payload" not in loaded["aux"]["layers"]["pending"][0]
    with pytest.raises(FusionError) as exc:
        load_batch(batch, lane="books")
    assert exc.value.code == "batch_file_missing"


def test_load_batch_aux_only_with_rows_manifest(tmp_path):
    """B 校对批次形态：无 sources/cards，仅 revision/pending，manifest 用 rows 行数键。"""
    batch = tmp_path / "b2-proof-like"
    batch.mkdir()
    rev_rows = [{"source_id": "dst-bbbb0002", "sha256": _sha("src-b2"), "locator": {"page": 12},
                 "status": "pending", "layer": "revision", "original_fragment": "原", "suggested_fragment": "正"}]
    pen_rows = [{"source_id": "dst-bbbb0002", "sha256": _sha("src-b2"), "locator": {"page": 12},
                 "status": "pending", "layer": "pending", "original_fragment": "疑"}]
    (batch / "revision.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rev_rows) + "\n", encoding="utf-8", newline="\n")
    (batch / "pending.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in pen_rows) + "\n", encoding="utf-8", newline="\n")

    def _ent(rel: str, rows: int):
        data = (batch / rel).read_bytes()
        return {"sha256": hashlib.sha256(data).hexdigest(), "rows": rows, "bytes": len(data)}

    manifest = {
        "batch_id": "b2-proof-like", "status": "published", "schema_version": "s69-proof/1",
        "files": {"revision.jsonl": _ent("revision.jsonl", 1), "pending.jsonl": _ent("pending.jsonl", 1)},
    }
    (batch / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                          encoding="utf-8", newline="\n")
    loaded = load_batch(batch, lane="books", include_aux=True)
    assert loaded["validation"]["ok"]
    assert loaded["sources"] == [] and loaded["cards"] == []
    assert len(loaded["aux"]["layers"]["revision"]) == 1
    assert len(loaded["aux"]["layers"]["pending"]) == 1
    # 无 sources/cards 且未开启 aux 时仍显式拒绝，不静默导入空批次
    with pytest.raises(FusionError) as exc:
        load_batch(batch, lane="books")
    assert exc.value.code == "batch_file_missing"


def test_load_aux_layers_reads_declared_files(tmp_path):
    batch = _write_batch(tmp_path, lane_rows_sources=_sources(), lane_rows_cards=_cards())
    rev_rows = [{"source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
                 "locator": {"page": 12}, "status": "confirmed", "original": "原", "corrected": "正"}]
    pen_rows = [{"source_id": "dst-bbbb0002", "sha256": _sha("src-b2"),
                 "locator": {"page": 12}, "status": "ambiguous", "text": "待核"}]
    (batch / "revisions.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rev_rows) + "\n", encoding="utf-8", newline="\n")
    (batch / "pending.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in pen_rows) + "\n", encoding="utf-8", newline="\n")
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"].append({"path": "revisions.jsonl", "sha256": _sha("rev"), "lines": 1})
    manifest["files"].append({"path": "pending.jsonl", "sha256": _sha("pen"), "lines": 1})
    aux = load_aux_layers(batch, manifest=manifest)
    assert len(aux["layers"]["revision"]) == 1
    assert len(aux["layers"]["pending"]) == 1
    assert aux["gates"]["pending"]["body_text_allowed"] is False
