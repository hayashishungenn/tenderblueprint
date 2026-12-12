"""DOCX 原生可编辑输出（python-docx，Phase 11）。

直接复用 python-docx（MIT）生成 A4 可编辑 DOCX，并提供结构读回校验。
输入为通用内容模型（标题/段落/列表/表格/图片），不伪造项目事实：
正文文本全部来自调用方传入的 blocks。

许可证: python-docx 为 MIT（见 docs/adr/0049-native-editable-formats.md）。
不写宏、不写修订痕迹；页眉页脚/页码为可选参数。
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "DocxNativeError",
    "write_docx",
    "inspect_docx",
    "DEFAULT_STYLE_OPTIONS",
]

# 中文标书常用样式缺省：正文宋体五号(10.5pt)、标题黑体、首行缩进2字符、1.25倍行距。
DEFAULT_STYLE_OPTIONS: dict = {
    "body_font": "宋体",
    "heading_font": "黑体",
    "body_size_pt": 10.5,  # 五号
    "heading_sizes_pt": {1: 16.0, 2: 14.0, 3: 12.0},
    "line_spacing": 1.25,
    "first_line_indent_chars": 2,
    "header_text": None,
    "footer_text": None,
    "page_number": False,
    "page_width_cm": 21.0,  # A4
    "page_height_cm": 29.7,
    "margin_cm": 2.54,
}


class DocxNativeError(ValueError):
    """DOCX 原生输出输入无效/模板不可用/后端缺失。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _require_backend():
    try:
        import docx  # noqa: F401
    except ImportError as exc:
        raise DocxNativeError(
            "backend_missing", f"python-docx 未安装，无法生成 DOCX: {exc}"
        ) from exc
    return docx


def _validate_blocks(blocks) -> list[dict]:
    if not isinstance(blocks, (list, tuple)) or not blocks:
        raise DocxNativeError("invalid_blocks", "blocks 必须为非空列表")
    out = []
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            raise DocxNativeError("invalid_blocks", f"blocks[{index}] 必须为对象")
        kind = block.get("kind")
        if kind not in ("heading", "paragraph", "list", "table", "image", "page_break"):
            raise DocxNativeError(
                "unsupported_block_kind",
                f"blocks[{index}] 不支持的 kind: {kind!r}（只支持 heading/paragraph/list/table/image/page_break）",
                {"index": index, "kind": str(kind)},
            )
        if kind == "heading":
            level = block.get("level", 1)
            if not isinstance(level, int) or isinstance(level, bool) or not (1 <= level <= 6):
                raise DocxNativeError(
                    "invalid_heading_level", f"blocks[{index}] 标题级别必须为 1-6: {level!r}"
                )
            if not isinstance(block.get("text"), str):
                raise DocxNativeError("invalid_block", f"blocks[{index}] heading.text 必须为字符串")
        elif kind == "paragraph":
            if not isinstance(block.get("text"), str):
                raise DocxNativeError("invalid_block", f"blocks[{index}] paragraph.text 必须为字符串")
        elif kind == "list":
            items = block.get("items")
            if not isinstance(items, (list, tuple)) or not items:
                raise DocxNativeError("invalid_block", f"blocks[{index}] list.items 必须为非空列表")
            for item in items:
                text = item.get("text") if isinstance(item, dict) else item
                if not isinstance(text, str):
                    raise DocxNativeError("invalid_block", f"blocks[{index}] 列表项必须为字符串或含 text 的对象")
            style = block.get("style", "bullet")
            if style not in ("bullet", "numbered", None):
                raise DocxNativeError("invalid_block", f"blocks[{index}] 列表 style 只支持 bullet/numbered: {style!r}")
        elif kind == "table":
            rows = block.get("rows")
            if not isinstance(rows, (list, tuple)):
                raise DocxNativeError("invalid_block", f"blocks[{index}] table.rows 必须为列表")
            header = block.get("header")
            if header is not None and not isinstance(header, (list, tuple)):
                raise DocxNativeError("invalid_block", f"blocks[{index}] table.header 必须为列表")
            all_rows = ([header] if header else []) + list(rows)
            if not all_rows or len({len(r) for r in all_rows if isinstance(r, (list, tuple))}) != 1:
                raise DocxNativeError("invalid_table", f"blocks[{index}] 表格各行列数必须一致且非空")
            for row in all_rows:
                if not isinstance(row, (list, tuple)):
                    raise DocxNativeError("invalid_table", f"blocks[{index}] 表格行必须为列表")
        elif kind == "image":
            has_path = bool(block.get("path"))
            has_bytes = bool(block.get("image_bytes"))
            if has_path == has_bytes:
                raise DocxNativeError("invalid_block", f"blocks[{index}] image 必须且只能提供 path 或 image_bytes 之一")
            if has_path and not Path(str(block["path"])).exists():
                raise DocxNativeError("image_missing", f"blocks[{index}] 图片不存在: {block['path']}", {"path": str(block["path"])})
        out.append(block)
    return out


def _configure_styles(document, opts: dict) -> None:
    from docx.shared import Cm, Pt

    # 页面 A4 与边距（仅新建文档 / 无模板时由调用方在 _apply_section 调用；
    # 模板模式不改动既有页面设置，保留底本）。
    normal = document.styles["Normal"]
    normal.font.name = opts["body_font"]
    normal.font.size = Pt(float(opts["body_size_pt"]))
    # 中文字体需同时设置 eastAsia
    try:
        rpr = normal.element.get_or_add_rPr()
        rfonts = rpr.get_or_add_rFonts()
        rfonts.set(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia",
            opts["body_font"],
        )
    except Exception:
        pass
    pf = normal.paragraph_format
    if opts.get("line_spacing"):
        pf.line_spacing = float(opts["line_spacing"])
    heading_sizes = opts.get("heading_sizes_pt") or {}
    for level in (1, 2, 3):
        try:
            style = document.styles[f"Heading {level}"]
        except KeyError:
            continue
        style.font.name = opts["heading_font"]
        style.font.bold = True
        if level in heading_sizes:
            style.font.size = Pt(float(heading_sizes[level]))
        try:
            rpr = style.element.get_or_add_rPr()
            rfonts = rpr.get_or_add_rFonts()
            rfonts.set(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia",
                opts["heading_font"],
            )
        except Exception:
            pass


def _apply_page(document, opts: dict) -> None:
    from docx.shared import Cm

    for section in document.sections:
        section.page_width = Cm(float(opts["page_width_cm"]))
        section.page_height = Cm(float(opts["page_height_cm"]))
        margin = Cm(float(opts["margin_cm"]))
        section.top_margin = margin
        section.bottom_margin = margin
        section.left_margin = margin
        section.right_margin = margin


def _add_page_number_field(paragraph) -> None:
    """在页脚段落追加 PAGE 域（Word 打开时显示当前页码）。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_char_begin)
    run2 = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    run2._r.append(instr)
    run3 = paragraph.add_run()
    fld_char_sep = OxmlElement("w:fldChar")
    fld_char_sep.set(qn("w:fldCharType"), "separate")
    run3._r.append(fld_char_sep)
    run4 = paragraph.add_run("1")
    run5 = paragraph.add_run()
    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")
    run5._r.append(fld_char_end)


def _apply_header_footer(document, opts: dict) -> None:
    if not document.sections:
        return
    section = document.sections[0]
    if opts.get("header_text"):
        para = section.header.paragraphs[0] if section.header.paragraphs else section.header.add_paragraph()
        para.text = str(opts["header_text"])
    if opts.get("footer_text") or opts.get("page_number"):
        para = section.footer.paragraphs[0] if section.footer.paragraphs else section.footer.add_paragraph()
        if opts.get("footer_text"):
            para.text = str(opts["footer_text"])
        if opts.get("page_number"):
            if para.text:
                para.add_run(" ")
            _add_page_number_field(para)


def write_docx(blocks, output_path, *, template_path=None, options: dict | None = None) -> dict:
    """由内容模型生成可编辑 DOCX，返回结构报告。

    blocks: [{"kind":"heading","level":1,"text":...},
             {"kind":"paragraph","text":...},
             {"kind":"list","style":"bullet"|"numbered","items":[...]},
             {"kind":"table","header":[...]|None,"rows":[[...],...]},
             {"kind":"image","path":...,"caption":...,"width_cm":...},
             {"kind":"page_break"}]
    template_path: 既有 .docx 底本；非空时在其末尾追加内容，
        未触及的页眉页脚/样式保留。缺失/损坏显式报错，不静默新建。
    options: 覆盖 DEFAULT_STYLE_OPTIONS 的子集。
    """
    docx = _require_backend()
    validated = _validate_blocks(blocks)
    opts = dict(DEFAULT_STYLE_OPTIONS)
    if options:
        opts.update(options)
    output_path = Path(output_path)

    if template_path is not None:
        tpl = Path(template_path)
        if not tpl.exists():
            raise DocxNativeError("template_missing", f"模板不存在: {tpl}", {"path": str(tpl)})
        try:
            document = docx.Document(str(tpl))
        except Exception as exc:
            raise DocxNativeError("template_invalid", f"模板损坏或不是有效 DOCX: {tpl}: {exc}", {"path": str(tpl)}) from exc
        # 模板模式不重置页面/样式，保留底本未触及部分
    else:
        document = docx.Document()
        _configure_styles(document, opts)
        _apply_page(document, opts)

    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    indent_pt = float(opts.get("body_size_pt") or 10.5) * float(opts.get("first_line_indent_chars") or 0)
    for block in validated:
        kind = block["kind"]
        if kind == "heading":
            document.add_heading(block["text"], level=int(block.get("level", 1)))
        elif kind == "paragraph":
            para = document.add_paragraph(block["text"])
            if indent_pt:
                para.paragraph_format.first_line_indent = Pt(indent_pt)
            if block.get("align") == "center":
                para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "list":
            style_name = "List Bullet" if block.get("style", "bullet") == "bullet" else "List Number"
            for item in block["items"]:
                text = item.get("text") if isinstance(item, dict) else item
                try:
                    document.add_paragraph(text, style=style_name)
                except KeyError:
                    document.add_paragraph(text)
        elif kind == "table":
            header = block.get("header")
            rows = [list(r) for r in block["rows"]]
            all_rows = ([list(header)] if header else []) + rows
            cols = len(all_rows[0])
            # python-docx 模板通常自带 Table Grid 样式；无则用默认样式
            try:
                table = document.add_table(rows=len(all_rows), cols=cols, style="Table Grid")
            except KeyError:
                table = document.add_table(rows=len(all_rows), cols=cols)
            for r_idx, row in enumerate(all_rows):
                for c_idx, value in enumerate(row):
                    cell = table.cell(r_idx, c_idx)
                    cell.text = "" if value is None else str(value)
                    if header and r_idx == 0:
                        for para in cell.paragraphs:
                            for run in para.runs:
                                run.bold = True
            if block.get("caption"):
                cap = document.add_paragraph(str(block["caption"]))
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "image":
            import io

            width = Cm(float(block["width_cm"])) if block.get("width_cm") else None
            if block.get("image_bytes"):
                source = io.BytesIO(bytes(block["image_bytes"]))
            else:
                source = str(block["path"])
            try:
                if width is not None:
                    document.add_picture(source, width=width)
                else:
                    document.add_picture(source)
            except Exception as exc:
                raise DocxNativeError("invalid_image", f"图片无法嵌入: {exc}") from exc
            if block.get("caption"):
                cap = document.add_paragraph(str(block["caption"]))
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "page_break":
            document.add_page_break()

    _apply_header_footer(document, opts)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp.docx")
    try:
        document.save(str(tmp_path))
        os.replace(tmp_path, output_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    report = inspect_docx(output_path)
    report["template_path"] = str(Path(template_path)) if template_path else None
    report["options_summary"] = {
        "body_font": opts["body_font"],
        "heading_font": opts["heading_font"],
        "line_spacing": opts.get("line_spacing"),
        "page_number": bool(opts.get("page_number")),
    }
    report["limitations"] = [
        "不写宏/修订痕迹；复杂分节、自动目录域与交叉引用不在本切片内",
        "图片仅支持 path 或 image_bytes 嵌入，不做裁剪/AI 生成",
    ]
    return report


def _text_of(paragraphs) -> str:
    return "\n".join(p.text for p in paragraphs if p.text)


def inspect_docx(path) -> dict:
    """读回 DOCX 结构报告：段落序列/标题级别、表格网格、图片数、页面、页眉页脚。"""
    _require_backend()
    import docx

    path = Path(path)
    if not path.exists():
        raise DocxNativeError("file_missing", f"DOCX 不存在: {path}", {"path": str(path)})
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise DocxNativeError("invalid_docx", f"DOCX 无法解析: {path}: {exc}", {"path": str(path)}) from exc

    paragraphs = []
    for para in document.paragraphs:
        style_name = para.style.name if para.style is not None else ""
        level = None
        if style_name.startswith("Heading"):
            try:
                level = int(style_name.split()[-1])
            except (ValueError, IndexError):
                level = None
        paragraphs.append({"text": para.text, "style": style_name, "heading_level": level})

    tables = []
    for table in document.tables:
        grid = [[cell.text for cell in row.cells] for row in table.rows]
        tables.append({
            "rows": len(table.rows),
            "cols": len(table.columns),
            "header": grid[0] if grid else [],
            "grid": grid,
        })

    # 图片：inline_shapes 为内嵌图片数；rels 中 image 关系补记模板内浮动图
    inline_images = len(document.inline_shapes)
    rel_images = 0
    for rel in document.part.rels.values():
        if "image" in rel.reltype:
            rel_images += 1

    sections = []
    for section in document.sections:
        sections.append({
            "page_width_cm": round(section.page_width.cm, 2) if section.page_width else None,
            "page_height_cm": round(section.page_height.cm, 2) if section.page_height else None,
        })

    header_text = ""
    footer_text = ""
    has_page_field = False
    if document.sections:
        first = document.sections[0]
        try:
            header_text = _text_of(first.header.paragraphs)
        except Exception:
            header_text = ""
        try:
            footer_text = _text_of(first.footer.paragraphs)
            # PAGE 域在 footer 的 XML 中
            footer_xml = first.footer._element.xml if hasattr(first.footer, "_element") else ""
            has_page_field = "PAGE" in footer_xml
        except Exception:
            footer_text = ""

    headings = [
        {"level": p["heading_level"], "text": p["text"]}
        for p in paragraphs if p["heading_level"] is not None
    ]
    return {
        "path": str(path),
        "paragraphs": paragraphs,
        "paragraph_count": len(paragraphs),
        "headings": headings,
        "heading_count": len(headings),
        "tables": tables,
        "table_count": len(tables),
        "image_count": inline_images,
        "image_rel_count": rel_images,
        "sections": sections,
        "header_text": header_text,
        "footer_text": footer_text,
        "has_page_number_field": has_page_field,
    }
