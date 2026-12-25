"""S89–S90 基坑地层侧压力、边坡整体稳定与土钉锚杆接口（独立实现）。

口径：深度自地表向下为正；分层有序、自地表起算；水位深度为地表以下水位
埋深（m），水下重度 γ' = γsat − γw 由入参给出或按 γw=9.81 折算；静水压与
土压力分开列示；限值与安全系数由入参给出，不硬编；条文号未核标待核。
本模块为筛查/比选级计算，不构成正式设计或安全签认。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .base import (
    CalcResult,
    CheckItem,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    opt_str,
    positive,
    ranged,
    reject_unknown,
    req_finite,
    req_int,
    req_str,
    ratio_or_fail,
)
from .safety_standard import review_fields

GAMMA_W = 9.81


# ------------------------------------------------------------------ 公共工具
def _finite(v, name, ctx=""):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EngineeringCalcError("invalid_param", f"{ctx}{name} 必须为数值，实际为 {type(v).__name__}", {"param": name})
    fv = float(v)
    if not math.isfinite(fv):
        raise EngineeringCalcError("non_finite_param", f"{ctx}{name} 必须为有限数", {"param": name})
    return fv


def _get(params, name):
    if name not in params:
        raise EngineeringCalcError("missing_param", f"缺少必填参数: {name}", {"param": name})
    return _finite(params[name], name)


def _get_pos(params, name):
    v = _get(params, name)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正数，实际 {v}", {"param": name})
    return v


def _get_nonneg(params, name):
    v = _get(params, name)
    if v < 0:
        raise EngineeringCalcError("param_negative", f"参数 {name} 不得为负，实际 {v}", {"param": name})
    return v


def _get_opt_pos(params, name, default):
    if name not in params or params[name] is None:
        return float(default)
    v = _finite(params[name], name)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正数，实际 {v}", {"param": name})
    return v


def _get_capped_req(params, name, floor):
    """防放水封底（与 pit_support 同口径）：有效限值 = max(输入, 筛查下限 floor)，
    输入更小值不得降低下限；下限为筛查默认非条文值，须在假设声明。"""
    v = _get_opt_pos(params, name, floor)
    return max(v, float(floor))


def _get_opt_nonneg(params, name, default=0.0):
    if name not in params or params[name] is None:
        return float(default)
    v = _finite(params[name], name)
    if v < 0:
        raise EngineeringCalcError("param_negative", f"参数 {name} 不得为负，实际 {v}", {"param": name})
    return v


def _ka(phi_deg):
    return math.tan(math.radians(45.0 - phi_deg / 2.0)) ** 2


def _kp(phi_deg):
    ka = _ka(phi_deg)
    return ratio_or_fail(1.0, ka, "被动土压系数 Kp（Ka）")


@dataclass
class _Layer:
    idx: int
    top_m: float
    bot_m: float
    thick_m: float
    gamma_kN_m3: float          # 天然重度
    gamma_submerged_kN_m3: float  # 水下（饱和）重度，用户给则用之，否则 γsat−γw
    cohesion_kPa: float
    friction_deg: float


def _layer_field(item, *names):
    """层字段统一口径：首选 unit_weight_kN_m3 / saturated_unit_weight_kN_m3；
    gamma_kN_m3 / gamma_sat_kN_m3 仅作兼容别名（手册声明映射，不得同给二义）。"""
    present = [n for n in names if n in item]
    if len(present) > 1:
        raise EngineeringCalcError("invalid_param", f"层字段同给互为别名的多个键 {present}，量纲二义须只给其一", {"param": names[0]})
    if not present:
        return None
    return item[present[0]], present[0]


def _parse_layers(raw, ctx="layers"):
    """有序层表：每层 thickness_m>0，累计层界自 0 单调递增（深度向下正）。

    字段统一（S86 契约）：unit_weight_kN_m3（天然）、saturated_unit_weight_kN_m3（饱和）；
    gamma_kN_m3/gamma_sat_kN_m3 为兼容别名（映射见 docs/engineering/pit/ground.md），同给拒绝。
    """
    if not isinstance(raw, list) or not raw:
        raise EngineeringCalcError("invalid_param", f"{ctx} 必须为非空数组", {"param": ctx})
    layers = []
    top = 0.0
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise EngineeringCalcError("invalid_param", f"{ctx}[{i}] 必须为对象", {"param": ctx})
        c = f"{ctx}[{i}]."
        thick = _finite(item.get("thickness_m"), "thickness_m", c)
        if thick <= 0:
            raise EngineeringCalcError("param_not_positive", f"{c}thickness_m 必须为正，实际 {thick}", {"param": "thickness_m"})
        _gv = _layer_field(item, "unit_weight_kN_m3", "gamma_kN_m3")
        if _gv is None:
            raise EngineeringCalcError("missing_param", f"{c}缺 unit_weight_kN_m3（或别名 gamma_kN_m3）", {"param": "unit_weight_kN_m3"})
        gamma, _gname = _finite(_gv[0], _gv[1], c), _gv[1]
        if gamma <= 0:
            raise EngineeringCalcError("param_not_positive", f"{c}{_gname} 必须为正，实际 {gamma}", {"param": _gname})
        phi = _finite(item.get("friction_deg"), "friction_deg", c)
        if not (0.0 <= phi <= 60.0):
            raise EngineeringCalcError("param_out_of_range", f"{c}friction_deg={phi} 超出 [0,60]", {"param": "friction_deg"})
        coh = _finite(item.get("cohesion_kPa"), "cohesion_kPa", c)
        if coh < 0:
            raise EngineeringCalcError("param_negative", f"{c}cohesion_kPa 不得为负，实际 {coh}", {"param": "cohesion_kPa"})
        # 饱和重度统一字段 saturated_unit_weight_kN_m3（别名 gamma_sat_kN_m3），或直接给水下重度 gamma_submerged_kN_m3
        _sv = _layer_field(item, "saturated_unit_weight_kN_m3", "gamma_sat_kN_m3")
        if _sv is not None:
            gs, _sname = _finite(_sv[0], _sv[1], c), _sv[1]
            if "gamma_submerged_kN_m3" in item:
                raise EngineeringCalcError("param_conflict", f"{c}饱和重度与水下重度重复给出", {"param": _sname})
            if gs <= GAMMA_W:
                raise EngineeringCalcError("param_not_positive", f"{c}{_sname} 须大于水重度", {"param": _sname})
            gamma_sub = gs - GAMMA_W
        elif "gamma_submerged_kN_m3" in item:
            gamma_sub = _finite(item.get("gamma_submerged_kN_m3"), "gamma_submerged_kN_m3", c)
            if gamma_sub <= 0:
                raise EngineeringCalcError("param_not_positive", f"{c}gamma_submerged_kN_m3 必须为正", {"param": "gamma_submerged_kN_m3"})
        else:
            # 未给饱和重度：以天然重度作饱和重度近似声明（缺项口径，非静默）
            gamma_sub = gamma - GAMMA_W
            if gamma_sub <= 0:
                raise EngineeringCalcError(
                    "param_out_of_range",
                    f"{c} 未给 saturated_unit_weight_kN_m3 且天然重度 {gamma} 不大于 γw，水下重度非正；须补饱和重度或水下重度",
                    {"param": "saturated_unit_weight_kN_m3"})
        bot = top + thick
        layers.append(_Layer(i, top, bot, thick, gamma, gamma_sub, coh, phi))
        top = bot
    return layers


def _layer_at(layers, z):
    for lay in layers:
        if z <= lay.bot_m + 1e-12:
            return lay
    return layers[-1]


def _sigma_v(z, water_depth_m, layers, surcharge_kPa):
    """竖向总应力 σv(z)：地表超载 + 水上段 γ、水下段 γsat（=γsub+γw）。"""
    sv = float(surcharge_kPa)
    wd = float(water_depth_m)
    for lay in layers:
        lo = lay.top_m
        hi = min(lay.bot_m, z)
        if hi <= lo:
            continue
        seg_top = lo
        # 水上部分
        w_hi = min(hi, wd)
        if w_hi > seg_top:
            sv += lay.gamma_kN_m3 * (w_hi - seg_top)
            seg_top = w_hi
        # 水下部分（饱和重度）
        if hi > seg_top:
            sv += (lay.gamma_submerged_kN_m3 + GAMMA_W) * (hi - seg_top)
    return sv


def _sigma_vprime_and_pw(z, water_depth_m, layers, surcharge_kPa):
    """有效应力 σv' 与静水压 pw 分开：σv' = σv − γw·过水深（分算口径）。"""
    pw = GAMMA_W * max(0.0, z - water_depth_m)
    return _sigma_v(z, water_depth_m, layers, surcharge_kPa) - pw, pw


def _profile(params, water_name="water_depth_m"):
    """分层压力剖面共用：解析层表、水位深度、超载与口径。"""
    mode = opt_str(params, "water_soil_mode", "split")
    if mode not in ("split", "combined"):
        raise EngineeringCalcError("param_out_of_range", "water_soil_mode 须为 split（分算）或 combined（合算）", {"param": "water_soil_mode"})
    water_depth = _get_nonneg(params, "water_depth_m") if "water_depth_m" in params else 0.0
    q = _get_opt_nonneg(params, "surcharge_kPa", 0.0)
    raw = params.get("layers")
    if raw is None:
        raise EngineeringCalcError("missing_param", "缺少必填参数: layers", {"param": "layers"})
    layers = _parse_layers(raw)
    total = layers[-1].bot_m
    return layers, total, water_depth, q, mode


def _check_water_against_bed(params, total_depth, name="water_depth_m"):
    """水位埋深不得超过层表总厚（超界阻断，不外推）。"""
    wd = params.get(name)
    if wd is None:
        return None
    wv = _finite(wd, name)
    if wv < 0:
        raise EngineeringCalcError("param_negative", f"参数 {name} 不得为负，实际 {wv}", {"param": name})
    if wv > total_depth + 1e-9:
        raise EngineeringCalcError(
            "param_out_of_range",
            f"{name}({wv}) 超过层表总厚({total_depth})，超出适用域，须补深层参数",
            {"param": name})
    return wv


def _pressure_raw(z, layers, water_depth_m, q, mode, layer_idx=None):
    """未截零的水平土压力 pa_raw（kPa）与静水压 pw；负值区为拉裂区，积分时截零。

    layer_idx 给定时强制以该层 Ka/c 计算（界面两侧点位对比用）。
    """
    lay = layers[layer_idx] if layer_idx is not None else _layer_at(layers, z)
    ka = _ka(lay.friction_deg)
    sq = math.sqrt(ka)
    if mode == "combined":
        sv = _sigma_v(z, water_depth_m, layers, q)
        return sv * ka - 2.0 * lay.cohesion_kPa * sq, 0.0, lay
    svp, pw = _sigma_vprime_and_pw(z, water_depth_m, layers, q)
    return svp * ka - 2.0 * lay.cohesion_kPa * sq, pw, lay


def _pressure_at(z, layers, water_depth_m, q, mode):
    """深度 z 处水平土压力 pa（截零后，kPa）与静水压 pw（kPa），逐层取 Ka/c。"""
    pa, pw, lay = _pressure_raw(z, layers, water_depth_m, q, mode)
    return max(pa, 0.0), pw, lay


def _tension_crack_depths(layers, water_depth, q, mode):
    """每层拉裂深度 za_i（自地表向下、该层内 pa_raw=0 的深度），无拉裂返回 None。

    黏性土 pa_raw 线性段：段内 σv'(z) 关于 z 线性（层内 γ' 常数），解 Ka·σv'−2c√Ka=0。
    za 上负压积分截零并在假设中明示（不得全高积分假象）。
    """
    out = []
    for lay in layers:
        ka = _ka(lay.friction_deg)
        sq = math.sqrt(ka)
        # 段顶 σ'（该层顶深处，以上层累积）
        # σv'(z) = σv'(top) + γ'_eff·(z−top)，γ'_eff：水上 γ、水下 γsub
        # 以层顶与层底两点解线性根
        def raw_at(z):
            pa, _pw, _l = _pressure_raw(z, layers, water_depth, q, mode, lay.idx)
            return pa
        a, b = lay.top_m, lay.bot_m
        ra, rb = raw_at(a), raw_at(b)
        if ra >= 0:
            out.append(None)
        elif rb <= 0:
            out.append(b)  # 整层拉裂
        else:
            # 线性插值求根（段内严格线性时精确）
            zc = a + (b - a) * (0.0 - ra) / (rb - ra)
            out.append(zc)
    return out


def _profile_points(layers, water_depth, q, mode, z1, z2):
    """剖面分段点：区段端点 + 层界 + 水位 + 拉裂深度（段内 pa 非负线性，梯形精确）。"""
    pts = {z1, z2}
    for lay in layers:
        for b in (lay.top_m, lay.bot_m):
            if z1 < b < z2:
                pts.add(b)
    if z1 < water_depth < z2:
        pts.add(water_depth)
    for zc in _tension_crack_depths(layers, water_depth, q, mode):
        if zc is not None and z1 < zc < z2:
            pts.add(zc)
    return sorted(pts)


def _seg_integral(layers, water_depth, q, mode, z1, z2, kind):
    """[z1,z2] 压力合力积分（负压截零）：kind='earth' 土压力，'water' 静水压。

    分段点取层界、水位线与拉裂深度；每段 pa 已截零，梯形精确于线性段。
    界面点取下层 Ka/c（层界以上一侧用上层、以下用下层由子段端点处理：
    子段端点值在相邻段内以该段所在层计算——见 _pressure_at 的层定位，
    界面 z 恰在层界时 _layer_at 取上层，子段梯形两端分别取各自段层值）。
    """
    xs = _profile_points(layers, water_depth, q, mode, z1, z2)
    total = 0.0
    for a, b in zip(xs[:-1], xs[1:]):
        if b - a <= 0:
            continue

        def val(z):
            pa, pw, _l = _pressure_at(z, layers, water_depth, q, mode)
            return pa if kind == "earth" else pw

        # 段端点层值：a 取 a 所在段层（a 为层界时取下段层），b 取 b 之前段层。
        # _layer_at 在层界取上层，故对左端点以微偏移定位下层
        def val_at(z, side):
            zz = z + (1e-9 if side == "right" else -1e-9)
            pa, pw, _l = _pressure_at(max(min(zz, z2), z1), layers, water_depth, q, mode)
            return pa if kind == "earth" else pw

        va = val_at(a, "right")
        vb = val_at(b, "left")
        total += (va + vb) * 0.5 * (b - a)
    return total


def _first_moment(layers, water_depth, q, mode, z1, z2, kind):
    """合力对 z2（坑底/段底）的一阶矩 ∫p(z)(z2−z)dz（负压截零，段内梯形精确矩）。

    线性段 p(z)=pa+(vb−va)·(z−a)/(b−a) 在段内对 (z2−z) 积分解析式：
    ∫p(z)(z2−z)dz = (b−a)·[va·(z2−(a+2(b−a)/3)/1)…]——采用解析梯形矩：
    上底 va、下底 vb、长 h=b−a，距 z2 的第一矩 = h·[(va·(2·d_a+d_b)+vb·(d_a+2·d_b))/6]
    其中 d_a=z2−a、d_b=z2−b（线性压力对底边矩形/三角形分解）。
    """
    xs = _profile_points(layers, water_depth, q, mode, z1, z2)
    mom = 0.0
    for a, b in zip(xs[:-1], xs[1:]):
        if b - a <= 0:
            continue

        def val_at(z, side):
            zz = z + (1e-9 if side == "right" else -1e-9)
            pa, pw, _l = _pressure_at(max(min(zz, z2), z1), layers, water_depth, q, mode)
            return pa if kind == "earth" else pw

        va = val_at(a, "right")
        vb = val_at(b, "left")
        h = b - a
        da = z2 - a
        db = z2 - b
        mom += h * (va * (2.0 * da + db) + vb * (da + 2.0 * db)) / 6.0
    return mom


# ------------------------------------------------------------------ 1 分层侧压力
def layered_pressure(params: dict) -> CalcResult:
    reject_unknown(params, {
        "layers", "water_depth_m", "surcharge_kPa", "water_soil_mode",
        "excavation_depth_m", "expose_levels_m", "allowed_pressure_kPa",
        "required_safety", "case_name",
    })
    layers, total, water_depth, q, mode = _profile(params)
    _check_water_against_bed(params, total)
    hexc = _get_pos(params, "excavation_depth_m") if "excavation_depth_m" in params else total
    if hexc > total + 1e-9:
        raise EngineeringCalcError("param_out_of_range", "excavation_depth_m 超过层表总厚，超出适用域", {"param": "excavation_depth_m"})
    # 工况序列：缺省单工况（坑底深度）；给 expose_levels_m 时逐工况记录
    cases = params.get("expose_levels_m")
    if cases is None:
        case_depths = [hexc]
        case_names = [opt_str(params, "case_name", "坑底工况")]
    else:
        if not isinstance(cases, (list, tuple)) or not cases:
            raise EngineeringCalcError("invalid_param", "expose_levels_m 必须为非空数组", {"param": "expose_levels_m"})
        case_depths = []
        case_names = []
        prev = -1.0
        for i, c in enumerate(cases):
            if not isinstance(c, dict):
                raise EngineeringCalcError("invalid_param", f"expose_levels_m[{i}] 必须为对象", {"param": "expose_levels_m"})
            nm = c.get("name")
            if not isinstance(nm, str) or not nm.strip():
                raise EngineeringCalcError("missing_param", f"expose_levels_m[{i}].name 必须为非空字符串", {"param": "expose_levels_m"})
            dm = c.get("depth_m")
            if dm is None:
                raise EngineeringCalcError("missing_param", f"expose_levels_m[{i}].depth_m 缺失", {"param": "expose_levels_m"})
            dv = _finite(dm, "depth_m", f"expose_levels_m[{i}].")
            if dv <= 0:
                raise EngineeringCalcError("param_not_positive", f"expose_levels_m[{i}].depth_m 必须为正", {"param": "expose_levels_m"})
            if dv > total + 1e-9:
                raise EngineeringCalcError("param_out_of_range", f"expose_levels_m[{i}].depth_m 超过层表总厚", {"param": "expose_levels_m"})
            if dv <= prev:
                raise EngineeringCalcError("param_out_of_range", "expose_levels_m 工况深度须单调递增", {"param": "expose_levels_m"})
            prev = dv
            case_depths.append(dv)
            if nm.strip() in case_names:
                raise EngineeringCalcError("invalid_param", "开挖工况名称重复", {"param": "expose_levels_m"})
            case_names.append(nm.strip())
    results_cases = {}
    checks: list[CheckItem] = []
    control_case = None
    control_total = -1.0
    allowed = params.get("allowed_pressure_kPa")
    zais = _tension_crack_depths(layers, water_depth, q, mode)
    layer_trace = []
    for lay in layers:
        za = zais[lay.idx]
        # 界面两侧点位：层顶（上层底）与层底以下微偏移（本层）
        pa_top_raw, pw_top, _ = _pressure_raw(lay.top_m, layers, water_depth, q, mode, lay.idx)
        pa_bot_raw, pw_bot2, _ = _pressure_raw(lay.bot_m, layers, water_depth, q, mode, lay.idx)
        svp_top, _pw1 = _sigma_vprime_and_pw(lay.top_m, water_depth, layers, q)
        svp_bot, _pw2 = _sigma_vprime_and_pw(lay.bot_m, water_depth, layers, q)
        layer_trace.append({
            "layer": float(lay.idx + 1), "top_m": lay.top_m, "bot_m": lay.bot_m,
            "gamma_kN_m3": lay.gamma_kN_m3, "gamma_sub_kN_m3": lay.gamma_submerged_kN_m3,
            "c_kPa": lay.cohesion_kPa, "phi_deg": lay.friction_deg, "Ka": _ka(lay.friction_deg),
            "sigma_vprime_top_kPa": svp_top, "sigma_vprime_bot_kPa": svp_bot,
            "pa_raw_top_kPa": pa_top_raw, "pa_raw_bot_kPa": pa_bot_raw,
            "pa_top_trunc_kPa": max(pa_top_raw, 0.0), "pa_bot_trunc_kPa": max(pa_bot_raw, 0.0),
            "tension_crack_m": (za if za is not None else -1.0),
        })
    for nm, hd in zip(case_names, case_depths):
        ea_e = _seg_integral(layers, water_depth, q, mode, 0.0, hd, "earth")
        ea_w = _seg_integral(layers, water_depth, q, mode, 0.0, hd, "water")
        pa_bot, pw_bot, _lay = _pressure_at(hd, layers, water_depth, q, mode)
        Ea = ea_e + ea_w
        results_cases[nm] = {
            "depth_m": hd, "Ea_earth_kN_m": ea_e, "Ea_water_kN_m": ea_w,
            "Ea_total_kN_m": Ea, "pa_at_base_kPa": pa_bot, "pw_at_base_kPa": pw_bot,
        }
        if Ea > control_total:
            control_total = Ea
            control_case = nm
        if allowed is not None:
            av = _finite(allowed, "allowed_pressure_kPa")
            if av <= 0:
                raise EngineeringCalcError("param_not_positive", "allowed_pressure_kPa 必须为正", {"param": "allowed_pressure_kPa"})
            checks.append(check_le(f"{nm} 坑底土压力(kPa)", pa_bot + pw_bot, av, "kPa"))
    # required_safety 若给出须为正数校验（无恒真校核项，不以工况计数冒充安全结论）
    kreq = params.get("required_safety")
    if kreq is not None:
        kv = _finite(kreq, "required_safety")
        if kv <= 0:
            raise EngineeringCalcError("param_not_positive", "required_safety 必须为正", {"param": "required_safety"})
    assumptions = [
        f"深度自地表向下正；层表 {len(layers)} 层逐层取值，层界累计至 {total:g}m；水位埋深 {water_depth:g}m，超载 q={q:g}kPa 作用于地表（仅进 σ′ 一次）。",
        "水土口径：" + ("分算（Ka·σv′ 与静水压 γw·h_water 分开列示，不取 σv×Ka+全水压重复计压）" if mode == "split" else "合算（Ka·σv 合算，静水压不单列）") + "；γsat 未给时以天然重度近似声明见层表解析。拉裂深度以上负压截零（见 layer_trace.tension_crack_m），不得全高积分。",
        "朗肯水平土压力筛查口径，黏性土以 2c√Ka 削减；逐层界面两侧点位与 σ′/pa 界面切换见 layer_trace；条文号 JGJ 120-2012 待核，正式设计须分层弹性地基梁复核。",
    ]
    return CalcResult(
        "safety.pit_ground_layered_pressure", "safety", "分层水土侧压力与工况合力",
        ["JGJ 120-2012"],
        assumptions,
        dict(params),
        {"layers_count": float(len(layers)), "total_depth_m": total,
         "water_depth_m": water_depth, "mode": mode,
         "control_case": control_case, "Ea_control_kN_m": control_total,
         "cases": results_cases, "layer_trace": layer_trace},
        checks,
    )


# ------------------------------------------------------------------ 条分公共
@dataclass
class _Slice:
    weight_kN_m: float
    base_len_m: float
    mid_depth_m: float
    top_depth_m: float
    bot_depth_m: float  # 滑面处深度（自地表向下正）
    layer_idx: int
    cos_beta: float
    sin_beta: float
    pore_kPa: float = 0.0


def _slice_weight_and_col(layers, water_depth, x_top_depth, bot_depth, width_m, surcharge, surcharge_on_top_only, is_top_slope):
    """竖条柱重：沿柱高分层积分 γ（水上 γ、水下 γsat）；滑面层取 c/φ。

    柱顶深度 x_top_depth、地表高程差由调用方以深度坐标传入：
    柱顶在地表（深度 0 处为地表）时柱高即 bot_depth；坡面条柱顶浅于地表时以 top_depth 截顶。
    """
    top = x_top_depth
    bot = bot_depth
    if bot <= top:
        return 0.0, None
    w = 0.0
    wd = water_depth
    for lay in layers:
        lo = max(lay.top_m, top)
        hi = min(lay.bot_m, bot)
        if hi <= lo:
            continue
        # 水上/水下分段
        a = lo
        b = min(hi, wd)
        if b > a:
            w += lay.gamma_kN_m3 * (b - a)
            a = b
        if hi > a:
            w += (lay.gamma_submerged_kN_m3 + GAMMA_W) * (hi - a)
    lay_mid = _layer_at(layers, (top + bot) / 2.0)
    return w * width_m, lay_mid


def _slices_from_polyline(pts, layers, water_depth, surcharge, surcharge_pos):
    """折线滑面条分：pts=[(x_m, depth_m),...] 自坡顶至坡脚/坑底，x 自坡顶向坑内为正。

    竖条等宽划分 x 区间；每条柱高自地表坡面线至滑面折线；层界按柱中深度取 c/φ。
    surcharge_pos: 'crest' 超载仅作用于坡顶平台条；'slope' 作用于坡面条；不给则仅坡面条不计、坡顶条计。
    """
    if len(pts) < 2:
        raise EngineeringCalcError("invalid_param", "滑面折线至少 2 个点", {"param": "pts"})
    xs = [p[0] for p in pts]
    ds = [p[1] for p in pts]
    # 折线点须 x 单调递增，深度向下正且非负
    for i in range(1, len(xs)):
        if xs[i] <= xs[i - 1]:
            raise EngineeringCalcError("param_out_of_range", "滑面折线 x 坐标须单调递增", {"param": "pts"})
    for d in ds:
        if d < 0:
            raise EngineeringCalcError("param_out_of_range", "滑面深度不得为负（深度向下正）", {"param": "pts"})
    x0, x1 = xs[0], xs[-1]
    span = x1 - x0
    if span <= 0:
        raise EngineeringCalcError("param_out_of_range", "滑面折线水平跨度须为正", {"param": "pts"})
    # 条数：默认 10 条（与搜索网格的条数口径在假设中声明）
    n = 10
    b = span / n
    slices = []
    for i in range(n):
        xa = x0 + i * b
        xb = xa + b
        xc = (xa + xb) / 2.0
        # 滑面深度（段内线性插值）与坡面地表深度：本模型坡面自 x=0 以坡比下降，
        # 以折线起点深度作坡顶深度基准——坡面地表深度由调用参数以 ground_line 给定，
        # 简化口径：柱顶深度 = 折线端点深度插值不足时以 0 起算（地表平整），
        # 坡面条实际由 slope 参数在生成折线时已把柱顶计入 pts 深度差，见 slope_foldline 假设。
        d_mid = _interp_polyline(pts, xc)
        d_top = 0.0  # 平整地表（坑顶平面）口径；斜坡柱顶修正见 circular 模型
        wgt, lay = _slice_weight_and_col(layers, water_depth, d_top, d_mid, b, surcharge, True, True)
        if lay is None or wgt <= 0:
            continue
        # 段倾角 β：以条中点所在折线段斜率
        seg = _seg_at(pts, xc)
        pa, pb = pts[seg], pts[seg + 1]
        dx = pb[0] - pa[0]
        dd = pb[1] - pa[1]
        seg_len = math.hypot(dx, dd)
        if seg_len <= 0:
            continue
        # β 为滑面与水平夹角（向下滑动方向取正）：条底倾角
        cosb = dx / seg_len
        sinb = -dd / seg_len  # 深度向下正：滑面自左至右加深则 dd>0，底面倾角使分母贡献取正向
        # 超载：坡顶条（前两条近似平台）计 q·b
        q_add = 0.0
        in_crest = (i < 2)
        if surcharge_pos == "crest":
            q_add = surcharge * b if in_crest else 0.0
        elif surcharge_pos == "slope":
            q_add = surcharge * b if not in_crest else 0.0
        elif surcharge_pos == "all":
            q_add = surcharge * b
        wgt += q_add
        # 条底弧长近似：水平宽 / cosβ
        lab = b / cosb if cosb > 1e-9 else b
        pore = GAMMA_W * max(0.0, d_mid - water_depth)
        slices.append(_Slice(wgt, lab, d_mid, d_top, d_mid, lay.idx, cosb, abs(sinb), pore))
    return slices


def _interp_polyline(pts, x):
    for i in range(len(pts) - 1):
        xa, xb = pts[i][0], pts[i + 1][0]
        if xa <= x <= xb:
            if xb == xa:
                return pts[i][1]
            t = (x - xa) / (xb - xa)
            return pts[i][1] + t * (pts[i + 1][1] - pts[i][1])
    return pts[-1][1] if x > pts[-1][0] else pts[0][1]


def _seg_at(pts, x):
    for i in range(len(pts) - 1):
        if pts[i][0] <= x <= pts[i + 1][0]:
            return i
    return len(pts) - 2


def _fs_from_slices(slices, layers, with_inclination=True):
    num = 0.0
    den = 0.0
    for s in slices:
        lay = layers[s.layer_idx]
        tp = math.tan(math.radians(lay.friction_deg))
        # 条底法向压力近似 W·cosβ（瑞典条分口径，相邻条忽略条间力）
        n_eff = s.weight_kN_m * s.cos_beta - s.pore_kPa * s.base_len_m
        if n_eff < 0:
            n_eff = 0.0
        num += lay.cohesion_kPa * s.base_len_m + n_eff * tp
        den += s.weight_kN_m * s.sin_beta
    if den <= 0:
        raise EngineeringCalcError("non_finite_result", "条分分母非正（无下滑力），无法给出安全系数")
    return num / den, num, den


# ------------------------------------------------------------------ 2 平面楔体
def slope_planar(params: dict) -> CalcResult:
    if "method" in params:
        from .slope_profile import calculate
        return calculate(params, "planar")
    reject_unknown(params, {
        "layers", "water_depth_m", "surcharge_kPa", "water_soil_mode",
        "slope_height_m", "slope_ratio_hv", "slip_angle_deg", "required_safety",
        "groundwater_factor", "pore_pressure_ratio", "slip_layer_index",
    })
    layers, total, water_depth, q, mode = _profile(params)
    _check_water_against_bed(params, total)
    H = _get_pos(params, "slope_height_m")
    if H > total + 1e-9:
        raise EngineeringCalcError("param_out_of_range", "slope_height_m 超过层表总厚", {"param": "slope_height_m"})
    ratio = _get_pos(params, "slope_ratio_hv")
    kreq = _get_capped_req(params, "required_safety", 1.25)
    # 孔隙水压力比 ru 独立入参；与既有 gwf 同乘折减口径明确二分：
    # 给 ru 或有水位时走孔压口径（u 由 ru·γ·z 或 γw·过水深给出，与 c/φ 无折减）；
    # 仅 gwf 且无水位无 ru 时走折减口径并声明（非条文口径，两口径不得静默混用）。
    ru = None
    if "pore_pressure_ratio" in params and params["pore_pressure_ratio"] is not None:
        ru = _finite(params["pore_pressure_ratio"], "pore_pressure_ratio")
        if not (0.0 <= ru <= 1.0):
            raise EngineeringCalcError("param_out_of_range", "pore_pressure_ratio 须在 [0,1]", {"param": "pore_pressure_ratio"})
    gwf_given = "groundwater_factor" in params and params["groundwater_factor"] is not None
    gwf = _get_opt_pos(params, "groundwater_factor", 1.0) if gwf_given else 1.0
    slip_idx = None
    if params.get("slip_layer_index") is not None:
        raw_idx = params["slip_layer_index"]
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, (int, float)):
            raise EngineeringCalcError("invalid_param", "slip_layer_index 必须为整数", {"param": "slip_layer_index"})
        if not math.isfinite(float(raw_idx)) or int(float(raw_idx)) != float(raw_idx):
            raise EngineeringCalcError("invalid_param", "slip_layer_index 必须为整数", {"param": "slip_layer_index"})
        slip_idx = int(float(raw_idx))
        if not (0 <= slip_idx < len(layers)):
            raise EngineeringCalcError("param_out_of_range", "slip_layer_index 超出层表范围", {"param": "slip_layer_index"})

    def wedge_fs(delta_deg):
        dr = math.radians(delta_deg)
        if dr <= 0 or dr >= math.radians(89.0):
            return float("inf"), None
        L = H / math.sin(dr)
        n = 80
        W = 0.0
        U = 0.0
        q_add = q * H * ratio
        for i in range(n):
            s = (i + 0.5) * L / n
            z = s * math.sin(dr)
            lay = layers[slip_idx] if slip_idx is not None else _layer_at(layers, min(z, total - 1e-9))
            gw = lay.gamma_kN_m3 if z <= water_depth else (lay.gamma_submerged_kN_m3 + GAMMA_W)
            W += gw * z * math.cos(dr) * (L / n)
            if ru is not None:
                u = ru * gw * z
            else:
                u = GAMMA_W * max(0.0, z - water_depth)
            U += u * (L / n)
        W += q_add
        lay_s = layers[slip_idx] if slip_idx is not None else _layer_at(layers, min(H / 2.0, total - 1e-9))
        c_eff = lay_s.cohesion_kPa
        phi_s = lay_s.friction_deg
        if ru is None and gwf_given and water_depth <= 0:
            c_eff = c_eff * gwf
            phi_s = math.degrees(math.atan(math.tan(math.radians(phi_s)) * gwf))
            U = 0.0
        N_eff = W * math.cos(dr) - U
        if N_eff < 0:
            N_eff = 0.0
        num = c_eff * L + N_eff * math.tan(math.radians(phi_s))
        den = W * math.sin(dr)
        fs = num / den if den > 0 else float("inf")
        return fs, (W, U, L)

    angles = []
    given = params.get("slip_angle_deg")
    if given is not None:
        gv = _finite(given, "slip_angle_deg")
        if not (0.0 < gv < 89.0):
            raise EngineeringCalcError("param_out_of_range", "slip_angle_deg 须在 (0,89)", {"param": "slip_angle_deg"})
        angles = [gv]
    else:
        # 搜索下界 25°：小于 25° 时楔体退化为浅层无限边坡，应另以条分校核（域外口径声明）。
        a = 25.0
        while a <= 80.0 + 1e-9:
            angles.append(round(a, 6))
            a += 1.0
    best = None
    best_ang = None
    best_info = None
    for ang in angles:
        fs, info = wedge_fs(ang)
        if best is None or fs < best:
            best = fs
            best_ang = ang
            best_info = info
    if best is None or not math.isfinite(best):
        raise EngineeringCalcError("non_convergent", "平面楔体搜索未得到有限安全系数")
    checks = [check_ge("最小安全系数", best, kreq, "-")]
    Wb, Ub, Lb = best_info if best_info else (0.0, 0.0, 0.0)
    if ru is not None:
        pore_note = (f"孔压口径：u=ru·γ(z)·z（z 为滑面点竖深，γ 取该点层重度）；"
                     f"滑面孔压合力 U=∫u ds 沿滑面竖条（80 条）积分，法向有效力 N′=W·cosδ−U；"
                     f"与无限边坡 ru 口径（u=ru·γz·cos²β 等）定义不同，有限楔体 given 角与无限边坡基准不得混用，ru={ru:g}")
    elif gwf_given and water_depth <= 0:
        pore_note = f"折减口径（无水位/无孔压比，gwf={gwf:g} 同步折减 c 与 tanφ，非条文口径）"
    else:
        pore_note = f"孔压口径：u=γw·max(0,z−WT)，WT={water_depth:g}m"
    assumptions = [
        f"平面滑面楔体极限平衡筛查，坡高 {H:g}m、高宽比(H:V)=1:{ratio:g}（水平投影 {H * ratio:g}m）；滑面角搜索域 "
        + (f"给定 {best_ang:g}°" if given is not None else "25°–80° 步长 1° 取最小 Fs；小于 25° 的浅层无限边坡口径须另以条分校核") +
        f"；楔体逐层竖条积分取重，滑面层 {'指定层 ' + str(slip_idx + 1) if slip_idx is not None else '中点层'}取 c/φ；坡顶超载 q·H·ratio 作用于楔体顶口径。",
        pore_note + "；水平条间力忽略，滑面通过坡脚。正式设计须分层条分复核，条文号待核。",
    ]
    return CalcResult(
        "safety.pit_ground_slope_planar", "safety", "土方边坡平面滑动楔体验算",
        ["JGJ 120-2012", "GB 50330-2013"],
        assumptions,
        dict(params),
        {"Fs": best, "critical_angle_deg": float(best_ang), "Kreq": kreq,
         "W_kN_m": Wb, "U_kN_m": Ub, "slip_len_m": Lb,
         "search_domain": ("given" if given is not None else "25-80deg")},
        checks,
        ["P1-005-S02：平面滑面工况与地下水折减门控未经专业复核（gwf 干坡静默忽略/全水下反转），保留原公式并未验证阻断。"],
    )


# ------------------------------------------------------------------ 3 折线条分
def slope_foldline(params: dict) -> CalcResult:
    if "method" in params:
        from .slope_profile import calculate
        return calculate(params, "foldline")
    reject_unknown(params, {
        "layers", "water_depth_m", "surcharge_kPa", "water_soil_mode",
        "slip_polyline", "required_safety", "surcharge_position",
    })
    layers, total, water_depth, q, mode = _profile(params)
    _check_water_against_bed(params, total)
    kreq = _get_capped_req(params, "required_safety", 1.25)
    raw = params.get("slip_polyline")
    if raw is None:
        raise EngineeringCalcError("missing_param", "缺少必填参数: slip_polyline", {"param": "slip_polyline"})
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        raise EngineeringCalcError("invalid_param", "slip_polyline 必须为至少 2 点数组", {"param": "slip_polyline"})
    pts = []
    for i, p in enumerate(raw):
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise EngineeringCalcError("invalid_param", f"slip_polyline[{i}] 须为 [x_m, depth_m] 二元组", {"param": "slip_polyline"})
        xv = _finite(p[0], "x_m", f"slip_polyline[{i}].")
        dv = _finite(p[1], "depth_m", f"slip_polyline[{i}].")
        pts.append((xv, dv))
    # x 单调、深度在层表范围内
    for i in range(1, len(pts)):
        if pts[i][0] <= pts[i - 1][0]:
            raise EngineeringCalcError("param_out_of_range", "slip_polyline x 须单调递增", {"param": "slip_polyline"})
    for _x, d in pts:
        if d < 0 or d > total + 1e-9:
            raise EngineeringCalcError("param_out_of_range", f"滑面深度 {d} 超出层表范围 [0,{total}]", {"param": "slip_polyline"})
    spos = opt_str(params, "surcharge_position", "crest")
    if spos not in ("crest", "slope", "all", "none"):
        raise EngineeringCalcError("param_out_of_range", "surcharge_position 须为 crest/slope/all/none", {"param": "surcharge_position"})
    slices = _slices_from_polyline(pts, layers, water_depth, q, spos)
    if not slices:
        raise EngineeringCalcError("non_convergent", "折线条分未生成有效土条")
    Fs, num, den = _fs_from_slices(slices, layers)
    if not math.isfinite(Fs):
        raise EngineeringCalcError("non_finite_result", "折线条分安全系数非有限")
    checks = [check_ge("最小安全系数", Fs, kreq, "-")]
    return CalcResult(
        "safety.pit_ground_slope_foldline", "safety", "折线滑动条分验算",
        ["JGJ 120-2012", "GB 50330-2013"],
        [f"任意折线滑面瑞典条分筛查（10 等宽竖条、条间力忽略），层界交点逐层取 c/φ；超载 {q:g}kPa 位置口径 {spos}（坡顶平台/坡面条之差见反例）；"
         "柱高自地表向下积分分层重度，水下饱和重度；条文号待核，正式设计须 Bishop/Janbu 复核。"],
        dict(params),
        {"Fs": Fs, "slice_count": float(len(slices)), "Kreq": kreq,
         "resisting_kN_m": num, "driving_kN_m": den},
        checks,
        ["P1-005-S02：折线条分 abs(sin_beta) 将抗滑段计入下滑、c/phi 取半深且坡面/超载离散未按规范复核，保留原公式并未验证阻断。"],
    )


# ------------------------------------------------------------------ 4 圆弧条分
def _arc_slices(cx, cy, R, layers, water_depth, surcharge, grid_n=12):
    """圆弧滑面条分：圆心 (cx,cy) 半径 R，坐标系 x 自坡脚向坑外为正、深度自地表向下正。

    地表线（深度坐标）：坡脚 (0, H) 为坑底、坡顶平台深度 0；滑弧取圆下半部分，
    条域为圆与地表/坑底交点之间。条底倾角 β 由圆心至条底连线与竖直夹角给出。
    """
    # 圆在深度轴的下交点深度范围：以 x 采样
    # 条域 x∈[cx−R, cx+R] 与地表有效区交集近似：取圆下半弧与 z=0..H 的交集分条
    slices = []
    # 采样弧参数 θ 自 −80°..80°（条底点相对圆心极角，竖直向下为 0）
    n = grid_n
    total_arc = 0.0
    valid = []
    for i in range(n):
        th_mid = math.radians(-80.0 + (i + 0.5) * (160.0 / n))
        xb = cx + R * math.sin(th_mid)
        zb = cy + R * math.cos(th_mid)  # 深度向下正
        if zb < 0:
            continue
        valid.append((th_mid, xb, zb))
    if len(valid) < 3:
        return slices, 0.0
    xs = [v[1] for v in valid]
    x_lo, x_hi = min(xs), max(xs)
    if x_hi <= x_lo:
        return slices, 0.0
    bw = (x_hi - x_lo) / n
    for v in valid:
        th, xb, zb = v
        xc = xb
        # 地表深度：坡顶平台（x<0 自坡脚向坑外负侧为坡内/坑底区）深度取坑底深度近似见调用方 H 口径，
        # 此处以柱顶深度 0（地表平面）计柱高至滑弧深度（圆弧模型自带坡面由圆弧两端交点界定，柱顶取地表 0）
        top = 0.0
        wgt, lay = _slice_weight_and_col(layers, water_depth, top, zb, bw, surcharge, True, True)
        if lay is None or wgt <= 0:
            continue
        # 超载仅坡顶平台条（x 落在坡顶区由调用方以 xb<left 判别困难时统一声明：此处按弧左端两条计超载）
        lab = R * math.radians(160.0 / n)
        beta = th  # 条底法线与竖直夹角
        cosb = math.cos(beta)
        sinb = math.sin(beta)
        slices.append(_Slice(wgt, lab, zb, top, zb, lay.idx, cosb, abs(sinb),
                             GAMMA_W * max(0.0, zb - water_depth)))
        total_arc += lab
    # 超载放坡顶平台：弧左端（xb 最小两条）加 q·bw
    if slices and surcharge > 0:
        for s in slices[:2]:
            s.weight_kN_m += surcharge * bw
    return slices, total_arc


def slope_circular(params: dict) -> CalcResult:
    if "method" in params:
        from .slope_profile import calculate
        return calculate(params, "circular")
    reject_unknown(params, {
        "layers", "water_depth_m", "surcharge_kPa", "water_soil_mode",
        "slope_height_m", "required_safety", "search_step_deg", "groundwater_factor",
    })
    layers, total, water_depth, q, mode = _profile(params)
    _check_water_against_bed(params, total)
    H = _get_pos(params, "slope_height_m")
    if H > total + 1e-9:
        raise EngineeringCalcError("param_out_of_range", "slope_height_m 超过层表总厚", {"param": "slope_height_m"})
    kreq = _get_capped_req(params, "required_safety", 1.25)
    gwf = _get_opt_nonneg(params, "groundwater_factor", 1.0) if "groundwater_factor" in params else 1.0
    # 搜索域声明：圆心网格 cx∈[-0.5H,1.5H]、cy∈[0.2H,2.0H]（深度坐标，cy 自地表向下为正的圆心深度偏移）
    # 网格步长由 search_step_deg 控制极角采样密度（条分），圆心网格密度固定声明于假设
    step = _get_opt_pos(params, "search_step_deg", 10.0)
    if step < 2.0 or step > 45.0:
        raise EngineeringCalcError("param_out_of_range", "search_step_deg 须在 [2,45]（过粗网格漏检浅层弧口径见假设）", {"param": "search_step_deg"})
    grid_n = max(6, min(48, int(round(160.0 / step))))
    # 折减层参数副本：c·gwf、tanφ·gwf 通过临时层表实现
    layers_eff = []
    for lay in layers:
        phi_eff = math.degrees(math.atan(math.tan(math.radians(lay.friction_deg)) * gwf))
        layers_eff.append(_Layer(lay.idx, lay.top_m, lay.bot_m, lay.thick_m,
                                 lay.gamma_kN_m3, lay.gamma_submerged_kN_m3,
                                 lay.cohesion_kPa * gwf, phi_eff))
    best = float("inf")
    best_info = None
    # 圆心网格（确定性） cx 自坡脚向坡外正、cy 为圆心深度（地表下正，负值在地表上）
    cxs = [H * f for f in (-0.5, 0.0, 0.5, 1.0, 1.5)]
    cys = [H * f for f in (-0.5, 0.0, 0.5, 1.0, 1.5, 2.0)]
    found = 0
    for cx in cxs:
        for cy in cys:
            # 半径：圆心至坡脚 (0,H) 距离为基准，另试 1.3 倍放大覆盖深层弧
            R0 = math.hypot(cx - 0.0, cy - H)
            for Rfac in (1.0, 1.3):
                R = R0 * Rfac
                if R <= 0:
                    continue
                # 圆弧须穿过坡面：弧底最大深度不超过层表总厚+允许（超界跳过该弧）
                if cy + R > total + H:  # 粗筛：弧底远超层表则跳过
                    continue
                slices, _arc = _arc_slices(cx, cy, R, layers_eff, water_depth, q, grid_n)
                if len(slices) < 3:
                    continue
                # 滑弧深度须在层表内（任一条底超总厚则该弧不适用，跳过而非外推）
                if any(s.bot_depth_m > total + 1e-6 for s in slices):
                    continue
                try:
                    Fs, _n, _d = _fs_from_slices(slices, layers_eff)
                except EngineeringCalcError:
                    continue
                found += 1
                if Fs < best:
                    best = Fs
                    best_info = (cx, cy, R, len(slices))
    if best_info is None or not math.isfinite(best):
        raise EngineeringCalcError("non_convergent", "圆弧搜索未得到有效滑面（搜索域内无满足层表界的圆弧），须扩充搜索域或补深层参数")
    cx, cy, R, ns = best_info
    checks = [check_ge("最小安全系数", best, kreq, "-")]
    return CalcResult(
        "safety.pit_ground_slope_circular", "safety", "圆弧滑动条分搜索验算",
        ["JGJ 120-2012", "GB 50330-2013"],
        [f"圆弧条分网格搜索筛查：圆心域 cx∈[-0.5H,1.5H]、cy∈[-0.5H,2.0H]（H={H:g}m，深度坐标地表下正），半径 1.0/1.3 两档，极角步长 {step:g}° 条分 {grid_n} 条，超载仅弧左端坡顶条；"
         f"地下水折减 {gwf:g} 同步折减 c 与 tanφ。网格过粗可能漏检浅层小弧（search_step_deg≤10° 推荐），须在正式设计细化搜索；条文号待核。"],
        dict(params),
        {"Fs": best, "critical_cx_m": cx, "critical_cy_m": cy, "critical_R_m": R,
         "slice_count": float(ns), "arcs_tried_valid": float(found), "Kreq": kreq},
        checks,
        ["P1-005-S02：圆弧条分 abs(sin_beta)/半深取 c/phi/固定顶高与固定 b 宽未经专业复核，保留原公式并未验证阻断。"],
    )


# ------------------------------------------------------------------ 5 坑底隆起
def pit_heave(params: dict) -> CalcResult:
    reject_unknown(params, {
        "excavation_depth_m", "embed_depth_m", "gamma_bearing_kN_m3",
        "cohesion_bearing_kPa", "friction_bearing_deg", "surcharge_kPa",
        "required_safety", "layers", "water_depth_m", "water_soil_mode",
        "safety_level",
    })
    H = _get_pos(params, "excavation_depth_m")
    D = _get_pos(params, "embed_depth_m")
    # 持力层参数：优先顶层 layers 最后一层（坑底下），否则单独字段
    if params.get("layers") is not None:
        layers = _parse_layers(params["layers"])
        lay = layers[-1]
        gamma_b = lay.gamma_kN_m3
        c_b = lay.cohesion_kPa
        phi_b = lay.friction_deg
        _check_water_against_bed(params, layers[-1].bot_m)
    else:
        gamma_b = _get_pos(params, "gamma_bearing_kN_m3")
        c_b = _get_nonneg(params, "cohesion_bearing_kPa")
        phi_b = req_finite(params, "friction_bearing_deg")
        if not (0.0 <= phi_b <= 60.0):
            raise EngineeringCalcError("param_out_of_range", "friction_bearing_deg 超出 [0,60]", {"param": "friction_bearing_deg"})
    q = _get_opt_nonneg(params, "surcharge_kPa", 0.0)
    kreq = _get_capped_req(params, "required_safety", 1.60)
    Kp = _kp(phi_b)
    if phi_b <= 0:
        Nq, Nc = 1.0, 5.14
    else:
        t = math.tan(math.radians(phi_b))
        Nq = Kp * math.exp(math.pi * t)
        Nc = (Nq - 1.0) / t
    numerator = gamma_b * D * Nq + c_b * Nc
    # 分母：坑底处总应力（坑外超载+覆土）——以 γ 均值口径由上部覆土近似：此处须上部参数，
    # 缺省以持力层 γ 估覆土并在假设声明（正式设计须分层 σv 计算）
    denominator = q + gamma_b * H
    Kb = ratio_or_fail(numerator, denominator, "坑底隆起分母(q+γH)")
    safety_level = req_int(params, "safety_level", 1, 3) if ("safety_level" in params and params["safety_level"] is not None) else 2
    Kreq_jgj = {1: 1.8, 2: 1.6, 3: 1.4}[safety_level]
    denominator_jgj = q + gamma_b * (H + D)
    Kb_jgj = ratio_or_fail(numerator, denominator_jgj, "坑底抗隆起分母(q+γ(H+D))")
    checks = [check_ge("坑底抗隆起安全系数(legacy)", Kb, kreq, "-"),
              check_ge("坑底抗隆起(JGJ120 4.2.4 含嵌固段D)", Kb_jgj, Kreq_jgj, "-"),
              check_ge("嵌固深度比 D/H", D / H, 0.30, "-")]
    results_h = {"Kb": Kb, "Kb_jgj120": Kb_jgj, "Kreq": kreq, "Kreq_jgj120": Kreq_jgj,
                 "safety_level": safety_level, "Nq": Nq, "Nc": Nc, "Kp": Kp}
    results_h.update(review_fields(False, ["upper_layer_weighted_gamma_pending", "layered_sigma_v_pending"]))
    return CalcResult(
        "safety.pit_ground_pit_heave", "safety", "坑底隆起（极限承载）验算",
        ["JGJ 120-2012"],
        [f"Prandtl 坑底极限承载：Nq={Nq:.4f}、Nc={Nc:.4f}（φ={phi_b:g}°，Kp={Kp:.4f}）；"
         f"legacy Kb 分母 q+γH={denominator:.3f}kPa；JGJ 120-2012 4.2.4 Kb={Kb_jgj:.4f}（分母含嵌固段 D：q+γ(H+D)={denominator_jgj:.3f}kPa），"
         f"安全等级 {safety_level} 限值 {Kreq_jgj:g}；上下层重度未分层，正式设计须分层 σv 复核；D/H≥0.30 为构造筛查，非规范条文。"],
        dict(params),
        results_h,
        checks,
    )


# ------------------------------------------------------------------ 6 重力墙稳定
def gravity_stability(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wall_height_m", "wall_top_width_m", "wall_bottom_width_m",
        "wall_unit_weight_kN_m3", "layers", "water_depth_m", "surcharge_kPa",
        "water_soil_mode", "base_friction", "base_cohesion_kPa", "include_base_cohesion",
        "foundation_capacity_kPa", "toe_embed_depth_m",
        "required_overturn", "required_sliding",
    })
    H = _get_pos(params, "wall_height_m")
    b_top = _get_pos(params, "wall_top_width_m")
    b_bot = _get_pos(params, "wall_bottom_width_m")
    gamma_w_wall = _get_opt_pos(params, "wall_unit_weight_kN_m3", 20.0)
    mu = _get_opt_pos(params, "base_friction", 0.5)
    c_base = _get_opt_nonneg(params, "base_cohesion_kPa", 0.0)
    fak = _get_pos(params, "foundation_capacity_kPa") if params.get("foundation_capacity_kPa") is not None else None
    toe = _get_opt_nonneg(params, "toe_embed_depth_m", 0.0)
    krev = _get_capped_req(params, "required_overturn", 1.30)
    kslide = _get_capped_req(params, "required_sliding", 1.20)
    layers, total, water_depth, q, mode = _profile(params)
    _check_water_against_bed(params, total)
    if H > total + 1e-9:
        raise EngineeringCalcError("param_out_of_range", "wall_height_m 超过层表总厚", {"param": "wall_height_m"})
    # 墙后土压力合力（0..H 积分）与对墙底力矩
    Ea_e = _seg_integral(layers, water_depth, q, mode, 0.0, H, "earth")
    Ea_w = _seg_integral(layers, water_depth, q, mode, 0.0, H, "water")
    Ea = Ea_e + Ea_w
    M_over = _first_moment(layers, water_depth, q, mode, 0.0, H, "earth") + _first_moment(layers, water_depth, q, mode, 0.0, H, "water")
    # 墙趾被动土抗力贡献（入参 toe_embed_depth 时以被动压力近似并声明；缺省不计避免虚增）
    Ep = 0.0
    if toe > 0:
        # 被动合力：底层 Kp 以嵌固段土柱近似（筛查口径声明）
        lay_b = _layer_at(layers, min(H, total - 1e-9))
        kp_b = _kp(lay_b.friction_deg)
        Ep = 0.5 * kp_b * (lay_b.gamma_submerged_kN_m3) * toe * toe + 2.0 * lay_b.cohesion_kPa * math.sqrt(kp_b) * toe
    W = gamma_w_wall * (b_top + b_bot) / 2.0 * H
    # 梯形墙截面形心距墙趾（x 自墙趾前缘底点向墙背为正；墙背竖直 x=b_bot，趾侧斜面）：
    # 多边形顶点（x,z）：(0,0)→(b_bot,0)→(b_bot,H)→(b_bot−b_top,H)。
    # 分解：背侧矩形 x∈[b_bot−b_top,b_bot] 形心 b_bot−b_top/2、面积 b_top·H；
    #       趾侧三角顶点 (0,0),(b_bot−b_top,0),(b_bot−b_top,H) 形心 x=(0+(b_bot−b_top)+(b_bot−b_top))/3
    #       =2(b_bot−b_top)/3（通式：顶点 x 均值），面积 (b_bot−b_top)·H/2。
    # 例 H=4,b_top=1,b_bot=2：(4×1.5+2×(2/3))/6=1.2222m，与 shoelace 双算一致；
    # b_bot<b_top（倒梯形）时三角为负面积复合结果，通式仍成立。
    if b_top + b_bot <= 0:
        raise EngineeringCalcError("param_not_positive", "墙顶/墙底宽之和须为正", {"param": "wall_bottom_width_m"})
    area_rect = b_top * H
    area_tri = (b_bot - b_top) * H / 2.0
    if area_rect + area_tri <= 0:
        raise EngineeringCalcError("param_not_positive", "墙截面面积非正", {"param": "wall_bottom_width_m"})
    tri_cx = (0.0 + (b_bot - b_top) + (b_bot - b_top)) / 3.0
    x_centroid = (area_rect * (b_bot - b_top / 2.0) + area_tri * tri_cx) / (area_rect + area_tri)
    M_res = W * x_centroid + (Ep * toe / 3.0 if toe > 0 else 0.0)
    Kov = ratio_or_fail(M_res, M_over, "重力墙倾覆力矩 M_over")
    Eh = Ea
    # 基底黏聚计入开关：基底黏聚是否计入按条文入参 include_base_cohesion（缺省 False 保守）；c·B 贡献单列
    include_c = params.get("include_base_cohesion")
    if include_c is not None and not isinstance(include_c, bool):
        raise EngineeringCalcError("invalid_param", "include_base_cohesion 须为布尔值", {"param": "include_base_cohesion"})
    c_term = c_base * b_bot if include_c is True else 0.0
    Ks_slide = ratio_or_fail(W * mu + c_term + Ep, Eh, "重力墙主动土压力 Eh")
    # 合力偏心与基底压应力（统一约定，见假设）：
    # x_R = 合力距墙趾距离 = (M_res−M_over)/W（顺时针正，M_res 为抗倾覆力矩）；
    # e_signed = x_R − B/2（正值朝墙背、负值朝墙趾，与旧模块 +e 朝趾符号体系相反，
    # 故结果输出 e_m=|e_signed| 为偏距幅值，另以 to_toe_m 输出距趾距与 pmax_side 标识，
    # 避免符号体系冲突；pmax 为距趾最近侧（趾侧）基底最大压应力）。
    if W <= 0 or not math.isfinite(W):
        raise EngineeringCalcError("non_positive_denominator", "墙身自重 W 非正/非有限（fail-closed）", {"param": "wall_top_width_m"})
    x_R = (M_res - M_over) / W
    e_signed = x_R - b_bot / 2.0
    e = abs(e_signed)
    if e >= b_bot / 2.0 - 1e-15:
        raise EngineeringCalcError("eccentricity_out_of_contact", f"合力偏心 {e:g}m ≥ B/2={b_bot/2:g}m，基底全脱开/倾覆，模型失效（禁止返回负 pmax 假通过）", {"param": "wall_bottom_width_m"})
    p_mean = W / b_bot
    if e <= b_bot / 6.0:
        pmax = p_mean * (1.0 + 6.0 * e / b_bot)
        pmin = p_mean * (1.0 - 6.0 * e / b_bot)
    else:
        denom = (b_bot / 2.0 - e)
        if denom <= 0:
            raise EngineeringCalcError("eccentricity_out_of_contact", "基底受压区宽度非正（fail-closed）", {"param": "wall_bottom_width_m"})
        pmax = ratio_or_fail(2.0 * p_mean * b_bot, 3.0 * denom, "基底受压区宽度 denom")
        pmin = 0.0
    if not math.isfinite(pmax):
        raise EngineeringCalcError("non_finite_result", "基底压应力非有限（合力偏心超出基底半宽）")
    checks = [
        check_ge("抗倾覆安全系数", Kov, krev, "-"),
        check_ge("抗滑移安全系数", Ks_slide, kslide, "-"),
    ]
    if fak is not None:
        checks.append(check_le("基底最大压应力(kPa)", pmax, fak, "kPa"))
    return CalcResult(
        "safety.pit_ground_gravity_stability", "safety", "重力式挡墙抗倾覆抗滑移验算",
        ["JGJ 120-2012", "GB 50330-2013"],
        [f"墙后分层{mode}土压积分（墙高 {H:g}m，超载 q={q:g}kPa），墙身梯形自重（形心 centroid_from_toe_m={x_centroid:g}m 自墙趾计），抗滑含基底摩擦 μ={mu:g}，基底黏聚 include_base_cohesion={include_c}（缺省不计，c_term={c_term:g}kN/m）；"
         f"偏心口径：e_m 为合力偏距幅值（自基底形心 B/2={b_bot/2.0:g}m），e_signed_m={e_signed:g}（正朝墙背、负朝墙趾），距趾距 to_toe_m={x_R:g}m；pmax 为{'趾侧' if e_signed <= 0 else '跟侧(墙背侧)'}最大基底压应力，脱开时 pmin=0；"
         "趾部被动抗力仅 toe_embed_depth_m>0 时计入（缺省 0）；条文号待核，正式设计须分层复核。"],
        dict(params),
        {"Ea_kN_m": Ea, "Ea_earth_kN_m": Ea_e, "Ea_water_kN_m": Ea_w,
         "Ep_toe_kN_m": Ep, "W_kN_m": W, "Kov": Kov, "Ks_slide": Ks_slide,
         "centroid_from_toe_m": x_centroid, "base_cohesion_term_kN_m": c_term,
         "e_m": e, "e_signed_m": e_signed, "to_toe_m": x_R,
         "pmax_side": ("toe" if e_signed <= 0 else "heel"),
         "pmax_kPa": pmax, "pmin_kPa": pmin},
        checks,
    )


# ------------------------------------------------------------------ 7 水泥土墙
def cement_soil_wall(params: dict) -> CalcResult:
    reject_unknown(params, {
        "excavation_depth_m", "wall_width_m", "wall_unit_weight_kN_m3",
        "cement_soil_strength_MPa", "layers", "water_depth_m", "surcharge_kPa",
        "water_soil_mode", "required_width_ratio", "min_width_ratio",
    })
    H = _get_pos(params, "excavation_depth_m")
    B = _get_pos(params, "wall_width_m")
    gamma_w2 = _get_opt_pos(params, "wall_unit_weight_kN_m3", 18.0)
    fcs = _get_pos(params, "cement_soil_strength_MPa")
    layers, total, water_depth, q, mode = _profile(params)
    _check_water_against_bed(params, total)
    if H > total + 1e-9:
        raise EngineeringCalcError("param_out_of_range", "excavation_depth_m 超过层表总厚", {"param": "excavation_depth_m"})
    b_ratio = B / H
    # 墙身压应力筛查推导：σ=(W+Ea·tanφ底)/B（W 墙自重、B 墙宽、Ea 墙后土压合力以底摩擦角折算竖向分量；/1000 kPa→MPa）
    Ea_e = _seg_integral(layers, water_depth, q, mode, 0.0, H, "earth")
    Ea_w = _seg_integral(layers, water_depth, q, mode, 0.0, H, "water")
    Ea = Ea_e + Ea_w
    lay_b = _layer_at(layers, min(H, total - 1e-9))
    W = gamma_w2 * B * H
    sigma_wall_MPa = (W / B + Ea * math.tan(math.radians(lay_b.friction_deg)) / B) / 1000.0
    # 宽高比下限入参（未给则待核阻断：不硬编经验宽深比作通过依据）
    if "required_width_ratio" in params and params["required_width_ratio"] is not None:
        rr = _finite(params["required_width_ratio"], "required_width_ratio")
        if rr <= 0:
            raise EngineeringCalcError("param_not_positive", "required_width_ratio 必须为正", {"param": "required_width_ratio"})
        ratio_req = rr
        ratio_pending = False
    elif "min_width_ratio" in params and params["min_width_ratio"] is not None:
        ratio_req = _finite(params["min_width_ratio"], "min_width_ratio")
        if ratio_req <= 0:
            raise EngineeringCalcError("param_not_positive", "min_width_ratio 必须为正", {"param": "min_width_ratio"})
        ratio_pending = False
    else:
        ratio_req = 0.0
        ratio_pending = True
    checks = [
        check_le("墙身压应力与强度比", sigma_wall_MPa / fcs, 1.0, "-"),
    ]
    if not ratio_pending:
        checks.append(check_ge("墙宽高比 B/H", b_ratio, ratio_req, "-"))
    # 待核（缺判据）不以恒假 check 冒充校核失败：仅以 width_ratio_pending 标志 + 假设声明，
    # 宽度比结论须补 required_width_ratio 后重算（passed 仅为已设校核项结果，见手册）。
    assumptions = [
        f"水泥土重力墙筛查：墙宽 {B:g}m、开挖深 {H:g}m，宽高比 {b_ratio:.4f}；墙后分层土压积分（q={q:g}kPa）。",
        "未给 required_width_ratio/min_width_ratio 宽度比判据时仅输出宽高比数值、宽度比校核标待核，不以经验宽深比冒充通过；"
        "墙身强度以入参水泥土强度比值筛查；条文号待核。重力式挡土墙与既有 safety.gravity_retaining 分工：本项为水泥土搅拌墙宽度/强度筛查，后者为砌体/混凝土重力墙一般校核。",
    ]
    results_cw = {"B_over_H": b_ratio, "sigma_wall_MPa": sigma_wall_MPa, "fcs_MPa": fcs,
                  "width_ratio_pending": ratio_pending, "Ea_kN_m": Ea,
                  "unimplemented_stability_checks": ["sliding_6_1_1", "overturning_6_1_2",
                                                      "overall_circular_6_1_3", "pit_heave_6_1_4",
                                                      "section_stress_6_1_5"]}
    results_cw.update(review_fields(False, ["cement_soil_wall_full_stability_not_implemented"]))
    return CalcResult(
        "safety.pit_ground_cement_soil_wall", "safety", "水泥土墙宽度与强度筛查",
        ["JGJ 120-2012"],
        assumptions + ["本项仅做宽高比与墙身压应力筛查；JGJ 120-2012 6.1.1–6.1.5 抗滑、抗倾覆、圆弧稳定、坑底隆起与正截面应力尚未实现，不得据 passed 判定水泥土墙整体合格。"],
        dict(params),
        results_cw,
        checks,
    )


# ------------------------------------------------------------------ 8 土钉与复合土钉
def soil_nail_composite(params: dict) -> CalcResult:
    reject_unknown(params, {
        "system", "excavation_depth_m", "nail_length_m", "nail_count_per_m",
        "grout_diameter_mm", "bar_diameter_mm", "bar_strength_MPa",
        "bond_strength_kPa", "nail_axial_design_kN", "composite_anchor_count_per_m",
        "composite_anchor_capacity_kN", "required_safety", "bond_length_m",
        "slip_span_m", "direction_factor",
    })
    system = opt_str(params, "system", "soil_nail")
    if system not in ("soil_nail", "composite_nail"):
        raise EngineeringCalcError("param_out_of_range", "system 须为 soil_nail 或 composite_nail（复合土钉）", {"param": "system"})
    H = _get_pos(params, "excavation_depth_m")
    L = _get_pos(params, "nail_length_m")
    d_g = _get_pos(params, "grout_diameter_mm")
    d_bar = _get_pos(params, "bar_diameter_mm")
    fbar = _get_pos(params, "bar_strength_MPa")
    tau = _get_pos(params, "bond_strength_kPa")
    T_design = _get_pos(params, "nail_axial_design_kN")
    kreq = _get_capped_req(params, "required_safety", 1.25)
    Leff = None
    if "bond_length_m" in params and params["bond_length_m"] is not None:
        Leff = _finite(params["bond_length_m"], "bond_length_m")
        if Leff <= 0:
            raise EngineeringCalcError("param_not_positive", "bond_length_m 必须为正", {"param": "bond_length_m"})
        if Leff > L + 1e-9:
            raise EngineeringCalcError("param_out_of_range", "bond_length_m 不得大于土钉全长", {"param": "bond_length_m"})
    # slip_span_m：滑面在钉轴线处的水平截距 span（入参给定或由 φ 自算时须显式给出公式口径）
    span = None
    if "slip_span_m" in params and params["slip_span_m"] is not None:
        span = _finite(params["slip_span_m"], "slip_span_m")
        if span < 0:
            raise EngineeringCalcError("param_negative", "slip_span_m 不得为负", {"param": "slip_span_m"})
        eff_from_span = L - span
        if eff_from_span <= 1e-9:
            raise EngineeringCalcError(
                "bond_length_insufficient",
                f"土钉全长 {L:g}m 未穿过滑面（span={span:g}m），滑面后有效锚固段非正，禁止以虚拟最小锚固段计抗拔",
                {"param": "slip_span_m"})
        if Leff is None:
            Leff = eff_from_span
        elif abs(Leff - eff_from_span) > 1e-6:
            raise EngineeringCalcError("param_out_of_range", "bond_length_m 与 L−slip_span_m 不一致", {"param": "bond_length_m"})
    # 方向折减入参（缺省 1.0 即不折减，须在假设声明；不得硬编 0.7 等经验值作默认通过依据）
    dir_factor = 1.0
    if "direction_factor" in params and params["direction_factor"] is not None:
        dir_factor = _finite(params["direction_factor"], "direction_factor")
        if not (0.0 < dir_factor <= 1.0):
            raise EngineeringCalcError("param_out_of_range", "direction_factor 须在 (0,1]", {"param": "direction_factor"})
    # 抗拔 Tu = π d_g L τ（全长）；有效段以入参为准，缺省全长并声明
    Tu_full = math.pi * (d_g / 1000.0) * L * tau
    Tu_used = math.pi * (d_g / 1000.0) * (Leff if Leff is not None else L) * tau * dir_factor
    A_bar = math.pi * d_bar ** 2 / 4.0
    T_bar = A_bar * fbar / 1000.0
    R_nail = min(Tu_used, T_bar)
    checks = [
        check_le("单根土钉轴力与承载比", ratio_or_fail(T_design, R_nail, "土钉承载力 R_nail"), 1.0, "-"),
        check_ge("抗拔安全系数", ratio_or_fail(Tu_used, T_design, "土钉轴力设计值 T_design"), kreq, "-"),
    ]
    extra = {}
    if system == "composite_nail":
        if "composite_anchor_count_per_m" not in params or "composite_anchor_capacity_kN" not in params:
            raise EngineeringCalcError("missing_param", "复合土钉须给 composite_anchor_count_per_m 与 composite_anchor_capacity_kN", {"param": "composite_anchor_count_per_m"})
        cnt = _get_pos(params, "composite_anchor_count_per_m")
        cap = _get_pos(params, "composite_anchor_capacity_kN")
        n_per_m = _get_pos(params, "nail_count_per_m")
        extra = {"composite_anchor_contrib_kN_m": cnt * cap, "nail_rows_per_m": n_per_m}
    assumptions = [
        "本项仅单根土钉抗拔筛查（Tu=π·d_g·L·τ_qs，τ 入参给定待核表值，不硬编下限），整体稳定须另以条分校核，本项通过不表示体系通过；"
        + (f"有效锚固段 {Leff:g}m（滑面后段口径：bond_length_m 或 L−slip_span_m）。" if Leff is not None else "未给有效段则以全长计抗拔并在此声明，正式设计须按滑面位置截取锚固段。")
        + f"方向折减 direction_factor={dir_factor:g}（入参，缺省 1.0 不折减）；承载取抗拔与钢筋截面抗拉较小值；既有 safety.soil_nail_wall 为单层筛查，本项为分层工况/复合体系口径。",
    ]
    return CalcResult(
        "safety.pit_ground_soil_nail_composite", "safety", "土钉与复合土钉抗拔校核",
        ["JGJ 120-2012", "GB 50010-2010"],
        assumptions,
        dict(params),
        {"Tu_full_kN": Tu_full, "Tu_used_kN": Tu_used, "T_bar_kN": T_bar,
         "R_nail_kN": R_nail, "T_design_kN": T_design, **extra},
        checks,
    )


# ------------------------------------------------------------------ 9 岩石锚喷
def rock_anchor_shotcrete(params: dict) -> CalcResult:
    reject_unknown(params, {
        "rock_bond_strength_kPa", "anchor_diameter_mm", "bond_length_m",
        "anchor_axial_design_kN", "shotcrete_thickness_mm", "shotcrete_strength_MPa",
        "rock_mass_factor", "required_safety", "spacing_m", "allowable_bond_kPa",
    })
    tau_r = _get_pos(params, "rock_bond_strength_kPa")
    d = _get_pos(params, "anchor_diameter_mm")
    Lb = _get_pos(params, "bond_length_m")
    T = _get_pos(params, "anchor_axial_design_kN")
    t_shot = _get_pos(params, "shotcrete_thickness_mm")
    f_shot = _get_opt_pos(params, "shotcrete_strength_MPa", 20.0)
    km = _get_opt_pos(params, "rock_mass_factor", 1.0)
    if km > 1.0 + 1e-9:
        raise EngineeringCalcError("param_out_of_range", "rock_mass_factor 应 ≤1（岩体折减）", {"param": "rock_mass_factor"})
    kreq = _get_capped_req(params, "required_safety", 1.50)
    spacing = _get_pos(params, "spacing_m") if "spacing_m" in params else None
    tau_allow = _finite(params["allowable_bond_kPa"], "allowable_bond_kPa") if params.get("allowable_bond_kPa") is not None else None
    # 岩石锚固抗拔（浆体—岩体界面）：Tu = π d Lb τ_r · km
    Tu = math.pi * (d / 1000.0) * Lb * tau_r * km
    # 喷面承压筛查：锚头承压面积近似 π(d+100mm)²/4，σ = T/A 与 shotcrete 强度比对
    A_plate_m2 = math.pi * ((d + 100.0) / 1000.0) ** 2 / 4.0
    sigma_plate_kPa = ratio_or_fail(T, A_plate_m2, "锚头承压面积 A_plate")
    checks = [
        check_ge("岩石锚固抗拔安全系数", ratio_or_fail(Tu, T, "锚杆轴力 T"), kreq, "-"),
        check_le("喷面锚头承压应力与强度比", sigma_plate_kPa / (f_shot * 1000.0), 1.0, "-"),
        check_ge("喷射混凝土厚度(mm)", t_shot, 50.0, "mm"),
    ]
    if tau_allow is not None:
        if tau_allow <= 0:
            raise EngineeringCalcError("param_not_positive", "allowable_bond_kPa 必须为正", {"param": "allowable_bond_kPa"})
        checks.append(check_le("岩石黏结强度与允许值比", tau_r, tau_allow, "kPa"))
    assumptions = [
        "岩石锚喷筛查：锚固抗拔 Tu=π·d·Lb·τ_r·k_m（τ_r 与岩体折减 k_m 由入参给定，岩石分类与表值待核）；"
        "喷面厚 50mm 下限为构造筛查口径非条文值；锚头承压面积近似口径在结果声明。"
        + ("间距 " + f"{spacing:g}m 仅记录，不作通过判据。" if spacing else "未给间距则不设间距校核。"),
    ]
    return CalcResult(
        "safety.pit_ground_rock_anchor_shotcrete", "safety", "岩石锚喷锚固与喷面校核",
        ["JGJ 120-2012", "GB 50330-2013"],
        assumptions,
        dict(params),
        {"Tu_kN": Tu, "sigma_plate_kPa": sigma_plate_kPa, "K_bond": ratio_or_fail(Tu, T, "锚杆轴力 T")},
        checks,
    )


# ------------------------------------------------------------------ 10 预应力锚杆锚索
def prestressed_anchor(params: dict) -> CalcResult:
    reject_unknown(params, {
        "anchor_length_m", "bond_length_m", "free_length_m", "grout_diameter_mm",
        "bond_strength_kPa", "design_tensile_kN", "locking_load_kN",
        "strand_area_mm2", "strand_strength_MPa", "required_safety", "anchor_type",
    })
    atype = opt_str(params, "anchor_type", "anchor")
    if atype not in ("anchor", "cable"):
        raise EngineeringCalcError("param_out_of_range", "anchor_type 须为 anchor（锚杆）或 cable（锚索）", {"param": "anchor_type"})
    Ltot = _get_pos(params, "anchor_length_m")
    Lb = _get_pos(params, "bond_length_m")
    d_g = _get_pos(params, "grout_diameter_mm")
    tau = _get_pos(params, "bond_strength_kPa")
    Tdesign = _get_pos(params, "design_tensile_kN")
    A_str = _get_pos(params, "strand_area_mm2")
    f_str = _get_pos(params, "strand_strength_MPa")
    kreq = _get_capped_req(params, "required_safety", 1.50)
    if Lb >= Ltot:
        raise EngineeringCalcError("param_out_of_range", "锚固段须短于总长，预应力自由段须为正", {"param": "bond_length_m"})
    Lfree = _get_pos(params, "free_length_m") if "free_length_m" in params else Ltot - Lb
    if abs((Lfree + Lb) - Ltot) > 1e-6 * max(1.0, Ltot):
        raise EngineeringCalcError("param_out_of_range", "free_length_m + bond_length_m 须与 anchor_length_m 一致", {"param": "free_length_m"})
    # 抗拔 Tu=π d_g Lb τ；钢筋/钢绞线抗拉 Nu=A f
    Tu = math.pi * (d_g / 1000.0) * Lb * tau
    Nu = A_str * f_str / 1000.0
    R_anchor = min(Tu, Nu)
    lock = params.get("locking_load_kN")
    assumptions = [
        "预应力锚杆/锚索筛查：抗拔 Tu=π·d_g·Lb·τ（τ 入参给定待核表值），截面抗拉 Nu=A·f，承载取较小值；"
        "自由段+锚固段须与总长一致（滑面须在自由段内，位置校核待专项）。",
    ]
    checks = [
        check_ge("锚固抗拔安全系数", ratio_or_fail(Tu, Tdesign, "锚杆设计拉力 Tdesign"), kreq, "-"),
        check_le("设计拉力与承载力比", ratio_or_fail(Tdesign, R_anchor, "锚杆承载力 R_anchor"), 1.0, "-"),
    ]
    lock_pending = lock is None
    lock_ratio = None
    if lock is not None:
        lv = _finite(lock, "locking_load_kN")
        if lv <= 0:
            raise EngineeringCalcError("param_not_positive", "locking_load_kN 必须为正", {"param": "locking_load_kN"})
        lock_ratio = ratio_or_fail(lv, Tdesign, "锚杆设计拉力 Tdesign")
        checks.append(check_le("锁定力与设计拉力比", lock_ratio, 1.0, "-"))
    else:
        # 关键工况待核闭锁：锁定力缺失抛错（与变形接口 unverified 口径统一），不恒假冒充；须补入参重算
        raise EngineeringCalcError("missing_param", "锁定力为预应力体系关键工况，未给 locking_load_kN 标待核阻断，须补入参重算", {"param": "locking_load_kN"})
    results_pa = {"Tu_kN": Tu, "Nu_kN": Nu, "R_anchor_kN": R_anchor,
                  "free_length_m": Lfree, "free_length_derived": "free_length_m" not in params,
                  "lock_pending": lock_pending, "lock_ratio": lock_ratio,
                  "Kreq": kreq}
    results_pa.update(review_fields(False, ["tau_bond_table_or_test_pending", "jgjt_gt_safety_factor_1_6_1_4_vs_legacy_1_5_pending"]))
    return CalcResult(
        "safety.pit_ground_prestressed_anchor", "safety", "预应力锚杆锚索抗拔与锁定校核",
        ["JGJ 120-2012", "GB 50330-2013"],
        assumptions + [f"legacy 安全系数 {kreq:g}；JGJ 120 5.2.1 土钉/锚杆抗拔安全系数二级 1.6、三级 1.4，锚杆具体取值须按 4.7 节与抗拔试验复核（待核）。"],
        dict(params),
        results_pa,
        checks,
    )


# ------------------------------------------------------------------ 11 人工挖孔桩
def manual_dug_pile(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pile_length_m", "pile_diameter_mm", "concrete_strength_MPa",
        "axial_load_kN", "existing_capacity_kN", "capacity_source", "verified",
        "depth_threshold_m", "groundwater_present", "required_safety",
        "shaft_layers", "end_bearing_kPa", "enlarged_diameter_mm",
    })
    L = _get_pos(params, "pile_length_m")
    d = _get_pos(params, "pile_diameter_mm")
    fc = _get_pos(params, "concrete_strength_MPa")
    N = _get_pos(params, "axial_load_kN")
    kreq = _get_opt_pos(params, "required_safety", 1.0)
    verified_p = params.get("verified")
    if "shaft_layers" in params and "existing_capacity_kN" in params:
        raise EngineeringCalcError("param_conflict", "分层计算与既有承载力只能选择一种", {"param": "shaft_layers"})
    if "shaft_layers" not in params and {"end_bearing_kPa", "enlarged_diameter_mm"} & params.keys():
        raise EngineeringCalcError("missing_param", "端阻或扩底参数须配套 shaft_layers", {"param": "shaft_layers"})
    if verified_p is not None and not isinstance(verified_p, bool):
        raise EngineeringCalcError("invalid_param", "verified 须为布尔值", {"param": "verified"})
    # 深度阈值入参：未给则阈值校核待核，不硬编规范值
    thr = params.get("depth_threshold_m")
    gw = params.get("groundwater_present")
    if gw is not None and not isinstance(gw, bool):
        raise EngineeringCalcError("invalid_param", "groundwater_present 须为布尔值", {"param": "groundwater_present"})
    A = math.pi * (d / 1000.0) ** 2 / 4.0
    sigma = ratio_or_fail(N, A * 1000.0, "桩截面积 A")  # MPa（纯混凝土近似，未折减配筋）
    checks = [check_le("截面压应力与混凝土强度比", sigma / fc, 1.0, "-")]
    Q = None
    Q_side = None
    Q_base = None
    capacity_pending = False
    if params.get("shaft_layers") is not None:
        raw = params["shaft_layers"]
        if not isinstance(raw, list) or not raw:
            raise EngineeringCalcError("invalid_param", "shaft_layers 必须为非空数组", {"param": "shaft_layers"})
        perim = math.pi * (d / 1000.0)
        acc = 0.0
        Q_side = 0.0
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                raise EngineeringCalcError("invalid_param", f"shaft_layers[{i}] 必须为对象", {"param": "shaft_layers"})
            th = _finite(item.get("thickness_m"), "thickness_m", f"shaft_layers[{i}].")
            if th <= 0:
                raise EngineeringCalcError("param_not_positive", f"shaft_layers[{i}].thickness_m 必须为正", {"param": "thickness_m"})
            qs = _finite(item.get("qs_kPa"), "qs_kPa", f"shaft_layers[{i}].")
            if qs < 0:
                raise EngineeringCalcError("param_negative", f"shaft_layers[{i}].qs_kPa 不得为负（负摩阻须单独工况声明）", {"param": "qs_kPa"})
            acc += th
            Q_side += perim * th * qs
        if abs(acc - L) > 1e-6 * max(1.0, L):
            raise EngineeringCalcError("param_out_of_range", f"shaft_layers 累计厚 {acc:g}m 与桩长 {L:g}m 不一致，桩底未达/越过持力层须补齐至桩底", {"param": "shaft_layers"})
        if params.get("end_bearing_kPa") is None:
            raise EngineeringCalcError("missing_param", "分层侧摩路径须给 end_bearing_kPa（桩端持力层未达标待核阻断）", {"param": "end_bearing_kPa"})
        qp = _finite(params["end_bearing_kPa"], "end_bearing_kPa")
        if qp <= 0:
            raise EngineeringCalcError("param_not_positive", "end_bearing_kPa 必须为正", {"param": "end_bearing_kPa"})
        d_base = d
        if params.get("enlarged_diameter_mm") is not None:
            d_base = _finite(params["enlarged_diameter_mm"], "enlarged_diameter_mm")
            if d_base < d - 1e-9:
                raise EngineeringCalcError("param_out_of_range", "enlarged_diameter_mm 不得小于桩径（扩底几何非法）", {"param": "enlarged_diameter_mm"})
        A_base = math.pi * (d_base / 1000.0) ** 2 / 4.0
        Q_base = A_base * qp
        Q = Q_side + Q_base
        checks.append(check_ge("分层侧摩端承载力安全系数", ratio_or_fail(Q, N, "桩顶轴力 N"), kreq, "-"))
    elif params.get("existing_capacity_kN") is not None:
        Nc = _finite(params["existing_capacity_kN"], "existing_capacity_kN")
        if Nc <= 0:
            raise EngineeringCalcError("param_not_positive", "existing_capacity_kN 必须为正", {"param": "existing_capacity_kN"})
        csrc = params.get("capacity_source")
        if not isinstance(csrc, str) or not csrc.strip():
            raise EngineeringCalcError("missing_param", "existing_capacity_kN 为外部专业结果接口，缺 capacity_source 标待核阻断", {"param": "capacity_source"})
        if verified_p is not True:
            raise EngineeringCalcError("unverified_result", "existing_capacity_kN 未核实（verified≠True）不得计覆盖，标待核阻断", {"param": "verified"})
        Q = Nc
        checks.append(check_ge("轴压承载安全系数", ratio_or_fail(Nc, N, "桩顶轴力 N"), kreq, "-"))
    else:
        capacity_pending = True
    depth_pending = thr is None
    over_threshold = None
    if capacity_pending:
        # 承载待核抛错闭锁（关键项），不恒假冒充；截面结论须补承载入参后重算
        raise EngineeringCalcError("missing_param", "承载校核关键项缺失（须给 shaft_layers+end_bearing 或已核实 existing_capacity），标待核阻断", {"param": "shaft_layers"})
    assumptions = [
        f"人工挖孔桩筛查：桩长 {L:g}m、桩径 {d:g}mm，纯混凝土截面σ=N/A={sigma:.4f}MPa（未折减配筋）；桩身与地基承载分开校核，qs/qp 表值待核。",
    ]
    if params.get("shaft_layers") is not None:
        assumptions.append(f"分层侧摩端承自算 Q侧={Q_side:.2f}+Q端={Q_base:.2f}=Q={Q:.2f}kN；负摩阻未计（qs≥0 约定）。")
    elif params.get("existing_capacity_kN") is not None:
        assumptions.append(f"外部专业结果接口：existing_capacity={Q:.2f}kN（来源 capacity_source 已核实 verified=True 才计校核）。")
    elif capacity_pending:
        assumptions.append("未给分层侧摩端承且未给已核实 existing_capacity：承载标待核passed=False，不以截面冒充承载通过。")
    if thr is not None:
        tv = _finite(thr, "depth_threshold_m")
        if tv <= 0:
            raise EngineeringCalcError("param_not_positive", "depth_threshold_m 必须为正", {"param": "depth_threshold_m"})
        over_threshold = L > tv
        checks.append(check_le("桩长与深度阈值比", L, tv, "m"))
        assumptions.append(f"深度阈值入参 {tv:g}m；桩长超过阈值按危大路由口径须专项论证（阈值数值以项目/地方口径入参为准，本项不硬编码规范条文值）。")
    else:
        assumptions.append("未给 depth_threshold_m：深度阈值校核标待核，不以默认阈值冒充通过；危大路由（hazardous_classifier）独立判定，本项不替代路由结论。")
    if gw is True:
        assumptions.append("地下水存在：须另行校核止水与护壁，本项截面结论不覆盖水文工况。")
    return CalcResult(
        "safety.pit_ground_manual_dug_pile", "safety", "人工挖孔桩截面与深度阈值校核",
        ["JGJ 94-2008", "JGJ 296-2013"],
        assumptions,
        dict(params),
        {"sigma_MPa": sigma, "A_m2": A, "Q_kN": Q, "Q_side_kN": Q_side, "Q_base_kN": Q_base,
         "capacity_pending": capacity_pending, "depth_pending": depth_pending,
         "over_threshold": over_threshold},
        checks,
    )


# ------------------------------------------------------------------ 12 变形/沉降/邻建管线接口（只校核不预测）
def deformation_interface(params: dict) -> CalcResult:
    reject_unknown(params, {
        "item", "measured_value_mm", "measured_value_m", "limit_mm", "limit_m",
        "source", "verified", "monitored_at", "excavation_depth_m",
    })
    item = req_str(params, "item")
    if item not in ("wall_displacement", "ground_settlement", "adjacent_building", "adjacent_pipeline"):
        raise EngineeringCalcError("param_out_of_range", "item 须为 wall_displacement/ground_settlement/adjacent_building/adjacent_pipeline", {"param": "item"})
    # 量值与限值成对入参（_mm 优先，_m 折算），缺限值阻断
    mv_mm = params.get("measured_value_mm")
    mv_m = params.get("measured_value_m")
    if mv_mm is None and mv_m is None:
        raise EngineeringCalcError("missing_param", "缺少必填参数: measured_value_mm 或 measured_value_m", {"param": "measured_value_mm"})
    if mv_mm is not None and mv_m is not None:
        raise EngineeringCalcError("invalid_param", "measured_value_mm 与 measured_value_m 不得同给（量纲二义）", {"param": "measured_value_mm"})
    if mv_mm is not None:
        meas = _finite(mv_mm, "measured_value_mm")
    else:
        meas = _finite(mv_m, "measured_value_m") * 1000.0
    if meas < 0:
        raise EngineeringCalcError("param_negative", "变形量测值不得为负", {"param": "measured_value_mm"})
    lm_mm = params.get("limit_mm")
    lm_m = params.get("limit_m")
    if lm_mm is not None and lm_m is not None:
        raise EngineeringCalcError("invalid_param", "limit_mm 与 limit_m 不得同给（量纲二义）", {"param": "limit_mm"})
    if lm_mm is None and lm_m is None:
        raise EngineeringCalcError("missing_param", "变形接口缺限值（limit_mm/limit_m），不得以默认限值冒充校核通过，标待核阻断", {"param": "limit_mm"})
    limit = _finite(lm_mm, "limit_mm") if lm_mm is not None else _finite(lm_m, "limit_m") * 1000.0
    if not math.isfinite(meas) or not math.isfinite(limit):
        raise EngineeringCalcError("non_finite_param", "变形量或限值换算为毫米后越界")
    if limit <= 0:
        raise EngineeringCalcError("param_not_positive", "变形限值必须为正", {"param": "limit_mm"})
    source = params.get("source")
    if not isinstance(source, str) or not source.strip():
        raise EngineeringCalcError("missing_param", "变形接口缺 source（量测/专业结果来源），标待核阻断", {"param": "source"})
    verified = params.get("verified")
    if verified is not None and not isinstance(verified, bool):
        raise EngineeringCalcError("invalid_param", "verified 须为布尔值", {"param": "verified"})
    monitored = req_str(params, "monitored_at") if "monitored_at" in params else None
    h_exc = _finite(params["excavation_depth_m"], "excavation_depth_m") if "excavation_depth_m" in params else None
    if h_exc is not None and h_exc <= 0:
        raise EngineeringCalcError("param_not_positive", "excavation_depth_m 必须为正", {"param": "excavation_depth_m"})
    if verified is not True:
        raise EngineeringCalcError("unverified_result", "变形接口量测未核实（verified≠True）不得计校核通过，标待核阻断", {"param": "verified"})
    checks = [check_le(f"{item} 量测值", meas, limit, "mm")]
    assumptions = [
        "本项为限值校核接口：入参给出可追溯量测/专业结果值与限值，仅做量测值≤限值比对，passed 仅为本次输入限值比较结果；"
        "不做围护变形、坑外沉降或三维影响预测，缺模型输入即阻断，不以经验关系冒充预测。",
        f"来源 {source}（verified=True 已核实）；条文限值由入参给定、条文号待核，正式限值须按监测方案与规范确定。",
    ]
    if h_exc is not None:
        assumptions.append(f"参考开挖深度 {h_exc:g}m 仅记录口径，未用于预测。")
    return CalcResult(
        "safety.pit_ground_deformation_interface", "safety", "围护变形与邻近影响限值校核接口",
        ["JGJ 120-2012", "GB 50497-2019"],
        assumptions,
        dict(params),
        {"item": item, "measured_mm": meas, "limit_mm_val": limit, "limit_mm": limit,
         "source": source.strip(), "verified": verified, "monitored_at": monitored, "excavation_depth_m": h_exc,
         "ratio": ratio_or_fail(meas, limit, "变形限值 limit")},
        checks,
    )


# ------------------------------------------------------------------ 注册表
PIT_CALCS = [
    ("safety.pit_ground_layered_pressure", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012"], "分层水土侧压力", ["layers", "water_depth_m", "excavation_depth_m"], layered_pressure),
    ("safety.pit_ground_slope_planar", "safety", ["WD-01", "GB50300-01-06"], ["JGJ 120-2012", "GB 50330-2013"], "边坡平面滑动验算", ["layers", "slope_height_m", "slope_ratio_hv"], slope_planar),
    ("safety.pit_ground_slope_foldline", "safety", ["WD-01", "GB50300-01-06"], ["JGJ 120-2012", "GB 50330-2013"], "折线滑动条分验算", ["layers", "slip_polyline"], slope_foldline),
    ("safety.pit_ground_slope_circular", "safety", ["WD-01", "GB50300-01-06"], ["JGJ 120-2012", "GB 50330-2013"], "圆弧滑动条分搜索验算", ["layers", "slope_height_m"], slope_circular),
    ("safety.pit_ground_pit_heave", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "坑底隆起验算", ["excavation_depth_m", "embed_depth_m", "gamma_bearing_kN_m3", "cohesion_bearing_kPa", "friction_bearing_deg"], pit_heave),
    ("safety.pit_ground_gravity_stability", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012", "GB 50330-2013"], "重力墙抗倾覆抗滑移验算", ["wall_height_m", "wall_bottom_width_m", "layers"], gravity_stability),
    ("safety.pit_ground_cement_soil_wall", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012"], "水泥土墙筛选验算", ["excavation_depth_m", "wall_width_m", "cement_soil_strength_MPa", "layers"], cement_soil_wall),
    ("safety.pit_ground_soil_nail_composite", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012"], "土钉与复合土钉校核", ["excavation_depth_m", "nail_length_m", "grout_diameter_mm", "bar_diameter_mm", "bar_strength_MPa", "bond_strength_kPa", "nail_axial_design_kN"], soil_nail_composite),
    ("safety.pit_ground_rock_anchor_shotcrete", "safety", ["WD-01", "GB50300-01-06"], ["JGJ 120-2012", "GB 50330-2013"], "岩石锚喷校核", ["rock_bond_strength_kPa", "anchor_diameter_mm", "bond_length_m", "anchor_axial_design_kN", "shotcrete_thickness_mm"], rock_anchor_shotcrete),
    ("safety.pit_ground_prestressed_anchor", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012", "GB 50330-2013"], "预应力锚杆锚索校核", ["anchor_length_m", "bond_length_m", "grout_diameter_mm", "bond_strength_kPa", "design_tensile_kN", "strand_area_mm2", "strand_strength_MPa", "locking_load_kN"], prestressed_anchor),
    ("safety.pit_ground_manual_dug_pile", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 94-2008", "JGJ 296-2013"], "人工挖孔桩校核", ["pile_length_m", "pile_diameter_mm", "concrete_strength_MPa", "axial_load_kN", "existing_capacity_kN"], manual_dug_pile),
    ("safety.pit_ground_deformation_interface", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012", "GB 50497-2019"], "变形与邻近影响限值校核接口", ["item", "measured_value_mm", "limit_mm", "source", "verified"], deformation_interface),
]

__all__ = [_f.__name__ for (_cid, _d, _g, _r, _t, _req, _f) in PIT_CALCS] + ["PIT_CALCS"]
