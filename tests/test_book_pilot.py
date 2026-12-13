"""S53 试点测试：四专业内部草稿卡、留验硬拒绝、撤销失效、42 类差异。

全部使用合成页块与合成来源 ID，不含真实书籍原文、私有路径或页图；
本机已人工复核真实页为 0，真实卡数量口径按 0 如实报告。
"""

from __future__ import annotations

import copy

import pytest

from tenderblueprint.distill.book_contracts import CARD_REQUIRED_FIELDS, block_id
import json

from tenderblueprint.distill.book_pilot import (
    PILOT_DISCIPLINES,
    PILOT_REQUIRED_FIELDS,
    PilotError,
    assert_no_holdout,
    body_fingerprint,
    build_42_class_report,
    build_derived_views,
    build_four_discipline_drafts,
    build_pilot_card,
    formal_write,
    is_holdout_block,
    load_holdout_page_ids,
    mark_sources_revoked,
    promote_to_pending,
    summarize_pilot_cards,
    validate_pilot_card,
    views_stale,
)

# 合成留验清册：每本合成书留一页作留验（页文本仍为合成，不参与制卡）
HELD = frozenset(
    {
        "dst-aaaaaaaaaaaa#p99",
        "dst-bbbbbbbbbbbb#p99",
        "dst-cccccccccccc#p99",
        "dst-dddddddddddd#p99",
    }
)

SOURCE_META = {
    "dst-aaaaaaaaaaaa": {"edition": "合成版次A"},
    "dst-bbbbbbbbbbbb": {"edition": "合成版次A"},
    "dst-cccccccccccc": {"edition": "合成版次A"},
    "dst-dddddddddddd": {"edition": "合成版次A"},
}


def _blk(source: str, page: int, ordinal: int, kind: str, text: str, **extra) -> dict:
    block = {
        "block_id": block_id(source, page, ordinal),
        "source_id": source,
        "kind": kind,
        "text": text,
        "locator": {"page": page, "ordinal": ordinal},
        "status": "native_ok",
    }
    block.update(extra)
    return block


def _fields(process: str, discipline: str, division: str, location: str, **extra) -> dict:
    base = {
        "terms": {"canonical": process, "aliases": []},
        "discipline": discipline,
        "division": division,
        "location": location,
        "process": process,
        "plan_types": ["施工组织设计"],
        "triggers": [process],
        "requires": [f"涉及{process}"],
        "excludes": ["仅供货未施工"],
        "missing_questions": ["材料体系是什么？"],
        "predecessors": ["前置验收合格"],
        "interfaces": ["与相邻专业交接复查"],
        "checks": ["检查完成面与收头状态"],
        "failures": ["收头翘边或面层破损"],
        "corrective_actions": ["整改后复查合格方可覆盖"],
        "records": ["检查记录绑定证据块 ID"],
        "visual_intent": "原创示意图，非施工详图",
    }
    base.update(extra)
    return base


def _specs(reviewed: bool = False) -> dict[str, dict]:
    review = (
        {"status": "reviewed", "reviewer": "合成复核员（测试注入）", "reviewed_at": "2026-12-13"}
        if reviewed
        else None
    )

    def with_review(block: dict) -> dict:
        if review:
            block = copy.deepcopy(block)
            block["review"] = copy.deepcopy(review)
        return block

    return {
        "房建": {
            "capability_id": "pilot.house.frame",
            "blocks": [
                with_review(_blk("dst-aaaaaaaaaaaa", 3, 1, "paragraph", "主体结构施工应分层验收，验收合格后方可进入下一层施工。")),
                with_review(_blk("dst-aaaaaaaaaaaa", 3, 2, "paragraph", "检查轴线与层高偏差，发现超限立即整改并复查，未复查不得覆盖。")),
            ],
            "card_fields": _fields("主体结构施工", "房建", "结构工程", "主体结构"),
            "source_meta": SOURCE_META,
        },
        "改造": {
            "capability_id": "pilot.renovation.partition",
            "blocks": [
                with_review(_blk("dst-bbbbbbbbbbbb", 5, 1, "paragraph", "改造工程拆除前应先确认隔墙位置与管线走向，确认后方可拆除。")),
                with_review(_blk("dst-bbbbbbbbbbbb", 5, 2, "paragraph", "拆除后检查基层与预留洞口，破损部位修补复查后方可恢复施工。")),
            ],
            "card_fields": _fields("隔墙拆除与恢复", "改造", "装修工程", "室内隔墙"),
            "source_meta": SOURCE_META,
        },
        "机电": {
            "capability_id": "pilot.mep.pipe",
            "blocks": [
                with_review(_blk("dst-cccccccccccc", 7, 1, "paragraph", "机电管线安装应按系统分区施工，给排水与电气管线交叉处先预留后安装。")),
                with_review(_blk("dst-cccccccccccc", 7, 2, "paragraph", "管线安装后逐段检查固定与接口密封，渗漏部位整改复查后方可隐蔽。")),
            ],
            "card_fields": _fields("管线安装", "机电", "给排水与电气", "管线交叉部位"),
            "source_meta": SOURCE_META,
        },
        "防水": {
            "capability_id": "pilot.waterproof.detail",
            "blocks": [
                with_review(_blk("dst-dddddddddddd", 9, 1, "paragraph", "屋面穿出管防水附加层应压实收头，收头固定牢固并密封封边。")),
                with_review(_blk("dst-dddddddddddd", 9, 2, "caption", "图 3-2 屋面穿出管防水节点做法")),
            ],
            "card_fields": _fields("屋面防水细部施工", "防水", "屋面防水", "屋面穿出构件"),
            "source_meta": SOURCE_META,
        },
    }


def _four(reviewed: bool = False):
    return build_four_discipline_drafts(_specs(reviewed), holdout_page_ids=HELD)


def test_four_professions_one_card_each_and_17_fields():
    assert PILOT_REQUIRED_FIELDS == (
        "capability_id", "version", "discipline", "process", "source_summary",
        "physical_pages", "figure_locator", "figure_name", "checks", "failures",
        "applicability", "pending_items", "evidence", "body_blocks",
        "visual_intent", "review", "status",
    )
    assert len(PILOT_REQUIRED_FIELDS) == 17
    cards = _four()
    assert set(cards) == set(PILOT_DISCIPLINES) == {"房建", "改造", "机电", "防水"}
    for discipline, card in cards.items():
        assert card["discipline"] == discipline
        assert set(PILOT_REQUIRED_FIELDS) <= set(card)
        assert set(CARD_REQUIRED_FIELDS) <= set(card)
        assert len(CARD_REQUIRED_FIELDS) == 25
        assert validate_pilot_card(card) == []
        assert card["physical_pages"]
        assert card["figure_locator"] and card["figure_name"]
        assert card["applicability"]["requires"] and card["applicability"]["excludes"]
        assert card["evidence"] and all(ev["page_no"] in card["physical_pages"] for ev in card["evidence"])
        assert card["source_summary"] and "dst-" in card["source_summary"]
        # 不含真实路径/原文回显之外的私有路径形文本
        assert "D:\\" not in card["source_summary"] and "D:/" not in card["source_summary"]
    waterproof = cards["防水"]
    assert waterproof["figure_name"].startswith("图 3-2")
    assert waterproof["figure_locator"] == waterproof["evidence"][-1]["block_id"]
    # L2：图定位为块级
    assert waterproof["locator_kind"] == "block"
    # L2：无图卡定位为页级（figure_locator 仍为原页 ID 口径，向后兼容）
    assert cards["房建"]["locator_kind"] == "page"
    assert cards["房建"]["figure_locator"] == "dst-aaaaaaaaaaaa#p3"
    assert "#b" not in cards["房建"]["figure_locator"]


def test_four_discipline_gate_requires_exactly_four():
    specs = _specs()
    del specs["机电"]
    with pytest.raises(PilotError) as excinfo:
        build_four_discipline_drafts(specs)
    assert excinfo.value.code == "pilot_discipline_missing"
    assert excinfo.value.details["missing"] == ["机电"]


def test_evidence_unverified_stays_internal_draft_candidate():
    cards = _four(False)
    for card in cards.values():
        assert card["status"] == "candidate"
        assert card["draft_tier"] == "internal_draft"
        assert card["evidence_verified"] is False
        assert card["pending_items"]
        assert any("内部草稿" in item or "复核" in item for item in card["pending_items"])
        with pytest.raises(PilotError) as excinfo:
            promote_to_pending(card)
        assert excinfo.value.code == "pilot_evidence_unverified"
    summary = summarize_pilot_cards(cards)
    assert summary["card_count"] == 4
    assert summary["internal_draft_count"] == 4
    assert summary["verified_count"] == 0
    assert summary["formal_write_allowed"] is False


def test_verified_candidate_can_go_pending_but_never_reusable_automatically():
    card = _four(True)["防水"]
    assert card["evidence_verified"] is True
    assert card["draft_tier"] == "verified_candidate"
    assert card["status"] == "candidate"  # 复核齐全也不自动晋级
    pending = promote_to_pending(card, reason="合成复核齐全，显式送审")
    assert pending["status"] == "pending"
    assert card["status"] == "candidate"  # 入参不变
    assert pending["status"] != "reusable"


def test_formal_write_always_rejected():
    cards = _four(True)
    for card in cards.values():
        assert card["formal_write_allowed"] is False
        with pytest.raises(PilotError) as excinfo:
            formal_write(card, destination="正式库（测试虚拟目标，不落盘）")
        assert excinfo.value.code == "pilot_formal_write_forbidden"
        assert excinfo.value.details["formal_write_allowed"] is False
    unverified = _four(False)["房建"]
    with pytest.raises(PilotError) as excinfo:
        formal_write(unverified)
    assert excinfo.value.details["evidence_verified"] is False


def test_holdout_pages_rejected_in_all_markings():
    base = _blk("dst-aaaaaaaaaaaa", 11, 1, "paragraph", "屋面防水基层应平整、干燥，阴阳角做成圆弧。")
    variants = [
        {**copy.deepcopy(base), "split": "holdout"},
        {**copy.deepcopy(base), "holdout": True},
        {**copy.deepcopy(base), "flags": ["holdout"]},
        {**copy.deepcopy(base), "status": "holdout"},
    ]
    good = _blk("dst-aaaaaaaaaaaa", 11, 2, "paragraph", "防水层收头应固定牢固，密封材料封边。")
    for held in variants:
        assert is_holdout_block(held, HELD) is True
        with pytest.raises(PilotError) as excinfo:
            build_pilot_card(
                capability_id="pilot.holdout.test",
                discipline="防水",
                blocks=[held, good],
                holdout_page_ids=HELD,
                card_fields=_fields("屋面防水细部施工", "防水", "屋面防水", "屋面"),
                source_meta=SOURCE_META,
            )
        assert excinfo.value.code == "pilot_holdout_page_forbidden"
    # 调用方显式清册同样硬拒绝（页文本本身为原生状态也拦）
    page_no_block = copy.deepcopy(base)
    held_id = "dst-aaaaaaaaaaaa#p11"
    assert is_holdout_block(page_no_block, holdout_page_ids={held_id}) is True
    with pytest.raises(PilotError):
        assert_no_holdout([good, page_no_block], holdout_page_ids={held_id})
    # 非留验调试页放行
    assert is_holdout_block({**copy.deepcopy(base), "split": "debug"}) is False


def test_evidence_missing_and_unusable_pages_rejected():
    with pytest.raises(PilotError) as excinfo:
        build_pilot_card(
            capability_id="pilot.empty.test",
            discipline="防水",
            blocks=[],
            holdout_page_ids=HELD,
            card_fields=_fields("屋面防水细部施工", "防水", "屋面防水", "屋面"),
        )
    assert excinfo.value.code == "card_evidence_missing"
    blank = _blk("dst-dddddddddddd", 12, 1, "paragraph", "", status="blank")
    with pytest.raises(PilotError) as excinfo:
        build_pilot_card(
            capability_id="pilot.blank.test",
            discipline="防水",
            blocks=[blank],
            holdout_page_ids=HELD,
            card_fields=_fields("屋面防水细部施工", "防水", "屋面防水", "屋面"),
            source_meta=SOURCE_META,
        )
    assert excinfo.value.code == "pilot_page_status_ineligible"


def test_revocation_invalidates_body_and_figures_together():
    cards = _four(True)
    roof = cards["防水"]
    views_before = {cid: build_derived_views(c) for cid, c in cards.items()}
    assert views_before["防水"]["valid"] is True and views_before["防水"]["body"]
    assert views_before["防水"]["figures"]
    result = mark_sources_revoked(list(cards.values()), ["dst-dddddddddddd"], reason="合成来源撤销")
    by_discipline = {c["discipline"]: c for c in result["cards"]}
    assert by_discipline["防水"]["status"] == "retired"
    assert "dst-dddddddddddd" in by_discipline["防水"]["revoked_sources"]
    assert by_discipline["房建"]["status"] == "candidate"
    assert result["affected_capabilities"] == ["pilot.waterproof.detail"]
    views_after = build_derived_views(by_discipline["防水"])
    assert views_after["valid"] is False and views_after["invalidated"] is True
    assert views_after["body"] == [] and views_after["figures"] == []
    assert views_stale(views_before["防水"], by_discipline["防水"]) is True
    assert views_stale(views_before["房建"], by_discipline["房建"]) is False
    # 入参不被修改
    assert cards["防水"]["status"] == "candidate"


def test_42_class_report_structure_new_revise_defer_and_overlap():
    cards = _four()
    history = [
        {"module_id": "hist.roof", "topics": ["屋面防水"]},
        {"module_id": "hist.pipe", "topics": ["给排水"]},
        {"module_id": "hist.multi", "topics": ["屋面防水", "给排水", "电气"]},
    ]
    report = build_42_class_report(cards, history)
    assert report["format"] == "tenderblueprint-pilot-42-class-diff"
    assert report["summary"]["planned"] == 42
    assert len(report["units"]) == 42
    assert (
        report["summary"]["added"]
        + report["summary"]["revised"]
        + report["summary"]["deferred"]
        == 42
    )
    by_unit = {u["unit_id"]: u for u in report["units"]}
    # 屋面防水：历史与试点同单元 → 修订
    assert by_unit["分部分项/屋面防水"]["action"] == "修订"
    assert "hist.roof" in by_unit["分部分项/屋面防水"]["history_ids"]
    # 给排水：试点机电卡（管线交叉含给排水主题）命中、历史亦命中 → 修订
    assert by_unit["专业工程/给排水"]["action"] == "修订"
    # 试点独有覆盖（隔墙）→ 新增
    assert by_unit["分部分项/隔墙"]["action"] == "新增"
    assert by_unit["分部分项/隔墙"]["pilot_capability_ids"] == ["pilot.renovation.partition"]
    # 无试点无历史 → 暂缓
    assert by_unit["施工组织/施工准备"]["action"] == "暂缓"
    assert report["summary"]["added"] >= 1
    assert report["summary"]["revised"] >= 1
    assert report["summary"]["deferred"] >= 1
    # 多单元重叠被单独标记（hist.multi 命中屋面防水/给排水/电气）
    assert "hist.multi" in report["summary"]["multi_match_capabilities"]
    assert report["summary"]["overlap_units"]
    assert by_unit["分部分项/屋面防水"]["overlap"] is True
    # 每单元必有动作与原因，禁止空动作凑数
    assert all(u["action"] in ("新增", "修订", "暂缓") and u["reason"] for u in report["units"])
    # 只读既有覆盖统计：传入合成覆盖时状态回填
    from tenderblueprint.distill.catalog_coverage import build_catalog_coverage

    coverage = build_catalog_coverage(
        [{"module_id": "m1", "status": "reusable", "topics": ["屋面防水"], "blocks": [{}]}]
    )
    report2 = build_42_class_report(cards, history, coverage=coverage)
    assert {u["unit_id"]: u for u in report2["units"]}["分部分项/屋面防水"]["coverage_status"] == "available"


def test_pilot_card_private_path_guard():
    card = _four()["房建"]
    broken = copy.deepcopy(card)
    broken["source_summary"] = "来源 D:\\private\\book.pdf"
    errors = validate_pilot_card(broken)
    assert any("私有路径" in e for e in errors)


# --- H1：白名单执法、留验大小写/字段变体、缺清册 fail-closed、held.json 入口 ---


def test_holdout_case_and_field_variants_rejected():
    base = _blk("dst-aaaaaaaaaaaa", 21, 1, "paragraph", "合成正文：基层应平整干燥。")
    variants = [
        {**copy.deepcopy(base), "split": "HOLDOUT"},
        {**copy.deepcopy(base), "split": " Holdout "},
        {**copy.deepcopy(base), "page_status": "HoldOut"},
        {**copy.deepcopy(base), "source_status": "HOLDOUT"},
        {**copy.deepcopy(base), "status": "HOLDOUT"},
        {**copy.deepcopy(base), "flags": ["Holdout"]},
        {**copy.deepcopy(base), "holdout": "true"},
        {**copy.deepcopy(base), "is_holdout": "YES"},
        {**copy.deepcopy(base), "held": True},
    ]
    for held in variants:
        assert is_holdout_block(held, HELD) is True, held
        with pytest.raises(PilotError) as excinfo:
            build_pilot_card(
                capability_id="pilot.holdout.variant",
                discipline="防水",
                blocks=[held],
                holdout_page_ids=HELD,
                card_fields=_fields("屋面防水细部施工", "防水", "屋面防水", "屋面"),
                source_meta=SOURCE_META,
            )
        assert excinfo.value.code == "pilot_holdout_page_forbidden"
    # 大小写变体的清册条目同样命中（归一比对）
    assert is_holdout_block(copy.deepcopy(base), holdout_page_ids={" DST-AAAAAAAAAAAA#P21 "}) is True
    # 正常调试页不误拦
    assert is_holdout_block(base, HELD) is False
    assert is_holdout_block({**copy.deepcopy(base), "split": "Debug"}, HELD) is False


def test_page_status_whitelist_rejects_pending_review_and_unknown():
    good_fields = _fields("屋面防水细部施工", "防水", "屋面防水", "屋面")
    for status in ("ocr_pending", "review_required", "image_plate", "skipped", "weird_state", ""):
        block = _blk("dst-dddddddddddd", 22, 1, "paragraph", "合成正文：防水层收头应固定牢固。", status=status)
        with pytest.raises(PilotError) as excinfo:
            build_pilot_card(
                capability_id="pilot.status.test",
                discipline="防水",
                blocks=[block],
                holdout_page_ids=HELD,
                card_fields=copy.deepcopy(good_fields),
                source_meta=SOURCE_META,
            )
        assert excinfo.value.code == "pilot_page_status_ineligible", status
    # 混合：好块 + ocr_pending 块整卡拒绝（不静默丢块凑卡）
    good = _blk("dst-dddddddddddd", 22, 1, "paragraph", "合成正文一：防水层收头应固定牢固。")
    pending = _blk("dst-dddddddddddd", 22, 2, "paragraph", "合成正文二：附加层应压实。", status="ocr_pending")
    with pytest.raises(PilotError):
        build_pilot_card(
            capability_id="pilot.status.mix",
            discipline="防水",
            blocks=[good, pending],
            holdout_page_ids=HELD,
            card_fields=copy.deepcopy(good_fields),
            source_meta=SOURCE_META,
        )
    # 大小写变体白名单：OCR_OK 放行
    upper = _blk("dst-dddddddddddd", 23, 1, "paragraph", "合成正文：防水层收头应固定牢固。", status="OCR_OK")
    card = build_pilot_card(
        capability_id="pilot.status.upper",
        discipline="防水",
        blocks=[upper],
        holdout_page_ids=HELD,
        card_fields=copy.deepcopy(good_fields),
        source_meta=SOURCE_META,
    )
    assert card["evidence"]


def test_missing_holdout_set_fails_closed_and_held_json_entry(tmp_path):
    block = _blk("dst-dddddddddddd", 24, 1, "paragraph", "合成正文：防水层收头应固定牢固。")
    fields = _fields("屋面防水细部施工", "防水", "屋面防水", "屋面")
    # 显式 None（未提供集合）fail-closed
    with pytest.raises(PilotError) as excinfo:
        build_pilot_card(
            capability_id="pilot.held.missing",
            discipline="防水",
            blocks=[block],
            holdout_page_ids=None,
            card_fields=copy.deepcopy(fields),
            source_meta=SOURCE_META,
        )
    assert excinfo.value.code == "pilot_holdout_set_unavailable"
    # assert_no_holdout 同样 fail-closed
    with pytest.raises(PilotError) as excinfo:
        assert_no_holdout([block])
    assert excinfo.value.code == "pilot_holdout_set_unavailable"
    # 四专业入口缺清册亦 fail-closed
    with pytest.raises(PilotError):
        build_four_discipline_drafts(_specs())
    # 合成 held.json 显式加载入口
    held_path = tmp_path / "held.json"
    held_path.write_text(
        json.dumps({"holdout_page_ids": ["dst-dddddddddddd#p99"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    loaded = load_holdout_page_ids(held_path)
    assert loaded == frozenset({"dst-dddddddddddd#p99"})
    card = build_pilot_card(
        capability_id="pilot.held.loaded",
        discipline="防水",
        blocks=[block],
        holdout_page_ids=loaded,
        card_fields=copy.deepcopy(fields),
        source_meta=SOURCE_META,
    )
    assert card["evidence"]
    # 缺失文件 fail-closed，不返回空集
    with pytest.raises(PilotError) as excinfo:
        load_holdout_page_ids(tmp_path / "missing.json")
    assert excinfo.value.code == "pilot_holdout_set_unavailable"


# --- M4：重复块、外部撤销清单、正文原地修改检出 ---


def test_duplicate_block_ids_rejected_before_card_build():
    first = _blk("dst-dddddddddddd", 25, 1, "paragraph", "合成正文一：防水层收头应固定牢固。")
    duplicate = copy.deepcopy(first)
    with pytest.raises(PilotError) as excinfo:
        build_pilot_card(
            capability_id="pilot.dup.test",
            discipline="防水",
            blocks=[first, duplicate],
            holdout_page_ids=HELD,
            card_fields=_fields("屋面防水细部施工", "防水", "屋面防水", "屋面"),
            source_meta=SOURCE_META,
        )
    assert excinfo.value.code == "pilot_duplicate_block"
    # 终检同样拦手工拼装的重复证据卡
    card = _four()["防水"]
    broken = copy.deepcopy(card)
    broken["evidence"] = [card["evidence"][0], copy.deepcopy(card["evidence"][0])]
    assert any("证据 block_id 重复" in e for e in validate_pilot_card(broken))


def test_external_revoked_sources_invalidate_views():
    card = _four(True)["防水"]
    before = build_derived_views(card)
    assert before["valid"] is True and before["body"]
    # 外部撤销清单单独传入即失效（卡内 revoked_sources 为空）
    assert card.get("revoked_sources") in ([], None)
    after = build_derived_views(card, revoked_sources=["dst-dddddddddddd"])
    assert after["valid"] is False and after["invalidated"] is True
    assert after["body"] == [] and after["figures"] == []
    assert "dst-dddddddddddd" in after["revoked_sources"]
    # 旧视图对外部撤销清单变化判陈旧；无外部清单时不误判
    assert views_stale(before, card, revoked_sources=["dst-dddddddddddd"]) is True
    assert views_stale(before, card) is False


def test_body_fingerprint_detects_inplace_mutation():
    card = _four()["防水"]
    view = build_derived_views(card)
    assert view["body_fingerprint"] == body_fingerprint(card)
    assert views_stale(view, card) is False
    mutated = copy.deepcopy(card)
    mutated["body_blocks"][0]["text"] = "合成正文被原地篡改。"
    assert body_fingerprint(mutated) != body_fingerprint(card)
    assert views_stale(view, mutated) is True
    grown = copy.deepcopy(card)
    grown["body_blocks"].append(copy.deepcopy(grown["body_blocks"][0]))
    grown["body_blocks"][-1]["id"] = "b99"
    assert views_stale(view, grown) is True
    # 无指纹旧视图按陈旧处理（须重建）
    legacy = copy.deepcopy(view)
    del legacy["body_fingerprint"]
    assert views_stale(legacy, card) is True


def test_held_json_jobs_shape_and_empty_set_rejected(tmp_path):
    # 本机真实 held.json 形状：{"jobs": [{"page_id": ...}]}（合成文件，不读真实私有）
    jobs_path = tmp_path / "held_jobs.json"
    jobs_path.write_text(
        json.dumps(
            {"jobs": [{"page_id": "dst-aaaaaaaaaaaa#p41"}, {"page_id": "dst-bbbbbbbbbbbb#p42"}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert load_holdout_page_ids(jobs_path) == frozenset(
        {"dst-aaaaaaaaaaaa#p41", "dst-bbbbbbbbbbbb#p42"}
    )
    # 现有三种形状保持兼容
    for name, doc in (
        ("a.json", {"holdout_page_ids": ["dst-cccccccccccc#p43"]}),
        ("b.json", {"held_page_ids": ["dst-cccccccccccc#p44"]}),
        ("c.json", {"pages": [{"page_id": "dst-cccccccccccc#p45"}]}),
        ("d.json", ["dst-cccccccccccc#p46"]),
    ):
        path = tmp_path / name
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        assert len(load_holdout_page_ids(path)) == 1
    # 空清册一律 fail-closed：空对象 / 空列表 / 仅空 jobs / 数组空
    for name, doc in (
        ("e.json", {}),
        ("f.json", {"holdout_page_ids": []}),
        ("g.json", {"jobs": []}),
        ("h.json", []),
        ("i.json", {"jobs": [{"page_id": ""}]}),
    ):
        path = tmp_path / name
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        with pytest.raises(PilotError) as excinfo:
            load_holdout_page_ids(path)
        assert excinfo.value.code == "pilot_holdout_set_unavailable", name
    # 显式空集合同样拒绝（不得退化为仅标记判定）
    block = _blk("dst-dddddddddddd", 26, 1, "paragraph", "合成正文：防水层收头应固定牢固。")
    fields = _fields("屋面防水细部施工", "防水", "屋面防水", "屋面")
    for empty in (set(), frozenset(), [], ()):
        with pytest.raises(PilotError) as excinfo:
            build_pilot_card(
                capability_id="pilot.held.empty",
                discipline="防水",
                blocks=[block],
                holdout_page_ids=empty,
                card_fields=copy.deepcopy(fields),
                source_meta=SOURCE_META,
            )
        assert excinfo.value.code == "pilot_holdout_set_unavailable"
        with pytest.raises(PilotError) as excinfo:
            assert_no_holdout([block], holdout_page_ids=empty)
        assert excinfo.value.code == "pilot_holdout_set_unavailable"
    with pytest.raises(PilotError):
        build_four_discipline_drafts(_specs(), holdout_page_ids=set())


def test_locator_kind_consistency_validation():
    card = _four()["防水"]
    assert card["locator_kind"] == "block"
    broken = copy.deepcopy(card)
    broken["locator_kind"] = "page"
    assert any("locator_kind=page" in e for e in validate_pilot_card(broken))
    broken_value = copy.deepcopy(card)
    broken_value["locator_kind"] = "weird"
    assert any("locator_kind 不合法" in e for e in validate_pilot_card(broken_value))
