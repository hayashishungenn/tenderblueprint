"""S99 视觉样式 profile v1（纯数据契约）。

profile 是 S99 向下游（S100 Typst、S101 PPTX）交接的唯一无正文
样式参数：只含画布、页边距、颜色、字体名与网格，不含正文、图片、
路径与来源标识。本模块只负责 profile 的校验、归一化与降级规则，
逐页统计归 ``pptx_style``，命令行归 ``scripts/visual_profile.py``。

校验分两级：
- 结构错误（非法颜色、负边距、非 pt 单位、columns<=0 等）抛
  ``ProfileError``，不静默修正；
- 缺项（字段或子键为 None/缺失）按契约降级为默认值并在
  ``degraded`` 清单中标注，绝不猜测来源值。

所有长度单位为 pt；颜色为 ``#RRGGBB``。矩阵与版式替换、调用方
渲染入口不在本模块，契约见 docs/components/visual-profile.md。
"""

from __future__ import annotations

import re
from copy import deepcopy

PROFILE_VERSION = 1

# 契约画布：960×540 pt（16:9）。非该比例的源文件标记不可用，不拉伸。
CONTRACT_CANVAS_PT = (960.0, 540.0)

_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_FONT_PLACEHOLDER_RE = re.compile(r"^\+(mn|mj)-(lt|ea|cs)$", re.IGNORECASE)
_THEMED_COLOR_KEYS = ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink")

# profile=None 时的既有默认路径（31 版式与 5 主题）：与 album.py 常量一致，
# 仅作降级标注之用，不在此处改写渲染入口。
DEFAULT_PROFILE: dict = {
    "version": 1,
    "canvas": {"unit": "pt", "width": 960.0, "height": 540.0},
    "margin": {"top": 34.0, "right": 34.0, "bottom": 34.0, "left": 34.0},
    "colors": {"primary": "#12304A", "text": "#3D4B5A", "background": "#FFFFFF"},
    "fonts": {"title": ["Source Han Sans", "Noto Sans SC", "SimHei"], "body": ["Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"]},
    "grid": {"columns": 12, "gutter": 14.0},
}


class ProfileError(ValueError):
    """profile 结构非法。code 稳定，便于调用方与测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def parse_hex_color(value: object) -> str | None:
    """返回规范 ``#RRGGBB``（大写）；不合法返回 None（调用方决定报错）。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if _COLOR_RE.match(text):
        return text.upper()
    return None


def apply_color_transform(color_hex: str, transforms: list[tuple[str, float]] | None) -> tuple[str, bool]:
    """对 srgbClr 应用 tint/shade/lumMod/lumOff/alpha 等亮度变换后返回纯色值。

    变换仅限可确定的亮度类（tint/shade/lumMod/lumOff/satMod）；alpha
    不改变不透明显示色；未知变换返回原值并标记 applied=False，由调用方
    标注 ``unverified``，禁止对未核色值断言精确等值。
    """
    rgb = parse_hex_color(color_hex)
    if rgb is None:
        raise ProfileError("color_invalid", f"色值不是 #RRGGBB: {color_hex!r}")
    if not transforms:
        return rgb, True
    r = int(rgb[1:3], 16) / 255.0
    g = int(rgb[3:5], 16) / 255.0
    b = int(rgb[5:7], 16) / 255.0
    applied = True
    for name, amount in transforms:
        if name == "tint":
            r += (1.0 - r) * amount
            g += (1.0 - g) * amount
            b += (1.0 - b) * amount
        elif name == "shade":
            r *= amount
            g *= amount
            b *= amount
        elif name in ("lumMod", "lumOff"):
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if lum <= 0:
                continue
            if name == "lumMod":
                scale = amount
            else:
                scale = 1.0 + amount / lum
            r *= scale
            g *= scale
            b *= scale
        elif name == "satMod":
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            r = lum + (r - lum) * amount
            g = lum + (g - lum) * amount
            b = lum + (b - lum) * amount
        elif name == "alpha":
            continue
        else:
            applied = False
    r_i = max(0, min(255, round(r * 255)))
    g_i = max(0, min(255, round(g * 255)))
    b_i = max(0, min(255, round(b * 255)))
    return f"#{r_i:02X}{g_i:02X}{b_i:02X}", applied


def aspect_class(width_pt: float | None, height_pt: float | None) -> str:
    """画布归类：16:9 契约画布（含 ±1pt 容差）/ 其他横版比例 / 未知。

    非 16:9 不得拉伸成 960×540；上层只能据此降级或报错。
    """
    if width_pt is None or height_pt is None or width_pt <= 0 or height_pt <= 0:
        return "unknown"
    if abs(width_pt - 960.0) <= 1.0 and abs(height_pt - 540.0) <= 1.0:
        return "16:9-contract"
    if abs(width_pt / height_pt - 16.0 / 9.0) <= 0.01:
        return "16:9-other-size"
    return "non-16:9"


def _is_missing(value: object) -> bool:
    return value is None or value == ""


def _num(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProfileError("profile_invalid_value", f"{field} 必须为数值 (pt): {value!r}")
    return float(value)


def _font_chain(raw: object, field: str, degraded: list[str]) -> list[str]:
    """字体回退链归一化：主题占位（+mn-lt 等）不得当真实字体名写入。"""
    if raw is None:
        degraded.append(f"fonts.{field}.missing->default")
        return list(DEFAULT_PROFILE["fonts"][field])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raise ProfileError("fonts_invalid", f"fonts.{field} 必须为字符串或数组: {raw!r}")
    out: list[str] = []
    for item in raw:
        name = str(item).strip()
        if not name:
            continue
        if _FONT_PLACEHOLDER_RE.match(name):
            degraded.append(f"fonts.{field}.theme_placeholder_stripped")
            continue
        if name not in out:
            out.append(name)
    if not out:
        degraded.append(f"fonts.{field}.all_missing->default")
        return list(DEFAULT_PROFILE["fonts"][field])
    return out


def _margin(raw: object, degraded: list[str]) -> dict:
    if raw is None:
        degraded.append("margin.missing->default")
        return dict(DEFAULT_PROFILE["margin"])
    if not isinstance(raw, dict):
        raise ProfileError("margin_invalid", f"margin 必须为对象: {raw!r}")
    out: dict = {}
    for side in ("top", "right", "bottom", "left"):
        value = raw.get(side)
        if _is_missing(value):
            degraded.append(f"margin.{side}.missing->default")
            out[side] = float(DEFAULT_PROFILE["margin"][side])
            continue
        num = _num(value, f"margin.{side}")
        if num < 0:
            raise ProfileError("margin_negative", f"margin.{side} 不得为负: {num}")
        out[side] = num
    return out


def _grid(raw: object, degraded: list[str]) -> dict:
    if raw is None:
        degraded.append("grid.missing->default")
        return dict(DEFAULT_PROFILE["grid"])
    if not isinstance(raw, dict):
        raise ProfileError("grid_invalid", f"grid 必须为对象: {raw!r}")
    columns = raw.get("columns")
    gutter = raw.get("gutter")
    if _is_missing(columns):
        degraded.append("grid.columns.missing->default")
        columns_v = int(DEFAULT_PROFILE["grid"]["columns"])
    else:
        if isinstance(columns, bool) or not isinstance(columns, (int, float)):
            raise ProfileError("grid_columns_invalid", f"grid.columns 必须为整数: {columns!r}")
        if float(columns) != int(float(columns)):
            raise ProfileError("grid_columns_invalid", f"grid.columns 必须为整数: {columns!r}")
        columns_v = int(float(columns))
        if columns_v <= 0:
            raise ProfileError("grid_columns_invalid", f"grid.columns 须为正整数: {columns_v}")
    if _is_missing(gutter):
        degraded.append("grid.gutter.missing->default")
        gutter_v = float(DEFAULT_PROFILE["grid"]["gutter"])
    else:
        gutter_v = _num(gutter, "grid.gutter")
        if gutter_v < 0:
            raise ProfileError("grid_gutter_negative", f"grid.gutter 不得为负: {gutter_v}")
    return {"columns": columns_v, "gutter": gutter_v}


def _colors(raw: object, degraded: list[str]) -> dict:
    if raw is None:
        degraded.append("colors.missing->default")
        return dict(DEFAULT_PROFILE["colors"])
    if not isinstance(raw, dict):
        raise ProfileError("colors_invalid", f"colors 必须为对象: {raw!r}")
    out: dict = {}
    for key in ("primary", "text", "background"):
        value = raw.get(key)
        if _is_missing(value):
            degraded.append(f"colors.{key}.missing->default")
            out[key] = DEFAULT_PROFILE["colors"][key]
            continue
        parsed = parse_hex_color(value)
        if parsed is None:
            raise ProfileError("color_invalid", f"colors.{key} 必须为 #RRGGBB: {value!r}")
        out[key] = parsed
    return out


def normalize_profile(raw: object) -> dict:
    """校验并归一化 profile v1；缺项降级标注，非法值抛 ``ProfileError``。

    返回 dict 在契约字段外附加 ``degraded``（降级路径清单）与
    ``source``（固定 ``synthetic-or-anonymous``，不回填任何来源信息）。
    此处不做非 16:9 拉伸：画布与契约不符时原样保留并由上层处理。
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ProfileError("profile_invalid", f"profile 必须为对象: {type(raw).__name__}")
    degraded: list[str] = []
    version = raw.get("version")
    if version is None:
        degraded.append("version.missing->1")
        version = 1
    if version != 1 or isinstance(version, bool):
        raise ProfileError("profile_version_unsupported", f"仅支持 profile version=1: {version!r}")

    canvas_raw = raw.get("canvas")
    if canvas_raw is None:
        degraded.append("canvas.missing->contract")
        canvas = dict(DEFAULT_PROFILE["canvas"])
    elif not isinstance(canvas_raw, dict):
        raise ProfileError("canvas_invalid", f"canvas 必须为对象: {canvas_raw!r}")
    else:
        unit = str(canvas_raw.get("unit") or "pt").strip().lower()
        if unit != "pt":
            raise ProfileError("canvas_unit_unsupported", f"canvas.unit 仅支持 pt: {canvas_raw.get('unit')!r}")
        width = canvas_raw.get("width")
        height = canvas_raw.get("height")
        if _is_missing(width) or _is_missing(height):
            raise ProfileError("canvas_size_missing", "canvas.width/height 必填（pt）")
        canvas = {"unit": "pt", "width": _num(width, "canvas.width"), "height": _num(height, "canvas.height")}
        if canvas["width"] <= 0 or canvas["height"] <= 0:
            raise ProfileError("canvas_size_invalid", f"canvas.width/height 须为正数 (pt): {canvas['width']}x{canvas['height']}")
        if aspect_class(canvas["width"], canvas["height"]) == "non-16:9":
            degraded.append("canvas.non-16:9-not-stretched")

    fonts_raw = raw.get("fonts")
    if fonts_raw is None:
        degraded.append("fonts.missing->default")
        fonts = deepcopy(DEFAULT_PROFILE["fonts"])
    elif not isinstance(fonts_raw, dict):
        raise ProfileError("fonts_invalid", f"fonts 必须为对象: {fonts_raw!r}")
    else:
        fonts = {
            "title": _font_chain(fonts_raw.get("title"), "title", degraded),
            "body": _font_chain(fonts_raw.get("body"), "body", degraded),
        }

    profile = {
        "version": 1,
        "canvas": canvas,
        "margin": _margin(raw.get("margin"), degraded),
        "colors": _colors(raw.get("colors"), degraded),
        "fonts": fonts,
        "grid": _grid(raw.get("grid"), degraded),
        "degraded": degraded,
        "source": "synthetic-or-anonymous",
    }
    return profile


def validate_profile(raw: object) -> dict:
    """只报不改：返回 ``{ok, errors, degraded}``，非法值不抛异常。

    空 profile（None/无字段）按契约降级，ok=True 且 degraded 非空——
    供调用方在 profile=None（不启用样式）与空对象之间区分时参考。
    """
    errors: list[dict] = []
    try:
        normalized = normalize_profile(raw)
    except ProfileError as exc:
        return {"ok": False, "errors": [{"code": exc.code, "message": str(exc)}], "degraded": []}
    return {"ok": True, "errors": errors, "degraded": list(normalized.get("degraded") or [])}


def is_usable_canvas(width_pt: float | None, height_pt: float | None) -> bool:
    """契约画布容差内（960×540 ±1pt）返回 True；非 16:9 不得拉伸冒充。"""
    return aspect_class(width_pt, height_pt).startswith("16:9")


def make_contract_profile() -> dict:
    """内置合成样例：可直接 JSON 加载，供 S100/S101 联测，无任何来源信息。"""
    return deepcopy({
        "version": 1,
        "canvas": {"unit": "pt", "width": 960.0, "height": 540.0},
        "margin": {"top": 34.0, "right": 34.0, "bottom": 34.0, "left": 34.0},
        "colors": {"primary": "#12304A", "text": "#3D4B5A", "background": "#FFFFFF"},
        "fonts": {
            "title": ["Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"],
            "body": ["Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"],
        },
        "grid": {"columns": 12, "gutter": 14.0},
    })


__all__ = [
    "CONTRACT_CANVAS_PT",
    "DEFAULT_PROFILE",
    "PROFILE_VERSION",
    "ProfileError",
    "apply_color_transform",
    "aspect_class",
    "is_usable_canvas",
    "make_contract_profile",
    "normalize_profile",
    "parse_hex_color",
    "validate_profile",
]
