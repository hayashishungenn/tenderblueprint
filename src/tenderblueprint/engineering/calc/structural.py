"""结构施工力学计算（C3-2，GB 50017 / GB 50010 / JGJ 145）。"""
from __future__ import annotations

import math

from ..materials import get_section, get_steel_grade
from .base import CalcResult, EngineeringCalcError, check_ge, check_le, non_negative, opt_finite, phi_stability, positive, ranged, reject_unknown, req_finite, req_str


def _phi(lam: float, fy_MPa: float = 235.0) -> float:
    return phi_stability(lam, fy_MPa)


def steel_member(params: dict) -> CalcResult:
    reject_unknown(params, {"section_spec", "grade", "thickness_mm", "span_m", "uniform_load_kN_m", "point_load_kN", "axial_load_kN", "effective_length_m", "gamma_x", "load_factor_note"})
    spec = req_str(params, "section_spec"); grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串")
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正")
    L = positive(params, "span_m")
    w = opt_finite(params, "uniform_load_kN_m", 0.0)
    P = opt_finite(params, "point_load_kN", 0.0)
    N = opt_finite(params, "axial_load_kN", 0.0)
    if w < 0 or P < 0 or N < 0:
        raise EngineeringCalcError("param_negative", "荷载不得为负")
    Lef = positive(params, "effective_length_m") if "effective_length_m" in params else L
    gamma_x = opt_finite(params, "gamma_x", 1.05)
    if gamma_x <= 0:
        raise EngineeringCalcError("param_not_positive", "gamma_x 必须为正")
    sec = get_section(spec)
    grade = get_steel_grade(grade_name, thick)
    f = grade["f_MPa"]; E = grade["E_MPa"]
    W = sec["Wx_cm3"] * 1e3; I = sec["Ix_cm4"] * 1e4; A = sec["A_cm2"] * 100
    M = (w * 1000 * L ** 2 / 8) + (P * 1000 * L / 4)  # N·m
    sig_b = M * 1000 / (gamma_x * W)  # MPa
    Mcap = f * W / 1000  # N·m（与 M 同单位便于利用率比较）
    # 挠度（均布+中点集中，简支）
    defl = 5 * (w * 1000 / 1000) * (L * 1000) ** 4 / (384 * E * I) + (P * 1000) * (L * 1000) ** 3 / (48 * E * I)
    fy = 235.0 if grade_name.startswith("Q235") else 355.0
    lam_x = (Lef * 1000) / (sec["ix_cm"] * 10)
    lam_y = (Lef * 1000) / ((sec.get("iy_cm") or sec["ix_cm"]) * 10)
    phi_x = _phi(lam_x, fy); phi_y = _phi(lam_y, fy)
    phi = min(phi_x, phi_y)
    lam = max(lam_x, lam_y)
    Ncap = phi * A * f
    # 压弯相关：N/Ncap + M/Mcap ≤ 1 为校核式；以利用率 ≤1 判定
    util_bend = (M / Mcap) if Mcap else 0
    util_axial = (N * 1000 / Ncap) if N else 0
    util_comb = util_axial + util_bend
    checks = [
        check_le("受弯应力(MPa)", sig_b, f, "MPa"),
        check_le("挠度(mm)", defl, L * 1000 / 250, "mm"),
        check_le("轴心稳定利用率(N/Ncap)", util_axial, 1.0, "-"),
        check_le("压弯组合利用率", util_comb, 1.0, "-"),
        check_le("长细比(受压限值150)", lam, 150 if N > 0 else 250, "-"),
    ]
    return CalcResult("structural.steel_member", "structural", "型钢构件验算",
        ["GB 50017-2017"],
        [f"简支梁模型（均布+中点集中）；{spec} {grade_name} f={f}MPa fy={fy:g}MPa；双轴长细比取大者、稳定系数取小者（GB 50017 附录 D 含 fy 解析式）；压弯以线性相关筛查，正式须按 6.2 条复核。"],
        dict(params), {"M_Nm": M, "sigma_MPa": sig_b, "deflection_mm": defl, "lambda_x": lam_x, "lambda_y": lam_y, "lambda": lam, "phi_x": phi_x, "phi_y": phi_y, "Ncap_kN": Ncap / 1000, "util_comb": util_comb}, checks)


def anchor_bolt(params: dict) -> CalcResult:
    reject_unknown(params, {"tensile_N", "shear_N_per_bolt", "bolt_count", "bolt_diameter_mm", "bolt_grade_f_MPa", "concrete_grade_fc_MPa", "edge_distance_mm", "embed_depth_mm"})
    # tensile_N 允许 0（纯剪工况）：用 non_negative 语义，缺省按 0 处理并由 shear 校核把关
    Nt = non_negative(params, "tensile_N") if "tensile_N" in params else 50000.0
    V = non_negative(params, "shear_N_per_bolt") if "shear_N_per_bolt" in params else 20000.0
    n_raw = req_finite(params, "bolt_count") if "bolt_count" in params else 4.0
    if int(n_raw) != n_raw or n_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "bolt_count 须为 ≥1 的整数")
    n = int(n_raw)
    d = positive(params, "bolt_diameter_mm") if "bolt_diameter_mm" in params else 16.0
    fbolt = opt_finite(params, "bolt_grade_f_MPa", 210.0)
    fc = opt_finite(params, "concrete_grade_fc_MPa", 14.3)
    c = opt_finite(params, "edge_distance_mm", 100.0)
    hef = opt_finite(params, "embed_depth_mm", 160.0)
    if fbolt <= 0 or fc <= 0 or c <= 0 or hef <= 0:
        raise EngineeringCalcError("param_not_positive", "强度/边距/埋深必须为正")
    As = math.pi * d * d / 4
    # tensile_N 为群锚总拉力（与 n 颗总承载力对比）；shear_N_per_bolt 为单颗剪力（与单颗承载力对比）
    Nt_cap = n * As * fbolt
    V_cap_single = As * fbolt * 0.6
    from math import sqrt
    edge_factor = min(1.0, c / (1.5 * hef)) if hef else 0
    # 群锚锥体（JGJ 145 筛查式）：单锚 Ncone1=7.2·√fc·hef^1.5，群锚按 √n 近似折减并除分项系数 γ=1.5
    gamma_cone = 1.5
    Ncone_single = 7.2 * sqrt(fc) * hef ** 1.5
    Ncone = Ncone_single * math.sqrt(n) * edge_factor / gamma_cone
    util_t = Nt / Nt_cap if Nt_cap else 0
    util_v = V / V_cap_single if V_cap_single else 0
    # 拉剪复合（单颗口径）：单颗拉力 = Nt/n
    util_t_single = (Nt / n) / (As * fbolt) if As else 0
    util_comb = (util_t_single ** 2 + util_v ** 2)
    checks = [
        check_le("锚栓抗拉利用率", util_t, 1.0, "-"),
        check_le("锚栓抗剪利用率", util_v, 1.0, "-"),
        check_le("拉剪复合利用率", util_comb, 1.0, "-"),
        check_le("混凝土锥体抗拉(kN)", Nt / 1000, Ncone / 1000, "kN"),
    ]
    return CalcResult("structural.anchor_bolt", "structural", "预埋件锚筋/锚栓拉剪验算",
        ["GB 50010", "JGJ 145"],
        [f"{n}×Φ{d} 锚栓，钢材 f={fbolt}MPa，混凝土 fc={fc}MPa；tensile_N 为群锚总拉力、shear_N_per_bolt 为单颗剪力；锥体 Ncone=单锚式×√n×边距折减/1.5（群锚折减筛查），正式须按 JGJ 145 复核。"],
        dict(params), {"Nt_cap_N": Nt_cap, "V_cap_single_N": V_cap_single, "util_t": util_t, "util_v_single": util_v, "Ncone_kN": Ncone / 1000}, checks)


def steel_bracket(params: dict) -> CalcResult:
    reject_unknown(params, {"vertical_load_kN", "horizontal_load_kN", "eccentricity_m", "weld_thickness_mm", "weld_length_mm", "steel_grade", "thickness_mm"})
    Pv = positive(params, "vertical_load_kN")
    Ph = opt_finite(params, "horizontal_load_kN", 0.0)
    if Ph < 0:
        raise EngineeringCalcError("param_negative", "horizontal_load_kN 不得为负")
    e = positive(params, "eccentricity_m")
    hf = positive(params, "weld_thickness_mm")
    lw = positive(params, "weld_length_mm")
    grade_name = params.get("steel_grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "steel_grade 必须为非空字符串")
    thick = opt_finite(params, "thickness_mm", 16.0)
    grade = get_steel_grade(grade_name, thick)
    f = grade["f_MPa"]
    # GB 50017-2017 表 4.4.5 角焊缝强度设计值（按牌号，E43/E50 焊条口径）：Q235=160 MPa，Q355=200 MPa
    ffw = 200.0 if grade_name.startswith("Q355") else 160.0
    beta_f = 1.22  # 正面角焊缝强度增大系数（承受静力荷载）
    M_Nm = Pv * 1000 * e  # N·m（偏心弯矩由竖向力 Pv 产生）
    M_Nmm = M_Nm * 1000  # N·mm
    he = 0.7 * hf
    Iw = 2 * he * lw ** 3 / 12
    Ww = Iw / (lw / 2) if lw else 0
    sigM = M_Nmm / Ww if Ww else 0  # Pv 偏心弯曲正应力（拉）
    Aw = 0.7 * hf * lw * 2
    # 受力方向：Pv 平行焊缝 -> 剪应力 tau_f；Ph 垂直焊缝 -> 拉应力 sigma_f（与弯矩正应力同向叠加）
    tau_Pv = Pv * 1000 / Aw if Aw else 0
    sig_Ph = Ph * 1000 / Aw if Aw else 0
    sig_eq = math.sqrt(((sigM + sig_Ph) / beta_f) ** 2 + tau_Pv ** 2)
    checks = [
        check_le("角焊缝等效应力(MPa)", sig_eq, ffw, "MPa"),
        check_le("弯曲+水平拉应力(MPa)", sigM + sig_Ph, ffw * beta_f, "MPa"),
        check_ge("焊缝长度(mm)", lw, 40.0, "mm"),
    ]
    return CalcResult("structural.steel_bracket", "structural", "型钢牛腿/三角支架角焊缝验算",
        ["GB 50017-2017"],
        [f"ffw={ffw:g}MPa（GB 50017 表 4.4.5，{grade_name}），βf={beta_f}；Pv 平行剪应力、Ph 垂直拉应力与弯矩正应力叠加；leg_length_mm 已移除（死参数清理）。"],
        dict(params), {"M_Nmm": M_Nmm, "sigma_M_MPa": sigM, "tau_Pv_MPa": tau_Pv, "sigma_Ph_MPa": sig_Ph, "sigma_eq_MPa": sig_eq, "ffw_MPa": ffw}, checks)
