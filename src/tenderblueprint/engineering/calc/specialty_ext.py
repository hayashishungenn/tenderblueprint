"""专项补充计算（C19）：消防、机电抗震、洁净室、工业压力管道、燃气、加固、检测与声学。

GB 50084/GB 55036 自动喷水、GB 50140 灭火器配置、GB 50370 气体灭火、
GB 50981 机电抗震支吊架、GB 50073/GB 50591 洁净室气流、GB 50316/GB/T 20801
工业压力管道壁厚、GB 50028/GB 55009 燃气水力、GB 50367/GB 55021 CFRP 加固、
JGJ/T 23 回弹法强度、GB 50118/GB 55016 混响与隔声。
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


# ---------------------------------------------------------------- 自动喷水灭火
_SPRINKLER_MIN_DENSITY = {
    "light": 4.0,
    "moderate_i": 6.0,
    "moderate_ii": 8.0,
    "severe_i": 12.0,
    "severe_ii": 16.0,
}


def sprinkler_hydraulics(params: dict) -> CalcResult:
    reject_unknown(params, {
        "hazard_level", "design_area_m2", "spray_density_L_min_m2",
        "provided_flow_L_s", "most_remote_pressure_MPa",
        "required_min_pressure_MPa", "nozzle_K",
    })
    level = params.get("hazard_level", "moderate_ii")
    if not isinstance(level, str) or level.strip() not in _SPRINKLER_MIN_DENSITY:
        raise EngineeringCalcError("param_out_of_range", f"hazard_level 须为 {sorted(_SPRINKLER_MIN_DENSITY)} 之一", {"param": "hazard_level"})
    level = level.strip()
    area = positive(params, "design_area_m2")
    density = positive(params, "spray_density_L_min_m2")
    q_prov = positive(params, "provided_flow_L_s")
    p_remote = positive(params, "most_remote_pressure_MPa")
    p_req = _opt_positive(params, "required_min_pressure_MPa", 0.10)
    K = _opt_positive(params, "nozzle_K", 80.0)

    # GB 50084 作用面积法筛查：设计流量 = 喷水强度 × 作用面积（L/min→L/s）；
    # 单喷头流量 q=K√(10p)（p 由 required_min_pressure 给定工作压力口径）。
    q_req_L_s = density * area / 60.0
    q_nozzle_L_min = K * math.sqrt(10.0 * p_req)
    n_nozzle_est = (density * area) / q_nozzle_L_min if q_nozzle_L_min > 0 else 0.0
    checks = [
        check_ge("喷水强度下限(L/min·m²)", density, _SPRINKLER_MIN_DENSITY[level], "L/min·m²"),
        check_ge("设计流量(L/s)", q_prov, q_req_L_s, "L/s"),
        check_ge("最不利点工作压力(MPa)", p_remote, p_req, "MPa"),
    ]
    return CalcResult(
        "fire.sprinkler_hydraulics", "fire", "自动喷水灭火系统作用面积流量与末端试水校核",
        ["GB 50084", "GB 55036"],
        [f"危险等级 {level} 最小喷水强度 {_SPRINKLER_MIN_DENSITY[level]:g}L/min·m²（GB 50084 表 5.0.1 筛查值）；"
         f"作用面积 {area:g}m²、设计流量 Q={density:g}×{area:g}/60={q_req_L_s:.2f}L/s，实供 {q_prov:g}L/s；"
         f"喷头 K={K:g}、要求最低工作压力 {p_req:g}MPa 时单喷头流量 {q_nozzle_L_min:.1f}L/min，作用面积内喷头数估算 {n_nozzle_est:.1f}。"
         "正式须按水力计算（沿程/局部损失、最不利点与供应强度曲线）复核。"],
        dict(params),
        {"Q_req_L_s": q_req_L_s, "q_nozzle_L_min": q_nozzle_L_min, "n_nozzle_est": n_nozzle_est,
         "density_min_L_min_m2": _SPRINKLER_MIN_DENSITY[level]},
        checks,
    )


# ---------------------------------------------------------------- 灭火器配置
_EXTINGUISHER_TABLE = {
    # hazard_level: (U(m²/A) 严重/中危/轻危, min_single_A, max_distance_m)
    "severe": (50.0, 3.0, 15.0),
    "moderate": (75.0, 2.0, 20.0),
    "light": (100.0, 1.0, 25.0),
}
_EXT_K_ALLOWED = (1.0, 0.9, 0.7, 0.5, 0.3)


def extinguisher_config(params: dict) -> CalcResult:
    reject_unknown(params, {
        "hazard_level", "protected_area_m2", "extinguisher_rating_A",
        "provided_count", "provided_max_distance_m", "K_factor",
    })
    level = params.get("hazard_level", "moderate")
    if not isinstance(level, str) or level.strip() not in _EXTINGUISHER_TABLE:
        raise EngineeringCalcError("param_out_of_range", f"hazard_level 须为 {sorted(_EXTINGUISHER_TABLE)} 之一", {"param": "hazard_level"})
    level = level.strip()
    U, min_single, dist_lim = _EXTINGUISHER_TABLE[level]
    K = ranged(params, "K_factor", 0.3, 1.0) if "K_factor" in params else 1.0
    if not any(abs(K - allowed) < 1e-9 for allowed in _EXT_K_ALLOWED):
        raise EngineeringCalcError("param_out_of_range", f"K_factor 须为 {_EXT_K_ALLOWED} 之一（GB 50140 §7.3.2 修正系数分档）", {"param": "K_factor"})
    S = positive(params, "protected_area_m2")
    rating = positive(params, "extinguisher_rating_A")
    n_prov = _int_param(params, "provided_count", 1, 100000)
    dist = positive(params, "provided_max_distance_m")

    # GB 50140：最小需配灭火级别 Q=K·S/U（K 无消火栓取 1.0）；设置点数按单个灭火器级别向上取整，
    # 单具最小灭火级别与最大保护距离按危险等级表（U=50/75/100 m²/A）校核。
    Q_req = K * S / U
    Q_prov = float(n_prov) * rating
    n_min = math.ceil(Q_req / rating) if rating > 0 else 0
    checks = [
        check_ge("需配灭火级别 Q=K·S/U(A)", Q_prov, Q_req, "A"),
        check_ge("单具最小灭火级别(A)", rating, min_single, "A"),
        check_le("最大保护距离(m)", dist, dist_lim, "m"),
    ]
    return CalcResult(
        "fire.extinguisher_config", "fire", "建筑灭火器配置级别与保护距离校核",
        ["GB 50140"],
        [f"危险等级 {level}：U={U:g}m²/A、修正系数 K={K:g}（GB 50140 §7.3.2，无消火栓取 1.0），Q={K:g}×{S:g}/{U:g}={Q_req:.2f}A；"
         f"单具 {rating:g}A、实设 {n_prov} 具需配 {n_min} 具，总级别 {Q_prov:g}A；单具下限 {min_single:g}A、最大保护距离限值 {dist_lim:g}m。"
         "正式须按 A/B/C 类火灾分别核算与设置点布置复核。"],
        dict(params),
        {"Q_req_A": Q_req, "Q_provided_A": Q_prov, "n_min": float(n_min),
         "U_m2_per_A": U, "K_factor": K},
        checks,
    )


# ---------------------------------------------------------------- 气体灭火
_GAS_AGENT = {
    # agent: (default_design_conc_percent, default_min_conc_percent)
    "HFC227": (8.5, 7.0),
    "IG541": (37.5, 28.1),
}


def gas_suppression(params: dict) -> CalcResult:
    reject_unknown(params, {
        "agent", "net_volume_m3", "temperature_C", "design_concentration_percent",
        "min_concentration_percent",
        "cylinder_capacity_kg", "provided_cylinders", "provided_vent_area_m2", "vent_coeff_m2_per_kg",
    })
    agent = params.get("agent", "HFC227")
    if not isinstance(agent, str) or agent.strip().upper() not in _GAS_AGENT:
        raise EngineeringCalcError("param_out_of_range", "agent 须为 HFC227/IG541", {"param": "agent"})
    agent = agent.strip().upper()
    c_def, cmin_def = _GAS_AGENT[agent]
    V = positive(params, "net_volume_m3")
    T = ranged(params, "temperature_C", -10.0, 50.0) if "temperature_C" in params else 20.0
    C = ranged(params, "design_concentration_percent", 1.0, 99.0) if "design_concentration_percent" in params else c_def
    if C >= 100.0:
        raise EngineeringCalcError("param_out_of_range", "design_concentration_percent 须小于 100", {"param": "design_concentration_percent"})
    Cmin = _opt_positive(params, "min_concentration_percent", cmin_def)
    cap = positive(params, "cylinder_capacity_kg")
    n_prov = _int_param(params, "provided_cylinders", 1, 100000)
    A_vent = non_negative(params, "provided_vent_area_m2") if "provided_vent_area_m2" in params else 0.0
    kvent = ranged(params, "vent_coeff_m2_per_kg", 0.001, 0.05) if "vent_coeff_m2_per_kg" in params else 0.007

    # GB 50370 全淹没设计用量（剂种分别按条文式，T 为防护区最低环境温度 ℃）：
    # HFC-227ea 式 3.3.14：S=0.1269+0.000513·T，W=V·C/(S·(100−C))；
    # IG541 式 3.4.2：S=0.65799+0.00239·T，W=V/S·ln(100/(100−C))。
    # 泄压口面积按喷放量筛查式 Av=kvent·W（kvent 为声明筛查系数，正式按条文泄压面积公式复核）。
    if agent == "HFC227":
        S = 0.1269 + 0.000513 * T
        W = V * C / (S * (100.0 - C))
        formula_note = f"HFC227 式3.3.14 S=0.1269+0.000513×{T:g}={S:.4f}"
    else:
        S = 0.65799 + 0.00239 * T
        W = V / S * math.log(100.0 / (100.0 - C))
        formula_note = f"IG541 式3.4.2 S=0.65799+0.00239×{T:g}={S:.4f}"
    n_req = math.ceil(W / cap) if cap > 0 else 0
    A_req = kvent * W
    checks = [
        check_ge("设计浓度下限(%)", C, Cmin, "%"),
        check_ge("储瓶数量", float(n_prov), float(n_req), "瓶"),
        check_ge("泄压口面积(m²)", A_vent, A_req, "m²"),
    ]
    return CalcResult(
        "fire.gas_suppression", "fire", "HFC-227ea/IG541 气体灭火用量与泄压口校核",
        ["GB 50370"],
        [f"{agent}：防护区净容积 {V:g}m³、温度 {T:g}℃、设计浓度 {C:g}%（灭火浓度下限 {Cmin:g}%）、{formula_note}m³/kg；"
         f"设计用量 W={W:.1f}kg（GB 50370 对应剂种条文式）；单瓶 {cap:g}kg 需 {n_req} 瓶，实设 {n_prov} 瓶；"
         f"泄压口需 {A_req:.3f}m²（系数 {kvent:g}m²/kg 筛查），实设 {A_vent:g}m²。正式须按喷放时间、泄压面积公式与浸渍时间复核。"],
        dict(params),
        {"W_kg": W, "n_required": float(n_req), "vent_required_m2": A_req, "S_m3_kg": S,
         "design_concentration_percent": C, "min_concentration_percent": Cmin},
        checks,
    )


# ---------------------------------------------------------------- 机电抗震支吊架
def seismic_bracing(params: dict) -> CalcResult:
    reject_unknown(params, {
        "gravity_load_kN", "alpha_max", "gamma_importance", "eta_class",
        "zeta1_state", "zeta2_layout", "brace_angle_deg", "brace_count",
        "brace_capacity_kN", "anchor_shear_capacity_kN", "anchor_tensile_capacity_kN",
    })
    G = positive(params, "gravity_load_kN")
    amax = positive(params, "alpha_max")
    gamma = ranged(params, "gamma_importance", 0.5, 2.0) if "gamma_importance" in params else 1.0
    eta = ranged(params, "eta_class", 0.5, 2.0) if "eta_class" in params else 1.0
    z1 = ranged(params, "zeta1_state", 0.5, 2.0) if "zeta1_state" in params else 1.0
    z2 = ranged(params, "zeta2_layout", 0.5, 2.0) if "zeta2_layout" in params else 1.0
    ang = ranged(params, "brace_angle_deg", 15.0, 89.0) if "brace_angle_deg" in params else 45.0
    n = _int_param(params, "brace_count", 1, 100000)
    brace_cap = positive(params, "brace_capacity_kN")
    shear_cap = positive(params, "anchor_shear_capacity_kN")
    tens_cap = positive(params, "anchor_tensile_capacity_kN")

    # GB 50981：水平地震作用标准值 F=γηζ1ζ2αmax·G；斜撑轴力按 n 根均分、水平分量反算，
    # 锚栓剪切取水平分量、拉力取竖向分量（单根斜撑口径筛查）。
    F = gamma * eta * z1 * z2 * amax * G
    th = math.radians(ang)
    Nb = F / (n * math.sin(th))
    H_anchor = F / n
    T_anchor = H_anchor / math.tan(th)
    checks = [
        check_le("斜撑轴力(kN/根)", Nb, brace_cap, "kN"),
        check_le("锚栓剪切需求(kN/组)", H_anchor, shear_cap, "kN"),
        check_le("锚栓拉力需求(kN/组)", T_anchor, tens_cap, "kN"),
        check_ge("斜撑夹角下限(°)", ang, 30.0, "°"),
        check_le("斜撑夹角上限(°)", ang, 60.0, "°"),
    ]
    return CalcResult(
        "mep.seismic_bracing", "mep", "建筑机电抗震支吊架水平地震作用与锚栓校核",
        ["GB 50981"],
        [f"F=γηζ1ζ2αmax·G={gamma:g}×{eta:g}×{z1:g}×{z2:g}×{amax:g}×{G:g}={F:.2f}kN（GB 50981 筛查式）；"
         f"斜撑 {n} 根、夹角 {ang:g}°，单根轴力 {Nb:.2f}kN≤{brace_cap:g}kN；锚栓组剪切 {H_anchor:.2f}kN≤{shear_cap:g}kN、拉力 {T_anchor:.2f}kN≤{tens_cap:g}kN。"
         "正式须按支吊架最大间距、斜撑长细比稳定与锚栓边距复核。"],
        dict(params),
        {"F_kN": F, "N_brace_kN": Nb, "anchor_shear_demand_kN": H_anchor, "anchor_tensile_demand_kN": T_anchor},
        checks,
    )


# ---------------------------------------------------------------- 洁净室气流
_CLEANROOM_ACH = {6: 70.0, 7: 40.0, 8: 20.0, 9: 15.0}


def cleanroom_airflow(params: dict) -> CalcResult:
    reject_unknown(params, {
        "iso_class", "room_area_m2", "room_height_m", "provided_supply_airflow_m3_h",
        "positive_pressure_Pa", "leakage_airflow_m3_h", "hepa_flow_m3_h", "provided_hepa_count",
    })
    iso = _int_param(params, "iso_class", 1, 9)
    if iso not in _CLEANROOM_ACH:
        raise EngineeringCalcError("param_out_of_range", "本筛查仅覆盖乱流洁净室 ISO 6–9 级（ISO 1–5 级单向流按送风面速度另行计算）", {"param": "iso_class"})
    area = positive(params, "room_area_m2")
    height = positive(params, "room_height_m")
    q_prov = positive(params, "provided_supply_airflow_m3_h")
    dP = non_negative(params, "positive_pressure_Pa") if "positive_pressure_Pa" in params else 0.0
    leak = non_negative(params, "leakage_airflow_m3_h") if "leakage_airflow_m3_h" in params else 0.0
    hepa_flow = _opt_positive(params, "hepa_flow_m3_h", 1000.0)
    n_hepa = _int_param(params, "provided_hepa_count", 1, 100000)

    # GB 50073/GB 50591 乱流洁净室筛查：送风量 = 最小换气次数×容积 + 门窗缝隙渗漏补风，
    # 洁净室与邻室正压差下限 10Pa；HEPA 总风量须覆盖需求送风量。
    ach = _CLEANROOM_ACH[iso]
    V = area * height
    Q_req = ach * V + leak
    hepa_cap = float(n_hepa) * hepa_flow
    checks = [
        check_ge("送风量(m³/h)", q_prov, Q_req, "m³/h"),
        check_ge("正压差下限(Pa)", dP, 10.0, "Pa"),
        check_ge("HEPA总风量(m³/h)", hepa_cap, Q_req, "m³/h"),
    ]
    return CalcResult(
        "hvac.cleanroom_airflow", "hvac", "洁净室换气次数送风量与正压差校核",
        ["GB 50073", "GB 50591"],
        [f"ISO {iso} 级乱流洁净室最小换气次数 {ach:g}次/h（GB 50073 筛查表）；容积 {V:.0f}m³（{area:g}m²×{height:g}m），"
         f"需求送风量 {Q_req:.0f}m³/h（含渗漏补风 {leak:g}m³/h），实供 {q_prov:g}m³/h；正压差 {dP:g}Pa（下限 10Pa）；"
         f"HEPA {n_hepa} 台×{hepa_flow:g}m³/h={hepa_cap:.0f}m³/h。正式须按过滤器压降、漏风率测试与压差控制复核。"],
        dict(params),
        {"ach_per_h": ach, "Q_req_m3_h": Q_req, "hepa_capacity_m3_h": hepa_cap, "room_volume_m3": V},
        checks,
    )


# ---------------------------------------------------------------- 工业压力管道壁厚
def industrial_pipe_wall(params: dict) -> CalcResult:
    reject_unknown(params, {
        "design_pressure_MPa", "outer_diameter_mm", "allowable_stress_MPa",
        "joint_efficiency", "stress_coeff_Y", "corrosion_allowance_mm",
        "nominal_wall_mm", "provided_hydrotest_pressure_MPa",
    })
    P = positive(params, "design_pressure_MPa")
    D0 = positive(params, "outer_diameter_mm")
    sig = positive(params, "allowable_stress_MPa")
    Ej = ranged(params, "joint_efficiency", 0.7, 1.0) if "joint_efficiency" in params else 0.85
    Y = ranged(params, "stress_coeff_Y", 0.0, 1.0) if "stress_coeff_Y" in params else 0.4
    C = non_negative(params, "corrosion_allowance_mm") if "corrosion_allowance_mm" in params else 1.5
    t_nom = positive(params, "nominal_wall_mm")
    Ptest = positive(params, "provided_hydrotest_pressure_MPa")

    # GB 50316/GB/T 20801 筛查式：t=P·D0/(2[σ]Ej+2P·Y)+C；环向应力按扣腐蚀裕量有效壁厚
    # σ=P·Di/(2·(t_nom−C))（Di=D0−2·t_nom）；水压试验压力按 1.5P 下限筛查（正式须按 GB 50316 试验压力公式复核）。
    t_req = P * D0 / (2.0 * sig * Ej + 2.0 * P * Y) + C
    Di = D0 - 2.0 * t_nom
    t_eff = t_nom - C
    if Di <= 0:
        raise EngineeringCalcError("param_out_of_range", "nominal_wall_mm 须小于外径一半", {"param": "nominal_wall_mm"})
    if t_eff <= 0:
        raise EngineeringCalcError("param_out_of_range", "corrosion_allowance_mm 须小于 nominal_wall_mm（有效壁厚须为正）", {"param": "corrosion_allowance_mm"})
    hoop = P * Di / (2.0 * t_eff)
    Ptest_req = 1.5 * P
    checks = [
        check_ge("公称壁厚下限(mm)", t_nom, t_req, "mm"),
        check_le("环向应力(MPa)", hoop, sig * Ej, "MPa"),
        check_ge("水压试验压力(MPa)", Ptest, Ptest_req, "MPa"),
    ]
    return CalcResult(
        "power.industrial_pipe_wall", "power", "工业金属压力管道内压设计壁厚与水压试验校核",
        ["GB 50316", "GB/T 20801"],
        [f"t=P·D0/(2[σ]Ej+2P·Y)+C={P:g}×{D0:g}/(2×{sig:g}×{Ej:g}+2×{P:g}×{Y:g})+{C:g}={t_req:.2f}mm（GB 50316 筛查式），实选 {t_nom:g}mm；"
         f"内径 {Di:.1f}mm、环向应力 {hoop:.1f}MPa≤[σ]Ej={sig * Ej:.1f}MPa；水压试验需 ≥1.5P={Ptest_req:.2f}MPa，实给 {Ptest:g}MPa。"
         "正式须按设计温度许用应力、Y 系数表与试压公式复核。"],
        dict(params),
        {"t_req_mm": t_req, "hoop_stress_MPa": hoop, "hydrotest_required_MPa": Ptest_req, "Di_mm": Di},
        checks,
    )


# ---------------------------------------------------------------- 燃气管道水力
def gas_pipe_hydraulics(params: dict) -> CalcResult:
    reject_unknown(params, {
        "flow_m3_h", "pipe_inner_diameter_mm", "pipe_length_m", "allowable_pressure_drop_kPa",
        "gas_density_kg_m3", "friction_factor", "max_velocity_m_s",
    })
    Q = positive(params, "flow_m3_h")
    d_mm = positive(params, "pipe_inner_diameter_mm")
    L = positive(params, "pipe_length_m")
    dp_allow = positive(params, "allowable_pressure_drop_kPa")
    rho = _opt_positive(params, "gas_density_kg_m3", 0.75)
    lam = ranged(params, "friction_factor", 0.005, 0.1) if "friction_factor" in params else 0.02
    vmax = _opt_positive(params, "max_velocity_m_s", 15.0)

    # GB 50028/GB 55009 低压中压燃气管筛查：v=Q/A，沿程 ΔP=λ(L/d)ρv²/2（局部损失以增大系数并入 λ 口径声明）。
    d = d_mm / 1000.0
    A = math.pi * d * d / 4.0
    v = (Q / 3600.0) / A if A > 0 else 0.0
    dP_kPa = lam * (L / d) * rho * v * v / 2.0 / 1000.0
    checks = [
        check_le("沿程压降(kPa)", dP_kPa, dp_allow, "kPa"),
        check_le("流速(m/s)", v, vmax, "m/s"),
    ]
    return CalcResult(
        "power.gas_pipe_hydraulics", "power", "燃气管道沿程压降与经济流速校核",
        ["GB 50028", "GB 55009"],
        [f"流量 {Q:g}m³/h、内径 {d_mm:g}mm：A={A:.5f}m²、流速 v={v:.2f}m/s；沿程 ΔP=λ(L/d)ρv²/2={dP_kPa:.3f}kPa（λ={lam:g}、ρ={rho:g}kg/m³、L={L:g}m），"
         f"允许压降 {dp_allow:g}kPa、流速上限 {vmax:g}m/s。正式须按可压缩流与附加压力降系数、逐段水力复核。"],
        dict(params),
        {"velocity_m_s": v, "pressure_drop_kPa": dP_kPa, "area_m2": A},
        checks,
    )


# ---------------------------------------------------------------- CFRP/粘钢加固
def rc_strengthening_cfrp(params: dict) -> CalcResult:
    reject_unknown(params, {
        "beam_width_mm", "beam_height_mm", "existing_capacity_kNm",
        "cfrp_area_mm2", "cfrp_strength_MPa", "cfrp_E_MPa",
        "strain_limit", "moment_demand_kNm",
    })
    b = positive(params, "beam_width_mm")
    h = positive(params, "beam_height_mm")
    Mu0 = positive(params, "existing_capacity_kNm")
    Af = positive(params, "cfrp_area_mm2")
    ffd = positive(params, "cfrp_strength_MPa")
    Ef = _opt_positive(params, "cfrp_E_MPa", 230000.0)
    eps_lim = ranged(params, "strain_limit", 0.002, 0.02) if "strain_limit" in params else 0.0075
    M = positive(params, "moment_demand_kNm")

    # GB 50367/GB 55021 筛查：CFRP 受弯增量 ΔMu≈Af·ffd·0.85h（力臂近似至受拉面 0.85h），
    # 设计拉应变 εf=ffd/Ef 须≤限值作剥离控制筛查；原构件承载力 Mu0 由既有验算输入。
    Mu_add = Af * ffd * 0.85 * h / 1e6
    Mu_tot = Mu0 + Mu_add
    eps = ffd / Ef if Ef > 0 else 0.0
    checks = [
        check_ge("加固后受弯承载力(kN·m)", Mu_tot, M, "kN·m"),
        check_le("CFRP设计应变", eps, eps_lim, "-"),
    ]
    return CalcResult(
        "structural.rc_strengthening_cfrp", "structural", "混凝土梁粘贴 CFRP 受弯加固增量与剥离控制",
        ["GB 50367", "GB 55021"],
        [f"梁 {b:g}×{h:g}mm、原承载力 Mu0={Mu0:g}kN·m；CFRP Af={Af:g}mm²、ffd={ffd:g}MPa，"
         f"ΔMu≈Af·ffd·0.85h={Mu_add:.2f}kN·m（GB 50367 筛查力臂口径），Mu={Mu_tot:.2f}kN·m≥需求 {M:g}kN·m；"
         f"εf={ffd:g}/{Ef:g}={eps:.4f}≤{eps_lim:g}（剥离控制筛查）。正式须按受压区高度限值、端部锚固与界面剪应力复核。"],
        dict(params),
        {"Mu_add_kNm": Mu_add, "Mu_total_kNm": Mu_tot, "cfrp_strain": eps},
        checks,
    )


# ---------------------------------------------------------------- 回弹法混凝土强度
def rebound_strength(params: dict) -> CalcResult:
    reject_unknown(params, {
        "rebound_values", "carbonation_depth_mm", "required_strength_MPa",
    })
    vals = params.get("rebound_values")
    if not isinstance(vals, list) or len(vals) != 16:
        raise EngineeringCalcError("missing_param", "rebound_values 须为 16 个测点回弹值列表（JGJ/T 23）", {"param": "rebound_values"})
    clean = []
    for i, v in enumerate(vals):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
            raise EngineeringCalcError("invalid_param", f"rebound_values[{i}] 须为正有限数", {"param": "rebound_values"})
        clean.append(float(v))
    d = non_negative(params, "carbonation_depth_mm") if "carbonation_depth_mm" in params else 0.0
    f_req = positive(params, "required_strength_MPa")

    # JGJ/T 23：16 测点去 3 高 3 低求测区平均回弹值 Rm，再按附录 A 统一测强曲线
    # fcu,cor=0.0345·Rm^1.94·10^(−0.0176·d)（d 为碳化深度 mm）计算测区换算强度；
    # 构件推定强度以测区换算强度为口径与要求强度比较。Rm 适用上限 56.0（正式须按泵送修正与测区判定）。
    svals = sorted(clean)
    mid = svals[3:13]
    Rm = sum(mid) / len(mid)
    f_est = 0.0345 * (Rm ** 1.94) * (10.0 ** (-0.0176 * d))
    checks = [
        check_ge("构件推定强度(MPa)", f_est, f_req, "MPa"),
        check_le("平均回弹值上限", Rm, 56.0, "-"),
    ]
    return CalcResult(
        "inspection.rebound_strength", "inspection", "回弹法检测混凝土抗压强度推定",
        ["JGJ/T 23"],
        [f"16 测点去 3 高 3 低，Rm={Rm:.2f}；碳化深度 {d:g}mm；"
         f"测区换算强度 fcu=0.0345·Rm^1.94·10^(−0.0176d)={f_est:.2f}MPa≥要求 {f_req:g}MPa（JGJ/T 23 附录 A 统一测强曲线）。"
         "正式须按泵送混凝土修正、测区强度换算值与构件评定复核。"],
        dict(params),
        {"Rm": Rm, "f_est_MPa": f_est},
        checks,
    )


# ---------------------------------------------------------------- 室内混响与隔声
def acoustics_reverberation(params: dict) -> CalcResult:
    reject_unknown(params, {
        "room_volume_m3", "total_surface_m2", "avg_absorption_coeff",
        "target_T60_s", "provided_partition_Rw_dB", "required_partition_Rw_dB",
    })
    V = positive(params, "room_volume_m3")
    S = positive(params, "total_surface_m2")
    alpha = ranged(params, "avg_absorption_coeff", 0.01, 1.0)
    T_lim = positive(params, "target_T60_s")
    Rw_prov = non_negative(params, "provided_partition_Rw_dB")
    Rw_req = positive(params, "required_partition_Rw_dB")

    # GB 50118/GB 55016 筛查：Sabine 公式 T60=0.161V/(ᾱ·S)（V m³、S m²）；分户墙/楼板空气声计权
    # 隔声量 Rw 实供值由构造设计输入，与限值比较（限值按 GB 50118 对应建筑类别取用）。
    A_abs = alpha * S
    T60 = 0.161 * V / A_abs if A_abs > 0 else 0.0
    checks = [
        check_le("混响时间 T60(s)", T60, T_lim, "s"),
        check_ge("隔声量 Rw(dB)", Rw_prov, Rw_req, "dB"),
    ]
    return CalcResult(
        "arch.acoustics_reverberation", "architectural", "室内混响时间与分户隔声量校核",
        ["GB 50118", "GB 55016"],
        [f"T60=0.161V/(ᾱS)=0.161×{V:g}/({alpha:g}×{S:g})={T60:.3f}s≤{T_lim:g}s（Sabine 筛查式）；"
         f"隔声量实供 Rw={Rw_prov:g}dB≥限值 {Rw_req:g}dB。正式须按材料吸声系数频谱、构造节点与现场检测复核。"],
        dict(params),
        {"T60_s": T60, "absorption_area_m2": A_abs},
        checks,
    )


__all__ = [
    "sprinkler_hydraulics",
    "extinguisher_config",
    "gas_suppression",
    "seismic_bracing",
    "cleanroom_airflow",
    "industrial_pipe_wall",
    "gas_pipe_hydraulics",
    "rc_strengthening_cfrp",
    "rebound_strength",
    "acoustics_reverberation",
]
