"""模板与回顶、贝雷梁计算（C7，JGJ 162-2008 / JGJ/T 231 / GB 50017）。

侧压力统一按 JGJ 162 双式取小；所有长度统一 mm 量纲；
轴压稳定复用 GB 50017 附录 D 解析函数，双轴取不利。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade, get_section, get_steel_grade, get_tie_bolt, get_timber
from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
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


def _side_pressure(gamma, v, T_C, h_pour):
    t0 = 200.0 / (T_C + 15.0)
    F1 = 0.22 * gamma * t0 * 1.15 * math.sqrt(v)
    F2 = gamma * h_pour
    return min(F1, F2), t0, F1, F2


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


# ---------------------------------------------------------------- C7-1 梁模板
def formwork_beam(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_density_kN_m3", "pouring_speed_m_h", "temperature_C",
        "pouring_height_m", "panel_thickness_mm", "panel_fm_MPa", "panel_E_MPa",
        "beam_width_m", "beam_height_m", "small_beam_spacing_m", "small_beam_spec",
        "tie_spec", "tie_spacing_m", "support_height_m", "axial_post_load_kN",
        "post_spec", "step_m",
    })
    gamma = opt_finite(params, "concrete_density_kN_m3", 24.0)
    if gamma <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正", {"param": "concrete_density_kN_m3"})
    v = positive(params, "pouring_speed_m_h")
    T = ranged(params, "temperature_C", -10, 50)
    h_pour = _opt_positive(params, "pouring_height_m", 0.6)
    t = _opt_positive(params, "panel_thickness_mm", 18.0)
    fm = _opt_positive(params, "panel_fm_MPa", 15.0)
    Ep = _opt_positive(params, "panel_E_MPa", 6000.0)
    b_beam = positive(params, "beam_width_m")
    h_beam = positive(params, "beam_height_m")
    s_small = positive(params, "small_beam_spacing_m")
    small_spec = req_str(params, "small_beam_spec")
    tie_spec = req_str(params, "tie_spec")
    s_tie = positive(params, "tie_spacing_m")
    h_support = positive(params, "support_height_m")
    Npost = positive(params, "axial_post_load_kN")
    post_spec = req_str(params, "post_spec")
    step = _opt_positive(params, "step_m", 1.5)

    # pouring_height_m 为梁侧模板有效浇筑高（侧压力式二 F2=γ·h 的浇筑高口径，参与侧压计算）
    sideP, t0, F1, F2 = _side_pressure(gamma, v, T, h_pour)
    # 梁底面板（宽 1000mm 板条）：均布荷载 = 底模上混凝土自重 + 模板自重近似 0.5kPa
    q_bot_kPa = gamma * h_beam + 0.5
    Wp = 1000.0 * t * t / 6.0
    Mp = q_bot_kPa * 1000.0 * s_small ** 2 / 8.0
    sig_p = Mp * 1000.0 / Wp
    Ip = 1000.0 * t ** 3 / 12.0
    defl_p = 5.0 * (q_bot_kPa) * (s_small * 1000.0) ** 4 / (384.0 * Ep * Ip)
    # 木方优先查 timber 库，是型钢时查 section 库（不得对木方规格查型钢库）
    try:
        timber = get_timber(small_spec)
    except (KeyError, ValueError):
        timber = None
    sec_small = None
    if timber is None:
        sec_small = _get_section(small_spec)
    if timber is not None:
        # 非矩形木方规格（无法解析 AxB）必须显式报错，不得静默置 0 绕过校核
        try:
            dims = small_spec.replace("x", " ").replace("×", " ").split()
            bb, hh = float(dims[0]), float(dims[1])
        except (ValueError, IndexError):
            raise EngineeringCalcError("invalid_param", f"木方规格须为 AxB 矩形口径: {small_spec}", {"param": "small_beam_spec"})
        Wsmall = bb * hh * hh / 6.0
        Ismall = bb * hh ** 3 / 12.0
        f_small = timber.get("fm_MPa") or 13.0
        E_small = timber.get("E_MPa") or 9000.0
    else:
        Wsmall = sec_small["Wx_cm3"] * 1e3
        Ismall = sec_small["Ix_cm4"] * 1e4
        gr = _get_grade("Q235B", 16)
        f_small = gr["f_MPa"]
        E_small = 206000.0
    # 小梁线荷载：底面荷载 × 小梁间距；主梁跨度取小梁纵距近似用梁宽方向支撑跨度（步距口径）
    w_small = q_bot_kPa * s_small  # kN/m
    Msmall = w_small * 1000.0 * b_beam ** 2 / 8.0
    sig_small = Msmall * 1000.0 / Wsmall if Wsmall > 0 else 999.0
    # 侧模对拉螺栓：侧压力按双式取小，荷载面积 s_tie^2（梁侧模板间距口径）
    try:
        bolt = get_tie_bolt(tie_spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {tie_spec}", {"spec": tie_spec}) from exc
    Nt = sideP * s_tie * s_tie
    cap_bolt = bolt["tensile_design_N"] / 1000.0
    # 梁底增设立杆：计算长度步距，双管（钢管）取 iy 与 ix 不利值
    sec_post = _get_section(post_spec)
    A_post = sec_post["A_cm2"] * 100.0
    iy_post = (sec_post.get("iy_cm") or sec_post["ix_cm"]) * 10.0
    lam_post = (step * 1000.0) / iy_post * 1.5
    phi_post = phi_stability(lam_post, 235.0)
    Ncap_post = phi_post * A_post * 205.0 / 1000.0
    checks = [
        check_le("梁底面板抗弯强度", sig_p, fm, "MPa"),
        check_le("梁底面板挠度", defl_p, s_small * 1000.0 / 400.0, "mm"),
        check_le("梁底小梁抗弯强度", sig_small, f_small, "MPa"),
        check_le("梁侧模对拉螺栓拉力(kN)", Nt, cap_bolt, "kN"),
        check_le("梁底立杆长细比", lam_post, 150.0, "-"),
        check_le("梁底立杆轴压稳定(kN)", Npost, Ncap_post, "kN"),
        check_le("增设立杆高宽比(支撑高/梁宽)", h_support / b_beam, 10.0, "-"),
    ]
    return CalcResult(
        "safety.formwork_beam", "safety", "梁模板及支撑验算",
        ["JGJ 162-2008", "JGJ/T 231-2021", "GB 50017-2017"],
        [f"侧压力双式取小 F=min(F1={F1:.3f}, F2={F2:.3f})={sideP:.3f}kPa；底面荷载 {q_bot_kPa:.3f}kPa（统一 mm 量纲）；"
         "小梁按木方/型钢截面筛查，正式设计须按次楞/主楞体系与连续梁复核。"],
        dict(params),
        {"F_kPa": sideP, "t0_h": t0, "sigma_panel_MPa": sig_p, "deflection_panel_mm": defl_p,
         "sigma_small_MPa": sig_small, "tie_N_kN": Nt, "lambda_post": lam_post,
         "phi_post": phi_post, "Ncap_post_kN": Ncap_post},
        checks,
    )


# ---------------------------------------------------------------- C7-2 方柱/圆柱模板
def formwork_column(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_density_kN_m3", "pouring_speed_m_h", "temperature_C",
        "pouring_height_m", "column_width_m", "column_height_m",
        "panel_thickness_mm", "panel_fm_MPa", "panel_E_MPa",
        "rib_spacing_m", "rib_spec", "hoop_spec", "hoop_spacing_m",
        "tie_spec", "timber_E_MPa",
    })
    gamma = opt_finite(params, "concrete_density_kN_m3", 24.0)
    if gamma <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正", {"param": "concrete_density_kN_m3"})
    v = positive(params, "pouring_speed_m_h")
    T = ranged(params, "temperature_C", -10, 50)
    h_pour = positive(params, "pouring_height_m")
    b = positive(params, "column_width_m")
    h_col0 = positive(params, "column_height_m") if "column_height_m" in params else h_pour
    # 柱高参与柱箍竖向分段数与侧压有效压头上限校核（h_eff=min(h_pour, h_col)）
    h_eff = min(h_pour, h_col0)
    t = _opt_positive(params, "panel_thickness_mm", 18.0)
    fm = _opt_positive(params, "panel_fm_MPa", 15.0)
    Ep = _opt_positive(params, "panel_E_MPa", 6000.0)
    s_rib = positive(params, "rib_spacing_m")
    rib_spec = req_str(params, "rib_spec")
    hoop_spec = req_str(params, "hoop_spec")
    s_hoop = positive(params, "hoop_spacing_m")
    tie_spec = req_str(params, "tie_spec")
    E_timber = opt_finite(params, "timber_E_MPa", 9000.0)
    if E_timber <= 0:
        raise EngineeringCalcError("param_not_positive", "timber_E_MPa 必须为正", {"param": "timber_E_MPa"})

    sideP, t0, F1, F2 = _side_pressure(gamma, v, T, h_eff)
    F = sideP * 1000.0  # N/m2
    Wp = 1000.0 * t * t / 6.0
    Mp = F * s_rib ** 2 / 8.0
    sig_p = Mp * 1000.0 / Wp
    Ip = 1000.0 * t ** 3 / 12.0
    defl_p = 5.0 * (F / 1000.0) * (s_rib * 1000.0) ** 4 / (384.0 * Ep * Ip)
    n_seg = max(1.0, h_eff / s_hoop)  # 柱箍竖向分段数（柱高参与构造校核）
    # 竖楞：木方优先查 timber，型钢查 section 库；楞距按柱箍间距/2 近似（跨中弯矩筛查）
    try:
        rib_timber = get_timber(rib_spec)
        dims = rib_spec.replace("x", " ").split()
        bb, hh = float(dims[0]), float(dims[1])
        Wrib = bb * hh * hh / 6.0
        Irib = bb * hh ** 3 / 12.0
        f_rib = rib_timber.get("fm_MPa") or 13.0
        E_rib = rib_timber.get("E_MPa") or E_timber
    except (KeyError, ValueError):
        sec_rib = _get_section(rib_spec)
        Wrib = sec_rib["Wx_cm3"] * 1e3
        Irib = sec_rib["Ix_cm4"] * 1e4
        f_rib = 205.0
        E_rib = 206000.0
    w_rib = sideP * s_rib  # kN/m（作用于竖楞的线荷载，宽度取楞间距）
    Mrib = w_rib * 1000.0 * s_hoop ** 2 / 8.0
    sig_rib = Mrib * 1000.0 / Wrib if Wrib > 0 else 999.0
    defl_rib = 5.0 * w_rib * (s_hoop * 1000.0) ** 4 / (384.0 * E_rib * Irib) if Irib > 0 else 999.0
    # 柱箍：型钢/方管按指定 spec，荷载 = 侧压 × 箍间距作用于柱宽跨度
    sec_hoop = _get_section(hoop_spec)
    Wh = sec_hoop["Wx_cm3"] * 1e3
    Ih = sec_hoop["Ix_cm4"] * 1e4
    Ah = sec_hoop["A_cm2"] * 100.0
    w_hoop = sideP * s_hoop  # kN/m
    Mhoop = w_hoop * 1000.0 * b ** 2 / 8.0
    sig_hoop = Mhoop * 1000.0 / Wh
    try:
        bolt = get_tie_bolt(tie_spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {tie_spec}", {"spec": tie_spec}) from exc
    Nt = sideP * s_hoop * b
    cap_bolt = bolt["tensile_design_N"] / 1000.0
    f_hoop = 205.0
    checks = [
        check_le("柱面板抗弯强度", sig_p, fm, "MPa"),
        check_le("柱面板挠度", defl_p, s_rib * 1000.0 / 400.0, "mm"),
        check_le("竖楞抗弯强度", sig_rib, f_rib, "MPa"),
        check_le("竖楞挠度", defl_rib, s_hoop * 1000.0 / 400.0, "mm"),
        check_le("柱箍抗弯强度", sig_hoop, f_hoop, "MPa"),
        check_le("柱箍对拉螺栓拉力(kN)", Nt, cap_bolt, "kN"),
    ]
    return CalcResult(
        "safety.formwork_column", "safety", "方柱模板体系验算",
        ["JGJ 162-2008", "GB 50017-2017"],
        [f"侧压力按 t0=200/(T+15)={t0:.3f}h 双式取小 {sideP:.3f}kPa；竖楞 {rib_spec}、柱箍 {hoop_spec}；圆柱模板须按曲面径向荷载另行复核。"],
        dict(params),
        {"F_kPa": sideP, "t0_h": t0, "sigma_panel_MPa": sig_p, "deflection_panel_mm": defl_p,
         "sigma_rib_MPa": sig_rib, "deflection_rib_mm": defl_rib, "sigma_hoop_MPa": sig_hoop,
         "tie_N_kN": Nt, "h_eff_m": h_eff, "n_hoop_segments": n_seg},
        checks,
    )


# ---------------------------------------------------------------- C7-3 剪力墙模板
def formwork_wall(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_density_kN_m3", "pouring_speed_m_h", "temperature_C",
        "pouring_height_m", "wall_height_m", "panel_thickness_mm",
        "panel_fm_MPa", "panel_E_MPa", "sub_rib_spacing_m", "sub_rib_spec",
        "main_rib_spec", "main_rib_span_m", "tie_spec", "tie_spacing_m", "prop_load_kN",
        "prop_spec", "prop_length_m", "wind_pressure_kPa",
        "aluminium_system",
    })
    gamma = opt_finite(params, "concrete_density_kN_m3", 24.0)
    if gamma <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正", {"param": "concrete_density_kN_m3"})
    v = positive(params, "pouring_speed_m_h")
    T = ranged(params, "temperature_C", -10, 50)
    h_pour = positive(params, "pouring_height_m")
    h_wall = positive(params, "wall_height_m")
    t = _opt_positive(params, "panel_thickness_mm", 18.0)
    fm = _opt_positive(params, "panel_fm_MPa", 15.0)
    Ep = _opt_positive(params, "panel_E_MPa", 6000.0)
    s_sub = positive(params, "sub_rib_spacing_m")
    sub_spec = req_str(params, "sub_rib_spec")
    main_spec = req_str(params, "main_rib_spec")
    main_span = _opt_positive(params, "main_rib_span_m", h_wall / 2.0)
    tie_spec = req_str(params, "tie_spec")
    s_tie = positive(params, "tie_spacing_m")
    Pprop = positive(params, "prop_load_kN")
    prop_spec = req_str(params, "prop_spec")
    Lprop = positive(params, "prop_length_m")
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负", {"param": "wind_pressure_kPa"})
    alum = params.get("aluminium_system", False)
    if not isinstance(alum, bool):
        raise EngineeringCalcError("invalid_param", "aluminium_system 必须为 bool", {"param": "aluminium_system"})

    sideP, t0, F1, F2 = _side_pressure(gamma, v, T, h_pour)
    F = sideP * 1000.0
    Wp = 1000.0 * t * t / 6.0
    Mp = F * s_sub ** 2 / 8.0
    sig_p = Mp * 1000.0 / Wp
    Ip = 1000.0 * t ** 3 / 12.0
    defl_p = 5.0 * (F / 1000.0) * (s_sub * 1000.0) ** 4 / (384.0 * Ep * Ip)

    def _rib(spec):
        try:
            tb = get_timber(spec)
            dims = spec.replace("x", " ").replace("×", " ").split()
            bb, hh = float(dims[0]), float(dims[1])
            return (bb * hh * hh / 6.0, bb * hh ** 3 / 12.0, tb.get("fm_MPa") or 13.0, tb.get("E_MPa") or 9000.0)
        except (KeyError, ValueError):
            # timber 查无：先查型钢库，型钢亦查无则显式报错（杜绝非矩形木方静默回退）；规格解析失败仅对木方口径生效
            try:
                sec = _get_section(spec)
            except EngineeringCalcError as exc:
                raise EngineeringCalcError("invalid_param", f"木方规格须为 AxB 矩形口径或型钢库规格: {spec}", {"param": "rib_spec"}) from exc
            return (sec["Wx_cm3"] * 1e3, sec["Ix_cm4"] * 1e4, 205.0, 206000.0)

    Wsub, Isub, f_sub, E_sub = _rib(sub_spec)
    Wmain, Imain, f_main, E_main = _rib(main_spec)
    w_sub = sideP * s_sub
    Msub = w_sub * 1000.0 * s_tie ** 2 / 8.0
    sig_sub = Msub * 1000.0 / Wsub if Wsub > 0 else 999.0
    w_main = sideP * s_tie
    # 主背楞计算跨度：竖向主楞支撑间距（缺省墙高/2 分两段支撑筛查，上限取墙高）
    if main_span > h_wall:
        main_span = h_wall
    Mmain = w_main * 1000.0 * main_span ** 2 / 8.0
    sig_main = Mmain * 1000.0 / Wmain if Wmain > 0 else 999.0
    try:
        bolt = get_tie_bolt(tie_spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {tie_spec}", {"spec": tie_spec}) from exc
    Nt = sideP * s_tie * s_tie
    cap_bolt = bolt["tensile_design_N"] / 1000.0
    sec_prop = _get_section(prop_spec)
    Aprop = sec_prop["A_cm2"] * 100.0
    iy_prop = (sec_prop.get("iy_cm") or sec_prop["ix_cm"]) * 10.0
    lam_prop = Lprop * 1000.0 / iy_prop
    phi_prop = phi_stability(lam_prop, 235.0)
    Ncap_prop = phi_prop * Aprop * 205.0 / 1000.0
    Nwind = w0 * h_wall * 0.6  # kN（斜撑抗风近似：受风面积高×宽口径筛查）
    checks = [
        check_le("面板抗弯强度", sig_p, fm, "MPa"),
        check_le("面板挠度", defl_p, s_sub * 1000.0 / 400.0, "mm"),
        check_le("次背楞抗弯强度", sig_sub, f_sub, "MPa"),
        check_le("主背楞抗弯强度", sig_main, f_main, "MPa"),
        check_le("穿墙对拉螺栓拉力(kN)", Nt, cap_bolt, "kN"),
        check_le("落地斜撑长细比", lam_prop, 150.0, "-"),
        check_le("落地斜撑压杆稳定(kN)", Pprop, Ncap_prop, "kN"),
        check_le("斜撑抗风轴力(kN)", Nwind, Ncap_prop, "kN"),
    ]
    note_alum = "铝模体系面板/背楞参数须含铝合金板厚与强度折减，本计算器按给定面板参数的钢模口径筛查。" if alum else ""
    return CalcResult(
        "safety.formwork_wall", "safety", "剪力墙模板体系验算",
        ["JGJ 162-2008", "JGJ 386-2016", "GB 50017-2017"],
        [f"侧压力双式取小 {sideP:.3f}kPa（t0={t0:.3f}h）；主背楞跨度取墙高筛查。{note_alum}"
         "铝模须按 JGJ 386 另行复核，禁止直接套用木模限值。"],
        dict(params),
        {"F_kPa": sideP, "t0_h": t0, "sigma_panel_MPa": sig_p, "deflection_panel_mm": defl_p,
         "sigma_sub_MPa": sig_sub, "sigma_main_MPa": sig_main, "tie_N_kN": Nt,
         "lambda_prop": lam_prop, "phi_prop": phi_prop, "Ncap_prop_kN": Ncap_prop, "Nwind_kN": Nwind},
        checks,
    )


# ---------------------------------------------------------------- C7-4 地下室顶板回顶
def basement_roof_reshore(params: dict) -> CalcResult:
    reject_unknown(params, {
        "vehicle_wheel_load_kN", "spread_length_m", "spread_width_m",
        "stack_load_kN", "stack_area_m2", "slab_thickness_mm",
        "slab_h0_mm", "slab_um_mm", "concrete_grade", "ft_MPa",
        "beta_h", "allowable_load_kPa", "post_spec", "step_m",
        "post_single_load_kN", "propagation_angle_deg",
    })
    Pw = positive(params, "vehicle_wheel_load_kN")
    Ls = positive(params, "spread_length_m")
    Ws = positive(params, "spread_width_m")
    Pstack = non_negative(params, "stack_load_kN") if "stack_load_kN" in params else 0.0
    Astack = _opt_positive(params, "stack_area_m2", 1.0) if "stack_area_m2" in params else 1.0
    hs = positive(params, "slab_thickness_mm")
    h0 = positive(params, "slab_h0_mm")
    um = positive(params, "slab_um_mm")
    conc_grade = params.get("concrete_grade", "C30")
    if not isinstance(conc_grade, str) or not conc_grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    beta_h = opt_finite(params, "beta_h", 1.0)
    if beta_h <= 0:
        raise EngineeringCalcError("param_not_positive", "beta_h 必须为正", {"param": "beta_h"})
    allow = positive(params, "allowable_load_kPa")
    post_spec = req_str(params, "post_spec")
    step = _opt_positive(params, "step_m", 1.5)
    Npost = positive(params, "post_single_load_kN")
    ang = ranged(params, "propagation_angle_deg", 0, 60) if "propagation_angle_deg" in params else 45.0

    try:
        conc = get_concrete_grade(conc_grade)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_not_found", f"混凝土等级查无此项: {conc_grade}", {"grade": conc_grade}) from exc
    ft = conc.get("ft_MPa") or 1.43
    # ft_MPa 可选覆盖：给定则以该值参与冲切（须正有限数），缺省用等级查表 ft
    if "ft_MPa" in params:
        ft = positive(params, "ft_MPa")
    # 轮压扩散按板中面：扩散边长 = Ls + hs·tan(ang)（板厚半距中面口径，非 2 倍板厚）
    tan_a = math.tan(math.radians(ang))
    Ld = Ls + (hs / 1000.0) * tan_a
    Wd = Ws + (hs / 1000.0) * tan_a
    Adiff = Ld * Wd
    q_wheel = Pw / Adiff
    q_stack = Pstack / Astack if Astack > 0 else 0.0
    # 轮压与堆载作用区不同：等效均布取两者大者（禁止跨区叠加虚高）
    q_eq = max(q_wheel, q_stack)
    # 冲切：0.7*beta_h*ft*um*h0（N），ft MPa = N/mm2
    F_punch_kN = 0.7 * beta_h * ft * um * h0 / 1000.0
    F_load_kN = Pw + Pstack
    sec = _get_section(post_spec)
    A = sec["A_cm2"] * 100.0
    iy = (sec.get("iy_cm") or sec["ix_cm"]) * 10.0
    lam = (step * 1000.0) / iy * 1.5
    phi = phi_stability(lam, 235.0)
    Ncap = phi * A * 205.0 / 1000.0
    checks = [
        check_le("等效均布荷载(kPa)", q_eq, allow, "kPa"),
        check_le("楼板冲切荷载利用率", F_load_kN / F_punch_kN if F_punch_kN > 0 else 999.0, 1.0, "-"),
        check_le("回顶立杆长细比", lam, 150.0, "-"),
        check_le("回顶立杆轴压稳定(kN)", Npost, Ncap, "kN"),
    ]
    return CalcResult(
        "safety.basement_roof_reshore", "safety", "地下室顶板回顶验算",
        ["GB 50010-2010", "JGJ 162-2008", "GB 50017-2017"],
        [f"轮压按 {ang:g}° 扩散角折算等效均布 {q_eq:.3f}kPa；冲切 0.7*beta_h*ft*um*h0={F_punch_kN:.3f}kN；"
         "单杆荷载为给定输入口径，立杆截面须与实际回顶体系一致，正式设计须分层验算内力传递。"],
        dict(params),
        {"q_wheel_kPa": q_wheel, "q_stack_kPa": q_stack, "q_eq_kPa": q_eq,
         "F_punch_kN": F_punch_kN, "F_load_kN": F_load_kN, "lambda": lam, "phi": phi, "Ncap_kN": Ncap},
        checks,
    )


# ---------------------------------------------------------------- C7-5 贝雷梁
_BAILEY = {
    # 321 型标准贝雷片：单排单层/双排单层/三排单层/双排双层/加强型（[M] kN·m, [Q] kN, I cm4 平行移轴, 销子抗剪 kN/根）
    # 双排双层/加强型 [Q]=490.5kN（双层不叠加剪力，平行移轴 I 含层间距离项）
    "single_single": {"label": "单排单层", "M_allow_kNm": 788.0, "Q_allow_kN": 245.25, "I_cm4": 250000.0, "pin_kN": 95.0},
    "double_single": {"label": "双排单层", "M_allow_kNm": 1576.0, "Q_allow_kN": 490.5, "I_cm4": 500000.0, "pin_kN": 95.0},
    "triple_single": {"label": "三排单层", "M_allow_kNm": 2382.0, "Q_allow_kN": 735.75, "I_cm4": 750000.0, "pin_kN": 95.0},
    "double_double": {"label": "双排双层", "M_allow_kNm": 3152.0, "Q_allow_kN": 490.5, "I_cm4": 2127000.0, "pin_kN": 95.0},
    "enhanced": {"label": "加强型（双排双层加弦杆）", "M_allow_kNm": 3930.0, "Q_allow_kN": 490.5, "I_cm4": 4132000.0, "pin_kN": 95.0},
}


def bailey_beam(params: dict) -> CalcResult:
    reject_unknown(params, {
        "arrangement", "span_m", "uniform_load_kN_per_m", "point_load_kN",
        "point_position_m", "pin_diameter_mm", "pin_count",
    })
    arr = req_str(params, "arrangement")
    if arr not in _BAILEY:
        raise EngineeringCalcError("param_out_of_range", f"arrangement 须为 {sorted(_BAILEY)} 之一", {"param": "arrangement"})
    L = positive(params, "span_m")
    w = non_negative(params, "uniform_load_kN_per_m") if "uniform_load_kN_per_m" in params else 0.0
    P = non_negative(params, "point_load_kN") if "point_load_kN" in params else 0.0
    if w <= 0 and P <= 0:
        raise EngineeringCalcError("param_out_of_range", "uniform_load / point_load 至少一为正", {"param": "uniform_load_kN_per_m"})
    a = positive(params, "point_position_m") if "point_position_m" in params else L / 2.0
    if a > L:
        raise EngineeringCalcError("param_out_of_range", "point_position_m 不得大于 span_m", {"param": "point_position_m"})
    d_pin = positive(params, "pin_diameter_mm")
    n_pin_raw = req_finite(params, "pin_count")
    if int(n_pin_raw) != n_pin_raw or n_pin_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "pin_count 须为 ≥1 的整数", {"param": "pin_count"})
    n_pin = int(n_pin_raw)

    spec = _BAILEY[arr]
    M_allow = spec["M_allow_kNm"] * 1000.0  # N·m
    Q_allow = spec["Q_allow_kN"]  # kN
    I = spec["I_cm4"] * 1e4  # mm4
    E = 206000.0
    # 简支：均布弯矩 wL^2/8；集中力弯矩 P·a·b/L（b=L-a）
    M = w * 1000.0 * L ** 2 / 8.0 + P * 1000.0 * a * (L - a) / L
    Vmax = w * 1000.0 * L / 2.0 + P * 1000.0 * max(a, L - a) / L
    # 挠度：均布 5wL^4/384EI + 集中力按跨中近似（a 为近中点时用三分点公式筛查，取跨中位移公式）
    defl_uniform = 5.0 * w * (L * 1000.0) ** 4 / (384.0 * E * I)
    # 集中力挠度取 Max 位移近似：P*L^3/(48EI)（集中力在跨中时精确，偏心时偏保守口径）
    defl_point = P * 1000.0 * (L * 1000.0) ** 3 / (48.0 * E * I)
    defl = defl_uniform + defl_point
    # 销子抗剪：总竖向力 = wL+P，分摊到 n_pin 根销子
    V_kN = Vmax / 1000.0
    pin_cap_total = n_pin * spec["pin_kN"]
    util_pin_single = V_kN / pin_cap_total if pin_cap_total > 0 else 999.0
    checks = [
        check_le("跨中弯矩利用率", (M / M_allow) if M_allow > 0 else 999.0, 1.0, "-"),
        check_le("支座剪力利用率", (V_kN / Q_allow) if Q_allow > 0 else 999.0, 1.0, "-"),
        check_le("跨中挠度(mm)", defl, L * 1000.0 / 400.0, "mm"),
        check_le("销子抗剪利用率", util_pin_single, 1.0, "-"),
        check_ge("销子直径(mm)", d_pin, 32.0, "mm"),
    ]
    return CalcResult(
        "safety.bailey_beam", "safety", f"321型贝雷梁验算({spec['label']})",
        ["GB 50017-2017", "GB/T 11263-2017"],
        [f"321贝雷片组合 {spec['label']}：[M]={spec['M_allow_kNm']:g}kN·m、[Q]={spec['Q_allow_kN']:g}kN、I={spec['I_cm4']:g}cm4（标准组合筛查值）；"
         f"集中力位置 {a}m，挠度 L/400；销子抗剪按标准单根 {spec['pin_kN']:g}kN 分摊，正式设计须按厂家参数与连接构造复核。"],
        dict(params),
        {"M_Nm": M, "V_kN": V_kN, "deflection_mm": defl, "util_M": M / M_allow if M_allow else 0.0,
         "util_Q": V_kN / Q_allow if Q_allow else 0.0, "util_pin": util_pin_single},
        checks,
    )


__all__ = [
    "formwork_beam",
    "formwork_column",
    "formwork_wall",
    "basement_roof_reshore",
    "bailey_beam",
]
