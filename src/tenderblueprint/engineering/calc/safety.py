"""施工安全与临时结构计算（C3-1，JGJ 130/231/162、GB 50496 等）。

公式均为可手算的规范筛查模型（假设中逐项声明适用边界）；
稳定系数采用 GB 50017 b 类曲线近似，正式设计须按规范表格复核。
"""
from __future__ import annotations

import math

from ..materials import get_section, get_wire_rope, get_steel_grade, get_tie_bolt
from .base import CalcResult, EngineeringCalcError, check_ge, check_le, opt_finite, phi_stability, positive, ranged, reject_unknown, req_finite, req_str


def _phi(lam: float, fy_MPa: float = 235.0) -> float:
    return phi_stability(lam, fy_MPa)


def scaffold_fastener(params: dict) -> CalcResult:
    reject_unknown(params, {"height_m", "step_m", "longitudinal_spacing_m", "transverse_spacing_m", "tube_spec", "tie_spacing_m", "vertical_load_kN_per_m2", "wind_pressure_kPa", "foundation_capacity_kPa", "gk_kN_per_m"})
    h = positive(params, "height_m"); step = positive(params, "step_m")
    la = positive(params, "longitudinal_spacing_m"); lb = positive(params, "transverse_spacing_m")
    spec = req_str(params, "tube_spec")
    q = positive(params, "vertical_load_kN_per_m2")
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负")
    gk = opt_finite(params, "gk_kN_per_m", 0.35)
    if gk < 0:
        raise EngineeringCalcError("param_negative", "gk_kN_per_m 不得为负")
    tie_h = opt_finite(params, "tie_spacing_m", 2 * step)
    if tie_h <= 0:
        raise EngineeringCalcError("param_not_positive", "tie_spacing_m 必须为正")
    fak = positive(params, "foundation_capacity_kPa") if "foundation_capacity_kPa" in params else 120.0
    sec = get_section(spec)
    A = sec["A_cm2"] * 100; I = sec["Ix_cm4"] * 1e4; W = sec["Wx_cm3"] * 1e3
    E = 206000.0; f = 205.0
    # 量纲分离：小横杆线荷载 w1 = q(面荷载)*la(纵距) + gk(线荷载,单位荷载已含间距口径)；
    # 作业层活载只取同时作业层数（双排按 2 层，JGJ 130 构造口径），结构自重按全高累计。
    operate_layers = 2
    w1_Nm = (q * la * operate_layers + gk) * 1000  # N/m 小横杆均布
    M1 = w1_Nm * lb ** 2 / 8  # N·m
    sig1 = M1 * 1000 / W  # N·mm / mm3 = MPa
    w_Nmm = w1_Nm / 1000.0; Lmm = lb * 1000
    defl1 = 5 * w_Nmm * Lmm ** 4 / (384 * E * I)
    levels = math.ceil(h / step)
    # 立杆轴力：上部作业层活载按同时作业层经双排分摊 + 全高自重累计（0.4kN/层近似）
    N = (q * la * lb * operate_layers / 2 + 0.4 * levels + gk * levels * la) * 1000
    lam = (step * 1000) / (sec["ix_cm"] * 10) * 1.7
    phi = _phi(lam, 235.0)
    Ncap = phi * A * f
    Nlw = w0 * 1000 * tie_h * la * 1.5 / 1000  # kN 风荷载连墙件轴力
    Rw = Nlw + 3.0  # JGJ 130: Nlw+3.0 <= 8.0 kN（扣件抗滑移口径）
    pbase = N / 1000 / 0.15
    checks = [
        check_le("小横杆抗弯强度", sig1, f, "MPa"),
        check_le("小横杆挠度", defl1, lb_m_limit(lb), "mm"),
        check_le("立杆长细比", lam, 210, "-"),
        check_le("立杆稳定承载力(N)", N, Ncap, "N"),
        check_le("连墙件轴力Nlw+3(kN)", Rw, 8.0, "kN"),
        check_le("地基承载力(kPa)", pbase, fak, "kPa"),
    ]
    return CalcResult("safety.scaffold_fastener", "safety", "扣件式落地脚手架验算",
        ["JGJ 130-2011", "GB 55023-2022", "GB 50017-2017"],
        ["简支小横杆模型；立杆稳定系数近似 b 类曲线筛查，正式设计须查 GB 50017 表格并考虑风组合与偏心。",
         f"管材 {spec} A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 ix={sec['ix_cm']}cm。"],
        dict(params), {"M_small_Nm": M1, "sigma_small_MPa": sig1, "deflection_small_mm": defl1, "N_kN": N / 1000, "lambda": lam, "phi": phi, "Ncap_kN": Ncap / 1000, "tie_kN": Rw / 1000, "pbase_kPa": pbase}, checks)


def lb_m_limit(lb_m: float) -> float:
    return lb_m * 1000 / 150


def scaffold_disklock(params: dict) -> CalcResult:
    reject_unknown(params, {"height_m", "step_m", "tube_spec", "axial_load_kN", "wind_pressure_kPa", "leveling_jack_capacity_kN", "width_m"})
    h = positive(params, "height_m"); step = positive(params, "step_m")
    spec = req_str(params, "tube_spec")
    N = positive(params, "axial_load_kN") * 1000
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负")
    cap_jack = opt_finite(params, "leveling_jack_capacity_kN", 30.0)
    if cap_jack <= 0:
        raise EngineeringCalcError("param_not_positive", "leveling_jack_capacity_kN 必须为正")
    width_m = positive(params, "width_m") if "width_m" in params else 3.0
    sec = get_section(spec)
    A = sec["A_cm2"] * 100; ix = sec["ix_cm"] * 10
    # 支撑架计算长度系数 mu：按 JGJ/T 231 盘扣支撑架取 mu=1.5（顶部自由端/扫地杆构造筛查口径）
    mu = 1.5
    lam = mu * (step * 1000) / ix
    phi = _phi(lam, 355.0)
    f = 300.0
    Ncap = phi * A * f
    ratio = h / width_m
    M_over = w0 * width_m * h * h / 2  # kN·m: w0(kPa)*受风面积(width*h)*形心高(h/2)
    M_res = (N / 1000) * (width_m / 2)
    checks = [
        check_le("立杆长细比", lam, 150, "-"),
        check_le("立杆稳定承载力(kN)", N / 1000, Ncap / 1000, "kN"),
        check_le("可调托撑轴力(kN)", N / 1000, cap_jack, "kN"),
        check_le("高宽比", ratio, 3.0, "-"),
        check_le("风倾覆力矩(kN·m)", M_over, M_res, "kN·m"),
    ]
    return CalcResult("safety.scaffold_disklock", "safety", "盘扣式支撑架验算",
        ["JGJ/T 231-2021", "GB 55023-2022"],
        [f"管材 {spec}；计算长度系数 mu=1.5（盘扣支撑架筛查口径），长细比限值 150；高宽比与抗倾覆按布置宽度 {width_m}m 复核。"],
        dict(params), {"lambda": lam, "phi": phi, "Ncap_kN": Ncap / 1000, "height_width_ratio": ratio}, checks)


def cantilever_scaffold(params: dict) -> CalcResult:
    reject_unknown(params, {"section_spec", "cantilever_length_m", "anchor_length_m", "load_kN_per_m", "rope_diameter_mm", "rope_angle_deg", "floor_thickness_mm", "concrete_grade"})
    spec = req_str(params, "section_spec")
    L = positive(params, "cantilever_length_m"); La = positive(params, "anchor_length_m")
    w = positive(params, "load_kN_per_m") * 1000
    rope_d = positive(params, "rope_diameter_mm")
    ang = ranged(params, "rope_angle_deg", 1, 89)
    sec = get_section(spec)
    W = sec["Wx_cm3"] * 1e3; I = sec["Ix_cm4"] * 1e4; A = sec["A_cm2"] * 100
    grade = get_steel_grade("Q235B", 16)
    f = grade["f_MPa"]; E = 206000.0
    M = w * L ** 2 / 2  # N·m
    sig = M * 1000 / W  # MPa
    V = w * L
    defl = (w / 1000) * (L * 1000) ** 4 / (8 * E * I)
    theta = math.radians(ang)
    T = (w * L / 2) / math.sin(theta) / 1000
    rope = get_wire_rope(rope_d)
    Fb = rope["breaking_force_kN"]
    K = Fb / T if T > 0 else 0
    # 杠杆平衡：尾部锚筋上拔力 = M/La（M 为支座负弯矩 N·m -> kN）
    N_anchor = M / La / 1000
    # 拉环钢筋抗拉设计值按规范取 50 MPa（拉环构造口径，偏安全；原 215 MPa 虚高）
    f_anchor = 50.0
    Ncap_anchor = 2 * (math.pi * 20 ** 2 / 4) * f_anchor / 1000  # kN, 双肢Φ20
    # 工字钢抗剪用腹板面积 h*tw（便于审查复核），非全截面 A
    Aw_mm2 = sec["h_mm"] * sec["tw_mm"]
    checks = [
        check_le("悬挑梁抗弯强度", sig, f, "MPa"),
        check_le("悬挑梁挠度", defl, L * 1000 / 250, "mm"),
        check_le("腹板抗剪利用率", V / (Aw_mm2 * 0.577 * f), 1.0, "-"),
        check_ge("钢丝绳安全系数", K, 6.0, "-"),
        check_le("锚筋抗拉(kN)", N_anchor, Ncap_anchor, "kN"),
        check_ge("锚固长度构造比 La/L", La / L, 1.25, "-"),
    ]
    return CalcResult("safety.cantilever_scaffold", "safety", "型钢悬挑脚手架/卸料平台验算",
        ["JGJ 130-2011", "GB 50017-2017", "GB/T 20118"],
        [f"型钢 {spec}，锚固段 {La}m（JGJ 130 构造要求 La≥1.25L 由校核项把关）；锚筋上拔力按杠杆平衡 M/La，双肢 Φ20 拉环设计值 50 MPa；钢丝绳安全系数≥6（卸料平台≥8 时另行收紧）。",
         f"绳径 {rope_d}mm 破断力 {Fb}kN。"],
        dict(params), {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "rope_T_kN": T, "rope_K": K, "anchor_N_kN": N_anchor, "anchor_cap_kN": Ncap_anchor},
        checks)


def formwork(params: dict) -> CalcResult:
    reject_unknown(params, {"concrete_density_kN_m3", "pouring_speed_m_h", "temperature_C", "panel_thickness_mm", "panel_fm_MPa", "panel_E_MPa", "tie_spec", "tie_spacing_m", "member_spacing_m", "pouring_height_m"})
    gamma = opt_finite(params, "concrete_density_kN_m3", 24.0)
    if gamma <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正")
    v = positive(params, "pouring_speed_m_h"); T = ranged(params, "temperature_C", -10, 50)
    h_pour = positive(params, "pouring_height_m") if "pouring_height_m" in params else 3.0
    t = opt_finite(params, "panel_thickness_mm", 18.0)
    if t <= 0:
        raise EngineeringCalcError("param_not_positive", "panel_thickness_mm 必须为正")
    fm = opt_finite(params, "panel_fm_MPa", 15.0); E = opt_finite(params, "panel_E_MPa", 6000.0)
    if fm <= 0 or E <= 0:
        raise EngineeringCalcError("param_not_positive", "面板强度/弹性模量必须为正")
    tie_spec = params.get("tie_spec", "M12")
    if not isinstance(tie_spec, str) or not tie_spec.strip():
        raise EngineeringCalcError("missing_param", "tie_spec 必须为非空字符串")
    s = positive(params, "tie_spacing_m") if "tie_spacing_m" in params else 0.6
    sm = positive(params, "member_spacing_m") if "member_spacing_m" in params else 0.3
    bolt = get_tie_bolt(tie_spec)
    # JGJ 162-2008 初凝时间 t0=200/(T+15)，T>-15（T=-10 时 t0=40h 有限）
    t0 = 200.0 / (T + 15.0)
    F1 = 0.22 * gamma * t0 * 1.15 * math.sqrt(v)
    F2 = gamma * h_pour
    F_kPa = min(F1, F2)
    F = F_kPa * 1000  # N/m2
    W = 1000 * t * t / 6  # mm3 per m width
    Mpanel_Nm = F * sm ** 2 / 8
    sig = Mpanel_Nm * 1000 / W
    Ipanel = 1000 * t ** 3 / 12
    # 1000mm 宽板条线荷载：q = F(N/m2)*1m = F N/m -> N/mm 除以 1000
    q_Nmm = F / 1e3
    defl = 5 * q_Nmm * (sm * 1000) ** 4 / (384 * E * Ipanel)
    Nt = F * s * s / 1000
    cap = bolt["tensile_design_N"] / 1000
    checks = [
        check_le("面板抗弯强度", sig, fm, "MPa"),
        check_le("面板挠度(mm)", defl, sm * 1000 / 400, "mm"),
        check_le("对拉螺栓拉力(kN)", Nt, cap, "kN"),
        check_le("侧压力(kPa)", F_kPa, 60.0, "kPa"),
    ]
    return CalcResult("safety.formwork", "safety", "模板体系验算",
        ["JGJ 162-2008"],
        [f"侧压力按 JGJ 162-2008（β1=1.0, β2=1.15, t0=200/(T+15)，有效压头上限 {h_pour}m）；面板 {t}mm，{tie_spec} 设计值 {cap}kN。"],
        dict(params), {"F_kPa": F_kPa, "t0_h": t0, "sigma_panel_MPa": sig, "deflection_mm": defl, "tie_N_kN": Nt}, checks)


def tower_crane_foundation(params: dict) -> CalcResult:
    reject_unknown(params, {"foundation_length_m", "foundation_width_m", "foundation_depth_m", "vertical_load_kN", "moment_kNm", "horizontal_load_kN", "soil_capacity_kPa", "concrete_density_kN_m3"})
    B = positive(params, "foundation_length_m"); bw = positive(params, "foundation_width_m"); d = positive(params, "foundation_depth_m")
    Nv = req_finite(params, "vertical_load_kN"); M = req_finite(params, "moment_kNm")
    H = opt_finite(params, "horizontal_load_kN", 0.0)
    fak = positive(params, "soil_capacity_kPa")
    gamma_c = opt_finite(params, "concrete_density_kN_m3", 25.0)
    if gamma_c <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正")
    Wfound = B * bw * d * gamma_c
    Ntot = Nv + Wfound
    if Ntot <= 0:
        raise EngineeringCalcError("param_out_of_range", "总竖向力须为正（基础自重已计入）")
    # 基底弯矩计入水平力对基底的力矩（按短边方向校核偏心）
    Mtot = abs(M) + abs(H) * d
    Bshort = min(B, bw)
    e = Mtot / Ntot
    A = B * bw
    if e <= Bshort / 6:
        pmax = Ntot / A * (1 + 6 * e / Bshort)
        pmin = Ntot / A * (1 - 6 * e / Bshort)
    else:
        # 三角形压力分布（e>B/6 脱开段）：a=3*(Bshort/2-e)，pmax=2*Ntot/(a*b_long)，pmin=0
        a_tri = 3 * (Bshort / 2 - e)
        b_long = max(B, bw)
        pmax = 2 * Ntot / (a_tri * b_long) if a_tri > 0 else float("inf")
        pmin = 0.0
    Mot = Mtot
    Kot = (Ntot * Bshort / 2) / Mot if Mot else 99.0
    checks = [check_le("基底最大压力(kPa)", pmax, fak, "kPa"), check_le("偏心距(m)", e, Bshort / 6, "m"), check_ge("抗倾覆安全系数", Kot, 1.5, "-")]
    if pmin < 0:
        checks.append(check_le("基底脱开压力(kPa)", abs(pmin), 0.15 * (Ntot / A), "kPa"))
    else:
        checks.append(check_ge("基底最小压力(kPa)", pmin, 0.0, "kPa"))
    return CalcResult("safety.tower_crane_foundation", "safety", "塔吊天然地基基础验算",
        ["JGJ/T 187-2019"],
        ["矩形基础基底压力：e≤B/6 用线弹性公式，e>B/6 用三角形压力分布（a=3(B/2-e)）；弯矩计入水平力 H·d；按短边校核。冲切与配筋须按结构计算复核。"],
        dict(params), {"W_found_kN": Wfound, "pmax_kPa": pmax, "pmin_kPa": pmin, "e_m": e, "K_ot": Kot}, checks)


def excavation_dewatering(params: dict) -> CalcResult:
    reject_unknown(params, {"excavation_depth_m", "soil_unit_weight_kN_m3", "soil_friction_deg", "groundwater_depth_m", "aquifer_thickness_m", "permeability_m_d", "pit_length_m", "pit_width_m", "well_capacity_m3_d"})
    H = positive(params, "excavation_depth_m"); gam = positive(params, "soil_unit_weight_kN_m3")
    phi = ranged(params, "soil_friction_deg", 0, 60)
    gw = positive(params, "groundwater_depth_m"); m = positive(params, "aquifer_thickness_m")
    k = positive(params, "permeability_m_d")
    L = positive(params, "pit_length_m"); Wd = positive(params, "pit_width_m")
    qw = positive(params, "well_capacity_m3_d") if "well_capacity_m3_d" in params else 500.0
    if gw >= H:
        raise EngineeringCalcError("param_out_of_range", "地下水位须高于坑底（降水场景）；gw>=H 时无需降水校核")
    Ka = math.tan(math.radians(45 - phi / 2)) ** 2
    Kp = 1 / Ka if Ka else 99.0
    pa = gam * H * Ka
    pp = gam * H * Kp
    # 饱和厚度：水位至含水层底，简化取 m 中在水位以下部分；目标降至坑底下 0.5
    H0 = m
    s_required = H - gw + 0.5  # 未截断所需降深（校核项用此值，避免截断恒真）
    s_target = min(s_required, H0 * 0.9)
    if s_target <= 0:
        raise EngineeringCalcError("param_out_of_range", "降水深度组合不合理")
    R = 2 * s_target * math.sqrt(k * H0)
    r = 0.29 * (L + Wd)
    num = math.pi * k * (H0 ** 2 - (H0 - s_target) ** 2)
    den = math.log((R + r) / r)
    Q = num / den if den > 0 else 0.0
    n_wells = math.ceil(Q / qw) if qw > 0 else 99
    checks = [
        check_le("主动土压力(kPa)", pa, gam * H, "kPa"),
        check_le("总涌水量(m3/d, ceil井数能力)", Q, n_wells * qw, "m3/d"),
        check_le("主动土压系数", Ka, 1.0, "-"),
        # 降水深度占比校核未截断降深：s_required/H0 超 0.9 时完整井近似失效 -> 超限
        check_le("所需降深/含水厚度(未截断)", s_required / H0, 0.9, "-"),
        check_le("所需井数上限(口)", float(n_wells), 60.0, "口"),
    ]
    return CalcResult("safety.excavation_dewatering", "safety", "基坑土压力与井点降水估算",
        ["JGJ 120-2012"],
        ["朗肯土压力（水平面、无粘性近似）；大井法涌水量为无压完整井近似，R 与 r 按经验式，正式设计须按地勘水文地质参数复核。"],
        dict(params), {"Ka": Ka, "Kp": Kp, "pa_kPa": pa, "pp_kPa": pp, "Q_m3_d": Q, "R_m": R, "r_m": r, "n_wells": n_wells, "s_target_m": s_target}, checks)


def mass_concrete_thermal(params: dict) -> CalcResult:
    reject_unknown(params, {"cement_per_m3_kg", "cement_heat_kJ_kg", "concrete_density_kg_m3", "specific_heat_kJ_kgK", "curing_days", "inlet_temp_C", "ambient_temp_C", "thickness_m", "insulation_lambda", "insulation_thickness_m"})
    C = positive(params, "cement_per_m3_kg"); Qh = positive(params, "cement_heat_kJ_kg")
    rho = positive(params, "concrete_density_kg_m3"); c = positive(params, "specific_heat_kJ_kgK")
    Tin = ranged(params, "inlet_temp_C", 0, 40); Tamb = ranged(params, "ambient_temp_C", -20, 50)
    thick = positive(params, "thickness_m")
    lam_i = positive(params, "insulation_lambda") if "insulation_lambda" in params else 0.04
    ti = positive(params, "insulation_thickness_m") if "insulation_thickness_m" in params else 0.05
    days = positive(params, "curing_days") if "curing_days" in params else 7.0
    dT_ad = C * Qh / (rho * c)
    Tmax = Tin + dT_ad * 0.75
    Rins = ti / lam_i
    Rconc = thick / 2.8
    dTsurf = (Tmax - Tamb) / (1 + Rins / max(Rconc, 1e-9))
    trate = abs(Tmax - Tin) / days
    checks = [
        check_le("里表温差(℃)", dTsurf, 25.0, "℃"),
        check_le("中心最高温度(℃)", Tmax, 70.0, "℃"),
        check_le("降温速率(℃/d)", trate, 2.0, "℃/d"),
    ]
    return CalcResult("safety.mass_concrete_thermal", "safety", "大体积混凝土温控验算",
        ["GB 50496-2018"],
        ["绝热温升 = C·Q/(ρ·c)；中心温度取 0.75 散热折减、里表温差按热阻分压筛查，正式温控须做数值模拟与测温方案。"],
        dict(params), {"dT_adiabatic_C": dT_ad, "Tmax_C": Tmax, "dT_inout_C": dTsurf, "cooling_rate_C_d": trate, "R_ins": Rins}, checks)


def winter_concrete_thermal(params: dict) -> CalcResult:
    reject_unknown(params, {"water_per_m3_kg", "cement_per_m3_kg", "aggregate_temp_C", "water_temp_C", "ambient_temp_C", "placement_temp_limit_C", "insulation_lambda", "insulation_thickness_m"})
    W_ = positive(params, "water_per_m3_kg"); C = positive(params, "cement_per_m3_kg")
    Tagg = ranged(params, "aggregate_temp_C", -30, 60); Tw = ranged(params, "water_temp_C", 0, 80)
    Tamb = ranged(params, "ambient_temp_C", -30, 20)
    lam_i = positive(params, "insulation_lambda") if "insulation_lambda" in params else 0.04
    ti = positive(params, "insulation_thickness_m") if "insulation_thickness_m" in params else 0.05
    lim = opt_finite(params, "placement_temp_limit_C", 5.0)
    msa = 1800.0
    # JGJ/T 104-2011 附录 B：水比热 4.2 kJ/(kg·K) 须计入（与骨料比热 0.92 同口径分子分母同步）
    T0 = (0.92 * (C * 15 + msa * Tagg) + 4.2 * W_ * Tw) / (0.92 * (C + msa) + 4.2 * W_)
    Tplace = Tamb + (T0 - Tamb) * 0.85
    Rins = ti / lam_i
    Rreq = 1.5
    checks = [
        check_ge("入模温度(℃)", Tplace, lim, "℃"),
        check_ge("保温热阻(m2K/W)", Rins, Rreq, "m2K/W"),
        check_le("出机温度上限(℃)", T0, 35.0, "℃"),
    ]
    return CalcResult("safety.winter_concrete_thermal", "safety", "冬期施工混凝土热工验算",
        ["JGJ/T 104-2011"],
        ["出机温度为骨料/水加权近似，入模取 0.85 衰减筛查；热阻下限 1.5 m2K/W 为筛查值，正式须按综合蓄热法与结构厚度复核。"],
        dict(params), {"T0_C": T0, "Tplace_C": Tplace, "R_ins": Rins}, checks)


def hoisting_rigging(params: dict) -> CalcResult:
    reject_unknown(params, {"lifted_weight_kN", "sling_legs", "sling_angle_deg", "rope_diameter_mm", "crane_capacity_kN", "outrigger_area_m2", "ground_capacity_kPa", "rope_safety_factor", "dynamic_factor"})
    W = positive(params, "lifted_weight_kN")
    n_raw = req_finite(params, "sling_legs")
    if int(n_raw) != n_raw or not (1 <= int(n_raw) <= 8):
        raise EngineeringCalcError("param_out_of_range", "sling_legs 须为 1-8 的整数")
    n = int(n_raw)
    ang = ranged(params, "sling_angle_deg", 5, 90)
    rope_d = positive(params, "rope_diameter_mm")
    cap_crane = positive(params, "crane_capacity_kN") if "crane_capacity_kN" in params else W * 1.5
    Aout = positive(params, "outrigger_area_m2") if "outrigger_area_m2" in params else 1.0
    fak = positive(params, "ground_capacity_kPa") if "ground_capacity_kPa" in params else 150.0
    theta = math.radians(ang)
    Kreq = opt_finite(params, "rope_safety_factor", 6.0)
    if Kreq <= 0:
        raise EngineeringCalcError("param_not_positive", "rope_safety_factor 必须为正")
    kdyn = opt_finite(params, "dynamic_factor", 1.1)
    if kdyn <= 0:
        raise EngineeringCalcError("param_not_positive", "dynamic_factor 必须为正")
    # 多肢不均衡系数（≥3 肢取 1.1，2 肢取 1.0 筛查口径）
    kimb = 1.1 if n >= 3 else 1.0
    Tleg = W * kdyn * kimb / (n * math.sin(theta))
    rope = get_wire_rope(rope_d)
    Fb = rope["breaking_force_kN"]
    K = Fb / Tleg if Tleg else 0
    p = (W * 1.3 / 4) / Aout
    checks = [
        check_le("单肢索具拉力(kN)", Tleg, Fb / Kreq, "kN"),
        check_ge("钢丝绳安全系数", K, Kreq, "-"),
        check_le("吊装荷载(kN)", W, cap_crane, "kN"),
        check_le("支腿接地比压(kPa)", p, fak, "kPa"),
        check_le("索具角度放大系数", 1 / math.sin(theta), 1 / math.sin(math.radians(30)), "-"),
    ]
    return CalcResult("safety.hoisting_rigging", "safety", "起重吊装索具与地基验算",
        ["JGJ 276-2012", "GB/T 20118"],
        [f"绳径 {rope_d}mm 破断力 {Fb}kN，安全系数默认≥{Kreq:g}（JGJ 276 可配置）；动载 ×{kdyn:g}、多肢不均衡 ×{kimb:g} 已计入单肢拉力。"],
        dict(params), {"Tleg_kN": Tleg, "rope_K": K, "p_kPa": p, "k_dyn": kdyn, "k_imb": kimb}, checks)
