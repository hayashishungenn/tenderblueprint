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
    req_int,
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


def _get_timber(spec):
    """木方/胶合板查询：兼容 50×100 / 50x100 / 50X100；未知返回 None 由调用方转型钢或报错。"""
    if not isinstance(spec, str) or not spec.strip():
        return None
    cands = [spec, spec.replace("×", "x").replace("X", "x")]
    for c in cands:
        try:
            return get_timber(c)
        except (KeyError, ValueError):
            continue
    return None


def _timber_dims(spec):
    if not isinstance(spec, str):
        raise ValueError("not AxB")
    text = spec.strip().replace("×", "x").replace("X", "x")
    dims = text.replace("x", " ").split()
    if len(dims) != 2 or any(not d.replace(".", "", 1).isdigit() for d in dims):
        raise ValueError("not AxB")
    bb, hh = float(dims[0]), float(dims[1])
    if not (math.isfinite(bb) and math.isfinite(hh)) or bb <= 0 or hh <= 0:
        raise ValueError("non-positive dims")
    return bb, hh


def _timber_prop(timber: dict, key: str, spec: str) -> float:
    v = timber.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise EngineeringCalcError("timber_not_found", f"木方/板材 {spec} 缺少有效 {key}: {v!r}", {"spec": spec})
    return float(v)


def _section_props(sec: dict, spec: str, need_iy: bool = True) -> dict:
    out = {}
    for key in ("A_cm2", "Ix_cm4", "Wx_cm3", "ix_cm"):
        out[key] = _section_prop(sec, key, spec)
    if need_iy:
        out["iy_cm"] = _section_prop(sec, "iy_cm", spec)
    if "h_mm" in sec or "tw_mm" in sec:
        out["h_mm"] = _section_prop(sec, "h_mm", spec)
        out["tw_mm"] = _section_prop(sec, "tw_mm", spec)
    return out


def _section_prop(sec: dict, key: str, spec: str) -> float:
    v = sec.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise EngineeringCalcError("section_not_found", f"截面 {spec} 属性 {key} 缺失/非正/非有限: {v!r}", {"spec": spec, "prop": key})
    return float(v)


def _bolt_cap(bolt: dict, spec: str) -> float:
    v = bolt.get("tensile_design_N")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓 {spec} 缺少有效抗拉设计值 tensile_design_N: {v!r}", {"spec": spec})
    return float(v)


def _get_bolt(spec):
    try:
        return get_tie_bolt(spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {spec}", {"spec": spec}) from exc


def _get_concrete(grade):
    if not isinstance(grade, str) or not grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    try:
        rec = get_concrete_grade(grade.strip())
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_not_found", f"混凝土等级查无此项: {grade}", {"grade": grade}) from exc
    for key in ("fc_MPa", "ft_MPa"):
        v = rec.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
            raise EngineeringCalcError("concrete_not_found", f"混凝土等级 {grade} 缺少有效 {key}: {v!r}", {"grade": grade})
    return rec


def _ratio_or_fail(num: float, den: float, what: str) -> float:
    if not (math.isfinite(float(num)) and math.isfinite(float(den))) or den <= 0:
        raise EngineeringCalcError("non_positive_capacity", f"{what} 非正或非有限，无法计算利用率/应力比（fail-closed，不用999占位）")
    return num / den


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
    timber = _get_timber(small_spec)
    sec_small = None
    if timber is None:
        if isinstance(small_spec, str) and ("x" in small_spec.replace("×", "x").replace("X", "x").lower()):
            try:
                _timber_dims(small_spec)
                raise EngineeringCalcError("timber_not_found", f"木方规格未收录: {small_spec}", {"param": "small_beam_spec"})
            except ValueError:
                pass
        sec_small = _get_section(small_spec)
    if timber is not None:
        # 非矩形木方规格（无法解析 AxB）必须显式报错，不得静默置 0 绕过校核
        try:
            bb, hh = _timber_dims(small_spec)
        except ValueError:
            raise EngineeringCalcError("invalid_param", f"木方规格须为 AxB 矩形口径: {small_spec}", {"param": "small_beam_spec"})
        Wsmall = bb * hh * hh / 6.0
        Ismall = bb * hh ** 3 / 12.0
        f_small = _timber_prop(timber, "fm_MPa", small_spec)
        E_small = _timber_prop(timber, "E_MPa", small_spec)
    else:
        props = _section_props(sec_small, small_spec, need_iy=False)
        Wsmall = props["Wx_cm3"] * 1e3
        Ismall = props["Ix_cm4"] * 1e4
        gr = _get_grade("Q235B", 16)
        f_small = gr["f_MPa"]
        E_small = 206000.0
    # 小梁线荷载：底面荷载 × 小梁间距；主梁跨度取小梁纵距近似用梁宽方向支撑跨度（步距口径）
    w_small = q_bot_kPa * s_small  # kN/m
    Msmall = w_small * 1000.0 * b_beam ** 2 / 8.0
    sig_small = _ratio_or_fail(Msmall * 1000.0, Wsmall, "小梁截面模量 Wsmall")
    # 侧模对拉螺栓：侧压力按双式取小，荷载面积 s_tie^2（梁侧模板间距口径）
    bolt = _get_bolt(tie_spec)
    Nt = sideP * s_tie * s_tie
    cap_bolt = _bolt_cap(bolt, tie_spec) / 1000.0
    # 梁底增设立杆：计算长度步距，双轴取 iy 与 ix 不利值
    sec_post = _get_section(post_spec)
    pp = _section_props(sec_post, post_spec, need_iy=True)
    A_post = pp["A_cm2"] * 100.0
    iy_post = min(pp["ix_cm"], pp["iy_cm"]) * 10.0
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

    sideP, t0, F1, F2 = _side_pressure(gamma, v, T, h_eff)
    F = sideP * 1000.0  # N/m2
    Wp = 1000.0 * t * t / 6.0
    Mp = F * s_rib ** 2 / 8.0
    sig_p = Mp * 1000.0 / Wp
    Ip = 1000.0 * t ** 3 / 12.0
    defl_p = 5.0 * (F / 1000.0) * (s_rib * 1000.0) ** 4 / (384.0 * Ep * Ip)
    n_seg = max(1.0, h_eff / s_hoop)  # 柱箍竖向分段数（柱高参与构造校核）
    # 竖楞：木方优先查 timber（支持 50×100/50x100），型钢查 section 库；格式错/库外显式报错
    rib_timber = _get_timber(rib_spec)
    if rib_timber is not None:
        try:
            bb, hh = _timber_dims(rib_spec)
        except ValueError:
            raise EngineeringCalcError("invalid_param", f"木方规格须为 AxB 矩形口径: {rib_spec}", {"param": "rib_spec"})
        Wrib = bb * hh * hh / 6.0
        Irib = bb * hh ** 3 / 12.0
        f_rib = _timber_prop(rib_timber, "fm_MPa", rib_spec)
        E_rib = positive(params, "timber_E_MPa") if "timber_E_MPa" in params else _timber_prop(rib_timber, "E_MPa", rib_spec)
    else:
        if "timber_E_MPa" in params:
            raise EngineeringCalcError("param_conflict", "非木竖楞不适用 timber_E_MPa", {"param": "timber_E_MPa"})
        if isinstance(rib_spec, str) and ("x" in rib_spec.replace("×", "x").replace("X", "x").lower()):
            try:
                _timber_dims(rib_spec)
                raise EngineeringCalcError("timber_not_found", f"木方规格未收录: {rib_spec}", {"param": "rib_spec"})
            except ValueError:
                pass
        sec_rib = _get_section(rib_spec)
        pr = _section_props(sec_rib, rib_spec, need_iy=False)
        Wrib = pr["Wx_cm3"] * 1e3
        Irib = pr["Ix_cm4"] * 1e4
        f_rib = 205.0
        E_rib = 206000.0
    w_rib = sideP * s_rib  # kN/m（作用于竖楞的线荷载，宽度取楞间距）
    Mrib = w_rib * 1000.0 * s_hoop ** 2 / 8.0
    sig_rib = _ratio_or_fail(Mrib * 1000.0, Wrib, "竖楞截面模量 Wrib")
    defl_rib = _ratio_or_fail(5.0 * w_rib * (s_hoop * 1000.0) ** 4, 384.0 * E_rib * Irib, "竖楞刚度 EI")
    # 柱箍：型钢/方管按指定 spec，荷载 = 侧压 × 箍间距作用于柱宽跨度
    sec_hoop = _get_section(hoop_spec)
    ph = _section_props(sec_hoop, hoop_spec, need_iy=False)
    Wh = ph["Wx_cm3"] * 1e3
    Ih = ph["Ix_cm4"] * 1e4
    Ah = ph["A_cm2"] * 100.0
    w_hoop = sideP * s_hoop  # kN/m
    Mhoop = w_hoop * 1000.0 * b ** 2 / 8.0
    sig_hoop = _ratio_or_fail(Mhoop * 1000.0, Wh, "柱箍截面模量 Wh")
    bolt = _get_bolt(tie_spec)
    Nt = sideP * s_hoop * b
    cap_bolt = _bolt_cap(bolt, tie_spec) / 1000.0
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
         "sigma_rib_MPa": sig_rib, "deflection_rib_mm": defl_rib, "sigma_hoop_MPa": sig_hoop, "E_rib_MPa": E_rib,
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

    def _rib(spec, param_name):
        tb = _get_timber(spec)
        if tb is not None:
            try:
                bb, hh = _timber_dims(spec)
            except ValueError:
                raise EngineeringCalcError("invalid_param", f"木方规格须为 AxB 矩形口径: {spec}", {"param": param_name})
            return (bb * hh * hh / 6.0, bb * hh ** 3 / 12.0, _timber_prop(tb, "fm_MPa", spec), _timber_prop(tb, "E_MPa", spec))
        sec = _get_section(spec)
        pr = _section_props(sec, spec, need_iy=False)
        return (pr["Wx_cm3"] * 1e3, pr["Ix_cm4"] * 1e4, 205.0, 206000.0)

    Wsub, Isub, f_sub, E_sub = _rib(sub_spec, "sub_rib_spec")
    Wmain, Imain, f_main, E_main = _rib(main_spec, "main_rib_spec")
    w_sub = sideP * s_sub
    Msub = w_sub * 1000.0 * s_tie ** 2 / 8.0
    sig_sub = _ratio_or_fail(Msub * 1000.0, Wsub, "次背楞截面模量 Wsub")
    w_main = sideP * s_tie
    # 主背楞计算跨度：竖向主楞支撑间距（缺省墙高/2 分两段支撑筛查，上限取墙高）
    main_span_clamped = main_span > h_wall
    if main_span_clamped:
        main_span = h_wall
    Mmain = w_main * 1000.0 * main_span ** 2 / 8.0
    sig_main = _ratio_or_fail(Mmain * 1000.0, Wmain, "主背楞截面模量 Wmain")
    bolt = _get_bolt(tie_spec)
    Nt = sideP * s_tie * s_tie
    cap_bolt = _bolt_cap(bolt, tie_spec) / 1000.0
    sec_prop = _get_section(prop_spec)
    ppr = _section_props(sec_prop, prop_spec, need_iy=True)
    Aprop = ppr["A_cm2"] * 100.0
    iy_prop = min(ppr["ix_cm"], ppr["iy_cm"]) * 10.0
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
    res_w = {"F_kPa": sideP, "t0_h": t0, "sigma_panel_MPa": sig_p, "deflection_panel_mm": defl_p,
             "sigma_sub_MPa": sig_sub, "sigma_main_MPa": sig_main, "tie_N_kN": Nt,
             "lambda_prop": lam_prop, "phi_prop": phi_prop, "Ncap_prop_kN": Ncap_prop, "Nwind_kN": Nwind,
             "main_rib_span_eff_m": main_span, "main_rib_span_clamped": main_span_clamped}
    if alum:
        res_w["pending_items"] = ["aluminium_system_unverified_fail_closed"]
    return CalcResult(
        "safety.formwork_wall", "safety", "剪力墙模板体系验算",
        ["JGJ 162-2008", "JGJ 386-2016", "GB 50017-2017"],
        [f"侧压力双式取小 {sideP:.3f}kPa（t0={t0:.3f}h）；主背楞跨度缺省取墙高/2（可按 main_rib_span_m 覆盖，上限墙高）。{note_alum}"
         "铝模须按 JGJ 386 另行复核，禁止直接套用木模限值。"],
        dict(params), res_w, checks,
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
    pending_r: list[str] = []
    if "stack_area_m2" in params:
        Astack = positive(params, "stack_area_m2")
    else:
        Astack = 1.0
        if Pstack > 0:
            pending_r.append("stack_area_default_1m2_unverified")
    hs = positive(params, "slab_thickness_mm")
    h0 = positive(params, "slab_h0_mm")
    if h0 > hs:
        raise EngineeringCalcError("param_out_of_range", f"slab_h0_mm={h0} 不得大于 slab_thickness_mm={hs}", {"param": "slab_h0_mm"})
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

    conc = _get_concrete(conc_grade)
    ft = float(conc["ft_MPa"]) if "ft_MPa" not in params else positive(params, "ft_MPa")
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
    psec = _section_props(sec, post_spec, need_iy=True)
    A = psec["A_cm2"] * 100.0
    iy = min(psec["ix_cm"], psec["iy_cm"]) * 10.0
    lam = (step * 1000.0) / iy * 1.5
    phi = phi_stability(lam, 235.0)
    Ncap = phi * A * 205.0 / 1000.0
    checks = [
        check_le("等效均布荷载(kPa)", q_eq, allow, "kPa"),
        check_le("楼板冲切荷载利用率", _ratio_or_fail(F_load_kN, F_punch_kN, "楼板冲切承载力 F_punch"), 1.0, "-"),
        check_le("回顶立杆长细比", lam, 150.0, "-"),
        check_le("回顶立杆轴压稳定(kN)", Npost, Ncap, "kN"),
    ]
    return CalcResult(
        "safety.basement_roof_reshore", "safety", "地下室顶板回顶验算",
        ["GB 50010-2010", "JGJ 162-2008", "GB 50017-2017"],
        [f"轮压按 {ang:g}° 扩散角折算等效均布 {q_wheel:.3f}kPa，堆载折算 {q_stack:.3f}kPa，取大者 q_eq={q_eq:.3f}kPa；冲切 0.7*beta_h*ft*um*h0/1000={F_punch_kN:.3f}kN；"
         "单杆荷载为给定输入口径，立杆截面须与实际回顶体系一致，正式设计须分层验算内力传递。"],
        dict(params),
        {"q_wheel_kPa": q_wheel, "q_stack_kPa": q_stack, "q_eq_kPa": q_eq,
         "F_punch_kN": F_punch_kN, "F_load_kN": F_load_kN, "lambda": lam, "phi": phi, "Ncap_kN": Ncap,
         "ft_MPa": ft, "pending_items": pending_r} if pending_r else
        {"q_wheel_kPa": q_wheel, "q_stack_kPa": q_stack, "q_eq_kPa": q_eq,
         "F_punch_kN": F_punch_kN, "F_load_kN": F_load_kN, "lambda": lam, "phi": phi, "Ncap_kN": Ncap, "ft_MPa": ft},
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
    a = non_negative(params, "point_position_m") if "point_position_m" in params else L / 2.0
    if a > L:
        raise EngineeringCalcError("param_out_of_range", "point_position_m 不得大于 span_m", {"param": "point_position_m"})
    d_pin = positive(params, "pin_diameter_mm")
    n_pin = req_int(params, "pin_count", 1)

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
    util_pin_single = _ratio_or_fail(V_kN, pin_cap_total, "销子总抗剪承载力")
    checks = [
        check_le("跨中弯矩利用率", _ratio_or_fail(M, M_allow, "贝雷梁容许弯矩"), 1.0, "-"),
        check_le("支座剪力利用率", _ratio_or_fail(V_kN, Q_allow, "贝雷梁容许剪力"), 1.0, "-"),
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
        {"M_Nm": M, "V_kN": V_kN, "deflection_mm": defl,
         "util_M": _ratio_or_fail(M, M_allow, "贝雷梁容许弯矩"),
         "util_Q": _ratio_or_fail(V_kN, Q_allow, "贝雷梁容许剪力"),
         "util_pin": util_pin_single, "M_allow_kNm": spec["M_allow_kNm"],
         "Q_allow_kN": spec["Q_allow_kN"], "pin_cap_total_kN": pin_cap_total},
        checks,
    )


__all__ = [
    "formwork_beam",
    "formwork_column",
    "formwork_wall",
    "basement_roof_reshore",
    "bailey_beam",
]
