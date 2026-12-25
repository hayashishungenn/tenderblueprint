"""基坑降排水计算（S91-S92 water）：集水明排、截水与抽水/回灌、渗流稳定判别。

公式口径（SI，深度自地面向下为正，逐项在 assumptions 声明适用域）：
- 集水明排：汇水 Q=i·A，排水沟 Manning 均匀流，集水井容积/停泵水位；
- 抽水：大井法（潜水 Dupuit / 承压 Theis 型），k、H、s 或 T、r 由输入给出；
- 渗流稳定：临界水力梯度 icr 由给定的 Gs、e 计算（不硬编系数），
  帷幕绕流与管涌/突涌以梯度比行内判别，复杂三维渗流与沉降无专业输入时阻断。
- 止水帷幕：仅按给定渗透系数与几何做平面径向渗流近似判别，不做施工工艺判定。

所有限值均由输入给出或标注待核；未核、缺项、越界、非收敛均显式
EngineeringCalcError 或 checks 不通过，禁自动判安全。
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
    req_str,
    ratio_or_fail,
)

_GW = 9.81  # kN/m3，重力水容重筛查值


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _layer_list(params, name="aquifer_layers"):
    """分层参数校验：须为非空 list[dict]，每项 thickness_m、permeability_m_d 为正有限数。"""
    layers = params.get(name)
    if not isinstance(layers, list) or not layers:
        raise EngineeringCalcError("missing_param", f"{name} 须为非空数组（每项 thickness_m/permeability_m_d）", {"param": name})
    out = []
    for i, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise EngineeringCalcError("invalid_param", f"{name}[{i}] 必须为对象", {"param": name})
        for f in ("thickness_m", "permeability_m_d"):
            v = lay.get(f)
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise EngineeringCalcError("invalid_param", f"{name}[{i}].{f} 必须为数值", {"param": name})
            if not math.isfinite(float(v)):
                raise EngineeringCalcError("non_finite_param", f"{name}[{i}].{f} 必须为有限数", {"param": name})
            if float(v) <= 0:
                raise EngineeringCalcError("param_not_positive", f"{name}[{i}].{f} 必须为正", {"param": name})
        out.append({"thickness_m": float(lay["thickness_m"]),
                    "permeability_m_d": float(lay["permeability_m_d"])})
    return out


def _opt_limit(params, name, default, *, positive_default=True):
    """可选限值：缺省/None 取默认；给定须为正有限数，禁 NaN/Inf/非正混入。"""
    if name not in params or params[name] is None:
        return float(default)
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _eq_radius(pit_len_m, pit_wid_m):
    """等价圆半径：基坑平面面积等效 r=sqrt(L·W/π)。"""
    return math.sqrt(pit_len_m * pit_wid_m / math.pi)


# ---------------------------------------------------------------- S91-1 集水明排汇水与排水沟
def sump_inflow(params: dict) -> CalcResult:
    reject_unknown(params, {
        "catchment_area_m2", "rainfall_intensity_m_d", "infiltration_m_d",
        "inflow_safety_factor", "channel_bottom_width_m", "channel_side_slope",
        "channel_slope", "channel_roughness", "channel_depth_m",
        "channel_length_m", "max_velocity_m_s", "design_flow_m3_d",
    })
    A = positive(params, "catchment_area_m2")
    i = non_negative(params, "rainfall_intensity_m_d")
    inf = non_negative(params, "infiltration_m_d") if "infiltration_m_d" in params else 0.0
    # 降雨强度与入渗为两类水源：雨天入渗水量不与降雨强度叠加计入同一口径，
    # 故 design_flow 给定时以 design_flow 为准、i/A 仅作汇水面积校核基准。
    k_safety = _opt_positive(params, "inflow_safety_factor", 1.5) if "inflow_safety_factor" in params else 1.0
    b = positive(params, "channel_bottom_width_m")
    z = non_negative(params, "channel_side_slope")
    S = _opt_positive(params, "channel_slope", 0.002) if "channel_slope" in params else 0.002
    n = _opt_positive(params, "channel_roughness", 0.03) if "channel_roughness" in params else 0.03
    if not (0.005 <= n <= 0.2):
        raise EngineeringCalcError("param_out_of_range", "channel_roughness 须在 [0.005,0.2]（Manning n 筛查域）", {"param": "channel_roughness"})
    y = positive(params, "channel_depth_m")
    L = positive(params, "channel_length_m")
    vmax = _opt_positive(params, "max_velocity_m_s", 1.5) if "max_velocity_m_s" in params else 1.5
    design_given = "design_flow_m3_d" in params
    Qd = positive(params, "design_flow_m3_d") if design_given else 0.0
    Q_rain = i * A
    Q_inf = inf * A
    Q_req = Qd if design_given else (Q_rain + Q_inf) * k_safety
    if Q_req <= 0:  # W5：零流量不得默认通过
        raise EngineeringCalcError("missing_param", "降雨与入渗均为零且未给 design_flow_m3_d，须给定设计流量或声明无雨工况来源", {"param": "design_flow_m3_d"})
    # 梯形断面（明渠均匀流，Manning）：A_c=(b+zy)y，P=b+2y·sqrt(1+z^2)，R=A/P
    Ac = (b + z * y) * y
    P = b + 2.0 * y * math.sqrt(1.0 + z * z)
    R = Ac / P
    Qcap = Ac * (R ** (2.0 / 3.0)) * math.sqrt(S) / n  # m3/s
    Qcap_d = Qcap * 86400.0
    V = Qcap / Ac
    checks = [
        check_ge("排水沟过流能力(m3/d)", Qcap_d, Q_req, "m3/d"),
        check_le("沟内流速上限(m/s)", V, vmax, "m/s"),
        check_le("排水沟断面利用率", ratio_or_fail(Q_req, Qcap_d, "排水沟过流能力 Qcap_d"), 0.85, "-"),
    ]
    return CalcResult(
        "safety.pit_water_sump_inflow", "safety", "集水明排汇水量与排水沟过流",
        ["JGJ 120-2012"],
        [f"Q_rain=i·A={i:g}·{A:g}={Q_rain:.3f}m3/d，Q_inf={inf:g}·A={Q_inf:.3f}m3/d；"
         f"设计流量口径={'design_flow 给定' if design_given else '降雨+入渗×安全系数 '+f'{k_safety:g}'}；"
         f"槽断面 b={b:g}m z={z:g} y={y:g}m L={L:g}m，Manning n={n:g} S={S:g}。"
         "入渗率与降雨强度须按地勘/气象资料给定，缺项按 0 计须另行说明。"],
        dict(params),
        {"Q_rain_m3_d": Q_rain, "Q_inf_m3_d": Q_inf, "Q_req_m3_d": Q_req,
         "Qcap_m3_d": Qcap_d, "V_m_s": V, "Ac_m2": Ac, "R_m": R},
        checks,
    )


# ---------------------------------------------------------------- S91-2 集水井容积与停泵水位
def sump_well_volume(params: dict) -> CalcResult:
    reject_unknown(params, {
        "inflow_m3_d", "pump_capacity_m3_h", "pit_depth_m",
        "sump_depth_m", "sump_length_m", "sump_width_m",
        "max_water_depth_m", "pumping_interval_h",
    })
    Q = positive(params, "inflow_m3_d")
    qp = positive(params, "pump_capacity_m3_h")
    Hpit = positive(params, "pit_depth_m")
    hs = positive(params, "sump_depth_m")
    Ls = positive(params, "sump_length_m")
    Ws = positive(params, "sump_width_m")
    hmax = _opt_limit(params, "max_water_depth_m", 0.8 * hs) if params.get("max_water_depth_m") is not None else 0.8 * hs
    if hmax <= 0:
        raise EngineeringCalcError("param_not_positive", "max_water_depth_m 必须为正", {"param": "max_water_depth_m"})
    if hmax > hs + 1e-12:
        raise EngineeringCalcError("param_out_of_range", f"max_water_depth_m={hmax:g} 不得大于 sump_depth_m={hs:g}", {"param": "max_water_depth_m"})
    t_interval = _opt_positive(params, "pumping_interval_h", 1.0) if "pumping_interval_h" in params else 1.0
    q_s = Q / 24.0
    # 泵间歇运行：净抽水量 qp-q_s>0 才可抽干；停泵蓄水至 hmax 的容时
    headroom = qp - q_s
    if headroom <= 0:
        raise EngineeringCalcError("infeasible_pumping", "泵能力不大于入流（qp<=q_s），集水井无法抽干", {"param": "pump_capacity_m3_h"})
    V = Ls * Ws * hs
    Vmax = Ls * Ws * hmax
    t_fill_h = ratio_or_fail(Vmax, q_s, "集水井入流 q_s") if q_s > 0 else None
    t_empty_h = ratio_or_fail(Vmax, headroom, "泵净抽水能力 headroom")
    # 巡检/启停间隔按 1h 筛查（输入 pumping_interval_h 缺省 1h 不硬编；给定大间隔以间隔校核）
    checks = [
        check_ge("集水井可用容积(m3)", Vmax, q_s * t_interval, "m3"),
        check_ge("泵净抽水能力(m3/h)", headroom, 0.3 * q_s, "m3/h"),
        check_le("集水井深度占比", hs / Hpit, 1.0, "-"),
    ]
    extra = {k: v for k, v in params.items()}
    return CalcResult(
        "safety.pit_water_sump_volume", "safety", "集水井容积与停泵水位校核",
        ["JGJ 120-2012"],
        [f"入流 q_s=Q/24={q_s:.3f}m3/h，泵 qp={qp:g}m3/h，净抽水={headroom:.3f}m3/h；"
         f"井体 {Ls:g}×{Ws:g}×{hs:g}m，允许最高水位 hmax={hmax:g}m。"
         "hmax 缺省取 0.8·hs 为筛查口径，正式设计须结合泵吸程与坑底标高复核。"],
        dict(params),
        {"q_s_m3_h": q_s, "V_m3": V, "Vmax_m3": Vmax, "t_fill_h": t_fill_h,
         "t_empty_h": t_empty_h, "headroom_m3_h": headroom},
        checks,
    )


# ---------------------------------------------------------------- S91-3 截水帷幕绕流与渗漏
def cutoff_curtain_seepage(params: dict) -> CalcResult:
    reject_unknown(params, {
        "head_diff_m", "curtain_permeability_m_d", "curtain_thickness_m",
        "curtain_embedment_m", "solids_specific_gravity", "void_ratio",
        "required_K", "allowable_leakage_m3_d_m",
    })
    dh = positive(params, "head_diff_m")
    k_c = positive(params, "curtain_permeability_m_d")
    t = positive(params, "curtain_thickness_m")
    L_emb = positive(params, "curtain_embedment_m")
    Gs = positive(params, "solids_specific_gravity")
    if Gs <= 1.0:
        raise EngineeringCalcError("param_out_of_range", f"solids_specific_gravity={Gs:g} 须大于 1.0（否则 icr/K 非正）", {"param": "solids_specific_gravity"})
    e = positive(params, "void_ratio")
    _kreq_in = _opt_limit(params, "required_K", 1.5) if "required_K" in params else 1.5
    Kreq = max(_kreq_in, 1.5)  # 下限 1.5 把关：输入 0.1 不得放水（adf W1）
    q_allow = positive(params, "allowable_leakage_m3_d_m")  # 必填（adf W4：缺项抛 missing_param）
    # 绕流路径近似：水力梯度 i=Δh/(2·L_emb+t)，临界梯度 icr=(Gs-1)/(1+e)
    i_grad = dh / (2.0 * L_emb + t)
    icr = (Gs - 1.0) / (1.0 + e)
    K = ratio_or_fail(icr, i_grad, "帷幕绕流水力梯度 i_grad")
    # legacy 穿帷幕短路径口径：q=k_c·(Δh/t)，量纲 m/d（结果键保留兼容，另列达西口径）
    q_leak = k_c * (dh / t)
    # 达西单位延米：宽 1m、过水面积 t×1，i=Δh/t -> q=k_c·(Δh/t)·t=k_c·Δh (m3/d·m)
    q_leak_darcy = k_c * dh
    checks = [
        check_ge("帷幕底端绕流抗管涌安全系数", K, Kreq, "-"),
        check_ge("帷幕嵌入深度(m)", L_emb, 0.5, "m"),
        check_le("单位延米渗漏(达西口径 m3/d·m)", q_leak_darcy, q_allow, "m3/d·m"),
    ]
    return CalcResult(
        "safety.pit_water_curtain_seepage", "safety", "止水帷幕绕流梯度与渗漏判别",
        ["JGJ 120-2012"],
        [f"Δh={dh:g}m，帷幕 k_c={k_c:g}m/d t={t:g}m 嵌深 L={L_emb:g}m，"
         f"绕流梯度 i=Δh/(2L+t)={i_grad:.4f}，临界梯度 icr=(Gs-1)/(1+e)={icr:.4f}（Gs={Gs:g} e={e:g}）。"
         "平面径向渗漏近似仅作穿帷幕短路径筛查；三轴搅拌/旋喷搭接质量、"
         "帷幕底端三维绕流与缺陷须以探查/数值模型复核，缺项阻断正式结论。"],
        dict(params),
        {"i_grad": i_grad, "icr": icr, "K_piping": K, "q_leak_m3_d_m": q_leak,
         "q_leak_darcy_m3_d_m": q_leak_darcy, "q_leak_legacy_note": "legacy q=k·Δh/t 量纲 m/d，仅兼容保留"},
        checks,
    )


# ---------------------------------------------------------------- S91-4 大井法涌水量与井数（潜水/承压）
def large_well_yield(params: dict) -> CalcResult:
    reject_unknown(params, {
        "aquifer_type", "permeability_m_d", "saturated_thickness_m",
        "confined_thickness_m", "drawdown_m", "influence_radius_m",
        "pit_length_m", "pit_width_m", "single_well_capacity_m3_d",
        "aquifer_layers", "yield_safety_factor", "max_wells",
    })
    atype = req_str(params, "aquifer_type")
    if atype not in ("unconfined", "confined"):
        raise EngineeringCalcError("param_out_of_range", "aquifer_type 须为 unconfined 或 confined", {"param": "aquifer_type"})
    L = positive(params, "pit_length_m")
    W = positive(params, "pit_width_m")
    r = _eq_radius(L, W)
    s = positive(params, "drawdown_m")
    R_in = _opt_limit(params, "influence_radius_m", 0.0) if "influence_radius_m" in params else 0.0
    qw = _opt_limit(params, "single_well_capacity_m3_d", 0.0) if "single_well_capacity_m3_d" in params else 0.0
    layers = None
    if "aquifer_layers" in params:
        layers = _layer_list(params)
        # 加权等效 k（厚度加权）与总厚
        btot = sum(ly["thickness_m"] for ly in layers)
        k_eq = sum(ly["thickness_m"] * ly["permeability_m_d"] for ly in layers) / btot if btot > 0 else 0.0
    else:
        k_eq = positive(params, "permeability_m_d") if "permeability_m_d" in params else 0.0
        btot = 0.0
    if atype == "unconfined":
        m = _opt_limit(params, "saturated_thickness_m", 0.0) if params.get("saturated_thickness_m") is not None else (btot if layers else 0.0)
        if m <= 0:
            raise EngineeringCalcError("missing_param", "潜水含水层须给 saturated_thickness_m 或 aquifer_layers", {"param": "saturated_thickness_m"})
        if s >= m:
            raise EngineeringCalcError("param_out_of_range", "潜水降深 s 须小于饱和厚度 m（Dupuit 完整井域）", {"param": "drawdown_m"})
        if layers is None and k_eq <= 0:
            raise EngineeringCalcError("missing_param", "须给 permeability_m_d 或 aquifer_layers", {"param": "permeability_m_d"})
        H = m
        if R_in > 0:
            R = R_in
        else:
            # Sichardt 经验影响半径：R=3000·s·sqrt(k(m/d)/86400)，上限由输入决定，不硬编封顶
            R = 3000.0 * s * math.sqrt(k_eq / 86400.0) if k_eq > 0 else 0.0
            if R <= r:
                raise EngineeringCalcError("infeasible_radius", "Sichardt 影响半径不大于基坑等价半径，大井法不适用", {"param": "influence_radius_m"})
        den = math.log(R / r) if R > r else 0.0
        if den <= 0:
            raise EngineeringCalcError("param_out_of_range", "影响半径 R 须大于等价半径 r", {"param": "influence_radius_m"})
        try:
            Q = math.pi * k_eq * (H * H - (H - s) ** 2) / den
        except (OverflowError, ZeroDivisionError) as exc:
            raise EngineeringCalcError("non_finite_result", "潜水大井法 Q 计算溢出/除零", {"param": "influence_radius_m"}) from exc
        if not math.isfinite(Q) or Q <= 0:
            raise EngineeringCalcError("non_finite_result", f"潜水大井法 Q={Q} 非正/非有限（fail-closed）", {"param": "influence_radius_m"})
        T_eq = k_eq * (H - s / 2.0)
    else:
        Mc = _opt_limit(params, "confined_thickness_m", 0.0) if params.get("confined_thickness_m") is not None else (btot if layers else 0.0)
        if Mc <= 0:
            raise EngineeringCalcError("missing_param", "承压含水层须给 confined_thickness_m 或 aquifer_layers", {"param": "confined_thickness_m"})
        if layers is None and k_eq <= 0:
            raise EngineeringCalcError("missing_param", "须给 permeability_m_d 或 aquifer_layers", {"param": "permeability_m_d"})
        # 承压转无压：降深触及含水层顶时 Theis 稳定流式失效，显式阻断（任务书验收要点）
        if s >= Mc:
            raise EngineeringCalcError("applicability_blocked", "承压降深 s 触及含水层厚度，承压完整井模型不适用（承压转无压须专项）", {"param": "drawdown_m"})
        T_eq = k_eq * Mc
        if R_in > 0:
            R = R_in
        else:
            R = 3000.0 * s * math.sqrt(k_eq / 86400.0) if k_eq > 0 else 0.0
            if R <= r:
                raise EngineeringCalcError("infeasible_radius", "Sichardt 影响半径不大于基坑等价半径，大井法不适用", {"param": "influence_radius_m"})
        den = math.log(R / r) if R > r else 0.0
        if den <= 0:
            raise EngineeringCalcError("param_out_of_range", "影响半径 R 须大于等价半径 r", {"param": "influence_radius_m"})
        try:
            Q = 2.0 * math.pi * T_eq * s / den
        except (OverflowError, ZeroDivisionError) as exc:
            raise EngineeringCalcError("non_finite_result", "承压大井法 Q 计算溢出/除零", {"param": "influence_radius_m"}) from exc
        if not math.isfinite(Q) or Q <= 0:
            raise EngineeringCalcError("non_finite_result", f"承压大井法 Q={Q} 非正/非有限（fail-closed）", {"param": "influence_radius_m"})
    # 涌水量安全储备（复核员 G 基准 1.15 口径）：yield_safety_factor 给定时设计流量
    # Qd=Q*yf，井数由 Qd/qw 决定；缺省 yf=1.0 并在 assumptions 声明不含储备。
    yf = _opt_limit(params, "yield_safety_factor", 1.0) if "yield_safety_factor" in params else 1.0
    if not (math.isfinite(float(yf)) and yf >= 1.0):
        raise EngineeringCalcError("param_out_of_range", f"yield_safety_factor={yf:g} 须 ≥1.0（<1 会降低设计流量）", {"param": "yield_safety_factor"})
    Qd = Q * yf
    if not math.isfinite(Qd) or Qd <= 0:
        raise EngineeringCalcError("non_finite_result", f"设计涌水量 Qd={Qd} 非正/非有限（fail-closed）", {"param": "yield_safety_factor"})
    max_wells = _opt_limit(params, "max_wells", 60.0) if "max_wells" in params else 60.0
    if not math.isfinite(float(max_wells)) or max_wells <= 0:
        raise EngineeringCalcError("param_out_of_range", "max_wells 须为正有限数", {"param": "max_wells"})
    if qw <= 0:
        raise EngineeringCalcError("missing_param", "须给 single_well_capacity_m3_d（单井能力）", {"param": "single_well_capacity_m3_d"})
    try:
        n_wells = math.ceil(Qd / qw)
    except (OverflowError, ValueError) as exc:
        raise EngineeringCalcError("non_finite_result", f"井数计算溢出 Qd={Qd} qw={qw}", {"param": "single_well_capacity_m3_d"}) from exc
    checks = [
        check_ge("影响半径/等价半径比", R / r, 1.5, "-"),
        check_le("所需降深/含水厚度比", s / (m if atype == "unconfined" else Mc), 0.9, "-"),
        check_le("所需井数上限(口)", float(n_wells), max_wells, "口"),
    ]
    return CalcResult(
        "safety.pit_water_large_well_yield", "safety", "大井法涌水量与井数估算",
        ["JGJ 120-2012"],
        [f"唯一口径：等价圆半径 r=sqrt(L·W/π) 与 ln(R/r)，禁用 0.29(L+W) 与 ln((R+r)/r) 混用；含水层类型={atype}，r={r:.3f}m（L={L:g} W={W:g}），影响半径 R={R:.3f}m"
         f"（{'Sichardt 经验式' if R_in <= 0 else '给定'}），k_eq={k_eq:g}m/d，s={s:g}m。"
         f"设计流量 Qd=Q×{yf:g}={Qd:.3f}m3/d（{'给定储备' if 'yield_safety_factor' in params else '缺省不含储备，正式设计须按规范给定'}），井数上限 {max_wells:g} 口。"
         "Dupuit/Theis 大井近似不含部分穿透、边界与群井干扰，正式设计须抽水试验反演 T、S 后复核。"],
        dict(params),
        {"r_m": r, "R_m": R, "Q_m3_d": Q, "Qd_m3_d": Qd, "T_eq_m2_d": T_eq, "n_wells": n_wells, "k_eq_m_d": k_eq},
        checks,
    )


# ---------------------------------------------------------------- S91-5 井点降水降深与干扰井距
def _well_count_layout(perim_m, spacing_given, smax, qw, Q):
    """井数双控布局：n_req=max(n_spacing, n_capacity) 且实际间距按 n_req 复算。

    actual_spacing=U/n_req 恒 <= smax，故间距校核用独立口径：给定 spacing_m 时
    以 spacing_m<=smax 判定、井数由 U/spacing_m 下界决定；未给 spacing_m 时
    以周长/井数复算值与 smax 比对并声明该项为布局复算（非独立筛查）。
    """
    n_by_spacing = 0
    n_by_cap = math.ceil(Q / qw) if qw > 0 else 0
    if spacing_given > 0:
        n_by_spacing = math.ceil(perim_m / spacing_given)
    n_req = max(n_by_spacing, n_by_cap)
    actual_spacing = perim_m / n_req if n_req > 0 else 0.0
    return n_by_spacing, n_by_cap, n_req, actual_spacing


def wellpoint_drawdown(params: dict) -> CalcResult:
    reject_unknown(params, {
        "permeability_m_d", "aquifer_thickness_m", "required_drawdown_m",
        "pit_length_m", "pit_width_m", "single_well_capacity_m3_d",
        "spacing_m", "max_spacing_m", "water_depth_m", "excavation_depth_m",
        "pump_flow_m3_h", "pump_head_m", "required_head_m",
        "pipe_diameter_m", "pipe_length_m", "friction_factor", "minor_loss_coeff",
        "static_head_m", "boundary_type",
    })
    k = positive(params, "permeability_m_d")
    m = positive(params, "aquifer_thickness_m")
    s_req = positive(params, "required_drawdown_m")
    L = positive(params, "pit_length_m")
    W = positive(params, "pit_width_m")
    qw = _opt_limit(params, "single_well_capacity_m3_d", 0.0) if "single_well_capacity_m3_d" in params else 0.0
    spacing = _opt_limit(params, "spacing_m", 0.0) if "spacing_m" in params else 0.0
    smax = _opt_limit(params, "max_spacing_m", 30.0) if "max_spacing_m" in params else 30.0
    r = _eq_radius(L, W)
    if s_req >= m:
        raise EngineeringCalcError("param_out_of_range", "所需降深须小于含水层厚度（潜水井点域）", {"param": "required_drawdown_m"})
    # 经验影响半径与大井涌水量（同 large_well_yield 口径，单口径复算）
    R = 3000.0 * s_req * math.sqrt(k / 86400.0)
    if R <= r:
        raise EngineeringCalcError("infeasible_radius", "影响半径不大于等价半径，井点大井近似失效", {"param": "required_drawdown_m"})
    den = math.log(R / r)
    Q = math.pi * k * (m * m - (m - s_req) ** 2) / den
    # 沿基坑周长布置井点：周长 U=2(L+W)。给定 spacing_m 时井数由 U/spacing 下界决定；
    # 未给时按 smax 反推最小井数，双控取大（间距项为布局复算，不冒充独立筛查）。
    perim = 2.0 * (L + W)
    n_by_cap0 = math.ceil(Q / qw) if qw > 0 else 0
    if spacing > 0:
        n_by_spacing, n_by_cap, n_req, actual_spacing = _well_count_layout(perim, spacing, smax, qw, Q)
    else:
        n_by_spacing = math.ceil(perim / smax) if smax > 0 else 0
        n_by_cap = n_by_cap0
        n_req = max(n_by_spacing, n_by_cap)
        actual_spacing = perim / n_req if n_req > 0 else 0.0
    gw = positive(params, "water_depth_m") if "water_depth_m" in params else 0.0
    Hexc = positive(params, "excavation_depth_m") if "excavation_depth_m" in params else 0.0
    checks = []
    if spacing > 0:
        checks.append(check_le("井点间距给定值(m)", spacing, smax, "m"))
    else:
        # 布局复算项：声明非独立筛查，另以井数上限作独立失败支
        checks.append(check_le("布局复算间距(m)", actual_spacing, smax, "m"))
    checks.append(check_le("所需井数上限(口)", float(n_req), 60.0, "口"))
    checks.append(check_le("降深/含水厚度比", s_req / m, 0.9, "-"))
    if qw <= 0:  # W4：缺项抛错
        raise EngineeringCalcError("missing_param", "须给 single_well_capacity_m3_d", {"param": "single_well_capacity_m3_d"})
    checks.append(check_ge("井点总抽水能力(m3/d)", n_req * qw, Q, "m3/d"))
    if gw > 0 and Hexc > 0:
        s_need = Hexc - gw + 0.5
        checks.append(check_ge("井点可提供降深(m)", s_req, s_need, "m"))
    # 泵选型双向校核（任务书：扬程与流量不得恒真）：泵流量须覆盖单井分摊流量、
    # 泵扬程须覆盖所需扬程；任一未给则对应项显式不通过。
    # 管路水头损失按复核员 F 基准独立计算：hf=(f·L/D + K)·v²/(2g)，v=Q/A（单井分摊流量口径）。
    pump_q = positive(params, "pump_flow_m3_h")  # W4：必填，缺项抛 missing_param 并列明
    pump_head = positive(params, "pump_head_m")
    head_req = positive(params, "required_head_m")
    q_per_well = Q / n_req if n_req > 0 else 0.0
    checks.append(check_ge("泵流量覆盖单井分摊流量(m3/h)", pump_q, q_per_well / 24.0, "m3/h"))
    checks.append(check_ge("泵扬程覆盖所需扬程(m)", pump_head, head_req, "m"))
    # 沿程+局部损失管路扬程校核：五项管路参数必填，独立计算并双向比对
    pipe_keys = ("pipe_diameter_m", "pipe_length_m", "friction_factor", "minor_loss_coeff", "static_head_m")
    _missing_pipe = [k for k in pipe_keys if k not in params]
    if _missing_pipe:
        raise EngineeringCalcError("missing_param", f"管路扬程参数缺项: {_missing_pipe}，须补齐后复算", {"param": _missing_pipe[0]})
    Dp = positive(params, "pipe_diameter_m")
    Lp = positive(params, "pipe_length_m")
    fp = non_negative(params, "friction_factor")
    Kp2 = non_negative(params, "minor_loss_coeff")
    Hs = non_negative(params, "static_head_m")
    Ap = math.pi * Dp * Dp / 4.0
    v_pipe = (q_per_well / 86400.0) / Ap if Ap > 0 else 0.0
    hf = (fp * Lp / Dp + Kp2) * v_pipe * v_pipe / (2.0 * 9.81) if Dp > 0 else 0.0
    H_req_pipe = Hs + hf
    checks.append(check_ge("管路所需扬程(m)", pump_head, H_req_pipe, "m"))
    checks.append(check_le("管路流速(m/s)", v_pipe, 3.0, "m/s"))
    btype = req_str(params, "boundary_type") if "boundary_type" in params else "infinite"
    if btype not in ("infinite", "constant_head", "constant_flow"):
        raise EngineeringCalcError("param_out_of_range", "boundary_type 须为 infinite/constant_head/constant_flow", {"param": "boundary_type"})
    if btype != "infinite":  # W2：非无限边界须进公式或显式阻断，不得静默套用无限域
        raise EngineeringCalcError("applicability_blocked", f"boundary_type={btype} 边界修正不在大井筛查式适用域，须专项渗流分析", {"param": "boundary_type"})
    return CalcResult(
        "safety.pit_water_wellpoint_spacing", "safety", "井点降水井距与井数校核",
        ["JGJ 120-2012"],
        [f"唯一口径：等价圆半径 r=sqrt(L·W/π) 与 ln(R/r)；k={k:g}m/d m={m:g}m s_req={s_req:g}m，R={R:.3f}m r={r:.3f}m，大井 Q={Q:.3f}m3/d；"
         f"周长 U=2(L+W)={perim:.3f}m，按 smax={smax:g}m 与单井能力双控取井数 n={n_req}（n_spacing={n_by_spacing} n_capacity={n_by_cap}，间距<=smax 为布局复算）；"
         f"管路 D={params.get('pipe_diameter_m')}m L={params.get('pipe_length_m')}m f={params.get('friction_factor')} K={params.get('minor_loss_coeff')} 静扬程={params.get('static_head_m')}m，沿程+局部损失按单井分摊流量独立计算（正式选型总管另行校核）。"
         "轻型井点真空度、井径与滤管长度须按设备与地勘复核，群井干扰以试抽水校准。"],
        dict(params),
        {"Q_m3_d": Q, "R_m": R, "r_m": r, "perimeter_m": perim,
         "n_by_spacing": n_by_spacing, "n_by_capacity": n_by_cap, "n_wells": n_req,
         "actual_spacing_m": actual_spacing},
        checks,
    )


# ---------------------------------------------------------------- S92-1 承压水减压降深与井数
def confined_depressurization(params: dict) -> CalcResult:
    reject_unknown(params, {
        "confined_head_m", "aquifer_thickness_m", "permeability_m_d",
        "pit_length_m", "pit_width_m", "single_well_capacity_m3_d",
        "required_drawdown_m", "aquifer_layers", "influence_radius_m",
        "yield_safety_factor", "max_wells",
    })
    Hw = positive(params, "confined_head_m")
    L = positive(params, "pit_length_m")
    W = positive(params, "pit_width_m")
    r = _eq_radius(L, W)
    layers = None
    btot = 0.0
    k_eq = 0.0
    Mc = 0.0
    if "aquifer_layers" in params:
        layers = _layer_list(params)
        btot = sum(ly["thickness_m"] for ly in layers)
        k_eq = sum(ly["thickness_m"] * ly["permeability_m_d"] for ly in layers) / btot if btot > 0 else 0.0
        Mc = btot
    else:
        Mc = positive(params, "aquifer_thickness_m") if "aquifer_thickness_m" in params else 0.0
        k_eq = positive(params, "permeability_m_d") if "permeability_m_d" in params else 0.0
        if Mc <= 0 or k_eq <= 0:
            raise EngineeringCalcError("missing_param", "承压减压须给 aquifer_thickness_m 与 permeability_m_d（或 aquifer_layers）", {"param": "aquifer_thickness_m"})
    s_req = positive(params, "required_drawdown_m")  # W6：必填，禁止缺省 Hw 全减压隐含默认
    R_in = _opt_limit(params, "influence_radius_m", 0.0) if "influence_radius_m" in params else 0.0
    qw = _opt_limit(params, "single_well_capacity_m3_d", 0.0) if "single_well_capacity_m3_d" in params else 0.0
    R = R_in if R_in > 0 else 3000.0 * s_req * math.sqrt(k_eq / 86400.0)
    if R <= r:
        raise EngineeringCalcError("infeasible_radius", "影响半径不大于等价半径，承压大井近似失效", {"param": "influence_radius_m"})
    T_eq = k_eq * Mc
    # 承压水头降至坑底下安全水头：涌水量 Theis 稳定流近似；与 large_well 同步 Qd+max_wells 双向校核（R1/W6）
    Q = 2.0 * math.pi * T_eq * s_req / math.log(R / r)
    if qw <= 0:
        raise EngineeringCalcError("missing_param", "须给 single_well_capacity_m3_d", {"param": "single_well_capacity_m3_d"})
    yf = _opt_limit(params, "yield_safety_factor", 1.0) if "yield_safety_factor" in params else 1.0
    Qd = Q * yf
    max_wells_in = params.get("max_wells")
    max_wells = float(max_wells_in) if isinstance(max_wells_in, (int, float)) and not isinstance(max_wells_in, bool) else 60.0
    if not math.isfinite(max_wells) or max_wells <= 0:
        raise EngineeringCalcError("param_not_positive", "max_wells 须为正有限数", {"param": "max_wells"})
    n_wells = math.ceil(Qd / qw)
    if s_req >= Mc:
        raise EngineeringCalcError("applicability_blocked", "减压降深触及含水层厚度，承压模型不适用", {"param": "required_drawdown_m"})
    checks = [
        check_le("减压降深/含水厚度比", s_req / Mc, 1.0, "-"),
        check_le("所需井数上限(口)", float(n_wells), max_wells, "口"),
    ]
    return CalcResult(
        "safety.pit_water_confined_depressurization", "safety", "承压水减压降深与井数估算",
        ["JGJ 120-2012"],
        [f"唯一口径：等价圆半径 r=sqrt(L·W/π) 与 ln(R/r)；Hw={Hw:g}m s_req={s_req:g}m（必填给定），"
         f"T={k_eq:g}×{Mc:g}={T_eq:.3f}m2/d，R={R:.3f}m r={r:.3f}m Q={Q:.3f}m3/d Qd={Qd:.3f}m3/d，井数上限 {max_wells:g} 口（缺省 60 为待核筛查口径）。"
         "承压水头与隔水层厚度须由地勘分层剖面给定；减压后突涌复核见 pit_water_heave_staged。"],
        dict(params),
        {"T_eq_m2_d": T_eq, "Q_m3_d": Q, "Qd_m3_d": Qd, "R_m": R, "r_m": r, "s_req_m": s_req, "n_wells": n_wells},
        checks,
    )


# ---------------------------------------------------------------- S92-2 分阶段抗突涌与渐进减压
def heave_staged(params: dict) -> CalcResult:
    reject_unknown(params, {
        "soil_layers", "confined_head_m", "required_safety",
        "stages", "unit_weight_water_kN_m3", "water_table_depth_m",
        "aquifer_top_depth_m", "confined_head_height_m",
    })
    layers = params.get("soil_layers")
    if not isinstance(layers, list) or not layers:
        raise EngineeringCalcError("missing_param", "soil_layers 须为非空数组", {"param": "soil_layers"})
    total_thick = 0.0
    sigma = 0.0
    for i, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise EngineeringCalcError("invalid_param", f"soil_layers[{i}] 必须为对象", {"param": "soil_layers"})
        for f in ("thickness_m", "unit_weight_kN_m3"):
            v = lay.get(f)
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise EngineeringCalcError("invalid_param", f"soil_layers[{i}].{f} 必须为数值", {"param": "soil_layers"})
            if not math.isfinite(float(v)) or float(v) <= 0:
                raise EngineeringCalcError("param_not_positive", f"soil_layers[{i}].{f} 必须为正有限数", {"param": "soil_layers"})
        total_thick += float(lay["thickness_m"])
        sigma += float(lay["thickness_m"]) * float(lay["unit_weight_kN_m3"])
    # 承压水头口径统一在含水层顶为基准面（复核员 C）：优先用 water_table_depth_m +
    # aquifer_top_depth_m 推得水柱高，或 confined_head_height_m 直接给定；confined_head_m
    # 仅作兼容并声明为含水层顶以上水柱高，禁与坑底深度叠加（旧 Hw+dw 口径不继承）。
    if "confined_head_height_m" in params:
        Hw = positive(params, "confined_head_height_m")
    elif "water_table_depth_m" in params and "aquifer_top_depth_m" in params:
        wt = positive(params, "water_table_depth_m")
        atop = positive(params, "aquifer_top_depth_m")
        Hw = atop - wt
        if Hw <= 0:
            raise EngineeringCalcError("param_out_of_range", "水位深度须浅于含水层顶（承压水柱高为正）", {"param": "water_table_depth_m"})
    else:
        Hw = positive(params, "confined_head_m")
    _kreq_in = _opt_positive(params, "required_safety", 1.10) if "required_safety" in params else 1.10
    Kreq = max(_kreq_in, 1.10)  # 下限 1.10 把关：输入 1.0 不得放水（adf W1）
    g_w = _opt_positive(params, "unit_weight_water_kN_m3", _GW) if "unit_weight_water_kN_m3" in params else _GW
    stages = params.get("stages")
    if not isinstance(stages, list) or not stages:
        raise EngineeringCalcError("missing_param", "stages 须为非空数组（每项 remaining_cover_m 必填）", {"param": "stages"})
    Pw = g_w * Hw
    Hw_allow = sigma / (g_w * Kreq) if Kreq > 0 else 0.0
    checks = []
    stage_rows = []
    for i, st in enumerate(stages):
        if not isinstance(st, dict) or "remaining_cover_m" not in st:
            raise EngineeringCalcError("missing_param", f"stages[{i}] 须含 remaining_cover_m", {"param": "stages"})
        t = st["remaining_cover_m"]
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(float(t)) or float(t) < 0:
            raise EngineeringCalcError("param_not_positive", f"stages[{i}].remaining_cover_m 须为非负有限数", {"param": "stages"})
        if float(t) > total_thick + 1e-9:
            raise EngineeringCalcError("param_out_of_range", f"stages[{i}].remaining_cover_m 不得大于隔水层总厚 {total_thick:g}m", {"param": "stages"})
        s_i = float(t) * (sigma / sum(float(l["thickness_m"]) for l in layers)) if layers else 0.0
        # 阶段自重按剩余土柱等效：σ_i = γ̄·t_i（γ̄ 为各层厚度加权平均重度）
        K_i = ratio_or_fail(s_i, Pw, "承压水压力 Pw")
        checks.append(check_ge(f"阶段{i+1}抗突涌安全系数", K_i, Kreq, "-"))
        stage_rows.append({"remaining_cover_m": float(t), "sigma_kPa": s_i, "K": K_i})
    K_final = ratio_or_fail(sigma, Pw, "承压水压力 Pw")
    s_red = max(0.0, Hw - Hw_allow)
    checks.append(check_ge("终态抗突涌安全系数", K_final, Kreq, "-"))
    return CalcResult(
        "safety.pit_water_heave_staged", "safety", "分阶段抗突涌与渐进减压校核",
        ["JGJ 120-2012"],
        [f"隔水层 Σγh={sigma:.3f}kPa，承压顶托 γw·Hw={Pw:.3f}kPa（Hw={Hw:g}m γw={g_w:g}），"
         f"Kreq={Kreq:g}，允许水头 Hw_allow={Hw_allow:.3f}m，所需减压降深下限={s_red:.3f}m。"
         "各阶段剩余土柱按加权平均重度等效，正式设计须逐层精确积分与分区分段开挖工况复核。"],
        dict(params),
        {"sigma_kPa": sigma, "Pw_kPa": Pw, "Hw_allow_m": Hw_allow,
         "required_reduction_m": s_red, "K_final": K_final,
         "stages": stage_rows},
        checks,
    )


# ---------------------------------------------------------------- S92-3 降水沉降估算（分层线弹性）
def dewatering_settlement(params: dict) -> CalcResult:
    reject_unknown(params, {
        "soil_layers", "drawdown_m", "allowable_settlement_mm",
    })
    layers = params.get("soil_layers")
    if not isinstance(layers, list) or not layers:
        raise EngineeringCalcError("missing_param", "soil_layers 须为非空数组", {"param": "soil_layers"})
    s = positive(params, "drawdown_m")
    allow = positive(params, "allowable_settlement_mm")  # W4：必填，缺项抛 missing_param
    gamma_w = _GW
    rows = []
    total = 0.0
    for i, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise EngineeringCalcError("invalid_param", f"soil_layers[{i}] 必须为对象", {"param": "soil_layers"})
        for f in ("thickness_m", "elastic_modulus_kPa", "below_water_table"):
            if f not in lay:
                raise EngineeringCalcError("missing_param", f"soil_layers[{i}] 缺 {f}", {"param": "soil_layers"})
        th = lay["thickness_m"]; E = lay["elastic_modulus_kPa"]
        for nm, vv in (("thickness_m", th), ("elastic_modulus_kPa", E)):
            if isinstance(vv, bool) or not isinstance(vv, (int, float)) or not math.isfinite(float(vv)) or float(vv) <= 0:
                raise EngineeringCalcError("param_not_positive", f"soil_layers[{i}].{nm} 必须为正有限数", {"param": "soil_layers"})
        bw = lay["below_water_table"]
        delta = gamma_w * s if bw is True else 0.0
        # bool 须精确：below_water_table 非布尔值拒绝（禁 1/0 混入）
        if not isinstance(bw, bool):
            raise EngineeringCalcError("invalid_param", f"soil_layers[{i}].below_water_table 须为布尔", {"param": "soil_layers"})
        ds = delta * float(th) / float(E) * 1000.0  # mm
        rows.append({"thickness_m": float(th), "E_kPa": float(E),
                     "below_water_table": bw, "delta_sigma_kPa": delta, "settlement_mm": ds})
        total += ds
    checks = [
        check_ge("总沉降量(mm)", total, 0.0, "mm"),
        check_le("总沉降与允许值比", total / allow, 1.0, "-"),
    ]
    return CalcResult(
        "safety.pit_water_dewatering_settlement", "safety", "降水引起的地层沉降估算",
        ["JGJ 120-2012"],
        [f"降深 s={s:g}m，水下层有效应力增量 Δσ'=γw·s={gamma_w*s:.3f}kPa（γw={gamma_w:g}筛查值），"
         "分层线弹性 S=ΣΔσ'·h_i/E_i。E 与水下/水上分层须由地勘/试验给定；"
         "非线性固结、三维渗流与邻近建筑影响须数值模型复核，缺 E 时阻断。"],
        dict(params),
        {"total_settlement_mm": total, "layers": rows, "total_delta_sigma_kPa": gamma_w * s},
        checks,
    )


# ---------------------------------------------------------------- S92-4 回灌水位恢复
def recharge_recovery(params: dict) -> CalcResult:
    reject_unknown(params, {
        "recharge_rate_m3_d", "transmissivity_m2_d", "storage_coeff",
        "distance_to_pit_m", "dewatering_drawdown_m", "recharge_radius_m",
    })
    Qr = positive(params, "recharge_rate_m3_d")
    T = positive(params, "transmissivity_m2_d")
    S = ranged(params, "storage_coeff", 1e-6, 0.35)
    d = positive(params, "distance_to_pit_m")
    s0 = positive(params, "dewatering_drawdown_m")
    Rr = positive(params, "recharge_radius_m")  # W6：必填，禁止缺省 150m 隐含默认
    if Rr <= d:
        raise EngineeringCalcError("param_out_of_range", "recharge_radius_m 须大于距基坑距离（回灌影响域须覆盖坑边）", {"param": "recharge_radius_m"})
    # 稳定流径向近似：回灌点水位抬升 dh = Qr/(2πT)·ln(Rr/d)
    dh = Qr / (2.0 * math.pi * T) * math.log(Rr / d)
    u = d * d * S / (4.0 * T * 1.0)  # u=d^2·S/(4T·t)，t=1d 筛查时刻
    checks = [
        check_ge("回灌水位抬升(m)", dh, 0.1 * s0, "m"),
        check_le("回灌影响参数 u(t=1d)", u, 1.0, "-"),
        check_le("回灌抬升/原降深比", ratio_or_fail(dh, s0, "原降深 s0"), 1.5, "-"),
    ]
    return CalcResult(
        "safety.pit_water_recharge_recovery", "safety", "回灌水位恢复估算",
        ["JGJ 120-2012"],
        [f"Qr={Qr:g}m3/d T={T:g}m2/d S={S:g}，回灌点距坑 d={d:g}m 影响半径 Rr={Rr:g}m，"
         f"稳定径向抬升 dh={dh:.4f}m（原降深 s0={s0:g}m）。"
         "S 须由抽水试验/地勘反演给定；回灌井堵塞与水源水质不在本式，运行期以观测水位校准。"],
        dict(params),
        {"dh_m": dh, "u_t1d": u, "Rr_m": Rr},
        checks,
    )


# ---------------------------------------------------------------- S92-5 Theis 瞬态单井降深
def theis_drawdown(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pumping_rate_m3_d", "transmissivity_m2_d", "storage_coeff",
        "distance_m", "elapsed_time_d", "target_drawdown_m", "min_drawdown_m",
    })
    Q = positive(params, "pumping_rate_m3_d")
    T = positive(params, "transmissivity_m2_d")
    S = ranged(params, "storage_coeff", 1e-6, 0.35)
    r = positive(params, "distance_m")
    t = positive(params, "elapsed_time_d")
    starget = positive(params, "target_drawdown_m")  # W4：必填，缺项抛 missing_param
    u = r * r * S / (4.0 * T * t)
    if u > 2.0:
        raise EngineeringCalcError("param_out_of_range", "Well 函数近似失效域 u>2，须减小 r 或增大 t/T", {"param": "storage_coeff"})
    # Cooper-Jacob 近似（u<0.05 时精确；u 较大以级数补正，本式取对数近似并声明域）
    if u < 0.05:
        W = -0.5772156649 - math.log(u)
    else:
        # 一般 u 的 W(u) 级数：W= -γ - ln u + u - u^2/4 + u^3/18...
        W = -0.5772156649 - math.log(u) + u - u * u / 4.0 + u ** 3 / 18.0
    s = Q / (4.0 * math.pi * T) * W
    if s <= 0:
        raise EngineeringCalcError("param_out_of_range", "Theis 降深非正，参数组合不合理", {"param": "pumping_rate_m3_d"})
    checks = [
        check_ge("抽水降深达标(m)", s, starget, "m"),
    ]
    min_drawdown = None
    if "min_drawdown_m" in params and params["min_drawdown_m"] is not None:
        min_drawdown = positive(params, "min_drawdown_m")
        checks.append(check_ge("最小降深要求(m)", s, min_drawdown, "m"))
    return CalcResult(
        "safety.pit_water_theis_drawdown", "safety", "Theis 瞬态单井降深估算",
        ["JGJ 120-2012"],
        [f"Q={Q:g} Q/T 计算，T={T:g} S={S:g} r={r:g}m t={t:g}d，u={u:.2e}，W(u)={W:.4f}，s={s:.4f}m。"
         "承压完整井无限含水层 Theis 解；潜水需 Neuman 解、部分穿透与边界须另行修正，缺试验 T/S 时阻断正式结论。"],
        dict(params),
        {"u": u, "W_u": W, "s_m": s},
        checks,
    )


# ---------------------------------------------------------------- S92-6 管涌/流土临界梯度比
def piping_critical_gradient(params: dict) -> CalcResult:
    reject_unknown(params, {
        "hydraulic_gradient", "solids_specific_gravity", "void_ratio",
        "required_K", "soil_type",
    })
    i_grad = positive(params, "hydraulic_gradient")
    Gs = positive(params, "solids_specific_gravity")
    if Gs <= 1.0:
        raise EngineeringCalcError("param_out_of_range", f"solids_specific_gravity={Gs:g} 须大于 1.0（否则 icr/K 非正）", {"param": "solids_specific_gravity"})
    e = positive(params, "void_ratio")
    _kreq_in = _opt_positive(params, "required_K", 1.5) if "required_K" in params else 1.5
    Kreq = max(_kreq_in, 1.5)  # 下限 1.5 把关：输入 0.1 不得放水（adf W1）
    stype = req_str(params, "soil_type") if "soil_type" in params else "generic"
    icr = (Gs - 1.0) / (1.0 + e)
    K = ratio_or_fail(icr, i_grad, "帷幕绕流水力梯度 i_grad")
    checks = [
        check_ge("管涌安全系数 icr/i", K, Kreq, "-"),
    ]
    return CalcResult(
        "safety.pit_water_piping_gradient", "safety", "管涌与流土临界梯度判别",
        ["JGJ 120-2012"],
        [f"i={i_grad:g} Gs={Gs:g} e={e:g}，icr=(Gs-1)/(1+e)={icr:.4f}，K=icr/i={K:.4f}（Kreq={Kreq:g}），土类={stype}。"
         "Terzaghi 临界梯度为均质筛查式；级配、层状与接触冲刷须专项渗流-管涌耦合分析，缺级配资料时仅作梯度比判别。"],
        dict(params),
        {"icr": icr, "K_piping": K, "i_grad": i_grad},
        checks,
    )


PIT_CALCS = [
    ("safety.pit_water_sump_inflow", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "集水明排汇水与排水沟过流", ["catchment_area_m2", "rainfall_intensity_m_d", "channel_bottom_width_m", "channel_side_slope", "channel_depth_m", "channel_length_m"], sump_inflow),
    ("safety.pit_water_sump_volume", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "集水井容积与停泵水位", ["inflow_m3_d", "pump_capacity_m3_h", "pit_depth_m", "sump_depth_m", "sump_length_m", "sump_width_m"], sump_well_volume),
    ("safety.pit_water_curtain_seepage", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "止水帷幕绕流与渗漏", ["head_diff_m", "curtain_permeability_m_d", "curtain_thickness_m", "curtain_embedment_m", "solids_specific_gravity", "void_ratio", "allowable_leakage_m3_d_m"], cutoff_curtain_seepage),
    ("safety.pit_water_large_well_yield", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "大井法涌水量与井数", ["aquifer_type", "permeability_m_d", "pit_length_m", "pit_width_m", "drawdown_m", "single_well_capacity_m3_d"], large_well_yield),
    ("safety.pit_water_wellpoint_spacing", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "井点井距与井数校核", ["permeability_m_d", "aquifer_thickness_m", "required_drawdown_m", "pit_length_m", "pit_width_m", "single_well_capacity_m3_d", "pump_flow_m3_h", "pump_head_m", "required_head_m", "pipe_diameter_m", "pipe_length_m", "friction_factor", "minor_loss_coeff", "static_head_m"], wellpoint_drawdown),
    ("safety.pit_water_confined_depressurization", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "承压水减压降深与井数", ["confined_head_m", "aquifer_thickness_m", "permeability_m_d", "pit_length_m", "pit_width_m", "required_drawdown_m", "single_well_capacity_m3_d"], confined_depressurization),
    ("safety.pit_water_heave_staged", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "分阶段抗突涌与渐进减压", ["soil_layers", "stages"], heave_staged),
    ("safety.pit_water_dewatering_settlement", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "降水沉降估算", ["soil_layers", "drawdown_m", "allowable_settlement_mm"], dewatering_settlement),
    ("safety.pit_water_recharge_recovery", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "回灌水位恢复估算", ["recharge_rate_m3_d", "transmissivity_m2_d", "storage_coeff", "distance_to_pit_m", "dewatering_drawdown_m", "recharge_radius_m"], recharge_recovery),
    ("safety.pit_water_theis_drawdown", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "Theis 瞬态单井降深", ["pumping_rate_m3_d", "transmissivity_m2_d", "storage_coeff", "distance_m", "elapsed_time_d", "target_drawdown_m"], theis_drawdown),
    ("safety.pit_water_piping_gradient", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "管涌临界梯度判别", ["hydraulic_gradient", "solids_specific_gravity", "void_ratio"], piping_critical_gradient),
]

__all__ = ["PIT_CALCS", "sump_inflow", "sump_well_volume", "cutoff_curtain_seepage",
           "large_well_yield", "wellpoint_drawdown", "confined_depressurization",
           "heave_staged", "dewatering_settlement", "recharge_recovery",
           "theis_drawdown", "piping_critical_gradient"]
