"""S87–S88 pit_support 九项：手算基准 + 矩阵十件套（通过/失败/边界/缺参/量纲类型/
异常值/扰动/不适用）。直调领域函数（注册归 I，后续由集成测试覆盖入口）。"""
import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.pit_support import (
    PIT_CALCS, anchor, brace_rc, column, corner_brace, embedment,
    section_capacity, stacked, steel_strut, strut_assembly,
)

BAD_VALS = [float("nan"), float("inf"), True, "x", -1.0]


def _raises(fn, params, code=None):
    with pytest.raises(EngineeringCalcError) as ei:
        fn(params)
    if code is not None:
        assert ei.value.code == code, ei.value.code
    return ei.value


def _sec_base():
    return {"support_type": "sheet_pile_per_m", "section_modulus_cm3_per_m": 2000,
            "allowable_stress_MPa": 215, "design_moment_kNm_m": 400}


def _emb_base(**kw):
    p = {"excavation_depth_m": 5, "embed_depth_m": 6, "water_mode": "dry",
         "pit_water_mode": "dewatered_below_pit_bottom",
         "soil_layers": [{"thickness_m": 11, "unit_weight_kN_m3": 18,
                          "friction_deg": 30, "cohesion_kPa": 0}]}
    p.update(kw)
    return p


def _anchor_base():
    return {"design_pressure_kPa": 100, "horizontal_spacing_m": 2, "vertical_spacing_m": 3,
            "inclination_deg": 15, "free_length_m": 20, "bonded_length_m": 8,
            "slip_surface_distance_m": 15, "anchor_tensile_capacity_kN": 800}


def _steel_base():
    return {"design_pressure_kPa": 50, "horizontal_spacing_m": 8, "vertical_spacing_m": 3,
            "section_spec": "I32a", "strut_length_m": 16, "lateral_support_spacing_m": 8}


def _brace_base():
    return {"width_mm": 800, "height_mm": 800, "concrete_grade": "C40",
            "design_axial_force_kN": 5000, "design_moment_kNm": 300, "support_spacing_m": 8}


def _corner_base():
    return {"design_component_force_kN": 500, "plan_angle_deg": 45,
            "section_spec": "I32a", "in_plane_length_m": 6, "out_of_plane_length_m": 6}


def _lattice_base():
    return {"support_type": "lattice_steel", "design_axial_force_kN": 2000,
            "limb_count": 4, "limb_area_mm2": 4860, "limb_inertia_mm4": 3620000,
            "limb_spacing_mm": 400, "batten_spacing_mm": 600, "support_spacing_m": 5}


def _assy_base(**kw):
    p = {"strut_type": "steel_waler", "support_model": "simply_supported",
         "span_m": 8, "line_load_kN_m": 10, "section_spec": "I32a", "support_level_depth_m": 5,
         "stages": [{"excavation_depth_m": 2, "strut_status": "not_installed",
                     "bottom_slab_cast": False, "permanent_strength_reached": False},
                    {"excavation_depth_m": 5, "strut_status": "installed",
                     "bottom_slab_cast": False, "permanent_strength_reached": False},
                    {"excavation_depth_m": 8, "strut_status": "removed",
                     "bottom_slab_cast": True, "permanent_strength_reached": True}]}
    p.update(kw)
    return p


def _secant_base():
    return {"system_type": "secant_pile_wall", "pile_diameter_mm": 800, "pile_spacing_m": 0.6,
            "cover_mm": 50, "concrete_grade": "C30", "provided_As_mm2": 2500,
            "design_moment_kNm": 400, "joint_water_pressure_kPa": 60, "joint_seal_capacity_kPa": 100}


# ---------------------------------------------------------------- 注册契约
def test_pit_calcs_contract():
    assert len(PIT_CALCS) == 9
    ids = [c[0] for c in PIT_CALCS]
    assert len(set(ids)) == 9
    assert all(i.startswith("safety.pit_support_") for i in ids)
    for calc_id, discipline, gb_codes, refs, title, required, func in PIT_CALCS:
        assert discipline == "safety"
        assert gb_codes and all(isinstance(g, str) and g for g in gb_codes)
        assert refs and all(any(ch.isdigit() for ch in r) for r in refs)
        assert callable(func)
    old_ids = {"safety.excavation_dewatering", "safety.slope_stability", "safety.cantilever_pile",
               "safety.soil_nail_wall", "safety.gravity_retaining", "safety.confined_water_heave",
               "safety.hazardous_classifier"}
    assert not (set(ids) & old_ids)


# ---------------------------------------------------------------- 1 截面
def test_section_sheet_handcalc_and_bounds():
    r = section_capacity(_sec_base())
    assert r.results["Mcap_kNm_per_m"] == pytest.approx(430.0, rel=1e-9)
    assert r.passed is True
    assert [c.name for c in r.checks] == ["截面弯曲应力(MPa)"]
    # 设计弯矩提高至临界 430：util 恰等判过（base eps 计入侧）
    p = _sec_base(); p["design_moment_kNm_m"] = 430
    r2 = section_capacity(p)
    assert r2.passed is True
    # 超临界失败
    p = _sec_base(); p["design_moment_kNm_m"] = 500
    assert section_capacity(p).passed is False
    # 扰动：超载同比例放大，应力单调上升
    p = _sec_base(); p["design_moment_kNm_m"] = 400 * 1.5
    assert section_capacity(p).results["sigma_MPa"] > r.results["sigma_MPa"]
    # 量纲错位：每延米口径混入 pile_spacing_m 拒绝
    p = _sec_base(); p["pile_spacing_m"] = 0.4
    _raises(section_capacity, p, "param_conflict")
    # 缺参 / 非法值
    p = _sec_base(); del p["design_moment_kNm_m"]
    _raises(section_capacity, p, "missing_param")
    for bad in BAD_VALS:
        p = _sec_base(); p["section_modulus_cm3_per_m"] = bad
        _raises(section_capacity, p)
    p = _sec_base(); p["nonsense"] = 1
    _raises(section_capacity, p, "unknown_param")


def test_section_material_library_path():
    # 不给允许应力：走 Q235B(t=16) f=215 查表；W=2000 同上基准
    p = _sec_base(); del p["allowable_stress_MPa"]
    p["plate_thickness_mm"] = 16
    r = section_capacity(p)
    assert r.results["f_MPa"] == pytest.approx(215.0, rel=1e-9)
    assert r.results["Mcap_kNm_per_m"] == pytest.approx(430.0, rel=1e-9)
    # 厚 20mm 落 Q235B 16–40 分组 f=205
    p["plate_thickness_mm"] = 20
    r = section_capacity(p)
    assert r.results["f_MPa"] == pytest.approx(205.0, rel=1e-9)


def test_section_steel_smw_and_units():
    # 型钢 I32a：Wx=692cm3, f=205(Q235B t=9.5->215? tw=9.5 走 0-16 分组 215)
    r = section_capacity({"support_type": "steel_section", "section_spec": "I32a",
                          "design_moment_kNm": 100})
    assert r.results["Wx_cm3"] == pytest.approx(692.0, rel=1e-9)
    assert r.results["Mcap_kNm"] == pytest.approx(692 * 215 / 1000, rel=1e-3)
    # SMW：W/m = 692/0.6，M=100 -> sigma=100000/(692/0.6)
    r = section_capacity({"support_type": "smw_wall", "section_spec": "I32a",
                          "pile_spacing_m": 0.6, "design_moment_kNm_m": 100})
    assert r.results["W_cm3_per_m"] == pytest.approx(692 / 0.6, rel=1e-9)
    assert r.passed is True
    # 量纲错：桩距填 600（mm 数值当 m）被范围拒
    _raises(section_capacity, {"support_type": "smw_wall", "section_spec": "I32a",
                               "pile_spacing_m": 600, "design_moment_kNm_m": 100}, "param_out_of_range")
    # 未知规格
    _raises(section_capacity, {"support_type": "steel_section", "section_spec": "NOPE",
                               "design_moment_kNm": 10}, "section_not_found")


def test_section_rc_handcalc_anchor():
    # I 侧锚点：b300 h600 h0=540 fc14.3 fy360 As1000 -> x83.916, Mu179.295
    # 本模块 rc_pile 每延米口径需桩距；取距 0.5m -> M/m 换算，验单桩 Mcap
    r = section_capacity({"support_type": "rc_pile", "width_mm": 300, "height_mm": 600,
                          "cover_mm": 60, "concrete_grade": "C30", "provided_As_mm2": 1000,
                          "design_moment_kNm": 100, "pile_spacing_m": 0.5})
    assert r.results["Mcap_kNm_per_pile"] == pytest.approx(179.295, rel=1e-3, abs=1e-3)
    assert r.results["h0_mm"] == pytest.approx(540.0, rel=1e-9)
    # 仅 legacy 筛查（GB55003 检查未启用）→ 待核，不再以 passed 推断通过
    assert r.passed is False
    assert "gb55003_concrete_grade_cover_checks_not_enabled" in (r.results.get("pending_items") or [])
    # x/ξb 超筋封顶：As 巨量 -> over_reinforced 且承载力不随 As 线性放大
    r2 = section_capacity({"support_type": "rc_pile", "width_mm": 300, "height_mm": 600,
                           "cover_mm": 60, "concrete_grade": "C30", "provided_As_mm2": 20000,
                           "design_moment_kNm": 300})
    assert r2.results["over_reinforced"] is True
    assert r2.results["Mcap_kNm_per_pile"] < 179.295 * 20
    # 配筋不足（低于 As_min）失败
    r3 = section_capacity({"support_type": "rc_pile", "width_mm": 300, "height_mm": 600,
                           "cover_mm": 60, "concrete_grade": "C30", "provided_As_mm2": 100,
                           "design_moment_kNm": 10})
    assert r3.results["As_min_mm2"] > 100
    assert r3.passed is False
    # 地连墙每延米：设计弯矩先乘槽宽
    r4 = section_capacity({"support_type": "diaphragm_wall", "width_mm": 1000, "height_mm": 800,
                           "cover_mm": 50, "concrete_grade": "C30", "provided_As_mm2": 5000,
                           "design_moment_kNm_m": 500})
    assert "design_moment_kNm_per_segment" in r4.results
    assert r4.results["design_moment_kNm_per_segment"] == pytest.approx(500.0, rel=1e-9)


# ---------------------------------------------------------------- 2 嵌固
def test_embedment_dry_handcalc():
    r = embedment(_emb_base())
    # phi30: Ka=1/3, 坑底主动压 gamma*H*Ka=30 kPa (注:复核员口径 gamma18*5/3=30)
    assert r.results["pa_at_pit_bottom_kPa"] == pytest.approx(30.0, rel=1e-6)
    assert r.results["Kov"] == pytest.approx(1.460556, rel=1e-3)
    assert all(check.passed for check in r.checks)
    assert r.results["pending_items"] == ["elastic_foundation_beam_not_modeled"]
    assert r.to_dict()["results"]["output_status"] == "pending"
    assert r.passed is False
    # phi0/c0: 坑底 90kPa, 绕桩底 Kov=0.162 不通过（手算 Ea=1089, Ep=324, Mov=3993, Mp=648）
    p = _emb_base(); p["soil_layers"][0]["friction_deg"] = 0
    r0 = embedment(p)
    assert r0.results["pa_at_pit_bottom_kPa"] == pytest.approx(90.0, rel=1e-6)
    assert r0.results["Kov"] == pytest.approx(0.162284, rel=1e-3)
    assert r0.passed is False


def test_embedment_hydrostatic_separation():
    p = _emb_base(water_mode="hydrostatic", groundwater_depth_m=2)
    p["soil_layers"] = [{"thickness_m": 11, "unit_weight_kN_m3": 18,
                         "saturated_unit_weight_kN_m3": 20,
                         "friction_deg": 30, "cohesion_kPa": 0}]
    r = embedment(p)
    # sigma'(5) = 18*2 + (20-9.81)*3 = 36 + 30.57 = 66.57; pa_eff=Ka*66.57=22.19; u=9.81*3=29.43
    assert r.results["pa_eff_at_pit_bottom_kPa"] == pytest.approx(22.19, rel=1e-3)
    assert r.results["u_at_pit_bottom_kPa"] == pytest.approx(29.43, rel=1e-3)
    assert r.results["pa_at_pit_bottom_kPa"] == pytest.approx(22.19 + 29.43, rel=1e-3)
    assert any("双计" in a for a in r.assumptions)


def test_embedment_blocking_and_bad_inputs():
    # water_mode 缺失 -> missing_param（不得默认干土）
    p = _emb_base(); del p["water_mode"]
    _raises(embedment, p, "missing_param")
    # hydrostatic 缺水位 -> missing_param
    p = _emb_base(water_mode="hydrostatic")
    _raises(embedment, p, "missing_param")
    # 水位深度与高程混填（负值/超深）拒绝
    p = _emb_base(water_mode="hydrostatic", groundwater_depth_m=-3)
    _raises(embedment, p, "param_out_of_range")
    p = _emb_base(water_mode="hydrostatic", groundwater_depth_m=99)
    _raises(embedment, p, "param_out_of_range")
    # 层表未覆盖 H+D -> pending 阻断，不外推
    p = _emb_base(); p["soil_layers"][0]["thickness_m"] = 8
    _raises(embedment, p, "pending_verification")
    # 水位下缺饱和重度 -> pending
    p = _emb_base(water_mode="hydrostatic", groundwater_depth_m=2)
    _raises(embedment, p, "pending_verification")
    # 层厚非单调/负层厚/量纲错（重度填 18000 N/m3 量级）
    p = _emb_base(); p["soil_layers"] = [{"thickness_m": -1, "unit_weight_kN_m3": 18,
                                          "friction_deg": 30, "cohesion_kPa": 0}]
    _raises(embedment, p, "param_not_positive")
    p = _emb_base(); p["soil_layers"][0]["unit_weight_kN_m3"] = 18000
    _raises(embedment, p, "param_out_of_range")
    for bad in BAD_VALS:
        p = _emb_base(); p["excavation_depth_m"] = bad
        _raises(embedment, p)
    # 防放水封底（与旧 slope_stability 取 max 口径一致）：输入 0.1 时有效限值仍为 1.20，phi0 工况不得通过
    p = _emb_base(); p["soil_layers"][0]["friction_deg"] = 0; p["required_overturn"] = 0.1
    assert embedment(p).passed is False
    # 输入高于下限时以输入为准（取较大者）
    p = _emb_base(); p["required_overturn"] = 2.0
    assert embedment(p).passed is False  # Kov=1.461<2.0
    # 未知参数拒绝
    p = _emb_base(); p["dry_slope"] = 1
    _raises(embedment, p, "unknown_param")
    # 坑内未疏干工况阻断（复核 R2：不得按已疏干假通过）
    p = _emb_base(pit_water_mode="not_dewatered")
    _raises(embedment, p, "pending_verification")


def test_embedment_undrained_total_mode():
    p = _emb_base(water_mode="undrained_total")
    p["soil_layers"] = [{"thickness_m": 11, "unit_weight_kN_m3": 18, "friction_deg": 0,
                         "cohesion_kPa": 0, "undrained_shear_strength_kPa": 30}]
    r = embedment(p)
    # pa(5)=sigma+q-2cu=90-60=30；坑底总土压 30
    assert r.results["pa_at_pit_bottom_kPa"] == pytest.approx(30.0, rel=1e-6)
    assert any("不得与有效应力口径混用" in a for a in r.assumptions)
    # 缺 cu -> missing
    p2 = _emb_base(water_mode="undrained_total")
    _raises(embedment, p2, "missing_param")


# ---------------------------------------------------------------- 3 锚索
def test_anchor_handcalc_and_pass():
    r = anchor(_anchor_base())
    assert r.results["Nh_kN_per_anchor"] == pytest.approx(600.0, rel=1e-9)
    assert r.results["T_design_kN"] == pytest.approx(621.165708, rel=1e-3)
    # 待核项未闭合 → 状态待核（不得显示通过）
    assert r.passed is False
    assert r.results.get("pending_items")
    # 倾角扰动：角度增大轴力单调上升
    p = _anchor_base(); p["inclination_deg"] = 45
    assert anchor(p).results["T_design_kN"] > r.results["T_design_kN"]
    # 角度趋零临界：cos->1，T->Nh（边界可达，不除零）
    p = _anchor_base(); p["inclination_deg"] = 0
    assert anchor(p).results["T_design_kN"] == pytest.approx(600.0, rel=1e-9)


def test_anchor_blocking_cases():
    # 缺滑裂面距离 -> pending 阻断（不自算滑裂面）
    p = _anchor_base(); del p["slip_surface_distance_m"]
    _raises(anchor, p, "pending_verification")
    # 自由段未穿滑裂面 -> not_applicable 阻断
    p = _anchor_base(); p["free_length_m"] = 10
    _raises(anchor, p, "not_applicable")
    # 缺抗拔承载力：不输出抗拔通过，仅轴力校核 + 待核假设 + 机读 pending_items
    p = _anchor_base()
    r = anchor(p)
    assert any("抗拔承载力待核" in a for a in r.assumptions)
    assert all("抗拔" not in c.name for c in r.checks)
    assert r.results["pending_items"] == ["bonded_pullout_capacity", "lock_off_force"]
    assert r.passed is False  # P1：待核项存在不得显示通过；已给校核项为分项结果
    assert all(c.passed for c in r.checks)
    # 给了抗拔且不满足 -> 失败
    p = _anchor_base(); p["bonded_pullout_capacity_kN"] = 500
    assert anchor(p).passed is False
    # 锁定力超限失败
    p = _anchor_base(); p["lock_off_force_kN"] = 900
    assert anchor(p).passed is False
    for bad in BAD_VALS:
        p = _anchor_base(); p["design_pressure_kPa"] = bad
        _raises(anchor, p)


# ---------------------------------------------------------------- 4 钢支撑
def test_steel_strut_handcalc_and_stability():
    r = steel_strut(_steel_base())
    assert r.results["N_design_kN"] == pytest.approx(1200.0, rel=1e-9)
    # lambda = L0/iy = 8000/36.2
    assert r.results["lambda"] == pytest.approx(220.994475, rel=1e-3)
    # I32a iy=3.62cm, L0=8m 远超长细比限值 -> 不通过（稳定与长细比双控）
    assert r.passed is False
    # 缩短侧向支点间距至 3m：lambda=82.87, phi 提升，通过与否按承载力
    p = _steel_base(); p["lateral_support_spacing_m"] = 3
    r2 = steel_strut(p)
    assert r2.results["lambda"] == pytest.approx(82.873, rel=1e-3)
    assert r2.results["phi"] > r.results["phi"]
    # 温度升温增轴力（全约束筛查方向）
    p = _steel_base(); p["temperature_change_C"] = 20
    r3 = steel_strut(p)
    assert r3.results["thermal_force_kN"] > 0
    assert r3.results["N_design_kN"] > r.results["N_design_kN"]
    # 预加力透传
    p = _steel_base(); p["prestress_force_kN"] = 300
    assert steel_strut(p).results["N_design_kN"] == pytest.approx(1500.0, rel=1e-9)
    # 缺温度/预加力 -> 待核假设 + 机读 pending_items（不得静默假定为零已含）
    assert any("温度轴力待核" in a for a in r.assumptions)
    assert any("预加力待核" in a for a in r.assumptions)
    assert r.results["pending_items"] == ["temperature_force", "prestress_force"]


def test_steel_strut_bad_inputs():
    for bad in BAD_VALS:
        p = _steel_base(); p["lateral_support_spacing_m"] = bad
        _raises(steel_strut, p)
    p = _steel_base(); del p["section_spec"]
    _raises(steel_strut, p, "missing_param")
    # 压应力区不可达：倾角无关，间距超上限拒绝（量纲错位）
    p = _steel_base(); p["horizontal_spacing_m"] = 8000
    _raises(steel_strut, p, "param_out_of_range")


# ---------------------------------------------------------------- 5 混凝土支撑
def test_brace_rc_handcalc_and_missing_moment():
    r = brace_rc(_brace_base())
    assert r.results["Ncap_squash_kN"] == pytest.approx(12224.0, rel=1e-9)
    assert r.results["pending_items"] == ["pm_interaction_curve"]
    assert r.passed is False  # P1：压弯相关面待核，不得显示通过
    assert all(c.passed for c in r.checks)
    # 缺偏心弯矩阻断（不得只按轴压假通过）
    p = _brace_base(); del p["design_moment_kNm"]
    _raises(brace_rc, p, "missing_param")
    # 弯矩超限失败
    p = _brace_base(); p["design_moment_kNm"] = 99999
    assert brace_rc(p).passed is False
    # 长细比超限失败（间距放大）
    p = _brace_base(); p["support_spacing_m"] = 30
    assert brace_rc(p).passed is False
    for bad in BAD_VALS:
        p = _brace_base(); p["design_axial_force_kN"] = bad
        _raises(brace_rc, p)


# ---------------------------------------------------------------- 6 角撑
def test_corner_brace_handcalc_and_governing():
    r = corner_brace(_corner_base())
    assert r.results["N_design_kN"] == pytest.approx(500 / math.cos(math.radians(45)), rel=1e-9)
    # I32a iy=3.62 外平面长细比 165.7 控制（非仅平面内）
    assert r.results["lambda_out"] == pytest.approx(165.745856, rel=1e-3)
    assert r.results["lambda_governing"] == pytest.approx(r.results["lambda_out"], rel=1e-9)
    assert r.passed is False  # 外平面超限
    # 缩短平面外长度至 3m 通过候选（承载力仍需满足，选小分量）
    p = _corner_base(); p["design_component_force_kN"] = 100; p["out_of_plane_length_m"] = 3
    assert corner_brace(p).passed is True
    # 竖向倾角叠加：N 进一步放大
    p = _corner_base(); p["vertical_inclination_deg"] = 30
    assert corner_brace(p).results["N_design_kN"] > r.results["N_design_kN"]
    for bad in BAD_VALS:
        p = _corner_base(); p["in_plane_length_m"] = bad
        _raises(corner_brace, p)


# ---------------------------------------------------------------- 7 立柱
def test_column_lattice_handcalc():
    r = column(_lattice_base())
    # I = 4*(3620000 + 4860*200^2) = 792080000; A=19440; i=sqrt(I/A)=201.85mm
    assert r.results["i_total_mm"] == pytest.approx(201.854, rel=1e-3)
    assert r.results["i_limb_mm"] == pytest.approx(27.292, rel=1e-3)
    assert r.results["lambda_overall"] == pytest.approx(24.770, rel=1e-3)
    assert r.results["lambda_limb"] == pytest.approx(21.984, rel=1e-3)
    assert r.passed is False  # P1：压弯/节点待核项存在，不得显示通过
    assert r.results.get("pending_items")
    assert all(c.passed for c in r.checks)
    assert any("禁用单分肢" in a for a in r.assumptions)
    # 分肢长细比超限失败（缀板间距放大）
    p = _lattice_base(); p["batten_spacing_mm"] = 2000
    assert column(p).passed is False
    # 整体长细比超限失败（L0=35m -> lambda约173>150）
    p = _lattice_base(); p["support_spacing_m"] = 35
    assert column(p).passed is False
    # 缀板抗剪未成对给 -> 缺参阻断；成对给且超限 -> 失败
    p = _lattice_base(); p["batten_shear_force_kN"] = 100
    _raises(column, p, "missing_param")
    p = _lattice_base(); p["batten_shear_force_kN"] = 100; p["batten_shear_capacity_kN"] = 50
    assert column(p).passed is False
    # 柱脚偏心超限失败
    p = _lattice_base(); p["base_eccentricity_mm"] = 100; p["base_moment_capacity_kNm"] = 100
    assert column(p).results["base_moment_kNm"] == pytest.approx(200.0, rel=1e-9)
    assert column(p).passed is False
    # 缺项时明示待核且不伪造通过项；pending_items 机读标记与 passed 语义分离
    assert any("缀板/缀条抗剪待核" in a for a in r.assumptions)
    assert any("柱脚偏心待核" in a for a in r.assumptions)
    assert r.results["pending_items"] == ["batten_shear", "base_eccentricity"]
    assert r.passed is False  # P1：待核项存在不得显示通过
    assert all(c.passed for c in r.checks)


def test_column_rc_solid_and_bad_inputs():
    p = {"support_type": "rc_solid", "width_mm": 600, "height_mm": 600,
         "concrete_grade": "C30", "design_axial_force_kN": 2000,
         "design_moment_kNm": 100, "support_spacing_m": 6}
    r = column(p)
    assert r.results["Ncap_squash_kN"] == pytest.approx(14.3 * 360000 / 1000, rel=1e-9)
    assert r.passed is True
    p2 = dict(p); del p2["design_moment_kNm"]
    _raises(column, p2, "missing_param")
    p3 = _lattice_base(); p3["limb_count"] = 3
    _raises(column, p3, "param_out_of_range")
    p4 = _lattice_base(); p4["design_moment_kNm"] = 10
    _raises(column, p4, "param_conflict")
    for bad in BAD_VALS:
        p5 = _lattice_base(); p5["support_spacing_m"] = bad
        _raises(column, p5)


# ---------------------------------------------------------------- 8 装拆
def test_strut_assembly_simple_handcalc():
    r = strut_assembly(_assy_base())
    # w=10, L=8 简支 M=10*64/8=80
    assert r.results["Mmid_kNm"] == pytest.approx(80.0, rel=1e-9)
    assert r.results["stage_violation_count"] == 0
    assert r.passed is True
    assert len(r.results["stages"]) == 3
    # 连续梁须外部系数，缺失阻断
    p = _assy_base(support_model="continuous_beam")
    _raises(strut_assembly, p, "pending_verification")
    p = _assy_base(support_model="continuous_beam", support_moment_factor=0.125, span_moment_factor=0.07)
    r = strut_assembly(p)
    assert r.results["Msup_kNm"] == pytest.approx(80.0, rel=1e-9)  # 0.125*10*64
    # 简支模型禁给连续系数
    p = _assy_base(support_moment_factor=0.05)
    _raises(strut_assembly, p, "param_conflict")


def test_strut_assembly_stage_violations():
    # 先挖后装 + 未浇底板拆撑 -> 两步违规，passed False 且逐工况 reasons 可查
    p = _assy_base()
    p["stages"] = [{"excavation_depth_m": 6, "strut_status": "not_installed",
                    "bottom_slab_cast": False, "permanent_strength_reached": False},
                   {"excavation_depth_m": 8, "strut_status": "removed",
                     "bottom_slab_cast": False, "permanent_strength_reached": False}]
    r = strut_assembly(p)
    assert r.passed is False
    assert r.results["stage_violation_count"] == 2
    assert all(not s["ok"] and s["reasons"] for s in r.results["stages"])
    # 深度非严格递增拒绝
    p = _assy_base()
    p["stages"] = [{"excavation_depth_m": 5, "strut_status": "installed",
                    "bottom_slab_cast": False, "permanent_strength_reached": False},
                   {"excavation_depth_m": 5, "strut_status": "removed",
                     "bottom_slab_cast": True, "permanent_strength_reached": True}]
    _raises(strut_assembly, p, "param_out_of_range")
    # 状态倒退（removed 后重装）拒绝
    p = _assy_base()
    p["stages"] = [{"excavation_depth_m": 2, "strut_status": "removed",
                    "bottom_slab_cast": True, "permanent_strength_reached": True},
                   {"excavation_depth_m": 5, "strut_status": "installed",
                     "bottom_slab_cast": True, "permanent_strength_reached": True}]
    _raises(strut_assembly, p, "invalid_param")
    # 工况字段缺失阻断
    p = _assy_base()
    p["stages"] = [{"excavation_depth_m": 2, "strut_status": "not_installed",
                    "bottom_slab_cast": False}]
    _raises(strut_assembly, p, "missing_param")


# ---------------------------------------------------------------- 9 组合体系
def test_stacked_double_row_and_secant():
    r = stacked({"system_type": "double_row_piles", "row_spacing_m": 3,
                 "front_design_moment_kNm": 400, "rear_design_moment_kNm": 300,
                 "front_moment_capacity_kNm": 600, "rear_moment_capacity_kNm": 500,
                 "link_beam_design_moment_kNm": 200, "link_beam_capacity_kNm": 400})
    assert r.passed is True
    assert r.results["front_utilization"] == pytest.approx(2 / 3, rel=1e-9)
    assert any("简单相加" in a for a in r.assumptions)
    # 缺连梁作用 -> pending 阻断（禁叠加假通过）
    p = {"system_type": "double_row_piles", "row_spacing_m": 3,
         "front_design_moment_kNm": 400, "rear_design_moment_kNm": 300,
         "front_moment_capacity_kNm": 600, "rear_moment_capacity_kNm": 500,
         "link_beam_capacity_kNm": 400}
    _raises(stacked, p, "pending_verification")
    # 咬合桩：s>=d 不适用阻断
    p = _secant_base(); p["pile_spacing_m"] = 0.9
    _raises(stacked, p, "not_applicable")
    # 缺水止 -> pending 阻断（不得套整体刚度）
    p = _secant_base(); del p["joint_water_pressure_kPa"]
    _raises(stacked, p, "pending_verification")
    # 正常通过：结果含重叠段与分摊宽度口径
    r = stacked(_secant_base())
    assert r.results["overlap_mm"] == pytest.approx(200.0, rel=1e-9)
    assert "Mcap_kNm_per_pile" in r.results
    assert r.passed is True
    for bad in BAD_VALS:
        p = _secant_base(); p["pile_diameter_mm"] = bad
        _raises(stacked, p)
