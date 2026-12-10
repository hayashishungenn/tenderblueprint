"""多日历排程（Phase 3，T21 切片）。

日期口径（ADR-0035）：

- 活动持续时间在本活动日历内计工作日；开始日为本历工作日，
  完成日 = 开始日推进 ``duration-1`` 个本历工作日；duration=0 时
  完成日 = 开始日（里程碑）。
- 时距 lag 在后继活动日历内计工作日，可为负（向前回退）。
- FS：后继最早开始 = 后继日历中严格晚于「前置完成日按后继历移 lag 个工作日」
  的第一个工作日。
- SS：后继最早开始 = 前置开始日按后继历移 lag 个工作日后、
  后继历的第一个当日或之后工作日。
- FF：后继最早完成 = 前置完成日按后继历移 lag 个工作日后、
  后继历第一个当日或之后工作日，再由完成日反推开始日。
- SF：后继最早完成 = 前置开始日按后继历移 lag 个工作日后、
  后继历第一个当日或之后工作日，再由完成日反推开始日。
- 后推按同一关系反推，边界统一折算为本活动完成日上界，再反推最迟开始日。
- 总时差 = 本活动日历中 ES 到 LS 的工作日步数（有符号）；关键活动为 0。
- 活动最早开始不早于项目开始请求日在本历的第一个工作日（与单日历 CPM 的
  下界 0 对应）；请求日非本历工作日时顺延并告警。
- 项目完成日 = 所有活动完成日最大值。

未实现（不得宣称支持）：班次、时区、小时级工作日历、多日历 AOA。
资源峰值按自然日期统计（见 ``build_multi_resource_plan``），不按任何单一
日历的工作日序号拼接。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .cpm import (
    Activity,
    DependencyType,
    _topological_order,
    _validate,
)
from .work_calendar import MAX_SEARCH_DAYS, CalendarError, WorkCalendar

_ONE_DAY = timedelta(days=1)
_MAX_STEPS = MAX_SEARCH_DAYS * 40


class MultiCalendarError(ValueError):
    """多日历输入无效（code 供 plan.py 转换为 PlanError）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def snap_on_or_after(cal: WorkCalendar, day: date) -> date:
    return cal.start_on_or_after(day)


def snap_on_or_before(cal: WorkCalendar, day: date) -> date:
    current = day
    for _ in range(MAX_SEARCH_DAYS):
        if cal.is_workday(current):
            return current
        current -= _ONE_DAY
    raise CalendarError(
        "calendar_no_workday",
        f"日历 {cal.calendar_id} 在 {day.isoformat()} 前 {MAX_SEARCH_DAYS} 天内没有工作日",
    )


def snap_strictly_after(cal: WorkCalendar, day: date) -> date:
    return cal.start_on_or_after(day + _ONE_DAY)


def shift_workdays(cal: WorkCalendar, day: date, steps: int) -> date:
    """在 ``cal`` 内从 ``day`` 移 ``steps`` 个工作日（可负）；0 步原样返回。

    正步数从 ``day`` 的次日开始计数、负步数从前一日开始计数，
    与基日是否为本历工作日无关；落点（步数非 0 时）必为本历工作日。
    """
    if steps == 0:
        return day
    direction = _ONE_DAY if steps > 0 else -_ONE_DAY
    remaining = abs(steps)
    current = day
    for _ in range(_MAX_STEPS):
        current += direction
        if cal.is_workday(current):
            remaining -= 1
            if remaining == 0:
                return current
    raise CalendarError(
        "calendar_range_exceeded",
        f"工作日移位 {steps} 超出日历 {cal.calendar_id} 可映射范围",
    )


def finish_from_start(cal: WorkCalendar, start: date, duration: int) -> date:
    if duration == 0:
        return start
    return shift_workdays(cal, start, duration - 1)


def start_from_finish(cal: WorkCalendar, finish: date, duration: int) -> date:
    if duration == 0:
        return finish
    return shift_workdays(cal, finish, -(duration - 1))


def workdays_between(cal: WorkCalendar, start: date, end: date) -> int:
    """本历中从 ``start`` 到 ``end`` 的有符号工作日步数。

    ``end >= start`` 时数 (start, end] 区间内的工作日；
    ``end < start`` 时为负数。
    """
    if end == start:
        return 0
    if end < start:
        return -workdays_between(cal, end, start)
    count = 0
    current = start
    for _ in range(_MAX_STEPS):
        current += _ONE_DAY
        if current > end:
            return count
        if cal.is_workday(current):
            count += 1
    raise CalendarError(
        "calendar_range_exceeded",
        f"工作日计数超出日历 {cal.calendar_id} 可映射范围",
    )


def workday_dates_between(cal: WorkCalendar, start: date, end: date) -> list[date]:
    """[start, end] 区间内的本历工作日（按日期升序）。"""
    result: list[date] = []
    current = start
    for _ in range(_MAX_STEPS):
        if current > end:
            return result
        if cal.is_workday(current):
            result.append(current)
        current += _ONE_DAY
    raise CalendarError(
        "calendar_range_exceeded",
        f"工作日枚举超出日历 {cal.calendar_id} 可映射范围",
    )


def ordinal_before(cal: WorkCalendar, anchor: date, day: date) -> int:
    """``day`` 之前（不含 day）相对 ``anchor`` 的本历工作日序号差。

    anchor 为本历工作日且序号为 0；day=anchor+1 个自然日且其间无本历
    工作日时序号仍为 1 之类均按 [anchor, day) 内工作日计数定义
    （day < anchor 时取负）。供项目默认日历口径的整数索引使用。
    """
    if day >= anchor:
        count = 0
        current = anchor
        for _ in range(_MAX_STEPS):
            if current >= day:
                return count
            if cal.is_workday(current):
                count += 1
            current += _ONE_DAY
        raise CalendarError("calendar_range_exceeded", "项目索引超出可映射范围")
    count = 0
    current = day
    for _ in range(_MAX_STEPS):
        if current >= anchor:
            return -count
        if cal.is_workday(current):
            count += 1
        current += _ONE_DAY
    raise CalendarError("calendar_range_exceeded", "项目索引超出可映射范围")


@dataclass
class MultiActivityTimes:
    id: str
    name: str
    duration: int
    milestone: bool
    calendar_id: str
    start_date: date
    finish_date: date
    late_start_date: date
    late_finish_date: date
    total_float_days: int
    free_float_days: int
    critical: bool
    free_latest_start_date: date

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "duration": self.duration,
            "milestone": self.milestone,
            "calendar_id": self.calendar_id,
            "start_date": self.start_date.isoformat(),
            "finish_date": self.finish_date.isoformat(),
            "late_start_date": self.late_start_date.isoformat(),
            "late_finish_date": self.late_finish_date.isoformat(),
            "total_float_days": self.total_float_days,
            "free_float_days": self.free_float_days,
            "critical": self.critical,
        }


@dataclass
class MultiCalendarResult:
    requested_start_date: date
    project_calendar_id: str
    project_finish_date: date
    activities: dict[str, MultiActivityTimes]
    critical_activities: list[str]
    calendar_by_activity: dict[str, str]
    issues: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    adjusted_start_by_calendar: dict[str, date] = field(default_factory=dict)
    used_calendar_ids: list[str] = field(default_factory=list)


def _forward_candidate_start(
    dep_type: DependencyType,
    lag: int,
    pred_start: date,
    pred_finish: date,
    succ_cal: WorkCalendar,
    succ_duration: int,
) -> date:
    if dep_type is DependencyType.FS:
        return snap_strictly_after(
            succ_cal, shift_workdays(succ_cal, pred_finish, lag)
        )
    if dep_type is DependencyType.SS:
        return snap_on_or_after(succ_cal, shift_workdays(succ_cal, pred_start, lag))
    if dep_type is DependencyType.FF:
        cand_finish = snap_on_or_after(
            succ_cal, shift_workdays(succ_cal, pred_finish, lag)
        )
    else:  # SF
        cand_finish = snap_on_or_after(
            succ_cal, shift_workdays(succ_cal, pred_start, lag)
        )
    return start_from_finish(succ_cal, cand_finish, succ_duration)


def _backward_finish_bound(
    dep_type: DependencyType,
    lag: int,
    succ_start_limit: date,
    succ_finish_limit: date,
    succ_cal: WorkCalendar,
    pred_cal: WorkCalendar,
    pred_duration: int,
) -> date:
    """由后继最迟开始/完成反推本活动完成日上界（本历工作日）。"""
    if dep_type is DependencyType.FS:
        bound = shift_workdays(succ_cal, succ_start_limit - _ONE_DAY, -lag)
        return snap_on_or_before(pred_cal, bound)
    if dep_type is DependencyType.FF:
        bound = shift_workdays(succ_cal, succ_finish_limit, -lag)
        return snap_on_or_before(pred_cal, bound)
    if dep_type is DependencyType.SS:
        bound = shift_workdays(succ_cal, succ_start_limit, -lag)
        cand_start = snap_on_or_before(pred_cal, bound)
        return finish_from_start(pred_cal, cand_start, pred_duration)
    # SF
    bound = shift_workdays(succ_cal, succ_finish_limit, -lag)
    cand_start = snap_on_or_before(pred_cal, bound)
    return finish_from_start(pred_cal, cand_start, pred_duration)


def compute_multi_calendar(
    activities: list[Activity],
    calendars: dict[str, WorkCalendar],
    requested_start: date,
    default_calendar_id: str,
    calendar_by_activity: dict[str, str] | None = None,
) -> MultiCalendarResult:
    """多日历前推/后推。活动日历由映射或 ``Activity.calendar_id`` 或默认日历确定。"""
    if not activities:
        raise MultiCalendarError("empty_network", "活动列表为空")
    if not default_calendar_id:
        raise MultiCalendarError(
            "calendar_required", "存在多个日历，未指定项目默认日历（--calendar 或 id=default）"
        )
    if default_calendar_id not in calendars:
        raise MultiCalendarError(
            "calendar_not_found",
            f"未登记日历: {default_calendar_id}",
            {"calendar_id": default_calendar_id},
        )

    by_id: dict[str, Activity] = {}
    for act in activities:
        if act.id in by_id:
            raise MultiCalendarError(
                "duplicate_activity_id", f"活动 ID 重复: {act.id}"
            )
        by_id[act.id] = act

    try:
        preds = _validate(by_id)
    except Exception as exc:  # CPMError，保留 code 供上层转换
        code = getattr(exc, "code", "invalid_network")
        raise MultiCalendarError(code, str(exc), getattr(exc, "details", {}) or {}) from exc
    try:
        order = _topological_order(by_id, preds)
    except Exception as exc:
        code = getattr(exc, "code", "invalid_network")
        raise MultiCalendarError(code, str(exc), getattr(exc, "details", {}) or {}) from exc

    cal_of: dict[str, str] = {}
    for act in activities:
        cid = None
        if calendar_by_activity is not None:
            cid = calendar_by_activity.get(act.id)
        if not cid:
            cid = act.calendar_id or default_calendar_id
        if cid not in calendars:
            raise MultiCalendarError(
                "calendar_not_found",
                f"活动 {act.id} 引用未登记日历: {cid}",
                {"activity_id": act.id, "calendar_id": cid},
            )
        cal_of[act.id] = str(cid)

    used = sorted(set(cal_of.values()))
    adjusted: dict[str, date] = {}
    warnings: list[dict] = []
    for cid in used:
        cal = calendars[cid]
        first = snap_on_or_after(cal, requested_start)
        adjusted[cid] = first
        if first != requested_start:
            warnings.append(
                {
                    "code": "start_date_adjusted",
                    "severity": "warning",
                    "calendar_id": cid,
                    "message": (
                        f"开始日期 {requested_start.isoformat()} 不是日历 {cid} 的工作日，"
                        f"已顺延到 {first.isoformat()}"
                    ),
                }
            )

    # 前推
    start_of: dict[str, date] = {}
    finish_of: dict[str, date] = {}
    for aid in order:
        act = by_id[aid]
        own_cal = calendars[cal_of[aid]]
        candidates = [adjusted[cal_of[aid]]]
        for dep in preds[aid]:
            pid = dep.predecessor_id
            candidates.append(
                _forward_candidate_start(
                    dep.type,
                    dep.lag,
                    start_of[pid],
                    finish_of[pid],
                    own_cal,
                    act.duration,
                )
            )
        start = max(candidates)
        start_of[aid] = start
        finish_of[aid] = finish_from_start(own_cal, start, act.duration)

    project_finish = max(finish_of.values())

    successors: dict[str, list[tuple[str, object]]] = {aid: [] for aid in by_id}
    for succ_id, deps in preds.items():
        for dep in deps:
            successors[dep.predecessor_id].append((succ_id, dep))

    # 后推
    late_finish_of: dict[str, date] = {}
    late_start_of: dict[str, date] = {}
    for aid in reversed(order):
        act = by_id[aid]
        pred_cal = calendars[cal_of[aid]]
        bounds = [snap_on_or_before(pred_cal, project_finish)]
        for succ_id, dep in successors[aid]:
            succ_cal = calendars[cal_of[succ_id]]
            bounds.append(
                _backward_finish_bound(
                    dep.type,
                    dep.lag,
                    late_start_of[succ_id],
                    late_finish_of[succ_id],
                    succ_cal,
                    pred_cal,
                    act.duration,
                )
            )
        lf = min(bounds)
        late_finish_of[aid] = lf
        late_start_of[aid] = start_from_finish(pred_cal, lf, act.duration)

    # 自由时差（本历工作日）：以紧后活动最早时间为限反推本活动最迟开始日
    free_latest: dict[str, date] = {}
    for aid in order:
        act = by_id[aid]
        pred_cal = calendars[cal_of[aid]]
        if not successors[aid]:
            free_latest[aid] = late_start_of[aid]
            continue
        cands: list[date] = []
        for succ_id, dep in successors[aid]:
            succ_cal = calendars[cal_of[succ_id]]
            lf_bound = _backward_finish_bound(
                dep.type,
                dep.lag,
                start_of[succ_id],
                finish_of[succ_id],
                succ_cal,
                pred_cal,
                act.duration,
            )
            cands.append(start_from_finish(pred_cal, lf_bound, act.duration))
        free_latest[aid] = min(cands)

    issues: list[dict] = []
    times: dict[str, MultiActivityTimes] = {}
    for aid in order:
        act = by_id[aid]
        cal = calendars[cal_of[aid]]
        total_float = workdays_between(cal, start_of[aid], late_start_of[aid])
        free_float = workdays_between(cal, start_of[aid], free_latest[aid])
        if total_float < 0:
            issues.append(
                {
                    "code": "negative_total_float",
                    "severity": "error",
                    "activity_id": aid,
                    "total_float_days": total_float,
                    "message": "总时差为负，网络或时距约束不一致",
                }
            )
        if free_float < 0:
            issues.append(
                {
                    "code": "negative_free_float",
                    "severity": "error",
                    "activity_id": aid,
                    "free_float_days": free_float,
                    "message": "自由时差为负，前后活动时间约束冲突",
                }
            )
        times[aid] = MultiActivityTimes(
            id=aid,
            name=act.name,
            duration=act.duration,
            milestone=act.milestone,
            calendar_id=cal_of[aid],
            start_date=start_of[aid],
            finish_date=finish_of[aid],
            late_start_date=late_start_of[aid],
            late_finish_date=late_finish_of[aid],
            total_float_days=total_float,
            free_float_days=free_float,
            critical=total_float == 0,
            free_latest_start_date=free_latest[aid],
        )

    critical = [aid for aid in order if times[aid].critical]
    if len(critical) > 1:
        issues.append(
            {
                "code": "multiple_critical_paths",
                "severity": "info",
                "activities": critical,
                "message": "存在多个总时差为 0 的活动，可能有多条关键路径",
            }
        )

    return MultiCalendarResult(
        requested_start_date=requested_start,
        project_calendar_id=default_calendar_id,
        project_finish_date=project_finish,
        activities=times,
        critical_activities=critical,
        calendar_by_activity=dict(cal_of),
        issues=issues,
        warnings=warnings,
        adjusted_start_by_calendar=adjusted,
        used_calendar_ids=used,
    )


def build_multi_resource_plan(
    result: MultiCalendarResult,
    calendars: dict[str, WorkCalendar],
    assignments: list[dict],
    limits: list[dict] | None = None,
) -> dict:
    """按自然日期统计资源：活动仅在其本历工作日计入。

    峰值按同一自然日跨活动/工种累加（人数按当日实际在场叠加）。
    显式 ``start_day``/``end_day``（整数）解释为自请求开始日的自然日偏移
    [天]，仅与活动本历工作日集合求交；不提供时按活动全期本历工作日。
    输出形状与单日历 ``build_resource_plan`` 一致，另含
    ``resource_calendar_scope="calendar_date"``；``day`` 为自请求开始日
    起的自然日序号（1 起，非工作日序号）。
    """
    from collections import defaultdict

    from .resources import KIND_LABELS

    series: dict[tuple[str, str], dict[date, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    issues: list[dict] = []
    assigned: set[str] = set()
    anchor = result.requested_start_date

    for item in assignments:
        assignment_id = str(item.get("assignment_id") or "")
        activity_id = str(item.get("activity_id") or "")
        if activity_id not in result.activities:
            issues.append(
                {
                    "code": "unknown_activity",
                    "severity": "error",
                    "assignment_id": assignment_id,
                    "activity_id": activity_id,
                    "message": f"资源分配引用了不存在的活动: {activity_id}",
                }
            )
            continue
        assigned.add(activity_id)
        quantity = item.get("quantity")
        if not isinstance(quantity, (int, float)) or isinstance(quantity, bool):
            issues.append(
                {
                    "code": "invalid_quantity",
                    "severity": "error",
                    "assignment_id": assignment_id,
                    "message": "资源数量必须为数值",
                }
            )
            continue
        if quantity < 0:
            issues.append(
                {
                    "code": "negative_quantity",
                    "severity": "error",
                    "assignment_id": assignment_id,
                    "message": "资源数量为负",
                }
            )
            continue
        if quantity == 0:
            continue
        times = result.activities[activity_id]
        cal = calendars[times.calendar_id]
        workdays = workday_dates_between(cal, times.start_date, times.finish_date)
        raw_start = item.get("start_day")
        raw_end = item.get("end_day")
        if raw_start is None and raw_end is None:
            use_days = workdays
        else:
            if isinstance(raw_start, bool) or isinstance(raw_end, bool) or not (
                isinstance(raw_start, int) and isinstance(raw_end, int)
            ):
                # 仅给一个端点或非整数：视为无效区间（默认补齐另一端不猜测）
                issues.append(
                    {
                        "code": "invalid_interval",
                        "severity": "error",
                        "assignment_id": assignment_id,
                        "message": "多日历模式下资源区间需同时给出整数 start_day/end_day（自请求开始日的自然日偏移）",
                    }
                )
                continue
            if raw_end < raw_start:
                issues.append(
                    {
                        "code": "invalid_interval",
                        "severity": "error",
                        "assignment_id": assignment_id,
                        "message": f"资源区间结束早于开始: {raw_start}..{raw_end}",
                    }
                )
                continue
            win_start = anchor + timedelta(days=int(raw_start))
            win_end = anchor + timedelta(days=int(raw_end))  # 排他
            if win_start < times.start_date or win_end > times.finish_date + _ONE_DAY:
                issues.append(
                    {
                        "code": "assignment_outside_activity",
                        "severity": "warning",
                        "assignment_id": assignment_id,
                        "activity_id": activity_id,
                        "message": (
                            f"资源区间 {win_start.isoformat()}..{win_end.isoformat()} 超出活动日期区间 "
                            f"{times.start_date.isoformat()}..{times.finish_date.isoformat()}"
                        ),
                    }
                )
            use_days = [d for d in workdays if win_start <= d < win_end]
        kind = str(item.get("resource_kind") or "labor")
        trade = str(item.get("trade") or "未分类")
        for day in use_days:
            series[(kind, trade)][day] += float(quantity)

    def day_no(d: date) -> int:
        return (d - anchor).days + 1

    limits = limits or []
    kind_series: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    for (kind, trade), days in series.items():
        for day, qty in days.items():
            kind_series[kind][day] += qty

    peaks: dict[str, dict] = {}
    kinds = sorted(
        set(kind_series) | {str(limit.get("resource_kind")) for limit in limits}
    )
    for kind in kinds:
        days = dict(kind_series.get(kind, {}))
        peak_date = None
        peak = 0.0
        for d in sorted(days):
            if peak_date is None or days[d] > peak:
                peak_date, peak = d, days[d]
        by_trade: dict[str, dict] = {}
        for (k, trade), values in sorted(series.items()):
            if k != kind:
                continue
            t_peak_date = None
            t_peak = 0.0
            for d in sorted(values):
                if t_peak_date is None or values[d] > t_peak:
                    t_peak_date, t_peak = d, values[d]
            by_trade[trade] = {
                "peak": round(t_peak, 3),
                "peak_day": None if t_peak_date is None else day_no(t_peak_date),
                "peak_date": None if t_peak_date is None else t_peak_date.isoformat(),
            }
        peaks[kind] = {
            "label": KIND_LABELS.get(kind, kind),
            "peak": round(peak, 3),
            "peak_day": None if peak_date is None else day_no(peak_date),
            "peak_date": None if peak_date is None else peak_date.isoformat(),
            "by_trade": by_trade,
        }

    violations: list[dict] = []
    for limit in limits:
        kind = str(limit.get("resource_kind") or "")
        trade = limit.get("trade")
        max_quantity = limit.get("max_quantity")
        if not isinstance(max_quantity, (int, float)):
            continue
        if trade:
            values: dict[date, float] = dict(series.get((kind, str(trade)), {}))
            scope = f"{KIND_LABELS.get(kind, kind)}/{trade}"
        else:
            values = dict(kind_series.get(kind, {}))
            scope = KIND_LABELS.get(kind, kind)
        peak = max(values.values()) if values else 0.0
        if peak > float(max_quantity) + 1e-9:
            violations.append(
                {
                    "code": "resource_limit_exceeded",
                    "severity": "error",
                    "limit_id": limit.get("limit_id"),
                    "scope": scope,
                    "peak": round(float(peak), 3),
                    "limit": float(max_quantity),
                    "message": f"{scope}峰值 {peak:g} 超过限额 {max_quantity:g}",
                }
            )

    totals = {}
    for kind in ("labor", "management", "equipment", "material"):
        days = kind_series.get(kind, {})
        info = peaks.get(kind, {})
        totals[kind] = {
            "quantity_days": round(sum(days.values()), 3),
            "peak": info.get("peak", 0.0),
            "peak_day": info.get("peak_day"),
        }
        if info.get("peak_date") is not None:
            totals[kind]["peak_date"] = info["peak_date"]

    histogram = []
    for (kind, trade), days in sorted(series.items()):
        for day in sorted(days):
            histogram.append(
                {
                    "day": day_no(day),
                    "date": day.isoformat(),
                    "kind": kind,
                    "trade": trade,
                    "quantity": round(days[day], 3),
                }
            )

    unassigned = sorted(set(result.activities) - assigned)
    return {
        "series": histogram,
        "peaks": peaks,
        "totals": totals,
        "violations": violations,
        "warnings": [i for i in issues if i["severity"] == "warning"],
        "errors": [i for i in issues if i["severity"] == "error"],
        "unassigned_activities": unassigned,
        "assignment_count": len(assignments),
        "resource_calendar_scope": "calendar_date",
    }
