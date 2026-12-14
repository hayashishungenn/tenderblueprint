"""盈建科（YJK）与 PKPM 构件、地基与抗震工具箱（C11，GB 50010 / GB 50003 / GB 50007 / GB 50011）。

单体构件级筛查计算：不替代整楼三维有限元主程序建模分析。混凝土强度取
``materials.get_concrete_grade`` 设计值，钢筋设计强度按 GB 50010 表 4.2.3-2
（HPB300=270、HRB400=360、HRB500=435 MPa），α1/β1 按混凝土强度等级取值。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade
from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    positive,
    ranged,
    reject_unknown,
    req_finite,
    req_str,
)

_REBAR_FY = {"HPB300": 270.0, "HRB400": 360.0, "HRB500": 435.0}
_ES = 200000.0


def _concrete(params: dict, default: str = "C30") -> dict:
    name = params.get("concrete_grade", default)
    if not isinstance(name, str) or not name.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    try:
        return get_concrete_grade(name.strip())
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_grade_not_found", f"混凝土等级查无此项: {name}", {"param": "concrete_grade"}) from exc


def _fy(params: dict, name: str = "rebar_grade", default: str = "HRB400") -> float:
    g = params.get(name, default)
    if not isinstance(g, str) or g.strip() not in _REBAR_FY:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 {sorted(_REBAR_FY)} 之一", {"param": name})
    return _REBAR_FY[g.strip()]


def _alpha_beta1(concrete: dict) -> tuple[float, float]:
    fc = float(concrete["fc_MPa"])
    if fc <= 23.1:  # ≤ C50
        return 1.0, 0.8
    if fc <= 25.3:  # C55
        return 0.94, 0.77
    return 0.91, 0.73  # C60


def _xi_b(beta1: float, fy: float) -> float:
    return beta1 / (1.0 + fy / (_ES * 0.0033))


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _cover(params: dict, default: float = 40.0) -> float:
    c = opt_finite(params, "cover_mm", default)
    if c < 0:
        raise EngineeringCalcError("param_negative", "cover_mm 不得为负", {"param": "cover_mm"})
    return c


# ---------------------------------------------------------------- 1. 矩形梁受弯/受剪
def rc_beam_flexure_shear(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "width_mm", "height_mm", "cover_mm",
        "moment_kNm", "shear_kN", "provided_As_mm2",
        "stirrup_diameter_mm", "stirrup_legs", "stirrup_spacing_mm",
    })
    conc = _concrete(params)
    fy = _fy(params)
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    alpha1, beta1 = _alpha_beta1(conc)
    b = positive(params, "width_mm"); h = positive(params, "height_mm")
    cover = _cover(params, 40.0)
    h0 = h - cover
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 height_mm", {"param": "cover_mm"})
    M = positive(params, "moment_kNm"); V = positive(params, "shear_kN")
    As_prov = _opt_positive(params, "provided_As_mm2", 0.0) if "provided_As_mm2" in params else 0.0
    dsv = _opt_positive(params, "stirrup_diameter_mm", 8.0)
    legs_raw = req_finite(params, "stirrup_legs") if "stirrup_legs" in params else 2.0
    if int(legs_raw) != legs_raw or legs_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "stirrup_legs 须为 ≥1 整数", {"param": "stirrup_legs"})
    legs = int(legs_raw)
    s_sv = _opt_positive(params, "stirrup_spacing_mm", 200.0)

    M_Nmm = M * 1e6
    alpha_s = M_Nmm / (alpha1 * fc * b * h0 * h0)
    xi_b = _xi_b(beta1, fy)
    disc = 1.0 - 2.0 * alpha_s
    xi = 1.0 - math.sqrt(max(disc, 0.0)) if disc > 0 else 1.0
    As_req = alpha1 * fc * b * h0 * xi / fy if disc > 0 else alpha1 * fc * b * h0 / fy
    rho_min = max(0.002, 0.26 * ft / fy)
    As_min = rho_min * b * h0
    As_use = As_prov if As_prov > 0 else As_req
    rho = As_use / (b * h0)
    beta_c = 1.0 if fc <= 23.1 else 0.8
    V_limit = 0.25 * beta_c * fc * b * h0 / 1000.0
    Vc = 0.7 * ft * b * h0 / 1000.0
    fyv = min(fy, 360.0)
    Asv_s_req_shear = max(V * 1000.0 - 0.7 * ft * b * h0, 0.0) / (fyv * h0)
    rho_sv_min = 0.24 * ft / fyv
    Asv_s_min = rho_sv_min * b
    Asv_s_req = max(Asv_s_req_shear, Asv_s_min)
    Asv_s_prov = legs * math.pi * dsv * dsv / 4.0 / s_sv
    s_max = min(300.0, h / 4.0) if h / 4.0 > 0 else 300.0
    checks = [
        check_le("相对受压区高度 ξ", xi, xi_b, "-"),
        check_le("αs 界限(≤0.5)", alpha_s, 0.5, "-"),
        check_ge("受拉纵筋面积(mm2)", As_use, As_min, "mm2"),
        check_le("受弯配筋率上限", rho, 0.025, "-"),
        check_le("斜截面受剪截面限制(kN)", V, V_limit, "kN"),
        check_ge("箍筋配箍率 Asv/s(mm2/mm)", Asv_s_prov, Asv_s_req, "mm2/mm"),
        check_le("箍筋间距(mm)", s_sv, s_max, "mm"),
    ]
    return CalcResult(
        "structural.rc_beam_flexure_shear", "structural", "混凝土矩形梁受弯与受剪",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa ft={ft:g}MPa，钢筋 fy={fy:g}MPa，α1={alpha1:g} β1={beta1:g}，h0={h0:g}mm；"
         "ρmin=max(0.20%, 0.26ft/fy) 筛查；截面限制 V≤0.25βc·fc·b·h0（βc=1.0 不大于C50，C55/C60 取0.8）；"
         "箍筋 ρsv,min=0.24ft/fyv，间距上限 min(300, h/4)。单筋矩形截面筛查，正式须按 GB 50010 第6章复核。"],
        dict(params),
        {"xi": xi, "xi_b": xi_b, "alpha_s": alpha_s, "As_req_mm2": As_req, "As_min_mm2": As_min,
         "As_used_mm2": As_use, "rho": rho, "V_limit_kN": V_limit, "Vc_kN": Vc,
         "Asv_s_req_mm2_per_mm": Asv_s_req, "Asv_s_prov_mm2_per_mm": Asv_s_prov},
        checks,
    )


# ---------------------------------------------------------------- 2. 矩形偏心受压柱
def rc_column_eccentric(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "width_mm", "depth_mm", "cover_mm",
        "axial_load_kN", "moment_kNm", "provided_As_mm2", "axial_ratio_limit",
    })
    conc = _concrete(params)
    fy = _fy(params)
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    alpha1, beta1 = _alpha_beta1(conc)
    b = positive(params, "width_mm"); h = positive(params, "depth_mm")
    cover = _cover(params, 40.0)
    if cover >= h / 2.0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 depth_mm/2", {"param": "cover_mm"})
    h0 = h - cover
    N = positive(params, "axial_load_kN"); M = positive(params, "moment_kNm")
    As_prov = positive(params, "provided_As_mm2")
    mu_lim = ranged(params, "axial_ratio_limit", 0.1, 1.0) if "axial_ratio_limit" in params else 0.85

    e0 = M * 1e6 / (N * 1000.0)
    ei = e0 + 20.0
    Mei = N * 1000.0 * ei
    xi_b = _xi_b(beta1, fy)
    xi = N * 1000.0 / (alpha1 * fc * b * h0)
    x = xi * h0
    concrete_moment = alpha1 * fc * b * h0 * xi * (h0 - x / 2.0)
    As_req = max((Mei - concrete_moment) / (fy * (h0 - cover)), 0.0)
    rho_min_total = max(0.005, 0.26 * ft / fy)
    As_min_side = rho_min_total * b * h / 2.0
    As_req_eff = max(As_req, As_min_side)
    mu_N = N * 1000.0 / (fc * b * h)
    rho_total = 2.0 * As_prov / (b * h)
    checks = [
        check_le("相对受压区高度 ξ(大偏心)", xi, xi_b, "-"),
        check_le("轴压比 μN", mu_N, mu_lim, "-"),
        check_ge("对称配筋面积/侧(mm2)", As_prov, As_req_eff, "mm2"),
        check_le("总配筋率上限", rho_total, 0.05, "-"),
        check_le("附加偏心距 ei(mm)", ei, h, "mm"),
    ]
    return CalcResult(
        "structural.rc_column_eccentric", "structural", "混凝土矩形偏心受压柱",
        ["GB 50010", "GB 50011"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa，fy={fy:g}MPa，h0={h0:g}mm，as'=as={cover:g}mm；ei=e0+20mm，"
         "对称配筋 As=As' 筛查（大偏心公式，ξ>ξb 为小偏心须按 GB 50010 第6.2.3~6.2.17 条全截面复核）；"
         f"轴压比限值取输入 {mu_lim:g}（GB 50011 表6.3.6 按抗震等级/结构类型确定，缺省0.85为框架一级筛查）；总配筋率下限 max(0.50%, 0.26ft/fy) 按单侧折半。"],
        dict(params),
        {"e0_mm": e0, "ei_mm": ei, "Mei_Nmm": Mei, "xi": xi, "xi_b": xi_b,
         "As_req_mm2": As_req, "As_min_side_mm2": As_min_side, "mu_N": mu_N, "rho_total": rho_total},
        checks,
    )


# ---------------------------------------------------------------- 3. 裂缝与挠度
def rc_crack_deflection(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "width_mm", "height_mm", "cover_mm",
        "provided_As_mm2", "bar_diameter_mm", "moment_quasi_kNm", "span_m",
        "crack_limit_mm", "deflection_divisor",
    })
    conc = _concrete(params)
    fy = _fy(params)
    ft = float(conc["ft_MPa"]); Ec = float(conc["Ec_MPa"])
    b = positive(params, "width_mm"); h = positive(params, "height_mm")
    cover = _cover(params, 35.0)
    h0 = h - cover
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 height_mm", {"param": "cover_mm"})
    As = positive(params, "provided_As_mm2")
    d_eq = positive(params, "bar_diameter_mm") if "bar_diameter_mm" in params else 20.0
    Mq = positive(params, "moment_quasi_kNm")
    L0 = positive(params, "span_m") * 1000.0
    w_lim = _opt_positive(params, "crack_limit_mm", 0.3)
    div = _opt_positive(params, "deflection_divisor", 200.0)

    Mq_Nmm = Mq * 1e6
    sigma_sq = Mq_Nmm / (0.87 * h0 * As)
    rho_te = As / (b * h0)
    psi_raw = 1.1 - 0.65 * ft / (rho_te * sigma_sq) if sigma_sq > 0 and rho_te > 0 else 1.1
    psi = min(max(psi_raw, 0.2), 1.0)
    l_cr = 1.9 * cover + 0.08 * d_eq / rho_te
    w_max = 1.9 * psi * (sigma_sq / _ES) * l_cr
    alphaE = _ES / Ec
    Bs = _ES * As * h0 * h0 / (1.15 * psi + 0.2 + 6.0 * alphaE * rho_te)
    theta = 2.0
    B_long = Bs / (1.0 + theta)
    f_defl = 5.0 * Mq_Nmm * L0 * L0 / (48.0 * B_long)
    f_lim = L0 / div
    checks = [
        check_le("最大裂缝宽度(mm)", w_max, w_lim, "mm"),
        check_le("最大挠度(mm)", f_defl, f_lim, "mm"),
        check_le("准永久钢筋应力(MPa)", sigma_sq, fy, "MPa"),
        check_ge("裂缝间钢筋应变不均匀系数下限", psi, 0.2, "-"),
    ]
    return CalcResult(
        "structural.rc_crack_deflection", "structural", "混凝土受弯构件裂缝与挠度",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} ft={ft:g}MPa（设计值，裂缝 ψ 偏保守）Ec={Ec:g}MPa，c={cover:g}mm，d_eq={d_eq:g}mm，h0={h0:g}mm；"
         "σsq=Mq/(0.87h0As)，ψ=1.1-0.65ft/(ρte·σsq) 限[0.2,1.0]，wmax=1.9ψ·σsq/Es·(1.9c+0.08deq/ρte)（αcr=1.9）；"
         "Bs 按 GB 50010 第7.2.3 条，长期刚度 B=Bs/(1+θ)，θ=2.0，挠度按均布荷载 f=5MqL0²/(48B)，限值 L0/200 筛查。正式须按环境类别确定 αcr 与限值。"],
        dict(params),
        {"sigma_sq_MPa": sigma_sq, "psi": psi, "rho_te": rho_te, "l_cr_mm": l_cr,
         "w_max_mm": w_max, "Bs_Nmm2": Bs, "B_long_Nmm2": B_long, "deflection_mm": f_defl, "f_limit_mm": f_lim},
        checks,
    )


# ---------------------------------------------------------------- 4. 冲切承载力
def rc_punching_shear(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "slab_thickness_mm", "cover_mm",
        "column_width_mm", "column_depth_mm", "punching_load_kN",
        "eta_factor", "punching_stirrup_area_mm2",
    })
    conc = _concrete(params)
    fy = _fy(params)
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    h = positive(params, "slab_thickness_mm")
    cover = _cover(params, 30.0)
    h0 = h - cover
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 slab_thickness_mm", {"param": "cover_mm"})
    bc = positive(params, "column_width_mm"); bd = positive(params, "column_depth_mm")
    Fl = positive(params, "punching_load_kN")
    eta = ranged(params, "eta_factor", 0.3, 1.0) if "eta_factor" in params else 1.0
    Ast = non_negative(params, "punching_stirrup_area_mm2") if "punching_stirrup_area_mm2" in params else 0.0

    um = 2.0 * (bc + bd + 2.0 * h0)
    if h0 <= 800.0:
        beta_h = 1.0
    else:
        beta_h = max(0.6, 1.0 - 0.2 * (h0 / 800.0 - 1.0))
    beta_c = 1.0 if fc <= 23.1 else 0.8
    fyv = min(fy, 360.0)
    cap_conc = 0.7 * beta_h * ft * eta * um * h0 / 1000.0
    cap_stirrup = 1.2 * fyv * Ast / 1000.0
    cap_total = cap_conc + cap_stirrup
    cap_section = 0.25 * beta_c * fc * um * h0 / 1000.0
    checks = [
        check_le("冲切承载力(kN)", Fl, cap_total, "kN"),
        check_le("冲切截面限制(kN)", Fl, cap_section, "kN"),
        check_le("有效高度影响系数下限(βh)", 1.0 / beta_h if beta_h else 999.0, 1.0 / 0.6, "-"),
    ]
    return CalcResult(
        "structural.rc_punching_shear", "structural", "板柱节点冲切承载力",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} ft={ft:g}MPa fc={fc:g}MPa，h0={h0:g}mm，um={um:g}mm，βh={beta_h:g}，η={eta:g}（输入，内部柱无扭矩取1.0，边/角柱按 GB 50010 第6.5.1 条注确定）；"
         "配抗冲切箍筋时附加项 1.2fyv·Ast（Ast 为穿过冲切锥面的竖向箍筋总截面积，输入）。正式须按柱位置与弯矩不平衡复核。"],
        dict(params),
        {"um_mm": um, "h0_mm": h0, "beta_h": beta_h, "eta": eta,
         "cap_concrete_kN": cap_conc, "cap_stirrup_kN": cap_stirrup,
         "Fl_cap_kN": cap_total, "Fl_section_cap_kN": cap_section},
        checks,
    )


# ---------------------------------------------------------------- 5. 砌体承载力与高厚比
def masonry_bearing(params: dict) -> CalcResult:
    reject_unknown(params, {
        "effective_height_m", "wall_thickness_mm", "wall_length_mm",
        "masonry_strength_MPa", "axial_load_kN", "mortar_alpha",
        "allowable_slenderness", "mu1", "mu2",
        "bearing_length_mm", "bearing_width_mm", "local_load_kN",
    })
    H0 = positive(params, "effective_height_m") * 1000.0
    hw = positive(params, "wall_thickness_mm")
    Lw = positive(params, "wall_length_mm")
    f = positive(params, "masonry_strength_MPa")
    N = positive(params, "axial_load_kN")
    alpha_m = ranged(params, "mortar_alpha", 0.0001, 0.01) if "mortar_alpha" in params else 0.0015
    beta_allow_base = _opt_positive(params, "allowable_slenderness", 22.0)
    mu1 = ranged(params, "mu1", 0.5, 1.0) if "mu1" in params else 1.0
    mu2 = ranged(params, "mu2", 0.5, 1.0) if "mu2" in params else 1.0
    a_loc = positive(params, "bearing_length_mm")
    b_loc = positive(params, "bearing_width_mm")
    Nl = positive(params, "local_load_kN")

    beta = H0 / hw
    phi = 1.0 / (1.0 + alpha_m * beta * beta)
    A_wall = hw * Lw
    cap_wall = phi * f * A_wall / 1000.0
    beta_allow = mu1 * mu2 * beta_allow_base
    Al = a_loc * b_loc
    A0 = (a_loc + hw) * b_loc
    ratio = max(A0 / Al - 1.0, 0.0) if Al > 0 else 0.0
    gamma_loc = min(1.0 + 0.35 * math.sqrt(ratio), 1.5)
    cap_local = gamma_loc * f * Al / 1000.0
    checks = [
        check_le("高厚比 β", beta, beta_allow, "-"),
        check_le("受压承载力 φfA(kN)", N, cap_wall, "kN"),
        check_le("梁端局部受压承载力 γfAl(kN)", Nl, cap_local, "kN"),
    ]
    return CalcResult(
        "structural.masonry_bearing", "structural", "砌体受压、局压与高厚比",
        ["GB 50003-2011"],
        [f"β=H0/h={beta:.3f}，[β]=μ1μ2[β]0={mu1:g}×{mu2:g}×{beta_allow_base:g}={beta_allow:.3f}（μ1/μ2 按 GB 50003 第5.1.3 条表由洞口与高厚比确定，输入）；"
         f"φ=1/(1+αβ²)，α={alpha_m:g}（砂浆配筋筛查，M5 口径）；局压 γ=1+0.35√(A0/Al-1) 限1.5，A0 按支承长度+墙厚扩散筛查。正式须按砌体材料与构造柱复核。"],
        dict(params),
        {"beta": beta, "beta_allow": beta_allow, "phi": phi, "A_wall_mm2": A_wall,
         "cap_wall_kN": cap_wall, "gamma_local": gamma_loc, "Al_mm2": Al, "A0_mm2": A0, "cap_local_kN": cap_local},
        checks,
    )


# ---------------------------------------------------------------- 6. 浅基础承载力与软弱下卧层
def shallow_foundation(params: dict) -> CalcResult:
    reject_unknown(params, {
        "fak_kPa", "foundation_width_m", "foundation_length_m", "depth_m",
        "gamma_above_kN_m3", "eta_b", "eta_d",
        "vertical_load_kN", "moment_kNm", "foundation_weight_kN",
        "weak_fakz_kPa", "weak_layer_depth_m", "spread_angle_deg",
    })
    fak = positive(params, "fak_kPa")
    b = positive(params, "foundation_width_m"); bl = positive(params, "foundation_length_m")
    d = positive(params, "depth_m")
    gamma_m = positive(params, "gamma_above_kN_m3")
    eta_b = opt_finite(params, "eta_b", 0.0)
    eta_d = opt_finite(params, "eta_d", 0.0)
    if eta_b < 0 or eta_d < 0:
        raise EngineeringCalcError("param_negative", "eta_b/eta_d 不得为负", {"param": "eta_b"})
    N = positive(params, "vertical_load_kN")
    Mk = opt_finite(params, "moment_kNm", 0.0)
    if Mk < 0:
        raise EngineeringCalcError("param_negative", "moment_kNm 不得为负", {"param": "moment_kNm"})
    Gf = non_negative(params, "foundation_weight_kN") if "foundation_weight_kN" in params else 0.0
    fakz = positive(params, "weak_fakz_kPa")
    z = positive(params, "weak_layer_depth_m")
    theta = ranged(params, "spread_angle_deg", 0.0, 45.0) if "spread_angle_deg" in params else 23.0

    b_eff = max(b, 3.0); d_eff = max(d, 0.5)
    fa = fak + eta_b * gamma_m * (b_eff - 3.0) + eta_d * gamma_m * (d_eff - 0.5)
    Ptot = N + Gf
    A_base = b * bl
    p_avg = Ptot / A_base
    W_base = bl * b * b / 6.0
    p_max = p_avg + (Mk / W_base if W_base > 0 else 0.0)
    p_min = p_avg - (Mk / W_base if W_base > 0 else 0.0)
    tan_t = math.tan(math.radians(theta))
    bz = b + 2.0 * z * tan_t; lz = bl + 2.0 * z * tan_t
    pz = Ptot / (bz * lz)
    pcz = gamma_m * (d + z)
    faz = fakz + eta_d * gamma_m * (d + z - 0.5)
    checks = [
        check_le("基底平均压力(kPa)", p_avg, fa, "kPa"),
        check_le("基底最大压力(kPa)", p_max, 1.2 * fa, "kPa"),
        check_ge("基底最小压力(kPa)", p_min, 0.0, "kPa"),
        check_le("软弱下卧层顶面压力(kPa)", pz + pcz, faz, "kPa"),
    ]
    return CalcResult(
        "structural.shallow_foundation", "structural", "浅基础承载力与软弱下卧层",
        ["GB 50007-2011"],
        [f"fa=fak+ηbγ(b-3)+ηdγm(d-0.5)={fa:.3f}kPa（b/d 不足下限按3m/0.5m，ηb={eta_b:g} ηd={eta_d:g} 按土类查表输入）；"
         f"扩散角 θ={theta:g}° 输入（GB 50007 第5.2.7 条按基础宽长比与土性质确定），pz 按 P/((b+2ztanθ)(l+2ztanθ))，pcz=γm(d+z)，faz=fakz+ηdγm(d+z-0.5)。正式须复核沉降。"],
        dict(params),
        {"fa_kPa": fa, "p_avg_kPa": p_avg, "p_max_kPa": p_max, "p_min_kPa": p_min,
         "pz_kPa": pz, "pcz_kPa": pcz, "faz_kPa": faz, "bz_m": bz, "lz_m": lz},
        checks,
    )


# ---------------------------------------------------------------- 7. 底部剪力法
_TG_TABLE = {
    1: {"I0": 0.20, "I1": 0.25, "II": 0.35, "III": 0.45, "IV": 0.65},
    2: {"I0": 0.25, "I1": 0.30, "II": 0.40, "III": 0.55, "IV": 0.75},
    3: {"I0": 0.30, "I1": 0.35, "II": 0.45, "III": 0.65, "IV": 0.90},
}
_ALPHA_MAX = {6: 0.04, 7: 0.08, 8: 0.16, 9: 0.32}
# 框架结构最小剪重比筛查基线（GB 50011 表5.2.5，7°按0.10g、8°按0.20g，组别 1/2/3）
_LAMBDA_MIN_FRAME = {
    6: {1: 0.008, 2: 0.012, 3: 0.016},
    7: {1: 0.016, 2: 0.024, 3: 0.032},
    8: {1: 0.032, 2: 0.048, 3: 0.064},
    9: {1: 0.064, 2: 0.096, 3: 0.128},
}


def seismic_base_shear(params: dict) -> CalcResult:
    reject_unknown(params, {
        "intensity_deg", "design_group", "site_class", "period_s",
        "total_weight_kN", "spectrum_exponent", "min_shear_ratio",
    })
    inten_raw = req_finite(params, "intensity_deg")
    if int(inten_raw) != inten_raw or int(inten_raw) not in (6, 7, 8, 9):
        raise EngineeringCalcError("param_out_of_range", "intensity_deg 须为 6/7/8/9 整数", {"param": "intensity_deg"})
    inten = int(inten_raw)
    grp_raw = req_finite(params, "design_group")
    if int(grp_raw) != grp_raw or int(grp_raw) not in (1, 2, 3):
        raise EngineeringCalcError("param_out_of_range", "design_group 须为 1/2/3 整数", {"param": "design_group"})
    grp = int(grp_raw)
    site = params.get("site_class", "II")
    if not isinstance(site, str) or site.strip().upper() not in ("I0", "I1", "II", "III", "IV"):
        raise EngineeringCalcError("param_out_of_range", "site_class 须为 I0/I1/II/III/IV", {"param": "site_class"})
    site = site.strip().upper()
    T = positive(params, "period_s")
    Geq = positive(params, "total_weight_kN")
    gamma_exp = ranged(params, "spectrum_exponent", 0.5, 1.2) if "spectrum_exponent" in params else 0.9
    lam_min_in = _opt_positive(params, "min_shear_ratio", 0.0) if "min_shear_ratio" in params else 0.0

    Tg = _TG_TABLE[grp][site]
    alpha_max = _ALPHA_MAX[inten]
    if T <= Tg:
        alpha1 = alpha_max
    else:
        alpha1 = alpha_max * (Tg / T) ** gamma_exp
    lam_min = lam_min_in if lam_min_in > 0 else _LAMBDA_MIN_FRAME[inten][grp]
    FEk = alpha1 * Geq
    lam_actual = FEk / Geq if Geq else 0.0
    checks = [
        check_ge("剪重比 λ", lam_actual, lam_min, "-"),
        check_ge("底部总剪力(kN)", FEk, lam_min * Geq, "kN"),
    ]
    return CalcResult(
        "structural.seismic_base_shear", "structural", "底部剪力法与最小剪重比",
        ["GB 50011-2010"],
        [f"设防烈度 {inten} 度 αmax={alpha_max:g}，{site} 类场地第 {grp} 组 Tg={Tg:g}s（GB 50011 表5.1.4-2）；"
         f"T={T:g}s，T>Tg 时 α1=αmax(Tg/T)^γ，γ={gamma_exp:g}（衰减指数筛查）；λmin={lam_min:g}"
         "（框架结构表5.2.5 基线：7°按0.10g、8°按0.20g，可由 min_shear_ratio 覆盖）。仅底部剪力法筛查，正式须按结构体系与振型组合复核。"],
        dict(params),
        {"Tg_s": Tg, "alpha_max": alpha_max, "alpha1": alpha1, "FEk_kN": FEk,
         "lambda_actual": lam_actual, "lambda_min": lam_min},
        checks,
    )


__all__ = [
    "rc_beam_flexure_shear",
    "rc_column_eccentric",
    "rc_crack_deflection",
    "rc_punching_shear",
    "masonry_bearing",
    "shallow_foundation",
    "seismic_base_shear",
]
