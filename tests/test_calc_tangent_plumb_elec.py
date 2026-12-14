"""C14 金标准：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_storm_pass():
    ok = run_calculation("plumbing.stormwater_runoff", {"A1": 1600, "C": 0.75, "n_exp": 0.6, "b_param": 8, "return_period_years": 2, "rain_duration_min": 15, "runoff_coeff": 0.6, "catchment_ha": 0.01, "pipe_diameter_mm": 600, "slope_percent": 1.0, "mannings_n": 0.013})
    assert ok.passed is True
    assert ok.results["q_L_s_ha"] == pytest.approx(49912.534667, rel=1e-3, abs=1e-3)
    assert ok.results["Q_L_s"] == pytest.approx(299.475208, rel=1e-3, abs=1e-3)
    assert ok.results["Q_full_L_s"] == pytest.approx(614.011543, rel=1e-3, abs=1e-3)


def test_storm_fail():
    bad = run_calculation("plumbing.stormwater_runoff", {"A1": 2000, "C": 0.8, "n_exp": 0.6, "b_param": 8, "return_period_years": 2, "rain_duration_min": 15, "runoff_coeff": 0.7, "catchment_ha": 1.0, "pipe_diameter_mm": 300, "slope_percent": 1.0})
    assert bad.passed is False


def test_storm_invalid():
    base = {"A1": 1600, "return_period_years": 2, "rain_duration_min": 15, "runoff_coeff": 0.6, "catchment_ha": 0.05, "pipe_diameter_mm": 600, "slope_percent": 1.0}
    for v in INVALID + [-1.0]:
        p = dict(base); p["catchment_ha"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("plumbing.stormwater_runoff", p)


def test_roof_pass():
    ok = run_calculation("plumbing.roof_rainwater", {"roof_area_m2": 600, "rainfall_intensity_mm_min": 2.0, "hopper_capacity_L_s": 8, "hopper_count": 4, "riser_max_L_s": 12, "riser_count": 2})
    assert ok.passed is True
    assert ok.results["Q_design_L_s"] == pytest.approx(20.0, rel=1e-3, abs=1e-3)
    assert ok.results["hopper_total_L_s"] == pytest.approx(32.0, rel=1e-3, abs=1e-3)
    assert ok.results["riser_total_L_s"] == pytest.approx(24.0, rel=1e-3, abs=1e-3)


def test_roof_fail():
    bad = run_calculation("plumbing.roof_rainwater", {"roof_area_m2": 1200, "rainfall_intensity_mm_min": 3.0, "hopper_capacity_L_s": 8, "hopper_count": 2, "riser_max_L_s": 12, "riser_count": 1})
    assert bad.passed is False


def test_roof_invalid():
    base = {"roof_area_m2": 600, "rainfall_intensity_mm_min": 2.0, "hopper_count": 4, "riser_count": 2}
    for v in INVALID + [-1.0]:
        p = dict(base); p["roof_area_m2"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("plumbing.roof_rainwater", p)


def test_septic_pass():
    ok = run_calculation("plumbing.septic_grease_tank", {"mode": "septic", "user_count": 100, "quota_L_person_d": 40, "retention_h": 24, "cleaning_days": 180, "sludge_rate_L_person_a": 30, "septic_volume_m3": 10})
    assert ok.passed is True
    assert ok.results["V_sewage_m3"] == pytest.approx(4.0, rel=1e-3, abs=1e-3)
    assert ok.results["V_sludge_m3"] == pytest.approx(1.479452, rel=1e-3, abs=1e-3)
    assert ok.results["V_req_m3"] == pytest.approx(5.479452, rel=1e-3, abs=1e-3)


def test_septic_fail():
    bad = run_calculation("plumbing.septic_grease_tank", {"mode": "septic", "user_count": 500, "quota_L_person_d": 40, "retention_h": 24, "cleaning_days": 180, "septic_volume_m3": 5})
    assert bad.passed is False


def test_septic_invalid():
    base = {"mode": "septic", "user_count": 100, "quota_L_person_d": 40, "septic_volume_m3": 10}
    for v in INVALID + [-1.0]:
        p = dict(base); p["user_count"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("plumbing.septic_grease_tank", p)


def test_hotwater_pass():
    ok = run_calculation("plumbing.hot_water_demand", {"user_count": 100, "quota_L_person_d": 40, "hot_ratio_percent": 100, "cold_temp_C": 10, "hot_temp_C": 60, "hours_per_day": 10, "tank_volume_m3": 3, "heater_capacity_kW": 30})
    assert ok.passed is True
    assert ok.results["Qh_kW"] == pytest.approx(23.261111, rel=1e-3, abs=1e-3)
    assert ok.results["q_rh_L_h"] == pytest.approx(400.0, rel=1e-3, abs=1e-3)
    assert ok.results["V_req_m3"] == pytest.approx(2.0, rel=1e-3, abs=1e-3)


def test_hotwater_fail():
    bad = run_calculation("plumbing.hot_water_demand", {"user_count": 200, "quota_L_person_d": 50, "cold_temp_C": 10, "hot_temp_C": 70, "tank_volume_m3": 1, "heater_capacity_kW": 10})
    assert bad.passed is False


def test_hotwater_invalid():
    base = {"user_count": 100, "cold_temp_C": 10, "hot_temp_C": 60}
    for v in INVALID + [-1.0]:
        p = dict(base); p["user_count"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("plumbing.hot_water_demand", p)


def test_lightning_pass():
    ok = run_calculation("electrical.lightning_risk", {"length_m": 40, "width_m": 20, "height_m": 30, "thunder_days_per_year": 40, "building_type": "ordinary"})
    assert ok.passed is True
    assert ok.results["Ng_per_km2_a"] == pytest.approx(4.0, rel=1e-3, abs=1e-3)
    assert ok.results["Ae_m2"] == pytest.approx(37046.900494, rel=1e-3, abs=1e-3)
    assert ok.results["N_per_year"] == pytest.approx(0.148188, rel=1e-3, abs=1e-3)


def test_lightning_fail():
    bad = run_calculation("electrical.lightning_risk", {"length_m": 80, "width_m": 40, "height_m": 60, "thunder_days_per_year": 60, "building_type": "ordinary"})
    assert bad.passed is False


def test_lightning_invalid():
    base = {"length_m": 40, "width_m": 20, "height_m": 30, "thunder_days_per_year": 40}
    for v in INVALID + [-1.0]:
        p = dict(base); p["length_m"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("electrical.lightning_risk", p)


def test_reactive_pass():
    ok = run_calculation("electrical.reactive_short_circuit", {"active_power_kW": 200, "pf_before": 0.8, "pf_after": 0.95, "transformer_kVA": 400, "uk_percent": 4, "voltage_V": 400, "line_length_m": 50, "line_section_mm2": 95, "breaker_Iset_A": 200, "breaker_Icu_kA": 25})
    assert ok.passed is True
    assert ok.results["Qc_kvar"] == pytest.approx(84.263179, rel=1e-3, abs=1e-3)
    assert ok.results["Ik3_A"] == pytest.approx(10488.247368, rel=1e-3, abs=1e-3)
    assert ok.results["S_after_kVA"] == pytest.approx(210.526316, rel=1e-3, abs=1e-3)


def test_reactive_fail():
    bad = run_calculation("electrical.reactive_short_circuit", {"active_power_kW": 300, "pf_before": 0.7, "pf_after": 0.95, "transformer_kVA": 250, "breaker_Iset_A": 800, "breaker_Icu_kA": 5})
    assert bad.passed is False


def test_reactive_invalid():
    base = {"active_power_kW": 200, "pf_before": 0.8, "pf_after": 0.95}
    for v in INVALID + [-1.0]:
        p = dict(base); p["active_power_kW"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("electrical.reactive_short_circuit", p)
