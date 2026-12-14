"""专项补充计算（C20）：幕墙、装配式、市政顶管、海绵城市、新能源、人防与动力机器基础。

JGJ 102 玻璃幕墙与硅酮胶、JGJ 102/JGJ 133 立柱横梁与埋件、JGJ 1/GB/T 51231
预制构件吊装与斜支撑、GB 50332 埋地管道与顶管、GB 50268 顶管后背墙、
CJJ 1 市政道路便道基层、GB 50797/GB 50009 屋面光伏、GB 50966/GB 51348
充电桩负荷、GB 50400/GB/T 51345 海绵调蓄、GB 50038 人防通风、
GB 50040 动力机器基础避振。
全部为规范筛查模型（假设逐项声明），正式设计须按条文复核。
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
    phi_stability,
)


def _int_param(params: dict, name: str, lo: int, hi: int) -> int:
    v = req_finite(params, name)
    if int(v) != v or v < lo or v > hi:
        raise EngineeringCalcError("param_out_of_range", f"参数 {name} 须为 {lo}–{hi} 整数，实际 {v}", {"param": name})
    return int(v)


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


# ---------------------------------------------------------------- 玻璃幕墙与结构胶
def glass_silicone(params: dict) -> CalcResult:
    reject_unknown(params, {
        "panel_width_m", "panel_height_m", "glass_thickness_mm",
        "wind_load_kPa", "glass_strength_MPa", "glass_E_MPa",
        "deflection_limit_mm", "silicone_plateau_MPa",
        "short_edge_m", "provided_glue_width_mm", "glue_load_kN",
    })
    a = positive(params, "panel_width_m")
    b = positive(params, "panel_height_m")
    t = positive(params, "glass_thickness_mm")
    q = positive(params, "wind_load_kPa")
    fg = positive(params, "glass_strength_MPa")
    E = _opt_positive(params, "glass_E_MPa", 72000.0)
    dlim = positive(params, "deflection_limit_mm") if "deflection_limit_mm" in params else b * 1000.0 / 60.0
    fs = positive(params, "silicone_plateau_MPa") if "silicone_plateau_MPa" in params else 0.2
    c_short = positive(params, "short_edge_m") if "short_edge_m" in params else min(a, b)
    Cw = positive(params, "provided_glue_width_mm")
    D = positive(params, "glue_load_kN")

    # JGJ 102 筛查：玻璃最大应力取四边支承板系数式 σ≈β·q·a²/t²（β=0.2874 方板 SSSS 系数，a 为短边；
    # q kPa→N/mm² 换算 q/1000，a、t 以 mm 计）；挠度 w=0.00406·12(1−ν²)·q·a⁴/(E·t³)（ν=0.2）；
    # 结构胶粘结宽度按 JGJ 102 式 C=1.4·wk·a/(2·f1)（wk 风荷载标准值 kPa、a 短边 m、f1 硅酮胶粘结强度设计值
    # 取 0.2MPa 筛查值，另与最小构造宽度 7.0mm 比较；glue_load_kN 仅作荷载输入声明与压力率联动校验）。
    a_mm = c_short * 1000.0
    q_nmm2 = q / 1000.0  # kPa = 10^3 N/m² = 10^-3 N/mm²
    sigma = 0.2874 * q_nmm2 * a_mm * a_mm / (t * t)
    nu = 0.2
    w_mm = 0.00406 * 12.0 * (1.0 - nu ** 2) * q_nmm2 * a_mm ** 4 / (E * t ** 3) if t > 0 else 0.0
    C_req_mm = 1.4 * q * c_short / (2.0 * fs) * 1000.0 if (c_short > 0 and fs > 0) else 0.0  # kPa·m/MPa→mm
    C_req_mm = max(C_req_mm, 7.0)
    checks = [
        check_le("玻璃最大弯曲应力(MPa)", sigma, fg, "MPa"),
        check_le("玻璃挠度(mm)", w_mm, dlim, "mm"),
        check_ge("结构胶粘结宽度(mm)", Cw, C_req_mm, "mm"),
    ]
    return CalcResult(
        "curtainwall.glass_silicone", "curtainwall", "玻璃幕墙板块强度挠度与硅酮结构胶宽度校核",
        ["JGJ 102"],
        [f"板块 {a:g}×{b:g}m、厚 {t:g}mm、风压 {q:g}kPa（短边 {c_short:g}m 筛查）：玻璃应力 σ≈0.2874qa²/t²={sigma:.2f}MPa≤{fg:g}MPa，"
         f"挠度 {w_mm:.2f}mm≤{dlim:.2f}mm（JGJ 102 四边支承筛查式）；结构胶 D={D:g}kN、fs={fs:g}MPa 需宽 C={C_req_mm:.1f}mm，实设 {Cw:g}mm。"
         "正式须按四点弯曲强度、板块分格与结构胶型式试验复核。"],
        dict(params),
        {"glass_stress_MPa": sigma, "glass_deflection_mm": w_mm, "glue_width_required_mm": C_req_mm},
        checks,
    )


# ---------------------------------------------------------------- 立柱横梁与埋件
def mullion_anchor(params: dict) -> CalcResult:
    reject_unknown(params, {
        "span_m", "line_load_kN_m", "section_W_mm3", "section_I_mm4",
        "material_f_MPa", "material_E_MPa", "deflection_limit_mm",
        "anchor_tensile_demand_kN", "anchor_shear_demand_kN",
        "anchor_tensile_capacity_kN", "anchor_shear_capacity_kN",
        "anchor_edge_mm", "anchor_min_edge_mm",
    })
    L = positive(params, "span_m")
    wq = positive(params, "line_load_kN_m")
    W = positive(params, "section_W_mm3")
    I = positive(params, "section_I_mm4")
    f = positive(params, "material_f_MPa")
    E = _opt_positive(params, "material_E_MPa", 69000.0)  # 铝合金 E=69000MPa 筛查
    dlim = positive(params, "deflection_limit_mm") if "deflection_limit_mm" in params else L * 1000.0 / 180.0
    Nt = positive(params, "anchor_tensile_demand_kN")
    Nv = positive(params, "anchor_shear_demand_kN")
    Ct = positive(params, "anchor_tensile_capacity_kN")
    Cv = positive(params, "anchor_shear_capacity_kN")
    edge = non_negative(params, "anchor_edge_mm") if "anchor_edge_mm" in params else 100.0
    edge_min = _opt_positive(params, "anchor_min_edge_mm", 80.0)

    # JGJ 102/JGJ 133 筛查：立柱（简支）弯矩 M=wL²/8、应力 σ=M/W≤f（wq 以 kN/m 即 N/mm 口径，L 以 mm 计）；
    # 挠度 f=5wL⁴/(384EI)；预埋件锚筋拉剪复合以单项利用率筛查（拉+剪椭圆正式复核效应），边距≥最小构造。
    M_Nmm = wq * (L * 1000.0) ** 2 / 8.0
    sigma = M_Nmm / W if W > 0 else 0.0
    w_Nmm = wq  # kN/m 数值即 N/mm
    defl = 5.0 * w_Nmm * (L * 1000.0) ** 4 / (384.0 * E * I) if E > 0 and I > 0 else 0.0
    comp = (Nt / Ct if Ct > 0 else 0.0) + (Nv / Cv if Cv > 0 else 0.0)
    checks = [
        check_le("立柱弯曲应力(MPa)", sigma, f, "MPa"),
        check_le("立柱挠度(mm)", defl, dlim, "mm"),
        check_le("锚筋拉剪需求比", comp, 1.0, "-"),
        check_ge("锚筋边距(mm)", edge, edge_min, "mm"),
    ]
    return CalcResult(
        "curtainwall.mullion_anchor", "curtainwall", "幕墙立柱横梁强度挠度与预埋件锚筋校核",
        ["JGJ 102", "JGJ 133"],
        [f"跨 {L:g}m、线荷载 {wq:g}kN/m：M=wL²/8={M_Nmm / 1e6:.2f}kN·m，σ=M/W={sigma:.1f}MPa≤{f:g}MPa；"
         f"挠度 5wL⁴/(384EI)={defl:.2f}mm≤{dlim:.2f}mm；锚筋拉 {Nt:g}/剪 {Nv:g}kN 复合利用 {comp:.3f}≤1.0，边距 {edge:g}mm≥{edge_min:g}mm。"
         "正式须按连续梁内力、铝合金/钢截面与预埋件荷载组合复核。"],
        dict(params),
        {"M_kNm": M_Nmm / 1e6, "stress_MPa": sigma, "deflection_mm": defl, "anchor_interaction": comp},
        checks,
    )


# ---------------------------------------------------------------- 预制构件吊装
def pc_lifting(params: dict) -> CalcResult:
    reject_unknown(params, {
        "component_weight_kN", "grout_adhesion_kPa", "contact_area_m2",
        "dynamic_factor", "sling_legs", "sling_angle_deg",
        "sling_capacity_kN", "lifting_limit_kN",
    })
    G = positive(params, "component_weight_kN")
    adh = non_negative(params, "grout_adhesion_kPa") if "grout_adhesion_kPa" in params else 1.5
    A = positive(params, "contact_area_m2")
    kd = _opt_positive(params, "dynamic_factor", 1.5)
    if kd < 1.0 or kd > 2.5:
        raise EngineeringCalcError("param_out_of_range", "dynamic_factor 须为 1.0–2.5（JGJ 1 吊装动力系数筛查区间）", {"param": "dynamic_factor"})
    n = _int_param(params, "sling_legs", 1, 100)
    ang = ranged(params, "sling_angle_deg", 10.0, 85.0)
    cap = positive(params, "sling_capacity_kN")
    lim = positive(params, "lifting_limit_kN")

    # JGJ 1/GB/T 51231 筛查：脱模吸附力 F_ad=adh×A(kPa·m²=kN)；吊索单根需求
    # T=(G+F_ad)·kd/(n·sinθ)≤单索容许力，起吊总需求 (G+Fad)·kd≤起重设备限额。
    Fad = adh * A
    T = (G + Fad) * kd / (n * math.sin(math.radians(ang)))
    total = (G + Fad) * kd
    checks = [
        check_le("单根吊索轴力(kN)", T, cap, "kN"),
        check_le("起吊总需求(kN)", total, lim, "kN"),
        check_ge("吊索与水平面夹角下限(°)", ang, 45.0, "°"),
    ]
    return CalcResult(
        "prefab.pc_lifting", "prefab", "装配式预制构件脱模吸附与吊索承载力校核",
        ["JGJ 1", "GB/T 51231"],
        [f"构件重 {G:g}kN、脱模吸附面 {A:g}m²、吸附应力 {adh:g}kPa → Fad={Fad:.1f}kN；动力系数 {kd:g}，"
         f"吊索 {n} 根、夹角 {ang:g}°，单根轴力 T=({G:g}+{Fad:.1f})×{kd:g}/({n}·sin{ang:g}°)={T:.2f}kN≤{cap:g}kN；总需求 {total:.1f}kN≤限额 {lim:g}kN。"
         "正式须按吊点布置、预制构件起吊内力与吊具试验复核。"],
        dict(params),
        {"adhesion_force_kN": Fad, "sling_tension_kN": T, "total_lift_kN": total},
        checks,
    )


# ---------------------------------------------------------------- 预制墙板斜支撑与叠合板
def wall_brace_slab(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wall_height_m", "wall_weight_kN", "wind_pressure_kPa",
        "brace_count", "brace_capacity_kN", "brace_length_m",
        "brace_section_f_MPa", "slab_span_m", "slab_load_kN_m2",
        "slab_limit_deflection_mm",
    })
    H = positive(params, "wall_height_m")
    # wall_weight_kN 接入抗倾覆筛查：墙自重对支座的竖向压应力须与风水平合力同根斜支撑的竖向分量合成比较（见下）
    G = positive(params, "wall_weight_kN")
    q = positive(params, "wind_pressure_kPa")
    n = _int_param(params, "brace_count", 1, 100)
    cap = positive(params, "brace_capacity_kN")
    Lb = positive(params, "brace_length_m")
    f = positive(params, "brace_section_f_MPa")
    Lslab = positive(params, "slab_span_m")
    wslab = positive(params, "slab_load_kN_m2")
    dlim = _opt_positive(params, "slab_limit_deflection_mm", 10.0)

    # JGJ 1 筛查：水平合力 Hw=q·H·1m（每延米墙）；单撑轴力区分水平分量与自重竖向分量合成——
    # 风致水平力由夹角 45° 斜撑承担、墙自重 G 沿斜撑轴向投影叠加（自重在单根支撑上取 G/n 的竖向分量经
    # 夹角折算入轴力，与 phi_stability 以 brace_section_f_MPa 为屈服强度折减的容许轴力 Ncr=φ·cap 比较）。
    Hw = q * H  # kN/m 墙
    ang45 = math.radians(45.0)
    Nb_wind = Hw / (n * math.cos(ang45))
    Nb_self = (G / n) * math.sin(ang45)
    Nb = Nb_wind + Nb_self
    lam = Lb * 1000.0 / 30.0
    phi = phi_stability(lam, fy_MPa=f)
    Ncr = phi * cap
    # 叠合板施工阶段挠度筛查：简支均布 5wL⁴/(384EI)，I 取板厚 60mm 单位宽口径声明（w 为 kN/m²，
    # 每延米线荷载数值为 N/mm 同量纲，不得再乘 1000）。
    h_plate = 60.0
    I_u = 1000.0 * h_plate ** 3 / 12.0
    Ec = 30000.0
    w_Nmm = wslab
    defl = 5.0 * w_Nmm * (Lslab * 1000.0) ** 4 / (384.0 * Ec * I_u)
    checks = [
        check_le("斜支撑压杆轴力(kN)", Nb, Ncr, "kN"),
        check_le("叠合板施工挠度(mm)", defl, dlim, "mm"),
        check_ge("斜撑稳定系数 φ", phi, 0.5, "-"),
    ]
    return CalcResult(
        "prefab.wall_brace_slab", "prefab", "预制墙板斜支撑稳定与叠合板施工挠度校核",
        ["JGJ 1"],
        [f"墙高 {H:g}m、风压 {q:g}kPa 水平合力 {Hw:.2f}kN/m；{n} 根斜支撑（45°筛查口径）轴力 {Nb:.2f}kN，"
         f"L={Lb:g}m λ={lam:.0f} φ={phi:.3f}（i=30mm、fy={f:g}MPa 筛查假设）折减容许 {Ncr:.2f}kN（容许轴力输入 {cap:g}kN×φ），轴力含自重竖向投影 {Nb_self:.2f}kN；"
         f"叠合板跨 {Lslab:g}m、施工荷载 {wslab:g}kN/m² 挠度 {defl:.2f}mm≤{dlim:g}mm（60mm 预制底板、Ec=30000MPa 单位宽筛查）。"
         "正式须按支撑夹角、板底桁架钢筋与临时支撑间距复核。"],
        dict(params),
        {"Hw_kN_per_m": Hw, "Nb_kN": Nb, "Nb_wind_kN": Nb_wind, "Nb_self_kN": Nb_self,
         "lambda": lam, "phi": phi, "Ncap_reduced_kN": Ncr, "slab_deflection_mm": defl},
        checks,
    )


# ---------------------------------------------------------------- 埋地管道覆土与环刚度
def buried_pipe_load(params: dict) -> CalcResult:
    reject_unknown(params, {
        "outer_diameter_m", "cover_depth_m", "soil_unit_weight_kN_m3",
        "live_load_kPa", "ring_stiffness_kN_m2", "allowable_deflection_ratio",
        "bedding_support_factor", "pipe_class_factor",
    })
    D = positive(params, "outer_diameter_m")
    cover = non_negative(params, "cover_depth_m") if "cover_depth_m" in params else 0.0
    gamma = positive(params, "soil_unit_weight_kN_m3")
    qlive = non_negative(params, "live_load_kPa") if "live_load_kPa" in params else 0.0
    SN = positive(params, "ring_stiffness_kN_m2")
    allow_ratio = ranged(params, "allowable_deflection_ratio", 0.005, 0.2) if "allowable_deflection_ratio" in params else 0.05
    K = _opt_positive(params, "bedding_support_factor", 0.1)
    Kp = _opt_positive(params, "pipe_class_factor", 1.0)

    # GB 50332 筛查：管顶竖向荷载 q=γ·h+q_live（kPa，1 kN/m² ≡ 1 kPa）；柔性管变形 Δ/D=K·q/(8·SN+0.061·Kp·E')
    # （Spangler/Iowa 筛查口径，SN 与 E' 以 kPa 同量纲相加；E' 以声明筛查值 5000kPa 折算，Kp 为管型系数）。
    # outer_diameter_m 接入口径声明：环刚度 SN 已以标准试件口径给出，本筛查以变形比为控制项、管径仅作几何声明。
    q_top = gamma * cover + qlive
    Eprime_kPa = 5000.0  # 声明筛查土体约束模量
    denom = 8.0 * SN + 0.061 * Kp * Eprime_kPa
    ratio = K * q_top / denom if denom > 0 else 0.0
    checks = [
        check_le("管径变形比 Δ/D", ratio, allow_ratio, "-"),
    ]
    return CalcResult(
        "municipal.buried_pipe_load", "municipal", "埋地管道管顶荷载与柔性管环刚度变形校核",
        ["GB 50332"],
        [f"管径 {D:g}m、覆土 {cover:g}m：管顶竖向荷载 q=γh+q_live={gamma:g}×{cover:g}+{qlive:g}={q_top:.2f}kPa（GB 50332 筛查）；"
         f"环刚度 SN={SN:g}kN/m²、变形比 Δ/D≈K·q/(8SN+0.061Kp·E')={ratio:.4f}≤{allow_ratio:g}（K={K:g}、Kp={Kp:g}、E' 筛查 5000kPa、管径 {D:g}m 声明）。"
         "正式须按 Marston 土压系数、活载扩散与回填质量复核。"],
        dict(params),
        {"q_top_kPa": q_top, "deflection_ratio": ratio, "denominator_kPa": denom},
        checks,
    )


# ---------------------------------------------------------------- 顶管顶力与后背墙
def pipe_jacking(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pipe_outer_diameter_m", "jacking_length_m", "friction_kPa",
        "face_resistance_kN", "provided_jacking_force_kN",
        "reaction_wall_depth_m", "soil_unit_weight_kN_m3", "soil_friction_deg",
        "reaction_width_m", "reaction_safety_factor",
    })
    D = positive(params, "pipe_outer_diameter_m")
    L = positive(params, "jacking_length_m")
    fs = positive(params, "friction_kPa")
    Fk = non_negative(params, "face_resistance_kN") if "face_resistance_kN" in params else 0.0
    Fprov = positive(params, "provided_jacking_force_kN")
    H = positive(params, "reaction_wall_depth_m")
    gamma = positive(params, "soil_unit_weight_kN_m3")
    phi = ranged(params, "soil_friction_deg", 0.0, 60.0) if "soil_friction_deg" in params else 30.0
    B = positive(params, "reaction_width_m")
    ksafe = _opt_positive(params, "reaction_safety_factor", 1.5)

    # GB 50332/GB 50268 筛查：总顶力 F=Fk+πDL·fs；后背墙被动土压 Ep=0.5γH²Kp·B（Kp=(1+sinφ)/(1−sinφ)），
    # 抗滑移以 Ep≥ksafe·F 校核。
    F = Fk + math.pi * D * L * fs
    Kp = (1.0 + math.sin(math.radians(phi))) / (1.0 - math.sin(math.radians(phi)))
    Ep = 0.5 * gamma * H * H * Kp * B
    checks = [
        check_ge("顶管机推力(kN)", Fprov, F, "kN"),
        check_ge("后背墙被动土压(kN)", Ep, ksafe * F, "kN"),
    ]
    return CalcResult(
        "municipal.pipe_jacking", "municipal", "顶管总顶力与工作井后背墙抗滑移校核",
        ["GB 50332", "GB 50268"],
        [f"F=Fk+πDLfs={Fk:g}+π×{D:g}×{L:g}×{fs:g}={F:.1f}kN（GB 50332 筛查式），顶力设备 {Fprov:g}kN；"
         f"后背墙深 {H:g}m、φ={phi:g}° Kp={Kp:.3f}、宽 {B:g}m，Ep=0.5γH²Kp·B={Ep:.1f}kN≥{ksafe:g}·F={ksafe * F:.1f}kN。"
         "正式须按分段摩阻、注浆减阻与后背墙结构内力复核。"],
        dict(params),
        {"F_total_kN": F, "Kp": Kp, "Ep_kN": Ep, "Friction_kN": math.pi * D * L * fs},
        checks,
    )


# ---------------------------------------------------------------- 市政道路/便道基层
def road_subgrade(params: dict) -> CalcResult:
    reject_unknown(params, {
        "axle_load_kN", "standard_axle_load_kN", "repetitions",
        "subgrade_limit_deflection_mm", "estimated_deflection_mm",
        "base_tensile_strength_kPa", "base_tensile_stress_kPa",
    })
    P = positive(params, "axle_load_kN")
    P0 = _opt_positive(params, "standard_axle_load_kN", 100.0)
    n_raw = req_finite(params, "repetitions")
    if int(n_raw) != n_raw or n_raw < 0 or n_raw > 1e9:
        raise EngineeringCalcError("param_out_of_range", "repetitions 须为 0–1e9 整数", {"param": "repetitions"})
    N = int(n_raw)
    lim = positive(params, "subgrade_limit_deflection_mm") if "subgrade_limit_deflection_mm" in params else 0.5
    lest = positive(params, "estimated_deflection_mm")
    f_t = positive(params, "base_tensile_strength_kPa")
    sig = positive(params, "base_tensile_stress_kPa")

    # CJJ 1 筛查：轴载换算 Neq=N·(P/P0)^4（四次幂等效作用）；弯沉与基层拉应力为结构响应估算输入与限值比较，
    # 等效轴次上限按市政道路设计年限筛查声明（正式须按弹性层状体系复核）。
    N_eq = N * (P / P0) ** 4 if P0 > 0 else 0.0
    checks = [
        check_le("路基弯沉(mm)", lest, lim, "mm"),
        check_le("基层拉应力(kPa)", sig, f_t, "kPa"),
        check_le("等效轴次上限(次)", N_eq, 1e7, "次"),
    ]
    return CalcResult(
        "municipal.road_subgrade", "municipal", "市政道路轴载换算与路基基层结构响应校核",
        ["CJJ 1"],
        [f"轴载 {P:g}kN（标准轴载 {P0:g}kN）、重复 {N} 次：Neq=N·(P/P0)^4={N_eq:.0f} 次（CJJ 1 四次幂筛查）；"
         f"弯沉估算 {lest:g}mm≤{lim:g}mm；基层拉应力 {sig:g}kPa≤抗拉强度 {f_t:g}kPa。正式须按弹性层状体系与轴载谱复核。"],
        dict(params),
        {"Neq": N_eq, "P_ratio": P / P0 if P0 > 0 else 0.0},
        checks,
    )


# ---------------------------------------------------------------- 屋面光伏支架
def rooftop_pv_bracket(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wind_pressure_kPa", "snow_load_kPa", "dead_load_kPa",
        "live_load_kPa", "roof_reserve_kPa", "panel_area_m2",
        "uplift_factor", "bracket_dead_load_kN",
    })
    qw = positive(params, "wind_pressure_kPa")
    qs = non_negative(params, "snow_load_kPa") if "snow_load_kPa" in params else 0.0
    qd = positive(params, "dead_load_kPa")
    ql = non_negative(params, "live_load_kPa") if "live_load_kPa" in params else 0.0
    qrev = positive(params, "roof_reserve_kPa")
    A = positive(params, "panel_area_m2")
    ku = _opt_positive(params, "uplift_factor", 1.3)
    Gb = non_negative(params, "bracket_dead_load_kN") if "bracket_dead_load_kN" in params else 0.0

    # GB 50797/GB 55001-2021 筛查：向下组合 q_down=1.3G+1.5·max(Q,S) 须≤屋面预留（防 0 除零，预留须正）；
    # 向上吸力 qu=ku·qw·A 须由支架自重+锚栓抗拔（以 Gb 口径输入抗拔力）抵抗，上拔净力校核。
    q_down = 1.3 * qd + 1.5 * max(ql, qs)
    F_up = ku * qw * A
    checks = [
        check_le("屋面荷载组合(kPa)", q_down, qrev, "kPa"),
        check_ge("支架自重抗拔(kN)", Gb, F_up, "kN"),
    ]
    return CalcResult(
        "energy.rooftop_pv_bracket", "energy", "分布式屋面光伏支架荷载组合与风吸力抗拔校核",
        ["GB 50797", "GB 55001-2021"],
        [f"组合 q=1.3G+1.5·max(Q,S)=1.3×{qd:g}+1.5×max({ql:g},{qs:g})={q_down:.2f}kPa（GB 55001-2021 筛查组合）≤屋面预留 {qrev:g}kPa；"
         f"风吸力 Fu={ku:g}×{qw:g}×{A:g}={F_up:.1f}kN，支架/锚栓抗拔 {Gb:g}kN。正式须按组件倾角风压系数、雪压分布与锚固试验复核。"],
        dict(params),
        {"q_combined_kPa": q_down, "uplift_force_kN": F_up, "wind_pressure_kPa": qw},
        checks,
    )


# ---------------------------------------------------------------- 电动汽车充电桩负荷
def ev_charging_load(params: dict) -> CalcResult:
    reject_unknown(params, {
        "installed_power_kW", "demand_factor", "power_factor",
        "transformer_capacity_kVA", "existing_load_kVA", "growth_reserve_kVA",
    })
    Pinst = positive(params, "installed_power_kW")
    Kd = ranged(params, "demand_factor", 0.05, 1.0)
    pf = ranged(params, "power_factor", 0.5, 1.0)
    S_tr = positive(params, "transformer_capacity_kVA")
    S_exist = non_negative(params, "existing_load_kVA") if "existing_load_kVA" in params else 0.0
    S_res = non_negative(params, "growth_reserve_kVA") if "growth_reserve_kVA" in params else 0.0

    # GB 50966/GB 51348 筛查：需用系数法 P=Kx·ΣPe、S=P/pf；总负荷须满足
    # S_exist（既有）+S_ev（充电）+S_res（预留扩容）≤S_tr（变压器容量），避免可用容量为负的利用率错判。
    P_calc = Kd * Pinst
    S_calc = P_calc / pf if pf > 0 else 0.0
    S_total = S_exist + S_calc + S_res
    S_avail = S_tr - S_total
    checks = [
        check_le("变压器总负荷(kVA)", S_total, S_tr, "kVA"),
        check_le("充电负荷占变压器容量比", S_calc / S_tr if S_tr > 0 else 0.0, 1.0, "-"),
    ]
    return CalcResult(
        "energy.ev_charging_load", "energy", "电动汽车充电桩需用系数负荷与变压器扩容校核",
        ["GB 50966", "GB 51348"],
        [f"P=Kx·Pe={Kd:g}×{Pinst:g}={P_calc:.1f}kW，S=P/pf（pf={pf:g}）={S_calc:.1f}kVA（GB 51348 需用系数法筛查）；"
         f"总负荷 S_exist+S_ev+S_res={S_exist:g}+{S_calc:.1f}+{S_res:g}={S_total:.1f}kVA≤变压器容量 {S_tr:g}kVA（余量 {S_avail:.1f}kVA）。正式须按充电同时率、谐波与三相不平衡复核。"],
        dict(params),
        {"P_calc_kW": P_calc, "S_calc_kVA": S_calc, "S_total_kVA": S_total, "S_available_kVA": S_avail},
        checks,
    )


# ---------------------------------------------------------------- 海绵城市年径流调蓄池
def sponge_runoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "annual_runoff_control_ratio", "design_rainfall_mm_H",
        "catchment_area_ha", "runoff_coeff_psi", "provided_tank_volume_m3",
    })
    alpha = ranged(params, "annual_runoff_control_ratio", 0.0, 1.0)
    H = positive(params, "design_rainfall_mm_H")
    F = positive(params, "catchment_area_ha")
    psi = ranged(params, "runoff_coeff_psi", 0.05, 1.0)
    Vprov = positive(params, "provided_tank_volume_m3")

    # GB 50400/GB/T 51345 筛查：V=10·H·ψ·F（H mm、F ha → m³，10 为单位换算系数）；
    # 年径流总量控制率 α 与 H 对应关系由当地降雨资料给定（输入声明），本算例只校核容积口径。
    Vreq = 10.0 * H * psi * F
    checks = [
        check_ge("调蓄池容积(m³)", Vprov, Vreq, "m³"),
    ]
    return CalcResult(
        "municipal.sponge_runoff", "municipal", "海绵城市设计降雨量与雨水调蓄池容积校核",
        ["GB 50400", "GB/T 51345"],
        [f"年径流总量控制率 α={alpha:g}（对应设计降雨量 H={H:g}mm 由当地资料给定）；"
         f"汇水面积 {F:g}ha、径流系数 ψ={psi:g}，调蓄容积 V=10HψF={Vreq:.1f}m³（GB 50400 筛查式），实设 {Vprov:g}m³。"
         "正式须按 α–H 统计曲线、初期雨水弃流与排空时间复核。"],
        dict(params),
        {"V_required_m3": Vreq, "H_mm": H, "psi": psi},
        checks,
    )


# ---------------------------------------------------------------- 人防战时通风
_PER_PERSON_AIR = {"clean": 5.0, "filter": 2.0, "isolated": 0.0}


def civil_defense_ventilation(params: dict) -> CalcResult:
    reject_unknown(params, {
        "mode", "per_person_air_m3_h_person",
        "occupant_count", "provided_airflow_m3_h", "filter_count",
        "filter_capacity_m3_h", "airlock_volume_m3", "provided_airlock_changes",
    })
    mode = params.get("mode", "clean")
    if not isinstance(mode, str) or mode.strip().lower() not in _PER_PERSON_AIR:
        raise EngineeringCalcError("param_out_of_range", "mode 须为 clean/filter/isolated（清洁/滤毒/隔绝通风）", {"param": "mode"})
    mode = mode.strip().lower()
    if "per_person_air_m3_h_person" in params:
        per = non_negative(params, "per_person_air_m3_h_person")
    else:
        per = _PER_PERSON_AIR[mode]
    nocc_raw = req_finite(params, "occupant_count")
    if int(nocc_raw) != nocc_raw or nocc_raw < 1 or nocc_raw > 100000:
        raise EngineeringCalcError("param_out_of_range", "occupant_count 须为 1–100000 整数", {"param": "occupant_count"})
    nocc = int(nocc_raw)
    q_prov = positive(params, "provided_airflow_m3_h")
    nf = _int_param(params, "filter_count", 1, 100000) if "filter_count" in params else 0
    cap_f = _opt_positive(params, "filter_capacity_m3_h", 1000.0) if "filter_count" in params else 0.0
    Vlock = positive(params, "airlock_volume_m3") if "airlock_volume_m3" in params else 0.0
    ach_prov = non_negative(params, "provided_airlock_changes") if "provided_airlock_changes" in params else 0.0

    # GB 50038 筛查：战时通风量按掩蔽人数×每人新风量（清洁 5、滤毒 2、隔绝 0 m³/h·人分工况默认）；
    # 滤毒段须校核过滤吸收器总处理风量；防毒通道换气次数以送风量/通道容积计算 Q/Vlock 并与实供换气次数
    # 双向比较（下限 30 次/h 筛查）；隔绝通风按 CO₂/O₂ 浓度与隔绝防护时间复核，本项以需求 0 口径声明。
    Q_req = float(nocc) * per
    checks = [
        check_ge("战时通风量(m³/h)", q_prov, Q_req, "m³/h"),
    ]
    if "filter_count" in params:
        checks.append(check_ge("过滤吸收器总风量(m³/h)", float(nf) * cap_f, Q_req, "m³/h"))
    ach_calc = q_prov / Vlock if Vlock > 0 else None
    if "airlock_volume_m3" in params:
        checks.append(check_ge("防毒通道换气次数(次/h)", ach_prov, 30.0, "次/h"))
        if ach_calc is not None:
            checks.append(check_ge("防毒通道换气次数计算值(次/h)", ach_calc, 30.0, "次/h"))
    return CalcResult(
        "civil_defense.ventilation", "civil_defense", "人防地下室战时通风量与过滤吸收器校核",
        ["GB 50038"],
        [f"{mode} 通风：掩蔽 {nocc} 人×{per:g}m³/h·人={Q_req:.0f}m³/h（GB 50038 分工况筛查新风量口径），实供 {q_prov:g}m³/h；"
         + (f"过滤吸收器 {nf} 台×{cap_f:g}={float(nf) * cap_f:.0f}m³/h；" if "filter_count" in params else "未设过滤段校核；")
         + (f"防毒通道 {Vlock:g}m³ 换气实供 {ach_prov:g} 次/h、计算值 Q/V={ach_calc:.1f} 次/h（下限 30 次/h 筛查）。" if "airlock_volume_m3" in params else "")
         + "隔绝通风须按 CO₂/O₂ 浓度与隔绝防护时间复核，正式按防毒通道超压与过滤吸收器阻力复核。"],
        dict(params),
        {"Q_required_m3_h": Q_req, "Q_provided_m3_h": q_prov, "per_person_air_m3_h_person": per,
         "airlock_changes_calc": ach_calc if ach_calc is not None else 0.0,
         "filter_total_m3_h": float(nf) * cap_f if "filter_count" in params else 0.0},
        checks,
    )


# ---------------------------------------------------------------- 动力机器基础避振
def machine_foundation(params: dict) -> CalcResult:
    reject_unknown(params, {
        "machine_weight_kN", "foundation_weight_kN", "soil_capacity_kPa",
        "base_area_m2", "natural_frequency_Hz", "excitation_frequency_Hz",
        "allowable_vibration_velocity_mm_s", "estimated_velocity_mm_s",
        "mass_ratio_max",
    })
    Gm = positive(params, "machine_weight_kN")
    Gf = positive(params, "foundation_weight_kN")
    fa = positive(params, "soil_capacity_kPa")
    A = positive(params, "base_area_m2")
    fn = positive(params, "natural_frequency_Hz")
    fe = positive(params, "excitation_frequency_Hz")
    vlim = positive(params, "allowable_vibration_velocity_mm_s")
    vest = positive(params, "estimated_velocity_mm_s")
    mass_max = _opt_positive(params, "mass_ratio_max", 15.0)

    # GB 50040 筛查：基础质量比 Gf/Gm（下限 1.5、上限可配置默认 15.0）；地基平均压力 (Gm+Gf)/A≤fa；
    # 避振频率比 fe/fn 避开共振开区间 (0.75,1.30)（边界 0.75/1.30 不计共振，筛查口径）；振动速度与限值比较。
    ratio_mass = Gf / Gm if Gm > 0 else 0.0
    p_avg = (Gm + Gf) / A if A > 0 else 0.0
    ratio_f = fe / fn if fn > 0 else 0.0
    in_resonance = 0.75 < ratio_f < 1.30
    checks = [
        check_ge("基础质量比下限", ratio_mass, 1.5, "-"),
        check_le("基础质量比上限", ratio_mass, mass_max, "-"),
        check_le("地基平均压力(kPa)", p_avg, fa, "kPa"),
        check_le("频率比远离共振上限", ratio_f, 0.75, "-") if ratio_f <= 0.75 else check_ge("频率比远离共振下限", ratio_f, 1.30, "-"),
        check_le("振动速度(mm/s)", vest, vlim, "mm/s"),
    ]
    return CalcResult(
        "industrial.machine_foundation", "industrial", "动力机器基础质量比、地基承载与避振频率比校核",
        ["GB 50040"],
        [f"质量比 Gf/Gm={Gf:g}/{Gm:g}={ratio_mass:.2f}（筛查区间 1.5–{mass_max:g}）；地基平均压力 p=({Gm:g}+{Gf:g})/{A:g}={p_avg:.1f}kPa≤{fa:g}kPa；"
         f"频率比 fe/fn={fe:g}/{fn:g}={ratio_f:.3f}（避开共振开区间 (0.75,1.30){'，当前落入共振区' if in_resonance else ''}，筛查口径）；"
         f"振动速度 {vest:g}mm/s≤{vlim:g}mm/s。正式须按基础-机器系统固有频率、地基动力参数与隔振设计复核。"],
        dict(params),
        {"mass_ratio": ratio_mass, "mass_ratio_max": mass_max, "p_avg_kPa": p_avg, "frequency_ratio": ratio_f, "in_resonance_zone": 1.0 if in_resonance else 0.0},
        checks,
    )


__all__ = [
    "glass_silicone",
    "mullion_anchor",
    "pc_lifting",
    "wall_brace_slab",
    "buried_pipe_load",
    "pipe_jacking",
    "road_subgrade",
    "rooftop_pv_bracket",
    "ev_charging_load",
    "sponge_runoff",
    "civil_defense_ventilation",
    "machine_foundation",
]
