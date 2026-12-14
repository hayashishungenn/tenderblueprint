"""动力工程计算（C3-6，GB 50235 / GB 50029）。"""
from __future__ import annotations

import math

from .base import CalcResult, EngineeringCalcError, check_le, opt_finite, positive, ranged, reject_unknown


def steam_expansion(params: dict) -> CalcResult:
    reject_unknown(params, {"pipe_length_m", "temp_low_C", "temp_high_C", "alpha_per_C", "compensator_capacity_m", "allowable_thrust_kN", "fixed_support_spacing_m"})
    L = positive(params, "pipe_length_m")
    Tl = ranged(params, "temp_low_C", -50, 100)
    Th = ranged(params, "temp_high_C", -50, 600)
    if Th <= Tl:
        raise EngineeringCalcError("param_out_of_range", "temp_high_C 须大于 temp_low_C")
    alpha = positive(params, "alpha_per_C") if "alpha_per_C" in params else 12e-6
    cap = positive(params, "compensator_capacity_m") if "compensator_capacity_m" in params else 0.2
    thrust_allow = positive(params, "allowable_thrust_kN") if "allowable_thrust_kN" in params else 100.0
    spacing = positive(params, "fixed_support_spacing_m") if "fixed_support_spacing_m" in params else L
    if spacing > L:
        raise EngineeringCalcError("param_out_of_range", "fixed_support_spacing_m 不得大于 pipe_length_m")
    dT = Th - Tl
    # 热伸长按固定支架间距段计算（单段膨胀量与补偿器需求口径）
    dL = alpha * spacing * dT
    # 残余推力筛查式（无虚构管径）：F = Ea·Aeff·α·ΔT·残余比；Aeff 以设计压力口径外径估算不可得时
    # 改用单位长度摩擦推力近似 F = μ·w·spacing/2（w≈0.8kN/m，每延米摩擦），并在假设中声明。
    mu_fric = 0.3
    w_self = 0.8  # kN/m 估算自重（正式按管表）
    F = mu_fric * w_self * spacing / 2 * (1 + dL * 10)  # kN 筛查式（膨胀越大残余越大）
    F_pa = F
    checks = [
        check_le("热伸长量(m)", dL, cap, "m"),
        check_le("热伸长量含10%裕量(m)", dL * 1.1, cap, "m"),
        check_le("固定支架推力(kN)", F, thrust_allow, "kN"),
    ]
    return CalcResult("power.steam_expansion", "power", "蒸汽管道热膨胀与补偿校核",
        ["GB 50235-2010"],
        [f"ΔL=α·spacing·ΔT（spacing={spacing:g}m），α={alpha}/℃；残余推力为摩擦筛查式（无虚构管径），正式按管径壁厚与补偿器型号复核。"],
        dict(params), {"dL_m": dL, "dL_total_m": alpha * L * dT, "dT_C": dT, "F_residual_kN": F}, checks)


def compressed_air(params: dict) -> CalcResult:
    reject_unknown(params, {"flow_m3_min", "pipe_inner_diameter_mm", "pressure_bar", "pipe_length_m", "friction_factor", "allowable_pressure_drop_bar"})
    Q = positive(params, "flow_m3_min") / 60  # m3/s (标况近似按工作容积流率)
    d = positive(params, "pipe_inner_diameter_mm") / 1000
    P = positive(params, "pressure_bar")
    L = positive(params, "pipe_length_m")
    lam = opt_finite(params, "friction_factor", 0.02)
    if lam <= 0:
        raise EngineeringCalcError("param_not_positive", "friction_factor 必须为正")
    dP_allow = positive(params, "allowable_pressure_drop_bar") if "allowable_pressure_drop_bar" in params else 0.1
    # 统一标况：0℃ 密度 1.293 kg/m3；工况 20℃、Pabs=(P+1)bar，质量守恒 Qwork=Qstd*rho_std/rho_work
    rho_std = 1.293
    rho_work = rho_std * (P + 1.0) * (273.0 / 293.0)
    A = math.pi * d * d / 4
    Qwork = Q * rho_std / rho_work
    v = Qwork / A
    dP = lam * (L / d) * rho_work * v * v / 2 / 1e5  # bar
    checks = [
        check_le("管内流速(m/s)", v, 12.0, "m/s"),
        check_le("沿程压降(bar)", dP, dP_allow, "bar"),
        check_le("工作压力上限(bar)", P, 16.0, "bar"),
    ]
    return CalcResult("power.compressed_air", "power", "压缩空气管道压降校核",
        ["GB 50029"],
        [f"流率按标况折算工作容积（P={P}bar 表压）；流速上限 12 m/s、压降上限 {dP_allow}bar 筛查，正式按 GB 50029 与管径表复核。"],
        dict(params), {"v_m_s": v, "dP_bar": dP, "rho_work": rho_work}, checks)


def pipe_support_span(params: dict) -> CalcResult:
    reject_unknown(params, {"pipe_outer_diameter_mm", "pipe_wall_mm", "span_m", "pipe_weight_kg_m", "medium_weight_kg_m", "insulation_weight_kg_m", "water_weight_kg_m", "allowable_deflection_mm", "steel_grade_f_MPa"})
    D = positive(params, "pipe_outer_diameter_mm")
    t = positive(params, "pipe_wall_mm")
    if t * 2 >= D:
        raise EngineeringCalcError("param_out_of_range", "壁厚组合不合理（2t≥D）")
    span = positive(params, "span_m")
    own = positive(params, "pipe_weight_kg_m") if "pipe_weight_kg_m" in params else 20.0
    med = opt_finite(params, "medium_weight_kg_m", 0.0)
    ins = opt_finite(params, "insulation_weight_kg_m", 0.0)
    wat = opt_finite(params, "water_weight_kg_m", 0.0)
    if min(med, ins, wat) < 0:
        raise EngineeringCalcError("param_negative", "介质/保温/水重不得为负")
    allow_defl = positive(params, "allowable_deflection_mm") if "allowable_deflection_mm" in params else 10.0
    f = opt_finite(params, "steel_grade_f_MPa", 205.0)
    if f <= 0:
        raise EngineeringCalcError("param_not_positive", "steel_grade_f_MPa 必须为正")
    dmm = D - 2 * t
    I = math.pi * (D ** 4 - dmm ** 4) / 64  # mm4
    W = I / (D / 2)
    w_Nm = (own + med + ins + wat) * 9.81
    M = w_Nm * span ** 2 / 8  # N·m
    sig = M * 1000 / W
    defl = 5 * (w_Nm / 1000) * (span * 1000) ** 4 / (384 * 206000 * I)
    # 双控最大跨距：挠度 Lmax_d ∝ L^4 反解；强度 Lmax_s 由 σ∝L^2 反解；取较小值
    Lmax_defl = span * (allow_defl / defl) ** 0.25 if defl > 0 else 99.0
    Lmax_sig = span * math.sqrt(f / sig) if sig > 0 else 99.0
    Lmax = min(Lmax_defl, Lmax_sig)
    checks = [
        check_le("弯曲应力(MPa)", sig, f, "MPa"),
        check_le("挠度(mm)", defl, allow_defl, "mm"),
        check_le("跨距/允许跨距(双控取小)", span, Lmax, "m"),
    ]
    return CalcResult("power.pipe_support_span", "power", "金属管道支吊架最大跨距校核",
        ["GB 50235-2010"],
        [f"简支梁强度+挠度双控；荷载合计 {own+med+ins+wat:.1f} kg/m（含介质/保温/试压水）；允许挠度 {allow_defl}mm，正式按 GB 50235 跨距表复核。"],
        dict(params), {"sigma_MPa": sig, "deflection_mm": defl, "Lmax_m": Lmax, "total_weight_kg_m": own + med + ins + wat}, checks)
