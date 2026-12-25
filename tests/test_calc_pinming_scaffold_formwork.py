"""C6/C7 金标准：pass/fail 双向 + 独立手算数值 approx 断言 + 非法输入拒绝。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation


def test_safety_scaffold_bowl_pass_and_fail():
    params = {'tube_spec': 'P48.3x3.6', 'is_support_frame': True, 'step_m': 1.5, 'longitudinal_spacing_m': 0.9, 'transverse_spacing_m': 0.9, 'horizontal_load_kN_per_m2': 0.5, 'axial_load_kN': 30, 'foundation_capacity_kPa': 200}
    incomplete = run_calculation('safety.scaffold_bowl', params)
    assert incomplete.results["pending_items"] == ["node_shear_load_missing"]
    assert incomplete.passed is False
    ok = run_calculation('safety.scaffold_bowl', dict(params, node_shear_kN=4))
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(45.5625, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_MPa'] == pytest.approx(8.662072, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.scaffold_bowl', {'tube_spec': 'P48.3x3.6', 'is_support_frame': True, 'step_m': 1.8, 'longitudinal_spacing_m': 1.5, 'transverse_spacing_m': 1.5, 'horizontal_load_kN_per_m2': 5.0, 'axial_load_kN': 120, 'foundation_capacity_kPa': 100})
    assert bad.passed is False


def test_safety_scaffold_portal_pass_and_fail():
    ok = run_calculation('safety.scaffold_portal', {'tube_spec': 'P48.3x3.6', 'frame_height_m': 1.7, 'step_m': 1.9, 'longitudinal_spacing_m': 1.8, 'transverse_spacing_m': 1.2, 'height_m': 10, 'level_load_kN_per_m2': 2.0, 'wind_pressure_kPa': 0.3, 'foundation_capacity_kPa': 200})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Mh_Nm'] == pytest.approx(648.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_h_MPa'] == pytest.approx(123.193916, rel=1e-3, abs=1e-3)
    # N 不乘 k（仅 Ncap 乘 k）：手算 N=2*1.8*1.2/2+0.35*ceil(10/1.9)=2.16+2.1=4.26，pbase=N/0.15=28.4（不重复叠加自重）
    assert ok.results['N_kN'] == pytest.approx(4.26, rel=1e-3, abs=1e-3)
    assert ok.results['pbase_kPa'] == pytest.approx(28.4, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.scaffold_portal', {'tube_spec': 'P42x2.5', 'frame_height_m': 1.7, 'step_m': 1.9, 'longitudinal_spacing_m': 1.8, 'transverse_spacing_m': 1.2, 'height_m': 30, 'level_load_kN_per_m2': 8.0, 'wind_pressure_kPa': 0.6, 'foundation_capacity_kPa': 60})
    assert bad.passed is False


def test_safety_climbing_scaffold_pass_and_fail():
    ok = run_calculation('safety.climbing_scaffold', {'section_spec': 'I20a', 'span_m': 1.5, 'chord_load_kN': 100, 'single_station_load_kN': 100, 'rated_capacity_kN': 300, 'through_bolt_spec': 'M20', 'wall_bolt_load_kN': 30, 'impact_load_kN': 60, 'fall_arrest_rated_kN': 100, 'concrete_grade': 'C30', 'bolt_shear_load_kN': 30, 'manufacturer_data_verified': True, 'fall_arrest_type': '齿轮摆杆式'})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(37500.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_MPa'] == pytest.approx(158.227848, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.climbing_scaffold', {'section_spec': 'I10', 'span_m': 3.0, 'chord_load_kN': 600, 'single_station_load_kN': 400, 'rated_capacity_kN': 300, 'through_bolt_spec': 'M12', 'wall_bolt_load_kN': 100, 'impact_load_kN': 200, 'fall_arrest_rated_kN': 100, 'concrete_grade': 'C30'})
    assert bad.passed is False


def test_safety_suspended_basket_pass_and_fail():
    ok = run_calculation('safety.suspended_basket', {'section_spec': 'I20a', 'front_beam_length_m': 0.9, 'counterweight_kg': 1000, 'counterweight_centroid_m': 1.5, 'suspension_load_kN': 6, 'rope_diameter_mm': 14, 'hoist_rated_kN': 10, 'load_kN_per_m': 1.0, 'rear_beam_length_m': 1.8})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(5805.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_MPa'] == pytest.approx(24.493671, rel=1e-3, abs=1e-3)
    assert ok.results['K_ot'] == pytest.approx(2.725, rel=1e-3, abs=1e-3)
    # 前梁挠度须含均布项：集中 F·L³/(3EI)+均布 w·L⁴/(8EI)（独立手算 0.315434mm）
    assert ok.results['deflection_mm'] == pytest.approx(0.315434, rel=1e-3, abs=1e-3)
    # 轻配重必超倾覆/钢丝绳
    bad = run_calculation('safety.suspended_basket', {'section_spec': 'I20a', 'front_beam_length_m': 2.0, 'counterweight_kg': 200, 'counterweight_centroid_m': 1.0, 'suspension_load_kN': 10, 'rope_diameter_mm': 10, 'hoist_rated_kN': 8, 'load_kN_per_m': 2.0, 'rear_beam_length_m': 1.0})
    assert bad.passed is False


def test_safety_unloading_platform_pass_and_fail():
    ok = run_calculation('safety.unloading_platform', {'section_spec': 'I20a', 'cantilever_length_m': 1.5, 'anchor_length_m': 2.0, 'platform_load_kN_per_m2': 5.0, 'platform_width_m': 2.0, 'sub_beam_spacing_m': 0.8, 'sub_beam_load_kN_per_m': 4.0, 'rope_diameter_mm': 18, 'rope_angle_deg': 60, 'ring_diameter_mm': 20, 'ring_load_kN': 20})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    # 主梁线荷载改半宽口径 w=5*2/2=5kN/m（原次梁间距口径低估），M=wL²/2=5625，σ=23.734177，挠度 wL⁴/(8EI)=0.648081
    assert ok.results['w_main_kN_m'] == pytest.approx(5.0, rel=1e-3, abs=1e-3)
    assert ok.results['M_main_Nm'] == pytest.approx(5625.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_main_MPa'] == pytest.approx(23.734177, rel=1e-3, abs=1e-3)
    assert ok.results['deflection_mm'] == pytest.approx(0.648081, rel=1e-3, abs=1e-3)
    assert ok.results['rope_Ks'] == pytest.approx(38.336058, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.unloading_platform', {'section_spec': 'I10', 'cantilever_length_m': 3.0, 'anchor_length_m': 1.0, 'platform_load_kN_per_m2': 20, 'platform_width_m': 3.0, 'sub_beam_spacing_m': 1.5, 'sub_beam_load_kN_per_m': 15, 'rope_diameter_mm': 10, 'rope_angle_deg': 25, 'ring_diameter_mm': 12, 'ring_load_kN': 80})
    assert bad.passed is False


def test_safety_formwork_beam_pass_and_fail():
    ok = run_calculation('safety.formwork_beam', {'pouring_speed_m_h': 2, 'temperature_C': 25, 'beam_width_m': 0.3, 'beam_height_m': 0.6, 'small_beam_spacing_m': 0.3, 'small_beam_spec': '50x100', 'tie_spec': 'M14', 'tie_spacing_m': 0.5, 'support_height_m': 3.0, 'axial_post_load_kN': 20, 'post_spec': 'P48.3x3.6'})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['F_kPa'] == pytest.approx(14.4, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_panel_MPa'] == pytest.approx(3.104167, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.formwork_beam', {'pouring_speed_m_h': 6, 'temperature_C': 5, 'beam_width_m': 0.6, 'beam_height_m': 1.2, 'small_beam_spacing_m': 0.6, 'small_beam_spec': '50x100', 'tie_spec': 'M12', 'tie_spacing_m': 0.9, 'support_height_m': 6.0, 'axial_post_load_kN': 80, 'post_spec': 'P48.3x3.6'})
    assert bad.passed is False


def test_safety_formwork_column_pass_and_fail():
    ok = run_calculation('safety.formwork_column', {'pouring_speed_m_h': 2, 'temperature_C': 25, 'pouring_height_m': 3.0, 'column_width_m': 0.6, 'column_height_m': 3.0, 'rib_spacing_m': 0.2, 'rib_spec': '50x100', 'hoop_spec': '[10', 'hoop_spacing_m': 0.5, 'tie_spec': 'M14'})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['F_kPa'] == pytest.approx(42.935524, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_panel_MPa'] == pytest.approx(3.975511, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.formwork_column', {'pouring_speed_m_h': 6, 'temperature_C': 5, 'pouring_height_m': 3.0, 'column_width_m': 0.8, 'column_height_m': 3.0, 'rib_spacing_m': 0.6, 'rib_spec': '50x100', 'hoop_spec': '[10', 'hoop_spacing_m': 0.9, 'tie_spec': 'M12'})
    assert bad.passed is False


def test_safety_formwork_wall_pass_and_fail():
    ok = run_calculation('safety.formwork_wall', {'pouring_speed_m_h': 2, 'temperature_C': 25, 'pouring_height_m': 3.0, 'wall_height_m': 3.0, 'sub_rib_spacing_m': 0.2, 'sub_rib_spec': '50x100', 'main_rib_spec': '[10', 'tie_spec': 'M14', 'tie_spacing_m': 0.5, 'prop_load_kN': 15, 'prop_spec': 'P48.3x3.6', 'prop_length_m': 2.0})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['F_kPa'] == pytest.approx(42.935524, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_panel_MPa'] == pytest.approx(3.975511, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.formwork_wall', {'pouring_speed_m_h': 6, 'temperature_C': 5, 'pouring_height_m': 3.0, 'wall_height_m': 3.0, 'sub_rib_spacing_m': 0.6, 'sub_rib_spec': '50x100', 'main_rib_spec': '[10', 'tie_spec': 'M12', 'tie_spacing_m': 0.9, 'prop_load_kN': 80, 'prop_spec': 'P48.3x3.6', 'prop_length_m': 3.0})
    assert bad.passed is False


def test_safety_basement_roof_reshore_pass_and_fail():
    ok = run_calculation('safety.basement_roof_reshore', {'vehicle_wheel_load_kN': 40, 'spread_length_m': 0.3, 'spread_width_m': 0.3, 'slab_thickness_mm': 200, 'slab_h0_mm': 160, 'slab_um_mm': 2000, 'allowable_load_kPa': 180, 'post_spec': 'P48.3x3.6', 'post_single_load_kN': 25})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    # 板中面扩散：Ld=0.3+0.2·tan45=0.5，Adiff=0.25，q=40/0.25=160kPa
    assert ok.results['q_wheel_kPa'] == pytest.approx(160.0, rel=1e-3, abs=1e-3)
    assert ok.results['F_punch_kN'] == pytest.approx(320.32, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.basement_roof_reshore', {'vehicle_wheel_load_kN': 200, 'spread_length_m': 0.25, 'spread_width_m': 0.25, 'slab_thickness_mm': 120, 'slab_h0_mm': 100, 'slab_um_mm': 800, 'allowable_load_kPa': 15, 'post_spec': 'P48.3x3.6', 'post_single_load_kN': 80})
    assert bad.passed is False


def test_safety_bailey_beam_pass_and_fail():
    ok = run_calculation('safety.bailey_beam', {'arrangement': 'double_single', 'span_m': 12, 'uniform_load_kN_per_m': 10, 'pin_diameter_mm': 38, 'pin_count': 20})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(180000.0, rel=1e-3, abs=1e-3)
    assert ok.results['V_kN'] == pytest.approx(60.0, rel=1e-3, abs=1e-3)
    assert ok.results['deflection_mm'] == pytest.approx(2.621359, rel=1e-3, abs=1e-3)
    # [Q] 修正为 490.5kN（util_Q=60/490.5）
    assert ok.results['util_Q'] == pytest.approx(0.122324, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.bailey_beam', {'arrangement': 'single_single', 'span_m': 24, 'uniform_load_kN_per_m': 60, 'pin_diameter_mm': 32, 'pin_count': 2})
    assert bad.passed is False


INVALID_VALUES = [float('nan'), float('inf'), True]


def test_safety_scaffold_bowl_invalid_inputs():
    base = {'tube_spec': 'P48.3x3.6', 'is_support_frame': True, 'step_m': 1.5, 'longitudinal_spacing_m': 0.9, 'transverse_spacing_m': 0.9, 'horizontal_load_kN_per_m2': 0.5, 'axial_load_kN': 30, 'foundation_capacity_kPa': 200}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['step_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.scaffold_bowl', p)


def test_safety_scaffold_portal_invalid_inputs():
    base = {'tube_spec': 'P48.3x3.6', 'frame_height_m': 1.7, 'step_m': 1.9, 'longitudinal_spacing_m': 1.8, 'transverse_spacing_m': 1.2, 'height_m': 10, 'level_load_kN_per_m2': 2.0, 'wind_pressure_kPa': 0.3, 'foundation_capacity_kPa': 200}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['frame_height_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.scaffold_portal', p)


def test_safety_climbing_scaffold_invalid_inputs():
    base = {'section_spec': 'I20a', 'span_m': 1.5, 'chord_load_kN': 100, 'single_station_load_kN': 100, 'rated_capacity_kN': 300, 'through_bolt_spec': 'M20', 'wall_bolt_load_kN': 30, 'impact_load_kN': 60, 'fall_arrest_rated_kN': 100, 'concrete_grade': 'C30', 'bolt_shear_load_kN': 30, 'manufacturer_data_verified': True, 'fall_arrest_type': '齿轮摆杆式'}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['span_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.climbing_scaffold', p)


def test_safety_suspended_basket_invalid_inputs():
    base = {'section_spec': 'I20a', 'front_beam_length_m': 0.9, 'counterweight_kg': 1000, 'counterweight_centroid_m': 1.5, 'suspension_load_kN': 6, 'rope_diameter_mm': 14, 'hoist_rated_kN': 10, 'load_kN_per_m': 1.0, 'rear_beam_length_m': 1.8}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['front_beam_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.suspended_basket', p)


def test_safety_unloading_platform_invalid_inputs():
    base = {'section_spec': 'I20a', 'cantilever_length_m': 1.5, 'anchor_length_m': 2.0, 'platform_load_kN_per_m2': 5.0, 'platform_width_m': 2.0, 'sub_beam_spacing_m': 0.8, 'sub_beam_load_kN_per_m': 4.0, 'rope_diameter_mm': 18, 'rope_angle_deg': 60, 'ring_diameter_mm': 20, 'ring_load_kN': 20}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['cantilever_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.unloading_platform', p)


def test_safety_formwork_beam_invalid_inputs():
    base = {'pouring_speed_m_h': 2, 'temperature_C': 25, 'beam_width_m': 0.3, 'beam_height_m': 0.6, 'small_beam_spacing_m': 0.3, 'small_beam_spec': '50x100', 'tie_spec': 'M14', 'tie_spacing_m': 0.5, 'support_height_m': 3.0, 'axial_post_load_kN': 20, 'post_spec': 'P48.3x3.6'}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['beam_width_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.formwork_beam', p)


def test_safety_formwork_column_invalid_inputs():
    base = {'pouring_speed_m_h': 2, 'temperature_C': 25, 'pouring_height_m': 3.0, 'column_width_m': 0.6, 'column_height_m': 3.0, 'rib_spacing_m': 0.2, 'rib_spec': '50x100', 'hoop_spec': '[10', 'hoop_spacing_m': 0.5, 'tie_spec': 'M14'}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['column_width_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.formwork_column', p)


def test_safety_formwork_wall_invalid_inputs():
    base = {'pouring_speed_m_h': 2, 'temperature_C': 25, 'pouring_height_m': 3.0, 'wall_height_m': 3.0, 'sub_rib_spacing_m': 0.2, 'sub_rib_spec': '50x100', 'main_rib_spec': '[10', 'tie_spec': 'M14', 'tie_spacing_m': 0.5, 'prop_load_kN': 15, 'prop_spec': 'P48.3x3.6', 'prop_length_m': 2.0}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['wall_height_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.formwork_wall', p)


def test_safety_basement_roof_reshore_invalid_inputs():
    base = {'vehicle_wheel_load_kN': 40, 'spread_length_m': 0.3, 'spread_width_m': 0.3, 'slab_thickness_mm': 200, 'slab_h0_mm': 160, 'slab_um_mm': 2000, 'allowable_load_kPa': 180, 'post_spec': 'P48.3x3.6', 'post_single_load_kN': 25}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['vehicle_wheel_load_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.basement_roof_reshore', p)


def test_safety_bailey_beam_invalid_inputs():
    base = {'arrangement': 'double_single', 'span_m': 12, 'uniform_load_kN_per_m': 10, 'pin_diameter_mm': 38, 'pin_count': 20}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['span_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.bailey_beam', p)
