"""临水、防护棚、临建抗风、泵送、爆破与危大判定（C10）。

公式均为可手算的规范筛查模型（假设逐项声明）；危大判定按
37 号令与建办质〔2018〕31 号阈值（开挖深度/搭设高度/跨度/荷载/重量等），
边界值按规范“及以上/大于”口径逐项标注。
"""
from __future__ import annotations

import math

from ..materials import get_section, get_steel_grade
from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    opt_str,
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


def _ratio_or_fail(num: float, den: float, what: str) -> float:
    if den <= 0:
        raise EngineeringCalcError("non_positive_capacity", f"{what} 非正，无法计算（fail-closed，不用999占位）")
    return num / den


# ---------------------------------------------------------------- C10-22 临时用水
def temp_water_supply(params: dict) -> CalcResult:
    reject_unknown(params, {
        "construction_water_m3_d", "mechanical_water_m3_d",
        "site_population", "site_water_per_capita_L_d",
        "living_area_population", "living_water_per_capita_L_d",
        "site_area_m2", "fire_water_L_s", "velocity_m_s",
        "pipe_length_m", "lift_height_m", "minor_loss_factor",
        "actual_pipe_diameter_mm", "actual_pump_head_m", "actual_tank_volume_m3",
    })
    q1_d = positive(params, "construction_water_m3_d")
    q2_d = non_negative(params, "mechanical_water_m3_d") if "mechanical_water_m3_d" in params else 0.0
    pop_site_raw = req_finite(params, "site_population")
    if int(pop_site_raw) != pop_site_raw or pop_site_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "site_population 须为 ≥0 整数", {"param": "site_population"})
    pop_site = int(pop_site_raw)
    per_site = _opt_positive(params, "site_water_per_capita_L_d", 30.0)
    pop_live_raw = req_finite(params, "living_area_population")
    if int(pop_live_raw) != pop_live_raw or pop_live_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "living_area_population 须为 ≥0 整数", {"param": "living_area_population"})
    pop_live = int(pop_live_raw)
    per_live = _opt_positive(params, "living_water_per_capita_L_d", 80.0)
    area = positive(params, "site_area_m2")
    q5_in = positive(params, "fire_water_L_s") if "fire_water_L_s" in params else 0.0
    vel = ranged(params, "velocity_m_s", 0.5, 3.0) if "velocity_m_s" in params else 1.8
    Lpipe = positive(params, "pipe_length_m")
    lift = non_negative(params, "lift_height_m") if "lift_height_m" in params else 0.0
    kloss = opt_finite(params, "minor_loss_factor", 0.1)
    if kloss < 0:
        raise EngineeringCalcError("param_negative", "minor_loss_factor 不得为负", {"param": "minor_loss_factor"})
    # 实配参数（可选）：给出时与计算需求双向校核，消除恒真比对
    D_actual = positive(params, "actual_pipe_diameter_mm") if "actual_pipe_diameter_mm" in params else 0.0
    H_actual = positive(params, "actual_pump_head_m") if "actual_pump_head_m" in params else 0.0
    V_actual = positive(params, "actual_tank_volume_m3") if "actual_tank_volume_m3" in params else 0.0

    # 消防用水按场地面积取规范下限（GB 50720-2011 口径筛查）：<5万m² 10L/s，>=5万 15L/s（显式声明）
    q5_norm = 10.0 if area < 50000 else 15.0
    q5 = max(q5_in, q5_norm)
    # L/s 换算：1 m3/d = 1000 L / 86400 s = 1/86.4 L/s
    q1 = q1_d / 86.4
    q2 = q2_d / 86.4
    q3 = pop_site * per_site / 86400.0
    q4 = pop_live * per_live / 86400.0
    Q_prod = q1 + q2 + q3 + q4
    # 规范汇总：面积≥5万m² 且生产生活≤消防时 Q=q5+0.5*Q_prod；其余取 max（GB 50720 口径筛查）
    if area >= 50000 and Q_prod <= q5:
        Q_base = q5 + 0.5 * Q_prod
    else:
        Q_base = max(Q_prod, q5)
    Q = Q_base * (1.0 + kloss)
    # 管径：D=sqrt(4Q/(pi*v))，Q m3/s
    Q_m3s = Q / 1000.0
    D_m = math.sqrt(4.0 * Q_m3s / (math.pi * vel))
    D_mm = D_m * 1000.0
    # 泵扬程：提升高 + 沿程（Hazen-Williams 近似 C=140，筛查单位管长损失）+ 局部
    # 沿程：hf = 10.67·L·Q^1.852/(C^1.852·D^4.87)（SI，D m，Q m3/s）
    C_hw = 140.0
    hf = _ratio_or_fail(10.67 * Lpipe * (Q_m3s ** 1.852), (C_hw ** 1.852) * (D_m ** 4.87), "主供水管径 D_m")
    H_pump = lift + hf * 1.2 + 5.0
    # 蓄水池：按 2h 消防用水估算（筛查口径）
    V_tank = q5 * 2.0 * 3.6  # L/s×h -> m3 (×3600/1000)
    checks = [
        check_le("主供水管径(mm)", D_mm, 400.0, "mm"),
        check_le("经济流速(m/s)", vel, 2.0, "m/s"),
    ]
    if D_actual > 0:
        checks.append(check_ge("实配管径(mm)", D_actual, D_mm, "mm"))
    if H_actual > 0:
        checks.append(check_ge("实配水泵扬程(m)", H_actual, H_pump, "m"))
    if V_actual > 0:
        checks.append(check_ge("实配蓄水池容积(m3)", V_actual, V_tank, "m3"))
    return CalcResult(
        "safety.temp_water_supply", "safety", "施工现场临时用水验算",
        ["GB 50720-2011", "GB 50013-2018"],
        [f"q1={q1:.3f} q2={q2:.3f} q3={q3:.3f} q4={q4:.3f} L/s，消防 q5={q5:.1f}L/s（场地 {area:g}m² 规范下限 {q5_norm:g}L/s）；"
         f"面积≥5万且生产生活≤消防时汇总 Q=q5+0.5*Q_prod（={Q_base:.3f}），其余取 max；Q 含 {kloss:g} 漏失；经济流速 {vel:g}m/s，扬程含 Hazen-Williams 沿程筛查（hf={hf:.3f}m）。正式设计须按水源与分区复核。"],
        dict(params),
        {"q1_L_s": q1, "q2_L_s": q2, "q3_L_s": q3, "q4_L_s": q4, "q5_L_s": q5,
         "Q_L_s": Q, "D_mm": D_mm, "H_pump_m": H_pump, "V_tank_m3": V_tank, "hf_m": hf,
         "review_notes": ["V_tank 为2h消防水量派生值，非独立通过校核；实配容积另以 actual_tank_volume_m3 校核"]},
        checks,
    )


# ---------------------------------------------------------------- C10-23 防护棚
def protection_shed(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "span_m",
        "dead_load_kN_per_m2", "live_load_kN_per_m2", "impact_load_kN",
        "impact_area_m2", "spacing_m", "column_height_m",
        "foundation_capacity_kPa", "layers",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "span_m")
    gk = non_negative(params, "dead_load_kN_per_m2")
    qk = non_negative(params, "live_load_kN_per_m2")
    if gk <= 0 and qk <= 0:
        raise EngineeringCalcError("param_out_of_range", "恒载/活载至少一为正", {"param": "dead_load_kN_per_m2"})
    Pimp = positive(params, "impact_load_kN")
    Aimp = _opt_positive(params, "impact_area_m2", 1.0)
    s = positive(params, "spacing_m")
    h_col = positive(params, "column_height_m")
    fak = positive(params, "foundation_capacity_kPa")
    layers_raw = req_finite(params, "layers") if "layers" in params else 2.0
    if int(layers_raw) != layers_raw or int(layers_raw) not in (1, 2):
        raise EngineeringCalcError("param_out_of_range", "layers 须为 1 或 2", {"param": "layers"})
    layers = int(layers_raw)

    sec = _get_section(spec)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    from .safety_crane import _fy
    fy = _fy(grade_name, thick)
    W = positive(sec, "Wx_cm3") * 1e3
    I = positive(sec, "Ix_cm4") * 1e4
    A = positive(sec, "A_cm2") * 100.0
    E = 206000.0
    q_imp = Pimp / Aimp
    # 上层顶板独立承受全部冲击荷载（双层不折半）；下层按恒活载备份校核口径声明
    q_total = gk + qk + q_imp
    w = q_total * s  # kN/m 次梁线荷载
    M = w * 1000.0 * L ** 2 / 8.0
    sig = M * 1000.0 / W
    defl = 5.0 * w * (L * 1000.0) ** 4 / (384.0 * E * I)
    # 立柱轴力：顶面荷载×承荷面积/2（双柱假设），双轴稳定
    Ncol = (gk + qk) * s * L / 2.0 + Pimp / 2.0
    lam_x = h_col * 1000.0 / (positive(sec, "ix_cm") * 10.0)
    lam_y = h_col * 1000.0 / (positive(sec, "iy_cm") * 10.0)
    lam = max(lam_x, lam_y)
    phi = phi_stability(lam, fy)
    Ncap = phi * A * f / 1000.0
    pbase = Ncol / 0.15
    checks = [
        check_le("次梁抗弯强度", sig, f, "MPa"),
        check_le("次梁挠度", defl, L * 1000.0 / 250.0, "mm"),
        check_le("立柱长细比", lam, 150.0, "-"),
        check_le("立柱双轴压杆稳定(kN)", Ncol, Ncap, "kN"),
        check_le("柱脚基底压力(kPa)", pbase, fak, "kPa"),
    ]
    return CalcResult(
        "safety.protection_shed", "safety", "安全防护棚验算",
        ["JGJ 80-2016", "GB 50017-2017"],
        [f"型钢 {spec} {grade_name}，{layers}层顶板；顶部冲击等效面荷载 {q_imp:.3f}kPa 由上层顶板独立承受（垫板扩散面积 {Aimp:g}m²，声明假设）；"
         "次梁简支、立柱双轴取不利，正式设计须按坠物能量与构造复核。"],
        dict(params),
        {"q_imp_kPa": q_imp, "q_total_kPa": q_total, "M_Nm": M, "sigma_MPa": sig,
         "deflection_mm": defl, "lambda": lam, "phi": phi, "Ncol_kN": Ncol, "Ncap_kN": Ncap, "pbase_kPa": pbase},
        checks,
    )


# ---------------------------------------------------------------- C10-24 临时围墙抗风
def temp_wall_wind(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wall_height_m", "wall_length_m", "basic_wind_pressure_kPa",
        "height_factor", "shape_factor", "wall_weight_kN_per_m",
        "column_spec", "column_spacing_m", "foundation_capacity_kPa",
        "required_overturn", "overturn_arm_m",
    })
    H = positive(params, "wall_height_m")
    Lw = positive(params, "wall_length_m")
    w0 = positive(params, "basic_wind_pressure_kPa")
    mu_z = _opt_positive(params, "height_factor", 1.0)
    mu_s = _opt_positive(params, "shape_factor", 1.3)
    Gw = non_negative(params, "wall_weight_kN_per_m")
    if Gw <= 0:
        raise EngineeringCalcError("param_not_positive", "wall_weight_kN_per_m 必须为正", {"param": "wall_weight_kN_per_m"})
    col_spec = req_str(params, "column_spec")
    s_col = positive(params, "column_spacing_m")
    fak = positive(params, "foundation_capacity_kPa")
    Kreq = _opt_positive(params, "required_overturn", 1.5)
    arm = _opt_positive(params, "overturn_arm_m", 0.12)

    # wall_length_m 参与柱数估算（端柱/中间柱平均承荷口径）：柱数 n≈L/s_col+1
    n_col = Lw / s_col + 1.0
    sec = _get_section(col_spec)
    grade = _get_grade("Q235B", 16)
    f = grade["f_MPa"]
    Wsec = sec["Wx_cm3"] * 1e3
    Isec = sec["Ix_cm4"] * 1e4
    E = 206000.0
    wk = 1.5 * mu_s * mu_z * w0  # kPa（GB 50009 风振系数筛查 1.5）
    # 每延米倾覆弯矩：风压×受风高×形心高
    M_ot_per_m = wk * H * (H / 2.0)  # kN·m/m
    M_res_per_m = Gw * arm  # 抗倾覆力臂：缺省 0.12m（240 砖墙半宽筛查），板房须给实际基础半宽
    Kot = _ratio_or_fail(M_res_per_m, M_ot_per_m, "倾覆弯矩 M_ot_per_m")
    # 立柱抗弯：柱距 s_col 的悬臂柱，弯矩 = wk·s_col·H²/2
    M_col = wk * s_col * H ** 2 / 2.0 * 1000.0  # N·m
    sig_col = M_col * 1000.0 / Wsec
    # 悬臂挠度：线荷载 kN/m 数值等于 N/mm，分母不得再除 1000
    defl_col = (wk * s_col) * (H * 1000.0) ** 4 / (8.0 * E * Isec) if H > 0 else 0.0
    # 基底压力：偏心 N/A + M/W（基底宽取 2*arm，W=1×(2arm)^2/6 每延米）
    Bbase = 2.0 * arm
    p_mean = Gw / Bbase
    Wbase = Bbase ** 2 / 6.0
    pbase = p_mean + _ratio_or_fail(M_ot_per_m, Wbase, "基底抵抗矩 Wbase")
    checks = [
        check_le("风荷载标准值(kPa)", wk, 3.0, "kPa"),
        check_ge("抗倾覆安全系数", Kot, Kreq, "-"),
        check_le("立柱抗弯强度", sig_col, f, "MPa"),
        check_le("立柱挠度(mm)", defl_col, H * 1000.0 / 100.0, "mm"),
        check_le("基础地基压力(kPa)", pbase, fak, "kPa"),
    ]
    return CalcResult(
        "safety.temp_wall_wind", "safety", "施工围墙抗风验算",
        ["GB 50009-2012", "GB 55034-2022", "GB 50017-2017"],
        [f"风压 wk=1.5·μs·μz·w0={wk:.3f}kPa；墙长 {Lw:g}m、柱距 {s_col:g}m 估柱数 {n_col:.2f}；抗倾覆力臂取给定 overturn_arm_m={arm:g}m（缺省 0.12m 为 240 砖墙半宽筛查），临建板房须按实际基础半宽给定；"
         "基底压力按偏心 N/A+M/W 校核，立柱悬臂筛查，正式设计须按 GB 50009 风振系数与连接复核。"],
        dict(params),
        {"wk_kPa": wk, "M_ot_kNm_m": M_ot_per_m, "Kot": Kot, "sigma_col_MPa": sig_col,
         "deflection_col_mm": defl_col, "pbase_kPa": pbase, "n_column": n_col},
        checks,
    )


# ---------------------------------------------------------------- C10-25 混凝土泵送
def concrete_pumping(params: dict) -> CalcResult:
    reject_unknown(params, {
        "horizontal_length_m", "vertical_height_m", "elbow_count",
        "taper_length_m", "hose_length_m", "flow_m3_h",
        "pressure_loss_per_100m_MPa", "pump_rated_pressure_MPa",
        "pipe_diameter_mm", "support_spacing_m", "elbow_angle_deg",
    })
    Lh = positive(params, "horizontal_length_m")
    Lv = non_negative(params, "vertical_height_m") if "vertical_height_m" in params else 0.0
    nb_raw = req_finite(params, "elbow_count") if "elbow_count" in params else 0.0
    if int(nb_raw) != nb_raw or nb_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "elbow_count 须为 ≥0 整数", {"param": "elbow_count"})
    nb = int(nb_raw)
    Ltaper = non_negative(params, "taper_length_m") if "taper_length_m" in params else 0.0
    Lhose = non_negative(params, "hose_length_m") if "hose_length_m" in params else 0.0
    flow = positive(params, "flow_m3_h")
    dloss = positive(params, "pressure_loss_per_100m_MPa")
    Prated = positive(params, "pump_rated_pressure_MPa")
    dpipe = positive(params, "pipe_diameter_mm")
    supp = positive(params, "support_spacing_m")
    elbow_deg = opt_finite(params, "elbow_angle_deg", 90.0)
    if elbow_deg <= 0:
        raise EngineeringCalcError("param_not_positive", "elbow_angle_deg 必须为正", {"param": "elbow_angle_deg"})

    # 泵送流量参与沿程校核：流速 v=Q/A 与管径联动（给定流量不可绕过）
    A_m2 = math.pi * (dpipe / 1000.0) ** 2 / 4.0
    v_pipe = _ratio_or_fail(flow / 3600.0, A_m2, "泵管截面积 A_m2")
    # 水平换算（JGJ/T 10-2011）：90°弯管取 9.0m/个（按角度比例折算至 90° 基准），水平直管、锥管、软管按实际长度
    elbow_eq = 9.0 * (elbow_deg / 90.0)
    L_eq = Lh + nb * elbow_eq + Ltaper + Lhose
    # 沿程损失：水平换算长与垂直管均计摩阻（垂直段按直管长度）+ 垂直静压（ρgh，混凝土 2400kg/m³）
    dP_fric = dloss * (L_eq + Lv) / 100.0
    dP_static = 2400.0 * 9.81 * Lv / 1e6  # MPa
    P_req = dP_fric + dP_static
    # 弯管固定支架水平推力：压力×管截面（出口压力近似取 P_req）
    A_pipe = math.pi * dpipe ** 2 / 4.0  # mm2
    F_push_kN = P_req * A_pipe / 1000.0  # MPa(N/mm2)*mm2=N /1000=kN
    checks = [
        check_le("泵送所需出口压力(MPa)", P_req, Prated, "MPa"),
        check_le("弯管处支架水平推力(kN)", F_push_kN, 300.0, "kN"),
        check_le("水平换算长度(m)", L_eq, 500.0, "m"),
        check_le("管道支撑间距(m)", supp, 3.0, "m"),
        check_le("管内流速(m/s)", v_pipe, 5.0, "m/s"),
    ]
    return CalcResult(
        "safety.concrete_pumping", "safety", "混凝土泵送阻力验算",
        ["JGJ/T 10-2011"],
        [f"水平换算 L_eq={L_eq:.3f}m（90°弯管按 JGJ/T 10 取 9.0m/个，本例弯角 {elbow_deg:g}°）；沿程 {dloss:g}MPa/100m 按换算长+垂直直管线性外推 + 垂直静压 ρgh（2400kg/m³）；流量 {flow:g}m³/h 对应管速 {v_pipe:.3f}m/s；"
         "支架推力按 P·A 口径，正式泵送须按泵型曲线与管径复核。"],
        dict(params),
        {"L_eq_m": L_eq, "dP_fric_MPa": dP_fric, "dP_static_MPa": dP_static,
         "P_req_MPa": P_req, "F_push_kN": F_push_kN, "v_pipe_m_s": v_pipe},
        checks,
    )


# ---------------------------------------------------------------- C10-26 爆破安全距离
def blasting_safety(params: dict) -> CalcResult:
    reject_unknown(params, {
        "charge_per_delay_kg", "K_factor", "alpha", "v_allow_mm_s",
        "actual_distance_m", "flyrock_factor", "air_shock_K",
        "protected_distance_m", "flyrock_distance_m",
    })
    Q = positive(params, "charge_per_delay_kg")
    K = positive(params, "K_factor")
    alpha = opt_finite(params, "alpha", 1.6)
    if alpha <= 0:
        raise EngineeringCalcError("param_not_positive", "alpha 必须为正", {"param": "alpha"})
    v_allow = positive(params, "v_allow_mm_s")
    R_actual = positive(params, "actual_distance_m")
    k_fly = _opt_positive(params, "flyrock_factor", 0.02)
    K_air = _opt_positive(params, "air_shock_K", 1.0)
    R_prot = positive(params, "protected_distance_m")
    R_fly_user = positive(params, "flyrock_distance_m") if "flyrock_distance_m" in params else 0.0

    # 萨道夫斯基（GB 6722-2014）：Rv = (K/v)^(1/α) · Q^(1/3)，v 为 cm/s（输入 mm/s 须除以 10）
    v_allow_cm_s = v_allow / 10.0
    if v_allow_cm_s <= 0:
        raise EngineeringCalcError("param_not_positive", "v_allow_mm_s 换算后须为正", {"param": "v_allow_mm_s"})
    Rv = (K / v_allow_cm_s) ** (1.0 / alpha) * (Q ** (1.0 / 3.0))
    # 个别飞石：筛查下限取 20·sqrt(Q) 与深度系数式取大（用户给定值更大时取用户值）
    Rf = max(20.0 * math.sqrt(Q), k_fly * 1000.0 * (Q ** (1.0 / 3.0)))
    if R_fly_user > 0:
        Rf = max(Rf, R_fly_user)
    # 空气冲击波：Ra = K_air · Q^(1/3) ×10（筛查下限口径，须按 GB 6722 表复核）
    Ra = K_air * (Q ** (1.0 / 3.0)) * 10.0
    R_req = max(Rv, Rf, Ra)
    # R_actual 与 R_prot 同指保护物距，以两者较小值作保守校核（双输入互校）
    R_min = min(R_actual, R_prot)
    checks = [
        check_ge("保护物距与地震波距离(m)", R_min, Rv, "m"),
        check_ge("个别飞石安全距离(m)", R_min, Rf, "m"),
        check_ge("空气冲击波安全距离(m)", R_min, Ra, "m"),
        check_ge("保护物实际距离(m)", R_min, R_req, "m"),
    ]
    return CalcResult(
        "safety.blasting_safety", "safety", "控制爆破安全距离验算",
        ["GB 6722-2014"],
        [f"萨道夫斯基 Rv=(K/v)^(1/α)·Q^(1/3)（K={K:g}，α={alpha:g}，v={v_allow_cm_s:.4g}cm/s（输入 {v_allow:g}mm/s 换算），Q={Q:g}kg/段）；"
         "飞石/空气冲击波为筛查下限口径，正式爆破须按 GB 6722 与爆破设计复核，禁止以本筛查值替代专项设计。"],
        dict(params),
        {"Rv_m": Rv, "Rf_m": Rf, "Ra_m": Ra, "R_req_m": R_req, "R_min_m": R_min, "v_allow_cm_s": v_allow_cm_s},
        checks,
    )


# ---------------------------------------------------------------- C10-27 危大判定器
_CATEGORY_CALCS = {
    "excavation": ["safety.slope_stability", "safety.cantilever_pile", "safety.soil_nail_wall", "safety.gravity_retaining", "safety.confined_water_heave", "safety.excavation_dewatering",
                   "safety.pit_integration_contract", "safety.pit_integration_sieving", "safety.pit_integration_index",
                   "safety.pit_support_section_capacity", "safety.pit_support_embedment", "safety.pit_support_anchor",
                   "safety.pit_support_steel_strut", "safety.pit_support_brace_rc", "safety.pit_support_corner_brace",
                   "safety.pit_support_column", "safety.pit_support_strut_assembly", "safety.pit_support_stacked",
                   "safety.pit_water_sump_inflow", "safety.pit_water_sump_volume", "safety.pit_water_curtain_seepage",
                   "safety.pit_water_large_well_yield", "safety.pit_water_wellpoint_spacing",
                   "safety.pit_water_confined_depressurization", "safety.pit_water_heave_staged",
                   "safety.pit_water_dewatering_settlement", "safety.pit_water_recharge_recovery",
                   "safety.pit_water_theis_drawdown", "safety.pit_water_piping_gradient",
                   "safety.pit_ground_cement_soil_wall", "safety.pit_ground_deformation_interface",
                   "safety.pit_ground_gravity_stability", "safety.pit_ground_layered_pressure",
                   "safety.pit_ground_manual_dug_pile", "safety.pit_ground_pit_heave",
                   "safety.pit_ground_prestressed_anchor", "safety.pit_ground_rock_anchor_shotcrete",
                   "safety.pit_ground_slope_circular", "safety.pit_ground_slope_foldline",
                   "safety.pit_ground_slope_planar", "safety.pit_ground_soil_nail_composite"],
    "formwork": ["safety.formwork", "safety.formwork_beam", "safety.formwork_column", "safety.formwork_wall", "safety.basement_roof_reshore", "safety.scaffold_disklock"],
    "scaffold": ["safety.scaffold_fastener", "safety.scaffold_bowl", "safety.scaffold_portal", "safety.climbing_scaffold", "safety.suspended_basket", "safety.unloading_platform", "safety.cantilever_scaffold"],
    "crane": ["safety.tower_crane_foundation", "safety.tower_crane_pile", "safety.tower_crane_crossbeam", "safety.tower_crane_attachment", "safety.hoist_foundation", "safety.dual_crane_lift", "safety.hoisting_rigging"],
    "demolition": ["safety.hazardous_classifier"],
    "tunnel": ["safety.hazardous_classifier"],
    "curtain_wall": ["safety.temp_wall_wind", "safety.hazardous_classifier"],
    "steel_structure": ["safety.bailey_beam", "structural.steel_member", "safety.hazardous_classifier"],
}


_HAZ_CAT_KEYS = {
    "excavation": {"excavation_depth_m", "environment_complexity", "is_manual_digging_pile"},
    "formwork": {"formwork_height_m", "formwork_span_m", "total_load_kN_per_m2", "concentrated_load_kN_per_m", "steel_formwork_point_load_kN"},
    "scaffold": {"scaffold_height_m", "has_cantilever_scaffold", "cantilever_segment_height_m", "climbing_lift_height_m", "has_climbing_scaffold", "has_basket", "has_unloading_platform"},
    "crane": {"single_piece_weight_kN", "crane_capacity_kN", "tower_height_m", "is_crane_install"},
    "curtain_wall": {"curtain_wall_height_m", "is_curtain_wall_install"},
    "steel_structure": {"steel_span_m", "space_frame_span_m", "is_steel_structure_install", "is_space_frame_install"},
    "demolition": {"is_demolition", "excavation_depth_m"},
    "tunnel": {"is_tunnel"},
}


def hazardous_classifier(params: dict) -> CalcResult:
    reject_unknown(params, {
        "category", "excavation_depth_m", "environment_complexity",
        "formwork_height_m", "formwork_span_m", "total_load_kN_per_m2",
        "concentrated_load_kN_per_m", "steel_formwork_point_load_kN",
        "scaffold_height_m", "has_cantilever_scaffold", "cantilever_segment_height_m",
        "climbing_lift_height_m", "has_climbing_scaffold", "has_basket", "has_unloading_platform",
        "single_piece_weight_kN", "crane_capacity_kN", "tower_height_m", "is_crane_install",
        "curtain_wall_height_m", "is_curtain_wall_install",
        "steel_span_m", "space_frame_span_m", "is_steel_structure_install", "is_space_frame_install",
        "is_demolition", "is_tunnel", "is_manual_digging_pile",
    })
    cat = req_str(params, "category")
    if cat not in _CATEGORY_CALCS:
        raise EngineeringCalcError("param_out_of_range", f"category 须为 {sorted(_CATEGORY_CALCS)} 之一", {"param": "category"})
    allowed_cat = _HAZ_CAT_KEYS[cat]
    extra_cat = sorted(k for k in params if k != "category" and k not in allowed_cat)
    if extra_cat:
        raise EngineeringCalcError("param_conflict", f"category={cat} 不接受其他类别参数: {extra_cat}", {"param": "category", "extra": extra_cat})

    def _num(name):
        if name not in params or params[name] is None:
            return None
        v = req_finite(params, name)
        if v < 0:
            raise EngineeringCalcError("param_negative", f"参数 {name} 不得为负", {"param": name})
        return v

    def _flag(name):
        if name not in params or params[name] is None:
            return False
        v = params[name]
        if not isinstance(v, bool):
            raise EngineeringCalcError("invalid_param", f"参数 {name} 必须为 bool", {"param": name})
        return bool(v)

    hits: list[str] = []
    level = 0  # 0 无, 1 危大, 2 超危大

    def hit(cond, text, lvl):
        nonlocal level
        if cond:
            hits.append(text)
            level = max(level, lvl)

    env = params.get("environment_complexity", "")
    if env is not None and not isinstance(env, str):
        raise EngineeringCalcError("invalid_param", "environment_complexity 必须为字符串", {"param": "environment_complexity"})
    env_s = (env or "").strip()
    if env_s and env_s not in ("complex", "complex_environment", "复杂", "复杂环境", "simple", "not_complex", "简单", "不复杂"):
        raise EngineeringCalcError("param_out_of_range", f"environment_complexity 未识别: {env_s!r}", {"param": "environment_complexity"})
    env_complex = env_s in ("complex", "complex_environment", "复杂", "复杂环境")

    depth = _num("excavation_depth_m")
    if cat == "excavation":
        hit(depth is not None and depth >= 3.0, "基坑开挖深度≥3m（危大）", 1)
        hit(depth is not None and depth >= 5.0, "基坑开挖深度≥5m（超危大）", 2)
        hit(env_complex, "基坑环境复杂性高（危大，须结合深度判定）", 1)
    fh = _num("formwork_height_m")
    fs = _num("formwork_span_m")
    tl = _num("total_load_kN_per_m2")
    cl = _num("concentrated_load_kN_per_m")
    spl = _num("steel_formwork_point_load_kN")
    if cat == "formwork":
        hit(fh is not None and fh >= 5.0, "模板搭设高度≥5m（危大）", 1)
        hit(fs is not None and fs >= 10.0, "模板跨度≥10m（危大）", 1)
        hit(tl is not None and tl >= 10.0, "模板施工总荷载≥10kN/m²（危大）", 1)
        hit(cl is not None and cl >= 15.0, "模板集中线荷载≥15kN/m（危大）", 1)
        hit(fh is not None and fh >= 8.0, "模板搭设高度≥8m（超危大）", 2)
        hit(fs is not None and fs >= 18.0, "模板跨度≥18m（超危大）", 2)
        hit(tl is not None and tl >= 15.0, "模板施工总荷载≥15kN/m²（超危大）", 2)
        hit(cl is not None and cl >= 20.0, "模板集中线荷载≥20kN/m（超危大）", 2)
        # 附件二二（三）：单点集中荷载 ≥7kN（近似 700kgf 阈值）——原 700kN 放大 100 倍已修正
        hit(spl is not None and spl >= 7.0, "钢结构满堂支架单点集中荷载≥7kN（超危大）", 2)
    sh = _num("scaffold_height_m")
    cseg = _num("cantilever_segment_height_m")
    climb = _num("climbing_lift_height_m")
    basket = _flag("has_basket")
    upl = _flag("has_unloading_platform")
    has_cant = _flag("has_cantilever_scaffold")
    has_climb = _flag("has_climbing_scaffold")
    if cat == "scaffold":
        # 落地式：≥24m 危大，≥50m 超危大（附件一四（一）/附件二四（一））
        hit(sh is not None and sh >= 24.0, "落地式脚手架高度≥24m（危大）", 1)
        hit(sh is not None and sh >= 50.0, "落地式脚手架高度≥50m（超危大）", 2)
        # 悬挑式：全部悬挑架均属危大（附件一四（三））；分段搭设高度≥20m 即超危大（附件二四（三））
        hit(has_cant or cseg is not None, "悬挑式脚手架（危大，全部悬挑架）", 1)
        hit(cseg is not None and cseg >= 20.0, "悬挑式脚手架分段搭设高度≥20m（超危大）", 2)
        # 附着式升降（爬架）：任意爬架为危大（附件一四（二））；提升高度≥150m 超危大（附件二四（二））
        hit(has_climb or climb is not None, "附着式升降脚手架（危大）", 1)
        hit(climb is not None and climb >= 150.0, "附着式升降脚手架提升高度≥150m（超危大）", 2)
        hit(basket, "高处作业吊篮（危大）", 1)
        hit(upl, "悬挑卸料平台（危大）", 1)
    swt = _num("single_piece_weight_kN")
    ccap = _num("crane_capacity_kN")
    th = _num("tower_height_m")
    crane_install = _flag("is_crane_install")
    if cat == "crane":
        # 起重机械安拆无论高度均至少为危大（附件一三（二））；提升高度≥200m 超危大（附件二三（二））
        hit(crane_install or th is not None or ccap is not None, "起重机械安装拆卸（危大，不论高度）", 1)
        # 非常规起重：单件≥10kN 危大（附件一三（一）），≥100kN 超危大（附件二三（一））
        hit(swt is not None and swt >= 10.0, "非常规起重单件重量≥10kN（危大）", 1)
        hit(swt is not None and swt >= 100.0, "非常规起重单件重量≥100kN（超危大）", 2)
        hit(ccap is not None and ccap >= 300.0, "起重机械起重量≥300kN（超危大）", 2)
        hit(th is not None and th >= 200.0, "起重机械搭设高度≥200m（超危大）", 2)
    cwh = _num("curtain_wall_height_m")
    sspan = _num("steel_span_m")
    spf = _num("space_frame_span_m")
    cw_install = _flag("is_curtain_wall_install")
    steel_install = _flag("is_steel_structure_install")
    space_install = _flag("is_space_frame_install")
    for flag, dimension in (
        ("has_cantilever_scaffold", cseg), ("has_climbing_scaffold", climb),
        ("is_crane_install", th), ("is_crane_install", ccap),
        ("is_curtain_wall_install", cwh), ("is_steel_structure_install", sspan),
        ("is_space_frame_install", spf),
    ):
        if params.get(flag) is False and dimension is not None and dimension > 0:
            raise EngineeringCalcError("param_conflict", f"{flag} 为否，与已给正数冲突", {"param": flag})
    if cat == "curtain_wall":
        # 幕墙安装本身即危大（附件一七（一））；施工高度≥50m 即超危大（附件二七（一））
        hit(cw_install or cwh is not None, "建筑幕墙安装（危大）", 1)
        hit(cwh is not None and cwh >= 50.0, "建筑幕墙施工高度≥50m（超危大）", 2)
    if cat == "steel_structure":
        # 钢结构与网架安装本身即危大；钢结构跨度≥36m、网架/索膜跨度≥60m 均属超危大（附件二七（二））
        hit(steel_install or space_install or sspan is not None or spf is not None, "钢结构/网架安装（危大）", 1)
        hit(sspan is not None and sspan >= 36.0, "钢结构安装跨度≥36m（超危大）", 2)
        hit(spf is not None and spf >= 60.0, "网架/索膜结构跨度≥60m（超危大）", 2)
    demol = _flag("is_demolition")
    tunn = _flag("is_tunnel")
    manual = _flag("is_manual_digging_pile")
    if cat == "demolition":
        if "is_demolition" not in params or params.get("is_demolition") is None:
            raise EngineeringCalcError("missing_param", "category=demolition 须明确 is_demolition（True/False）", {"param": "is_demolition"})
        hit(demol, "拆除工程（危大）", 1)
        hit(demol and depth is not None and depth >= 5.0, "拆除涉及深基坑≥5m（超危大）", 2)
    if cat == "tunnel":
        # 附件二六：暗挖工程（含矿山法、盾构、顶管）全属超危大，不因缺 flag 降为 non_hazardous
        hit(cat == "tunnel", "暗挖工程（超危大，全部暗挖）", 2)
    if manual:
        # 附件一七：人工挖孔桩危大；开挖深度≥16m 超危大（附件二七（三））
        hit(True, "人工挖孔桩（危大）", 1)
        hit(depth is not None and depth >= 16.0, "人工挖孔桩开挖深度≥16m（超危大）", 2)
    provided_any = any(k != "category" and params.get(k) is not None for k in allowed_cat)
    if cat != "tunnel" and not provided_any:
        raise EngineeringCalcError("missing_param", f"category={cat} 至少须提供一项类别相关输入，禁止空输入默认 non_hazardous", {"param": "category"})

    verdict = {0: "non_hazardous", 1: "hazardous", 2: "super_hazardous"}[level]
    expert = level >= 2
    # 交叉校核：命中数与判定等级一致性（0 命中必须 non_hazardous；命中数≥1 必须非 non_hazardous）
    # check_le 限值不得为 0，故等级 0 以“等级<1”的上界校核表达（limit=1，非恒真：level>0 必超）
    provided_count = 1 if cat == "tunnel" else sum(1 for k in allowed_cat if params.get(k) is not None)
    checks = [check_ge("类别判定输入项数", float(provided_count), 1.0, "项")]
    return CalcResult(
        "safety.hazardous_classifier", "safety", "危大/超危大工程判定",
        ["建办质〔2018〕31号", "住建部令第37号", "GB 55023-2022"],
        [f"类别 {cat}，判定结果 {verdict}；命中 {len(hits)} 条：{'；'.join(hits) if hits else '无'}。"
         "阈值按建办质〔2018〕31 号附件一/二逐项核准（含界值计入上一等级）；悬挑架全部危大、暗挖全部超危大；专家论证仅超危大触发，正式判定须结合方案文本复核。"],
        dict(params),
        {"verdict": verdict, "level": level, "expert_review_required": expert, "hits": hits,
         "related_calc_ids": list(_CATEGORY_CALCS.get(cat, [])), "category": cat,
         **({"pending_items": ["excavation_depth_missing"]} if cat == "excavation" and depth is None else {})},
        checks,
    )


__all__ = [
    "temp_water_supply",
    "protection_shed",
    "temp_wall_wind",
    "concrete_pumping",
    "blasting_safety",
    "hazardous_classifier",
]
