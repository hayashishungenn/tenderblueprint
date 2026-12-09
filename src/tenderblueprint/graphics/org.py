"""项目组织架构图（SVG）。

按 personnel_requirements.json 的 reports_to 生成两层以上树状图；
人员姓名来自 persons.json。--anonymize 时姓名替换为 ***。
"""

from __future__ import annotations

from xml.sax.saxutils import escape

FONT = "SimSun, Source Han Sans, Microsoft YaHei"


def _box_lines(pid: str, req: dict, persons: list[dict], anonymize: bool) -> list[str]:
    title = str(req.get("title") or pid)
    headcount = int(req.get("headcount") or 1)
    matched = [
        p
        for p in persons
        if str(p.get("position_id") or "") == pid
        or str(p.get("role") or "") == title
        or title in str(p.get("role") or "")
    ]
    names = ["***" if anonymize else str(p.get("name") or p.get("person_id")) for p in matched]
    lines = [title, f"需 {headcount} 人 / 登记 {len(matched)} 人"]
    if names:
        lines.append("、".join(names[:3]) + ("…" if len(names) > 3 else ""))
    return lines


def org_chart_svg(
    requirements: list[dict], persons: list[dict], anonymize: bool = False
) -> str:
    nodes = {str(r.get("position_id")): r for r in requirements}
    children: dict[str, list[str]] = {pid: [] for pid in nodes}
    roots: list[str] = []
    for pid, req in nodes.items():
        parent = str(req.get("reports_to") or "")
        if parent and parent in nodes and parent != pid:
            children[parent].append(pid)
        else:
            roots.append(pid)
    if not roots:
        roots = list(nodes)[:1]

    levels: dict[str, int] = {}
    queue = [(pid, 0) for pid in roots]
    while queue:
        pid, depth = queue.pop(0)
        if pid in levels and levels[pid] <= depth:
            continue
        levels[pid] = depth
        for child in children.get(pid, []):
            queue.append((child, depth + 1))
    for pid in nodes:
        levels.setdefault(pid, 0)

    width = 1100
    level_height = 150
    box_w, box_h = 190, 78
    max_level = max(levels.values()) if levels else 0
    height = 80 + (max_level + 1) * level_height + 40
    by_level: dict[int, list[str]] = {}
    for pid, level in levels.items():
        by_level.setdefault(level, []).append(pid)

    positions: dict[str, tuple[float, float]] = {}
    for level, ids in by_level.items():
        ids.sort(key=lambda x: list(nodes).index(x))
        step = width / (len(ids) + 1)
        for index, pid in enumerate(ids, 1):
            x = step * index - box_w / 2
            y = 70 + level * level_height
            positions[pid] = (x, y)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="40" y="36" font-family="{FONT}" font-size="20" font-weight="bold" fill="#12304A">项目组织架构（合成/内部）</text>',
        f'<text x="40" y="54" font-family="{FONT}" font-size="10" fill="#6B7785">依据 personnel_requirements.json 的 reports_to；人员真实性需人工复核</text>',
    ]
    for parent, kids in children.items():
        if parent not in positions:
            continue
        px, py = positions[parent]
        for child in kids:
            if child not in positions:
                continue
            cx, cy = positions[child]
            x1, y1 = px + box_w / 2, py + box_h
            x2, y2 = cx + box_w / 2, cy
            mid = (y1 + y2) / 2
            parts.append(
                f'<path d="M{x1:.1f},{y1:.1f} L{x1:.1f},{mid:.1f} L{x2:.1f},{mid:.1f} L{x2:.1f},{y2:.1f}" fill="none" stroke="#8FA6BA" stroke-width="1.2"/>'
            )
    for pid, (x, y) in positions.items():
        req = nodes[pid]
        lines = _box_lines(pid, req, persons, anonymize)
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{box_w}" height="{box_h}" rx="6" fill="#F4F6F8" stroke="#12304A" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{x + box_w / 2:.1f}" y="{y + 20:.1f}" font-family="{FONT}" font-size="12" font-weight="bold" fill="#12304A" text-anchor="middle">{escape(lines[0])}</text>'
        )
        parts.append(
            f'<text x="{x + box_w / 2:.1f}" y="{y + 38:.1f}" font-family="{FONT}" font-size="10" fill="#6B7785" text-anchor="middle">{escape(lines[1])}</text>'
        )
        if len(lines) > 2:
            parts.append(
                f'<text x="{x + box_w / 2:.1f}" y="{y + 56:.1f}" font-family="{FONT}" font-size="10" fill="#12304A" text-anchor="middle">{escape(lines[2])}</text>'
            )
    parts.append("</svg>")
    return "\n".join(parts)
