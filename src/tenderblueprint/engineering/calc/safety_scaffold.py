"""脚手架与操作平台计算（C6，JGJ 166/128/202、GB/T 19155、JGJ 80）。

公式均为可手算的规范筛查模型（假设中逐项声明适用边界）；
轴压稳定统一复用 GB 50017-2017 附录 D 解析函数（base.phi_stability），
双轴长细比取大者、稳定系数取小者取不利值。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade, get_section, get_steel_grade, get_tie_bolt, get_wire_rope
from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    opt_str,
    phi_stability,
    positive,
    ranged,
    reject_unknown,
    req_finite,
    req_str,
)


def _get_section(spec):
    try:
        return get_section(spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("section_not_found", f"型钢规格查无此项: {spec}", {"spec": spec}) from exc


def _get_grade(name, thick):
    try:
        return get_steel_grade(name, thick)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号/厚度查无此项: {name}/{thick}", {"grade": name}) from exc


def _get_rope(d):
    try:
        return get_wire_rope(d)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("wire_rope_not_found", f"钢丝绳查无此项: {d}mm", {"diameter_mm": d}) from exc


def _fy(grade_name: str) -> float:
    return 355.0 if grade_name.startswith("Q355") else 235.0


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


# ---------------------------------------------------------------- C6-1 碗扣
def scaffold_bowl(params: dict) -> CalcResult:
    reject_unknown(params, {
        "tube_spec", "grade", "thickness_mm", "is_support_frame", "step_m", "longitudinal_spacing_m",
        "transverse_spacing_m", "horizontal_load_kN_per_m2", "axial_load_kN",
        "horizontal_tube_span_m", "node_shear_capacity_kN", "node_shear_kN",
        "foundation_capacity_kPa", "footpad_area_m2",
    })
    spec = req_str(params, "tube_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    is_support = params.get("is_support_frame", True)
    if not isinstance(is_support, bool):
        raise EngineeringCalcError("invalid_param", "is_support_frame 必须为 bool", {"param": "is_support_frame"})
    step = positive(params, "step_m")
    la = positive(params, "longitudinal_spacing_m")
    lb = positive(params, "transverse_spacing_m")
    q = positive(params, "horizontal_load_kN_per_m2")
    N = positive(params, "axial_load_kN")
    span = _opt_positive(params, "horizontal_tube_span_m", la)
    node_cap = _opt_positive(params, "node_shear_capacity_kN", 5.0)
    node_load = non_negative(params, "node_shear_kN") if "node_shear_kN" in params else 0.0
    fak = _opt_positive(params, "foundation_capacity_kPa", 120.0)
    apad = _opt_positive(params, "footpad_area_m2", 0.15)

    sec = _get_section(spec)
    A = sec["A_cm2"] * 100.0
    I = sec["Ix_cm4"] * 1e4
    W = sec["Wx_cm3"] * 1e3
    ix = sec["ix_cm"] * 10.0
    iy = sec.get("iy_cm") or sec["ix_cm"]
    iy_mm = iy * 10.0
    # JGJ 166-2016 钢管默认 Q235；牌号可选并真实读取设计值（f/fy 联动）
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fy = _fy(grade_name)
    E = 206000.0
    # 横杆挠度/弯矩按横杆跨度 span（纵距口径承荷宽度取 la，计算跨度取 span 横杆口径分离）
    w_Nm = q * 1000.0 * la  # N/m（横杆按纵距承荷）
    M = w_Nm * span ** 2 / 8.0
    sig = M * 1000.0 / W
    defl = 5.0 * (w_Nm / 1000.0) * (span * 1000.0) ** 4 / (384.0 * E * I)
    mu = 1.2 if is_support else 1.5
    lam = mu * step * 1000.0 / min(ix, iy_mm)
    lam_lim = 150.0 if is_support else 210.0
    phi = phi_stability(lam, fy)
    Ncap = phi * A * f / 1000.0
    pbase = N / apad
    checks = [
        check_le("水平杆抗弯强度", sig, f, "MPa"),
        check_le("水平杆挠度", defl, span * 1000.0 / 150.0, "mm"),
        check_le("立杆长细比", lam, lam_lim, "-"),
        check_le("立杆轴压稳定(kN)", N, Ncap, "kN"),
        check_le("碗扣节点抗剪(kN)", node_load, node_cap, "kN"),
        check_le("地基承载力(kPa)", pbase, fak, "kPa"),
    ]
    return CalcResult(
        "safety.scaffold_bowl", "safety", "碗扣式钢管脚手架验算",
        ["JGJ 166-2016", "GB 55023-2022", "GB 50017-2017"],
        [f"管材 {spec} {grade_name} A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 ix={sec['ix_cm']}cm，f={f:g}MPa fy={fy:g}MPa（JGJ 166 默认 Q235，可选牌号）；"
         f"{'支撑架' if is_support else '外架'}，长细比限值 {lam_lim:g}，计算长度系数 mu={mu:g}；横杆计算跨度 {span}m（横杆口径），承荷宽度取纵距；"
         "横杆按简支均布模型筛查，节点抗剪按给定节点承载力比对，正式设计须按 JGJ 166 复核。"],
        dict(params),
        {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "lambda": lam, "phi": phi,
         "Ncap_kN": Ncap, "pbase_kPa": pbase},
        checks,
    )


# ---------------------------------------------------------------- C6-2 门式
def scaffold_portal(params: dict) -> CalcResult:
    reject_unknown(params, {
        "tube_spec", "frame_height_m", "step_m", "longitudinal_spacing_m",
        "transverse_spacing_m", "height_m", "level_load_kN_per_m2",
        "wind_pressure_kPa", "k_height_factor", "tie_spacing_m",
        "foundation_capacity_kPa", "footpad_area_m2",
    })
    spec = req_str(params, "tube_spec")
    h_frame = positive(params, "frame_height_m")
    step = positive(params, "step_m")
    la = positive(params, "longitudinal_spacing_m")
    lb = positive(params, "transverse_spacing_m")
    h = positive(params, "height_m")
    q = positive(params, "level_load_kN_per_m2")
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负", {"param": "wind_pressure_kPa"})
    k = _opt_positive(params, "k_height_factor", 0.9)
    tie_h = positive(params, "tie_spacing_m") if "tie_spacing_m" in params else 2 * step
    fak = _opt_positive(params, "foundation_capacity_kPa", 120.0)
    apad = _opt_positive(params, "footpad_area_m2", 0.15)

    sec = _get_section(spec)
    A = sec["A_cm2"] * 100.0
    I = sec["Ix_cm4"] * 1e4
    W = sec["Wx_cm3"] * 1e3
    _get_grade("Q235B", 16)
    f = 205.0
    E = 206000.0
    w_Nm = q * 1000.0 * la
    Mh = w_Nm * lb ** 2 / 8.0
    sigh = Mh * 1000.0 / W
    defl = 5.0 * (w_Nm / 1000.0) * (lb * 1000.0) ** 4 / (384.0 * E * I)
    # 单榀门架立杆轴力：层荷载按每榀两根立杆分担，叠加全高自重近似（0.35 kN/层）；k 仅折减承载力不折减荷载
    N = q * la * lb / 2.0 + 0.35 * math.ceil(h / step)  # kN
    lam_frame = h_frame * 1000.0 / (sec["ix_cm"] * 10.0)
    # 搭设高度调整系数 k 按 JGJ 128 阶梯口径筛查：高度越高 k 越小（仅用于稳定承载力折减）
    k_h = 1.0 if h <= 15 else (0.9 if h <= 30 else 0.8)
    lam = (step * 1000.0) / min(sec["ix_cm"] * 10.0, (sec.get("iy_cm") or sec["ix_cm"]) * 10.0) * 1.5
    phi = phi_stability(lam, 235.0)
    Ncap = phi * A * f / 1000.0 * k * k_h
    Nlw = w0 * tie_h * la * 1.5  # kN 连墙件抗风轴力（高度系数筛查 1.5）
    pbase = N / apad  # N 已含全高自重，不再重复叠加
    checks = [
        check_le("水平架抗弯强度", sigh, f, "MPa"),
        check_le("水平架挠度", defl, lb * 1000.0 / 150.0, "mm"),
        check_le("单榀门架立杆长细比", lam, 210.0, "-"),
        check_le("单榀门架稳定承载力(kN)", N, Ncap, "kN"),
        check_le("连墙件抗风轴力(kN)", Nlw, 8.0, "kN"),
        check_le("地基承载力(kPa)", pbase, fak, "kPa"),
    ]
    return CalcResult(
        "safety.scaffold_portal", "safety", "门式钢管脚手架验算",
        ["JGJ 128-2019", "GB 55023-2022", "GB 50017-2017"],
        [f"门架管材 {spec}，门架高 {h_frame}m、搭设高 {h}m；搭设高度调整系数 k_h={k_h:g}（JGJ 128 阶梯筛查），"
         "稳定承载力 = phi*A*f*k*k_h，正式设计须按 JGJ 128 门架稳定表与偏心核对。"],
        dict(params),
        {"Mh_Nm": Mh, "sigma_h_MPa": sigh, "deflection_mm": defl, "N_kN": N, "lambda": lam, "phi": phi,
         "lambda_frame": lam_frame, "k_h": k_h, "Ncap_kN": Ncap, "Nlw_kN": Nlw, "pbase_kPa": pbase},
        checks,
    )


# ---------------------------------------------------------------- C6-3 爬架
def climbing_scaffold(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "span_m", "chord_load_kN",
        "uniform_load_kN_per_m", "single_station_load_kN", "rated_capacity_kN",
        "uneven_factor", "through_bolt_spec", "wall_bolt_load_kN",
        "concrete_grade", "impact_load_kN", "fall_arrest_rated_kN",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "span_m")
    P_chord = positive(params, "chord_load_kN")
    w = non_negative(params, "uniform_load_kN_per_m") if "uniform_load_kN_per_m" in params else 0.0
    Ptot = positive(params, "single_station_load_kN")
    rated = positive(params, "rated_capacity_kN")
    kdyn = _opt_positive(params, "uneven_factor", 1.1)
    bolt_spec = req_str(params, "through_bolt_spec")
    wall_load = positive(params, "wall_bolt_load_kN")
    conc_grade = params.get("concrete_grade", "C30")
    if not isinstance(conc_grade, str) or not conc_grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    impact = positive(params, "impact_load_kN")
    arrest_rated = positive(params, "fall_arrest_rated_kN")

    sec = _get_section(spec)
    try:
        bolt = get_tie_bolt(bolt_spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {bolt_spec}", {"spec": bolt_spec}) from exc
    try:
        conc = get_concrete_grade(conc_grade)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_not_found", f"混凝土等级查无此项: {conc_grade}", {"grade": conc_grade}) from exc
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fy = _fy(grade_name)
    W = sec["Wx_cm3"] * 1e3
    I = sec["Ix_cm4"] * 1e4
    A = sec["A_cm2"] * 100.0
    E = 206000.0
    # 水平支承桁架弦杆：轴力 P_chord 与跨中弯矩取不利（弯矩由均布+集中）
    M = w * 1000.0 * L ** 2 / 8.0 + P_chord * 1000.0 * L / 4.0
    sig = M * 1000.0 / W
    defl = 5.0 * (w) * (L * 1000.0) ** 4 / (384.0 * E * I) + P_chord * 1000.0 * (L * 1000.0) ** 3 / (48.0 * E * I)
    # 立杆稳定：按弦杆轴向分量 P_chord 估算（计算长度取桁架跨度筛查）
    lam = L * 1000.0 / (sec["iy_cm"] * 10.0 if sec.get("iy_cm") else sec["ix_cm"] * 10.0)
    lam_lim = 150.0
    phi = phi_stability(lam, fy)
    Ncap = phi * A * f / 1000.0
    util_station = Ptot * kdyn / rated
    bolt_cap = bolt["tensile_design_N"] / 1000.0
    # 混凝土承压：承压面积取螺栓垫板 100x100mm 筛查
    p_conc = wall_load * 1000.0 / (100.0 * 100.0)
    fc = conc.get("fc_MPa") or 14.3
    checks = [
        check_le("水平支承桁架弦杆抗弯强度", sig, f, "MPa"),
        check_le("水平支承桁架挠度", defl, L * 1000.0 / 250.0, "mm"),
        check_le("竖向主框架立杆长细比", lam, lam_lim, "-"),
        check_le("竖向主框架轴压稳定(kN)", P_chord, Ncap, "kN"),
        check_le("提升工况单机位荷载利用率", util_station, 0.80, "-"),
        check_le("附墙支座穿墙螺栓抗拉(kN)", wall_load / 2.0, bolt_cap, "kN"),
        check_le("混凝土承压(MPa)", p_conc, 0.6 * fc, "MPa"),
        check_le("防坠落装置冲击载荷(kN)", impact, arrest_rated, "kN"),
    ]
    return CalcResult(
        "safety.climbing_scaffold", "safety", "附着式升降脚手架验算",
        ["JGJ 202-2010", "GB 55023-2022", "GB 50017-2017"],
        [f"型钢 {spec} {grade_name}；单机位荷载计入不均匀系数 ×{kdyn:g}，利用率限值 0.80；"
         "立杆稳定按桁架跨度计算长度筛查，双轴取不利，正式设计须按 JGJ 202 逐工况复核。"],
        dict(params),
        {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "lambda": lam, "phi": phi,
         "Ncap_kN": Ncap, "util_station": util_station, "bolt_cap_kN": bolt_cap, "p_conc_MPa": p_conc},
        checks,
    )


# ---------------------------------------------------------------- C6-4 吊篮
def suspended_basket(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "front_beam_length_m",
        "counterweight_kg", "counterweight_centroid_m", "suspension_load_kN",
        "rope_diameter_mm", "hoist_rated_kN", "load_kN_per_m", "rear_beam_length_m",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "front_beam_length_m")
    Lr = _opt_positive(params, "rear_beam_length_m", 1.5)
    Gp = positive(params, "counterweight_kg") * 9.81 / 1000.0  # kN
    b = positive(params, "counterweight_centroid_m")
    Fk = positive(params, "suspension_load_kN")
    # 悬挂机构前梁外伸 a 取前梁长，倾覆力矩 Fk*a
    a = L
    d_rope = positive(params, "rope_diameter_mm")
    hoist_rated = positive(params, "hoist_rated_kN")
    w = positive(params, "load_kN_per_m")

    sec = _get_section(spec)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    W = sec["Wx_cm3"] * 1e3
    I = sec["Ix_cm4"] * 1e4
    E = 206000.0
    # 前梁：悬挂点集中力 Fk 位于自由端 + 线荷载 w 均布；弯矩 Fk*L + w*L^2/2，挠度集中项+均布项
    M = Fk * 1000.0 * L + w * 1000.0 * L ** 2 / 2.0
    sig = M * 1000.0 / W
    defl_tip = Fk * 1000.0 * (L * 1000.0) ** 3 / (3.0 * E * I)
    defl_uniform = w * (L * 1000.0) ** 4 / (8.0 * E * I)
    defl = defl_tip + defl_uniform
    K_ot = Gp * b / (Fk * a) if Fk * a > 0 else 0.0
    rope = _get_rope(d_rope)
    Fb = rope["breaking_force_kN"]
    Ks = Fb / Fk if Fk > 0 else 0.0
    checks = [
        check_le("前梁抗弯强度", sig, f, "MPa"),
        check_le("前梁挠度", defl, L * 1000.0 / 250.0, "mm"),
        check_ge("抗倾覆安全系数", K_ot, 2.0, "-"),
        check_ge("钢丝绳安全系数", Ks, 9.0, "-"),
        check_le("提升机额定载荷(kN)", Fk, hoist_rated, "kN"),
        check_ge("后梁长度/前伸长度比", Lr / L, 1.0, "-"),
    ]
    return CalcResult(
        "safety.suspended_basket", "safety", "高处作业吊篮验算",
        ["GB/T 19155-2017", "GB 55023-2022", "GB 50017-2017"],
        [f"型钢 {spec} {grade_name}，前梁 {L}m、后梁 {Lr}m；抗倾覆 K=Gp*b/(Fk*a)≥2.0，钢丝绳安全系数≥9.0（GB/T 19155 筛查口径）；"
         "前梁弯矩按悬挂点集中力悬臂模型，正式设计须含配重滑动与结构连接复核。"],
        dict(params),
        {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "K_ot": K_ot, "Ks": Ks,
         "Gp_kN": Gp, "rope_Fb_kN": Fb},
        checks,
    )


# ---------------------------------------------------------------- C6-5 卸料平台
def unloading_platform(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "cantilever_length_m",
        "anchor_length_m", "platform_load_kN_per_m2", "platform_width_m",
        "sub_beam_spacing_m", "sub_beam_load_kN_per_m", "rope_diameter_mm",
        "rope_angle_deg", "ring_diameter_mm", "ring_load_kN",
        "anchor_diameter_mm", "anchor_load_kN",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "cantilever_length_m")
    La = positive(params, "anchor_length_m")
    q = positive(params, "platform_load_kN_per_m2")
    width = positive(params, "platform_width_m")
    s_sub = positive(params, "sub_beam_spacing_m")
    w_sub = positive(params, "sub_beam_load_kN_per_m")
    d_rope = positive(params, "rope_diameter_mm")
    ang = ranged(params, "rope_angle_deg", 1, 89)
    d_ring = positive(params, "ring_diameter_mm")
    ring_load = positive(params, "ring_load_kN")
    d_anchor = positive(params, "anchor_diameter_mm") if "anchor_diameter_mm" in params else 20.0
    anchor_load = positive(params, "anchor_load_kN") if "anchor_load_kN" in params else 0.0

    sec = _get_section(spec)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fv = grade.get("fv_MPa") or 125.0
    W = sec["Wx_cm3"] * 1e3
    I = sec["Ix_cm4"] * 1e4
    E = 206000.0
    # 主梁线荷载：面荷载 q × 平台半宽（单根主梁承荷宽度取半宽口径）
    w_main = q * width / 2.0  # kN/m
    M_main = w_main * 1000.0 * L ** 2 / 2.0
    sig_main = M_main * 1000.0 / W
    V_main = w_main * 1000.0 * L
    Aw = sec["h_mm"] * sec["tw_mm"]
    tau_main = V_main / Aw
    # 悬臂挠度：线荷载 kN/m 数值等于 N/mm，分母不得再除 1000（wL^4/8EI）
    defl_main = w_main * (L * 1000.0) ** 4 / (8.0 * E * I) if L > 0 else 0.0
    # 次梁校核：给定线荷载 w_sub、跨度取主梁间距近似用平台宽
    M_sub = w_sub * 1000.0 * width ** 2 / 8.0
    # 次梁用同规格型钢筛查（次梁规格与主梁相同输入口径，假设声明）
    sig_sub = M_sub * 1000.0 / W
    theta = math.radians(ang)
    # 斜拉绳拉力：平台总竖向力（主梁线荷载×L 的两根主梁分担，单根绳按一侧主梁尾端平衡）
    T = (w_main * L / 2.0) / math.sin(theta)
    rope = _get_rope(d_rope)
    Fb = rope["breaking_force_kN"]
    Ks = Fb / T if T > 0 else 0.0
    # 吊环（拉环）抗拉：双肢、设计值 50 MPa 口径（拉环构造）
    A_ring = 2.0 * math.pi * d_ring ** 2 / 4.0
    sig_ring = ring_load * 1000.0 / A_ring
    # 锚固端抗拔：杠杆上拔力 M_main/La 与锚环容量（双肢 Φd_anchor, 50 MPa）对比
    N_pull = M_main / La / 1000.0  # kN
    A_anchor = 2.0 * math.pi * d_anchor ** 2 / 4.0
    cap_anchor = A_anchor * 50.0 / 1000.0
    use_pull = anchor_load if anchor_load > 0 else N_pull
    util_anchor = use_pull / cap_anchor if cap_anchor > 0 else 999.0
    checks = [
        check_le("次梁抗弯强度", sig_sub, f, "MPa"),
        check_le("主梁抗弯强度", sig_main, f, "MPa"),
        check_le("主梁腹板抗剪强度", tau_main, fv, "MPa"),
        check_le("主梁挠度", defl_main, L * 1000.0 / 250.0, "mm"),
        check_ge("钢丝绳安全系数", Ks, 8.0, "-"),
        check_le("吊环抗拉强度", sig_ring, 65.0, "MPa"),
        check_le("锚固端抗拔利用率", util_anchor, 1.0, "-"),
    ]
    return CalcResult(
        "safety.unloading_platform", "safety", "悬挑式型钢卸料平台验算",
        ["JGJ 80-2016", "GB 50017-2017", "GB/T 20118"],
        [f"主/次梁型钢 {spec} {grade_name}；主梁线荷载 = 面荷载 {q}kPa × 平台半宽 {width/2:.3f}m（次梁间距 {s_sub}m 仅作次梁间距构造口径，不再低估主梁荷载）；"
         "钢丝绳安全系数≥8.0，吊环按 50–65 MPa 控制，锚固上拔力 = M/La 杠杆口径。正式设计须按 JGJ 80 复核斜拉角度与预埋。"],
        dict(params),
        {"w_main_kN_m": w_main, "M_main_Nm": M_main, "sigma_main_MPa": sig_main,
         "tau_main_MPa": tau_main, "deflection_mm": defl_main, "sigma_sub_MPa": sig_sub,
         "rope_T_kN": T, "rope_Ks": Ks, "sigma_ring_MPa": sig_ring, "N_pull_kN": N_pull,
         "anchor_cap_kN": cap_anchor},
        checks,
    )


__all__ = [
    "scaffold_bowl",
    "scaffold_portal",
    "climbing_scaffold",
    "suspended_basket",
    "unloading_platform",
]
