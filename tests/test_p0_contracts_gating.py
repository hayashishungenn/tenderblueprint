"""P0 量纲/输入契约与失效门禁回归（2026-12-24 Helium 019 复核）。

覆盖：tie_kN 量纲一致、重力式挡墙 P0-1 fail-closed、塔吊 inf/脱开、等级/布尔/NaN/Inf
非法输入统一 EngineeringCalcError、风系数、轴向力标准值、Q355 连墙件稳定、legacy/standard
混用注记、嵌固段弯矩力臂阻断、升降机附加荷载顺序、爬架单栓承压、木方乘号、土钉有效锚固段、
材料查表错误封装、报告非有限与阻断/转义输出、CLI 阻断退出码、死参数拒绝。
"""
from __future__ import annotations

import copy
import math
import xml.etree.ElementTree as ET

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError, check_ge, phi_stability
from tenderblueprint.engineering.calc.registry import run_calculation
from tenderblueprint.engineering.calc.report import render_calc_markdown, render_calc_typst
from tenderblueprint.engineering.materials import get_section
from tenderblueprint.schema import validate_document


def _fastener_std(**kw):
    p = {
        "height_m": 18, "step_m": 1.8, "longitudinal_spacing_m": 1.5,
        "transverse_spacing_m": 1.0, "tube_spec": "P48.3x3.6",
        "vertical_load_kN_per_m2": 2.5, "wind_pressure_kPa": 0.3,
        "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "tie_horizontal_spacing_m": 2.0,
        "foundation_capacity_kPa": 300, "standard_mode": True, "operate_layers": 1,
        "usage": "other_structure", "wind_height_factor": 1.0, "wind_shape_factor": 1.3,
    }
    p.update(kw)
    return p


def test_p0_2_tie_kN_same_quantity_as_check_and_report():
    r = run_calculation("safety.scaffold_fastener", {
        "height_m": 8, "step_m": 1.8, "longitudinal_spacing_m": 1.5,
        "transverse_spacing_m": 1.0, "tube_spec": "P48.3x3.6",
        "vertical_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3,
        "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "foundation_capacity_kPa": 300,
    })
    chk = next(c for c in r.checks if c.name == "连墙件轴力Nlw+3(kN)")
    assert r.results["tie_kN"] == pytest.approx(chk.actual, rel=0, abs=0)
    assert r.results["tie_kN"] == pytest.approx(5.43, rel=1e-3)  # kN，不是 0.00543
    md = render_calc_markdown(r)
    typ = render_calc_typst(r)
    assert "tie_kN" in md and "连墙件轴力Nlw+3(kN)" in md
    assert "5.43" in md and "0.00543" not in md
    assert "5.43" in typ and "0.00543" not in typ


def test_p0_1_gravity_retaining_is_blocked_and_no_999():
    p = {"wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
         "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
         "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300}
    r = run_calculation("safety.gravity_retaining", p)
    # 数值保留（只作待核试算），但状态不得为通过
    assert r.results["Ka"] == pytest.approx(0.490291, rel=1e-3, abs=1e-3)
    assert r.results["Kov"] == pytest.approx(2.415805, rel=1e-3, abs=1e-3)
    assert r.results["pmax_kPa"] == pytest.approx(177.159053, rel=1e-3, abs=1e-3)
    assert r.passed is False
    assert any("P0-1" in x for x in r.blocked_reasons)
    d = r.to_dict()
    assert d["passed"] is False
    assert d["results"]["delivery_status"] == "blocked_unverified_model"
    assert d["results"]["construction_use_allowed"] is False
    assert "999" not in str(d["results"].get("pmax_kPa"))
    assert validate_document(d, "engineering_calc_result") == []
    md = render_calc_markdown(r)
    typ = render_calc_typst(r)
    assert "未验证/阻断" in md and "P0-1" in md
    assert "未验证/阻断" in typ and "P0-1" in typ
    assert "合格" not in md.replace("不得引用为合格结论", "")
    # Ea=0 / e>=B/2 边界不得输出 999 或 inf
    with pytest.raises(EngineeringCalcError) as ei:
        run_calculation("safety.gravity_retaining", {**p, "cohesion_kPa": 100, "surcharge_kPa": 0})
    assert ei.value.code == "unverified_model_boundary"
    with pytest.raises(EngineeringCalcError) as ei2:
        run_calculation("safety.gravity_retaining", {
            "wall_height_m": 6, "wall_top_width_m": 0.5, "wall_bottom_width_m": 1.0,
            "soil_unit_weight_kN_m3": 20, "friction_deg": 35, "cohesion_kPa": 0,
            "base_friction": 0.3, "foundation_capacity_kPa": 100,
        })
    assert ei2.value.code == "unverified_model_boundary"


def test_p1_1_tower_crane_foundation_fail_closed_not_inf():
    p = {"foundation_length_m": 5, "foundation_width_m": 5, "foundation_depth_m": 1,
         "vertical_load_kN": 400, "moment_kNm": 3000, "soil_capacity_kPa": 150}
    with pytest.raises(EngineeringCalcError) as ei:
        run_calculation("safety.tower_crane_foundation", p)
    assert ei.value.code == "eccentricity_out_of_contact"
    # 报告层对输入的非有限数不崩溃，输出显式失效文本而非有限哨兵
    r = run_calculation("safety.tower_crane_foundation", {**p, "moment_kNm": 200})
    d = r.to_dict()
    d["checks"][0]["actual"] = float("inf")
    assert "∞（非有限/失效，待核）" in render_calc_markdown(d)
    assert "∞（非有限/失效，待核）" in render_calc_typst(d)
    d["checks"][0]["actual"] = float("-inf")
    assert "-∞（非有限/失效，待核）" in render_calc_markdown(d)
    d["checks"][0]["actual"] = float("nan")
    assert "NaN（非有限/失效，待核）" in render_calc_markdown(d)


def _bad_levels(cid, params, name):
    for bad in (float("nan"), float("inf"), float("-inf"), True, "2", 2.5, 4):
        p = copy.deepcopy(params)
        p[name] = bad
        with pytest.raises(EngineeringCalcError) as ei:
            run_calculation(cid, p)
        assert ei.value.code in {"non_finite_param", "invalid_param", "param_not_integer", "param_out_of_range"}, (cid, bad, ei.value.code)


def test_p1_2_levels_reject_bool_nan_inf_noninteger_out_of_range():
    _bad_levels("safety.cantilever_pile", {
        "excavation_depth_m": 5, "embed_depth_m": 6, "soil_unit_weight_kN_m3": 18,
        "friction_deg": 22, "cohesion_kPa": 10, "pile_diameter_mm": 800,
        "pile_spacing_m": 1.0, "steel_area_mm2": 2000,
    }, "safety_level")
    _bad_levels("safety.soil_nail_wall", {
        "excavation_depth_m": 5, "soil_unit_weight_kN_m3": 18, "friction_deg": 25,
        "cohesion_kPa": 18, "nail_length_m": 7, "nail_diameter_mm": 110,
        "nail_spacing_h_m": 1.5, "nail_spacing_v_m": 1.5, "nail_bar_diameter_mm": 20,
        "nail_tensile_design_kN": 80, "nail_axial_force_kN": 15, "shotcrete_thickness_mm": 100,
    }, "nail_level")
    _bad_levels("safety.slope_stability", {
        "slope_height_m": 6, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
        "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10,
    }, "pit_level")
    _bad_levels("safety.pit_support_embedment", {
        "excavation_depth_m": 5, "embed_depth_m": 2,
        "soil_layers": [{"thickness_m": 10, "unit_weight_kN_m3": 18, "friction_deg": 25, "cohesion_kPa": 10}],
        "water_mode": "dry", "pit_water_mode": "dewatered_below_pit_bottom",
    }, "safety_level")
    _bad_levels("safety.pit_ground_pit_heave", {
        "excavation_depth_m": 6, "embed_depth_m": 2, "gamma_bearing_kN_m3": 18,
        "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 20,
    }, "safety_level")


def _disklock_std(**kw):
    p = {
        "height_m": 6, "step_m": 1.5, "tube_spec": "P60.3x3.2", "axial_load_kN": 25,
        "wind_pressure_kPa": 0.3, "leveling_jack_capacity_kN": 100, "width_m": 3.0,
        "standard_mode": True, "longitudinal_spacing_m": 1.5, "top_step_m": 1.5,
        "top_overhang_m": 0.3, "grade": "Q355", "jack_type": "standard", "node_shear_kN": 10,
        "base_area_m2": 0.15, "foundation_capacity_kPa": 200, "dead_load_kN": 18,
        "live_load_kN": 7, "wind_height_factor": 1.0, "wind_shape_factor": 1.3,
        "jack_extension_mm": 200,
    }
    p.update(kw)
    return p


def _portal_std(**kw):
    p = {
        "tube_spec": "P48.3x3.6", "frame_height_m": 1.7, "step_m": 1.9,
        "longitudinal_spacing_m": 1.8, "transverse_spacing_m": 1.2, "height_m": 10,
        "level_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3, "foundation_capacity_kPa": 200,
        "standard_mode": True, "frame_equivalent_i_mm": 20.5, "frame_equivalent_A_mm2": 1012,
        "frame_equivalent_W_mm3": 11000, "frame_type": "MF1219", "tie_layout": "two_step_three_span",
        "tie_horizontal_spacing_m": 2.0, "tie_spacing_m": 3.8, "wind_height_factor": 1.0,
        "wind_shape_factor": 1.3, "grade": "Q235", "frame_span_m": 1.2, "base_area_m2": 0.15,
    }
    p.update(kw)
    return p


def _bowl_std(**kw):
    p = {
        "tube_spec": "P48.3x3.6", "grade": "Q235B", "steel_grade": "Q235",
        "is_support_frame": True, "step_m": 1.5, "longitudinal_spacing_m": 0.9,
        "transverse_spacing_m": 0.9, "horizontal_load_kN_per_m2": 0.5, "axial_load_kN": 15,
        "dead_load_kN": 8, "live_load_kN": 2, "height_m": 12, "top_overhang_m": 0.2,
        "node_shear_kN": 4, "foundation_capacity_kPa": 200, "base_area_m2": 0.15,
        "standard_mode": True, "wind_pressure_kPa": 0.3, "wind_height_factor": 1.0,
        "wind_shape_factor": 1.3,
    }
    p.update(kw)
    return p


def test_p1_3_axial_load_standard_validation_and_dead_param_removed():
    for bad in (-1, "x", True, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(EngineeringCalcError) as ei:
            run_calculation("safety.scaffold_disklock", _disklock_std(axial_load_standard_kN=bad))
        assert ei.value.code in {"param_negative", "invalid_param", "non_finite_param"}
    p_axial = {k: v for k, v in _disklock_std().items() if k not in ("dead_load_kN", "live_load_kN")}
    p_axial["axial_load_standard_kN"] = 5
    ok = run_calculation("safety.scaffold_disklock", p_axial)
    assert ok.results["Nk_std_kN"] == pytest.approx(5.0)
    # 碗扣死参数已从允许集移除：显式拒绝而不是静默忽略/崩溃
    for bad in (-1, "x", True, float("nan"), float("inf")):
        with pytest.raises(EngineeringCalcError):
            run_calculation("safety.scaffold_bowl", _bowl_std(axial_load_standard_kN=bad))


def test_p1_4_wind_factor_validation():
    for cid, base in (
        ("safety.scaffold_disklock", _disklock_std()),
        ("safety.scaffold_bowl", _bowl_std()),
        ("safety.scaffold_portal", _portal_std()),
    ):
        for key, val in (("wind_height_factor", 0), ("wind_height_factor", -1),
                         ("wind_height_factor", float("nan")), ("wind_height_factor", float("inf")),
                         ("wind_shape_factor", 0), ("wind_shape_factor", -1),
                         ("wind_shape_factor", float("nan")), ("wind_shape_factor", float("inf")),
                         ("wind_height_factor", True)):
            p = dict(base); p[key] = val
            with pytest.raises(EngineeringCalcError):
                run_calculation(cid, p)
    for val in (-0.3, float("nan"), float("inf"), True):
        p = _bowl_std(wind_pressure_kPa=val)
        with pytest.raises(EngineeringCalcError):
            run_calculation("safety.scaffold_bowl", p)


def test_p1_5_tie_stability_uses_member_steel_grade():
    for cid, params, fy in (
        ("safety.scaffold_fastener", _fastener_std(steel_grade="Q355"), 355.0),
        ("safety.scaffold_fastener", _fastener_std(steel_grade="Q235"), 235.0),
        ("safety.scaffold_portal", _portal_std(grade="Q355"), 355.0),
        ("safety.scaffold_portal", _portal_std(grade="Q235"), 235.0),
    ):
        r = run_calculation(cid, params)
        tie_sec = get_section("P48.3x3.6")
        lam_tie = 1000.0 / (tie_sec["ix_cm"] * 10.0)
        A_tie = tie_sec["A_cm2"] * 100.0
        if cid.endswith("fastener"):
            Nl = r.results["Nl_std_kN"] * 1000.0
        else:
            Nl = r.results["Nl_std_kN"] * 1000.0
        expected = Nl / (phi_stability(lam_tie, fy) * A_tie)
        assert r.results["sigma_tie_stab_MPa"] == pytest.approx(expected, rel=1e-6), (cid, fy)
    # Q355 的稳定应力必须高于 Q235（fy 更高时 phi 更低，对 Q355 更不利）
    r355 = run_calculation("safety.scaffold_fastener", _fastener_std(steel_grade="Q355"))
    r235 = run_calculation("safety.scaffold_fastener", _fastener_std(steel_grade="Q235"))
    assert r355.results["phi_standard"] < 1.0 and r235.results["phi_standard"] < 1.0


def test_p1_6_legacy_checks_not_cleared_and_note_recorded():
    r = run_calculation("safety.scaffold_fastener", _fastener_std())
    names = [c.name for c in r.checks]
    assert "连墙件轴力Nlw+3(kN)" in names  # legacy 校核仍在，未被静默清空
    assert "立杆稳定-组合风(JGJ130 5.2.6-2)" in names
    assert any("legacy_checks_present_in_standard_mode" in x for x in r.results.get("review_notes", []))
    for cid, params in (
        ("safety.scaffold_disklock", _disklock_std()),
        ("safety.scaffold_bowl", _bowl_std()),
        ("safety.scaffold_portal", _portal_std()),
    ):
        r2 = run_calculation(cid, params)
        assert any("legacy_checks_present_in_standard_mode" in x for x in r2.results.get("review_notes", []))


def test_p1_7_cantilever_pile_blocked_numeric_preserved():
    r = run_calculation("safety.cantilever_pile", {
        "excavation_depth_m": 5, "embed_depth_m": 6, "soil_unit_weight_kN_m3": 18,
        "friction_deg": 22, "cohesion_kPa": 10, "pile_diameter_mm": 800,
        "pile_spacing_m": 1.0, "steel_area_mm2": 2000,
    })
    assert r.passed is False
    assert any("P1-7" in x for x in r.blocked_reasons)
    assert r.results["Kov"] == pytest.approx(1.488673, rel=1e-3, abs=1e-3)
    assert r.results["Kb"] == pytest.approx(11.261218, rel=1e-3, abs=1e-3)
    assert r.results["Mmax_kNm_m"] > 0
    md = render_calc_markdown(r)
    assert "未验证/阻断" in md and "P1-7" in md


def test_p1_8_hoist_foundation_foundation_load_affects_bending():
    base = {
        "machine_weight_kN": 100, "foundation_length_m": 4, "foundation_width_m": 4,
        "foundation_thickness_mm": 400, "um_mm": 3000, "concrete_grade": "C30",
        "soil_capacity_kPa": 150,
    }
    r0 = run_calculation("safety.hoist_foundation", base)
    r1 = run_calculation("safety.hoist_foundation", {**base, "foundation_load_kPa": 50})
    assert r1.results["M_edge_kNm"] > r0.results["M_edge_kNm"]
    assert r1.results["pbase_kPa"] == pytest.approx(r0.results["pbase_kPa"] + 50.0)
    assert r1.results["Ntot_kN"] == pytest.approx(r0.results["Ntot_kN"] + 50.0 * 16.0)


def test_p1_9_climbing_concrete_bearing_per_bolt():
    p = {
        "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
        "single_station_load_kN": 100, "rated_capacity_kN": 300,
        "through_bolt_spec": "M20", "wall_bolt_load_kN": 30, "impact_load_kN": 60,
        "fall_arrest_rated_kN": 100, "concrete_grade": "C30", "bolt_count": 2,
        "bolt_shear_load_kN": 20,
    }
    r = run_calculation("safety.climbing_scaffold", p)
    assert r.results["Nv_conc_kN"] == pytest.approx(10.0)
    # 单栓口径应与拉剪复合同口径；改变 n_bolt 不改变总剪力下的单栓值
    r4 = run_calculation("safety.climbing_scaffold", {**p, "bolt_count": 4})
    assert r4.results["Nv_conc_kN"] == pytest.approx(5.0)


def test_p1_10_formwork_column_times_unicode_spec():
    base = {
        "pouring_speed_m_h": 2, "temperature_C": 25, "pouring_height_m": 3.0,
        "column_width_m": 0.6, "rib_spacing_m": 0.2, "rib_spec": "50×100",
        "hoop_spec": "[10", "hoop_spacing_m": 0.5, "tie_spec": "M14",
    }
    r_x = run_calculation("safety.formwork_column", base)
    r_ascii = run_calculation("safety.formwork_column", {**base, "rib_spec": "50x100"})
    assert r_x.results["sigma_rib_MPa"] == pytest.approx(r_ascii.results["sigma_rib_MPa"])
    assert r_x.results["deflection_rib_mm"] == pytest.approx(r_ascii.results["deflection_rib_mm"])
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.formwork_column", {**base, "rib_spec": "60×120"})


def test_p1_11_soil_nail_effective_bond_zero_not_clamped_0_1():
    r = run_calculation("safety.soil_nail_wall", {
        "excavation_depth_m": 8, "soil_unit_weight_kN_m3": 18, "friction_deg": 10,
        "cohesion_kPa": 0, "nail_length_m": 2, "nail_diameter_mm": 80,
        "nail_spacing_h_m": 1.0, "nail_spacing_v_m": 1.0, "nail_bar_diameter_mm": 16,
        "nail_tensile_design_kN": 50, "nail_axial_force_kN": 10,
        "shotcrete_thickness_mm": 100,
    })
    assert r.results["L_eff_m"] == pytest.approx(0.0)
    assert r.results["R_pull_eff_kN"] == pytest.approx(0.0)
    assert r.passed is False
    assert any("有效锚固段为0" in c.note for c in r.checks)


def test_p1_12_material_lookup_errors_are_structured():
    cases = [
        ("safety.cantilever_scaffold", {
            "section_spec": "NOPE", "cantilever_length_m": 1.5, "anchor_length_m": 2.0,
            "load_kN_per_m": 8, "rope_diameter_mm": 14, "rope_angle_deg": 45}, "section_not_found"),
        ("safety.cantilever_scaffold", {
            "section_spec": "I20a", "cantilever_length_m": 1.5, "anchor_length_m": 2.0,
            "load_kN_per_m": 8, "rope_diameter_mm": 99, "rope_angle_deg": 45}, "wire_rope_not_found"),
        ("safety.formwork", {
            "pouring_speed_m_h": 2, "temperature_C": 25, "tie_spec": "M99"}, "tie_bolt_not_found"),
        ("safety.hoisting_rigging", {
            "lifted_weight_kN": 80, "sling_legs": 4, "sling_angle_deg": 60,
            "rope_diameter_mm": 99}, "wire_rope_not_found"),
    ]
    for cid, params, code in cases:
        with pytest.raises(EngineeringCalcError) as ei:
            run_calculation(cid, params)
        assert ei.value.code == code, (cid, ei.value.code)


def test_p2_1_dead_params_are_rejected_not_silently_ignored():
    cases = [
        ("safety.cantilever_scaffold", {
            "section_spec": "I20a", "cantilever_length_m": 1.5, "anchor_length_m": 2.0,
            "load_kN_per_m": 8, "rope_diameter_mm": 14, "rope_angle_deg": 45, "floor_thickness_mm": 120}),
        ("safety.cantilever_scaffold", {
            "section_spec": "I20a", "cantilever_length_m": 1.5, "anchor_length_m": 2.0,
            "load_kN_per_m": 8, "rope_diameter_mm": 14, "rope_angle_deg": 45, "concrete_grade": "C30"}),
        ("safety.cantilever_pile", {
            "excavation_depth_m": 5, "embed_depth_m": 6, "soil_unit_weight_kN_m3": 18,
            "friction_deg": 22, "cohesion_kPa": 10, "pile_diameter_mm": 800,
            "pile_spacing_m": 1.0, "steel_area_mm2": 2000, "ft_MPa": 1.43}),
        ("safety.gravity_retaining", {
            "wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
            "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
            "foundation_capacity_kPa": 300, "safety_level": 2}),
        ("safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300,
            "through_bolt_spec": "M20", "wall_bolt_load_kN": 30, "impact_load_kN": 60,
            "fall_arrest_rated_kN": 100, "concrete_grade": "C30", "edge_distance_mm": 50}),
    ]
    for cid, params in cases:
        with pytest.raises(EngineeringCalcError) as ei:
            run_calculation(cid, params)
        assert ei.value.code == "unknown_param"


def test_report_escaping_filtering_and_fallback():
    r = run_calculation("safety.scaffold_fastener", _fastener_std())
    d = r.to_dict()
    d["title"] = "标题\n| 注入 `tick` #sys"
    d["standard_refs"] = ["JGJ 130-2011 | 注入"]
    d["results"]["pending_items"] = ["待核项 `x`"]
    d["results"]["Kreq_by_level"] = {1: 1.35, 2: 1.3}
    d["checks"][0]["note"] = "不可计算 原因 `x`"
    md = render_calc_markdown(d)
    typ = render_calc_typst(d)
    assert md.startswith("# 计算书：标题 | 注入") or "标题" in md.splitlines()[0]
    assert "\n| 注入" not in md.splitlines()[0]
    assert "\\|" in md and "`x`" not in md
    assert "待核项" in md and "不可计算" in md
    assert "999" not in md
    assert "标题" in typ and "`x`" not in typ
    assert "不可计算" in typ
    # title 缺失时 Typst 回退 calc_id
    d2 = r.to_dict()
    d2.pop("title", None)
    typ2 = render_calc_typst(d2)
    assert "safety.scaffold" in typ2.splitlines()[0] and "fastener" in typ2.splitlines()[0]


def test_cli_blocked_returns_nonzero_and_clear_message(tmp_path, capsys):
    from tenderblueprint.cli import main
    p = {"wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
         "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
         "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300}
    f = tmp_path / "g.json"
    f.write_text(__import__("json").dumps(p), encoding="utf-8")
    rc = main(["calc", "--id", "safety.gravity_retaining", "--input", str(f)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "未验证/阻断" in out and "禁止对外输出通过" in out
    # 普通 legacy 通过仅显示“仅试算”，不说安全合格
    f2 = tmp_path / "f.json"
    f2.write_text(__import__("json").dumps({
        "height_m": 8, "step_m": 1.8, "longitudinal_spacing_m": 1.5,
        "transverse_spacing_m": 1.0, "tube_spec": "P48.3x3.6",
        "vertical_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3,
        "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "foundation_capacity_kPa": 300,
    }), encoding="utf-8")
    rc2 = main(["calc", "--id", "safety.scaffold_fastener", "--input", str(f2)])
    out2 = capsys.readouterr().out
    assert rc2 == 0 and "仅试算" in out2 and "安全合格" not in out2


def test_drawing_of_blocked_model_marks_blocked():
    from tenderblueprint.engineering.calc.drawings import build_drawing_spec, render_drawing_svg
    p = {"wall_height_m": 4, "wall_top_width_m": 1.2, "wall_bottom_width_m": 3.2,
         "soil_unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 5,
         "surcharge_kPa": 20, "base_friction": 0.5, "foundation_capacity_kPa": 300}
    r = run_calculation("safety.gravity_retaining", p)
    spec = build_drawing_spec("safety.gravity_retaining", p, "pit_section", result=r)
    assert spec["_delivery_blocked"] is True
    svg = render_drawing_svg(spec, r)
    ET.fromstring(svg)
    assert spec["layout_issues"] == []
    assert "未验证/阻断" in svg

def test_serialization_rejects_nonfinite_and_cli_json_allow_nan_false():
    import json
    from tenderblueprint.engineering.calc.base import CalcResult, CheckItem

    r = run_calculation("safety.scaffold_fastener", _fastener_std())
    d = r.to_dict()
    # 正常输出可被严格 JSON（allow_nan=False）序列化
    json.dumps(d, ensure_ascii=False, allow_nan=False)
    bad = CalcResult("x.calc", "safety", "t", ["JGJ 130-2011"], [], {}, {"x": float("inf")}, [], [])
    with pytest.raises(EngineeringCalcError) as ei:
        bad.to_dict()
    assert ei.value.code == "non_finite_result"
    bad2 = CalcResult("x.calc", "safety", "t", ["JGJ 130-2011"], [], {}, {}, [CheckItem("x", float("nan"), 1.0, "-", 0.0, True)], [])
    with pytest.raises(EngineeringCalcError):
        bad2.to_dict()


def test_unknown_enum_and_boolean_params_rejected():
    cases = [
        ("safety.scaffold_fastener", _fastener_std(tie_layout="bad_layout")),
        ("safety.scaffold_disklock", _disklock_std(jack_type="bad_jack")),
        ("safety.scaffold_disklock", _disklock_std(grade="bad_grade")),
        ("safety.scaffold_portal", _portal_std(tie_layout="bad_layout")),
        ("safety.scaffold_portal", _portal_std(grade="bad_grade")),
        ("safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300,
            "through_bolt_spec": "M20", "wall_bolt_load_kN": 30, "impact_load_kN": 60,
            "fall_arrest_rated_kN": 100, "concrete_grade": "C30", "working_condition": "bad_condition"}),
        ("safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300,
            "through_bolt_spec": "M20", "wall_bolt_load_kN": 30, "impact_load_kN": 60,
            "fall_arrest_rated_kN": 100, "concrete_grade": "C30", "manufacturer_data_verified": 1}),
    ]
    for cid, params in cases:
        with pytest.raises(EngineeringCalcError) as ei:
            run_calculation(cid, params)
        assert ei.value.code in {"param_out_of_range", "invalid_param", "steel_grade_not_found"}, (cid, ei.value.code)
    for cid, params in [
        ("safety.scaffold_fastener", _fastener_std(standard_mode=1)),
        ("safety.scaffold_bowl", _bowl_std(standard_mode="yes")),
        ("safety.pit_support_section_capacity", {"support_type": "rc_pile", "standard_mode": 1}),
    ]:
        with pytest.raises(EngineeringCalcError):
            run_calculation(cid, params)


def test_check_with_note_schema_and_markdown_text():
    from tenderblueprint.engineering.calc.base import CheckItem, CalcResult
    c = CheckItem("比例项", 0.0, 1.0, "-", 0.0, False, "实际值为0，不可计算（fail-closed）")
    r = CalcResult("x.calc", "safety", "t", ["JGJ 130-2011"], ["测试"], {}, {"x": 1}, [c], [])
    d = r.to_dict()
    assert d["checks"][0]["note"].startswith("实际值为0")
    assert validate_document(d, "engineering_calc_result") == []
    md = render_calc_markdown(d)
    typ = render_calc_typst(d)
    assert "不可计算" in md and "不可计算" in typ
    assert "999" not in md and "999" not in typ


def test_valid_golden_values_not_silently_changed():
    # 合法样例的已计算量保持原值（P0-2 修正的 tie_kN 除外，其与 checks actual 对齐）
    r = run_calculation("safety.scaffold_fastener", {
        "height_m": 8, "step_m": 1.8, "longitudinal_spacing_m": 1.5,
        "transverse_spacing_m": 1.0, "tube_spec": "P48.3x3.6",
        "vertical_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3,
        "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "foundation_capacity_kPa": 300,
    })
    assert r.results["M_small_Nm"] == pytest.approx(793.75, rel=1e-3, abs=1e-3)
    assert r.results["sigma_small_MPa"] == pytest.approx(150.903042, rel=1e-3, abs=1e-3)
    assert r.results["N_kN"] == pytest.approx(7.625, rel=1e-3)
