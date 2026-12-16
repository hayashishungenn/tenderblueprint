"""本地安全 SVG → 独立光栅图片（S101 与 S102 协调口径）。

问题：S102 同源计划的资产引用为 ``.svg``，python-pptx/PIL 无法直接把
SVG 嵌入 PPTX（``add_picture`` 抛 UnidentifiedImageError）。S102 此前靠
预生成 PNG 副本绕过；本模块让适配器直接接受本地 SVG 引用。

口径（与复核/C56 确认）：
- 只处理本地相对资产引用；SVG 文本内出现外部引用（``http:``、``file:``、
  ``href``/``xlink:href``、``@import``、``<image``/``<use``/``<foreignObject``、
  ``url(...)`` 外链）时显式拒绝，不解析、不下载、不生成外链。
- 只支持受限绘图子集：``<svg width/height>``、``<rect>``（fill/x/y/width/height）、
  ``<text>``（x/y/fill/font-size，纯文本）。其余元素（circle/line/path 等）忽略
  并计数到报告，不猜测、不静默当完整渲染；调用方须在报告中核对 ``ignored``。
- 输出为内存 PNG 字节（独立图片部件嵌入 PPTX），不写回源文件、不改源资产。
- 无外部依赖：进程内用 PIL（python-pptx 的传递依赖已含 Pillow）绘制，
  不调用 ImageMagick/Inkscape 等可选外部工具（避免本机环境差异与子进程风险）。

坐标：SVG 原单位 ×4 超采样后以 ImageDraw 绘制（rect 按 SVG 坐标×4，
text 以左上 (x,y) 定位，字号×4），再以 PNG 编码返回字节。
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET

from .pptx_native import PptxNativeError

__all__ = ["VisualSvgError", "svg_to_png_bytes", "is_svg_path"]


class VisualSvgError(PptxNativeError):
    """安全 SVG 解析/拒绝。code 稳定。"""


_EXTERNAL_PATTERNS = [
    re.compile(r"https?:", re.I),
    re.compile(r"file:", re.I),
    re.compile(r"\bhref\s*=", re.I),
    re.compile(r"xlink:href", re.I),
    re.compile(r"@import", re.I),
    re.compile(r"<\s*(image|use|foreignObject|script|iframe)\b", re.I),
    re.compile(r"url\s*\(", re.I),
]

_SUPER_SAMPLE = 4
_MAX_SVG_BYTES = 2 * 1024 * 1024
_MAX_DIMENSION = 4096  # SVG 原始宽高上限（超限拒绝，避免内存放大）


def is_svg_path(ref: str) -> bool:
    return str(ref or "").lower().endswith(".svg")


def _check_external(text: str, ref_label: str) -> None:
    # SVG 标准命名空间声明不是外部链接，检查前剥离（xmlns="http://www.w3.org/2000/svg" 等）
    stripped = re.sub(r'xmlns(?::[A-Za-z0-9_-]+)?\s*=\s*"[^"]*"', "", text)
    stripped = re.sub(r"xmlns(?::[A-Za-z0-9_-]+)?\s*=\s*'[^']*'", "", stripped)
    for pattern in _EXTERNAL_PATTERNS:
        m = pattern.search(stripped)
        if m:
            raise VisualSvgError(
                "svg_external_ref",
                f"SVG {ref_label!r} 含外部引用片段 {m.group(0)!r}，拒绝解析（不允许外部链接）",
                {"asset": ref_label, "pattern": m.group(0)},
            )


def svg_to_png_bytes(svg_bytes: bytes, *, ref_label: str = "svg") -> tuple[bytes, dict]:
    """受限 SVG → PNG 字节。返回 (png_bytes, info)。

    info: {width, height（原始 SVG 单位）, ignored（被忽略的元素标签计数）,
           elements（绘制元素数）}
    外部引用/超限/非法 XML 显式报错，不产出半成品。
    """
    if not svg_bytes:
        raise VisualSvgError("svg_invalid", f"SVG {ref_label!r} 为空", {"asset": ref_label})
    if len(svg_bytes) > _MAX_SVG_BYTES:
        raise VisualSvgError("svg_too_large", f"SVG {ref_label!r} 超过 {_MAX_SVG_BYTES} 字节上限", {"asset": ref_label})
    try:
        text = svg_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VisualSvgError("svg_invalid", f"SVG {ref_label!r} 非 UTF-8 文本: {exc}", {"asset": ref_label}) from exc
    _check_external(text, ref_label)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise VisualSvgError("svg_invalid", f"SVG {ref_label!r} XML 解析失败: {exc}", {"asset": ref_label}) from exc
    tag = root.tag.split("}")[-1]
    if tag != "svg":
        raise VisualSvgError("svg_invalid", f"SVG {ref_label!r} 根元素须为 svg，实际 {tag!r}", {"asset": ref_label})

    def _num(el, attr, default):
        v = el.get(attr)
        if v is None:
            return float(default)
        try:
            return float(str(v).replace("px", "").strip())
        except ValueError:
            return float(default)

    width = _num(root, "width", 100)
    height = _num(root, "height", 60)
    if width <= 0 or height <= 0 or width > _MAX_DIMENSION or height > _MAX_DIMENSION:
        raise VisualSvgError("svg_invalid", f"SVG {ref_label!r} 尺寸非法 {width}x{height}", {"asset": ref_label})

    from PIL import Image, ImageDraw, ImageFont

    scale = _SUPER_SAMPLE
    canvas_w = max(1, int(width * scale))
    canvas_h = max(1, int(height * scale))
    image = Image.new("RGB", (canvas_w, canvas_h), "white")
    draw = ImageDraw.Draw(image)
    ignored: dict[str, int] = {}
    drawn = 0

    def _fill(el) -> str:
        return (el.get("fill") or "black").strip() or "black"

    for el in root.iter():
        local = el.tag.split("}")[-1]
        if local == "svg":
            continue
        if local == "rect":
            x = int(_num(el, "x", 0) * scale)
            y = int(_num(el, "y", 0) * scale)
            rw = int(_num(el, "width", 0) * scale)
            rh = int(_num(el, "height", 0) * scale)
            if rw > 0 and rh > 0:
                draw.rectangle([x, y, x + rw - 1, y + rh - 1], fill=_fill(el))
                drawn += 1
            continue
        if local == "text":
            x = int(_num(el, "x", 0) * scale)
            y = int(_num(el, "y", 0) * scale)
            fs = max(8, int(_num(el, "font-size", 12) * scale))
            try:
                font = ImageFont.truetype("arial.ttf", fs)
            except Exception:
                font = ImageFont.load_default()
            label = "".join(el.itertext()).strip()
            # SVG text 坐标为基线左端；PIL 以左上定位，向下校正约 0.8em 以免裁切
            draw.text((x, max(0, y - int(fs * 0.8))), label, fill=_fill(el), font=font)
            drawn += 1
            continue
        # 其余元素（circle/line/path/g/defs 等）计入 ignored，不猜测渲染
        ignored[local] = ignored.get(local, 0) + 1

    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue(), {
        "width": width,
        "height": height,
        "super_sample": scale,
        "ignored": ignored,
        "elements_drawn": drawn,
    }
