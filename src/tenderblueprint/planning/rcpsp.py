"""OR-Tools CP-SAT 资源受限项目调度（RCPSP）最小切片。

只提供 Python API，不新增 CLI、不写 plans/ 文件、不修改 CPM 基线
（plans/schedule.json）。模型口径：

- 时间为相对项目开始的整数工作日，单日历口径；活动工期为整数，
  里程碑工期为 0；
- 依赖为 FS/SS/FF/SF + 整数时距（lag 可为负），全部用 CP-SAT 线性
  约束表达，负 lag 不截断、按约束原样成立；
- 资源容量用 cumulative 约束；同一资源上同一活动的多次分配需求
  先求和。零工期活动不占用资源区间，不进入 cumulative；
- 目标是最小化 makespan（项目完成时间）。求解状态保留 CP-SAT 的
  OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN/MODEL_INVALID，不把不可行或
  未知伪装为成功；无解时 starts/finishes/makespan 为 null。
- 时间上限（time_limit_seconds）与随机种子（seed）显式传入求解器；
  单工作线程求解以保证同 seed 重复运行结果稳定。
- CPM 只作为对照基线返回（工期、关键活动、issues），求解不改动它。

未实现（显式边界，见 ADR-0036）：多日历/班次/资源日历、资源可用量
随时间变化、工期压缩与赶工、超过 CP-SAT 界的其他最优性证明、
真实项目验证。数量（units）与限额只接受整数（integral float 视为
整数），负值与非整数一律 invalid_input；容量为 0 或单项需求超过
限额属于模型不可行，返回 INFEASIBLE 并给出 conflict_hint。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from .cpm import Activity, CPMError, Dependency, DependencyType, compute_cpm

__all__ = [
    "NOT_IMPLEMENTED",
    "RCPSPError",
    "rcpsp_available",
    "solve_rcpsp",
]

NOT_IMPLEMENTED = (
    "multi_calendar",
    "shift_calendars",
    "resource_calendars",
    "time_varying_resource_availability",
    "activity_crashing",
    "real_project_validation",
)

STATUSES = ("OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN", "MODEL_INVALID")

_DEPENDENCY_TYPES = ("FS", "SS", "FF", "SF")


class RCPSPError(RuntimeError):
    """RCPSP 输入无效或求解器不可用。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def rcpsp_available() -> tuple[bool, str]:
    """返回 (是否可用, ortools 版本或不可用原因)。"""
    try:
        import ortools

        version = str(getattr(ortools, "__version__", "") or "").strip()
        if not version:
            # ortools 顶层包不一定暴露 __version__，退到 sat 子模块常量。
            from ortools.sat.python import cp_model as _cp_model  # noqa: F401

            version = "unknown"
        return True, version
    except Exception as exc:  # ImportError 等：明确报告，不静默降级
        return False, f"ortools_not_available: {exc}"


def _invalid(message: str, details: dict | None = None) -> RCPSPError:
    merged = {"reason": "invalid_input"}
    if details:
        merged.update(details)
    return RCPSPError("invalid_input", message, merged)


def _require_int(value: object, field: str, context: str) -> int:
    """要求整数；integral float 接受，非整数/布尔/字符串拒绝。"""
    if isinstance(value, bool):
        raise _invalid(f"{context} 的 {field} 必须为整数: {value!r}")
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    raise _invalid(f"{context} 的 {field} 必须为整数: {value!r}")


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_dependency(raw: object, context: str) -> Dependency:
    if isinstance(raw, Dependency):
        return raw
    if isinstance(raw, str) and raw.strip():
        return Dependency(predecessor_id=raw.strip(), type=DependencyType.FS, lag=0)
    if isinstance(raw, dict):
        pred_id = (
            _text(raw.get("id"))
            or _text(raw.get("predecessor_id"))
            or _text(raw.get("predecessorId"))
            or _text(raw.get("activity_id"))
            or _text(raw.get("from"))
        )
        if not pred_id:
            raise _invalid(f"{context} 的前置关系缺少前置活动 ID", {"dependency": raw})
        dep_type_text = _text(raw.get("type") or raw.get("relation") or "FS").upper()
        if dep_type_text not in _DEPENDENCY_TYPES:
            raise _invalid(
                f"{context} 的依赖类型不支持（仅 FS/SS/FF/SF）: {dep_type_text!r}",
                {"predecessor_id": pred_id, "dependency_type": dep_type_text},
            )
        lag_raw = raw.get("lag_days", raw.get("lag", 0))
        if lag_raw is None:
            lag_raw = 0
        lag = _require_int(lag_raw, "lag", f"{context} 前置 {pred_id}")
        return Dependency(
            predecessor_id=pred_id, type=DependencyType(dep_type_text), lag=lag
        )
    # 宽容处理带 predecessor_id/type/lag 属性的对象
    pred_id = _text(getattr(raw, "predecessor_id", ""))
    if not pred_id:
        raise _invalid(f"{context} 的前置关系形式不支持: {raw!r}")
    dep_type = getattr(raw, "type", DependencyType.FS)
    dep_type_text = str(getattr(dep_type, "value", dep_type)).upper()
    if dep_type_text not in _DEPENDENCY_TYPES:
        raise _invalid(f"{context} 的依赖类型不支持: {dep_type_text!r}")
    lag = _require_int(getattr(raw, "lag", 0), "lag", f"{context} 前置 {pred_id}")
    return Dependency(
        predecessor_id=pred_id, type=DependencyType(dep_type_text), lag=lag
    )


def _normalize_activities(raw_activities: object) -> list[Activity]:
    if raw_activities is None:
        raise _invalid("活动列表为空", {"reason": "empty_activities"})
    if not isinstance(raw_activities, (list, tuple)):
        raise _invalid("activities 必须为列表")
    if not raw_activities:
        raise _invalid("活动列表为空，无法求解 RCPSP", {"reason": "empty_activities"})

    activities: list[Activity] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_activities):
        context = f"activities[{index}]"
        if isinstance(raw, Activity):
            activity = raw
        elif isinstance(raw, dict):
            act_id = _text(raw.get("id") or raw.get("activity_id"))
            if not act_id:
                raise _invalid(f"{context} 缺少活动 ID", {"activity": raw})
            milestone = bool(raw.get("milestone"))
            if "duration_days" in raw:
                duration_raw = raw.get("duration_days")
            elif "duration" in raw:
                duration_raw = raw.get("duration")
            elif milestone:
                duration_raw = 0
            else:
                raise _invalid(
                    f"{context}（{act_id}）缺少工期 duration_days/duration",
                    {"activity_id": act_id},
                )
            duration = _require_int(duration_raw, "duration", f"{context}（{act_id}）")
            deps: list[Dependency] = []
            seen_deps: set[tuple[str, str]] = set()
            for dep_raw in raw.get("predecessors") or []:
                dep = _parse_dependency(dep_raw, f"{context}（{act_id}）")
                key = (dep.predecessor_id, dep.type.value)
                if key in seen_deps:
                    raise _invalid(
                        f"{context}（{act_id}）存在重复前置关系: {dep.predecessor_id} {dep.type.value}",
                        {"activity_id": act_id, "predecessor_id": dep.predecessor_id},
                    )
                seen_deps.add(key)
                deps.append(dep)
            try:
                activity = Activity(
                    id=act_id,
                    duration=duration,
                    name=_text(raw.get("name")),
                    predecessors=tuple(deps),
                    milestone=milestone,
                )
            except CPMError as exc:
                raise _invalid(str(exc), {"original_code": exc.code}) from exc
        else:
            # 对象形式：id/duration/name/predecessors/milestone 属性
            act_id = _text(getattr(raw, "id", "") or getattr(raw, "activity_id", ""))
            if not act_id:
                raise _invalid(f"{context} 形式不支持: {raw!r}")
            milestone = bool(getattr(raw, "milestone", False))
            duration_raw = getattr(raw, "duration", None)
            if duration_raw is None:
                duration_raw = getattr(raw, "duration_days", None)
            if duration_raw is None:
                if not milestone:
                    raise _invalid(f"{context}（{act_id}）缺少工期")
                duration_raw = 0
            duration = _require_int(duration_raw, "duration", f"{context}（{act_id}）")
            deps = [
                _parse_dependency(d, f"{context}（{act_id}）")
                for d in (getattr(raw, "predecessors", ()) or ())
            ]
            try:
                activity = Activity(
                    id=act_id,
                    duration=duration,
                    name=_text(getattr(raw, "name", "")),
                    predecessors=tuple(deps),
                    milestone=milestone,
                )
            except CPMError as exc:
                raise _invalid(str(exc), {"original_code": exc.code}) from exc

        if activity.id in seen_ids:
            raise _invalid(f"活动 ID 重复: {activity.id}", {"activity_id": activity.id})
        seen_ids.add(activity.id)
        activities.append(activity)

    for activity in activities:
        for dep in activity.predecessors:
            if dep.predecessor_id == activity.id:
                raise _invalid(
                    f"活动不能依赖自身: {activity.id}", {"activity_id": activity.id}
                )
            if dep.predecessor_id not in seen_ids:
                raise _invalid(
                    f"活动 {activity.id} 的前置活动不存在: {dep.predecessor_id}",
                    {
                        "activity_id": activity.id,
                        "predecessor_id": dep.predecessor_id,
                    },
                )
    return activities


@dataclass
class _Limit:
    key: str
    capacity: int
    resource_id: str = ""
    kind: str = ""
    trade: str = ""
    used: bool = False


@dataclass
class _Demand:
    activity_id: str
    key: str
    demand: int


def _resource_parts(item: dict) -> tuple[str, str, str]:
    """返回 (resource_id, kind, trade_background)。"""
    resource_id = _text(item.get("resource_id"))
    kind = _text(item.get("resource_kind") or item.get("kind"))
    if not kind:
        raw_resource = item.get("resource")
        if isinstance(raw_resource, str):
            kind = raw_resource.strip()
        elif isinstance(raw_resource, dict):
            resource_id = resource_id or _text(raw_resource.get("id"))
            kind = kind or _text(
                raw_resource.get("resource_kind") or raw_resource.get("kind")
            )
    trade = _text(item.get("trade") or item.get("resource_trade"))
    return resource_id, kind, trade


def _canonical_key(resource_id: str, kind: str, trade: str) -> str:
    if resource_id:
        return resource_id
    if kind and trade:
        return f"{kind}:{trade}"
    return kind or trade


def _parse_quantity(item: dict, keys: tuple[str, ...], context: str) -> int:
    for key in keys:
        if key in item and item.get(key) is not None:
            value = _require_int(item.get(key), key, context)
            if value < 0:
                raise _invalid(
                    f"{context} 的 {key} 不能为负: {value}",
                    {"quantity": value, "field": key},
                )
            return value
    raise _invalid(
        f"{context} 缺少数量字段（{'/'.join(keys)}）", {"item": item}
    )


def _parse_limits(raw_limits: object) -> dict[str, _Limit]:
    if raw_limits is None:
        raw_limits = []
    if not isinstance(raw_limits, (list, tuple)):
        raise _invalid("limits 必须为列表")
    limits: dict[str, _Limit] = {}
    for index, raw in enumerate(raw_limits):
        context = f"limits[{index}]"
        if not isinstance(raw, dict):
            raise _invalid(f"{context} 必须为对象: {raw!r}")
        resource_id, kind, trade = _resource_parts(raw)
        key = _canonical_key(resource_id, kind, trade)
        if not key:
            raise _invalid(f"{context} 缺少资源标识（resource_id/resource_kind）", {"limit": raw})
        capacity = _parse_quantity(
            raw,
            ("max_quantity", "limit", "quantity", "capacity", "max_units", "units"),
            context,
        )
        if key in limits:
            raise _invalid(
                f"资源限额重复（同一资源同一键）: {key}",
                {"resource_id": key, "index": index},
            )
        limits[key] = _Limit(
            key=key, capacity=capacity, resource_id=resource_id, kind=kind, trade=trade
        )
    return limits


def _resolve_assignment_key(
    activity_id: str,
    resource_id: str,
    kind: str,
    trade: str,
    limits: dict[str, _Limit],
    context: str,
) -> str:
    canonical = _canonical_key(resource_id, kind, trade)
    if canonical and canonical in limits:
        return canonical
    candidates: list[str] = []
    for key, limit in limits.items():
        # R2.4.21：禁止显式 trade 错配到其他工种限额（仅同名工种或
        # limit.trade=="" 大类总限额可匹配）。旧实现 kind 相等即匹配，
        # 水电工分配被误计入土建限额。
        if trade:
            if limit.trade and limit.trade != trade:
                continue
            if limit.kind and kind and limit.kind != kind:
                continue
            if not limit.trade and limit.kind and kind and limit.kind == kind:
                candidates.append(key)
                continue
            if limit.trade == trade:
                candidates.append(key)
            continue
        matched = False
        if kind and limit.kind and kind == limit.kind:
            matched = True
        elif resource_id and limit.kind and resource_id == limit.kind:
            matched = True
        elif resource_id and resource_id == key:
            matched = True
        elif limit.resource_id and limit.resource_id == canonical:
            matched = True
        elif limit.resource_id and kind and limit.resource_id == kind:
            matched = True
        elif canonical and canonical == limit.kind:
            matched = True
        if matched:
            candidates.append(key)
    unique = sorted(set(candidates))
    if len(unique) == 1:
        return unique[0]
    if len(unique) > 1:
        # 多个同类限额（如不同工种）而分配未指明工种/资源 ID：歧义显式报错。
        raise _invalid(
            f"{context} 的资源 {canonical or kind or resource_id} 对应多个限额"
            f"（{', '.join(unique)}），请指明 resource_id 或 trade",
            {"activity_id": activity_id, "candidates": unique},
        )
    raise _invalid(
        f"{context} 的资源未登记限额: {canonical or resource_id or kind or '（缺失）'}",
        {"activity_id": activity_id, "resource_id": canonical},
    )


def _parse_assignments(
    raw_assignments: object,
    activity_ids: set[str],
    limits: dict[str, _Limit],
) -> list[_Demand]:
    if raw_assignments is None:
        raw_assignments = []
    if not isinstance(raw_assignments, (list, tuple)):
        raise _invalid("assignments 必须为列表")
    demands: list[_Demand] = []
    for index, raw in enumerate(raw_assignments):
        context = f"assignments[{index}]"
        if not isinstance(raw, dict):
            raise _invalid(f"{context} 必须为对象: {raw!r}")
        activity_id = _text(raw.get("activity_id") or raw.get("activityId"))
        if not activity_id:
            raise _invalid(f"{context} 缺少 activity_id", {"assignment": raw})
        if activity_id not in activity_ids:
            raise _invalid(
                f"{context} 引用了不存在的活动: {activity_id}",
                {"activity_id": activity_id, "index": index},
            )
        resource_id, kind, trade = _resource_parts(raw)
        if not (resource_id or kind or trade):
            raise _invalid(
                f"{context} 缺少资源标识（resource_id/resource_kind）",
                {"activity_id": activity_id, "assignment": raw},
            )
        demand = _parse_quantity(
            raw, ("quantity", "units", "demand", "amount", "unit_quantity"), context
        )
        key = _resolve_assignment_key(
            activity_id, resource_id, kind, trade, limits, context
        )
        limits[key].used = True
        demands.append(_Demand(activity_id=activity_id, key=key, demand=demand))
    unused = sorted(k for k, lim in limits.items() if not lim.used)
    if unused:
        raise _invalid(
            f"资源限额未对应任何资源分配（未登记资源）: {', '.join(unused)}",
            {"unused_resource_limits": unused},
        )
    return demands


def _conflict_hints(
    activities: list[Activity],
    grouped: dict[str, dict[str, int]],
    limits: dict[str, _Limit],
    horizon: int | None,
    status: str,
) -> str | None:
    parts: list[str] = []
    for key in sorted(grouped):
        limit = limits[key]
        for activity_id in sorted(grouped[key]):
            demand = grouped[key][activity_id]
            if demand > limit.capacity:
                parts.append(
                    f"资源 {key} 活动 {activity_id} 的单项需求 {demand}"
                    f" 超过容量限额 {limit.capacity}"
                    + ("（容量为 0）" if limit.capacity == 0 else "")
                )
    if parts:
        parts.append("可行调整：增加该资源限额、拆分活动需求或调整工艺顺序")
        return "容量冲突：" + "；".join(parts)
    if horizon is not None:
        total = sum(a.duration for a in activities)
        if horizon < total:
            return (
                f"组合冲突：horizon={horizon} 小于活动工期总和 {total}，"
                "在资源串行或依赖时距下可能无可行排程；"
                "可延长 horizon、增加资源或调整依赖/时距"
            )
    if status == "INFEASIBLE":
        return (
            "模型不可行：依赖（FS/SS/FF/SF 与时距，含负时距下界）、"
            "零工期里程碑时序与资源容量约束不能同时满足；"
            "可增加资源、调整依赖/时距或延长 horizon 后重试"
        )
    if status == "UNKNOWN":
        return "时间上限内未找到可行解（或未证明不可行），当前不声称可排程"
    if status == "MODEL_INVALID":
        return "CP-SAT 模型校验失败（MODEL_INVALID），输入维度/区间与约束不合法"
    return None


def solve_rcpsp(
    activities: list[Activity] | list[dict],
    assignments: list[dict],
    limits: list[dict],
    *,
    time_limit_seconds: float = 30,
    seed: int = 0,
    horizon_days: int | None = None,
) -> dict:
    """用 CP-SAT 求解 RCPSP 最小化工期，返回状态与排程（不写文件）。

    输入错误抛 RCPSPError（code=invalid_input / no_resource_constraints /
    ortools_not_available）；模型不可行返回 status=INFEASIBLE 而非抛错，
    超时未证返回 UNKNOWN/FEASIBLE，绝不把二者当作可行成功。
    """
    # ---- 参数校验 ----
    if isinstance(time_limit_seconds, bool) or not isinstance(
        time_limit_seconds, (int, float)
    ):
        raise _invalid(f"time_limit_seconds 必须为正数: {time_limit_seconds!r}")
    if not math.isfinite(float(time_limit_seconds)) or float(time_limit_seconds) <= 0:
        raise _invalid(f"time_limit_seconds 必须为正数: {time_limit_seconds!r}")
    seed_int = _require_int(seed, "seed", "solve_rcpsp 参数")
    horizon: int | None = None
    if horizon_days is not None:
        horizon = _require_int(horizon_days, "horizon_days", "solve_rcpsp 参数")
        if horizon <= 0:
            raise _invalid(f"horizon_days 必须为正整数: {horizon_days!r}")

    normalized = _normalize_activities(activities)
    by_id = {a.id: a for a in normalized}

    # ---- 资源约束存在性 ----
    if not assignments:
        raise RCPSPError(
            "no_resource_constraints",
            "no_resource_constraints: 未提供资源分配，无法求解 RCPSP（不假装求解）",
            {"reason": "no_resource_constraints"},
        )
    parsed_limits = _parse_limits(limits)
    if not parsed_limits:
        raise RCPSPError(
            "no_resource_constraints",
            "no_resource_constraints: 未提供资源限额，无法求解 RCPSP（不假装求解）",
            {"reason": "no_resource_constraints"},
        )
    demands = _parse_assignments(assignments, set(by_id), parsed_limits)

    # ---- CPM 基线（只读对照，不改动）----
    baseline_error: dict | None = None
    try:
        cpm = compute_cpm(normalized)
        baseline: dict = {
            "project_duration": cpm.project_duration,
            "duration": cpm.project_duration,
            "makespan": cpm.project_duration,
            "critical_activities": list(cpm.critical_activities),
            "critical_path": list(cpm.critical_activities),
            "activities": {k: v.as_dict() for k, v in cpm.activities.items()},
            "issues": list(cpm.issues),
        }
    except CPMError as exc:
        if exc.code != "cycle_detected":
            raise _invalid(
                str(exc), {"original_code": exc.code, "details": exc.details}
            ) from exc
        # 图上成环但 SS/FF 等关系仍可能有解：基线记为不可计算，继续建模，
        # 由求解器给出可行/不可行状态，不伪造基线工期。
        baseline_error = {"code": exc.code, "message": str(exc), "details": exc.details}
        baseline = {
            "project_duration": None,
            "duration": None,
            "makespan": None,
            "critical_activities": [],
            "critical_path": [],
            "activities": {},
            "issues": [],
            "error": baseline_error,
        }

    # ---- horizon ----
    if horizon is None:
        lag_abs = sum(abs(dep.lag) for a in normalized for dep in a.predecessors)
        horizon = sum(a.duration for a in normalized) + lag_abs
        horizon = max(horizon, max((a.duration for a in normalized), default=0), 0)

    # ---- 同资源同活动需求求和 ----
    grouped: dict[str, dict[str, int]] = {}
    for demand in demands:
        per_activity = grouped.setdefault(demand.key, {})
        per_activity[demand.activity_id] = (
            per_activity.get(demand.activity_id, 0) + demand.demand
        )

    available, version_or_reason = rcpsp_available()
    if not available:
        raise RCPSPError(
            "ortools_not_available",
            f"OR-Tools 不可用，请安装 solver extra（uv sync --all-extras）: {version_or_reason}",
            {"reason": version_or_reason},
        )

    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    starts_var = {}
    ends_var = {}
    intervals = {}
    for i, activity in enumerate(normalized):
        start = model.NewIntVar(0, horizon, f"s_{i}")
        end = model.NewIntVar(0, horizon, f"e_{i}")
        interval = model.NewIntervalVar(start, activity.duration, end, f"iv_{i}")
        starts_var[activity.id] = start
        ends_var[activity.id] = end
        intervals[activity.id] = interval

    makespan = model.NewIntVar(0, horizon, "makespan")
    if ends_var:
        model.AddMaxEquality(makespan, list(ends_var.values()))
    model.Minimize(makespan)

    for activity in normalized:
        succ_start = starts_var[activity.id]
        succ_end = ends_var[activity.id]
        for dep in activity.predecessors:
            pred_start = starts_var[dep.predecessor_id]
            pred_end = ends_var[dep.predecessor_id]
            if dep.type is DependencyType.FS:
                model.Add(succ_start >= pred_end + dep.lag)
            elif dep.type is DependencyType.SS:
                model.Add(succ_start >= pred_start + dep.lag)
            elif dep.type is DependencyType.FF:
                model.Add(succ_end >= pred_end + dep.lag)
            else:  # SF
                model.Add(succ_end >= pred_start + dep.lag)

    for key in sorted(grouped):
        ivs: list = []
        reqs: list[int] = []
        for activity_id in sorted(grouped[key]):
            demand = grouped[key][activity_id]
            if demand == 0 or by_id[activity_id].duration == 0:
                continue
            ivs.append(intervals[activity_id])
            reqs.append(demand)
        if ivs:
            model.AddCumulative(ivs, reqs, parsed_limits[key].capacity)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_seconds)
    solver.parameters.random_seed = seed_int
    solver.parameters.num_search_workers = 1

    wall_started = time.perf_counter()
    status_code = solver.Solve(model)
    wall_time = round(time.perf_counter() - wall_started, 6)

    status_name = solver.StatusName(status_code)
    status_map = {
        "OPTIMAL": "OPTIMAL",
        "FEASIBLE": "FEASIBLE",
        "INFEASIBLE": "INFEASIBLE",
        "MODEL_INVALID": "MODEL_INVALID",
        "UNKNOWN": "UNKNOWN",
        "NOT_SOLVED": "UNKNOWN",
    }
    status = status_map.get(status_name, "UNKNOWN")

    result: dict = {
        "status": status,
        "makespan": None,
        "starts": None,
        "finishes": None,
        "objective_value": None,
        "objective_bound": None,
        "wall_time_seconds": wall_time,
        "time_limit_seconds": float(time_limit_seconds),
        "seed": seed_int,
        "solver_version": version_or_reason,
        "horizon_days": horizon,
        "baseline": baseline,
        "baseline_error": baseline_error,
        "resource_limits": {k: lim.capacity for k, lim in sorted(parsed_limits.items())},
        "resource_usage": {k: [] for k in sorted(grouped)},
        "conflict_hint": None,
    }

    if status in ("OPTIMAL", "FEASIBLE"):
        starts = {a.id: int(solver.Value(starts_var[a.id])) for a in normalized}
        finishes = {a.id: int(solver.Value(ends_var[a.id])) for a in normalized}
        result["starts"] = starts
        result["finishes"] = finishes
        result["makespan"] = int(solver.Value(makespan))
        result["objective_value"] = float(solver.ObjectiveValue())
        bound = float(solver.BestObjectiveBound())
        result["objective_bound"] = bound if math.isfinite(bound) else None
        # 每资源每日用量：按 day 索引 0..makespan-1 的需求求和
        usage: dict[str, list[int]] = {
            k: [0] * int(result["makespan"]) for k in sorted(grouped)
        }
        for demand in demands:
            activity = by_id[demand.activity_id]
            if activity.duration == 0 or demand.demand == 0:
                continue
            start_day = starts[activity.id]
            for day in range(start_day, start_day + activity.duration):
                if 0 <= day < len(usage[demand.key]):
                    usage[demand.key][day] += demand.demand
        result["resource_usage"] = usage
    else:
        result["conflict_hint"] = _conflict_hints(
            normalized, grouped, parsed_limits, horizon, status
        )
        if status == "UNKNOWN":
            # UNKNOWN 不读 solver.Value（无可行解时值不可靠），保持 null，
            # 不把当前最好猜测冒充可行解。
            try:
                bound = float(solver.BestObjectiveBound())
                if math.isfinite(bound):
                    result["objective_bound"] = bound
            except Exception:
                result["objective_bound"] = None

    return result
