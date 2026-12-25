"""P1 统一输出真值、来源与失效门禁回归（数据契约/软件门禁，不是工程验算）。"""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET

import pytest

from tenderblueprint.engineering.calc import registry as calc_registry
from tenderblueprint.engineering.calc.base import (
    CalcResult, CheckItem, EngineeringCalcError, canonical_status,
)
from tenderblueprint.engineering.calc.drawings import (
    _canonical_hash, build_drawing_spec, render_drawing_svg,
)
from tenderblueprint.engineering.calc.registry import run_calculation, run_calculation_batch
from tenderblueprint.engineering.calc.report import _fmt, _verdict, render_calc_markdown, render_calc_typst
from tenderblueprint.schema import validate_document


def _good_payload():
    return {
        "calc_id": "safety.demo", "discipline": "safety", "title": "t",
        "standard_refs": ["GB 55023-2022"], "assumptions": ["synthetic"],
        "params": {"x": 1}, "results": {},
        "checks": [{"name": "a", "actual": 1.0, "limit": 2.0, "unit": "kN", "utilization": 0.5, "passed": True}],
        "passed": True,
    }


def _good_result(**kw):
    args = dict(calc_id="safety.demo", discipline="safety", title="t",
                standard_refs=["GB 55023-2022"], assumptions=["synthetic"],
                params={"x": 1}, results={"v": 1.0},
                checks=[CheckItem("a", 1.0, 2.0, "kN", 0.5, True)])
    args.update(kw)
    return CalcResult(**args)


def test_report_false_green_three_repros_and_nested_nonfinite():
    base = _good_payload()
    cases = [
        {**base, "passed": "false"},
        {**base, "checks": [{**base["checks"][0], "passed": False}]},
        {**base, "results": {"blocked_reasons": "not verified"}},
    ]
    for d in cases:
        st = canonical_status(d)
        assert st["status"] == "invalid"
        assert _verdict(d)[0] != "screening_pass"
        for fn in (render_calc_markdown, render_calc_typst):
            text = fn(d)
            assert "非法" in text and "筛查判定：仅筛查" not in text
            assert "结论：已列校核项满足" not in text and "invalid" in text
    nested = _fmt({"x": [float("nan"), float("inf"), float("-inf")]})
    assert "NaN（非有限/失效，待核）" in nested and "∞（非有限/失效，待核）" in nested
    assert "NaN," not in nested and "Infinity" not in nested
    for fn in (render_calc_markdown, render_calc_typst):
        assert "非有限/失效" in fn({**base, "results": {"v": float("nan")}})


def test_valid_screening_pass_positive_control_and_consistent_outputs():
    d = _good_payload()
    st = canonical_status(d)
    assert st["status"] == "screening_pass" and st["passed"] is True
    md, typ = render_calc_markdown(d), render_calc_typst(d)
    assert "仅筛查" in md and "仅筛查" in typ and "screening_pass" in md and "screening\\_pass" in typ
    assert validate_document(d, "engineering_calc_result") == []
    r = _good_result().to_dict()
    assert r["passed"] is True and r["results"]["output_status"] == "screening_pass"
    assert validate_document(r, "engineering_calc_result") == []


def test_pending_blocked_invalid_empty_checks_and_override_rejected():
    r = _good_result(results={"pending_items": ["phi_table_pending"]}).to_dict()
    assert r["passed"] is False and r["results"]["output_status"] == "pending"
    assert _verdict(r)[0] == "pending" and "待核" in render_calc_markdown(r)
    b = _good_result(results={"blocked_reasons": ["unverified model"]}).to_dict()
    assert b["passed"] is False and b["results"]["output_status"] == "blocked"
    assert "未验证/阻断" in render_calc_typst(b)
    # 空检查不得声称通过；无检查且 passed=False 为 fail 而非伪绿
    empty = _good_payload(); empty["checks"] = []
    assert canonical_status(empty)["status"] == "invalid"
    empty_false = {**empty, "passed": False}
    assert canonical_status(empty_false)["status"] == "fail"
    # 调用方不得通过 results 覆盖阻断/终态；嵌套非有限 fail-closed
    override = _good_result(results={"final_conclusion_allowed": True, "review_status": "approved",
                                     "delivery_status": "final", "blocked_reasons": ["x"]})
    assert override.passed is False
    od = override.to_dict()
    assert od["passed"] is False and od["results"]["final_conclusion_allowed"] is False
    assert od["results"]["review_status"] == "blocked_unverified_model"
    for bad_val in (float("nan"), float("inf")):
        with pytest.raises(EngineeringCalcError) as ei:
            _good_result(results={"nested": [{"x": bad_val}]}).to_dict()
        assert ei.value.code == "non_finite_result"
        with pytest.raises(EngineeringCalcError) as ei2:
            _good_result(params={"nested": {"x": bad_val}}).to_dict()
        assert ei2.value.code == "non_finite_result"


def test_schema_semantic_and_schema_constraints():
    base = _good_payload()
    assert validate_document(base, "engineering_calc_result") == []
    wrong_type = {**base, "passed": "false"}
    assert any("semantic" in e or "boolean" in e for e in validate_document(wrong_type, "engineering_calc_result"))
    contra = {**base, "checks": [{**base["checks"][0], "passed": False}]}
    assert any("top_passed_true_while_check_failed" in e for e in validate_document(contra, "engineering_calc_result"))
    note_pass = {**base, "checks": [{**base["checks"][0], "note": "不可计算"}]}
    assert validate_document(note_pass, "engineering_calc_result")
    dup = {**base, "checks": [base["checks"][0], dict(base["checks"][0])]}
    assert any("duplicate_check_names" in e for e in validate_document(dup, "engineering_calc_result"))
    empty_title = {**base, "title": ""}
    assert validate_document(empty_title, "engineering_calc_result")
    # blocked 合法结果仍通过 Schema（阻断不是结构错误）
    blocked = run_calculation("safety.gravity_retaining", {
        "wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
        "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
        "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300,
    }).to_dict()
    assert validate_document(blocked, "engineering_calc_result") == []


def test_cli_single_and_batch_status_and_error_path(tmp_path, capsys):
    from tenderblueprint.cli import main
    # pass path (positive control)
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
                                "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}), encoding="utf-8")
    rc = main(["calc", "--id", "safety.slope_stability", "--input", str(good), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["passed"] is True and out["results"]["output_status"] == "screening_pass"
    # pending path -> nonzero + JSON valid no NaN
    pend = tmp_path / "pend.json"
    pend.write_text(json.dumps({"excavation_depth_m": 6, "embed_depth_m": 2, "gamma_bearing_kN_m3": 18,
                                "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 20}), encoding="utf-8")
    rc2 = main(["calc", "--id", "safety.pit_ground_pit_heave", "--input", str(pend), "--json"])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 1 and out2["passed"] is False and out2["results"]["output_status"] == "pending"
    # blocked path text
    blocked = tmp_path / "blocked.json"
    blocked.write_text(json.dumps({"wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
                                   "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
                                   "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300}), encoding="utf-8")
    rc3 = main(["calc", "--id", "safety.gravity_retaining", "--input", str(blocked)])
    txt = capsys.readouterr().out
    assert rc3 == 1 and "未验证/阻断" in txt and "禁止对外输出通过" in txt
    # batch mixed pass/blocked -> exit 1, JSON valid
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps([
        {"calc_id": "safety.slope_stability", "params": {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18, "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}},
        {"calc_id": "safety.gravity_retaining", "params": {"wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2, "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5, "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300}},
    ]), encoding="utf-8")
    rc4 = main(["calc", "--batch", str(batch), "--json"])
    bout = json.loads(capsys.readouterr().out)
    assert rc4 == 1 and bout["results"][0]["passed"] is True and bout["results"][1]["passed"] is False
    # 非法 JSON 图几何保留具体错误码
    rc5 = main(["calc", "--id", "safety.slope_stability", "--input", str(good), "--drawing-type", "pit_section",
                "--drawing-geometry", str(batch), "--json"])
    eout = json.loads(capsys.readouterr().out)
    assert rc5 == 1 and eout["code"] == "drawing_geometry_invalid"
    # 非法 png scale
    rc6 = main(["calc", "--id", "safety.slope_stability", "--input", str(good), "--drawing-type", "pit_section",
                "--out-png", str(tmp_path / "x.png"), "--png-scale", "nan", "--json"])
    eout2 = json.loads(capsys.readouterr().out)
    assert rc6 == 1 and eout2["code"] == "invalid_param"


def test_registry_contract_strictness_and_mutability():
    rows = calc_registry.list_calculators()
    assert len(rows) == 168 and len({r["calc_id"] for r in rows}) == 168
    # 返回副本：改返回值不得污染全局注册表
    row = next(r for r in rows if r["calc_id"] == "safety.scaffold_fastener")
    row["required_params"].append("HACK"); row["gb_codes"].append("HACK")
    row2 = calc_registry.get_calculator("safety.scaffold_fastener")
    assert "HACK" not in row2["required_params"] and "HACK" not in row2["gb_codes"]
    with pytest.raises(EngineeringCalcError) as ei:
        calc_registry._reg("safety.scaffold_fastener", "safety", ["WD-04"], ["REF"], "dup", ["x"], lambda p: None)
    assert ei.value.code == "duplicate_calc_id"
    with pytest.raises(EngineeringCalcError) as ei2:
        calc_registry._entry("x.y", "safety", ["WD"], ["REF"], "t", "height_m", lambda p: None)
    assert ei2.value.code == "invalid_registration"
    with pytest.raises(EngineeringCalcError) as ei3:
        calc_registry.run_calculation(["not", "hashable"], {})
    assert ei3.value.code == "invalid_calc_id"
    with pytest.raises(EngineeringCalcError) as ei4:
        run_calculation_batch({"calc_id": "x"})
    assert ei4.value.code == "invalid_batch"
    out = run_calculation_batch([{"calc_id": "safety.slope_stability", "params": []},
                                 {"calc_id": "safety.slope_stability", "params": {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18, "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}}])
    assert out[0]["ok"] is False and out[0]["code"] == "invalid_params"
    assert out[1]["passed"] is True
    # 输入嵌套结构浅拷贝已被 run_calculation 深拷贝隔离
    src = {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
           "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}
    run_calculation("safety.slope_stability", src)
    assert src == {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
                   "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}


def _contract_params():
    return {
        "soil_layers": [{"thickness_m": 5, "unit_weight_kN_m3": 18}],
        "soil_source": "synthetic", "soil_verified": True,
        "groundwater_depth_m": 3, "groundwater_source": "synthetic", "groundwater_verified": True,
        "surcharge_kPa": 10, "surcharge_source": "synthetic", "surcharge_verified": True,
        "adjacent_conditions": ["building"], "adjacent_source": "synthetic", "adjacent_verified": True,
        "redline_clearance_m": 5, "redline_source": "synthetic", "redline_verified": True,
        "construction_stages": [{"name": "s1", "excavation_depth_m": 5, "support_state": "none", "water_state": "dry"}],
    }


def _real_call_slope(params=None):
    p = params or {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
                   "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}
    r = run_calculation("safety.slope_stability", p).to_dict()
    return {"calc_id": "safety.slope_stability", "params": dict(p), "results": dict(r["results"]),
            "checks": [dict(c) for c in r["checks"]], "passed": r["passed"]}


def test_pit_integration_source_and_extra_stage_gates():
    p = _contract_params()
    ok = run_calculation("safety.pit_integration_contract", p).to_dict()
    assert ok["passed"] is True and ok["results"]["contract_ready"] is True
    # 缺 redline_verified / 空来源 -> 待核，不得 contract_ready
    p2 = _contract_params(); p2.pop("redline_verified"); p2["soil_source"] = ""
    r2 = run_calculation("safety.pit_integration_contract", p2).to_dict()
    assert r2["passed"] is False and r2["results"]["contract_ready"] is False
    assert r2["results"]["output_status"] == "pending"
    assert any("红线" in x for x in r2["results"].get("pending_items", []))
    # 非字符串来源/顶层深度矛盾显式拒绝
    with pytest.raises(EngineeringCalcError) as ei:
        run_calculation("safety.pit_integration_contract", {**_contract_params(), "soil_source": 123})
    assert ei.value.code == "invalid_param"
    with pytest.raises(EngineeringCalcError) as ei2:
        run_calculation("safety.pit_integration_contract", {**_contract_params(), "excavation_depth_m": 9})
    assert ei2.value.code == "param_conflict"
    # 额外未经验证工况必须进 pending 且方案不可行
    q = {"required_stages": ["s1"],
         "contract_params": _contract_params(),
         "schemes": [{"scheme_id": "X", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                      "stage_calls": {"s1": _real_call_slope(), "extra_unverified": _real_call_slope()}}]}
    rs = run_calculation("safety.pit_integration_sieving", q)
    assert rs.results["feasible_scheme_ids"] == []
    row = rs.results["scheme_rows"][0]
    assert any("额外" in x for x in row["reject_reasons"])
    assert any("额外" in x for x in rs.results["scheme_rows"][0]["unverified_records"])
    # 畸形 pending 标志/嵌套 bool-int 类型混淆 fail-closed
    from tenderblueprint.engineering.calc.pit_integration import _claim_pending, _result_signature_matches
    assert _claim_pending({"results": {"pending_items": "待核"}})
    assert _claim_pending({"results": {"width_ratio_pending": 1}})
    actual = run_calculation("safety.slope_stability", {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18, "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}).to_dict()
    claimed = json.loads(json.dumps(actual)); claimed["results"]["x"] = [True]
    actual2 = json.loads(json.dumps(actual)); actual2["results"]["x"] = [1]
    assert _result_signature_matches(claimed, actual2) is False


def test_drawing_labels_status_and_strict_geometry():
    p = {"height_m": 8, "step_m": 1.8, "longitudinal_spacing_m": 1.2, "transverse_spacing_m": 0.9,
         "tube_spec": "P48.3x3.6", "vertical_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3,
         "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "foundation_capacity_kPa": 300}
    r = run_calculation("safety.scaffold_fastener", p)
    geom = {"spans_longitudinal": 3, "spans_transverse": 2}
    spec = build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_plan", result=r, geometry=geom)
    svg = render_drawing_svg(spec, r)
    ET.fromstring(svg)
    assert "纵距 la=1.2m" in svg and "横距 lb=0.9m" in svg
    assert "横距 lb=1.2m" not in svg and "纵距 la=0.9m" not in svg
    assert spec["layout_issues"] == []
    # 零/负/非有限几何尺寸与未知/篡改 calc_id 拒绝
    for bad_geom in ({"pit_length_m": 0}, {"pit_length_m": -3}, {"pit_length_m": float("nan")}, {"pit_length_m": float("inf")}):
        with pytest.raises(ValueError, match="invalid_drawing_geometry"):
            build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_plan", result=r, geometry=bad_geom)
    with pytest.raises(ValueError, match="不一致"):
        render_drawing_svg({**spec, "calc_id": "safety.other"}, r)
    with pytest.raises(ValueError, match="non_finite"):
        _canonical_hash({"x": float("nan")})
    # 阻断状态从 result 同步，旧/手工 spec 的 _delivery_blocked=False 不得洗白
    gp = {"wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
          "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
          "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300}
    gr = run_calculation("safety.gravity_retaining", gp)
    gs = build_drawing_spec("safety.gravity_retaining", gp, "pit_section", result=gr)
    gs["_delivery_blocked"] = False
    gsvg = render_drawing_svg(gs, gr)
    assert "未验证/阻断" in gsvg
    # 无结果时不得显示为已通过
    ns = build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_plan", result=r, geometry=geom)
    usvg = render_drawing_svg(ns, None)
    assert "未绑定计算结果" in usvg and "仅筛查" not in usvg


def test_safety_report_fixes_input_and_false_green_gates():
    # 危大分类器：空输入/跨类别输入不得静默 non_hazardous；暗挖无 flag 仍超危大
    with pytest.raises(EngineeringCalcError) as ei:
        run_calculation("safety.hazardous_classifier", {"category": "excavation"})
    assert ei.value.code == "missing_param"
    with pytest.raises(EngineeringCalcError) as ei2:
        run_calculation("safety.hazardous_classifier", {"category": "excavation", "formwork_height_m": 10})
    assert ei2.value.code == "param_conflict"
    rt = run_calculation("safety.hazardous_classifier", {"category": "tunnel"})
    assert rt.results["verdict"] == "super_hazardous" and rt.passed is True
    # 碗扣：缺 node_shear 不再输出 0<=cap 的假通过项
    rb = run_calculation("safety.scaffold_bowl", {"tube_spec": "P48.3x3.6", "is_support_frame": True,
        "step_m": 1.5, "longitudinal_spacing_m": 0.9, "transverse_spacing_m": 0.9,
        "horizontal_load_kN_per_m2": 0.5, "axial_load_kN": 30, "foundation_capacity_kPa": 200})
    assert not any("碗扣节点抗剪" in c.name for c in rb.checks)
    # 爬架：厂家资料/剪力缺项时 final_conclusion_allowed 恒 False
    rc = run_calculation("safety.climbing_scaffold", {"section_spec": "I20a", "span_m": 1.5,
        "chord_load_kN": 100, "single_station_load_kN": 100, "rated_capacity_kN": 300,
        "through_bolt_spec": "M20", "wall_bolt_load_kN": 30, "impact_load_kN": 60,
        "fall_arrest_rated_kN": 100, "concrete_grade": "C30", "manufacturer_data_verified": True})
    assert rc.results["final_conclusion_allowed"] is False and rc.passed is False
    # 模板木方非有限规格不得流入计算
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.formwork_beam", {"pouring_speed_m_h": 1, "temperature_C": 20,
            "beam_width_m": 0.3, "beam_height_m": 0.8, "small_beam_spacing_m": 0.2,
            "small_beam_spec": "nanx100", "tie_spec": "M12", "tie_spacing_m": 0.6,
            "support_height_m": 3, "axial_post_load_kN": 10, "post_spec": "P48.3x3.6"})
    # 塔吊桩基缺省能力/材料 -> 待核不通过
    rp = run_calculation("safety.tower_crane_pile", {"pile_count": 4, "pile_spacing_m": 3.0,
        "cap_length_m": 6, "cap_width_m": 6, "cap_thickness_mm": 1200, "vertical_load_kN": 3000,
        "moment_kNm": 2000, "single_pile_comp_kN": 2000, "single_pile_uplift_kN": 500,
        "shear_capacity_kN": 2500})
    assert rp.passed is False and "concrete_grade_default_C30" in rp.results["pending_items"]
    # 基坑：重力墙全脱开不得输出负 pmax；承压水 Gs<=1 / 集水井 hmax>hs 拒绝
    with pytest.raises(EngineeringCalcError) as ei3:
        run_calculation("safety.pit_ground_gravity_stability", {"wall_height_m": 4, "wall_top_width_m": 1.0,
            "wall_bottom_width_m": 1.2, "wall_unit_weight_kN_m3": 24, "layers": [{"thickness_m": 6,
            "unit_weight_kN_m3": 18, "cohesion_kPa": 5, "friction_deg": 20}], "surcharge_kPa": 200,
            "water_depth_m": 99})
    assert ei3.value.code in ("eccentricity_out_of_contact", "param_out_of_range", "unknown_param")
    with pytest.raises(EngineeringCalcError) as ei4:
        run_calculation("safety.pit_water_curtain_seepage", {"head_diff_m": 4, "curtain_permeability_m_d": 0.001,
            "curtain_thickness_m": 0.8, "curtain_embedment_m": 10, "solids_specific_gravity": 0.9,
            "void_ratio": 0.7, "allowable_leakage_m3_d_m": 0.01})
    assert ei4.value.code == "param_out_of_range"
