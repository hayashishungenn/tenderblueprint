"""C8/C9 金标准：pass/fail 双向 + 独立手算数值 approx 断言 + 非法输入拒绝。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation


def test_safety_slope_stability_pass_and_fail():
    ok = run_calculation('safety.slope_stability', {'slope_height_m': 6, 'slope_ratio_hv': 1.5, 'soil_unit_weight_kN_m3': 18, 'cohesion_kPa': 15, 'friction_deg': 20, 'surcharge_kPa': 10})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Ks'] == pytest.approx(1.820804, rel=1e-3, abs=1e-3)
    assert ok.results['run_m'] == pytest.approx(9.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.slope_stability', {'slope_height_m': 10, 'slope_ratio_hv': 0.5, 'soil_unit_weight_kN_m3': 20, 'cohesion_kPa': 0, 'friction_deg': 10, 'surcharge_kPa': 30})
    assert bad.passed is False


def test_safety_cantilever_pile_pass_and_fail():
    ok = run_calculation('safety.cantilever_pile', {'excavation_depth_m': 5, 'embed_depth_m': 6, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 22, 'cohesion_kPa': 10, 'pile_diameter_mm': 800, 'pile_spacing_m': 1.0, 'steel_area_mm2': 2000})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Ka'] == pytest.approx(0.454962, rel=1e-3, abs=1e-3)
    assert ok.results['Kov'] == pytest.approx(7.78074, rel=1e-3, abs=1e-3)
    assert ok.results['Kb'] == pytest.approx(3.484291, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.cantilever_pile', {'excavation_depth_m': 8, 'embed_depth_m': 2, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 30, 'cohesion_kPa': 0, 'pile_diameter_mm': 600, 'pile_spacing_m': 1.5, 'steel_area_mm2': 500})
    assert bad.passed is False


def test_safety_soil_nail_wall_pass_and_fail():
    ok = run_calculation('safety.soil_nail_wall', {'excavation_depth_m': 5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 20, 'cohesion_kPa': 12, 'nail_length_m': 5, 'nail_diameter_mm': 110, 'nail_spacing_h_m': 1.5, 'nail_spacing_v_m': 1.5, 'nail_bar_diameter_mm': 20, 'nail_tensile_design_kN': 80, 'nail_axial_force_kN': 40, 'shotcrete_thickness_mm': 100})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['R_pull_kN'] == pytest.approx(43.196899, rel=1e-3, abs=1e-3)
    assert ok.results['Ks_internal'] == pytest.approx(1.343088, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.soil_nail_wall', {'excavation_depth_m': 8, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 10, 'cohesion_kPa': 0, 'nail_length_m': 2, 'nail_diameter_mm': 80, 'nail_spacing_h_m': 3.0, 'nail_spacing_v_m': 3.0, 'nail_bar_diameter_mm': 16, 'nail_tensile_design_kN': 50, 'nail_axial_force_kN': 120, 'shotcrete_thickness_mm': 50})
    assert bad.passed is False


def test_safety_gravity_retaining_pass_and_fail():
    ok = run_calculation('safety.gravity_retaining', {'wall_height_m': 4, 'wall_top_width_m': 1.0, 'wall_bottom_width_m': 2.5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 20, 'cohesion_kPa': 10, 'base_friction': 0.5, 'foundation_capacity_kPa': 200})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Ka'] == pytest.approx(0.490291, rel=1e-3, abs=1e-3)
    assert ok.results['Kov'] == pytest.approx(1.540726, rel=1e-3, abs=1e-3)
    assert ok.results['pmax_kPa'] == pytest.approx(115.040908, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.gravity_retaining', {'wall_height_m': 6, 'wall_top_width_m': 0.5, 'wall_bottom_width_m': 1.0, 'soil_unit_weight_kN_m3': 20, 'friction_deg': 35, 'cohesion_kPa': 0, 'base_friction': 0.3, 'foundation_capacity_kPa': 100})
    assert bad.passed is False


def test_safety_confined_water_heave_pass_and_fail():
    ok = run_calculation('safety.confined_water_heave', {'confined_head_m': 6, 'soil_layers': [{'thickness_m': 4, 'unit_weight_kN_m3': 19}]})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['sigma_kPa'] == pytest.approx(76.0, rel=1e-3, abs=1e-3)
    assert ok.results['K'] == pytest.approx(1.291199, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.confined_water_heave', {'confined_head_m': 20, 'soil_layers': [{'thickness_m': 2, 'unit_weight_kN_m3': 18}]})
    assert bad.passed is False


def test_safety_tower_crane_pile_pass_and_fail():
    ok = run_calculation('safety.tower_crane_pile', {'pile_count': 4, 'pile_spacing_m': 3.0, 'cap_length_m': 6, 'cap_width_m': 6, 'cap_thickness_mm': 1200, 'vertical_load_kN': 3000, 'moment_kNm': 2000, 'single_pile_comp_kN': 2000, 'single_pile_uplift_kN': 500, 'shear_capacity_kN': 1000})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Nmax_work_kN'] == pytest.approx(1083.333333, rel=1e-3, abs=1e-3)
    assert ok.results['Nmin_work_kN'] == pytest.approx(416.666667, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_pile', {'pile_count': 4, 'pile_spacing_m': 2.0, 'cap_length_m': 4, 'cap_width_m': 4, 'cap_thickness_mm': 800, 'vertical_load_kN': 6000, 'moment_kNm': 6000, 'single_pile_comp_kN': 1200, 'single_pile_uplift_kN': 200, 'shear_capacity_kN': 500})
    assert bad.passed is False


def test_safety_tower_crane_crossbeam_pass_and_fail():
    ok = run_calculation('safety.tower_crane_crossbeam', {'beam_length_m': 7, 'beam_width_m': 1.4, 'base_depth_m': 1.0, 'vertical_load_kN': 2000, 'moment_kNm': 1200, 'soil_capacity_kPa': 250})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['A_m2'] == pytest.approx(17.64, rel=1e-3, abs=1e-3)
    assert ok.results['pmax_kPa'] == pytest.approx(196.687723, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_crossbeam', {'beam_length_m': 5, 'beam_width_m': 1.0, 'base_depth_m': 0.8, 'vertical_load_kN': 3000, 'moment_kNm': 4000, 'soil_capacity_kPa': 120})
    assert bad.passed is False


def test_safety_tower_crane_attachment_pass_and_fail():
    ok = run_calculation('safety.tower_crane_attachment', {'section_spec': 'HW200x200', 'tower_height_m': 40, 'attachment_spacing_m': 6, 'max_unbalanced_moment_kNm': 800, 'bolt_diameter_mm': 20, 'embed_depth_mm': 350, 'edge_distance_mm': 300, 'bolt_count': 6, 'tensile_N_per_bolt': 20000})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Nmax_kN'] == pytest.approx(133.333333, rel=1e-3, abs=1e-3)
    assert ok.results['lambda'] == pytest.approx(119.521912, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_attachment', {'section_spec': 'I10', 'tower_height_m': 100, 'attachment_spacing_m': 9, 'max_unbalanced_moment_kNm': 3000, 'bolt_diameter_mm': 16, 'embed_depth_mm': 150, 'edge_distance_mm': 80, 'bolt_count': 2, 'tensile_N_per_bolt': 90000})
    assert bad.passed is False


def test_safety_hoist_foundation_pass_and_fail():
    ok = run_calculation('safety.hoist_foundation', {'machine_weight_kN': 150, 'cage_weight_kN': 50, 'load_kN': 100, 'foundation_length_m': 3.5, 'foundation_width_m': 3.0, 'foundation_thickness_mm': 400, 'um_mm': 5200, 'soil_capacity_kPa': 150})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Ntot_kN'] == pytest.approx(600.0, rel=1e-3, abs=1e-3)
    assert ok.results['pbase_kPa'] == pytest.approx(57.142857, rel=1e-3, abs=1e-3)
    assert ok.results['Fpk_kN'] == pytest.approx(1821.82, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.hoist_foundation', {'machine_weight_kN': 500, 'cage_weight_kN': 100, 'load_kN': 300, 'foundation_length_m': 2.0, 'foundation_width_m': 2.0, 'foundation_thickness_mm': 250, 'um_mm': 2000, 'soil_capacity_kPa': 80})
    assert bad.passed is False
    # 顶板情形须回顶立杆，过轻立杆必超
    roof_bad = run_calculation('safety.hoist_foundation', {'machine_weight_kN': 150, 'cage_weight_kN': 50, 'load_kN': 100, 'foundation_length_m': 3.5, 'foundation_width_m': 3.0, 'foundation_thickness_mm': 400, 'um_mm': 5200, 'on_basement_roof': True, 'slab_capacity_kPa': 60, 'post_spec': 'P42x2.5', 'post_single_load_kN': 60})
    assert roof_bad.passed is False


def test_safety_dual_crane_lift_pass_and_fail():
    ok = run_calculation('safety.dual_crane_lift', {'component_weight_kN': 400, 'cg_from_main_m': 3, 'cg_from_aux_m': 5, 'main_capacity_kN': 600, 'aux_capacity_kN': 400, 'beam_spec': 'I20a', 'beam_span_m': 3, 'beam_load_kN_per_m': 10})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['R_main_kN'] == pytest.approx(250.0, rel=1e-3, abs=1e-3)
    assert ok.results['R_aux_kN'] == pytest.approx(150.0, rel=1e-3, abs=1e-3)
    assert ok.results['Pmain_kN'] == pytest.approx(316.25, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.dual_crane_lift', {'component_weight_kN': 900, 'cg_from_main_m': 1, 'cg_from_aux_m': 7, 'main_capacity_kN': 400, 'aux_capacity_kN': 300, 'beam_spec': 'I10', 'beam_span_m': 5, 'beam_load_kN_per_m': 30})
    assert bad.passed is False


def test_safety_ground_anchor_winch_pass_and_fail():
    ok = run_calculation('safety.ground_anchor_winch', {'lifted_weight_kN': 100, 'pulley_blocks': 4, 'rope_diameter_mm': 20, 'winch_rated_kN': 50, 'anchor_type': 'horizontal', 'anchor_burial_depth_m': 1.5, 'anchor_width_m': 1.5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 25})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['F_run_kN'] == pytest.approx(27.777778, rel=1e-3, abs=1e-3)
    assert ok.results['K_anchor'] == pytest.approx(2.204472, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.ground_anchor_winch', {'lifted_weight_kN': 300, 'pulley_blocks': 2, 'rope_diameter_mm': 16, 'winch_rated_kN': 50, 'anchor_type': 'horizontal', 'anchor_burial_depth_m': 0.8, 'anchor_width_m': 0.8, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 15})
    assert bad.passed is False


INVALID_VALUES = [float('nan'), float('inf'), True]


def test_safety_slope_stability_invalid_inputs():
    base = {'slope_height_m': 6, 'slope_ratio_hv': 1.5, 'soil_unit_weight_kN_m3': 18, 'cohesion_kPa': 15, 'friction_deg': 20, 'surcharge_kPa': 10}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['slope_height_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.slope_stability', p)


def test_safety_cantilever_pile_invalid_inputs():
    base = {'excavation_depth_m': 5, 'embed_depth_m': 6, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 22, 'cohesion_kPa': 10, 'pile_diameter_mm': 800, 'pile_spacing_m': 1.0, 'steel_area_mm2': 2000}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['excavation_depth_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.cantilever_pile', p)


def test_safety_soil_nail_wall_invalid_inputs():
    base = {'excavation_depth_m': 5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 20, 'cohesion_kPa': 12, 'nail_length_m': 5, 'nail_diameter_mm': 110, 'nail_spacing_h_m': 1.5, 'nail_spacing_v_m': 1.5, 'nail_bar_diameter_mm': 20, 'nail_tensile_design_kN': 80, 'nail_axial_force_kN': 40, 'shotcrete_thickness_mm': 100}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['excavation_depth_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.soil_nail_wall', p)


def test_safety_gravity_retaining_invalid_inputs():
    base = {'wall_height_m': 4, 'wall_top_width_m': 1.0, 'wall_bottom_width_m': 2.5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 20, 'cohesion_kPa': 10, 'base_friction': 0.5, 'foundation_capacity_kPa': 200}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['wall_height_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.gravity_retaining', p)


def test_safety_confined_water_heave_invalid_inputs():
    base = {'confined_head_m': 6, 'soil_layers': [{'thickness_m': 4, 'unit_weight_kN_m3': 19}]}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['confined_head_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.confined_water_heave', p)


def test_safety_tower_crane_pile_invalid_inputs():
    base = {'pile_count': 4, 'pile_spacing_m': 3.0, 'cap_length_m': 6, 'cap_width_m': 6, 'cap_thickness_mm': 1200, 'vertical_load_kN': 3000, 'moment_kNm': 2000, 'single_pile_comp_kN': 2000, 'single_pile_uplift_kN': 500, 'shear_capacity_kN': 1000}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['pile_spacing_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.tower_crane_pile', p)


def test_safety_tower_crane_crossbeam_invalid_inputs():
    base = {'beam_length_m': 7, 'beam_width_m': 1.4, 'base_depth_m': 1.0, 'vertical_load_kN': 2000, 'moment_kNm': 1200, 'soil_capacity_kPa': 250}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['beam_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.tower_crane_crossbeam', p)


def test_safety_tower_crane_attachment_invalid_inputs():
    base = {'section_spec': 'HW200x200', 'tower_height_m': 40, 'attachment_spacing_m': 6, 'max_unbalanced_moment_kNm': 800, 'bolt_diameter_mm': 20, 'embed_depth_mm': 350, 'edge_distance_mm': 300, 'bolt_count': 6, 'tensile_N_per_bolt': 20000}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['attachment_spacing_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.tower_crane_attachment', p)


def test_safety_hoist_foundation_invalid_inputs():
    base = {'machine_weight_kN': 150, 'cage_weight_kN': 50, 'load_kN': 100, 'foundation_length_m': 3.5, 'foundation_width_m': 3.0, 'foundation_thickness_mm': 400, 'um_mm': 5200, 'soil_capacity_kPa': 150}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['machine_weight_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.hoist_foundation', p)


def test_safety_dual_crane_lift_invalid_inputs():
    base = {'component_weight_kN': 400, 'cg_from_main_m': 3, 'cg_from_aux_m': 5, 'main_capacity_kN': 600, 'aux_capacity_kN': 400, 'beam_spec': 'I20a', 'beam_span_m': 3, 'beam_load_kN_per_m': 10}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['component_weight_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.dual_crane_lift', p)


def test_safety_ground_anchor_winch_invalid_inputs():
    base = {'lifted_weight_kN': 100, 'pulley_blocks': 4, 'rope_diameter_mm': 20, 'winch_rated_kN': 50, 'anchor_type': 'horizontal', 'anchor_burial_depth_m': 1.5, 'anchor_width_m': 1.5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 25}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['lifted_weight_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.ground_anchor_winch', p)
