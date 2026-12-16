"""样式 profile v1 解析与降级规则（S99/S101 共享契约的 S101 侧实现）。

本模块只负责 profile 入参的规范化与校验：缺失字段按默认降级并显式列出
``degraded`` 路径，非法值显式报错。``write_visual_pptx`` 调用本模块，
``typesetting.album`` 的 ``profile=None`` 兼容由 S100 补齐（本模块不改
S100 独占文件）。profile 文件只读 JSON，不触发任何外部引用。

字段（与四支补充契约一致）：
- version=1
- canvas{unit:pt,width,height}（pt）
- margin{top,right,bottom,left}（pt）
- colors{primary,text,background}（#RRGGBB）
- fonts{title,body}（字体名数组，回退链）
- grid{columns,gutter}（列数与留白 pt）
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .pptx_native import PptxNativeError

__all__ = ["VisualProfileError", "DEFAULT_PROFILE", "resolve_profile"]


class VisualProfileError(PptxNativeError):
    """profile 解析/校验失败。code 稳定。"""


DEFAULT_PROFILE: dict = {
    "version": 1,
    "canvas": {"unit": "pt", "width": 960, "height": 540},
    "margin": {"top": 34, "right": 34, "bottom": 34, "left": 34},
    "colors": {"primary": "#12304A", "text": "#3D4B5A", "background": "#FFFFFF"},
    "fonts": {
        "title": ["Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"],
        "body": ["Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"],
    },
    "grid": {"columns": 12, "gutter": 12},
}

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_MIN_CONTENT_WIDTH_PT = 240.0


def _is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def resolve_profile(profile) -> tuple[dict, list[str]]:
    """规范化 profile（None/dict/JSON 路径）→ (生效配置, degraded 字段路径)。

    缺失字段填默认并记录到 degraded；非法值抛 VisualProfileError。
    生效配置含派生键 ``_content_width_pt``/``_content_height_pt``。
    """
    degraded: list[str] = []

    if profile is None:
        raw: dict = {}
    elif isinstance(profile, dict):
        raw = profile
    elif isinstance(profile, (str, Path)):
        path = Path(profile)
        if not path.exists():
            raise VisualProfileError("profile_file_missing", f"profile 文件不存在: {path}", {"path": str(path)})
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise VisualProfileError("profile_file_missing", f"profile 文件不可读: {path}: {exc}", {"path": str(path)}) from exc
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise VisualProfileError("profile_invalid_json", f"profile JSON 解析失败: {exc}", {"path": str(path)}) from exc
    else:
        raise VisualProfileError("profile_invalid", f"profile 必须为 dict、路径或 None，收到 {type(profile).__name__}")

    if not isinstance(raw, dict):
        raise VisualProfileError("profile_invalid", "profile 必须是 JSON 对象")

    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_PROFILE.items()}
    # fonts 深拷贝（避免改动默认）
    out["fonts"] = {k: list(v) for k, v in DEFAULT_PROFILE["fonts"].items()}

    if "version" not in raw:
        degraded.append("version")
    else:
        v = raw["version"]
        if v != 1:
            raise VisualProfileError("profile_invalid", f"profile version 必须为 1，收到 {v!r}")
        out["version"] = 1

    if "canvas" not in raw:
        degraded.append("canvas")
    else:
        canvas = raw["canvas"]
        if not isinstance(canvas, dict):
            raise VisualProfileError("profile_invalid", "profile.canvas 必须为对象")
        c = dict(out["canvas"])
        for field in ("unit", "width", "height"):
            mark = f"canvas.{field}"
            if field not in canvas:
                degraded.append(mark)
                continue
            val = canvas[field]
            if field == "unit":
                if val != "pt":
                    raise VisualProfileError("profile_invalid", f"profile.canvas.unit 必须为 'pt'，收到 {val!r}")
                c[field] = val
            else:
                if not _is_number(val):
                    raise VisualProfileError("profile_invalid", f"profile.canvas.{field} 必须为数值，收到 {val!r}")
                if float(val) <= 0:
                    raise VisualProfileError("profile_invalid", f"profile.canvas.{field} 必须为正数，收到 {val!r}")
                c[field] = val
        out["canvas"] = c

    if "margin" not in raw:
        degraded.append("margin")
    else:
        margin = raw["margin"]
        if not isinstance(margin, dict):
            raise VisualProfileError("profile_invalid", "profile.margin 必须为对象")
        m = dict(out["margin"])
        for field in ("top", "right", "bottom", "left"):
            mark = f"margin.{field}"
            if field not in margin:
                degraded.append(mark)
                continue
            val = margin[field]
            if not _is_number(val):
                raise VisualProfileError("profile_invalid", f"profile.margin.{field} 必须为数值，收到 {val!r}")
            if float(val) < 0:
                raise VisualProfileError("profile_invalid", f"profile.margin.{field} 不得为负数，收到 {val!r}")
            m[field] = val
        out["margin"] = m

    if "colors" not in raw:
        degraded.append("colors")
    else:
        colors = raw["colors"]
        if not isinstance(colors, dict):
            raise VisualProfileError("profile_invalid", "profile.colors 必须为对象")
        col = dict(out["colors"])
        for field in ("primary", "text", "background"):
            mark = f"colors.{field}"
            if field not in colors:
                degraded.append(mark)
                continue
            val = colors[field]
            if not isinstance(val, str) or not _HEX_RE.match(val):
                raise VisualProfileError("profile_invalid", f"profile.colors.{field} 必须为 #RRGGBB 色值，收到 {val!r}")
            col[field] = val.upper()
        out["colors"] = col

    if "fonts" not in raw:
        degraded.append("fonts")
    else:
        fonts = raw["fonts"]
        if not isinstance(fonts, dict):
            raise VisualProfileError("profile_invalid", "profile.fonts 必须为对象")
        f = dict(out["fonts"])
        for field in ("title", "body"):
            mark = f"fonts.{field}"
            if field not in fonts:
                degraded.append(mark)
                continue
            val = fonts[field]
            if not isinstance(val, (list, tuple)) or not val or not all(isinstance(x, str) and x.strip() for x in val):
                raise VisualProfileError("profile_invalid", f"profile.fonts.{field} 必须为非空字体名数组")
            f[field] = [str(x) for x in val]
        out["fonts"] = f

    if "grid" not in raw:
        degraded.append("grid")
    else:
        grid = raw["grid"]
        if not isinstance(grid, dict):
            raise VisualProfileError("profile_invalid", "profile.grid 必须为对象")
        g = dict(out["grid"])
        for field in ("columns", "gutter"):
            mark = f"grid.{field}"
            if field not in grid:
                degraded.append(mark)
                continue
            val = grid[field]
            if not _is_number(val):
                raise VisualProfileError("profile_invalid", f"profile.grid.{field} 必须为数值，收到 {val!r}")
            if field == "columns" and float(val) < 1:
                raise VisualProfileError("profile_invalid", f"profile.grid.columns 必须 >= 1，收到 {val!r}")
            if field == "gutter" and float(val) < 0:
                raise VisualProfileError("profile_invalid", f"profile.grid.gutter 不得为负数，收到 {val!r}")
            g[field] = val
        out["grid"] = g

    canvas_w = float(out["canvas"]["width"])
    canvas_h = float(out["canvas"]["height"])
    margin_w = float(out["margin"]["left"]) + float(out["margin"]["right"])
    margin_h = float(out["margin"]["top"]) + float(out["margin"]["bottom"])
    if margin_w >= canvas_w:
        raise VisualProfileError("profile_invalid", f"profile.margin 左右和 {margin_w} >= 画布宽 {canvas_w}")
    if margin_h >= canvas_h:
        raise VisualProfileError("profile_invalid", f"profile.margin 上下和 {margin_h} >= 画布高 {canvas_h}")
    gutter_total = float(out["grid"]["gutter"]) * (int(float(out["grid"]["columns"])) - 1)
    if gutter_total + margin_w >= canvas_w:
        raise VisualProfileError("profile_invalid", f"profile.grid 留白合计 {gutter_total} 与 margin 冲突（画布宽 {canvas_w}）")
    content_w = canvas_w - margin_w
    content_h = canvas_h - margin_h
    # S101 16:9 硬约束：profile 画布比例须为 16:9，否则在写盘前显式拒绝（不静默保留非 16:9）
    if canvas_h <= 0 or abs(canvas_w / canvas_h - 16 / 9) >= 0.02:
        raise VisualProfileError(
            "profile_invalid",
            f"profile.canvas 须为 16:9（960x540 基准），收到 {canvas_w:g}x{canvas_h:g}pt（宽高比 {canvas_w / canvas_h if canvas_h else 0:.4f}）",
        )
    if content_w < _MIN_CONTENT_WIDTH_PT or content_h < _MIN_CONTENT_WIDTH_PT * 0.5:
        raise VisualProfileError("profile_invalid", f"profile 内容区过小（宽 {content_w:g}pt 高 {content_h:g}pt）")

    out["_content_width_pt"] = content_w
    out["_content_height_pt"] = content_h
    return out, degraded
