"""整改修复分支独立用例（P0/P1）：手算数值 + 边界反例。"""
import math

import pytest

from tenderblueprint.engineering.calc import run_calculation
from tenderblueprint.engineering.calc.base import EngineeringCalcError


def test_formwork_T_minus10_no_crash():
    r = run_calculation("safety.formwork", {"pouring_speed_m_h": 2, "temperature_C": -10, "member_spacing_m": 0.2})
    t0 = 200.0 / (-10 + 15.0)
    assert r.results["t0_h"] == pytest.approx(t0)
    assert math.isfinite(r.results["F_kPa"])


def test_formwork_pouring_height():
    r = run_calculation("safety.formwork", {"pouring_speed_m_h": 2, "temperature_C": 25, "pouring_height_m": 1.0, "member_spacing_m": 0.2})
    assert r.results["F_kPa"] <= 24.0 * 1.0 + 1e-9


def test_anchor_pure_shear_zero_tension():
    r = run_calculation("structural.anchor_bolt", {"tensile_N": 0, "shear_N_per_bolt": 10000, "bolt_count": 4, "bolt_diameter_mm": 16})
    assert r.results["util_t"] == pytest.approx(0.0)
    assert r.passed is True
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.anchor_bolt", {"tensile_N": 0, "shear_N_per_bolt": 10000, "bolt_count": 2.5})


def test_steel_member_weak_axis():
    # I20a iy<<ix：受压时弱轴长细比更大，phi 取弱轴
    r = run_calculation("structural.steel_member", {"section_spec": "I20a", "span_m": 3, "effective_length_m": 3, "axial_load_kN": 200})
    assert r.results["lambda_y"] > r.results["lambda_x"]
    assert r.results["phi_y"] < r.results["phi_x"]


def test_anticondensation_high_humidity_fail():
    r = run_calculation("hvac.insulation_anticondensation", {"ambient_temp_C": 35, "ambient_rh_percent": 95, "pipe_inner_temp_C": 5, "insulation_thickness_mm": 5})
    assert r.passed is False
    assert r.results["t_min_mm"] > 5


def test_duct_leakage_gb50243_formula_and_zero():
    r = run_calculation("hvac.duct_leakage", {"pressure_class": "low", "duct_surface_area_m2": 100, "measured_leakage_m3_h": 0})
    exp = 0.1056 * (500 ** 0.65) * 100
    assert r.results["Q_allow_m3_h"] == pytest.approx(exp, rel=1e-6)
    assert r.passed is True


def test_control_loop_double_length_and_load():
    r = run_calculation("automation.control_loop", {"cable_length_m": 200, "cable_resistance_ohm_km": 30, "loop_resistance_ohm": 250})
    assert r.results["Rcable_ohm"] == pytest.approx(2 * 30 * 200 / 1000)
    assert r.results["Udevice_V"] == pytest.approx(24 - 0.02 * (250 + 12))


def test_valve_gas_cv_and_dp_guard():
    r = run_calculation("automation.valve_cv", {"fluid_type": "gas", "flow_m3_h": 100, "pressure_drop_bar": 0.5, "absolute_inlet_pressure_bar": 2.0, "temperature_C": 20})
    assert r.results["Cv_required"] > 0
    with pytest.raises(EngineeringCalcError):
        run_calculation("automation.valve_cv", {"fluid_type": "gas", "flow_m3_h": 100, "pressure_drop_bar": 3.0, "absolute_inlet_pressure_bar": 2.0})


def test_valve_liquid_kv_cv_relation():
    r = run_calculation("automation.valve_cv", {"fluid_type": "liquid", "flow_m3_h": 50, "density_kg_m3": 1000, "pressure_drop_bar": 1.0})
    assert r.results["Kv_required"] == pytest.approx(50.0, rel=1e-9)
    assert r.results["Cv_required"] == pytest.approx(50.0 * 1.156, rel=1e-9)


def test_ddc_zero_and_no_capacity():
    r = run_calculation("automation.ddc_io", {"ai_count": 0, "ai_capacity": 64, "ao_count": 0, "ao_capacity": 32, "di_count": 0, "di_capacity": 32, "do_count": 0, "do_capacity": 32})
    assert r.passed is True
    r2 = run_calculation("automation.ddc_io", {"ai_count": 10})
    assert r2.passed is False
    assert r2.checks[0].utilization == pytest.approx(999.0)


def test_fire_pool_zero_fail_not_crash():
    r = run_calculation("plumbing.fire_water", {"static_pressure_m": 60, "pump_head_m": 60, "design_flow_L_s": 10, "pipe_length_m": 10, "pipe_inner_diameter_mm": 100})
    assert r.passed is False


def test_winter_thermal_water_cp():
    r = run_calculation("safety.winter_concrete_thermal", {"water_per_m3_kg": 180, "cement_per_m3_kg": 350, "aggregate_temp_C": 5, "water_temp_C": 60, "ambient_temp_C": -5, "insulation_thickness_m": 0.1})
    exp = (0.92 * (350 * 15 + 1800 * 5) + 4.2 * 180 * 60) / (0.92 * (350 + 1800) + 4.2 * 180)
    assert r.results["T0_C"] == pytest.approx(exp, rel=1e-6)


def test_cantilever_rope_and_anchor_goldens():
    r = run_calculation("safety.cantilever_scaffold", {"section_spec": "I20a", "cantilever_length_m": 1.5, "anchor_length_m": 2.0, "load_kN_per_m": 8, "rope_diameter_mm": 14, "rope_angle_deg": 45})
    # M = 8000*1.5^2/2=9000 N·m；上拔力=M/La=4500N=4.5kN
    assert r.results["anchor_N_kN"] == pytest.approx(4.5, rel=1e-6)
    rope_chk = [c for c in r.checks if "安全系数" in c.name][0]
    assert rope_chk.limit == pytest.approx(6.0)


def test_hoisting_safety6_dyn_imb():
    r = run_calculation("safety.hoisting_rigging", {"lifted_weight_kN": 80, "sling_legs": 4, "sling_angle_deg": 60, "rope_diameter_mm": 20})
    exp_T = 80 * 1.1 * 1.1 / (4 * math.sin(math.radians(60)))
    assert r.results["Tleg_kN"] == pytest.approx(exp_T, rel=1e-6)
