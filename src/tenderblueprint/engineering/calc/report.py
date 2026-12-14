"""计算书渲染（C4-2）：Markdown 与 Typst 双格式，Typst 严格转义防注入。"""
from __future__ import annotations

import math

from ...distill.modules import escape_typst_literal


def _fmt(v):
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError(f"计算书数值必须为有限数，实际 {v!r}")
        if v == int(v) and abs(v) < 1e6:
            return f"{v:.1f}"
        return f"{v:.4g}"
    return str(v)


def _one_line(text) -> str:
    return str(text).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _md_escape(text: str) -> str:
    return _one_line(text).replace("|", "\\|")


def render_calc_markdown(result) -> str:
    d = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    lines = [
        f"# 计算书：{d.get('title', d.get('calc_id', ''))}（{d.get('calc_id', '')}）",
        "",
        f"- 专业：{d.get('discipline', '')}；判定：{'通过' if d.get('passed') else '不通过（有超限项，须整改后复算）'}",
        f"- 引用规范：{'、'.join(d.get('standard_refs') or [])}",
        "",
        "## 计算假设与适用边界",
        "",
    ]
    for a in d.get("assumptions") or []:
        lines.append(f"- {_md_escape(a)}")
    lines += ["", "## 输入参数", "", "| 参数 | 值 |", "|---|---|"]
    for k, v in (d.get("params") or {}).items():
        lines.append(f"| {_md_escape(k)} | {_md_escape(_fmt(v) if isinstance(v, (int, float)) else str(v))} |")
    lines += ["", "## 主要结果", "", "| 指标 | 值 |", "|---|---|"]
    for k, v in (d.get("results") or {}).items():
        lines.append(f"| {_md_escape(k)} | {_md_escape(_fmt(v) if isinstance(v, (int, float)) else str(v))} |")
    lines += ["", "## 验算结果表", "", "| 校核项 | 实际值 | 限值 | 单位 | 利用率 | 判定 |", "|---|---:|---:|---|---:|---|"]
    for c in d.get("checks") or []:
        lines.append(
            f"| {_md_escape(c.get('name',''))} | {_fmt(c.get('actual',0))} | {_fmt(c.get('limit',0))} "
            f"| {_md_escape(c.get('unit',''))} | {_fmt(c.get('utilization',0))} | {'通过' if c.get('passed') else '超限'} |"
        )
    lines += ["", f"结论：{'全部校核项通过。' if d.get('passed') else '存在超限项，须调整参数后复算，不得直接引用为合格结论。'}", ""]
    return "\n".join(lines)


def _esc(text) -> str:
    """Typst 转义：先折叠换行为空格再 escape（标题/单元格/列表项统一口径）。"""
    return escape_typst_literal(_one_line(text))


def render_calc_typst(result) -> str:
    """生成原生 Typst 计算书块；所有写入 [...] 的内容（含数值单元格）经 _esc 转义。"""
    d = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    esc = _esc
    title = esc(f"{d.get('title', '')}（{d.get('calc_id', '')}）")
    verdict = "通过" if d.get("passed") else "超限须整改"
    parts = [
        f"== {title}",
        "",
        esc(f"专业：{d.get('discipline','')}；判定：{verdict}；引用规范：{'、'.join(d.get('standard_refs') or [])}"),
        "",
        "=== 计算假设与适用边界",
        "",
    ]
    for a in d.get("assumptions") or []:
        parts.append(f"- {esc(str(a))}")
    parts += ["", "=== 输入参数与结果", ""]
    rows = []
    for k, v in (d.get("params") or {}).items():
        rows.append((k, _fmt(v) if isinstance(v, (int, float)) else str(v)))
    for k, v in (d.get("results") or {}).items():
        rows.append((k, _fmt(v) if isinstance(v, (int, float)) else str(v)))
    parts.append("#table(columns: (1fr, 1fr), [参数/指标], [值], " + ", ".join(f"[{esc(str(k))}], [{esc(str(v))}]" for k, v in rows) + ")")
    parts += ["", "=== 验算结果表", ""]
    cells = []
    for c in d.get("checks") or []:
        cells.append(f"[{esc(c.get('name',''))}], [{esc(_fmt(c.get('actual',0)))}], [{esc(_fmt(c.get('limit',0)))}], [{esc(c.get('unit',''))}], [{esc(_fmt(c.get('utilization',0)))}], [{esc('通过' if c.get('passed') else '超限')}]")
    parts.append("#table(columns: (2fr, 1fr, 1fr, 1fr, 1fr, 1fr), [校核项], [实际值], [限值], [单位], [利用率], [判定], " + ", ".join(cells) + ")")
    parts += ["", esc(f"结论：{'全部校核项通过。' if d.get('passed') else '存在超限项，须调整参数后复算。'}"), ""]
    return "\n".join(parts)


__all__ = ["render_calc_markdown", "render_calc_typst"]
