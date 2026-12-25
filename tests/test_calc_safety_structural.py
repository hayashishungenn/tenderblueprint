"""C3/C5 金标准：pass/fail 双向 + 独立手算数值 approx 断言 + 非法输入拒绝。"""
import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation


def test_safety_scaffold_fastener_pass_and_fail():
    ok = run_calculation('safety.scaffold_fastener', {'height_m': 8, 'step_m': 1.8, 'longitudinal_spacing_m': 1.5, 'transverse_spacing_m': 1.0, 'tube_spec': 'P48.3x3.6', 'vertical_load_kN_per_m2': 2.0, 'wind_pressure_kPa': 0.3, 'gk_kN_per_m': 0.35, 'tie_spacing_m': 3.6, 'foundation_capacity_kPa': 300})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_small_Nm'] == pytest.approx(793.75, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_small_MPa'] == pytest.approx(150.903042, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.scaffold_fastener', {'height_m': 12, 'step_m': 1.8, 'longitudinal_spacing_m': 1.5, 'transverse_spacing_m': 1.0, 'tube_spec': 'P48.3x3.2', 'vertical_load_kN_per_m2': 12.0, 'wind_pressure_kPa': 0.3, 'gk_kN_per_m': 0.35, 'tie_spacing_m': 3.6, 'foundation_capacity_kPa': 200})
    assert bad.passed is False

def test_safety_scaffold_disklock_pass_and_fail():
    ok = run_calculation('safety.scaffold_disklock', {'height_m': 6, 'step_m': 1.5, 'tube_spec': 'P60.3x3.2', 'axial_load_kN': 25, 'wind_pressure_kPa': 0.3, 'leveling_jack_capacity_kN': 30, 'width_m': 3.0})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['lambda'] == pytest.approx(111.386139, rel=1e-3, abs=1e-3)
    assert ok.results['phi'] == pytest.approx(0.353671, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.scaffold_disklock', {'height_m': 12, 'step_m': 1.5, 'tube_spec': 'P48.3x3.2', 'axial_load_kN': 80, 'wind_pressure_kPa': 0.3, 'leveling_jack_capacity_kN': 30, 'width_m': 3.0})
    assert bad.passed is False

def test_safety_cantilever_scaffold_pass_and_fail():
    ok = run_calculation('safety.cantilever_scaffold', {'section_spec': 'I20a', 'cantilever_length_m': 1.5, 'anchor_length_m': 2.0, 'load_kN_per_m': 8, 'rope_diameter_mm': 14, 'rope_angle_deg': 45})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(9000.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_MPa'] == pytest.approx(37.974684, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.cantilever_scaffold', {'section_spec': 'I10', 'cantilever_length_m': 3.0, 'anchor_length_m': 1.0, 'load_kN_per_m': 20, 'rope_diameter_mm': 10, 'rope_angle_deg': 30})
    assert bad.passed is False

def test_safety_formwork_pass_and_fail():
    ok = run_calculation('safety.formwork', {'pouring_speed_m_h': 2, 'temperature_C': 25, 'panel_thickness_mm': 18, 'tie_spec': 'M14', 'tie_spacing_m': 0.5, 'member_spacing_m': 0.2})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['F_kPa'] == pytest.approx(42.935524, rel=1e-3, abs=1e-3)
    assert ok.results['t0_h'] == pytest.approx(5.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.formwork', {'pouring_speed_m_h': 6, 'temperature_C': 5, 'panel_thickness_mm': 12, 'tie_spec': 'M12', 'tie_spacing_m': 0.8, 'member_spacing_m': 0.3})
    assert bad.passed is False

def test_safety_tower_crane_foundation_pass_and_fail():
    ok = run_calculation('safety.tower_crane_foundation', {'foundation_length_m': 5, 'foundation_width_m': 5, 'foundation_depth_m': 1, 'vertical_load_kN': 400, 'moment_kNm': 200, 'soil_capacity_kPa': 150})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['W_found_kN'] == pytest.approx(625.0, rel=1e-3, abs=1e-3)
    assert ok.results['pmax_kPa'] == pytest.approx(50.6, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_foundation', {'foundation_length_m': 5, 'foundation_width_m': 5, 'foundation_depth_m': 1, 'vertical_load_kN': 400, 'moment_kNm': 1500, 'soil_capacity_kPa': 150})
    assert bad.passed is False

def test_safety_excavation_dewatering_pass_and_fail():
    ok = run_calculation('safety.excavation_dewatering', {'excavation_depth_m': 4, 'soil_unit_weight_kN_m3': 18, 'soil_friction_deg': 20, 'groundwater_depth_m': 2, 'aquifer_thickness_m': 6, 'permeability_m_d': 10, 'pit_length_m': 20, 'pit_width_m': 10, 'well_capacity_m3_d': 500})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Ka'] == pytest.approx(0.490291, rel=1e-3, abs=1e-3)
    assert ok.results['Kp'] == pytest.approx(2.039607, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.excavation_dewatering', {'excavation_depth_m': 6, 'soil_unit_weight_kN_m3': 18, 'soil_friction_deg': 5, 'groundwater_depth_m': 1, 'aquifer_thickness_m': 8, 'permeability_m_d': 2000, 'pit_length_m': 40, 'pit_width_m': 30, 'well_capacity_m3_d': 100})
    assert bad.passed is False

def test_safety_mass_concrete_thermal_pass_and_fail():
    ok = run_calculation('safety.mass_concrete_thermal', {'cement_per_m3_kg': 300, 'cement_heat_kJ_kg': 330, 'concrete_density_kg_m3': 2400, 'specific_heat_kJ_kgK': 0.97, 'inlet_temp_C': 20, 'ambient_temp_C': 20, 'thickness_m': 1.0, 'insulation_thickness_m': 0.05, 'insulation_lambda': 0.04, 'curing_days': 21})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['dT_adiabatic_C'] == pytest.approx(42.525773, rel=1e-3, abs=1e-3)
    assert ok.results['Tmax_C'] == pytest.approx(51.89433, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.mass_concrete_thermal', {'cement_per_m3_kg': 550, 'cement_heat_kJ_kg': 375, 'concrete_density_kg_m3': 2400, 'specific_heat_kJ_kgK': 0.97, 'inlet_temp_C': 30, 'ambient_temp_C': 10, 'thickness_m': 1.0, 'insulation_thickness_m': 0.02, 'insulation_lambda': 0.04, 'curing_days': 7})
    assert bad.passed is False

def test_safety_winter_concrete_thermal_pass_and_fail():
    ok = run_calculation('safety.winter_concrete_thermal', {'water_per_m3_kg': 180, 'cement_per_m3_kg': 350, 'aggregate_temp_C': 5, 'water_temp_C': 60, 'ambient_temp_C': -5, 'insulation_thickness_m': 0.1, 'insulation_lambda': 0.04})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['T0_C'] == pytest.approx(21.386247, rel=1e-3, abs=1e-3)
    assert ok.results['Tplace_C'] == pytest.approx(17.42831, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.winter_concrete_thermal', {'water_per_m3_kg': 180, 'cement_per_m3_kg': 350, 'aggregate_temp_C': -10, 'water_temp_C': 20, 'ambient_temp_C': -15, 'insulation_thickness_m': 0.02, 'insulation_lambda': 0.04})
    assert bad.passed is False

def test_safety_hoisting_rigging_pass_and_fail():
    ok = run_calculation('safety.hoisting_rigging', {'lifted_weight_kN': 80, 'sling_legs': 4, 'sling_angle_deg': 60, 'rope_diameter_mm': 20, 'crane_capacity_kN': 120, 'outrigger_area_m2': 1.0, 'ground_capacity_kPa': 150})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Tleg_kN'] == pytest.approx(27.943753, rel=1e-3, abs=1e-3)
    assert ok.results['rope_K'] == pytest.approx(7.336166, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.hoisting_rigging', {'lifted_weight_kN': 100, 'sling_legs': 2, 'sling_angle_deg': 20, 'rope_diameter_mm': 12})
    assert bad.passed is False

def test_structural_steel_member_pass_and_fail():
    ok = run_calculation('structural.steel_member', {'section_spec': 'I20a', 'span_m': 4, 'uniform_load_kN_m': 10, 'point_load_kN': 0, 'axial_load_kN': 0})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(20000.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_MPa'] == pytest.approx(80.369701, rel=1e-3, abs=1e-3)
    bad = run_calculation('structural.steel_member', {'section_spec': 'I10', 'span_m': 6, 'uniform_load_kN_m': 20, 'point_load_kN': 50, 'axial_load_kN': 500})
    assert bad.passed is False

def test_structural_anchor_bolt_pass_and_fail():
    ok = run_calculation('structural.anchor_bolt', {'tensile_N': 30000, 'shear_N_per_bolt': 15000, 'bolt_count': 4, 'bolt_diameter_mm': 16, 'embed_depth_mm': 250, 'edge_distance_mm': 300})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Nt_cap_N'] == pytest.approx(168892.021057, rel=1e-3, abs=1e-3)
    assert ok.results['V_cap_single_N'] == pytest.approx(25333.803159, rel=1e-3, abs=1e-3)
    bad = run_calculation('structural.anchor_bolt', {'tensile_N': 400000, 'shear_N_per_bolt': 100000, 'bolt_count': 4, 'bolt_diameter_mm': 12})
    assert bad.passed is False

def test_structural_steel_bracket_pass_and_fail():
    ok = run_calculation('structural.steel_bracket', {'vertical_load_kN': 80, 'horizontal_load_kN': 10, 'eccentricity_m': 0.25, 'weld_thickness_mm': 10, 'weld_length_mm': 350})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nmm'] == pytest.approx(20000000.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_M_MPa'] == pytest.approx(69.970845, rel=1e-3, abs=1e-3)
    bad = run_calculation('structural.steel_bracket', {'vertical_load_kN': 300, 'horizontal_load_kN': 50, 'eccentricity_m': 0.6, 'weld_thickness_mm': 4, 'weld_length_mm': 80})
    assert bad.passed is False

INVALID_VALUES = [float('nan'), float('inf'), True]


def test_safety_scaffold_fastener_invalid_inputs():
    base = {'height_m': 8, 'step_m': 1.8, 'longitudinal_spacing_m': 1.5, 'transverse_spacing_m': 1.0, 'tube_spec': 'P48.3x3.6', 'vertical_load_kN_per_m2': 2.0, 'wind_pressure_kPa': 0.3, 'gk_kN_per_m': 0.35, 'tie_spacing_m': 3.6, 'foundation_capacity_kPa': 300}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['height_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.scaffold_fastener', p)

def test_safety_scaffold_disklock_invalid_inputs():
    base = {'height_m': 6, 'step_m': 1.5, 'tube_spec': 'P60.3x3.2', 'axial_load_kN': 25, 'wind_pressure_kPa': 0.3, 'leveling_jack_capacity_kN': 30, 'width_m': 3.0}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['height_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.scaffold_disklock', p)

def test_safety_cantilever_scaffold_invalid_inputs():
    base = {'section_spec': 'I20a', 'cantilever_length_m': 1.5, 'anchor_length_m': 2.0, 'load_kN_per_m': 8, 'rope_diameter_mm': 14, 'rope_angle_deg': 45}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['cantilever_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.cantilever_scaffold', p)

def test_safety_formwork_invalid_inputs():
    base = {'pouring_speed_m_h': 2, 'temperature_C': 25, 'panel_thickness_mm': 18, 'tie_spec': 'M14', 'tie_spacing_m': 0.5, 'member_spacing_m': 0.2}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['pouring_speed_m_h'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.formwork', p)

def test_safety_tower_crane_foundation_invalid_inputs():
    base = {'foundation_length_m': 5, 'foundation_width_m': 5, 'foundation_depth_m': 1, 'vertical_load_kN': 400, 'moment_kNm': 200, 'soil_capacity_kPa': 150}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['foundation_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.tower_crane_foundation', p)

def test_safety_excavation_dewatering_invalid_inputs():
    base = {'excavation_depth_m': 4, 'soil_unit_weight_kN_m3': 18, 'soil_friction_deg': 20, 'groundwater_depth_m': 2, 'aquifer_thickness_m': 6, 'permeability_m_d': 10, 'pit_length_m': 20, 'pit_width_m': 10, 'well_capacity_m3_d': 500}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['excavation_depth_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.excavation_dewatering', p)

def test_safety_mass_concrete_thermal_invalid_inputs():
    base = {'cement_per_m3_kg': 300, 'cement_heat_kJ_kg': 330, 'concrete_density_kg_m3': 2400, 'specific_heat_kJ_kgK': 0.97, 'inlet_temp_C': 20, 'ambient_temp_C': 20, 'thickness_m': 1.0, 'insulation_thickness_m': 0.05, 'insulation_lambda': 0.04, 'curing_days': 21}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['cement_per_m3_kg'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.mass_concrete_thermal', p)

def test_safety_winter_concrete_thermal_invalid_inputs():
    base = {'water_per_m3_kg': 180, 'cement_per_m3_kg': 350, 'aggregate_temp_C': 5, 'water_temp_C': 60, 'ambient_temp_C': -5, 'insulation_thickness_m': 0.1, 'insulation_lambda': 0.04}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['water_per_m3_kg'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.winter_concrete_thermal', p)

def test_safety_hoisting_rigging_invalid_inputs():
    base = {'lifted_weight_kN': 80, 'sling_legs': 4, 'sling_angle_deg': 60, 'rope_diameter_mm': 20}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['lifted_weight_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.hoisting_rigging', p)

def test_structural_steel_member_invalid_inputs():
    base = {'section_spec': 'I20a', 'span_m': 4, 'uniform_load_kN_m': 10, 'point_load_kN': 0, 'axial_load_kN': 0}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['span_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('structural.steel_member', p)

def test_structural_anchor_bolt_invalid_inputs():
    base = {'tensile_N': 30000, 'shear_N_per_bolt': 15000, 'bolt_count': 4, 'bolt_diameter_mm': 16, 'embed_depth_mm': 250, 'edge_distance_mm': 300}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['tensile_N'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('structural.anchor_bolt', p)

def test_structural_steel_bracket_invalid_inputs():
    base = {'vertical_load_kN': 80, 'horizontal_load_kN': 10, 'eccentricity_m': 0.25, 'weld_thickness_mm': 10, 'weld_length_mm': 350}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['vertical_load_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('structural.steel_bracket', p)
