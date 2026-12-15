"""C20 金标准计算器复算（独立手算→写入断言，禁照抄实现返回值）。与 C19 十项拆分独立维护。"""

import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation
from tenderblueprint.standards.taxonomy import get_node

INVALID = [float("nan"), float("inf"), True]
C20 = [
    "curtainwall.glass_silicone", "curtainwall.mullion_anchor",
    "prefab.pc_lifting", "prefab.wall_brace_slab",
    "municipal.buried_pipe_load", "municipal.pipe_jacking",
    "municipal.road_subgrade", "energy.rooftop_pv_bracket",
    "energy.ev_charging_load", "municipal.sponge_runoff",
    "civil_defense.ventilation", "industrial.machine_foundation",
]


def _expect_invalid(calc_id, base, key):
    for v in INVALID + [-1.0]:
        p = dict(base)
        p[key] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation(calc_id, p)


def test_registry_133_and_bidirectional_c20():
    assert len(list_calculators()) == 145
    rows = {r["calc_id"]: r for r in list_calculators()}
    assert set(C20) <= set(rows)
    for cid in C20:
        for code in rows[cid]["gb_codes"]:
            assert cid in get_node(code).calc_ids, f"{cid} 的 {code} 节点未反向登记"
    from tenderblueprint.standards.taxonomy import list_nodes
    tax_ids = set()
    for n in list_nodes():
        tax_ids.update(n.calc_ids)
    assert set(C20) <= tax_ids


def _phi_b(lam, fy):
    lam_n = lam * math.sqrt(fy / 206000.0) / math.pi
    Phi = 0.5 * (1.0 + 0.34 * (lam_n - 0.215) + lam_n ** 2)
    return 1.0 / (Phi + math.sqrt(max(Phi * Phi - lam_n ** 2, 0.0)))


def test_glass():
    # JGJ 102：σ=0.2874·q·a²/t²；w=0.00406·12(1−ν²)·q·a⁴/(Et³)，ν=0.2；胶宽公式 1.4·wk·a/(2f1) 且 ≥7mm
    base = {"panel_width_m": 1.5, "panel_height_m": 1.5, "glass_thickness_mm": 12,
            "wind_load_kPa": 1.0, "glass_strength_MPa": 84, "provided_glue_width_mm": 6000,
            "glue_load_kN": 10}
    ok = run_calculation("curtainwall.glass_silicone", base)
    assert ok.passed is True
    a_mm = 1500.0
    sig = 0.2874 * (1.0 / 1000.0) * a_mm * a_mm / 144.0
    w = 0.00406 * 12.0 * (1.0 - 0.2 ** 2) * (1.0 / 1000.0) * a_mm ** 4 / (72000.0 * 12 ** 3)
    assert ok.results["glass_stress_MPa"] == pytest.approx(sig, rel=1e-3)
    assert ok.results["glass_deflection_mm"] == pytest.approx(w, rel=1e-3)
    assert ok.results["glue_width_required_mm"] == pytest.approx(1.4 * 1.0 * 1.5 / (2 * 0.2) * 1000, rel=1e-3)
    d = dict(base); d["glass_strength_MPa"] = 4
    assert run_calculation("curtainwall.glass_silicone", d).passed is False
    _expect_invalid("curtainwall.glass_silicone", base, "glass_thickness_mm")


def test_mullion():
    # M=wL²/8（wq=kN/m≡N/mm，无多余×1000），σ=M/W；桡度 5wL⁴/(384EI)
    base = {"span_m": 3, "line_load_kN_m": 2, "section_W_mm3": 20000, "section_I_mm4": 2000000,
            "material_f_MPa": 150, "anchor_tensile_demand_kN": 10, "anchor_shear_demand_kN": 10,
            "anchor_tensile_capacity_kN": 50, "anchor_shear_capacity_kN": 50}
    ok = run_calculation("curtainwall.mullion_anchor", base)
    assert ok.passed is True
    M = 2 * 3000 ** 2 / 8
    assert ok.results["stress_MPa"] == pytest.approx(M / 20000, rel=1e-3)
    assert ok.results["deflection_mm"] == pytest.approx(5 * 2 * 3000 ** 4 / (384 * 69000 * 2000000), rel=1e-3)
    assert ok.results["anchor_interaction"] == pytest.approx(10 / 50 + 10 / 50, rel=1e-3)
    d = dict(base); d["material_f_MPa"] = 10
    assert run_calculation("curtainwall.mullion_anchor", d).passed is False
    _expect_invalid("curtainwall.mullion_anchor", base, "section_W_mm3")


def test_pc_lifting():
    base = {"component_weight_kN": 50, "contact_area_m2": 4, "sling_legs": 4, "sling_angle_deg": 60,
            "sling_capacity_kN": 30, "lifting_limit_kN": 100}
    ok = run_calculation("prefab.pc_lifting", base)
    assert ok.passed is True
    Fad = 1.5 * 4
    T = (50 + Fad) * 1.5 / (4 * math.sin(math.radians(60)))
    assert ok.results["adhesion_force_kN"] == pytest.approx(Fad, rel=1e-3)
    assert ok.results["sling_tension_kN"] == pytest.approx(T, rel=1e-3)
    d = dict(base); d["sling_capacity_kN"] = 5
    assert run_calculation("prefab.pc_lifting", d).passed is False
    _expect_invalid("prefab.pc_lifting", base, "contact_area_m2")


def test_wall_brace():
    # 斜撑轴力含自重竖向投影：Nb=Hw/(n·cos45)+(G/n)·sin45；φ 以 fy=f 稳定系数；板挠度无多余×1000
    base = {"wall_height_m": 3, "wall_weight_kN": 30, "wind_pressure_kPa": 0.5, "brace_count": 2,
            "brace_capacity_kN": 30, "brace_length_m": 3, "brace_section_f_MPa": 215,
            "slab_span_m": 3, "slab_load_kN_m2": 2.5, "slab_limit_deflection_mm": 30}
    ok = run_calculation("prefab.wall_brace_slab", base)
    assert ok.passed is True
    Hw = 0.5 * 3
    Nb = Hw / (2 * math.cos(math.radians(45))) + (30 / 2) * math.sin(math.radians(45))
    Iu = 1000 * 60 ** 3 / 12
    defl = 5 * 2.5 * 3000 ** 4 / (384 * 30000 * Iu)
    phi = _phi_b(100.0, 215.0)
    assert ok.results["Hw_kN_per_m"] == pytest.approx(Hw, rel=1e-3)
    assert ok.results["Nb_kN"] == pytest.approx(Nb, rel=1e-3)
    assert ok.results["phi"] == pytest.approx(phi, rel=1e-3)
    assert ok.results["slab_deflection_mm"] == pytest.approx(defl, rel=1e-3)
    d = dict(base); d["brace_count"] = 1; d["brace_capacity_kN"] = 0.5
    assert run_calculation("prefab.wall_brace_slab", d).passed is False
    _expect_invalid("prefab.wall_brace_slab", base, "wall_height_m")


def test_buried_pipe():
    # Spangler 筛查：Δ/D=K·q/(8·SN+0.061·Kp·E')，SN 与 E' 同为 kPa 口径（1kN/m²≡1kPa）
    base = {"outer_diameter_m": 1.0, "cover_depth_m": 2.0, "soil_unit_weight_kN_m3": 18,
            "live_load_kPa": 10, "ring_stiffness_kN_m2": 8}
    ok = run_calculation("municipal.buried_pipe_load", base)
    assert ok.passed is True
    q = 18 * 2 + 10
    ratio = 0.1 * q / (8.0 * 8 + 0.061 * 5000)
    assert ok.results["q_top_kPa"] == pytest.approx(q, rel=1e-3)
    assert ok.results["deflection_ratio"] == pytest.approx(ratio, rel=1e-3)
    d = dict(base); d["ring_stiffness_kN_m2"] = 0.1; d["cover_depth_m"] = 50
    assert run_calculation("municipal.buried_pipe_load", d).passed is False
    _expect_invalid("municipal.buried_pipe_load", base, "soil_unit_weight_kN_m3")


def test_pipe_jacking():
    base = {"pipe_outer_diameter_m": 2.0, "jacking_length_m": 50, "friction_kPa": 5,
            "provided_jacking_force_kN": 2000, "reaction_wall_depth_m": 5,
            "soil_unit_weight_kN_m3": 18, "reaction_width_m": 6}
    ok = run_calculation("municipal.pipe_jacking", base)
    assert ok.passed is True
    F = math.pi * 2 * 50 * 5
    Kp = (1 + math.sin(math.radians(30))) / (1 - math.sin(math.radians(30)))
    Ep = 0.5 * 18 * 25 * Kp * 6
    assert ok.results["F_total_kN"] == pytest.approx(F, rel=1e-3)
    assert ok.results["Ep_kN"] == pytest.approx(Ep, rel=1e-3)
    d = dict(base); d["provided_jacking_force_kN"] = 100
    assert run_calculation("municipal.pipe_jacking", d).passed is False
    _expect_invalid("municipal.pipe_jacking", base, "jacking_length_m")


def test_road():
    base = {"axle_load_kN": 100, "repetitions": 10000, "estimated_deflection_mm": 0.4,
            "base_tensile_strength_kPa": 800, "base_tensile_stress_kPa": 500}
    ok = run_calculation("municipal.road_subgrade", base)
    assert ok.passed is True
    assert ok.results["Neq"] == pytest.approx(10000, rel=1e-3)
    d = dict(base); d["axle_load_kN"] = 200; d["repetitions"] = 2000000
    assert run_calculation("municipal.road_subgrade", d).passed is False
    _expect_invalid("municipal.road_subgrade", base, "estimated_deflection_mm")


def test_pv():
    # GB 55001-2021 组合 1.3G+1.5·max(Q,S)=1.3×0.5+1.5×0.3=1.10kPa；风吸力 1.3×0.6×20=15.6kN
    base = {"wind_pressure_kPa": 0.6, "snow_load_kPa": 0.3, "dead_load_kPa": 0.5,
            "live_load_kPa": 0.2, "roof_reserve_kPa": 1.5, "panel_area_m2": 20, "bracket_dead_load_kN": 20}
    ok = run_calculation("energy.rooftop_pv_bracket", base)
    assert ok.passed is True
    assert ok.results["q_combined_kPa"] == pytest.approx(1.3 * 0.5 + 1.5 * 0.3, rel=1e-3)
    assert ok.results["uplift_force_kN"] == pytest.approx(1.3 * 0.6 * 20, rel=1e-3)
    assert "GB 55001-2021" in ok.standard_refs
    d = dict(base); d["roof_reserve_kPa"] = 0.5
    assert run_calculation("energy.rooftop_pv_bracket", d).passed is False
    _expect_invalid("energy.rooftop_pv_bracket", base, "panel_area_m2")


def test_ev():
    base = {"installed_power_kW": 600, "demand_factor": 0.5, "power_factor": 0.9,
            "transformer_capacity_kVA": 800, "existing_load_kVA": 200}
    ok = run_calculation("energy.ev_charging_load", base)
    assert ok.passed is True
    assert ok.results["P_calc_kW"] == pytest.approx(300, rel=1e-3)
    assert ok.results["S_calc_kVA"] == pytest.approx(300 / 0.9, rel=1e-3)
    assert ok.results["S_total_kVA"] == pytest.approx(200 + 300 / 0.9, rel=1e-3)
    d = dict(base); d["transformer_capacity_kVA"] = 400
    assert run_calculation("energy.ev_charging_load", d).passed is False
    _expect_invalid("energy.ev_charging_load", base, "installed_power_kW")


def test_sponge():
    base = {"annual_runoff_control_ratio": 0.8, "design_rainfall_mm_H": 30,
            "catchment_area_ha": 2, "runoff_coeff_psi": 0.6, "provided_tank_volume_m3": 400}
    ok = run_calculation("municipal.sponge_runoff", base)
    assert ok.passed is True
    assert ok.results["V_required_m3"] == pytest.approx(10 * 30 * 0.6 * 2, rel=1e-3)
    d = dict(base); d["provided_tank_volume_m3"] = 100
    assert run_calculation("municipal.sponge_runoff", d).passed is False
    _expect_invalid("municipal.sponge_runoff", base, "catchment_area_ha")


def test_civil_defense():
    # clean 默认 5m³/h·人：100人→500m³/h；防毒通道换气次数 = Q/Vlock 与实供双校
    base = {"mode": "clean", "occupant_count": 100, "provided_airflow_m3_h": 600}
    ok = run_calculation("civil_defense.ventilation", base)
    assert ok.passed is True
    assert ok.results["Q_required_m3_h"] == pytest.approx(100 * 5.0, rel=1e-3)
    base2 = dict(base); base2["airlock_volume_m3"] = 10; base2["provided_airlock_changes"] = 60
    ok2 = run_calculation("civil_defense.ventilation", base2)
    assert ok2.passed is True
    assert ok2.results["airlock_changes_calc"] == pytest.approx(600 / 10, rel=1e-3)
    d = dict(base); d["provided_airflow_m3_h"] = 100
    assert run_calculation("civil_defense.ventilation", d).passed is False
    _expect_invalid("civil_defense.ventilation", base, "provided_airflow_m3_h")
    d2 = dict(base); d2["provided_airflow_m3_h"] = 600; d2["filter_count"] = 1; d2["filter_capacity_m3_h"] = 100
    assert run_calculation("civil_defense.ventilation", d2).passed is False
    d3 = dict(base); d3["mode"] = "filter"
    ok3 = run_calculation("civil_defense.ventilation", d3)
    assert ok3.passed is True
    assert ok3.results["Q_required_m3_h"] == pytest.approx(100 * 2.0, rel=1e-3)


def test_machine_foundation():
    base = {"machine_weight_kN": 100, "foundation_weight_kN": 200, "soil_capacity_kPa": 100,
            "base_area_m2": 10, "natural_frequency_Hz": 10, "excitation_frequency_Hz": 20,
            "allowable_vibration_velocity_mm_s": 5, "estimated_velocity_mm_s": 2}
    ok = run_calculation("industrial.machine_foundation", base)
    assert ok.passed is True
    assert ok.results["mass_ratio"] == pytest.approx(2.0, rel=1e-3)
    assert ok.results["p_avg_kPa"] == pytest.approx(30, rel=1e-3)
    assert ok.results["frequency_ratio"] == pytest.approx(2.0, rel=1e-3)
    # fe/fn=9/10=0.9 ∈ 共振开区间 (0.75,1.30) → 不通过；边界 0.75 不计共振 → 通过
    assert run_calculation("industrial.machine_foundation", dict(base, excitation_frequency_Hz=9)).passed is False
    assert run_calculation("industrial.machine_foundation", dict(base, excitation_frequency_Hz=7.5)).passed is True
    _expect_invalid("industrial.machine_foundation", base, "foundation_weight_kN")
