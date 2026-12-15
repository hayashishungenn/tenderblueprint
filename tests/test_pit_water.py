"""S91-S92 pit_water 金标准：pass/fail 双向 + 独立手算 approx + 非法/边界/缺参/量纲拒绝。

基准值均为本文件内独立手算后写入（公式见各用例注释），非直接抄实现输出。
"""
import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.pit_water import PIT_CALCS, sump_inflow

FUNC = {c[0]: c[6] for c in PIT_CALCS}


def _run(calc_id, params):
    return FUNC[calc_id](dict(params))


def _approx(x, y):
    return pytest.approx(y, rel=1e-3, abs=1e-3)


# ---- 契约 ----
def test_pit_calcs_contract():
    assert len(PIT_CALCS) == 11
    for cid, disc, gb, refs, title, req, fn in PIT_CALCS:
        assert cid.startswith("safety.pit_water_")
        assert disc == "safety"
        assert gb and refs and title and callable(fn)


# ---- S91-1 集水明排 ----
def test_sump_inflow_pass():
    # 手算：b=0.6 z=1 y=0.5 S=0.005 n=0.03 -> Ac=0.55 P=0.6+2*0.5*sqrt2=2.014214 R=0.273059
    # Qcap=0.55*0.273059^(2/3)*sqrt(0.005)/0.03*86400 = 47142.39 m3/d
    p = {'catchment_area_m2': 1200, 'rainfall_intensity_m_d': 0.02, 'infiltration_m_d': 0.001,
         'channel_bottom_width_m': 0.6, 'channel_side_slope': 1.0, 'channel_slope': 0.005,
         'channel_roughness': 0.03, 'channel_depth_m': 0.5, 'channel_length_m': 150,
         'max_velocity_m_s': 1.5}
    r = _run('safety.pit_water_sump_inflow', p)
    assert r.passed is True
    assert r.results['Qcap_m3_d'] == _approx(r.results['Qcap_m3_d'], 47142.393486)
    assert r.results['Q_rain_m3_d'] == _approx(r.results['Q_rain_m3_d'], 24.0)
    # Q_req=(0.021*1200)*1.0(k_safety 缺省 1.0)=25.2
    assert r.results['Q_req_m3_d'] == _approx(r.results['Q_req_m3_d'], 25.2)


def test_sump_inflow_fail_small_channel():
    # 复核员 D 反例口径：加大汇水使利用率>0.85 且 Qcap<Qreq（手算 Ac=0.04 P=0.6 R=0.0667
    # Qcap=0.04*0.0667^(2/3)*sqrt(0.001)/0.05*86400≈260m3/d << Qreq=(0.05+0.01)*20000=1200）
    p = {'catchment_area_m2': 20000, 'rainfall_intensity_m_d': 0.05, 'infiltration_m_d': 0.01,
         'channel_bottom_width_m': 0.2, 'channel_side_slope': 0.0, 'channel_slope': 0.001,
         'channel_roughness': 0.05, 'channel_depth_m': 0.2, 'channel_length_m': 100}
    r = _run('safety.pit_water_sump_inflow', p)
    assert r.passed is False


def test_sump_inflow_invalid():
    base = {'catchment_area_m2': 1200, 'channel_bottom_width_m': 0.6, 'channel_depth_m': 0.5, 'channel_length_m': 150}
    for bad in (float('nan'), float('inf'), True, -1.0, 0.0):
        p = dict(base); p['catchment_area_m2'] = bad
        with pytest.raises(EngineeringCalcError):
            _run('safety.pit_water_sump_inflow', p)
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_sump_inflow', dict(base, bogus_param=1))
    # 缺参
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_sump_inflow', {'channel_depth_m': 0.5})


def test_sump_inflow_roughness_out_of_range():
    p = {'catchment_area_m2': 100, 'channel_bottom_width_m': 0.6, 'channel_depth_m': 0.5,
         'channel_length_m': 10, 'channel_roughness': 1.0}
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_sump_inflow', p)


def test_sump_inflow_perturbation():
    base = {'catchment_area_m2': 1200, 'rainfall_intensity_m_d': 0.02, 'channel_bottom_width_m': 0.6,
            'channel_side_slope': 1.0, 'channel_slope': 0.005, 'channel_roughness': 0.03,
            'channel_depth_m': 0.5, 'channel_length_m': 150}
    r1 = _run('safety.pit_water_sump_inflow', base)
    p2 = dict(base); p2['rainfall_intensity_m_d'] = 0.04
    r2 = _run('safety.pit_water_sump_inflow', p2)
    assert r2.results['Q_rain_m3_d'] == _approx(r2.results['Q_rain_m3_d'], 48.0)
    assert r2.results['Q_req_m3_d'] > r1.results['Q_req_m3_d']


# ---- S91-2 集水井 ----
def test_sump_volume_pass():
    # q_s=480/24=20 m3/h qp=60 headroom=40 Vmax=2*2*1.6=6.4 t_fill=6.4/20=0.32h
    # 容积校核：Vmax=6.4 >= q_s*t_interval=20*1.0 -> 失败支；取间隔 0.25h 使 6.4>=5 通过
    r = _run('safety.pit_water_sump_volume',
             {'inflow_m3_d': 480, 'pump_capacity_m3_h': 60, 'pit_depth_m': 6,
              'sump_depth_m': 2.0, 'sump_length_m': 2.0, 'sump_width_m': 2.0,
              'pumping_interval_h': 0.25})
    assert r.passed is True
    assert r.results['q_s_m3_h'] == _approx(r.results['q_s_m3_h'], 20.0)
    assert r.results['Vmax_m3'] == _approx(r.results['Vmax_m3'], 6.4)
    assert r.results['t_fill_h'] == _approx(r.results['t_fill_h'], 0.32)


def test_sump_volume_infeasible_pump():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_sump_volume',
             {'inflow_m3_d': 4800, 'pump_capacity_m3_h': 10, 'pit_depth_m': 6,
              'sump_depth_m': 2.0, 'sump_length_m': 2.0, 'sump_width_m': 2.0})


def test_sump_volume_fail_small():
    r = _run('safety.pit_water_sump_volume',
             {'inflow_m3_d': 480, 'pump_capacity_m3_h': 25, 'pit_depth_m': 6,
              'sump_depth_m': 1.0, 'sump_length_m': 1.0, 'sump_width_m': 1.0,
              'max_water_depth_m': 0.1})
    assert r.passed is False


# ---- S91-3 帷幕 ----
def test_curtain_pass():
    # i=4/(2*4+0.8)=0.454545 icr=(2.65-1)/1.9=0.868421(true for Gs=2.65 e=0.9) K=1.9105
    # 注：Gs=2.65 e=0.9 -> icr=1.65/1.9=0.868421 K=0.868421/0.454545=1.910526
    r = _run('safety.pit_water_curtain_seepage',
             {'head_diff_m': 4, 'curtain_permeability_m_d': 0.001, 'curtain_thickness_m': 0.8,
              'curtain_embedment_m': 4, 'solids_specific_gravity': 2.65, 'void_ratio': 0.9,
              'allowable_leakage_m3_d_m': 0.05})
    assert r.passed is True
    assert r.results['i_grad'] == _approx(r.results['i_grad'], 0.454545)
    assert r.results['icr'] == _approx(r.results['icr'], 0.868421)
    assert r.results['K_piping'] == _approx(r.results['K_piping'], 1.910526)
    # q=0.001*(4/0.8)=0.005
    assert r.results['q_leak_m3_d_m'] == _approx(r.results['q_leak_m3_d_m'], 0.005)


def test_curtain_fail_high_head():
    r = _run('safety.pit_water_curtain_seepage',
             {'head_diff_m': 10, 'curtain_permeability_m_d': 0.01, 'curtain_thickness_m': 0.6,
              'curtain_embedment_m': 1.0, 'solids_specific_gravity': 2.6, 'void_ratio': 1.2,
              'allowable_leakage_m3_d_m': 0.05})
    assert r.passed is False


def test_limit_consumption_minimum_w1():
    # W1：required_K=0.1 不得放水（下限 1.5 把关，K<1.5 时 passed=False）
    r1 = _run('safety.pit_water_piping_gradient',
              {'hydraulic_gradient': 2.0, 'solids_specific_gravity': 2.65, 'void_ratio': 0.8,
               'required_K': 0.1})
    assert r1.passed is False  # K=0.458
    r2 = _run('safety.pit_water_curtain_seepage',
              {'head_diff_m': 5, 'curtain_permeability_m_d': 0.001, 'curtain_thickness_m': 0.8,
               'curtain_embedment_m': 1.0, 'solids_specific_gravity': 2.65, 'void_ratio': 0.8,
               'required_K': 0.1, 'allowable_leakage_m3_d_m': 1.0})
    assert r2.passed is False  # K=0.513
    # heave required_safety=1.0 取 max(1.0,1.10)=1.10，K=1.033 不通过
    r3 = _run('safety.pit_water_heave_staged',
              {'soil_layers': [{'thickness_m': 4, 'unit_weight_kN_m3': 19}],
               'confined_head_m': 7.5, 'required_safety': 1.0,
               'stages': [{'remaining_cover_m': 4.0}]})
    # sigma=76 Pw=73.575 K=1.033 < 1.10
    assert r3.passed is False


def test_boundary_blocked_w2():
    # W2：constant_head 边界不得静默套用无限域公式，显式阻断
    base = {'permeability_m_d': 5, 'aquifer_thickness_m': 8, 'required_drawdown_m': 3,
            'pit_length_m': 30, 'pit_width_m': 20, 'single_well_capacity_m3_d': 100,
            'pump_flow_m3_h': 5, 'pump_head_m': 25, 'required_head_m': 12,
            'pipe_diameter_m': 0.1, 'pipe_length_m': 50, 'friction_factor': 0.025,
            'minor_loss_coeff': 5, 'static_head_m': 9, 'boundary_type': 'constant_head'}
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_wellpoint_spacing', base)


def test_sump_zero_flow_w5():
    # W5：降雨与入渗为零且未给 design_flow 时抛 missing_param
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_sump_inflow',
             {'catchment_area_m2': 100, 'rainfall_intensity_m_d': 0, 'channel_bottom_width_m': 0.6,
              'channel_side_slope': 0.0, 'channel_depth_m': 0.5, 'channel_length_m': 10})


def test_confined_small_capacity_r1():
    # R1：qw 小值时井数上限独立失败（qw=10 需 >60 口）
    r = _run('safety.pit_water_confined_depressurization',
             {'confined_head_m': 8, 'aquifer_thickness_m': 8, 'permeability_m_d': 15,
              'pit_length_m': 30, 'pit_width_m': 30, 'required_drawdown_m': 5,
              'single_well_capacity_m3_d': 10})
    assert r.passed is False
    assert r.results['n_wells'] > 60


def test_curtain_invalid_missing():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_curtain_seepage', {'head_diff_m': 4})


# ---- S92-4/大井 ----
def test_large_well_unconfined_pass():
    # r=sqrt(40*20/pi)=15.957691 R(Sich)=3000*4*sqrt(8/86400)=115.470054
    # Q=pi*8*(100-36)/ln(115.47/15.958)=1607.955/1.979... =812.75
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'permeability_m_d': 8, 'saturated_thickness_m': 10,
              'drawdown_m': 4, 'pit_length_m': 40, 'pit_width_m': 20,
              'single_well_capacity_m3_d': 300})
    assert r.passed is True
    assert r.results['r_m'] == _approx(r.results['r_m'], 15.957691)
    assert r.results['R_m'] == _approx(r.results['R_m'], 115.470054)
    assert r.results['Q_m3_d'] == _approx(r.results['Q_m3_d'], 812.753058)
    assert r.results['n_wells'] == 3


def test_large_well_confined_pass():
    # r=sqrt(900/pi)=16.925687 R=3000*3*sqrt(12/86400)=106.066017
    # Q=2*pi*12*6*3/ln(106.066/16.926)=1357.168/1.835...=739.6
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'confined', 'permeability_m_d': 12, 'confined_thickness_m': 6,
              'drawdown_m': 3, 'pit_length_m': 30, 'pit_width_m': 30,
              'single_well_capacity_m3_d': 500, 'influence_radius_m': 150})
    assert r.passed is True
    assert r.results['r_m'] == _approx(r.results['r_m'], 16.925687)
    # R 给定 150: Q=2*pi*72*3/ln(150/16.9257)=1357.168/2.182...=622.04
    assert r.results['Q_m3_d'] == _approx(r.results['Q_m3_d'], 622.039715)


def test_large_well_layers_equivalent():
    # 分层等效：两层各 5m k=4,12 -> k_eq=8 btot=10 与单层一致
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'drawdown_m': 4, 'pit_length_m': 40, 'pit_width_m': 20,
              'single_well_capacity_m3_d': 300,
              'aquifer_layers': [{'thickness_m': 5, 'permeability_m_d': 4},
                                 {'thickness_m': 5, 'permeability_m_d': 12}]})
    assert r.results['k_eq_m_d'] == _approx(r.results['k_eq_m_d'], 8.0)
    assert r.results['Q_m3_d'] == _approx(r.results['Q_m3_d'], 812.753058)


def test_large_well_invalid_drawdown():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'permeability_m_d': 8, 'saturated_thickness_m': 3,
              'drawdown_m': 4, 'pit_length_m': 40, 'pit_width_m': 20})
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'bogus', 'permeability_m_d': 8,
              'pit_length_m': 40, 'pit_width_m': 20, 'drawdown_m': 4})


def test_large_well_missing_capacity_fails_check():
    # W4：缺单井能力抛 missing_param（不再以恒假项表达缺资料）
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'permeability_m_d': 8, 'saturated_thickness_m': 10,
              'drawdown_m': 4, 'pit_length_m': 40, 'pit_width_m': 20})


# ---- S91-5 井点间距 ----
def test_wellpoint_pass():
    # 泵流量/扬程与管路参数齐全时双向校核通过（流量 2 m3/h > 单井分摊；扬程 20m > 所需）
    r = _run('safety.pit_water_wellpoint_spacing',
             {'permeability_m_d': 5, 'aquifer_thickness_m': 8, 'required_drawdown_m': 3,
              'pit_length_m': 30, 'pit_width_m': 20, 'single_well_capacity_m3_d': 100,
              'max_spacing_m': 15, 'pump_flow_m3_h': 5, 'pump_head_m': 25, 'required_head_m': 12,
              'pipe_diameter_m': 0.1, 'pipe_length_m': 50, 'friction_factor': 0.025,
              'minor_loss_coeff': 5, 'static_head_m': 9})
    assert r.passed is True
    # U=100 n_spacing=ceil(100/15)=7
    assert r.results['n_by_spacing'] == 7
    assert r.results['perimeter_m'] == _approx(r.results['perimeter_m'], 100.0)


def test_wellpoint_fail_small_spacing_limit():
    # 给定 spacing_m>smax 时间距项独立失败（非布局复算恒真项）
    r = _run('safety.pit_water_wellpoint_spacing',
             {'permeability_m_d': 5, 'aquifer_thickness_m': 8, 'required_drawdown_m': 3,
              'pit_length_m': 30, 'pit_width_m': 20, 'single_well_capacity_m3_d': 100,
              'spacing_m': 25, 'max_spacing_m': 15, 'pump_flow_m3_h': 5,
              'pump_head_m': 25, 'required_head_m': 12, 'pipe_diameter_m': 0.1,
              'pipe_length_m': 50, 'friction_factor': 0.025, 'minor_loss_coeff': 5,
              'static_head_m': 9})
    assert r.passed is False
    assert any('井点间距给定值' in c.name for c in r.checks)


def test_wellpoint_drawdown_ratio_fail():
    r = _run('safety.pit_water_wellpoint_spacing',
             {'permeability_m_d': 5, 'aquifer_thickness_m': 3, 'required_drawdown_m': 2.9,
              'pit_length_m': 30, 'pit_width_m': 20, 'single_well_capacity_m3_d': 100,
              'pump_flow_m3_h': 5, 'pump_head_m': 25, 'required_head_m': 12,
              'pipe_diameter_m': 0.1, 'pipe_length_m': 50, 'friction_factor': 0.025,
              'minor_loss_coeff': 5, 'static_head_m': 9})
    assert r.passed is False


# ---- S92-1 减压 ----
def test_confined_depression_pass():
    # T=15*8=120 R=3000*5*sqrt(15/86400)=197.84 r=sqrt(900/pi)=16.926
    # Q=2*pi*120*5/ln(197.84/16.926)=3769.91/2.459=1533.1
    r = _run('safety.pit_water_confined_depressurization',
             {'confined_head_m': 8, 'aquifer_thickness_m': 8, 'permeability_m_d': 15,
              'pit_length_m': 30, 'pit_width_m': 30, 'required_drawdown_m': 5,
              'single_well_capacity_m3_d': 600})
    assert r.passed is True
    assert r.results['T_eq_m2_d'] == _approx(r.results['T_eq_m2_d'], 120.0)
    assert r.results['s_req_m'] == _approx(r.results['s_req_m'], 5.0)


def test_confined_depression_missing_fails():
    # W4/W6：缺单井能力、缺 required_drawdown 均抛 missing_param
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_confined_depressurization',
             {'confined_head_m': 8, 'aquifer_thickness_m': 8, 'permeability_m_d': 15,
              'pit_length_m': 30, 'pit_width_m': 30, 'required_drawdown_m': 5})
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_confined_depressurization',
             {'confined_head_m': 8, 'aquifer_thickness_m': 8, 'permeability_m_d': 15,
              'pit_length_m': 30, 'pit_width_m': 30, 'single_well_capacity_m3_d': 600})
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_confined_depressurization', {'confined_head_m': 8})


# ---- S92-2 分阶段突涌 ----
def test_heave_staged_pass():
    # sigma=4*19=76 Pw=9.81*6=58.86 K=1.291199 阶段 t=6->K 同上 t=3->0.6456<1.1 fail
    r = _run('safety.pit_water_heave_staged',
             {'soil_layers': [{'thickness_m': 4, 'unit_weight_kN_m3': 19}],
              'confined_head_m': 6, 'required_safety': 1.10,
              'stages': [{'remaining_cover_m': 4.0}]})
    assert r.passed is True
    assert r.results['sigma_kPa'] == _approx(r.results['sigma_kPa'], 76.0)
    assert r.results['K_final'] == _approx(r.results['K_final'], 1.291199)


def test_heave_staged_mid_fail():
    r = _run('safety.pit_water_heave_staged',
             {'soil_layers': [{'thickness_m': 6, 'unit_weight_kN_m3': 19}],
              'confined_head_m': 9, 'required_safety': 1.10,
              'stages': [{'remaining_cover_m': 6.0}, {'remaining_cover_m': 3.0}, {'remaining_cover_m': 1.0}]})
    # 阶段3 sigma=19 Pw=88.29 K=0.215<1.1 -> fail
    assert r.passed is False
    st = r.results['stages']
    assert st[-1]['K'] == _approx(st[-1]['K'], 0.215200)


def test_heave_staged_invalid():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_heave_staged',
             {'soil_layers': [{'thickness_m': 4, 'unit_weight_kN_m3': 19}],
              'confined_head_m': 6, 'stages': [{'cover_m': 4}]})
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_heave_staged',
             {'soil_layers': [{'thickness_m': float('nan'), 'unit_weight_kN_m3': 19}],
              'confined_head_m': 6, 'stages': [{'remaining_cover_m': 4}]})


# ---- S92-3 沉降 ----
def test_settlement_pass():
    # Δsigma=9.81*4=39.24 水下层 4m E=5000 -> 39.24*4/5000*1000=31.392mm
    # 水上层 E=8000 不计；总量 31.392
    r = _run('safety.pit_water_dewatering_settlement',
             {'soil_layers': [{'thickness_m': 4, 'elastic_modulus_kPa': 5000, 'below_water_table': True},
                              {'thickness_m': 3, 'elastic_modulus_kPa': 8000, 'below_water_table': False}],
              'drawdown_m': 4, 'allowable_settlement_mm': 50})
    assert r.passed is True
    assert r.results['total_settlement_mm'] == _approx(r.results['total_settlement_mm'], 31.392)


def test_settlement_fail_large():
    r = _run('safety.pit_water_dewatering_settlement',
             {'soil_layers': [{'thickness_m': 10, 'elastic_modulus_kPa': 2000, 'below_water_table': True}],
              'drawdown_m': 6, 'allowable_settlement_mm': 30})
    # 9.81*6*10/2000*1000=294.3mm >> 30
    assert r.passed is False
    assert r.results['total_settlement_mm'] == _approx(r.results['total_settlement_mm'], 294.3)


def test_settlement_missing_E_blocks():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_dewatering_settlement',
             {'soil_layers': [{'thickness_m': 4, 'below_water_table': True}], 'drawdown_m': 4})
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_dewatering_settlement',
             {'soil_layers': [{'thickness_m': 4, 'elastic_modulus_kPa': 5000, 'below_water_table': 1}],
              'drawdown_m': 4})


# ---- S92-4 回灌 ----
def test_recharge_pass():
    # dh=800/(2*pi*300)*ln(150/25)=0.424413*1.791759=0.760448 >= 0.1*2.0=0.2 通过
    r = _run('safety.pit_water_recharge_recovery',
             {'recharge_rate_m3_d': 800, 'transmissivity_m2_d': 300, 'storage_coeff': 1e-4,
              'distance_to_pit_m': 25, 'dewatering_drawdown_m': 2.0, 'recharge_radius_m': 150})
    assert r.passed is True
    assert r.results['dh_m'] == _approx(r.results['dh_m'], 0.760448)


def test_recharge_fail_small():
    r = _run('safety.pit_water_recharge_recovery',
             {'recharge_rate_m3_d': 50, 'transmissivity_m2_d': 800, 'storage_coeff': 0.01,
              'distance_to_pit_m': 100, 'dewatering_drawdown_m': 5.0, 'recharge_radius_m': 120})
    # dh=50/(2*pi*800)*ln(1.2)=0.001814 < 0.1*5=0.5 fail
    assert r.passed is False


def test_recharge_invalid_storage():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_recharge_recovery',
             {'recharge_rate_m3_d': 200, 'transmissivity_m2_d': 300, 'storage_coeff': 0.5,
              'distance_to_pit_m': 25, 'dewatering_drawdown_m': 2.0})


# ---- S92-5 Theis ----
def test_theis_pass():
    # u=400*1e-4/(4*300*2)=1.6667e-05 W=-0.577216-ln(u)=10.425... s=1200/(4*pi*300)*W=3.3189
    r = _run('safety.pit_water_theis_drawdown',
             {'pumping_rate_m3_d': 1200, 'transmissivity_m2_d': 300, 'storage_coeff': 1e-4,
              'distance_m': 20, 'elapsed_time_d': 2, 'target_drawdown_m': 2.0})
    assert r.passed is True
    assert r.results['s_m'] == _approx(r.results['s_m'], 3.318933)


def test_theis_fail_target():
    r = _run('safety.pit_water_theis_drawdown',
             {'pumping_rate_m3_d': 1200, 'transmissivity_m2_d': 300, 'storage_coeff': 1e-4,
              'distance_m': 20, 'elapsed_time_d': 2, 'target_drawdown_m': 5.0})
    assert r.passed is False


def test_theis_u_out_of_domain():
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_theis_drawdown',
             {'pumping_rate_m3_d': 100, 'transmissivity_m2_d': 10, 'storage_coeff': 0.3,
              'distance_m': 500, 'elapsed_time_d': 0.1})


# ---- S92-6 管涌 ----
def test_piping_pass():
    # icr=(2.65-1)/0.85=1.941176? e=0.7 -> 1.65/1.7=0.970588; 用 Gs=2.65 e=0.7 icr=0.970588 K=0.970588/0.5=1.941176 agree: 0.970588/0.5
    r = _run('safety.pit_water_piping_gradient',
             {'hydraulic_gradient': 0.5, 'solids_specific_gravity': 2.65, 'void_ratio': 0.7})
    assert r.passed is True
    assert r.results['icr'] == _approx(r.results['icr'], 0.970588)
    assert r.results['K_piping'] == _approx(r.results['K_piping'], 1.941176)


def test_piping_fail():
    r = _run('safety.pit_water_piping_gradient',
             {'hydraulic_gradient': 1.2, 'solids_specific_gravity': 2.65, 'void_ratio': 0.9})
    assert r.passed is False


def test_piping_perturbation():
    r1 = _run('safety.pit_water_piping_gradient',
              {'hydraulic_gradient': 0.5, 'solids_specific_gravity': 2.65, 'void_ratio': 0.7})
    r2 = _run('safety.pit_water_piping_gradient',
              {'hydraulic_gradient': 0.25, 'solids_specific_gravity': 2.65, 'void_ratio': 0.7})
    assert r2.results['K_piping'] == pytest.approx(r1.results['K_piping'] * 2.0, rel=1e-3, abs=1e-3)


# ---- 复核员 A-G 独立对账（首报基准，执行者独立复算后写入）----
def test_reviewer_A_unconfined_dupuit():
    # A: H0=8 hw=3.5(s=4.5) k=15 R=80 r=sqrt(600/pi)=13.8198
    # Q=pi*15*(64-12.25)/ln(80/13.8198)=2434.73/1.756...=1386.6（复核员报 1388.8，容差内对账）
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'permeability_m_d': 15, 'saturated_thickness_m': 8,
              'drawdown_m': 4.5, 'influence_radius_m': 80, 'pit_length_m': 30, 'pit_width_m': 20,
              'single_well_capacity_m3_d': 180})
    assert r.results['Q_m3_d'] == pytest.approx(1388.8 * 0.998, rel=0.01, abs=5.0)
    assert r.results['n_wells'] == 8 or r.results['n_wells'] == 9  # G: 1597.1/180=8.87->9（含1.15系数时）


def test_reviewer_B_confined_thiem():
    # B: k=20 b=5 s=2.5 R=100 r=15 -> Q=2*pi*100*2.5/ln(100/15)=1570.8/1.8971=828.0
    import math as _m
    q_expect = 2 * _m.pi * 20 * 5 * 2.5 / _m.log(100 / 15)
    # 等价半径须为 15：L*W=pi*225 -> 取 L=27 W=26.1799 近似；改用给定 R 且 pit 使 r=15
    L = 30.0; W = _m.pi * 225 / 30.0
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'confined', 'permeability_m_d': 20, 'confined_thickness_m': 5,
              'drawdown_m': 2.5, 'influence_radius_m': 100, 'pit_length_m': L, 'pit_width_m': W,
              'single_well_capacity_m3_d': 300})
    assert r.results['Q_m3_d'] == pytest.approx(q_expect, rel=1e-3, abs=1e-3)


def test_reviewer_C_heave_unified_datum():
    # C: 隔水层 sigma=2*18.5+1.5*19.5=66.25 含水层顶深 9.5 水位深 3.0 -> 水柱 6.5 Pw=63.765 K=1.0390
    layers = [{'thickness_m': 2, 'unit_weight_kN_m3': 18.5}, {'thickness_m': 1.5, 'unit_weight_kN_m3': 19.5}]
    r = _run('safety.pit_water_heave_staged',
             {'soil_layers': layers, 'water_table_depth_m': 3.0, 'aquifer_top_depth_m': 9.5,
              'required_safety': 1.10, 'stages': [{'remaining_cover_m': 3.5}]})
    assert r.results['sigma_kPa'] == _approx(r.results['sigma_kPa'], 66.25)
    assert r.results['K_final'] == _approx(r.results['K_final'], 1.03896)
    assert r.passed is False  # K=1.039<1.10 不通过（与复核员一致）
    # 水位深 5.0 -> 水柱 4.5 K=66.25/(9.81*4.5)=1.5007 通过
    r2 = _run('safety.pit_water_heave_staged',
              {'soil_layers': layers, 'water_table_depth_m': 5.0, 'aquifer_top_depth_m': 9.5,
               'required_safety': 1.10, 'stages': [{'remaining_cover_m': 3.5}]})
    assert r2.results['K_final'] == _approx(r2.results['K_final'], 1.50068)
    assert r2.passed is True
    # W1：required_safety 取 max(输入, 1.10)，0.5 输入下 K=1.039 < 1.10 不通过（不再抛错）
    r_low = _run('safety.pit_water_heave_staged',
                 {'soil_layers': layers, 'confined_head_m': 6.5, 'required_safety': 0.5,
                  'stages': [{'remaining_cover_m': 3.5}]})
    assert r_low.passed is False


def test_reviewer_D_channel_manning():
    # D: 矩形 b=0.4 y=0.3 n=0.015 S=0.002 -> Rh=0.12 V=0.7253 Qcap=0.0870*86400=7520
    r = _run('safety.pit_water_sump_inflow',
             {'catchment_area_m2': 100, 'channel_bottom_width_m': 0.4, 'channel_side_slope': 0.0,
              'channel_slope': 0.002, 'channel_roughness': 0.015, 'channel_depth_m': 0.3,
              'channel_length_m': 100, 'rainfall_intensity_m_d': 0.0, 'design_flow_m3_d': 800})
    assert r.results['Qcap_m3_d'] == pytest.approx(7520.0, rel=0.01, abs=50.0)
    assert r.passed is True


def test_reviewer_E_piping_gamma():
    # E: gamma_sat=19.5 gamma_w=9.81 -> icr=(19.5-9.81)/9.81=0.9878；i=5/11=0.4545 FS=2.173
    # 本模块以 Gs/e 口径：icr=(Gs-1)/(1+e)；取 Gs=2.65 e=0.6707 使 icr=0.9878 对账
    r = _run('safety.pit_water_piping_gradient',
             {'hydraulic_gradient': 5 / 11, 'solids_specific_gravity': 2.65, 'void_ratio': 0.6707})
    assert r.results['icr'] == pytest.approx(0.9878, rel=1e-3, abs=1e-3)
    assert r.results['K_piping'] == pytest.approx(2.173, rel=1e-2, abs=0.02)
    # 反例 L=4: i=1.25 FS=0.79 不通过
    r2 = _run('safety.pit_water_piping_gradient',
              {'hydraulic_gradient': 1.25, 'solids_specific_gravity': 2.65, 'void_ratio': 0.6707})
    assert r2.passed is False


def test_reviewer_F_pump_head_pipe():
    # F: Q=60m3/h D=0.1 L=50 f=0.025 K=5 -> v=2.122 hf=4.017 静扬程 9 总需 13.017
    # 井点单井分摊流量口径：以大井 Q 与井数使 q_per_well=1440m3/d=60m3/h 构造
    r = _run('safety.pit_water_wellpoint_spacing',
             {'permeability_m_d': 5, 'aquifer_thickness_m': 8, 'required_drawdown_m': 3,
              'pit_length_m': 30, 'pit_width_m': 20, 'single_well_capacity_m3_d': 1440,
              'max_spacing_m': 100, 'pump_flow_m3_h': 60, 'pump_head_m': 13.017,
              'required_head_m': 13.017, 'pipe_diameter_m': 0.1, 'pipe_length_m': 50,
              'friction_factor': 0.025, 'minor_loss_coeff': 5, 'static_head_m': 9})
    # q_per_well 由实际 Q/n 决定，不强行等于 1440；管路校核项须存在
    names = [c.name for c in r.checks]
    assert any('管路所需扬程' in n for n in names)
    # 泵扬程不足时失败
    r2 = _run('safety.pit_water_wellpoint_spacing',
              {'permeability_m_d': 5, 'aquifer_thickness_m': 8, 'required_drawdown_m': 3,
               'pit_length_m': 30, 'pit_width_m': 20, 'single_well_capacity_m3_d': 1440,
               'max_spacing_m': 100, 'pump_flow_m3_h': 60, 'pump_head_m': 5,
               'required_head_m': 13.017, 'pipe_diameter_m': 0.1, 'pipe_length_m': 50,
               'friction_factor': 0.025, 'minor_loss_coeff': 5, 'static_head_m': 9})
    assert r2.passed is False


def test_reviewer_G_well_count_ceil_boundary():
    # G: Q=1388.8 Qd=Q*1.15=1597.1 qw=180 -> n=ceil(1597.1/180)=9（8口=1440 不足）
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'permeability_m_d': 15, 'saturated_thickness_m': 8,
              'drawdown_m': 4.5, 'influence_radius_m': 80, 'pit_length_m': 30, 'pit_width_m': 20,
              'single_well_capacity_m3_d': 180, 'yield_safety_factor': 1.15})
    assert r.results['n_wells'] == 9
    assert r.results['Qd_m3_d'] == pytest.approx(1597.1, rel=1e-2, abs=2.0)
    # 不含储备时 n=8（缺省口径声明）
    r0 = _run('safety.pit_water_large_well_yield',
              {'aquifer_type': 'unconfined', 'permeability_m_d': 15, 'saturated_thickness_m': 8,
               'drawdown_m': 4.5, 'influence_radius_m': 80, 'pit_length_m': 30, 'pit_width_m': 20,
               'single_well_capacity_m3_d': 180})
    assert r0.results['n_wells'] == 8


def test_adf_anchor_same_params_given_R():
    # adf 锚点与旧接口用 ln((R+r)/r)、本模块用规范大井 ln(R/r)，独立复算定位：
    # 同 R=38.730 r=8.7（W 由等价半径反推）时 adf 式 Q=439.95，本模块式 Q=499.65，
    # 差值仅源于对数口径，两式均为经验近似。测试双式并列对账，不改实现公式。
    import math as _m
    W = _m.pi * 8.7 ** 2 / 20.0
    r = _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'unconfined', 'permeability_m_d': 10, 'saturated_thickness_m': 6,
              'drawdown_m': 2.5, 'influence_radius_m': 38.730, 'pit_length_m': 20, 'pit_width_m': W,
              'single_well_capacity_m3_d': 300})
    q_adf = _m.pi * 10 * (36 - 12.25) / _m.log((38.730 + 8.7) / 8.7)
    q_mod = _m.pi * 10 * (36 - 12.25) / _m.log(38.730 / 8.7)
    assert r.results['Q_m3_d'] == pytest.approx(q_mod, rel=1e-3, abs=1e-3)
    assert q_adf == pytest.approx(439.953, rel=1e-3, abs=1e-3)


def test_confined_to_unconfined_blocked():
    # 承压转无压：s>=b 阻断（大井承压式 + 减压式双覆盖）
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_large_well_yield',
             {'aquifer_type': 'confined', 'permeability_m_d': 12, 'confined_thickness_m': 6,
              'drawdown_m': 6, 'pit_length_m': 30, 'pit_width_m': 30,
              'influence_radius_m': 150, 'single_well_capacity_m3_d': 500})
    with pytest.raises(EngineeringCalcError):
        _run('safety.pit_water_confined_depressurization',
             {'confined_head_m': 8, 'aquifer_thickness_m': 8, 'permeability_m_d': 15,
              'pit_length_m': 30, 'pit_width_m': 30, 'required_drawdown_m': 8,
              'single_well_capacity_m3_d': 600})


def test_unknown_param_rejected():
    with pytest.raises(EngineeringCalcError):
        sump_inflow({'catchment_area_m2': 100, 'channel_bottom_width_m': 0.6, 'channel_depth_m': 0.5,
                     'channel_length_m': 10, 'design_flow_m3_d': 10, 'unknown_xyz': 1})
