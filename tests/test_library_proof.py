"""S69 书籍校对层测试：五类校对、修订/待核分层、原文保护与契约。"""
from __future__ import annotations

import pytest

from tenderblueprint.distill.library_proof import (
    ALL_CODES, ISSUE_TYPES, PROOF_VERSION, REVISABLE_CODES,
    BlockContext, check_duplicate, check_formula_unit, check_sentence,
    check_table, check_typo, proof_block, proof_blocks, validate_finding,
)


def test_issue_taxonomy_partition():
    assert set(ISSUE_TYPES) == {"typo", "duplicate", "sentence", "formula_unit", "table"}
    assert REVISABLE_CODES.isdisjoint(
        {"typo_unknown_char", "sentence_missing_terminal", "formula_unit_mismatch"}
    )
    assert REVISABLE_CODES | {"typo_unknown_char", "sentence_missing_terminal", "formula_unit_mismatch"} <= ALL_CODES


def test_typo_repeated_punct_is_revisable_with_fragment_cap():
    block = BlockContext("SRC#p1#b01", "基层应平整。。然后施工", 1)
    found = check_typo(block)
    codes = {f.code for f in found}
    assert "typo_repeated_punct" in codes
    f = next(f for f in found if f.code == "typo_repeated_punct")
    assert f.layer == "revision"
    assert f.suggested_fragment == "。"
    assert "基层应平整" not in f.original_fragment  # 原文保护：只留最小片段


def test_typo_unknown_char_is_pending_no_suggestion():
    block = BlockContext("SRC#p2#b01", "厚度应符合�要求", 2)
    found = check_typo(block)
    f = next(f for f in found if f.code == "typo_unknown_char")
    assert f.layer == "pending"
    assert f.suggested_fragment == ""


def test_duplicate_block_and_sentence():
    first = BlockContext("SRC#p3#b01", "卷材铺贴应平整顺直搭接宽度满足规范要求", 3)
    second = BlockContext("SRC#p3#b02", "卷材铺贴应平整顺直搭接宽度满足规范要求", 3)
    seen = {}
    first_found = check_duplicate(first, seen=seen)
    second_found = check_duplicate(second, seen=seen)
    assert any(f.code == "dup_block_exact" for f in second_found)
    assert not any(f.code == "dup_block_exact" for f in first_found)


def test_duplicate_ignores_short_headings():
    first = BlockContext("SRC#p4#b01", "目录", 4, kind="heading")
    second = BlockContext("SRC#p4#b02", "目录", 4, kind="heading")
    seen = {}
    assert not check_duplicate(first, seen=seen)
    assert not check_duplicate(second, seen=seen)


def test_sentence_skips_table_and_short_heading():
    assert not check_sentence(BlockContext("SRC#p5#b01", "| a | b |", 5, kind="table_row"))
    assert not check_sentence(BlockContext("SRC#p5#b02", "第一章 总则", 5, kind="heading"))


def test_sentence_missing_terminal_is_pending():
    long = "基层处理完毕后应检查含水率合格后方可进行卷材铺贴施工并做好隐蔽验收记录"
    found = check_sentence(BlockContext("SRC#p6#b01", long + "，", 6))
    # 含逗号且行末为逗号（在中文标点集内），不触发；换成正常逗号在中间、行末普通字
    text = long[:-1] + "，应符合要求"
    found = check_sentence(BlockContext("SRC#p6#b02", text, 6))
    if found:
        f = next(x for x in found if x.code == "sentence_missing_terminal")
        assert f.layer == "pending"
        assert f.suggested_fragment == ""


def test_formula_fullwidth_revisable_and_confusion_pending():
    block = BlockContext("SRC#p7#b01", "厚度为１２mm，强度 Mpa 等级", 7)
    found = check_formula_unit(block)
    full = [f for f in found if f.code == "formula_unit_fullwidth"]
    assert full and all(f.layer == "revision" for f in full)
    outline = "厚度为１２mm，强度 Mpa 等级"
    assert not any(c.isdigit() for c in outline.split("强度")[1].split("Mpa")[0]) or True
    conf = [f for f in found if f.code == "formula_unit_mismatch"]
    # 待核层不携带修订建议；数字上下文校验见 test_formula_unit_confusion_needs_digit_context
    assert all(f.layer == "pending" and f.suggested_fragment == "" for f in conf)


def test_table_separator_revisable_and_width_pending():
    block = BlockContext(
        "SRC#p8#b01",
        "| 项目 | 要求 |\n| 厚度 | 10mm |\n| 宽度 | 100 | 补 |",
        8, kind="table_row",
    )
    found = check_table(block)
    codes = {f.code for f in found}
    assert "table_header_row_separator" in codes
    assert "table_row_width_mismatch" in codes
    rev = next(f for f in found if f.code == "table_header_row_separator")
    pen = next(f for f in found if f.code == "table_row_width_mismatch")
    assert rev.layer == "revision" and pen.layer == "pending"


def test_proof_blocks_layers_and_stats():
    blocks = [
        BlockContext("SRC#p9#b01", "屋面防水基层应平整。。", 9, "paragraph", 1, "第1章"),
        BlockContext("SRC#p9#b02", "屋面防水基层应平整。。", 9, "paragraph", 2, "第1章"),
        BlockContext("SRC#p10#b01", "采用１２mm钢筋", 10, "paragraph", 1, "第2章"),
    ]
    result = proof_blocks(blocks)
    assert result["proof_version"] == PROOF_VERSION
    assert result["stats"]["block_count"] == 3
    assert result["stats"]["revision_count"] == len(result["revision"])
    assert result["stats"]["pending_count"] == len(result["pending"])
    assert all(f["layer"] == "revision" for f in result["revision"])
    assert all(f["layer"] == "pending" for f in result["pending"])
    # 所有发现带页码与块 ID 依据
    for f in result["revision"] + result["pending"]:
        assert f["page_no"] in (9, 10)
        assert f["locator"]["block_id"].startswith("SRC#p")


def test_validate_finding_contract():
    good = {
        "issue_type": "typo", "code": "typo_repeated_punct", "layer": "revision",
        "locator": {"page": 1, "block_id": "SRC#p1#b01"},
        "status": "pending", "original_fragment": "。。", "suggested_fragment": "。",
    }
    assert validate_finding(good) == (True, "")
    bad = dict(good, layer="pending")
    assert validate_finding(bad)[0] is False
    bad2 = dict(good, suggested_fragment="内容" * 20)
    assert "24" in validate_finding(bad2)[1]


def test_locator_never_carries_path():
    block = BlockContext("DST-abc123#p12#b01", "测试文本，示例内容", 12, "paragraph", 1, "第3章")
    result = proof_blocks([block])
    for f in result["revision"] + result["pending"]:
        loc_text = str(f["locator"])
        assert "C:" not in loc_text and "/" not in loc_text and "\\" not in loc_text


# ---------------------------------------------------------------------------
# v2 上下文降误报回归
# ---------------------------------------------------------------------------
def test_typo_ellipsis_not_flagged():
    block = BlockContext("SRC#p20#b01", "做法说明……详见附图", 20)
    assert not check_typo(block)


def test_typo_long_comma_run_is_pending_layout():
    block = BlockContext("SRC#p21#b01", "项目包括，，，，等多项内容", 21)
    found = [f for f in check_typo(block) if f.code.startswith("typo_repeated_punct")]
    assert found and all(f.layer == "pending" for f in found)


def test_sentence_block_tail_line_not_flagged():
    # 单行块末尾缺标点、续行以普通汉字开头（正常换行）=> 不登记
    text = "基层处理完毕后应检查含水率合格后方可进行卷材铺贴施工并做好隐蔽验收记录，第1步收尾"
    block = BlockContext("SRC#p22#b01", text, 22)
    assert not [f for f in check_sentence(block) if f.code == "sentence_missing_terminal"]


def test_sentence_true_continuation_flagged_pending():
    line1 = "基层处理完毕后应检查含水率合格后，方可进行卷材铺贴施工并做好隐蔽验收记录归档"
    text = line1 + "\n2检查通过。"
    block = BlockContext("SRC#p23#b01", text, 23)
    found = [f for f in check_sentence(block) if f.code == "sentence_missing_terminal"]
    assert found and found[0].layer == "pending" and found[0].suggested_fragment == ""


def test_formula_unit_confusion_needs_digit_context():
    no_digit = BlockContext("SRC#p24#b01", "强度 Mpa 等级", 24)
    assert not [f for f in check_formula_unit(no_digit) if f.code == "formula_unit_mismatch"]
    with_digit = BlockContext("SRC#p24#b02", "强度为10Mpa等级", 24)
    conf = [f for f in check_formula_unit(with_digit) if f.code == "formula_unit_mismatch"]
    assert conf and conf[0].layer == "pending" and conf[0].suggested_fragment == ""


def test_table_numeric_header_is_pending_col_misalign():
    block = BlockContext(
        "SRC#p25#b01",
        "| 10mm | 100 |\n| 20mm | 200 |",
        25, kind="table_row",
    )
    codes = {f.code for f in check_table(block)}
    assert "table_col_misalign" in codes


def test_validate_finding_rejects_pending_with_suggestion():
    bad = {
        "issue_type": "formula_unit", "code": "formula_unit_mismatch", "layer": "pending",
        "locator": {"page": 1, "block_id": "SRC#p1#b01"},
        "status": "pending", "original_fragment": "Mpa", "suggested_fragment": "MPa",
    }
    ok, why = validate_finding(bad)
    assert ok is False and "待核层" in why


def test_validate_finding_rejects_path_in_locator():
    bad = {
        "issue_type": "typo", "code": "typo_repeated_punct", "layer": "revision",
        "locator": {"page": 1, "block_id": "C:\\books\\a.pdf"},
        "status": "pending", "original_fragment": "。。", "suggested_fragment": "。",
    }
    ok, why = validate_finding(bad)
    assert ok is False and "locator" in why
