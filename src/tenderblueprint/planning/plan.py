"""进度与资源计划（Phase 3 基础能力）。

已实现：整数工作日 CPM、关键路径、时差、资源日投入、峰值、限额校验；
可选项目级单日历，将工作日索引映射为实际日期（周末、节假日、调休补班）。
未实现：多日历、资源平衡、工期压缩、MS Project/P6 交换。
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from pathlib import Path

from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)
from .cpm import Activity, CPMError, Dependency, compute_cpm
from .leveling import level_resources as run_resource_leveling
from .resources import build_resource_plan
from .work_calendar import CalendarError, WorkCalendar, parse_iso_date


class PlanError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PlanError("invalid_json", f"{filename} 解析失败: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def _build_activities(items: list[dict]) -> list[Activity]:
    errors: list[dict] = []
    activities: list[Activity] = []
    for index, item in enumerate(items):
        messages = validate_document(item, "activity")
        if messages:
            errors.extend(
                {"path": f"activities.json[{index}]", "message": message}
                for message in messages
            )
            continue
        deps = []
        for dep in item.get("predecessors") or []:
            deps.append(
                Dependency(
                    predecessor_id=str(dep.get("id")),
                    type=dep.get("type") or "FS",
                    lag=int(dep.get("lag_days") or 0),
                )
            )
        activities.append(
            Activity(
                id=str(item.get("id")),
                duration=int(item.get("duration_days") or 0),
                name=str(item.get("name") or ""),
                predecessors=tuple(deps),
                milestone=bool(item.get("milestone")),
            )
        )
    if errors:
        raise PlanError("invalid_activity", "活动数据未通过 schema 校验", {"errors": errors})
    return activities


def _load_calendar(root: Path, calendar_id: str | None) -> WorkCalendar:
    items = _items(root, "calendars.json")
    errors = []
    for index, item in enumerate(items):
        for message in validate_document(item, "calendar"):
            errors.append({"path": f"calendars.json[{index}]", "message": message})
    if errors:
        raise PlanError(
            "invalid_calendar", "日历数据未通过 schema 校验", {"errors": errors}
        )
    if not items:
        if calendar_id:
            raise PlanError("calendar_not_found", f"未登记日历: {calendar_id}")
        return WorkCalendar.default()
    if calendar_id:
        selected = next(
            (item for item in items if str(item.get("calendar_id")) == calendar_id),
            None,
        )
        if selected is None:
            raise PlanError("calendar_not_found", f"未登记日历: {calendar_id}")
    elif len(items) == 1:
        selected = items[0]
    else:
        raise PlanError(
            "calendar_ambiguous",
            "存在多个日历，请用 --calendar 指定；多日历并行排程未实现",
            {"calendar_ids": [item.get("calendar_id") for item in items]},
        )
    try:
        return WorkCalendar.from_dict(selected)
    except CalendarError as exc:
        raise PlanError(f"calendar_{exc.code}", str(exc), exc.details) from exc


def build_plan(
    project_dir: Path,
    *,
    start_date: str | None = None,
    calendar_id: str | None = None,
    level_resources: bool = False,
) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="plan"):
        state = load_state(root)
        # P0-05：先清理旧产物，失败时不留下可被误当成功的旧计划
        for stale in (
            root / "plans" / "schedule.json",
            root / "plans" / "schedule.csv",
            root / "plans" / "resource-plan.json",
            root / "plans" / "resource-histogram.csv",
            root / "plans" / "resource-leveling.json",
        ):
            if stale.exists():
                stale.unlink()
        activity_items = _items(root, "activities.json")
        if not activity_items:
            raise PlanError("no_activities", "尚未登记活动，无法计算进度")
        activities = _build_activities(activity_items)
        try:
            cpm = compute_cpm(activities)
        except CPMError as exc:
            raise PlanError(f"cpm_{exc.code}", str(exc), exc.details) from exc

        if calendar_id and not start_date:
            raise PlanError(
                "start_date_required", "指定日历时必须同时提供 --start-date"
            )
        work_calendar: WorkCalendar | None = None
        calendar_info: dict | None = None
        calendar_warnings: list[dict] = []
        date_resolver: Callable[[int], str] | None = None
        if not start_date:
            used_calendars = sorted(
                {
                    str(item.get("calendar_id"))
                    for item in activity_items
                    if item.get("calendar_id")
                }
            )
            if used_calendars:
                calendar_warnings.append(
                    {
                        "code": "calendar_not_applied",
                        "severity": "warning",
                        "message": (
                            "活动指定了日历 "
                            + "、".join(used_calendars)
                            + "，但未提供 --start-date；本次只输出工作日索引"
                        ),
                    }
                )
        if start_date:
            work_calendar = _load_calendar(root, calendar_id)
            try:
                requested_start = parse_iso_date(start_date, "start_date")
            except CalendarError as exc:
                raise PlanError(f"calendar_{exc.code}", str(exc), exc.details) from exc
            for item in activity_items:
                item_calendar = str(item.get("calendar_id") or "")
                if item_calendar and item_calendar != work_calendar.calendar_id:
                    raise PlanError(
                        "multi_calendar_not_implemented",
                        f"活动 {item.get('id')} 使用日历 {item_calendar}；当前只支持单日历",
                    )
            project_start = work_calendar.start_on_or_after(requested_start)
            if project_start != requested_start:
                calendar_warnings.append(
                    {
                        "code": "start_date_adjusted",
                        "severity": "warning",
                        "message": (
                            f"开始日期 {requested_start.isoformat()} 不是工作日，"
                            f"已顺延到 {project_start.isoformat()}"
                        ),
                    }
                )

            def resolve(day_index: int) -> str:
                try:
                    return work_calendar.date_at(project_start, day_index).isoformat()
                except CalendarError as exc:
                    raise PlanError(
                        f"calendar_{exc.code}", str(exc), exc.details
                    ) from exc

            date_resolver = resolve
            project_finish = resolve(max(cpm.project_duration - 1, 0))
            calendar_info = {
                "calendar_id": work_calendar.calendar_id,
                "name": work_calendar.name,
                "workweek": sorted(work_calendar.workweek),
                "holiday_count": len(work_calendar.holidays),
                "extra_workday_count": len(work_calendar.extra_workdays),
                "requested_start_date": requested_start.isoformat(),
                "project_start_date": project_start.isoformat(),
                "project_finish_date": project_finish,
                "warnings": calendar_warnings,
            }

        assignments = _items(root, "resource_assignments.json")
        limits = _items(root, "resource_limits.json")
        assignment_errors = []
        for index, item in enumerate(assignments):
            for message in validate_document(item, "resource_assignment"):
                assignment_errors.append(
                    {"path": f"resource_assignments.json[{index}]", "message": message}
                )
        if assignment_errors:
            raise PlanError(
                "invalid_resource_assignment",
                "资源分配数据未通过 schema 校验",
                {"errors": assignment_errors},
            )
        limit_errors = []
        for index, item in enumerate(limits):
            for message in validate_document(item, "resource_limit"):
                limit_errors.append({"path": f"resource_limits.json[{index}]", "message": message})
        if limit_errors:
            raise PlanError(
                "invalid_resource_limit",
                "资源限额数据未通过 schema 校验",
                {"errors": limit_errors},
            )

        resource = build_resource_plan(
            cpm.activities, assignments, limits, date_resolver=date_resolver
        )
        cpm_errors = [i for i in cpm.issues if i.get("severity") == "error"]
        blockers = bool(cpm_errors or resource["errors"] or resource["violations"])
        leveling_report = None
        if level_resources:
            leveling_report = run_resource_leveling(
                activities,
                cpm.activities,
                assignments,
                limits,
                resource,
                date_resolver=date_resolver,
            )

        schedule_rows = []
        for item in activity_items:
            aid = str(item.get("id"))
            t = cpm.activities[aid]
            preds = ";".join(
                f"{p.get('id')}:{p.get('type') or 'FS'}:{int(p.get('lag_days') or 0)}"
                for p in item.get("predecessors") or []
            )
            row = {
                "id": aid,
                "name": t.name,
                "duration": t.duration,
                "es": t.es,
                "ef": t.ef,
                "ls": t.ls,
                "lf": t.lf,
                "total_float": t.total_float,
                "free_float": t.free_float,
                "critical": t.critical,
                "predecessors": preds,
            }
            if date_resolver is not None:
                if t.duration > 0:
                    start_index = t.es
                    finish_index = t.ef - 1
                else:
                    start_index = t.es
                    if cpm.project_duration > 0 and start_index >= cpm.project_duration:
                        start_index = cpm.project_duration - 1
                    finish_index = start_index
                row["start_date"] = date_resolver(start_index)
                row["finish_date"] = date_resolver(finish_index)
            schedule_rows.append(row)
        schedule_rows.sort(key=lambda r: (r["es"], r["id"]))

        plans_dir = root / "plans"
        plans_dir.mkdir(parents=True, exist_ok=True)
        schedule_report = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "project_duration_workdays": cpm.project_duration,
            "activities": schedule_rows,
            "critical_activities": cpm.critical_activities,
            "cpm_issues": cpm.issues,
            "resource_summary": {
                "assignment_count": resource["assignment_count"],
                "peaks": resource["peaks"],
                "totals": resource["totals"],
                "unassigned_activities": resource["unassigned_activities"],
                "violations": resource["violations"],
                "warnings": resource["warnings"],
                "errors": resource["errors"],
            },
            "blockers": blockers,
            "calendar": calendar_info,
            "calendar_warnings": calendar_warnings,
            "resource_leveling": leveling_report,
            "limitations": [
                (
                    "单日历日期映射；多日历、班次与时区换算未实现"
                    if calendar_info
                    else "整数工作日，无日历日期/多日历"
                ),
                "无资源平衡、赶工与工期压缩",
                "不支持 MS Project/P6 原生格式",
            ],
        }
        atomic_write_json(plans_dir / "schedule.json", schedule_report)
        atomic_write_json(plans_dir / "resource-plan.json", resource)
        _write_schedule_csv(plans_dir / "schedule.csv", schedule_rows)
        _write_histogram_csv(plans_dir / "resource-histogram.csv", resource["series"])
        if leveling_report is not None:
            atomic_write_json(plans_dir / "resource-leveling.json", leveling_report)

        stage = state.setdefault("stages", {}).setdefault(
            "planning",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["artifacts"] = [
            {"artifact_id": "schedule", "path": "plans/schedule.json"},
            {"artifact_id": "schedule-csv", "path": "plans/schedule.csv"},
            {"artifact_id": "resource-plan", "path": "plans/resource-plan.json"},
            {"artifact_id": "resource-histogram", "path": "plans/resource-histogram.csv"},
        ]
        if leveling_report is not None:
            stage["artifacts"].append(
                {
                    "artifact_id": "resource-leveling",
                    "path": "plans/resource-leveling.json",
                }
            )
        save_state(root, state)
        return schedule_report


def _write_schedule_csv(path: Path, rows: list[dict]) -> None:
    fields = [
        "id",
        "name",
        "duration",
        "es",
        "ef",
        "ls",
        "lf",
        "total_float",
        "free_float",
        "critical",
        "predecessors",
    ]
    if rows and "start_date" in rows[0]:
        fields.extend(["start_date", "finish_date"])
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fields})


def _write_histogram_csv(path: Path, rows: list[dict]) -> None:
    fields = ["day", "kind", "trade", "quantity"]
    if rows and "date" in rows[0]:
        fields.insert(1, "date")
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fields})
