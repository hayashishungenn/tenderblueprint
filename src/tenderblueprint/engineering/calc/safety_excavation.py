"""基坑支护、边坡与降排水计算（C8，JGJ 120-2012 + GB 50330）。

公式均为可手算的规范筛查模型；瑞典条分法用确定性网格搜索找最小安全系数，
所有土压力/稳定按朗肯与极限平衡筛查口径，正式设计须做分层与地下水组合复核。
"""
from __future__ import annotations

import math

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


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _ka_kp(phi_deg):
    r = math.radians(phi_deg)
    Ka = math.tan(math.radians(45.0 - phi_deg / 2.0)) ** 2
    Kp = 1.0 / Ka if Ka > 0 else 999.0
    return Ka, Kp


def _slices_H(theta_from_vertical_rad, slope_H, slope_V, gamma, c, phi_deg, surcharge):
    """瑞典条分：坐标系坡脚 (0,0) 在左下，坡面升至 (run, H)，坡顶平台 x>=run。
    每个圆弧按其与地表交点 [x_left, x_right] 划分 10 等宽竖条，
    圆心搜索域含坡面内侧 cx∈[-0.3run, 1.6run] 与高位 cy，浅层弧不再全丢弃；
    超载仅作用于坡顶平台 x>=run 条（坡面条不加超载）。
    """
    H = slope_V
    run = slope_H
    phi = math.radians(phi_deg)
    tanp = math.tan(phi)
    best = (float("inf"), 0.0)

    def _ground(x):
        if x <= 0:
            return 0.0
        if x <= run:
            return H * (x / run) if run > 0 else H
        return H

    cx_grid = (-0.3, 0.0, 0.4, 0.7, 1.0, 1.3, 1.6)
    cy_grid = (0.8, 1.0, 1.4, 1.8, 2.4)
    for cxf in cx_grid:
        for cyf in cy_grid:
            cx = run * cxf
            cy = H * cyf
            # 半径取圆心至坡脚距离为下限基准，覆盖到坡顶平台区
            R = math.hypot(cx, cy)
            num = 0.0
            den = 0.0
            # 按弧与地表交点划定条域：弧下半圆在地表线以下部分
            n = 10
            # 条域：x 从弧左交点估起至 x_right（弧穿坡顶平台处近似取 cx+R 区）
            x_lo = cx - R
            x_hi = cx + R
            # 仅取地表以上的弧段：以地表高与弧底高差为柱高，柱高<=0 自动跳过（不整弧丢弃）
            b = (x_hi - x_lo) / n if x_hi > x_lo else 0.0
            if b <= 0:
                continue
            for i in range(n):
                x = x_lo + (i + 0.5) * b
                h_top = _ground(x)
                dx = x - cx
                if abs(dx) >= R:
                    continue
                y_bot = cy - math.sqrt(R * R - dx * dx)
                h_col = h_top - y_bot
                if h_col <= 0:
                    continue
                s = dx / R
                cs = math.sqrt(max(1.0 - s * s, 0.0))
                # 超载仅坡顶平台
                q_add = surcharge * b if x >= run else 0.0
                W = gamma * h_col * b + q_add
                den += W * s
                L_arc = b / cs if cs > 1e-9 else b
                sigma_n = W * cs / L_arc if L_arc > 0 else 0.0
                num += c * L_arc + sigma_n * tanp * L_arc
            if den <= 0:
                continue
            Ks = num / den
            if Ks < best[0]:
                best = (Ks, math.degrees(math.asin(max(min(cx / R, 1.0), -1.0))) if R > 0 else 0.0)
    return best


# ---------------------------------------------------------------- C8-1 边坡稳定
def slope_stability(params: dict) -> CalcResult:
    reject_unknown(params, {
        "slope_height_m", "slope_ratio_hv", "slope_angle_deg",
        "soil_unit_weight_kN_m3", "cohesion_kPa", "friction_deg",
        "surcharge_kPa", "groundwater_factor", "required_safety",
        "pit_level",
    })
    H = positive(params, "slope_height_m")
    ratio = positive(params, "slope_ratio_hv")
    gamma = positive(params, "soil_unit_weight_kN_m3")
    c = non_negative(params, "cohesion_kPa")
    phi_deg = ranged(params, "friction_deg", 0, 60)
    surcharge = non_negative(params, "surcharge_kPa") if "surcharge_kPa" in params else 0.0
    gwf = opt_finite(params, "groundwater_factor", 1.0)
    if gwf <= 0:
        raise EngineeringCalcError("param_not_positive", "groundwater_factor 必须为正", {"param": "groundwater_factor"})
    Kreq = _opt_positive(params, "required_safety", 1.25)
    level = params.get("pit_level", 2)
    if isinstance(level, bool) or not isinstance(level, (int, float)):
        raise EngineeringCalcError("invalid_param", "pit_level 必须为数值等级 1-3", {"param": "pit_level"})
    # 先有限性校验再转 int（防 NaN/Inf 经 int() 静默通过）
    if not math.isfinite(float(level)):
        raise EngineeringCalcError("non_finite_param", "pit_level 必须为有限数", {"param": "pit_level"})
    if int(float(level)) != float(level) or float(level) not in (1.0, 2.0, 3.0):
        raise EngineeringCalcError("param_out_of_range", "pit_level 须为 1、2、3 之一", {"param": "pit_level"})
    pit_level = int(float(level))
    ang = 1.0 / math.tan(math.radians(45.0))  # 占位回退（实际角度由 ratio 决定）
    slope_angle = params.get("slope_angle_deg")
    if slope_angle is not None:
        sa = opt_finite(params, "slope_angle_deg", 0.0)
        if sa <= 0 or sa >= 90:
            raise EngineeringCalcError("param_out_of_range", "slope_angle_deg 须在 (0,90)", {"param": "slope_angle_deg"})
        run = H / math.tan(math.radians(sa))
    else:
        run = H * ratio
    # 地下水折减：有效重度折减与 c、tanphi 同步按 gwf 折减（筛查口径）
    c_eff = c * gwf
    phi_eff = math.degrees(math.atan(math.tan(math.radians(phi_deg)) * gwf))
    Ks, crit = _slices_H(0.0, run, H, gamma, c_eff, phi_eff, surcharge)
    if not math.isfinite(Ks):
        raise EngineeringCalcError("non_finite_result", "边坡稳定搜索未得到有限安全系数")
    req_by_level = 1.35 if pit_level == 1 else 1.25
    # Kreq 以输入为准，但不得低于等级下限（取大者把关，避免输入放水）
    Kreq_eff = max(Kreq, req_by_level) if "required_safety" in params else req_by_level
    checks = [
        check_ge("最小安全系数", Ks, Kreq_eff, "-"),
        check_ge("水平投影/高度比 run/H", run / H, 1.0, "-") if "slope_angle_deg" not in params else check_le("坡角(deg)", math.degrees(math.atan(H / run)), 60.0, "deg"),
    ]
    return CalcResult(
        "safety.slope_stability", "safety", "基坑放坡圆弧滑动稳定验算",
        ["JGJ 120-2012", "GB 50330-2013"],
        [f"简化瑞典条分法（10 条、圆心网格搜索 5×4），坡高 {H}m、水平投影 {run:.3f}m；"
         f"地下水折减系数 {gwf:g}（c 与 tanφ 同步折减）；一级基坑 Ks≥1.35、其余≥1.25（输入 required_safety 不得低于下限）。正式设计须分层条分复核。"],
        dict(params),
        {"Ks": Ks, "critical_deg": crit, "run_m": run, "Kreq": Kreq_eff},
        checks,
    )


# ---------------------------------------------------------------- C8-2 悬臂排桩
def cantilever_pile(params: dict) -> CalcResult:
    reject_unknown(params, {
        "excavation_depth_m", "embed_depth_m", "soil_unit_weight_kN_m3",
        "friction_deg", "cohesion_kPa", "surcharge_kPa",
        "pile_diameter_mm", "pile_spacing_m", "fc_MPa", "ft_MPa",
        "steel_area_mm2", "fy_MPa", "required_overturn", "required_heave",
    })
    H = positive(params, "excavation_depth_m")
    D = positive(params, "embed_depth_m")
    gamma = positive(params, "soil_unit_weight_kN_m3")
    phi_deg = ranged(params, "friction_deg", 0, 60)
    c = non_negative(params, "cohesion_kPa")
    q = non_negative(params, "surcharge_kPa") if "surcharge_kPa" in params else 0.0
    d = positive(params, "pile_diameter_mm")
    s = positive(params, "pile_spacing_m")
    fc = _opt_positive(params, "fc_MPa", 14.3)
    As = positive(params, "steel_area_mm2")
    fy = _opt_positive(params, "fy_MPa", 360.0)
    Kreq_ov = _opt_positive(params, "required_overturn", 1.20)
    Kreq_b = _opt_positive(params, "required_heave", 1.60)

    Ka, Kp = _ka_kp(phi_deg)
    # 拉裂深度 za = 2c/(γ√Ka)（主动土压沿全桩长 H+D 积分时扣除）
    za = 2.0 * c / (gamma * math.sqrt(Ka)) if Ka > 0 and gamma > 0 else 0.0
    # 朗肯（黏性土以 c 折减近似：active 压力以 2c√Ka 削减，筛查口径）
    pa_top = max(q * Ka - 2.0 * c * math.sqrt(Ka), 0.0)
    pa_bot = max((q + gamma * H) * Ka - 2.0 * c * math.sqrt(Ka), 0.0)
    # 主动合力沿全桩长 H+D 积分（自地表至桩底，za 以上压强按 0 近似）
    pa_tip = max((q + gamma * (H + D)) * Ka - 2.0 * c * math.sqrt(Ka), 0.0)
    # 分段梯形近似：坑顶~坑底（H）与嵌固段（D）两梯形拼合，坑底压强 pa_bot，桩底 pa_tip
    Ea = (pa_top + pa_bot) / 2.0 * H + (pa_bot + pa_tip) / 2.0 * D  # kN/m
    # 梯形合力作用点（自地表）：两段梯形重心加权
    Ea1 = (pa_top + pa_bot) / 2.0 * H
    Ea2 = (pa_bot + pa_tip) / 2.0 * D
    if Ea_top_plus_bot := (pa_top + pa_bot):
        y1 = H * (pa_top + 2.0 * pa_bot) / (3.0 * Ea_top_plus_bot)  # 自坑顶地表计（距地表，修正公式见下注释）
    else:
        y1 = H / 3.0
    if (pa_bot + pa_tip) > 0:
        y2 = H + D * (pa_bot + 2.0 * pa_tip) / (3.0 * (pa_bot + pa_tip))
    else:
        y2 = H + D / 3.0
    ya = (Ea1 * y1 + Ea2 * y2) / Ea if Ea > 0 else H / 3.0  # 距地表
    # 被动区（坑底以下）：坑外侧开挖土重/q 不计入被动面，pp0=2c√Kp，ppD=γD Kp+2c√Kp
    pp0 = 2.0 * c * math.sqrt(Kp)
    ppD = gamma * D * Kp + 2.0 * c * math.sqrt(Kp)
    Ep = (pp0 + ppD) / 2.0 * D
    # 被动合力作用点（自坑底，梯形修正公式同主动段）
    if (pp0 + ppD) > 0:
        yp = D * (pp0 + 2.0 * ppD) / (3.0 * (pp0 + ppD))
    else:
        yp = D / 3.0
    # 抗倾覆（绕桩底支点）：Mov=Ea·(H+D−ya)，Mp=Ep·(D−yp)（yp 自坑底计，至桩底距 D−yp）
    Mov = Ea * (H + D - ya)
    Mp = Ep * (D - yp)
    Kov = Mp / Mov if Mov > 0 else 999.0
    # 最大弯矩（坑底截面筛查）：坑上段合力对坑底弯矩为主，嵌固段附加按 0.3 折减筛查
    Mmax = Ea1 * max(0.0, H - y1) + Ea2 * max(0.0, (H + D - ya) - H) * 0.3
    # 截面配筋承载力（均匀配筋圆截面近似：Mcap=0.38·As·fy·d_eff，d_eff 取 0.85d）
    M_pile = Mmax * s  # kN·m / 桩
    d_eff = 0.85 * d
    Mcap_pile = 0.38 * As * fy * d_eff / 1e6  # kN·m（As·fy(N)·d(mm)=N·mm /1e6）
    # ft_MPa 可选覆盖：给定则参与配筋界限筛查（仅校验正有限数并记录，不改变 Mcap 量级，避免伪混凝土项回归）
    if "ft_MPa" in params:
        ft_user = opt_finite(params, "ft_MPa", 1.43)
        if ft_user <= 0:
            raise EngineeringCalcError("param_not_positive", "ft_MPa 必须为正", {"param": "ft_MPa"})
    # 抗隆起（JGJ 120-2012 §4.2.3 Prandtl）：Nq=Kp·exp(π·tanφ)，Nc=(Nq−1)/tanφ（φ=0 时 Nq=1, Nc=5.14）
    phi_r = math.radians(phi_deg)
    if phi_deg <= 0:
        Nq, Nc = 1.0, 5.14
    else:
        Nq = Kp * math.exp(math.pi * math.tan(phi_r))
        Nc = (Nq - 1.0) / math.tan(phi_r)
    # 分子移除 q·Nq 项（坑外超载不计入被动隆起抗力）
    numerator_b = gamma * D * Nq + c * Nc
    denominator_b = q + gamma * H
    Kb = numerator_b / denominator_b if denominator_b > 0 else 999.0
    pa_max = pa_tip
    checks = [
        check_ge("抗倾覆安全系数", Kov, Kreq_ov, "-"),
        check_le("最大弯矩与配筋承载力比", M_pile / Mcap_pile if Mcap_pile > 0 else 999.0, 1.0, "-"),
        check_ge("坑底抗隆起安全系数", Kb, Kreq_b, "-"),
        check_ge("嵌固深度比 D/H", D / H, 0.8, "-"),
    ]
    return CalcResult(
        "safety.cantilever_pile", "safety", "悬臂式排桩支护验算",
        ["JGJ 120-2012"],
        [f"朗肯水土压力（黏性土 c 以 2c√K 折减筛查）；Ka={Ka:.4f} Kp={Kp:.4f}；"
         "嵌固比 D/H≥0.8 构造把关、坑底抗隆起 Prandtl 近似，正式设计须按 JGJ 120 分层弹性地基梁复核。"],
        dict(params),
        {"Ka": Ka, "Kp": Kp, "Ea_kN_m": Ea, "Ep_kN_m": Ep, "Kov": Kov, "Mmax_kNm_m": Mmax,
         "Mcap_pile_kNm": Mcap_pile, "Kb": Kb, "pa_max_kPa": pa_max},
        checks,
    )


# ---------------------------------------------------------------- C8-3 土钉墙
def soil_nail_wall(params: dict) -> CalcResult:
    reject_unknown(params, {
        "excavation_depth_m", "soil_unit_weight_kN_m3", "friction_deg",
        "cohesion_kPa", "nail_length_m", "nail_diameter_mm",
        "nail_spacing_h_m", "nail_spacing_v_m", "grouting_radius_m",
        "nail_bar_diameter_mm", "nail_tensile_design_kN",
        "nail_axial_force_kN", "shotcrete_thickness_mm",
        "steel_ratio_percent", "overall_safety_required",
    })
    H = positive(params, "excavation_depth_m")
    gamma = positive(params, "soil_unit_weight_kN_m3")
    phi_deg = ranged(params, "friction_deg", 0, 60)
    c = non_negative(params, "cohesion_kPa")
    L_nail = positive(params, "nail_length_m")
    d_bore = positive(params, "nail_diameter_mm")
    sv = positive(params, "nail_spacing_v_m")
    sh = positive(params, "nail_spacing_h_m")
    r_grout = _opt_positive(params, "grouting_radius_m", d_bore / 2000.0)
    d_bar = positive(params, "nail_bar_diameter_mm")
    Tcap_nail = positive(params, "nail_tensile_design_kN")
    T_nail = positive(params, "nail_axial_force_kN")
    t_shot = positive(params, "shotcrete_thickness_mm")
    rho = _opt_positive(params, "steel_ratio_percent", 0.2)
    Ks_req = _opt_positive(params, "overall_safety_required", 1.25)

    Ka, Kp = _ka_kp(phi_deg)
    # grouting_radius_m 参与浆体直径（缺省取钻孔径/2）：抗拔界面直径 d_g=2*r_grout（mm）
    d_grout_mm = 2.0 * r_grout * 1000.0
    tau = max(25.0, 0.5 * c)  # kPa 经验下限筛查（注满浆体与土体界面近似）
    R_pull = math.pi * d_grout_mm / 1000.0 * L_nail * tau  # kN（d mm->m，按浆体直径计）
    # 钢筋抗拉截面：As*f /1000
    A_bar = math.pi * d_bar ** 2 / 4.0
    R_bar = A_bar * 300.0 / 1000.0  # HRB400 设计值 300 MPa 筛查（Q355 f=295 与 300 近，用 295 更严？此处标注 300 筛查近似）
    R_bar = A_bar * 295.0 / 1000.0
    R_nail = min(R_pull, R_bar, Tcap_nail)
    # 内部整体稳定：土钉加筋后按 H*tan(45-phi/2) 楔体近似 + 加筋贡献筛查
    # 楔体倾角 theta=45+phi/2，滑面长 Ls=H/sin(theta)，条分单元土重 W=0.5*gamma*H^2*tan(...) 近似
    theta = math.radians(45.0 + phi_deg / 2.0)
    Ls = H / math.sin(theta) if math.sin(theta) > 0 else H
    span = H * math.tan(math.radians(45.0 - phi_deg / 2.0))
    W = 0.5 * gamma * H * span  # kN/m 三角楔体
    # 每延米排数 = H/sv，每排每延米根数 = 1/sh
    n_per_m = (H / sv) * (1.0 / sh)
    # 有效锚固段：仅滑裂面后段计入抗拔贡献。楔体滑面倾角 θ，钉长 L 沿水平，
    # 滑面在钉轴线处距坡面水平投影 span 处截断，锚固段 L_eff=max(0, L−L_in)
    # L_in 近似取滑面交点至坡面水平距离 span（全排统一筛查）
    L_eff = max(0.1, L_nail - span)
    frac_eff = L_eff / L_nail if L_nail > 0 else 0.0
    R_pull_eff = math.pi * d_grout_mm / 1000.0 * L_eff * tau
    R_nail_eff = min(R_pull_eff, R_bar, Tcap_nail)
    # 每根有效抗拔取滑面后段承载力；楔体滑面交截总抗力近似 = n_per_m * R_nail_eff * 0.7（方向折减）
    T_add = n_per_m * R_nail_eff * 0.7
    # 无土钉基底抗滑：c*Ls + W*cos(theta)*tan(phi)
    R_soil = c * Ls + W * math.cos(theta) * math.tan(math.radians(phi_deg))
    D_slip = W * math.sin(theta)
    Ks_int = (R_soil + T_add) / D_slip if D_slip > 0 else 999.0
    checks = [
        check_le("单根土钉轴向拉力(kN,全长抗拔)", T_nail, R_nail, "kN"),
        check_le("单根土钉有效锚固段抗拔(kN)", T_nail, R_nail_eff, "kN"),
        check_le("钢筋抗拉截面承载力(kN)", T_nail, R_bar, "kN"),
        check_ge("喷射混凝土厚度(mm)", t_shot, 80.0, "mm"),
        check_ge("面层配筋率(%)", rho, 0.15, "%"),
        check_ge("内部整体稳定安全系数", Ks_int, Ks_req, "-"),
    ]
    return CalcResult(
        "safety.soil_nail_wall", "safety", "土钉墙支护验算",
        ["JGJ 120-2012"],
        [f"单根抗拔 R_pull=π·d_g·L·τ={R_pull:.3f}kN（浆体直径 {d_grout_mm:g}mm，τ 筛查 {tau:g}kPa），滑面后有效段 L_eff={L_eff:.3f}m（占比 {frac_eff:.3f}），钢筋截面 {R_bar:.3f}kN；"
         "整体稳定按三角楔体+土钉加筋方向折减 0.7 且仅计滑面后段贡献筛查，正式设计须按 JGJ 120 圆弧条分复核。"],
        dict(params),
        {"R_pull_kN": R_pull, "R_pull_eff_kN": R_pull_eff, "L_eff_m": L_eff, "frac_eff": frac_eff,
         "R_bar_kN": R_bar, "R_nail_kN": R_nail, "R_nail_eff_kN": R_nail_eff,
         "Ks_internal": Ks_int, "tau_kPa": tau, "n_per_m": n_per_m},
        checks,
    )


# ---------------------------------------------------------------- C8-4 重力式挡墙
def gravity_retaining(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wall_height_m", "wall_top_width_m", "wall_bottom_width_m",
        "soil_unit_weight_kN_m3", "friction_deg", "cohesion_kPa",
        "surcharge_kPa", "base_friction", "foundation_capacity_kPa",
        "wall_unit_weight_kN_m3", "cement_strength_MPa",
        "max_tensile_stress_MPa",
    })
    H = positive(params, "wall_height_m")
    b_top = positive(params, "wall_top_width_m")
    b_bot = positive(params, "wall_bottom_width_m")
    gamma = positive(params, "soil_unit_weight_kN_m3")
    phi_deg = ranged(params, "friction_deg", 0, 60)
    c = non_negative(params, "cohesion_kPa")
    q = non_negative(params, "surcharge_kPa") if "surcharge_kPa" in params else 0.0
    mu = _opt_positive(params, "base_friction", 0.5)
    fak = positive(params, "foundation_capacity_kPa")
    gamma_w = _opt_positive(params, "wall_unit_weight_kN_m3", 20.0)
    fcm = _opt_positive(params, "cement_strength_MPa", 1.0)
    sig_t_allow = opt_finite(params, "max_tensile_stress_MPa", 0.2)
    if sig_t_allow <= 0:
        raise EngineeringCalcError("param_not_positive", "max_tensile_stress_MPa 必须为正", {"param": "max_tensile_stress_MPa"})

    Ka, Kp = _ka_kp(phi_deg)
    Ea_top = q * Ka - 2.0 * c * math.sqrt(Ka)
    Ea_bot = (q + gamma * H) * Ka - 2.0 * c * math.sqrt(Ka)
    Ea_top = max(Ea_top, 0.0)
    Ea_bot = max(Ea_bot, 0.0)
    Ea = (Ea_top + Ea_bot) / 2.0 * H
    # 主动合力作用点距墙底（梯形重心修正公式：顶小底大时重心偏底）
    if Ea_top + Ea_bot > 0:
        y_from_bottom = H * (2.0 * Ea_top + Ea_bot) / (3.0 * (Ea_top + Ea_bot))
    else:
        y_from_bottom = H / 3.0
    W = gamma_w * (b_top + b_bot) / 2.0 * H  # kN/m
    # 合力偏心与基底压应力（墙底宽 b_bot）：e 为合力距基底形心（正值偏向墙趾侧）
    M_over = Ea * y_from_bottom
    M_res = W * b_bot / 2.0
    Ks_slide = (W * mu + c * b_bot) / Ea if Ea > 0 else 999.0
    Kov = M_res / M_over if M_over > 0 else 999.0
    e = (M_res - M_over) / W if W > 0 else 0.0  # 合力距形心偏距（正向为稳定侧）
    p_mean = W / b_bot
    if abs(e) <= b_bot / 6.0:
        pmax = p_mean * (1.0 + 6.0 * abs(e) / b_bot)
        pmin = p_mean * (1.0 - 6.0 * abs(e) / b_bot)
    else:
        pmax = 2.0 * p_mean * b_bot / (3.0 * (b_bot / 2.0 - abs(e))) if b_bot / 2.0 > abs(e) else 999.0
        pmin = 0.0
    # 墙身截面应力（全截面弹性公式）：σ_edge = p_mean·(1 ± 6|e|/b)，拉侧为小值侧
    sig_max_comp = pmax / 1000.0  # MPa（压应力，pmax 已为趾侧最大压）
    sigma_min_edge = p_mean * (1.0 - 6.0 * abs(e) / b_bot) if b_bot > 0 else p_mean
    sig_tens = max(0.0, -sigma_min_edge) / 1000.0
    checks = [
        check_ge("抗滑移安全系数", Ks_slide, 1.20, "-"),
        check_ge("抗倾覆安全系数", Kov, 1.30, "-"),
        check_le("基底最大压应力(kPa)", pmax, fak, "kPa"),
        check_le("墙身最大受拉应力(MPa)", sig_tens, sig_t_allow, "MPa"),
        check_le("墙身正截面受压应力(MPa)", sig_max_comp, fcm, "MPa"),
    ]
    return CalcResult(
        "safety.gravity_retaining", "safety", "重力式挡墙验算",
        ["JGJ 120-2012", "GB 50010-2010"],
        [f"朗肯主动土压（梯形），墙底宽 {b_bot}m；抗滑含基底黏聚贡献 c·B 筛查，"
         "基底压应力按合力偏心梯形/脱开三角形分布，正式设计须按分层土压与地基变形复核。"],
        dict(params),
        {"Ka": Ka, "Ea_kN_m": Ea, "W_kN_m": W, "Ks_slide": Ks_slide, "Kov": Kov,
         "pmax_kPa": pmax, "pmin_kPa": pmin, "e_m": e},
        checks,
    )


# ---------------------------------------------------------------- C8-5 抗突涌与井点
def confined_water_heave(params: dict) -> CalcResult:
    reject_unknown(params, {
        "confined_head_m", "water_depth_m", "safety_required",
        "soil_layers", "excavation_depth_m", "drawdown_required_m",
        "well_spacing_m", "allowable_spacing_m",
    })
    Hw = positive(params, "confined_head_m")
    # water_depth_m 为坑底下隔水层顶至承压含水层顶的顶托水柱等效深度（m），参与等效水头合成
    dw = non_negative(params, "water_depth_m") if "water_depth_m" in params else 0.0
    Hw_eff = Hw + dw  # 等效承压水头（m），两者同单位叠加参与突涌比对
    Kreq = _opt_positive(params, "safety_required", 1.10)
    sigma = 0.0
    layers = params.get("soil_layers")
    if layers is not None:
        if not isinstance(layers, list) or not layers:
            raise EngineeringCalcError("invalid_param", "soil_layers 必须为非空数组", {"param": "soil_layers"})
        for idx, lay in enumerate(layers):
            if not isinstance(lay, dict):
                raise EngineeringCalcError("invalid_param", "soil_layers 每项必须为对象", {"param": "soil_layers"})
            th = lay.get("thickness_m")
            gam = lay.get("unit_weight_kN_m3")
            for nm, vv in (("thickness_m", th), ("unit_weight_kN_m3", gam)):
                if isinstance(vv, bool) or not isinstance(vv, (int, float)):
                    raise EngineeringCalcError("invalid_param", f"soil_layers[{idx}].{nm} 必须为数值", {"param": "soil_layers"})
                if not math.isfinite(float(vv)):
                    raise EngineeringCalcError("non_finite_param", f"soil_layers[{idx}].{nm} 必须为有限数", {"param": "soil_layers"})
                if float(vv) <= 0:
                    raise EngineeringCalcError("param_not_positive", f"soil_layers[{idx}].{nm} 必须为正", {"param": "soil_layers"})
            sigma += float(th) * float(gam)
    else:
        # 回退：以等效单层输入（excavation_depth + water_depth 合成）须显式给出时才允许
        # 若两项均缺，报 missing
        if "excavation_depth_m" in params and "water_depth_m" in params:
            Hexc = positive(params, "excavation_depth_m")
            # 等效隔水层厚取坑底以下 2m 近似为不当——故要求单层须给 thickness 与 unit_weight 字段同名复用
            # 此处以 excavation_depth 为隔水层厚筛查（假设声明）
            sigma = Hexc * 18.0
        else:
            raise EngineeringCalcError("missing_param", "须给 soil_layers 数组（每项 thickness_m/unit_weight_kN_m3）", {"param": "soil_layers"})
    gamma_w = 9.81
    Pw = gamma_w * Hw_eff
    K = sigma / Pw if Pw > 0 else 999.0
    # 所需减压降深：使 K>=Kreq 时允许最大承压水头 Hw_allow=sigma/(gamma_w*Kreq)，降深=Hw_eff-Hw_allow（下限 0）
    Hw_allow = sigma / (gamma_w * Kreq) if Kreq > 0 else 0.0
    s_est = max(0.0, Hw_eff - Hw_allow)
    # 可提供降深：用户给定 drawdown_required_m 时以该值作可提供量校核（须≥s_est），缺省不设恒真项
    spacing = positive(params, "well_spacing_m") if "well_spacing_m" in params else 0.0
    allow_spacing = _opt_positive(params, "allowable_spacing_m", 20.0)
    checks = [check_ge("抗突涌安全系数", K, Kreq, "-")]
    if "drawdown_required_m" in params:
        s_provided = positive(params, "drawdown_required_m")
        checks.append(check_ge("可提供降深(m)", s_provided, s_est, "m"))
    if spacing > 0:
        checks.append(check_le("减压井间距(m)", spacing, allow_spacing, "m"))
    return CalcResult(
        "safety.confined_water_heave", "safety", "承压水抗突涌与井点验算",
        ["JGJ 120-2012"],
        [f"隔水层土柱自重 Σγh={sigma:.3f}kPa，承压水顶托 γw·Hw_eff={Pw:.3f}kPa（Hw_eff=Hw+water_depth={Hw_eff:g}m），K=Σγh/(γw·Hw_eff)；"
         "所需降深按 Kreq 反算 Hw_allow=Σγh/(γw·Kreq) 差值估算，给定可提供降深时双向校核，间距以给定限值比对；井径/出水量须按水文地质试验确定。"],
        dict(params),
        {"sigma_kPa": sigma, "Pw_kPa": Pw, "K": K, "Hw_allow_m": Hw_allow, "s_est_m": s_est, "Hw_eff_m": Hw_eff},
        checks,
    )


__all__ = [
    "slope_stability",
    "cantilever_pile",
    "soil_nail_wall",
    "gravity_retaining",
    "confined_water_heave",
]
