"""C13 金标准（整改后）：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_stair_geo_pass():
    ok = run_calculation("arch.stair_geometry", {"rise_mm": 170, "tread_mm": 270, "flight_width_m": 1.1, "handrail_height_m": 0.9, "headroom_flight_m": 2.3, "headroom_landing_m": 2.1, "building_use": "residential"})
    assert ok.passed is True
    assert ok.results["comfort_mm"] == pytest.approx(610.0, rel=1e-3, abs=1e-3)


def test_stair_geo_fail():
    bad = run_calculation("arch.stair_geometry", {"rise_mm": 180, "tread_mm": 240, "flight_width_m": 0.8, "headroom_flight_m": 2.0, "headroom_landing_m": 1.9})
    assert bad.passed is False


def test_stair_geo_invalid():
    base = {"rise_mm": 170, "tread_mm": 270, "flight_width_m": 1.1}
    for v in INVALID + [-1.0]:
        p = dict(base); p["rise_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("arch.stair_geometry", p)


def test_egress_pass():
    ok = run_calculation("arch.egress_daylighting", {"occupant_count": 200, "per_100_width_m": 1.0, "provided_exit_width_m": 2.5, "provided_stair_width_m": 2.0, "egress_distance_m": 20, "max_egress_distance_m": 30, "window_area_m2": 12, "floor_area_m2": 100, "min_window_ratio": 0.1})
    assert ok.passed is True
    assert ok.results["width_required_m"] == pytest.approx(2.0, rel=1e-3, abs=1e-3)
    assert ok.results["window_ratio"] == pytest.approx(0.12, rel=1e-3, abs=1e-3)
    assert ok.results["provided_exit_width_m"] == pytest.approx(2.5, rel=1e-3, abs=1e-3)
    assert ok.results["provided_stair_width_m"] == pytest.approx(2.0, rel=1e-3, abs=1e-3)


def test_egress_fail():
    bad = run_calculation("arch.egress_daylighting", {"occupant_count": 500, "per_100_width_m": 1.0, "provided_exit_width_m": 3.0, "provided_stair_width_m": 3.0, "egress_distance_m": 40, "window_area_m2": 5, "floor_area_m2": 100})
    assert bad.passed is False


def test_egress_invalid():
    base = {"occupant_count": 200, "provided_exit_width_m": 1.5, "provided_stair_width_m": 1.2}
    for v in INVALID + [-1.0]:
        p = dict(base); p["occupant_count"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("arch.egress_daylighting", p)


def test_envelope_pass():
    ok = run_calculation("arch.envelope_u_value", {"layers": [{"thickness_m": 0.24, "lambda_W_mK": 0.8, "alpha": 2.0, "S_W_m2K": 3.26}, {"thickness_m": 0.08, "lambda_W_mK": 0.04, "alpha": 1.0, "S_W_m2K": 0.0}], "r_inner": 0.11, "r_outer": 0.04, "k_limit": 0.5, "d_limit": 0.8})
    assert ok.passed is True
    assert ok.results["R0_m2K_W"] == pytest.approx(2.30, rel=1e-3, abs=1e-3)
    assert ok.results["K_W_m2K"] == pytest.approx(0.434783, rel=1e-3, abs=1e-3)
    assert ok.results["D"] == pytest.approx(0.978, rel=1e-3, abs=1e-3)


def test_envelope_fail():
    bad = run_calculation("arch.envelope_u_value", {"layers": [{"thickness_m": 0.12, "lambda_W_mK": 0.8}], "k_limit": 0.5})
    assert bad.passed is False


def test_envelope_invalid():
    base = {"layers": [{"thickness_m": 0.24, "lambda_W_mK": 0.8}], "k_limit": 0.5}
    for v in INVALID + [-1.0]:
        p = dict(base); p["k_limit"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("arch.envelope_u_value", p)


def test_psychro_pass():
    ok = run_calculation("hvac.psychrometrics", {"pressure_kPa": 101.325, "dry_bulb_C": 26, "rh_percent": 50, "supply_temp_C": 14, "supply_rh_percent": 80, "airflow_m3_h": 3600})
    assert ok.passed is True
    assert ok.results["Ps_kPa"] == pytest.approx(3.355235, rel=1e-3, abs=1e-3)
    assert ok.results["d_g_kg"] == pytest.approx(10.471369, rel=1e-3, abs=1e-3)
    assert ok.results["h_kJ_kg"] == pytest.approx(52.851289, rel=1e-3, abs=1e-3)
    assert ok.results["coil_load_kW"] == pytest.approx(21.716890, rel=1e-3, abs=1e-3)


def test_psychro_fail():
    bad = run_calculation("hvac.psychrometrics", {"dry_bulb_C": 35, "rh_percent": 80, "supply_temp_C": 40, "supply_rh_percent": 90, "airflow_m3_h": 1000})
    assert bad.passed is False


def test_psychro_invalid():
    base = {"dry_bulb_C": 26, "rh_percent": 50}
    for v in INVALID + [-999.0]:
        p = dict(base); p["dry_bulb_C"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("hvac.psychrometrics", p)


def test_smoke_pass():
    ok = run_calculation("hvac.smoke_control", {"door_area_m2": 1.8, "door_count": 2, "stair_volume_m3_h": 12000, "smoke_area_m2": 500, "smoke_volume_m3_h": 35000, "makeup_volume_m3_h": 18000})
    assert ok.passed is True
    assert ok.results["L1_required_m3_h"] == pytest.approx(9072.0, rel=1e-3, abs=1e-3)
    assert ok.results["L_press_required_m3_h"] == pytest.approx(11340.0, rel=1e-3, abs=1e-3)
    assert ok.results["L_smoke_required_m3_h"] == pytest.approx(30000.0, rel=1e-3, abs=1e-3)
    assert ok.results["door_velocity_m_s"] == pytest.approx(0.925926, rel=1e-3, abs=1e-3)


def test_smoke_fail():
    bad = run_calculation("hvac.smoke_control", {"door_area_m2": 1.8, "door_count": 1, "stair_volume_m3_h": 2000, "smoke_area_m2": 500, "smoke_volume_m3_h": 8000, "makeup_volume_m3_h": 2000})
    assert bad.passed is False


def test_smoke_invalid():
    base = {"door_area_m2": 1.8, "door_count": 2, "stair_volume_m3_h": 11000}
    for v in INVALID + [-1.0]:
        p = dict(base); p["door_area_m2"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("hvac.smoke_control", p)


def test_radiator_pass():
    ok = run_calculation("hvac.radiator_floor_heating", {"mode": "radiator", "room_load_kW": 2.0, "mean_temp_diff_K": 64.5, "single_radiator_kW": 0.15, "correction_factor": 1.0})
    assert ok.passed is True
    assert ok.results["q_single_corrected_kW"] == pytest.approx(0.15, rel=1e-3, abs=1e-3)
    assert ok.results["n_required"] == pytest.approx(13.333333, rel=1e-3, abs=1e-3)
    assert ok.results["n_ceil"] == pytest.approx(14.0, rel=1e-3, abs=1e-3)


def test_radiator_provided_count_fail():
    bad = run_calculation("hvac.radiator_floor_heating", {"mode": "radiator", "room_load_kW": 2.0, "mean_temp_diff_K": 64.5, "single_radiator_kW": 0.15, "provided_count": 10})
    assert bad.passed is False


def test_floor_pass():
    ok = run_calculation("hvac.radiator_floor_heating", {"mode": "floor", "room_load_kW": 2.0, "floor_area_m2": 100, "surface_temp_C": 26, "room_temp_C": 18, "loop_length_m": 80, "water_temp_in_C": 45, "water_temp_out_C": 35})
    assert ok.passed is True
    assert ok.results["q_floor_W_m2"] == pytest.approx(87.8545, rel=1e-3, abs=1e-3)
    assert ok.results["Q_floor_kW"] == pytest.approx(8.7854, rel=1e-3, abs=1e-3)


def test_floor_fail():
    bad = run_calculation("hvac.radiator_floor_heating", {"mode": "floor", "room_load_kW": 5.0, "floor_area_m2": 20, "surface_temp_C": 30, "loop_length_m": 150})
    assert bad.passed is False


def test_radiator_invalid():
    base = {"mode": "radiator", "room_load_kW": 2.0, "mean_temp_diff_K": 64.5, "single_radiator_kW": 0.15}
    for v in INVALID + [-1.0]:
        p = dict(base); p["room_load_kW"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("hvac.radiator_floor_heating", p)
