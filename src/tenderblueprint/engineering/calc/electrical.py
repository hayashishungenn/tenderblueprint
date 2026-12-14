"""电气工程计算（C3-4，JGJ/T 46-2024 / GB 50054 / GB 50034）。"""
from __future__ import annotations

import math

from ..materials import get_cable_spec
from .base import CalcResult, EngineeringCalcError, check_le, opt_finite, positive, ranged, reject_unknown


def temp_power(params: dict) -> CalcResult:
    reject_unknown(params, {"installed_power_kW", "demand_factor", "power_factor", "transformer_capacity_kVA", "voltage_V", "phases"})
    Pinst = positive(params, "installed_power_kW")
    Kd = ranged(params, "demand_factor", 0.05, 1.0)
    pf = ranged(params, "power_factor", 0.1, 1.0)
    U = opt_finite(params, "voltage_V", 380.0)
    if U <= 0:
        raise EngineeringCalcError("param_not_positive", "voltage_V 必须为正")
    ph = params.get("phases", 3)
    if ph not in (1, 3):
        raise EngineeringCalcError("param_out_of_range", "phases 须为 1 或 3")
    cap = positive(params, "transformer_capacity_kVA") if "transformer_capacity_kVA" in params else 400.0
    Pj = Kd * Pinst
    Qj = Pj * math.tan(math.acos(pf))
    Sj = Pj / pf
    Ij = Sj * 1000 / (math.sqrt(3) * U) if ph == 3 else Sj * 1000 / U
    checks = [
        check_le("视在功率(kVA)", Sj, cap, "kVA"),
        check_le("变压器加载率", Sj / cap, 0.85, "-"),
        check_le("计算电流(A)", Ij, cap * 1000 / (math.sqrt(3) * U) if ph == 3 else cap * 1000 / U, "A"),
    ]
    return CalcResult("electrical.temp_power", "electrical", "临时用电负荷与变压器选型",
        ["JGJ/T 46-2024"],
        [f"需要系数法 Pj=Kd·Pinst={Pj:.1f}kW, Kd={Kd}, cosφ={pf}；加载率上限 0.85 筛查。"],
        dict(params), {"Pj_kW": Pj, "Qj_kvar": Qj, "Sj_kVA": Sj, "Ij_A": Ij}, checks)


def cable_sizing(params: dict) -> CalcResult:
    reject_unknown(params, {"section_mm2", "conductor", "load_current_A", "length_m", "voltage_V", "allowable_drop_percent", "correction_factor", "power_factor", "short_circuit_current_A", "breaker_time_s", "phases"})
    S = positive(params, "section_mm2")
    cond = params.get("conductor", "Cu")
    if cond not in ("Cu", "Al"):
        raise EngineeringCalcError("param_out_of_range", "conductor 须为 Cu/Al")
    Iload = positive(params, "load_current_A")
    L = positive(params, "length_m")
    U = opt_finite(params, "voltage_V", 380.0)
    if U <= 0:
        raise EngineeringCalcError("param_not_positive", "voltage_V 必须为正")
    allow = opt_finite(params, "allowable_drop_percent", 5.0)
    if allow <= 0:
        raise EngineeringCalcError("param_not_positive", "allowable_drop_percent 必须为正")
    kcorr = ranged(params, "correction_factor", 0.1, 1.5) if "correction_factor" in params else 0.85
    pf = ranged(params, "power_factor", 0.1, 1.0) if "power_factor" in params else 0.85
    ph = params.get("phases", 3)
    if ph not in (1, 3):
        raise EngineeringCalcError("param_out_of_range", "phases 须为 1 或 3")
    Ik = opt_finite(params, "short_circuit_current_A", 0.0)
    t = opt_finite(params, "breaker_time_s", 0.2)
    if Ik < 0 or t <= 0:
        raise EngineeringCalcError("param_out_of_range", "短路电流不得为负、跳闸时间须为正")
    cab = get_cable_spec(S, cond)
    Iz = cab["ampacity_A"] * kcorr
    R0 = cab["R0_ohm_km"]; X0 = cab["X0_ohm_km"]
    r = R0 * L / 1000; x = X0 * L / 1000
    sinphi = math.sqrt(max(0.0, 1 - pf * pf))
    dU = math.sqrt(3) * Iload * (r * pf + x * sinphi) if ph == 3 else 2 * Iload * (r * pf + x * sinphi)
    dU_pct = dU / U * 100
    # 热稳定最小截面：Smin = Ik*sqrt(t)/C, C 铜115/铝75 (近似)
    Cth = 115 if cond == "Cu" else 75
    Smin = Ik * math.sqrt(t) / Cth if Ik > 0 else 0.0
    checks = [
        check_le("载流量校核电流(A)", Iload, Iz, "A"),
        check_le("电压降(%)", dU_pct, allow, "%"),
        check_le("热稳定最小截面(mm2)", Smin, S, "mm2") if Ik > 0 else check_le("截面为正", 0.0, S, "mm2"),
    ]
    return CalcResult("electrical.cable_sizing", "electrical", "电缆截面三控校核",
        ["GB 50054", "JGJ/T 46-2024"],
        [f"{S}mm2 {cond} Iz={cab['ampacity_A']}A×校正{kcorr}={Iz:.1f}A；ΔU 三相/单相公式；热稳定 C={Cth}。电缆库为常用近似值，正式按敷设方式复核。"],
        dict(params), {"Iz_A": Iz, "dU_percent": dU_pct, "Smin_thermal_mm2": Smin, "R0": R0, "X0": X0}, checks)


def grounding(params: dict) -> CalcResult:
    reject_unknown(params, {"soil_resistivity_ohm_m", "rod_length_m", "rod_diameter_m", "rod_count", "target_resistance_ohm", "spacing_m"})
    rho = positive(params, "soil_resistivity_ohm_m")
    l = positive(params, "rod_length_m"); d = positive(params, "rod_diameter_m")
    n = int(positive(params, "rod_count")) if "rod_count" in params else 1
    if n < 1 or n > 200:
        raise EngineeringCalcError("param_out_of_range", "rod_count 须为 1-200")
    Rt = positive(params, "target_resistance_ohm") if "target_resistance_ohm" in params else 10.0
    a = positive(params, "spacing_m") if "spacing_m" in params else 5.0
    # 单根垂直接地体 R = ρ/(2πl) * [ln(8l/d)-1]
    R1 = rho / (2 * math.pi * l) * (math.log(8 * l / d) - 1) if d < 8 * l else rho
    # 利用系数近似（根数越多越低）
    eta = 1.0 / (1 + 0.15 * (n - 1)) if n > 1 else 1.0
    Rg = R1 / (n * eta)
    checks = [
        check_le("接地电阻(Ω)", Rg, Rt, "Ω"),
        check_le("单根接地电阻(Ω)", R1, Rt * n * eta * 2, "Ω"),
    ]
    return CalcResult("electrical.grounding", "electrical", "人工接地体电阻校核",
        ["JGJ/T 46-2024", "GB 50057"],
        [f"单根公式 R=ρ/(2πl)·[ln(8l/d)-1]（l={l}m d={d}m）；{n} 根利用系数 η={eta:.2f}（近似，随间距 {a}m 变化，正式查表复核）。"],
        dict(params), {"R_single_ohm": R1, "R_total_ohm": Rg, "eta": eta}, checks)


def lighting(params: dict) -> CalcResult:
    reject_unknown(params, {"room_area_m2", "target_illuminance_lx", "utilization_factor", "maintenance_factor", "lamp_lumens_lm", "lamp_count", "room_height_m"})
    A = positive(params, "room_area_m2"); Ereq = positive(params, "target_illuminance_lx")
    UU = ranged(params, "utilization_factor", 0.05, 1.0)
    K = ranged(params, "maintenance_factor", 0.1, 1.0)
    Phi = positive(params, "lamp_lumens_lm")
    n = int(positive(params, "lamp_count")) if "lamp_count" in params else 0
    if n < 1:
        raise EngineeringCalcError("param_out_of_range", "lamp_count 须 ≥1（或缺省由计算给出所需灯数时须显式给出）")
    h_ = positive(params, "room_height_m") if "room_height_m" in params else 3.0
    Eavg = n * Phi * UU * K / A
    Ereq_n = Ereq * A / (Phi * UU * K)
    checks = [
        check_le("照度下限(lx)倒数校验", Ereq, Eavg, "lx"),
        check_le("所需灯数(盏)", Ereq_n, float(n), "盏"),
    ]
    return CalcResult("electrical.lighting", "electrical", "利用系数法照度校核",
        ["GB 50034"],
        [f"Eavg=N·Φ·UU·K/A，UU={UU} K={K}；层高 {h_}m 仅记录（反射比/室形指数正式按 GB 50034 复核）。"],
        dict(params), {"Eavg_lx": Eavg, "N_required": Ereq_n}, checks)


def tray_fill(params: dict) -> CalcResult:
    reject_unknown(params, {"tray_width_mm", "tray_depth_mm", "cable_outer_diameter_mm", "cable_count", "cable_weight_kg_m", "tray_load_limit_kg_m", "allowable_fill_percent"})
    W = positive(params, "tray_width_mm"); Dp = positive(params, "tray_depth_mm")
    dc = positive(params, "cable_outer_diameter_mm")
    n = int(positive(params, "cable_count")) if "cable_count" in params else 1
    if n < 1:
        raise EngineeringCalcError("param_out_of_range", "cable_count 须 ≥1")
    wc = positive(params, "cable_weight_kg_m") if "cable_weight_kg_m" in params else 0.5
    clim = positive(params, "tray_load_limit_kg_m") if "tray_load_limit_kg_m" in params else 30.0
    fill_allow = opt_finite(params, "allowable_fill_percent", 40.0)
    if fill_allow <= 0 or fill_allow > 100:
        raise EngineeringCalcError("param_out_of_range", "allowable_fill_percent 须在 (0,100]")
    Atray = W * Dp
    Acab = n * math.pi * dc * dc / 4
    fill = Acab / Atray * 100
    wtot = n * wc
    checks = [
        check_le("桥架填充率(%)", fill, fill_allow, "%"),
        check_le("均布荷载(kg/m)", wtot, clim, "kg/m"),
    ]
    return CalcResult("electrical.tray_fill", "electrical", "电缆桥架填充率与荷载校核",
        ["GB 50303-2015"],
        [f"填充率=电缆截面积和/桥架内截面积；动力电缆填充上限 {fill_allow}% 筛查，正式区分动力/控制电缆分别限值复核。"],
        dict(params), {"fill_percent": fill, "load_kg_m": wtot}, checks)
