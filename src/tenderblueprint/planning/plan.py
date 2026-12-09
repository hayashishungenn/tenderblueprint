"""进度与资源计划（Phase 3 基础能力）。

已实现：整数工作日 CPM、关键路径、时差、资源日投入、峰值、限额校验。
未实现：日历日期/多日历、资源平衡、工期压缩、MS Project/P6 交换。
"""

from __future__ import annotations

import csv
import json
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
from .resources import build_resource_plan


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


def build_plan(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="plan"):
        state = load_state(root)
        # P0-05：先清理旧产物，失败时不留下可被误当成功的旧计划
        for stale in (
            root / "plans" / "schedule.json",
            root / "plans" / "schedule.csv",
            root / "plans" / "resource-plan.json",
            root / "plans" / "resource-histogram.csv",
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

        resource = build_resource_plan(cpm.activities, assignments, limits)
        cpm_errors = [i for i in cpm.issues if i.get("severity") == "error"]
        blockers = bool(cpm_errors or resource["errors"] or resource["violations"])

        schedule_rows = []
        for item in activity_items:
            aid = str(item.get("id"))
            t = cpm.activities[aid]
            preds = ";".join(
                f"{p.get('id')}:{p.get('type') or 'FS'}:{int(p.get('lag_days') or 0)}"
                for p in item.get("predecessors") or []
            )
            schedule_rows.append(
                {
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
            )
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
            "limitations": [
                "整数工作日，无日历日期/多日历",
                "无资源平衡、赶工与工期压缩",
                "不支持 MS Project/P6 原生格式",
            ],
        }
        atomic_write_json(plans_dir / "schedule.json", schedule_report)
        atomic_write_json(plans_dir / "resource-plan.json", resource)
        _write_schedule_csv(plans_dir / "schedule.csv", schedule_rows)
        _write_histogram_csv(plans_dir / "resource-histogram.csv", resource["series"])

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
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fields})


def _write_histogram_csv(path: Path, rows: list[dict]) -> None:
    fields = ["day", "kind", "trade", "quantity"]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fields})
