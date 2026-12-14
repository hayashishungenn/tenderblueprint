"""C10 金标准 + 危大阈值边界矩阵 + SVG 注入反例 + CLI --out-svg。"""
import json
import xml.etree.ElementTree as ET

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.diagram import render_calc_diagram_svg
from tenderblueprint.engineering.calc.registry import run_calculation
from tenderblueprint.schema import validate_document


def test_safety_temp_water_supply_pass_and_fail():
    ok = run_calculation('safety.temp_water_supply', {'construction_water_m3_d': 300, 'site_population': 200, 'living_area_population': 300, 'site_area_m2': 10000, 'pipe_length_m': 200})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['q1_L_s'] == pytest.approx(34.722222, rel=1e-3, abs=1e-3)
    assert ok.results['Q_L_s'] == pytest.approx(38.576389, rel=1e-3, abs=1e-3)
    assert ok.results['D_mm'] == pytest.approx(165.188417, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.temp_water_supply', {'construction_water_m3_d': 5000, 'site_population': 2000, 'living_area_population': 5000, 'site_area_m2': 10000, 'pipe_length_m': 2000})
    assert bad.passed is False


def test_safety_protection_shed_pass_and_fail():
    ok = run_calculation('safety.protection_shed', {'section_spec': 'I20a', 'span_m': 4, 'dead_load_kN_per_m2': 0.5, 'live_load_kN_per_m2': 1.0, 'impact_load_kN': 8, 'spacing_m': 1.0, 'column_height_m': 3.0, 'foundation_capacity_kPa': 400})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['M_Nm'] == pytest.approx(11000.0, rel=1e-3, abs=1e-3)
    assert ok.results['sigma_MPa'] == pytest.approx(46.413502, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.protection_shed', {'section_spec': 'I10', 'span_m': 6, 'dead_load_kN_per_m2': 1.0, 'live_load_kN_per_m2': 3.0, 'impact_load_kN': 300, 'spacing_m': 3.0, 'column_height_m': 4.0, 'foundation_capacity_kPa': 80})
    assert bad.passed is False


def test_safety_temp_wall_wind_pass_and_fail():
    ok = run_calculation('safety.temp_wall_wind', {'wall_height_m': 2.4, 'wall_length_m': 10, 'basic_wind_pressure_kPa': 0.35, 'wall_weight_kN_per_m': 4.0, 'column_spec': '[10', 'column_spacing_m': 3.0, 'foundation_capacity_kPa': 150, 'overturn_arm_m': 1.2})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['wk_kPa'] == pytest.approx(0.6825, rel=1e-3, abs=1e-3)
    assert ok.results['Kot'] == pytest.approx(2.442002, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.temp_wall_wind', {'wall_height_m': 3.0, 'wall_length_m': 20, 'basic_wind_pressure_kPa': 0.9, 'wall_weight_kN_per_m': 1.0, 'column_spec': '[8', 'column_spacing_m': 6.0, 'foundation_capacity_kPa': 80})
    assert bad.passed is False


def test_safety_concrete_pumping_pass_and_fail():
    ok = run_calculation('safety.concrete_pumping', {'horizontal_length_m': 100, 'vertical_height_m': 30, 'elbow_count': 4, 'hose_length_m': 10, 'flow_m3_h': 60, 'pressure_loss_per_100m_MPa': 3.0, 'pump_rated_pressure_MPa': 8.0, 'pipe_diameter_mm': 125, 'support_spacing_m': 2.0})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['L_eq_m'] == pytest.approx(122.0, rel=1e-3, abs=1e-3)
    assert ok.results['P_req_MPa'] == pytest.approx(4.36632, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.concrete_pumping', {'horizontal_length_m': 500, 'vertical_height_m': 200, 'elbow_count': 20, 'hose_length_m': 30, 'flow_m3_h': 80, 'pressure_loss_per_100m_MPa': 5.0, 'pump_rated_pressure_MPa': 8.0, 'pipe_diameter_mm': 125, 'support_spacing_m': 2.0})
    assert bad.passed is False


def test_safety_blasting_safety_pass_and_fail():
    ok = run_calculation('safety.blasting_safety', {'charge_per_delay_kg': 10, 'K_factor': 150, 'v_allow_mm_s': 2.0, 'actual_distance_m': 100, 'protected_distance_m': 100})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Rv_m'] == pytest.approx(32.007122, rel=1e-3, abs=1e-3)
    assert ok.results['Rf_m'] == pytest.approx(63.245553, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.blasting_safety', {'charge_per_delay_kg': 50, 'K_factor': 200, 'v_allow_mm_s': 1.0, 'actual_distance_m': 30, 'protected_distance_m': 30})
    assert bad.passed is False


def test_safety_hazardous_classifier_boundary_matrix():
    # 基坑深度阈值：<3 无危大，3.0 含界值危大，5.0 超危大
    r1 = run_calculation('safety.hazardous_classifier', {'category': 'excavation', 'excavation_depth_m': 2.9})
    assert r1.results['verdict'] == 'non_hazardous' and r1.results['expert_review_required'] is False
    r2 = run_calculation('safety.hazardous_classifier', {'category': 'excavation', 'excavation_depth_m': 3.0})
    assert r2.results['verdict'] == 'hazardous' and r2.results['expert_review_required'] is False
    r3 = run_calculation('safety.hazardous_classifier', {'category': 'excavation', 'excavation_depth_m': 5.0})
    assert r3.results['verdict'] == 'super_hazardous' and r3.results['expert_review_required'] is True
    # 模板高度/跨度/荷载阈值矩阵
    t1 = run_calculation('safety.hazardous_classifier', {'category': 'formwork', 'formwork_height_m': 4.9, 'formwork_span_m': 9.9, 'total_load_kN_per_m2': 9.9})
    assert t1.results['verdict'] == 'non_hazardous'
    t2 = run_calculation('safety.hazardous_classifier', {'category': 'formwork', 'formwork_height_m': 5.0})
    assert t2.results['verdict'] == 'hazardous'
    t3 = run_calculation('safety.hazardous_classifier', {'category': 'formwork', 'formwork_height_m': 8.0})
    assert t3.results['verdict'] == 'super_hazardous'
    t4 = run_calculation('safety.hazardous_classifier', {'category': 'formwork', 'concentrated_load_kN_per_m': 20.0})
    assert t4.results['verdict'] == 'super_hazardous'
    t5 = run_calculation('safety.hazardous_classifier', {'category': 'formwork', 'steel_formwork_point_load_kN': 700})
    assert t5.results['verdict'] == 'super_hazardous'
    # 脚手架/吊篮/起重/幕墙/钢结构阈值
    s1 = run_calculation('safety.hazardous_classifier', {'category': 'scaffold', 'scaffold_height_m': 24.0})
    assert s1.results['verdict'] == 'hazardous'
    s2 = run_calculation('safety.hazardous_classifier', {'category': 'scaffold', 'cantilever_segment_height_m': 50.0})
    assert s2.results['verdict'] == 'super_hazardous'
    s3 = run_calculation('safety.hazardous_classifier', {'category': 'scaffold', 'has_basket': True})
    assert s3.results['verdict'] == 'hazardous'
    c1 = run_calculation('safety.hazardous_classifier', {'category': 'crane', 'single_piece_weight_kN': 100})
    assert c1.results['verdict'] == 'super_hazardous'
    c2 = run_calculation('safety.hazardous_classifier', {'category': 'crane', 'tower_height_m': 50})
    assert c2.results['verdict'] == 'hazardous'
    w1 = run_calculation('safety.hazardous_classifier', {'category': 'curtain_wall', 'curtain_wall_height_m': 50})
    assert w1.results['verdict'] == 'hazardous'
    w2 = run_calculation('safety.hazardous_classifier', {'category': 'curtain_wall', 'curtain_wall_height_m': 100})
    assert w2.results['verdict'] == 'super_hazardous'
    st1 = run_calculation('safety.hazardous_classifier', {'category': 'steel_structure', 'steel_span_m': 36})
    assert st1.results['verdict'] == 'hazardous'
    st2 = run_calculation('safety.hazardous_classifier', {'category': 'steel_structure', 'steel_span_m': 60})
    assert st2.results['verdict'] == 'super_hazardous'
    # 等级数值证据：schema 可校验，calc_ids 已关联
    assert validate_document(r3.to_dict(), 'engineering_calc_result') == []
    assert 'safety.slope_stability' in r3.results['related_calc_ids']


def test_safety_hazardous_classifier_fail_case():
    # 非危大工况通过（判定本身不超限），但临界值翻倍须升至超危大（fail 分支以 expert 标记验证）
    r = run_calculation('safety.hazardous_classifier', {'category': 'excavation', 'excavation_depth_m': 12.0})
    assert r.results['verdict'] == 'super_hazardous' and r.results['expert_review_required'] is True
    assert len(r.results['hits']) >= 2


def test_calc_diagram_svg_render_and_injection():
    r = run_calculation('safety.bailey_beam', {'arrangement': 'double_single', 'span_m': 12, 'uniform_load_kN_per_m': 10, 'pin_diameter_mm': 38, 'pin_count': 20})
    svg = render_calc_diagram_svg(r)
    assert svg.startswith('<svg')
    assert '贝雷' in svg
    ET.fromstring(svg)
    # 注入面：标题/校核名含 XML/脚本控制字时不得原样进入
    d = r.to_dict()
    d['title'] = 'evil <script>alert(1)</script> "x" \'y\''
    d['checks'][0]['name'] = '项<evil> & "q"'
    svg2 = render_calc_diagram_svg(d)
    assert '<script>alert' not in svg2
    assert '&lt;script&gt;' in svg2
    assert '<evil>' not in svg2
    ET.fromstring(svg2)
    # 基础类与基坑类简图分支
    r2 = run_calculation('safety.tower_crane_foundation', {'foundation_length_m': 5, 'foundation_width_m': 5, 'foundation_depth_m': 1, 'vertical_load_kN': 400, 'moment_kNm': 200, 'soil_capacity_kPa': 150})
    ET.fromstring(render_calc_diagram_svg(r2))
    r3 = run_calculation('safety.slope_stability', {'slope_height_m': 6, 'slope_ratio_hv': 1.5, 'soil_unit_weight_kN_m3': 18, 'cohesion_kPa': 15, 'friction_deg': 20, 'surcharge_kPa': 10})
    ET.fromstring(render_calc_diagram_svg(r3))
    r4 = run_calculation('safety.temp_water_supply', {'construction_water_m3_d': 300, 'site_population': 200, 'living_area_population': 300, 'site_area_m2': 10000, 'pipe_length_m': 200})
    assert '利用率' in render_calc_diagram_svg(r4)


def test_cli_calc_out_svg(tmp_path, capsys):
    from tenderblueprint.cli import main
    pfile = tmp_path / 'params.json'
    pfile.write_text(json.dumps({'arrangement': 'double_single', 'span_m': 12, 'uniform_load_kN_per_m': 10, 'pin_diameter_mm': 38, 'pin_count': 20}), encoding='utf-8')
    outj, outm, outt, outsvg = tmp_path / 'r.json', tmp_path / 'r.md', tmp_path / 'r.typ', tmp_path / 'r.svg'
    assert main(['calc', '--id', 'safety.bailey_beam', '--input', str(pfile), '--out-json', str(outj), '--out-md', str(outm), '--out-typ', str(outt), '--out-svg', str(outsvg), '--json']) == 0
    svg_text = outsvg.read_text(encoding='utf-8')
    assert svg_text.startswith('<svg')
    ET.fromstring(svg_text)


INVALID_VALUES = [float('nan'), float('inf'), True]


def test_safety_temp_water_supply_invalid_inputs():
    base = {'construction_water_m3_d': 300, 'site_population': 200, 'living_area_population': 300, 'site_area_m2': 10000, 'pipe_length_m': 200}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['construction_water_m3_d'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.temp_water_supply', p)


def test_safety_protection_shed_invalid_inputs():
    base = {'section_spec': 'I20a', 'span_m': 4, 'dead_load_kN_per_m2': 0.5, 'live_load_kN_per_m2': 1.0, 'impact_load_kN': 8, 'spacing_m': 1.0, 'column_height_m': 3.0, 'foundation_capacity_kPa': 400}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['span_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.protection_shed', p)


def test_safety_temp_wall_wind_invalid_inputs():
    base = {'wall_height_m': 2.4, 'wall_length_m': 10, 'basic_wind_pressure_kPa': 0.35, 'wall_weight_kN_per_m': 4.0, 'column_spec': '[10', 'column_spacing_m': 3.0, 'foundation_capacity_kPa': 150, 'overturn_arm_m': 1.2}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['basic_wind_pressure_kPa'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.temp_wall_wind', p)


def test_safety_concrete_pumping_invalid_inputs():
    base = {'horizontal_length_m': 100, 'vertical_height_m': 30, 'elbow_count': 4, 'hose_length_m': 10, 'flow_m3_h': 60, 'pressure_loss_per_100m_MPa': 3.0, 'pump_rated_pressure_MPa': 8.0, 'pipe_diameter_mm': 125, 'support_spacing_m': 2.0}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['horizontal_length_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.concrete_pumping', p)


def test_safety_blasting_safety_invalid_inputs():
    base = {'charge_per_delay_kg': 10, 'K_factor': 150, 'v_allow_mm_s': 2.0, 'actual_distance_m': 100, 'protected_distance_m': 100}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['charge_per_delay_kg'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.blasting_safety', p)


def test_safety_hazardous_classifier_invalid_inputs():
    base = {'category': 'excavation', 'excavation_depth_m': 5.5}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['excavation_depth_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.hazardous_classifier', p)
