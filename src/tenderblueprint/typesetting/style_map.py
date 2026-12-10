"""历史 DOCX/PPTX 样式 → Typst 配置候选映射。

只做参数映射，不承诺逐页复刻；缺失值给出显式默认。
"""

from __future__ import annotations


def map_docx_style(style: dict, name: str = "imported") -> dict:
    sections = style.get("sections") or [{}]
    section = sections[0]
    width = section.get("page_width_cm") or 21.0
    height = section.get("page_height_cm") or 29.7
    styles = style.get("styles") or {}
    normal = styles.get("Normal") or {}
    heading = styles.get("Heading 1") or normal
    return {
        "style_profile": name,
        "strict_format": True,
        "bid_mode": "bright",
        "paper": "a4" if min(width, height) <= 21.5 and max(width, height) <= 30 else "a3",
        "landscape": width > height,
        "margin_x_cm": section.get("margin_left_cm") or 2.5,
        "margin_y_cm": section.get("margin_top_cm") or 2.5,
        "font_body": normal.get("font_name") or "SimSun",
        "font_heading": heading.get("font_name") or "SimHei",
        "font_size_pt": normal.get("size_pt") or 10.5,
        "line_spacing": 1.55,
        "first_line_indent_em": 2,
        "notes": "由 DOCX 样式映射；行距/缩进/编号需人工复核",
    }


def map_pptx_style(style: dict, name: str = "imported") -> dict:
    samples = style.get("font_samples") or []
    font_family = "Source Han Sans"
    if samples:
        font_family = str(samples[0].get("font_size", "")).split("|")[0] or font_family
    return {
        "style_profile": name,
        "theme": "engineering",
        "width_cm": style.get("slide_width_cm") or 33.867,
        "height_cm": style.get("slide_height_cm") or 19.05,
        "font_family": font_family,
        "font_size_pt": 10,
        "page_numbering": True,
        "notes": "由 PPTX 页面与字体样本映射；主题色/母版需人工复核",
    }
