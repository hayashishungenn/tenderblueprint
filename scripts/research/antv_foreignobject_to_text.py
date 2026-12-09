#!/usr/bin/env python3
"""将 AntV Infographic SSR SVG 的 foreignObject 文本转为原生 <text>。

目的：Typst 不支持 SVG foreignObject，直接嵌入会丢失标题与数据标签。
本脚本仅用于 Phase 0 兼容性验证，不代表可用于全部 AntV 模板。
限制：按字符宽度估算换行与对齐，复杂 flex 布局、富文本、图标字体会丢失；
必须在最终 PDF 渲染后逐图复核。
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SVG = "http://www.w3.org/2000/svg"
XHTML = "http://www.w3.org/1999/xhtml"
ET.register_namespace("", SVG)
ET.register_namespace("xhtml", XHTML)

STYLE_RE = re.compile(r"([\w-]+)\s*:\s*([^;]+)")


def parse_style(value: str) -> dict[str, str]:
    return {m.group(1).strip(): m.group(2).strip() for m in STYLE_RE.finditer(value or "")}


def char_width(ch: str, size: float) -> float:
    if ch == " ":
        return size * 0.32
    if ch in "，。；：！？、（）《》“”‘’【】—…·":
        return size
    if ord(ch) > 0x2E7F:  # 中日韩及全角
        return size
    if ch in "il.,'|!;:":
        return size * 0.3
    if ch in "mwMW@#%&":
        return size * 0.78
    return size * 0.56


def wrap(text: str, width: float, size: float) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines() or [""]:
        current = ""
        current_w = 0.0
        tokens = re.findall(r"[A-Za-z0-9_./:+-]+|\s+|.", raw)
        for token in tokens:
            token_w = sum(char_width(c, size) for c in token)
            if current and current_w + token_w > width:
                lines.append(current.rstrip())
                current, current_w = "", 0.0
                if token.isspace():
                    continue
            current += token
            current_w += token_w
        lines.append(current.rstrip())
    return lines or [""]


def convert(svg_text: str, font_family: str) -> tuple[str, list[str]]:
    root = ET.fromstring(svg_text)
    warnings: list[str] = []
    for parent in root.iter():
        for child in list(parent):
            if child.tag != f"{{{SVG}}}foreignObject":
                continue
            span = child.find(f".//{{{XHTML}}}span")
            if span is None:
                warnings.append("foreignObject 无 span，已删除")
                parent.remove(child)
                continue
            text = "".join(span.itertext()).strip()
            if not text:
                parent.remove(child)
                continue
            style = parse_style(span.get("style", ""))
            size = float(re.sub(r"[^0-9.]", "", style.get("font-size", "14px")) or 14)
            color = style.get("color", "#262626")
            weight = style.get("font-weight", "normal")
            line_height = size * 1.4
            try:
                lh = float(style.get("line-height", "1.4"))
                if not style.get("line-height", "").endswith("px"):
                    line_height = size * lh
            except ValueError:
                pass

            x = float(child.get("x", "0") or 0)
            y = float(child.get("y", "0") or 0)
            width = float(child.get("width", "0") or 0) or max(
                sum(char_width(c, size) for c in text), size
            )
            height = float(child.get("height", "0") or 0) or line_height

            lines = wrap(text, width, size)
            align = style.get("text-align", "center")
            if align == "left":
                anchor, sx = "start", x
            elif align == "right":
                anchor, sx = "end", x + width
            else:
                anchor, sx = "middle", x + width / 2

            vertical = "middle"
            first_y = y + height / 2 - (len(lines) - 1) * line_height / 2
            if "align-items:flex-start" in span.get("style", ""):
                vertical = "hanging"
                first_y = y + size * 0.85
            elif "align-items:flex-end" in span.get("style", ""):
                vertical = "baseline"
                first_y = y + height - (len(lines) - 1) * line_height - size * 0.2

            text_el = ET.Element(
                f"{{{SVG}}}text",
                {
                    "x": f"{sx:g}",
                    "y": f"{first_y:g}",
                    "fill": color,
                    "font-size": f"{size:g}",
                    "font-weight": weight,
                    "font-family": font_family,
                    "text-anchor": anchor,
                    "dominant-baseline": vertical,
                },
            )
            for index, line in enumerate(lines):
                tspan = ET.SubElement(
                    text_el,
                    f"{{{SVG}}}tspan",
                    {"x": f"{sx:g}", "y": f"{first_y + index * line_height:g}"},
                )
                tspan.text = line
            index = list(parent).index(child)
            parent.remove(child)
            parent.insert(index, text_el)
    # 删除远程字体 stylesheet（ElementTree 解析时已丢弃 PI，这里兜底清理）
    result = ET.tostring(root, encoding="unicode", xml_declaration=True)
    result = re.sub(r"<\?xml-stylesheet[^>]*\?>\s*", "", result)
    return result, warnings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--font", default="SimSun, Source Han Sans")
    args = parser.parse_args()
    text = Path(args.input).read_text(encoding="utf-8")
    result, warnings = convert(text, args.font)
    Path(args.output).write_text(result, encoding="utf-8", newline="\n")
    print(f"converted {args.input} -> {args.output}; warnings={warnings}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
