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
)

_REBAR_FY = {"HPB300": 270.0, "HRB400": 360.0, "HRB500": 435.0}
_ES = 200000.0
# GB 50010 表 4.1.3-1 近似：ftk = ft * 1.55（C30 ft=1.43 -> ftk=2.20），用于裂缝 ψ
_FTK_RATIO = 1.55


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
        return 0.99, 0.79
    return 0.98, 0.78  # C60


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


def _rho_min(ft: float, fy: float) -> float:
    """GB 50010 表 8.5.1 最小配筋率：max(0.20%, 0.45 ft/fy)，按全截面 b·h 计。"""
    return max(0.002, 0.45 * ft / fy)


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
    rho_min = _rho_min(ft, fy)
    As_min = rho_min * b * h
    As_use = As_prov if As_prov > 0 else As_req
    rho = As_use / (b * h)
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
        check_ge("受拉纵筋面积下限(mm2)", As_use, As_min, "mm2"),
        check_le("受弯配筋率上限", rho, 0.025, "-"),
        check_le("斜截面受剪截面限制(kN)", V, V_limit, "kN"),
        check_ge("箍筋配箍率 Asv/s(mm2/mm)", Asv_s_prov, Asv_s_req, "mm2/mm"),
        check_le("箍筋间距(mm)", s_sv, s_max, "mm"),
    ]
    if As_prov > 0:
        checks.append(check_ge("实配纵筋≥所需As,req(mm2)", As_prov, As_req, "mm2"))
    return CalcResult(
        "structural.rc_beam_flexure_shear", "structural", "混凝土矩形梁受弯与受剪",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa ft={ft:g}MPa，钢筋 fy={fy:g}MPa，α1={alpha1:g} β1={beta1:g}，h0={h0:g}mm；"
         "ρmin=max(0.20%, 0.45ft/fy)（表8.5.1 全截面 bh）；截面限制 V≤0.25βc·fc·b·h0（βc=1.0 不大于C50，C55/C60 取0.8）；"
         "箍筋 ρsv,min=0.24ft/fyv，间距上限 min(300, h/4)；传入实配时另校 As_prov≥As,req。单筋矩形截面筛查，正式须按 GB 50010 第6章复核。"],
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
    a_s = cover
    N = positive(params, "axial_load_kN"); M = positive(params, "moment_kNm")
    As_prov = positive(params, "provided_As_mm2")
    mu_lim = ranged(params, "axial_ratio_limit", 0.1, 1.0) if "axial_ratio_limit" in params else 0.85

    e0 = M * 1e6 / (N * 1000.0)
    ea = max(20.0, h / 30.0)
    ei = e0 + ea
    xi_b = _xi_b(beta1, fy)
    xi = N * 1000.0 / (alpha1 * fc * b * h0)
    x = xi * h0
    rho_min_total = max(0.005, 0.45 * ft / fy)
    As_min_side = rho_min_total * b * h / 2.0
    mu_N = N * 1000.0 / (fc * b * h)
    rho_total = 2.0 * As_prov / (b * h)
    large_ecc = xi <= xi_b
    if large_ecc and x >= 2.0 * a_s:
        # §6.2.17 对受拉钢筋合力点取矩：e = ei + h/2 - as
        e_tens = ei + h / 2.0 - a_s
        Ne_tens = N * 1000.0 * e_tens
        concrete_moment = alpha1 * fc * b * h0 * xi * (h0 - x / 2.0)
        As_req = (Ne_tens - concrete_moment) / (fy * (h0 - a_s))
        As_req = max(As_req, 0.0)
        moment_point = "tensile"
        e_used = e_tens
    else:
        # x >= 2as' 不满足或小偏心：对受压钢筋合力点取矩 e' = ei - h/2 + as'
        e_comp = ei - h / 2.0 + a_s
        Ne_comp = N * 1000.0 * e_comp
        # 受压区混凝土对受压筋合力点取矩：α1fc·b·x·(h0 - as' - x/2)
        conc_mom = alpha1 * fc * b * x * (h0 - a_s - x / 2.0)
        As_req = (Ne_comp - conc_mom) / (fy * (h0 - a_s))
        if As_req < 0:
            # 受拉筋 Ast 可由受压平衡反算为下限（对称配筋筛查取 0 后由最小配筋率控制）
            As_req = 0.0
        moment_point = "compressive"
        e_used = e_comp
    As_req_eff = max(As_req, As_min_side)
    checks = [
        check_le("相对受压区高度 ξ(大偏心判别)", xi, xi_b, "-"),
        check_le("轴压比 μN", mu_N, mu_lim, "-"),
        check_ge("对称配筋面积/侧(mm2)", As_prov, As_req_eff, "mm2"),
        check_le("总配筋率上限", rho_total, 0.05, "-"),
    ]
    return CalcResult(
        "structural.rc_column_eccentric", "structural", "混凝土矩形偏心受压柱",
        ["GB 50010", "GB 50011"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa，fy={fy:g}MPa，h0={h0:g}mm，as'=as={cover:g}mm；ei=e0+ea，ea=max(20, h/30)={ea:g}mm；"
         "ξ≤ξb 且 x≥2as' 时按 §6.2.17 对受拉筋取矩 e=ei+h/2-as；否则对受压筋取矩 e'=ei-h/2+as'（小偏心须全截面复核，Ast 按对称配筋下限筛查）；"
         f"轴压比限值取输入 {mu_lim:g}（GB 50011 表6.3.6，缺省0.85为框架一级筛查）；总配筋率下限 max(0.50%, 0.45ft/fy) 按单侧折半。取矩点：{moment_point}。"],
        dict(params),
        {"e0_mm": e0, "ea_mm": ea, "ei_mm": ei, "e_used_mm": e_used, "moment_point": moment_point,
         "xi": xi, "xi_b": xi_b, "x_mm": x,
         "As_req_mm2": As_req, "As_min_side_mm2": As_min_side, "mu_N": mu_N, "rho_total": rho_total},
        checks,
    )


# ---------------------------------------------------------------- 3. 裂缝与挠度
def rc_crack_deflection(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "width_mm", "height_mm", "cover_mm",
        "provided_As_mm2", "bar_diameter_mm", "moment_quasi_kNm", "span_m",
        "crack_limit_mm", "deflection_divisor", "crack_factor",
    })
    conc = _concrete(params)
    fy = _fy(params)
    ft = float(conc["ft_MPa"]); Ec = float(conc["Ec_MPa"])
    ftk = ft * _FTK_RATIO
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
    alpha_cr = ranged(params, "crack_factor", 1.0, 2.5) if "crack_factor" in params else 1.9

    Mq_Nmm = Mq * 1e6
    sigma_sq = Mq_Nmm / (0.87 * h0 * As)
    rho = As / (b * h0)
    # GB 50010 §7.1.2：ρte = As / Ate，Ate=0.5·b·h，取 max(..., 0.01)
    rho_te = max(As / (0.5 * b * h), 0.01)
    psi_raw = 1.1 - 0.65 * ftk / (rho_te * sigma_sq) if sigma_sq > 0 and rho_te > 0 else 1.1
    psi = min(max(psi_raw, 0.2), 1.0)
    c_s = min(max(cover, 20.0), 65.0)
    l_cr = 1.9 * c_s + 0.08 * d_eq / rho_te
    w_max = alpha_cr * psi * (sigma_sq / _ES) * l_cr
    alphaE = _ES / Ec
    Bs = _ES * As * h0 * h0 / (1.15 * psi + 0.2 + 6.0 * alphaE * rho)
    theta = 2.0
    B_long = Bs / theta
    f_defl = 5.0 * Mq_Nmm * L0 * L0 / (48.0 * B_long)
    f_lim = L0 / div
    checks = [
        check_le("最大裂缝宽度(mm)", w_max, w_lim, "mm"),
        check_le("最大挠度(mm)", f_defl, f_lim, "mm"),
        check_le("准永久钢筋应力(MPa)", sigma_sq, fy, "MPa"),
    ]
    return CalcResult(
        "structural.rc_crack_deflection", "structural", "混凝土受弯构件裂缝与挠度",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} ft={ft:g}MPa ftk≈{ftk:.2f}MPa（ft×1.55）Ec={Ec:g}MPa，c={cover:g}mm（cs 截断[20,65]={c_s:g}），d_eq={d_eq:g}mm，h0={h0:g}mm，αcr={alpha_cr:g}；"
         "σsq=Mq/(0.87h0As)，ρte=max(As/(0.5bh),0.01)，ψ=1.1-0.65ftk/(ρteσsq) 限[0.2,1.0]，wmax=αcrψ(σsq/Es)(1.9cs+0.08deq/ρte)；"
         "Bs 按第7.2.3条 ρ=As/(bh0)，长期刚度 B=Bs/θ（θ=2.0），挠度 f=5MqL0²/(48B)，限值 L0/200 筛查。正式须按环境类别定 αcr 与限值。"],
        dict(params),
        {"sigma_sq_MPa": sigma_sq, "psi": psi, "rho": rho, "rho_te": rho_te, "l_cr_mm": l_cr,
         "w_max_mm": w_max, "Bs_Nmm2": Bs, "B_long_Nmm2": B_long, "deflection_mm": f_defl, "f_limit_mm": f_lim,
         "c_s_mm": c_s, "ftk_MPa": ftk},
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
    ft = float(conc["ft_MPa"])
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
    # GB 50010 §6.5.1：βh 按板厚 h（非 h0）：h≤800 取1.0，h≥2000 取0.9，中间线性内插
    if h <= 800.0:
        beta_h = 1.0
    elif h >= 2000.0:
        beta_h = 0.9
    else:
        beta_h = 1.0 - 0.1 * (h - 800.0) / 1200.0
    fyv = min(fy, 360.0)
    if Ast > 0:
        # §6.5.3 配箍筋：Fl ≤ 0.5·ft·η·um·h0 + 0.8·fyv·Asvu；截面限制 1.2·ft·η·um·h0
        cap_base = 0.5 * ft * eta * um * h0 / 1000.0
        cap_stirrup = 0.8 * fyv * Ast / 1000.0
        cap_total = cap_base + cap_stirrup
        cap_section = 1.2 * ft * eta * um * h0 / 1000.0
        mode = "with_stirrups"
    else:
        cap_base = 0.7 * beta_h * ft * eta * um * h0 / 1000.0
        cap_stirrup = 0.0
        cap_total = cap_base
        cap_section = 1.2 * ft * eta * um * h0 / 1000.0
        mode = "without_stirrups"
    checks = [
        check_le("冲切承载力(kN)", Fl, cap_total, "kN"),
        check_le("冲切截面限制(kN)", Fl, cap_section, "kN"),
    ]
    return CalcResult(
        "structural.rc_punching_shear", "structural", "板柱节点冲切承载力",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} ft={ft:g}MPa，h={h:g}mm h0={h0:g}mm，um={um:g}mm，βh={beta_h:g}（h≤800取1.0、h≥2000取0.9线性内插），η={eta:g}（内部柱1.0，边/角柱按§6.5.1注）；"
         + ("配箍筋 Fl≤0.5ft·ηumh0+0.8fyv·Asvu 且截面≤1.2ft·ηumh0（§6.5.3）。" if mode == "with_stirrups"
            else "无箍筋 Fl≤0.7βh·ft·ηumh0（§6.5.1），截面≤1.2ft·ηumh0。")
         + "正式须按柱位置与弯矩不平衡复核。"],
        dict(params),
        {"um_mm": um, "h0_mm": h0, "beta_h": beta_h, "eta": eta, "mode": mode,
         "cap_base_kN": cap_base, "cap_stirrup_kN": cap_stirrup,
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
    # 局压几何：支承长沿墙厚方向 a、支承宽沿墙长方向 b（梁端支承）
    if a_loc > hw:
        raise EngineeringCalcError("param_out_of_range", "bearing_length_mm 须 ≤ wall_thickness_mm", {"param": "bearing_length_mm"})
    if b_loc > Lw:
        raise EngineeringCalcError("param_out_of_range", "bearing_width_mm 须 ≤ wall_length_mm", {"param": "bearing_width_mm"})

    beta = H0 / hw
    phi = 1.0 / (1.0 + alpha_m * beta * beta)
    A_wall = hw * Lw
    cap_wall = phi * f * A_wall / 1000.0
    beta_allow = mu1 * mu2 * beta_allow_base
    Al = a_loc * b_loc
    # §5.2.2 沿墙长向扩散：A0=(b+1.5h)·a，γ=1+0.35√(A0/Al-1)，再乘 §5.2.4 折减 η=0.7（梁端未设垫块筛查）
    A0 = min((b_loc + 1.5 * hw) * a_loc, hw * Lw)
    ratio = max(A0 / Al - 1.0, 0.0) if Al > 0 else 0.0
    gamma_loc = min(1.0 + 0.35 * math.sqrt(ratio), 1.5)
    eta_loc = 0.7
    cap_local = eta_loc * gamma_loc * f * Al / 1000.0
    checks = [
        check_le("高厚比 β", beta, beta_allow, "-"),
        check_le("受压承载力 φfA(kN)", N, cap_wall, "kN"),
        check_le("梁端局部受压承载力 ηγfAl(kN)", Nl, cap_local, "kN"),
    ]
    return CalcResult(
        "structural.masonry_bearing", "structural", "砌体受压、局压与高厚比",
        ["GB 50003-2011"],
        [f"β=H0/h={beta:.3f}，[β]=μ1μ2[β]0={mu1:g}×{mu2:g}×{beta_allow_base:g}={beta_allow:.3f}（μ1/μ2 按第5.1.3条表输入）；"
         f"φ=1/(1+αβ²)，α={alpha_m:g}（砂浆筛查）；梁端局压 §5.2.2 A0=(b+1.5h)a 限墙面积，γ=1+0.35√(A0/Al-1) 限1.5，×§5.2.4 η=0.7（未设垫块）。正式须按材料与构造柱复核。"],
        dict(params),
        {"beta": beta, "beta_allow": beta_allow, "phi": phi, "A_wall_mm2": A_wall,
         "cap_wall_kN": cap_wall, "gamma_local": gamma_loc, "eta_local": eta_loc, "Al_mm2": Al, "A0_mm2": A0, "cap_local_kN": cap_local},
        checks,
    )


# ---------------------------------------------------------------- 6. 浅基础承载力与软弱下卧层
def shallow_foundation(params: dict) -> CalcResult:
    reject_unknown(params, {
        "fak_kPa", "foundation_width_m", "foundation_length_m", "depth_m",
        "gamma_above_kN_m3", "eta_b", "eta_d", "weak_eta_d",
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
    weak_eta_d = _opt_positive(params, "weak_eta_d", 1.0) if "weak_eta_d" in params else 1.0
    N = positive(params, "vertical_load_kN")
    Mk = opt_finite(params, "moment_kNm", 0.0)
    if Mk < 0:
        raise EngineeringCalcError("param_negative", "moment_kNm 不得为负", {"param": "moment_kNm"})
    Gf = non_negative(params, "foundation_weight_kN") if "foundation_weight_kN" in params else 0.0
    fakz = positive(params, "weak_fakz_kPa")
    z = positive(params, "weak_layer_depth_m")
    theta = ranged(params, "spread_angle_deg", 0.0, 45.0) if "spread_angle_deg" in params else 23.0

    # GB 50007 §5.2.4：b>6m 时宽度修正按 6m 计；d<0.5m 按 0.5m
    b_eff = min(max(b, 3.0), 6.0); d_eff = max(d, 0.5)
    fa = fak + eta_b * gamma_m * (b_eff - 3.0) + eta_d * gamma_m * (d_eff - 0.5)
    Ptot = N + Gf
    A_base = b * bl
    p_avg = Ptot / A_base
    W_base = bl * b * b / 6.0
    p_max = p_avg + (Mk / W_base if W_base > 0 else 0.0)
    p_min = p_avg - (Mk / W_base if W_base > 0 else 0.0)
    tan_t = math.tan(math.radians(theta))
    bz = b + 2.0 * z * tan_t; lz = bl + 2.0 * z * tan_t
    # §5.2.7：pz 为扣除基底处自重应力后的附加压力，pcz=γm(d+z)，faz 用独立 weak_eta_d
    pk = p_avg
    pz = max(pk - gamma_m * d, 0.0) * (b * bl) / (bz * lz)
    pcz = gamma_m * (d + z)
    faz = fakz + weak_eta_d * gamma_m * (max(d + z, 0.5) - 0.5)
    checks = [
        check_le("基底平均压力(kPa)", p_avg, fa, "kPa"),
        check_le("基底最大压力(kPa)", p_max, 1.2 * fa, "kPa"),
        check_ge("基底最小压力(kPa)", p_min, 0.0, "kPa"),
        check_le("软弱下卧层顶面压力(kPa)", pz + pcz, faz, "kPa"),
    ]
    return CalcResult(
        "structural.shallow_foundation", "structural", "浅基础承载力与软弱下卧层",
        ["GB 50007-2011"],
        [f"fa=fak+ηbγ(b-3)+ηdγm(d-0.5)={fa:.3f}kPa（b 修正限 6m、不足按3m/0.5m；ηb={eta_b:g} ηd={eta_d:g} 查表输入）；"
         f"扩散角 θ={theta:g}° 输入（§5.2.7）；pz=(pk-γm·d)·A/Az={pz:.2f}kPa，pcz=γm(d+z)={pcz:.2f}kPa，faz=fakz+ηd,weak·γm(d+z-0.5)={faz:.2f}kPa（weak_eta_d={weak_eta_d:g} 独立）。正式须复核沉降。"],
        dict(params),
        {"fa_kPa": fa, "p_avg_kPa": p_avg, "p_max_kPa": p_max, "p_min_kPa": p_min,
         "pz_kPa": pz, "pcz_kPa": pcz, "faz_kPa": faz, "bz_m": bz, "lz_m": lz, "weak_eta_d": weak_eta_d},
        checks,
    )


# ---------------------------------------------------------------- 7. 底部剪力法
_TG_TABLE = {
    1: {"I0": 0.20, "I1": 0.25, "II": 0.35, "III": 0.45, "IV": 0.65},
    2: {"I0": 0.25, "I1": 0.30, "II": 0.40, "III": 0.55, "IV": 0.75},
    3: {"I0": 0.30, "I1": 0.35, "II": 0.45, "III": 0.65, "IV": 0.90},
}
_ALPHA_MAX = {6: 0.04, 7: 0.08, 8: 0.16, 9: 0.32}
# GB 50011 表 5.2.5 最小剪重比（框架结构筛查基线，按烈度与加速度分档，不按分组倍乘）：
# 6°0.05g=0.008；7°0.10g=0.016；7°0.15g=0.024；8°0.20g=0.032；8°0.30g=0.048；9°0.40g=0.064
_LAMBDA_MIN_BY_INTENSITY = {6: 0.008, 7: 0.016, 8: 0.032, 9: 0.064}
# 7°0.15g / 8°0.30g 时按上表 ×1.5（与 0.10g/0.20g 档位的比值）
_LAMBDA_MIN_015_030 = {7: 0.024, 8: 0.048}


def seismic_base_shear(params: dict) -> CalcResult:
    reject_unknown(params, {
        "intensity_deg", "design_group", "site_class", "period_s",
        "structural_weight_kN", "total_weight_kN", "spectrum_exponent", "min_shear_ratio",
        "acceleration_g", "eta2",
    })
    inten_raw = req_finite(params, "intensity_deg")
    if int(inten_raw) != inten_raw or int(inten_raw) not in (6, 7, 8, 9):
        raise EngineeringCalcError("param_out_of_range", "intensity_deg 须为 6/7/8/9 整数", {"param": "intensity_deg"})
    inten = int(inten_raw)
    grp_raw = req_finite(params, "design_group") if "design_group" in params else 1.0
    if int(grp_raw) != grp_raw or int(grp_raw) not in (1, 2, 3):
        raise EngineeringCalcError("param_out_of_range", "design_group 须为 1/2/3 整数", {"param": "design_group"})
    grp = int(grp_raw)
    site = params.get("site_class", "II")
    if not isinstance(site, str) or site.strip().upper() not in ("I0", "I1", "II", "III", "IV"):
        raise EngineeringCalcError("param_out_of_range", "site_class 须为 I0/I1/II/III/IV", {"param": "site_class"})
    site = site.strip().upper()
    T = positive(params, "period_s")
    # G_E（重力荷载代表值）与 G_eq（等效总重力荷载）分开：底部剪力 FEk=α1·G_eq，剪重比用 FEk/G_E
    if "structural_weight_kN" in params:
        GE = positive(params, "structural_weight_kN")
    elif "total_weight_kN" in params:
        GE = positive(params, "total_weight_kN")
    else:
        raise EngineeringCalcError("missing_param", "缺少必填参数: structural_weight_kN/total_weight_kN", {"param": "total_weight_kN"})
    Geq_in = positive(params, "total_weight_kN") if "structural_weight_kN" in params and "total_weight_kN" in params else GE
    # 无单独 G_eq 输入时 Geq = 0.85·GE（底部剪力法等效，GB 50011 §5.2.1：G_eq≈0.85G_E 近似）；显式输入时用输入值
    Geq = Geq_in if ("structural_weight_kN" in params and "total_weight_kN" in params) else 0.85 * GE
    gamma_exp = ranged(params, "spectrum_exponent", 0.5, 1.2) if "spectrum_exponent" in params else 0.9
    eta2 = ranged(params, "eta2", 1.0, 1.3) if "eta2" in params else 1.0
    lam_min_in = _opt_positive(params, "min_shear_ratio", 0.0) if "min_shear_ratio" in params else 0.0
    acc_g = ranged(params, "acceleration_g", 0.02, 0.45) if "acceleration_g" in params else None

    Tg = _TG_TABLE[grp][site]
    alpha_max = _ALPHA_MAX[inten]
    # GB 50011 §5.1.4 反应谱：上升段（T<0.1）、水平段、曲线下降段、直线下降段（5Tg<T≤6.0）
    if T < 0.1:
        alpha1 = alpha_max * (0.45 + 10.0 * T)
        seg = "rising"
    elif T <= Tg:
        alpha1 = alpha_max
        seg = "plateau"
    elif T <= 5.0 * Tg:
        alpha1 = alpha_max * (Tg / T) ** gamma_exp
        seg = "curve"
    elif T <= 6.0:
        alpha2 = alpha_max * (0.2 ** gamma_exp) * eta2
        alpha1 = alpha2 + (alpha_max * (0.2 ** gamma_exp) - alpha2) * (T - 5.0 * Tg) / max(6.0 - 5.0 * Tg, 1e-9)
        seg = "linear"
    else:
        alpha2 = alpha_max * (0.2 ** gamma_exp) * eta2
        alpha1 = alpha2 * 6.0 / T
        seg = "linear_tail"
    if lam_min_in > 0:
        lam_min = lam_min_in
    elif acc_g is not None and abs(acc_g - 0.15) < 1e-9 and inten == 7:
        lam_min = _LAMBDA_MIN_015_030[7]
    elif acc_g is not None and abs(acc_g - 0.30) < 1e-9 and inten == 8:
        lam_min = _LAMBDA_MIN_015_030[8]
    else:
        lam_min = _LAMBDA_MIN_BY_INTENSITY[inten]
    FEk = alpha1 * Geq
    lam_actual = FEk / GE if GE else 0.0
    checks = [
        check_ge("剪重比 λ=FEk/GE", lam_actual, lam_min, "-"),
    ]
    return CalcResult(
        "structural.seismic_base_shear", "structural", "底部剪力法与最小剪重比",
        ["GB 50011-2010"],
        [f"设防烈度 {inten} 度 αmax={alpha_max:g}，{site} 类第 {grp} 组 Tg={Tg:g}s（表5.1.4-2）；T={T:g}s 段 {seg}，"
         f"γ={gamma_exp:g} η2={eta2:g}（§5.1.4 下降段）；GE={GE:g}kN Geq={Geq:.1f}kN（Geq=0.85GE 近似或输入），FEk=α1Geq，λ=FEk/GE；"
         f"λmin={lam_min:g}（表5.2.5 框架基线：6°0.05g 0.8%、7°0.10g 1.6%、7°0.15g 2.4%、8°0.20g 3.2%、8°0.30g 4.8%、9°0.40g 6.4%，可由 acceleration_g/min_shear_ratio 指定）。仅底部剪力筛查，正式须按体系与振型复核。"],
        dict(params),
        {"Tg_s": Tg, "alpha_max": alpha_max, "alpha1": alpha1, "segment": seg,
         "FEk_kN": FEk, "GE_kN": GE, "Geq_kN": Geq,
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
