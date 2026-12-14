"""给排水工程计算（C3-5，GB 50015 / GB 50974 / GB 50242）。"""
from __future__ import annotations

import math

from .base import CalcResult, EngineeringCalcError, CheckItem, check_ge, check_le, non_negative, opt_finite, positive, ranged, reject_unknown


def water_supply(params: dict) -> CalcResult:
    reject_unknown(params, {"fixture_count_or_flow_L_s", "simultaneous_percent", "pipe_inner_diameter_mm", "pipe_length_m", "hazzen_williams_C", "available_pressure_m", "fixture_min_pressure_m"})
    Qd = positive(params, "fixture_count_or_flow_L_s")
    # 平方根法近似：q = Qd * simultaneous%（若 simultaneous 给出百分比则折减）
    sim = opt_finite(params, "simultaneous_percent", 100.0)
    if sim <= 0 or sim > 100:
        raise EngineeringCalcError("param_out_of_range", "simultaneous_percent 须在 (0,100]")
    q = Qd * sim / 100  # L/s 设计秒流量近似
    d = positive(params, "pipe_inner_diameter_mm") / 1000
    L = positive(params, "pipe_length_m")
    C = ranged(params, "hazzen_williams_C", 50, 160) if "hazzen_williams_C" in params else 100.0
    P_av = positive(params, "available_pressure_m") if "available_pressure_m" in params else 30.0
    P_min = opt_finite(params, "fixture_min_pressure_m", 10.0)
    if P_min < 0:
        raise EngineeringCalcError("param_negative", "fixture_min_pressure_m 不得为负")
    A = math.pi * d * d / 4
    v = (q / 1000) / A
    # 海曾-威廉沿程：h = 10.67 L Q^1.852/(C^1.852 d^4.87)  Q=m3/s
    Qm = q / 1000
    hf = 10.67 * L * Qm ** 1.852 / (C ** 1.852 * d ** 4.87)
    # 经济流速校核 0.6-1.5 m/s（给水）
    # 单式校核 hf+Pmin<=Pav，消除分母可为负/零的旧双式写法
    checks = [
        check_le("流速(m/s)", v, 1.5, "m/s"),
        check_le("沿程损失+最不利点压力(m)", hf + P_min, P_av, "m"),
    ]
    return CalcResult("plumbing.water_supply", "plumbing", "建筑给水秒流量与水头损失",
        ["GB 50015-2019"],
        [f"设计秒流量近似 q=Q·同时率({sim}%)；海曾-威廉 C={C}；正式须按 GB 50015 概率法（不同建筑类别当量）复核。"],
        dict(params), {"q_L_s": q, "v_m_s": v, "hf_m": hf}, checks)


def drainage(params: dict) -> CalcResult:
    reject_unknown(params, {"flow_L_s", "pipe_inner_diameter_mm", "slope_percent", "mannings_n", "max_velocity_m_s", "min_velocity_m_s"})
    Q = positive(params, "flow_L_s") / 1000  # m3/s
    d = positive(params, "pipe_inner_diameter_mm") / 1000
    S = positive(params, "slope_percent") / 100
    n = ranged(params, "mannings_n", 0.005, 0.05) if "mannings_n" in params else 0.013
    vmax = opt_finite(params, "max_velocity_m_s", 4.0)
    vmin = opt_finite(params, "min_velocity_m_s", 0.6)
    if vmax <= 0 or vmin < 0 or vmin >= vmax:
        raise EngineeringCalcError("param_out_of_range", "流速限值组合不合理")
    # 满流曼宁：V=(1/n)R^(2/3)S^(1/2)，R=d/4
    Rfull = d / 4
    Vfull = (1 / n) * Rfull ** (2 / 3) * math.sqrt(S)
    Qfull = Vfull * math.pi * d * d / 4
    # 部分流近似：由 Q/Qfull 反查充满度（圆管水力要素近似二分）
    frac = Q / Qfull if Qfull else 99
    # 水深比 h/d 二分求 Q(h)/Qfull=frac
    def q_ratio(hd):
        # θ=2acos(1-2hd)
        hd = min(max(hd, 1e-6), 1.0)
        theta = 2 * math.acos(max(-1, min(1, 1 - 2 * hd)))
        A_seg = d * d / 8 * (theta - math.sin(theta))
        P_seg = d * theta / 2
        Rh = A_seg / P_seg if P_seg else 0
        V = (1 / n) * Rh ** (2 / 3) * math.sqrt(S)
        return V * A_seg, V
    # 二分上界 0.938 避开 h/d>0.938 后 Q(h) 非单调下降区；下界 1e-5
    lo, hi = 1e-5, 0.938
    for _ in range(60):
        mid = (lo + hi) / 2
        qm, _ = q_ratio(mid)
        if qm < Q:
            lo = mid
        else:
            hi = mid
    hd = (lo + hi) / 2
    _, Vact = q_ratio(hd)
    over = frac > 1.0
    checks = [
        check_le("实际流速(m/s)", Vact, vmax, "m/s"),
        check_le("充满度 h/d", hd, 0.70, "-"),
        check_le("满流流量比(Q/Qfull)", frac, 1.0, "-"),
    ]
    checks.append(check_ge("实际流速下限(m/s)", Vact, vmin, "m/s"))
    return CalcResult("plumbing.drainage", "plumbing", "重力排水曼宁校核",
        ["GB 50015-2019"],
        [f"曼宁公式（n={n}，坡度 {S*100}%）；充满度限值 0.70 筛查；污水最小流速 0.6 m/s 自清洁校核。"],
        dict(params), {"V_full_m_s": Vfull, "Q_full_m3_s": Qfull, "h_d": hd, "V_actual_m_s": Vact}, checks)


def fire_water(params: dict) -> CalcResult:
    reject_unknown(params, {"static_pressure_m", "pump_head_m", "design_flow_L_s", "pipe_length_m", "pipe_inner_diameter_mm", "hazzen_williams_C", "elevation_m", "pool_volume_m3", "required_volume_m3", "min_residual_pressure_m"})
    Ps = positive(params, "static_pressure_m")
    Hpump = positive(params, "pump_head_m") if "pump_head_m" in params else Ps
    Q = positive(params, "design_flow_L_s") / 1000
    L = positive(params, "pipe_length_m")
    d = positive(params, "pipe_inner_diameter_mm") / 1000
    C = ranged(params, "hazzen_williams_C", 50, 160) if "hazzen_williams_C" in params else 100.0
    elev = opt_finite(params, "elevation_m", 0.0)
    if elev < 0:
        raise EngineeringCalcError("param_negative", "elevation_m 不得为负")
    Vpool = non_negative(params, "pool_volume_m3") if "pool_volume_m3" in params else 0.0
    Vreq = non_negative(params, "required_volume_m3") if "required_volume_m3" in params else 0.0
    pmin_res = opt_finite(params, "min_residual_pressure_m", 25.0)
    hf = 10.67 * L * Q ** 1.852 / (C ** 1.852 * d ** 4.87) if d > 0 else 0
    # 泵扬程需求与市政静压分离：Hreq<=Hpump（pump_head_m 独立参数，缺省回退 static 口径）
    Hreq = elev + pmin_res + hf
    checks = [check_le("消防泵扬程需求(m)", Hreq, Hpump, "m"), check_le("静压上限(m)", Ps, 100.0, "m")]
    if Vpool <= 0:
        checks.append(CheckItem("水池有效容积(m3)", 0.0, Vreq if Vreq > 0 else 1.0, "m3", 999.0, False))
    else:
        checks.append(check_ge("水池有效容积(m3)", Vpool, Vreq, "m3"))
    return CalcResult("plumbing.fire_water", "plumbing", "消防给水扬程与水池容积校核",
        ["GB 50974-2014"],
        [f"泵扬程 Hpump={Hpump:g}m 与静压 {Ps:g}m 分离校核；最不利点动压 {pmin_res}m；高程 {elev}m；C={C}。水池为 0 直接判不通过。"],
        dict(params), {"hf_m": hf, "H_required_m": Hreq, "pump_head_m": Hpump}, checks)


def pressure_test(params: dict) -> CalcResult:
    reject_unknown(params, {"design_pressure_MPa", "test_pressure_MPa", "pipe_inner_diameter_mm", "flushing_velocity_m_s", "flushing_flow_m3_h", "min_flushing_velocity_m_s"})
    Pd = positive(params, "design_pressure_MPa")
    Pt = positive(params, "test_pressure_MPa") if "test_pressure_MPa" in params else Pd * 1.5
    d = positive(params, "pipe_inner_diameter_mm") / 1000 if "pipe_inner_diameter_mm" in params else 0.1
    if d <= 0:
        raise EngineeringCalcError("param_not_positive", "pipe_inner_diameter_mm 必须为正")
    vmin = opt_finite(params, "min_flushing_velocity_m_s", 1.5)
    if vmin <= 0:
        raise EngineeringCalcError("param_not_positive", "min_flushing_velocity_m_s 必须为正")
    A = math.pi * d * d / 4
    Qflush = positive(params, "flushing_flow_m3_h") if "flushing_flow_m3_h" in params else 0.0
    if "flushing_velocity_m_s" in params:
        vflush = positive(params, "flushing_velocity_m_s")
    elif Qflush > 0:
        vflush = (Qflush / 3600) / A  # 由流量反算流速
    else:
        vflush = vmin
    Qreq = vmin * A * 3600
    Pt_req = max(1.5 * Pd, 0.6)
    checks = [
        check_ge("试验压力(MPa)", Pt, Pt_req, "MPa"),
        check_ge("冲洗流速(m/s)", vflush, vmin, "m/s"),
    ]
    if Qflush > 0:
        checks.append(check_ge("冲洗流量(m3/h)", Qflush, Qreq, "m3/h"))
    return CalcResult("plumbing.pressure_test", "plumbing", "管道水压试验与冲洗校核",
        ["GB 50242"],
        [f"试验压力需求 max(1.5Pd, 0.6MPa)={Pt_req:.2f}MPa；冲洗最小流速 {vmin}m/s。正式按管材与系统类型查 GB 50242 对应条款。"],
        dict(params), {"Pt_required_MPa": Pt_req, "Q_flush_min_m3_h": Qreq}, checks)
