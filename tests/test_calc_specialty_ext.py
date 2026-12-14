"""C19/C20 金标准计算器复算（独立手算→写入断言，禁照抄实现返回值）。"""

import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation
from tenderblueprint.standards.taxonomy import get_node

INVALID = [float("nan"), float("inf"), True]
C19C20 = [
    "fire.sprinkler_hydraulics", "fire.extinguisher_config", "fire.gas_suppression",
    "mep.seismic_bracing", "hvac.cleanroom_airflow", "power.industrial_pipe_wall",
    "power.gas_pipe_hydraulics", "structural.rc_strengthening_cfrp",
    "inspection.rebound_strength", "arch.acoustics_reverberation",
    "curtainwall.glass_silicone", "curtainwall.mullion_anchor",
    "prefab.pc_lifting", "prefab.wall_brace_slab",
    "municipal.buried_pipe_load", "municipal.pipe_jacking",
    "municipal.road_subgrade", "energy.rooftop_pv_bracket",
    "energy.ev_charging_load", "municipal.sponge_runoff",
    "civil_defense.ventilation", "industrial.machine_foundation",
]
REBOUND = [32, 33, 31, 34, 30, 32, 33, 31, 34, 32, 30, 33, 31, 32, 33, 34]


def _expect_invalid(calc_id, base, key):
    for v in INVALID + [-1.0]:
        p = dict(base)
        p[key] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation(calc_id, p)


def test_registry_133_and_bidirectional():
    assert len(list_calculators()) == 133
    assert len(list_calculators(discipline="structural")) == 43
    assert len(list_calculators(discipline="safety")) == 36
    rows = {r["calc_id"]: r for r in list_calculators()}
    assert set(C19C20) <= set(rows)
    for cid in C19C20:
        for code in rows[cid]["gb_codes"]:
            assert cid in get_node(code).calc_ids, f"{cid} 的 {code} 节点未反向登记"
    # taxonomy→registry 正向：22 项均已注册
    tax_ids = set()
    for n in __import__("tenderblueprint.standards.taxonomy", fromlist=["list_nodes"]).list_nodes():
        tax_ids.update(n.calc_ids)
    assert set(C19C20) <= tax_ids


def test_sprinkler():
    base = {"hazard_level": "moderate_ii", "design_area_m2": 160, "spray_density_L_min_m2": 8,
            "provided_flow_L_s": 22, "most_remote_pressure_MPa": 0.12}
    ok = run_calculation("fire.sprinkler_hydraulics", base)
    assert ok.results["Q_req_L_s"] == pytest.approx(8 * 160 / 60, rel=1e-3)
    d = dict(base); d["hazard_level"] = "light"; d["spray_density_L_min_m2"] = 3
    assert run_calculation("fire.sprinkler_hydraulics", d).passed is False
    _expect_invalid("fire.sprinkler_hydraulics", base, "design_area_m2")


def test_extinguisher():
    base = {"hazard_level": "moderate", "protected_area_m2": 500, "extinguisher_rating_A": 3,
            "provided_count": 3, "provided_max_distance_m": 18}
    ok = run_calculation("fire.extinguisher_config", base)
    assert ok.results["Q_req_A"] == pytest.approx(0.85 * 500 / 50, rel=1e-3)
    assert ok.results["n_min"] == pytest.approx(math.ceil(8.5 / 3), rel=1e-3)
    d = dict(base); d["provided_count"] = 2
    assert run_calculation("fire.extinguisher_config", d).passed is False
    _expect_invalid("fire.extinguisher_config", base, "protected_area_m2")


def test_gas():
    base = {"agent": "HFC227", "net_volume_m3": 100, "cylinder_capacity_kg": 40,
            "provided_cylinders": 12, "provided_vent_area_m2": 0.1}
    ok = run_calculation("fire.gas_suppression", base)
    W = 1.0 * 100 * 8.5 / (0.1269 * 91.5)
    assert ok.results["W_kg"] == pytest.approx(W, rel=1e-3)
    d = dict(base); d["provided_cylinders"] = 1
    assert run_calculation("fire.gas_suppression", d).passed is False
    _expect_invalid("fire.gas_suppression", base, "net_volume_m3")


def test_seismic():
    base = {"gravity_load_kN": 10, "alpha_max": 0.2, "brace_count": 2, "brace_capacity_kN": 5,
            "anchor_shear_capacity_kN": 5, "anchor_tensile_capacity_kN": 5}
    ok = run_calculation("mep.seismic_bracing", base)
    assert ok.results["F_kN"] == pytest.approx(2.0, rel=1e-3)
    assert ok.results["N_brace_kN"] == pytest.approx(2.0 / (2 * math.sin(math.radians(45))), rel=1e-3)
    d = dict(base); d["brace_capacity_kN"] = 1
    assert run_calculation("mep.seismic_bracing", d).passed is False
    _expect_invalid("mep.seismic_bracing", base, "gravity_load_kN")


def test_cleanroom():
    base = {"iso_class": 8, "room_area_m2": 50, "room_height_m": 3,
            "provided_supply_airflow_m3_h": 4000, "positive_pressure_Pa": 12, "provided_hepa_count": 4}
    ok = run_calculation("hvac.cleanroom_airflow", base)
    assert ok.results["Q_req_m3_h"] == pytest.approx(20 * 150, rel=1e-3)
    d = dict(base); d["positive_pressure_Pa"] = 5
    assert run_calculation("hvac.cleanroom_airflow", d).passed is False
    _expect_invalid("hvac.cleanroom_airflow", base, "room_area_m2")


def test_pipe_wall():
    base = {"design_pressure_MPa": 2.0, "outer_diameter_mm": 219, "allowable_stress_MPa": 110,
            "nominal_wall_mm": 6, "provided_hydrotest_pressure_MPa": 3.0}
    ok = run_calculation("power.industrial_pipe_wall", base)
    t = 2.0 * 219 / (2 * 110 * 0.85 + 2 * 2.0 * 0.4) + 1.5
    assert ok.results["t_req_mm"] == pytest.approx(t, rel=1e-3)
    d = dict(base); d["nominal_wall_mm"] = 3
    assert run_calculation("power.industrial_pipe_wall", d).passed is False
    _expect_invalid("power.industrial_pipe_wall", base, "outer_diameter_mm")


def test_gas_pipe():
    base = {"flow_m3_h": 100, "pipe_inner_diameter_mm": 80, "pipe_length_m": 50,
            "allowable_pressure_drop_kPa": 0.5}
    ok = run_calculation("power.gas_pipe_hydraulics", base)
    A = math.pi * 0.08 ** 2 / 4
    v = (100 / 3600) / A
    assert ok.results["velocity_m_s"] == pytest.approx(v, rel=1e-3)
    assert ok.results["pressure_drop_kPa"] == pytest.approx(0.02 * (50 / 0.08) * 0.75 * v * v / 2 / 1000, rel=1e-3)
    d = dict(base); d["allowable_pressure_drop_kPa"] = 0.01
    assert run_calculation("power.gas_pipe_hydraulics", d).passed is False
    _expect_invalid("power.gas_pipe_hydraulics", base, "pipe_length_m")


def test_cfrp():
    base = {"beam_width_mm": 250, "beam_height_mm": 500, "existing_capacity_kNm": 100,
            "cfrp_area_mm2": 200, "cfrp_strength_MPa": 1500, "moment_demand_kNm": 220}
    ok = run_calculation("structural.rc_strengthening_cfrp", base)
    add = 200 * 1500 * 0.85 * 500 / 1e6
    assert ok.results["Mu_add_kNm"] == pytest.approx(add, rel=1e-3)
    assert ok.results["cfrp_strain"] == pytest.approx(1500 / 230000, rel=1e-3)
    d = dict(base); d["existing_capacity_kNm"] = 50
    assert run_calculation("structural.rc_strengthening_cfrp", d).passed is False
    _expect_invalid("structural.rc_strengthening_cfrp", base, "cfrp_strength_MPa")


def test_rebound():
    base = {"rebound_values": REBOUND, "required_strength_MPa": 15}
    ok = run_calculation("inspection.rebound_strength", base)
    mid = sorted(REBOUND)[3:13]
    Rm = sum(mid) / len(mid)
    fl = [0.9 * r ** 1.05 for r in mid]
    fm = sum(fl) / len(fl)
    sd = math.sqrt(sum((x - fm) ** 2 for x in fl) / len(fl))
    assert ok.results["Rm"] == pytest.approx(Rm, rel=1e-3)
    assert ok.results["f_est_MPa"] == pytest.approx(fm - 1.645 * sd, rel=1e-3)
    d = dict(base); d["required_strength_MPa"] = 40
    assert run_calculation("inspection.rebound_strength", d).passed is False
    with pytest.raises(EngineeringCalcError):
        run_calculation("inspection.rebound_strength", {"rebound_values": [True] * 16, "required_strength_MPa": 10})
    _expect_invalid("inspection.rebound_strength", base, "required_strength_MPa")


def test_acoustics():
    base = {"room_volume_m3": 200, "total_surface_m2": 200, "avg_absorption_coeff": 0.5,
            "target_T60_s": 1.0, "provided_partition_Rw_dB": 50, "required_partition_Rw_dB": 45}
    ok = run_calculation("arch.acoustics_reverberation", base)
    assert ok.results["T60_s"] == pytest.approx(0.161 * 200 / 100, rel=1e-3)
    d = dict(base); d["avg_absorption_coeff"] = 0.1
    assert run_calculation("arch.acoustics_reverberation", d).passed is False
    _expect_invalid("arch.acoustics_reverberation", base, "room_volume_m3")


def test_glass():
    base = {"panel_width_m": 1.5, "panel_height_m": 1.5, "glass_thickness_mm": 12,
            "wind_load_kPa": 1.0, "glass_strength_MPa": 84, "provided_glue_width_mm": 20,
            "glue_load_kN": 10}
    ok = run_calculation("curtainwall.glass_silicone", base)
    a_mm = 1500.0
    sig = 0.2874 * (1.0 / 1000.0) * a_mm * a_mm / 144.0
    w = 0.00406 * (1.0 / 1000.0) * a_mm ** 4 / (72000.0 * 12 ** 3)
    assert ok.results["glass_stress_MPa"] == pytest.approx(sig, rel=1e-3)
    assert ok.results["glass_deflection_mm"] == pytest.approx(w, rel=1e-3)
    assert ok.results["glue_width_required_mm"] == pytest.approx(10000 / (2000 * 1.5 * 0.2), rel=1e-3)
    d = dict(base); d["glass_strength_MPa"] = 4
    assert run_calculation("curtainwall.glass_silicone", d).passed is False
    _expect_invalid("curtainwall.glass_silicone", base, "glass_thickness_mm")


def test_mullion():
    base = {"span_m": 3, "line_load_kN_m": 2, "section_W_mm3": 20000, "section_I_mm4": 2000000,
            "material_f_MPa": 100, "anchor_tensile_demand_kN": 10, "anchor_shear_demand_kN": 10,
            "anchor_tensile_capacity_kN": 50, "anchor_shear_capacity_kN": 50}
    ok = run_calculation("curtainwall.mullion_anchor", base)
    M = 2 * 1000 * 3000 ** 2 / 8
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
    Fad = 1.5 * 4
    T = (50 + Fad) * 1.5 / (4 * math.sin(math.radians(60)))
    assert ok.results["adhesion_force_kN"] == pytest.approx(Fad, rel=1e-3)
    assert ok.results["sling_tension_kN"] == pytest.approx(T, rel=1e-3)
    d = dict(base); d["sling_capacity_kN"] = 5
    assert run_calculation("prefab.pc_lifting", d).passed is False
    _expect_invalid("prefab.pc_lifting", base, "contact_area_m2")


def test_wall_brace():
    base = {"wall_height_m": 3, "wall_weight_kN": 30, "wind_pressure_kPa": 0.5, "brace_count": 2,
            "brace_capacity_kN": 30, "brace_length_m": 3, "brace_section_f_MPa": 215,
            "slab_span_m": 3, "slab_load_kN_m2": 2.5, "slab_limit_deflection_mm": 30}
    ok = run_calculation("prefab.wall_brace_slab", base)
    Hw = 0.5 * 3
    Nb = Hw / (2 * math.cos(math.radians(45)))
    Iu = 1000 * 60 ** 3 / 12
    defl = 5 * 2.5 * 3000 ** 4 / (384 * 30000 * Iu) * 1000
    assert ok.results["Hw_kN_per_m"] == pytest.approx(Hw, rel=1e-3)
    assert ok.results["Nb_kN"] == pytest.approx(Nb, rel=1e-3)
    assert ok.results["slab_deflection_mm"] == pytest.approx(defl, rel=1e-3)
    d = dict(base); d["brace_count"] = 1; d["brace_capacity_kN"] = 0.5
    assert run_calculation("prefab.wall_brace_slab", d).passed is False
    _expect_invalid("prefab.wall_brace_slab", base, "wall_height_m")


def test_buried_pipe():
    base = {"outer_diameter_m": 1.0, "cover_depth_m": 2.0, "soil_unit_weight_kN_m3": 18,
            "live_load_kPa": 10, "ring_stiffness_kN_m2": 8}
    ok = run_calculation("municipal.buried_pipe_load", base)
    q = 18 * 2 + 10
    ratio = 0.1 * q / (1000 * 8 + 3 * 5000)
    assert ok.results["q_top_kPa"] == pytest.approx(q, rel=1e-3)
    assert ok.results["deflection_ratio"] == pytest.approx(ratio, rel=1e-3)
    d = dict(base); d["ring_stiffness_kN_m2"] = 0.1
    assert run_calculation("municipal.buried_pipe_load", d).passed is False
    _expect_invalid("municipal.buried_pipe_load", base, "soil_unit_weight_kN_m3")


def test_pipe_jacking():
    base = {"pipe_outer_diameter_m": 2.0, "jacking_length_m": 50, "friction_kPa": 5,
            "provided_jacking_force_kN": 2000, "reaction_wall_depth_m": 5,
            "soil_unit_weight_kN_m3": 18, "reaction_width_m": 6}
    ok = run_calculation("municipal.pipe_jacking", base)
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
    assert ok.results["Neq"] == pytest.approx(10000, rel=1e-3)
    d = dict(base); d["axle_load_kN"] = 200; d["repetitions"] = 2000000
    assert run_calculation("municipal.road_subgrade", d).passed is False
    _expect_invalid("municipal.road_subgrade", base, "estimated_deflection_mm")


def test_pv():
    base = {"wind_pressure_kPa": 0.6, "snow_load_kPa": 0.3, "dead_load_kPa": 0.5,
            "live_load_kPa": 0.2, "roof_reserve_kPa": 1.5, "panel_area_m2": 20, "bracket_dead_load_kN": 20}
    ok = run_calculation("energy.rooftop_pv_bracket", base)
    assert ok.results["q_combined_kPa"] == pytest.approx(1.2 * 0.5 + 1.4 * 0.3, rel=1e-3)
    assert ok.results["uplift_force_kN"] == pytest.approx(1.3 * 0.6 * 20, rel=1e-3)
    d = dict(base); d["roof_reserve_kPa"] = 0.5
    assert run_calculation("energy.rooftop_pv_bracket", d).passed is False
    _expect_invalid("energy.rooftop_pv_bracket", base, "panel_area_m2")


def test_ev():
    base = {"installed_power_kW": 600, "demand_factor": 0.5, "power_factor": 0.9,
            "transformer_capacity_kVA": 800, "existing_load_kVA": 200}
    ok = run_calculation("energy.ev_charging_load", base)
    assert ok.results["P_calc_kW"] == pytest.approx(300, rel=1e-3)
    assert ok.results["S_calc_kVA"] == pytest.approx(300 / 0.9, rel=1e-3)
    d = dict(base); d["transformer_capacity_kVA"] = 400
    assert run_calculation("energy.ev_charging_load", d).passed is False
    _expect_invalid("energy.ev_charging_load", base, "installed_power_kW")


def test_sponge():
    base = {"annual_runoff_control_ratio": 0.8, "design_rainfall_mm_H": 30,
            "catchment_area_ha": 2, "runoff_coeff_psi": 0.6, "provided_tank_volume_m3": 400}
    ok = run_calculation("municipal.sponge_runoff", base)
    assert ok.results["V_required_m3"] == pytest.approx(10 * 30 * 0.6 * 2, rel=1e-3)
    d = dict(base); d["provided_tank_volume_m3"] = 100
    assert run_calculation("municipal.sponge_runoff", d).passed is False
    _expect_invalid("municipal.sponge_runoff", base, "catchment_area_ha")


def test_civil_defense():
    base = {"mode": "clean", "protected_area_m2": 300, "occupant_count": 100,
            "provided_airflow_m3_h": 6000}
    ok = run_calculation("civil_defense.ventilation", base)
    assert ok.results["Q_required_m3_h"] == pytest.approx(100 * 50, rel=1e-3)
    d = dict(base); d["provided_airflow_m3_h"] = 1000
    assert run_calculation("civil_defense.ventilation", d).passed is False
    _expect_invalid("civil_defense.ventilation", base, "provided_airflow_m3_h")
    d2 = dict(base); d2["provided_airflow_m3_h"] = 6000; d2["filter_count"] = 1; d2["filter_capacity_m3_h"] = 1000
    assert run_calculation("civil_defense.ventilation", d2).passed is False


def test_machine_foundation():
    base = {"machine_weight_kN": 100, "foundation_weight_kN": 200, "soil_capacity_kPa": 100,
            "base_area_m2": 10, "natural_frequency_Hz": 10, "excitation_frequency_Hz": 20,
            "allowable_vibration_velocity_mm_s": 5, "estimated_velocity_mm_s": 2}
    ok = run_calculation("industrial.machine_foundation", base)
    assert ok.results["mass_ratio"] == pytest.approx(2.0, rel=1e-3)
    assert ok.results["p_avg_kPa"] == pytest.approx(30, rel=1e-3)
    assert ok.results["frequency_ratio"] == pytest.approx(2.0, rel=1e-3)
    d = dict(base); d["excitation_frequency_Hz"] = 10
    assert run_calculation("industrial.machine_foundation", d).passed is False
    _expect_invalid("industrial.machine_foundation", base, "foundation_weight_kN")
