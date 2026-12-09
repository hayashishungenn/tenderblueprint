"""由进度数据生成横道图与网络图。"""

from __future__ import annotations

import json
from pathlib import Path

from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)
from .schedule import gantt_svg, network_svg
from .site import SiteDrawError, draw_site


class GraphicsError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def draw_schedule(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="draw"):
        state = load_state(root)
        for stale in (root / "plans" / "gantt.svg", root / "plans" / "network.svg"):
            if stale.exists():
                stale.unlink()
        schedule_path = root / "plans" / "schedule.json"
        if not schedule_path.is_file():
            raise GraphicsError(
                "schedule_missing", "缺少 plans/schedule.json，请先运行 tenderblueprint plan"
            )
        try:
            report = json.loads(schedule_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise GraphicsError("schedule_invalid", f"进度数据解析失败: {exc}") from exc
        if not report.get("activities"):
            raise GraphicsError("schedule_empty", "进度数据没有活动")
        gantt = gantt_svg(report)
        network = network_svg(report)
        plans = root / "plans"
        gantt_path = plans / "gantt.svg"
        network_path = plans / "network.svg"
        gantt_path.write_text(gantt, encoding="utf-8", newline="\n")
        network_path.write_text(network, encoding="utf-8", newline="\n")

        stage = state.setdefault("stages", {}).setdefault(
            "graphics",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["artifacts"] = [
            {"artifact_id": "gantt", "path": "plans/gantt.svg"},
            {"artifact_id": "network", "path": "plans/network.svg"},
        ]
        save_state(root, state)
        return {
            "generated_at": utc_now(),
            "activities": len(report["activities"]),
            "gantt": str(gantt_path),
            "network": str(network_path),
            "gantt_bytes": len(gantt.encode("utf-8")),
            "network_bytes": len(network.encode("utf-8")),
        }


def draw_all(project_dir: Path) -> dict:
    """按现有数据生成进度图与/或平面布置图。"""
    root = project_dir.expanduser().resolve()
    has_schedule = (root / "plans" / "schedule.json").is_file()
    layout_path = root / "data" / "layout_features.json"
    has_layout = False
    if layout_path.is_file():
        try:
            data = json.loads(layout_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data = data.get("items")
            has_layout = isinstance(data, list) and bool(data)
        except json.JSONDecodeError:
            has_layout = False
    if not has_schedule and not has_layout:
        raise GraphicsError(
            "nothing_to_draw",
            "没有可绘制数据：先运行 plan，或登记 data/layout_features.json",
        )
    result: dict = {}
    if has_schedule:
        result.update(draw_schedule(root))
    if has_layout:
        try:
            result.update(draw_site(root))
        except SiteDrawError as exc:
            raise GraphicsError(exc.code, str(exc), exc.details) from exc
    return result
