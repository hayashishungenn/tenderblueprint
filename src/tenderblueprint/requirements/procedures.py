"""政府手续与专项验收计划检查。

确定性部分：
- 适用事项是否登记主管部门、办理主体、官方来源与核查日
- 依赖事项是否存在
- 计划完成日期是否早于基准日且未完成
- 不适用/待确认状态显式保留

不判断地方政策是否真正适用；该判断需查官方来源并人工复核。
"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

from ..graphics.procedures import procedure_flow_svg, procedure_timeline_svg
from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)


class ProcedureError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).replace("/", "-"))
    except ValueError:
        return None


def _items(root: Path) -> list[dict]:
    path = root / "data" / "procedures.json"
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProcedureError("invalid_json", f"procedures.json 解析失败: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def build_procedure_plan(project_dir: Path, base_date: str | None = None) -> dict:
    root = project_dir.expanduser().resolve()
    base = _parse_date(base_date)
    if base_date and base is None:
        raise ProcedureError("invalid_base_date", f"基准日期无效: {base_date}")
    with ProjectLock(root, purpose="procedures"):
        state = load_state(root)
        for stale in (
            root / "plans" / "procedure-plan.json",
            root / "plans" / "procedure-plan.csv",
            root / "plans" / "procedure-timeline.svg",
            root / "plans" / "procedure-flow.svg",
        ):
            if stale.exists():
                stale.unlink()
        items = _items(root)
        for index, item in enumerate(items):
            messages = validate_document(item, "procedure")
            if messages:
                raise ProcedureError(
                    "invalid_procedure",
                    "手续数据未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
        ids = {i.get("procedure_id") for i in items}
        issues: list[dict] = []
        rows = []
        for item in items:
            pid = item.get("procedure_id")
            applicable = item.get("applicability") == "applicable"
            status = item.get("status")
            missing = []
            if applicable:
                for field, label in (
                    ("responsible_party", "办理主体"),
                    ("official_source_url", "官方来源"),
                    ("checked_at", "核查日期"),
                ):
                    if not item.get(field):
                        missing.append(label)
                        issues.append(
                            {
                                "code": "procedure_missing_field",
                                "severity": "error",
                                "procedure_id": pid,
                                "field": field,
                                "message": f"{pid} 缺少{label}",
                            }
                        )
                if status == "unknown":
                    issues.append(
                        {
                            "code": "procedure_status_unknown",
                            "severity": "warning",
                            "procedure_id": pid,
                            "message": f"{pid} 为适用事项但状态未知",
                        }
                    )
            for dep in item.get("dependencies") or []:
                if dep not in ids:
                    issues.append(
                        {
                            "code": "procedure_dependency_missing",
                            "severity": "error",
                            "procedure_id": pid,
                            "dependency": dep,
                            "message": f"{pid} 依赖的手续不存在: {dep}",
                        }
                    )
            finish = _parse_date(item.get("planned_finish"))
            overdue = bool(
                applicable
                and base
                and finish
                and finish < base
                and status not in ("completed", "not_required")
            )
            if overdue:
                issues.append(
                    {
                        "code": "procedure_overdue",
                        "severity": "error",
                        "procedure_id": pid,
                        "planned_finish": item.get("planned_finish"),
                        "message": f"{pid} 计划完成日已早于基准日 {base_date}",
                    }
                )
            rows.append(
                {
                    "procedure_id": pid,
                    "region": item.get("region") or "",
                    "matter": item.get("matter") or "",
                    "applicability": item.get("applicability"),
                    "responsible_party": item.get("responsible_party") or "",
                    "status": status,
                    "planned_finish": item.get("planned_finish") or "",
                    "official_source": "yes" if item.get("official_source_url") else "no",
                    "checked_at": item.get("checked_at") or "",
                    "overdue": overdue,
                    "missing_fields": ";".join(missing),
                }
            )
        blockers = any(i["severity"] == "error" for i in issues)
        plans = root / "plans"
        plans.mkdir(parents=True, exist_ok=True)
        report = {
            "generated_at": utc_now(),
            "base_date": base_date,
            "count": len(items),
            "applicable": sum(1 for i in items if i.get("applicability") == "applicable"),
            "pending": sum(1 for i in items if i.get("applicability") == "pending"),
            "rows": rows,
            "issues": issues,
            "blockers": blockers,
        }
        atomic_write_json(plans / "procedure-plan.json", report)
        _write_csv(plans / "procedure-plan.csv", rows)
        (plans / "procedure-timeline.svg").write_text(
            procedure_timeline_svg(items, base_date), encoding="utf-8", newline="\n"
        )
        (plans / "procedure-flow.svg").write_text(
            procedure_flow_svg(items), encoding="utf-8", newline="\n"
        )

        stage = state.setdefault("stages", {}).setdefault(
            "planning",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", [])
            if a.get("path") not in ("plans/procedure-plan.json", "plans/procedure-plan.csv")
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "procedure-plan", "path": "plans/procedure-plan.json"},
            {"artifact_id": "procedure-plan-csv", "path": "plans/procedure-plan.csv"},
            {"artifact_id": "procedure-timeline", "path": "plans/procedure-timeline.svg"},
            {"artifact_id": "procedure-flow", "path": "plans/procedure-flow.svg"},
        ]
        save_state(root, state)
        return report


def _write_csv(path: Path, rows: list[dict]) -> None:
    fields = [
        "procedure_id",
        "region",
        "matter",
        "applicability",
        "responsible_party",
        "status",
        "planned_finish",
        "official_source",
        "checked_at",
        "overdue",
        "missing_fields",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fields})
