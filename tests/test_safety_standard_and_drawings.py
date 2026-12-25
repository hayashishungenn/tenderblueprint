"""S2/S3/S4：施工安全标准口径、基坑修正与参数化工程图验收（2026-12-24）。"""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.drawings import (
    DRAWING_TYPES,
    _find_browser,
    build_drawing_spec,
    render_drawing_svg,
    write_drawing,
)
from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation
from tenderblueprint.engineering.calc.safety_standard import Q355_PHI_TABLE, phi_jgj231_q355
from tenderblueprint.schema import validate_document
from tenderblueprint.standards.taxonomy import list_nodes


# ---------------------------------------------------------------- S2 脚手架标准模式
def _fastener_pass():
    return {
        "height_m": 18, "step_m": 1.8, "longitudinal_spacing_m": 1.5, "transverse_spacing_m": 1.0,
        "tube_spec": "P48.3x3.6", "vertical_load_kN_per_m2": 2.5, "wind_pressure_kPa": 0.3,
        "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "tie_horizontal_spacing_m": 2.0,
        "foundation_capacity_kPa": 300, "standard_mode": True, "operate_layers": 1,
        "usage": "other_structure", "wind_height_factor": 1.0, "wind_shape_factor": 1.3,
    }


def test_fastener_standard_mode_golden_and_fail():
    r = run_calculation("safety.scaffold_fastener", _fastener_pass())
    assert r.passed is False  # φ 表待核：不得显示通过
    assert any("phi_gb50017_appendix_d_table_pending" in x for x in r.results.get("pending_items", []))
    assert all(c.passed for c in r.checks)
    assert r.results["standard_mode"] is True
    assert r.results["review_status"] == "screening_only_pending_professional_review"
    assert r.results["mu_calc_length"] == pytest.approx(1.50)
    assert r.results["l0_m"] == pytest.approx(1.155 * 1.50 * 1.8, rel=1e-9)
    assert r.results["wk_kPa"] == pytest.approx(0.39, rel=1e-9)
    assert r.results["Mw_kNm"] == pytest.approx(0.9 * 1.4 * 0.39 * 1.5 * 1.8 ** 2 / 10, rel=1e-9)
    assert r.results["N_no_wind_kN"] == pytest.approx(1.2 * (0.4 * 10 + 0.35 * 10 * 1.5) + 1.4 * (2.5 * 1.5 * 1.0 / 2), rel=1e-9)
    assert r.results["N_wind_kN"] == pytest.approx(1.2 * (0.4 * 10 + 0.35 * 10 * 1.5) + 0.9 * 1.4 * (2.5 * 1.5 * 1.0 / 2), rel=1e-9)
    assert r.results["Nl_std_kN"] == pytest.approx(1.4 * 0.39 * (3.6 * 2.0) + 3.0, rel=1e-9)
    assert validate_document(r.to_dict(), "engineering_calc_result") == []
    # 超限反例：施工荷载低于 GB 55023 下限 / 连墙件超 8kN / 稳定超限
    bad = _fastener_pass()
    bad.update({"vertical_load_kN_per_m2": 1.0, "usage": "masonry"})
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.scaffold_fastener", bad)
    bad2 = _fastener_pass()
    bad2.update({"height_m": 30, "vertical_load_kN_per_m2": 15.0, "wind_pressure_kPa": 0.6,
                 "tie_layout": "three_step_three_span",
                 "tie_spacing_m": 5.4, "tie_horizontal_spacing_m": 4.5, "foundation_capacity_kPa": 100})
    assert run_calculation("safety.scaffold_fastener", bad2).passed is False


def _disklock_pass():
    return {
        "height_m": 6, "step_m": 1.5, "tube_spec": "P60.3x3.2", "axial_load_kN": 25,
        "wind_pressure_kPa": 0.3, "leveling_jack_capacity_kN": 100, "width_m": 3.0,
        "standard_mode": True, "longitudinal_spacing_m": 1.5, "top_step_m": 1.5,
        "top_overhang_m": 0.3, "grade": "Q355", "jack_type": "standard", "node_shear_kN": 10,
        "base_area_m2": 0.15, "foundation_capacity_kPa": 200, "dead_load_kN": 18,
        "live_load_kN": 7, "wind_height_factor": 1.0, "wind_shape_factor": 1.3,
        "jack_extension_mm": 200,
    }


def test_disklock_standard_mode_l0_and_phi_table():
    assert len(Q355_PHI_TABLE) == 251
    assert phi_jgj231_q355(110) == pytest.approx(0.405)
    assert phi_jgj231_q355(111.386139) == pytest.approx(0.395683, abs=1e-5)
    r = run_calculation("safety.scaffold_disklock", _disklock_pass())
    assert r.passed is True
    # l0=max(1.05*1.5, 0.9*1.5+2*0.6*0.3)=1.71m
    assert r.results["l0_m"] == pytest.approx(1.71, rel=1e-9)
    assert r.results["lambda_standard"] == pytest.approx(1710.0 / 20.2, rel=1e-6)
    assert r.results["phi_standard"] == pytest.approx(phi_jgj231_q355(1710.0 / 20.2), rel=1e-9)
    assert r.results["N_design_kN"] == pytest.approx(max(1.3 * 18 + 1.5 * 7, 25.0), rel=1e-9)
    assert r.results["jack_capacity_use_kN"] == pytest.approx(100.0)
    assert validate_document(r.to_dict(), "engineering_calc_result") == []
    # 连接盘受剪 40kN 超限 + 托撑表限值
    bad = _disklock_pass()
    bad.update({"node_shear_kN": 45.0, "axial_load_kN": 80.0, "tube_spec": "P48.3x3.2",
                "height_m": 12, "dead_load_kN": 60, "live_load_kN": 20})
    rb = run_calculation("safety.scaffold_disklock", bad)
    assert rb.passed is False
    assert any("连接盘受剪" in c.name and not c.passed for c in rb.checks)


def _bowl_pass():
    return {
        "tube_spec": "P48.3x3.6", "grade": "Q235B", "steel_grade": "Q235",
        "is_support_frame": True, "step_m": 1.5, "longitudinal_spacing_m": 0.9,
        "transverse_spacing_m": 0.9, "horizontal_load_kN_per_m2": 0.5, "axial_load_kN": 15,
        "dead_load_kN": 8, "live_load_kN": 2, "height_m": 12, "top_overhang_m": 0.2,
        "node_shear_kN": 4, "foundation_capacity_kPa": 200, "base_area_m2": 0.15,
        "standard_mode": True, "wind_pressure_kPa": 0.3, "wind_height_factor": 1.0,
        "wind_shape_factor": 1.3,
    }


def test_bowl_standard_mode_l0_and_limits():
    r = run_calculation("safety.scaffold_bowl", _bowl_pass())
    assert r.passed is False  # 附录 C 查表待核：不得显示通过
    assert r.results.get("pending_items")
    assert all(c.passed for c in r.checks if "附录" not in c.name and "5.3.7" not in c.name)
    # H=12 -> 10<H≤20: k=1.217; a_eff=0.65 -> l0=1.217*(1.5+1.3)=3.4076m
    assert r.results["l0_m"] == pytest.approx(1.217 * (1.5 + 2 * 0.65), rel=1e-9)
    assert r.results["alpha_cap"] == pytest.approx(1.2, rel=1e-9)
    assert r.results["N_design_kN"] == pytest.approx(max(1.2 * 8 + 1.4 * 2, 1.35 * 8 + 1.4 * 0.7 * 2), rel=1e-9)
    assert r.results["f_standard_MPa"] == pytest.approx(205.0)
    assert validate_document(r.to_dict(), "engineering_calc_result") == []
    bad = _bowl_pass()
    bad.update({"dead_load_kN": 40, "live_load_kN": 10, "node_shear_kN": 26})
    rb = run_calculation("safety.scaffold_bowl", bad)
    assert rb.passed is False
    assert any("5.3.7" in c.name and not c.passed for c in rb.checks)
    assert any("5.1.11" in c.name and not c.passed for c in rb.checks)


def _portal_pass():
    return {
        "tube_spec": "P48.3x3.6", "frame_height_m": 1.7, "step_m": 1.9,
        "longitudinal_spacing_m": 1.8, "transverse_spacing_m": 1.2, "height_m": 10,
        "level_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3, "foundation_capacity_kPa": 200,
        "standard_mode": True, "frame_equivalent_i_mm": 20.5, "frame_equivalent_A_mm2": 1012,
        "frame_equivalent_W_mm3": 11000, "frame_type": "MF1219", "tie_layout": "two_step_three_span",
        "tie_horizontal_spacing_m": 2.0, "tie_spacing_m": 3.8, "wind_height_factor": 1.0,
        "wind_shape_factor": 1.3, "grade": "Q235", "frame_span_m": 1.2, "base_area_m2": 0.15,
    }


def test_portal_standard_mode_lambda_and_height_factor():
    r = run_calculation("safety.scaffold_portal", _portal_pass())
    assert r.passed is False  # 门架 φ 表/自重假设待核：不得显示通过
    assert r.results.get("pending_items")
    assert r.results["k_height_table_5_2_4"] == pytest.approx(1.13)
    assert r.results["lambda_standard"] == pytest.approx(1.13 * 1700.0 / 20.5, rel=1e-9)
    assert r.results["N_design_kN"] == pytest.approx(1.2 * (0.35 * 6 / 10) * 10 + 1.4 * (2.0 * 1.8 * 1.2 * 6), rel=1e-9)
    assert r.results["Nl_std_kN"] == pytest.approx(1.4 * 0.39 * 2.0 * 3.8 + 3.0, rel=1e-9)
    assert validate_document(r.to_dict(), "engineering_calc_result") == []
    # 缺门架换算截面资料必须阻断
    bad = _portal_pass()
    bad.pop("frame_equivalent_i_mm")
    with pytest.raises(EngineeringCalcError) as ei:
        run_calculation("safety.scaffold_portal", bad)
    assert ei.value.code == "pending_verification"
    # 超限反例
    bad2 = _portal_pass()
    bad2.update({"height_m": 30, "level_load_kN_per_m2": 8.0, "wind_pressure_kPa": 0.6,
                 "foundation_capacity_kPa": 60, "tie_horizontal_spacing_m": 4.5, "tie_spacing_m": 5.7})
    assert run_calculation("safety.scaffold_portal", bad2).passed is False


def test_climbing_conditions_and_manufacturer_gate():
    base = {
        "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
        "single_station_load_kN": 100, "rated_capacity_kN": 300, "through_bolt_spec": "M20",
        "wall_bolt_load_kN": 30, "impact_load_kN": 60, "fall_arrest_rated_kN": 100,
        "concrete_grade": "C30",
    }
    r = run_calculation("safety.climbing_scaffold", base)
    assert r.passed is False  # 厂家资料/螺栓剪力缺项待核：不得显示通过
    assert r.results["working_condition"] == "use"
    assert r.results["gamma2"] == pytest.approx(1.3)
    assert r.results["util_use_condition"] == pytest.approx(100 * 1.3 / 300)
    assert r.results["util_lift_condition"] == pytest.approx(100 * 2.0 / 300)
    assert r.results["final_conclusion_allowed"] is False
    assert "manufacturer_rated_and_construction_data_missing" in r.results["pending_items"]
    # 4.3.7 混凝土承压：薄墙 + 大剪力 + 小螺栓失败
    bad = dict(base)
    bad.update({"working_condition": "lift", "wall_thickness_mm": 100, "bolt_shear_load_kN": 60,
                "through_bolt_spec": "M12", "wall_bolt_load_kN": 100, "single_station_load_kN": 250})
    rb = run_calculation("safety.climbing_scaffold", bad)
    assert rb.passed is False
    assert any("4.3.7" in c.name and not c.passed for c in rb.checks)
    assert any("4.3.6" in c.name and not c.passed for c in rb.checks)
    assert rb.results["gamma2"] == pytest.approx(2.0)
    # 提供厂家资料后 final_conclusion_allowed 才为 True（仍须专业复核）
    good = dict(base)
    good.update({"manufacturer_data_verified": True, "fall_arrest_type": "齿轮摆杆式"})
    rg = run_calculation("safety.climbing_scaffold", good)
    assert rg.results["final_conclusion_allowed"] is False
    assert rg.results["professional_review_required"] is True


# ---------------------------------------------------------------- S2 基坑修正
def test_pit_slope_level2_uses_130():
    r = run_calculation("safety.slope_stability", {
        "slope_height_m": 6, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
        "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10,
    })
    assert r.results["pit_level"] == 2
    assert r.results["Kreq"] == pytest.approx(1.30)
    assert r.results["Kreq_by_level"] == {1: 1.35, 2: 1.30, 3: 1.25}
    assert r.passed is True


def test_pit_heave_and_cantilever_jgj120_formula():
    rh = run_calculation("safety.pit_ground_pit_heave", {
        "excavation_depth_m": 6, "embed_depth_m": 2, "gamma_bearing_kN_m3": 18,
        "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 20,
    })
    # Nq=6.3994, Nc=14.8347; Kb_jgj=(18*2*Nq+10*Nc)/(20+18*(6+2))
    nq = math.tan(math.radians(55.0)) ** 2 * math.exp(math.pi * math.tan(math.radians(20.0)))
    nc = (nq - 1.0) / math.tan(math.radians(20.0))
    assert rh.results["Kb_jgj120"] == pytest.approx((18 * 2 * nq + 10 * nc) / (20 + 18 * 8), rel=1e-6)
    assert rh.results["Kreq_jgj120"] == pytest.approx(1.6)
    assert rh.passed is False  # 分层/上层加权待核：不得显示通过
    assert rh.results.get("pending_items")
    rc = run_calculation("safety.cantilever_pile", {
        "excavation_depth_m": 5, "embed_depth_m": 6, "soil_unit_weight_kN_m3": 18,
        "friction_deg": 22, "cohesion_kPa": 10, "pile_diameter_mm": 800,
        "pile_spacing_m": 1.0, "steel_area_mm2": 2000,
    })
    assert rc.results["Kb_jgj120"] == pytest.approx(5.118735, rel=1e-5)
    # 019 P1-7 fail-closed：数值保留、禁止输出通过
    assert rc.passed is False
    assert any("P1-7" in x for x in rc.blocked_reasons)


def test_pit_anchor_gb55003_free_length_and_bond():
    base = {
        "design_pressure_kPa": 100, "horizontal_spacing_m": 2, "vertical_spacing_m": 3,
        "inclination_deg": 15, "free_length_m": 20, "bonded_length_m": 8,
        "slip_surface_distance_m": 15, "anchor_tensile_capacity_kN": 800,
    }
    ok = run_calculation("safety.pit_support_anchor", base)
    assert ok.passed is False  # 待核项存在（抗拔/锁定）不得显示通过
    assert ok.results.get("pending_items")
    assert all(c.passed for c in ok.checks)
    assert any("7.2.8" in c.name for c in ok.checks)
    short = dict(base, free_length_m=4.0, slip_surface_distance_m=3.0)
    rs = run_calculation("safety.pit_support_anchor", short)
    assert rs.passed is False
    assert any("自由段长度" in c.name and not c.passed for c in rs.checks)
    short_bond = dict(base, free_length_m=10.0, bonded_length_m=0.5, slip_surface_distance_m=9.5)
    rb = run_calculation("safety.pit_support_anchor", short_bond)
    assert rb.passed is False
    assert any("穿滑面" in c.name and not c.passed for c in rb.checks)


def test_pit_section_gb55003_standard_mode():
    base = {
        "support_type": "rc_pile", "width_mm": 300, "height_mm": 600, "cover_mm": 60,
        "concrete_grade": "C30", "provided_As_mm2": 1000, "design_moment_kNm": 100,
        "pile_spacing_m": 0.5,
    }
    legacy = run_calculation("safety.pit_support_section_capacity", base)
    assert legacy.passed is False  # legacy 未启用 GB55003 检查 → 待核
    assert "gb55003_concrete_grade_cover_checks_not_enabled" in (legacy.results.get("pending_items") or [])
    strict = run_calculation("safety.pit_support_section_capacity", {**base, "standard_mode": True})
    assert strict.passed is True
    assert any("GB55003 7.2.4" in c.name for c in strict.checks)
    bad = dict(base, cover_mm=30, concrete_grade="C20", standard_mode=True)
    rb = run_calculation("safety.pit_support_section_capacity", bad)
    assert rb.passed is False
    assert sum(1 for c in rb.checks if "GB55003" in c.name and not c.passed) == 2


def test_pit_water_units_and_checks():
    r = run_calculation("safety.pit_water_curtain_seepage", {
        "head_diff_m": 4, "curtain_permeability_m_d": 0.001, "curtain_thickness_m": 0.8,
        "curtain_embedment_m": 4, "solids_specific_gravity": 2.65, "void_ratio": 0.9,
        "allowable_leakage_m3_d_m": 0.05,
    })
    assert r.results["q_leak_darcy_m3_d_m"] == pytest.approx(0.004)
    assert r.results["q_leak_m3_d_m"] == pytest.approx(0.005)  # legacy 保留
    assert r.passed is True
    # 管涌：icr 不再作为“限值校核”项；仅 K=icr/i 判定
    rp = run_calculation("safety.pit_water_piping_gradient", {
        "hydraulic_gradient": 0.5, "solids_specific_gravity": 2.65, "void_ratio": 0.7,
    })
    assert rp.passed is True
    assert all("临界水力梯度" not in c.name for c in rp.checks)
    # Theis：min_drawdown_m 可选，不再硬编码 0.5m 下限
    base = {"pumping_rate_m3_d": 500, "transmissivity_m2_d": 100, "storage_coeff": 0.001,
            "distance_m": 50, "elapsed_time_d": 1, "target_drawdown_m": 0.2}
    rt = run_calculation("safety.pit_water_theis_drawdown", base)
    assert rt.passed is True
    assert all("最小降深" not in c.name for c in rt.checks)
    rt2 = run_calculation("safety.pit_water_theis_drawdown", {**base, "min_drawdown_m": 5.0})
    assert rt2.passed is False
    # heave_staged 类型错误应抛 EngineeringCalcError 而非 TypeError
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.pit_water_heave_staged", {
            "soil_layers": [{"thickness_m": "bad", "unit_weight_kN_m3": 18}],
            "confined_head_m": 5, "stages": [{"remaining_cover_m": 2}],
        })


# ---------------------------------------------------------------- S3 图纸
def _drawing_samples():
    return [
        ("scaffold_fastener_elevation", "safety.scaffold_fastener", _fastener_pass(), {}),
        ("scaffold_fastener_plan", "safety.scaffold_fastener", _fastener_pass(), {}),
        ("scaffold_fastener_section", "safety.scaffold_fastener", _fastener_pass(), {}),
        ("scaffold_tie_node", "safety.scaffold_fastener", _fastener_pass(), {}),
        ("scaffold_base_node", "safety.scaffold_fastener", _fastener_pass(), {}),
        ("scaffold_disklock_elevation", "safety.scaffold_disklock", _disklock_pass(), {}),
        ("scaffold_bowl_elevation", "safety.scaffold_bowl", _bowl_pass(), {}),
        ("scaffold_portal_elevation", "safety.scaffold_portal", _portal_pass(), {}),
        ("climbing_scaffold_elevation", "safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300, "through_bolt_spec": "M20",
            "wall_bolt_load_kN": 30, "impact_load_kN": 60, "fall_arrest_rated_kN": 100,
            "concrete_grade": "C30",
        }, {"building_height_m": 24, "station_count": 5}),
        ("climbing_plan", "safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300, "through_bolt_spec": "M20",
            "wall_bolt_load_kN": 30, "impact_load_kN": 60, "fall_arrest_rated_kN": 100,
            "concrete_grade": "C30",
        }, {"station_count": 5}),
        ("climbing_bracket", "safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300, "through_bolt_spec": "M20",
            "wall_bolt_load_kN": 30, "impact_load_kN": 60, "fall_arrest_rated_kN": 100,
            "concrete_grade": "C30",
        }, {"wall_thickness_mm": 200}),
        ("cantilever_beam", "safety.cantilever_scaffold", {
            "section_spec": "I20a", "cantilever_length_m": 1.5, "anchor_length_m": 2.0,
            "load_kN_per_m": 8, "rope_diameter_mm": 14, "rope_angle_deg": 45,
        }, {}),
        ("suspended_basket", "safety.suspended_basket", {
            "section_spec": "I20a", "front_beam_length_m": 0.9, "counterweight_kg": 1000,
            "counterweight_centroid_m": 1.5, "suspension_load_kN": 6, "rope_diameter_mm": 14,
            "hoist_rated_kN": 10, "load_kN_per_m": 1.0, "rear_beam_length_m": 1.8,
        }, {}),
        ("unloading_platform", "safety.unloading_platform", {
            "section_spec": "I20a", "cantilever_length_m": 1.5, "anchor_length_m": 2.0,
            "platform_load_kN_per_m2": 5.0, "platform_width_m": 2.0, "sub_beam_spacing_m": 0.8,
            "sub_beam_load_kN_per_m": 4.0, "rope_diameter_mm": 18, "rope_angle_deg": 60,
            "ring_diameter_mm": 20, "ring_load_kN": 20,
        }, {}),
        ("pit_section", "safety.pit_support_embedment", {
            "excavation_depth_m": 6, "embed_depth_m": 8,
            "soil_layers": [
                {"thickness_m": 5, "unit_weight_kN_m3": 18, "friction_deg": 25, "cohesion_kPa": 12},
                {"thickness_m": 12, "unit_weight_kN_m3": 19, "friction_deg": 28, "cohesion_kPa": 10},
            ],
            "water_mode": "dry", "pit_water_mode": "dewatered_below_pit_bottom", "surcharge_kPa": 20,
        }, {"support_levels_m": [1.0, 3.5], "free_length_m": 18, "bonded_length_m": 8,
            "inclination_deg": 15, "stage_name": "开挖至坑底"}),
        ("pit_plan", "safety.pit_support_embedment", {
            "excavation_depth_m": 6, "embed_depth_m": 8,
            "soil_layers": [{"thickness_m": 16, "unit_weight_kN_m3": 18, "friction_deg": 25, "cohesion_kPa": 12}],
            "water_mode": "dry", "pit_water_mode": "dewatered_below_pit_bottom",
        }, {"pit_length_m": 30, "pit_width_m": 20}),
        ("pit_pressure", "safety.pit_ground_layered_pressure", {
            "layers": [
                {"thickness_m": 4, "unit_weight_kN_m3": 18, "friction_deg": 20, "cohesion_kPa": 10},
                {"thickness_m": 6, "unit_weight_kN_m3": 19, "saturated_unit_weight_kN_m3": 20,
                 "friction_deg": 25, "cohesion_kPa": 8},
            ],
            "water_depth_m": 2, "excavation_depth_m": 6, "surcharge_kPa": 10,
        }, {}),
        ("utilization_chart", "safety.temp_water_supply", {
            "construction_water_m3_d": 300, "site_population": 200,
            "living_area_population": 300, "site_area_m2": 10000, "pipe_length_m": 200,
        }, {}),
    ]


def test_drawings_all_types_valid_and_no_layout_issues():
    for dtype, cid, params, geom in _drawing_samples():
        r = run_calculation(cid, params)
        spec = build_drawing_spec(cid, params, dtype, result=r, geometry=geom)
        svg = render_drawing_svg(spec, r)
        assert svg.startswith("<svg")
        ET.fromstring(svg)
        assert spec["layout_issues"] == [], f"{dtype}: {spec['layout_issues']}"
        assert "viewBox=\"0 0 1000 700\"" in svg
        assert "非施工图" in svg and "待专业复核" in svg
        assert "nan" not in svg.lower() and "inf" not in svg.lower().replace("无限", "")
        assert spec["calc_result_hash"] in svg or spec["calc_result_hash"][:16] in svg
        assert spec["is_schematic"] is True and spec["construction_drawing"] is False
        assert spec["professional_review_required"] is True


def test_drawing_parameter_change_updates_geometry_and_hash():
    p1 = _fastener_pass()
    p2 = dict(p1, height_m=24, step_m=1.5, longitudinal_spacing_m=1.2, tie_spacing_m=3.0)
    r1 = run_calculation("safety.scaffold_fastener", p1)
    r2 = run_calculation("safety.scaffold_fastener", p2)
    s1 = build_drawing_spec("safety.scaffold_fastener", p1, "scaffold_fastener_elevation", result=r1)
    s2 = build_drawing_spec("safety.scaffold_fastener", p2, "scaffold_fastener_elevation", result=r2)
    assert s1["calc_result_hash"] != s2["calc_result_hash"]
    assert s1["input_hash"] != s2["input_hash"]
    svg1 = render_drawing_svg(s1, r1)
    svg2 = render_drawing_svg(s2, r2)
    assert svg1 != svg2
    assert "H=18m" in svg1 and "H=24m" in svg2
    assert "la=1.5m" in svg1 and "la=1.2m" in svg2


def test_drawing_hash_mismatch_and_unknown_type():
    p = _fastener_pass()
    r = run_calculation("safety.scaffold_fastener", p)
    spec = build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_elevation", result=r)
    r2 = run_calculation("safety.scaffold_fastener", dict(p, height_m=24))
    with pytest.raises(ValueError):
        render_drawing_svg(spec, r2)
    with pytest.raises(ValueError):
        build_drawing_spec("safety.scaffold_fastener", p, "not_a_type", result=r)
    with pytest.raises(ValueError):
        build_drawing_spec("safety.scaffold_fastener", p, "pit_section", result=r)


def test_drawing_fallback_is_labeled_utilization_not_detail():
    p = {"construction_water_m3_d": 300, "site_population": 200, "living_area_population": 300,
         "site_area_m2": 10000, "pipe_length_m": 200}
    r = run_calculation("safety.temp_water_supply", p)
    spec = build_drawing_spec("safety.temp_water_supply", p, None, result=r)
    assert spec["drawing_type"] == "utilization_chart"
    svg = render_drawing_svg(spec, r)
    assert "非施工详图" in svg and "利用率" in svg


def test_cli_drawing_json_md_typ_svg_png_spec(tmp_path):
    if _find_browser() is None:
        pytest.skip("本机无 Chrome/Edge，跳过 PNG 渲染")
    from tenderblueprint.cli import main
    pfile = tmp_path / "params.json"
    pfile.write_text(json.dumps(_fastener_pass(), ensure_ascii=False), encoding="utf-8")
    outj, outm, outt = tmp_path / "r.json", tmp_path / "r.md", tmp_path / "r.typ"
    outsvg, outpng, outspec = tmp_path / "r.svg", tmp_path / "r.png", tmp_path / "r.spec.json"
    rc = main([
        "calc", "--id", "safety.scaffold_fastener", "--input", str(pfile),
        "--out-json", str(outj), "--out-md", str(outm), "--out-typ", str(outt),
        "--out-svg", str(outsvg), "--out-png", str(outpng), "--out-spec", str(outspec),
        "--drawing-type", "scaffold_fastener_elevation", "--drawing-no", "TB-TEST-001",
        "--drawing-version", "B", "--png-scale", "2", "--json",
    ])
    assert rc == 1  # 标准模式 φ 表待核 → 非通过
    payload = json.loads(outj.read_text(encoding="utf-8"))
    spec = json.loads(outspec.read_text(encoding="utf-8"))
    assert payload["passed"] is False
    assert payload["results"]["output_status"] == "pending"
    assert spec["drawing_no"] == "TB-TEST-001" and spec["drawing_version"] == "B"
    assert spec["layout_issues"] == []
    assert spec["calc_result_hash"] and spec["input_hash"]
    svg = outsvg.read_text(encoding="utf-8")
    ET.fromstring(svg)
    assert "TB-TEST-001" in svg and "H=18m" in svg
    md = outm.read_text(encoding="utf-8")
    typ = outt.read_text(encoding="utf-8")
    assert "附图" in md and "TB-TEST-001" in md
    assert "附图" in typ and "TB-TEST-001" in typ
    assert outpng.exists() and outpng.stat().st_size > 10000
    from PIL import Image
    with Image.open(outpng) as im:
        assert im.size == (2000, 1400)


# ---------------------------------------------------------------- S4 目录/映射
def test_registry_catalog_schema_and_taxonomy_symmetry():
    import ast
    import inspect
    from tenderblueprint.engineering.calc import registry as _registry

    rows = list_calculators()
    assert len(rows) == 168
    assert len(list_calculators("safety")) == 71
    ids = {r["calc_id"] for r in rows}
    for r in rows:
        assert r["standard_refs"], r["calc_id"]
        assert "GB 50340-2016" not in r["standard_refs"], f"{r['calc_id']} 仍引用疑误标准 GB 50340-2016"
        assert isinstance(r["required_params"], list)
        assert r["title"]
    # 目录参数校验：静态 reject_unknown 集合须覆盖所有 required_params（动态集合 sieve 由集成测试覆盖）
    for cid, entry in _registry._REGISTRY.items():
        fn = entry["_func"]
        tree = ast.parse(inspect.getsource(fn))
        allowed = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "reject_unknown" and len(node.args) >= 2:
                if isinstance(node.args[1], ast.Set):
                    allowed = {elt.value for elt in node.args[1].elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)}
                    break
        if allowed is not None:
            assert set(entry["required_params"]) <= allowed, f"{cid}: required 不在 reject_unknown 允许集"
    tax = set()
    for n in list_nodes():
        tax.update(n.calc_ids)
    assert ids == tax
    for dtype, meta in DRAWING_TYPES.items():
        for cid in meta.get("calc_ids") or []:
            assert cid in ids, f"{dtype} 引用未注册 {cid}"
    # 代表结果 Schema 校验
    for cid, params in [
        ("safety.scaffold_fastener", _fastener_pass()),
        ("safety.scaffold_disklock", _disklock_pass()),
        ("safety.scaffold_bowl", _bowl_pass()),
        ("safety.scaffold_portal", _portal_pass()),
        ("safety.climbing_scaffold", {
            "section_spec": "I20a", "span_m": 1.5, "chord_load_kN": 100,
            "single_station_load_kN": 100, "rated_capacity_kN": 300, "through_bolt_spec": "M20",
            "wall_bolt_load_kN": 30, "impact_load_kN": 60, "fall_arrest_rated_kN": 100,
            "concrete_grade": "C30",
        }),
    ]:
        assert validate_document(run_calculation(cid, params).to_dict(), "engineering_calc_result") == []
