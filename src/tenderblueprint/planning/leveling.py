"""资源平衡局部搜索（Phase 3）。

在不改变 CPM 基线、活动逻辑关系与项目工期的前提下，尝试把非关键活动
在其总时差内后移，降低资源峰值与限额违规。

算法边界：
- 确定性串行局部搜索；每次只移动一个活动，移动后重新检查依赖。
- 活动起点限制在 [ES, LS]，不压缩工期，不改变关键路径定义。
- 不是 RCPSP 最优解；达到评估上限仍无改进时明确报告。
"""

from __future__ import annotations

from dataclasses import replace

from .cpm import Activity, ActivityTimes
from .resources import build_resource_plan

MAX_EVALUATIONS = 5000

KIND_LABELS = {
    "labor": "作业人员",
    "management": "管理人员",
    "equipment": "机械设备",
    "material": "材料",
}


def _peak_max(resource: dict) -> float:
    # R2.4.24：不同 kinds（人/台/量纲各异）原始峰值不可直接混比；
    # 改用相对限额的超额比（peak/limit，违规 kind 优先），同 kind
    # 内比较仍保持原标度。无 limit 信息时退回原始峰值最大值。
    peaks = resource.get("peaks") or {}
    limits_map: dict[str, dict] = {}
    for v in resource.get("violations") or []:
        lid = str(v.get("limit_id") or "")
        if lid:
            limits_map[lid] = v
    ratios: list[float] = []
    for kind, peak in peaks.items():
        p = float(peak.get("peak") or 0)
        # peaks 按 kind 聚合；violations 按 limit 给出 peak/limit。
        for v in resource.get("violations") or []:
            if isinstance(peak, dict) and peak.get("kind") == kind:
                lim = float(v.get("limit") or 0)
                if lim > 0:
                    ratios.append(float(v.get("peak") or p) / lim)
    if ratios:
        return max(ratios)
    return max(
        (float(p.get("peak") or 0) for p in peaks.values() if isinstance(p, dict)),
        default=0.0,
    )


def _metrics(resource: dict) -> dict:
    return {
        "violations": len(resource.get("violations") or []),
        "peak_max": round(_peak_max(resource), 3),
        "peaks": resource.get("peaks") or {},
    }


def _better(left: dict, right: dict) -> bool:
    return (left["violations"], left["peak_max"]) < (
        right["violations"],
        right["peak_max"],
    )


def _dependency_ok(
    activities: list[Activity],
    by_id: dict[str, Activity],
    starts: dict[str, int],
    changed_id: str,
    new_start: int,
) -> bool:
    for activity in activities:
        succ_start = new_start if activity.id == changed_id else starts[activity.id]
        succ_finish = succ_start + activity.duration
        for dependency in activity.predecessors:
            predecessor = by_id.get(dependency.predecessor_id)
            if predecessor is None:
                continue
            pred_start = (
                new_start
                if dependency.predecessor_id == changed_id
                else starts[dependency.predecessor_id]
            )
            pred_finish = pred_start + predecessor.duration
            if dependency.type.value == "FS" and succ_start < pred_finish + dependency.lag:
                return False
            if dependency.type.value == "SS" and succ_start < pred_start + dependency.lag:
                return False
            if dependency.type.value == "FF" and succ_finish < pred_finish + dependency.lag:
                return False
            if dependency.type.value == "SF" and succ_finish < pred_start + dependency.lag:
                return False
    return True


def _shift_assignments(
    assignments: list[dict], activity_id: str, delta: int
) -> list[dict]:
    result = []
    for item in assignments:
        if item.get("activity_id") != activity_id:
            result.append(item)
            continue
        updated = dict(item)
        if updated.get("start_day") is not None:
            updated["start_day"] = int(updated["start_day"]) + delta
        if updated.get("end_day") is not None:
            updated["end_day"] = int(updated["end_day"]) + delta
        result.append(updated)
    return result


def _times_with_starts(
    times: dict[str, ActivityTimes], starts: dict[str, int]
) -> dict[str, ActivityTimes]:
    return {
        activity_id: replace(
            value,
            es=starts[activity_id],
            ef=starts[activity_id] + value.duration,
        )
        for activity_id, value in times.items()
    }


def level_resources(
    activities: list[Activity],
    times: dict[str, ActivityTimes],
    assignments: list[dict],
    limits: list[dict] | None,
    baseline_resource: dict,
    date_resolver=None,
    max_evaluations: int = MAX_EVALUATIONS,
) -> dict:
    limits = limits or []
    by_id = {activity.id: activity for activity in activities}
    starts = {activity_id: value.es for activity_id, value in times.items()}
    baseline_metrics = _metrics(baseline_resource)
    if baseline_resource.get("errors"):
        return {
            "status": "blocked",
            "baseline": baseline_metrics,
            "leveled": baseline_metrics,
            "moved_activities": [],
            "activities": [],
            "evaluations": 0,
            "evaluation_limit_reached": False,
            "max_evaluations": max_evaluations,
            "limitations": [
                "资源数据存在错误，未执行平衡",
                "先修正资源分配或活动引用后重试",
            ],
        }
    current_assignments = assignments
    current_metrics = baseline_metrics
    evaluations = 0
    capped = False
    moved: list[dict] = []

    candidates = sorted(
        (
            value
            for value in times.values()
            if value.duration > 0
            and value.total_float > 0
            and value.id in by_id
        ),
        key=lambda value: (-value.ls, -value.total_float, value.id),
    )

    for activity in candidates:
        best: tuple[int, list[dict], dict] | None = None
        for candidate_start in range(activity.es, activity.ls + 1):
            if candidate_start == starts[activity.id]:
                continue
            if evaluations >= max_evaluations:
                capped = True
                break
            if not _dependency_ok(
                activities, by_id, starts, activity.id, candidate_start
            ):
                continue
            trial_starts = dict(starts)
            trial_starts[activity.id] = candidate_start
            trial_times = _times_with_starts(times, trial_starts)
            delta = candidate_start - starts[activity.id]
            trial_assignments = _shift_assignments(
                current_assignments, activity.id, delta
            )
            trial_resource = build_resource_plan(
                trial_times,
                trial_assignments,
                limits,
                date_resolver=date_resolver,
            )
            evaluations += 1
            trial_metrics = _metrics(trial_resource)
            if _better(trial_metrics, current_metrics) and (
                best is None or _better(trial_metrics, best[2])
            ):
                best = (candidate_start, trial_assignments, trial_metrics)
        if best is not None:
            candidate_start, current_assignments, current_metrics = best
            previous = starts[activity.id]
            starts[activity.id] = candidate_start
            moved.append(
                {
                    "id": activity.id,
                    "name": activity.name,
                    "baseline_start": previous,
                    "leveled_start": candidate_start,
                    "delta": candidate_start - previous,
                    "total_float": activity.total_float,
                }
            )
        if capped:
            break

    # 以最终活动日期和累计平移后的显式区间复核，避免输出中间试算结果。
    if moved:
        current_metrics = _metrics(
            build_resource_plan(
                _times_with_starts(times, starts),
                current_assignments,
                limits,
                date_resolver=date_resolver,
            )
        )

    project_end = max((value.ef for value in times.values()), default=0)

    def finish_index(start: int, duration: int) -> int:
        if duration > 0:
            return start + duration - 1
        if project_end > 0 and start >= project_end:
            return project_end - 1
        return start

    activities_report = []
    for value in sorted(times.values(), key=lambda item: (item.es, item.id)):
        report = {
            "id": value.id,
            "name": value.name,
            "duration": value.duration,
            "baseline_start": value.es,
            "baseline_finish": value.ef,
            "leveled_start": starts[value.id],
            "leveled_finish": starts[value.id] + value.duration,
            "total_float": value.total_float,
            "moved": starts[value.id] != value.es,
        }
        if date_resolver is not None:
            report["baseline_start_date"] = date_resolver(value.es)
            report["baseline_finish_date"] = date_resolver(
                finish_index(value.es, value.duration)
            )
            report["leveled_start_date"] = date_resolver(starts[value.id])
            report["leveled_finish_date"] = date_resolver(
                finish_index(starts[value.id], value.duration)
            )
        activities_report.append(report)

    if not assignments:
        status = "not_applicable"
    elif moved:
        status = "improved"
    elif capped:
        status = "limit_reached"
    else:
        status = "no_improvement"

    return {
        "status": status,
        "baseline": baseline_metrics,
        "leveled": current_metrics,
        "moved_activities": moved,
        "activities": activities_report,
        "evaluations": evaluations,
        "evaluation_limit_reached": capped,
        "max_evaluations": max_evaluations,
        "limitations": [
            "确定性局部搜索，不保证全局最优或 RCPSP 最优",
            "只移动非关键活动，不改变活动逻辑关系与 CPM 工期",
            "未移动仍超限时需增加资源、调整工艺或人工决策",
        ],
    }
