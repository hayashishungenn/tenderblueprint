"""S44 选用判定必测案例（全部合成项目，见 tests/fixtures/s44/profiles.json）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.standards import (
    check,
    clause_status,
    impact_of_update,
    load_last_check_time,
    make_change,
    make_version,
    public_codes_for_recheck,
    render_selection_tables,
    save_last_check_time,
    select,
    select_for_segments,
)
from tenderblueprint.standards.seed import load_seed_records

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "s44" / "profiles.json").read_text(encoding="utf-8")
)


def profile(key: str, **overrides) -> dict:
    p = dict(FIXTURES[key])
    p.pop("note", None)
    p.update(overrides)
    return p


def selected_codes(result: dict) -> list[str]:
    return [d["code"] for d in result["selected"]]


def excluded_reasons(result: dict, code: str) -> str:
    for d in result["excluded"]:
        if d["code"] == code:
            return d["reason"]
    return ""


def pending_reasons(result: dict, code: str) -> str:
    for d in result["pending"]:
        if d["code"] == code:
            return d["reason"] + "；" + "；".join(d["unresolved"])
    return ""


# --- 全国质量控制 + 征求意见稿隔离 -------------------------------------------

def test_national_quality_partial_repeal_and_unaffected_clauses() -> None:
    result = select({
        "project_id": "SYN-CN-QC", "lot_id": "LOT-1", "region": "上海",
        "decision_date": "2024-01-01", "disciplines": ["质量验收"],
        "cited_clauses": [
            {"code": "GB 50300-2013", "clause_no": "5.0.8"},
            {"code": "GB 50300-2013", "clause_no": "6.0.6"},
            {"code": "GB 50300-2013", "clause_no": "3.0.1"},  # 合成未涉及条文
        ],
    })
    assert "GB 55032-2022" in selected_codes(result)
    by_clause = {c["clause_no"]: c["status"] for c in result["clause_index"] if c.get("source") == "cited"}
    assert by_clause["5.0.8"] == "repealed"
    assert by_clause["6.0.6"] == "repealed"
    assert by_clause["3.0.1"] == "not_affected_by_partial_repeal"
    assert any(i["code"] == "repealed_clause_cited" for i in result["issues"])
    # 整本事件先行、局部事件叠加进变更影响清单
    assert any(e["event_type"] == "partial_repeal" for e in result["change_impact"])


def test_draft_consultation_always_isolated_even_when_pinned() -> None:
    result = select({
        "project_id": "SYN-CN-DRAFT", "lot_id": "LOT-1", "region": "江苏",
        "decision_date": "2026-10-01", "disciplines": ["施工组织设计"],
        "tender_pinned_codes": ["建筑施工组织设计标准（修订征求意见稿）征求意见通知"],
    })
    assert not any("征求意见稿" in (c or "") for c in selected_codes(result))
    assert not any("征求意见稿" in (c or "") for c in [d["code"] for d in result["pending"]])
    assert "draft_consultation" in " ".join(d["reason"] for d in result["excluded"])


def test_clause_status_before_repeal_date() -> None:
    changes = load_seed_records()["changes"]
    from datetime import date
    assert clause_status("GB 50300-2013", "5.0.8", date(2023, 2, 1), changes)["status"] == "not_yet_repealed"
    assert clause_status("GB 50300-2013", "5.0.8", date(2023, 3, 1), changes)["status"] == "repealed"
    assert clause_status("GB 50300-2013", "4.2.1", date(2024, 1, 1), changes)["status"] == "not_affected_by_partial_repeal"


# --- 上海切换 ---------------------------------------------------------------

def test_shanghai_decoration_version_switch_by_date() -> None:
    before = select(profile("shanghai_decoration_before"))
    assert "DG/TJ08-2135-2013" in selected_codes(before)
    assert "DG/TJ08-2135-2025" not in selected_codes(before)
    assert any("DGJ32" not in (d["code"] or "") for d in before["decisions"])  # 仅冒烟：决策可序列化结构完整

    after = select(profile("shanghai_decoration_after"))
    assert "DG/TJ08-2135-2025" in selected_codes(after)
    assert "DG/TJ08-2135-2013" not in selected_codes(after)
    assert "replaced" in excluded_reasons(after, "DG/TJ08-2135-2013")
    assert any(e["old_code"] == "DG/TJ08-2135-2013" and e["new_code"] == "DG/TJ08-2135-2025"
               for e in after["change_impact"])


def test_shanghai_energy_acceptance_switch_by_date() -> None:
    before = select(profile("shanghai_energy_before"))
    assert "DG/TJ08-113-2017" in selected_codes(before)
    assert "DG/TJ08-113-2026" not in selected_codes(before)

    after = select(profile("shanghai_energy_after"))
    assert "DG/TJ08-113-2026" in selected_codes(after)
    assert "DG/TJ08-113-2017" not in selected_codes(after)


# --- 江苏 --------------------------------------------------------------------

def test_jiangsu_waterproof_matches_national_and_local() -> None:
    result = select(profile("jiangsu_waterproof"))
    assert "DB32/T 5081-2025" in selected_codes(result)
    assert "GB 55030-2022" in selected_codes(result)


def test_same_input_moved_to_shanghai_removes_jiangsu_basis() -> None:
    result = select(profile("jiangsu_waterproof", region="上海", project_id="SYN-SH-WP"))
    assert "DB32/T 5081-2025" not in selected_codes(result)
    assert "region_mismatch" in excluded_reasons(result, "DB32/T 5081-2025")
    assert "GB 55030-2022" in selected_codes(result)


def test_jiangsu_prefabricated_replacement_marks_superseded_code() -> None:
    result = select({
        "project_id": "SYN-JS-PC", "lot_id": "LOT-1", "region": "江苏",
        "decision_date": "2022-09-01", "disciplines": ["装配式"],
        "building_use": "住宅", "structure": "装配式结构", "construction_type": "新建",
    })
    assert "DB32/T 4301-2022" in selected_codes(result)
    assert any(e["old_code"] == "DGJ32/J 184-2016" for e in result["change_impact"])
    assert "replaced" in excluded_reasons(result, "DGJ32/J 184-2016")


# --- 浙江 --------------------------------------------------------------------

def test_zhejiang_steel_residential_hits_clause_1_0_2() -> None:
    result = select(profile("zhejiang_steel_residential"))
    assert "DBJ33/T 1344-2025" in selected_codes(result)
    refs = [c for c in result["clause_index"] if c.get("clause_no") == "1.0.2"]
    assert refs and refs[0]["status"] == "applicable_summary_only"
    assert refs[0]["page"] is None and refs[0]["value"] is None


def test_zhejiang_existing_factory_not_hit_by_steel_keyword() -> None:
    result = select(profile("zhejiang_existing_factory"))
    assert "DBJ33/T 1344-2025" not in selected_codes(result)
    assert "DBJ33/T 1344-2025" in [d["code"] for d in result["excluded"]]
    assert not any(c.get("clause_no") == "1.0.2" and c["status"].startswith("applicable")
                   for c in result["clause_index"])


def test_zhejiang_bridge_hits_and_building_misuse_excluded() -> None:
    bridge = select(profile("zhejiang_bridge"))
    assert "DB33/T 841-2023" in selected_codes(bridge)

    misuse = select({
        "project_id": "SYN-ZJ-MISUSE", "lot_id": "LOT-1", "region": "浙江",
        "decision_date": "2024-01-01", "disciplines": ["桥梁钢结构防腐蚀"],
        "building_use": "办公楼", "structure": "钢结构", "construction_type": "新建",
    })
    assert "DB33/T 841-2023" not in selected_codes(misuse)
    assert "use_mismatch" in excluded_reasons(misuse, "DB33/T 841-2023")


def test_zhejiang_guaranteed_housing_adds_clause_checks_ordinary_not_copied() -> None:
    gh = select(profile("zhejiang_guaranteed_housing"))
    assert "DBJ33/T 1101-2022" in selected_codes(gh)
    applicable = {c["clause_no"] for c in gh["clause_index"] if c["status"].startswith("applicable")}
    assert {"5.0.3", "5.0.5"} <= applicable

    ordinary = select({
        "project_id": "SYN-ZJ-ORD", "lot_id": "LOT-1", "region": "浙江",
        "decision_date": "2023-01-01", "disciplines": ["质量验收"],
        "building_use": "住宅", "construction_type": "新建",
    })
    assert "DBJ33/T 1101-2022" not in selected_codes(ordinary)
    assert not any(c.get("clause_no") in ("5.0.3", "5.0.5") and c["status"].startswith("applicable")
                   for c in ordinary["clause_index"])


def test_zhejiang_supervision_prefix_conflict_is_pending() -> None:
    result = select({
        "project_id": "SYN-ZJ-SUP", "lot_id": "LOT-1", "region": "浙江",
        "decision_date": "2025-01-01", "disciplines": ["监理"],
        "building_use": "办公楼", "construction_type": "新建",
    })
    pending_codes = [d["code"] for d in result["pending"]]
    assert any("监理" in (c or "") or "待核实" in (c or "") for c in pending_codes)
    assert "code_conflict" in " ".join(pending_reasons(result, c) for c in pending_codes)


# --- 地点/分段/离线/废止引用 --------------------------------------------------

def test_missing_location_keeps_pending_reason() -> None:
    result = select({
        "project_id": "SYN-NOLOC", "lot_id": "LOT-1",
        "decision_date": "2025-10-01", "disciplines": ["防水"], "building_use": "住宅",
    })
    assert any(i["code"] == "location_missing" for i in result["issues"])
    assert "DB32/T 5081-2025" not in selected_codes(result)
    # 至少一条江苏属地依据以 pending 保留原因（不静默丢弃）
    local_pending = [d for d in result["pending"] if "location_missing" in (d["reason"] + "；".join(d["unresolved"]))]
    assert local_pending
    assert "GB 55030-2022" in selected_codes(result)


def test_missing_decision_date_is_pending_not_today() -> None:
    result = select({
        "project_id": "SYN-NODATE", "lot_id": "LOT-1", "region": "上海",
        "disciplines": ["装饰装修"], "building_use": "办公楼",
    })
    assert any(i["code"] == "missing_decision_date" for i in result["issues"])
    assert result["pending"]
    assert "DG/TJ08-2135-2025" not in selected_codes(result)


def test_cross_province_segments_independent() -> None:
    js = profile("jiangsu_waterproof", project_id="SYN-XP", lot_id="JS-1")
    sh = profile("jiangsu_waterproof", project_id="SYN-XP", lot_id="SH-1", region="上海")
    combined = select_for_segments([js, sh])
    assert combined["cross_province"] is True
    assert combined["counts"]["segments"] == 2
    by_lot = {s["lot_id"]: s for s in combined["segments"]}
    assert "DB32/T 5081-2025" in selected_codes(by_lot["JS-1"])
    assert "DB32/T 5081-2025" not in selected_codes(by_lot["SH-1"])
    assert "GB 55030-2022" in selected_codes(by_lot["SH-1"])


def test_source_unavailable_keeps_reason_and_checked_time() -> None:
    result = select(profile(
        "jiangsu_waterproof", source_access="unavailable", last_checked_at="2026-12-01",
    ))
    assert any(i["code"] == "source_unavailable" for i in result["issues"])
    assert result["last_checked_at"] == "2026-12-01"
    dec = next(d for d in result["selected"] if d["code"] == "DB32/T 5081-2025")
    assert any("source_unavailable" in u for u in dec["unresolved"])


def test_repealed_citation_blocks_content_and_export() -> None:
    p = {
        "project_id": "SYN-REPEALED", "lot_id": "LOT-1", "region": "上海",
        "decision_date": "2024-01-01", "disciplines": ["质量验收"],
        "cited_clauses": [{"code": "GB 50300-2013", "clause_no": "5.0.8"}],
    }
    content = check(stage="content", profile=p)
    assert content["passed"] is False
    assert any(b["code"] == "repealed_clause_cited" for b in content["blockers"])
    export = check(stage="formal_export", profile=p, checked_at="2026-12-13")
    assert export["passed"] is False


# --- 招标约定 / 过渡 / 强制冲突 ----------------------------------------------

def test_tender_pinned_version_not_effective_goes_pending() -> None:
    result = select(profile(
        "shanghai_decoration_before",
        tender_pinned_codes=["DG/TJ08-2135-2025"],
    ))
    assert "DG/TJ08-2135-2025" not in selected_codes(result)
    assert "tender_pinned_not_effective" in pending_reasons(result, "DG/TJ08-2135-2025") or \
           any(i["code"] == "tender_pinned_not_effective" for i in result["issues"])


def _transition_records():
    old = make_version(
        code="TEST 1-2020", name="合成测试标准（旧版）", issuer="合成发文机关（测试）",
        region="CN", mandatory_kind="recommended",
        publish_date="2020-01-01", effective_date="2020-07-01",
        disciplines=["合成专业"], registration_kind="sample",
    )
    new = make_version(
        code="TEST 1-2026", name="合成测试标准（2026 版）", issuer="合成发文机关（测试）",
        region="CN", mandatory_kind="recommended",
        publish_date="2025-01-01", effective_date="2026-01-01",
        source_url="https://example.invalid/s44-synthetic",
        disciplines=["合成专业"], registration_kind="sample",
    )
    ev = make_change(
        event_type="transition", new_code="TEST 1-2026", old_code="TEST 1-2020",
        effective_date="2026-01-01", announcement_url="https://example.invalid/s44-synthetic",
        note="初步设计已批项目过渡采用新版（合成规则，仅测试）",
        condition={"design_stage": "初步设计已批"},
    )
    return [old, new], [ev]


def test_transition_unknown_pending_and_known_applies() -> None:
    versions, changes = _transition_records()
    base = {
        "project_id": "SYN-TRANS", "lot_id": "LOT-1", "region": "江苏",
        "decision_date": "2025-06-01", "disciplines": ["合成专业"],
    }
    unknown = select(base, versions=versions, changes=changes, clauses=[])
    assert "TEST 1-2026" not in selected_codes(unknown)
    assert unknown["pending"]
    assert any(i["code"] == "transition_unknown" for i in unknown["issues"])

    known = select({**base, "transition_context": {"design_stage": "初步设计已批"}},
                   versions=versions, changes=changes, clauses=[])
    assert "TEST 1-2026" in selected_codes(known)


def test_mandatory_conflict_submitted_not_resolved_by_max_min() -> None:
    result = select({
        "project_id": "SYN-CONFLICT", "lot_id": "LOT-1", "region": "江苏",
        "decision_date": "2025-10-01", "disciplines": ["防水"], "building_use": "住宅",
        "mandatory_conflicts": [{
            "code": "GB 55030-2022",
            "description": "招标文件防水等级口径与强制性规范不一致（合成冲突）",
        }],
    })
    assert "GB 55030-2022" not in selected_codes(result)
    assert "mandatory_conflict" in pending_reasons(result, "GB 55030-2022")
    assert any(i["code"] == "mandatory_conflict" for i in result["issues"])


# --- 三处检查与离线时间 -------------------------------------------------------

def test_check_stages_and_invalid_stage() -> None:
    sel = check(stage="selection", profile=profile("shanghai_decoration_after"))
    assert sel["passed"] is True

    export = check(stage="formal_export", profile=profile("shanghai_decoration_after"),
                   checked_at="2026-12-13")
    assert export["passed"] is True

    blocked = check(stage="formal_export", profile={
        "project_id": "SYN-BLOCK", "lot_id": "LOT-1", "region": "浙江",
        "decision_date": "2025-01-01", "disciplines": ["监理"],
        "building_use": "办公楼", "construction_type": "新建",
    }, checked_at="2026-12-13")
    assert blocked["passed"] is False
    assert any(b["code"] == "pending_blocks_export" for b in blocked["blockers"])

    with pytest.raises(ValueError):
        check(stage="bogus", profile=profile("shanghai_decoration_after"))


def test_check_formal_export_requires_check_time(tmp_path) -> None:
    result = check(stage="formal_export", profile=profile("shanghai_decoration_after"))
    assert result["passed"] is False
    assert any(b["code"] == "missing_check_time" for b in result["blockers"])

    stamp = save_last_check_time(tmp_path / "standards-check.json", "2026-12-13")
    assert load_last_check_time(stamp) == "2026-12-13"
    assert load_last_check_time(tmp_path / "missing.json") is None
    with pytest.raises(ValueError):
        save_last_check_time(tmp_path / "bad.json", "2026/12/13")


def test_impact_of_update_expires_affected_blocks() -> None:
    before = select(profile("shanghai_decoration_before"))
    after = select(profile("shanghai_decoration_after"))
    impact = impact_of_update(before["decisions"], after, [
        {"block_id": "BLOCK-OLD", "code": "DG/TJ08-2135-2013", "clause_no": "3.2.1", "review_status": "verified"},
        {"block_id": "BLOCK-OTHER", "code": "GB 55030-2022", "clause_no": "4.1.1", "review_status": "verified"},
    ])
    assert any(d["old_code"] == "DG/TJ08-2135-2013" and d["new_code"] == "DG/TJ08-2135-2025"
               for d in impact["version_diff"])
    affected = {b["block_id"]: b for b in impact["affected_blocks"]}
    assert affected["BLOCK-OLD"]["review_status_after"] == "expired"
    assert "BLOCK-OTHER" not in affected


def test_recheck_only_sends_public_standard_codes() -> None:
    result = select(profile("jiangsu_waterproof"))
    codes = public_codes_for_recheck(result)
    assert "DB32/T 5081-2025" in codes and "GB 55030-2022" in codes
    assert "SYN-JS-WP" not in json.dumps(codes, ensure_ascii=False)


def test_render_tables_include_four_outputs() -> None:
    result = select(profile("jiangsu_waterproof"))
    md = render_selection_tables(result)
    for heading in ("## 选用表", "## 排除表", "## 条文引用索引", "## 变更影响清单"):
        assert heading in md
    assert "DB32/T 5081-2025" in md


def test_selection_result_is_json_serializable() -> None:
    result = select(profile("zhejiang_steel_residential"))
    json.dumps(result, ensure_ascii=False)  # 不抛错即表明可落盘
    assert result["format"] == "tenderblueprint-standards-selection"
    assert result["counts"]["selected"] >= 1
