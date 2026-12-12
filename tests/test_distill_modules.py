"""S23a 模块蒸馏单元测试：模型/状态/来源映射/参数化/残留/重复与否定句。

全部合成数据；金标准旧值与保留句在此手工写死，不由运行结果反向生成。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tenderblueprint.distill.modules import (
    ModuleDistillError,
    bind_parameters,
    compare_paragraphs,
    effective_vote_count,
    escape_typst_literal,
    make_block_record,
    make_module,
    make_parameter,
    module_applies,
    parse_body_markdown,
    parameterize_text,
    render_body_markdown,
    reusable_blockers,
    scan_residuals,
    select_modules,
    text_hash,
    transition_module,
    validate_module,
    write_module_workspace,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "schemas" / "distill-module.schema.json"

# 合成金标准（旧稿专有值，只应出现在差异表的原文侧，不得进入模块正文）
OLD_BUILDING = "3号楼"
OLD_THICKNESS = "3mm"
OLD_DURATION = "10天"
OLD_BRAND_MODEL = "甲厂M300型号"
OLD_SENTENCE = (
    "3号楼屋面采用3mm厚合成卷材，材料规格按甲厂M300型号进场核对，"
    "工期10天并已于2024年通过审批签章确认。"
)
RETAINED_SENTENCE = "基层检查时，逐处检查屋面基层的平整度，确认无尖锐凸起后方可进行下道工序。"


def _module(**overrides):
    params = [
        make_parameter("building", type="text", source="tender", label="楼号/部位名称"),
        make_parameter("thickness_mm", type="length", source="drawing", label="防水层厚度", unit="mm"),
        make_parameter("duration_days", type="duration", source="schedule", label="工期", unit="天"),
    ]
    blocks = [
        make_block_record(
            "b01",
            "retained",
            [{"source_id": "dst-aaaaaaaaaaaa", "locator": {"paragraph": 2}}],
            reason="合成底稿原句保留",
        ),
        make_block_record(
            "b02",
            "parameterized",
            [{"source_id": "dst-aaaaaaaaaaaa", "locator": {"paragraph": 3}}],
            reason="旧楼号/厚度/工期改为参数",
        ),
    ]
    module = make_module(
        "roof.waterproof",
        topics=["屋面", "防水"],
        requires=["涉及屋面防水"],
        excludes=["仅供货"],
        parameters=params,
        blocks=blocks,
        visual={"layout": "continuous", "blocks": ["b01", "b02"]},
        review={"status": "draft_checked"},
    )
    module.update(overrides)
    return module


def _texts():
    parameterized, _ = parameterize_text(
        OLD_SENTENCE,
        [
            (OLD_BUILDING, "building"),
            (OLD_THICKNESS, "thickness_mm"),
            (OLD_BRAND_MODEL, "material_spec"),
            (OLD_DURATION, "duration_days"),
        ],
    )
    # 去除审批残留句后登记 material_spec 参数（本夹具简化：正文含占位即可）
    return {"b01": RETAINED_SENTENCE, "b02": parameterized}


def test_make_module_and_validate_ok():
    module = _module()
    errors = validate_module(module)
    assert errors == []
    assert module["status"] == "candidate"
    assert module["review"]["draft_material_only"] is True
    assert [p["key"] for p in module["parameters"]] == ["building", "thickness_mm", "duration_days"]


def test_schema_validation_and_default_forbidden():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    module = _module()
    jsonschema.validate(module, schema)

    bad = copy.deepcopy(module)
    bad["status"] = "unknown_status"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)

    bad_param = copy.deepcopy(module)
    bad_param["parameters"][1]["default"] = 3
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad_param, schema)
    assert any("default" in e for e in validate_module(bad_param))


def test_validate_rejects_duplicate_blocks_and_bad_visual_ref():
    module = _module()
    module["blocks"].append(copy.deepcopy(module["blocks"][0]))
    assert any("重复" in e for e in validate_module(module))

    module2 = _module()
    module2["visual"]["blocks"] = ["b99"]
    assert any("b99" in e for e in validate_module(module2))


def test_status_flow_candidate_pending_reusable_retired():
    module = _module()
    with pytest.raises(ModuleDistillError) as excinfo:
        transition_module(module, "reusable")
    assert excinfo.value.code == "transition_invalid"

    pending = transition_module(module, "pending", reason="合成试点复核中")
    assert pending["status"] == "pending"
    assert module["status"] == "candidate"  # 入参不被修改

    reusable = transition_module(pending, "reusable", reason="草稿素材复核通过")
    assert reusable["status"] == "reusable"
    assert reusable["status_history"][-1]["to"] == "reusable"

    retired = transition_module(reusable, "retired")
    assert retired["status"] == "retired"
    with pytest.raises(ModuleDistillError):
        transition_module(retired, "pending")


def test_reusable_blocked_by_pending_block_conflict_and_missing_attachment():
    module = _module()
    module["blocks"].append(
        make_block_record("b03", "pending", [], reason="厚度依据待核，先登记为待核块")
    )
    blockers = reusable_blockers(module)
    assert any("pending" in b for b in blockers)
    with pytest.raises(ModuleDistillError) as excinfo:
        transition_module(transition_module(module, "pending"), "reusable")
    assert excinfo.value.code == "not_reusable"

    conflicted = _module(review={"status": "draft_checked", "conflicts": ["材料体系冲突未定"]})
    assert any("冲突" in b for b in reusable_blockers(conflicted))

    missing_att = _module(review={"status": "draft_checked", "missing_attachments": ["设计依据待确认"]})
    assert any("附件缺失" in b for b in reusable_blockers(missing_att))


def test_parameterize_removes_old_values_and_old_not_default():
    texts = _texts()
    body = texts["b02"]
    assert "{{building}}" in body
    assert "{{thickness_mm}}厚" in body  # 单位在参数登记中（mm），不回填旧值
    assert OLD_BUILDING not in body
    assert OLD_THICKNESS not in body
    assert OLD_DURATION not in body
    assert OLD_BRAND_MODEL not in body
    with pytest.raises(ModuleDistillError) as excinfo:
        parameterize_text("无此旧值文本", [("不存在的旧值", "building")])
    assert excinfo.value.code == "parameterize_miss"


def test_bind_parameters_current_values_and_pending_without_old_value():
    module = _module()
    module["parameters"].append(
        make_parameter("material_spec", type="text", source="tender", label="材料规格/型号")
    )
    texts = _texts()
    result = bind_parameters(module, texts, {"building": "合成甲工程主楼", "duration_days": 12})
    bound_text = result["texts"]["b02"]
    assert "合成甲工程主楼" in bound_text
    assert "12" in bound_text
    assert "{{thickness_mm}}" not in bound_text
    assert "【待核：防水层厚度】" in bound_text
    pending_keys = {p["key"] for p in result["pending"]}
    assert pending_keys == {"thickness_mm", "material_spec"}
    for entry in result["pending"]:
        assert entry["needed_from"] == entry["source"]
        assert entry["blocks"] == ["b02"]
    # 旧值零出现：绑定结果不得回填旧厚度/旧品牌型号
    assert "3mm" not in bound_text
    assert "甲厂M300" not in bound_text


def test_bind_parameters_exclude_and_block_missing_actions():
    module = _module()
    module["parameters"][0]["missing"] = "exclude"
    result = bind_parameters(module, _texts(), {})
    assert "b02" in result["excluded_blocks"]

    module2 = _module()
    module2["parameters"][1]["missing"] = "block"
    with pytest.raises(ModuleDistillError) as excinfo:
        bind_parameters(module2, _texts(), {})
    assert excinfo.value.code == "param_missing_block"


def test_scan_residuals_hits_old_values_and_clean_after_parameterize():
    hits = scan_residuals(OLD_SENTENCE, forbidden_terms=[OLD_BUILDING, OLD_THICKNESS, OLD_DURATION])
    categories = {h["category"] for h in hits}
    assert {"building_no", "year", "approval_or_seal", "forbidden_term"} <= categories
    cleaned, _ = parameterize_text(
        OLD_SENTENCE,
        [(OLD_BUILDING, "building"), (OLD_THICKNESS, "thickness_mm"),
         (OLD_DURATION, "duration_days"), (OLD_BRAND_MODEL, "material_spec")],
    )
    cleaned = cleaned.replace("并已于2024年通过审批签章确认", "").strip("，。")
    assert scan_residuals(cleaned, forbidden_terms=[OLD_BUILDING, OLD_THICKNESS, OLD_DURATION, OLD_BRAND_MODEL]) == []


def test_compare_exact_duplicate_and_hash():
    left = RETAINED_SENTENCE
    right = RETAINED_SENTENCE.replace("，", ", ")
    result = compare_paragraphs(left, right)
    assert result["exact_equal"] is True
    assert result["merge_allowed"] is True
    assert result["left_hash"] == text_hash(left) == result["right_hash"]


def test_compare_negation_pair_not_merged_d01():
    left = "雨天不得进行防水层铺贴，雨后复查基层干燥状态后再恢复施工。"
    right = "雨天可以进行防水层铺贴，雨后复查基层干燥状态后再恢复施工。"
    result = compare_paragraphs(left, right)
    assert result["similarity"] >= 0.8
    assert result["differences"]["negation"] is True
    assert result["merge_allowed"] is False  # D01：语义相反，仅差否定词不合并


def test_compare_number_unit_and_method_differences_block_merge():
    by_number = compare_paragraphs("防水层厚度为3mm。", "防水层厚度为5mm。")
    assert by_number["differences"]["numbers"] is True
    assert by_number["merge_allowed"] is False

    by_unit = compare_paragraphs("工期为10天。", "工期为240小时。")
    assert by_unit["differences"]["units"] is True
    assert by_unit["merge_allowed"] is False

    by_method = compare_paragraphs(
        "卷材铺贴后及时设置保护层并检查接缝搭接质量。",
        "涂料涂刷后及时设置保护层并检查涂膜质量。",
    )
    assert by_method["differences"]["method"] is True
    assert by_method["merge_allowed"] is False


def test_same_source_multiple_exports_count_one_vote():
    votes = effective_vote_count(
        [
            {"source_id": "dst-aaaaaaaaaaaa", "family": "A"},
            {"source_id": "dst-bbbbbbbbbbbb", "family": "A"},  # A 的另一导出件
            {"source_id": "dst-cccccccccccc", "family": "B"},
        ]
    )
    assert votes == 2
    assert effective_vote_count(["dst-x", "dst-x", "dst-y"]) == 2


def test_body_markdown_roundtrip_keeps_raw_text_no_typst_escape():
    module = _module()
    texts = {
        "b01": RETAINED_SENTENCE,
        "b02": "记录提示 #include \"x.typ\" 与 $a$ 原样保留，部位为{{building}}。",
    }
    module["parameters"].append(
        make_parameter("material_spec", type="text", source="tender", label="材料规格")
    )
    rendered = render_body_markdown(module, texts)
    assert "<!-- tb:block b01 -->" in rendered
    assert '#include "x.typ"' in rendered  # body.md 不做 Typst 转义写入
    assert "\\#include" not in rendered
    parsed = parse_body_markdown(rendered)
    assert parsed == texts
    with pytest.raises(ModuleDistillError):
        parse_body_markdown(rendered + "\n<!-- tb:block b01 -->\n重复块\n")


def test_escape_typst_literal_treats_history_syntax_as_text_d11():
    raw = '历史提示 #include "外部文件.typ"、$x+1$、*星号*、_下划线_、`代码`、[链接] 均按文字。'
    escaped = escape_typst_literal(raw)
    assert "\\#include" in escaped
    assert "\\u{24}x+1\\u{24}" in escaped
    assert "\\*星号\\*" in escaped
    assert "\\_下划线\\_" in escaped
    assert "\\`代码\\`" in escaped
    assert "\\[链接\\]" in escaped
    # 转义只发生在生成 Typst 时；占位符花括号同样转义为字面文本
    assert escape_typst_literal("厚度{{thickness_mm}}") == r"厚度\{\{thickness\_mm\}\}"


def test_module_applies_and_select_detects_conflict():
    main = _module()
    branch = make_module(
        "roof.waterproof.coating",
        topics=["屋面", "防水", "涂料"],
        requires=["材料体系为涂料"],
        excludes=["材料体系为卷材"],
        parameters=[],
        blocks=[make_block_record("b01", "retained", [{"source_id": "dst-dddddddddddd", "locator": {"paragraph": 1}}], reason="涂料分支底稿")],
        visual={"layout": "continuous", "blocks": ["b01"]},
        branch_of="roof.waterproof",
        mutually_exclusive_with=["roof.waterproof"],
    )
    main["requires"] = ["涉及屋面防水", "材料体系为卷材"]
    main.setdefault("branch_of", None)
    selection = select_modules([main, branch], ["涉及屋面防水", "材料体系为卷材"])
    assert selection["selected"] == ["roof.waterproof"]
    assert selection["conflicts"] == []

    both = select_modules([main, branch], ["涉及屋面防水", "材料体系为卷材", "材料体系为涂料"])
    assert both["selected"] == ["roof.waterproof"]  # branch 命中 excludes 卷材被排除
    assert module_applies(branch, ["材料体系为涂料"])["applies"] is True


def test_write_module_workspace_contract_no_absolute_paths_or_old_values(tmp_path):
    module = _module()
    module["parameters"].append(
        make_parameter("material_spec", type="text", source="tender", label="材料规格/型号")
    )
    texts = _texts()
    # b02 原句含审批残留演示句，写入模块的正文须先清残留才可发布
    texts["b02"] = texts["b02"].replace("并已于2024年通过审批签章确认。", "。")
    provenance = {
        "sources": [
            {
                "source_id": "dst-aaaaaaaaaaaa",
                "sha256": "a" * 64,
                "locator": {"paragraph": 2},
            }
        ],
        "decisions": [{"block_id": "b01", "decision": "retained", "reason": "合成底稿"}],
    }
    catalog = write_module_workspace([module], {"roof.waterproof": texts}, tmp_path / "release", provenance=provenance)
    root = tmp_path / "release"
    assert (root / "modules" / "roof.waterproof" / "meta.json").is_file()
    assert (root / "modules" / "roof.waterproof" / "body.md").is_file()
    assert (root / "modules" / "roof.waterproof" / "visual.json").is_file()
    assert (root / "provenance.json").is_file()
    assert catalog["modules"][0]["module_id"] == "roof.waterproof"
    assert catalog["modules"][0]["status"] == "candidate"

    blob = "\n".join(
        p.read_text(encoding="utf-8")
        for p in root.rglob("*")
        if p.is_file()
    )
    assert str(tmp_path) not in blob  # 不带本机绝对路径
    assert OLD_BUILDING not in blob
    assert "2024年" not in blob
    assert "审批签章" not in blob
