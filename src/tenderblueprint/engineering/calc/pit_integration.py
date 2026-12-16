"""S86/S93/S94 基坑集成契约、方案筛选与成果索引（JGJ 120-2012 + 建办质〔2018〕31号）。

本模块只做输入契约校核、控制工况筛选与索引追溯三件事：
- 契约校核不给出任何支护安全结论；缺来源/未核实标待核并阻断依赖结论；
- 筛选硬约束先于排序，不自动报价、不自动判定最优安全方案；
- 索引只引用输入给定的计算结果，示意图与正式施工图严格分开。

规范条文号未逐项核对原文者标待核（见 assumptions 与手册），筛查口径不冒充正式设计。
"""
from __future__ import annotations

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
)

REFS = ["JGJ 120-2012", "建办质〔2018〕31号"]
_GAMMA_W = 9.81  # kN/m3，静水重度（与既有 pit 计算同口径）


def _num_list(params, name, *, allow_empty=False):
    v = params.get(name)
    if not isinstance(v, list):
        raise EngineeringCalcError("missing_param", f"参数 {name} 必须为数组", {"param": name})
    if not v and not allow_empty:
        raise EngineeringCalcError("missing_param", f"参数 {name} 不得为空数组", {"param": name})
    out = []
    for i, x in enumerate(v):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
            raise EngineeringCalcError("invalid_param", f"{name}[{i}] 必须为有限数值", {"param": name})
        out.append(float(x))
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
    """读取 <field>_source 与 <field>_verified；缺失即未核实。返回 (source, verified)。"""
    src = params.get(f"{field}_source")
    ver = params.get(f"{field}_verified")
    if ver is not None and not isinstance(ver, bool):
        raise EngineeringCalcError("invalid_param", f"{field}_verified 必须为 bool", {"param": f"{field}_verified"})
    return (src.strip() if isinstance(src, str) and src.strip() else ""), bool(ver)


def _layers(params):
    layers = params.get("soil_layers")
    if not isinstance(layers, list) or not layers:
        raise EngineeringCalcError("missing_param", "soil_layers 必须为非空分层数组", {"param": "soil_layers"})
    depths, gammas = [], []
    for i, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise EngineeringCalcError("invalid_param", f"soil_layers[{i}] 必须为对象", {"param": "soil_layers"})
        t = lay.get("thickness_m")
        g = lay.get("unit_weight_kN_m3")
        for nm, vv in (("thickness_m", t), ("unit_weight_kN_m3", g)):
            if isinstance(vv, bool) or not isinstance(vv, (int, float)) or not math.isfinite(float(vv)):
                raise EngineeringCalcError("invalid_param", f"soil_layers[{i}].{nm} 必须为有限数值（深度向下正、单位 m 与 kN/m3）", {"param": "soil_layers"})
            if float(vv) <= 0:
                raise EngineeringCalcError("param_not_positive", f"soil_layers[{i}].{nm} 必须为正", {"param": "soil_layers"})
        depths.append(float(t))
        gammas.append(float(g))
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
        if isinstance(dep, bool) or not isinstance(dep, (int, float)) or not math.isfinite(float(dep)):
            raise EngineeringCalcError("invalid_param", f"construction_stages[{i}].excavation_depth_m 必须为有限数值", {"param": "construction_stages"})
        if float(dep) < 0:
            raise EngineeringCalcError("param_negative", f"construction_stages[{i}].excavation_depth_m 不得为负（深度向下正）", {"param": "construction_stages"})
        for nm, vv in (("support_state", sup), ("water_state", wat)):
            if not isinstance(vv, str) or not vv.strip():
                raise EngineeringCalcError("missing_param", f"construction_stages[{i}].{nm} 必填", {"param": "construction_stages"})
        out.append({"name": name.strip(), "excavation_depth_m": float(dep), "support_state": sup.strip(), "water_state": wat.strip()})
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
        "redline_clearance_m", "redline_source",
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
    red_src, _ = _source_status(params, "redline")
    adj = _str_list(params, "adjacent_conditions")
    clearance = positive(params, "redline_clearance_m")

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
        999.0 if pending else 0.0, not pending,
    )
    checks = [
        check_ge("分层覆盖深度比（总厚/最大开挖深度）", total_depth / stages[-1]["excavation_depth_m"] if stages[-1]["excavation_depth_m"] > 0 else 999.0, 1.0, "-"),
        check_le("地下水深度与总厚比", gw / total_depth if total_depth > 0 else 999.0, 1.0, "-"),
        check_ge("已核实来源项数", float(sum([soil_ver, gw_ver, q_ver, adj_ver])), 4.0, "项"),
        check_le("红线来源项数", 1.0 if red_src else 0.0, 1.0, "项"),
        pending_check,
    ]
    return CalcResult(
        "safety.pit_integration_contract", "safety", "基坑输入契约与来源校核",
        REFS,
        assumptions,
        dict(params),
        {
            "soil_total_thickness_m": total_depth,
            "sigma_v_kPa": sigma,
            "water_pressure_at_base_kPa": water_press,
            "stage_count": len(stages),
            "pending_items": pending,
            "contract_ready": not pending,
        },
        checks,
    )


# ---------------------------------------------------------------- S93 方案筛选
def pit_integration_sieving(params: dict) -> CalcResult:
    reject_unknown(params, {
        "required_stages", "schemes",
        "soil_source", "soil_verified", "groundwater_source", "groundwater_verified",
    })
    required = _str_list(params, "required_stages")
    schemes_in = params.get("schemes")
    if not isinstance(schemes_in, list) or not schemes_in:
        raise EngineeringCalcError("missing_param", "schemes 必须为非空方案数组", {"param": "schemes"})
    soil_src, soil_ver = _source_status(params, "soil")
    gw_src, gw_ver = _source_status(params, "groundwater")

    rows, feasible_ids = [], []
    for i, s in enumerate(schemes_in):
        if not isinstance(s, dict):
            raise EngineeringCalcError("invalid_param", f"schemes[{i}] 必须为对象", {"param": "schemes"})
        sid = s.get("scheme_id")
        eng = s.get("quantity_m3")
        dur = s.get("duration_d")
        cond = s.get("construction_condition")
        if not isinstance(sid, str) or not sid.strip():
            raise EngineeringCalcError("missing_param", f"schemes[{i}].scheme_id 必填", {"param": "schemes"})
        for nm, vv in (("quantity_m3", eng), ("duration_d", dur)):
            if vv is not None and (isinstance(vv, bool) or not isinstance(vv, (int, float)) or not math.isfinite(float(vv)) or float(vv) < 0):
                raise EngineeringCalcError("invalid_param", f"schemes[{i}].{nm} 须为非负有限数值或缺省", {"param": "schemes"})
        if cond is not None and (not isinstance(cond, str)):
            raise EngineeringCalcError("invalid_param", f"schemes[{i}].construction_condition 须为字符串", {"param": "schemes"})
        calls = s.get("stage_calls")
        if calls is None:
            calls = {}
        if not isinstance(calls, dict):
            raise EngineeringCalcError("invalid_param", f"schemes[{i}].stage_calls 须为对象", {"param": "schemes"})

        reject_reasons = []
        if not soil_ver or not soil_src:
            reject_reasons.append("土层来源未核实→待核，筛选结论阻断")
        if not gw_ver or not gw_src:
            reject_reasons.append("水位来源未核实→待核，水力结论阻断")
        for st in required:
            if st not in calls:
                reject_reasons.append(f"工况{st}无计算调用记录→淘汰")
                continue
            call = calls[st]
            if not isinstance(call, dict):
                reject_reasons.append(f"工况{st}调用记录格式无效→淘汰")
                continue
            if call.get("passed") is not True:
                reject_reasons.append(f"工况{st}计算未通过→淘汰")
            cid = call.get("calc_id")
            if not isinstance(cid, str) or not cid.strip():
                reject_reasons.append(f"工况{st}未给calc_id→淘汰")
            else:
                from .registry import list_calculators as _list_calcs
                if cid.strip() not in {r["calc_id"] for r in _list_calcs()}:
                    reject_reasons.append(f"工况{st}的calc_id未在注册表登记→待核淘汰")
        missing_dims = []
        if eng is None:
            missing_dims.append("工程量")
        if dur is None:
            missing_dims.append("工期")
        if not (isinstance(cond, str) and cond.strip()):
            missing_dims.append("施工条件")
        feasible = not reject_reasons
        if feasible:
            feasible_ids.append(sid.strip())
        rows.append({
            "scheme_id": sid.strip(),
            "feasible": feasible,
            "reject_reasons": reject_reasons,
            "missing_dimensions": missing_dims,
            "quantity_m3": float(eng) if eng is not None else None,
            "duration_d": float(dur) if dur is not None else None,
            "construction_condition": cond.strip() if isinstance(cond, str) else None,
        })

    ranked = sorted(
        [r for r in rows if r["feasible"]],
        key=lambda r: (r["quantity_m3"] if r["quantity_m3"] is not None else float("inf"),
                       r["duration_d"] if r["duration_d"] is not None else float("inf")),
    )
    ordered_ids = [r["scheme_id"] for r in ranked]
    checks = [
        check_ge("可行方案数", float(len(feasible_ids)), 1.0, "个"),
        check_ge("已核实来源项数", float(sum([soil_ver, gw_ver])), 2.0, "项"),
    ]
    assumptions = [
        "硬约束先于排序：任一控制工况未调用、无结果或未通过即淘汰/待核，不进入排序；排序仅比较幸存方案工程量/工期，不自动报价、不判定最优安全方案。",
        "工程量、工期、施工条件缺项只降级该方案比选维度（记 inf 排末），不得伪造数值；无可行方案时显式输出空集。",
        "筛选输入须经 S86 契约校核：土层与水位来源未核实则全部待核，不给出可行结论（条文待核）。",
    ]
    return CalcResult(
        "safety.pit_integration_sieving", "safety", "基坑方案控制工况筛选与比选",
        REFS,
        assumptions,
        dict(params),
        {
            "required_stages": required,
            "scheme_rows": rows,
            "feasible_scheme_ids": feasible_ids,
            "ranked_scheme_ids": ordered_ids,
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
    _registered = {x["calc_id"] for x in _list_calcs2()}
    unregistered = []
    indexed = []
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
        indexed.append({"calc_id": cid.strip(), "stage": stage.strip(), "source_ref": source.strip()})
        if cid.strip() not in _registered:
            unregistered.append(cid.strip())

    # 施工图边界以显式失败项表达：is_construction 为真时构造必不通过的下限校核（非恒真、非绕限值常数）。
    from .base import CheckItem as _CI
    construction_check = _CI(
        "正式施工图输出（示意边界）",
        0.0 if is_construction else 1.0, 1.0, "-", 999.0 if is_construction else 0.0,
        not is_construction,
    )
    checks = [
        construction_check,
        check_ge("索引记录数", float(len(indexed)), 1.0, "条"),
        check_ge("已注册索引项数", float(len(indexed) - len(unregistered)), float(len(indexed)), "条"),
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
        dict(params),
        {
            "indexed_records": indexed,
            "unregistered_calc_ids": unregistered,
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
     ["required_stages", "schemes"], pit_integration_sieving),
    ("safety.pit_integration_index", "safety", ["WD-01", "GB50300-01-03"], REFS, "基坑计算书索引与示意边界",
     ["calc_records", "drawing_class", "is_construction_drawing", "resource_plan_source"], pit_integration_index),
]

__all__ = ["PIT_CALCS", "pit_integration_contract", "pit_integration_sieving", "pit_integration_index"]
