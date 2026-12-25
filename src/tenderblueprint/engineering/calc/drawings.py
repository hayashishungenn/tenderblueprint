"""参数化工程示意图（S3，2026-12-24）。

同一 ``calc_id + params + CalcResult`` 生成：
- 可重现 drawing spec（JSON）；
- 本地可编辑 SVG（黑白打印优先，viewBox/单位/图号/版本/计算哈希）；
- 高清 PNG（Chrome/Edge headless 本地渲染，不联网、不调用 MS Office）。

原则：
- 缺真实几何/支座/构造数据时只画“示意、待核”，不虚构比例或节点详图；
- 固定标注“非施工图”，不替代专项施工方案或正式设计；
- 所有文字/属性转义，数值有限化；内置文字越界/重叠近似检查。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from .base import (
    STATUS_BLOCKED, STATUS_FAIL, STATUS_INVALID, STATUS_PENDING, STATUS_SCREENING_PASS,
    canonical_status,
)
from .safety_standard import REVIEW_NOTICE

DRAWING_FORMAT = "tenderblueprint-calc-drawing-spec"
DRAWING_FORMAT_VERSION = "1.0"
DEFAULT_DATE = "2026-12-24"

# 图型 -> 适用 calc_id / 说明
DRAWING_TYPES: dict[str, dict] = {
    "scaffold_fastener_elevation": {"title": "扣件式落地脚手架正立面", "calc_ids": ["safety.scaffold_fastener"]},
    "scaffold_fastener_plan": {"title": "扣件式落地脚手架平面", "calc_ids": ["safety.scaffold_fastener"]},
    "scaffold_fastener_section": {"title": "扣件式落地脚手架侧立面/剖面", "calc_ids": ["safety.scaffold_fastener"]},
    "scaffold_tie_node": {"title": "连墙件节点示意", "calc_ids": ["safety.scaffold_fastener", "safety.scaffold_disklock", "safety.scaffold_bowl", "safety.scaffold_portal"]},
    "scaffold_base_node": {"title": "立杆底座/基础节点示意", "calc_ids": ["safety.scaffold_fastener", "safety.scaffold_disklock", "safety.scaffold_bowl", "safety.scaffold_portal"]},
    "scaffold_disklock_elevation": {"title": "盘扣式支撑架正立面（承插盘扣节点）", "calc_ids": ["safety.scaffold_disklock"]},
    "scaffold_bowl_elevation": {"title": "碗扣式脚手架正立面（碗扣节点）", "calc_ids": ["safety.scaffold_bowl"]},
    "scaffold_portal_elevation": {"title": "门式钢管脚手架正立面（门架/交叉支撑）", "calc_ids": ["safety.scaffold_portal"]},
    "climbing_scaffold_elevation": {"title": "附着式升降脚手架立面与工况", "calc_ids": ["safety.climbing_scaffold"]},
    "climbing_plan": {"title": "附着式升降脚手架机位平面", "calc_ids": ["safety.climbing_scaffold"]},
    "climbing_bracket": {"title": "附墙支座/导轨/防坠示意", "calc_ids": ["safety.climbing_scaffold"]},
    "cantilever_beam": {"title": "型钢悬挑梁及锚固示意", "calc_ids": ["safety.cantilever_scaffold"]},
    "suspended_basket": {"title": "高处作业吊篮悬挂机构示意", "calc_ids": ["safety.suspended_basket"]},
    "unloading_platform": {"title": "悬挑式卸料平台示意", "calc_ids": ["safety.unloading_platform"]},
    "pit_plan": {"title": "深基坑支护平面示意", "calc_ids": ["safety.pit_support_embedment", "safety.pit_support_section_capacity", "safety.pit_ground_layered_pressure", "safety.slope_stability", "safety.cantilever_pile", "safety.soil_nail_wall", "safety.gravity_retaining"]},
    "pit_section": {"title": "深基坑典型剖面（地层/水位/开挖/支护）", "calc_ids": ["safety.pit_support_embedment", "safety.pit_ground_layered_pressure", "safety.slope_stability", "safety.cantilever_pile", "safety.soil_nail_wall", "safety.gravity_retaining", "safety.pit_ground_gravity_stability", "safety.pit_ground_cement_soil_wall", "safety.confined_water_heave", "safety.pit_water_heave_staged"]},
    "pit_pressure": {"title": "深基坑分层水土压力分布", "calc_ids": ["safety.pit_ground_layered_pressure", "safety.excavation_dewatering"]},
    "utilization_chart": {"title": "校核项利用率图（非施工详图）", "calc_ids": []},
}

_AUTO_TYPE = {
    "safety.scaffold_fastener": "scaffold_fastener_elevation",
    "safety.scaffold_disklock": "scaffold_disklock_elevation",
    "safety.scaffold_bowl": "scaffold_bowl_elevation",
    "safety.scaffold_portal": "scaffold_portal_elevation",
    "safety.climbing_scaffold": "climbing_scaffold_elevation",
    "safety.cantilever_scaffold": "cantilever_beam",
    "safety.suspended_basket": "suspended_basket",
    "safety.unloading_platform": "unloading_platform",
    "safety.pit_support_embedment": "pit_section",
    "safety.pit_ground_layered_pressure": "pit_pressure",
    "safety.slope_stability": "pit_section",
    "safety.cantilever_pile": "pit_section",
    "safety.soil_nail_wall": "pit_section",
    "safety.gravity_retaining": "pit_section",
    "safety.pit_ground_gravity_stability": "pit_section",
    "safety.pit_ground_cement_soil_wall": "pit_section",
    "safety.confined_water_heave": "pit_section",
    "safety.pit_water_heave_staged": "pit_section",
}


def _finite(v, default=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    fv = float(v)
    return fv if math.isfinite(fv) else default


def _fmt(v, nd=2) -> str:
    if isinstance(v, bool):
        return str(v)
    if not isinstance(v, (int, float)):
        return str(v)
    fv = float(v)
    if not math.isfinite(fv):
        raise ValueError("non_finite_drawing_value: 图中不得写入非有限数值")
    if abs(fv - round(fv)) < 1e-9:
        return str(int(round(fv)))
    out = f"{fv:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if out in ("-0", "-0.0") else out


def _canonical_hash(obj) -> str:
    def _check(v, path="$"):
        if isinstance(v, float):
            if not math.isfinite(v):
                raise ValueError(f"non_finite_drawing_hash: {path}")
            return 0.0 if v == 0.0 else v
        if isinstance(v, bool) or v is None or isinstance(v, (int, str)):
            return v
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                sk = str(k)
                if sk in out:
                    raise ValueError(f"duplicate_drawing_hash_key: {path}.{sk}")
                out[sk] = _check(x, f"{path}.{sk}")
            return out
        if isinstance(v, (list, tuple)):
            return [_check(x, f"{path}[{i}]") for i, x in enumerate(v)]
        raise ValueError(f"unsupported_drawing_hash_type: {path}:{type(v).__name__}")
    data = json.dumps(_check(obj), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _text_width(text: str, size: float) -> float:
    w = 0.0
    for ch in str(text):
        if ord(ch) > 127:
            w += size * 1.0
        elif ch in "ilI.,;:'|! ":
            w += size * 0.32
        else:
            w += size * 0.58
    return w


class _Canvas:
    def __init__(self, width: int = 1000, height: int = 700):
        self.width = int(width)
        self.height = int(height)
        self.elements: list[str] = []
        self.text_boxes: list[tuple[float, float, float, float, str]] = []
        self.issues: list[str] = []

    def raw(self, s: str):
        self.elements.append(s)

    def line(self, x1, y1, x2, y2, stroke="#111", sw=1.4, dash=None):
        d = f" stroke-dasharray={quoteattr(str(dash))}" if dash else ""
        self.raw(f'<line x1="{_fmt(x1)}" y1="{_fmt(y1)}" x2="{_fmt(x2)}" y2="{_fmt(y2)}" stroke={quoteattr(str(stroke))} stroke-width="{_fmt(sw)}"{d}/>')

    def rect(self, x, y, w, h, stroke="#111", fill="none", sw=1.4, dash=None):
        d = f" stroke-dasharray={quoteattr(str(dash))}" if dash else ""
        self.raw(f'<rect x="{_fmt(x)}" y="{_fmt(y)}" width="{_fmt(w)}" height="{_fmt(h)}" fill={quoteattr(str(fill))} stroke={quoteattr(str(stroke))} stroke-width="{_fmt(sw)}"{d}/>')

    def circle(self, cx, cy, r, stroke="#111", fill="none", sw=1.4):
        self.raw(f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="{_fmt(r)}" fill={quoteattr(str(fill))} stroke={quoteattr(str(stroke))} stroke-width="{_fmt(sw)}"/>')

    def polyline(self, pts, stroke="#111", sw=1.6, dash=None, fill="none"):
        d = f" stroke-dasharray={quoteattr(str(dash))}" if dash else ""
        p = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in pts)
        self.raw(f'<polyline points={quoteattr(p)} fill={quoteattr(str(fill))} stroke={quoteattr(str(stroke))} stroke-width="{_fmt(sw)}"{d}/>')

    def polygon(self, pts, stroke="#111", sw=1.4, fill="none", dash=None):
        d = f" stroke-dasharray={quoteattr(str(dash))}" if dash else ""
        p = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in pts)
        self.raw(f'<polygon points={quoteattr(p)} fill={quoteattr(str(fill))} stroke={quoteattr(str(stroke))} stroke-width="{_fmt(sw)}"{d}/>')

    def path(self, d, stroke="#111", sw=1.6, fill="none", dash=None):
        da = f" stroke-dasharray={quoteattr(str(dash))}" if dash else ""
        self.raw(f'<path d={quoteattr(str(d))} fill={quoteattr(str(fill))} stroke={quoteattr(str(stroke))} stroke-width="{_fmt(sw)}"{da}/>')

    def text(self, x, y, s, size=12, anchor="start", fill="#111", weight="normal", max_width=None):
        text_full = str(s).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
        text = text_full[:400]
        if len(text_full) > 400:
            self.issues.append(f"文字超长已截断: {text_full[:24]!r}")
        if max_width is not None:
            while size > 8 and _text_width(text, size) > max_width:
                size -= 0.5
            if _text_width(text, size) > max_width:
                while len(text) > 4 and _text_width(text + "…", size) > max_width:
                    text = text[:-1]
                text = text + "…"
        w = _text_width(text, size)
        h = size * 1.18
        if anchor == "middle":
            x0 = x - w / 2
        elif anchor == "end":
            x0 = x - w
        else:
            x0 = x
        y0 = y - size * 0.95
        self.text_boxes.append((x0, y0, x0 + w, y0 + h, text))
        self.raw(
            f'<text x="{_fmt(x)}" y="{_fmt(y)}" font-size="{_fmt(size)}" text-anchor={quoteattr(str(anchor))} '
            f'fill={quoteattr(str(fill))} font-weight={quoteattr(str(weight))}>{escape(text)}</text>'
        )

    def dim_h(self, x1, x2, y, label, size=11):
        self.line(x1, y, x2, y, stroke="#333", sw=1.0)
        self.line(x1, y - 5, x1, y + 5, stroke="#333", sw=1.0)
        self.line(x2, y - 5, x2, y + 5, stroke="#333", sw=1.0)
        self.text((x1 + x2) / 2, y - 5, label, size=size, anchor="middle")

    def dim_v(self, x, y1, y2, label, size=11, anchor="start"):
        self.line(x, y1, x, y2, stroke="#333", sw=1.0)
        self.line(x - 5, y1, x + 5, y1, stroke="#333", sw=1.0)
        self.line(x - 5, y2, x + 5, y2, stroke="#333", sw=1.0)
        self.text(x + (6 if anchor == "start" else -6), (y1 + y2) / 2, label, size=size, anchor=anchor)

    def check_layout(self) -> list[str]:
        issues: list[str] = []
        for x0, y0, x1, y1, t in self.text_boxes:
            if x0 < 1 or y0 < 1 or x1 > self.width - 1 or y1 > self.height - 1:
                issues.append(f"文字越界: {t[:24]!r} box=({x0:.1f},{y0:.1f},{x1:.1f},{y1:.1f})")
        boxes = self.text_boxes
        for i in range(len(boxes)):
            a = boxes[i]
            for j in range(i + 1, len(boxes)):
                b = boxes[j]
                ox = min(a[2], b[2]) - max(a[0], b[0])
                oy = min(a[3], b[3]) - max(a[1], b[1])
                if ox > 2.0 and oy > 2.0:
                    issues.append(f"文字重叠: {a[4][:20]!r} 与 {b[4][:20]!r} 重叠 {ox:.1f}×{oy:.1f}px")
        return issues

    def to_svg(self, desc: str) -> str:
        style = (
            "<style>"
            ".bg{fill:#ffffff}"
            "text{font-family:'Microsoft YaHei','SimSun','Noto Sans CJK SC',sans-serif}"
            ".title{font-weight:bold}"
            ".note{fill:#b00020}"
            "</style>"
        )
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" viewBox="0 0 {self.width} {self.height}">',
            f"<desc>{escape(desc[:200])}</desc>",
            style,
            f'<rect class="bg" x="0" y="0" width="{self.width}" height="{self.height}"/>',
        ]
        parts.extend(self.elements)
        parts.append("</svg>")
        return "\n".join(parts)


def _drawing_no(calc_id: str, dtype: str, n: int | None = None) -> str:
    prefix = {
        "scaffold_fastener": "SCF", "scaffold_disklock": "SCD", "scaffold_bowl": "SCB",
        "scaffold_portal": "SCP", "climbing_scaffold": "CLB", "cantilever_scaffold": "CBS",
        "suspended_basket": "SUS", "unloading_platform": "UNL",
    }
    tail = calc_id.split(".")[-1]
    code = prefix.get(tail, "PIT" if "pit" in calc_id or "excav" in calc_id or "slope" in calc_id or "cantilever_pile" in calc_id or "soil_nail" in calc_id or "gravity" in calc_id else "GEN")
    return f"TB-{code}-{dtype.upper()}-{n:02d}" if n is not None else f"TB-{code}-{dtype.upper()}"


def _place_text(c: _Canvas, candidates, text: str, size: float = 9, fill: str = "#111"):
    """在候选位置中选第一个不与已有文字重叠且不越界的位置（失败退回最后一个）。"""
    for x, y, anchor in candidates:
        w = _text_width(str(text), size)
        h = size * 1.18
        x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        y0 = y - size * 0.95
        if x0 < 2 or y0 < 2 or x0 + w > c.width - 2 or y0 + h > c.height - 2:
            continue
        overlap = any(min(x0 + w, b[2]) - max(x0, b[0]) > 2 and min(y0 + h, b[3]) - max(y0, b[1]) > 2 for b in c.text_boxes)
        if not overlap:
            c.text(x, y, text, size=size, anchor=anchor, fill=fill)
            return
    x, y, anchor = candidates[-1]
    c.text(x, y, text, size=size, anchor=anchor, fill=fill)


def _effective_status(spec: dict) -> str:
    st = spec.get("_output_status")
    if st == "unverified":
        return "unverified"
    if spec.get("_delivery_blocked") is True:
        return STATUS_BLOCKED
    if isinstance(st, str) and st in (STATUS_SCREENING_PASS, STATUS_FAIL, STATUS_PENDING, STATUS_BLOCKED, STATUS_INVALID):
        return st
    return "unverified"


def _status_label(status: str) -> str:
    return {
        STATUS_BLOCKED: "未验证/阻断 · 非施工图 · 待专业复核",
        STATUS_INVALID: "结果非法/阻断 · 非施工图 · 待专业复核",
        STATUS_PENDING: "待核/未通过 · 非施工图 · 待专业复核",
        STATUS_FAIL: "超限/失效 · 非施工图 · 待专业复核",
        "unverified": "未绑定计算结果 · 非施工图 · 待专业复核",
        STATUS_SCREENING_PASS: "仅筛查（仅试算）· 非施工图 · 待专业复核",
    }.get(status, "状态非法/阻断 · 非施工图 · 待专业复核")


def _validate_geometry_dims(geometry: dict | None) -> None:
    if not geometry:
        return
    for k, v in geometry.items():
        if not (str(k).endswith("_m") or str(k).endswith("_mm")):
            continue
        vals = v if isinstance(v, (list, tuple)) else [v]
        for item in vals:
            try:
                fv = None if isinstance(item, bool) or not isinstance(item, (int, float)) else float(item)
            except (OverflowError, ValueError):
                fv = None
            if fv is None or not math.isfinite(fv) or fv <= 0:
                raise ValueError(f"invalid_drawing_geometry: {k} 必须为有限正尺寸，实际 {item!r}")


def _title_block(c: _Canvas, spec: dict):
    y0 = c.height - 78
    c.line(36, y0, c.width - 36, y0, stroke="#111", sw=1.0)
    c.line(36, y0 + 78, c.width - 36, y0 + 78, stroke="#111", sw=1.0) if y0 + 78 <= c.height else None
    left = 44
    right = c.width - 44
    c.text(left, y0 + 17, f"{spec.get('drawing_no','')}  v{spec.get('drawing_version','A')}  {spec.get('title','')}", size=12, weight="bold", max_width=(right - left) * 0.62)
    c.text(right, y0 + 17, _status_label(_effective_status(spec)), size=12, anchor="end", fill="#b00020", weight="bold", max_width=(right - left) * 0.35)
    c.text(left, y0 + 37, f"计算书 {spec.get('calc_id','')}  结果哈希 {str(spec.get('calc_result_hash',''))[:16]}", size=10, max_width=(right - left) * 0.62)
    c.text(right, y0 + 37, f"单位：{spec.get('units','m / mm（按标注）')}", size=10, anchor="end", max_width=(right - left) * 0.35)
    c.text(left, y0 + 57, f"输入哈希 {str(spec.get('input_hash',''))[:16]}  日期 {spec.get('date', DEFAULT_DATE)}  {REVIEW_NOTICE}", size=9, max_width=right - left)


def _schematic_note(c: _Canvas, pending: list[str], y=54):
    note = "示意、待核：缺真实几何/构造资料时不得量取或作施工详图" if pending else "示意图：几何按输入参数绘制；非施工图"
    c.text(50, y, note, size=11, fill="#b00020")
    if pending:
        shown = pending[:12]
        extra = f" 等共{len(pending)}项" if len(pending) > 12 else ""
        c.text(50, y + 18, "待核项：" + "、".join(shown) + extra, size=10, max_width=900)


def _get_float(params: dict, *names, default=None):
    for n in names:
        if n not in params or params[n] is None:
            continue
        val = params[n]
        try:
            fv = float(val) if not isinstance(val, bool) and isinstance(val, (int, float)) else None
        except (OverflowError, ValueError):
            fv = None
        if fv is None or not math.isfinite(fv):
            raise ValueError(f"invalid_drawing_geometry: {n} 必须为有限数值，实际 {val!r}")
        return fv
    return default


def _req_pos(value, name: str):
    if value is not None:
        try:
            fv = float(value)
        except (OverflowError, ValueError, TypeError) as exc:
            raise ValueError(f"invalid_drawing_geometry: {name} 必须为有限正数，实际 {value!r}") from exc
        if not math.isfinite(fv) or fv <= 0 or isinstance(value, bool):
            raise ValueError(f"invalid_drawing_geometry: {name} 必须为有限正数，实际 {value!r}")
    return value


def _layers_from(params: dict):
    if params.get("layers") is not None and params.get("soil_layers") is not None and params.get("layers") != params.get("soil_layers"):
        raise ValueError("invalid_drawing_geometry: layers 与 soil_layers 同时给出且不一致")
    raw = params.get("layers") if params.get("layers") is not None else params.get("soil_layers")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("invalid_drawing_geometry: layers/soil_layers 必须为数组")
    out = []
    for i, lay in enumerate(raw):
        if not isinstance(lay, dict):
            raise ValueError(f"invalid_drawing_geometry: layers[{i}] 必须为对象")
        th = lay.get("thickness_m")
        if isinstance(th, bool) or not isinstance(th, (int, float)) or not math.isfinite(float(th)) or float(th) <= 0:
            raise ValueError(f"invalid_drawing_geometry: layers[{i}].thickness_m 必须为有限正数")
        if lay.get("unit_weight_kN_m3") is not None and lay.get("gamma_kN_m3") is not None and lay.get("unit_weight_kN_m3") != lay.get("gamma_kN_m3"):
            raise ValueError(f"invalid_drawing_geometry: layers[{i}] 重度别名冲突")
        g = lay.get("unit_weight_kN_m3", lay.get("gamma_kN_m3"))
        try:
            gv = None if isinstance(g, bool) or not isinstance(g, (int, float)) else float(g)
        except (OverflowError, ValueError):
            gv = None
        if gv is None or not math.isfinite(gv) or gv < 0:
            raise ValueError(f"invalid_drawing_geometry: layers[{i}] 重度必须为有限非负数")
        out.append({"thickness_m": float(th), "gamma": gv})
    return out


def _scaffold_geometry(params: dict):
    g_raw = params.get("geometry")
    if g_raw is not None and not isinstance(g_raw, dict):
        raise ValueError("invalid_drawing_geometry: geometry 必须为对象或 None")
    g = g_raw if isinstance(g_raw, dict) else {}
    def pick(name):
        vg = _get_float(g, name, default=None)
        vp = _get_float(params, name, default=None)
        if vg is not None and vp is not None and abs(vg - vp) > 1e-12:
            raise ValueError(f"invalid_drawing_geometry: geometry.{name}={vg} 与 params.{name}={vp} 冲突")
        return vg if vg is not None else vp
    height = _req_pos(pick("height_m"), "height_m")
    step = _req_pos(pick("step_m"), "step_m")
    la = _req_pos(pick("longitudinal_spacing_m"), "longitudinal_spacing_m")
    lb = _req_pos(pick("transverse_spacing_m"), "transverse_spacing_m")
    tie_h = _req_pos(pick("tie_spacing_m"), "tie_spacing_m")
    tie_l = _req_pos(pick("tie_horizontal_spacing_m"), "tie_horizontal_spacing_m")
    return {"height": height, "step": step, "la": la, "lb": lb, "tie_h": tie_h, "tie_l": tie_l}


def _draw_scaffold_elevation(c: _Canvas, spec: dict, params: dict, results: dict, kind: str):
    g = _scaffold_geometry(params)
    pending = []
    geom = params.get("geometry") if isinstance(params.get("geometry"), dict) else {}
    # 缺失参数只用于示意布局占位，图面一律标“待核”，不冒充真实尺寸
    height = g["height"] if g["height"] is not None else 18.0
    step = g["step"] if g["step"] is not None else 1.8
    la = g["la"] if g["la"] is not None else 1.5
    if g["height"] is None:
        pending.append("架高 height_m")
    if g["step"] is None:
        pending.append("步距 step_m")
    if g["la"] is None:
        pending.append("立杆纵距 longitudinal_spacing_m")
    raw_spans = _get_float(geom, "spans", default=None)
    if raw_spans is None:
        pending.append("水平跨数 spans")
        spans = 4
        spans_known = False
    else:
        if raw_spans <= 0 or abs(raw_spans - round(raw_spans)) > 1e-9:
            raise ValueError("invalid_drawing_geometry: spans 必须为正整数")
        spans_i = int(round(raw_spans))
        if spans_i < 2:
            raise ValueError("invalid_drawing_geometry: spans 至少为 2")
        if spans_i > 8:
            pending.append("水平跨数超过示意上限(8)已截断")
        spans = max(2, min(8, spans_i))
        spans_known = True
    x0, x1 = 150.0, 760.0
    ytop, ybot = 130.0, 560.0
    draw_h = min(400.0, max(220.0, height * 28.0))
    ytop = ybot - draw_h
    span_px = (x1 - x0) / spans
    verticals = [x0 + i * span_px for i in range(spans + 1)]
    # 立杆
    for x in verticals:
        c.line(x, ytop, x, ybot, stroke="#111", sw=2.0)
    # 水平杆按步距
    raw_steps = int(round(height / step)) if step > 0 else 4
    if raw_steps > 12:
        pending.append("步数超过示意上限(12)已截断")
    n_steps = max(1, min(12, raw_steps))
    for j in range(n_steps + 1):
        y = ybot - j * (draw_h / n_steps)
        c.line(x0, y, x1, y, stroke="#111", sw=1.3)
    # 节点/架型区别
    if kind == "disklock":
        for x in verticals:
            for j in range(n_steps + 1):
                y = ybot - j * (draw_h / n_steps)
                c.circle(x, y, 4.2, stroke="#111", fill="#fff", sw=1.2)
        c.text(x0, ytop - 14, "盘扣式：立杆连接盘（圆盘）+ 水平杆扣接头插销（节点示意）", size=12, weight="bold")
    elif kind == "bowl":
        for x in verticals:
            for j in range(n_steps + 1):
                y = ybot - j * (draw_h / n_steps)
                c.path(f"M {x-5:.1f} {y+4:.1f} Q {x:.1f} {y+11:.1f} {x+5:.1f} {y+4:.1f}", stroke="#111", sw=1.3)
        c.text(x0, ytop - 14, "碗扣式：上/下碗扣 + 水平杆接头（节点示意）", size=12, weight="bold")
    elif kind == "portal":
        # 门架单元：矩形框 + 交叉支撑
        for i in range(spans):
            xa, xb = verticals[i], verticals[i + 1]
            c.line(xa, ytop, xb, ybot, stroke="#555", sw=1.0, dash="4,3")
            c.line(xb, ytop, xa, ybot, stroke="#555", sw=1.0, dash="4,3")
            c.line(xa, ybot - 18, xb, ybot - 18, stroke="#111", sw=1.4)
            c.line(xa, ytop + 18, xb, ytop + 18, stroke="#111", sw=1.4)
        c.text(x0, ytop - 14, "门式：门架片（矩形框）+ 交叉支撑 + 水平架", size=12, weight="bold")
    else:
        c.text(x0, ytop - 14, "扣件式：立杆 + 纵横向水平杆 + 直角/旋转扣件（节点示意）", size=12, weight="bold")
    # 剪刀撑（仅外立面示意）
    if spans >= 2:
        c.line(x0, ybot, x0 + 2 * span_px, ytop, stroke="#333", sw=1.1, dash="6,4")
        c.line(x1, ybot, x1 - 2 * span_px, ytop, stroke="#333", sw=1.1, dash="6,4")
    # 连墙件
    if g["tie_h"]:
        tie_step = max(1, int(round(g["tie_h"] / step))) if step > 0 else 1
        for j in range(tie_step, n_steps + 1, tie_step):
            y = ybot - j * (draw_h / n_steps)
            c.line(x0, y, x0 - 34, y, stroke="#111", sw=2.2)
            c.circle(x0 - 34, y, 3.2, stroke="#111", fill="#111")
            if j == tie_step:
                c.text(x0 + 10, y - 8, "连墙件（间距待核）", size=10, anchor="start")
    # 尺寸
    c.dim_v(92, ytop, ybot, f"H={'待核' if g['height'] is None else _fmt(height) + 'm'}")
    c.dim_h(x0, x1, ybot + 28, f"立杆纵距 la={'待核' if g['la'] is None else _fmt(la) + 'm'} × {spans if spans_known else '待核'} 跨")
    c.dim_h(x0, x0 + span_px, ytop - 36, f"la={'待核' if g['la'] is None else _fmt(la) + 'm'}")
    if g["lb"]:
        c.text(x1 + 14, ytop + 24, f"横距 lb={_fmt(g['lb'])}m（侧立面/剖面另示）", size=10)
    else:
        pending.append("立杆横距 transverse_spacing_m")
    # 工况/结果
    steps_known = g["step"] is not None and g["height"] is not None
    c.text(x1 + 14, ytop + 48, f"步距 h={'待核' if g['step'] is None else _fmt(step) + 'm'}，步数≈{n_steps if steps_known else '待核'}", size=10)
    if g["tie_h"] is None:
        pending.append("连墙件竖向间距 tie_spacing_m")
    if g["tie_l"] is None:
        pending.append("连墙件水平间距 tie_horizontal_spacing_m")
    status = _effective_status(spec)
    label_map = {
        "blocked": "未验证/阻断（禁止对外输出通过）",
        "invalid": "结果非法/阻断（禁止对外输出通过）",
        "pending": "待核/未通过（须专业复核）",
        "fail": "超限/失效（须整改复算）",
        "unverified": "未绑定计算结果（待核）",
        "screening_pass": "仅筛查满足阈值（仅试算）",
    }
    label = label_map.get(status, "非法/待核")
    c.text(x1 + 14, ytop + 72, f"筛查判定：{label}", size=10, fill="#111" if status == "screening_pass" else "#b00020")
    checks = results.get("_checks") or []
    for idx, ch in enumerate(checks[:3]):
        if not isinstance(ch, dict):
            continue
        nm = str(ch.get("name", "校核"))[:16]
        c.text(x1 + 14, ytop + 94 + idx * 16,
               f"{nm}: {_fmt(ch.get('actual'))}/{_fmt(ch.get('limit'))}{ch.get('unit','')}",
               size=8.5, max_width=205, fill="#111")
    _schematic_note(c, pending)


def _draw_scaffold_plan(c: _Canvas, spec: dict, params: dict, results: dict):
    g = _scaffold_geometry(params)
    pending = []
    geom = params.get("geometry") if isinstance(params.get("geometry"), dict) else {}
    la = g["la"] if g["la"] is not None else 1.5
    lb = g["lb"] if g["lb"] is not None else 1.0
    if g["la"] is None:
        pending.append("立杆纵距 longitudinal_spacing_m")
    if g["lb"] is None:
        pending.append("立杆横距 transverse_spacing_m")
    if g["tie_h"] is None:
        pending.append("连墙件竖向间距 tie_spacing_m")
    if g["tie_l"] is None:
        pending.append("连墙件水平间距 tie_horizontal_spacing_m")
    sl = _get_float(geom, "spans_longitudinal", default=None)
    sb = _get_float(geom, "spans_transverse", default=None)
    if sl is None:
        pending.append("纵向跨数 spans_longitudinal"); sl = 4; sl_known = False
    else:
        if sl <= 0 or abs(sl - round(sl)) > 1e-9: raise ValueError("invalid_drawing_geometry: spans_longitudinal 必须为正整数")
        if int(round(sl)) < 2: raise ValueError("invalid_drawing_geometry: spans_longitudinal 至少为 2")
        if sl > 8: pending.append("纵向跨数超过示意上限(8)已截断")
        sl_known = True
    if sb is None:
        pending.append("横向跨数 spans_transverse"); sb = 2; sb_known = False
    else:
        if sb <= 0 or abs(sb - round(sb)) > 1e-9: raise ValueError("invalid_drawing_geometry: spans_transverse 必须为正整数")
        if int(round(sb)) < 1: raise ValueError("invalid_drawing_geometry: spans_transverse 至少为 1")
        if sb > 5: pending.append("横向跨数超过示意上限(5)已截断")
        sb_known = True
    spans_l = max(2, min(8, int(round(sl))))
    spans_b = max(1, min(5, int(round(sb))))
    x0, y0 = 160.0, 150.0
    cell = min(110.0, 620.0 / spans_l)
    for i in range(spans_l + 1):
        for j in range(spans_b + 1):
            x, y = x0 + i * cell, y0 + j * cell * 0.55
            c.circle(x, y, 4.5, stroke="#111", fill="#fff")
            if i < spans_l:
                c.line(x, y, x + cell, y, stroke="#111", sw=1.3)
            if j < spans_b:
                c.line(x, y, x, y + cell * 0.55, stroke="#111", sw=1.3)
    # 墙体线（外侧）
    c.line(x0 - 40, y0 - 30, x0 + spans_l * cell + 40, y0 - 30, stroke="#111", sw=3.0)
    c.text(x0 - 40, y0 - 38, "建筑结构/已完成楼板边线（示意）", size=11)
    c.dim_h(x0, x0 + cell, y0 + spans_b * cell * 0.55 + 36, f"纵距 la={'待核' if g['la'] is None else _fmt(la) + 'm'}")
    c.dim_v(x0 - 36, y0, y0 + cell * 0.55, f"横距 lb={'待核' if g['lb'] is None else _fmt(lb) + 'm'}")
    # 连墙件
    for i in range(0, spans_l + 1, 2):
        x, y = x0 + i * cell, y0
        c.line(x, y, x, y - 30, stroke="#b00020", sw=2.0)
        c.circle(x, y - 30, 3.0, stroke="#b00020", fill="#b00020")
    c.text(x0, y0 + spans_b * cell * 0.55 + 70, "红点：连墙件布置（间距/刚性连接按专项方案待核）", size=10, fill="#b00020")
    c.text(x0, y0 + spans_b * cell * 0.55 + 90, f"网格 {spans_l if sl_known else '待核'}×{spans_b if sb_known else '待核'} 跨示意；实际平面尺寸须由项目图纸给定。", size=10)
    _schematic_note(c, pending)


def _draw_scaffold_section(c: _Canvas, spec: dict, params: dict, results: dict):
    g = _scaffold_geometry(params)
    pending = []
    lb = g["lb"] if g["lb"] is not None else 1.0
    height = g["height"] if g["height"] is not None else 18.0
    step = g["step"] if g["step"] is not None else 1.8
    if g["lb"] is None:
        pending.append("立杆横距 transverse_spacing_m")
    if g["height"] is None:
        pending.append("架高 height_m")
    if g["step"] is None:
        pending.append("步距 step_m")
    x_wall = 220.0
    x_in, x_out = 420.0, 620.0
    ybot, ytop = 560.0, 160.0
    c.line(x_wall, 110, x_wall, ybot + 30, stroke="#111", sw=4.0)
    c.text(x_wall - 10, 100, "建筑结构", size=11, anchor="end")
    for x in (x_in, x_out):
        c.line(x, ytop, x, ybot, stroke="#111", sw=2.0)
    raw_n = int(round(height / step)) if step > 0 else 4
    if raw_n > 12:
        pending.append("步数超过示意上限(12)已截断")
    n = max(1, min(12, raw_n))
    for j in range(n + 1):
        y = ybot - j * ((ybot - ytop) / n)
        c.line(x_in, y, x_out, y, stroke="#111", sw=1.2)
    # 连墙件连接
    for j in (1, max(1, n // 2), n):
        if j <= n:
            y = ybot - j * ((ybot - ytop) / n)
            c.line(x_in, y, x_wall, y, stroke="#111", sw=2.0)
            c.circle(x_in, y, 3.5, stroke="#111", fill="#fff")
    # 剪刀撑斜线
    c.line(x_in, ybot, x_out, ytop, stroke="#555", sw=1.1, dash="6,4")
    c.dim_h(x_in, x_out, ybot + 30, f"横距 lb={'待核' if g['lb'] is None else _fmt(lb) + 'm'}")
    c.dim_v(680, ytop, ybot, f"H={'待核' if g['height'] is None else _fmt(height) + 'm'}")
    c.text(x_wall - 20, ybot - 12, "连墙件（刚性/柔性按高度待核）", size=10, anchor="end")
    _schematic_note(c, pending)


def _draw_tie_node(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    # 墙
    c.rect(120, 110, 110, 360, stroke="#111", fill="#f2f2f2")
    c.text(175, 100, "建筑结构墙/梁", size=11, anchor="middle")
    # 立杆与水平杆
    c.line(430, 130, 430, 470, stroke="#111", sw=3.0)
    c.line(300, 250, 520, 250, stroke="#111", sw=2.4)
    c.text(440, 120, "脚手架立杆", size=11)
    c.text(525, 245, "水平杆", size=11)
    # 连墙杆
    c.line(230, 250, 430, 250, stroke="#111", sw=2.6)
    c.circle(260, 250, 8, stroke="#111", fill="#fff", sw=1.5)
    c.circle(410, 250, 8, stroke="#111", fill="#fff", sw=1.5)
    c.text(335, 225, "连墙杆（水平设置）", size=11, anchor="middle")
    c.text(335, 285, "扣件/预埋连接（按专项方案）", size=10, anchor="middle")
    c.dim_h(230, 430, 320, "连墙件长度 L")
    c.text(60, 520, "校核：Nl=Nlw+N0；强度/稳定 0.85f；扣件抗滑 8.0kN（JGJ 130 5.2.12–5.2.15）。", size=11)
    c.text(60, 542, "构造：水平间距≤3 跨、竖向≤3 步、悬臂≤2 步；24m 以上双排架应采用刚性连墙件（GB 55023 4.4.6 / JGJ 130 6.4.6）。", size=10, max_width=880)
    checks = results.get("_checks") or []
    tie_chk = next((ch for ch in checks if isinstance(ch, dict) and "连墙件" in str(ch.get("name", ""))), None)
    if tie_chk is not None:
        c.text(60, 564, f"计算书同值：{tie_chk.get('name')} = {_fmt(tie_chk.get('actual'))} / 限值 {_fmt(tie_chk.get('limit'))} {tie_chk.get('unit','')}（与计算书 checks 同一值）", size=9.5, max_width=880)
    _schematic_note(c, pending)


def _draw_base_node(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    c.rect(140, 410, 520, 80, stroke="#111", fill="#eeeeee")
    c.text(400, 500, "混凝土垫层/楼板（厚度、强度待核）", size=11, anchor="middle")
    c.rect(360, 350, 120, 60, stroke="#111", fill="#ffffff")
    c.text(420, 385, "底座/可调底座", size=10, anchor="middle")
    c.line(420, 350, 420, 180, stroke="#111", sw=4.0)
    c.text(432, 210, "立杆", size=11)
    c.rect(290, 405, 260, 8, stroke="#111", fill="#cccccc")
    c.text(420, 430, "垫板（底座底面面积 A_g，按实给定）", size=10, anchor="middle")
    c.dim_h(360, 480, 330, "底座宽 b", size=10)
    c.text(60, 550, "校核：pk=Nk/Ag≤fa（JGJ 130 5.5.1 / JGJ/T 231 5.2.1 / JGJ 166 5.4.1）；16 号槽钢/木垫板等构造须按方案。", size=10, max_width=880)
    c.text(60, 572, "可调托撑/底座伸出长度：42mm 管≤200mm，≥48.3mm 管≤500mm；插入长度≥150mm（GB 55023 4.4.15）。", size=10, max_width=880)
    _schematic_note(c, pending)


def _draw_climbing_elevation(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    geom = params.get("geometry") if isinstance(params.get("geometry"), dict) else {}
    hg = _get_float(geom, "building_height_m", default=None)
    hp = _get_float(params, "height_m", default=None)
    if hg is not None and hp is not None and abs(hg - hp) > 1e-12:
        raise ValueError("invalid_drawing_geometry: building_height_m 与 height_m 冲突")
    height = hg if hg is not None else hp
    if height is not None and height <= 0:
        raise ValueError("invalid_drawing_geometry: 建筑高度/架体高度必须为正数")
    span = _req_pos(_get_float(params, "span_m", default=None), "span_m")
    raw_cond = params.get("working_condition", "use")
    if not isinstance(raw_cond, str):
        raise ValueError("invalid_drawing_geometry: working_condition 必须为字符串")
    cond = raw_cond.strip()
    if cond not in ("use", "lift", "fall", "stop"):
        pending.append(f"未知工况 {raw_cond!r}（不得默认 γ2）")
    if height is None:
        pending.append("建筑高度/架体高度")
    if span is None:
        pending.append("机位跨度 span_m")
    # 建筑立面
    c.rect(560, 120, 300, 430, stroke="#111", fill="#f7f7f7")
    c.text(710, 110, "建筑结构", size=11, anchor="middle")
    # 楼层线
    floors_raw = int((height if height is not None else 24) / 3)
    floors = max(3, min(12, floors_raw))
    if height is not None and floors_raw > 12:
        pending.append("楼层数超过示意上限(12)已截断")
    for i in range(floors + 1):
        y = 540 - i * (420 / floors)
        c.line(560, y, 860, y, stroke="#777", sw=0.8)
    # 架体
    x_l, x_r = 300.0, 450.0
    ybot, ytop = 520.0, 170.0
    c.rect(x_l, ytop, x_r - x_l, ybot - ytop, stroke="#111", fill="none", sw=2.0)
    for y in (ytop, (ytop + ybot) / 2, ybot):
        c.line(x_l, y, x_r, y, stroke="#111", sw=1.4)
    c.line(x_l, ybot, x_r, ytop, stroke="#555", sw=1.0, dash="5,4")
    c.line(x_r, ybot, x_l, ytop, stroke="#555", sw=1.0, dash="5,4")
    c.text(x_l - 10, ytop - 12, "竖向主框架 + 水平支承桁架", size=10, anchor="start")
    # 附墙支座
    for i in range(2, floors + 1, 2):
        y = 540 - i * (420 / floors)
        if ytop + 20 <= y <= ybot - 20:
            c.line(x_r, y, 560, y, stroke="#111", sw=2.4)
            c.rect(470, y - 7, 32, 14, stroke="#b00020", fill="#fff", sw=1.4)
        else:
            pending.append("附墙支座标高越出示意范围（已夹紧显示，不按等距推断）")
            y2 = max(ytop + 20, min(ybot - 20, y))
            c.line(x_r, y2, 560, y2, stroke="#111", sw=2.4)
            c.rect(470, y2 - 7, 32, 14, stroke="#b00020", fill="#fff", sw=1.4)
    c.text(478, 540, "附墙支座（每层设置，承担全机位荷载×2）", size=10, fill="#b00020", max_width=360)
    # 导轨/提升/防坠
    c.line(x_r + 20, ytop + 10, x_r + 20, ybot - 10, stroke="#111", sw=2.0, dash="8,4")
    c.text(x_r + 28, ytop + 26, "导轨", size=10)
    c.rect(498, 300, 28, 34, stroke="#111", fill="#fff", sw=1.4)
    c.text(535, 322, "提升设备", size=10)
    c.rect(498, 360, 28, 24, stroke="#b00020", fill="#fff", sw=1.4)
    c.text(535, 378, "防坠装置", size=10, fill="#b00020")
    c.dim_v(250, ytop, ybot, f"架体高度≈{'待核' if height is None else _fmt(height) + 'm'}（示意）", anchor="end")
    c.dim_h(x_l, x_r, ybot + 28, f"机位跨距={'待核' if span is None else _fmt(span) + 'm'}")
    cond_cn = {"use": "使用工况", "lift": "提升工况", "fall": "坠落工况", "stop": "停机工况"}.get(cond, f"未识别工况({cond})")
    gamma2_txt = "1.3" if cond in ("use", "stop") else ("2.0" if cond in ("lift", "fall") else "待核")
    c.text(60, 560, f"当前工况：{cond_cn}（γ2={gamma2_txt}；附墙支座冲击系数 2.0）", size=11, weight="bold")
    def _lbl(name):
        v = _get_float(params, name, default=None)
        return "待核" if v is None else _fmt(v) + "kN"
    c.text(60, 582, f"单机位荷载 {_lbl('single_station_load_kN')} / 额定 {_lbl('rated_capacity_kN')}；防坠冲击 {_lbl('impact_load_kN')} / 额定 {_lbl('fall_arrest_rated_kN')}", size=10, max_width=880)
    if not params.get("manufacturer_data_verified"):
        pending.append("制造商额定值/型式检验/构造资料")
    _schematic_note(c, pending, y=58)


def _draw_climbing_plan(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    span = _req_pos(_get_float(params, "span_m", default=None), "span_m")
    if span is None:
        pending.append("机位跨度 span_m")
    geom = params.get("geometry") if isinstance(params.get("geometry"), dict) else {}
    raw_n = _get_float(geom, "station_count", default=None)
    if raw_n is None:
        pending.append("机位数量 station_count")
        n = 5
    else:
        if raw_n <= 0 or abs(raw_n - round(raw_n)) > 1e-9:
            raise ValueError("invalid_drawing_geometry: station_count 必须为正整数")
        n_i = int(round(raw_n))
        if n_i < 2:
            raise ValueError("invalid_drawing_geometry: station_count 至少为 2")
        if n_i > 10:
            pending.append("机位数量超过示意上限(10)已截断")
        n = max(2, min(10, n_i))
    c.line(120, 130, 880, 130, stroke="#111", sw=4.0)
    c.text(120, 120, "建筑结构边线", size=11)
    for i in range(n):
        x = 180 + i * (600 / max(1, n - 1))
        c.line(x, 130, x, 230, stroke="#111", sw=2.0)
        c.circle(x, 230, 10, stroke="#111", fill="#fff")
        c.circle(x, 230, 3, stroke="#111", fill="#111")
        c.text(x, 255, f"机位{i+1}", size=10, anchor="middle")
        if i < n - 1:
            c.line(x, 230, x + 600 / max(1, n - 1), 230, stroke="#111", sw=1.4)
    c.dim_h(180, 180 + 600 / max(1, n - 1), 300, f"机位跨距≈{'待核' if span is None else _fmt(span) + 'm'}（示意）")
    c.text(120, 350, "机位/提升设备/防坠装置/附墙支座位置须由专项方案与厂家布置图给定；本图为原则示意，不做比例量取。", size=10, max_width=760)
    _schematic_note(c, pending)


def _draw_climbing_bracket(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    c.rect(120, 110, 130, 400, stroke="#111", fill="#f2f2f2")
    c.text(185, 100, "建筑结构墙（墙厚 b 待核）", size=11, anchor="middle")
    # 穿墙螺栓
    c.line(120, 240, 470, 240, stroke="#111", sw=2.8)
    c.circle(140, 240, 8, stroke="#111", fill="#fff")
    c.circle(420, 240, 8, stroke="#111", fill="#fff")
    c.text(280, 225, "穿墙螺栓（Nt/Nv 拉剪复合）", size=10, anchor="middle")
    c.rect(430, 200, 80, 80, stroke="#111", fill="#fff", sw=1.8)
    c.text(470, 190, "附墙支座", size=10, anchor="middle")
    # 竖向导轨 + 支座连接
    c.line(540, 140, 540, 360, stroke="#111", sw=2.8)
    c.line(510, 240, 540, 240, stroke="#111", sw=2.0)
    c.text(550, 152, "导轨（竖向）", size=10)
    c.rect(548, 250, 44, 30, stroke="#b00020", fill="#fff", sw=1.4)
    c.text(600, 270, "防坠装置", size=10, fill="#b00020")
    c.text(60, 540, "校核：附墙支座承担全机位荷载×2；穿墙螺栓拉剪复合 (Nv/Nvb)²+(Nt/Ntb)²≤1（JGJ 202 4.3.5/4.3.6）；", size=10, max_width=880)
    c.text(60, 562, "混凝土局部承压 Nv≤1.35βbβl fc b d，βb=0.39、βl=1.73（JGJ 202 4.3.7）；防坠不得与提升装置设在同一附墙支座上（4.3.9）。", size=10, max_width=880)
    _schematic_note(c, pending)


def _draw_cantilever_beam(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    L = _get_float(params, "cantilever_length_m")
    La = _get_float(params, "anchor_length_m")
    ang = _get_float(params, "rope_angle_deg")
    if L is None: pending.append("悬挑长度 cantilever_length_m")
    if La is None: pending.append("锚固长度 anchor_length_m")
    if ang is None: pending.append("钢丝绳角度 rope_angle_deg")
    if L is not None and L <= 0: raise ValueError("invalid_drawing_geometry: cantilever_length_m 必须为正数")
    if La is not None and La <= 0: raise ValueError("invalid_drawing_geometry: anchor_length_m 必须为正数")
    if ang is not None and not (0 < ang < 90): raise ValueError("invalid_drawing_geometry: rope_angle_deg 须在 (0,90)")
    L_known, La_known, ang_known = L is not None, La is not None, ang is not None
    L_show = L if L_known else 1.5; La_show = La if La_known else 2.0; ang_show = ang if ang_known else 45.0
    x_sup, x_tip = 520.0, 820.0
    x_anchor = 260.0
    y = 320.0
    c.line(x_anchor, y, x_tip, y, stroke="#111", sw=4.0)
    c.polygon([(x_sup, y), (x_sup - 16, y + 26), (x_sup + 16, y + 26)], stroke="#111", fill="#111")
    c.line(x_sup, y - 70, x_tip, y, stroke="#b00020", sw=2.0, dash="6,4")
    c.text((x_sup + x_tip) / 2, y - 42, f"斜拉钢丝绳 θ={'待核' if not ang_known else _fmt(ang_show) + '°'}", size=10, anchor="middle", fill="#b00020")
    c.rect(x_anchor, y - 8, 36, 16, stroke="#111", fill="#ccc")
    c.rect(x_anchor + 80, y - 8, 36, 16, stroke="#111", fill="#ccc")
    c.text((x_anchor + x_sup) / 2, y + 44, "锚固段（U 形拉环/螺栓，≥2 个时×0.85）", size=10, anchor="middle")
    c.dim_h(x_anchor, x_sup, y + 70, f"La={'待核' if not La_known else _fmt(La_show) + 'm'}", size=11)
    c.dim_h(x_sup, x_tip, y + 70, f"L={'待核' if not L_known else _fmt(L_show) + 'm'}", size=11)
    c.text(60, 540, f"型钢 {params.get('section_spec','待核')}；抗弯 M=wL²/2（设计值按荷载组合），锚筋 N=M/La，f=50N/mm²（JGJ 130 5.6.6）；整体稳定与楼板局部受压待核。", size=10, max_width=880)
    _schematic_note(c, pending)


def _draw_suspended_basket(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    L1 = _get_float(params, "front_beam_length_m")
    L2 = _get_float(params, "rear_beam_length_m")
    if L1 is None: pending.append("前梁长度 front_beam_length_m")
    if L2 is None: pending.append("后梁长度 rear_beam_length_m")
    if L1 is not None and L1 <= 0: raise ValueError("invalid_drawing_geometry: front_beam_length_m 必须为正数")
    if L2 is not None and L2 <= 0: raise ValueError("invalid_drawing_geometry: rear_beam_length_m 必须为正数")
    L1_known, L2_known = L1 is not None, L2 is not None
    L1_show = L1 if L1_known else 0.9; L2_show = L2 if L2_known else 1.8
    c.line(180, 190, 760, 190, stroke="#111", sw=4.0)
    c.polygon([(360, 190), (340, 216), (380, 216)], stroke="#111", fill="#111")
    c.polygon([(650, 190), (630, 216), (670, 216)], stroke="#111", fill="#111")
    c.rect(680, 150, 100, 40, stroke="#111", fill="#ddd")
    c.text(730, 140, "配重", size=10, anchor="middle")
    c.line(340, 190, 260, 420, stroke="#111", sw=1.4)
    c.line(260, 420, 360, 420, stroke="#111", sw=3.0)
    c.text(310, 442, "吊篮平台", size=11, anchor="middle")
    c.dim_h(340, 640, 250, f"L1={'待核' if not L1_known else _fmt(L1_show) + 'm'}（前支架至吊点/后支架需区分）", size=10)
    c.dim_h(640, 730, 250, f"L2={'待核' if not L2_known else _fmt(L2_show) + 'm'}", size=10)
    c.text(60, 520, "校核：动力钢丝绳 K=9（JGJ 202 5.2.1）；Q1=(GK+QK)/2、Q2=QWK/2；前支架 ND=QD(1+L1/L2)+GD、后支架 T=2(QD·L1/L2)（配重）/3(...)（拉结）。", size=10, max_width=880)
    c.text(60, 542, "L1/L2 须按厂家悬挂机构图给定；现有计算器抗倾覆近似以 Fk·a 与 Gp·b 比对，正式复核须按 5.2.3/5.2.6/5.2.7 重算（待核）。", size=10, max_width=880)
    _schematic_note(c, pending)


def _draw_unloading_platform(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    L = _get_float(params, "cantilever_length_m")
    La = _get_float(params, "anchor_length_m")
    if L is None: pending.append("悬挑长度 cantilever_length_m")
    if La is None: pending.append("锚固长度 anchor_length_m")
    if L is not None and L <= 0: raise ValueError("invalid_drawing_geometry: cantilever_length_m 必须为正数")
    if La is not None and La <= 0: raise ValueError("invalid_drawing_geometry: anchor_length_m 必须为正数")
    L_known, La_known = L is not None, La is not None
    L_show = L if L_known else 1.5; La_show = La if La_known else 2.0
    c.rect(600, 150, 230, 120, stroke="#111", fill="#f4f4f4")
    c.text(715, 140, "卸料平台（面荷载 q）", size=11, anchor="middle")
    c.line(500, 230, 860, 230, stroke="#111", sw=4.0)
    c.line(520, 160, 860, 160, stroke="#b00020", sw=2.0, dash="6,4")
    c.text(530, 182, "斜拉钢丝绳", size=10, fill="#b00020")
    c.line(320, 230, 500, 230, stroke="#111", sw=3.0)
    c.rect(300, 220, 40, 20, stroke="#111", fill="#ccc")
    c.rect(400, 220, 40, 20, stroke="#111", fill="#ccc")
    c.dim_h(320, 500, 285, f"La={'待核' if not La_known else _fmt(La_show) + 'm'}")
    c.dim_h(500, 800, 285, f"L={'待核' if not L_known else _fmt(L_show) + 'm'}")
    c.text(60, 540, "校核：主/次梁抗弯、腹板抗剪、挠度；钢丝绳 K≥8；吊环/锚固端抗拔（legacy 公式待按 JGJ 80/GB 50017 复核）；主梁线荷载按半宽为筛查假设。", size=10, max_width=880)
    _schematic_note(c, pending)


def _draw_pit_section(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    layers = _layers_from(params)
    H = _get_float(params, "excavation_depth_m")
    if H is None:
        H = _get_float(params, "slope_height_m")
    if H is None:
        H = _get_float(params, "wall_height_m")
    D = _get_float(params, "embed_depth_m", default=0.0)
    if H is not None and H <= 0:
        raise ValueError("invalid_drawing_geometry: excavation_depth_m/slope_height_m/wall_height_m 必须为正数")
    if D < 0:
        raise ValueError("invalid_drawing_geometry: embed_depth_m 不得为负")
    wd = _get_float(params, "water_depth_m")
    if wd is None:
        wd = _get_float(params, "groundwater_depth_m")
    if wd is not None and wd < 0:
        raise ValueError("invalid_drawing_geometry: water_depth_m/groundwater_depth_m 不得为负")
    h_known = H is not None
    if H is None:
        pending.append("开挖深度")
        H = 6.0
    layers_known = bool(layers)
    if not layers:
        pending.append("地层分层")
        layers = [{"thickness_m": H + D + 2.0, "gamma": 18.0, "synthetic": True}]
    total = sum(l["thickness_m"] for l in layers)
    if total < H + D:
        layers.append({"thickness_m": H + D + 1.0 - total, "gamma": 18.0, "synthetic": True})
        total = sum(l["thickness_m"] for l in layers)
    # 坐标：地表 y=120，坑底 y=120+H*scale；比例示意（按总深缩放）
    scale = min(50.0, 380.0 / (H + D + 0.5))
    y_surf = 120.0
    y_pit = y_surf + H * scale
    y_wall_bot = y_pit + D * scale
    x_left, x_wall, x_pit_r, x_right = 120.0, 330.0, 720.0, 900.0
    # 地层条带
    y = y_surf
    for i, lay in enumerate(layers):
        h_px = lay["thickness_m"] * scale
        if y + h_px > 590:
            h_px = max(0.0, 590 - y)
        if h_px <= 0:
            break
        fill = "#f7f7f7" if i % 2 == 0 else "#ededed"
        c.rect(x_left, y, x_right - x_left, h_px, stroke="#999", fill=fill, sw=0.8)
        if h_px > 16:
            if lay.get("synthetic"):
                c.text(x_left + 8, y + 15, "地层分层待核（无输入层表，仅示意）", size=9)
            else:
                c.text(x_left + 8, y + 15, f"第{i+1}层 γ={_fmt(lay['gamma'])}kN/m³ h={_fmt(lay['thickness_m'])}m", size=9)
        y += h_px
    # 地表与坑
    c.line(x_left - 20, y_surf, x_right + 20, y_surf, stroke="#111", sw=2.0)
    c.polygon([(x_wall, y_surf), (x_wall, y_pit), (x_pit_r, y_pit), (x_pit_r, y_surf)], stroke="#111", fill="#ffffff", sw=1.0, dash="4,3")
    c.line(x_wall, y_surf, x_wall, y_wall_bot, stroke="#111", sw=4.0)
    c.line(x_wall + 12, y_surf, x_wall + 12, y_wall_bot, stroke="#111", sw=2.0)
    c.text(x_wall - 8, y_wall_bot + 16, "围护桩/墙（示意）", size=10, anchor="end")
    c.dim_v(80, y_surf, y_pit, f"H={_fmt(H) + 'm' if h_known else '待核'}")
    if D > 0:
        c.dim_v(105, y_pit, y_wall_bot, f"D={_fmt(D)}m")
    # 坑底与开挖面
    c.line(x_wall + 4, y_pit, x_pit_r, y_pit, stroke="#111", sw=2.0)
    c.text(x_pit_r - 10, y_pit - 8, "坑底/开挖面", size=10, anchor="end")
    # 水位
    if wd is not None and 0 <= wd <= total:
        yw = y_surf + wd * scale
        c.line(x_left, yw, x_right, yw, stroke="#0277bd", sw=1.8, dash="7,4")
        c.text(x_left + 8, yw - 6, f"地下水位埋深 {_fmt(wd)}m", size=10, fill="#0277bd")
    elif wd is not None:
        pending.append("地下水位超出层表深度")
    else:
        pending.append("地下水位 water_depth_m/groundwater_depth_m")
    # 支撑/锚索
    levels = params.get("support_levels_m")
    if isinstance(levels, list) and levels:
        for i, lv in enumerate(levels):
            if _finite(lv) is not None and 0 < float(lv) < H:
                ys = y_surf + float(lv) * scale
                c.line(x_wall, ys, x_pit_r - 40, ys, stroke="#111", sw=2.4)
                c.text(x_pit_r - 44, ys - 6, f"支撑/围檩 L{ i+1}={_fmt(lv)}m", size=10, anchor="end")
            else:
                pending.append(f"支撑层标高[{i}]非法/越界")
    else:
        pending.append("支撑层标高/道数")
    an_len = _get_float(params, "free_length_m")
    an_bond = _get_float(params, "bonded_length_m")
    an_inc = _get_float(params, "inclination_deg")
    an_inc_known = an_inc is not None
    if an_inc is None:
        an_inc = 15.0
    elif not (0 <= an_inc <= 90):
        raise ValueError("invalid_drawing_geometry: inclination_deg 须在 [0,90]")
    if an_len is not None and an_len <= 0:
        raise ValueError("invalid_drawing_geometry: free_length_m 必须为正数")
    if an_bond is not None and an_bond <= 0:
        raise ValueError("invalid_drawing_geometry: bonded_length_m 必须为正数")
    if (an_len is None) != (an_bond is None):
        pending.append("锚索自由段/锚固段仅给出一项")
    if an_len is not None and an_bond is not None:
        x0a = x_wall + 14
        y0a = y_pit - 0.6 * scale
        theta = math.radians(an_inc)
        dx = min(240.0, (an_len + an_bond) * scale * math.cos(theta))
        dy = min(max(0.0, y0a - 130.0), (an_len + an_bond) * scale * math.sin(theta))
        c.line(x0a, y0a, x0a + dx, y0a - dy, stroke="#111", sw=1.6)
        frac = an_len / (an_len + an_bond)
        c.line(x0a + dx * frac, y0a - dy * frac, x0a + dx, y0a - dy, stroke="#b00020", sw=2.6)
        an_text = f"锚索 L={_fmt(an_len)}+{_fmt(an_bond)}m θ={_fmt(an_inc) + '°' if an_inc_known else '待核'}"
        _place_text(c, [
            (x0a + dx + 8, y0a - dy + 34, "start"),
            (x0a + dx + 8, y0a - dy + 52, "start"),
            (x_pit_r - 10, y_surf + 16, "end"),
            (x_wall + 20, y0a - 12, "start"),
            (x_wall + 20, y_pit - 16, "start"),
        ], an_text, size=9)
    # 超载
    q = _get_float(params, "surcharge_kPa")
    if q:
        c.line(x_left, y_surf - 10, x_wall - 10, y_surf - 10, stroke="#111", sw=1.2)
        for xx in range(int(x_left), int(x_wall) - 10, 24):
            c.line(xx, y_surf - 10, xx, y_surf, stroke="#111", sw=0.8)
        c.text(x_left, y_surf - 18, f"q={_fmt(q)}kPa", size=10)
    # 工况
    stage = params.get("stage") or params.get("case_name") or params.get("stage_name")
    if stage:
        c.text(x_right - 10, 100, f"工况：{stage}", size=11, anchor="end")
    else:
        pending.append("控制工况名称")
    # 结果摘要
    summary_pairs = []
    for k, v in results.items():
        if str(k).startswith("_") or k in ("review_notes", "pending_items", "blocked_reasons"):
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        fv = _finite(v)
        if fv is not None:
            summary_pairs.append(f"{k}={_fmt(fv,3)}")
        if len(summary_pairs) >= 3:
            break
    c.text(60, 552, f"筛查结果：{' / '.join(summary_pairs) if summary_pairs else '无数值摘要（见计算书）'}", size=10, max_width=880)
    _schematic_note(c, pending)


def _draw_pit_plan(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    L = _get_float(params, "pit_length_m")
    W = _get_float(params, "pit_width_m")
    if L is None: pending.append("基坑长度")
    if W is None: pending.append("基坑宽度")
    if L is not None and L <= 0: raise ValueError("invalid_drawing_geometry: pit_length_m 必须为正数")
    if W is not None and W <= 0: raise ValueError("invalid_drawing_geometry: pit_width_m 必须为正数")
    x0, y0, x1, y1 = 220.0, 150.0, 760.0, 480.0
    c.rect(x0, y0, x1 - x0, y1 - y0, stroke="#111", fill="#fafafa", sw=2.0)
    # 围护线 + 支撑/锚杆点
    c.rect(x0 - 10, y0 - 10, x1 - x0 + 20, y1 - y0 + 20, stroke="#555", fill="none", sw=1.2, dash="5,3")
    for i in range(1, 4):
        yy = y0 + i * (y1 - y0) / 4
        c.line(x0, yy, x1, yy, stroke="#111", sw=1.4, dash="8,4")
    for i in range(1, 5):
        xx = x0 + i * (x1 - x0) / 5
        c.circle(xx, y0 - 10, 3.0, stroke="#111", fill="#111")
    c.dim_h(x0, x1, y1 + 28, f"基坑长度 L={'待核' if L is None else _fmt(L) + 'm'}")
    c.dim_v(x0 - 30, y0, y1, f"宽度 W={'待核' if W is None else _fmt(W) + 'm'}")
    c.text(220, 520, "虚线：内支撑/围檩或锚索投影；圆点：围护桩/墙位置（示意，数量与间距按专项方案）。", size=10, max_width=760)
    _schematic_note(c, pending)


def _draw_pit_pressure(c: _Canvas, spec: dict, params: dict, results: dict):
    pending = []
    layers = _layers_from(params)
    trace = results.get("layer_trace") if isinstance(results.get("layer_trace"), list) else []
    if not layers and not trace:
        pending.append("地层/侧压力分层结果")
    y0, y1 = 120.0, 520.0
    x_axis = 260.0
    c.line(x_axis, y0, x_axis, y1, stroke="#111", sw=1.6)
    c.line(x_axis, y0, x_axis + 420, y0, stroke="#111", sw=1.0)
    layer_h = sum(l["thickness_m"] for l in layers) if layers else None
    rows = []
    if trace:
        for i, row in enumerate(trace):
            if not isinstance(row, dict):
                pending.append(f"layer_trace[{i}]非法")
                continue
            top = _finite(row.get("top_m")); bot = _finite(row.get("bot_m"))
            pa_top = _finite(row.get("pa_top_trunc_kPa")); pa_bot = _finite(row.get("pa_bot_trunc_kPa"))
            if top is None or bot is None or pa_top is None or pa_bot is None:
                pending.append(f"layer_trace[{i}]缺top/bot/压力或非有限")
                continue
            if top < 0 or bot < top or pa_top < 0 or pa_bot < 0:
                pending.append(f"layer_trace[{i}]边界/压力非法（top<0、bot<top或负压）")
                continue
            rows.append((row, top, bot, pa_top, pa_bot))
    trace_deep = max((r[2] for r in rows), default=0.0)
    total_h = max(layer_h or 0.0, trace_deep)
    if total_h <= 0:
        pending.append("层厚/土压力总深")
        total_h = 6.0
    scale_y = (y1 - y0) / max(total_h, 0.1)
    max_pa = max((max(r[3], r[4]) for r in rows), default=0.0)
    scale_x = min(1.8, 400.0 / max_pa) if max_pa > 0 else 1.8
    if trace:
        for row, top, bot, pa_top, pa_bot in rows:
            ya, yb = y0 + top * scale_y, y0 + bot * scale_y
            x_a, x_b = x_axis + pa_top * scale_x, x_axis + pa_bot * scale_x
            c.polygon([(x_axis, ya), (x_a, ya), (x_b, yb), (x_axis, yb)], stroke="#111", fill="#e8eef7", sw=1.0)
            lv = _finite(row.get("layer"))
            label = f"层{int(lv)}" if lv is not None and abs(lv - round(lv)) < 1e-9 else "层待核"
            c.text(x_axis - 8, (ya + yb) / 2 + 4, label, size=9, anchor="end")
            c.text(min(950.0, x_b + 6), yb + 3, f"{_fmt(pa_bot)}kPa", size=9)
    else:
        pending.append("缺 layer_trace：未绘制土压力数值（禁止用未验证系数补算）")
        y = y0
        for lay in layers:
            h = min(lay["thickness_m"] * scale_y, max(0.0, y1 - y))
            c.rect(x_axis, y, 140, h, stroke="#bbb", fill="none", sw=0.8, dash="3,3")
            y += h
    wd = _get_float(params, "water_depth_m")
    if wd is None:
        wd = _get_float(params, "groundwater_depth_m")
    if wd is not None and wd < 0:
        raise ValueError("invalid_drawing_geometry: water_depth_m 不得为负")
    if wd is not None and wd > total_h:
        pending.append("地下水位超出总深，未绘制水位线")
    elif wd is not None:
        yw = y0 + wd * scale_y
        c.line(x_axis - 20, yw, x_axis + 430, yw, stroke="#0277bd", sw=1.4, dash="6,4")
        c.text(x_axis + 436, yw + 4, f"水位 {_fmt(wd)}m", size=9, fill="#0277bd")
    c.dim_v(120, y0, y0 + min(total_h, (y1 - y0) / scale_y) * scale_y, f"总深 {_fmt(total_h)}m（示意）")
    if trace and rows:
        c.text(x_axis + 20, y1 + 28, f"主动侧压力包络（示意，来自计算结果 layer_trace）；最大截零后压力≈{_fmt(max_pa)}kPa；水位/超载/土层参数见计算书。", size=10, max_width=620)
    else:
        c.text(x_axis + 20, y1 + 28, "无有效压力轨迹（layer_trace）：仅画示意分层框，不输出土压力数值。", size=10, max_width=620, fill="#b00020")
    _schematic_note(c, pending)

def _draw_utilization(c: _Canvas, spec: dict, params: dict, results: dict):
    pending: list[str] = []
    checks_raw = results.get("_checks") or spec.get("_checks") or []
    if not isinstance(checks_raw, (list, tuple)):
        pending.append("checks 非数组，无法绘制利用率")
        checks = []
    else:
        checks = list(checks_raw)
    c.text(60, 102, "本 calc_id 尚无专用工况图；此图仅显示限值利用率，不表达构件几何、节点或施工构造。", size=10, fill="#b00020")
    y = 130.0
    for ch in checks[:16]:
        if not isinstance(ch, dict):
            pending.append("checks 含非对象项")
            c.text(60, y + 10, "（非法校核项）", size=10, fill="#b00020")
            y += 24
            continue
        name = str(ch.get("name", "校核"))[:38]
        util = _finite(ch.get("utilization"))
        passed = ch.get("passed") is True
        inconsistent = util is not None and util > 1.0 + 1e-9 and passed
        if inconsistent:
            pending.append(f"{name}：passed=True 但利用率>1.0（矛盾）")
        c.text(60, y + 10, name, size=10, max_width=250)
        c.rect(320, y, 520, 12, stroke="#999", fill="#f2f2f2", sw=0.6)
        if util is None:
            pending.append(f"{name}：利用率缺失/非有限")
            c.text(850, y + 10, "待核（利用率缺失/非有限）", size=9, fill="#b00020")
        else:
            util_clean = max(0.0, min(util, 2.5))
            bar_w = 520.0 * (util_clean / 2.5)
            ok_visual = passed and not inconsistent
            c.rect(320, y, max(2.0, bar_w), 12, stroke="none", fill="#2e7d32" if ok_visual else "#c62828", sw=0)
            label = ("仅筛查满足" if passed else "超限/待核") if not inconsistent else "矛盾/待核"
            c.text(850, y + 10, f"{_fmt(util, 3)} {label}", size=9, fill="#111" if ok_visual else "#b00020")
        y += 24
    if not checks:
        c.text(60, 150, "无 checks 数据。", size=11)
    if len(checks) > 16:
        pending.append(f"仅显示前 16 项，省略 {len(checks) - 16} 项")
        c.text(60, y + 8, f"仅显示前 16 项；其余 {len(checks) - 16} 项见计算书 checks", size=10, fill="#b00020")
    _schematic_note(c, pending)

def _build_canvas(dtype: str, spec: dict, params: dict, results: dict) -> _Canvas:
    c = _Canvas(1000, 700)
    c.text(50, 34, spec.get("title", dtype), size=17, weight="bold", max_width=760)
    st = _effective_status(spec)
    header = "未验证/阻断 · 非施工图 · 待核" if st in (STATUS_BLOCKED, STATUS_INVALID) else _status_label(st)
    c.text(950, 34, header, size=12, anchor="end", fill="#b00020", weight="bold")
    if dtype == "scaffold_fastener_elevation":
        _draw_scaffold_elevation(c, spec, params, results, "fastener")
    elif dtype == "scaffold_fastener_plan":
        _draw_scaffold_plan(c, spec, params, results)
    elif dtype == "scaffold_fastener_section":
        _draw_scaffold_section(c, spec, params, results)
    elif dtype == "scaffold_tie_node":
        _draw_tie_node(c, spec, params, results)
    elif dtype == "scaffold_base_node":
        _draw_base_node(c, spec, params, results)
    elif dtype == "scaffold_disklock_elevation":
        _draw_scaffold_elevation(c, spec, params, results, "disklock")
    elif dtype == "scaffold_bowl_elevation":
        _draw_scaffold_elevation(c, spec, params, results, "bowl")
    elif dtype == "scaffold_portal_elevation":
        _draw_scaffold_elevation(c, spec, params, results, "portal")
    elif dtype == "climbing_scaffold_elevation":
        _draw_climbing_elevation(c, spec, params, results)
    elif dtype == "climbing_plan":
        _draw_climbing_plan(c, spec, params, results)
    elif dtype == "climbing_bracket":
        _draw_climbing_bracket(c, spec, params, results)
    elif dtype == "cantilever_beam":
        _draw_cantilever_beam(c, spec, params, results)
    elif dtype == "suspended_basket":
        _draw_suspended_basket(c, spec, params, results)
    elif dtype == "unloading_platform":
        _draw_unloading_platform(c, spec, params, results)
    elif dtype == "pit_section":
        _draw_pit_section(c, spec, params, results)
    elif dtype == "pit_plan":
        _draw_pit_plan(c, spec, params, results)
    elif dtype == "pit_pressure":
        _draw_pit_pressure(c, spec, params, results)
    else:
        _draw_utilization(c, spec, params, results)
    return c


def _nested_equal_draw(v, av) -> bool:
    if isinstance(v, bool) or isinstance(av, bool):
        return type(v) is type(av) and v == av
    if isinstance(v, (int, float)) and isinstance(av, (int, float)):
        try:
            fv, fav = float(v), float(av)
        except (OverflowError, ValueError):
            return False
        return math.isfinite(fv) and math.isfinite(fav) and abs(fv - fav) <= 1e-6 * max(1.0, abs(fv), abs(fav))
    if isinstance(v, dict) and isinstance(av, dict):
        return set(v) == set(av) and all(_nested_equal_draw(v[k], av[k]) for k in v)
    if isinstance(v, (list, tuple)) and isinstance(av, (list, tuple)):
        return len(v) == len(av) and all(_nested_equal_draw(x, y) for x, y in zip(v, av))
    return type(v) is type(av) and v == av


def _result_to_dict(result) -> dict:
    if isinstance(result, dict):
        try:
            return copy.deepcopy(result)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"result 无法复制: {type(exc).__name__}") from exc
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        try:
            out = to_dict()
        except Exception as exc:  # noqa: BLE001 - result 转换失败必须显式阻断
            raise ValueError(f"result.to_dict 失败: {type(exc).__name__}: {exc}") from exc
        if not isinstance(out, dict):
            raise ValueError("result.to_dict 必须返回对象")
        return out
    raise ValueError("result 必须为对象或提供可调用 to_dict()")


def build_drawing_spec(calc_id: str, params: dict, drawing_type: str | None = None,
                       *, drawing_no: str | None = None, drawing_version: str = "A",
                       date: str = DEFAULT_DATE, result=None, geometry: dict | None = None) -> dict:
    """运行/接收同一计算并生成可重现 drawing spec（深拷贝、同源状态、严格几何）。"""
    if not isinstance(params, dict):
        raise ValueError("params 必须为 dict")
    if geometry is not None and not isinstance(geometry, dict):
        raise ValueError("geometry 必须为 dict 或 None")
    _validate_geometry_dims(geometry)
    if result is None:
        from .registry import run_calculation
        result = run_calculation(calc_id, copy.deepcopy(params))
    rdict = _result_to_dict(result)
    if rdict.get("calc_id") != calc_id:
        raise ValueError(f"result.calc_id={rdict.get('calc_id')!r} 与 calc_id={calc_id!r} 不一致（禁止错绑图数）")
    if not _nested_equal_draw(rdict.get("params"), params):
        raise ValueError("result.params 与 params 不一致（禁止图数错绑）")
    st = canonical_status(rdict)
    if st["status"] == STATUS_INVALID:
        raise ValueError("invalid_drawing_result: " + ";".join(st["invalid_reasons"]))
    rdict.pop("_checks", None)
    dtype = drawing_type or _AUTO_TYPE.get(calc_id, "utilization_chart")
    if dtype not in DRAWING_TYPES:
        raise ValueError(f"未知 drawing_type: {dtype}")
    allowed = DRAWING_TYPES[dtype].get("calc_ids") or []
    if allowed and calc_id not in allowed:
        raise ValueError(f"drawing_type {dtype} 不适用于 {calc_id}（适用 {allowed}）")
    params_copy = copy.deepcopy(params)
    geometry_copy = copy.deepcopy(geometry or {})
    result_hash = _canonical_hash(rdict)
    input_hash = _canonical_hash({"calc_id": calc_id, "params": params_copy, "geometry": geometry_copy})
    spec = {
        "format": DRAWING_FORMAT,
        "format_version": DRAWING_FORMAT_VERSION,
        "drawing_no": drawing_no or _drawing_no(calc_id, dtype),
        "drawing_version": str(drawing_version or "A"),
        "drawing_type": dtype,
        "title": DRAWING_TYPES[dtype]["title"],
        "calc_id": calc_id,
        "params": params_copy,
        "geometry": geometry_copy,
        "calc_result_hash": result_hash,
        "input_hash": input_hash,
        "units": "m / mm（按图面标注）",
        "is_schematic": True,
        "construction_drawing": False,
        "professional_review_required": True,
        "date": date,
        "viewBox": [0, 0, 1000, 700],
        "_result_passed": st["status"] == STATUS_SCREENING_PASS,
        "_delivery_blocked": st["status"] in (STATUS_BLOCKED, STATUS_INVALID),
        "_output_status": st["status"],
    }
    return spec

def render_drawing_svg(spec: dict, result=None) -> str:
    """按 spec 渲染 SVG；若给 result，校验 calc_result_hash/calc_id/params/状态一致。
    仅在 SVG 生成且 XML 解析成功后，将校正后的 spec 写回原对象（失败不改调用方输入）。"""
    if not isinstance(spec, dict):
        raise ValueError("spec 必须为 dict")
    original_spec = spec
    work = copy.deepcopy(spec)
    if (work.get("construction_drawing") is not False or work.get("professional_review_required") is not True
            or work.get("is_schematic") is not True):
        raise ValueError("invalid_drawing_flags: 图纸必须保留示意及专业复核标志")
    geometry = work.get("geometry")
    if geometry is not None and not isinstance(geometry, dict):
        raise ValueError("spec.geometry 必须为对象或 None")
    _validate_geometry_dims(geometry)
    calc_id = work.get("calc_id")
    params0 = work.get("params")
    if not isinstance(params0, dict):
        raise ValueError("spec.params 必须为对象")
    input_hash = work.get("input_hash")
    if not isinstance(input_hash, str) or not input_hash:
        raise ValueError("spec.input_hash 缺失")
    expected_input_hash = _canonical_hash({"calc_id": calc_id, "params": params0, "geometry": geometry or {}})
    if input_hash != expected_input_hash:
        raise ValueError("spec.input_hash 与 params/geometry 不一致（输入被篡改）")
    if result is not None:
        rdict = _result_to_dict(result)
        if rdict.get("calc_id") != work.get("calc_id"):
            raise ValueError("result.calc_id 与 spec.calc_id 不一致（禁止图数错绑）")
        st = canonical_status(rdict)
        if st["status"] == STATUS_INVALID:
            raise ValueError("invalid_drawing_result: " + ";".join(st["invalid_reasons"]))
        rdict.pop("_checks", None)
        if not _nested_equal_draw(work.get("params"), rdict.get("params")):
            raise ValueError("spec.params 与 result.params 不一致（禁止图数错绑）")
        h = _canonical_hash(rdict)
        if h != work.get("calc_result_hash"):
            raise ValueError("result 与 drawing spec 的 calc_result_hash 不一致（禁止图数不一致）")
        results = rdict.get("results") or {}
        checks = rdict.get("checks") or []
        work["_result_passed"] = st["status"] == STATUS_SCREENING_PASS
        work["_output_status"] = st["status"]
        work["_delivery_blocked"] = st["status"] in (STATUS_BLOCKED, STATUS_INVALID)
        results = {**results, "_checks": checks}
    else:
        results = {}
        work["calc_result_hash"] = ""
        work["_output_status"] = "unverified"
        work["_delivery_blocked"] = True
        work["_result_passed"] = False
    draw_params = {**(work.get("geometry") or {}), **work["params"]}
    dtype = work.get("drawing_type")
    if dtype not in DRAWING_TYPES:
        raise ValueError(f"未知 drawing_type: {dtype}")
    allowed = DRAWING_TYPES[dtype].get("calc_ids") or []
    if allowed and work.get("calc_id") not in allowed:
        raise ValueError(f"drawing_type {dtype} 不适用于 {work.get('calc_id')}（适用 {allowed}）")
    c = _build_canvas(dtype, work, draw_params, results)
    _title_block(c, work)
    issues = list(c.check_layout()) + list(c.issues)
    work["layout_issues"] = issues
    desc = f"{work.get('drawing_no','')} v{work.get('drawing_version','A')} | {work.get('calc_id','')} | {work.get('calc_result_hash','')[:16]} | 示意非施工图"
    svg = c.to_svg(desc)
    ET.fromstring(svg)
    # 成功后才回写调用方 spec（含校正后的 params/status/layout_issues）
    original_spec.clear()
    original_spec.update(work)
    return svg

def _find_browser() -> str | None:
    env = os.environ.get("TB_CHROME_PATH") or os.environ.get("CHROME_PATH")
    if env and Path(env).exists():
        return env
    cands = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for p in cands:
        if Path(p).exists():
            return p
    for name in ("chrome", "msedge", "chromium", "google-chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def render_svg_to_png(svg_path: str | Path, png_path: str | Path, *, width: int = 1000, height: int = 700, scale: float = 2.0) -> Path:
    """使用本机 Chrome/Edge headless 将 SVG 渲染为 PNG（不联网、不开可见窗口；原子替换）。"""
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(float(scale)) or float(scale) <= 0:
        raise ValueError("invalid_png_scale: scale 必须为有限正数")
    if isinstance(width, bool) or not isinstance(width, (int, float)) or not math.isfinite(float(width)) or float(width) <= 0:
        raise ValueError("invalid_png_size: width 必须为有限正数")
    if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(float(height)) or float(height) <= 0:
        raise ValueError("invalid_png_size: height 必须为有限正数")
    try:
        wf, hf = float(width) * float(scale), float(height) * float(scale)
    except (OverflowError, ValueError) as exc:
        raise ValueError("invalid_png_size: 像素尺寸溢出") from exc
    if not (math.isfinite(wf) and math.isfinite(hf)) or wf < 1 or hf < 1 or wf > 50000 or hf > 50000:
        raise ValueError(f"invalid_png_size: 缩放后像素尺寸非法 {wf}x{hf}")
    w, h = int(wf), int(hf)
    svg_path = Path(svg_path).resolve()
    png_path = Path(png_path).resolve()
    png_path.parent.mkdir(parents=True, exist_ok=True)
    browser = _find_browser()
    if not browser:
        raise RuntimeError("png_renderer_unavailable: 未找到本机 Chrome/Edge，无法渲染 PNG（SVG 已生成）")
    fd_html, html_name = tempfile.mkstemp(prefix="tb_render_", suffix=".html")
    os.close(fd_html)
    html_path = Path(html_name)
    fd_png, tmp_png_name = tempfile.mkstemp(prefix=".tb_render_", suffix=".png", dir=str(png_path.parent))
    os.close(fd_png)
    tmp_png = Path(tmp_png_name)
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<style>html,body{{margin:0;padding:0;background:#fff;width:{w}px;height:{h}px;overflow:hidden}}"
        f"img{{display:block;width:{w}px;height:{h}px}}</style></head><body>"
        f"<img src={quoteattr(svg_path.as_uri())}></body></html>"
    )
    try:
        html_path.write_text(html, encoding="utf-8")
        cmd = [
            browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--allow-file-access-from-files",
            f"--window-size={w},{h}",
            f"--screenshot={str(tmp_png)}",
            html_path.as_uri(),
        ]
        if os.name != "nt":
            cmd.insert(1, "--no-sandbox")
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
        if proc.returncode != 0 or not tmp_png.exists() or tmp_png.stat().st_size == 0:
            raise RuntimeError(f"png_render_failed: {proc.stderr[-300:] or proc.stdout[-300:]}")
        os.replace(tmp_png, png_path)
        tmp_png = None
    finally:
        for tmp in (html_path, tmp_png):
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
    return png_path

def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _commit_files_transaction(staged: list[tuple[Path, Path]]) -> None:
    """替换失败时按逆序恢复。清理失败不回滚，恢复失败时保留唯一备份。"""
    backups: dict[Path, Path] = {}
    committed: list[Path] = []
    keep: set[Path] = set()
    try:
        seen: set[Path] = set()
        for target, _ in staged:
            key = target.resolve()
            if key in seen:
                raise ValueError(f"多个输出指向同一路径: {target}")
            seen.add(key)
            if target.is_symlink():
                raise ValueError(f"拒绝替换符号链接: {target}")
            if target.exists():
                if not target.is_file():
                    raise ValueError(f"输出目标须为文件: {target}")
                fd, name = tempfile.mkstemp(prefix=f".{target.name}.bak.", suffix=".tmp", dir=target.parent)
                os.close(fd)
                backups[target] = Path(name)
                shutil.copy2(target, backups[target])
        for target, tmp in staged:
            os.replace(tmp, target)
            committed.append(target)
    except Exception as exc:
        recovery = []
        for target in reversed(committed):
            backup = backups.get(target)
            try:
                if backup is None:
                    target.unlink(missing_ok=True)
                else:
                    os.replace(backup, target)
            except OSError as restore_error:
                if backup is not None:
                    keep.add(backup)
                recovery.append(f"{target}: {restore_error} (backup={backup})")
        detail = f"; rollback_failed: {recovery}" if recovery else ""
        raise RuntimeError(f"drawing_atomic_commit_failed: {exc}{detail}") from exc
    finally:
        for path in [*backups.values(), *(tmp for _, tmp in staged)]:
            if path not in keep:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass


def _stage_text(target: Path, text: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{target.name}.stage.", suffix=".tmp", dir=str(target.parent))
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def write_drawing(spec: dict, result, *, svg_path: str | Path | None = None,
                  png_path: str | Path | None = None, spec_path: str | Path | None = None,
                  png_scale: float = 2.0) -> dict:
    try:
        valid_scale = type(png_scale) in (int, float) and math.isfinite(png_scale) and png_scale > 0
    except OverflowError:
        valid_scale = False
    if not valid_scale:
        raise ValueError("invalid_png_scale: png_scale 必须为有限正数")
    if not isinstance(spec, dict):
        raise ValueError("spec 必须为 dict")
    spec_work = copy.deepcopy(spec)
    svg_text = render_drawing_svg(spec_work, result)
    try:
        spec_text = json.dumps(spec_work, ensure_ascii=False, indent=2, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"spec 含非 JSON 可序列化值: {exc}") from exc
    out = {"svg": None, "png": None, "spec": None, "layout_issues": list(spec_work.get("layout_issues", []))}
    staged: list[tuple[Path, Path]] = []
    tmp_svg: Path | None = None
    tmp_png: Path | None = None
    try:
        if spec_path:
            target = Path(spec_path)
            staged.append((target, _stage_text(target, spec_text)))
        if svg_path:
            target = Path(svg_path)
            staged.append((target, _stage_text(target, svg_text)))
        if png_path:
            target = Path(png_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix="tb_render_", suffix=".svg")
            os.close(fd)
            tmp_svg = Path(tmp_name)
            tmp_svg.write_text(svg_text, encoding="utf-8")
            fd_p, stage_png_name = tempfile.mkstemp(prefix=f".{target.name}.stage.", suffix=".png", dir=str(target.parent))
            os.close(fd_p)
            tmp_png = Path(stage_png_name)
            tmp_png.unlink(missing_ok=True)
            render_svg_to_png(tmp_svg, tmp_png, width=1000, height=700, scale=float(png_scale))
            if not tmp_png.exists() or tmp_png.stat().st_size == 0:
                raise RuntimeError("png_render_failed: 输出为空")
            staged.append((target, tmp_png))
        _commit_files_transaction(staged)
        if spec_path:
            out["spec"] = str(Path(spec_path))
        if svg_path:
            out["svg"] = str(Path(svg_path))
        if png_path:
            out["png"] = str(Path(png_path))
        staged = []
        tmp_png = None
    finally:
        if tmp_svg is not None:
            try:
                tmp_svg.unlink(missing_ok=True)
            except OSError:
                pass
        if tmp_png is not None:
            try:
                tmp_png.unlink(missing_ok=True)
            except OSError:
                pass
        for _target, tmp in staged:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return out

__all__ = [
    "DRAWING_TYPES", "DRAWING_FORMAT", "DRAWING_FORMAT_VERSION",
    "build_drawing_spec", "render_drawing_svg", "render_svg_to_png", "write_drawing",
]
