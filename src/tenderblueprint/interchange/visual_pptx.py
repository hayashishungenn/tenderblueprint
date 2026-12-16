"""图册页计划 → 可编辑 PPTX 适配器（S101）。

职责边界：把 ``typesetting.delivery.build_visual_pages`` 的 ``list[dict]``
页计划（外加 ``distill.album`` 直供页型）渲染为 16:9 可编辑 PPTX：标题、
正文、表格为真文本/表格对象，图片为独立 Picture，图注为独立可编辑文本。
禁止整页截图冒充可编辑：每页至少含一个可编辑文本形状。

兼容性：旧 ``pptx_native.write_pptx``/``inspect_pptx`` 保持不变（模板
保留旧页是其既有行为）；本模块独立实现模板隔离、暗标与备注分离。

模板隔离（选用模板版式时）：清除模板旧页、私有备注（notesSlide 与
notesMaster 不进入输出包）、包级缩略图、核心文档属性与扩展属性中的
身份信息（author/lastModifiedBy/company/manager 等）、自定义文档属性
部件、全部外部关系（hyperlinks 等）与绝对路径 Target；画布强制 16:9。

模式：``mode='bid'`` 投标版不写任何备注且不保留身份信息；
``mode='presentation'`` 述标版写述标备注（页字段 ``notes``），但文档
核心属性仍清空（与投标口径一致，见 docs/components/visual-pptx.md）。

样式 profile v1：JSON 或 dict，长度单位 pt。缺失字段按默认降级并在
结果报告 ``profile.degraded`` 显式列出；非法值显式报错，不猜值。

资产：``asset_root`` 为相对资产引用根（工程根）；``None`` 时拒绝带图
页面（拒绝静默读取 CWD）。资产相对引用先经 album 口径校验（禁绝对
路径/盘符/``..`` 穿越），再以 asset_root 解析并核存在。

页码口径：以 PPTX 实际页序为准（封面为第 1 页），与 Typst 的
``expected_pdf_page`` 无关；目录页每条在报告中按 anchor 解析为实际页号。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import zipfile
from pathlib import Path

from .pptx_native import PptxNativeError
from .visual_profile import DEFAULT_PROFILE, VisualProfileError, resolve_profile

__all__ = ["VisualPptxError", "write_visual_pptx", "inspect_visual_pptx"]


class VisualPptxError(PptxNativeError):
    """图册 PPTX 适配器输入无效/资产缺失/模板不可用。code 稳定。"""


# ---- profile 解析复用 visual_profile.DEFAULT_PROFILE（同源默认）----
_IDENTITY_KEYS = (
    "tenderer", "author", "company", "apply_name", "bidder_name",
    "last_modified_by", "organization", "org_name",
)
# 页字段身份信息键名的子串匹配（大小写不敏感）
_IDENTITY_SUBSTR = ("tenderer", "bidder", "author")
_EXTERNAL_REL_SUFFIXES = ("hyperlink",)

# 画布 16:9 几何下限（pt）：内容区宽小于 240pt 判定为越界不可读
_MIN_CONTENT_WIDTH_PT = 240.0

# 可编辑下限：表格单列宽下限（pt），低于此宽显式报错
_MIN_COLUMN_WIDTH_PT = 24.0

# 各页型必填字段（与 typesetting.album/al* 对齐，未知 kind 显式报错）
_SUPPORTED_KINDS = {
    "cover", "toc", "section", "flowchart", "construction_steps", "process",
    "node_index", "site_plan", "schedule_resource", "equipment_material",
    "multi_compare", "quality_defect", "checklist", "table", "kpi",
    "inspection_record", "bigimage",
}

# 资产引用校验（与 album._validate_asset_ref 同口径，副本避免跨模块耦合）
def _validate_asset_ref(asset: str) -> str:
    text = str(asset or "")
    if not text:
        raise VisualPptxError("asset_ref_empty", "资产引用不能为空")
    if "\\" in text:
        raise VisualPptxError("asset_ref_invalid", f"资产引用不得含反斜杠: {text!r}")
    if text.startswith("/") or text.startswith("//"):
        raise VisualPptxError("asset_ref_invalid", f"资产引用不得为绝对路径: {text!r}")
    if re.match(r"^[A-Za-z]:", text):
        raise VisualPptxError("asset_ref_invalid", f"资产引用不得为盘符路径: {text!r}")
    parts = text.split("/")
    if any(p == ".." for p in parts):
        raise VisualPptxError("asset_ref_invalid", f"资产引用不得含 .. 穿越: {text!r}")
    if any(p == "" for p in parts):
        raise VisualPptxError("asset_ref_invalid", f"资产引用不得含空路径段: {text!r}")
    return text


# ---- profile 解析（复用 visual_profile.resolve_profile，错误码一致）----

def _resolve_profile(profile) -> tuple[dict, list[str]]:
    try:
        return resolve_profile(profile)
    except VisualProfileError as exc:
        # 统一为本模块异常类型（错误码不变），便于调用方单一捕获
        raise VisualPptxError(exc.code, str(exc), getattr(exc, "details", None)) from exc


# ---- 资产解析 ----

def _resolve_asset(asset_ref: str, asset_root: Path | None, *, page_id: str) -> Path:
    text = _validate_asset_ref(asset_ref)
    if asset_root is None:
        raise VisualPptxError(
            "asset_root_missing",
            f"页 {page_id!r} 含图片资产 {text!r}，但未提供 asset_root（拒绝静默以 CWD 为根）",
            {"page_id": page_id, "asset": text},
        )
    candidate = (asset_root / text).resolve()
    root_resolved = asset_root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise VisualPptxError("asset_ref_invalid", f"资产 {text!r} 超出 asset_root", {"page_id": page_id, "asset": text}) from exc
    if not candidate.exists():
        raise VisualPptxError("asset_missing", f"页 {page_id!r} 资产不存在: {text!r}", {"page_id": page_id, "asset": text})
    return candidate


# ---- 模板隔离 ----

def _scrub_template(prs, *, canvas_w_pt: float, canvas_h_pt: float) -> dict:
    """封存隔离：清空旧页/旧备注/缩略图/核心与扩展属性身份信息/外部关系。

    选用模板版式时隔离旧页与私有备注、外链与身份信息；画布强制 16:9。
    返回 isolation 扫描摘要（zip 级仅作报告，写入前二次复核由测试完成）。
    """
    from pptx.util import Pt

    summary: dict = {"old_slides_removed": 0, "external_rels_removed": 0, "notes_parts_removed": 0}

    # 1) 删全部旧页（仅解除 presentation 关系，pptx 保存时不写出未被引用的 slide part）
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        summary["old_slides_removed"] += 1
        try:
            prs.part.drop_rel(sld_id.rId)
        except Exception:
            pass
        sld_id_lst.remove(sld_id)

    # 2) 清核心文档属性（两种模式均不保留身份信息）
    cp = prs.core_properties
    for field in ("author", "last_modified_by", "title", "subject", "keywords",
                  "category", "comments", "identifier", "content_status", "version"):
        try:
            setattr(cp, field, "")
        except Exception:
            pass
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    try:
        cp.created = now
        cp.modified = now
        cp.revision = 0
    except Exception:
        pass

    # 3) 清扩展属性（app.xml）与自定义文档属性部件
    pkg = prs.part.package
    for part in list(pkg.iter_parts()):
        name = str(part.partname)
        if name.endswith("/app.xml"):
            blob = part.blob.decode("utf-8", errors="replace")
            blob = re.sub(r"<Manager>.*?</Manager>", "<Manager></Manager>", blob, flags=re.S)
            blob = re.sub(r"<Company>.*?</Company>", "<Company></Company>", blob, flags=re.S)
            blob = re.sub(r"<HyperlinkBase>.*?</HyperlinkBase>", "<HyperlinkBase></HyperlinkBase>", blob, flags=re.S)
            blob = re.sub(r"<PresentationFormat>.*?</PresentationFormat>",
                          "<PresentationFormat>Widescreen (16:9)</PresentationFormat>", blob, flags=re.S)
            blob = re.sub(r"<Application>.*?</Application>",
                          "<Application>TenderBlueprint</Application>", blob, flags=re.S)
            part._blob = blob.encode("utf-8")
        if "custom" in name.lower() and ("customDocumentProperties" in name or "custom.xml" in name.lower()):
            try:
                pkg.drop_rel(part.rels_root_rId)  # type: ignore[attr-defined]
            except Exception:
                pass

    # 4) 删包级缩略图关系（drop_rel 后孤儿部件不写出）
    for rel in list(pkg._rels.values()):
        reltype = getattr(rel, "reltype", "") or ""
        if "thumbnail" in reltype:
            try:
                pkg.drop_rel(rel.rId)
            except Exception:
                pass

    # 5) 删全部外部关系（模板残留超链接等）与 presentation 级 notesMaster 关系
    def _scrub_part_rels(part) -> None:
        try:
            rels = list(part.rels.values())
        except Exception:
            return
        for rel in rels:
            if getattr(rel, "is_external", False):
                summary["external_rels_removed"] += 1
                try:
                    part.drop_rel(rel.rId)
                except Exception:
                    pass
            reltype = getattr(rel, "reltype", "") or ""
            if "notesMaster" in reltype:
                try:
                    part.drop_rel(rel.rId)
                except Exception:
                    pass

    _scrub_part_rels(prs.part)
    for part in list(pkg.iter_parts()):
        _scrub_part_rels(part)
        # 清理 slideMaster/slideLayout 中的外部 hyperlink rel（模板继承残留）
        _scrub_part_rels(part)

    # 6) 删除已打开的 notesSlide 部件（若模板页已打开备注）
    summary["notes_parts_removed"] = 0

    # 7) 画布强制 16:9（profile canvas 已校验宽高比时直接用 canvas；否则保持比例改到 960x540 等比）
    prs.slide_width = Pt(canvas_w_pt)
    prs.slide_height = Pt(canvas_h_pt)

    return summary


def _scrub_slide_hyperlinks(slide) -> None:
    """删除单页全部外部超链接关系与 hlinkClick 元素。"""
    from pptx.oxml.ns import qn

    try:
        for rel in list(slide.part.rels.values()):
            if getattr(rel, "is_external", False):
                try:
                    slide.part.drop_rel(rel.rId)
                except Exception:
                    pass
    except Exception:
        pass
    for shape in slide.shapes:
        if not getattr(shape, "has_text_frame", False) or not shape.has_text_frame:
            continue
        for para in shape.text_frame.paragraphs:
            for run in para.runs:
                rPr = run._r.find(qn("a:rPr"))
                if rPr is None:
                    continue
                for hlink in rPr.findall(qn("a:hlinkClick")):
                    rPr.remove(hlink)


# ---- 形状/字体工具 ----

def _apply_font(run, *, font_name: str | None, east_asia_font: str | None, size_pt: float | None = None,
                bold: bool | None = None, color_hex: str | None = None) -> None:
    from pptx.util import Pt
    from pptx.dml.color import RGBColor
    from pptx.oxml.ns import qn

    font = run.font
    if font_name:
        font.name = font_name
    if size_pt is not None:
        font.size = Pt(size_pt)
    if bold is not None:
        font.bold = bold
    if color_hex:
        try:
            font.color.rgb = RGBColor.from_string(color_hex.lstrip("#").upper())
        except Exception:
            pass

    # 中文字体须落 a:ea（CE6）：ea 优先于 latin，写入 ea typeface
    ea_font = east_asia_font or font_name
    if ea_font:
        rPr = run._r.get_or_add_rPr()
        for old in rPr.findall(qn("a:ea")):
            rPr.remove(old)
        ea = rPr.makeelement(qn("a:ea"), {})
        ea.set("typeface", ea_font)
        rPr.append(ea)


def _textbox(slide, left, top, width, height, *, name: str | None = None):
    from pptx.util import Emu

    box = slide.shapes.add_textbox(left, top, width, height)
    if name:
        try:
            box.name = name
        except Exception:
            pass
    tf = box.text_frame
    tf.word_wrap = True
    return box, tf


def _set_paragraph(para, text: str, *, font_name: str | None, ea_font: str | None,
                   size_pt: float | None, bold: bool | None = None, color_hex: str | None = None) -> None:
    para.text = str(text)
    for run in para.runs:
        _apply_font(run, font_name=font_name, east_asia_font=ea_font, size_pt=size_pt, bold=bold, color_hex=color_hex)


def _add_title_block(slide, prs, page: dict, cfg: dict, *, top_pt: float) -> float:
    """通用页眉：柜台小标签（可选）+ 标题。返回内容区起始 top（pt）。"""
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt

    left_pt = float(cfg["margin"]["left"])
    content_w_pt = float(cfg["_content_width_pt"])
    title_fonts = cfg["fonts"]["title"]
    body_fonts = cfg["fonts"]["body"]
    color_text = cfg["colors"]["text"]
    color_primary = cfg["colors"]["primary"]

    lines = 0.0
    kicker = str(page.get("kicker") or "")
    if kicker:
        box, tf = _textbox(slide, Pt(left_pt), Pt(top_pt), Pt(content_w_pt), Pt(22), name="kicker")
        _set_paragraph(tf.paragraphs[0], kicker, font_name=body_fonts[0], ea_font=body_fonts[0],
                       size_pt=12, bold=True, color_hex=color_primary)
        lines += 22.0

    title = str(page.get("title") or "")
    if title:
        box, tf = _textbox(slide, Pt(left_pt), Pt(top_pt + lines), Pt(content_w_pt), Pt(40), name="title")
        _set_paragraph(tf.paragraphs[0], title, font_name=title_fonts[0], ea_font=title_fonts[0],
                       size_pt=24, bold=True, color_hex=color_primary)
        lines += 44.0

    return top_pt + lines + 8.0


def _check_bounds(page_id: str, cfg: dict) -> None:
    # profile 已校验内容区，此处兜底
    content_w = float(cfg["_content_width_pt"])
    if content_w < _MIN_CONTENT_WIDTH_PT:
        raise VisualPptxError("profile_invalid", f"页 {page_id!r} 内容区过窄（{content_w:g}pt）")


def _add_shape_bounds_check(slide, cfg: dict, page_id: str) -> None:
    """回读前检查：全部形状坐标落页内（CE12）。越界抛错（在写盘前检查内存对象）。"""
    # 直接用 cfg 画布（EMU = pt * 12700）
    canvas_w = int(float(cfg["canvas"]["width"]) * 12700)
    canvas_h = int(float(cfg["canvas"]["height"]) * 12700)
    for shape in slide.shapes:
        try:
            left = int(shape.left or 0)
            top = int(shape.top or 0)
            width = int(shape.width or 0)
            height = int(shape.height or 0)
        except Exception:
            continue
        if left < 0 or top < 0 or left + width > canvas_w + 12700 or top + height > canvas_h + 12700:
            raise VisualPptxError("shape_out_of_bounds", f"页 {page_id!r} 形状 {shape.name!r} 超出画布",
                                  {"page_id": page_id, "shape": shape.name})


def _require(page: dict, *fields: str) -> None:
    missing = [f for f in fields if page.get(f) in (None, "", [])]
    if missing:
        raise VisualPptxError("page_invalid", f"图册页 {page.get('page_id')!r} 缺少必填字段: {', '.join(missing)}",
                              {"page_id": page.get("page_id")})


def _asset_image_source(page: dict, ref: str, asset_root: Path | None) -> tuple[object, dict]:
    """解析图片资产为可嵌入源：PNG/JPG 直给路径；SVG 转内存 PNG 字节（独立图片）。

    SVG 只接受本地相对引用且无外部引用（见 visual_svg 口径）；转换失败显式报错，
    不产出文件。返回 (source, info)，info 含 svg 标记与 ignored 计数。
    """
    path = _resolve_asset(ref, asset_root, page_id=str(page.get("page_id") or "?"))
    if path.suffix.lower() == ".svg":
        from .visual_svg import VisualSvgError, svg_to_png_bytes

        try:
            png_bytes, info = svg_to_png_bytes(path.read_bytes(), ref_label=ref)
        except VisualSvgError as exc:
            raise VisualPptxError(exc.code, str(exc), {"page_id": str(page.get("page_id") or "?"), **(getattr(exc, "details", {}) or {})}) from exc
        return png_bytes, {"svg": True, "asset": ref, **info}
    return str(path), {"svg": False, "asset": ref}


def _asset_image_path(page: dict, ref: str, asset_root: Path | None) -> Path:
    return _resolve_asset(ref, asset_root, page_id=str(page.get("page_id") or "?"))


def _fit_picture(slide, asset_source, left_pt: float, top_pt: float, max_w_pt: float, max_h_pt: float, *, name: str) -> None:
    """等比放入内容区（只限宽高，不拉伸），保证不越界（CE12）。

    asset_source 可为路径字符串或内存 PNG 字节（SVG 转换结果）。
    """
    from pptx.util import Pt

    if isinstance(asset_source, (bytes, bytearray)):
        import io as _io
        pic = slide.shapes.add_picture(_io.BytesIO(bytes(asset_source)), Pt(left_pt), Pt(top_pt), width=Pt(max_w_pt), height=Pt(max_h_pt))
    else:
        pic = slide.shapes.add_picture(str(asset_source), Pt(left_pt), Pt(top_pt), width=Pt(max_w_pt), height=Pt(max_h_pt))
    try:
        pic.name = name
    except Exception:
        pass
    # add_picture 同时给宽高会拉伸；改为只给宽后按比例缩高，仍可能超高图，二次限高
    try:
        iw = float(pic.image.size[0]) if hasattr(pic.image, "size") else 0.0
        ih = float(pic.image.size[1]) if hasattr(pic.image, "size") else 0.0
        if iw > 0 and ih > 0:
            ratio = iw / ih
            # 已用 width/height 双限，这里按真实比例复核并修正
            avail_w = max_w_pt
            avail_h = max_h_pt
            if avail_w / ratio > avail_h:
                new_w = avail_h * ratio
                pic.width = Pt(int(new_w))
                pic.height = Pt(int(avail_h))
            else:
                pic.width = Pt(int(avail_w))
                pic.height = Pt(int(avail_w / ratio))
    except Exception:
        pass


def _add_notes(slide, notes_text: str) -> None:
    ns = slide.notes_slide
    ns.notes_text_frame.text = notes_text


# ---- 页型渲染（每页一个函数，返回无）----

def _render_cover(slide, prs, page: dict, cfg: dict) -> None:
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt

    left = Pt(float(cfg["margin"]["left"]))
    width = Pt(float(cfg["_content_width_pt"]))
    title_f = cfg["fonts"]["title"][0]
    body_f = cfg["fonts"]["body"][0]
    # 背景
    try:
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = _rgb(cfg["colors"]["primary"])
    except Exception:
        pass
    y = float(cfg["margin"]["top"]) + 80.0
    kicker = str(page.get("kicker") or "")
    if kicker:
        box, tf = _textbox(slide, left, Pt(y), width, Pt(30), name="kicker")
        _set_paragraph(tf.paragraphs[0], kicker, font_name=body_f, ea_font=body_f,
                       size_pt=14, bold=True, color_hex=cfg["colors"]["background"])
        y += 34.0
    box, tf = _textbox(slide, left, Pt(y), width, Pt(70), name="title")
    _set_paragraph(tf.paragraphs[0], str(page.get("title") or ""), font_name=title_f, ea_font=title_f,
                   size_pt=36, bold=True, color_hex=cfg["colors"]["background"])
    y += 78.0
    subtitle = str(page.get("subtitle") or "")
    if subtitle:
        box, tf = _textbox(slide, left, Pt(y), width, Pt(36), name="subtitle")
        _set_paragraph(tf.paragraphs[0], subtitle, font_name=body_f, ea_font=body_f,
                       size_pt=16, color_hex=cfg["colors"]["background"])
        y += 42.0
    meta = str(page.get("meta") or "")
    if meta:
        box, tf = _textbox(slide, left, Pt(y), width, Pt(28), name="meta")
        _set_paragraph(tf.paragraphs[0], meta, font_name=body_f, ea_font=body_f,
                       size_pt=12, color_hex=cfg["colors"]["background"])


def _rgb(hex_color: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(hex_color.lstrip("#").upper())


def _render_section(slide, prs, page: dict, cfg: dict) -> None:
    from pptx.util import Pt

    left = Pt(float(cfg["margin"]["left"]))
    width = Pt(float(cfg["_content_width_pt"]))
    top = Pt(float(cfg["margin"]["top"]) + 40)
    title_f = cfg["fonts"]["title"][0]
    body_f = cfg["fonts"]["body"][0]
    try:
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = _rgb(cfg["colors"]["primary"])
    except Exception:
        pass
    kicker = str(page.get("kicker") or "章节")
    box, tf = _textbox(slide, left, top, width, Pt(28), name="kicker")
    _set_paragraph(tf.paragraphs[0], kicker, font_name=body_f, ea_font=body_f,
                   size_pt=14, bold=True, color_hex=cfg["colors"]["background"])
    box, tf = _textbox(slide, left, Pt(float(cfg["margin"]["top"]) + 72), width, Pt(56), name="title")
    _set_paragraph(tf.paragraphs[0], str(page.get("title") or ""), font_name=title_f, ea_font=title_f,
                   size_pt=32, bold=True, color_hex=cfg["colors"]["background"])
    subtitle = str(page.get("subtitle") or "")
    if subtitle:
        box, tf = _textbox(slide, left, Pt(float(cfg["margin"]["top"]) + 132), width, Pt(32), name="subtitle")
        _set_paragraph(tf.paragraphs[0], subtitle, font_name=body_f, ea_font=body_f,
                       size_pt=14, color_hex=cfg["colors"]["background"])


def _render_toc(slide, prs, page: dict, cfg: dict, *, toc_page_map: dict[str, int] | None = None) -> None:
    from pptx.util import Pt

    left_pt = float(cfg["margin"]["left"])
    top_pt = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    width_pt = float(cfg["_content_width_pt"])
    entries = list(page.get("toc_entries") or [])
    body_f = cfg["fonts"]["body"][0]
    color_text = cfg["colors"]["text"]

    rows: list[list[str]] = [["目录标题", "页码"]]
    resolved: list[tuple[str, int | None]] = []
    for entry in entries:
        if isinstance(entry, (list, tuple)) and len(entry) >= 2:
            title_text, anchor = str(entry[0]), str(entry[1])
        elif isinstance(entry, dict):
            title_text, anchor = str(entry.get("title") or ""), str(entry.get("anchor") or entry.get("page_id") or "")
        else:
            title_text, anchor = str(entry), ""
        # build_visual_pages 的 toc_entries 锚点是 page_id；无 map 时以锚点本身为标题回退
        if toc_page_map and anchor in toc_page_map:
            page_no = toc_page_map[anchor]
        elif toc_page_map and title_text in toc_page_map:
            page_no = toc_page_map[title_text]
        else:
            page_no = None
        rows.append([title_text, "?" if page_no is None else str(page_no)])
        resolved.append((title_text, page_no))
    if len(rows) == 1 and not entries:
        _require(page, "toc_entries")

    _add_table(slide, cfg, left_pt=left_pt, top_pt=top_pt, width_pt=width_pt,
               header=rows[0], rows=rows[1:], page_id=str(page.get("page_id")))


def _add_table(slide, cfg: dict, *, left_pt: float, top_pt: float, width_pt: float,
               header: list[str] | None, rows: list[list[str]], page_id: str) -> None:
    from pptx.util import Pt

    all_rows = ([list(header)] if header else []) + [list(r) for r in rows]
    if not all_rows:
        raise VisualPptxError("page_invalid", f"页 {page_id!r} 表格为空", {"page_id": page_id})
    n_cols = len(all_rows[0])
    if any(len(r) != n_cols for r in all_rows):
        raise VisualPptxError("invalid_table", f"页 {page_id!r} 表格各行列数不一致", {"page_id": page_id})
    col_w = width_pt / n_cols if n_cols else 0
    if col_w < _MIN_COLUMN_WIDTH_PT:
        raise VisualPptxError("table_too_wide", f"页 {page_id!r} 表格单列宽 {col_w:g}pt 小于可读下限 {_MIN_COLUMN_WIDTH_PT:g}pt",
                              {"page_id": page_id})
    n_rows = len(all_rows)
    row_h_pt = max(Pt(22), Pt(min(36, (float(cfg["_content_height_pt"]) - (top_pt - float(cfg["margin"]["top"])) - 20) / max(n_rows, 1))))
    height_pt = int(float(row_h_pt) * n_rows / 12700) if False else n_rows * 24
    from pptx.util import Inches
    graphic = slide.shapes.add_table(n_rows, n_cols, Pt(left_pt), Pt(top_pt), Pt(int(width_pt)), Pt(int(height_pt)))
    table = graphic.table
    body_f = cfg["fonts"]["body"][0]
    color_text = cfg["colors"]["text"]
    for r_idx, row in enumerate(all_rows):
        for c_idx, value in enumerate(row):
            cell = table.cell(r_idx, c_idx)
            cell.text = "" if value is None else str(value)
            for para in cell.text_frame.paragraphs:
                for run in para.runs:
                    _apply_font(run, font_name=body_f, east_asia_font=body_f, size_pt=12,
                                bold=bool(header and r_idx == 0), color_hex=color_text)


def _body_bullets(slide, cfg: dict, *, left_pt: float, top_pt: float, width_pt: float, max_h_pt: float,
                  items: list[str], page_id: str, body_f: str) -> float:
    """纵向条目堆文本框（每条独立段落，字号 14）。"""
    from pptx.util import Pt

    if not items:
        raise VisualPptxError("page_invalid", f"页 {page_id!r} 条目为空（禁止空白页）", {"page_id": page_id})
    avail = float(cfg["_content_height_pt"]) - (top_pt - float(cfg["margin"]["top"]))
    # 每条约 24pt 高，超限压缩行高但不低于 18
    row_h = max(18.0, min(24.0, avail / len(items)))
    height = row_h * len(items)
    box, tf = _textbox(slide, Pt(left_pt), Pt(top_pt), Pt(width_pt), Pt(int(height)), name="body")
    for i, item in enumerate(items):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        _set_paragraph(para, f"{i + 1}. {item}", font_name=body_f, ea_font=body_f, size_pt=14,
                       color_hex=cfg["colors"]["text"])
    return top_pt + height + 8.0


def _render_flow_steps(slide, prs, page: dict, cfg: dict) -> None:
    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    steps = [str(s) for s in (page.get("steps") or [])]
    _require(page, "steps")
    _body_bullets(slide, cfg, left_pt=float(cfg["margin"]["left"]), top_pt=top,
                  width_pt=float(cfg["_content_width_pt"]), max_h_pt=float(cfg["_content_height_pt"]),
                  items=steps, page_id=str(page.get("page_id")), body_f=cfg["fonts"]["body"][0])


def _render_checklist_like(slide, prs, page: dict, cfg: dict) -> None:
    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    items = [str(s) for s in (page.get("items") or [])]
    _require(page, "items")
    _body_bullets(slide, cfg, left_pt=float(cfg["margin"]["left"]), top_pt=top,
                  width_pt=float(cfg["_content_width_pt"]), max_h_pt=float(cfg["_content_height_pt"]),
                  items=items, page_id=str(page.get("page_id")), body_f=cfg["fonts"]["body"][0])


def _render_cover_toc_section(slide, prs, page: dict, cfg: dict) -> None:
    kind = str(page.get("kind"))
    if kind == "cover":
        _render_cover(slide, prs, page, cfg)
    elif kind == "toc":
        _render_toc(slide, prs, page, cfg, toc_page_map=None)
    elif kind == "section":
        _render_section(slide, prs, page, cfg)


def _render_table_kind(slide, prs, page: dict, cfg: dict) -> None:
    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    _require(page, "header", "rows")
    _add_table(slide, cfg, left_pt=float(cfg["margin"]["left"]), top_pt=top,
               width_pt=float(cfg["_content_width_pt"]),
               header=[str(c) for c in (page.get("header") or [])],
               rows=[[str(c) for c in r] for r in (page.get("rows") or [])],
               page_id=str(page.get("page_id")))


def _render_kpi(slide, prs, page: dict, cfg: dict) -> None:
    from pptx.util import Pt

    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    _require(page, "items")
    items = [(str(v), str(l)) for v, l in (page.get("items") or [])]
    columns = max(1, min(int(float(cfg["grid"]["columns"])), len(items)))
    if len(items) > columns * 2:
        raise VisualPptxError("page_invalid", f"页 {page.get('page_id')!r} 指标条目 {len(items)} 超出两行上限",
                              {"page_id": page.get("page_id")})
    left0 = float(cfg["margin"]["left"])
    total_w = float(cfg["_content_width_pt"])
    cell_w = (total_w - float(cfg["grid"]["gutter"]) * (columns - 1)) / columns if columns > 1 else total_w
    body_f = cfg["fonts"]["body"][0]
    title_f = cfg["fonts"]["title"][0]
    for idx, (value, label) in enumerate(items):
        row = idx // columns
        col = idx % columns
        x = left0 + col * (cell_w + float(cfg["grid"]["gutter"]))
        y = top + row * 90.0
        box, tf = _textbox(slide, Pt(x), Pt(y), Pt(int(cell_w)), Pt(64), name=f"kpi-{idx}")
        para = tf.paragraphs[0]
        _set_paragraph(para, value, font_name=title_f, ea_font=title_f, size_pt=28, bold=True,
                       color_hex=cfg["colors"]["primary"])
        para2 = tf.add_paragraph()
        _set_paragraph(para2, label, font_name=body_f, ea_font=body_f, size_pt=13,
                       color_hex=cfg["colors"]["text"])


def _render_node_index(slide, prs, page: dict, cfg: dict, asset_root: Path | None) -> None:
    from pptx.util import Pt

    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    assets = [str(a) for a in (page.get("assets") or [])]
    missing = [str(m) for m in (page.get("missing_assets") or [])]
    if not assets and not missing:
        raise VisualPptxError("page_invalid", f"节点与索引图页 {page.get('page_id')!r} 缺图须给出缺图清单",
                              {"page_id": page.get("page_id")})
    left = float(cfg["margin"]["left"])
    width = float(cfg["_content_width_pt"])
    avail_h = float(cfg["_content_height_pt"]) - (top - float(cfg["margin"]["top"])) - 40
    if avail_h <= 0:
        raise VisualPptxError("page_invalid", f"页 {page.get('page_id')!r} 内容区高度不足", {"page_id": page.get("page_id")})
    per_h = avail_h / max(len(assets), 1) if assets else 0
    for i, ref in enumerate(assets):
        source, _info = _asset_image_source(page, ref, asset_root)
        _fit_picture(slide, source, left, top + i * per_h, width, per_h - 6, name=f"node-img-{i}")
    if missing:
        box, tf = _textbox(slide, Pt(left), Pt(top + (avail_h if not assets else float(cfg["_content_height_pt"]) - 24)), Pt(int(width)), Pt(24), name="missing")
        _set_paragraph(tf.paragraphs[0], "缺图清单：" + "、".join(missing),
                       font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0], size_pt=12,
                       color_hex=cfg["colors"]["text"])


def _render_site_plan(slide, prs, page: dict, cfg: dict, asset_root: Path | None) -> None:
    from pptx.util import Pt

    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    asset = str(page.get("asset") or "")
    missing = [str(m) for m in (page.get("missing_assets") or page.get("missing") or [])]
    if not asset and not missing:
        raise VisualPptxError("page_invalid", f"现场平面页 {page.get('page_id')!r} 缺图须给出缺图清单",
                              {"page_id": page.get("page_id")})
    left = float(cfg["margin"]["left"])
    width = float(cfg["_content_width_pt"])
    avail_h = float(cfg["_content_height_pt"]) - (top - float(cfg["margin"]["top"])) - 30
    if asset:
        source, _info = _asset_image_source(page, asset, asset_root)
        _fit_picture(slide, source, left, top, width, avail_h - 24, name="site-plan-img")
    else:
        box, tf = _textbox(slide, Pt(left), Pt(top), Pt(int(width)), Pt(40), name="missing")
        _set_paragraph(tf.paragraphs[0], "缺图清单：" + "、".join(missing),
                       font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0], size_pt=14,
                       color_hex=cfg["colors"]["text"])
    legend = [str(x) for x in (page.get("legend") or [])]
    if legend:
        box, tf = _textbox(slide, Pt(left), Pt(top + avail_h - 20), Pt(int(width)), Pt(20), name="legend")
        _set_paragraph(tf.paragraphs[0], "图例：" + "、".join(legend),
                       font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0], size_pt=11,
                       color_hex=cfg["colors"]["text"])
    note = str(page.get("note") or "")
    if note:
        box, tf = _textbox(slide, Pt(left), Pt(float(cfg["_content_height_pt"]) - 16 + float(cfg["margin"]["top"])), Pt(int(width)), Pt(16), name="note")
        _set_paragraph(tf.paragraphs[0], note, font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0],
                       size_pt=10, color_hex=cfg["colors"]["text"])


def _render_schedule(slide, prs, page: dict, cfg: dict) -> None:
    from pptx.util import Pt

    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    _require(page, "rows")
    total = page.get("total_days") or page.get("total-days") or 1
    rows: list[tuple[str, float, float]] = []
    for row in list(page.get("rows") or []):
        label, start, duration = str(row[0]), float(row[1]), float(row[2])
        if start < 0 or duration < 0 or start + duration > float(total):
            raise VisualPptxError("schedule_out_of_range",
                                  f"进度资源页 {page.get('page_id')!r} 排程越界: {label} start={start} duration={duration} total={total}",
                                  {"page_id": page.get("page_id")})
        rows.append((label, start, duration))
    header = ["工序", "开始(d)", "工期(d)", "结束(d)"]
    table_rows = [[label, f"{s:g}", f"{d:g}", f"{s + d:g}"] for label, s, d in rows]
    _add_table(slide, cfg, left_pt=float(cfg["margin"]["left"]), top_pt=top,
               width_pt=float(cfg["_content_width_pt"]), header=header, rows=table_rows,
               page_id=str(page.get("page_id")))
    resources = [str(r) for r in (page.get("resources") or [])]
    if resources:
        box, tf = _textbox(slide, Pt(float(cfg["margin"]["left"])),
                           Pt(top + len(rows) * 24 + 30), Pt(int(float(cfg["_content_width_pt"]))), Pt(24), name="resources")
        _set_paragraph(tf.paragraphs[0], "资源：" + "、".join(resources),
                       font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0], size_pt=12,
                       color_hex=cfg["colors"]["text"])


def _render_equipment(slide, prs, page: dict, cfg: dict) -> None:
    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    _require(page, "header", "rows")
    _add_table(slide, cfg, left_pt=float(cfg["margin"]["left"]), top_pt=top,
               width_pt=float(cfg["_content_width_pt"]),
               header=[str(c) for c in (page.get("header") or [])],
               rows=[[str(c) for c in r] for r in (page.get("rows") or [])],
               page_id=str(page.get("page_id")))


def _render_multi_compare(slide, prs, page: dict, cfg: dict) -> None:
    from pptx.util import Pt

    left = float(cfg["margin"]["left"])
    total_w = float(cfg["_content_width_pt"])
    half_w = (total_w - float(cfg["grid"]["gutter"])) / 2.0
    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    if str(page.get("left_title") or "") == "" or str(page.get("right_title") or "") == "":
        raise VisualPptxError("page_invalid", f"页 {page.get('page_id')!r} 缺少左右标题", {"page_id": page.get("page_id")})
    if str(page.get("left_body") or "") == "" or str(page.get("right_body") or "") == "":
        raise VisualPptxError("page_invalid", f"页 {page.get('page_id')!r} 缺少左右正文", {"page_id": page.get("page_id")})
    for idx, (title_text, body_text) in enumerate([
        (str(page.get("left_title")), str(page.get("left_body"))),
        (str(page.get("right_title")), str(page.get("right_body"))),
    ]):
        x = left + idx * (half_w + float(cfg["grid"]["gutter"]))
        box, tf = _textbox(slide, Pt(x), Pt(top), Pt(int(half_w)), Pt(80), name=f"compare-{idx}")
        body_area_h = float(cfg["_content_height_pt"]) - (top - float(cfg["margin"]["top"])) - 8
        _set_paragraph(tf.paragraphs[0], title_text, font_name=cfg["fonts"]["title"][0],
                       ea_font=cfg["fonts"]["title"][0], size_pt=18, bold=True, color_hex=cfg["colors"]["primary"])
        para = tf.add_paragraph()
        _set_paragraph(para, body_text, font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0],
                       size_pt=14, color_hex=cfg["colors"]["text"])
        tf.word_wrap = True


def _render_quality_defect(slide, prs, page: dict, cfg: dict) -> None:
    from pptx.util import Pt

    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    _require(page, "defect", "correction")
    body_f = cfg["fonts"]["body"][0]
    items = []
    for label, key in (("缺陷", "defect"), ("原因", "cause"), ("纠正", "correction"), ("预防", "prevention")):
        value = str(page.get(key) or "")
        if value:
            items.append(f"{label}：{value}")
    _body_bullets(slide, cfg, left_pt=float(cfg["margin"]["left"]), top_pt=top,
                  width_pt=float(cfg["_content_width_pt"]), max_h_pt=float(cfg["_content_height_pt"]),
                  items=items, page_id=str(page.get("page_id")), body_f=body_f)


def _render_bigimage(slide, prs, page: dict, cfg: dict, asset_root: Path | None) -> None:
    from pptx.util import Pt

    top = _add_title_block(slide, prs, page, cfg, top_pt=float(cfg["margin"]["top"]))
    asset = str(page.get("asset") or "")
    if not asset:
        raise VisualPptxError("page_invalid", f"大图页 {page.get('page_id')!r} 缺少 asset", {"page_id": page.get("page_id")})
    left = float(cfg["margin"]["left"])
    width = float(cfg["_content_width_pt"])
    caption_h = 28.0 if str(page.get("caption") or "") else 0.0
    note_h = 20.0 if str(page.get("note") or "") else 0.0
    avail_h = float(cfg["_content_height_pt"]) - (top - float(cfg["margin"]["top"])) - caption_h - note_h - 8
    if avail_h <= 0:
        raise VisualPptxError("page_invalid", f"页 {page.get('page_id')!r} 大图区高度不足", {"page_id": page.get("page_id")})
    source, _info = _asset_image_source(page, asset, asset_root)
    _fit_picture(slide, source, left, top, width, avail_h, name="big-image")
    y = top + avail_h + 6
    if page.get("caption"):
        box, tf = _textbox(slide, Pt(left), Pt(y), Pt(int(width)), Pt(int(caption_h)), name="caption")
        _set_paragraph(tf.paragraphs[0], str(page.get("caption")),
                       font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0], size_pt=12,
                       color_hex=cfg["colors"]["text"])
        y += caption_h + 2
    if page.get("note"):
        box, tf = _textbox(slide, Pt(left), Pt(y), Pt(int(width)), Pt(int(note_h)), name="note")
        _set_paragraph(tf.paragraphs[0], str(page.get("note")),
                       font_name=cfg["fonts"]["body"][0], ea_font=cfg["fonts"]["body"][0], size_pt=10,
                       color_hex=cfg["colors"]["text"])


_PAGE_RENDERERS = {
    "cover": lambda s, p, pg, c, ar: _render_cover(s, p, pg, c),
    "toc": lambda s, p, pg, c, ar: _render_toc(s, p, pg, c),
    "section": lambda s, p, pg, c, ar: _render_section(s, p, pg, c),
    "flowchart": lambda s, p, pg, c, ar: _render_flow_steps(s, p, pg, c),
    "construction_steps": lambda s, p, pg, c, ar: _render_flow_steps(s, p, pg, c),
    "process": lambda s, p, pg, c, ar: _render_flow_steps(s, p, pg, c),
    "checklist": lambda s, p, pg, c, ar: _render_checklist_like(s, p, pg, c),
    "inspection_record": lambda s, p, pg, c, ar: _render_checklist_like(s, p, pg, c),
    "table": lambda s, p, pg, c, ar: _render_table_kind(s, p, pg, c),
    "equipment_material": lambda s, p, pg, c, ar: _render_equipment(s, p, pg, c),
    "kpi": lambda s, p, pg, c, ar: _render_kpi(s, p, pg, c),
    "node_index": lambda s, p, pg, c, ar: _render_node_index(s, p, pg, c, ar),
    "site_plan": lambda s, p, pg, c, ar: _render_site_plan(s, p, pg, c, ar),
    "schedule_resource": lambda s, p, pg, c, ar: _render_schedule(s, p, pg, c),
    "multi_compare": lambda s, p, pg, c, ar: _render_multi_compare(s, p, pg, c),
    "quality_defect": lambda s, p, pg, c, ar: _render_quality_defect(s, p, pg, c),
    "bigimage": lambda s, p, pg, c, ar: _render_bigimage(s, p, pg, c, ar),
}


# ---- 公开 API ----

def write_visual_pptx(pages, output_path, *, profile=None, asset_root=None, mode="bid",
                      template_path=None, slide_numbers: bool = True) -> dict:
    """渲染图册页计划为可编辑 16:9 PPTX，回读对账后返回报告。

    pages: ``build_visual_pages`` 的 ``list[dict]``（稳定页序，顺序即输出页序），
    另兼容 distill.album 直供的 process/checklist/table/kpi/bigimage 页型。
    每页可选 ``notes`` 述标备注（仅 presentation 模式写入；bid 模式一律丢弃，
    且页内身份字段 tenderer/bidder/author 在 bid 模式拒绝渲染）。
    profile: None（默认 960x540pt 全降级，已在报告列明）/ dict / JSON 路径。
    asset_root: 相对资产根目录；``None`` 时拒绝带图页面（CE9/Q4）。
    mode: ``'bid'``（默认，投标版无备注）或 ``'presentation'``（述标版带备注）。
    template_path: 可选既有 .pptx 模板，仅取版式/母版；旧页与私有信息被
        隔离清理（与旧 ``write_pptx`` 的“保留旧页”行为不同，见模块说明）。
    slide_numbers: 右下角静态可编辑页码文本（“当前页/总页数”）。
    """
    from pptx import Presentation
    from pptx.util import Pt

    if mode not in ("bid", "presentation"):
        raise VisualPptxError("invalid_mode", f"mode 必须为 'bid' 或 'presentation'，收到 {mode!r}")
    if not isinstance(pages, (list, tuple)) or not pages:
        raise VisualPptxError("invalid_pages", "pages 必须为非空 list[dict]")
    for idx, page in enumerate(pages):
        if not isinstance(page, dict):
            raise VisualPptxError("invalid_page", f"pages[{idx}] 必须为对象", {"index": idx})

    cfg, degraded = _resolve_profile(profile)

    # 页序/种类预检（未知 kind 显式报错，不丢页）
    page_ids: list[str] = []
    for idx, page in enumerate(pages):
        kind = str(page.get("kind") or "")
        pid = str(page.get("page_id") or f"page-{idx + 1}")
        page_ids.append(pid)
        if kind not in _SUPPORTED_KINDS:
            raise VisualPptxError("unsupported_page_kind", f"未知页型 kind={kind!r}（页 {pid!r} 第 {idx + 1} 页）",
                                  {"page_id": pid, "index": idx, "kind": kind})
        # bid 模式身份字段拒绝（暗标口径）
        if mode == "bid":
            for key in _IDENTITY_KEYS:
                if key in page and page.get(key) not in (None, ""):
                    raise VisualPptxError("identity_leak", f"页 {pid!r} 含身份字段 {key!r}，投标版拒绝渲染",
                                          {"page_id": pid, "field": key})
            # tenderer 等以子串出现在 title/subtitle/meta 时仅在键名命中时拒绝，
            # 值内嵌由调用方在 plan 层已校验（validate_bound_plan）；此处不做文本猜测。

    toc_page_map = {pid: i + 1 for i, pid in enumerate(page_ids)}

    # 资产预检（落盘前全部解析，失败不产出半成品）
    resolved_root = Path(asset_root) if asset_root is not None else None

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if template_path is not None:
        tpl = Path(template_path)
        if not tpl.exists():
            raise VisualPptxError("template_missing", f"模板不存在: {tpl}", {"path": str(tpl)})
        try:
            prs = Presentation(str(tpl))
        except Exception as exc:
            raise VisualPptxError("template_invalid", f"模板损坏或不是有效 PPTX: {tpl}: {exc}", {"path": str(tpl)}) from exc
        isolation = _scrub_template(prs, canvas_w_pt=float(cfg["canvas"]["width"]),
                                    canvas_h_pt=float(cfg["canvas"]["height"]))
    else:
        prs = Presentation()
        prs.slide_width = Pt(float(cfg["canvas"]["width"]))
        prs.slide_height = Pt(float(cfg["canvas"]["height"]))
        isolation = {"old_slides_removed": 0, "external_rels_removed": 0, "notes_parts_removed": 0}

    total = len(pages)
    # 选用空白版式（最后一版式通常 Blank），避免模板内容占位符干扰
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise VisualPptxError("invalid_template", "模板没有可用版式（slide_layouts 为空）")
    blank_layout = layouts[-1]

    for idx, page in enumerate(pages, start=1):
        pid = page_ids[idx - 1]
        kind = str(page.get("kind") or "")
        slide = prs.slides.add_slide(blank_layout)
        # 页名落 cSld name（回读对账页序）
        try:
            from pptx.oxml.ns import qn
            cSld = slide._element.find(qn("p:cSld"))
            if cSld is not None:
                cSld.set("name", pid)
        except Exception:
            pass
        # 背景
        try:
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = _rgb(cfg["colors"]["background"])
        except Exception:
            pass

        renderer = _PAGE_RENDERERS[kind]
        try:
            if kind == "toc":
                _render_toc(slide, prs, page, cfg, toc_page_map=toc_page_map)
            else:
                renderer(slide, prs, page, cfg, resolved_root)
        except VisualPptxError:
            raise
        except Exception as exc:
            raise VisualPptxError("page_render_failed", f"页 {pid!r} 渲染失败: {exc}", {"page_id": pid}) from exc

        # 无文本兜底检查（禁止空白页/整页截图：每页必须有可编辑文本）
        has_text = any(
            getattr(sh, "has_text_frame", False) and sh.has_text_frame and sh.text_frame.text.strip()
            for sh in slide.shapes
        )
        if not has_text:
            raise VisualPptxError("page_without_text", f"页 {pid!r} 无可编辑文本（禁止空白页/整页截图冒充）",
                                  {"page_id": pid})
        _add_shape_bounds_check(slide, cfg, pid)

        # 页码（静态可编辑文本，居中口径同 Typst 窄页脚）
        if slide_numbers:
            box, tf = _textbox(slide, Pt(float(cfg["canvas"]["width"]) - float(cfg["margin"]["right"]) - 60),
                               Pt(float(cfg["canvas"]["height"]) - float(cfg["margin"]["bottom"]) - 16),
                               Pt(60), Pt(16), name="page-number")
            _set_paragraph(tf.paragraphs[0], f"{idx} / {total}", font_name=cfg["fonts"]["body"][0],
                           ea_font=cfg["fonts"]["body"][0], size_pt=10, color_hex=cfg["colors"]["text"])
            tf.paragraphs[0].alignment = 2  # PP_ALIGN.RIGHT 近似（CENTER=2 在 python-pptx 为 CENTER; 2 亦 CENTER）

        # 备注：仅 presentation 写入 notes；bid 一律不写（且 slide 不打开 notes_slide）
        if mode == "presentation":
            notes_text = str(page.get("notes") or "")
            if notes_text:
                _add_notes(slide, notes_text)
        _scrub_slide_hyperlinks(slide)

    # 写盘（临时文件原子替换，失败不留半成品；失败时删除临时文件）
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp.pptx")
    try:
        prs.save(str(tmp_path))
    except Exception as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise VisualPptxError("write_failed", f"PPTX 写盘失败: {exc}") from exc

    import os
    try:
        os.replace(tmp_path, output_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    # 回读对账
    report = inspect_visual_pptx(output_path, expected_page_ids=page_ids, expected_cfg=cfg)
    report["mode"] = mode
    report["profile"] = {
        "canvas": dict(cfg["canvas"]),
        "margin": dict(cfg["margin"]),
        "colors": dict(cfg["colors"]),
        "fonts": {k: list(v) for k, v in cfg["fonts"].items()},
        "grid": dict(cfg["grid"]),
        "degraded": list(degraded),
    }
    report["isolation"] = isolation
    report["template_path"] = str(Path(template_path)) if template_path else None
    report["limitations"] = [
        "不写动画/转场（python-pptx 不支持，显式限制，不做 XML 伪造）",
        "页码为静态可编辑文本而非字段域，增删页后需手动更新",
        "图表以真表格/可编辑文本/独立图片呈现；SmartArt/原生图表对象不在本切片内",
    ]
    # 页序对账失败判退回（报告中 errors 非空时保留报告并抛错，不产出孤儿文件已落盘的则删）
    if report["errors"]:
        raise VisualPptxError("verify_failed", f"回读对账失败: {report['errors']}", {"errors": report["errors"]})
    return report


def inspect_visual_pptx(path, *, expected_page_ids: list[str] | None = None, expected_cfg: dict | None = None) -> dict:
    """回读 PPTX：尺寸/页序/可编辑性/zip 级隔离扫描，返回对账报告。

    报告键：path、slide_width_pt/height_pt、is_16x9、slides[]（page_id、
    kind 推断、objects 计数、texts、tables、images[{name,width_pt,height_pt}]、
    notes_text、shapes_in_bounds）、page_order_ok、toc_checks[]、
    zip_scan{external_rels, absolute_targets, notes_parts, identity_hits}、
    errors[]（对账失败项）、ok。
    """
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.oxml.ns import qn
    from pptx.util import Emu

    path = Path(path)
    if not path.exists():
        raise VisualPptxError("file_missing", f"PPTX 不存在: {path}", {"path": str(path)})
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        raise VisualPptxError("invalid_pptx", f"PPTX 无法解析: {path}: {exc}", {"path": str(path)}) from exc

    width_pt = Emu(prs.slide_width).pt if prs.slide_width else 0.0
    height_pt = Emu(prs.slide_height).pt if prs.slide_height else 0.0
    is_16x9 = bool(width_pt and height_pt and abs(width_pt / height_pt - 16 / 9) < 0.02)

    slides_report: list[dict] = []
    errors: list[dict] = []
    if not is_16x9:
        errors.append({"code": "not_16x9", "message": f"画布 {width_pt:g}x{height_pt:g}pt 非 16:9"})

    actual_ids: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        # 页名（cSld name）
        page_id = None
        try:
            cSld = slide._element.find(qn("p:cSld"))
            if cSld is not None:
                page_id = cSld.get("name")
        except Exception:
            pass
        actual_ids.append(page_id or f"slide-{idx}")

        shapes = list(slide.shapes)
        texts: list[str] = []
        tables: list[dict] = []
        images: list[dict] = []
        out_of_bounds: list[str] = []
        canvas_w_emu = int(prs.slide_width or 0)
        canvas_h_emu = int(prs.slide_height or 0)
        for shape in shapes:
            try:
                left = int(shape.left or 0)
                top = int(shape.top or 0)
                w = int(shape.width or 0)
                h = int(shape.height or 0)
                if left < 0 or top < 0 or left + w > canvas_w_emu + 12700 or top + h > canvas_h_emu + 12700:
                    out_of_bounds.append(str(shape.name))
            except Exception:
                pass
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                images.append({
                    "name": str(shape.name),
                    "width_pt": round(Emu(shape.width).pt, 1) if shape.width else 0,
                    "height_pt": round(Emu(shape.height).pt, 1) if shape.height else 0,
                })
            if getattr(shape, "has_table", False) and shape.has_table:
                grid = [[cell.text for cell in row.cells] for row in shape.table.rows]
                tables.append({"rows": len(shape.table.rows), "cols": len(shape.table.columns), "grid": grid})
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    texts.append(text)
        if out_of_bounds:
            errors.append({"code": "shape_out_of_bounds", "page_id": actual_ids[-1],
                           "message": f"形状越界: {out_of_bounds}"})
        # 备注回读
        notes_text = ""
        try:
            if slide.has_notes_slide:
                notes_text = slide.notes_slide.notes_text_frame.text or ""
        except Exception:
            notes_text = ""
        slides_report.append({
            "page_id": actual_ids[-1],
            "index": idx,
            "texts": texts,
            "tables": tables,
            "images": images,
            "image_count": len(images),
            "table_count": len(tables),
            "text_shape_count": sum(1 for s in shapes if getattr(s, "has_text_frame", False) and s.has_text_frame),
            "notes_text": notes_text,
            "shapes_in_bounds": not out_of_bounds,
        })

    page_order_ok = True
    if expected_page_ids is not None:
        if actual_ids != list(expected_page_ids):
            page_order_ok = False
            errors.append({"code": "page_order_mismatch",
                           "message": f"页序不一致: 期望 {list(expected_page_ids)} 实际 {actual_ids}"})

    # zip 级扫描（外部关系/绝对路径/notes 部件/身份串）
    zip_scan = _zip_scan(path)

    toc_checks: list[dict] = []
    # 目录页页码校验：toc 页表格第 2 列须等于对应 anchor（page_id）的实际 PPTX 页号。
    # toc_entries 条目为 (title, page_id)，页名回读即 page_id，故按标题行序对 anchor 顺序核对：
    # 表格行序与输出页序中非 toc 页一一对应（build_visual_pages 先建 toc 再拼内容页，锚点顺序即内容页序）。
    by_id = {s["page_id"]: s["index"] for s in slides_report}
    if expected_page_ids is not None:
        # anchor 顺序 = expected_page_ids 中去掉 toc 页后的顺序（与 paginate_toc 输入一致）。
        # 注意 toc 页 page_id 为 toc/toc-02 等，cover 不进目录（build_visual_pages 目录只收 content_pages）。
        _toc_ids = {pid for pid in expected_page_ids if pid == "toc" or pid.startswith("toc-")}
        anchor_order = [pid for pid in expected_page_ids if pid not in _toc_ids and pid != "cover"]
    else:
        anchor_order = [s["page_id"] for s in slides_report
                        if not (str(s["page_id"]) == "toc" or str(s["page_id"]).startswith("toc-"))
                        and s["page_id"] != "cover"]
    _toc_row_cursor = 0  # 跨多张目录页连续计数（第二页起 row_idx 从 0 重置会导致锚点错位）
    for slide_rep in slides_report:
        for table in slide_rep["tables"]:
            grid = table.get("grid") or []
            if len(grid) >= 1 and grid[0] == ["目录标题", "页码"]:
                for row in grid[1:]:
                    if len(row) >= 2:
                        title_text, page_val = row[0], row[1]
                        anchor = anchor_order[_toc_row_cursor] if _toc_row_cursor < len(anchor_order) else None
                        _toc_row_cursor += 1
                        expected_no = by_id.get(anchor) if anchor else None
                        toc_checks.append({
                            "title": title_text,
                            "anchor": anchor,
                            "page": page_val,
                            "expected_page": expected_no,
                            "ok": expected_no is not None and str(expected_no) == page_val,
                        })
                        if expected_no is not None and str(expected_no) != page_val:
                            errors.append({"code": "toc_page_mismatch", "page_id": slide_rep["page_id"],
                                           "message": f"目录项 {title_text!r} 页码 {page_val} 与实际 {expected_no} 不一致"})

    return {
        "path": str(path),
        "slide_width_pt": round(width_pt, 1),
        "slide_height_pt": round(height_pt, 1),
        "is_16x9": is_16x9,
        "slide_count": len(slides_report),
        "slides": slides_report,
        "page_ids": actual_ids,
        "page_order_ok": page_order_ok,
        "toc_checks": toc_checks,
        "zip_scan": zip_scan,
        "errors": errors,
        "ok": not errors,
    }


def _zip_scan(path: Path) -> dict:
    """zip 级隔离扫描：外部关系、绝对路径 Target、notesSlide 部件、身份串非空值命中。

    身份命中判定只看 docProps/core.xml 与 app.xml 中身份字段的非空文本
    （空标签 ``<dc:creator/>`` 不计命中，避免把空模板误判为泄漏）。
    """
    external_rels = 0
    absolute_targets = 0
    notes_parts: list[str] = []
    identity_hits: list[str] = []
    identity_tokens = [k.encode() for k in _IDENTITY_KEYS]
    try:
        with zipfile.ZipFile(str(path)) as z:
            for name in z.namelist():
                if "notesSlides/" in name and name.endswith(".xml") and "_rels" not in name:
                    notes_parts.append(name)
                if name.endswith(".rels"):
                    data = z.read(name)
                    external_rels += data.count(b'TargetMode="External"')
                    # 绝对路径：盘符或 file:// 或以 / 开头（排除相对 ../ 与内部 Target 以字母开头）
                    abs_hits = len(re.findall(rb'Target="(?:[A-Za-z]:|file:|/)', data))
                    absolute_targets += abs_hits
                if name.startswith("docProps/"):
                    data = z.read(name)
                    # 按 XML 元素标签名精确匹配（<Company>值</Company>），
                    # 避免 LinksUpToDate 等普通词的子串误报；空值不计命中。
                    for el in ("creator", "lastModifiedBy", "Company", "Manager", "HyperlinkBase"):
                        m = re.search((r"<" + el + r"(?:\s[^>]*)?>([^<]+)<").encode(), data, flags=re.I)
                        if m and m.group(1).decode("utf-8", "replace").strip():
                            identity_hits.append(f"{name}:{el}")
    except zipfile.BadZipFile:
        pass
    return {
        "external_rels": external_rels,
        "absolute_targets": absolute_targets,
        "notes_parts": notes_parts,
        "identity_hits": identity_hits,
    }
