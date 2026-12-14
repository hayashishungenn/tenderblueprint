"""双代号（AOA）网络图生成。

支持范围：FS 依赖的 CPM 网络。零时距沿用持续 0 天的虚箭线；FS 正时距
插入持续 lag 天的显式等待虚工作（kind/type 为 ``wait``），等待弧计入
事件最早时间。负时距、SS/FF/SF、多日历无法等价转换时显式拒绝，不画错图。

事件编号按拓扑排序；事件最早时间按最长路径计算；关键活动沿用 CPM 结果。
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from xml.sax.saxutils import escape, quoteattr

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
        dependency_type = (parts[1] if len(parts) > 1 else "FS").strip().upper() or "FS"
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
    # R2.4.20：入口显式拒绝多日历报告（双代号等价转换不支持）。
    if report.get("multi_calendar"):
        raise AOAError(
            "aoa_multi_calendar_unsupported",
            "双代号网络不支持多日历排程结果，请先转为单日历日期索引排程",
        )
    activities = report.get("activities") or []
    if not activities:
        raise AOAError("aoa_empty", "没有活动，无法生成双代号网络")
    by_id = {str(item.get("id")): item for item in activities}
    unsupported = []
    dependencies: dict[str, list[dict]] = {}
    successors: dict[str, list[str]] = defaultdict(list)
    wait_specs: list[dict] = []
    wait_id_counts: dict[str, int] = {}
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
            reasons: list[str] = []
            if dependency["type"] != "FS":
                reasons.append(
                    f"双代号仅支持 FS 依赖，当前为 {dependency['type']}"
                )
            if dependency["lag"] < 0:
                reasons.append(
                    f"FS 负时距 {dependency['lag']} 天为提前量，"
                    "无法用正持续的等待虚工作等价表示"
                )
            if reasons:
                unsupported.append(
                    {
                        "activity_id": activity_id,
                        "predecessor_id": dependency["id"],
                        "type": dependency["type"],
                        "lag": dependency["lag"],
                        "reason": "；".join(reasons),
                    }
                )
            elif dependency["lag"] > 0:
                base_id = f"wait:{dependency['id']}->{activity_id}"
                count = wait_id_counts.get(base_id, 0) + 1
                wait_id_counts[base_id] = count
                if count == 1:
                    wait_id = base_id
                    wait_node = f"wait-node:{dependency['id']}->{activity_id}"
                else:
                    wait_id = f"{base_id}#{count}"
                    wait_node = (
                        f"wait-node:{dependency['id']}->{activity_id}#{count}"
                    )
                dependency["wait_id"] = wait_id
                dependency["wait_node"] = wait_node
                wait_specs.append(
                    {
                        "id": wait_id,
                        "node_id": wait_node,
                        "from_node": f"f:{dependency['id']}",
                        "to_node": wait_node,
                        "predecessor_id": dependency["id"],
                        "successor_id": activity_id,
                        "lag": dependency["lag"],
                    }
                )
            successors[dependency["id"]].append(activity_id)
    if unsupported:
        raise AOAError(
            "aoa_unsupported_dependency",
            "双代号图支持 FS 零时距与 FS 正时距等待虚工作；"
            "负时距、SS/FF/SF 未支持",
            {"dependencies": unsupported},
        )

    wait_nodes = {spec["node_id"] for spec in wait_specs}
    wait_spec_by_node = {spec["node_id"]: spec for spec in wait_specs}
    node_ids = ["start", "end"]
    edges: list[dict] = []
    for activity in activities:
        activity_id = str(activity.get("id"))
        node_ids.extend([f"s:{activity_id}", f"f:{activity_id}"])
    node_ids.extend(spec["node_id"] for spec in wait_specs)

    def add_edge(
        source: str,
        target: str,
        duration: int,
        kind: str,
        activity_id: str | None = None,
        name: str = "",
        critical: bool = False,
        virtual: bool = False,
        label: str = "",
        lag: int = 0,
        virtual_activity_id: str | None = None,
        predecessor_id: str | None = None,
        successor_id: str | None = None,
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
                "virtual": virtual,
                "label": label,
                "lag": lag,
                "virtual_activity_id": virtual_activity_id,
                "predecessor_id": predecessor_id,
                "successor_id": successor_id,
            }
        )

    for activity in activities:
        activity_id = str(activity.get("id"))
        activity_name = str(activity.get("name") or "")
        activity_label = activity_id
        if activity_name:
            activity_label += " " + activity_name[:12]
        add_edge(
            f"s:{activity_id}",
            f"f:{activity_id}",
            int(activity.get("duration") or 0),
            "activity",
            activity_id=activity_id,
            name=activity_name,
            critical=bool(activity.get("critical")),
            label=activity_label,
        )
        deps = dependencies[activity_id]
        if not deps:
            add_edge("start", f"s:{activity_id}", 0, "dummy", virtual=True, label="虚")
        for dependency in deps:
            if dependency.get("wait_node"):
                lag = int(dependency["lag"])
                add_edge(
                    f"f:{dependency['id']}",
                    str(dependency["wait_node"]),
                    lag,
                    "wait",
                    critical=False,
                    virtual=True,
                    label=f"等待{lag}天",
                    lag=lag,
                    virtual_activity_id=str(dependency["wait_id"]),
                    predecessor_id=dependency["id"],
                    successor_id=activity_id,
                )
                add_edge(
                    str(dependency["wait_node"]),
                    f"s:{activity_id}",
                    0,
                    "dummy",
                    virtual=True,
                    label="虚",
                    predecessor_id=dependency["id"],
                    successor_id=activity_id,
                )
            else:
                add_edge(
                    f"f:{dependency['id']}",
                    f"s:{activity_id}",
                    0,
                    "dummy",
                    virtual=True,
                    label="虚",
                    predecessor_id=dependency["id"],
                    successor_id=activity_id,
                )
        if not successors.get(activity_id):
            add_edge(f"f:{activity_id}", "end", 0, "dummy", virtual=True, label="虚")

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
    events = []
    for node in topological:
        kind = (
            "start"
            if node == "start"
            else "end"
            if node == "end"
            else "wait"
            if node in wait_nodes
            else "activity_start"
            if node.startswith("s:")
            else "activity_finish"
        )
        event = {
            "number": number[node],
            "node_id": node,
            "earliest": earliest[node],
            "kind": kind,
            "virtual": node in wait_nodes,
        }
        spec = wait_spec_by_node.get(node)
        if spec is not None:
            event["virtual_activity_id"] = spec["id"]
            event["lag"] = spec["lag"]
            event["predecessor_id"] = spec["predecessor_id"]
            event["successor_id"] = spec["successor_id"]
        events.append(event)
    numbered_edges = [
        {
            **edge,
            "from": number[edge["from_node"]],
            "to": number[edge["to_node"]],
        }
        for edge in edges
    ]
    virtual_activities = [
        {
            "id": spec["id"],
            "type": "wait",
            "duration": spec["lag"],
            "lag": spec["lag"],
            "label": f"等待{spec['lag']}天",
            "from_event": number[spec["from_node"]],
            "to_event": number[spec["to_node"]],
            "from_node": spec["from_node"],
            "to_node": spec["to_node"],
            "predecessor_id": spec["predecessor_id"],
            "successor_id": spec["successor_id"],
            "reason": (
                f"FS 时距 {spec['lag']} 天：{spec['predecessor_id']} 完成后"
                f"等待 {spec['lag']} 天，再开始 {spec['successor_id']}"
            ),
            "virtual": True,
        }
        for spec in wait_specs
    ]
    return {
        "format": "AOA/FS+positive-lag-wait",
        "activity_count": len(activities),
        "event_count": len(events),
        "dummy_count": sum(1 for edge in numbered_edges if edge["kind"] == "dummy"),
        "wait_count": len(virtual_activities),
        "virtual_activity_count": len(virtual_activities),
        "virtual_activities": virtual_activities,
        "project_duration": project_duration,
        "events": events,
        "edges": numbered_edges,
        "limitations": [
            "仅 FS 依赖可转换；FS 零时距沿用零持续虚工作，"
            "FS 正时距以持续 lag 天的等待虚工作表示",
            "事件编号按拓扑顺序，不代表唯一编号方案",
            "负时距、SS/FF/SF、多日历未转换；负时距与非 FS 显式拒绝",
        ],
    }


def aoa_svg(model: dict, width: int = 1200) -> str:
    events = model.get("events") or []
    edges = model.get("edges") or []
    has_wait = any(str(edge.get("kind") or "") == "wait" for edge in edges) or bool(
        model.get("virtual_activities")
    )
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

    title = (
        "双代号网络计划（FS、正时距等待虚工作）"
        if has_wait
        else "双代号网络计划（FS、零时距）"
    )
    subtitle = (
        "圆圈为事件编号；实箭线为活动，灰色虚线为零时距虚工作，"
        "浅金色点划线为等待虚工作（标注等待天数）；横轴为事件最早时间"
        if has_wait
        else "圆圈为事件编号；实箭线为活动，虚箭线为虚工作；横轴为事件最早时间"
    )
    footer = (
        "红色实线为关键活动；灰色虚线为零时距虚工作；"
        "浅金色点划线为等待虚工作（FS 正时距，持续标注天数）；"
        "不转换负时距、SS/FF/SF 或多日历"
        if has_wait
        else "红色为关键活动；不转换 SS/FF/SF、非零时距或多日历"
    )
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><marker id="aoa-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#355070"/></marker>'
        '<marker id="aoa-arrow-dummy" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#9AA5B1"/></marker>'
        '<marker id="aoa-arrow-wait" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#C19A2E"/></marker></defs>',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="34" font-family="{FONT}" font-size="20" font-weight="bold" fill="#12304A">{title}</text>',
        f'<text x="{left}" y="56" font-family="{FONT}" font-size="11" fill="#6B7785">{subtitle}</text>',
    ]
    for edge in edges:
        source = int(edge.get("from") or 0)
        target = int(edge.get("to") or 0)
        if source not in positions or target not in positions:
            continue
        x1, y1 = positions[source]
        x2, y2 = positions[target]
        kind = str(edge.get("kind") or "")
        is_wait = kind == "wait"
        dummy = kind == "dummy"
        virtual = bool(edge.get("virtual", dummy or is_wait))
        critical = bool(edge.get("critical")) and not virtual
        if is_wait:
            color = "#C19A2E"
            dash = ' stroke-dasharray="3 3"'
            marker = "aoa-arrow-wait"
            css_class = "aoa-wait-edge"
        elif dummy:
            color = "#9AA5B1"
            dash = ' stroke-dasharray="6 4"'
            marker = "aoa-arrow-dummy"
            css_class = "aoa-dummy-edge"
        else:
            color = "#C0392B" if critical else "#355070"
            dash = ""
            marker = "aoa-arrow"
            css_class = "aoa-activity-edge"
        dx, dy = x2 - x1, y2 - y1
        distance = math.hypot(dx, dy)
        if distance < 1:
            start_x, start_y, end_x, end_y = x1, y1, x2, y2
        else:
            offset = min(20.0, max(2.0, distance / 2 - 2))
            ux, uy = dx / distance, dy / distance
            start_x, start_y = x1 + ux * offset, y1 + uy * offset
            end_x, end_y = x2 - ux * offset, y2 - uy * offset
        # R2.4.18：属性值用 quoteattr（escape 不转义双引号，会断开属性）。
        parts.append(
            f'<line class={quoteattr(css_class)} data-kind={quoteattr(str(kind))} '
            f'data-virtual="{"true" if virtual else "false"}" '
            f'x1="{start_x:.2f}" y1="{start_y:.2f}" x2="{end_x:.2f}" y2="{end_y:.2f}" '
            f'stroke="{color}" stroke-width="{1.6 if critical and not dummy and not is_wait else 1.1}"{dash} marker-end="url(#{marker})"/>'
        )
        if is_wait:
            lag = int(edge.get("lag") or edge.get("duration") or 0)
            label = str(edge.get("label") or f"等待{lag}天")
        elif dummy:
            label = "虚"
        else:
            label = str(edge.get("label") or "")
            if not label:
                label = str(edge.get("activity_id") or "")
                name = str(edge.get("name") or "")
                if name:
                    label += " " + name[:12]
        mid_x = (start_x + end_x) / 2
        mid_y = (start_y + end_y) / 2 - 4
        weight = ' font-weight="bold"' if is_wait else ""
        parts.append(
            f'<text x="{mid_x:.2f}" y="{mid_y:.2f}" font-family="{FONT}" font-size="10"{weight} '
            f'fill="{color}" text-anchor="middle">{escape(label)}</text>'
        )
    for index, event in enumerate(sorted(events, key=lambda item: item["number"])):
        number = int(event["number"])
        x, y = positions[number]
        is_wait_event = bool(event.get("virtual")) or str(event.get("kind") or "") == "wait"
        if is_wait_event:
            circle = (
                f'<circle class="aoa-wait-event" data-virtual="true" cx="{x:.2f}" cy="{y:.2f}" r="18" '
                f'fill="#FFF6D6" stroke="#C19A2E" stroke-width="1.4" stroke-dasharray="4 3"/>'
            )
        else:
            circle = (
                f'<circle class="aoa-event" data-virtual="false" cx="{x:.2f}" cy="{y:.2f}" r="18" '
                f'fill="#F4F6F8" stroke="#12304A" stroke-width="1.4"/>'
            )
        parts.append(circle)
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
        f"{footer}</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)
