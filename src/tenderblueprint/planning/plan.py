"""进度与资源计划（Phase 3 基础能力）。

已实现：整数工作日 CPM、关键路径、时差、资源日投入、峰值、限额校验；
可选项目级单日历，将工作日索引映射为实际日期（周末、节假日、调休补班）；
提供 ``--start-date`` 且活动按多个日历分组时按活动本历计算日期（T21，
见 planning/multi_calendar.py 与 ADR-0035）。
未实现：班次/时区、资源平衡多日历版、工期压缩、MS Project/P6 交换。
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from datetime import timedelta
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
from .multi_calendar import (
    MultiCalendarError,
    MultiCalendarResult,
    build_multi_resource_plan,
    compute_multi_calendar,
    ordinal_before,
    snap_on_or_after,
)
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
                calendar_id=str(item.get("calendar_id")).strip()
                if item.get("calendar_id")
                else None,
            )
        )
    if errors:
        raise PlanError("invalid_activity", "活动数据未通过 schema 校验", {"errors": errors})
    return activities


def _load_calendars(root: Path) -> dict[str, WorkCalendar]:
    """加载 calendars.json 全部日历（校验 schema 并检测重复 ID）。"""
    items = _items(root, "calendars.json")
    errors = []
    for index, item in enumerate(items):
        for message in validate_document(item, "calendar"):
            errors.append({"path": f"calendars.json[{index}]", "message": message})
    if errors:
        raise PlanError(
            "invalid_calendar", "日历数据未通过 schema 校验", {"errors": errors}
        )
    calendars: dict[str, WorkCalendar] = {}
    for item in items:
        try:
            cal = WorkCalendar.from_dict(item)
        except CalendarError as exc:
            raise PlanError(f"calendar_{exc.code}", str(exc), exc.details) from exc
        if cal.calendar_id in calendars:
            raise PlanError(
                "duplicate_calendar_id",
                f"日历 ID 重复: {cal.calendar_id}",
                {"calendar_id": cal.calendar_id},
            )
        calendars[cal.calendar_id] = cal
    return calendars


def _select_calendars(
    calendars: dict[str, WorkCalendar],
    requested_calendar_id: str | None,
    activity_items: list[dict],
) -> tuple[str, str, dict[str, str], dict[str, WorkCalendar]]:
    """选择单日历或多日历路径（ADR-0035 选择规则）。

    返回 (mode, default_calendar_id, calendar_by_activity, calendars)，
    mode 为 ``single`` 或 ``multi``。``--calendar`` 语义为项目默认日历：
    未标注活动的历，及多日历时项目口径的历。无 ``--calendar`` 时登记中
    id 为 ``default`` 的日历为默认；仅登记一个日历时为默认；均无则多
    日历（活动引用多个历）报 ``calendar_required``，且无任何活动引用、
    未标注活动无默认可选时报 ``calendar_ambiguous``（保持 ADR-0020 行为）。
    """
    refs: dict[str, str | None] = {}
    for item in activity_items:
        cid = str(item.get("calendar_id") or "").strip() or None
        refs[str(item.get("id"))] = cid
    distinct_refs = sorted({cid for cid in refs.values() if cid})

    if not calendars and not requested_calendar_id:
        if not distinct_refs or distinct_refs == ["default"]:
            calendars = {"default": WorkCalendar.default()}

    if requested_calendar_id and requested_calendar_id not in calendars:
        raise PlanError(
            "calendar_not_found", f"未登记日历: {requested_calendar_id}"
        )
    for aid, cid in refs.items():
        if cid and cid not in calendars:
            raise PlanError(
                "calendar_not_found",
                f"活动 {aid} 引用未登记日历: {cid}",
                {"activity_id": aid, "calendar_id": cid},
            )

    default_id: str | None = None
    if requested_calendar_id:
        default_id = requested_calendar_id
    elif "default" in calendars:
        default_id = "default"

    has_unlabelled = any(cid is None for cid in refs.values())
    if has_unlabelled and default_id is None:
        if len(calendars) == 1:
            default_id = next(iter(calendars))
        elif not distinct_refs:
            raise PlanError(
                "calendar_ambiguous",
                "存在多个日历，请用 --calendar 指定项目默认日历",
                {"calendar_ids": sorted(calendars)},
            )
        else:
            raise PlanError(
                "calendar_required",
                "活动未全部标注日历且未指定项目默认日历（--calendar 或 id=default 的日历）",
                {"calendar_ids": distinct_refs, "registered_calendar_ids": sorted(calendars)},
            )

    calendar_by_activity = {
        aid: (cid or default_id) for aid, cid in refs.items()
    }
    effective = {cid for cid in calendar_by_activity.values() if cid}
    if len(effective) > 1:
        if default_id is None:
            raise PlanError(
                "calendar_required",
                "活动引用多个日历，未指定项目默认日历（--calendar 或 id=default 的日历）",
                {
                    "calendar_ids": sorted(effective),
                    "registered_calendar_ids": sorted(calendars),
                },
            )
        return "multi", default_id, calendar_by_activity, calendars

    single_id = next(iter(effective)) if effective else default_id
    if single_id is None:  # 不应到达：无标注且无默认已在上分支报错
        raise PlanError("calendar_required", "未指定项目默认日历")
    return "single", single_id, calendar_by_activity, calendars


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
        multi_result: MultiCalendarResult | None = None
        multi_calendar_by_activity: dict[str, str] = {}
        multi_calendars: dict[str, WorkCalendar] = {}
        multi_calendar_info_list: list[dict] | None = None
        multi_default_calendar: WorkCalendar | None = None
        multi_anchor = None
        if start_date:
            try:
                requested_start = parse_iso_date(start_date, "start_date")
            except CalendarError as exc:
                raise PlanError(f"calendar_{exc.code}", str(exc), exc.details) from exc
            calendars_map = _load_calendars(root)
            mode, selected_calendar_id, calendar_by_activity, calendars_map = (
                _select_calendars(calendars_map, calendar_id, activity_items)
            )
            if mode == "single":
                work_calendar = calendars_map[selected_calendar_id]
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
            else:
                multi_calendars = calendars_map
                multi_default_calendar = calendars_map[selected_calendar_id]
                multi_calendar_by_activity = calendar_by_activity
                try:
                    multi_result = compute_multi_calendar(
                        activities,
                        calendars_map,
                        requested_start,
                        selected_calendar_id,
                        calendar_by_activity,
                    )
                except MultiCalendarError as exc:
                    raise PlanError(exc.code, str(exc), exc.details) from exc
                except CalendarError as exc:
                    raise PlanError(f"calendar_{exc.code}", str(exc), exc.details) from exc
                calendar_warnings.extend(multi_result.warnings)
                multi_anchor = snap_on_or_after(
                    multi_default_calendar, requested_start
                )
                warnings_by_calendar: dict[str, list[dict]] = {}
                for warning in multi_result.warnings:
                    warnings_by_calendar.setdefault(
                        str(warning.get("calendar_id")), []
                    ).append(warning)
                multi_calendar_info_list = []
                for cid in multi_result.used_calendar_ids:
                    cal = calendars_map[cid]
                    finish_dates = [
                        t.finish_date
                        for t in multi_result.activities.values()
                        if t.calendar_id == cid
                    ]
                    multi_calendar_info_list.append(
                        {
                            "calendar_id": cid,
                            "name": cal.name,
                            "workweek": sorted(cal.workweek),
                            "holiday_count": len(cal.holidays),
                            "extra_workday_count": len(cal.extra_workdays),
                            "requested_start_date": requested_start.isoformat(),
                            "project_start_date": multi_result.adjusted_start_by_calendar[
                                cid
                            ].isoformat(),
                            "project_finish_date": max(finish_dates).isoformat()
                            if finish_dates
                            else multi_result.project_finish_date.isoformat(),
                            "activity_count": len(finish_dates),
                            "warnings": warnings_by_calendar.get(cid, []),
                        }
                    )
                calendar_info = {
                    "calendar_id": multi_default_calendar.calendar_id,
                    "name": multi_default_calendar.name,
                    "workweek": sorted(multi_default_calendar.workweek),
                    "holiday_count": len(multi_default_calendar.holidays),
                    "extra_workday_count": len(
                        multi_default_calendar.extra_workdays
                    ),
                    "requested_start_date": requested_start.isoformat(),
                    "project_start_date": multi_anchor.isoformat(),
                    "project_finish_date": multi_result.project_finish_date.isoformat(),
                    "warnings": calendar_warnings,
                    "calendars": multi_calendar_info_list,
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

        if multi_result is not None:
            resource = build_multi_resource_plan(
                multi_result, multi_calendars, assignments, limits
            )
            cpm_errors = [
                i for i in multi_result.issues if i.get("severity") == "error"
            ]
        else:
            resource = build_resource_plan(
                cpm.activities, assignments, limits, date_resolver=date_resolver
            )
            cpm_errors = [i for i in cpm.issues if i.get("severity") == "error"]
        blockers = bool(cpm_errors or resource["errors"] or resource["violations"])
        leveling_report = None
        if level_resources:
            if multi_result is not None:
                raise PlanError(
                    "multi_calendar_leveling_not_implemented",
                    "多日历模式下资源平衡未实现（--level-resources 仅支持单日历/整数索引路径）",
                )
            leveling_report = run_resource_leveling(
                activities,
                cpm.activities,
                assignments,
                limits,
                resource,
                date_resolver=date_resolver,
            )

        def _preds_text(item: dict) -> str:
            return ";".join(
                f"{p.get('id')}:{p.get('type') or 'FS'}:{int(p.get('lag_days') or 0)}"
                for p in item.get("predecessors") or []
            )

        schedule_rows = []
        if multi_result is not None and multi_default_calendar is not None and multi_anchor is not None:
            default_cal = multi_default_calendar
            for item in activity_items:
                aid = str(item.get("id"))
                mt = multi_result.activities[aid]
                # es/ef/ls/lf/total_float/free_float 为项目默认日历口径索引
                # （见报告 index_scope）；活动自身日期与总时差以
                # start_date/finish_date/late_*/total_float_days 为准。
                es_idx = ordinal_before(default_cal, multi_anchor, mt.start_date)
                ef_idx = (
                    es_idx
                    if mt.duration == 0
                    else ordinal_before(
                        default_cal,
                        multi_anchor,
                        mt.finish_date + timedelta(days=1),
                    )
                )
                ls_idx = ordinal_before(default_cal, multi_anchor, mt.late_start_date)
                lf_idx = (
                    ls_idx
                    if mt.duration == 0
                    else ordinal_before(
                        default_cal,
                        multi_anchor,
                        mt.late_finish_date + timedelta(days=1),
                    )
                )
                free_idx = (
                    ordinal_before(default_cal, multi_anchor, mt.free_latest_start_date)
                    - es_idx
                )
                schedule_rows.append(
                    {
                        "id": aid,
                        "name": mt.name,
                        "duration": mt.duration,
                        "es": es_idx,
                        "ef": ef_idx,
                        "ls": ls_idx,
                        "lf": lf_idx,
                        "total_float": ls_idx - es_idx,
                        "free_float": free_idx,
                        "critical": mt.critical,
                        "predecessors": _preds_text(item),
                        "calendar_id": mt.calendar_id,
                        "start_date": mt.start_date.isoformat(),
                        "finish_date": mt.finish_date.isoformat(),
                        "late_start_date": mt.late_start_date.isoformat(),
                        "late_finish_date": mt.late_finish_date.isoformat(),
                        "total_float_days": mt.total_float_days,
                        "free_float_days": mt.free_float_days,
                    }
                )
            schedule_rows.sort(key=lambda r: (r["start_date"], r["id"]))
        else:
            for item in activity_items:
                aid = str(item.get("id"))
                t = cpm.activities[aid]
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
                    "predecessors": _preds_text(item),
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
        if multi_result is not None:
            # 工期取项目默认日历口径的最大 EF 索引（与行内 es/ef 同口径）
            project_duration_value = max(
                (row["ef"] for row in schedule_rows), default=0
            )
            if any(row["duration"] > 0 for row in schedule_rows):
                project_duration_value = max(project_duration_value, 1)
            limitations = [
                "多日历按活动本历计算日期；跨历时距 lag 在后继历计工作日（ADR-0035）；班次、时区与小时级工作日历未实现",
                "es/ef/ls/lf/total_float/free_float 为项目默认日历口径索引（index_scope=project_default_calendar）；活动总时差以 total_float_days（本历工作日）为准",
                "资源峰值按自然日期统计（resource_calendar_scope=calendar_date）；多日历模式下 --level-resources 未实现",
                "无赶工与工期压缩",
                "不支持 MS Project/P6 原生格式",
            ]
            report_issues = multi_result.issues
            critical_value = multi_result.critical_activities
        else:
            project_duration_value = cpm.project_duration
            limitations = [
                (
                    "单日历日期映射；班次与时区换算未实现"
                    if calendar_info
                    else "整数工作日，无日历日期"
                ),
                "无资源平衡、赶工与工期压缩",
                "不支持 MS Project/P6 原生格式",
            ]
            report_issues = cpm.issues
            critical_value = cpm.critical_activities
        resource_summary = {
            "assignment_count": resource["assignment_count"],
            "peaks": resource["peaks"],
            "totals": resource["totals"],
            "unassigned_activities": resource["unassigned_activities"],
            "violations": resource["violations"],
            "warnings": resource["warnings"],
            "errors": resource["errors"],
        }
        if multi_result is not None:
            resource_summary["resource_calendar_scope"] = "calendar_date"
        schedule_report = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "project_duration_workdays": project_duration_value,
            "activities": schedule_rows,
            "critical_activities": critical_value,
            "cpm_issues": report_issues,
            "resource_summary": resource_summary,
            "blockers": blockers,
            "calendar": calendar_info,
            "calendar_warnings": calendar_warnings,
            "resource_leveling": leveling_report,
            "limitations": limitations,
        }
        if multi_result is not None:
            schedule_report["multi_calendar"] = True
            schedule_report["calendar_info"] = multi_calendar_info_list
            schedule_report["index_calendar_id"] = multi_result.project_calendar_id
            schedule_report["index_scope"] = "project_default_calendar"
            schedule_report["lag_scope"] = "successor_calendar"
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
    if rows and "calendar_id" in rows[0]:
        fields.extend(
            [
                "calendar_id",
                "late_start_date",
                "late_finish_date",
                "total_float_days",
                "free_float_days",
            ]
        )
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
