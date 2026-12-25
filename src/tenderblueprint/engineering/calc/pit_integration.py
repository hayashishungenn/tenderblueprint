"""S86/S93/S94 基坑集成契约、方案筛选与成果索引（JGJ 120-2012 + 建办质〔2018〕31号）。

本模块只做输入契约校核、控制工况筛选与索引追溯三件事：
- 契约校核不给出任何支护安全结论；缺来源/未核实标待核并阻断依赖结论；
- 筛选硬约束先于排序，不自动报价、不自动判定最优安全方案；
- 索引只引用输入给定的计算结果，示意图与正式施工图严格分开。

规范条文号未逐项核对原文者标待核（见 assumptions 与手册），筛查口径不冒充正式设计。
"""
from __future__ import annotations

import copy
import math

from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    positive,
    ranged,
    reject_unknown,
    req_finite,
    req_str,
    ratio_or_fail,
)

REFS = ["JGJ 120-2012", "建办质〔2018〕31号"]
_GAMMA_W = 9.81  # kN/m3，静水重度（与既有 pit 计算同口径）


def _to_finite_float(v, label: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EngineeringCalcError("invalid_param", f"{label} 必须为有限数值", {"param": "soil_layers"})
    try:
        fv = float(v)
    except (OverflowError, ValueError) as exc:
        raise EngineeringCalcError("invalid_param", f"{label} 超出可表示范围", {"param": "soil_layers"}) from exc
    if not math.isfinite(fv):
        raise EngineeringCalcError("invalid_param", f"{label} 必须为有限数值", {"param": "soil_layers"})
    return fv


def _num_list(params, name, *, allow_empty=False):
    v = params.get(name)
    if not isinstance(v, list):
        raise EngineeringCalcError("missing_param", f"参数 {name} 必须为数组", {"param": name})
    if not v and not allow_empty:
        raise EngineeringCalcError("missing_param", f"参数 {name} 不得为空数组", {"param": name})
    out = []
    for i, x in enumerate(v):
        out.append(_to_finite_float(x, f"{name}[{i}]"))
    return out


def _str_list(params, name):
    v = params.get(name)
    if not isinstance(v, list) or not v:
        raise EngineeringCalcError("missing_param", f"参数 {name} 必须为非空字符串数组", {"param": name})
    out = []
    for i, x in enumerate(v):
        if not isinstance(x, str) or not x.strip():
            raise EngineeringCalcError("invalid_param", f"{name}[{i}] 必须为非空字符串", {"param": name})
        out.append(x.strip())
    return out


def _source_status(params, field):
    """读取 <field>_source 与 <field>_verified；缺失即未核实；类型错误显式拒绝。"""
    src = params.get(f"{field}_source")
    ver = params.get(f"{field}_verified")
    if src is not None and not isinstance(src, str):
        raise EngineeringCalcError("invalid_param", f"{field}_source 必须为字符串", {"param": f"{field}_source"})
    if ver is not None and not isinstance(ver, bool):
        raise EngineeringCalcError("invalid_param", f"{field}_verified 必须为 bool", {"param": f"{field}_verified"})
    return (src.strip() if isinstance(src, str) and src.strip() else ""), (ver is True)


def _layers(params):
    layers = params.get("soil_layers")
    if not isinstance(layers, list) or not layers:
        raise EngineeringCalcError("missing_param", "soil_layers 必须为非空分层数组", {"param": "soil_layers"})
    depths, gammas = [], []
    for i, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise EngineeringCalcError("invalid_param", f"soil_layers[{i}] 必须为对象", {"param": "soil_layers"})
        t = _to_finite_float(lay.get("thickness_m"), f"soil_layers[{i}].thickness_m")
        g = _to_finite_float(lay.get("unit_weight_kN_m3"), f"soil_layers[{i}].unit_weight_kN_m3")
        if t <= 0 or g <= 0:
            raise EngineeringCalcError("param_not_positive", f"soil_layers[{i}] thickness/unit_weight 必须为正", {"param": "soil_layers"})
        depths.append(t)
        gammas.append(g)
    return depths, gammas


def _stages(params):
    stages = params.get("construction_stages")
    if not isinstance(stages, list) or not stages:
        raise EngineeringCalcError("missing_param", "construction_stages 必须为非空工况数组", {"param": "construction_stages"})
    out = []
    for i, st in enumerate(stages):
        if not isinstance(st, dict):
            raise EngineeringCalcError("invalid_param", f"construction_stages[{i}] 必须为对象", {"param": "construction_stages"})
        name = st.get("name")
        dep = st.get("excavation_depth_m")
        sup = st.get("support_state")
        wat = st.get("water_state")
        if not isinstance(name, str) or not name.strip():
            raise EngineeringCalcError("missing_param", f"construction_stages[{i}].name 必填", {"param": "construction_stages"})
        dep_f = _to_finite_float(dep, f"construction_stages[{i}].excavation_depth_m")
        if dep_f < 0:
            raise EngineeringCalcError("param_negative", f"construction_stages[{i}].excavation_depth_m 不得为负（深度向下正）", {"param": "construction_stages"})
        for nm, vv in (("support_state", sup), ("water_state", wat)):
            if not isinstance(vv, str) or not vv.strip():
                raise EngineeringCalcError("missing_param", f"construction_stages[{i}].{nm} 必填", {"param": "construction_stages"})
        out.append({"name": name.strip(), "excavation_depth_m": dep_f, "support_state": sup.strip(), "water_state": wat.strip()})
    if not any(s["excavation_depth_m"] > 0 for s in out):
        raise EngineeringCalcError("param_not_positive", "construction_stages 最大开挖深度必须为正", {"param": "construction_stages"})
    return out


def _require_stage_order(stages):
    names = [s["name"] for s in stages]
    if len(set(names)) != len(names):
        raise EngineeringCalcError("param_out_of_range", "construction_stages 工况名不得重复", {"param": "construction_stages"})
    for i in range(1, len(stages)):
        if stages[i]["excavation_depth_m"] < stages[i - 1]["excavation_depth_m"]:
            raise EngineeringCalcError("param_out_of_range", f"开挖深度须单调不减：第{i}工况断序（{stages[i-1]['name']}→{stages[i]['name']}）", {"param": "construction_stages"})


# ---------------------------------------------------------------- S86 契约校核
def pit_integration_contract(params: dict) -> CalcResult:
    reject_unknown(params, {
        "soil_layers", "soil_source", "soil_verified",
        "groundwater_depth_m", "groundwater_source", "groundwater_verified",
        "surcharge_kPa", "surcharge_source", "surcharge_verified",
        "adjacent_conditions", "adjacent_source", "adjacent_verified",
        "redline_clearance_m", "redline_source", "redline_verified",
        "excavation_depth_m", "construction_stages",
    })
    depths, gammas = _layers(params)
    gw = req_finite(params, "groundwater_depth_m")
    if gw < 0:
        raise EngineeringCalcError("param_negative", "groundwater_depth_m 不得为负（深度向下正）", {"param": "groundwater_depth_m"})
    q = non_negative(params, "surcharge_kPa")
    stages = _stages(params)
    _require_stage_order(stages)
    total_depth = sum(depths)
    soil_src, soil_ver = _source_status(params, "soil")
    gw_src, gw_ver = _source_status(params, "groundwater")
    q_src, q_ver = _source_status(params, "surcharge")
    adj_src, adj_ver = _source_status(params, "adjacent")
    red_src, red_ver = _source_status(params, "redline")
    adj = _str_list(params, "adjacent_conditions")
    clearance = positive(params, "redline_clearance_m")
    if "excavation_depth_m" in params:
        top_depth = req_finite(params, "excavation_depth_m")
        if top_depth <= 0:
            raise EngineeringCalcError("param_not_positive", "excavation_depth_m 必须为正数", {"param": "excavation_depth_m"})
        if abs(top_depth - stages[-1]["excavation_depth_m"]) > 1e-9:
            raise EngineeringCalcError("param_conflict", f"顶层 excavation_depth_m={top_depth} 与末工况 {stages[-1]['excavation_depth_m']} 不一致", {"param": "excavation_depth_m"})

    pending = []
    if not soil_ver or not soil_src:
        pending.append("土层参数来源/核实状态缺失→待核，依赖它的侧压力与稳定结论阻断")
    if not gw_ver or not gw_src:
        pending.append("地下水位来源/核实状态缺失→待核，水土分算口径阻断")
    if not q_ver or not q_src:
        pending.append("地表超载来源/核实状态缺失→待核，超载取值阻断")
    if not adj_ver or not adj_src:
        pending.append("周边建筑管线条件来源/核实状态缺失→待核，变形与邻近影响结论阻断")
    if not red_src:
        pending.append("场地红线净距来源缺失→待核，平面布置结论阻断")
    elif not red_ver:
        pending.append("场地红线净距来源未核实(redline_verified 非 True)→待核，平面布置结论阻断")
    # 红线净距 0.5 倍坑深为未核筛查线（非规范限值）：小于该线只标待核，不写成规范硬判。
    if clearance < 0.5 * stages[-1]["excavation_depth_m"]:
        pending.append("红线净距小于坑深一半筛查线（系数待核）→待核，平面布置与支护结构关系须专项复核")
    if total_depth < stages[-1]["excavation_depth_m"]:
        raise EngineeringCalcError("param_out_of_range", "分层总厚小于最大开挖深度，层界未覆盖坑底", {"param": "soil_layers"})

    sigma = sum(d * g for d, g in zip(depths, gammas))
    water_press = _GAMMA_W * max(0.0, total_depth - gw) if gw < total_depth else 0.0
    assumptions = [
        "契约校核只验输入完整性与量纲口径，不给出支护安全结论；正式设计须按 JGJ 120-2012 分层复核（条文待核）。",
        "深度向下正（m），重度 kN/m3，超载 kPa；土层厚与总深度口径一致，分层单调递增由逐层正厚度保证。",
        "周边、红线与工况序列须来自项目事实；合成示例来源不得当作真实地勘结论。",
    ] + (["待核项（%d）：" % len(pending) + "；".join(pending)] if pending else ["全部关键输入来源与核实状态齐全。"])

    # 待核与通过绑定：只要存在 pending 项，校核必有一项显式失败，passed 不得单独读作就绪。
    from .base import CheckItem as _CI2
    pending_check = _CI2(
        "待核项（来源/筛查线）", 0.0 if pending else 1.0, 1.0, "项",
        0.0 if pending else 1.0, not pending,
        ("待核项存在，fail-closed（禁止以999利用率表示）" if pending else ""),
    )
    checks = [
        check_ge("分层覆盖深度比（总厚/最大开挖深度）", ratio_or_fail(total_depth, stages[-1]["excavation_depth_m"], "最大开挖深度"), 1.0, "-"),
        check_le("地下水深度与总厚比", ratio_or_fail(gw, total_depth, "土层总厚"), 1.0, "-"),
        check_ge("已核实来源项数", float(sum(1 for ok in (
            (soil_ver and soil_src), (gw_ver and gw_src), (q_ver and q_src), (adj_ver and adj_src), (red_ver and red_src)
        ) if ok)), 5.0, "项"),
        check_ge("红线来源项数", 1.0 if (red_src and red_ver) else 0.0, 1.0, "项"),
        pending_check,
    ]
    return CalcResult(
        "safety.pit_integration_contract", "safety", "基坑输入契约与来源校核",
        REFS,
        assumptions,
        copy.deepcopy(params),
        {
            "soil_total_thickness_m": total_depth,
            "sigma_v_kPa": sigma,
            "water_pressure_at_base_kPa": water_press,
            "stage_count": len(stages),
            "pending_items": list(pending),
            "contract_ready": not pending,
        },
        checks,
    )


# ---------------------------------------------------------------- S93 方案筛选
# S93 实调绑定：必须绑定 S86 契约通过结论 + 逐工况真实参数实调；旧自报格式仅记未验证，不进可行。
_SIEVE_ALLOWED_TOP = {
    "required_stages", "schemes", "contract_params", "contract_result",
    # 旧顶层二字段来源（已废止）：仅兼容解析为未验证记录，绝不据此授予可行
    "soil_source", "soil_verified", "groundwater_source", "groundwater_verified",
}
_PIT_CALC_PREFIXES = ("safety.pit_", "safety.excavation_", "safety.slope_", "safety.cantilever_",
                      "safety.soil_nail_", "safety.gravity_", "safety.confined_")
_PENDING_KEYS = ("pending_items", "width_ratio_pending", "lock_pending", "contract_ready")
# 筛查级计算器白名单：以 WD-01 分类为准（危大基坑路由），含既有坑类与 pit_*；
# 仅 pit_integration/sieving/index 自身三项为编排类，不得充当逐工况设计计算。
_SIEVE_DESIGN_EXCLUDE = {
    "safety.pit_integration_contract", "safety.pit_integration_sieving", "safety.pit_integration_index",
}
# 深度可绑定字段（有明确映射才校验）：任一出现时须与契约工况 excavation_depth_m 一致。
# support_level_depth_m 为支撑层标高（小于开挖深度，见 pit_support strut_assembly:922），
# 语义与开挖深度不同，不得等值比对，故不列入。
_DEPTH_FIELDS = ("excavation_depth_m", "slope_height_m")
# 分类与覆盖：按 calc_id 前缀归类，缺类控制工况不得只填子集放行
_SUPPORT_PREFIXES = ("safety.pit_support_",)
_WATER_PREFIXES = ("safety.pit_water_", "safety.excavation_dewatering", "safety.confined_water_heave")
_GROUND_PREFIXES = ("safety.pit_ground_", "safety.slope_", "safety.cantilever_", "safety.soil_nail_",
                    "safety.gravity_")


def _calc_family(cid: str) -> str:
    if cid.startswith(_SUPPORT_PREFIXES):
        return "support"
    if any(cid.startswith(p) for p in _WATER_PREFIXES):
        return "water"
    if any(cid.startswith(p) for p in _GROUND_PREFIXES):
        return "ground"
    return "other"


def _claim_pending(call: dict) -> list[str]:
    """R2 待核/阻断核验：results 与顶层同名键机读标志全挂；畸形类型 fail-closed。"""
    flags: list[str] = []
    if not isinstance(call, dict):
        return ["call非法"]
    if "results" in call and not isinstance(call.get("results"), dict):
        flags.append("results非法")
    res = call.get("results") if isinstance(call.get("results"), dict) else {}
    for src, tag in ((res, "results"), (call, "顶层")):
        if "pending_items" in src:
            pi = src.get("pending_items")
            if not isinstance(pi, list) or any(not isinstance(x, str) or not x.strip() for x in pi):
                flags.append(f"{tag}.pending_items非法")
            elif pi:
                flags.append(f"{tag}.pending_items({len(pi)}项)")
        for k in ("width_ratio_pending", "lock_pending"):
            if k in src:
                vv = src.get(k)
                if type(vv) is not bool:
                    flags.append(f"{tag}.{k}非法")
                elif vv is True:
                    flags.append(f"{tag}.{k}")
        if "contract_ready" in src:
            vv = src.get("contract_ready")
            if type(vv) is not bool:
                flags.append(f"{tag}.contract_ready非法")
            elif vv is False:
                flags.append(f"{tag}.contract_ready=false")
        if "blocked_reasons" in src:
            br = src.get("blocked_reasons")
            if not isinstance(br, list) or not br or any(not isinstance(x, str) or not x.strip() for x in br):
                flags.append(f"{tag}.blocked_reasons非法/空")
            else:
                flags.append(f"{tag}.blocked_reasons({len(br)}项)")
    return sorted(set(flags))


def _claim_structure_errors(call: dict) -> list[str]:
    """R1 结构：results 非空 dict + checks 非空 list（每项 dict 含 bool passed）。"""
    errs: list[str] = []
    if not isinstance(call, dict):
        return ["call非对象"]
    res = call.get("results")
    if not isinstance(res, dict) or not res:
        errs.append("results缺失或为空")
    checks = call.get("checks")
    if not isinstance(checks, list) or not checks:
        errs.append("checks缺失或为空")
    else:
        for j, c in enumerate(checks):
            if not isinstance(c, dict):
                errs.append(f"checks[{j}]非对象")
            elif "passed" not in c or not isinstance(c.get("passed"), bool):
                errs.append(f"checks[{j}].passed非bool")
            elif c.get("passed") is not True:
                errs.append(f"checks[{j}]未通过（以checks为准淘汰）")
    return errs


def _pending_flags(res: dict) -> list[str]:
    flags: list[str] = []
    if not isinstance(res, dict):
        return ["results非法"]
    for k in tuple(_PENDING_KEYS) + ("blocked_reasons",):
        if k not in res:
            continue
        v = res.get(k)
        if k == "pending_items":
            if not isinstance(v, list) or any(not isinstance(x, str) or not x.strip() for x in v):
                flags.append("pending_items非法")
            elif v:
                flags.append(f"pending_items({len(v)}项)")
        elif k == "contract_ready":
            if type(v) is not bool:
                flags.append("contract_ready非法")
            elif v is False:
                flags.append("contract_ready=false")
        elif k in ("width_ratio_pending", "lock_pending"):
            if type(v) is not bool:
                flags.append(f"{k}非法")
            elif v is True:
                flags.append(k)
        elif k == "blocked_reasons":
            if not isinstance(v, list) or not v or any(not isinstance(x, str) or not x.strip() for x in v):
                flags.append("blocked_reasons非法/空")
            else:
                flags.append(f"blocked_reasons({len(v)}项)")
    return flags


def _is_finite_number(x) -> bool:
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return False
    try:
        return math.isfinite(float(x))
    except (OverflowError, ValueError):
        return False


def _nested_equal(v, av) -> bool:
    if isinstance(v, bool) or isinstance(av, bool):
        return type(v) is type(av) and v == av
    if _is_finite_number(v) and _is_finite_number(av):
        fv, fav = float(v), float(av)
        return abs(fv - fav) <= max(1e-9, 1e-6 * max(abs(fv), abs(fav)))
    if isinstance(v, float) or isinstance(av, float):
        return False
    if isinstance(v, dict) and isinstance(av, dict):
        if set(v) != set(av):
            return False
        return all(_nested_equal(v[k], av[k]) for k in v)
    if isinstance(v, (list, tuple)) and isinstance(av, (list, tuple)):
        return len(v) == len(av) and all(_nested_equal(x, y) for x, y in zip(v, av))
    if type(v) is not type(av):
        return False
    return v == av


def _result_signature_matches(claimed: dict, actual: dict) -> bool:
    """完整信封签名校验：claimed/actual 均为 CalcResult.to_dict() 形状
    {calc_id, passed, results, checks, ...}（本层不剥 results），全键等值防伪造。"""
    if not isinstance(claimed, dict) or not isinstance(actual, dict):
        return False
    # passed 必须严格为 bool 且等值（bool 与 1/'true' 不得混淆，防 True==1 陷阱）
    if not isinstance(claimed.get("passed"), bool) or not isinstance(actual.get("passed"), bool):
        return False
    if claimed.get("passed") != actual.get("passed") or claimed.get("passed") is not True:
        return False
    if claimed.get("calc_id") != actual.get("calc_id"):
        return False
    cres = claimed.get("results")
    ares = actual.get("results")
    if not isinstance(cres, dict) or not isinstance(ares, dict) or not cres:
        return False
    if set(cres) != set(ares):
        return False
    for k, v in cres.items():
        av = ares[k]
        if not _nested_equal(v, av):
            return False
    if "params" not in claimed or not _nested_equal(claimed.get("params"), actual.get("params")):
        return False
    # checks 名单与 passed 同步核对，防止只改 results 不改 checks 的选择性伪造
    cchecks = claimed.get("checks")
    achecks = actual.get("checks")
    if not isinstance(cchecks, list) or not isinstance(achecks, list) or len(cchecks) != len(achecks) or not achecks:
        return False
    for c, a in zip(cchecks, achecks):
        if not isinstance(c, dict) or not isinstance(a, dict):
            return False
        if c.get("name") != a.get("name") or c.get("passed") is not True or a.get("passed") is not True:
            return False
        for kk in ("actual", "limit", "utilization"):
            cv, av = c.get(kk), a.get(kk)
            if not _is_finite_number(cv) or not _is_finite_number(av):
                return False
            if not _nested_equal(cv, av):
                return False
    return True


def _validate_one_call(call, st, tag, sid, seen_call_keys, registry, wd_ids,
                       contract_stages, contract_by_name, reject_reasons, pending_reasons,
                       unverified_records, _get_calc, _list_calcs, _run_calc):
    if not isinstance(call, dict):
        reject_reasons.append(f"{tag}实调记录格式无效→淘汰")
        return
    cid_raw = call.get("calc_id")
    cid = cid_raw.strip() if isinstance(cid_raw, str) else ""
    if not cid:
        reject_reasons.append(f"{tag}未给calc_id→淘汰")
        return
    dup_key = (sid, st, cid)
    if dup_key in seen_call_keys:
        reject_reasons.append(f"{tag}同方案同ID重复调用{f'{cid}'}→淘汰")
        return
    seen_call_keys.add(dup_key)
    if cid not in registry:
        reject_reasons.append(f"{tag}的calc_id未注册→淘汰")
        return
    if cid in _SIEVE_DESIGN_EXCLUDE:
        # 契约三项为编排类，不得充当逐工况设计计算（旧格式以此冒充的全部作废）
        reject_reasons.append(f"{tag}以编排类{cid}冒充设计计算→淘汰")
        return
    if cid not in wd_ids:
        reject_reasons.append(f"{tag}计算器{cid}不在WD-01基坑适用域（错专业）→淘汰")
        return
    if "results" not in call and "checks" not in call and "params" not in call:
        unverified_records.append(f"{tag}旧格式自报（calc_id={cid}, passed字段={call.get('passed')!r}）未经实调→未验证记录")
        pending_reasons.append(f"{tag}旧格式自报未验证→待核淘汰")
        return
    # 工况绑定：契约工况集须含本工况，stage 字段（若给）须一致
    if not contract_stages or st not in contract_stages:
        reject_reasons.append(f"{tag}不在S86契约工况集（错工况/空契约集）→淘汰")
        return
    cstage = call.get("stage")
    if cstage is not None and (not isinstance(cstage, str) or cstage.strip() != st):
        reject_reasons.append(f"{tag}声称工况{cstage!r}与控制工况不一致（错工况）→淘汰")
        return
    # A 判据深度绑定：params 中可识别深度字段须与契约工况深度一致（容差 1e-6）；
    # 无深度字段的计算器在此声明不可绑定，按工况支撑/水位状态做覆盖门（下文），不能据此放行冒充。
    if "params" in call and call.get("params") is not None and not isinstance(call.get("params"), dict):
        reject_reasons.append(f"{tag}params须为对象→淘汰")
        return
    _cp_d = call.get("params") if isinstance(call.get("params"), dict) else {}
    _cst = contract_by_name.get(st) or {}
    _cdepth = _cst.get("excavation_depth_m")
    if _cp_d and not _is_finite_number(_cdepth):
        reject_reasons.append(f"{tag}契约工况深度缺失/非有限，无法绑定→淘汰")
        return
    if _cp_d and _is_finite_number(_cdepth):
        _bad_depth = False
        for _df in _DEPTH_FIELDS:
            if _df in _cp_d:
                _v = _cp_d[_df]
                if not _is_finite_number(_v) or abs(float(_v) - float(_cdepth)) > 1e-6:
                    reject_reasons.append(f"{tag}参数{_df}={_v!r}与契约深度{_cdepth:g}m不一致（错深度）→淘汰")
                    _bad_depth = True
                    break
        if _bad_depth:
            return
    # 旧格式（仅 calc_id+passed、无两袋）先记未验证再淘汰：兼容只留痕，绝不授予可行
    if "results" not in call and "checks" not in call and "params" not in call:
        unverified_records.append(f"{tag}旧格式自报（calc_id={cid}, passed字段={call.get('passed')!r}）未经实调→未验证记录")
        pending_reasons.append(f"{tag}旧格式自报未验证→待核淘汰")
        return
    # R1/R2 先于实调：任一结构缺失/任一check未过/pending非空即淘汰，与自报passed不一致以checks为准
    struct_errs = _claim_structure_errors(call)
    pend_claim = _claim_pending(call)
    if struct_errs:
        for e in struct_errs:
            reject_reasons.append(f"{tag}{e}→淘汰")
        return
    if pend_claim:
        pending_reasons.append(f"{tag}待核标志{pend_claim}，不得以passed推断通过→待核淘汰")
        return
    if call.get("passed") is not True:
        reject_reasons.append(f"{tag}声称passed非True（{call.get('passed')!r}）→淘汰")
        return
    cparams = call.get("params")
    cres_claim = call.get("results")
    has_params = isinstance(cparams, dict) and bool(cparams)
    has_claim = isinstance(cres_claim, dict) and bool(cres_claim)
    if has_params:
        # A 路：真实参数实调复算（不信任何自报 passed）
        try:
            actual = _run_calc(cid, dict(cparams))
        except EngineeringCalcError as exc:
            reject_reasons.append(f"{tag}实调被拒（{exc.code}）→淘汰")
            return
        adict = actual.to_dict()
        if adict.get("passed") is not True:
            reject_reasons.append(f"{tag}实调未通过→淘汰")
            return
        # 机读待核标志非空不得读作设计通过（全挂声明）
        pend = _pending_flags(adict.get("results") or {})
        if pend:
            pending_reasons.append(f"{tag}实调结果含待核标志{pend}，筛查级不得冒充设计通过→待核")
            return
        if has_claim and not _result_signature_matches(call, adict):
            reject_reasons.append(f"{tag}声称结果与实调不一致（伪造/篡改）→淘汰")
            return
        # 实调通过项登记：仅实际复算成功且过门禁的调用可作为族覆盖来源
        return cid
    if has_claim:
        # B 路：仅给结果信封时独立复算签名——无参数不可复算，记未验证不授予可行
        unverified_records.append(f"{tag}仅给结果未给params不可复现→未验证记录")
        pending_reasons.append(f"{tag}缺实调参数不可复现→待核")
        return
    # 旧格式兼容：仅 {calc_id, passed} 自报。明确记未验证，绝不授予可行，且不循环调度 sieving 自身
    unverified_records.append(f"{tag}旧格式自报（calc_id={cid}, passed字段={call.get('passed')!r}）未经实调→未验证记录")
    pending_reasons.append(f"{tag}旧格式自报未验证→待核淘汰")



def pit_integration_sieving(params: dict) -> CalcResult:
    reject_unknown(params, _SIEVE_ALLOWED_TOP)
    required = _str_list(params, "required_stages")
    if len(set(required)) != len(required):
        raise EngineeringCalcError("param_out_of_range", "required_stages 不得重复", {"param": "required_stages"})
    schemes_in = params.get("schemes")
    if not isinstance(schemes_in, list) or not schemes_in:
        raise EngineeringCalcError("missing_param", "schemes 必须为非空方案数组", {"param": "schemes"})

    # --- S86 契约绑定：优先用 contract_params 实调；仅 contract_result 时只允许签名复核且不得自证无来源 ---
    contract_pending: list[str] = []
    contract_verified = False
    contract_params = params.get("contract_params")
    contract_result = params.get("contract_result")
    if contract_params is not None:
        if not isinstance(contract_params, dict):
            raise EngineeringCalcError("invalid_param", "contract_params 必须为对象", {"param": "contract_params"})
        try:
            cres = pit_integration_contract(dict(contract_params))
        except EngineeringCalcError as exc:
            raise EngineeringCalcError("invalid_param", f"S86契约实调拒绝：{exc}", {"param": "contract_params"}) from exc
        cdict = cres.to_dict()
        contract_pending = _pending_flags(cdict.get("results") or {})
        contract_verified = bool(cdict.get("passed")) and not contract_pending and (cdict.get("results") or {}).get("contract_ready") is True
        if contract_result is not None:
            if not isinstance(contract_result, dict) or not _result_signature_matches(contract_result, cdict):
                contract_pending.append("contract_result与实调契约结果不一致→待核")
                contract_verified = False
        # 契约工况须覆盖全部 required_stages（错工况绑定阻断）
        cstages = {s.get("name").strip() for s in (contract_params.get("construction_stages") or []) if isinstance(s, dict) and isinstance(s.get("name"), str)}
        missing_stages = [st for st in required if st not in cstages]
        if missing_stages:
            contract_pending.append(f"契约工况未覆盖控制工况{ missing_stages }→待核")
            contract_verified = False
    elif contract_result is not None:
        # 无参数的外部契约结果不可独立复现：仅作未验证记录，不授予可行（杜绝自报 passed）
        contract_pending.append("仅给contract_result无contract_params不可复现→未验证，不授予可行")
    else:
        contract_pending.append("缺S86契约绑定（contract_params）→未验证，不授予可行")
    if any(k in params for k in ("soil_source", "soil_verified", "groundwater_source", "groundwater_verified")):
        contract_pending.append("旧顶层二字段来源已废止，仅兼容记未验证，不授予可行")

    from .registry import get_calculator as _get_calc, list_calculators as _list_calcs, run_calculation as _run_calc
    registry = {r["calc_id"]: r for r in _list_calcs()}
    hazardous_node = registry.get("safety.hazardous_classifier")
    # 适用域：WD-01 路由登记的基坑计算（以 taxonomy WD-01 为准）， excludes 编排三项与非基坑专业
    from ...standards.taxonomy import get_node as _get_node
    wd_ids = set(_get_node("WD-01").calc_ids) - _SIEVE_DESIGN_EXCLUDE

    rows, feasible_ids = [], []
    seen_scheme_ids: set[str] = set()
    seen_call_keys: set[tuple[str, str, str]] = set()  # (scheme去重另行) 同方案同工况同停用重复亦拒，见下
    for i, s in enumerate(schemes_in):
        if not isinstance(s, dict):
            raise EngineeringCalcError("invalid_param", f"schemes[{i}] 必须为对象", {"param": "schemes"})
        sid = s.get("scheme_id")
        eng = s.get("quantity_m3")
        dur = s.get("duration_d")
        cond = s.get("construction_condition")
        if not isinstance(sid, str) or not sid.strip():
            raise EngineeringCalcError("missing_param", f"schemes[{i}].scheme_id 必填", {"param": "schemes"})
        sid = sid.strip()
        if sid in seen_scheme_ids:
            raise EngineeringCalcError("param_out_of_range", f"schemes scheme_id 重复：{sid}", {"param": "schemes"})
        seen_scheme_ids.add(sid)
        for nm, vv in (("quantity_m3", eng), ("duration_d", dur)):
            if vv is not None:
                fv = _to_finite_float(vv, f"schemes[{i}].{nm}")
                if fv < 0:
                    raise EngineeringCalcError("invalid_param", f"schemes[{i}].{nm} 须为非负有限数值或缺省", {"param": "schemes"})
        if cond is not None and (not isinstance(cond, str)):
            raise EngineeringCalcError("invalid_param", f"schemes[{i}].construction_condition 须为字符串", {"param": "schemes"})
        calls = s.get("stage_calls")
        if calls is None:
            calls = {}
        if not isinstance(calls, dict) or not calls:
            raise EngineeringCalcError("missing_param", f"schemes[{i}].stage_calls 必须为非空逐工况实调对象", {"param": "schemes"})
        extra_stages = [k for k in calls if k not in required]
        # 多余工况不直接抛错（保留兼容），但逐项标注未验证并计入待核

        reject_reasons: list[str] = []
        pending_reasons: list[str] = []
        unverified_records: list[str] = []
        validated_families: dict[str, set[str]] = {}
        if contract_pending:
            pending_reasons.extend(contract_pending)
        # 契约工况索引：名称→深度/支撑/水位状态（逐工况绑定依据，缺契约时为空）
        contract_by_name: dict[str, dict] = {}
        _dup_stage_names: list[str] = []
        if isinstance(contract_params, dict):
            for _x in (contract_params.get("construction_stages") or []):
                if isinstance(_x, dict) and isinstance(_x.get("name"), str):
                    _nm = _x["name"].strip()
                    if _nm in contract_by_name and _nm not in _dup_stage_names:
                        _dup_stage_names.append(_nm)
                    contract_by_name[_nm] = _x
        if _dup_stage_names:
            pending_reasons.append(f"契约工况名去空白后重复{_dup_stage_names}→待核")
            contract_verified = False
        contract_stages = set(contract_by_name)
        for est in extra_stages:
            unverified_records.append(f"额外工况{est}不在required_stages→未验证记录")
            pending_reasons.append(f"额外未验证工况{est}不在required_stages→待核（不得视为已验证）")
        # B 判据：同方案内 (calc_id, params签名) 跨工况逐字重复标记（duplicate_call_groups 机读）
        import hashlib as _hl, json as _json
        sig_groups: dict[str, list[str]] = {}
        def _norm_sig(v):
            if isinstance(v, bool) or v is None or isinstance(v, str):
                return v
            if isinstance(v, (int, float)):
                return float(v)
            if isinstance(v, dict):
                return {str(k): _norm_sig(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [_norm_sig(x) for x in v]
            return str(v)
        for _st, _cl in (calls or {}).items():
            _lst = _cl if isinstance(_cl, list) else ([_cl] if isinstance(_cl, dict) else [])
            for _one in _lst:
                if isinstance(_one, dict):
                    _cp = _one.get("params")
                    _cid = _one.get("calc_id")
                    if isinstance(_cp, dict) and isinstance(_cid, str):
                        try:
                            _sig = _hl.sha256(_json.dumps(["sig", _cid.strip(), _norm_sig(_cp)], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()[:12]
                        except (ValueError, TypeError):
                            pending_reasons.append(f"工况{_st}调用参数含非有限/非法签名值→待核")
                            continue
                        sig_groups.setdefault(_sig, []).append(str(_st))
        duplicate_call_groups = []
        for _sig, _sts in sorted(sig_groups.items()):
            _uniq = sorted(set(_sts))
            if len(_uniq) > 1:
                duplicate_call_groups.append({"signature": _sig, "stages": _uniq, "kind": "cross_stage"})
                pending_reasons.append(f"同方案跨工况重复签名{duplicate_call_groups[-1]}（同结果冒充多工况）→待核淘汰")
            elif len(_sts) > 1:
                duplicate_call_groups.append({"signature": _sig, "stages": _uniq, "kind": "same_stage_repeat"})
                pending_reasons.append(f"同工况重复调用签名{duplicate_call_groups[-1]}（同工况语义重复）→待核淘汰")

        for st in required:
            tag = f"工况{st}"
            if st not in calls:
                reject_reasons.append(f"{tag}无实调记录→淘汰")
                continue
            _raw_calls = calls[st]
            _call_list = _raw_calls if isinstance(_raw_calls, list) else [_raw_calls]
            if not _call_list:
                reject_reasons.append(f"{tag}实调记录为空→淘汰")
                continue
            for _ci, call in enumerate(_call_list):
                _valid_cid = _validate_one_call(call, st, tag, sid, seen_call_keys, registry, wd_ids,
                                                contract_stages, contract_by_name, reject_reasons, pending_reasons,
                                                unverified_records, _get_calc, _list_calcs, _run_calc)
                if isinstance(_valid_cid, str) and _valid_cid in wd_ids:
                    validated_families.setdefault(st, set()).add(_calc_family(_valid_cid))
            continue
        # 覆盖门（逐工况）：每工况按其支撑/水位状态单独要求对应族校核；
        # 单一调用无法同时满足同工况支撑+水时显式待核（或在该工况下追加多项调用，见 calls 列表支持）。
        contract_gw = (contract_params or {}).get("groundwater_depth_m") if isinstance(contract_params, dict) else None
        families_present: set[str] = set()
        per_stage_families: dict[str, set[str]] = {}
        for _st in required:
            _fams = set(validated_families.get(_st, set()))
            per_stage_families[_st] = _fams
            families_present |= _fams
        # 状态字典（逐工况受力匹配，禁止以并集或单项冒充）：
        # support_state: none/无 → 无支撑要求；strut/strutted/支撑/已装撑 → 须 support 族；
        #   cast/cast_removed/permanent/回筑/拆撑后 → 回筑永久受力，须 support 围檩冠梁装拆族或 ground 永久结构族，
        #   边坡单项不得冒充回筑校核。
        # water_state: dry/无水 仅当水位深于坑深（gw>=坑深）才无降水要求；
        #   dry+浅水位（gw<坑深）为自相矛盾，必须要求 water 族或待核，禁止以 dry 自报豁免；
        #   dewatered/降水/疏干/减压 一律须 water 族。未知状态（拼错/未声明）一律待核，禁止拼错放行。
        _SUP_NEED = {"strut", "strutted", "支撑", "已装撑", "installed", "braced"}
        _CAST_NEED = {"cast", "cast_removed", "permanent", "回筑", "拆撑后", "removed"}
        _SUP_NONE = {"none", "无", "no_support"}
        _WET_NEED = {"dewatered", "降水", "疏干", "减压", "wet", "dewatering"}
        _WET_DRY = {"dry", "无水"}
        for _st in required:
            _cst = contract_by_name.get(_st) or {}
            _sup = str(_cst.get("support_state") or "").strip().lower()
            _wat = str(_cst.get("water_state") or "").strip().lower()
            _depth_st = _cst.get("excavation_depth_m")
            _shallow = (_is_finite_number(contract_gw) and _is_finite_number(_depth_st)
                        and float(contract_gw) < float(_depth_st))
            _unknown_sup = _sup not in _SUP_NEED and _sup not in _CAST_NEED and _sup not in _SUP_NONE
            _unknown_wat = _wat not in _WET_NEED and _wat not in _WET_DRY and _wat != ""
            _need_sup = _sup in _SUP_NEED
            _need_cast = _sup in _CAST_NEED
            # dry 只在不浅水时豁免；浅水位恒要求 water（矛盾待核）；未知水状态恒待核
            _need_wat = (_wat in _WET_NEED) or _shallow or _unknown_wat or _wat == ""
            _fams = per_stage_families.get(_st, set())
            _missing: list[str] = []
            if _need_sup and "support" not in _fams:
                _missing.append("support族（支撑受力）")
            if _need_cast and not (_fams & {"support", "ground"}):
                _missing.append("回筑永久受力校核（support装拆或ground永久结构，边坡单项不算）")
            elif _need_cast and "ground" in _fams and "support" not in _fams:
                # 仅地面/边坡族不足以证明回筑拆撑受力路径，须装拆族
                _missing.append("support装拆族（回筑拆撑路径）")
            if _need_wat and "water" not in _fams:
                _missing.append("water族（降水）")
            if _unknown_sup:
                _missing.append(f"未知支撑状态{_sup!r}待核（拼错/未声明不得放行）")
            if _unknown_wat:
                _missing.append(f"未知水状态{_wat!r}待核（拼错/未声明不得放行）")
            if _wat in _WET_DRY and _shallow and "water" not in _fams:
                _missing.append("dry自报与浅水位矛盾（gw<坑深时dry不豁免，须water族或待核）")
            if _missing:
                pending_reasons.append(f"工况{_st}（支撑={_sup or '未声明'},水位={_wat or '未声明'}）缺{_missing}→待核（逐工况受力不匹配，禁止并集凑数）")
        missing_dims = []
        if eng is None:
            missing_dims.append("工程量")
        if dur is None:
            missing_dims.append("工期")
        cond_clean = cond.strip() if isinstance(cond, str) else ""
        if not cond_clean:
            missing_dims.append("施工条件")
        feasible = not reject_reasons and not pending_reasons and contract_verified
        # scope：仅实际成功验证的族计入；非可行方案不得标 multi_family
        _real_families = {f for f in families_present if f != "other"}
        scope = "multi_family" if feasible and len(_real_families) >= 2 else "single_item_only"
        if feasible:
            feasible_ids.append(sid)
        row_reasons = reject_reasons + pending_reasons
        rows.append({
            "scheme_id": sid,
            "feasible": feasible,
            "scope": scope,
            "stage_families": {k: sorted(v) for k, v in per_stage_families.items()},
            "check_families": sorted(families_present),
            "duplicate_call_groups": duplicate_call_groups,
            "reject_reasons": row_reasons,
            "unverified_records": unverified_records,
            "missing_dimensions": missing_dims,
            "quantity_m3": float(eng) if eng is not None else None,
            "duration_d": float(dur) if dur is not None else None,
            "construction_condition": cond_clean or None,
        })

    ranked = sorted(
        [r for r in rows if r["feasible"] and not r["missing_dimensions"]],
        key=lambda r: (r["quantity_m3"], r["duration_d"], r["scheme_id"]),
    )
    ordered_ids = [r["scheme_id"] for r in ranked]
    checks = [
        check_ge("可行方案数", float(len(feasible_ids)), 1.0, "个"),
        check_ge("S86契约已核实", 1.0 if contract_verified else 0.0, 1.0, "项"),
    ]
    assumptions = [
        "实调绑定：逐工况须给真实 params 由本函数复算（A路），或给可复算的结果签名（B路无参数仅记未验证）；旧格式 {calc_id,passed} 自报仅记未验证记录，绝不授予可行，不循环调度 sieving 自身。",
        "深度绑定（A判据）：params 中可识别开挖深度字段（excavation_depth_m/slope_height_m）须与契约工况 excavation_depth_m 一致，不一致按错深度淘汰；support_level_depth_m 为支撑层标高（小于开挖深度）语义不同，不参与等值比对；无深度字段的计算器声明不可绑定，须由覆盖门与重复签名门把关。",
        "重复签名（B判据）：同方案内 (calc_id, params) 签名跨工况逐字重复即待核淘汰，并以 duplicate_call_groups 机读列示；单项结果不得冒充多工况分别校核。",
        "覆盖门（逐工况）：每工况按其 support_state/water_state 受力状态单独要求对应族实质校核（none 无支撑要求、strut 须 support 族、cast 回筑须 support 装拆或 ground 永久结构且边坡单项不算、dewatered 或水位在坑深以上须 water 族；dry 仅当水位深于坑深才豁免，dry+浅水位为矛盾待核/须 water，未知状态拼错/未声明一律待核），不得以全方案并集错位通过；单一调用无法同时满足同工况多族需求时显式待核，或在该工况下追加多项调用（stage_calls 值可为列表）。feasible 行以 stage_families 逐工况外显、scope=multi_family/single_item_only 外显（仅一种族不得标 multi_family），无法完整分析时明示仅单项校核；feasible 含义以本 assumptions 四条（实调绑定/深度绑定/重复签名/覆盖门）为准，不得读作单项校核完整性断言。",
        "适用域：仅 WD-01 基坑计算（taxonomy WD-01 登记）可充当逐工况设计计算；编排类 contract/sieving/index 三项与非基坑专业一律淘汰。",
        "passed 全挂：结果含 pending_items/width_ratio_pending/lock_pending/contract_ready=false 任一机读待核标志时，不得以 passed 推断整项通过，标待核淘汰；筛查级通过不冒充正式设计签认（条文待核）。",
        "仅对工况实调核验通过且工程量、工期、施工条件完整的方案排序。按工程量、工期、方案编号依次升序，缺项的可行方案单列，不自动报价。",
        "筛选输入须绑定已核 S86 契约（contract_params 实调通过且覆盖全部 required_stages）；缺契约或契约待核则全部待核，不给出可行结论。",
    ]
    return CalcResult(
        "safety.pit_integration_sieving", "safety", "基坑方案控制工况筛选与比选",
        REFS,
        assumptions,
        copy.deepcopy(params),
        {
            "required_stages": required,
            "scheme_rows": rows,
            "feasible_scheme_ids": feasible_ids,
            "ranked_scheme_ids": ordered_ids,
            "unranked_scheme_ids": [r["scheme_id"] for r in rows if r["feasible"] and r["missing_dimensions"]],
            "contract_verified": contract_verified,
            "contract_pending": contract_pending,
        },
        checks,
    )


# ---------------------------------------------------------------- S94 索引与图示边界
def pit_integration_index(params: dict) -> CalcResult:
    reject_unknown(params, {
        "calc_records", "drawing_class", "is_construction_drawing",
        "resource_plan_source",
    })
    records = params.get("calc_records")
    if not isinstance(records, list) or not records:
        raise EngineeringCalcError("missing_param", "calc_records 必须为非空计算索引数组", {"param": "calc_records"})
    dclass = req_str(params, "drawing_class")
    if dclass not in ("section_sketch", "plan_sketch", "support_sketch", "monitoring_sketch"):
        raise EngineeringCalcError("param_out_of_range", "drawing_class 须为剖面/平面/支撑/监测示意之一", {"param": "drawing_class"})
    is_construction = params.get("is_construction_drawing")
    if is_construction is not True and is_construction is not False:
        raise EngineeringCalcError("missing_param", "is_construction_drawing 必须显式为 bool", {"param": "is_construction_drawing"})
    src = params.get("resource_plan_source")
    if not isinstance(src, str) or not src.strip():
        raise EngineeringCalcError("missing_param", "resource_plan_source 必填（资源计划来源）", {"param": "resource_plan_source"})

    from .registry import list_calculators as _list_calcs2
    registered = {x["calc_id"]: x["gb_codes"] for x in _list_calcs2()}
    out_of_scope = []
    unregistered = []
    indexed = []
    seen_records = set()
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            raise EngineeringCalcError("invalid_param", f"calc_records[{i}] 必须为对象", {"param": "calc_records"})
        cid = r.get("calc_id")
        stage = r.get("stage")
        source = r.get("source_ref")
        if not isinstance(cid, str) or not cid.strip():
            raise EngineeringCalcError("missing_param", f"calc_records[{i}].calc_id 必填", {"param": "calc_records"})
        if not isinstance(stage, str) or not stage.strip():
            raise EngineeringCalcError("missing_param", f"calc_records[{i}].stage 必填", {"param": "calc_records"})
        if not isinstance(source, str) or not source.strip():
            raise EngineeringCalcError("missing_param", f"calc_records[{i}].source_ref 必填（来源可追溯）", {"param": "calc_records"})
        key = (cid.strip(), stage.strip(), source.strip())
        if key in seen_records:
            raise EngineeringCalcError("invalid_param", f"calc_records[{i}] 索引重复", {"param": "calc_records"})
        seen_records.add(key)
        indexed.append({"calc_id": cid.strip(), "stage": stage.strip(), "source_ref": source.strip()})
        if cid.strip() not in registered:
            unregistered.append(cid.strip())
        elif "WD-01" not in registered[cid.strip()]:
            out_of_scope.append(cid.strip())

    # 施工图边界以显式失败项表达：is_construction 为真时构造必不通过的下限校核（非恒真、非绕限值常数）。
    from .base import CheckItem as _CI
    construction_check = _CI(
        "正式施工图输出（示意边界）",
        0.0 if is_construction else 1.0, 1.0, "-", 0.0 if is_construction else 1.0,
        not is_construction,
        ("is_construction_drawing=True 固定 fail-closed（禁止以999利用率表示）" if is_construction else ""),
    )
    checks = [
        construction_check,
        check_ge("索引记录数", float(len(indexed)), 1.0, "条"),
        check_ge("已注册索引项数", float(len(indexed) - len(unregistered)), float(len(indexed)), "条"),
        check_ge("基坑专业索引项数", float(len(indexed) - len(unregistered) - len(out_of_scope)), float(len(indexed)), "条"),
    ]
    assumptions = [
        "示意图（剖面/平面/支撑/监测）固定标注非施工图，正式施工图不在本模块输出；is_construction_drawing=True 时校核必不通过。",
        "索引只透传输入给定的 calc_id/工况/来源：未注册 calc_id 在合并注册后由 list_calculators 校验，本项只保证字段完整与可追溯（条文待核）。",
        "资源计划只引用给定来源，不在本模块新造工程量或工期。",
    ]
    return CalcResult(
        "safety.pit_integration_index", "safety", "基坑计算书索引与示意边界",
        REFS,
        assumptions,
        copy.deepcopy(params),
        {
            "indexed_records": indexed,
            "unregistered_calc_ids": unregistered,
            "out_of_scope_calc_ids": out_of_scope,
            "drawing_class": dclass,
            "is_construction_drawing": bool(is_construction),
            "resource_plan_source": src.strip(),
        },
        checks,
    )


PIT_CALCS = [
    ("safety.pit_integration_contract", "safety", ["WD-01", "GB50300-01"], REFS, "基坑输入契约与来源校核",
     ["soil_layers", "groundwater_depth_m", "surcharge_kPa", "adjacent_conditions", "redline_clearance_m", "construction_stages"], pit_integration_contract),
    ("safety.pit_integration_sieving", "safety", ["WD-01", "GB50300-01-03"], REFS, "基坑方案控制工况筛选与比选",
     ["required_stages", "schemes", "contract_params"], pit_integration_sieving),
    ("safety.pit_integration_index", "safety", ["WD-01", "GB50300-01-03"], REFS, "基坑计算书索引与示意边界",
     ["calc_records", "drawing_class", "is_construction_drawing", "resource_plan_source"], pit_integration_index),
]

__all__ = ["PIT_CALCS", "pit_integration_contract", "pit_integration_sieving", "pit_integration_index"]
