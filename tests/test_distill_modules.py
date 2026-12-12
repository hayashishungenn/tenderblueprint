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

    reusable = transition_module(
        pending, "reusable",
        block_texts={
            "b01": RETAINED_SENTENCE,
            "b02": "{{building}}防水层厚度{{thickness_mm}}，工期{{duration_days}}天。",
        },
        reason="草稿素材复核通过",
    )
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
        transition_module(
            transition_module(module, "pending"), "reusable",
            block_texts={
                "b01": RETAINED_SENTENCE,
                "b02": "{{building}}防水层厚度{{thickness_mm}}，工期{{duration_days}}天。",
                "b03": "待核正文。",
            },
        )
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


# ---------------------------------------------------------------------------
# S23a 复审修复反例（P1/P2/P3）：以下为新增断言，不改动上方既有断言口径
# ---------------------------------------------------------------------------


def _reusable_texts():
    return {
        "b01": RETAINED_SENTENCE,
        "b02": "{{building}}防水层厚度{{thickness_mm}}，工期{{duration_days}}天。",
    }


def test_make_module_rejects_direct_reusable_and_core_override():
    with pytest.raises(ModuleDistillError) as excinfo:
        make_module(
            "roof.waterproof", status="reusable", topics=["屋面"], requires=["涉及屋面防水"],
            blocks=[make_block_record("b01", "retained", ["dst-x"], reason="底稿")],
            visual={"layout": "continuous", "blocks": ["b01"]},
        )
    assert excinfo.value.code == "module_create_status_invalid"
    with pytest.raises(ModuleDistillError) as excinfo:
        make_module(
            "roof.waterproof", topics=["屋面"], requires=["涉及屋面防水"],
            blocks=[make_block_record("b01", "retained", ["dst-x"], reason="底稿")],
            visual={"layout": "continuous", "blocks": ["b01"]},
            status_history=[{"from": "candidate", "to": "pending", "reason": "伪造履历"}],
        )
    assert excinfo.value.code == "module_core_override"
    with pytest.raises(ModuleDistillError) as excinfo:
        make_module(
            "roof.waterproof", topics=["屋面"], requires=["涉及屋面防水"],
            blocks=[make_block_record("b01", "retained", ["dst-x"], reason="底稿")],
            visual={"layout": "continuous", "blocks": ["b01"]},
            path="D:/private/source.docx",
        )
    assert excinfo.value.code == "module_extra_invalid"
    # pending 直建仍允许（新建最高到 pending）。
    pending = make_module(
        "roof.waterproof", status="pending", topics=["屋面"], requires=["涉及屋面防水"],
        blocks=[make_block_record("b01", "retained", ["dst-x"], reason="底稿")],
        visual={"layout": "continuous", "blocks": ["b01"]},
    )
    assert pending["status"] == "pending"


def test_transition_reusable_requires_block_texts_and_rejects_dangling():
    module = _module()
    pending = transition_module(module, "pending")
    with pytest.raises(ModuleDistillError) as excinfo:
        transition_module(pending, "reusable")
    assert excinfo.value.code == "block_texts_required"

    dangling = _reusable_texts()
    dangling["b02"] = "{{building}}规格{{material_spec}}厚度{{thickness_mm}}工期{{duration_days}}。"
    with pytest.raises(ModuleDistillError) as excinfo:
        transition_module(pending, "reusable", block_texts=dangling)
    assert excinfo.value.code == "not_reusable"
    assert any("material_spec" in b for b in excinfo.value.details["blockers"])


def test_validate_and_workspace_reusable_gate_cannot_be_bypassed(tmp_path):
    module = _module()
    module["blocks"].append(
        make_block_record("b03", "pending", [], reason="待核块")
    )
    module["status"] = "reusable"  # 直接改字典绕过流转，校验必须拦截
    texts = _reusable_texts() | {"b03": "待核正文。"}
    assert any("pending" in e for e in validate_module(module, texts))
    with pytest.raises(ModuleDistillError) as excinfo:
        write_module_workspace([module], {"roof.waterproof": texts}, tmp_path / "release")
    assert excinfo.value.code == "workspace_invalid"
    assert not (tmp_path / "release").exists()  # 整批拒绝，不写半套


def test_compare_negation_multiset_and_synonyms():
    both = compare_paragraphs(
        "不得使用材料甲，不得使用材料乙并逐项记录检查结果。",
        "不得使用材料甲，可以使用材料乙并逐项记录检查结果。",
    )
    assert both["differences"]["negation"] is True
    assert both["merge_allowed"] is False

    synonym = compare_paragraphs(
        "雨天不得进行屋面防水层铺贴作业，雨后复查基层干燥状态后再恢复施工。",
        "雨天不可进行屋面防水层铺贴作业，雨后复查基层干燥状态后再恢复施工。",
    )
    assert synonym["differences"]["negation"] is False  # 不得/不可同义分组，不误拆
    assert synonym["merge_allowed"] is True


def test_compare_method_partial_overlap_and_order_position():
    by_method = compare_paragraphs(
        "采用卷材热熔施工完成防水层并逐处检查接缝封边质量。",
        "采用卷材冷粘施工完成防水层并逐处检查接缝封边质量。",
    )
    assert by_method["differences"]["method"] is True  # 共享「卷材」仍有增删，阻断合并
    assert by_method["merge_allowed"] is False

    by_order = compare_paragraphs(
        "先检查基层后铺贴防水层并压实全部接缝搭接部位。",
        "后铺贴防水层先检查基层并压实全部接缝搭接部位。",
    )
    assert by_order["differences"]["order"] is True
    assert by_order["merge_allowed"] is False


def test_compare_chinese_numbers_and_units():
    by_number = compare_paragraphs("防水层厚度为三毫米。", "防水层厚度为五毫米。")
    assert by_number["differences"]["numbers"] is True
    assert by_number["differences"]["units"] is False
    assert by_number["merge_allowed"] is False

    same_value = compare_paragraphs("工期为十五天。", "工期为15天。")
    assert same_value["differences"]["numbers"] is False
    assert same_value["differences"]["units"] is False

    day_synonym = compare_paragraphs("工期为三日。", "工期为3天。")
    assert day_synonym["differences"]["numbers"] is False
    assert day_synonym["differences"]["units"] is False  # 日↔天归一


def test_bind_spaced_placeholders_and_empty_values():
    module = _module()
    module["parameters"].append(
        make_parameter("material_spec", type="text", source="tender", label="材料规格/型号")
    )
    texts = {
        "b01": RETAINED_SENTENCE,
        "b02": "{{ building }}厚度{{ thickness_mm }}材料{{material_spec}}工期{{duration_days}}天。",
    }
    result = bind_parameters(
        module, texts,
        {"building": "合成甲工程主楼", "thickness_mm": None, "material_spec": "  ", "duration_days": 0},
    )
    assert set(result["bound"]) == {"building", "duration_days"}  # 0 是有效值，None/空串不是
    assert {p["key"] for p in result["pending"]} == {"thickness_mm", "material_spec"}
    for text in result["texts"].values():
        assert "{{" not in text  # 带空格占位符已替换且无残留
    with pytest.raises(ModuleDistillError) as excinfo:
        bind_parameters(module, texts, {"building": "{{thickness_mm}}"})
    assert excinfo.value.code == "param_value_invalid"


def test_scan_residuals_empty_term_normalization_and_standard_code():
    with pytest.raises(ModuleDistillError):
        scan_residuals("任意文本", forbidden_terms=[""])
    with pytest.raises(ModuleDistillError):
        scan_residuals("任意文本", forbidden_terms=["   "])

    fullwidth = scan_residuals("旧厚度为３ＭＭ。", forbidden_terms=["3mm"])
    assert any(h["category"] == "forbidden_term" and h["severity"] == "hard" for h in fullwidth)
    spaced = scan_residuals("规格乙 厂 E400 型 号待核。", forbidden_terms=["乙厂E400型号"])
    assert any(h["category"] == "forbidden_term" for h in spaced)
    heuristic = scan_residuals("3号楼屋面已完工。")
    assert any(h["category"] == "building_no" and h["severity"] == "heuristic" for h in heuristic)

    assert scan_residuals("按GB50010执行并复核。") == []  # 规范号不误报为型号残留
    assert not any(
        h["category"] == "model_code" for h in scan_residuals("按 GB/T 50010 执行。")
    )


def test_parameterize_rejects_empty_duplicate_and_handles_substring_overlap():
    with pytest.raises(ModuleDistillError) as excinfo:
        parameterize_text("厚度3mm。", [("", "thickness_mm")])
    assert excinfo.value.code == "parameterize_invalid"
    with pytest.raises(ModuleDistillError):
        parameterize_text("厚度3mm。", [("3mm", "thickness_mm"), ("3mm", "other")])

    # 短串在前、长串在后：按长度倒序单次替换，长串优先，不被短串截断。
    result, used = parameterize_text(
        "材料规格按乙厂E400型号核对。",
        [("型号", "short_param"), ("乙厂E400型号", "long_param")],
    )
    assert result == "材料规格按{{long_param}}核对。"
    assert [u["param"] for u in used] == ["short_param", "long_param"]

    with pytest.raises(ModuleDistillError):
        make_parameter("thickness_mm", type="length", source="drawing", default_value=3)
    with pytest.raises(ModuleDistillError):
        make_parameter("thickness_mm", type="length", source="drawing", values=["三毫米"])
    with pytest.raises(ModuleDistillError):
        make_parameter("mode", type="enum", source="tender")
    enum_param = make_parameter("mode", type="enum", source="tender", values=["卷材", "涂料"])
    assert enum_param["values"] == ["卷材", "涂料"]


def test_family_preserved_vote_count_and_edited_requires_source():
    block = make_block_record(
        "b01", "edited",
        [
            {"source_id": "dst-aaaaaaaaaaaa", "family": "项目甲", "locator": {"paragraph": 1}},
            {"source_id": "dst-bbbbbbbbbbbb", "family": "项目甲", "locator": {"paragraph": 1}},
            {"source_id": "dst-cccccccccccc", "locator": {"paragraph": 2}},
        ],
        reason="编辑合并块",
    )
    assert block["sources"][0]["family"] == "项目甲"  # 集成面透传 family
    assert effective_vote_count(block["sources"]) == 2  # 同源两导出只计一票（集成路径）

    module = _module()
    module["blocks"].append(make_block_record("b03", "edited", [], reason="无来源编辑块"))
    assert any("必须有来源映射" in e for e in validate_module(module))


def test_write_workspace_duplicate_abs_path_and_whitelist(tmp_path):
    module = _module()
    texts = _reusable_texts()
    with pytest.raises(ModuleDistillError) as excinfo:
        write_module_workspace(
            [module, copy.deepcopy(module)], {"roof.waterproof": texts}, tmp_path / "dup"
        )
    assert excinfo.value.code == "duplicate_module_id"
    assert not (tmp_path / "dup").exists()

    pathed = _module()
    pathed["blocks"][0]["reason"] = "来源见 D:/private/history.docx"
    with pytest.raises(ModuleDistillError) as excinfo:
        write_module_workspace([pathed], {"roof.waterproof": texts}, tmp_path / "pathed")
    assert excinfo.value.code == "workspace_abs_path"
    assert not (tmp_path / "pathed").exists()

    extra = _module()
    extra["path"] = "D:/private/history.docx"
    assert any("不允许字段" in e for e in validate_module(extra))
    with pytest.raises(ModuleDistillError):
        write_module_workspace([extra], {"roof.waterproof": texts}, tmp_path / "extra")
    assert not (tmp_path / "extra").exists()


def test_body_marker_forgery_prefix_and_block_id_pattern():
    module = _module()
    with pytest.raises(ModuleDistillError) as excinfo:
        render_body_markdown(
            module,
            {"b01": "正文 <!-- tb:block b99 --> 伪造标记", "b02": "正文。"},
        )
    assert excinfo.value.code == "body_marker_forgery"
    with pytest.raises(ModuleDistillError) as excinfo:
        parse_body_markdown("首段未登记内容\n<!-- tb:block b01 -->\n正文。")
    assert excinfo.value.code == "body_prefix_content"
    with pytest.raises(ModuleDistillError) as excinfo:
        make_block_record("bad id!", "retained", ["dst-x"], reason="模式外块 id")
    assert excinfo.value.code == "block_id_invalid"

    bad = _module()
    bad["blocks"][0]["id"] = "bad id!"
    assert any("块 id 不合法" in e for e in validate_module(bad))


def test_escape_typst_additional_marks_enum_and_comment_lines():
    assert "\\^" in escape_typst_literal("置顶 ^ 符号与 ~ 波浪。")
    assert "\\~" in escape_typst_literal("置顶 ^ 符号与 ~ 波浪。")
    escaped = escape_typst_literal("// 注释行")
    assert escaped.startswith("\\/") and not escaped.startswith("//")
    assert escape_typst_literal("1. 第一条说明。") == r"1\. 第一条说明。"
    assert escape_typst_literal("2) 第二条说明。") == r"2\) 第二条说明。"
    assert escape_typst_literal("正文中的 // 行内注释样文本。") == r"正文中的 \/\/ 行内注释样文本。"
    assert escape_typst_literal("版本号 1.5 不转义。") == "版本号 1.5 不转义。"


def test_schema_whitelist_rejects_extra_fields():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    module = _module()
    extra_module = copy.deepcopy(module)
    extra_module["path"] = "D:/private/history.docx"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(extra_module, schema)
    extra_param = copy.deepcopy(module)
    extra_param["parameters"][0]["default_value"] = "旧值"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(extra_param, schema)
    # family 为来源白名单字段，校验应通过。
    family_module = copy.deepcopy(module)
    family_module["blocks"][0]["sources"][0]["family"] = "项目甲"
    jsonschema.validate(family_module, schema)
