"""政府手续时间轴与流程图（SVG）。"""

from __future__ import annotations

from datetime import date
from xml.sax.saxutils import escape

FONT = "SimSun, Source Han Sans, Microsoft YaHei"


def _parse(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).replace("/", "-"))
    except ValueError:
        return None


def procedure_timeline_svg(procedures: list[dict], base_date: str | None) -> str:
    dated = []
    for item in procedures:
        start = _parse(item.get("planned_start"))
        finish = _parse(item.get("planned_finish"))
        if start or finish:
            dated.append((item, start or finish, finish or start))
    base = _parse(base_date)
    dates = [d for _, s, f in dated for d in (s, f) if d]
    if base:
        dates.append(base)
    if dates:
        min_d = min(dates)
        max_d = max(dates)
    else:
        min_d = max_d = date.today()
    span = max((max_d - min_d).days, 1)
    width, left, row, top = 1200, 320, 42, 80
    height = top + max(len(procedures), 1) * row + 70
    plot = width - left - 40

    def x(day: date) -> float:
        return left + (day - min_d).days / span * plot

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="34" font-family="{FONT}" font-size="19" font-weight="bold" fill="#12304A">政府手续办理时间轴</text>',
        f'<text x="{left}" y="54" font-family="{FONT}" font-size="10" fill="#6B7785">日期为计划值；法定时限/承诺时限/内部准备时间需以官方来源核实</text>',
    ]
    if base:
        bx = x(base)
        parts.append(
            f'<line x1="{bx:.1f}" y1="{top - 10}" x2="{bx:.1f}" y2="{height - 40}" stroke="#C0392B" stroke-dasharray="4 4"/>'
        )
        parts.append(
            f'<text x="{bx + 4:.1f}" y="{top - 14}" font-family="{FONT}" font-size="9" fill="#C0392B">基准日</text>'
        )
    for index, item in enumerate(procedures):
        y = top + index * row
        matter = str(item.get("matter") or item.get("procedure_id") or "")[:28]
        parts.append(
            f'<text x="{left - 12}" y="{y + 17}" font-family="{FONT}" font-size="11" fill="#12304A" text-anchor="end">{escape(matter)}</text>'
        )
        start = _parse(item.get("planned_start"))
        finish = _parse(item.get("planned_finish"))
        if not start and not finish:
            parts.append(
                f'<text x="{left + 6}" y="{y + 17}" font-family="{FONT}" font-size="10" fill="#999999">未排期</text>'
            )
            continue
        s, f = start or finish, finish or start
        x1, x2 = x(s), x(f)
        status = item.get("status")
        color = "#C0392B" if status == "in_progress" else "#4A7EBB"
        if status == "completed":
            color = "#3D8B55"
        elif item.get("applicability") == "pending":
            color = "#B08A2E"
        parts.append(
            f'<rect x="{min(x1, x2):.1f}" y="{y + 4}" width="{max(abs(x2 - x1), 4):.1f}" height="18" rx="3" fill="{color}" opacity="0.85"/>'
        )
        parts.append(
            f'<text x="{min(x1, x2) + 4:.1f}" y="{y + 18}" font-family="{FONT}" font-size="9" fill="#FFFFFF">{escape(str(item.get("procedure_id") or ""))}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def procedure_flow_svg(procedures: list[dict]) -> str:
    ids = [str(i.get("procedure_id")) for i in procedures]
    deps: dict[str, list[str]] = {
        str(i.get("procedure_id")): [d for d in i.get("dependencies") or [] if d in ids]
        for i in procedures
    }
    levels: dict[str, int] = {}

    def visit(pid: str, depth: int, stack: set[str]) -> None:
        if pid in stack:
            return
        levels[pid] = max(levels.get(pid, 0), depth)
        for dep in deps.get(pid, []):
            visit(dep, depth + 1, stack | {pid})

    for pid in ids:
        visit(pid, 0, set())
    width, left, row = 1100, 60, 84
    height = 80 + max(len(procedures), 1) * row + 30
    node_w, node_h = 210, 46
    positions: dict[str, tuple[float, float]] = {}
    for index, item in enumerate(procedures):
        pid = str(item.get("procedure_id"))
        level = levels.get(pid, 0)
        x = left + (level % 4) * (node_w + 50)
        y = 70 + index * row
        positions[pid] = (x, y)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#6B7785"/></marker></defs>',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="34" font-family="{FONT}" font-size="19" font-weight="bold" fill="#12304A">政府手续办理流程</text>',
        f'<text x="{left}" y="54" font-family="{FONT}" font-size="10" fill="#6B7785">箭头表示登记依赖；不代表法定先后顺序，需按官方流程复核</text>',
    ]
    for item in procedures:
        pid = str(item.get("procedure_id"))
        px, py = positions[pid]
        for dep in deps.get(pid, []):
            if dep not in positions:
                continue
            dx, dy = positions[dep]
            x1, y1 = dx + node_w, dy + node_h / 2
            x2, y2 = px, py + node_h / 2
            parts.append(
                f'<path d="M{x1:.1f},{y1:.1f} C{x1 + 40:.1f},{y1:.1f} {x2 - 40:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" stroke="#6B7785" marker-end="url(#arrow)"/>'
            )
    for item in procedures:
        pid = str(item.get("procedure_id"))
        x, y = positions[pid]
        matter = str(item.get("matter") or "")[:14]
        status = item.get("status")
        color = "#3D8B55" if status == "completed" else "#C0392B" if item.get("applicability") == "applicable" else "#6B7785"
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{node_w}" height="{node_h}" rx="6" fill="#F4F6F8" stroke="{color}" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{x + node_w / 2:.1f}" y="{y + 18:.1f}" font-family="{FONT}" font-size="11" fill="#12304A" text-anchor="middle">{escape(matter)}</text>'
        )
        parts.append(
            f'<text x="{x + node_w / 2:.1f}" y="{y + 34:.1f}" font-family="{FONT}" font-size="9" fill="#6B7785" text-anchor="middle">{escape(pid)} · {escape(str(item.get("applicability") or ""))}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)
