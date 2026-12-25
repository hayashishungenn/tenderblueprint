"""塔吊、升降机与起重吊装计算（C9，JGJ/T 187-2019 / JGJ 215 / JGJ 276-2012）。

公式均为可手算的规范筛查模型（假设逐项声明）；轴压稳定复用
GB 50017 附录 D 解析函数，双轴取不利；设备参数一律显式参与校核。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade, get_section, get_steel_grade, get_wire_rope
from .safety_standard import review_fields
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


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _fy(grade_name: str, thick: float = 16.0) -> float:
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("steel_grade_not_found", "钢材牌号必须为非空字符串", {"grade": grade_name})
    _get_grade(grade_name.strip(), thick)
    g = grade_name.strip()
    fy_map = {"Q235": 235.0, "Q235B": 235.0, "Q345": 345.0, "Q345B": 345.0,
              "Q355": 355.0, "Q355B": 355.0, "Q390": 390.0, "Q390B": 390.0,
              "Q420": 420.0, "Q420B": 420.0, "Q460": 460.0, "Q460B": 460.0}
    if g not in fy_map:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号屈服强度未登记: {g}", {"grade": g})
    return fy_map[g]


def _req_prop(sec: dict, key: str, what: str) -> float:
    v = sec.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise EngineeringCalcError("section_not_found", f"{what} 截面属性 {key} 缺失/非正/非有限: {v!r}", {"section": what, "prop": key})
    return float(v)


def _req_conc(conc_grade: str) -> tuple[float, float]:
    try:
        conc = get_concrete_grade(conc_grade)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_not_found", f"混凝土等级查无此项: {conc_grade}", {"grade": conc_grade}) from exc
    fc = conc.get("fc_MPa"); ft = conc.get("ft_MPa")
    for nm, vv in (("fc_MPa", fc), ("ft_MPa", ft)):
        if isinstance(vv, bool) or not isinstance(vv, (int, float)) or not math.isfinite(float(vv)) or float(vv) <= 0:
            raise EngineeringCalcError("concrete_not_found", f"混凝土等级 {conc_grade} 的 {nm} 缺失/非正/非有限: {vv!r}", {"grade": conc_grade})
    return float(fc), float(ft)


def _cap_punch(cross_mm, ft_MPa, h0_mm):
    # GB 50010 冲切：0.7*ft*um*h0（N）
    return 0.7 * ft_MPa * cross_mm * h0_mm / 1000.0  # kN


def _ratio_or_fail(num: float, den: float, what: str) -> float:
    if not (math.isfinite(float(num)) and math.isfinite(float(den))) or den <= 0:
        raise EngineeringCalcError("non_positive_capacity", f"{what} 非正或非有限，无法计算利用率/安全系数（fail-closed，不用999占位）")
    return num / den


# ---------------------------------------------------------------- C9-1 塔吊桩基础
def tower_crane_pile(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pile_count", "pile_spacing_m", "cap_length_m", "cap_width_m",
        "cap_thickness_mm", "h0_mm", "vertical_load_kN", "moment_kNm",
        "horizontal_kN", "uplift_factor", "single_pile_comp_kN",
        "single_pile_uplift_kN", "concrete_grade", "shear_capacity_kN",
        "cap_self_weight_kN", "pile_diameter_mm", "mu_kNm",
    })
    n_raw = req_finite(params, "pile_count")
    if int(n_raw) != n_raw or int(n_raw) not in (3, 4):
        raise EngineeringCalcError("param_out_of_range", "pile_count 须为 3 或 4 的整数", {"param": "pile_count"})
    n = int(n_raw)
    s = positive(params, "pile_spacing_m")
    Lc = positive(params, "cap_length_m")
    Bc = positive(params, "cap_width_m")
    hc = positive(params, "cap_thickness_mm")
    pending_p: list[str] = []
    if "h0_mm" in params:
        h0 = positive(params, "h0_mm")
    else:
        h0 = hc - 50.0
        pending_p.append("h0_mm_defaulted_from_cap_thickness")
    if h0 <= 0:
        raise EngineeringCalcError("param_not_positive", "h0_mm 必须为正", {"param": "h0_mm"})
    if h0 >= hc:
        raise EngineeringCalcError("param_out_of_range", "h0_mm 必须小于 cap_thickness_mm", {"param": "h0_mm"})
    Nv = positive(params, "vertical_load_kN")
    M = req_finite(params, "moment_kNm")
    H = opt_finite(params, "horizontal_kN", 0.0)
    if H < 0:
        raise EngineeringCalcError("param_negative", "horizontal_kN 不得为负", {"param": "horizontal_kN"})
    up = opt_finite(params, "uplift_factor", 1.0)
    if up <= 0:
        raise EngineeringCalcError("param_not_positive", "uplift_factor 必须为正", {"param": "uplift_factor"})
    Rcomp = positive(params, "single_pile_comp_kN")
    Ruplift = positive(params, "single_pile_uplift_kN")
    conc_grade = params.get("concrete_grade", "C30")
    if not isinstance(conc_grade, str) or not conc_grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    if "concrete_grade" not in params:
        pending_p.append("concrete_grade_default_C30")
    if "shear_capacity_kN" in params:
        Vcap = positive(params, "shear_capacity_kN")
    else:
        Vcap = 600.0
        pending_p.append("shear_capacity_missing_default_600kN")
    Mu_user = positive(params, "mu_kNm") if "mu_kNm" in params else 0.0
    Wcap = non_negative(params, "cap_self_weight_kN") if "cap_self_weight_kN" in params else 0.0
    if "pile_diameter_mm" in params:
        d_pile = positive(params, "pile_diameter_mm")
    else:
        d_pile = 600.0
        pending_p.append("pile_diameter_default_600mm")
    if Lc / 2.0 - s / 2.0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "承台悬臂 Lc/2-s/2 非正，桩位越出承台，禁止钳制 0.05m", {"param": "pile_spacing_m"})
    fc, ft = _req_conc(conc_grade)
    Ntot = Nv + Wcap
    Mtot = abs(M) + abs(H) * hc / 1000.0
    # 桩距矩形（四桩）：绕 x/y 轴方向各半跨 s/2；最大竖向力 = N/n ± M*s/(2*Σxi²)...
    # 四桩等距：最大竖向 = N/4 + Mx/(2*s) + My/(2*s)（当 Mx=My=Mt 平分近似取不利单向）
    # 三桩等边：最大竖向 ≈ N/3 + 2M/(√3·s)
    if n == 4:
        # 四桩单向弯矩最大增量 = Mtot/(2*s)
        Nmax_work = Ntot / n + Mtot / (2.0 * s)
        Nmin_work = Ntot / n - Mtot / (2.0 * s)
    else:
        Nmax_work = Ntot / n + 2.0 * Mtot / (math.sqrt(3.0) * s)
        Nmin_work = Ntot / n - 2.0 * Mtot / (math.sqrt(3.0) * s)
    # 非工作工况（风载较小）：竖向仅自重+塔身，弯矩取 0.3 倍近似（铭牌工况须另算，此处筛查固定 0.3）
    Nmax_nonwork = (Nv * 0.6 + Wcap) / n + (0.3 * Mtot) / (2.0 * s if n == 4 else math.sqrt(3.0) * s / 2.0)
    # 最大拔力：负竖向（Nmin<0 或非工作状态）取绝对值，并计 uplift_factor 放大（抗拔工况组合）
    Tuplift = max(0.0, -Nmin_work) * up
    # 承台弯矩：以最大桩反力对承台底面（悬臂边长 Lc/2 - s/2）估算
    overhang = Lc / 2.0 - s / 2.0
    M_cap = Nmax_work * overhang
    # 四桩 45° 对角线最不利工况：弯矩分量按对角距 s√2 分配，Nmax_diag = N/4 + M/(√2·s)
    if n == 4:
        Nmax_diag = Ntot / n + Mtot / (math.sqrt(2.0) * s)
    else:
        Nmax_diag = Nmax_work
    # 受弯承载力近似（板厚方向）：As 由 fc 反算须给配筋——此处以降 hc 与 fc 给近似上限 Mcap=0.25?
    # 用工作量：Mu ≈ α1 fc b h0^2 / ... 取矩形截面单向板条宽 Bc(m) 近似 Mu(kNm)=0.17*fc*Bc(m)*h0^2/1e3 筛查（x<=0.2h0 近似）
    Mu = 0.17 * fc * Bc * (h0 / 1000.0) ** 2 * 1000.0  # kN·m 量级校正（fc MPa×m×m²×1e3）
    if Mu_user > 0:
        Mu = Mu_user
    # 冲切：柱对承台与角桩对承台临界周长均取 π·(d+h0)（45° 扩散半周长口径修正）
    um_col = math.pi * (d_pile + h0)
    Fpk_col = _cap_punch(um_col, ft, h0)
    um_pile = math.pi * (d_pile + h0)
    Fpk_pile = _cap_punch(um_pile, ft, h0)
    # 承台受剪：单侧两桩反力之和（半跨截面剪切筛查）
    if n == 4:
        Vmax = 2.0 * Nmax_work
    else:
        Vmax = 2.0 * Nmax_work / 3.0 * 2.0
    checks = [
        check_le("工作工况单桩最大压(kN)", Nmax_work, Rcomp, "kN"),
    ]
    if n == 4:
        checks.append(check_le("四桩对角单桩最大压45deg(kN)", Nmax_diag, Rcomp, "kN"))
    checks += [
        check_le("非工作工况单桩最大压(kN)", Nmax_nonwork, Rcomp, "kN"),
        check_le("单桩最大拔力(kN)", Tuplift, Ruplift, "kN"),
        check_le("承台正截面抗弯利用率", _ratio_or_fail(M_cap, Mu, "承台抗弯承载力 Mu"), 1.0, "-"),
        check_le("柱对承台冲切利用率", _ratio_or_fail(abs(Ntot), Fpk_col, "柱对承台冲切承载力"), 1.0, "-"),
        check_le("角桩对承台冲切利用率", _ratio_or_fail(Nmax_work, Fpk_pile, "角桩对承台冲切承载力"), 1.0, "-"),
        check_le("承台受剪(kN)", Vmax, Vcap, "kN"),
    ]
    res_p = {"Nmax_work_kN": Nmax_work, "Nmin_work_kN": Nmin_work, "Nmax_diag_kN": Nmax_diag, "Tuplift_kN": Tuplift,
             "Nmax_nonwork_kN": Nmax_nonwork, "M_cap_kNm": M_cap, "Mu_kNm": Mu, "Vmax_kN": Vmax,
             "Fpk_col_kN": Fpk_col, "Fpk_pile_kN": Fpk_pile, "fc_MPa": fc, "ft_MPa": ft, "d_pile_mm": d_pile, "h0_mm": h0}
    res_p.update(review_fields(False, pending_p))
    return CalcResult(
        "safety.tower_crane_pile", "safety", "塔吊桩基承台验算",
        ["JGJ/T 187-2019", "JGJ 94-2008", "GB 50010-2010"],
        [f"{n}桩{'四桩矩形' if n == 4 else '三桩等边'}，桩距 {s}m，桩径 {d_pile:g}mm；工作工况 N/n+M/(2s)（四桩单向）与 45° 对角 M/(√2·s) 取不利筛查；"
         "承台弯矩按柱边至桩心距、受剪按单侧桩反力之和、冲切周长 π(d+h0)，正式设计须按 JGJ/T 187 与桩基规范复核。"],
        dict(params), res_p, checks,
    )


# ---------------------------------------------------------------- C9-2 十字交叉梁
def tower_crane_crossbeam(params: dict) -> CalcResult:
    reject_unknown(params, {
        "beam_length_m", "beam_width_m", "base_depth_m", "vertical_load_kN",
        "moment_kNm", "horizontal_kN", "soil_capacity_kPa",
        "concrete_density_kN_m3", "overturn_required",
    })
    # B 为十字梁单臂宽，L 为总长；L<B 时十字畸形须显式拒绝（面积公式失效）
    L = positive(params, "beam_length_m")
    B = positive(params, "beam_width_m")
    d = positive(params, "base_depth_m")
    Nv = req_finite(params, "vertical_load_kN")
    M = req_finite(params, "moment_kNm")
    H = opt_finite(params, "horizontal_kN", 0.0)
    if H < 0:
        raise EngineeringCalcError("param_negative", "horizontal_kN 不得为负", {"param": "horizontal_kN"})
    fak = positive(params, "soil_capacity_kPa")
    gamma_c = _opt_positive(params, "concrete_density_kN_m3", 25.0)
    Kreq = _opt_positive(params, "overturn_required", 1.5)

    if L <= B:
        raise EngineeringCalcError("param_out_of_range", "beam_length_m 须大于 beam_width_m（十字梁几何口径）", {"param": "beam_length_m"})
    # 十字交叉梁基底面积：A = 2LB − B²（交点重叠扣除）
    A = 2.0 * L * B - B * B
    if A <= 0:
        raise EngineeringCalcError("param_out_of_range", "十字梁基底面积须为正（L,B 组合不合理）", {"param": "beam_length_m"})
    Wf = A * d * gamma_c
    Ntot = Nv + Wf
    if Ntot <= 0:
        raise EngineeringCalcError("param_out_of_range", "总竖向力须为正", {"param": "vertical_load_kN"})
    Mtot = abs(M) + abs(H) * d
    # 精确十字截面（沿 L 方向弯曲）：I_x = (B·L³ − (L−B)·B³)/12，W_x = I_x/(L/2)
    Ix = (B * L ** 3 - (L - B) * B ** 3) / 12.0
    Wres = Ix / (L / 2.0)
    p_mean = Ntot / A
    pmax = p_mean + Mtot / Wres
    pmin = p_mean - Mtot / Wres
    e = Mtot / Ntot
    # 核心区偏心限值：e ≤ W_x/A（不再套矩形 L/6）
    e_core = Wres / A
    Kot = (Ntot * L / 2.0) / Mtot if Mtot > 0 else None
    # 悬臂端弯矩：梁端超出塔身宽 B 的悬臂长 (L-B)/2，线荷载=q_mean*B 近似
    q_mean = pmax
    Lc = max(0.0, (L - B) / 2.0)
    M_cant = q_mean * B * Lc ** 2 / 2.0
    V_cant = q_mean * B * Lc
    checks = [
        check_le("基底最大压力(kPa)", pmax, fak, "kPa"),
        check_le("偏心距(m)", e, e_core, "m"),
    ]
    if Kot is not None:
        checks.append(check_ge("抗倾覆安全系数", Kot, Kreq, "-"))
    checks.append(check_ge("基底最小压力(kPa)", pmin, 0.0, "kPa"))
    return CalcResult(
        "safety.tower_crane_crossbeam", "safety", "塔吊十字交叉梁基础验算",
        ["JGJ/T 187-2019"],
        [f"十字梁基底 A=2LB−B²={A:.3f}m²，精确十字惯性矩 I_x=(B·L³−(L−B)·B³)/12={Ix:.3f}m⁴、W_x={Wres:.3f}m³、核心区 W_x/A={e_core:.3f}m；悬臂端弯矩（{Lc:.3f}m）为筛查估算，正式设计须按梁截面配筋与地基反力复核。"],
        dict(params),
        {"A_m2": A, "Wfound_kN": Wf, "pmax_kPa": pmax, "pmin_kPa": pmin, "e_m": e, "e_core_m": e_core,
         "Wx_m3": Wres, "Kot": Kot, "M_cant_kNm": M_cant, "V_cant_kN": V_cant},
        checks,
    )


# ---------------------------------------------------------------- C9-3 附着装置
def tower_crane_attachment(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "tower_height_m",
        "attachment_spacing_m", "max_unbalanced_moment_kNm",
        "wind_load_kN", "bolt_diameter_mm", "embed_depth_mm",
        "edge_distance_mm", "concrete_grade", "bolt_count",
        "tensile_N_per_bolt", "shear_N_per_bolt",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    h_tower = positive(params, "tower_height_m")
    s_att = positive(params, "attachment_spacing_m")
    M_unb = positive(params, "max_unbalanced_moment_kNm")
    Wwind = non_negative(params, "wind_load_kN") if "wind_load_kN" in params else 0.0
    d_bolt = positive(params, "bolt_diameter_mm")
    hef = positive(params, "embed_depth_mm")
    c_edge = positive(params, "edge_distance_mm")
    conc_grade = params.get("concrete_grade", "C30")
    if not isinstance(conc_grade, str) or not conc_grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    n_bolt = 4
    if "bolt_count" in params:
        raw_n = req_finite(params, "bolt_count")
        if int(raw_n) != raw_n or raw_n < 1:
            raise EngineeringCalcError("param_out_of_range", "bolt_count 须为 ≥1 的整数", {"param": "bolt_count"})
        n_bolt = int(raw_n)
    pending_a: list[str] = []
    if "thickness_mm" not in params:
        pending_a.append("thickness_mm_default_16mm")
    if "grade" not in params:
        pending_a.append("grade_default_Q235B")
    if "concrete_grade" not in params:
        pending_a.append("concrete_grade_default_C30")
    # 单栓拉剪：未显式指定时由附着杆最大轴力 Nmax 导出；显式给定记待核（未验证荷载来源）
    Nt_bolt = non_negative(params, "tensile_N_per_bolt") if "tensile_N_per_bolt" in params else None
    V_bolt = non_negative(params, "shear_N_per_bolt") if "shear_N_per_bolt" in params else None
    if Nt_bolt is not None or V_bolt is not None:
        pending_a.append("bolt_forces_user_supplied_unverified_source")

    sec = _get_section(spec)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fy = _fy(grade_name, thick)
    fc, _ft_unused = _req_conc(conc_grade)
    # 平面静力：力偶臂 = 附着框宽（间距口径 s_att 即框宽），杆长取附着间距计算长度（塔高参与杆系构造分段，见下）
    # tower_height_m 参与附着道数 n_att≈h_tower/s_att 估算（结构化记录，非死参数）
    n_att = max(1.0, h_tower / s_att)
    Nmax = M_unb / s_att  # kN（一侧受拉、一侧受压对称取大）
    if Wwind > 0:
        Nmax = math.hypot(Nmax, Wwind)
    # 单栓导出（缺省）：拉=Nmax/n·1000 N，剪=0.5·Nmax/n·1000 N（附着框剪力分配筛查）
    if Nt_bolt is None:
        Nt_bolt = Nmax * 1000.0 / n_bolt
    if V_bolt is None:
        V_bolt = 0.5 * Nmax * 1000.0 / n_bolt
    A = _req_prop(sec, "A_cm2", spec) * 100.0
    # 压杆稳定取双轴不利；不得在 iy 缺失/为 0 时静默复用 ix
    if "iy_cm" not in sec:
        raise EngineeringCalcError("section_not_found", f"截面 {spec} 缺少弱轴惯性半径 iy_cm，禁止复用 ix_cm", {"spec": spec})
    ix_cm = _req_prop(sec, "ix_cm", spec); iy_cm = _req_prop(sec, "iy_cm", spec)
    lam_x = s_att * 1000.0 / (ix_cm * 10.0)
    lam_y = s_att * 1000.0 / (iy_cm * 10.0)
    lam = max(lam_x, lam_y)
    phi = phi_stability(lam, fy)
    Ncap = phi * A * f / 1000.0
    # 预埋锚栓：钢材抗拉/抗剪 + 混凝土锥体（与 structural.anchor_bolt 同口径筛查）
    As_bolt = math.pi * d_bolt ** 2 / 4.0
    f_bolt = 210.0
    Nt_cap = n_bolt * As_bolt * f_bolt
    V_cap_single = As_bolt * f_bolt * 0.6
    edge_factor = min(1.0, c_edge / (1.5 * hef)) if hef > 0 else 0.0
    Ncone = 7.2 * math.sqrt(fc) * hef ** 1.5 * math.sqrt(n_bolt) * edge_factor / 1.5
    util_t = _ratio_or_fail(Nt_bolt, As_bolt * f_bolt, "锚栓抗拉承载力")
    util_v = _ratio_or_fail(V_bolt, V_cap_single, "锚栓抗剪承载力")
    util_comb = util_t ** 2 + util_v ** 2
    checks = [
        check_le("附着杆最大轴力(kN)", Nmax, Ncap, "kN"),
        check_le("附着杆长细比", lam, 150.0, "-"),
        check_le("锚栓抗拉利用率(单颗)", util_t, 1.0, "-"),
        check_le("锚栓抗剪利用率(单颗)", util_v, 1.0, "-"),
        check_le("锚栓拉剪复合利用率", util_comb, 1.0, "-"),
        check_le("混凝土锥体抗拉利用率", _ratio_or_fail(n_bolt * Nt_bolt, Ncone, "混凝土锥体抗拉承载力"), 1.0, "-"),
    ]
    res_a = {"Nmax_kN": Nmax, "lambda": lam, "phi": phi, "Ncap_kN": Ncap,
             "Nt_cap_N": Nt_cap, "Ncone_N": Ncone, "n_attachment": n_att,
             "Nt_per_bolt_N": Nt_bolt, "V_per_bolt_N": V_bolt, "fc_MPa": fc}
    res_a.update(review_fields(False, pending_a))
    return CalcResult(
        "safety.tower_crane_attachment", "safety", "塔吊附着装置验算",
        ["JGJ/T 187-2019", "GB 5144-2006", "GB 50017-2017", "JGJ 145-2013"],
        [f"附着杆 {spec} {grade_name}，间距 {s_att}m；最大轴力 = √( (M/s)² + W² ) 力偶筛查；"
         "压杆双轴取不利、锚栓按 JGJ 145 锥体筛查，正式设计须按塔身厂家附着表与结构复核。"],
        dict(params), res_a, checks,
    )


# ---------------------------------------------------------------- C9-4 升降机基础
def hoist_foundation(params: dict) -> CalcResult:
    reject_unknown(params, {
        "machine_weight_kN", "cage_weight_kN", "load_kN", "dynamic_factor",
        "foundation_length_m", "foundation_width_m", "foundation_thickness_mm",
        "h0_mm", "um_mm", "concrete_grade", "foundation_load_kPa",
        "soil_capacity_kPa", "on_basement_roof", "slab_capacity_kPa",
        "post_spec", "step_m", "post_single_load_kN",
    })
    Wm = positive(params, "machine_weight_kN")
    Wcage = non_negative(params, "cage_weight_kN") if "cage_weight_kN" in params else 0.0
    Wload = non_negative(params, "load_kN") if "load_kN" in params else 0.0
    kdyn = _opt_positive(params, "dynamic_factor", 2.0)
    L = positive(params, "foundation_length_m")
    B = positive(params, "foundation_width_m")
    hf = positive(params, "foundation_thickness_mm")
    pending_h: list[str] = []
    if "h0_mm" in params:
        h0 = positive(params, "h0_mm")
    else:
        h0 = hf - 50.0
        pending_h.append("h0_mm_defaulted_from_foundation_thickness")
    if h0 <= 0:
        raise EngineeringCalcError("param_not_positive", "h0_mm 必须为正", {"param": "h0_mm"})
    if h0 >= hf:
        raise EngineeringCalcError("param_out_of_range", "h0_mm 必须小于 foundation_thickness_mm", {"param": "h0_mm"})
    um = positive(params, "um_mm")
    conc_grade = params.get("concrete_grade", "C30")
    if not isinstance(conc_grade, str) or not conc_grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    if "concrete_grade" not in params:
        pending_h.append("concrete_grade_default_C30")
    on_roof = params.get("on_basement_roof", False)
    if not isinstance(on_roof, bool):
        raise EngineeringCalcError("invalid_param", "on_basement_roof 必须为 bool", {"param": "on_basement_roof"})
    inactive = {"soil_capacity_kPa"} if on_roof else {"slab_capacity_kPa", "post_spec", "step_m", "post_single_load_kN"}
    for field in sorted(inactive.intersection(params)):
        raise EngineeringCalcError("param_conflict", f"当前基础模式不使用 {field}", {"param": field})
    if "soil_capacity_kPa" in params:
        fak = positive(params, "soil_capacity_kPa")
    else:
        fak = 150.0
        if not on_roof:
            pending_h.append("soil_capacity_default_150kPa")
    if on_roof:
        if "slab_capacity_kPa" not in params or params.get("slab_capacity_kPa") is None:
            raise EngineeringCalcError("missing_param", "on_basement_roof=True 时 slab_capacity_kPa 必填", {"param": "slab_capacity_kPa"})
        slab_cap = positive(params, "slab_capacity_kPa")
    post_spec = params.get("post_spec", "")
    if not isinstance(post_spec, str):
        raise EngineeringCalcError("invalid_param", "post_spec 必须为字符串", {"param": "post_spec"})
    step = opt_finite(params, "step_m", 1.5)
    if step <= 0:
        raise EngineeringCalcError("param_not_positive", "step_m 必须为正", {"param": "step_m"})
    Npost = non_negative(params, "post_single_load_kN") if "post_single_load_kN" in params else 0.0

    fc, ft = _req_conc(conc_grade)
    # 基底压应力计入基础混凝土自重（板厚×面积×25kN/m³）
    W_found = L * B * (hf / 1000.0) * 25.0
    Ntot = (Wm + Wcage) * kdyn + Wload * kdyn + W_found
    A = L * B
    # foundation_load_kPa：必须在受弯/冲切校核前叠加为基底附加均布荷载（019 P1-8）
    if "foundation_load_kPa" in params:
        q_found = non_negative(params, "foundation_load_kPa")
        Ntot = Ntot + q_found * A
    pbase = Ntot / A
    Fpk = _cap_punch(um, ft, h0)
    # 受弯：升降机导轨架底座外缘悬臂（底座边长取 0.6m 构造口径声明，over=(L-0.6)/2，避免方形基础弯矩恒 0）
    base_size = 0.6
    over = max(0.0, (L - base_size) / 2.0)
    M_edge = pbase * over ** 2 / 2.0 * B
    Mu = 0.17 * fc * B * (h0 / 1000.0) ** 2 * 1000.0
    checks = [
        check_le("基础总荷载动载后(kN)冲切利用率", _ratio_or_fail(Ntot, Fpk, "冲切承载力 Fpk"), 1.0, "-"),
        check_le("基础受弯利用率", _ratio_or_fail(M_edge, Mu, "基础受弯承载力 Mu"), 1.0, "-"),
    ]
    if not on_roof:
        checks.append(check_le("基底压应力(kPa)", pbase, fak, "kPa"))
    else:
        checks.append(check_le("顶板承载(kPa)", pbase, slab_cap, "kPa"))
        if not (isinstance(post_spec, str) and post_spec.strip()):
            raise EngineeringCalcError("missing_param", "on_basement_roof=True 时 post_spec 必填", {"param": "post_spec"})
        if Npost <= 0:
            raise EngineeringCalcError("param_not_positive", "on_basement_roof=True 时 post_single_load_kN 必须为正", {"param": "post_single_load_kN"})
        sec = _get_section(post_spec)
        Ap = _req_prop(sec, "A_cm2", post_spec) * 100.0
        if "iy_cm" not in sec:
            raise EngineeringCalcError("section_not_found", f"回顶立杆截面 {post_spec} 缺少 iy_cm，禁止复用 ix_cm", {"spec": post_spec})
        iy = _req_prop(sec, "iy_cm", post_spec) * 10.0
        lam = step * 1000.0 / iy * 1.5
        phi = phi_stability(lam, 235.0)
        Ncap = phi * Ap * 205.0 / 1000.0
        checks.append(check_le("回顶立杆长细比", lam, 150.0, "-"))
        checks.append(check_le("回顶立杆轴压稳定(kN)", Npost, Ncap, "kN"))
    res_h = {"Ntot_kN": Ntot, "pbase_kPa": pbase, "Fpk_kN": Fpk, "M_edge_kNm": M_edge, "Mu_kNm": Mu,
             "on_basement_roof": on_roof, "dynamic_factor": kdyn, "h0_mm": h0,
             "slab_capacity_kPa" if on_roof else "soil_capacity_kPa": slab_cap if on_roof else fak,
             "W_found_kN": W_found, "fc_MPa": fc, "ft_MPa": ft}
    res_h.update(review_fields(False, pending_h))
    return CalcResult(
        "safety.hoist_foundation", "safety", "施工升降机基础验算",
        ["JGJ 215-2010", "JGJ/T 187-2019", "GB 50010-2010", "GB 50017-2017"],
        [f"总荷载计入动载系数 ×{kdyn:g}（JGJ 215 口径）；冲切 0.7·ft·um·h0、受弯以悬臂边筛查 Mu。"
         + ("地下室顶板时同步校核顶板承载与回顶立杆稳定。" if on_roof else "天然地基时校核基底压应力。")
         + "正式设计须按厂家基础图与顶板结构复核。"],
        dict(params), res_h, checks,
    )


# ---------------------------------------------------------------- C9-5 双机抬吊
def dual_crane_lift(params: dict) -> CalcResult:
    reject_unknown(params, {
        "component_weight_kN", "cg_from_main_m", "cg_from_aux_m",
        "dynamic_factor", "uneven_factor", "main_capacity_kN",
        "aux_capacity_kN", "allowable_util", "beam_spec", "beam_span_m",
        "beam_load_kN_per_m",
    })
    W = positive(params, "component_weight_kN")
    a = positive(params, "cg_from_main_m")
    b = positive(params, "cg_from_aux_m")
    kdyn = ranged(params, "dynamic_factor", 1.0, 3.0) if "dynamic_factor" in params else 1.1
    k2 = opt_finite(params, "uneven_factor", 1.15)
    if not (1.0 <= k2 <= 1.25):
        raise EngineeringCalcError("param_out_of_range", "uneven_factor 须在 [1.0, 1.25]", {"param": "uneven_factor"})
    main_cap = positive(params, "main_capacity_kN")
    aux_cap = positive(params, "aux_capacity_kN")
    util_lim = opt_finite(params, "allowable_util", 0.80)
    if util_lim <= 0 or util_lim > 1.0:
        raise EngineeringCalcError("param_out_of_range", "allowable_util 须在 (0,1.0]", {"param": "allowable_util"})
    beam_spec = req_str(params, "beam_spec")
    Lb = positive(params, "beam_span_m")
    w_beam = positive(params, "beam_load_kN_per_m")

    # 静载分配（杠杆）：主吊 = W·b/(a+b)，副吊 = W·a/(a+b)
    R_main = W * b / (a + b)
    R_aux = W * a / (a + b)
    # 计动载与不均衡：主吊取大者×K1×K2，副吊同口径作用在各自静载上
    Pmain = R_main * kdyn * k2
    Paux = R_aux * kdyn * k2
    sec = _get_section(beam_spec)
    grade = _get_grade("Q235B", 16)
    f = positive(grade, "f_MPa")
    fv = grade.get("fv_MPa")
    if isinstance(fv, bool) or not isinstance(fv, (int, float)) or not math.isfinite(float(fv)) or float(fv) <= 0:
        raise EngineeringCalcError("steel_grade_not_found", "钢材设计抗剪强度 fv_MPa 缺失/非法", {"grade": "Q235B"})
    Wsec = _req_prop(sec, "Wx_cm3", beam_spec) * 1e3
    Isec = _req_prop(sec, "Ix_cm4", beam_spec) * 1e4
    Aw = _req_prop(sec, "h_mm", beam_spec) * _req_prop(sec, "tw_mm", beam_spec)
    if Lb < 0: raise EngineeringCalcError("param_negative", "beam_span_m 不得为负")
    E = 206000.0
    M_beam = w_beam * 1000.0 * Lb ** 2 / 8.0
    sig_beam = M_beam * 1000.0 / Wsec
    V_beam = w_beam * 1000.0 * Lb / 2.0
    tau_beam = V_beam / Aw
    defl_beam = 5.0 * w_beam * (Lb * 1000.0) ** 4 / (384.0 * E * Isec)
    checks = [
        check_le("主吊机额定起重量利用率", Pmain / main_cap, util_lim, "-"),
        check_le("副吊机额定起重量利用率", Paux / aux_cap, util_lim, "-"),
        check_le("平衡梁抗弯强度", sig_beam, f, "MPa"),
        check_le("平衡梁腹板抗剪强度", tau_beam, float(fv), "MPa"),
        check_le("平衡梁挠度", defl_beam, Lb * 1000.0 / 250.0, "mm"),
    ]
    return CalcResult(
        "safety.dual_crane_lift", "safety", "双机抬吊与平衡梁验算",
        ["JGJ 276-2012", "GB 50017-2017"],
        [f"重心距主 {a}m、距副 {b}m，静载主 {R_main:.3f}kN/副 {R_aux:.3f}kN；计 K1={kdyn:g}、K2={k2:g}，利用率限值 {util_lim:g}；"
         "平衡梁按给定线荷载简支筛查，正式吊装须做索具角度与地基复核。"],
        dict(params),
        {"R_main_kN": R_main, "R_aux_kN": R_aux, "Pmain_kN": Pmain, "Paux_kN": Paux,
         "beam_grade_assumed": "Q235B", "beam_thickness_assumed_mm": 16, **review_fields(False),
         "sigma_beam_MPa": sig_beam, "deflection_beam_mm": defl_beam, "tau_beam_MPa": tau_beam,
         "M_beam_kNm": M_beam / 1000.0, "V_beam_kN": V_beam / 1000.0, "util_main": Pmain / main_cap, "util_aux": Paux / aux_cap},
        checks,
    )


# ---------------------------------------------------------------- C9-6 卷扬机与地锚
def ground_anchor_winch(params: dict) -> CalcResult:
    reject_unknown(params, {
        "lifted_weight_kN", "pulley_blocks", "pulley_efficiency",
        "rope_diameter_mm", "winch_rated_kN", "anchor_type",
        "anchor_burial_depth_m", "anchor_width_m", "soil_unit_weight_kN_m3",
        "friction_deg", "soil_friction_deg", "anchor_pull_kN", "required_safety",
    })
    W = positive(params, "lifted_weight_kN")
    nb_raw = req_finite(params, "pulley_blocks")
    if int(nb_raw) != nb_raw or int(nb_raw) < 1:
        raise EngineeringCalcError("param_out_of_range", "pulley_blocks 须为 ≥1 的整数", {"param": "pulley_blocks"})
    nb = int(nb_raw)
    eta = ranged(params, "pulley_efficiency", 0.5, 1.0) if "pulley_efficiency" in params else 0.9
    d_rope = positive(params, "rope_diameter_mm")
    winch_rated = positive(params, "winch_rated_kN")
    atype = req_str(params, "anchor_type")
    if atype not in ("horizontal", "pile"):
        raise EngineeringCalcError("param_out_of_range", "anchor_type 须为 horizontal 或 pile", {"param": "anchor_type"})
    bury = positive(params, "anchor_burial_depth_m")
    width = positive(params, "anchor_width_m")
    gamma_s = positive(params, "soil_unit_weight_kN_m3")
    # friction_deg 与 soil_friction_deg 为同义双名，至少给一（白名单内择一，禁止静默忽略未知参数）
    if "friction_deg" in params and "soil_friction_deg" in params:
        raise EngineeringCalcError("param_out_of_range", "friction_deg 与 soil_friction_deg 不可同时给出", {"param": "friction_deg"})
    if "friction_deg" in params:
        phi_deg = ranged(params, "friction_deg", 0, 60)
    elif "soil_friction_deg" in params:
        phi_deg = ranged(params, "soil_friction_deg", 0, 60)
    else:
        raise EngineeringCalcError("missing_param", "缺少必填参数: friction_deg", {"param": "friction_deg"})
    user_pull = positive(params, "anchor_pull_kN") if "anchor_pull_kN" in params else 0.0
    Kreq = _opt_positive(params, "required_safety", 2.0)

    # 跑绳最大拉力：F = W/(nb*eta)（nb 为滑轮组倍率）
    F_run = W / (nb * eta)
    # 钢丝绳破断拉力校核（GB/T 20118）：跑绳安全系数 ≥6.0
    try:
        rope = get_wire_rope(d_rope)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("wire_rope_not_found", f"钢丝绳查无此项: {d_rope}mm", {"diameter_mm": d_rope}) from exc
    Fb = rope.get("breaking_force_kN")
    if isinstance(Fb, bool) or not isinstance(Fb, (int, float)) or not math.isfinite(float(Fb)) or float(Fb) <= 0:
        raise EngineeringCalcError("wire_rope_not_found", f"钢丝绳 {d_rope}mm 破断力缺失/非正/非有限", {"diameter_mm": d_rope})
    Fb = float(Fb)
    Ks_rope = _ratio_or_fail(Fb, F_run, "跑绳拉力 F_run")
    # 地锚受力取跑绳拉力与用户给定拉力的较大者（同一锚点双向受力筛查口径）
    F_anchor = max(F_run, user_pull)
    # 卧式地锚抗拔：土体自重 + 侧摩阻；桩式：自重 + 桩侧摩阻（筛查：按埋深土柱+摩擦）
    Ka = math.tan(math.radians(45.0 - phi_deg / 2.0)) ** 2
    Kp = _ratio_or_fail(1.0, Ka, "主动土压系数 Ka")
    if atype == "horizontal":
        # 卧式：土块自重 γ·B·L·h（L 取埋深×2 近似覆盖土体）+ 侧面被动土压贡献
        L_anchor = max(bury, 1.0)
        W_soil = gamma_s * width * L_anchor * bury
        # 被动土压合力对锚板的抗拔贡献（侧面近似 0.5·γ·h²·Kp·B）
        Ep = 0.5 * gamma_s * bury ** 2 * Kp * width
        R_anchor = W_soil * 0.7 + Ep * 0.25  # 折减筛查
    else:
        # 桩式：桩自重近似 + 桩周摩阻 π·d·L·τ（τ 取 γ·h·tanφ 均值筛查，以 bury 为桩长、width 为桩径口径）
        tau = gamma_s * bury / 2.0 * math.tan(math.radians(phi_deg))
        R_anchor = math.pi * width * bury * max(tau, 5.0) + gamma_s * width * width * bury * 0.5
    K_anchor = _ratio_or_fail(R_anchor, F_anchor, "地锚拉力 F_anchor")
    # 抗滑移独立计算：牵引角 30°，水平分力 F·cos(30°)（原误用 sin 已修正）
    # 抗滑阻力：地锚前侧被动土压 Ep_slide + 基底摩阻 W_soil·tanφ（独立于抗拔 R_anchor，消除退化比值）
    F_slide = F_anchor * math.cos(math.radians(30.0))
    if atype == "horizontal":
        Ep_slide = 0.5 * gamma_s * bury ** 2 * Kp * width
        R_slide = Ep_slide * 0.5 + (gamma_s * width * max(bury, 1.0) * bury) * math.tan(math.radians(phi_deg)) * 0.5
    else:
        tau_s = gamma_s * bury / 2.0 * math.tan(math.radians(phi_deg))
        R_slide = (math.pi * width * bury * max(tau_s, 5.0)) * 0.6 + gamma_s * width * width * bury * 0.3
    K_slide = _ratio_or_fail(R_slide, F_slide, "地锚水平分力 F_slide")
    checks = [
        check_le("卷扬机额定牵引力利用率", F_run / winch_rated, 1.0, "-"),
        check_ge("钢丝绳跑绳安全系数", Ks_rope, 6.0, "-"),
        check_ge("地锚抗拔安全系数", K_anchor, Kreq, "-"),
        check_ge("地锚抗滑移安全系数", K_slide, Kreq, "-"),
    ]
    return CalcResult(
        "safety.ground_anchor_winch", "safety", f"滑轮组卷扬机与{'卧式' if atype == 'horizontal' else '桩式'}地锚验算",
        ["JGJ 276-2012", "JGJ/T 187-2019"],
        [f"滑轮组倍率 {nb}、综合效率 η={eta:g}，跑绳拉力 F=W/(n·η)，钢丝绳破断 {Fb:g}kN、安全系数 {Ks_rope:.3f}≥6.0；地锚{'卧式土块自重+被动土压' if atype == 'horizontal' else '桩周摩阻+自重'}筛查，"
         f"安全系数≥{Kreq:g}；牵引角 30° 水平分力取 F·cos30°，抗滑为被动土压+摩阻独立计算（非抗拔退化比）；正式设计须按地锚构造与土层复核。"],
        dict(params),
        {"F_run_kN": F_run, "F_anchor_kN": F_anchor, "R_anchor_kN": R_anchor, "R_slide_kN": R_slide,
         "Ks_rope": Ks_rope, "K_anchor": K_anchor, "K_slide": K_slide, "Ka": Ka, "Kp": Kp,
         "Fb_kN": Fb, "required_safety": Kreq, "winch_util": F_run / winch_rated, **review_fields(False)},
        checks,
    )


__all__ = [
    "tower_crane_pile",
    "tower_crane_crossbeam",
    "tower_crane_attachment",
    "hoist_foundation",
    "dual_crane_lift",
    "ground_anchor_winch",
]
