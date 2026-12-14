"""结构施工力学计算（C3-2，GB 50017 / GB 50010 / JGJ 145）。"""
from __future__ import annotations

import math

from ..materials import get_section, get_steel_grade
from .base import CalcResult, EngineeringCalcError, check_le, opt_finite, positive, ranged, reject_unknown, req_str


def _phi(lam: float) -> float:
    lam = min(max(lam, 0.0), 250.0)
    return 1.0 / (1.0 + (lam / 93.0) ** 2) if lam > 0 else 1.0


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
    lam = (Lef * 1000) / (sec["ix_cm"] * 10)
    phi = _phi(lam)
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
        check_le("长细比", lam, 210 if N > 0 else 250, "-"),
    ]
    return CalcResult("structural.steel_member", "structural", "型钢构件验算",
        ["GB 50017-2017"],
        [f"简支梁模型（均布+中点集中）；{spec} {grade_name} f={f}MPa，gamma_x={gamma_x}；压弯以线性相关筛查，正式须按 GB 50017 6.2 条复核。"],
        dict(params), {"M_Nm": M, "sigma_MPa": sig_b, "deflection_mm": defl, "lambda": lam, "Ncap_kN": Ncap / 1000, "util_comb": util_comb}, checks)


def anchor_bolt(params: dict) -> CalcResult:
    reject_unknown(params, {"tensile_N", "shear_N_per_bolt", "bolt_count", "bolt_diameter_mm", "bolt_grade_f_MPa", "concrete_grade_fc_MPa", "edge_distance_mm", "embed_depth_mm"})
    Nt = positive(params, "tensile_N") if "tensile_N" in params else 0.0
    # tensile 可为 0（纯剪）--允许 0，用 req 语义单独处理
    from .base import req_finite
    Nt = req_finite(params, "tensile_N") if "tensile_N" in params else 50000.0
    V = req_finite(params, "shear_N_per_bolt") if "shear_N_per_bolt" in params else 20000.0
    if Nt < 0 or V < 0:
        raise EngineeringCalcError("param_negative", "锚栓拉/剪力不得为负")
    n = int(positive(params, "bolt_count")) if "bolt_count" in params else 4
    if n < 1:
        raise EngineeringCalcError("param_out_of_range", "bolt_count 须 ≥1")
    d = positive(params, "bolt_diameter_mm") if "bolt_diameter_mm" in params else 16.0
    fbolt = opt_finite(params, "bolt_grade_f_MPa", 210.0)
    fc = opt_finite(params, "concrete_grade_fc_MPa", 14.3)
    c = opt_finite(params, "edge_distance_mm", 100.0)
    hef = opt_finite(params, "embed_depth_mm", 160.0)
    if fbolt <= 0 or fc <= 0 or c <= 0 or hef <= 0:
        raise EngineeringCalcError("param_not_positive", "强度/边距/埋深必须为正")
    As = math.pi * d * d / 4
    Nt_cap = n * As * fbolt
    V_cap = n * As * fbolt * 0.6
    # 混凝土锥体抗拉近似：Ncone = 0.35*sqrt(fc)*hef^1.5 * (边距折减)
    from math import sqrt
    edge_factor = min(1.0, c / (1.5 * hef)) if hef else 0
    # 混凝土锥体破坏承载力（JGJ 145 筛查式，单锚裂缝混凝土）：Ncone = 7.2·sqrt(fc)·hef^1.5（N），群锚按根数线性放大（偏保守）
    Ncone_single = 7.2 * sqrt(fc) * hef ** 1.5
    Ncone = Ncone_single * n * edge_factor
    util_t = Nt / Nt_cap if Nt_cap else 0
    util_v = V / V_cap if V_cap else 0
    util_comb = (util_t ** 2 + util_v ** 2)
    checks = [
        check_le("锚栓抗拉利用率", util_t, 1.0, "-"),
        check_le("锚栓抗剪利用率", util_v, 1.0, "-"),
        check_le("拉剪复合利用率", util_comb, 1.0, "-"),
        check_le("混凝土锥体抗拉(kN)", Nt / 1000, Ncone / 1000, "kN"),
    ]
    return CalcResult("structural.anchor_bolt", "structural", "预埋件锚筋/锚栓拉剪验算",
        ["GB 50010", "JGJ 145"],
        [f"{n}×Φ{d} 锚栓，钢材 f={fbolt}MPa，混凝土 fc={fc}MPa；边距 {c}mm、埋深 {hef}mm。锥体公式 Ncone=7.2·√fc·hef^1.5·n·边距折减（单锚式群放大筛查），正式须按 JGJ 145 复核（含群锚重叠、劈裂与边缘效应）。"],
        dict(params), {"Nt_cap_N": Nt_cap, "V_cap_N": V_cap, "util_t": util_t, "util_v": util_v, "Ncone_kN": Ncone / 1000}, checks)


def steel_bracket(params: dict) -> CalcResult:
    reject_unknown(params, {"vertical_load_kN", "horizontal_load_kN", "eccentricity_m", "leg_length_mm", "weld_thickness_mm", "weld_length_mm", "steel_grade", "thickness_mm"})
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
    # 焊缝强度以抗拉设计值近似：ffw ≈ 0.85f（角焊缝筛查）
    ffw = 0.85 * f
    M_Nm = Pv * 1000 * e  # N·m
    M_Nmm = M_Nm * 1000  # N·mm
    # 角焊缝群抗弯（双侧竖焊缝，焊缝群形心轴弯曲）：Iw = 2×(he·lw^3/12)，Ww=Iw/(lw/2)=he·lw^2/3，he=0.7hf
    he = 0.7 * hf
    Iw = 2 * he * lw ** 3 / 12
    Ww = Iw / (lw / 2) if lw else 0
    sigM = M_Nmm / Ww if Ww else 0
    Aw = 0.7 * hf * lw * 2
    sigN = Pv * 1000 / Aw if Aw else 0
    sigV = Ph * 1000 / Aw if Aw else 0
    sig_eq = math.sqrt(sigM ** 2 + sigN ** 2 + 3 * sigV ** 2)
    checks = [
        check_le("角焊缝等效应力(MPa)", sig_eq, ffw, "MPa"),
        check_le("焊缝弯曲应力(MPa)", sigM, ffw, "MPa"),
        check_le("最小焊缝长度(mm)", 40.0, lw, "mm"),
    ]
    return CalcResult("structural.steel_bracket", "structural", "型钢牛腿/三角支架角焊缝验算",
        ["GB 50017-2017"],
        [f"角焊缝有效厚度 0.7hf，ffw≈0.85f={ffw:.1f}MPa（{grade_name}）；弯矩 Pv·e。正式须按 GB 50017 焊缝群内力分布复核。"],
        dict(params), {"M_Nmm": M_Nmm, "sigma_M_MPa": sigM, "sigma_eq_MPa": sig_eq, "ffw_MPa": ffw}, checks)
