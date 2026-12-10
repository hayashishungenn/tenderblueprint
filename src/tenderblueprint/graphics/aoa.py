"""双代号（AOA）网络图生成。

支持范围：仅 FS、零时距的 CPM 网络。每个活动对应一条实箭线；前后活动之间
用虚箭线连接。SS/FF/SF、非零时距、多日历无法等价转换时显式拒绝，不画错图。

事件编号按拓扑排序；事件最早时间按最长路径计算；关键活动沿用 CPM 结果。
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from xml.sax.saxutils import escape

FONT = "SimSun, Source Han Sans, Microsoft YaHei"


class AOAError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _parse_predecessors(value: str) -> list[dict]:
    result = []
    for token in [item for item in str(value or "").split(";") if item]:
        parts = token.split(":")
        predecessor_id = parts[0].strip()
        dependency_type = (parts[1] if len(parts) > 1 else "FS").strip() or "FS"
        try:
            lag = int(parts[2]) if len(parts) > 2 and parts[2].strip() else 0
        except ValueError as exc:
            raise AOAError(
                "aoa_invalid_dependency", f"无法解析依赖时距: {token}"
            ) from exc
        result.append(
            {
                "id": predecessor_id,
                "type": dependency_type,
                "lag": lag,
            }
        )
    return result


def build_aoa(report: dict) -> dict:
    activities = report.get("activities") or []
    if not activities:
        raise AOAError("aoa_empty", "没有活动，无法生成双代号网络")
    by_id = {str(item.get("id")): item for item in activities}
    unsupported = []
    dependencies: dict[str, list[dict]] = {}
    successors: dict[str, list[str]] = defaultdict(list)
    for activity in activities:
        activity_id = str(activity.get("id"))
        deps = _parse_predecessors(str(activity.get("predecessors") or ""))
        dependencies[activity_id] = deps
        for dependency in deps:
            if dependency["id"] not in by_id:
                raise AOAError(
                    "aoa_unknown_predecessor",
                    f"活动 {activity_id} 引用了不存在的活动 {dependency['id']}",
                )
            if dependency["type"] != "FS" or dependency["lag"] != 0:
                unsupported.append(
                    {
                        "activity_id": activity_id,
                        "predecessor_id": dependency["id"],
                        "type": dependency["type"],
                        "lag": dependency["lag"],
                    }
                )
            successors[dependency["id"]].append(activity_id)
    if unsupported:
        raise AOAError(
            "aoa_unsupported_dependency",
            "双代号图只支持 FS、零时距；存在 SS/FF/SF 或非零时距",
            {"dependencies": unsupported},
        )

    node_ids = ["start", "end"]
    edges: list[dict] = []
    for activity in activities:
        activity_id = str(activity.get("id"))
        node_ids.extend([f"s:{activity_id}", f"f:{activity_id}"])

    def add_edge(
        source: str,
        target: str,
        duration: int,
        kind: str,
        activity_id: str | None = None,
        name: str = "",
        critical: bool = False,
    ) -> None:
        edges.append(
            {
                "from_node": source,
                "to_node": target,
                "duration": duration,
                "kind": kind,
                "activity_id": activity_id,
                "name": name,
                "critical": critical,
            }
        )

    for activity in activities:
        activity_id = str(activity.get("id"))
        add_edge(
            f"s:{activity_id}",
            f"f:{activity_id}",
            int(activity.get("duration") or 0),
            "activity",
            activity_id=activity_id,
            name=str(activity.get("name") or ""),
            critical=bool(activity.get("critical")),
        )
        deps = dependencies[activity_id]
        if not deps:
            add_edge("start", f"s:{activity_id}", 0, "dummy")
        for dependency in deps:
            add_edge(f"f:{dependency['id']}", f"s:{activity_id}", 0, "dummy")
        if not successors.get(activity_id):
            add_edge(f"f:{activity_id}", "end", 0, "dummy")

    adjacency: dict[str, list[int]] = defaultdict(list)
    indegree = {node: 0 for node in node_ids}
    for index, edge in enumerate(edges):
        adjacency[edge["from_node"]].append(index)
        indegree[edge["to_node"]] += 1

    queue = deque([node for node in node_ids if indegree[node] == 0])
    topological: list[str] = []
    while queue:
        node = queue.popleft()
        topological.append(node)
        for edge_index in adjacency.get(node, []):
            target = edges[edge_index]["to_node"]
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if len(topological) != len(node_ids):
        raise AOAError("aoa_cycle", "双代号网络存在环，无法确定事件顺序")

    earliest = {node: 0 for node in node_ids}
    for node in topological:
        for edge_index in adjacency.get(node, []):
            edge = edges[edge_index]
            target = edge["to_node"]
            earliest[target] = max(
                earliest[target], earliest[node] + int(edge["duration"])
            )

    project_duration = earliest["end"]
    expected = report.get("project_duration_workdays")
    if isinstance(expected, int) and expected != project_duration:
        raise AOAError(
            "aoa_duration_mismatch",
            f"双代号网络工期 {project_duration} 与 CPM 工期 {expected} 不一致",
            {"project_duration": project_duration, "cpm_duration": expected},
        )

    number = {node: index + 1 for index, node in enumerate(topological)}
    events = [
        {
            "number": number[node],
            "node_id": node,
            "earliest": earliest[node],
            "kind": (
                "start"
                if node == "start"
                else "end"
                if node == "end"
                else "activity_start"
                if node.startswith("s:")
                else "activity_finish"
            ),
        }
        for node in topological
    ]
    numbered_edges = [
        {
            **edge,
            "from": number[edge["from_node"]],
            "to": number[edge["to_node"]],
        }
        for edge in edges
    ]
    return {
        "format": "AOA/FS-only",
        "activity_count": len(activities),
        "event_count": len(events),
        "dummy_count": sum(1 for edge in numbered_edges if edge["kind"] == "dummy"),
        "project_duration": project_duration,
        "events": events,
        "edges": numbered_edges,
        "limitations": [
            "仅 FS、零时距可等价转换",
            "事件编号按拓扑顺序，不代表唯一编号方案",
            "SS/FF/SF、非零时距、多日历未转换",
        ],
    }


def aoa_svg(model: dict, width: int = 1200) -> str:
    events = model.get("events") or []
    edges = model.get("edges") or []
    duration = max(int(model.get("project_duration") or 0), 1)
    left = 90
    top = 90
    row = 52
    height = top + max(len(events), 1) * row + 60
    plot_width = width - left - 140
    positions: dict[int, tuple[float, float]] = {}
    for index, event in enumerate(sorted(events, key=lambda item: item["number"])):
        x = left + (float(event.get("earliest") or 0) / duration) * plot_width
        y = top + index * row
        positions[int(event["number"])] = (x, y)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><marker id="aoa-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#355070"/></marker>'
        '<marker id="aoa-arrow-dummy" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#9AA5B1"/></marker></defs>',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="34" font-family="{FONT}" font-size="20" font-weight="bold" fill="#12304A">双代号网络计划（FS、零时距）</text>',
        f'<text x="{left}" y="56" font-family="{FONT}" font-size="11" fill="#6B7785">圆圈为事件编号；实箭线为活动，虚箭线为虚工作；横轴为事件最早时间</text>',
    ]
    for edge in edges:
        source = int(edge.get("from") or 0)
        target = int(edge.get("to") or 0)
        if source not in positions or target not in positions:
            continue
        x1, y1 = positions[source]
        x2, y2 = positions[target]
        dummy = edge.get("kind") == "dummy"
        critical = bool(edge.get("critical"))
        color = "#9AA5B1" if dummy else "#C0392B" if critical else "#355070"
        dash = ' stroke-dasharray="6 4"' if dummy else ""
        marker = "aoa-arrow-dummy" if dummy else "aoa-arrow"
        dx, dy = x2 - x1, y2 - y1
        distance = math.hypot(dx, dy)
        if distance < 1:
            start_x, start_y, end_x, end_y = x1, y1, x2, y2
        else:
            offset = min(20.0, max(2.0, distance / 2 - 2))
            ux, uy = dx / distance, dy / distance
            start_x, start_y = x1 + ux * offset, y1 + uy * offset
            end_x, end_y = x2 - ux * offset, y2 - uy * offset
        parts.append(
            f'<line x1="{start_x:.2f}" y1="{start_y:.2f}" x2="{end_x:.2f}" y2="{end_y:.2f}" '
            f'stroke="{color}" stroke-width="{1.6 if critical and not dummy else 1.1}"{dash} marker-end="url(#{marker})"/>'
        )
        if dummy:
            label = "虚"
        else:
            label = str(edge.get("activity_id") or "")
            name = str(edge.get("name") or "")
            if name:
                label += " " + name[:12]
        mid_x = (start_x + end_x) / 2
        mid_y = (start_y + end_y) / 2 - 4
        parts.append(
            f'<text x="{mid_x:.2f}" y="{mid_y:.2f}" font-family="{FONT}" font-size="10" '
            f'fill="{color}" text-anchor="middle">{escape(label)}</text>'
        )
    for index, event in enumerate(sorted(events, key=lambda item: item["number"])):
        number = int(event["number"])
        x, y = positions[number]
        parts.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="18" fill="#F4F6F8" stroke="#12304A" stroke-width="1.4"/>'
        )
        parts.append(
            f'<text x="{x:.2f}" y="{y + 4:.2f}" font-family="{FONT}" font-size="12" '
            f'font-weight="bold" fill="#12304A" text-anchor="middle">{number}</text>'
        )
        parts.append(
            f'<text x="{x:.2f}" y="{y + 34:.2f}" font-family="{FONT}" font-size="9" '
            f'fill="#6B7785" text-anchor="middle">t={event.get("earliest")}</text>'
        )
    parts.append(
        f'<text x="{left}" y="{height - 20}" font-family="{FONT}" font-size="10" fill="#6B7785">'
        "红色为关键活动；不转换 SS/FF/SF、非零时距或多日历</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)
