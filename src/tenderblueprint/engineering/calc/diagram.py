"""SVG 力学/参数简图生成器（C10）：受力简图、平面分布与应力比条形图。

所有文本与属性值均先截断再 xml.sax.saxutils.escape/quoteattr 转义（红线）；
数值以 %.4g 格式化且须为有限数，避免 NaN/Inf 进入图形属性。
"""
from __future__ import annotations

import math
from xml.sax.saxutils import escape, quoteattr

_MAX_TEXT = 80
_MAX_TITLE = 60


def _fmt(v) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)[:_MAX_TEXT]
    fv = float(v)
    if not math.isfinite(fv):
        return "非有限数"
    return f"{fv:.4g}"


def _text_node(s) -> str:
    s = str(s)[:_MAX_TEXT]
    return escape(s)


def _attr(s) -> str:
    return quoteattr(str(s)[:_MAX_TEXT])


def _svg_open(width=720, height=None):
    if height is None:
        height = 240
    # width/height 为内部整数定值，直接写入双引号属性（不得再套 quoteattr 引号）
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">', width, height


_BEAM_KINDS = {
    "safety.cantilever_scaffold", "safety.unloading_platform", "safety.bailey_beam",
    "safety.suspended_basket", "safety.protection_shed", "safety.temp_wall_wind",
    "safety.formwork_beam",
}
_FOUNDATION_KINDS = {
    "safety.tower_crane_foundation", "safety.tower_crane_pile",
    "safety.tower_crane_crossbeam", "safety.hoist_foundation",
}
_EXCAVATION_KINDS = {
    "safety.slope_stability", "safety.cantilever_pile",
    "safety.soil_nail_wall", "safety.gravity_retaining",
    "safety.excavation_dewatering", "safety.confined_water_heave",
}


def _beam_svg(title, results, checks, w, h):
    M = results.get("M_Nm") if results.get("M_Nm") is not None else results.get("M_main_Nm", 0)
    sig = results.get("sigma_MPa") if results.get("sigma_MPa") is not None else results.get("sigma_main_MPa", 0)
    defl = results.get("deflection_mm") or 0
    x0, x1 = 90, w - 90
    y_beam = 120
    lines = [
        f'<text x="10" y="24" class="title">{_text_node(title[:_MAX_TITLE])}</text>',
        f'<text x="10" y="44">受力简图（固定模板示意，不随构件类型/工况几何变化；非施工详图）</text>',
        f'<line x1="{x0}" y1="{y_beam}" x2="{x1}" y2="{y_beam}" class="beam"/>',
        f'<path d="M {x0} {y_beam} l -12 14 l 24 0 z" class="support"/>',
        f'<path d="M {x1} {y_beam} l -12 14 l 24 0 z" class="support"/>',
        f'<line x1="{x0}" y1="{y_beam - 40}" x2="{x1}" y2="{y_beam - 40}" class="rope"/>',
        f'<text x="{x0}" y="{y_beam - 48}">拉绳/悬挂</text>',
        f'<text x="{x0}" y="{y_beam + 40}">M={_text_node(_fmt(M))} N·m σ={_text_node(_fmt(sig))} MPa δ={_text_node(_fmt(defl))} mm</text>',
    ]
    return lines


def _foundation_svg(title, results, checks, w, h):
    pmax = results.get("pmax_kPa") if results.get("pmax_kPa") is not None else results.get("Nmax_work_kN", 0)
    pmin = results.get("pmin_kPa") if results.get("pmin_kPa") is not None else results.get("Nmin_work_kN", 0)
    lines = [
        f'<text x="10" y="24" class="title">{_text_node(title[:_MAX_TITLE])}</text>',
        f'<text x="10" y="44">平面承台/桩位与基底压力分布（固定四桩模板示意；非施工详图）</text>',
        f'<rect x="160" y="70" width="360" height="140" class="cap"/>',
        f'<circle cx="230" cy="105" r="10" class="pile"/><circle cx="450" cy="105" r="10" class="pile"/>',
        f'<circle cx="230" cy="175" r="10" class="pile"/><circle cx="450" cy="175" r="10" class="pile"/>',
        f'<polygon points="160,210 520,210 500,232 180,232" class="pressure"/>',
        f'<text x="170" y="250">pmax={_text_node(_fmt(pmax))} pmin={_text_node(_fmt(pmin))}</text>',
    ]
    return lines


def _excavation_svg(title, results, checks, w, h):
    Ks = results.get("Ks") if results.get("Ks") is not None else results.get("Kov", results.get("Kb", 0))
    lines = [
        f'<text x="10" y="24" class="title">{_text_node(title[:_MAX_TITLE])}</text>',
        f'<text x="10" y="44">开挖剖面固定模板示意（不读取分层/水位/支撑；非施工详图）</text>',
        f'<polyline points="120,200 120,90 340,90 340,200" class="profile"/>',
        f'<line x1="120" y1="140" x2="340" y2="140" class="water"/>',
        f'<path d="M 120 200 Q 230 110 340 200" class="slip"/>',
        f'<text x="350" y="150">Ks/K={_text_node(_fmt(Ks))}</text>',
    ]
    return lines


def _clean_util(v) -> float:
    """利用率清洗：非有限/非数值一律归 0 并钳制非负上限，防止 NaN/Inf 进入坐标。"""
    try:
        fv = float(v)
    except Exception:
        return 0.0
    if isinstance(v, bool) or not math.isfinite(fv):
        return 0.0
    return max(0.0, min(fv, 1e6))


def _bars_svg(title, checks, w, h):
    lines = [
        f'<text x="10" y="24" class="title">{_text_node(title[:_MAX_TITLE])}</text>',
        f'<text x="10" y="44">校核项利用率图（未覆盖专用图的筛查图，非施工详图；红=超限 &gt;1，绿=通过 ≤1）</text>',
    ]
    y = 60
    utils = [_clean_util(c.get("utilization")) for c in (checks or [])]
    max_util = max([1.0] + utils)
    scale = (w - 220) / max_util if max_util > 0 else (w - 220)
    for c in checks or []:
        name = str(c.get("name", "校核"))[:_MAX_TEXT]
        util = _clean_util(c.get("utilization"))
        passed = bool(c.get("passed"))
        bw = max(2.0, util * scale)
        if not math.isfinite(bw):
            bw = 2.0
        color = "#2e7d32" if passed else "#c62828"
        lines.append(
            f'<text x="10" y="{y + 12}">{_text_node(name)}</text>'
            f'<rect x="200" y="{y}" width={_attr(_fmt(bw))} height="14" fill={_attr(color)}/>'
            f'<text x={_attr(_fmt(205 + bw))} y="{y + 12}">{_text_node(_fmt(util))}</text>'
        )
        y += 22
    return lines


def render_calc_diagram_svg(result) -> str:
    """result 可为 CalcResult 或其 to_dict() 字典；返回完整 SVG 字符串。"""
    d = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    calc_id = str(d.get("calc_id", ""))[:_MAX_TEXT]
    title = str(d.get("title", calc_id))[:_MAX_TITLE]
    results = d.get("results") or {}
    checks = d.get("checks") or []
    if calc_id in _BEAM_KINDS:
        body = _beam_svg(title, results, checks, 720, 240)
        height = 280
    elif calc_id in _FOUNDATION_KINDS:
        body = _foundation_svg(title, results, checks, 720, 260)
        height = 280
    elif calc_id in _EXCAVATION_KINDS:
        body = _excavation_svg(title, results, checks, 720, 240)
        height = 260
    else:
        body = _bars_svg(title, checks, 720, 240)
        height = 80 + 22 * max(len(checks), 1)
    header, width, _ = _svg_open(720, height)
    style = (
        "<style>"
        ".title{font-size:15px;font-weight:bold}"
        "text{font-size:12px;font-family:sans-serif}"
        ".beam{stroke:#1565c0;stroke-width:3}"
        ".rope{stroke:#c62828;stroke-width:1.5;stroke-dasharray:5,3}"
        ".support{fill:#424242}"
        ".cap{fill:#e3f2fd;stroke:#1565c0;stroke-width:2}"
        ".pile{fill:#1565c0}"
        ".pressure{fill:#ffe082;stroke:#ef6c00}"
        ".profile{fill:none;stroke:#5d4037;stroke-width:3}"
        ".water{stroke:#0288d1;stroke-width:2;stroke-dasharray:6,3}"
        ".slip{fill:none;stroke:#c62828;stroke-width:2;stroke-dasharray:4,3}"
        "</style>"
    )
    desc = escape(f"{calc_id} | {title}"[:_MAX_TEXT])
    parts = [header, f"<desc>{desc}</desc>", style]
    parts.extend(body)
    parts.append("</svg>")
    return "\n".join(parts)


__all__ = ["render_calc_diagram_svg"]
