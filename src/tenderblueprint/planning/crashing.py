"""工期压缩/赶工分析（T23 最小切片）。

基于既有整数工作日 CPM（``compute_cpm``），用贪婪成本斜率启发式
逐日压缩：每轮仅在当前关键路径上，选取 ``cost_per_day`` 最低
（并列按 activity_id 排序）且当前工期大于最小工期的活动压缩 1 天，
随后重算 CPM。该启发式不保证最优（``not_optimal=true``）。

边界：
- 只提供 Python API，不写文件、不新增 CLI、不修改 ``plan.py``；
- 不处理资源联合优化、多日历与概率工期；
- 输入对象只读，内部复制后计算，不修改调用方数据；
- 非法输入返回 ``status="invalid_input"`` 并在 ``errors`` 中给出代码，
  不抛异常、不假装成功。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from .cpm import Activity, CPMError, Dependency, DependencyType, compute_cpm

__all__ = ["CrashingError", "analyze_crashing"]


class CrashingError(RuntimeError):
    """赶工分析输入无效或内部计算失败（带稳定 code）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _error(code: str, message: str, activity_id=None) -> dict:
    item: dict = {"code": code, "message": message}
    if activity_id is not None:
        item["activity_id"] = activity_id
    return item


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _normalize_number(value):
    """把 int/float/Decimal/Fraction 归一为 int 或 float；无效返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        if value == value.to_integral_value():
            return int(value)
        result = float(value)
        return result if math.isfinite(result) else None
    if isinstance(value, Fraction):
        if value.denominator == 1:
            return value.numerator
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def _parse_dependency(raw, errors: list[dict], activity_id: str):
    """解析一个前置关系；支持 Dependency、字符串或 dict。"""
    if isinstance(raw, Dependency):
        try:
            return Dependency(
                predecessor_id=raw.predecessor_id,
                type=DependencyType(raw.type),
                lag=raw.lag,
            )
        except Exception as exc:  # 类型/时距损坏时明确报错
            errors.append(
                _error(
                    "invalid_dependency",
                    f"活动 {activity_id} 的前置关系无效: {exc}",
                    activity_id,
                )
            )
            return None
    if isinstance(raw, str):
        if not raw.strip():
            errors.append(
                _error(
                    "invalid_dependency",
                    f"活动 {activity_id} 的前置活动 ID 不能为空",
                    activity_id,
                )
            )
            return None
        return Dependency(predecessor_id=raw)
    if isinstance(raw, Mapping):
        predecessor_id = raw.get(
            "predecessor_id", raw.get("id", raw.get("activity_id"))
        )
        if not isinstance(predecessor_id, str) or not predecessor_id.strip():
            errors.append(
                _error(
                    "invalid_dependency",
                    f"活动 {activity_id} 的前置活动 ID 缺失或无效",
                    activity_id,
                )
            )
            return None
        dep_type = raw.get("type", "FS")
        lag = raw.get("lag_days", raw.get("lag", 0))
        if not _is_int(lag):
            errors.append(
                _error(
                    "invalid_dependency",
                    f"活动 {activity_id} 前置 {predecessor_id} 的时距必须为整数工作日",
                    activity_id,
                )
            )
            return None
        try:
            return Dependency(
                predecessor_id=predecessor_id,
                type=DependencyType(dep_type),
                lag=lag,
            )
        except Exception as exc:
            errors.append(
                _error(
                    "invalid_dependency",
                    f"活动 {activity_id} 前置 {predecessor_id} 的关系类型无效: {exc}",
                    activity_id,
                )
            )
            return None
    errors.append(
        _error(
            "invalid_dependency",
            f"活动 {activity_id} 的前置关系类型无效: {type(raw).__name__}",
            activity_id,
        )
    )
    return None


def _parse_activities(activities, errors: list[dict]) -> list[Activity]:
    """把 Activity/dict 输入复制为内部 Activity 列表；不修改调用方对象。"""
    if not isinstance(activities, (list, tuple)) or len(activities) == 0:
        errors.append(
            _error("invalid_activities", "活动列表必须为非空 list，或 list[Activity] / list[dict]")
        )
        return []

    parsed: list[Activity] = []
    seen: set[str] = set()
    for index, item in enumerate(activities):
        deps: list[Dependency] = []
        activity_id = None
        duration = None
        name = ""
        milestone = False
        valid = True

        if isinstance(item, Activity):
            activity_id = item.id
            duration = item.duration
            name = item.name
            milestone = item.milestone
            raw_deps = list(item.predecessors)
        elif isinstance(item, Mapping):
            activity_id = item.get("id", item.get("activity_id"))
            if "duration_days" in item:
                duration = item.get("duration_days")
            elif "duration" in item:
                duration = item.get("duration")
            else:
                errors.append(
                    _error(
                        "invalid_duration",
                        f"活动[{index}] 缺少 duration 或 duration_days",
                        activity_id if isinstance(activity_id, str) else None,
                    )
                )
                valid = False
            raw_name = item.get("name", "")
            name = "" if raw_name is None else str(raw_name)
            raw_milestone = item.get("milestone", False)
            if isinstance(raw_milestone, bool):
                milestone = raw_milestone
            elif isinstance(raw_milestone, int) and raw_milestone in (0, 1):
                milestone = bool(raw_milestone)
            else:
                errors.append(
                    _error(
                        "invalid_activity",
                        f"活动[{index}] 的 milestone 必须为布尔值",
                        activity_id if isinstance(activity_id, str) else None,
                    )
                )
                valid = False
            raw_deps = item.get("predecessors", [])
            if raw_deps is None:
                raw_deps = []
            if not isinstance(raw_deps, (list, tuple)):
                errors.append(
                    _error(
                        "invalid_dependency",
                        f"活动 {activity_id} 的 predecessors 必须为列表",
                        activity_id if isinstance(activity_id, str) else None,
                    )
                )
                valid = False
                raw_deps = []
        else:
            errors.append(
                _error(
                    "invalid_activity",
                    f"活动[{index}] 类型无效: {type(item).__name__}，应为 Activity 或 dict",
                )
            )
            continue

        if not isinstance(activity_id, str) or not activity_id.strip():
            errors.append(_error("invalid_activity_id", f"活动[{index}] 的 ID 缺失或无效"))
            continue
        if activity_id in seen:
            errors.append(
                _error("duplicate_activity_id", f"活动 ID 重复: {activity_id}", activity_id)
            )
            valid = False
        seen.add(activity_id)
        if not _is_int(duration):
            errors.append(
                _error(
                    "invalid_duration",
                    f"活动 {activity_id} 的工期必须为整数工作日: {duration!r}",
                    activity_id,
                )
            )
            continue

        for raw in raw_deps:
            dep = _parse_dependency(raw, errors, activity_id)
            if dep is None:
                valid = False
            else:
                deps.append(dep)
        if not valid:
            continue
        try:
            parsed.append(
                Activity(
                    id=activity_id,
                    duration=duration,
                    name=name,
                    predecessors=tuple(deps),
                    milestone=milestone,
                )
            )
        except CPMError as exc:
            errors.append(_error(exc.code, str(exc), activity_id))
    return parsed


def _parse_options(options, durations: dict[str, int], errors: list[dict]) -> dict:
    """校验并复制 options；缺条目活动在后续处理中视为不可压缩。"""
    if options is None:
        options = {}
    if not isinstance(options, Mapping):
        errors.append(_error("invalid_options", "options 必须为 dict"))
        return {}

    normalized: dict[str, dict] = {}
    for activity_id in sorted(options.keys(), key=lambda v: str(v)):
        raw = options[activity_id]
        if not isinstance(activity_id, str) or activity_id not in durations:
            errors.append(
                _error(
                    "unknown_activity_id",
                    f"options 包含未知活动: {activity_id!r}",
                    activity_id if isinstance(activity_id, str) else None,
                )
            )
            continue
        if not isinstance(raw, Mapping):
            errors.append(
                _error(
                    "invalid_option",
                    f"活动 {activity_id} 的 options 必须为 dict，含 min_duration_days 与 cost_per_day",
                    activity_id,
                )
            )
            continue
        if "min_duration_days" not in raw or "cost_per_day" not in raw:
            errors.append(
                _error(
                    "invalid_option",
                    f"活动 {activity_id} 的 options 缺少 min_duration_days 或 cost_per_day",
                    activity_id,
                )
            )
            continue
        min_duration = raw.get("min_duration_days")
        if not _is_int(min_duration) or min_duration < 0:
            errors.append(
                _error(
                    "invalid_min_duration",
                    f"活动 {activity_id} 的 min_duration_days 必须为非负整数: {min_duration!r}",
                    activity_id,
                )
            )
            continue
        if min_duration > durations[activity_id]:
            errors.append(
                _error(
                    "min_duration_exceeds_duration",
                    f"活动 {activity_id} 的 min_duration_days={min_duration} 大于工期 {durations[activity_id]}",
                    activity_id,
                )
            )
            continue
        cost = _normalize_number(raw.get("cost_per_day"))
        if cost is None or cost < 0:
            errors.append(
                _error(
                    "invalid_cost_per_day",
                    f"活动 {activity_id} 的 cost_per_day 必须为非负有限数: {raw.get('cost_per_day')!r}",
                    activity_id,
                )
            )
            continue
        normalized[activity_id] = {
            "min_duration_days": min_duration,
            "cost_per_day": cost,
        }
    return normalized


def _validate_target(
    target_project_duration,
    target_reduction_days,
    max_cost,
    errors: list[dict],
) -> tuple[int | None, int | None, int | float | None]:
    """校验目标参数；返回 (有效目标工期入参, 有效削减天数入参, 有效 max_cost)。"""
    valid_duration = None
    valid_reduction = None
    valid_max_cost = None

    if target_project_duration is not None and target_reduction_days is not None:
        errors.append(
            _error(
                "conflicting_targets",
                "target_project_duration 与 target_reduction_days 不能同时给出",
            )
        )
    elif target_project_duration is None and target_reduction_days is None:
        errors.append(
            _error(
                "missing_target",
                "必须给出 target_project_duration 或 target_reduction_days 之一",
            )
        )

    if target_project_duration is not None:
        if not _is_int(target_project_duration) or target_project_duration < 0:
            errors.append(
                _error(
                    "invalid_target_project_duration",
                    f"target_project_duration 必须为非负整数: {target_project_duration!r}",
                )
            )
        else:
            valid_duration = target_project_duration
    if target_reduction_days is not None:
        if not _is_int(target_reduction_days) or target_reduction_days < 0:
            errors.append(
                _error(
                    "invalid_target_reduction_days",
                    f"target_reduction_days 必须为非负整数: {target_reduction_days!r}",
                )
            )
        else:
            valid_reduction = target_reduction_days
    if target_project_duration is not None and target_reduction_days is not None:
        valid_duration = None
        valid_reduction = None

    if max_cost is not None:
        normalized_max = _normalize_number(max_cost)
        if normalized_max is None or normalized_max < 0:
            errors.append(
                _error(
                    "invalid_max_cost",
                    f"max_cost 必须为非负有限数: {max_cost!r}",
                )
            )
        else:
            valid_max_cost = normalized_max
    return valid_duration, valid_reduction, valid_max_cost


def _effective_target(
    original_duration: int | None,
    valid_duration: int | None,
    valid_reduction: int | None,
) -> int | None:
    if original_duration is None:
        return None
    if valid_duration is not None:
        return valid_duration
    if valid_reduction is not None:
        return original_duration - valid_reduction
    return None


def _result(
    status: str,
    *,
    original_duration,
    achieved_duration,
    steps: list[dict],
    total_cost,
    remaining_gap,
    critical_path_before: list[str],
    critical_path_after: list[str],
    valid_duration,
    valid_reduction,
    valid_max_cost,
    effective_target,
    errors: list[dict],
) -> dict:
    if _is_int(original_duration) and _is_int(achieved_duration):
        reduction_days = original_duration - achieved_duration
    else:
        reduction_days = 0
    return {
        "status": status,
        "original_duration": original_duration,
        "achieved_duration": achieved_duration,
        "reduction_days": reduction_days,
        "total_cost": total_cost,
        "steps": steps,
        "remaining_gap": remaining_gap,
        "critical_path_before": list(critical_path_before),
        "critical_path_after": list(critical_path_after),
        "heuristic": "greedy_cost_slope",
        "not_optimal": True,
        "target_project_duration": valid_duration,
        "target_reduction_days": valid_reduction,
        "effective_target_duration": effective_target,
        "max_cost": valid_max_cost,
        "errors": list(errors),
    }


def analyze_crashing(
    activities: list[Activity] | list[dict],
    options: dict,
    *,
    target_project_duration: int | None = None,
    target_reduction_days: int | None = None,
    max_cost: float | None = None,
) -> dict:
    """用贪婪成本斜率启发式压缩工期并逐日重算 CPM。

    Args:
        activities: ``Activity`` 或 dict 列表。dict 键支持
            ``id``/``activity_id``、``duration``/``duration_days``、
            ``name``、``milestone`` 与
            ``predecessors``（每项为 Dependency、字符串或含
            ``id``/``predecessor_id``、``type``、``lag``/``lag_days`` 的 dict）。
        options: ``{activity_id: {"min_duration_days": int,
            "cost_per_day": number}}``；缺条目的活动视为不可压缩。
        target_project_duration: 与 ``target_reduction_days`` 二选一必填。
        target_reduction_days: 相对原始工期需削减的工作日数。
        max_cost: 累计压缩成本上限；下一步将超限时停止且不执行该步。

    Returns:
        含 ``status``（target_met/cannot_meet/cost_limit_reached/
        invalid_input）与逐日 ``steps`` 的 dict；非法输入时
        ``steps`` 为空且 ``errors`` 给出稳定代码。输入不被修改。
    """
    errors: list[dict] = []
    valid_duration, valid_reduction, valid_max_cost = _validate_target(
        target_project_duration, target_reduction_days, max_cost, errors
    )

    parse_errors_start = len(errors)
    parsed = _parse_activities(activities, errors)
    parse_failed = len(errors) > parse_errors_start or not parsed

    durations: dict[str, int] = {}
    normalized_options: dict[str, dict] = {}
    if not parse_failed:
        durations = {act.id: act.duration for act in parsed}
        normalized_options = _parse_options(options, durations, errors)

    if errors:
        original_duration = None
        critical_before: list[str] = []
        if not parse_failed and parsed:
            try:
                original_cpm = compute_cpm(parsed)
                original_duration = original_cpm.project_duration
                critical_before = list(original_cpm.critical_activities)
            except CPMError as exc:
                errors.append(_error(exc.code, str(exc)))
        effective = _effective_target(original_duration, valid_duration, valid_reduction)
        remaining_gap = (
            max(0, original_duration - effective)
            if original_duration is not None and effective is not None
            else None
        )
        return _result(
            "invalid_input",
            original_duration=original_duration,
            achieved_duration=original_duration,
            steps=[],
            total_cost=0,
            remaining_gap=remaining_gap,
            critical_path_before=critical_before,
            critical_path_after=critical_before,
            valid_duration=valid_duration,
            valid_reduction=valid_reduction,
            valid_max_cost=valid_max_cost,
            effective_target=effective,
            errors=errors,
        )

    try:
        current_cpm = compute_cpm(parsed)
    except CPMError as exc:
        invalid_errors = [_error(exc.code, str(exc))]
        return _result(
            "invalid_input",
            original_duration=None,
            achieved_duration=None,
            steps=[],
            total_cost=0,
            remaining_gap=None,
            critical_path_before=[],
            critical_path_after=[],
            valid_duration=valid_duration,
            valid_reduction=valid_reduction,
            valid_max_cost=valid_max_cost,
            effective_target=None,
            errors=invalid_errors,
        )

    original_duration = current_cpm.project_duration
    critical_before = list(current_cpm.critical_activities)
    effective = _effective_target(original_duration, valid_duration, valid_reduction)
    # 已在合法性校验后确认恰有一个有效目标，此处必非 None。
    assert effective is not None

    current_activities = list(parsed)
    current_durations = dict(durations)
    steps: list[dict] = []
    cumulative_cost = 0
    status: str

    if original_duration <= effective:
        return _result(
            "target_met",
            original_duration=original_duration,
            achieved_duration=original_duration,
            steps=[],
            total_cost=0,
            remaining_gap=0,
            critical_path_before=critical_before,
            critical_path_after=critical_before,
            valid_duration=valid_duration,
            valid_reduction=valid_reduction,
            valid_max_cost=valid_max_cost,
            effective_target=effective,
            errors=[],
        )

    # 每步至少把一个活动工期减 1 且不低于下限，步数有确定上界。
    max_steps = sum(
        max(0, current_durations[aid] - opt["min_duration_days"])
        for aid, opt in normalized_options.items()
    ) + 1

    while True:
        if current_cpm.project_duration <= effective:
            status = "target_met"
            break
        candidates = [
            aid
            for aid in current_cpm.critical_activities
            if aid in normalized_options
            and current_durations[aid] > normalized_options[aid]["min_duration_days"]
        ]
        if not candidates or len(steps) >= max_steps:
            status = "cannot_meet"
            break
        chosen_id = min(
            candidates,
            key=lambda aid: (normalized_options[aid]["cost_per_day"], aid),
        )
        incremental_cost = normalized_options[chosen_id]["cost_per_day"]
        if valid_max_cost is not None and cumulative_cost + incremental_cost > valid_max_cost:
            status = "cost_limit_reached"
            break

        project_before = current_cpm.project_duration
        from_duration = current_durations[chosen_id]
        to_duration = from_duration - 1
        trial_activities = [
            replace(act, duration=to_duration) if act.id == chosen_id else act
            for act in current_activities
        ]
        try:
            trial_cpm = compute_cpm(trial_activities)
        except CPMError as exc:  # 仅减工期不改变网络拓扑，正常不应发生
            errors = [_error(exc.code, str(exc), chosen_id)]
            return _result(
                "invalid_input",
                original_duration=original_duration,
                achieved_duration=current_cpm.project_duration,
                steps=steps,
                total_cost=cumulative_cost,
                remaining_gap=max(0, current_cpm.project_duration - effective),
                critical_path_before=critical_before,
                critical_path_after=list(current_cpm.critical_activities),
                valid_duration=valid_duration,
                valid_reduction=valid_reduction,
                valid_max_cost=valid_max_cost,
                effective_target=effective,
                errors=errors,
            )

        cumulative_cost = cumulative_cost + incremental_cost
        current_durations[chosen_id] = to_duration
        current_activities = trial_activities
        current_cpm = trial_cpm
        steps.append(
            {
                "activity_id": chosen_id,
                "from_duration": from_duration,
                "to_duration": to_duration,
                "project_duration_before": project_before,
                "project_duration_after": trial_cpm.project_duration,
                "incremental_cost": incremental_cost,
                "cumulative_cost": cumulative_cost,
            }
        )

    # R2.4.22：退出循环时回滚未能降低总工期的尾部无效压缩步骤
    # （可选活动已压到下限或关键路径切换后末步未缩短工期），
    # 避免报告为无效步骤支付成本。从末尾回滚直到末步有效为止。
    while steps and steps[-1]["project_duration_before"] == steps[-1]["project_duration_after"]:
        _tail = steps.pop()
        cumulative_cost -= _tail["incremental_cost"]
        current_durations[_tail["activity_id"]] = _tail["from_duration"]
        current_activities = [
            replace(act, duration=current_durations[act.id]) for act in current_activities
        ]
        try:
            current_cpm = compute_cpm(current_activities)
        except CPMError:
            break

    return _result(
        status,
        original_duration=original_duration,
        achieved_duration=current_cpm.project_duration,
        steps=steps,
        total_cost=cumulative_cost,
        remaining_gap=max(0, current_cpm.project_duration - effective),
        critical_path_before=critical_before,
        critical_path_after=list(current_cpm.critical_activities),
        valid_duration=valid_duration,
        valid_reduction=valid_reduction,
        valid_max_cost=valid_max_cost,
        effective_target=effective,
        errors=[],
    )
