"""DOCX 页面与样式提取（样式复刻的输入，不调用 Word 转 PDF）。

仅提取可见样式参数；复杂样式继承、分节和未映射效果显式记录为限制。
"""

from __future__ import annotations

from pathlib import Path


def extract_docx_style(path: Path) -> dict:
    try:
        import docx
        from docx.shared import Emu
    except ImportError as exc:  # pragma: no cover
        return {"status": "parser_missing", "error": str(exc)}

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        return {"status": "unparseable", "error": str(exc)}

    sections = []
    for section in document.sections:
        sections.append(
            {
                "page_width_cm": round(Emu(section.page_width).cm, 2) if section.page_width else None,
                "page_height_cm": round(Emu(section.page_height).cm, 2) if section.page_height else None,
                "margin_top_cm": round(Emu(section.top_margin).cm, 2) if section.top_margin else None,
                "margin_bottom_cm": round(Emu(section.bottom_margin).cm, 2) if section.bottom_margin else None,
                "margin_left_cm": round(Emu(section.left_margin).cm, 2) if section.left_margin else None,
                "margin_right_cm": round(Emu(section.right_margin).cm, 2) if section.right_margin else None,
            }
        )

    styles = {}
    for name in ("Normal", "Heading 1", "Heading 2", "Heading 3"):
        try:
            style = document.styles[name]
        except KeyError:
            continue
        font = style.font
        para_fmt = style.paragraph_format
        rule = getattr(para_fmt, "line_spacing_rule", None)
        rule_name = getattr(rule, "name", None) if rule is not None else None
        raw_spacing = para_fmt.line_spacing
        spacing_multiple = None
        spacing_exact_pt = None
        if raw_spacing is not None:
            # python-docx：MULTIPLE/SINGLE 时为 float 倍数；EXACTLY/AT_LEAST 时为 Length
            if isinstance(raw_spacing, (int, float)):
                spacing_multiple = float(raw_spacing)
            else:
                try:
                    from docx.shared import Pt as _Pt  # noqa: F401

                    spacing_exact_pt = round(float(raw_spacing.pt), 2)
                except Exception:
                    spacing_exact_pt = None
        styles[name] = {
            "font_name": font.name,
            "size_pt": font.size.pt if font.size else None,
            "bold": font.bold,
            "italic": font.italic,
            "color": str(font.color.rgb) if font.color and font.color.rgb else None,
            "line_spacing_rule": rule_name,
            "line_spacing_multiple": spacing_multiple,
            "line_spacing_exact_pt": spacing_exact_pt,
            "first_line_indent_pt": (
                round(float(para_fmt.first_line_indent.pt), 2)
                if para_fmt.first_line_indent else None
            ),
            "space_before_pt": (
                round(float(para_fmt.space_before.pt), 2)
                if para_fmt.space_before else None
            ),
            "space_after_pt": (
                round(float(para_fmt.space_after.pt), 2)
                if para_fmt.space_after else None
            ),
        }

    return {
        "status": "parsed",
        "sections": sections,
        "styles": styles,
        "paragraphs": len(document.paragraphs),
        "tables": len(document.tables),
        "limitations": [
            "未解析复杂样式继承、分节差异、页眉页脚与编号定义",
            "样式参数需人工映射到 Typst，不承诺逐页复刻",
        ],
    }
