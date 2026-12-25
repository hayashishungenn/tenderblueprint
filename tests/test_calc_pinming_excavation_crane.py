"""C8/C9 金标准：pass/fail 双向 + 独立手算数值 approx 断言 + 非法输入拒绝。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation


def test_safety_slope_stability_pass_and_fail():
    ok = run_calculation('safety.slope_stability', {'slope_height_m': 6, 'slope_ratio_hv': 1.5, 'soil_unit_weight_kN_m3': 18, 'cohesion_kPa': 15, 'friction_deg': 20, 'surcharge_kPa': 10})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    # 扩展圆心域后最小 Ks（手算网格搜索结果，浅层弧不再全丢弃）
    assert ok.results['Ks'] == pytest.approx(1.652617, rel=1e-3, abs=1e-3)
    assert ok.results['run_m'] == pytest.approx(9.0, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.slope_stability', {'slope_height_m': 10, 'slope_ratio_hv': 0.5, 'soil_unit_weight_kN_m3': 20, 'cohesion_kPa': 0, 'friction_deg': 10, 'surcharge_kPa': 30})
    assert bad.passed is False


def test_safety_cantilever_pile_pass_and_fail():
    ok = run_calculation('safety.cantilever_pile', {'excavation_depth_m': 5, 'embed_depth_m': 6, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 22, 'cohesion_kPa': 10, 'pile_diameter_mm': 800, 'pile_spacing_m': 1.0, 'steel_area_mm2': 2000})
    # 019 P1-7：嵌固段弯矩力臂待规范/专业复核，保留数值但 fail-closed 阻断通过
    assert ok.passed is False
    assert any('P1-7' in x for x in ok.blocked_reasons)
    assert ok.checks and ok.standard_refs
    assert ok.results['Ka'] == pytest.approx(0.454962, rel=1e-3, abs=1e-3)
    # 全桩长主动积分+梯形重心+Prandtl 抗隆起（手算 Nq=7.821120, Nc=16.882865, Kb=11.261218）
    assert ok.results['Kov'] == pytest.approx(1.488673, rel=1e-3, abs=1e-3)
    assert ok.results['Kb'] == pytest.approx(11.261218, rel=1e-3, abs=1e-3)
    # 均匀配筋圆截面 Mcap=0.38·As·fy·0.85d/1e6 = 0.38*2000*360*680/1e6
    assert ok.results['Mcap_pile_kNm'] == pytest.approx(186.048, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.cantilever_pile', {'excavation_depth_m': 8, 'embed_depth_m': 2, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 30, 'cohesion_kPa': 0, 'pile_diameter_mm': 600, 'pile_spacing_m': 1.5, 'steel_area_mm2': 500})
    assert bad.passed is False


def test_safety_soil_nail_wall_pass_and_fail():
    ok = run_calculation('safety.soil_nail_wall', {'excavation_depth_m': 5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 25, 'cohesion_kPa': 18, 'nail_length_m': 7, 'nail_diameter_mm': 110, 'nail_spacing_h_m': 1.5, 'nail_spacing_v_m': 1.5, 'nail_bar_diameter_mm': 20, 'nail_tensile_design_kN': 80, 'nail_axial_force_kN': 15, 'shotcrete_thickness_mm': 100})
    # P1 统一真值：待核/未验证项不得以 passed 推断通过；数值保留但状态待核
    assert ok.passed is False
    assert any("kt_full_length_R_nail_basis_unverified" in x for x in ok.results.get("pending_items", []))
    assert ok.checks and ok.standard_refs
    assert all(c.passed for c in ok.checks)
    assert ok.results['R_pull_kN'] == pytest.approx(60.475659, rel=1e-3, abs=1e-3)
    # 仅滑面后有效段贡献：R_pull_eff 按 L_eff=7−span，整体 Ks 手算 1.603829
    assert ok.results['R_pull_eff_kN'] == pytest.approx(32.956199, rel=1e-3, abs=1e-3)
    assert ok.results['Ks_internal'] == pytest.approx(1.603829, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.soil_nail_wall', {'excavation_depth_m': 8, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 10, 'cohesion_kPa': 0, 'nail_length_m': 2, 'nail_diameter_mm': 80, 'nail_spacing_h_m': 3.0, 'nail_spacing_v_m': 3.0, 'nail_bar_diameter_mm': 16, 'nail_tensile_design_kN': 50, 'nail_axial_force_kN': 120, 'shotcrete_thickness_mm': 50})
    assert bad.passed is False


def test_safety_gravity_retaining_pass_and_fail():
    ok = run_calculation('safety.gravity_retaining', {'wall_height_m': 4, 'wall_top_width_m': 1.2, 'wall_bottom_width_m': 3.2, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 20, 'cohesion_kPa': 5, 'surcharge_kPa': 20, 'base_friction': 0.5, 'foundation_capacity_kPa': 300})
    # 019 P0-1：e 实为距墙趾力臂而非形心偏心距；不凭模型补丁改公式，保留数值但 fail-closed 阻断通过
    assert ok.passed is False
    assert any('P0-1' in x for x in ok.blocked_reasons)
    assert ok.checks and ok.standard_refs
    assert ok.results['Ka'] == pytest.approx(0.490291, rel=1e-3, abs=1e-3)
    # 修正梯形重心与偏心定义后（手算脱开三角形分布 pmax=177.159053，Kov=2.415805）
    assert ok.results['Kov'] == pytest.approx(2.415805, rel=1e-3, abs=1e-3)
    assert ok.results['pmax_kPa'] == pytest.approx(177.159053, rel=1e-3, abs=1e-3)
    # 越出基底半宽时 fail-closed 抛统一 EngineeringCalcError，不再输出 999 假数
    with pytest.raises(EngineeringCalcError) as ei:
        run_calculation('safety.gravity_retaining', {'wall_height_m': 6, 'wall_top_width_m': 0.5, 'wall_bottom_width_m': 1.0, 'soil_unit_weight_kN_m3': 20, 'friction_deg': 35, 'cohesion_kPa': 0, 'base_friction': 0.3, 'foundation_capacity_kPa': 100})
    assert ei.value.code == "unverified_model_boundary"


def test_safety_confined_water_heave_pass_and_fail():
    ok = run_calculation('safety.confined_water_heave', {'confined_head_m': 6, 'soil_layers': [{'thickness_m': 4, 'unit_weight_kN_m3': 19}]})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['sigma_kPa'] == pytest.approx(76.0, rel=1e-3, abs=1e-3)
    assert ok.results['K'] == pytest.approx(1.291199, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.confined_water_heave', {'confined_head_m': 20, 'soil_layers': [{'thickness_m': 2, 'unit_weight_kN_m3': 18}]})
    assert bad.passed is False


def test_safety_tower_crane_pile_pass_and_fail():
    ok = run_calculation('safety.tower_crane_pile', {'pile_count': 4, 'pile_spacing_m': 3.0, 'cap_length_m': 6, 'cap_width_m': 6, 'cap_thickness_mm': 1200, 'h0_mm': 1150, 'concrete_grade': 'C30', 'pile_diameter_mm': 600, 'vertical_load_kN': 3000, 'moment_kNm': 2000, 'single_pile_comp_kN': 2000, 'single_pile_uplift_kN': 500, 'shear_capacity_kN': 2500})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Nmax_work_kN'] == pytest.approx(1083.333333, rel=1e-3, abs=1e-3)
    assert ok.results['Nmin_work_kN'] == pytest.approx(416.666667, rel=1e-3, abs=1e-3)
    # 45° 对角最不利：N/4 + M/(√2·s) = 750 + 2000/(1.4142*3)
    assert ok.results['Nmax_diag_kN'] == pytest.approx(1221.404521, rel=1e-3, abs=1e-3)
    # 单侧两桩剪力之和 2*1083.333
    assert ok.results['Vmax_kN'] == pytest.approx(2166.666667, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_pile', {'pile_count': 4, 'pile_spacing_m': 2.0, 'cap_length_m': 4, 'cap_width_m': 4, 'cap_thickness_mm': 800, 'vertical_load_kN': 6000, 'moment_kNm': 6000, 'single_pile_comp_kN': 1200, 'single_pile_uplift_kN': 200, 'shear_capacity_kN': 500})
    assert bad.passed is False


def test_safety_tower_crane_crossbeam_pass_and_fail():
    ok = run_calculation('safety.tower_crane_crossbeam', {'beam_length_m': 7, 'beam_width_m': 1.4, 'base_depth_m': 1.0, 'vertical_load_kN': 2000, 'moment_kNm': 1200, 'soil_capacity_kPa': 250})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['A_m2'] == pytest.approx(17.64, rel=1e-3, abs=1e-3)
    # 精确十字 Wx=11.067467，pmax=138.379+1200/11.067467=246.804582，核心距 Wx/A=0.627407
    assert ok.results['pmax_kPa'] == pytest.approx(246.804582, rel=1e-3, abs=1e-3)
    assert ok.results['e_core_m'] == pytest.approx(0.627407, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_crossbeam', {'beam_length_m': 5, 'beam_width_m': 1.0, 'base_depth_m': 0.8, 'vertical_load_kN': 3000, 'moment_kNm': 4000, 'soil_capacity_kPa': 120})
    assert bad.passed is False


def test_safety_tower_crane_attachment_pass_and_fail():
    # 未给单栓拉剪时由 Nmax 导出（拉=Nmax/n，剪=0.5·Nmax/n）：Nmax=133.333kN, n=6 → 22222.22N/11111.11N
    ok = run_calculation('safety.tower_crane_attachment', {'section_spec': 'HW200x200', 'tower_height_m': 40, 'attachment_spacing_m': 6, 'max_unbalanced_moment_kNm': 800, 'bolt_diameter_mm': 20, 'embed_depth_mm': 350, 'edge_distance_mm': 300, 'bolt_count': 6, 'thickness_mm': 16, 'grade': 'Q235B', 'concrete_grade': 'C30'})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results['Nmax_kN'] == pytest.approx(133.333333, rel=1e-3, abs=1e-3)
    assert ok.results['lambda'] == pytest.approx(119.521912, rel=1e-3, abs=1e-3)
    assert ok.results['Nt_per_bolt_N'] == pytest.approx(22222.222222, rel=1e-3, abs=1e-3)
    assert ok.results['V_per_bolt_N'] == pytest.approx(11111.111111, rel=1e-3, abs=1e-3)
    bad = run_calculation('safety.tower_crane_attachment', {'section_spec': 'I10', 'tower_height_m': 100, 'attachment_spacing_m': 9, 'max_unbalanced_moment_kNm': 3000, 'bolt_diameter_mm': 16, 'embed_depth_mm': 150, 'edge_distance_mm': 80, 'bolt_count': 2, 'tensile_N_per_bolt': 90000})
    assert bad.passed is False


def test_safety_hoist_foundation_pass_and_fail():
    ok = run_calculation('safety.hoist_foundation', {'machine_weight_kN': 150, 'cage_weight_kN': 50, 'load_kN': 100, 'foundation_length_m': 3.5, 'foundation_width_m': 3.0, 'foundation_thickness_mm': 400, 'h0_mm': 350, 'concrete_grade': 'C30', 'um_mm': 5200, 'soil_capacity_kPa': 150})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    # 动载 600kN + 基础自重 3.5*3*0.4*25=105 → Ntot=705，pbase=705/10.5=67.142857
    assert ok.results['Ntot_kN'] == pytest.approx(705.0, rel=1e-3, abs=1e-3)
    assert ok.results['pbase_kPa'] == pytest.approx(67.142857, rel=1e-3, abs=1e-3)
    assert ok.results['Fpk_kN'] == pytest.approx(1821.82, rel=1e-3, abs=1e-3)
    assert ok.results['M_edge_kNm'] == pytest.approx(211.751786, rel=1e-3, abs=1e-3)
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
    # 钢丝绳破断 205kN / 跑绳 27.778 = 7.38 ≥6.0；抗滑独立计算≠退化比 1.2×
    assert ok.results['Ks_rope'] == pytest.approx(7.38, rel=1e-3, abs=1e-3)
    assert ok.results['K_slide'] == pytest.approx(2.144339, rel=1e-3, abs=1e-3)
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
    base = {'excavation_depth_m': 5, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 25, 'cohesion_kPa': 18, 'nail_length_m': 7, 'nail_diameter_mm': 110, 'nail_spacing_h_m': 1.5, 'nail_spacing_v_m': 1.5, 'nail_bar_diameter_mm': 20, 'nail_tensile_design_kN': 80, 'nail_axial_force_kN': 15, 'shotcrete_thickness_mm': 100}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['excavation_depth_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.soil_nail_wall', p)


def test_safety_gravity_retaining_invalid_inputs():
    base = {'wall_height_m': 4, 'wall_top_width_m': 1.2, 'wall_bottom_width_m': 3.2, 'soil_unit_weight_kN_m3': 18, 'friction_deg': 20, 'cohesion_kPa': 5, 'surcharge_kPa': 20, 'base_friction': 0.5, 'foundation_capacity_kPa': 300}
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
    base = {'pile_count': 4, 'pile_spacing_m': 3.0, 'cap_length_m': 6, 'cap_width_m': 6, 'cap_thickness_mm': 1200, 'h0_mm': 1150, 'concrete_grade': 'C30', 'pile_diameter_mm': 600, 'vertical_load_kN': 3000, 'moment_kNm': 2000, 'single_pile_comp_kN': 2000, 'single_pile_uplift_kN': 500, 'shear_capacity_kN': 2500}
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
    base = {'section_spec': 'HW200x200', 'tower_height_m': 40, 'attachment_spacing_m': 6, 'max_unbalanced_moment_kNm': 800, 'bolt_diameter_mm': 20, 'embed_depth_mm': 350, 'edge_distance_mm': 300, 'bolt_count': 6, 'thickness_mm': 16, 'grade': 'Q235B', 'concrete_grade': 'C30'}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['attachment_spacing_m'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.tower_crane_attachment', p)


def test_safety_hoist_foundation_invalid_inputs():
    base = {'machine_weight_kN': 150, 'cage_weight_kN': 50, 'load_kN': 100, 'foundation_length_m': 3.5, 'foundation_width_m': 3.0, 'foundation_thickness_mm': 400, 'h0_mm': 350, 'concrete_grade': 'C30', 'um_mm': 5200, 'soil_capacity_kPa': 150}
    for bad_v in INVALID_VALUES + [-1.0]:
        p = dict(base)
        p['machine_weight_kN'] = bad_v
        with pytest.raises(EngineeringCalcError):
            run_calculation('safety.hoist_foundation', p)


def test_safety_hoist_foundation_minimal_not_crash():
    # 仅必填参数（缺省 fak=150、缺省动载/自重）不得除零崩溃
    r = run_calculation('safety.hoist_foundation', {'machine_weight_kN': 150, 'foundation_length_m': 3.5, 'foundation_width_m': 3.0, 'foundation_thickness_mm': 400, 'um_mm': 5200})
    assert r.results['Ntot_kN'] == pytest.approx(405.0, rel=1e-3, abs=1e-3)
    assert r.checks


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
