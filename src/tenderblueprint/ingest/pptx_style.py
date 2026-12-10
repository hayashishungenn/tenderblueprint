"""PPTX 页面与样式提取（样式复刻输入，不生成 PPTX）。"""

from __future__ import annotations

from pathlib import Path


def extract_pptx_style(path: Path) -> dict:
    try:
        from pptx import Presentation
        from pptx.util import Emu
    except ImportError as exc:  # pragma: no cover
        return {"status": "parser_missing", "error": str(exc)}
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        return {"status": "unparseable", "error": str(exc)}

    fonts = {}
    image_count = 0
    shape_count = 0
    for slide in prs.slides:
        for shape in slide.shapes:
            shape_count += 1
            if shape.shape_type == 13:  # PICTURE
                image_count += 1
            if not getattr(shape, "has_text_frame", False):
                continue
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    name = run.font.name
                    size = run.font.size.pt if run.font.size else None
                    if name or size:
                        key = f"{name or 'inherit'}|{size or 'inherit'}"
                        fonts[key] = fonts.get(key, 0) + 1

    layouts = []
    try:
        for layout in prs.slide_layouts:
            layouts.append(layout.name)
    except Exception:
        layouts = []

    return {
        "status": "parsed",
        "slide_width_cm": round(Emu(prs.slide_width).cm, 2) if prs.slide_width else None,
        "slide_height_cm": round(Emu(prs.slide_height).cm, 2) if prs.slide_height else None,
        "slides": len(prs.slides),
        "layouts": layouts,
        "shapes": shape_count,
        "images": image_count,
        "font_samples": [
            {"font_size": key, "runs": count}
            for key, count in sorted(fonts.items(), key=lambda item: -item[1])[:20]
        ],
        "limitations": [
            "未解析完整主题色、母版继承、SmartArt、动画与复杂图形",
            "仅提取可见文字 run 的字体/字号样本",
        ],
    }
