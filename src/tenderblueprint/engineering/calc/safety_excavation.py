"""基坑支护、边坡与降排水计算（C8，JGJ 120-2012 + GB 50330）。

公式均为可手算的规范筛查模型；瑞典条分法用确定性网格搜索找最小安全系数，
所有土压力/稳定按朗肯与极限平衡筛查口径，正式设计须做分层与地下水组合复核。
"""
from __future__ import annotations

import math

from .base import (
    CalcResult,
    CheckItem,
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
from .safety_standard import review_fields


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _raise_non_positive(name: str):
    raise EngineeringCalcError("non_positive_capacity", f"{name} 非正，无法计算利用率/承载力比（fail-closed，不用999占位）")


def _parse_level(params: dict, name: str, allowed: set[int], default: int, label: str) -> int:
    """等级参数统一解析：拒 bool/字符串/NaN/±Inf/非整数/越界。"""
    if name not in params or params[name] is None:
        return int(default)
    raw = params[name]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise EngineeringCalcError("invalid_param", f"{name} 必须为数值等级 {sorted(allowed)} 之一", {"param": name})
    if not math.isfinite(float(raw)):
        raise EngineeringCalcError("non_finite_param", f"{name} 必须为有限数", {"param": name})
    if int(float(raw)) != float(raw) or int(float(raw)) not in allowed:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 {sorted(allowed)} 之一（{label}）", {"param": name})
    return int(float(raw))


def _ka_kp(phi_deg):
    Ka = math.tan(math.radians(45.0 - phi_deg / 2.0)) ** 2
    if Ka <= 0 or not math.isfinite(Ka):
        raise EngineeringCalcError("non_positive_capacity", "主动土压系数 Ka 非正/非有限（fail-closed）", {"param": "friction_deg"})
    return Ka, 1.0 / Ka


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
    sa_raw = params.get("slope_angle_deg")
    has_ratio = "slope_ratio_hv" in params and params.get("slope_ratio_hv") is not None
    has_angle = sa_raw is not None
    if has_ratio and has_angle:
        raise EngineeringCalcError("param_conflict", "slope_ratio_hv 与 slope_angle_deg 不得同时给出", {"param": "slope_ratio_hv"})
    if has_ratio:
        ratio = positive(params, "slope_ratio_hv")
    elif has_angle:
        ratio = None
    else:
        raise EngineeringCalcError("missing_param", "须给 slope_ratio_hv 或 slope_angle_deg 之一", {"param": "slope_ratio_hv"})
    gamma = positive(params, "soil_unit_weight_kN_m3")
    c = non_negative(params, "cohesion_kPa")
    phi_deg = ranged(params, "friction_deg", 0, 60)
    surcharge = non_negative(params, "surcharge_kPa") if "surcharge_kPa" in params else 0.0
    gwf = opt_finite(params, "groundwater_factor", 1.0)
    if not (0 < gwf <= 1.0):
        raise EngineeringCalcError("param_out_of_range", "groundwater_factor 须在 (0,1]（>1 会放大 c/tanφ 假通过）", {"param": "groundwater_factor"})
    Kreq = _opt_positive(params, "required_safety", 1.25)
    pit_level = _parse_level(params, "pit_level", {1, 2, 3}, 2, "JGJ 120 安全等级")
    slope_angle = sa_raw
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
    req_by_level = 1.35 if pit_level == 1 else (1.30 if pit_level == 2 else 1.25)
    # Kreq 以输入为准，但不得低于等级下限（取大者把关，避免输入放水）
    Kreq_eff = max(Kreq, req_by_level) if "required_safety" in params else req_by_level
    checks = [
        check_ge("最小安全系数", Ks, Kreq_eff, "-"),
        check_ge("水平投影/高度比 run/H", run / H, 1.0, "-") if not has_angle else check_le("坡角(deg)", math.degrees(math.atan(H / run)), 60.0, "deg"),
    ]
    results = {"Ks": Ks, "critical_deg": crit, "run_m": run, "Kreq": Kreq_eff,
               "pit_level": pit_level, "Kreq_by_level": {1: 1.35, 2: 1.30, 3: 1.25}, "Kreq_by_level_value": {1: 1.35, 2: 1.30, 3: 1.25}[pit_level]}
    results.update(review_fields(False, []))
    results["review_notes"] = ["simplified_swedish_10_slices_grid_search", "layered_circular_search_pending"]
    return CalcResult(
        "safety.slope_stability", "safety", "基坑放坡圆弧滑动稳定验算",
        ["JGJ 120-2012", "GB 50330-2013"],
        [f"简化瑞典条分法（10 条、圆心网格搜索 7×5=35 组），坡高 {H}m、水平投影 {run:.3f}m；"
         f"地下水折减系数 {gwf:g}（c 与 tanφ 同步折减）；JGJ 120-2012 4.2.3 圆弧稳定安全系数一级 1.35、二级 1.30、三级 1.25（输入 required_safety 不得低于下限）。正式设计须分层条分复核。"],
        dict(params),
        results,
        checks,
    )


# ---------------------------------------------------------------- C8-2 悬臂排桩
def cantilever_pile(params: dict) -> CalcResult:
    reject_unknown(params, {
        "excavation_depth_m", "embed_depth_m", "soil_unit_weight_kN_m3",
        "friction_deg", "cohesion_kPa", "surcharge_kPa",
        "pile_diameter_mm", "pile_spacing_m",
        "steel_area_mm2", "fy_MPa", "required_overturn", "required_heave",
        "safety_level",
    })
    H = positive(params, "excavation_depth_m")
    D = positive(params, "embed_depth_m")
    gamma = positive(params, "soil_unit_weight_kN_m3")
    phi_deg = ranged(params, "friction_deg", 0, 60)
    c = non_negative(params, "cohesion_kPa")
    q = non_negative(params, "surcharge_kPa") if "surcharge_kPa" in params else 0.0
    d = positive(params, "pile_diameter_mm")
    s = positive(params, "pile_spacing_m")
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
    if Mov <= 0:
        raise EngineeringCalcError("zero_overturning_demand", "抗倾覆分母（倾覆力矩）非正，无法计算抗倾覆系数（fail-closed）", {"param": "excavation_depth_m"})
    Kov = Mp / Mov
    # 最大弯矩（坑底截面筛查）：坑上段合力对坑底弯矩为主，嵌固段附加按 0.3 折减筛查
    Mmax = Ea1 * max(0.0, H - y1) + Ea2 * max(0.0, (H + D - ya) - H) * 0.3
    # 截面配筋承载力（均匀配筋圆截面近似：Mcap=0.38·As·fy·d_eff，d_eff 取 0.85d）
    M_pile = Mmax * s  # kN·m / 桩
    d_eff = 0.85 * d
    Mcap_pile = 0.38 * As * fy * d_eff / 1e6  # kN·m（As·fy(N)·d(mm)=N·mm /1e6）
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
    if denominator_b <= 0:
        raise EngineeringCalcError("non_positive_denominator", "抗隆起 legacy 分母非正（fail-closed）", {"param": "surcharge_kPa"})
    Kb = numerator_b / denominator_b
    pa_max = pa_tip
    # JGJ 120-2012 4.2.4 抗隆起：分母含嵌固段 l_d；安全等级 1/2/3 = 1.8/1.6/1.4；悬臂式可按注 3 不验，此处仍给出保守参考
    safety_level = _parse_level(params, "safety_level", {1, 2, 3}, 2, "JGJ 120 安全等级")
    Kreq_b_jgj = {1: 1.8, 2: 1.6, 3: 1.4}[safety_level]
    Kreq_b_eff = max(Kreq_b, Kreq_b_jgj) if "required_heave" in params else Kreq_b_jgj
    denominator_jgj = q + gamma * (H + D)
    if denominator_jgj <= 0:
        raise EngineeringCalcError("non_positive_denominator", "抗隆起分母非正（fail-closed）", {"param": "surcharge_kPa"})
    Kb_jgj = numerator_b / denominator_jgj
    checks = [
        check_ge("抗倾覆安全系数", Kov, Kreq_ov, "-"),
        check_le("最大弯矩与配筋承载力比", M_pile / Mcap_pile if Mcap_pile > 0 else _raise_non_positive("Mcap_pile"), 1.0, "-"),
        check_ge("坑底抗隆起安全系数(JGJ120 4.2.4)", Kb_jgj, Kreq_b_eff, "-"),
        check_ge("嵌固深度比 D/H", D / H, 0.8, "-"),
    ]
    results_c = {"Ka": Ka, "Kp": Kp, "Ea_kN_m": Ea, "Ep_kN_m": Ep, "Kov": Kov,
                 "Mmax_kNm_m": Mmax, "Mcap_pile_kNm": Mcap_pile, "Kb": Kb,
                 "Kb_jgj120": Kb_jgj, "Kreq_heave_jgj120": Kreq_b_jgj, "Kreq_heave_eff": Kreq_b_eff,
                 "safety_level": safety_level, "pa_max_kPa": pa_max}
    results_c.update(review_fields(False, []))
    results_c["review_notes"] = ["elastic_foundation_beam_internal_forces_not_modeled", "circular_section_appendix_B_pending", "embedded_moment_arm_pending_engineering_review"]
    return CalcResult(
        "safety.cantilever_pile", "safety", "悬臂式排桩支护验算",
        ["JGJ 120-2012"],
        [f"朗肯水土压力（黏性土 c 以 2c√K 折减筛查）；Ka={Ka:.4f} Kp={Kp:.4f}；"
         f"legacy Kb 为旧口径；JGJ 120-2012 4.2.4 抗隆起 Kb={Kb_jgj:.4f}≥{Kreq_b_jgj:g}（分母含嵌固段 D，等级 {safety_level}）。"
         "嵌固比 D/H≥0.8 为构造筛查；正式设计须按 JGJ 120 分层弹性地基梁/附录 B 复核。"],
        dict(params),
        results_c,
        checks,
        ["P1-7：嵌固段弯矩力臂表达式 Mmax 使用 ya 而非嵌固段自身形心（019），未经原规范/专业人员复核，禁止输出通过（fail-closed）；数值仅供复核。"],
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
        # S2 规范口径可选参数
        "bond_strength_kPa", "bar_strength_MPa", "nail_level",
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
    if d_bar >= d_bore:
        raise EngineeringCalcError("param_out_of_range", "nail_bar_diameter_mm 必须小于 nail_diameter_mm（钻孔）", {"param": "nail_bar_diameter_mm"})
    if 2.0 * r_grout * 1000.0 < d_bore - 1e-9:
        raise EngineeringCalcError("param_out_of_range", "浆体直径 2*r_grout 不得小于钻孔直径", {"param": "grouting_radius_m"})
    Tcap_nail = positive(params, "nail_tensile_design_kN")
    T_nail = positive(params, "nail_axial_force_kN")
    t_shot = positive(params, "shotcrete_thickness_mm")
    rho = ranged(params, "steel_ratio_percent", 1e-9, 100.0) if "steel_ratio_percent" in params else 0.2
    nail_level = _parse_level(params, "nail_level", {2, 3}, 2, "JGJ 120 土钉墙安全等级")
    Kt_req = 1.6 if nail_level == 2 else 1.4
    Ks_default = 1.30 if nail_level == 2 else 1.25
    Ks_req = max(_opt_positive(params, "overall_safety_required", Ks_default), Ks_default)

    Ka, Kp = _ka_kp(phi_deg)
    # grouting_radius_m 参与浆体直径（缺省取钻孔径/2）：抗拔界面直径 d_g=2*r_grout（mm）
    d_grout_mm = 2.0 * r_grout * 1000.0
    tau_assumed = "bond_strength_kPa" not in params
    if tau_assumed:
        tau = max(25.0, 0.5 * c)  # legacy 经验下限，非 JGJ 120 5.2.5 表值/试验值
    else:
        tau = positive(params, "bond_strength_kPa")
    R_pull = math.pi * d_grout_mm / 1000.0 * L_nail * tau  # kN（d mm->m，按浆体直径计）
    # 钢筋抗拉截面：As*f /1000
    A_bar = math.pi * d_bar ** 2 / 4.0
    bar_assumed = "bar_strength_MPa" not in params
    f_bar = positive(params, "bar_strength_MPa") if "bar_strength_MPa" in params else 295.0
    R_bar = A_bar * f_bar / 1000.0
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
    L_eff = max(0.0, L_nail - span)
    frac_eff = L_eff / L_nail if L_nail > 0 else 0.0
    R_pull_eff = math.pi * d_grout_mm / 1000.0 * L_eff * tau
    R_nail_eff = min(R_pull_eff, R_bar, Tcap_nail)
    # 每根有效抗拔取滑面后段承载力；楔体滑面交截总抗力近似 = n_per_m * R_nail_eff * 0.7（方向折减）
    T_add = n_per_m * R_nail_eff * 0.7
    # 无土钉基底抗滑：c*Ls + W*cos(theta)*tan(phi)
    R_soil = c * Ls + W * math.cos(theta) * math.tan(math.radians(phi_deg))
    D_slip = W * math.sin(theta)
    if D_slip <= 0:
        raise EngineeringCalcError("non_positive_denominator", "土钉墙内部稳定下滑分力非正（fail-closed）", {"param": "friction_deg"})
    Ks_int = (R_soil + T_add) / D_slip
    checks = [
        check_le("单根土钉轴向拉力(kN,全长抗拔)", T_nail, R_nail, "kN"),
        (check_le("单根土钉有效锚固段抗拔(kN)", T_nail, R_nail_eff, "kN") if R_nail_eff > 0
         else CheckItem("单根土钉有效锚固段抗拔(kN)", float(T_nail), 0.0, "kN", 0.0, False,
                        "有效锚固段为0，抗拔承载力为0（fail-closed，不钳制最小锚固段）")),
        check_le("钢筋抗拉截面承载力(kN)", T_nail, R_bar, "kN"),
        check_ge("喷射混凝土厚度(mm)", t_shot, 80.0, "mm"),
        check_ge("面层配筋率(%)", rho, 0.15, "%"),
        check_ge("单根土钉抗拔安全系数(JGJ120 5.2.1)", R_nail / T_nail if T_nail > 0 else _raise_non_positive("T_nail"), Kt_req, "-"),
        check_ge("内部整体稳定安全系数", Ks_int, Ks_req, "-"),
    ]
    results = {"R_pull_kN": R_pull, "R_pull_eff_kN": R_pull_eff, "L_eff_m": L_eff, "frac_eff": frac_eff,
               "R_bar_kN": R_bar, "R_nail_kN": R_nail, "R_nail_eff_kN": R_nail_eff,
               "Ks_internal": Ks_int, "tau_kPa": tau, "n_per_m": n_per_m,
               "nail_level": nail_level, "Kt_req": Kt_req, "Ks_req": Ks_req,
               "bond_strength_source": ("assumed_legacy" if tau_assumed else "input"),
               "bar_strength_MPa": f_bar}
    pending_sn = ["tau_table_or_test_pending"] if tau_assumed else []
    if bar_assumed:
        pending_sn.append("bar_strength_default_295MPa_pending")
    pending_sn.append("overall_stability_wedge_not_circular_arc")
    pending_sn.append("kt_full_length_R_nail_basis_unverified")
    results.update(review_fields(False, pending_sn))
    return CalcResult(
        "safety.soil_nail_wall", "safety", "土钉墙支护验算",
        ["JGJ 120-2012"],
        [f"单根抗拔 R_pull=π·d_g·L·τ={R_pull:.3f}kN（浆体直径 {d_grout_mm:g}mm，τ={tau:g}kPa，来源 {'legacy 经验下限（待核，须按 JGJ 120 5.2.5 表值或抗拔试验）' if tau_assumed else '入参给定'}），"
         f"滑面后有效段 L_eff={L_eff:.3f}m（占比 {frac_eff:.3f}），钢筋截面 {R_bar:.3f}kN（f={f_bar:g}MPa）；"
         f"单根土钉 Kt=R_nail/T_nail≥{Kt_req:g}（{nail_level}级，JGJ 120 5.2.1）；整体稳定按三角楔体+0.7方向折减筛查，Ks_req={Ks_req:g}，正式设计须按 JGJ 120 5.1.1 圆弧条分复核。"],
        dict(params),
        results,
        checks,
    )


# ---------------------------------------------------------------- C8-4 重力式挡墙
def gravity_retaining(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wall_height_m", "wall_top_width_m", "wall_bottom_width_m",
        "soil_unit_weight_kN_m3", "friction_deg", "cohesion_kPa",
        "surcharge_kPa", "base_friction", "foundation_capacity_kPa",
        "wall_unit_weight_kN_m3", "cement_strength_MPa",
        "max_tensile_stress_MPa", "base_water_pressure_kPa",
        "include_base_cohesion",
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
    u_base = non_negative(params, "base_water_pressure_kPa") if "base_water_pressure_kPa" in params else 0.0
    include_c_raw = params.get("include_base_cohesion", True)
    if not isinstance(include_c_raw, bool):
        raise EngineeringCalcError("invalid_param", "include_base_cohesion 必须为 bool", {"param": "include_base_cohesion"})
    include_c = include_c_raw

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
    # 019 P0-1：legacy 表达式 (M_res-M_over)/W 实为距墙趾力臂，不是形心偏心距；
    # 不凭模型补丁改公式，先 fail-closed：Ea=0/偏心越界直接拒绝，正常值保留并阻断通过。
    if Ea <= 0:
        raise EngineeringCalcError("unverified_model_boundary", "重力式挡墙 legacy 偏心距语义未核（e 实为距墙趾力臂）；Ea=0 边界禁止以 999/有限哨兵输出（fail-closed）", {"param": "cohesion_kPa"})
    M_over = Ea * y_from_bottom
    M_res = W * b_bot / 2.0
    c_term_slide = (c * b_bot) if include_c else 0.0
    W_eff_slide = max(W - u_base * b_bot, 0.0)
    Ks_slide = (W_eff_slide * mu + c_term_slide) / Ea
    Kov = M_res / M_over
    e = (M_res - M_over) / W if W > 0 else 0.0
    if abs(e) >= b_bot / 2.0:
        raise EngineeringCalcError("unverified_model_boundary", "重力式挡墙 legacy 偏心距落出基底半宽（e≥B/2），模型失效且语义未核，禁止输出 999（fail-closed）", {"param": "wall_bottom_width_m"})
    p_mean = W / b_bot
    if abs(e) <= b_bot / 6.0:
        pmax = p_mean * (1.0 + 6.0 * abs(e) / b_bot)
        pmin = p_mean * (1.0 - 6.0 * abs(e) / b_bot)
    else:
        pmax = 2.0 * p_mean * b_bot / (3.0 * (b_bot / 2.0 - abs(e)))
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
    results_g = {"Ka": Ka, "Ea_kN_m": Ea, "W_kN_m": W, "Ks_slide": Ks_slide, "Kov": Kov,
                 "pmax_kPa": pmax, "pmin_kPa": pmin, "e_m": e,
                 "base_water_pressure_kPa": u_base, "W_eff_slide_kN_m": W_eff_slide,
                 "base_cohesion_term_kN_m": c_term_slide}
    pending = ["overall_circular_stability_not_checked", "wall_section_stress_simplified", "P0-1_eccentricity_semantics_unverified"]
    results_g.update(review_fields(False, pending))
    results_g["review_notes"].extend(pending)
    return CalcResult(
        "safety.gravity_retaining", "safety", "重力式挡墙验算",
        ["JGJ 120-2012", "GB 50010-2010"],
        [f"朗肯主动土压（梯形），墙底宽 {b_bot}m；抗滑按 JGJ 120 6.1.1 (G−u_mB)tanφ+cB（u_m={u_base:g}kPa，cB 计入={include_c}），"
         "基底压应力按合力偏心梯形/脱开三角形分布；未做 6.1.3 整体圆弧稳定与墙身截面实际弯矩，正式设计须分层复核。"],
        dict(params),
        results_g,
        checks,
        ["P0-1：e=(M_res-M_over)/W 为距墙趾力臂而非形心偏心距，公式语义/坐标/作用点未经原规范与专业人员确认，禁止输出通过（fail-closed）；数值仅供复核。"],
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
    pending_cw: list[str] = []
    layers = params.get("soil_layers")
    if "soil_layers" in params and layers is None:
        raise EngineeringCalcError("invalid_param", "soil_layers 显式传入不得为 None（须为非空数组）", {"param": "soil_layers"})
    if layers is not None:
        if not isinstance(layers, list) or not layers:
            raise EngineeringCalcError("invalid_param", "soil_layers 必须为非空数组", {"param": "soil_layers"})
        for idx, lay in enumerate(layers):
            if not isinstance(lay, dict):
                raise EngineeringCalcError("invalid_param", "soil_layers 每项必须为对象", {"param": "soil_layers"})
            extra_l = set(lay) - {"thickness_m", "unit_weight_kN_m3"}
            if extra_l:
                raise EngineeringCalcError("unknown_param", f"soil_layers[{idx}] 未识别字段: {sorted(extra_l)}", {"param": "soil_layers"})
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
            # 回退假设未验证，显式记待核，不以单层默认容重冒充正式数据
            sigma = Hexc * 18.0
            pending_cw.append("soil_layers_missing_fallback_gamma18_hexc_unverified")
        else:
            raise EngineeringCalcError("missing_param", "须给 soil_layers 数组（每项 thickness_m/unit_weight_kN_m3）", {"param": "soil_layers"})
    gamma_w = 9.81
    Pw = gamma_w * Hw_eff
    if Pw <= 0:
        raise EngineeringCalcError("non_positive_denominator", "承压水压力非正，无法计算突涌安全系数（fail-closed）", {"param": "confined_head_m"})
    K = sigma / Pw
    # 所需减压降深：使 K>=Kreq 时允许最大承压水头 Hw_allow=sigma/(gamma_w*Kreq)，降深=Hw_eff-Hw_allow（下限 0）
    Hw_allow = sigma / (gamma_w * Kreq) if Kreq > 0 else 0.0
    s_est = max(0.0, Hw_eff - Hw_allow)
    # 可提供降深：用户给定 drawdown_required_m 时以该值作可提供量校核（须≥s_est），缺省不设恒真项
    if "excavation_depth_m" in params and layers is not None:
        _ = positive(params, "excavation_depth_m")  # 给出 layers 时仍须为合法正数（不参与公式）
    spacing = positive(params, "well_spacing_m") if "well_spacing_m" in params else None
    allow_spacing = positive(params, "allowable_spacing_m") if "allowable_spacing_m" in params else 20.0
    if spacing is None and "allowable_spacing_m" in params:
        raise EngineeringCalcError("missing_param", "校核井距须给出 well_spacing_m", {"param": "well_spacing_m"})
    if dw > 0:
        pending_cw.append("combined_water_head_datum_unverified")
    checks = [check_ge("抗突涌安全系数", K, Kreq, "-")]
    if "drawdown_required_m" in params:
        s_provided = positive(params, "drawdown_required_m")
        pending_cw.append("drawdown_required_as_available_unverified")
        if s_est > 0:
            checks.append(check_ge("可提供降深(m)", s_provided, s_est, "m"))
    if spacing is not None:
        if "allowable_spacing_m" not in params:
            pending_cw.append("allowable_spacing_default_unverified")
        checks.append(check_le("减压井间距(m)", spacing, allow_spacing, "m"))
    return CalcResult(
        "safety.confined_water_heave", "safety", "承压水抗突涌与井点验算",
        ["JGJ 120-2012"],
        [f"隔水层土柱自重 Σγh={sigma:.3f}kPa，承压水顶托 γw·Hw_eff={Pw:.3f}kPa（Hw_eff=Hw+water_depth={Hw_eff:g}m），K=Σγh/(γw·Hw_eff)；"
         "所需降深按 Kreq 反算 Hw_allow=Σγh/(γw·Kreq) 差值估算；入参 drawdown_required_m 在本实现中按“可提供降深”校核（命名语义待专业复核），间距以给定限值比对；井径/出水量须按水文地质试验确定。"],
        dict(params),
        {**{"sigma_kPa": sigma, "Pw_kPa": Pw, "K": K, "Hw_allow_m": Hw_allow, "s_est_m": s_est, "Hw_eff_m": Hw_eff},
         "well_spacing_m": spacing, "allowable_spacing_m": allow_spacing if spacing is not None else None,
         "spacing_checked": spacing is not None, "gamma_w": gamma_w,
         **review_fields(False, pending_cw)},
        checks,
    )


__all__ = [
    "slope_stability",
    "cantilever_pile",
    "soil_nail_wall",
    "gravity_retaining",
    "confined_water_heave",
]
