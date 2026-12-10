"""历史 DOCX/PPTX 样式 → Typst 配置候选映射。

只做参数映射，不承诺逐页复刻；缺失值给出显式默认。

行距映射规则（不静默误映射）：
- 源样式有倍数行距（MULTIPLE/SINGLE）→ line_spacing_mode=word_multiple
- 源样式有固定行距（EXACTLY）→ line_spacing_mode=exact
- 源样式为 AT_LEAST → 近似映射为 exact，并在 notes 中声明需人工复核
  （Typst leading 为精确行盒，无 at-least 语义）
- 源样式缺失行距 → 不写行距字段（由 document.py 默认 Word 1.25 倍），
  并在 notes 中声明，不得以历史默认 1.55 冒充导入成功。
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
    notes = ["由 DOCX 样式映射；行距/缩进/编号需人工复核"]

    profile: dict = {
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
    }

    rule = str(normal.get("line_spacing_rule") or "").upper()
    multiple = normal.get("line_spacing_multiple")
    exact_pt = normal.get("line_spacing_exact_pt")
    if rule in ("MULTIPLE", "SINGLE") and multiple:
        profile["line_spacing_mode"] = "word_multiple"
        profile["line_spacing_multiple"] = float(multiple)
        notes.append(f"行距按源 DOCX 倍数行距映射为 Word {float(multiple):g} 倍")
    elif rule == "EXACTLY" and exact_pt:
        profile["line_spacing_mode"] = "exact"
        profile["line_spacing_exact_pt"] = float(exact_pt)
        notes.append(f"行距按源 DOCX 固定行距映射为 {float(exact_pt):g}pt")
    elif rule == "AT_LEAST" and exact_pt:
        profile["line_spacing_mode"] = "exact"
        profile["line_spacing_exact_pt"] = float(exact_pt)
        notes.append(
            f"源 DOCX 为最小值行距 {float(exact_pt):g}pt，近似映射为固定行距；"
            "Typst 无 at-least 行距语义，混合字号行高需人工复核"
        )
    elif exact_pt:
        profile["line_spacing_mode"] = "exact"
        profile["line_spacing_exact_pt"] = float(exact_pt)
        notes.append("源样式未给出明确行距规则，按固定行距值映射，需人工复核")
    elif multiple:
        profile["line_spacing_mode"] = "word_multiple"
        profile["line_spacing_multiple"] = float(multiple)
        notes.append("源样式未给出明确行距规则，按倍数值映射，需人工复核")
    else:
        notes.append(
            "源 DOCX 未提取到行距，不写行距字段，将使用默认 Word 1.25 倍行距，需人工复核是否与招标一致"
        )

    indent_pt = normal.get("first_line_indent_pt")
    font_size = float(profile["font_size_pt"])
    if indent_pt:
        profile["first_line_indent_em"] = round(float(indent_pt) / font_size, 2)
        notes.append(f"首行缩进按源 DOCX {float(indent_pt):g}pt 换算为 {profile['first_line_indent_em']:g}em")
    else:
        profile["first_line_indent_em"] = 2
        notes.append("源 DOCX 未提取到首行缩进，默认 2em，需人工复核")

    profile["notes"] = "；".join(notes)
    return profile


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
