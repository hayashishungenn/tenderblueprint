"""C3/C5 金标准：pass/fail 双向 + 独立手算数值 approx 断言 + 非法输入拒绝。"""
import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation


def test_hvac_duct_hydraulics_pass_and_fail():
    ok = run_calculation('hvac.duct_hydraulics', {'airflow_m3_h': 5000, 'duct_width_mm': 500, 'duct_height_mm': 400, 'duct_length_m': 20, 'fan_total_pressure_Pa': 500})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['De_mm'] == pytest.approx(488.119853, rel=1e-3, abs=1e-3)
    assert ok.results['v_m_s'] == pytest.approx(6.944444, rel=1e-3, abs=1e-3)
    bad = run_calculation('hvac.duct_hydraulics', {'airflow_m3_h': 20000, 'duct_width_mm': 320, 'duct_height_mm': 250, 'duct_length_m': 50, 'fan_total_pressure_Pa': 300})
    assert bad.passed is False

def test_hvac_water_hydraulics_pass_and_fail():
    ok = run_calculation('hvac.water_hydraulics', {'flow_m3_h': 50, 'pipe_inner_diameter_mm': 100, 'pipe_length_m': 50, 'pump_head_m': 30, 'static_lift_m': 10})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['v_m_s'] == pytest.approx(1.768388, rel=1e-3, abs=1e-3)
    assert ok.results['h_friction_m'] == pytest.approx(1.593882, rel=1e-3, abs=1e-3)
    bad = run_calculation('hvac.water_hydraulics', {'flow_m3_h': 300, 'pipe_inner_diameter_mm': 65, 'pipe_length_m': 100, 'pump_head_m': 20, 'static_lift_m': 10})
    assert bad.passed is False

def test_hvac_load_airflow_pass_and_fail():
    ok = run_calculation('hvac.load_airflow', {'room_area_m2': 200, 'room_height_m': 3, 'cooling_load_kW': 20, 'supply_deltaT_K': 10, 'outlet_area_m2': 0.8})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['airflow_m3_h'] == pytest.approx(5970.149254, rel=1e-3, abs=1e-3)
    assert ok.results['ACH_per_h'] == pytest.approx(9.950249, rel=1e-3, abs=1e-3)
    bad = run_calculation('hvac.load_airflow', {'room_area_m2': 50, 'room_height_m': 3, 'cooling_load_kW': 40, 'supply_deltaT_K': 6, 'outlet_area_m2': 0.05})
    assert bad.passed is False

def test_hvac_insulation_anticondensation_pass_and_fail():
    ok = run_calculation('hvac.insulation_anticondensation', {'ambient_temp_C': 30, 'ambient_rh_percent': 80, 'pipe_inner_temp_C': 7, 'insulation_thickness_mm': 30})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['dewpoint_C'] == pytest.approx(26.160405, rel=1e-3, abs=1e-3)
    assert ok.results['t_min_mm'] == pytest.approx(27.446183, rel=1e-3, abs=1e-3)
    bad = run_calculation('hvac.insulation_anticondensation', {'ambient_temp_C': 35, 'ambient_rh_percent': 90, 'pipe_inner_temp_C': 5, 'insulation_thickness_mm': 5})
    assert bad.passed is False

def test_hvac_duct_leakage_pass_and_fail():
    ok = run_calculation('hvac.duct_leakage', {'pressure_class': 'low', 'duct_surface_area_m2': 100, 'measured_leakage_m3_h': 30})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Q_allow_m3_h'] == pytest.approx(599.783371, rel=1e-3, abs=1e-3)
    assert ok.results['q_allow_per_m2'] == pytest.approx(5.997834, rel=1e-3, abs=1e-3)
    bad = run_calculation('hvac.duct_leakage', {'pressure_class': 'high', 'duct_surface_area_m2': 100, 'measured_leakage_m3_h': 300})
    assert bad.passed is False

def test_electrical_temp_power_pass_and_fail():
    ok = run_calculation('electrical.temp_power', {'installed_power_kW': 200, 'demand_factor': 0.6, 'power_factor': 0.85, 'transformer_capacity_kVA': 400})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Pj_kW'] == pytest.approx(120.0, rel=1e-3, abs=1e-3)
    assert ok.results['Qj_kvar'] == pytest.approx(74.369321, rel=1e-3, abs=1e-3)
    bad = run_calculation('electrical.temp_power', {'installed_power_kW': 500, 'demand_factor': 0.8, 'power_factor': 0.8, 'transformer_capacity_kVA': 400})
    assert bad.passed is False

def test_electrical_cable_sizing_pass_and_fail():
    ok = run_calculation('electrical.cable_sizing', {'section_mm2': 95, 'load_current_A': 150, 'length_m': 50, 'correction_factor': 0.85})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Iz_A'] == pytest.approx(212.5, rel=1e-3, abs=1e-3)
    assert ok.results['dU_percent'] == pytest.approx(0.704874, rel=1e-3, abs=1e-3)
    bad = run_calculation('electrical.cable_sizing', {'section_mm2': 10, 'load_current_A': 120, 'length_m': 200, 'correction_factor': 0.85})
    assert bad.passed is False

def test_electrical_grounding_pass_and_fail():
    ok = run_calculation('electrical.grounding', {'soil_resistivity_ohm_m': 100, 'rod_length_m': 2.5, 'rod_diameter_m': 0.05, 'rod_count': 10, 'target_resistance_ohm': 10})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['R_single_ohm'] == pytest.approx(31.77665, rel=1e-3, abs=1e-3)
    assert ok.results['R_total_ohm'] == pytest.approx(6.620135, rel=1e-3, abs=1e-3)
    bad = run_calculation('electrical.grounding', {'soil_resistivity_ohm_m': 500, 'rod_length_m': 2.5, 'rod_diameter_m': 0.05, 'rod_count': 2, 'target_resistance_ohm': 10})
    assert bad.passed is False

def test_electrical_lighting_pass_and_fail():
    ok = run_calculation('electrical.lighting', {'room_area_m2': 100, 'target_illuminance_lx': 300, 'utilization_factor': 0.6, 'maintenance_factor': 0.8, 'lamp_lumens_lm': 4000, 'lamp_count': 20})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Eavg_lx'] == pytest.approx(384.0, rel=1e-3, abs=1e-3)
    assert ok.results['N_required'] == pytest.approx(15.625, rel=1e-3, abs=1e-3)
    bad = run_calculation('electrical.lighting', {'room_area_m2': 100, 'target_illuminance_lx': 500, 'utilization_factor': 0.5, 'maintenance_factor': 0.7, 'lamp_lumens_lm': 2000, 'lamp_count': 5})
    assert bad.passed is False

def test_electrical_tray_fill_pass_and_fail():
    ok = run_calculation('electrical.tray_fill', {'tray_width_mm': 300, 'tray_depth_mm': 100, 'cable_outer_diameter_mm': 20, 'cable_count': 10, 'cable_weight_kg_m': 1.0})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['fill_percent'] == pytest.approx(10.471976, rel=1e-3, abs=1e-3)
    assert ok.results['load_kg_m'] == pytest.approx(10.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('electrical.tray_fill', {'tray_width_mm': 200, 'tray_depth_mm': 50, 'cable_outer_diameter_mm': 30, 'cable_count': 15, 'cable_weight_kg_m': 2.0})
    assert bad.passed is False

def test_plumbing_water_supply_pass_and_fail():
    ok = run_calculation('plumbing.water_supply', {'fixture_count_or_flow_L_s': 2, 'simultaneous_percent': 100, 'pipe_inner_diameter_mm': 50, 'pipe_length_m': 30, 'available_pressure_m': 30, 'fixture_min_pressure_m': 10})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['q_L_s'] == pytest.approx(2.0, rel=1e-3, abs=1e-3)
    assert ok.results['v_m_s'] == pytest.approx(1.018592, rel=1e-3, abs=1e-3)
    bad = run_calculation('plumbing.water_supply', {'fixture_count_or_flow_L_s': 20, 'simultaneous_percent': 100, 'pipe_inner_diameter_mm': 32, 'pipe_length_m': 80, 'available_pressure_m': 30, 'fixture_min_pressure_m': 10})
    assert bad.passed is False

def test_plumbing_drainage_pass_and_fail():
    ok = run_calculation('plumbing.drainage', {'flow_L_s': 8, 'pipe_inner_diameter_mm': 150, 'slope_percent': 2})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['V_full_m_s'] == pytest.approx(1.218781, rel=1e-3, abs=1e-3)
    assert ok.results['Q_full_m3_s'] == pytest.approx(0.021538, rel=1e-3, abs=1e-3)
    bad = run_calculation('plumbing.drainage', {'flow_L_s': 30, 'pipe_inner_diameter_mm': 100, 'slope_percent': 1})
    assert bad.passed is False

def test_plumbing_fire_water_pass_and_fail():
    ok = run_calculation('plumbing.fire_water', {'static_pressure_m': 60, 'design_flow_L_s': 20, 'pipe_length_m': 50, 'pipe_inner_diameter_mm': 150, 'elevation_m': 20, 'pool_volume_m3': 200, 'required_volume_m3': 150})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['hf_m'] == pytest.approx(0.7746, rel=1e-3, abs=1e-3)
    assert ok.results['H_required_m'] == pytest.approx(45.7746, rel=1e-3, abs=1e-3)
    bad = run_calculation('plumbing.fire_water', {'static_pressure_m': 30, 'design_flow_L_s': 30, 'pipe_length_m': 100, 'pipe_inner_diameter_mm': 100, 'elevation_m': 30, 'pool_volume_m3': 50, 'required_volume_m3': 150})
    assert bad.passed is False

def test_plumbing_pressure_test_pass_and_fail():
    ok = run_calculation('plumbing.pressure_test', {'design_pressure_MPa': 0.8, 'test_pressure_MPa': 1.2, 'pipe_inner_diameter_mm': 100, 'flushing_velocity_m_s': 2.0, 'flushing_flow_m3_h': 60})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Pt_required_MPa'] == pytest.approx(1.2, rel=1e-3, abs=1e-3)
    assert ok.results['Q_flush_min_m3_h'] == pytest.approx(42.411501, rel=1e-3, abs=1e-3)
    bad = run_calculation('plumbing.pressure_test', {'design_pressure_MPa': 0.8, 'test_pressure_MPa': 0.8, 'pipe_inner_diameter_mm': 100, 'flushing_velocity_m_s': 1.0, 'flushing_flow_m3_h': 10})
    assert bad.passed is False

def test_power_steam_expansion_pass_and_fail():
    ok = run_calculation('power.steam_expansion', {'pipe_length_m': 50, 'temp_low_C': 20, 'temp_high_C': 200, 'compensator_capacity_m': 0.2, 'allowable_thrust_kN': 200})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['dL_m'] == pytest.approx(0.108, rel=1e-3, abs=1e-3)
    assert ok.results['dL_total_m'] == pytest.approx(0.108, rel=1e-3, abs=1e-3)
    bad = run_calculation('power.steam_expansion', {'pipe_length_m': 100, 'temp_low_C': 20, 'temp_high_C': 300, 'compensator_capacity_m': 0.1})
    assert bad.passed is False

def test_power_compressed_air_pass_and_fail():
    ok = run_calculation('power.compressed_air', {'flow_m3_min': 10, 'pipe_inner_diameter_mm': 80, 'pressure_bar': 7, 'pipe_length_m': 100})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['v_m_s'] == pytest.approx(4.448298, rel=1e-3, abs=1e-3)
    assert ok.results['dP_bar'] == pytest.approx(0.023839, rel=1e-3, abs=1e-3)
    bad = run_calculation('power.compressed_air', {'flow_m3_min': 30, 'pipe_inner_diameter_mm': 50, 'pressure_bar': 7, 'pipe_length_m': 200})
    assert bad.passed is False

def test_power_pipe_support_span_pass_and_fail():
    ok = run_calculation('power.pipe_support_span', {'pipe_outer_diameter_mm': 114, 'pipe_wall_mm': 4, 'span_m': 3, 'pipe_weight_kg_m': 30, 'medium_weight_kg_m': 10, 'insulation_weight_kg_m': 5})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['sigma_MPa'] == pytest.approx(13.52188, rel=1e-3, abs=1e-3)
    assert ok.results['deflection_mm'] == pytest.approx(1.079608, rel=1e-3, abs=1e-3)
    bad = run_calculation('power.pipe_support_span', {'pipe_outer_diameter_mm': 89, 'pipe_wall_mm': 4, 'span_m': 8, 'pipe_weight_kg_m': 30, 'medium_weight_kg_m': 20, 'water_weight_kg_m': 10})
    assert bad.passed is False

def test_automation_valve_cv_pass_and_fail():
    ok = run_calculation('automation.valve_cv', {'fluid_type': 'liquid', 'flow_m3_h': 50, 'density_kg_m3': 1000, 'pressure_drop_bar': 1.0, 'selected_cv': 60, 'valve_authority': 0.35})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Cv_required'] == pytest.approx(57.8, rel=1e-3, abs=1e-3)
    assert ok.results['Kv_required'] == pytest.approx(50.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('automation.valve_cv', {'fluid_type': 'liquid', 'flow_m3_h': 100, 'density_kg_m3': 1000, 'pressure_drop_bar': 1.0, 'selected_cv': 30, 'valve_authority': 0.1})
    assert bad.passed is False

def test_automation_control_loop_pass_and_fail():
    ok = run_calculation('automation.control_loop', {'cable_length_m': 200, 'panel_total_power_W': 200, 'panel_supply_capacity_W': 480})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Rcable_ohm'] == pytest.approx(12.0, rel=1e-3, abs=1e-3)
    assert ok.results['Rtotal_ohm'] == pytest.approx(262.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('automation.control_loop', {'cable_length_m': 1000, 'panel_total_power_W': 600, 'panel_supply_capacity_W': 480})
    assert bad.passed is False

def test_automation_ups_battery_pass_and_fail():
    ok = run_calculation('automation.ups_battery', {'load_power_kW': 10, 'power_factor': 0.9, 'ups_capacity_kVA': 40, 'backup_hours': 1, 'battery_voltage_V': 192, 'battery_capacity_Ah': 200})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['S_load_kVA'] == pytest.approx(11.111111, rel=1e-3, abs=1e-3)
    assert ok.results['Ah_required'] == pytest.approx(72.337963, rel=1e-3, abs=1e-3)
    bad = run_calculation('automation.ups_battery', {'load_power_kW': 35, 'power_factor': 0.8, 'ups_capacity_kVA': 40, 'backup_hours': 2, 'battery_voltage_V': 96, 'battery_capacity_Ah': 50})
    assert bad.passed is False

def test_automation_ddc_io_pass_and_fail():
    ok = run_calculation('automation.ddc_io', {'ai_count': 40, 'ai_capacity': 64, 'ao_count': 20, 'ao_capacity': 32, 'di_count': 60, 'di_capacity': 96, 'do_count': 40, 'do_capacity': 64, 'spare_percent': 20})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['total_used'] == pytest.approx(160.0, rel=1e-3, abs=1e-3)
    assert ok.results['total_capacity'] == pytest.approx(256.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('automation.ddc_io', {'ai_count': 60, 'ai_capacity': 64, 'ao_count': 20, 'ao_capacity': 32, 'di_count': 60, 'di_capacity': 96, 'do_count': 40, 'do_capacity': 64, 'spare_percent': 20})
    assert bad.passed is False

INVALID_VALUES = [float('nan'), float('inf'), True]


def test_hvac_duct_hydraulics_invalid_inputs():
    base = {'airflow_m3_h': 5000, 'duct_width_mm': 500, 'duct_height_mm': 400, 'duct_length_m': 20, 'fan_total_pressure_Pa': 500}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['airflow_m3_h'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('hvac.duct_hydraulics', p)

def test_hvac_water_hydraulics_invalid_inputs():
    base = {'flow_m3_h': 50, 'pipe_inner_diameter_mm': 100, 'pipe_length_m': 50, 'pump_head_m': 30, 'static_lift_m': 10}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['flow_m3_h'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('hvac.water_hydraulics', p)

def test_hvac_load_airflow_invalid_inputs():
    base = {'room_area_m2': 200, 'room_height_m': 3, 'cooling_load_kW': 20, 'supply_deltaT_K': 10, 'outlet_area_m2': 0.8}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['room_area_m2'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('hvac.load_airflow', p)

def test_hvac_insulation_anticondensation_invalid_inputs():
    base = {'ambient_temp_C': 30, 'ambient_rh_percent': 80, 'pipe_inner_temp_C': 7, 'insulation_thickness_mm': 30}
    # ambient_temp_C 的 -1.0 为合法温度，改用越界 -999
    for bad_v in INVALID_VALUES + [-999.0]:
        p = dict(base)
        p['ambient_temp_C'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('hvac.insulation_anticondensation', p)

def test_hvac_duct_leakage_invalid_inputs():
    base = {'pressure_class': 'low', 'duct_surface_area_m2': 100, 'measured_leakage_m3_h': 30}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['duct_surface_area_m2'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('hvac.duct_leakage', p)

def test_electrical_temp_power_invalid_inputs():
    base = {'installed_power_kW': 200, 'demand_factor': 0.6, 'power_factor': 0.85, 'transformer_capacity_kVA': 400}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['installed_power_kW'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('electrical.temp_power', p)

def test_electrical_cable_sizing_invalid_inputs():
    base = {'section_mm2': 95, 'load_current_A': 150, 'length_m': 50, 'correction_factor': 0.85}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['section_mm2'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('electrical.cable_sizing', p)

def test_electrical_grounding_invalid_inputs():
    base = {'soil_resistivity_ohm_m': 100, 'rod_length_m': 2.5, 'rod_diameter_m': 0.05, 'rod_count': 10, 'target_resistance_ohm': 10}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['soil_resistivity_ohm_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('electrical.grounding', p)

def test_electrical_lighting_invalid_inputs():
    base = {'room_area_m2': 100, 'target_illuminance_lx': 300, 'utilization_factor': 0.6, 'maintenance_factor': 0.8, 'lamp_lumens_lm': 4000, 'lamp_count': 20}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['room_area_m2'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('electrical.lighting', p)

def test_electrical_tray_fill_invalid_inputs():
    base = {'tray_width_mm': 300, 'tray_depth_mm': 100, 'cable_outer_diameter_mm': 20, 'cable_count': 10, 'cable_weight_kg_m': 1.0}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['tray_width_mm'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('electrical.tray_fill', p)

def test_plumbing_water_supply_invalid_inputs():
    base = {'fixture_count_or_flow_L_s': 2, 'simultaneous_percent': 100, 'pipe_inner_diameter_mm': 50, 'pipe_length_m': 30, 'available_pressure_m': 30, 'fixture_min_pressure_m': 10}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['fixture_count_or_flow_L_s'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('plumbing.water_supply', p)

def test_plumbing_drainage_invalid_inputs():
    base = {'flow_L_s': 8, 'pipe_inner_diameter_mm': 150, 'slope_percent': 2}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['flow_L_s'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('plumbing.drainage', p)

def test_plumbing_fire_water_invalid_inputs():
    base = {'static_pressure_m': 60, 'design_flow_L_s': 20, 'pipe_length_m': 50, 'pipe_inner_diameter_mm': 150, 'elevation_m': 20, 'pool_volume_m3': 200, 'required_volume_m3': 150}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['static_pressure_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('plumbing.fire_water', p)

def test_plumbing_pressure_test_invalid_inputs():
    base = {'design_pressure_MPa': 0.8, 'test_pressure_MPa': 1.2, 'pipe_inner_diameter_mm': 100, 'flushing_velocity_m_s': 2.0, 'flushing_flow_m3_h': 60}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['design_pressure_MPa'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('plumbing.pressure_test', p)

def test_power_steam_expansion_invalid_inputs():
    base = {'pipe_length_m': 50, 'temp_low_C': 20, 'temp_high_C': 200, 'compensator_capacity_m': 0.2, 'allowable_thrust_kN': 200}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['pipe_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('power.steam_expansion', p)

def test_power_compressed_air_invalid_inputs():
    base = {'flow_m3_min': 10, 'pipe_inner_diameter_mm': 80, 'pressure_bar': 7, 'pipe_length_m': 100}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['flow_m3_min'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('power.compressed_air', p)

def test_power_pipe_support_span_invalid_inputs():
    base = {'pipe_outer_diameter_mm': 114, 'pipe_wall_mm': 4, 'span_m': 3, 'pipe_weight_kg_m': 30, 'medium_weight_kg_m': 10, 'insulation_weight_kg_m': 5}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['pipe_outer_diameter_mm'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('power.pipe_support_span', p)

def test_automation_valve_cv_invalid_inputs():
    base = {'fluid_type': 'liquid', 'flow_m3_h': 50, 'density_kg_m3': 1000, 'pressure_drop_bar': 1.0, 'selected_cv': 60, 'valve_authority': 0.35}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['flow_m3_h'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('automation.valve_cv', p)

def test_automation_control_loop_invalid_inputs():
    base = {'cable_length_m': 200, 'panel_total_power_W': 200, 'panel_supply_capacity_W': 480}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['cable_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('automation.control_loop', p)

def test_automation_ups_battery_invalid_inputs():
    base = {'load_power_kW': 10, 'power_factor': 0.9, 'ups_capacity_kVA': 40, 'backup_hours': 1, 'battery_voltage_V': 192, 'battery_capacity_Ah': 200}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['load_power_kW'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('automation.ups_battery', p)

def test_automation_ddc_io_invalid_inputs():
    base = {'ai_count': 40, 'ai_capacity': 64, 'ao_count': 20, 'ao_capacity': 32, 'di_count': 60, 'di_capacity': 96, 'do_count': 40, 'do_capacity': 64, 'spare_percent': 20}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['ai_count'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('automation.ddc_io', p)
