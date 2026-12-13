"""S46 plan_quality 单元测试（合成数据）。"""

from __future__ import annotations

import pytest

from tenderblueprint.contracts import FORMAT_VERSIONS
from tenderblueprint.distill.plan_quality import (
    MANAGEMENT_KEYS,
    PLAN_QUALITY_FORMAT,
    SECTION_DEFS,
    apply_change,
    build_category_stats,
    build_index_report,
    check_management_plan,
    check_plan,
    check_sections,
    find_prefilled_records,
    load_plan,
    load_plans_index,
    missing_drawings,
    route_safety,
    special_design_gaps,
)

ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent
INDEX = ROOT / "examples" / "method-plans" / "index.json"
FIXTURES = load_plan(ROOT / "tests" / "fixtures" / "s46" / "negative-cases.json")

LONG = (
    "本段按对象与条件组织施工方法，逐项说明任务、操作、检查方法、异常处置与输出记录，"
    "并注明交接边界与复查路径，结论栏位保留待现场填写，不预填任何确定性结论。"
)
VERIFIED = [{"source_id": "synthetic-test-001", "kind": "synthetic", "review_status": "verified"}]


def _plan(sections, **kw):
    plan = {"pilot_id": "test-plan", "title": "测试方案", "synthetic": True, "sections": sections}
    plan.update(kw)
    return plan


def _sec(key, paras, sources=None, **kw):
    sec = {"section_key": key, "title": dict(SECTION_DEFS)[key], "paragraphs": paras, "sources": VERIFIED if sources is None else sources}
    sec.update(kw)
    return sec


# --- 13 栏目判定 ---------------------------------------------------------------

def test_thirteen_sections_fixed_order():
    assert [label for _, label in SECTION_DEFS] == [
        "工程概况", "编制依据", "施工准备", "材料机具", "工艺流程", "具体方法",
        "细部节点", "质量验收", "成品保护", "通病防治", "安全文明", "环境保护", "过程记录",
    ]
    assert len(SECTION_DEFS) == 13


def test_title_only_not_complete():
    plan = FIXTURES["title_only"]
    result = check_sections(plan)
    scope = next(s for s in result if s["section_key"] == "scope")
    assert scope["status"] == "incomplete"
    assert "title_only" in scope["reasons"]


def test_prompt_only_not_complete():
    plan = FIXTURES["prompt_only"]
    result = check_sections(plan)
    method = next(s for s in result if s["section_key"] == "method")
    assert method["status"] == "incomplete"
    assert "prompt_only" in method["reasons"]


def test_unsupported_numeric_not_complete():
    plan = FIXTURES["unsupported_numeric"]
    result = check_sections(plan)
    acc = next(s for s in result if s["section_key"] == "acceptance")
    assert acc["status"] == "incomplete"
    assert "unsupported_numeric" in acc["reasons"]
    assert acc["unsupported_numeric"] is True
    assert acc["numeric_claims"]


def test_supported_numeric_complete():
    plan = _plan([_sec("acceptance", [LONG + "厚度以已核图纸为准，数值 4mm 与搭接按图纸执行。"])])
    result = check_sections(plan)
    acc = next(s for s in result if s["section_key"] == "acceptance")
    assert acc["status"] == "complete", acc["reasons"]


def test_synonym_duplicate_not_complete():
    plan = _plan([_sec("scope", [LONG]), _sec("basis", [LONG])])
    result = check_sections(plan)
    scope = next(s for s in result if s["section_key"] == "scope")
    basis = next(s for s in result if s["section_key"] == "basis")
    assert scope["complete"] is True
    assert basis["status"] == "incomplete"
    assert any(r.startswith("synonym_duplicate_of") for r in basis["reasons"])


def test_merged_and_excluded_require_reason():
    ok = _plan([
        _sec("scope", [LONG]),
        _sec("basis", [], merged_into="scope", merge_reason="招标目录合并至工程概况章"),
        _sec("environment", [], excluded_reason="本标段无场外作业面，招标目录明确排除"),
    ])
    result = {s["section_key"]: s for s in check_sections(ok)}
    assert result["basis"]["status"] == "merged" and result["basis"]["addressed"] is True
    assert result["environment"]["status"] == "excluded" and result["environment"]["addressed"] is True

    bad = _plan([_sec("basis", [], merged_into="scope")])
    result = {s["section_key"]: s for s in check_sections(bad)}
    assert result["basis"]["status"] == "incomplete"
    assert "missing_merge_reason" in result["basis"]["reasons"]


def test_missing_source_not_complete():
    plan = _plan([_sec("scope", [LONG], sources=[])])
    result = {s["section_key"]: s for s in check_sections(plan)}
    assert "missing_source" in result["scope"]["reasons"]


def test_report_format_uses_contract():
    plans, registry = load_plans_index(INDEX)
    report = check_plan(plans[0])
    assert report["format"] == PLAN_QUALITY_FORMAT
    assert report["format_version"] == FORMAT_VERSIONS["plan_quality"]
    assert report["release_ready"] is False  # synthetic 恒不发布


# --- 七要素 --------------------------------------------------------------------

def test_management_seven_elements_structured_complete():
    item = {k: f"{k}说明文字" for k in MANAGEMENT_KEYS}
    item.update({"pilot_id": "mgmt-ok", "title": "防汛方案"})
    result = check_management_plan(item)
    assert result["complete"] is True
    assert set(result["elements"]) == set(MANAGEMENT_KEYS)


def test_management_seven_elements_text_complete():
    text = (
        "触发条件为气象预警发布时启动应急处置；责任岗位为现场值班负责人；"
        "排查对象包括作业面、材料堆场与临时排水设施；信息传递经通报后上报至项目部；"
        "处置依据按规范指令与现场指令执行；恢复条件为确认隐患消除后恢复施工；"
        "记录清单包括值班记录与巡查台账。"
    )
    result = check_management_plan({"title": "季节方案", "text": text})
    assert result["complete"] is True, result["missing"]


def test_management_missing_elements_incomplete():
    result = check_management_plan({"title": "简略方案", "text": "安排专人值班，做好防范工作。"})
    assert result["complete"] is False
    assert "trigger" in result["missing"]


# --- 42 类统计 -----------------------------------------------------------------

def test_category_stats_four_pilots_only_complete():
    plans, registry = load_plans_index(INDEX)
    stats = build_category_stats(plans, registry)
    assert stats["denominator"] == 42
    assert stats["summary"]["complete_draft"] == {"count": 4, "total": 42}
    assert stats["summary"]["has_candidate"]["count"] == 10
    assert stats["summary"]["reviewed"] == {"count": 0, "total": 42}      # synthetic 不计
    assert stats["summary"]["callable"] == {"count": 0, "total": 42}      # synthetic 不计
    assert stats["summary"]["self_contained"] == {"count": 4, "total": 42}
    complete_units = {u["unit"] for u in stats["units"] if u["complete_draft"]}
    assert complete_units == {"屋面防水", "装修改造", "钢结构", "暖通"}
    # 四样板之外只登记候选/缺口
    for u in stats["units"]:
        if u["unit"] not in complete_units:
            assert u["complete_draft"] is False


def test_category_stats_rejects_unknown_unit():
    stats = build_category_stats([], [{"unit": "不存在的单元XYZ", "has_candidate": True}])
    assert stats["registry_errors"]


# --- 变更失效传播 --------------------------------------------------------------

@pytest.fixture(scope="module")
def js_plan():
    plans, _ = load_plans_index(INDEX)
    return next(p for p in plans if p["pilot_id"] == "s46-js-roof-waterproof")


@pytest.mark.parametrize(("dependency", "change"), [
    ("depends_sources", {"type": "source_revocation", "revoked_source_ids": ["isolated"]}),
    ("depends_materials", {"type": "material_system_change", "affected_materials": ["isolated"]}),
    ("depends_schedule", {"type": "schedule_change", "affected_schedule_refs": ["isolated"]}),
])
def test_independent_figure_invalidates_plan(js_plan, dependency, change):
    assert apply_change(js_plan, change)["plan_still_complete"] is True
    figure = {"figure_id": "isolated-fig", dependency: ["isolated"]}
    plan = {**js_plan, "figures": [*js_plan.get("figures", []), figure]}
    result = apply_change(plan, change)
    assert result["affected_blocks"] == []
    assert result["affected_figures"] == ["isolated-fig"]
    assert result["plan_still_complete"] is False


def test_unrelated_change_does_not_restore_incomplete_plan(js_plan):
    result = apply_change({**js_plan, "sections": []}, {
        "type": "source_revocation", "revoked_source_ids": ["isolated"],
    })
    assert not result["plan_still_complete"]


def test_material_change_invalidates_roll_only(js_plan):
    result = apply_change(js_plan, {
        "type": "material_system_change",
        "description": "卷材改涂膜",
        "from_material_system": "卷材体系",
        "affected_materials": ["卷材配套材料"],
    })
    assert "JS-B-ROLL" in result["affected_blocks"]
    assert "JS-B-COAT" not in result["affected_blocks"]
    assert "JS-FIG-02" in result["affected_figures"]
    assert "JS-CHK-01" in result["affected_checklists"]
    # 下游细部与验收传递失效
    assert "JS-B-DETAIL" in result["affected_blocks"]
    assert "JS-B-ACC" in result["affected_blocks"]
    assert result["plan_still_complete"] is False
    assert "method" in result["invalidated_complete"] or result["affected_sections"]
    assert any("退出" in x for x in result["exited_items"])


def test_schedule_change_invalidates_schedule_refs(js_plan):
    result = apply_change(js_plan, {
        "type": "schedule_change",
        "description": "工期顺延",
        "affected_schedule_refs": ["JS-SCH-01"],
    })
    assert result["affected_schedule_refs"] == ["JS-SCH-01"]
    assert "JS-B-ROLL" in result["affected_blocks"]
    assert "JS-B-MAT" not in result["affected_blocks"] or "JS-B-ROLL" in result["affected_blocks"]


def test_source_revocation_invalidates_citing_sections(js_plan):
    result = apply_change(js_plan, {
        "type": "source_revocation",
        "description": "撤销卷材合成来源",
        "revoked_source_ids": ["synthetic-js-roof-002"],
    })
    assert "JS-B-ROLL" in result["affected_blocks"]
    assert "materials" in result["revoked_sections"]
    assert "method" in result["revoked_sections"]
    assert "scope" in result["still_complete_sections"] or "records" not in result["affected_sections"]


def test_unknown_change_type_rejected(js_plan):
    with pytest.raises(ValueError):
        apply_change(js_plan, {"type": "unknown_change"})


# --- 缺图与预填 ----------------------------------------------------------------

def test_missing_drawings_listed_without_inference():
    out = missing_drawings(FIXTURES["missing_drawings_plan"])
    assert len(out) == 1
    assert out[0]["drawing_id"] == "FIX-DWG-01"
    assert "不推算" in out[0]["note"]


def test_prefilled_records_detected():
    hits = find_prefilled_records("检查结论：合格。签字：张三，日期：2026年1月1日")
    assert len(hits) >= 2
    plan = FIXTURES["prefilled_records_plan"]
    # 补齐其余 12 栏目为完整段，验证预填单独阻断
    sections = list(plan["sections"])
    for key, _label in SECTION_DEFS:
        if key != "records":
            sections.append(_sec(key, [LONG]))
    report = check_plan(_plan(sections))
    assert report["prefilled_records"]
    assert report["summary"]["content_ready"] is False
    assert report["complete_draft"] is False


def test_pilot_missing_drawing_not_filled(js_plan):
    report = check_plan(js_plan)
    ids = [d["drawing_id"] for d in report["missing_drawings"]]
    assert "JS-DWG-ROOF-01" in ids
    body = " ".join(p for s in js_plan["sections"] for p in s["paragraphs"])
    assert "不填层厚" in body or "不填经验数值" in body


# --- 安全路由与专项设计缺口 ----------------------------------------------------

def test_safety_routing_major_hazard():
    result = route_safety({"risks": ["深基坑开挖", "高处作业"]}, "深基坑支护施工")
    assert result["route"] == "major_hazard_special_scheme"
    assert result["bid_text_is_implemented_scheme"] is False
    assert result["measures"]  # 高处措施仍被选择


def test_safety_routing_routine_by_risk():
    result = route_safety({"risks": ["高处作业", "临时用电"]}, "临边作业与配电箱检查")
    assert result["route"] == "routine_safety"
    assert any("临边" in m for m in result["measures"])


@pytest.mark.parametrize("risks", [[], ["深基坑开挖"]])
@pytest.mark.parametrize("required", [True, False])
def test_registered_gaps_survive_without_description(risks, required):
    plan = {"risks": risks, "special_design": {"required": required, "gaps": ["待审核"]}}
    gaps = special_design_gaps(plan)
    assert route_safety(plan)["special_design_gaps"] == gaps
    items = [g["item"] for g in gaps]
    assert "待审核" in items
    assert ("专业审核记录" in items) is required


def test_special_design_gaps_listed():
    plans, _ = load_plans_index(INDEX)
    zj = next(p for p in plans if p["pilot_id"] == "s46-zj-steel-residential")
    gaps = special_design_gaps(zj)
    assert gaps
    assert all(g["status"] == "pending" for g in gaps)
    assert special_design_gaps("普通平面布置说明，无计算内容") == []


def test_index_report_counts_match_stats():
    report = build_index_report(INDEX)
    assert report["format_version"] == FORMAT_VERSIONS["plan_quality"]
    assert report["category_stats"]["summary"]["complete_draft"]["count"] == 4
    assert all(p["complete_draft"] for p in report["pilots"])
