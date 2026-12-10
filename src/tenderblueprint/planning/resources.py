"""资源计划：日投入量、峰值、工日与限额校验。

时间口径：整数工作日；区间 [start_day, end_day) 与 CPM 的 EF=ES+duration 一致。
未提供 start/end 时使用活动的最早开始/完成。资源种类与工种分别统计。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from .cpm import ActivityTimes

KIND_LABELS = {
    "labor": "作业人员",
    "management": "管理人员",
    "equipment": "机械设备",
    "material": "材料",
}


def build_resource_plan(
    times: dict[str, ActivityTimes],
    assignments: list[dict],
    limits: list[dict] | None = None,
    date_resolver: Callable[[int], str] | None = None,
) -> dict:
    series: dict[tuple[str, str], dict[int, float]] = defaultdict(lambda: defaultdict(float))
    issues: list[dict] = []
    assigned_activities: set[str] = set()

    for item in assignments:
        assignment_id = str(item.get("assignment_id") or "")
        activity_id = str(item.get("activity_id") or "")
        if activity_id not in times:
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
        assigned_activities.add(activity_id)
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
        activity = times[activity_id]
        start = item.get("start_day")
        end = item.get("end_day")
        start = activity.es if start is None else int(start)
        end = activity.ef if end is None else int(end)
        if end < start:
            issues.append(
                {
                    "code": "invalid_interval",
                    "severity": "error",
                    "assignment_id": assignment_id,
                    "message": f"资源区间结束早于开始: {start}..{end}",
                }
            )
            continue
        if start < activity.es or end > activity.ef:
            issues.append(
                {
                    "code": "assignment_outside_activity",
                    "severity": "warning",
                    "assignment_id": assignment_id,
                    "activity_id": activity_id,
                    "message": (
                        f"资源区间 {start}..{end} 超出活动最早区间 "
                        f"{activity.es}..{activity.ef}"
                    ),
                }
            )
        kind = str(item.get("resource_kind") or "labor")
        trade = str(item.get("trade") or "未分类")
        for day in range(start, end):
            series[(kind, trade)][day] += float(quantity)

    limits = limits or []
    violations: list[dict] = []
    peaks: dict[str, dict] = {}
    kind_series: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for (kind, trade), days in series.items():
        for day, qty in days.items():
            kind_series[kind][day] += qty
    kinds = sorted(set(kind_series) | {str(limit.get("resource_kind")) for limit in limits})
    for kind in kinds:
        days = kind_series.get(kind, {})
        peak_day = max(days, key=days.get) if days else None
        peak = days.get(peak_day, 0.0) if peak_day is not None else 0.0
        by_trade = {}
        for (k, trade), values in series.items():
            if k != kind:
                continue
            trade_peak_day = max(values, key=values.get) if values else None
            by_trade[trade] = {
                "peak": round(values.get(trade_peak_day, 0.0), 3)
                if trade_peak_day is not None
                else 0.0,
                "peak_day": None if trade_peak_day is None else trade_peak_day + 1,
            }
        peaks[kind] = {
            "label": KIND_LABELS.get(kind, kind),
            "peak": round(peak, 3),
            "peak_day": None if peak_day is None else peak_day + 1,
            "by_trade": by_trade,
        }
        if date_resolver is not None and peak_day is not None:
            peaks[kind]["peak_date"] = date_resolver(peak_day)

    for limit in limits:
        kind = str(limit.get("resource_kind") or "")
        trade = limit.get("trade")
        max_quantity = limit.get("max_quantity")
        if not isinstance(max_quantity, (int, float)):
            continue
        if trade:
            values = series.get((kind, str(trade)), {})
            peak = max(values.values()) if values else 0.0
            scope = f"{KIND_LABELS.get(kind, kind)}/{trade}"
        else:
            values = kind_series.get(kind, {})
            peak = max(values.values()) if values else 0.0
            scope = KIND_LABELS.get(kind, kind)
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
        totals[kind] = {
            "quantity_days": round(sum(days.values()), 3),
            "peak": peaks.get(kind, {}).get("peak", 0.0),
            "peak_day": peaks.get(kind, {}).get("peak_day"),
        }
        if "peak_date" in peaks.get(kind, {}):
            totals[kind]["peak_date"] = peaks[kind]["peak_date"]

    histogram = []
    for (kind, trade), days in sorted(series.items()):
        for day, quantity in sorted(days.items()):
            record = {
                "day": day + 1,
                "kind": kind,
                "trade": trade,
                "quantity": round(quantity, 3),
            }
            if date_resolver is not None:
                record["date"] = date_resolver(day)
            histogram.append(record)

    unassigned = sorted(set(times) - assigned_activities)
    return {
        "series": histogram,
        "peaks": peaks,
        "totals": totals,
        "violations": violations,
        "warnings": [i for i in issues if i["severity"] == "warning"],
        "errors": [i for i in issues if i["severity"] == "error"],
        "unassigned_activities": unassigned,
        "assignment_count": len(assignments),
    }
