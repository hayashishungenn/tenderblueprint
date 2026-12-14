"""天正给排水（TWT）与天正电气（TElec）工具箱（C14，GB 50014 / GB 50015 / GB 50057 / GB 50054）。"""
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
    req_str,
)


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


# ---------------------------------------------------------------- 21. 室外雨水
def stormwater_runoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "A1", "C", "n_exp", "b_param", "return_period_years", "rain_duration_min",
        "runoff_coeff", "catchment_ha", "pipe_diameter_mm", "slope_percent", "mannings_n",
    })
    A1 = positive(params, "A1")
    Cpar = positive(params, "C") if "C" in params else 0.8
    n_exp = positive(params, "n_exp") if "n_exp" in params else 0.6
    b_par = positive(params, "b_param") if "b_param" in params else 8.0
    P = positive(params, "return_period_years")
    t_rain = positive(params, "rain_duration_min")
    psi = ranged(params, "runoff_coeff", 0.1, 1.0)
    F_ha = positive(params, "catchment_ha")
    D_mm = positive(params, "pipe_diameter_mm")
    slope_pct = positive(params, "slope_percent")
    n_man = ranged(params, "mannings_n", 0.005, 0.05) if "mannings_n" in params else 0.013

    q = 167.0 * A1 * (1.0 + Cpar * math.log10(P)) / ((t_rain + b_par) ** n_exp)
    Q_Ls = q * psi * F_ha
    Q_m3s = Q_Ls / 1000.0
    D_m = D_mm / 1000.0
    S_slope = slope_pct / 100.0
    R_full = D_m / 4.0
    V_full = (1.0 / n_man) * R_full ** (2.0 / 3.0) * math.sqrt(S_slope)
    Q_full_m3s = V_full * math.pi * D_m * D_m / 4.0
    Q_full_Ls = Q_full_m3s * 1000.0
    checks = [
        check_ge("雨水管过流能力(L/s)", Q_full_Ls, Q_Ls, "L/s"),
        check_le("满流流速上限(m/s)", V_full, 5.0, "m/s"),
        check_ge("满流流速下限(m/s)", V_full, 0.75, "m/s"),
    ]
    if Q_Ls > Q_full_Ls:
        checks[0] = check_le("雨水流量与满流比", Q_Ls / Q_full_Ls if Q_full_Ls else 999.0, 1.0, "-")
        checks.append(check_ge("过流余量(L/s)", Q_full_Ls, Q_Ls, "L/s"))
    return CalcResult(
        "plumbing.stormwater_runoff", "plumbing", "室外雨水流量与管渠水力",
        ["GB 50014-2021"],
        [f"q=167A1(1+C·lgP)/(t+b)^n={q:.2f}L/(s·ha)（A1={A1:g} C={Cpar:g} P={P:g}年 t={t_rain:g}min b={b_par:g} n={n_exp:g}），Q=qψF={Q_Ls:.2f}L/s（ψ={psi:g} F={F_ha:g}ha）；"
         f"D{D_mm:g}mm 坡度 {slope_pct:g}% 满流曼宁 n={n_man:g} → Qfull={Q_full_Ls:.2f}L/s Vfull={V_full:.2f}m/s。暴雨强度公式参数正式须按当地统计确定。"],
        dict(params),
        {"q_L_s_ha": q, "Q_L_s": Q_Ls, "Q_full_L_s": Q_full_Ls, "V_full_m_s": V_full},
        checks,
    )


# ---------------------------------------------------------------- 22. 屋面雨水
def roof_rainwater(params: dict) -> CalcResult:
    reject_unknown(params, {
        "roof_area_m2", "rainfall_intensity_mm_min", "return_period_years",
        "hopper_capacity_L_s", "hopper_count", "riser_max_L_s", "riser_count",
        "design_flow_L_s",
    })
    Aroof = positive(params, "roof_area_m2")
    I_rain = positive(params, "rainfall_intensity_mm_min")
    Precip = non_negative(params, "return_period_years") if "return_period_years" in params else 0.0
    cap_hopper = _opt_positive(params, "hopper_capacity_L_s", 8.0)
    n_hopper_raw = req_finite(params, "hopper_count") if "hopper_count" in params else 1.0
    if int(n_hopper_raw) != n_hopper_raw or n_hopper_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "hopper_count 须为 ≥1 整数", {"param": "hopper_count"})
    n_hopper = int(n_hopper_raw)
    cap_riser = _opt_positive(params, "riser_max_L_s", 12.0)
    n_riser_raw = req_finite(params, "riser_count") if "riser_count" in params else 1.0
    if int(n_riser_raw) != n_riser_raw or n_riser_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "riser_count 须为 ≥1 整数", {"param": "riser_count"})
    n_riser = int(n_riser_raw)
    Q_user = _opt_positive(params, "design_flow_L_s", 0.0) if "design_flow_L_s" in params else 0.0

    Q_design = Aroof * I_rain / 60.0
    if Q_user > 0:
        Q_design = Q_user
    cap_hoppers_total = cap_hopper * n_hopper
    cap_risers_total = cap_riser * n_riser
    checks = [
        check_ge("雨水斗总泄流能力(L/s)", cap_hoppers_total, Q_design, "L/s"),
        check_ge("立管总排水能力(L/s)", cap_risers_total, Q_design, "L/s"),
        check_le("单斗负荷(L/s)", Q_design / n_hopper if n_hopper else 999.0, cap_hopper, "L/s"),
    ]
    return CalcResult(
        "plumbing.roof_rainwater", "plumbing", "屋面雨水斗与立管校核",
        ["GB 50015-2019"],
        [f"屋面 {Aroof:g}㎡，降雨强度 {I_rain:g}mm/min → Q={Q_design:.2f}L/s（Q=A·I/60）；"
         f"{n_hopper} 个雨水斗单斗 {cap_hopper:g}L/s 总 {cap_hoppers_total:.2f}L/s，{n_riser} 根立管单管上限 {cap_riser:g}L/s 总 {cap_risers_total:.2f}L/s。斗型与虹吸系统正式须按 GB 50015 复核。"],
        dict(params),
        {"Q_design_L_s": Q_design, "hopper_total_L_s": cap_hoppers_total, "riser_total_L_s": cap_risers_total},
        checks,
    )


# ---------------------------------------------------------------- 23. 化粪池/隔油池
def septic_grease_tank(params: dict) -> CalcResult:
    reject_unknown(params, {
        "mode", "user_count", "quota_L_person_d", "retention_h", "cleaning_days",
        "sludge_rate_L_person_a", "septic_volume_m3", "design_flow_L_s", "grease_retention_min", "grease_volume_m3",
    })
    mode = params.get("mode", "septic")
    if not isinstance(mode, str) or mode.strip() not in ("septic", "grease"):
        raise EngineeringCalcError("param_out_of_range", "mode 须为 septic/grease", {"param": "mode"})
    mode = mode.strip()
    if mode == "septic":
        n_raw = req_finite(params, "user_count")
        if int(n_raw) != n_raw or n_raw < 1:
            raise EngineeringCalcError("param_out_of_range", "user_count 须为 ≥1 整数", {"param": "user_count"})
        n_user = int(n_raw)
        quota = _opt_positive(params, "quota_L_person_d", 40.0)
        t_ret = ranged(params, "retention_h", 12.0, 24.0) if "retention_h" in params else 24.0
        t_clean = ranged(params, "cleaning_days", 30.0, 360.0) if "cleaning_days" in params else 180.0
        sludge = _opt_positive(params, "sludge_rate_L_person_a", 0.0) if "sludge_rate_L_person_a" in params else 30.0
        V_prov = positive(params, "septic_volume_m3") if "septic_volume_m3" in params else 0.0
        Qd = n_user * quota / 1000.0
        V_sewage = Qd * t_ret / 24.0
        V_sludge = n_user * sludge * t_clean / 365.0 / 1000.0
        V_req = V_sewage + V_sludge
        checks = [
            check_ge("化粪池有效容积(m3)", V_prov if V_prov else V_req, V_req, "m3"),
            check_ge("污水部分容积(m3)", V_sewage, 1.0, "m3"),
        ]
        if V_prov <= 0:
            checks[0] = check_ge("化粪池所需容积(m3)", V_req, V_req, "m3")
        return CalcResult(
            "plumbing.septic_grease_tank", "plumbing", "化粪池与隔油池容积",
            ["GB 50015-2019"],
            [f"mode=septic，人数 {n_user} 定额 {quota:g}L/(人·d)，停留 {t_ret:g}h 清掏 {t_clean:g}d；"
             f"V污水={V_sewage:.2f}m³ V污泥={V_sludge:.2f}m³（污泥率 {sludge:g}L/(人·a)）总需 {V_req:.2f}m³。清掏周期与污泥量正式须按 GB 50015 复核。"],
            dict(params),
            {"mode": mode, "V_sewage_m3": V_sewage, "V_sludge_m3": V_sludge, "V_req_m3": V_req, "V_provided_m3": V_prov},
            checks,
        )
    Qs = positive(params, "design_flow_L_s")
    t_min = _opt_positive(params, "grease_retention_min", 30.0)
    V_prov = positive(params, "grease_volume_m3") if "grease_volume_m3" in params else 0.0
    V_req = Qs * t_min * 60.0 / 1000.0
    checks = [
        check_ge("隔油池有效容积(m3)", V_prov if V_prov else V_req, V_req, "m3"),
        check_ge("隔油停留时间下限(min)", t_min, 30.0, "min"),
    ]
    if V_prov <= 0:
        checks[0] = check_ge("隔油池所需容积(m3)", V_req, V_req, "m3")
    return CalcResult(
        "plumbing.septic_grease_tank", "plumbing", "化粪池与隔油池容积",
        ["GB 50015-2019"],
        [f"mode=grease，设计秒流量 {Qs:g}L/s 停留 {t_min:g}min → V={V_req:.2f}m³（V=Q·t）。正式须按含油污水水质与除油效率复核。"],
        dict(params),
        {"mode": mode, "V_req_m3": V_req, "V_provided_m3": V_prov},
        checks,
    )


# ---------------------------------------------------------------- 24. 生活热水
def hot_water_demand(params: dict) -> CalcResult:
    reject_unknown(params, {
        "user_count", "quota_L_person_d", "hot_ratio_percent",
        "cold_temp_C", "hot_temp_C", "hours_per_day", "tank_volume_m3", "heater_capacity_kW",
    })
    n_raw = req_finite(params, "user_count")
    if int(n_raw) != n_raw or n_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "user_count 须为 ≥1 整数", {"param": "user_count"})
    n_user = int(n_raw)
    quota = _opt_positive(params, "quota_L_person_d", 40.0)
    hot_pct = ranged(params, "hot_ratio_percent", 1.0, 100.0) if "hot_ratio_percent" in params else 100.0
    Tcold = ranged(params, "cold_temp_C", 5.0, 25.0)
    Thot = ranged(params, "hot_temp_C", 40.0, 75.0)
    if Thot <= Tcold:
        raise EngineeringCalcError("param_out_of_range", "hot_temp_C 须大于 cold_temp_C", {"param": "hot_temp_C"})
    hours = _opt_positive(params, "hours_per_day", 10.0)
    Vs_prov = positive(params, "tank_volume_m3") if "tank_volume_m3" in params else 0.0
    Qheat_prov = _opt_positive(params, "heater_capacity_kW", 0.0) if "heater_capacity_kW" in params else 0.0

    Qd_L = n_user * quota * hot_pct / 100.0
    # 设计小时耗热量：按日耗水量均摊至供水时段（筛查口径）
    q_rh = Qd_L / hours
    c_w = 4.187
    Qh_kW = q_rh * 1.0 * c_w * (Thot - Tcold) / 3600.0
    V_req = Qd_L / 1000.0 * 0.5
    checks = [
        check_le("设计小时耗热量(kW)", Qh_kW, Qheat_prov if Qheat_prov else Qh_kW, "kW"),
        check_ge("储热水箱容积(m3)", Vs_prov if Vs_prov else V_req, V_req, "m3"),
        check_ge("热水最高温度(℃)", Thot, 55.0, "℃"),
    ]
    if Qheat_prov <= 0:
        checks[0] = check_ge("所需换热量(kW)", Qh_kW, Qh_kW, "kW")
    if Vs_prov <= 0:
        checks[1] = check_ge("所需储热容积(m3)", V_req, V_req, "m3")
    return CalcResult(
        "plumbing.hot_water_demand", "plumbing", "生活热水耗热量与储热容积",
        ["GB 50015-2019"],
        [f"人数 {n_user} 定额 {quota:g}L/(人·d) 热水比例 {hot_pct:g}%（{Tcold:g}→{Thot:g}℃），供水 {hours:g}h/d；"
         f"Qh=qrh·ρ·c·ΔT/3600={Qh_kW:.2f}kW，qrh={q_rh:.1f}L/h；储热容积按日量50%筛查 {V_req:.2f}m³。小时变化系数与用水定额正式须按 GB 50015 复核。"],
        dict(params),
        {"Qd_L_d": Qd_L, "q_rh_L_h": q_rh, "Qh_kW": Qh_kW, "V_req_m3": V_req, "V_provided_m3": Vs_prov},
        checks,
    )


# ---------------------------------------------------------------- 25. 防雷风险
def lightning_risk(params: dict) -> CalcResult:
    reject_unknown(params, {
        "length_m", "width_m", "height_m", "thunder_days_per_year",
        "correction_factor", "building_type",
    })
    L_b = positive(params, "length_m"); W_b = positive(params, "width_m"); H_b = positive(params, "height_m")
    Td = positive(params, "thunder_days_per_year")
    k_corr = ranged(params, "correction_factor", 0.5, 2.0) if "correction_factor" in params else 1.0
    btype = params.get("building_type", "ordinary")
    if not isinstance(btype, str) or btype.strip() not in ("explosive", "key_public", "ordinary"):
        raise EngineeringCalcError("param_out_of_range", "building_type 须为 explosive/key_public/ordinary", {"param": "building_type"})
    btype = btype.strip()
    Ng = 0.1 * Td
    if H_b < 100.0:
        Ae = L_b * W_b + 6.0 * H_b * (L_b + W_b) + 9.0 * math.pi * H_b * H_b
    else:
        Ae = (L_b * W_b + 2.0 * H_b * (L_b + W_b) + math.pi * H_b * H_b) * 2.0
        Ae = 2.0 * L_b * W_b + 4.0 * H_b * (L_b + W_b) + 2.0 * math.pi * H_b * H_b
    N = k_corr * Ng * Ae / 1e6
    if btype == "explosive":
        cls, rb = "class_I", 30.0
    elif btype == "key_public":
        cls, rb = "class_II", 45.0
    else:
        cls = "class_II" if N > 0.05 else "class_III"
        rb = 45.0 if cls == "class_II" else 60.0
    if N > 0.25 and btype == "ordinary":
        cls, rb = "class_II", 45.0
    checks = [
        check_le("年预计雷击次数上限筛查", N, 0.25, "-"),
        check_ge("滚球半径(m)", rb, 30.0, "m"),
    ]
    return CalcResult(
        "electrical.lightning_risk", "electrical", "年预计雷击次数与防雷类别",
        ["GB 50057-2010"],
        [f"L{L_b:g}×W{W_b:g}×H{H_b:g}m，Td={Td:g}d → Ng=0.1Td={Ng:.3f}次/km²·a，Ae={Ae:.1f}㎡（{'H<100' if H_b<100 else 'H≥100'} 分段公式 GB 50057 附录A口径），"
         f"N=kNgAe={N:.4f}次/a（k={k_corr:g}），判定 {cls} 类滚球半径 {rb:g}m。爆炸/重点建筑按性质直接判类，正式须按 GB 50057 第3章复核。"],
        dict(params),
        {"Ng_per_km2_a": Ng, "Ae_m2": Ae, "N_per_year": N, "lightning_class": cls, "rolling_ball_m": rb},
        checks,
    )


# ---------------------------------------------------------------- 26. 无功补偿与短路
def reactive_short_circuit(params: dict) -> CalcResult:
    reject_unknown(params, {
        "active_power_kW", "pf_before", "pf_after", "transformer_kVA",
        "uk_percent", "voltage_V", "line_length_m", "line_section_mm2",
        "conductor_resistivity", "breaker_Iset_A", "breaker_Icu_kA",
    })
    PkW = positive(params, "active_power_kW")
    pf1 = ranged(params, "pf_before", 0.3, 0.99)
    pf2 = ranged(params, "pf_after", 0.3, 1.0)
    if pf2 <= pf1:
        raise EngineeringCalcError("param_out_of_range", "pf_after 须大于 pf_before", {"param": "pf_after"})
    Str = _opt_positive(params, "transformer_kVA", 400.0)
    uk = _opt_positive(params, "uk_percent", 4.0)
    U = _opt_positive(params, "voltage_V", 400.0)
    Lline = _opt_positive(params, "line_length_m", 50.0)
    Sline = _opt_positive(params, "line_section_mm2", 95.0)
    rho_cu = _opt_positive(params, "conductor_resistivity", 0.0175)
    Iset = _opt_positive(params, "breaker_Iset_A", 0.0) if "breaker_Iset_A" in params else 0.0
    Icu = _opt_positive(params, "breaker_Icu_kA", 0.0) if "breaker_Icu_kA" in params else 0.0

    def tan_phi(pf):
        return math.tan(math.acos(max(min(pf, 0.999), -0.999)))
    Qc = PkW * (tan_phi(pf1) - tan_phi(pf2))
    S1 = PkW / pf1
    S2 = PkW / pf2
    I1 = S1 * 1000.0 / (math.sqrt(3.0) * U)
    I2 = S2 * 1000.0 / (math.sqrt(3.0) * U)
    Rline = rho_cu * Lline / Sline
    Xtr = (uk / 100.0) * U * U / (Str * 1000.0)
    Xline = 0.08 * Lline / 1000.0
    Z3 = math.hypot(Rline, Xtr + Xline) if (Xtr + Xline) else Rline
    Ik3 = U / (math.sqrt(3.0) * Z3) if Z3 else 999.0
    Ik1 = 0.7 * Ik3
    sens = Ik1 / Iset if Iset else 999.0
    checks = [
        check_le("补偿后视在功率(kVA)", S2, Str, "kVA"),
        check_ge("功率因数提升后(cosφ)", pf2, pf1, "-"),
    ]
    if Icu > 0:
        checks.append(check_le("断路器分断能力(kA)", Ik3 / 1000.0, Icu, "kA"))
    if Iset > 0:
        checks.append(check_ge("单相故障灵敏度 Ik1/Iset", sens, 1.3, "-"))
    checks.append(check_ge("三相短路电流(A)", Ik3, 100.0, "A"))
    return CalcResult(
        "electrical.reactive_short_circuit", "electrical", "无功补偿与末端短路校验",
        ["GB 50054-2011"],
        [f"Pj={PkW:g}kW，cosφ {pf1:g}→{pf2:g}，Qc=P(tanφ1-tanφ2)={Qc:.2f}kvar，S {S1:.1f}→{S2:.1f}kVA，I {I1:.1f}→{I2:.1f}A；"
         f"变压器 {Str:g}kVA uk={uk:g}% + 线路 {Lline:g}m/{Sline:g}mm²（ρ={rho_cu:g}Ω·mm²/m）估算 Z={Z3:.4f}Ω → Ik3={Ik3:.1f}A Ik1≈0.7Ik3={Ik1:.1f}A。"
         "短路阻抗为筛查估算，正式须按系统阻抗与电缆 R-X 查表复核。"],
        dict(params),
        {"Qc_kvar": Qc, "S_before_kVA": S1, "S_after_kVA": S2, "I_before_A": I1, "I_after_A": I2,
         "Ik3_A": Ik3, "Ik1_A": Ik1, "sensitivity": sens, "R_line_ohm": Rline, "X_tr_ohm": Xtr},
        checks,
    )


__all__ = [
    "stormwater_runoff",
    "roof_rainwater",
    "septic_grease_tank",
    "hot_water_demand",
    "lightning_risk",
    "reactive_short_circuit",
]
