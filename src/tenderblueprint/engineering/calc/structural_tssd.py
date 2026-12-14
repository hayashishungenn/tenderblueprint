"""探索者结构（TSSD）施工深化与钢节点工具箱（C12）。

锚固/搭接按 22G101-1 / GB 50010 口径；钢节点按 GB 50017-2017。
单体构件筛查，不替代整楼主程序与节点有限元复核。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade, get_steel_grade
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

_REBAR = {"HPB300": 270.0, "HRB400": 360.0, "HRB500": 435.0}
_ES = 200000.0


def _concrete(params: dict, default: str = "C30") -> dict:
    name = params.get("concrete_grade", default)
    if not isinstance(name, str) or not name.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    try:
        return get_concrete_grade(name.strip())
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_grade_not_found", f"混凝土等级查无此项: {name}", {"param": "concrete_grade"}) from exc


def _steel(name: str, thick: float) -> dict:
    try:
        return get_steel_grade(name, thick)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号/厚度查无此项: {name}/{thick}", {"grade": name}) from exc


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _int_ge1(params: dict, name: str, default: float) -> int:
    v = req_finite(params, name) if name in params else float(default)
    if int(v) != v or v < 1:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 ≥1 整数", {"param": name})
    return int(v)


# ---------------------------------------------------------------- 8. 锚固与搭接
def rebar_anchorage_lap(params: dict) -> CalcResult:
    reject_unknown(params, {
        "rebar_grade", "concrete_grade", "bar_diameter_mm", "cover_mm",
        "seismic_grade", "lap_percent", "epoxy_coated", "min_length_mm",
    })
    grade = params.get("rebar_grade", "HRB400")
    if not isinstance(grade, str) or grade.strip() not in _REBAR:
        raise EngineeringCalcError("param_out_of_range", f"rebar_grade 须为 {sorted(_REBAR)} 之一", {"param": "rebar_grade"})
    grade = grade.strip(); fy = _REBAR[grade]
    conc = _concrete(params)
    ft = float(conc["ft_MPa"])
    d = positive(params, "bar_diameter_mm")
    cover = opt_finite(params, "cover_mm", 25.0)
    if cover < 0:
        raise EngineeringCalcError("param_negative", "cover_mm 不得为负", {"param": "cover_mm"})
    seis_raw = req_finite(params, "seismic_grade") if "seismic_grade" in params else 1.0
    if int(seis_raw) != seis_raw or int(seis_raw) not in (1, 2, 3, 4):
        raise EngineeringCalcError("param_out_of_range", "seismic_grade 须为 1/2/3/4 整数", {"param": "seismic_grade"})
    seis = int(seis_raw)
    lap_raw = req_finite(params, "lap_percent") if "lap_percent" in params else 25.0
    if lap_raw not in (25.0, 50.0, 100.0):
        raise EngineeringCalcError("param_out_of_range", "lap_percent 须为 25/50/100", {"param": "lap_percent"})
    epoxy_raw = params.get("epoxy_coated", False)
    if not isinstance(epoxy_raw, bool):
        raise EngineeringCalcError("invalid_param", "epoxy_coated 须为 bool", {"param": "epoxy_coated"})
    epoxy = bool(epoxy_raw)
    min_len = _opt_positive(params, "min_length_mm", 0.0) if "min_length_mm" in params else 0.0

    alpha = 0.14
    lab = alpha * (fy / ft) * d
    zeta_ae = {1: 1.15, 2: 1.15, 3: 1.05, 4: 1.0}[seis]
    labE = zeta_ae * lab
    corr = 1.0
    if d > 25.0:
        corr *= 1.1
    if epoxy:
        corr *= 1.5
    if cover < 3.0 * d:
        corr *= 1.1
    corr = min(corr, 1.4 + (0.1 if d > 25 else 0.0))
    la = lab * corr
    laE = labE * corr
    zeta_l = {25.0: 1.2, 50.0: 1.4, 100.0: 1.6}[float(lap_raw)]
    ll = zeta_l * la
    llE = zeta_l * laE
    min_lab = max(200.0, min_len)
    checks = [
        check_ge("基本锚固长度 lab(mm)", lab, min_lab, "mm"),
        check_ge("抗震锚固长度 laE(mm)", laE, min_lab * zeta_ae, "mm"),
        check_ge("修正后锚固 la(mm)", la, min_lab, "mm"),
        check_ge("搭接长度 ll(mm)", ll, min_lab, "mm"),
        check_ge("抗震搭接长度 llE(mm)", llE, min_lab * zeta_ae, "mm"),
    ]
    return CalcResult(
        "structural.rebar_anchorage_lap", "structural", "钢筋锚固与搭接长度",
        ["22G101-1", "GB 50010"],
        [f"{grade} fy={fy:g}MPa，{conc.get('grade', 'C30')} ft={ft:g}MPa，α=0.14（普通钢筋），d={d:g}mm；"
         f"lab=α(fy/ft)d，ζaE={zeta_ae:g}（{seis} 级抗震），修正系数={corr:.2f}"
         "（d>25 取1.1、环氧涂层取1.5、保护层<3d 取1.1，叠加上限按 GB 50010 第8.3.3 条筛查）；"
         f"搭接百分率 {lap_raw:g}% 对应 ζl={zeta_l:g}（25%/50%/100% → 1.2/1.4/1.6）。受力筋保护层与抗震构造正式须按 22G101 复核。"],
        dict(params),
        {"lab_mm": lab, "labE_mm": labE, "la_mm": la, "laE_mm": laE,
         "ll_mm": ll, "llE_mm": llE, "correction": corr, "zeta_l": zeta_l, "zeta_ae": zeta_ae},
        checks,
    )


# ---------------------------------------------------------------- 9. 钢筋代换
def rebar_substitution(params: dict) -> CalcResult:
    reject_unknown(params, {
        "grade1", "diameter1_mm", "count1", "grade2", "diameter2_mm", "count2",
        "component_depth_mm", "component_width_mm", "cover_mm", "stirrup_diameter_mm",
    })
    g1 = params.get("grade1", "HRB400")
    g2 = params.get("grade2", "HRB500")
    for nm, g in (("grade1", g1), ("grade2", g2)):
        if not isinstance(g, str) or g.strip() not in _REBAR:
            raise EngineeringCalcError("param_out_of_range", f"{nm} 须为 {sorted(_REBAR)} 之一", {"param": nm})
    g1 = g1.strip(); g2 = g2.strip()
    fy1 = _REBAR[g1]; fy2 = _REBAR[g2]
    d1 = positive(params, "diameter1_mm"); d2 = positive(params, "diameter2_mm")
    n1 = _int_ge1(params, "count1", 1); n2 = _int_ge1(params, "count2", 1)
    h = positive(params, "component_depth_mm") if "component_depth_mm" in params else 400.0
    bw = positive(params, "component_width_mm") if "component_width_mm" in params else 300.0
    cover = opt_finite(params, "cover_mm", 30.0)
    if cover < 0:
        raise EngineeringCalcError("param_negative", "cover_mm 不得为负", {"param": "cover_mm"})
    dsv = _opt_positive(params, "stirrup_diameter_mm", 8.0)

    As1 = n1 * math.pi * d1 * d1 / 4.0
    As2 = n2 * math.pi * d2 * d2 / 4.0
    cap1 = As1 * fy1; cap2 = As2 * fy2
    ratio_area = As2 / As1 if As1 else 0.0
    ratio_cap = cap2 / cap1 if cap1 else 0.0
    ft_for_min = 1.43
    rho_min = max(0.002, 0.26 * ft_for_min / fy2)
    rho2 = As2 / (bw * h)
    net_width = bw - 2.0 * cover - 2.0 * dsv
    clear = (net_width - n2 * d2) / (n2 - 1) if n2 > 1 else net_width
    max_spacing = (bw - 2.0 * cover - d2) / max(n2 - 1, 1) if n2 > 1 else 0.0
    checks = [
        check_ge("承载力比(等强)", ratio_cap, 1.0, "-"),
        check_ge("面积比(等面积参考)", ratio_area, 1.0, "-"),
        check_ge("代换后配筋率(≥ρmin)", rho2, rho_min, "-"),
    ]
    if n2 > 1:
        checks.append(check_ge("钢筋净距(mm)", clear, max(d2, 25.0), "mm"))
        checks.append(check_le("钢筋最大中心距(mm)", max_spacing, 300.0, "mm"))
    else:
        checks.append(check_ge("单根净宽(mm)", net_width, d2, "mm"))
    return CalcResult(
        "structural.rebar_substitution", "structural", "施工钢筋代换校核",
        ["GB 50010"],
        [f"原配筋 {n1}Φ{d1:g} {g1}（fy={fy1:g}）→ 代换 {n2}Φ{d2:g} {g2}（fy={fy2:g}）；"
         "等强 As2fy2≥As1fy1、等面积 As2≥As1 双判（本校核要求两者同时满足，偏严筛查）；"
         "ρmin 按 C30 ft=1.43MPa 近似筛查，净距≥max(d,25)mm、中心距≤300mm。代换须经设计变更，刚度/裂缝正式复核。"],
        dict(params),
        {"As1_mm2": As1, "As2_mm2": As2, "cap1_N": cap1, "cap2_N": cap2,
         "ratio_area": ratio_area, "ratio_cap": ratio_cap, "rho2": rho2, "rho_min": rho_min,
         "clear_mm": clear, "max_spacing_mm": max_spacing},
        checks,
    )


_TWO_WAY_TABLE = {
    "four_simple": {"cx_mid": (0.125, 0.0833), "cx_sup_x": (0.0, 0.0), "cx_sup_y": (0.0, 0.0)},
    "four_fixed": {"cx_mid": (0.058, 0.0417), "cx_sup_x": (0.048, 0.0417), "cx_sup_y": (0.0270, 0.0)},
    "three_fixed_one_simple": {"cx_mid": (0.115, 0.0750), "cx_sup_x": (0.0400, 0.0), "cx_sup_y": (0.0230, 0.0)},
}


def _two_way_interp(table):
    def f(r: float) -> float:
        pts = [(1.0, float(table[0])), (2.0, float(table[1]))]
        if r <= 1.0:
            return pts[0][1]
        if r >= 2.0:
            return pts[1][1]
        return pts[0][1] + (pts[1][1] - pts[0][1]) * (r - 1.0)
    return f


# ---------------------------------------------------------------- 10. 双向板
def two_way_slab(params: dict) -> CalcResult:
    reject_unknown(params, {
        "support_condition", "short_span_m", "long_span_m", "slab_thickness_mm",
        "uniform_load_kN_m2", "concrete_grade", "rebar_grade",
        "support_moment_factor", "h0_mm",
    })
    cond = params.get("support_condition", "four_simple")
    if not isinstance(cond, str) or cond.strip() not in _TWO_WAY_TABLE:
        raise EngineeringCalcError("param_out_of_range", f"support_condition 须为 {sorted(_TWO_WAY_TABLE)} 之一", {"param": "support_condition"})
    cond = cond.strip()
    lx = positive(params, "short_span_m"); ly = positive(params, "long_span_m")
    if ly < lx:
        raise EngineeringCalcError("param_out_of_range", "long_span_m 须 ≥ short_span_m", {"param": "long_span_m"})
    ratio = ly / lx
    t_slab = positive(params, "slab_thickness_mm")
    q = positive(params, "uniform_load_kN_m2")
    conc = _concrete(params)
    fy = _REBAR.get(params.get("rebar_grade", "HRB400").strip() if isinstance(params.get("rebar_grade", "HRB400"), str) else "HRB400")
    if fy is None:
        raise EngineeringCalcError("param_out_of_range", "rebar_grade 须为 HPB300/HRB400/HRB500", {"param": "rebar_grade"})
    fc = float(conc["fc_MPa"])
    h0 = _opt_positive(params, "h0_mm", 0.0) if "h0_mm" in params else t_slab - 20.0
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "h0_mm 须为正且小于板厚", {"param": "h0_mm"})

    tab = _TWO_WAY_TABLE[cond]
    cx_mid = _two_way_interp(tab["cx_mid"])(ratio)
    cx_sup_x = _two_way_interp(tab["cx_sup_x"])(ratio)
    cx_sup_y = _two_way_interp(tab["cx_sup_y"])(ratio)
    w2 = q * lx * lx  # kN（每延米宽板 moment 基数）
    Mx_mid = cx_mid * w2
    Mx_sup = cx_sup_x * w2
    My_sup = cx_sup_y * w2
    Mmax_kNm_m = max(Mx_mid, Mx_sup, My_sup)
    As_req = Mmax_kNm_m * 1e6 / (0.9 * fy * h0)
    rho = As_req / (t_slab * 1000.0)
    rho_min = max(0.002, 0.0015)
    span_ratio = lx * 1000.0 / t_slab
    checks = [
        check_ge("板厚跨度比下限(lx/t)_下限", span_ratio, 0.0, "-"),  # 占位信息项替换如下
    ]
    checks = [
        check_le("长短边比 ly/lx", ratio, 2.0, "-"),
        check_ge("板配筋率(≥ρmin)", rho, rho_min, "-"),
    ]
    if cond == "four_fixed":
        checks.append(check_le("板厚跨度比上限", span_ratio, 30.0, "-"))
    else:
        checks.append(check_le("板厚跨度比上限", span_ratio, 35.0, "-"))
    return CalcResult(
        "structural.two_way_slab", "structural", "双向板弹性弯矩与配筋",
        ["GB 50010"],
        [f"支承 {cond}，lx={lx:g}m ly={ly:g}m 比={ratio:.2f}（[1.0,2.0] 插值弹性弯矩系数表筛查）。"
         "系数表为常用弹性解锚点插值（四边简支跨中 0.125→0.0833、四边固定跨中 0.058→0.0417 等），"
         "塑性内力重分布与支座弯矩折减正式须按 GB 50010 附录 F 复核；As 按 M/(0.9fyh0) 近似，ρmin 取 0.20% 筛查。"],
        dict(params),
        {"lx_m": lx, "ly_m": ly, "ratio": ratio, "Mx_mid_kNm_m": Mx_mid,
         "Mx_sup_kNm_m": Mx_sup, "My_sup_kNm_m": My_sup, "Mmax_kNm_m": Mmax_kNm_m,
         "As_req_mm2_m": As_req, "rho": rho, "span_ratio": span_ratio, "h0_mm": h0},
        checks,
    )


# ---------------------------------------------------------------- 11. 过梁与雨篷
def lintel_canopy(params: dict) -> CalcResult:
    reject_unknown(params, {
        "mode", "concrete_grade", "rebar_grade", "thickness_mm", "cover_mm",
        "span_m", "line_load_kN_m", "point_load_kN", "cantilever_length_m",
        "wall_load_kN_m", "canopy_width_m", "weight_kN", "reinforcement_mm2",
    })
    mode = params.get("mode", "lintel")
    if not isinstance(mode, str) or mode.strip() not in ("lintel", "canopy"):
        raise EngineeringCalcError("param_out_of_range", "mode 须为 lintel 或 canopy", {"param": "mode"})
    mode = mode.strip()
    conc = _concrete(params)
    fy_name = params.get("rebar_grade", "HRB400")
    if not isinstance(fy_name, str) or fy_name.strip() not in _REBAR:
        raise EngineeringCalcError("param_out_of_range", "rebar_grade 须为 HPB300/HRB400/HRB500", {"param": "rebar_grade"})
    fy = _REBAR[fy_name.strip()]
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    alpha1 = 1.0 if fc <= 23.1 else 0.94 if fc <= 25.3 else 0.91
    beta1 = 0.8 if fc <= 23.1 else 0.77 if fc <= 25.3 else 0.73
    t_ = positive(params, "thickness_mm") if "thickness_mm" in params else 240.0
    cover = opt_finite(params, "cover_mm", 30.0)
    if cover < 0:
        raise EngineeringCalcError("param_negative", "cover_mm 不得为负", {"param": "cover_mm"})
    h0 = t_ - cover
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 thickness_mm", {"param": "cover_mm"})
    Ast = _opt_positive(params, "reinforcement_mm2", 0.0) if "reinforcement_mm2" in params else 0.0

    if mode == "lintel":
        L0 = positive(params, "span_m")
        w_line = positive(params, "line_load_kN_m")
        Ppt = non_negative(params, "point_load_kN") if "point_load_kN" in params else 0.0
        M = w_line * L0 * L0 / 8.0 + Ppt * L0 / 4.0
        V = w_line * L0 / 2.0 + Ppt / 2.0
        M_Nmm = M * 1e6
        alpha_s = M_Nmm / (alpha1 * fc * 1000.0 * h0 * h0)
        xi_b = beta1 / (1.0 + fy / (_ES * 0.0033))
        disc = max(1.0 - 2.0 * alpha_s, 0.0)
        xi = 1.0 - math.sqrt(disc) if disc > 0 else 1.0
        As_req = alpha1 * fc * 1000.0 * h0 * xi / fy if disc > 0 else alpha1 * fc * 1000.0 * h0 / fy
        rho_min = max(0.002, 0.26 * ft / fy)
        As_min = rho_min * 1000.0 * h0
        xi_prov = Ast * fy / (alpha1 * fc * 1000.0 * h0) if Ast > 0 else 0.0
        As_use = Ast if Ast > 0 else As_req
        checks = [
            check_le("ξ/ξb(过梁受弯)", xi_prov if Ast > 0 else xi, xi_b, "-"),
            check_ge("受拉纵筋面积(mm2/m)", As_use, As_min, "mm2/m"),
            check_le("支座剪力上限(kN)", V, 0.25 * fc * 1000.0 * h0 / 1000.0, "kN"),
        ]
        return CalcResult(
            "structural.lintel_canopy", "structural", "门窗过梁与悬挑雨篷",
            ["GB 50003", "GB 50010"],
            [f"mode=lintel，L0={L0:g}m，w={w_line:g}kN/m，P={Ppt:g}kN，b=1000mm/延米，h0={h0:g}mm；"
             "M=wL²/8+PL/4，V=wL/2+P/2，配筋按单筋矩形截面筛查。砌体荷载折减与支承长度正式须按 GB 50003 复核。"],
            dict(params),
            {"mode": mode, "M_kNm": M, "V_kN": V, "xi": xi, "xi_b": xi_b,
             "As_req_mm2_m": As_req, "As_min_mm2_m": As_min, "As_used_mm2_m": As_use, "h0_mm": h0},
            checks,
        )
    # canopy
    Lc = positive(params, "cantilever_length_m")
    w_line = positive(params, "line_load_kN_m")
    Wcan = non_negative(params, "weight_kN") if "weight_kN" in params else 0.0
    bw_ = positive(params, "canopy_width_m") if "canopy_width_m" in params else 1.0
    Mov = w_line * Lc * Lc / 2.0
    As_req = Mov * 1e6 / (0.9 * fy * h0 * bw_) * bw_
    rho_min = max(0.002, 0.26 * ft / fy)
    As_min = rho_min * bw_ * 1000.0 * h0
    As_use = Ast if Ast > 0 else As_req
    Mr = Wcan * 0.0 + (As_use * fy * (h0 - cover) / 1e6)
    K = Mr / Mov if Mov > 0 else 999.0
    checks = [
        check_ge("抗倾覆安全系数 Mr/Mov", K, 1.5, "-"),
        check_ge("根部受拉配筋(mm2)", As_use, As_min, "mm2"),
        check_le("悬挑长厚比 Lc/t", Lc * 1000.0 / t_, 12.0, "-"),
    ]
    return CalcResult(
        "structural.lintel_canopy", "structural", "门窗过梁与悬挑雨篷",
        ["GB 50003", "GB 50010"],
        [f"mode=canopy，悬挑 L={Lc:g}m，w={w_line:g}kN/m（整板宽 {bw_:g}m），根部 Mov=wL²/2；"
         "抗倾覆 Mr 按配筋对压区合力矩近似 As·fy·(h0-as) 筛查（as=cover），要求 Mr≥1.5Mov。压区混凝土与配筋构造、雨篷板面荷载正式复核。"],
        dict(params),
        {"mode": mode, "Mov_kNm": Mov, "Mr_kNm": Mr, "K_overturn": K,
         "As_req_mm2": As_req, "As_min_mm2": As_min, "As_used_mm2": As_use, "h0_mm": h0},
        checks,
    )


# ---------------------------------------------------------------- 12. 板式楼梯
def stair_slab(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "flight_horizontal_m", "rise_per_step_mm",
        "tread_mm", "slab_thickness_mm", "dead_load_kN_m2", "live_load_kN_m2",
        "support_condition",
    })
    conc = _concrete(params)
    fy_name = params.get("rebar_grade", "HRB400")
    if not isinstance(fy_name, str) or fy_name.strip() not in _REBAR:
        raise EngineeringCalcError("param_out_of_range", "rebar_grade 须为 HPB300/HRB400/HRB500", {"param": "rebar_grade"})
    fy = _REBAR[fy_name.strip()]
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    Lx_h = positive(params, "flight_horizontal_m")
    hr = positive(params, "rise_per_step_mm")
    tread = positive(params, "tread_mm")
    t_slab = positive(params, "slab_thickness_mm")
    g_step = non_negative(params, "dead_load_kN_m2") if "dead_load_kN_m2" in params else 0.0
    q_live = non_negative(params, "live_load_kN_m2") if "live_load_kN_m2" in params else 0.0
    if g_step <= 0 and q_live <= 0:
        raise EngineeringCalcError("param_out_of_range", "dead/live 至少一为正", {"param": "dead_load_kN_m2"})
    support = params.get("support_condition", "both_pinned")
    if not isinstance(support, str) or support.strip() not in ("both_pinned", "one_fixed_one_pinned", "both_fixed"):
        raise EngineeringCalcError("param_out_of_range", "support_condition 须为 both_pinned/one_fixed_one_pinned/both_fixed", {"param": "support_condition"})
    support = support.strip()
    coeff = {"both_pinned": 1.0 / 8.0, "one_fixed_one_pinned": 1.0 / 10.0, "both_fixed": 1.0 / 12.0}[support]

    gamma_c = 25.0
    slope_len_ratio = math.sqrt(hr * hr + tread * tread) / tread
    q_self = gamma_c * (t_slab / 1000.0) * slope_len_ratio
    steps_per_m = 1000.0 / tread
    q_step = gamma_c * (hr / 1000.0) * (tread / 1000.0) * 0.5 * steps_per_m if tread else 0.0
    q_horiz = q_self + q_step + g_step * 0.25 + q_live + 1.5
    M_mid = coeff * q_horiz * Lx_h * Lx_h
    As_req = M_mid * 1e6 / (0.9 * fy * (t_slab - 20.0))
    rho_min = max(0.002, 0.0015)
    rho = As_req / (t_slab * 1000.0)
    span_ratio = Lx_h * 1000.0 / t_slab
    checks = [
        check_ge("楼梯板配筋率(≥ρmin)", rho, rho_min, "-"),
        check_le("梯板跨厚比上限", span_ratio, 30.0, "-"),
        check_le("踏步高限值(mm)", hr, 175.0, "mm"),
    ]
    return CalcResult(
        "structural.stair_slab", "structural", "板式楼梯斜板",
        ["GB 50010"],
        [f"水平投影跨 {Lx_h:g}m，踏步高 {hr:g}mm 宽 {tread:g}mm，斜板 {t_slab:g}mm，支承 {support}（系数 {coeff:.4g}）；"
         "水平投影荷载含斜板自重折算（γc=25kN/m³）+踏步三角自重+面层活载筛查，M=c·q·L²。配筋按 M/(0.9fyh0) 近似，挠度正式须按刚度复核。"],
        dict(params),
        {"q_self_kN_m2": q_self, "q_step_kN_m2": q_step, "q_horiz_kN_m2": q_horiz,
         "M_mid_kNm_m": M_mid, "As_req_mm2_m": As_req, "rho": rho, "span_ratio": span_ratio},
        checks,
    )


# ---------------------------------------------------------------- 13. 高强螺栓群
def high_strength_bolt(params: dict) -> CalcResult:
    reject_unknown(params, {
        "bolt_diameter_mm", "bolt_grade", "friction_surfaces", "slip_coeff",
        "pretension_kN", "shear_per_bolt_kN", "tension_per_bolt_kN",
        "bolt_count", "plate_thickness_mm", "connection_type",
    })
    d = positive(params, "bolt_diameter_mm")
    grade_name = params.get("bolt_grade", "10.9")
    if not isinstance(grade_name, str) or grade_name.strip() not in ("8.8", "10.9"):
        raise EngineeringCalcError("param_out_of_range", "bolt_grade 须为 8.8/10.9", {"param": "bolt_grade"})
    grade_name = grade_name.strip()
    nf_raw = req_finite(params, "friction_surfaces") if "friction_surfaces" in params else 1.0
    if int(nf_raw) != nf_raw or nf_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "friction_surfaces 须为 ≥1 整数", {"param": "friction_surfaces"})
    nf = int(nf_raw)
    mu = ranged(params, "slip_coeff", 0.1, 0.6) if "slip_coeff" in params else 0.4
    P = _opt_positive(params, "pretension_kN", 155.0 if grade_name == "10.9" else 100.0)
    Vbolt = non_negative(params, "shear_per_bolt_kN") if "shear_per_bolt_kN" in params else 0.0
    Tbolt = non_negative(params, "tension_per_bolt_kN") if "tension_per_bolt_kN" in params else 0.0
    if Vbolt <= 0 and Tbolt <= 0:
        raise EngineeringCalcError("param_out_of_range", "shear/tension 至少一为正", {"param": "shear_per_bolt_kN"})
    n_raw = req_finite(params, "bolt_count") if "bolt_count" in params else 1.0
    if int(n_raw) != n_raw or n_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "bolt_count 须为 ≥1 整数", {"param": "bolt_count"})
    n = int(n_raw)
    tp = _opt_positive(params, "plate_thickness_mm", 12.0)
    ctype = params.get("connection_type", "friction")
    if not isinstance(ctype, str) or ctype.strip() not in ("friction", "bearing"):
        raise EngineeringCalcError("param_out_of_range", "connection_type 须为 friction/bearing", {"param": "connection_type"})
    ctype = ctype.strip()

    Ae = math.pi * d * d / 4.0
    As_bolt = Ae
    fu = 1040.0 if grade_name == "10.9" else 800.0
    fv_b = 0.58 * fu
    ft_b = 0.7 * fu
    d0 = d + 1.5
    fc_plate = 305.0  # Q355 板承压近似，正式按板材牌号取
    Nv_fric = 0.9 * 1.0 * nf * mu * P
    if ctype == "friction":
        Nv_cap = Nv_fric
        Nt_cap = 0.8 * P
        comb = (Vbolt / Nv_cap if Nv_cap else 999.0) + (Tbolt / Nt_cap if Nt_cap else 999.0)
        util_v = Vbolt / Nv_cap if Nv_cap else 999.0
        util_t = Tbolt / Nt_cap if Nt_cap else 999.0
    else:
        Nv_cap = min(Ae * fv_b / 1.25, d * tp * fc_plate / 1.25)
        Nt_cap = Ae * ft_b / 1.25
        util_v = Vbolt / Nv_cap if Nv_cap else 999.0
        util_t = Tbolt / Nt_cap if Nt_cap else 999.0
        comb = math.sqrt(util_v ** 2 + util_t ** 2)
    checks = [
        check_le("单栓抗剪利用率", Vbolt, Nv_cap, "kN"),
        check_le("单栓抗拉利用率", Tbolt, Nt_cap, "kN"),
        check_le("拉剪复合利用率", comb, 1.0, "-"),
        check_ge("螺栓总数(≥1校核)", float(n), 1.0, "-"),
    ]
    return CalcResult(
        "structural.high_strength_bolt", "structural", "高强度螺栓群连接",
        ["GB 50017-2017"],
        [f"M{d:g} {grade_name}级，摩擦面数 {nf}，μ={mu:g}，预拉力 P={P:g}kN；"
         "摩擦型 Nv=0.9·k·nf·μ·P（k=1.0）、Nt=0.8P，拉剪线性叠加；承压型取剪+承压小值、拉剪平方和。正式须按 GB 50017 第7章区分摩擦/承压型复核。"],
        dict(params),
        {"Nv_cap_kN": Nv_cap, "Nt_cap_kN": Nt_cap, "util_v": util_v, "util_t": util_t,
         "util_comb": comb, "connection_type": ctype, "bolt_count": n},
        checks,
    )


# ---------------------------------------------------------------- 14. 冷弯檩条
def steel_purlin(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "span_m", "spacing_m",
        "roof_angle_deg", "dead_load_kN_m2", "live_load_kN_m2", "sag_bar",
        "deflection_divisor",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "span_m")
    s = positive(params, "spacing_m")
    alpha_deg = ranged(params, "roof_angle_deg", 0.0, 60.0)
    gk = non_negative(params, "dead_load_kN_m2") if "dead_load_kN_m2" in params else 0.05
    qk = non_negative(params, "live_load_kN_m2") if "live_load_kN_m2" in params else 0.3
    if gk <= 0 and qk <= 0:
        raise EngineeringCalcError("param_out_of_range", "dead/live 至少一为正", {"param": "dead_load_kN_m2"})
    sag_raw = params.get("sag_bar", False)
    if not isinstance(sag_raw, bool):
        raise EngineeringCalcError("invalid_param", "sag_bar 须为 bool", {"param": "sag_bar"})
    sag = bool(sag_raw)
    div = _opt_positive(params, "deflection_divisor", 150.0)

    grade = _steel(grade_name.strip(), thick)
    f = float(grade["f_MPa"]); E = 206000.0
    try:
        sec = __import__("tenderblueprint.engineering.materials", fromlist=["get_section"]).get_section(spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("section_not_found", f"型钢规格查无此项: {spec}", {"spec": spec}) from exc
    Wx = (sec.get("Wx_cm3") or 0) * 1e3
    Wy = (sec.get("Wy_cm3") or 0) * 1e3
    Ix = (sec.get("Ix_cm4") or 0) * 1e4
    if Wx <= 0 or Ix <= 0:
        raise EngineeringCalcError("section_not_found", f"截面 {spec} 缺少 Wx/Ix，无法校核", {"spec": spec})

    q_vert = (gk + qk) * s
    a_rad = math.radians(alpha_deg)
    qx = q_vert * math.cos(a_rad)
    qy = q_vert * math.sin(a_rad)
    if sag:
        qy_eff = qy * 0.5
    else:
        qy_eff = qy
    Mx = qx * L * L / 8.0 * 1000.0
    My = qy_eff * L * L / 8.0 * 1000.0
    sig = Mx * 1000.0 / Wx + (My * 1000.0 / Wy if Wy > 0 else 0.0)
    defl = 5.0 * (qx) * (L * 1000.0) ** 4 / (384.0 * E * Ix)
    checks = [
        check_le("双向受弯正应力(MPa)", sig, f, "MPa"),
        check_le("垂直屋面挠度(mm)", defl, L * 1000.0 / div, "mm"),
        check_le("屋面坡角(°)", alpha_deg, 45.0, "°"),
    ]
    return CalcResult(
        "structural.steel_purlin", "structural", "冷弯型钢檩条双向受弯",
        ["GB 50018", "GB 50017"],
        [f"{spec} {grade_name.strip()} f={f:g}MPa，qx=q·cosα、qy=q·sinα 分解（α={alpha_deg:g}°，跨 {L:g}m 间距 {s:g}m）；"
         f"{'设拉条，qy 折减 0.5 筛查' if sag else '无拉条全量 qy 计入弱轴'}；σ=Mx/Wx+My/Wy，挠度按垂直分量限 L/{div:g}。冷弯薄壁正式须按 GB 50018 稳定性复核。"],
        dict(params),
        {"qx_kN_m": qx, "qy_kN_m": qy, "qy_eff_kN_m": qy_eff, "Mx_Nm": Mx, "My_Nm": My,
         "sigma_MPa": sig, "deflection_mm": defl, "Wx_mm3": Wx, "Wy_mm3": Wy},
        checks,
    )


__all__ = [
    "rebar_anchorage_lap",
    "rebar_substitution",
    "two_way_slab",
    "lintel_canopy",
    "stair_slab",
    "high_strength_bolt",
    "steel_purlin",
]
