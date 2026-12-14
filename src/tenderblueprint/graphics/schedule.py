"""进度图生成：横道图与单代号网络图（SVG）。

输入为 plans/schedule.json 的同一数据快照；不读取最终 PDF 反推数值。
限制：整数工作日横轴，无日历日期；网络图为简化的单代号图，不冒充双代号网络。
"""

from __future__ import annotations

from xml.sax.saxutils import escape

FONT = "SimSun, Source Han Sans, Microsoft YaHei"


def _num(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def gantt_svg(report: dict, width: int = 1200) -> str:
    activities = report.get("activities") or []
    duration = max(int(report.get("project_duration_workdays") or 0), 1)
    left = 240
    top = 76
    row = 28
    height = top + max(len(activities), 1) * row + 52
    plot_width = width - left - 44
    day_width = plot_width / duration
    ticks = max(1, round(duration / 18))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="32" font-family="{FONT}" font-size="20" font-weight="bold" fill="#12304A">施工进度横道图</text>',
        f'<text x="{left}" y="54" font-family="{FONT}" font-size="11" fill="#6B7785">横轴为第 N 个工作日；未含日历日期、节假日与资源平衡结果</text>',
    ]
    for day in range(0, duration + 1, ticks):
        x = left + day * day_width
        parts.append(
            f'<line x1="{_num(x)}" y1="{top - 8}" x2="{_num(x)}" y2="{height - 44}" stroke="#E3E8EE" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{_num(x)}" y="{top - 14}" font-family="{FONT}" font-size="10" fill="#6B7785" text-anchor="middle">{day}</text>'
        )
    for index, act in enumerate(activities):
        y = top + index * row
        name = str(act.get("name") or act.get("id") or "")[:18]
        critical = bool(act.get("critical"))
        fill = "#C0392B" if critical else "#4A7EBB"
        parts.append(
            f'<text x="{left - 10}" y="{y + 17}" font-family="{FONT}" font-size="12" fill="#12304A" text-anchor="end">{escape(name)}</text>'
        )
        es = float(act.get("es") or 0)
        ef = float(act.get("ef") or es)
        x = left + es * day_width
        w = max(2.0, (ef - es) * day_width)
        if act.get("duration") == 0:
            cx = left + (es + 0.5) * day_width
            parts.append(
                f'<polygon points="{_num(cx)},{y + 4} {_num(cx + 7)},{y + 14} {_num(cx)},{y + 24} {_num(cx - 7)},{y + 14}" fill="{fill}"/>'
            )
        else:
            parts.append(
                f'<rect x="{_num(x)}" y="{y + 4}" width="{_num(w)}" height="20" rx="3" fill="{fill}" opacity="0.9"/>'
            )
        # R2.4.18：文本先截断再转义（escape 后截断可能切开实体 &amp;）。
        parts.append(
            f'<text x="{_num(x + 4)}" y="{y + 18}" font-family="{FONT}" font-size="10" fill="#FFFFFF">{escape(str(act.get("id") or "")[:20])}</text>'
        )
    parts.append(
        f'<text x="{left}" y="{height - 18}" font-family="{FONT}" font-size="10" fill="#6B7785">红色为关键活动；数据源 plans/schedule.json</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def network_svg(report: dict, width: int = 1200) -> str:
    activities = report.get("activities") or []
    duration = max(int(report.get("project_duration_workdays") or 0), 1)
    left = 60
    top = 80
    row = 76
    height = top + max(len(activities), 1) * row + 40
    plot_width = width - left * 2
    day_width = plot_width / duration
    node_w, node_h = 150, 40
    positions: dict[str, tuple[float, float]] = {}
    for index, act in enumerate(activities):
        x = left + float(act.get("es") or 0) * day_width
        y = top + index * row
        positions[str(act.get("id"))] = (x, y)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#6B7785"/></marker></defs>',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="34" font-family="{FONT}" font-size="20" font-weight="bold" fill="#12304A">单代号网络计划</text>',
        f'<text x="{left}" y="56" font-family="{FONT}" font-size="11" fill="#6B7785">节点位置按最早开始时间示意；箭头为逻辑关系，不替代双代号网络图</text>',
    ]
    for act in activities:
        aid = str(act.get("id"))
        sx, sy = positions[aid]
        preds = str(act.get("predecessors") or "")
        for token in [p for p in preds.split(";") if p]:
            pid = token.split(":", 1)[0]
            if pid not in positions:
                continue
            px, py = positions[pid]
            x1, y1 = px + node_w, py + node_h / 2
            x2, y2 = sx, sy + node_h / 2
            parts.append(
                f'<path d="M{_num(x1)},{_num(y1)} C{_num(x1 + 40)},{_num(y1)} {_num(x2 - 40)},{_num(y2)} {_num(x2)},{_num(y2)}" fill="none" stroke="#6B7785" stroke-width="1.2" marker-end="url(#arrow)"/>'
            )
    for act in activities:
        aid = str(act.get("id"))
        x, y = positions[aid]
        critical = bool(act.get("critical"))
        stroke = "#C0392B" if critical else "#12304A"
        name = str(act.get("name") or aid)[:12]
        parts.append(
            f'<rect x="{_num(x)}" y="{_num(y)}" width="{node_w}" height="{node_h}" rx="6" fill="#F4F6F8" stroke="{stroke}" stroke-width="{2 if critical else 1.2}"/>'
        )
        parts.append(
            f'<text x="{_num(x + node_w / 2)}" y="{_num(y + 17)}" font-family="{FONT}" font-size="11" fill="#12304A" text-anchor="middle">{escape(name)}</text>'
        )
        parts.append(
            f'<text x="{_num(x + node_w / 2)}" y="{_num(y + 32)}" font-family="{FONT}" font-size="9" fill="#6B7785" text-anchor="middle">ES {act.get("es")} / EF {act.get("ef")}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)
