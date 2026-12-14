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
    """瑞典条分近似：坡面 1:1.5（H:V），坡高 H。
    返回 (Ks, 临界角deg)。条分近似：取 n=10 等宽竖条，圆弧圆心网格搜索。
    每条土柱以条中点处土体自重与沿弧切向抗剪强度 c + sigma*tanphi 计，
    坡面条顶覆 surcharge 均布超载折减为等效土柱高。
    """
    H = slope_V
    run = slope_H
    phi = math.radians(phi_deg)
    tanp = math.tan(phi)
    best = (float("inf"), 0.0)
    # 网格搜索圆心参数：圆心位于坡顶内侧 (x0, y0)，半径 R 使弧切坡脚与坡顶
    # 坐标系：原点坡脚 (0,0)，坡面升至 (run, H)，坡顶平台 x>=run 为地表。
    # 竖条 i: x_i 中点，条顶高 h_i(x)；条底弧深由圆决定。
    n = 10
    b = (run + H) / n  # 条宽覆盖坡面+坡顶邻近区
    for cx_factor in (0.5, 0.8, 1.0, 1.3, 1.6):
        for cy_factor in (1.0, 1.3, 1.6, 2.0):
            cx = run * cx_factor
            cy = H * cy_factor
            R = math.hypot(cx - 0.0, cy - 0.0)
            num = 0.0
            den = 0.0
            ok = True
            for i in range(n):
                x = (i + 0.5) * b
                # 条顶高：坡面上取直线上坡高，坡顶段取 H
                if x <= run:
                    h_top = H * (x / run) if run > 0 else H
                else:
                    h_top = H
                # 条底弧深：圆方程 y_bot = cy - sqrt(R^2-(x-cx)^2)（下半圆）
                dx = x - cx
                if abs(dx) >= R:
                    ok = False
                    break
                y_bot = cy - math.sqrt(R * R - dx * dx)
                h_col = h_top - y_bot
                if h_col <= 0:
                    continue
                # 弧面倾角近似：sin(theta) = dx/R
                s = dx / R
                cs = math.sqrt(max(1.0 - s * s, 0.0))
                W = gamma * h_col * b + surcharge * b * (1.0 if x > run else x / run)
                # 滑动方向分量 W*sin(theta)，法向 W*cos(theta)
                den += W * s
                # 抗滑：弧长近似 b/cos(theta)，强度 c*L + sigma*tan(phi)（sigma 用法向应力筛查）
                L_arc = b / cs if cs > 1e-9 else b
                sigma_n = W * cs / L_arc if L_arc > 0 else 0.0  # kPa (kN/m2 per m 宽条)
                num += c * L_arc + sigma_n * tanp * L_arc
            if not ok or den <= 0:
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
        raise EngineeringCalcError("invalid_param", "pit_level 必须为整数等级 1-3", {"param": "pit_level"})
    if int(level) != level or level not in (1, 2, 3):
        raise EngineeringCalcError("param_out_of_range", "pit_level 须为 1、2、3 之一", {"param": "pit_level"})
    pit_level = int(level)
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
    # 朗肯（黏性土以 c 折减近似：active 压力以 2c√Ka 削减，筛查口径）
    pa_top = q * Ka - 2.0 * c * math.sqrt(Ka)
    pa_bot = (q + gamma * H) * Ka - 2.0 * c * math.sqrt(Ka)
    pa_top = max(pa_top, 0.0)
    pa_bot = max(pa_bot, 0.0)
    # 被动区（坑底以下）：pp(z) = (q+gamma*H)*Kp + gamma*z*Kp + 2c√Kp - gamma*z*Ka...
    # 简化：被动合力按梯形，主动合力按梯形
    Ea = (pa_top + pa_bot) / 2.0 * H  # kN/m
    # 主动合力作用点（自坑顶）：梯形重心
    # 坑顶压强 pa_top 高 Hp1, 底 pa_bot 高 Hp2；重心距以底为参考简化取 H/3 近似偏保守
    ya = H / 3.0 + (pa_top / (pa_top + pa_bot)) * H / 6.0 if (pa_top + pa_bot) > 0 else H / 3.0
    # 被动：坑底压力（z=0 处已含 Ka 侧？）取 pp0=(q+gamma H)Kp+2c√Kp，底 ppD 再加 gamma*D*Kp
    pp0 = (q + gamma * H) * Kp + 2.0 * c * math.sqrt(Kp)
    ppD = pp0 + gamma * D * Kp
    Ep = (pp0 + ppD) / 2.0 * D
    yp = D / 3.0  # 自坑底近似（偏保守取 D/3~D/2，本计算取两端均值 D*0.42 口径由下面统一）
    yp = D * 0.40
    # 抗倾覆（以桩底为支点力矩比筛查）
    Mov = Ea * (H + D)  # 主动合力对桩底力矩近似（ya 自坑顶，至桩底 H+D-ya 处取全长近似偏安全）
    # 更严谨：Mo = Ea*(D + (H - ya))? ya 自坑顶计至底距 H-ya，桩底距 = D + H - ya
    Mov = Ea * (D + H - ya)
    Mp = Ep * yp
    Kov = Mp / Mov if Mov > 0 else 999.0
    # 最大弯矩（悬臂段剪力零点近似）：以坑顶主动合力对坑底弯矩近似 Mmax=Ea*(H-ya)
    Mmax = Ea * (H - ya + D * 0.2)  # kNm/m（含嵌固段附加筛查 0.2D）
    # 截面配筋承载力（单桩圆截面近似：Mcap = As*fy*0.85d + fc*Ac 近似贡献取 0.3 倍混凝土项筛查）
    Ac = math.pi * d * d / 4.0
    # 单桩每延米根数 1/s，单桩弯矩 Mmax*s
    M_pile = Mmax * s  # kN·m / 桩
    Mcap_pile = (As * fy * 0.85 * d / 1000.0 + 0.3 * fc * Ac * d / 1000.0) / 1000.0  # kN·m（As*fy(N)*0.85d(mm)=N·mm /1e6 = kN·m）
    Mcap_pile = (As * fy * 0.85 * d + 0.3 * fc * Ac * d) / 1e6
    # 抗隆起：Kb = (gamma*D*Nq + c*Nc ...) / (q+gamma*H) 近似，Nq=Kp, Nc=5.14*sqrt(Kp 近似) 取 Prandtl 筛查
    Nq = Kp
    Nc = 5.14 * math.sqrt(Kp) if Kp > 0 else 5.14
    gamma_D = gamma * D
    numerator_b = gamma_D * Nq + c * Nc + q * Nq
    denominator_b = q + gamma * H + gamma_D * 0.0  # 坑底隆起分母取坑上荷载口径
    denominator_b = q + gamma * H
    Kb = numerator_b / denominator_b if denominator_b > 0 else 999.0
    pa_max = pa_bot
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
    # 单根土钉极限抗拔：pi*d_bore*L*tau（tau=30+... 经验筛查取 c+... 用 tau= max(0.3c+...) 口径）
    tau = max(25.0, 0.5 * c)  # kPa 经验下限筛查（注满浆体与土体界面近似）
    R_pull = math.pi * d_bore / 1000.0 * L_nail * tau  # kN（d mm->m）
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
    # 每延米排数 = H/sv，每排每延米根数 = 1/sh；每根土钉贡献按抗滑分量近似 sin/cos 筛查
    n_per_m = (H / sv) * (1.0 / sh) * L_nail / L_nail  # 每延米总根数（长度已含抗力）
    # 每根有效抗拔取 R_nail；楔体滑面交截总抗力近似 = n_per_m * R_nail * 0.7（方向折减）
    T_add = n_per_m * R_nail * 0.7
    # 无土钉基底抗滑：c*Ls + W*cos(theta)*tan(phi)
    R_soil = c * Ls + W * math.cos(theta) * math.tan(math.radians(phi_deg))
    D_slip = W * math.sin(theta)
    Ks_int = (R_soil + T_add) / D_slip if D_slip > 0 else 999.0
    checks = [
        check_le("单根土钉轴向拉力(kN)", T_nail, R_nail, "kN"),
        check_le("钢筋抗拉截面承载力(kN)", T_nail, R_bar, "kN"),
        check_ge("喷射混凝土厚度(mm)", t_shot, 80.0, "mm"),
        check_ge("面层配筋率(%)", rho, 0.15, "%"),
        check_ge("内部整体稳定安全系数", Ks_int, Ks_req, "-"),
    ]
    return CalcResult(
        "safety.soil_nail_wall", "safety", "土钉墙支护验算",
        ["JGJ 120-2012"],
        [f"单根抗拔 R_pull=π·d·L·τ={R_pull:.3f}kN（τ 筛查 {tau:g}kPa），钢筋截面 {R_bar:.3f}kN，"
         "整体稳定按三角楔体+土钉加筋方向折减 0.7 筛查，正式设计须按 JGJ 120 圆弧条分复核。"],
        dict(params),
        {"R_pull_kN": R_pull, "R_bar_kN": R_bar, "R_nail_kN": R_nail,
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
    # 主动合力作用点距墙底（梯形重心）
    if Ea_top + Ea_bot > 0:
        y_from_bottom = H * (Ea_top + 2.0 * Ea_bot) / (3.0 * (Ea_top + Ea_bot))
    else:
        y_from_bottom = H / 3.0
    W = gamma_w * (b_top + b_bot) / 2.0 * H  # kN/m
    # 合力偏心与基底压应力（墙底宽 b_bot）
    M_over = Ea * y_from_bottom
    M_res = W * b_bot / 2.0
    Ks_slide = (W * mu + c * b_bot) / Ea if Ea > 0 else 999.0
    Kov = M_res / M_over if M_over > 0 else 999.0
    # 基底合力距左趾（抗倾覆侧取墙趾为原点，稳定力矩臂 b_bot/2）
    e = b_bot / 2.0 - (M_res - M_over) / W if W > 0 else 0.0
    # 等效偏心 e_from_centre：正值偏向墙趾
    e_centre = (W * (b_bot / 2.0) - M_over) / W if W > 0 else 0.0  # 合力距形心
    p_mean = W / b_bot
    if abs(e_centre) <= b_bot / 6.0:
        pmax = p_mean * (1.0 + 6.0 * abs(e_centre) / b_bot)
        pmin = p_mean * (1.0 - 6.0 * abs(e_centre) / b_bot)
    else:
        pmax = 2.0 * p_mean * b_bot / (3.0 * (b_bot / 2.0 - abs(e_centre))) if b_bot / 2.0 > abs(e_centre) else 999.0
        pmin = 0.0
    # 墙身应力：顶面以 Ea_top 水平推力对墙顶截面弯矩近似（梯形墙中部最不利近似取 H/2 处）
    # 简化：以基底 pmin（趾侧拉应力负值）与 pmax 为墙身正压/受拉筛查
    sig_max_comp = pmax / 1000.0  # MPa
    sig_tens = max(0.0, -pmin) / 1000.0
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
         "pmax_kPa": pmax, "pmin_kPa": pmin, "e_centre_m": e_centre},
        checks,
    )


# ---------------------------------------------------------------- C8-5 抗突涌与井点
def confined_water_heave(params: dict) -> CalcResult:
    reject_unknown(params, {
        "confined_head_m", "water_depth_m", "safety_required",
        "soil_layers", "excavation_depth_m", "drawdown_required_m",
        "well_spacing_m", "well_diameter_mm", "allowable_spacing_m",
    })
    Hw = positive(params, "confined_head_m")
    dw = positive(params, "water_depth_m") if "water_depth_m" in params else 0.0
    # water_depth_m 为承压水头高出坑底隔水层顶的等效水柱（m），由输入给定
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
    Pw = gamma_w * Hw
    K = sigma / Pw if Pw > 0 else 999.0
    s_req = positive(params, "drawdown_required_m") if "drawdown_required_m" in params else max(0.0, Hw - sigma / gamma_w / Kreq + 0.5)
    # 所需减压降深：使 K>=Kreq 时允许最大承压水头 Hw_allow=sigma/(gamma_w*Kreq)，降深=Hw-Hw_allow（下限 0）
    Hw_allow = sigma / (gamma_w * Kreq) if Kreq > 0 else 0.0
    s_est = max(0.0, Hw - Hw_allow)
    spacing = positive(params, "well_spacing_m") if "well_spacing_m" in params else 0.0
    allow_spacing = _opt_positive(params, "allowable_spacing_m", 20.0)
    required_drawdown = s_req if "drawdown_required_m" in params else s_est
    checks = [
        check_ge("抗突涌安全系数", K, Kreq, "-"),
        check_ge("可提供降深裕量(m)", required_drawdown, s_est, "m") if "drawdown_required_m" in params else check_le("所需降深(m)", s_est, Hw, "m"),
    ]
    if spacing > 0:
        checks.append(check_le("减压井间距(m)", spacing, allow_spacing, "m"))
    return CalcResult(
        "safety.confined_water_heave", "safety", "承压水抗突涌与井点验算",
        ["JGJ 120-2012"],
        [f"隔水层土柱自重 Σγh={sigma:.3f}kPa，承压水顶托 γw·Hw={Pw:.3f}kPa，K=Σγh/(γw·Hw)；"
         "所需降深按 Kreq 反算 Hw_allow=Σγh/(γw·Kreq) 差值估算，间距以给定限值比对；井径/出水量须按水文地质试验确定。"],
        dict(params),
        {"sigma_kPa": sigma, "Pw_kPa": Pw, "K": K, "Hw_allow_m": Hw_allow, "s_est_m": s_est},
        checks,
    )


__all__ = [
    "slope_stability",
    "cantilever_pile",
    "soil_nail_wall",
    "gravity_retaining",
    "confined_water_heave",
]
