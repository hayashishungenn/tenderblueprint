"""PPTX 原生可编辑输出（python-pptx，Phase 11）。

直接复用 python-pptx（MIT，上游 2024-08 后停更，本仓 pin 版本见 pyproject）。
显式限制：不写动画/转场（python-pptx 本身不支持，本切片不做 XML  hack 伪造）。

许可证: python-pptx 为 MIT（见 docs/adr/0049-native-editable-formats.md）。
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["PptxNativeError", "write_pptx", "inspect_pptx"]

# 16:9 尺寸（英寸 -> EMU 由 python-pptx 换算；读回时用 Emu.cm 报告）
SLIDE_WIDTH_IN = 13.333
SLIDE_HEIGHT_IN = 7.5


class PptxNativeError(ValueError):
    """PPTX 原生输出输入无效/模板不可用/后端缺失。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _require_backend():
    try:
        import pptx  # noqa: F401
    except ImportError as exc:
        raise PptxNativeError(
            "backend_missing", f"python-pptx 未安装，无法生成 PPTX: {exc}"
        ) from exc
    return pptx


def _validate_slides(slides) -> list[dict]:
    if not isinstance(slides, (list, tuple)) or not slides:
        raise PptxNativeError("invalid_slides", "slides 必须为非空列表")
    out = []
    for index, slide in enumerate(slides):
        if not isinstance(slide, dict):
            raise PptxNativeError("invalid_slides", f"slides[{index}] 必须为对象")
        title = slide.get("title")
        subtitle = slide.get("subtitle")
        body = slide.get("body")
        table = slide.get("table")
        image_path = slide.get("image_path")
        if title is not None and not isinstance(title, str):
            raise PptxNativeError("invalid_slide", f"slides[{index}] title 必须为字符串")
        if subtitle is not None and not isinstance(subtitle, str):
            raise PptxNativeError("invalid_slide", f"slides[{index}] subtitle 必须为字符串")
        if body is not None:
            if isinstance(body, str):
                body = [body]
            elif isinstance(body, (list, tuple)) and all(isinstance(x, str) for x in body):
                body = list(body)
            else:
                raise PptxNativeError("invalid_slide", f"slides[{index}] body 必须为字符串或字符串列表")
            slide = dict(slide)
            slide["body"] = body
        if table is not None:
            if not isinstance(table, dict):
                raise PptxNativeError("invalid_table", f"slides[{index}] table 必须为对象")
            header = table.get("header")
            rows = table.get("rows")
            if not isinstance(rows, (list, tuple)):
                raise PptxNativeError("invalid_table", f"slides[{index}] table.rows 必须为列表")
            all_rows = ([header] if header else []) + list(rows)
            if not all_rows or len({len(r) for r in all_rows if isinstance(r, (list, tuple))}) != 1:
                raise PptxNativeError("invalid_table", f"slides[{index}] 表格各行列数必须一致且非空")
        if image_path is not None:
            has_bytes = bool(slide.get("image_bytes"))
            if has_bytes:
                raise PptxNativeError("invalid_slide", f"slides[{index}] image_path 与 image_bytes 不能同时提供")
            if not Path(str(image_path)).exists():
                raise PptxNativeError("image_missing", f"slides[{index}] 图片不存在: {image_path}", {"path": str(image_path)})
        if slide.get("image_bytes") and image_path:
            raise PptxNativeError("invalid_slide", f"slides[{index}] image_path 与 image_bytes 不能同时提供")
        if not any([title, slide.get("body"), table, image_path, slide.get("image_bytes")]):
            raise PptxNativeError("invalid_slide", f"slides[{index}] 必须至少含 title/body/table/image 之一")
        out.append(slide)
    return out


def _pick_layout(prs, preferred_indexes_names):
    """按名称子串优先、序号次之挑选版式；都不可用时回落到最后一个版式（通常 Blank）。"""
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise PptxNativeError("invalid_template", "模板没有可用版式（slide_layouts 为空）")
    for name_sub, idx in preferred_indexes_names:
        if name_sub:
            for layout in layouts:
                if name_sub.lower() in layout.name.lower():
                    return layout
        if idx is not None and 0 <= idx < len(layouts):
            return layouts[idx]
    return layouts[-1]


def _set_text(shape, text: str) -> None:
    tf = shape.text_frame
    tf.clear()
    tf.paragraphs[0].text = text


def _add_body_textbox(slide, prs, items: list[str], top_in: float = 1.6):
    from pptx.util import Inches

    left = Inches(0.6)
    width = prs.slide_width - Inches(1.2)
    height = max(prs.slide_height - Inches(2.6), Inches(1.0))
    tx_box = slide.shapes.add_textbox(left, Inches(top_in), width, height)
    tf = tx_box.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = item
        para.level = 0
    return tx_box


def _add_title_textbox(slide, prs, text: str):
    from pptx.util import Inches, Pt

    tx_box = slide.shapes.add_textbox(
        Inches(0.6), Inches(0.3), prs.slide_width - Inches(1.2), Inches(0.9)
    )
    tf = tx_box.text_frame
    tf.word_wrap = True
    para = tf.paragraphs[0]
    para.text = text
    for run in para.runs:
        run.font.size = Pt(28)
        run.font.bold = True
    return tx_box


def write_pptx(slides, output_path, *, template_path=None, slide_numbers: bool = True, sixteen_by_nine: bool = True) -> dict:
    """由内容模型生成可编辑 PPTX，返回结构报告。

    每页: {"title":..., "subtitle":..., "body":[...]|str,
           "table":{"header":[...],"rows":[[...]]},
           "image_path":...|"image_bytes":b"...", "image_caption":...,
           "layout":"title"|"title_content"|"blank"（可选覆盖）}
    template_path: 既有 .pptx 模板，母版/主题随模板保留并新增页；
        缺失/损坏显式报错。无模板时设 16:9 并用默认模板版式。
    slide_numbers: 是否在右下角写静态页码文本（python-pptx 不支持页码字段域，
        故写可编辑的“当前页/总页数”文本，不伪造动画/转场）。
    """
    _require_backend()
    from pptx import Presentation
    from pptx.util import Inches

    validated = _validate_slides(slides)
    output_path = Path(output_path)

    if template_path is not None:
        tpl = Path(template_path)
        if not tpl.exists():
            raise PptxNativeError("template_missing", f"模板不存在: {tpl}", {"path": str(tpl)})
        try:
            prs = Presentation(str(tpl))
        except Exception as exc:
            raise PptxNativeError("template_invalid", f"模板损坏或不是有效 PPTX: {tpl}: {exc}", {"path": str(tpl)}) from exc
        # 模板模式保留既有尺寸/母版，不强改比例（读回报告会记录实际尺寸）
    else:
        prs = Presentation()
        if sixteen_by_nine:
            prs.slide_width = Inches(SLIDE_WIDTH_IN)
            prs.slide_height = Inches(SLIDE_HEIGHT_IN)

    total = len(validated)
    for idx, slide_spec in enumerate(validated, start=1):
        layout_kind = slide_spec.get("layout")
        if layout_kind == "blank":
            layout = _pick_layout(prs, [("blank", len(prs.slide_layouts) - 1)])
        elif layout_kind == "title":
            layout = _pick_layout(prs, [("title slide", 0), ("标题幻灯片", 0)])
        elif layout_kind == "title_content":
            layout = _pick_layout(prs, [("title and content", 1), ("标题和内容", 1)])
        elif slide_spec.get("subtitle"):
            layout = _pick_layout(prs, [("title slide", 0)])
        elif slide_spec.get("body"):
            layout = _pick_layout(prs, [("title and content", 1), ("title only", 5)])
        else:
            layout = _pick_layout(prs, [("title only", 5), ("blank", len(prs.slide_layouts) - 1)])

        slide = prs.slides.add_slide(layout)

        # 标题：优先版式标题占位符，无则文本框
        title_text = slide_spec.get("title")
        title_shape = slide.shapes.title
        if title_text:
            if title_shape is not None:
                title_shape.text = title_text
            else:
                _add_title_textbox(slide, prs, title_text)

        # 副标题/正文
        body_items = slide_spec.get("body") or []
        subtitle = slide_spec.get("subtitle")
        # 内容占位符（placeholders 中 type=2 为正文/内容）
        content_shape = None
        for shape in slide.placeholders:
            # PP_PLACEHOLDER.BODY=2, CONTENT=3, SUBTITLE=4
            try:
                ph_type = shape.placeholder_format.type
            except Exception:
                continue
            ph_value = int(ph_type) if ph_type is not None else None
            if ph_value in (2, 3) and content_shape is None:
                content_shape = shape
            elif ph_value == 4 and subtitle and not shape.text.strip():
                shape.text = subtitle
                subtitle = None
        if subtitle:
            # 无副标题占位符时不强行塞正文区，追加到正文首行
            body_items = [subtitle] + list(body_items)
        if body_items:
            if content_shape is not None:
                tf = content_shape.text_frame
                tf.clear()
                for i, item in enumerate(body_items):
                    para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    para.text = item
                    para.level = 0
            else:
                _add_body_textbox(slide, prs, list(body_items))

        # 表格
        table_spec = slide_spec.get("table")
        if table_spec:
            header = table_spec.get("header")
            rows = [list(r) for r in table_spec["rows"]]
            all_rows = ([list(header)] if header else []) + rows
            n_rows, n_cols = len(all_rows), len(all_rows[0])
            left = Inches(0.6)
            top = Inches(1.6) if (title_text or body_items) else Inches(0.6)
            width = prs.slide_width - Inches(1.2)
            height = Inches(0.5) * max(n_rows, 1)
            graphic = slide.shapes.add_table(n_rows, n_cols, left, top, width, height)
            table = graphic.table
            for r_idx, row in enumerate(all_rows):
                for c_idx, value in enumerate(row):
                    cell = table.cell(r_idx, c_idx)
                    cell.text = "" if value is None else str(value)
                    if header and r_idx == 0:
                        for para in cell.text_frame.paragraphs:
                            for run in para.runs:
                                run.font.bold = True

        # 图片
        if slide_spec.get("image_path") or slide_spec.get("image_bytes"):
            import io

            source = io.BytesIO(bytes(slide_spec["image_bytes"])) if slide_spec.get("image_bytes") else str(slide_spec["image_path"])
            top = Inches(1.6)
            left = Inches(0.6)
            max_w = prs.slide_width - Inches(1.2)
            # 只限宽以保持宽高比（同时限宽高会拉伸图片）
            slide.shapes.add_picture(source, left, top, width=max_w)
            caption = slide_spec.get("image_caption")
            if caption:
                _add_body_textbox(slide, prs, [str(caption)], top_in=prs.slide_height / Inches(1) - 1.2)

        # 页码（静态可编辑文本；不写字段域/动画）
        if slide_numbers:
            tx_box = slide.shapes.add_textbox(
                prs.slide_width - Inches(1.6),
                prs.slide_height - Inches(0.5),
                Inches(1.3),
                Inches(0.35),
            )
            tf = tx_box.text_frame
            tf.word_wrap = True
            tf.paragraphs[0].text = f"{idx} / {total}"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp.pptx")
    try:
        prs.save(str(tmp_path))
        os.replace(tmp_path, output_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    report = inspect_pptx(output_path)
    report["template_path"] = str(Path(template_path)) if template_path else None
    report["limitations"] = [
        "不写动画/转场（python-pptx 不支持，显式限制，不做 XML 伪造）",
        "页码为静态可编辑文本而非字段域，增删页后需手动更新",
        "SmartArt/图表/复杂母版编辑不在本切片内",
    ]
    return report


def inspect_pptx(path) -> dict:
    """读回 PPTX 结构报告：页数、尺寸、版式名、文本、表格网格、图片数。"""
    _require_backend()
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.util import Emu

    path = Path(path)
    if not path.exists():
        raise PptxNativeError("file_missing", f"PPTX 不存在: {path}", {"path": str(path)})
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        raise PptxNativeError("invalid_pptx", f"PPTX 无法解析: {path}: {exc}", {"path": str(path)}) from exc

    slides_report = []
    total_images = 0
    for slide in prs.slides:
        texts: list[str] = []
        tables = []
        images = 0
        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                images += 1
            if getattr(shape, "has_table", False) and shape.has_table:
                grid = [
                    [cell.text for cell in row.cells]
                    for row in shape.table.rows
                ]
                tables.append({"rows": len(shape.table.rows), "cols": len(shape.table.columns), "grid": grid})
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    texts.append(text)
            # 表格单元格文本也计入文本汇总，便于对账（grid 已单列）
        total_images += images
        layout_name = slide.slide_layout.name if slide.slide_layout is not None else None
        slides_report.append({
            "layout": layout_name,
            "texts": texts,
            "tables": tables,
            "table_count": len(tables),
            "image_count": images,
        })

    return {
        "path": str(path),
        "slide_count": len(slides_report),
        "slides": slides_report,
        "actual_slide_count": len(slides_report),
        "slide_width_cm": round(Emu(prs.slide_width).cm, 2) if prs.slide_width else None,
        "slide_height_cm": round(Emu(prs.slide_height).cm, 2) if prs.slide_height else None,
        "image_count": total_images,
        "table_count": sum(s["table_count"] for s in slides_report),
    }
