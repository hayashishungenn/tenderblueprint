"""暖通工程计算（C3-3，GB 50736 / GB 50243）。"""
from __future__ import annotations

import math

from .base import CalcResult, EngineeringCalcError, check_ge, check_le, non_negative, opt_finite, positive, ranged, reject_unknown


def _rect_equiv_d(a_mm: float, b_mm: float) -> float:
    # 矩形风管当量圆径（等摩擦法近似式 GB 50736 附录）
    return 1.30 * (a_mm * b_mm) ** 0.625 / (a_mm + b_mm) ** 0.25


def duct_hydraulics(params: dict) -> CalcResult:
    reject_unknown(params, {"airflow_m3_h", "duct_width_mm", "duct_height_mm", "duct_length_m", "roughness_mm", "local_loss_coeff_sum", "fan_total_pressure_Pa", "air_density"})
    Q = positive(params, "airflow_m3_h")
    a = positive(params, "duct_width_mm"); b = positive(params, "duct_height_mm")
    L = positive(params, "duct_length_m")
    rough = opt_finite(params, "roughness_mm", 0.15)
    if rough < 0:
        raise EngineeringCalcError("param_negative", "roughness_mm 不得为负")
    zeta = opt_finite(params, "local_loss_coeff_sum", 2.0)
    if zeta < 0:
        raise EngineeringCalcError("param_negative", "local_loss_coeff_sum 不得为负")
    rho = opt_finite(params, "air_density", 1.2)
    if rho <= 0:
        raise EngineeringCalcError("param_not_positive", "air_density 必须为正")
    fanP = positive(params, "fan_total_pressure_Pa") if "fan_total_pressure_Pa" in params else 500.0
    De = _rect_equiv_d(a, b)  # mm 等摩擦当量直径
    A = a * b / 1e6  # m2
    qs = Q / 3600
    v = qs / A  # 矩形实际流速（流速校核与局部阻力用）
    # 等摩擦法：沿程须配当量圆管流速 ve=Q/(pi/4*De^2)，禁止混用矩形 v（低估 14%-42%）
    Ae = math.pi * (De / 1000) ** 2 / 4
    ve = qs / Ae
    Re = ve * (De / 1000) / 1.5e-5
    lam = 0.3164 * Re ** -0.25 if Re > 0 else 0.02
    lam_rough = 0.11 * (rough / De) ** 0.25 if (rough > 0 and De > 0) else lam
    lam_use = max(lam, lam_rough)
    dp_fric = lam_use * (L / (De / 1000)) * rho * ve * ve / 2
    dp_loc = zeta * rho * v * v / 2
    dp_tot = dp_fric + dp_loc
    checks = [
        check_le("风管流速(m/s)", v, 8.0, "m/s"),
        check_le("系统阻力(Pa)", dp_tot, fanP, "Pa"),
        check_le("风机全压裕量比", dp_tot / fanP, 1.0, "-"),
    ]
    return CalcResult("hvac.duct_hydraulics", "hvac", "风管水力计算",
        ["GB 50736-2012"],
        [f"矩形当量圆径 {De:.1f}mm 等摩擦法：沿程用当量流速 ve={ve:.2f}m/s，局部用矩形实际流速 v={v:.2f}m/s；ζ={zeta}。"],
        dict(params), {"De_mm": De, "v_m_s": v, "ve_m_s": ve, "Re": Re, "lambda": lam_use, "dp_friction_Pa": dp_fric, "dp_local_Pa": dp_loc, "dp_total_Pa": dp_tot}, checks)


def water_hydraulics(params: dict) -> CalcResult:
    reject_unknown(params, {"flow_m3_h", "pipe_inner_diameter_mm", "pipe_length_m", "friction_factor", "local_coeff_sum", "pump_head_m", "static_lift_m", "fluid_density", "pump_efficiency", "npsha_m", "npshr_m", "vapor_pressure_m"})
    Q = positive(params, "flow_m3_h")
    d = positive(params, "pipe_inner_diameter_mm") / 1000
    L = positive(params, "pipe_length_m")
    lam = opt_finite(params, "friction_factor", 0.02)
    if lam <= 0:
        raise EngineeringCalcError("param_not_positive", "friction_factor 必须为正")
    zeta = opt_finite(params, "local_coeff_sum", 5.0)
    if zeta < 0:
        raise EngineeringCalcError("param_negative", "local_coeff_sum 不得为负")
    rho = opt_finite(params, "fluid_density", 1000.0)
    if rho <= 0:
        raise EngineeringCalcError("param_not_positive", "fluid_density 必须为正")
    eta = ranged(params, "pump_efficiency", 0.05, 0.95) if "pump_efficiency" in params else 0.75
    Hstatic = opt_finite(params, "static_lift_m", 0.0)
    if Hstatic < 0:
        raise EngineeringCalcError("param_negative", "static_lift_m 不得为负")
    Hpump = positive(params, "pump_head_m") if "pump_head_m" in params else 30.0
    npsha = opt_finite(params, "npsha_m", 5.0); npshr = opt_finite(params, "npshr_m", 3.0)
    if npshr <= 0:
        raise EngineeringCalcError("param_not_positive", "npshr_m 必须为正")
    A = math.pi * d * d / 4
    v = (Q / 3600) / A
    h_f = lam * (L / d) * v * v / (2 * 9.81)
    h_l = zeta * v * v / (2 * 9.81)
    Hreq = Hstatic + h_f + h_l
    P_hyd = rho * 9.81 * (Q / 3600) * Hreq / 1000  # kW
    P_shaft = P_hyd / eta
    checks = [
        check_le("水泵扬程需求(m)", Hreq, Hpump, "m"),
        check_le("流速(m/s)", v, 3.0, "m/s"),
        check_ge("NPSHa下限(m)", npsha, npshr + 0.5, "m"),
    ]
    return CalcResult("hvac.water_hydraulics", "hvac", "空调水力与水泵扬程",
        ["GB 50736-2012"],
        [f"沿程+局部损失，λ={lam} ζ={zeta}；轴功率 P=ρgQH/η，η={eta}；NPSH 校核含 0.5m 裕量。"],
        dict(params), {"v_m_s": v, "h_friction_m": h_f, "h_local_m": h_l, "H_required_m": Hreq, "P_hydraulic_kW": P_hyd, "P_shaft_kW": P_shaft}, checks)


def load_airflow(params: dict) -> CalcResult:
    reject_unknown(params, {"room_area_m2", "room_height_m", "cooling_load_kW", "supply_deltaT_K", "air_density", "cp_kJ_kgK", "chilled_water_deltaT_K", "outlet_area_m2", "max_outlet_velocity"})
    Aroom = positive(params, "room_area_m2"); hroom = positive(params, "room_height_m")
    Qc = positive(params, "cooling_load_kW")
    dT = positive(params, "supply_deltaT_K")
    rho = opt_finite(params, "air_density", 1.2)
    cp = opt_finite(params, "cp_kJ_kgK", 1.005)
    if rho <= 0 or cp <= 0:
        raise EngineeringCalcError("param_not_positive", "空气密度/比热必须为正")
    dTw = positive(params, "chilled_water_deltaT_K") if "chilled_water_deltaT_K" in params else 5.0
    Aout = positive(params, "outlet_area_m2") if "outlet_area_m2" in params else 0.1
    vmax = opt_finite(params, "max_outlet_velocity", 3.0)
    if vmax <= 0:
        raise EngineeringCalcError("param_not_positive", "max_outlet_velocity 必须为正")
    # 送风量 L = Q/(rho*cp*dT) m3/s -> m3/h
    L_ms = Qc / (rho * cp * dT)
    L_h = L_ms * 3600
    ACH = L_h / (Aroom * hroom)
    Gw = Qc / (4.18 * dTw)  # kg/s
    Vw = Gw * 3.6  # m3/h (rho=1000)
    vout = L_ms / Aout
    checks = [
        check_le("换气次数(次/h)", ACH, 15.0, "h-1"),
        check_le("风口风速(m/s)", vout, vmax, "m/s"),
        check_ge("送风温差下限(K)", dT, 5.0, "K"),
        check_le("送风温差上限(K)", dT, 15.0, "K"),
    ]
    return CalcResult("hvac.load_airflow", "hvac", "冷负荷与送风量校核",
        ["GB 50736-2012"],
        ["L=Q/(ρ·cp·ΔT)；冷冻水量 Gw=Q/(cp,w·ΔTw)；换气次数与风口风速按舒适空调筛查上限。"],
        dict(params), {"airflow_m3_h": L_h, "ACH_per_h": ACH, "chilled_water_m3_h": Vw, "outlet_velocity_m_s": vout}, checks)


def insulation_anticondensation(params: dict) -> CalcResult:
    reject_unknown(params, {"ambient_temp_C", "ambient_rh_percent", "pipe_inner_temp_C", "insulation_lambda", "insulation_thickness_mm", "pipe_outer_diameter_mm"})
    Tamb = ranged(params, "ambient_temp_C", -10, 45)
    RH = ranged(params, "ambient_rh_percent", 1, 100)
    Tfluid = ranged(params, "pipe_inner_temp_C", -30, 80)
    lam = positive(params, "insulation_lambda") if "insulation_lambda" in params else 0.04
    t = positive(params, "insulation_thickness_mm") if "insulation_thickness_mm" in params else 30.0
    D = positive(params, "pipe_outer_diameter_mm") if "pipe_outer_diameter_mm" in params else 100.0
    # Magnus 公式露点
    a, b = 17.27, 237.7
    alpha = math.log(RH / 100) + a * Tamb / (b + Tamb)
    Tdew = b * alpha / (a - alpha)
    h_out = 8.0
    # 串联热路（平壁近似）：Tamb --Rout=1/h--> Tsurf --Rins=t/λ--> Tfluid
    # Tsurf=Tdew 时反解：Rreq = Rout*(Tdew-Tfluid)/(Tamb-Tdew)（分子分母不可颠倒）
    Rout = 1.0 / h_out
    Rins_actual = (t / 1000.0) / lam
    Tsurf_actual = Tamb + (Tfluid - Tamb) * Rout / (Rout + Rins_actual)
    if Tamb <= Tdew:
        # 环境温度已低于露点：任意厚度外表面必结露 -> 直接不通过（不再算 0mm 或除零）
        t_min_cyl, Rreq = float(t) + 1.0, 0.0
        checks = [
            check_le("最小保温厚度(mm)", t_min_cyl, t, "mm"),
            check_ge("外表面温度(℃)", Tsurf_actual, Tdew, "℃"),
        ]
        return CalcResult("hvac.insulation_anticondensation", "hvac", "防结露保温厚度校核",
            ["GB 50264", "GB 50736-2012"],
            [f"露点 Magnus 公式（Tamb={Tamb}℃ RH={RH}% Tdew={Tdew:.1f}℃）；Tamb≤Tdew 时系统必然结露，判不通过。"],
            dict(params), {"dewpoint_C": Tdew, "t_min_mm": t_min_cyl, "Tsurf_C": Tsurf_actual}, checks)
    if Tfluid >= Tdew:
        t_min = 0.0
    else:
        Rreq = Rout * (Tdew - Tfluid) / (Tamb - Tdew)
        t_min = lam * Rreq * 1000
    t_min_cyl = t_min * 1.1  # 圆柱修正（正式按 GB 50264 圆柱公式）
    checks = [
        check_le("最小保温厚度(mm)", t_min_cyl, t, "mm"),
        check_ge("外表面温度(℃)", Tsurf_actual, Tdew, "℃"),
    ]
    return CalcResult("hvac.insulation_anticondensation", "hvac", "防结露保温厚度校核",
        ["GB 50264", "GB 50736-2012"],
        [f"露点 Magnus 公式（Tamb={Tamb}℃ RH={RH}%）；平壁串联热阻 + 圆柱修正 1.1，h_out=8 W/m²K；正式按 GB 50264 圆柱稳态传热复核。"],
        dict(params), {"dewpoint_C": Tdew, "t_min_mm": t_min_cyl, "Tsurf_C": Tsurf_actual}, checks)


def duct_leakage(params: dict) -> CalcResult:
    reject_unknown(params, {"pressure_class", "duct_surface_area_m2", "measured_leakage_m3_h", "test_pressure_Pa"})
    cls = params.get("pressure_class")
    if cls not in ("low", "medium", "high"):
        raise EngineeringCalcError("param_out_of_range", "pressure_class 须为 low/medium/high")
    S = positive(params, "duct_surface_area_m2")
    Qm = non_negative(params, "measured_leakage_m3_h") if "measured_leakage_m3_h" in params else 0.0
    Ptest = ranged(params, "test_pressure_Pa", 100, 10000) if "test_pressure_Pa" in params else (500 if cls == "low" else 1000 if cls == "medium" else 2000)
    # GB 50243-2016 §4.2.5 允许漏风量 Qallow = coef * Ptest^0.65 * S（m3/h）
    coef = {"low": 0.1056, "medium": 0.0352, "high": 0.0117}[cls]
    klim = coef * (Ptest ** 0.65)  # m3/h·m2
    Qallow = klim * S
    qmeas_per_m2 = Qm / S
    checks = [
        check_le("单位面积漏风量(m3/h·m2)", qmeas_per_m2, klim, "m3/h·m2"),
        check_le("总漏风量(m3/h)", Qm, Qallow, "m3/h"),
    ]
    return CalcResult("hvac.duct_leakage", "hvac", "风管严密性允许漏风量校核",
        ["GB 50243-2016"],
        [f"§4.2.5: Qallow={coef}·P^0.65·S（{cls}，Ptest={Ptest}Pa，S={S}m2）；实测可为 0 直接达标。"],
        dict(params), {"Q_allow_m3_h": Qallow, "q_allow_per_m2": klim, "q_per_m2": qmeas_per_m2}, checks)
