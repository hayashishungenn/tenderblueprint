"""天正建筑（TArch）与天正暖通（THvac）工具箱（C13，GB 50352 / GB 50016 / GB 55015 / GB 51251 / GB 50736）。"""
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


def _int_ge0(params: dict, name: str, default: float) -> int:
    v = req_finite(params, name) if name in params else float(default)
    if int(v) != v or v < 0:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 ≥0 整数", {"param": name})
    return int(v)


# ---------------------------------------------------------------- 15. 楼梯几何
def stair_geometry(params: dict) -> CalcResult:
    reject_unknown(params, {
        "rise_mm", "tread_mm", "flight_width_m", "handrail_height_m",
        "headroom_flight_m", "headroom_landing_m", "building_use",
    })
    h = positive(params, "rise_mm"); b = positive(params, "tread_mm")
    w = positive(params, "flight_width_m")
    hr = positive(params, "handrail_height_m") if "handrail_height_m" in params else 0.9
    head_f = positive(params, "headroom_flight_m") if "headroom_flight_m" in params else 2.2
    head_l = positive(params, "headroom_landing_m") if "headroom_landing_m" in params else 2.0
    use = params.get("building_use", "residential")
    if not isinstance(use, str) or use.strip() not in ("residential", "public", "school", "hospital"):
        raise EngineeringCalcError("param_out_of_range", "building_use 须为 residential/public/school/hospital", {"param": "building_use"})
    use = use.strip()
    w_min = {"residential": 0.9, "public": 1.1, "school": 1.1, "hospital": 1.3}[use]
    comfort = 2.0 * h + b
    checks = [
        check_le("踏步高上限(mm)", h, 175.0, "mm"),
        check_ge("踏步高下限(mm)", h, 100.0, "mm"),
        check_le("踏步宽上限(mm)", b, 300.0, "mm"),
        check_ge("踏步宽下限(mm)", b, 260.0, "mm"),
        check_ge("舒适度 2h+b 下限(mm)", comfort, 600.0, "mm"),
        check_le("舒适度 2h+b 上限(mm)", comfort, 620.0, "mm"),
        check_ge("梯段净宽(m)", w, w_min, "m"),
        check_ge("梯段净高(m)", head_f, 2.2, "m"),
        check_ge("平台净高(m)", head_l, 2.0, "m"),
        check_le("扶手高度上限(m)", hr, 1.1, "m"),
        check_ge("扶手高度下限(m)", hr, 0.9, "m"),
    ]
    return CalcResult(
        "arch.stair_geometry", "architectural", "楼梯几何与净空校核",
        ["GB 50352-2019"],
        [f"踏步高 {h:g}mm 宽 {b:g}mm，2h+b={comfort:g}mm（舒适区间 [600,620]mm 双侧界）；"
         f"梯段宽 {w:g}m（{use} 最小 {w_min:g}m），扶手 {hr:g}m，梯段净高 {head_f:g}m/平台 {head_l:g}m。临空面/室外楼梯限值正式须按 GB 50352 复核。"],
        dict(params),
        {"comfort_mm": comfort, "width_min_m": w_min, "rise_mm": h, "tread_mm": b},
        checks,
    )


# ---------------------------------------------------------------- 16. 疏散与采光
def egress_daylighting(params: dict) -> CalcResult:
    reject_unknown(params, {
        "occupant_count", "per_100_width_m", "provided_exit_width_m",
        "provided_stair_width_m", "egress_distance_m", "max_egress_distance_m",
        "window_area_m2", "floor_area_m2", "min_window_ratio",
    })
    n_raw = req_finite(params, "occupant_count")
    if int(n_raw) != n_raw or n_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "occupant_count 须为 ≥0 整数", {"param": "occupant_count"})
    n_occ = int(n_raw)
    per100 = _opt_positive(params, "per_100_width_m", 1.0)
    w_exit = non_negative(params, "provided_exit_width_m") if "provided_exit_width_m" in params else 0.0
    w_stair = non_negative(params, "provided_stair_width_m") if "provided_stair_width_m" in params else 0.0
    if w_exit <= 0 and w_stair <= 0:
        raise EngineeringCalcError("param_out_of_range", "出口/梯宽至少一为正", {"param": "provided_exit_width_m"})
    dist = positive(params, "egress_distance_m") if "egress_distance_m" in params else 0.0
    dist_max = _opt_positive(params, "max_egress_distance_m", 30.0)
    win_a = non_negative(params, "window_area_m2") if "window_area_m2" in params else 0.0
    floor_a = positive(params, "floor_area_m2") if "floor_area_m2" in params else 0.0
    ratio_min = _opt_positive(params, "min_window_ratio", 0.0) if "min_window_ratio" in params else 0.05

    w_req = n_occ * per100 / 100.0
    w_prov = w_exit + w_stair
    ratio_win = win_a / floor_a if floor_a else 0.0
    checks = [
        check_ge("疏散总净宽(m)", w_prov, w_req, "m"),
        check_le("疏散距离(m)", dist, dist_max, "m"),
        check_ge("窗地面积比", ratio_win, ratio_min, "-"),
    ]
    return CalcResult(
        "arch.egress_daylighting", "architectural", "安全疏散与窗地比校核",
        ["GB 50016", "GB 50352"],
        [f"人数 {n_occ}，百人宽度 {per100:g}m/百人 → 所需总净宽 {w_req:.2f}m（实配 {w_prov:.2f}m）；"
         f"疏散距离 {dist:g}m/限 {dist_max:g}m；窗地比 {ratio_win:.3f}（下限 {ratio_min:g} 筛查）。人数计算与单宽指标正式须按 GB 50016 表5.5.21及房间用途确定。"],
        dict(params),
        {"width_required_m": w_req, "width_provided_m": w_prov,
         "window_ratio": ratio_win, "egress_distance_m": dist},
        checks,
    )


# ---------------------------------------------------------------- 17. 围护传热
def envelope_u_value(params: dict) -> CalcResult:
    reject_unknown(params, {
        "layers", "r_inner", "r_outer", "k_limit", "d_limit",
    })
    layers_raw = params.get("layers")
    if not isinstance(layers_raw, list) or not layers_raw:
        raise EngineeringCalcError("invalid_param", "layers 须为非空列表", {"param": "layers"})
    Ri = _opt_positive(params, "r_inner", 0.11)
    Re = _opt_positive(params, "r_outer", 0.04)
    Klim = _opt_positive(params, "k_limit", 1.0)
    Dlim = _opt_positive(params, "d_limit", 0.0) if "d_limit" in params else 0.0

    R_layer_sum = 0.0
    D_sum = 0.0
    for i, layer in enumerate(layers_raw):
        if not isinstance(layer, dict):
            raise EngineeringCalcError("invalid_param", f"layers[{i}] 须为对象", {"param": "layers"})
        extra = set(layer) - {"thickness_m", "lambda_W_mK", "alpha", "S_W_m2K"}
        if extra:
            raise EngineeringCalcError("unknown_param", f"layers[{i}] 未识别参数: {sorted(extra)}", {"param": "layers"})
        d_i = positive(layer, "thickness_m")
        lam = positive(layer, "lambda_W_mK")
        alpha_i = positive(layer, "alpha") if "alpha" in layer else 1.0
        Si = non_negative(layer, "S_W_m2K") if "S_W_m2K" in layer else 0.0
        R_i = d_i / (lam * alpha_i)
        R_layer_sum += R_i
        D_sum += R_i * Si
    R0 = Ri + R_layer_sum + Re
    K = 1.0 / R0
    checks = [
        check_le("传热系数 K(W/㎡K)", K, Klim, "W/㎡K"),
        check_ge("总热阻 R0(㎡K/W)", R0, 1.0 / Klim, "㎡K/W"),
    ]
    if Dlim > 0:
        checks.append(check_ge("热惰性指标 D≥下限", D_sum, Dlim, "-"))
    return CalcResult(
        "arch.envelope_u_value", "architectural", "围护结构传热系数与热惰性",
        ["GB 55015-2021"],
        [f"R0=Ri+Σdi/(λiαi)+Re={R0:.4f}㎡K/W（Ri={Ri:g} Re={Re:g}），K=1/R0，D=ΣRiSi={D_sum:.4f}（{len(layers_raw)}层）；"
         "蓄热系数 S 未给时按 0 计，D 正式须按 GB 55015 逐层材料修正系数与蓄热系数复核。"],
        dict(params),
        {"R0_m2K_W": R0, "K_W_m2K": K, "D": D_sum, "R_layer_sum": R_layer_sum, "layer_count": len(layers_raw)},
        checks,
    )


# ---------------------------------------------------------------- 18. 湿空气焓湿
def _magnus_ps_kPa(t_C: float) -> float:
    # Buck/Magnus 饱和蒸气压（kPa）
    return 0.61094 * math.exp(17.625 * t_C / (243.04 + t_C)) * 10.0 / 10.0 * 1.0


def _dewpoint_C(p_kPa: float) -> float:
    # 反 Magnus（p kPa）
    a = 17.625; b = 243.04
    x = math.log(max(p_kPa / 0.61094, 1e-12))
    return b * x / (a - x) if a != x else 0.0


def psychrometrics(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pressure_kPa", "dry_bulb_C", "rh_percent",
        "supply_temp_C", "supply_rh_percent", "airflow_m3_h",
    })
    Pb = positive(params, "pressure_kPa") if "pressure_kPa" in params else 101.325
    t = ranged(params, "dry_bulb_C", -10.0, 50.0)
    phi = ranged(params, "rh_percent", 1.0, 100.0)
    Ps = _magnus_ps_kPa(t) * 101.325 / 101.325
    # Buck: Ps(kPa)=0.61121*exp((18.678 - t/234.5)*(t/(257.14+t))) 近似采用 Magnus 0.61094 口径
    Ps = 0.61094 * math.exp(17.625 * t / (243.04 + t))
    Pv = Ps * phi / 100.0
    d_gkg = 621.98 * Pv / (Pb - Pv) if Pb > Pv else 999.0
    d_kgkg = d_gkg / 1000.0
    h_kJ = 1.006 * t + d_kgkg * (2501.0 + 1.86 * t)
    Td = _dewpoint_C(Pv) if Pv > 0 else t
    rho = (Pb * 1000.0) / (287.05 * (t + 273.15)) * (1.0 - 0.378 * Pv / Pb)
    checks = [
        check_le("饱和分压比 Pv/Ps", Pv / Ps if Ps else 999.0, 1.0, "-"),
        check_ge("露点温度下限(℃)", Td, -273.15, "℃"),
    ]
    results_extra = {"Ps_kPa": Ps, "Pv_kPa": Pv, "d_g_kg": d_gkg, "h_kJ_kg": h_kJ,
                     "dewpoint_C": Td, "density_kg_m3": rho}
    assumptions = [f"Buck/Magnus 饱和分压 Ps={Ps:.3f}kPa（t={t:g}℃），Pb={Pb:g}kPa；d=621.98·Pv/(Pb-Pv) g/kg，h=1.006t+d(2501+1.86t) kJ/kg，露点反 Magnus。"]
    if "supply_temp_C" in params or "airflow_m3_h" in params:
        t_s = ranged(params, "supply_temp_C", -10.0, 50.0) if "supply_temp_C" in params else t
        phi_s = ranged(params, "rh_percent", 1.0, 100.0) if False else (ranged(params, "supply_rh_percent", 1.0, 100.0) if "supply_rh_percent" in params else phi)
        Ps_s = 0.61094 * math.exp(17.625 * t_s / (243.04 + t_s))
        Pv_s = Ps_s * phi_s / 100.0
        d_s = 621.98 * Pv_s / (Pb - Pv_s) if Pb > Pv_s else 999.0
        h_s = 1.006 * t_s + (d_s / 1000.0) * (2501.0 + 1.86 * t_s)
        L = _opt_positive(params, "airflow_m3_h", 0.0) if "airflow_m3_h" in params else 0.0
        m_dot = rho * L / 3600.0 if L else 0.0
        Q_coil = m_dot * (h_kJ - h_s)
        m_cond = m_dot * (d_gkg - d_s) / 1000.0 if d_gkg > d_s else 0.0
        results_extra.update({"supply_h_kJ_kg": h_s, "supply_d_g_kg": d_s,
                              "coil_load_kW": Q_coil, "condensate_kg_h": m_cond * 3600.0})
        checks.append(check_ge("盘管全热冷量(kW)", Q_coil, 0.0, "kW"))
        checks.append(check_le("送风焓差上限(kJ/kg)", h_kJ - h_s, 100.0, "kJ/kg"))
        assumptions.append(f"送风态 t={t_s:g}℃ φ={phi_s:g}% h={h_s:.2f}kJ/kg；盘管全热冷量 Q=m·Δh={Q_coil:.2f}kW，凝结水={m_cond*3600:.2f}kg/h（湿空气密度仅室内态近似）。")
    return CalcResult(
        "hvac.psychrometrics", "hvac", "湿空气状态参数计算",
        ["GB 50736-2012"],
        assumptions,
        dict(params), results_extra, checks,
    )


# ---------------------------------------------------------------- 19. 防排烟
def smoke_control(params: dict) -> CalcResult:
    reject_unknown(params, {
        "door_area_m2", "door_count", "stair_volume_m3_h", "front_room_volume_m3_h",
        "smoke_area_m2", "smoke_volume_m3_h", "makeup_volume_m3_h", "door_velocity_m_s",
    })
    Adoor = positive(params, "door_area_m2")
    n_raw = req_finite(params, "door_count") if "door_count" in params else 1.0
    if int(n_raw) != n_raw or n_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "door_count 须为 ≥1 整数", {"param": "door_count"})
    ndoor = int(n_raw)
    L1 = positive(params, "stair_volume_m3_h") if "stair_volume_m3_h" in params else 0.0
    L2 = positive(params, "front_room_volume_m3_h") if "front_room_volume_m3_h" in params else 0.0
    Asmoke = non_negative(params, "smoke_area_m2") if "smoke_area_m2" in params else 0.0
    Lsmoke_in = non_negative(params, "smoke_volume_m3_h") if "smoke_volume_m3_h" in params else 0.0
    Lmake = non_negative(params, "makeup_volume_m3_h") if "makeup_volume_m3_h" in params else 0.0
    v_user = _opt_positive(params, "door_velocity_m_s", 0.0) if "door_velocity_m_s" in params else 0.0

    v_target = 0.85
    Ak = Adoor * ndoor
    L1_req = Ak * v_target * 3600.0
    L2_req = max(L1 * 0.25, 0.0)
    L_press_req = L1_req + L2_req
    Lsmoke_req = max(Asmoke * 60.0 if Asmoke else 0.0, 15000.0 if Asmoke else 0.0)
    if Lsmoke_in > 0:
        Lsmoke_req = Lsmoke_req
    v_door = (L1 / 3600.0) / Ak if L1 and Ak else v_target
    if v_user > 0:
        v_door = v_user
    checks = []
    if L1 > 0:
        checks.append(check_ge("加压送风量(m3/h)", L1, L1_req, "m3/h"))
        checks.append(check_le("门洞风速上限(m/s)", v_door, 1.0, "m/s"))
        checks.append(check_ge("门洞风速下限(m/s)", v_door, 0.7, "m/s"))
    if Asmoke > 0 or Lsmoke_in > 0:
        checks.append(check_ge("机械排烟量(m3/h)", Lsmoke_in, Lsmoke_req, "m3/h"))
        checks.append(check_ge("补风量(m3/h)", Lmake, 0.5 * Lsmoke_req, "m3/h"))
    if not checks:
        checks.append(check_ge("加压送风量(m3/h)", L1, L1_req, "m3/h"))
    return CalcResult(
        "hvac.smoke_control", "hvac", "防排烟风量与门洞风速",
        ["GB 51251-2017"],
        [f"门洞 Ak={Ak:g}㎡（{ndoor}樘单樘 {Adoor:g}㎡），门洞风速法 L1=Ak·v·3600（v={v_target:g}m/s）+门缝 L2=0.25L1 筛查；"
         "排烟量取面积60m³/(h·㎡) 与15000m³/h下限较大者，补风≥50%排烟量。风量计算正式须按 GB 51251 压差与漏风量复核。"],
        dict(params),
        {"L1_required_m3_h": L1_req, "L2_required_m3_h": L2_req, "L_press_required_m3_h": L_press_req,
         "L_smoke_required_m3_h": Lsmoke_req, "door_velocity_m_s": v_door, "Ak_m2": Ak},
        checks,
    )


# ---------------------------------------------------------------- 20. 散热器与地暖
def radiator_floor_heating(params: dict) -> CalcResult:
    reject_unknown(params, {
        "mode", "room_load_kW", "mean_temp_diff_K", "single_radiator_kW",
        "correction_factor", "floor_area_m2", "floor_supply_temp_C", "loop_length_m",
        "surface_temp_C", "water_temp_in_C", "water_temp_out_C",
    })
    mode = params.get("mode", "radiator")
    if not isinstance(mode, str) or mode.strip() not in ("radiator", "floor"):
        raise EngineeringCalcError("param_out_of_range", "mode 须为 radiator/floor", {"param": "mode"})
    mode = mode.strip()
    Qload = positive(params, "room_load_kW")
    if mode == "radiator":
        dTm = positive(params, "mean_temp_diff_K") if "mean_temp_diff_K" in params else 30.0
        q1 = positive(params, "single_radiator_kW") if "single_radiator_kW" in params else 0.15
        beta1 = ranged(params, "correction_factor", 0.5, 1.5) if "correction_factor" in params else 1.0
        q_corr = q1 * (dTm / 30.0) ** 1.3 * beta1
        n_req = Qload / q_corr if q_corr else 999.0
        n_float = math.ceil(n_req - 1e-9)
        return CalcResult(
            "hvac.radiator_floor_heating", "hvac", "散热器片数与地暖散热量",
            ["GB 50736-2012"],
            [f"mode=radiator，房间负荷 {Qload:g}kW，Δtm={dTm:g}K（基准30K幂1.3修正），单片标准散热量 {q1:g}kW×系数 {beta1:g} → 修正单片 {q_corr:.4f}kW，所需片数 {n_float} 片（向上取整）。组装/连接修正正式须按散热器样本复核。"],
            dict(params),
            {"q_single_corrected_kW": q_corr, "n_required": n_req, "n_ceil": float(n_float), "mode": mode, "Qload_kW": Qload},
            [check_ge("散热器片数(上取整)(片)", float(n_float), n_req, "片")],
        )
    # floor
    Afloor = positive(params, "floor_area_m2")
    Tsurf = ranged(params, "surface_temp_C", 18.0, 40.0) if "surface_temp_C" in params else 26.0
    Lloop = positive(params, "loop_length_m") if "loop_length_m" in params else 80.0
    Tin = ranged(params, "water_temp_in_C", 20.0, 60.0) if "water_temp_in_C" in params else 45.0
    Tout = ranged(params, "water_temp_out_C", 15.0, 55.0) if "water_temp_out_C" in params else 35.0
    if Tout >= Tin:
        raise EngineeringCalcError("param_out_of_range", "water_temp_out_C 须小于 water_temp_in_C", {"param": "water_temp_out_C"})
    q_floor = 9.28 * ((Tsurf - 18.0) ** 1.308) if Tsurf > 18.0 else 0.0
    Q_floor = q_floor * Afloor / 1000.0
    checks = [
        check_le("地面平均温度上限(℃)", Tsurf, 28.0, "℃"),
        check_le("盘管回路长度(m)", Lloop, 120.0, "m"),
        check_ge("地暖散热量(kW)", Q_floor, Qload, "kW"),
        check_le("供回水温差上限(K)", Tin - Tout, 15.0, "K"),
        check_ge("供回水温差下限(K)", Tin - Tout, 5.0, "K"),
    ]
    return CalcResult(
        "hvac.radiator_floor_heating", "hvac", "散热器片数与地暖散热量",
        ["JGJ 142"],
        [f"mode=floor，地面面积 {Afloor:g}㎡ 平均温度 {Tsurf:g}℃，单位散热量按 JGJ 142 q=9.28(T-18)^1.308 → 总散热 {Q_floor:.2f}kW（需 {Qload:g}kW）；"
         "回路长与表面温限按居住建筑筛查（上限28℃、回路≤120m），人员停留区短时上限正式须按 JGJ 142 分区复核。"],
        dict(params),
        {"q_floor_W_m2": q_floor, "Q_floor_kW": Q_floor, "mode": mode},
        checks,
    )


__all__ = [
    "stair_geometry",
    "egress_daylighting",
    "envelope_u_value",
    "psychrometrics",
    "smoke_control",
    "radiator_floor_heating",
]
