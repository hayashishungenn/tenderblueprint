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
)


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


# ---------------------------------------------------------------- 15. 楼梯几何
_STAIR_LIMITS = {
    # building_use: (h_max, b_min, w_min)
    "residential": (175.0, 260.0, 0.9),
    "public": (170.0, 280.0, 1.1),
    "school": (170.0, 280.0, 1.1),
    "hospital": (160.0, 280.0, 1.3),
}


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
    if not isinstance(use, str) or use.strip() not in _STAIR_LIMITS:
        raise EngineeringCalcError("param_out_of_range", "building_use 须为 residential/public/school/hospital", {"param": "building_use"})
    use = use.strip()
    h_max, b_min, w_min = _STAIR_LIMITS[use]
    comfort = 2.0 * h + b
    checks = [
        check_le("踏步高上限(mm)", h, h_max, "mm"),
        check_ge("踏步高下限(mm)", h, 100.0, "mm"),
        check_ge("踏步宽下限(mm)", b, b_min, "mm"),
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
        [f"踏步高 {h:g}mm（{use} 上限 {h_max:g}）宽 {b:g}mm（下限 {b_min:g}），2h+b={comfort:g}mm（[600,620] 舒适区间）；"
         f"梯段宽 {w:g}m（最小 {w_min:g}m），扶手 {hr:g}m，梯段净高 {head_f:g}m/平台 {head_l:g}m。不同用途限值差异见表，正式须按 GB 50352 复核。"],
        dict(params),
        {"comfort_mm": comfort, "width_min_m": w_min, "rise_mm": h, "tread_mm": b, "h_max_mm": h_max, "b_min_mm": b_min},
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
    w_req = n_occ * per100 / 100.0
    checks = []
    if w_exit > 0:
        checks.append(check_ge("安全出口净宽(m)", w_exit, w_req, "m"))
    if w_stair > 0:
        checks.append(check_ge("疏散楼梯净宽(m)", w_stair, w_req, "m"))
    if "egress_distance_m" in params:
        dist = positive(params, "egress_distance_m")
        dist_max = _opt_positive(params, "max_egress_distance_m", 30.0)
        checks.append(check_le("疏散距离(m)", dist, dist_max, "m"))
    else:
        dist = 0.0
    if "window_area_m2" in params:
        win_a = non_negative(params, "window_area_m2")
        floor_a = positive(params, "floor_area_m2") if "floor_area_m2" in params else 0.0
        ratio_min = _opt_positive(params, "min_window_ratio", 0.0) if "min_window_ratio" in params else 0.05
        ratio_win = win_a / floor_a if floor_a else 0.0
        checks.append(check_ge("窗地面积比", ratio_win, ratio_min, "-"))
    else:
        ratio_win = 0.0
    in_dist = "egress_distance_m" in params
    in_win = "window_area_m2" in params
    return CalcResult(
        "arch.egress_daylighting", "architectural", "安全疏散与窗地比校核",
        ["GB 50016", "GB 50352"],
        [f"人数 {n_occ}，百人宽度 {per100:g}m/百人 → 单项所需净宽 {w_req:.2f}m；出口与楼梯分别独立校核，禁止并联相加"
         + (f"，疏散距离已校核" if in_dist else "")
         + (f"，窗地比 {ratio_win:.3f} 已校核" if in_win else "")
         + "。人数与单宽指标正式须按 GB 50016 表5.5.21复核。"],
        dict(params),
        {"width_required_m": w_req, "provided_exit_width_m": w_exit, "provided_stair_width_m": w_stair,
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
        D_sum += R_i * (Si * alpha_i)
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
        [f"R0=Ri+Σdi/(λiαi)+Re={R0:.4f}㎡K/W（Ri={Ri:g} Re={Re:g}），K=1/R0，D=ΣRi·Si·αi={D_sum:.4f}（{len(layers_raw)}层）；"
         "蓄热系数 S 未给按 0，D 正式须按 GB 55015 逐层修正系数复核。"],
        dict(params),
        {"R0_m2K_W": R0, "K_W_m2K": K, "D": D_sum, "R_layer_sum": R_layer_sum, "layer_count": len(layers_raw)},
        checks,
    )


# ---------------------------------------------------------------- 18. 湿空气焓湿
def _ps_kPa(t_C: float) -> float:
    return 0.61094 * math.exp(17.625 * t_C / (243.04 + t_C))


def _dewpoint_C(p_kPa: float) -> float:
    a = 17.625; b = 243.04
    x = math.log(max(p_kPa / 0.61094, 1e-12))
    return b * x / (a - x) if a != x else 0.0


def _state_h_d(Pb: float, t: float, Pv: float) -> tuple[float, float]:
    if Pb <= Pv:
        raise EngineeringCalcError("param_out_of_range", "大气压力须大于水蒸气分压", {"param": "pressure_kPa"})
    d_gkg = 621.98 * Pv / (Pb - Pv)
    h_kJ = 1.006 * t + (d_gkg / 1000.0) * (2501.0 + 1.86 * t)
    return d_gkg, h_kJ


def psychrometrics(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pressure_kPa", "dry_bulb_C", "rh_percent",
        "supply_temp_C", "supply_rh_percent", "airflow_m3_h",
    })
    Pb = positive(params, "pressure_kPa") if "pressure_kPa" in params else 101.325
    t = ranged(params, "dry_bulb_C", -10.0, 50.0)
    phi = ranged(params, "rh_percent", 1.0, 100.0)
    Ps = _ps_kPa(t)
    Pv = Ps * phi / 100.0
    if Pb <= Pv:
        raise EngineeringCalcError("param_out_of_range", "大气压力须大于水蒸气分压（Pb≤Pv）", {"param": "pressure_kPa"})
    d_gkg, h_kJ = _state_h_d(Pb, t, Pv)
    Td = _dewpoint_C(Pv) if Pv > 0 else t
    rho = (Pb * 1000.0) / (287.05 * (t + 273.15)) * (1.0 - 0.378 * Pv / Pb)
    checks = [
        check_le("饱和分压比 Pv/Ps", Pv / Ps if Ps else 999.0, 1.0, "-"),
    ]
    results_extra = {"Ps_kPa": Ps, "Pv_kPa": Pv, "d_g_kg": d_gkg, "h_kJ_kg": h_kJ,
                     "dewpoint_C": Td, "density_kg_m3": rho}
    assumptions = [f"Magnus 饱和分压 Ps={Ps:.3f}kPa（t={t:g}℃），Pb={Pb:g}kPa；d=621.98·Pv/(Pb-Pv) g/kg，h=1.006t+d(2501+1.86t) kJ/kg，露点反 Magnus。"]
    if "supply_temp_C" in params or "supply_rh_percent" in params or "airflow_m3_h" in params:
        t_s = ranged(params, "supply_temp_C", -10.0, 50.0) if "supply_temp_C" in params else t
        phi_s = ranged(params, "supply_rh_percent", 1.0, 100.0) if "supply_rh_percent" in params else phi
        Ps_s = _ps_kPa(t_s)
        Pv_s = Ps_s * phi_s / 100.0
        if Pb <= Pv_s:
            raise EngineeringCalcError("param_out_of_range", "送风态须 Pb>Pv_s", {"param": "pressure_kPa"})
        d_s, h_s = _state_h_d(Pb, t_s, Pv_s)
        L = _opt_positive(params, "airflow_m3_h", 0.0) if "airflow_m3_h" in params else 0.0
        # 干空气质量流量：m_da = ρ_da·V，ρ_da = (Pb-Pv)/(Rd·T)
        rho_da = (Pb - Pv) * 1000.0 / (287.05 * (t + 273.15))
        m_da = rho_da * L / 3600.0 if L else 0.0
        # 以焓湿式 Q = m_da·(h1-h2)，式中 h 已按每 kg 干空气计
        Q_coil = m_da * (h_kJ - h_s)
        m_cond = m_da * (d_gkg - d_s) / 1000.0 if d_gkg > d_s else 0.0
        results_extra.update({"supply_h_kJ_kg": h_s, "supply_d_g_kg": d_s,
                              "coil_load_kW": Q_coil, "condensate_kg_h": m_cond * 3600.0, "m_da_kg_s": m_da})
        checks.append(check_ge("盘管全热冷量(kW)", Q_coil, 0.0, "kW"))
        checks.append(check_le("送风焓差上限(kJ/kg)", h_kJ - h_s, 100.0, "kJ/kg"))
        assumptions.append(f"送风态 t={t_s:g}℃ φ={phi_s:g}% h={h_s:.2f}kJ/kg；干空气流量 m_da={m_da:.4f}kg/s，盘管 Q=m_da·Δh={Q_coil:.2f}kW，凝结水={m_cond*3600:.2f}kg/h。")
    return CalcResult(
        "hvac.psychrometrics", "hvac", "湿空气状态参数计算",
        ["GB 50736-2012"],
        assumptions,
        dict(params), results_extra, checks,
    )


# ---------------------------------------------------------------- 19. 防排烟
def smoke_control(params: dict) -> CalcResult:
    reject_unknown(params, {
        "door_area_m2", "door_count", "stair_volume_m3_h",
        "smoke_area_m2", "smoke_volume_m3_h", "makeup_volume_m3_h",
    })
    Adoor = positive(params, "door_area_m2")
    n_raw = req_finite(params, "door_count") if "door_count" in params else 1.0
    if int(n_raw) != n_raw or n_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "door_count 须为 ≥1 整数", {"param": "door_count"})
    ndoor = int(n_raw)
    L1 = positive(params, "stair_volume_m3_h") if "stair_volume_m3_h" in params else 0.0
    Asmoke = non_negative(params, "smoke_area_m2") if "smoke_area_m2" in params else 0.0
    Lsmoke_in = non_negative(params, "smoke_volume_m3_h") if "smoke_volume_m3_h" in params else 0.0
    Lmake = non_negative(params, "makeup_volume_m3_h") if "makeup_volume_m3_h" in params else 0.0

    v_min = 0.7
    Ak = Adoor * ndoor
    L1_req = Ak * v_min * 3600.0
    L2_req = 0.25 * L1_req
    L_press_req = L1_req + L2_req
    Lsmoke_req = max(Asmoke * 60.0 if Asmoke else 0.0, 15000.0)
    v_door = (L1 / 3600.0) / Ak if L1 and Ak else 0.0
    checks = []
    if L1 > 0:
        checks.append(check_ge("加压送风量(m3/h)", L1, L1_req, "m3/h"))
        checks.append(check_le("门洞风速上限(m/s)", v_door, 1.0, "m/s"))
        checks.append(check_ge("门洞风速下限(m/s)", v_door, v_min, "m/s"))
    if Asmoke > 0 or Lsmoke_in > 0:
        checks.append(check_ge("机械排烟量(m3/h)", Lsmoke_in, Lsmoke_req, "m3/h"))
        checks.append(check_ge("补风量(m3/h)", Lmake, 0.5 * max(Lsmoke_in, Lsmoke_req), "m3/h"))
    if not checks:
        checks.append(check_ge("加压送风量(m3/h)", L1, L1_req, "m3/h"))
    return CalcResult(
        "hvac.smoke_control", "hvac", "防排烟风量与门洞风速",
        ["GB 51251-2017"],
        [f"门洞 Ak={Ak:g}㎡（{ndoor}樘单樘 {Adoor:g}㎡），门洞风速下限 vmin={v_min:g}m/s 算 L1_req=Ak·vmin·3600，门缝 L2=0.25L1_req，二者合计 {L_press_req:.0f}m³/h；"
         "排烟量取面积60m³/(h·㎡) 与15000m³/h下限较大者，补风≥50%max(排烟实配,需求)。风速由实配风量反算，不得外部覆盖。正式须按 GB 51251 压差复核。"],
        dict(params),
        {"L1_required_m3_h": L1_req, "L2_required_m3_h": L2_req, "L_press_required_m3_h": L_press_req,
         "L_smoke_required_m3_h": Lsmoke_req, "door_velocity_m_s": v_door, "Ak_m2": Ak},
        checks,
    )


# ---------------------------------------------------------------- 20. 散热器与地暖
def radiator_floor_heating(params: dict) -> CalcResult:
    reject_unknown(params, {
        "mode", "room_load_kW", "mean_temp_diff_K", "single_radiator_kW",
        "correction_factor", "floor_area_m2", "loop_length_m",
        "surface_temp_C", "water_temp_in_C", "water_temp_out_C",
        "room_temp_C", "provided_count",
    })
    mode = params.get("mode", "radiator")
    if not isinstance(mode, str) or mode.strip() not in ("radiator", "floor"):
        raise EngineeringCalcError("param_out_of_range", "mode 须为 radiator/floor", {"param": "mode"})
    mode = mode.strip()
    Qload = positive(params, "room_load_kW")
    if mode == "radiator":
        dTm = positive(params, "mean_temp_diff_K") if "mean_temp_diff_K" in params else 64.5
        q1 = positive(params, "single_radiator_kW") if "single_radiator_kW" in params else 0.15
        beta1 = ranged(params, "correction_factor", 0.5, 1.5) if "correction_factor" in params else 1.0
        # 国标散热器标称温差基准 64.5K（GB/T 13754 工况），幂次 1.3 修正
        q_corr = q1 * (dTm / 64.5) ** 1.3 * beta1
        n_req = Qload / q_corr if q_corr else 999.0
        n_float = math.ceil(n_req - 1e-9)
        checks = []
        if "provided_count" in params:
            prov_raw = req_finite(params, "provided_count")
            if int(prov_raw) != prov_raw or prov_raw < 0:
                raise EngineeringCalcError("param_out_of_range", "provided_count 须为 ≥0 整数", {"param": "provided_count"})
            checks.append(check_ge("实配散热器片数(片)", float(int(prov_raw)), n_req, "片"))
        else:
            checks.append(check_ge("所需散热器片数上取整(片)", float(n_float), n_req, "片"))
        checks.append(check_le("散热器单片散热量上限(kW)", q_corr, 2.0, "kW"))
        return CalcResult(
            "hvac.radiator_floor_heating", "hvac", "散热器片数与地暖散热量",
            ["GB 50736-2012"],
            [f"mode=radiator，负荷 {Qload:g}kW，Δtm={dTm:g}K（基准64.5K幂1.3），单片标准 {q1:g}kW×{beta1:g} → 修正单片 {q_corr:.4f}kW，所需 {n_req:.2f} 片取整 {n_float} 片。组装修正正式按样本复核。"],
            dict(params),
            {"q_single_corrected_kW": q_corr, "n_required": n_req, "n_ceil": float(n_float), "mode": mode, "Qload_kW": Qload},
            checks,
        )
    # floor: JGJ 142 §3.5.1 辐射+对流分解（EN 1264 同构 q=8.92·ΔT^1.1 筛查式）
    Afloor = positive(params, "floor_area_m2")
    Tsurf = ranged(params, "surface_temp_C", 18.0, 40.0) if "surface_temp_C" in params else 26.0
    Trom = ranged(params, "room_temp_C", 16.0, 26.0) if "room_temp_C" in params else 18.0
    Lloop = positive(params, "loop_length_m") if "loop_length_m" in params else 80.0
    Tin = ranged(params, "water_temp_in_C", 20.0, 60.0) if "water_temp_in_C" in params else 45.0
    Tout = ranged(params, "water_temp_out_C", 15.0, 55.0) if "water_temp_out_C" in params else 35.0
    if Tout >= Tin:
        raise EngineeringCalcError("param_out_of_range", "water_temp_out_C 须小于 water_temp_in_C", {"param": "water_temp_out_C"})
    if Tsurf <= Trom:
        raise EngineeringCalcError("param_out_of_range", "surface_temp_C 须大于 room_temp_C", {"param": "surface_temp_C"})
    # JGJ142：辐射换热约 60% + 对流 40% 近似，合计近 EN1264 8.92ΔT^1.1；采用该式筛查（ΔT=Tsurf-Troom）
    q_floor = 8.92 * ((Tsurf - Trom) ** 1.1)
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
        [f"mode=floor，面积 {Afloor:g}㎡ 表面 {Tsurf:g}℃ 室温 {Trom:g}℃，q=8.92·ΔT^1.1={q_floor:.2f}W/㎡（JGJ142辐射+对流分解同构筛查，§3.5.1）→ 总散热 {Q_floor:.2f}kW（需 {Qload:g}kW）；"
         "表面温限 28℃、回路≤120m 筛查，温差 5~15K。正式须按 JGJ 142 分区与管材复核。"],
        dict(params),
        {"q_floor_W_m2": q_floor, "Q_floor_kW": Q_floor, "mode": mode, "deltaT_K": Tsurf - Trom},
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
