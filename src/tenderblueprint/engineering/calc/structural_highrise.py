"""高层建筑与核心筒/剪力墙结构计算（C16，JGJ 3-2010 / GB 55001-2021 / GB 55008-2021）。

单体构件级筛查计算：轴压比与边缘构件、剪力墙正截面偏压与斜截面受剪、
连梁跨高比判定、高宽比与刚重比及层间位移角、GB 55001 荷载组合、高层风荷载。
混凝土强度取 materials.get_concrete_grade 设计值；C70 以上高强混凝土由本模块
按 GB 50010 表 4.1.4（fc/ft/Ec 线性近似）扩展查表，未列等级显式报错。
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
# GB 50010 表 4.1.4 高于 C60 的设计值（fc/ft/Ec），与材料库 C60 连续衔接
_HIGH_STRENGTH = {
    "C70": {"fc_MPa": 31.8, "ft_MPa": 2.16, "Ec_MPa": 37500.0},
    "C75": {"fc_MPa": 33.8, "ft_MPa": 2.24, "Ec_MPa": 38000.0},
    "C80": {"fc_MPa": 35.9, "ft_MPa": 2.32, "Ec_MPa": 38500.0},
    "C85": {"fc_MPa": 38.0, "ft_MPa": 2.39, "Ec_MPa": 39000.0},
    "C90": {"fc_MPa": 40.1, "ft_MPa": 2.46, "Ec_MPa": 39500.0},
}
_GRADE_NUM = {
    "C20": 20, "C25": 25, "C30": 30, "C35": 35, "C40": 40,
    "C45": 45, "C50": 50, "C55": 55, "C60": 60, "C70": 70,
    "C75": 75, "C80": 80, "C85": 85, "C90": 90,
}


def _concrete(params: dict, default: str = "C30") -> dict:
    name = params.get("concrete_grade", default)
    if not isinstance(name, str) or not name.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    name = name.strip()
    if name in _HIGH_STRENGTH:
        return {"grade": name, **_HIGH_STRENGTH[name]}
    try:
        return get_concrete_grade(name)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_grade_not_found", f"混凝土等级查无此项: {name}", {"param": "concrete_grade"}) from exc


def _fy(params: dict, name: str = "rebar_grade", default: str = "HRB400") -> float:
    g = params.get(name, default)
    if not isinstance(g, str) or g.strip() not in _REBAR_FY:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 {sorted(_REBAR_FY)} 之一", {"param": name})
    return _REBAR_FY[g.strip()]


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


def _grade_num(conc: dict) -> int:
    g = conc.get("grade", "")
    num = _GRADE_NUM.get(g)
    if num is None:
        raise EngineeringCalcError("concrete_grade_not_found", f"混凝土等级无法识别强度数字: {g}")
    return num


def _beta_c(fc: float) -> float:
    return 1.0 if fc <= 23.1 else 0.8


def _xi_b(beta1: float, fy: float) -> float:
    return beta1 / (1.0 + fy / (_ES * 0.0033))


# ---------------------------------------------------------------- 1. 核心筒/剪力墙轴压比与边缘构件判定
def core_wall_axial_edge(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "seismic_grade", "wall_length_mm", "wall_thickness_mm",
        "axial_load_kN", "corner_core", "axial_ratio_limit", "hw_mm",
    })
    conc = _concrete(params)
    fy = _fy(params)
    fc = float(conc["fc_MPa"])
    num = _grade_num(conc)
    grade = params.get("seismic_grade", "二级")
    if not isinstance(grade, str) or grade.strip() not in ("特一级", "一级", "二级", "三级"):
        raise EngineeringCalcError("param_out_of_range", "seismic_grade 须为 特一级/一级/二级/三级", {"param": "seismic_grade"})
    grade = grade.strip()
    L_w = positive(params, "wall_length_mm")
    t_w = positive(params, "wall_thickness_mm")
    N = positive(params, "axial_load_kN")
    hw = positive(params, "hw_mm") if "hw_mm" in params else 0.0
    # JGJ 3-2010 表 6.4.2：特一级 0.3、一级 0.4、二级 0.5、三级 0.6
    base_lim = {"特一级": 0.3, "一级": 0.4, "二级": 0.5, "三级": 0.6}[grade]
    # 高强混凝土折减：C75-C80 降 0.10、C85-C90 降 0.20
    if 75 <= num <= 80:
        red = 0.10
    elif 85 <= num <= 90:
        red = 0.20
    else:
        red = 0.0
    lim = base_lim - red
    if "axial_ratio_limit" in params:
        lim = ranged(params, "axial_ratio_limit", 0.05, 1.0)
    if lim <= 0:
        raise EngineeringCalcError("param_out_of_range", "轴压比限值须为正数", {"param": "axial_ratio_limit"})
    is_corner = params.get("corner_core", False)
    if not isinstance(is_corner, bool):
        raise EngineeringCalcError("invalid_param", "corner_core 须为 bool", {"param": "corner_core"})

    A = L_w * t_w
    mu_N = N * 1000.0 / (fc * A)
    # JGJ 3-2010 §6.4.5：轴压比限值 80% 时设约束边缘构件；角部及核心筒角部按构造边缘加强
    edge = "constrained" if mu_N > 0.8 * lim else "constructive"
    if is_corner:
        # §6.4.5 注：核心筒角部墙肢按约束边缘构件判定
        edge = "constrained"
    corner_len = max(L_w / 4.0, hw / 4.0) if hw > 0 else L_w / 4.0
    checks = [check_le("墙肢轴压比 μN", mu_N, lim, "-")]
    return CalcResult(
        "structural.core_wall_axial_edge", "structural", "核心筒/剪力墙轴压比与边缘构件判定",
        ["JGJ 3-2010", "GB 55008-2021"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa，钢筋 fy={fy:g}MPa，抗震等级「{grade}」表6.4.2 基本限值 {base_lim:g}，"
         f"高强折减 {red:g}（C75-C80 降0.10、C85-C90 降0.20），取限值 {lim:g}；μN=N/(fc·Aw)={mu_N:.4f}；"
         "JGJ 3 §6.4.5：μN 超限值 80% 设约束边缘构件，角部/核心筒/端部墙肢按约束边缘判定；核心筒角部加强区取 max(lw/4, hw/4)。"
         "正式须按墙肢组合与两端位置复核表6.4.5。"],
        dict(params),
        {"mu_N": mu_N, "axial_ratio_limit": lim, "base_limit": base_lim, "reduction": red,
         "edge_type": edge, "corner_zone_mm": corner_len, "A_mm2": A},
        checks,
    )


# ---------------------------------------------------------------- 2. 剪力墙偏心受压正截面与斜截面受剪
def shear_wall_section(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "wall_length_mm", "wall_thickness_mm", "cover_mm",
        "axial_load_kN", "moment_kNm", "shear_kN", "story_height_mm",
        "vertical_As_mm2", "horizontal_bar_diameter_mm", "horizontal_spacing_mm", "correction_factor",
    })
    conc = _concrete(params)
    fy = _fy(params)
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    Lw = positive(params, "wall_length_mm")
    bw = positive(params, "wall_thickness_mm")
    cover = _cover(params, 40.0)
    if cover >= bw / 2.0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 wall_thickness_mm/2", {"param": "cover_mm"})
    hw0 = Lw - cover
    if hw0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 wall_length_mm", {"param": "cover_mm"})
    N = positive(params, "axial_load_kN")
    M = positive(params, "moment_kNm")
    V = positive(params, "shear_kN")
    Hstory = positive(params, "story_height_mm") if "story_height_mm" in params else hw0
    Asv = positive(params, "vertical_As_mm2")
    d_h = positive(params, "horizontal_bar_diameter_mm") if "horizontal_bar_diameter_mm" in params else 10.0
    s_h = positive(params, "horizontal_spacing_mm") if "horizontal_spacing_mm" in params else 200.0
    # 剪跨比 λ = Hstory/(2·hw0)：JGJ 3 §6.3.1 取 hw0 为墙肢截面高度，λ 上限 2.5
    lam = Hstory / (2.0 * hw0) if hw0 > 0 else 2.5
    eta_vw = 0.15 if lam <= 2.5 else 0.20
    beta_c = _beta_c(fc)
    gamma_RE = 0.85  # 抗震承载力调整系数（JGJ 3 §5.4.2 偏心受压墙取 0.85 筛查）
    V_limit = (1.0 / gamma_RE) * eta_vw * beta_c * fc * bw * hw0 / 1000.0
    # 水平分布筋抗剪：Vu = (0.42·ft·bw·hw0 + fyv·Ah·hw0/sh)/γω
    fyv = min(fy, 360.0)
    Ah = math.pi * d_h * d_h / 4.0
    Vu = (0.42 * ft * bw * hw0 + fyv * Ah * hw0 / s_h) / gamma_RE / 1000.0
    # 偏心受压正截面（大偏心筛查）：x 由轴力平衡，Mu 对受拉端纵筋取矩
    beta1 = 1.0 if fc <= 23.1 else 0.8
    alpha1 = 1.0
    xi_b = _xi_b(beta1, fy)
    e0 = M * 1e6 / (N * 1000.0)
    ea = max(20.0, Lw / 30.0)
    ei = e0 + ea
    xi = N * 1000.0 / (alpha1 * fc * bw * hw0)
    x = xi * hw0
    e_tens = ei + Lw / 2.0 - cover
    conc_mom = alpha1 * fc * bw * hw0 * xi * (hw0 - x / 2.0)
    As_req = max((N * 1000.0 * e_tens - conc_mom) / (fy * (hw0 - cover)), 0.0)
    rho_min = max(0.002, 0.45 * ft / fy)
    As_min = rho_min * bw * Lw / 2.0
    As_req_eff = max(As_req, As_min)
    checks = [
        check_le("剪力墙剪压比截面限制(kN)", V, V_limit, "kN"),
        check_le("水平分布筋抗剪承载力(kN)", V, Vu, "kN"),
        check_le("偏心受压相对受压区高度 ξ(大偏心判别)", xi, xi_b, "-"),
        check_ge("墙端纵筋(每侧)(mm2)", Asv, As_req_eff, "mm2"),
    ]
    return CalcResult(
        "structural.shear_wall_section", "structural", "剪力墙偏心受压正截面与斜截面受剪",
        ["JGJ 3-2010"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa ft={ft:g}MPa fy={fy:g}MPa，hw0={hw0:g}mm，剪跨比 λ={lam:.3f}（ηvw={'0.15' if eta_vw == 0.15 else '0.20'}，λ≤2.5取0.15）；"
         f"截面限制 V≤(1/γRE)·ηvw·βc·fc·bw·hw0（βc={beta_c:g}，γRE=0.85）；水平分布筋 Vu=(0.42ft·bw·hw0+fyv·Ah·hw0/s)/γRE；"
         "偏压对受拉纵筋取矩 e=ei+lw/2-as，ea=max(20,lw/30)。小偏心须全截面复核，正式按 JGJ 3 第6.3节。"],
        dict(params),
        {"hw0_mm": hw0, "span_ratio": lam, "eta_vw": eta_vw, "beta_c": beta_c,
         "V_limit_kN": V_limit, "Vu_kN": Vu, "xi": xi, "xi_b": xi_b,
         "As_req_mm2": As_req, "As_min_side_mm2": As_min, "ei_mm": ei},
        checks,
    )


# ---------------------------------------------------------------- 3. 连梁跨高比与截面限值
def coupling_beam(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "net_span_mm", "height_mm", "width_mm", "cover_mm",
        "shear_kN", "stirrup_diameter_mm", "stirrup_legs", "stirrup_spacing_mm",
        "diagonal_bar_diameter_mm", "diagonal_bar_count", "hoop_ratio_mm2",
    })
    conc = _concrete(params)
    fy = _fy(params)
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    ln = positive(params, "net_span_mm")
    h = positive(params, "height_mm")
    b = positive(params, "width_mm")
    cover = _cover(params, 40.0)
    h0 = h - cover
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 height_mm", {"param": "cover_mm"})
    V = positive(params, "shear_kN")
    dsv = positive(params, "stirrup_diameter_mm") if "stirrup_diameter_mm" in params else 10.0
    legs_raw = req_finite(params, "stirrup_legs") if "stirrup_legs" in params else 2.0
    if int(legs_raw) != legs_raw or legs_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "stirrup_legs 须为 ≥1 整数", {"param": "stirrup_legs"})
    legs = int(legs_raw)
    s_sv = positive(params, "stirrup_spacing_mm") if "stirrup_spacing_mm" in params else 100.0
    d_diag = positive(params, "diagonal_bar_diameter_mm") if "diagonal_bar_diameter_mm" in params else 0.0
    nd_raw = req_finite(params, "diagonal_bar_count") if "diagonal_bar_count" in params else 0.0
    if int(nd_raw) != nd_raw or nd_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "diagonal_bar_count 须为 ≥0 整数", {"param": "diagonal_bar_count"})
    nd = int(nd_raw)

    ratio = ln / h
    eta_vb = 0.15 if ratio <= 2.5 else 0.20
    beta_c = _beta_c(fc)
    gamma_RE = 0.85
    V_limit = (1.0 / gamma_RE) * eta_vb * beta_c * fc * b * h0 / 1000.0
    fyv = min(fy, 360.0)
    # 抗剪：Vu = (0.42ft·b·h0 + fyv·Asv/s·h0 + fy·Asd·h0/(ln/2))/γRE；对角斜筋按交叉暗撑近似
    Asv_s = legs * math.pi * dsv * dsv / 4.0 / s_sv
    Asd = nd * math.pi * d_diag * d_diag / 4.0
    diag_term = fy * Asd * h0 / (ln / 2.0) if nd > 0 and d_diag > 0 else 0.0
    Vu = (0.42 * ft * b * h0 + fyv * Asv_s * h0 + diag_term) / gamma_RE / 1000.0
    rho_sv_min = 0.24 * ft / fyv
    Asv_s_min = rho_sv_min * b
    # 判定：ln/h ≤ 1.0 须交叉暗撑(对角斜筋)，≤2.0 增配对角斜筋
    if ratio <= 1.0:
        req_diag = "crossed_hidden_bracing"
    elif ratio <= 2.0:
        req_diag = "diagonal_bars"
    else:
        req_diag = "none"
    has_diag = (nd > 0 and d_diag > 0)
    checks = [
        check_le("连梁受剪截面限制(kN)", V, V_limit, "kN"),
        check_le("连梁抗剪承载力(kN)", V, Vu, "kN"),
        check_ge("箍筋配箍率 Asv/s(mm2/mm)", Asv_s, Asv_s_min, "mm2/mm"),
    ]
    if req_diag != "none":
        # 须配交叉暗撑/对角斜筋时以实配面积是否 >0 判定（缺配即不通过）
        checks.append(check_ge("交叉暗撑/对角斜筋面积(mm2)", Asd, 1.0, "mm2"))
    return CalcResult(
        "structural.coupling_beam", "structural", "连梁跨高比、截面限值与交叉暗撑判定",
        ["JGJ 3-2010"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa ft={ft:g}MPa，ln/h={ratio:.3f}（≤2.5取ηvb=0.15、>2.5取0.20）；"
         f"截面限制 V≤(1/γRE)ηvbβc·fc·b·h0（βc={beta_c:g}，γRE=0.85）；抗剪含箍筋与对角斜筋（JGJ 3 §6.3.2）；"
         f"交叉暗撑判定：{req_diag}（ln/h≤1.0交叉暗撑、≤2.0对角斜筋）。箍筋间距上限按端部加密区另行复核。"],
        dict(params),
        {"span_height_ratio": ratio, "eta_vb": eta_vb, "beta_c": beta_c, "h0_mm": h0,
         "V_limit_kN": V_limit, "Vu_kN": Vu, "Asv_s_prov_mm2_per_mm": Asv_s,
         "As_diag_mm2": Asd, "required_diagonal_mode": req_diag},
        checks,
    )


# ---------------------------------------------------------------- 4. 高层稳定性与层间位移角
_DRIFT_ELASTIC = {"frame": 1.0 / 550.0, "frame_shear": 1.0 / 800.0, "tube_in_tube": 1.0 / 900.0, "shear_wall": 1.0 / 1000.0}
_DRIFT_ELASTOPLASTIC = {"frame": 1.0 / 50.0, "frame_shear": 1.0 / 100.0, "tube_in_tube": 1.0 / 110.0, "shear_wall": 1.0 / 120.0}


def highrise_stability_drift(params: dict) -> CalcResult:
    reject_unknown(params, {
        "building_height_m", "base_width_m", "story_count", "effective_stiffness_EJd_MN_m2",
        "total_gravity_kN", "system_type", "elastic_drift_mm", "story_height_m",
        "elastic_drift_ratio", "plastic_drift_ratio", "plastic_drift_divisor",
        "aspect_ratio_limit", "stiffness_weight_limit",
    })
    H = positive(params, "building_height_m")
    B = positive(params, "base_width_m")
    n_raw = req_finite(params, "story_count") if "story_count" in params else 0.0
    if int(n_raw) != n_raw or n_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "story_count 须为 ≥1 整数", {"param": "story_count"})
    n = int(n_raw)
    EJd = positive(params, "effective_stiffness_EJd_MN_m2")
    G = positive(params, "total_gravity_kN")
    syst = params.get("system_type", "shear_wall")
    if not isinstance(syst, str) or syst.strip() not in _DRIFT_ELASTIC:
        raise EngineeringCalcError("param_out_of_range", f"system_type 须为 {sorted(_DRIFT_ELASTIC)} 之一", {"param": "system_type"})
    syst = syst.strip()
    h_story = positive(params, "story_height_m") if "story_height_m" in params else H / n
    if "elastic_drift_ratio" in params:
        theta_e = positive(params, "elastic_drift_ratio")
    else:
        d_e = positive(params, "elastic_drift_mm") if "elastic_drift_mm" in params else 0.0
        theta_e = d_e / (h_story * 1000.0) if d_e > 0 else 0.0
    theta_p = positive(params, "plastic_drift_ratio") if "plastic_drift_ratio" in params else 0.0
    aspect_lim = positive(params, "aspect_ratio_limit") if "aspect_ratio_limit" in params else 0.0
    # 高宽比限值按体系（JGJ 3 表 4.2.3 近似）：框架 5、框剪 6、筒中筒 7、剪力墙 8；允许输入覆盖
    default_aspect = {"frame": 5.0, "frame_shear": 6.0, "tube_in_tube": 7.0, "shear_wall": 8.0}[syst]
    aspect_lim = aspect_lim if aspect_lim > 0 else default_aspect

    aspect = H / B
    ratio_EG = EJd * 1e3 / (G * H * H)  # EJd_MN_m2×1000 → kN·m²，与 G(kN)·H²(m²) 同量纲
    lim_e = _DRIFT_ELASTIC[syst]
    lim_p = _DRIFT_ELASTOPLASTIC[syst]
    if "plastic_drift_divisor" in params:
        div = positive(params, "plastic_drift_divisor")
        lim_p = 1.0 / div
    if ratio_EG < 1.4:
        stability = "unstable"
    elif ratio_EG < 2.7:
        stability = "second_order_required"
    else:
        stability = "second_order_not_required"
    checks = [
        check_le("高宽比 H/B", aspect, aspect_lim, "-"),
        check_ge("整体刚重比 EJd/(G·H²)", ratio_EG, 1.4, "-"),
    ]
    if theta_e > 0:
        checks.append(check_le("弹性层间位移角", theta_e, lim_e, "-"))
    if theta_p > 0:
        checks.append(check_le("弹塑性层间位移角", theta_p, lim_p, "-"))
    return CalcResult(
        "structural.highrise_stability_drift", "structural", "高层高宽比、刚重比与层间位移角",
        ["JGJ 3-2010"],
        [f"H/B={aspect:.3f}（限值 {aspect_lim:g}，JGJ 3 表4.2.3 按体系筛查）；EJd/(G·H²)={ratio_EG:.3f}："
         f"<1.4 整体失稳（{stability}）、1.4–2.7 须计重力二阶效应、≥2.7 可不计（第5.4.4条）；弹性层间位移角限值 {syst}={lim_e:.6f}（1/{int(round(1.0/lim_e))}），弹塑性限值 {lim_p:.6f}。"
         "EJd 为含开洞折减的等效侧向刚度，正式须按结构计算分析确定。"],
        dict(params),
        {"aspect_ratio": aspect, "aspect_limit": aspect_lim, "rigidity_weight_ratio": ratio_EG,
         "stability_verdict": stability, "elastic_drift_limit": lim_e, "plastic_drift_limit": lim_p,
         "elastic_drift_ratio": theta_e, "plastic_drift_ratio": theta_p},
        checks,
    )


# ---------------------------------------------------------------- 5. GB 55001 荷载组合合成器
def load_combination(params: dict) -> CalcResult:
    reject_unknown(params, {
        "dead_load_kN", "live_load_kN", "wind_load_kN", "earthquake_load_kN",
        "combination_factor", "quasi_permanent_factor", "design_capacity_kN",
        "wind_seismic_direction_note",
    })
    Gk = non_negative(params, "dead_load_kN")
    Qk = non_negative(params, "live_load_kN")
    Wk = non_negative(params, "wind_load_kN")
    Ek = non_negative(params, "earthquake_load_kN")
    psi_c = ranged(params, "combination_factor", 0.0, 1.0) if "combination_factor" in params else 0.7
    psi_q = ranged(params, "quasi_permanent_factor", 0.0, 1.0) if "quasi_permanent_factor" in params else 0.4
    cap = positive(params, "design_capacity_kN") if "design_capacity_kN" in params else 0.0

    # GB 55001-2021 §3.2：承载能力基本组合 γG=1.3、γQ=1.5（永久有利取 1.0），地震组合 1.2G+1.3E+ψc·1.5·可变
    S_basic_G_leading = 1.3 * Gk + 1.5 * Qk + 1.5 * psi_c * Wk
    S_basic_Q_leading = 1.3 * Gk + 1.5 * Wk + 1.5 * psi_c * Qk
    S_basic_favorable = 1.0 * Gk + 1.5 * Qk + 1.5 * psi_c * Wk
    S_basic = max(S_basic_G_leading, S_basic_Q_leading, S_basic_favorable)
    S_eq = 1.2 * Gk + 1.3 * Ek + 1.5 * psi_c * (Qk + Wk)
    S_std = Gk + Qk + psi_c * Wk
    S_quasi = Gk + psi_q * (Qk + Wk)
    S_env = max(S_basic, S_eq)
    checks = []
    if cap > 0:
        checks.append(check_le("控制包络设计值(kN)", S_env, cap, "kN"))
    else:
        checks.append(check_ge("控制包络设计值(kN)", S_env, 0.0, "kN"))
    return CalcResult(
        "structural.load_combination", "structural", "GB 55001 荷载组合合成器",
        ["GB 55001-2021"],
        [f"GB 55001-2021 §3.2：基本组合 γG=1.3/永久有利1.0、γQ=1.5，组合值系数 ψc={psi_c:g}、准永久 ψq={psi_q:g}；"
         "地震基本组合 1.2G+1.3E+1.5ψc(Q+W)；标准组合 G+Q+ψcW、准永久 G+ψq(Q+W)。控制包络取基本与地震组合最大值。"
         "风与活载主导工况分别计算取大，正式须按荷载规范与抗震规范的组合规则逐项复核。"],
        dict(params),
        {"S_basic_kN": S_basic, "S_basic_G_leading_kN": S_basic_G_leading, "S_basic_Q_leading_kN": S_basic_Q_leading,
         "S_basic_favorable_kN": S_basic_favorable, "S_eq_kN": S_eq, "S_std_kN": S_std,
         "S_quasi_kN": S_quasi, "S_envelope_kN": S_env, "design_capacity_kN": cap},
        checks,
    )


# ---------------------------------------------------------------- 6. 高层风荷载
_WIND_MUZ = {
    # GB 50009-2012 表 7.2.1：高度变化系数 μz（10m 值，各粗糙度按 7.2.1 近似式筛查）
    "A": 1.28, "B": 1.0, "C": 0.65, "D": 0.32,
}
_WIND_ALPHA = {"A": 0.12, "B": 0.15, "C": 0.22, "D": 0.30}  # μz 近似指数（高度修正筛查）


def highrise_wind_load(params: dict) -> CalcResult:
    reject_unknown(params, {
        "basic_wind_pressure_kPa", "terrain_category", "height_m", "shape_coefficient",
        "vibration_factor", "building_width_m", "building_depth_m",
        "windward_area_m2", "overturn_capacity_kNm", "wind_load_limit_kPa",
    })
    w0 = positive(params, "basic_wind_pressure_kPa")
    terr = params.get("terrain_category", "B")
    if not isinstance(terr, str) or terr.strip().upper() not in _WIND_MUZ:
        raise EngineeringCalcError("param_out_of_range", "terrain_category 须为 A/B/C/D", {"param": "terrain_category"})
    terr = terr.strip().upper()
    z = positive(params, "height_m")
    mu_s = positive(params, "shape_coefficient")
    beta_z = positive(params, "vibration_factor") if "vibration_factor" in params else 1.5
    w = positive(params, "building_width_m")
    d = positive(params, "building_depth_m") if "building_depth_m" in params else w
    A_wind = positive(params, "windward_area_m2") if "windward_area_m2" in params else w * z
    cap_M = positive(params, "overturn_capacity_kNm") if "overturn_capacity_kNm" in params else 0.0
    wk_limit = positive(params, "wind_load_limit_kPa") if "wind_load_limit_kPa" in params else 0.0

    # μz 按 GB 50009-2012 §7.2.1：μz = μz10·(z/10)^(2α)（10m 取表值、指数律外推筛查）
    mu_z10 = _WIND_MUZ[terr]
    alpha = _WIND_ALPHA[terr]
    mu_z_top = mu_z10 * (z / 10.0) ** (2.0 * alpha)
    # 沿高度积分（筛查）：wk(z)=βz·μs·μz(z)·w0，μz(z)=μz10·(z/10)^(2α)
    # V = ∫0^z wk(z')·W dz'，M = ∫0^z wk(z')·W·z' dz'（W 为迎风宽度，A_wind=W·z）
    W_face = A_wind / z if z > 0 else w
    k_exp = 2.0 * alpha
    coeff = beta_z * mu_s * w0 * mu_z10 / (10.0 ** k_exp)
    V_w = coeff * W_face * z ** (k_exp + 1.0) / (k_exp + 1.0)
    M_over = coeff * W_face * z ** (k_exp + 2.0) / (k_exp + 2.0)
    mu_z = mu_z_top
    wk = beta_z * mu_s * mu_z_top * w0
    checks = []
    if wk_limit > 0:
        checks.append(check_le("特征风荷载标准值(kPa)", wk, wk_limit, "kPa"))
    if cap_M > 0:
        checks.append(check_le("基底倾覆弯矩(kN·m)", M_over, cap_M, "kN·m"))
    if not checks:
        checks.append(check_ge("迎风面总风剪力(kN)", V_w, 0.0, "kN"))
    return CalcResult(
        "structural.highrise_wind_load", "structural", "高层风荷载与基底倾覆弯矩",
        ["GB 50009-2012", "GB 55001-2021"],
        [f"地面粗糙度 {terr} 类，μz10={mu_z10:g}、α={alpha:g}，z={z:g}m 顶 μz={mu_z:.4f}（GB 50009-2012 §7.2.1 指数律筛查）；"
         f"顶 wk=βz·μs·μz·w0={wk:.4f}kPa（βz={beta_z:g} 风振系数、μs={mu_s:g} 体型系数）；沿高度积分总风剪力 V={V_w:.2f}kN，基底倾覆弯矩 {M_over:.2f}kN·m。"
         "正式须按 §7.2.1/§7.3 逐高分段与顺风向放大复核。"],
        dict(params),
        {"mu_z": mu_z, "wk_kPa": wk, "wind_shear_kN": V_w, "overturn_moment_kNm": M_over,
         "terrain_category": terr, "beta_z": beta_z, "mu_s": mu_s},
        checks,
    )


__all__ = [
    "core_wall_axial_edge",
    "shear_wall_section",
    "coupling_beam",
    "highrise_stability_drift",
    "load_combination",
    "highrise_wind_load",
]
