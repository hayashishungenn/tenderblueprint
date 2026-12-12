"""PPTX 结构提取（S22b）：页标题、形状、图片、图注、表格与画布尺寸。

只读解析（python-pptx），不执行动画/宏/外部链接；形状文本只作
普通文本原样保留。坐标统一换算为厘米（保留 EMU 原值于 summary）。

- 页标题 -> ``heading`` 块；普通文本形状段落 -> ``paragraph``；
  位于图片正下方或以「图/表+编号」开头的文本 -> ``caption`` 并记
  ``related_picture_shape_id``；
- 整页位图（单图覆盖 >=90% 画布）标 ``whole_page_image_pending``，
  需人工核对图内文字，本批不做 OCR、不臆测内容；
- 述标演示与图册分开记录：仅按文件名与页面构成给 ``hint``
  （presentation/album/unknown），不认定文件用途，依据写进 summary。
"""

from __future__ import annotations

import re
from pathlib import Path

from .blocks import make_block
from .sources import EXTRACTOR_VERSION, DistillError, resolve_or_validate_source

_CAPTION_RE = re.compile(r"^(图|表)\s*[0-9一二三四五六七八九十]+(?:[.\-—][0-9]+)*")
_PICTURE_TYPE = 13


def _cm(value) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value.cm), 2)
    except Exception:  # noqa: BLE001
        return None


def _bbox_cm(shape) -> dict | None:
    left, top = _cm(getattr(shape, "left", None)), _cm(getattr(shape, "top", None))
    width, height = _cm(getattr(shape, "width", None)), _cm(getattr(shape, "height", None))
    if left is None and top is None and width is None and height is None:
        return None
    return {"left": left, "top": top, "width": width, "height": height}


def _walk_shapes(shapes):
    """递归展开组合形状，产出叶子形状（保持文档顺序）。"""
    for shape in shapes:
        if shape.shape_type == 6:  # GROUP
            yield from _walk_shapes(shape.shapes)
        else:
            yield shape


def _safe_int(value) -> int | None:
    """畸形尺寸/类型转 int 时降级为 None，不崩整篇（S22e P2-6）。"""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _is_picture(shape) -> bool:
    if _safe_int(shape.shape_type or 0) == _PICTURE_TYPE:
        return True
    try:
        _ = shape.image
        return True
    except Exception:  # noqa: BLE001
        return False


def _document_hint(path: Path) -> str:
    name = path.name
    if any(k in name for k in ("述标", "演示")):
        return "presentation"
    if "图册" in name:
        return "album"
    return "unknown"


def extract_pptx(path: Path | str, root: Path | str | None = None, source: dict | None = None) -> dict:
    """提取 PPTX 结构，返回 {status, blocks, summary, source}。"""
    try:
        from pptx import Presentation
    except ImportError as exc:  # pragma: no cover - 环境缺可选依赖
        raise DistillError(
            "backend_missing",
            f"缺少可选后端 python-pptx，无法提取 PPTX 结构: {exc}；请安装 uv sync --all-extras",
        ) from exc

    target = Path(path)
    record = resolve_or_validate_source(target, root=root, source=source)
    base = {
        "source_id": record["source_id"],
        "path": record["path"],
        "format": "pptx",
        "extractor_version": EXTRACTOR_VERSION,
        "source": record,
    }
    empty_summary = {
        "slides": 0,
        "shapes": 0,
        "images": 0,
        "tables": 0,
        "captions": 0,
        "whole_page_image_slides": [],
        "slide_roles": [],
        "document_role_hint": _document_hint(target),
        "canvas_cm": {"width": None, "height": None},
        "canvas_emu": {"width": None, "height": None},
    }
    try:
        prs = Presentation(str(target))
    except Exception as exc:  # noqa: BLE001
        return {**base, "status": "unparseable", "error": f"PPTX 打开失败（{type(exc).__name__}）", "blocks": [], "summary": empty_summary}

    canvas_w_cm = _cm(prs.slide_width)
    canvas_h_cm = _cm(prs.slide_height)
    canvas_w_emu = _safe_int(prs.slide_width) if prs.slide_width else None
    canvas_h_emu = _safe_int(prs.slide_height) if prs.slide_height else None
    canvas_area = (canvas_w_cm or 0) * (canvas_h_cm or 0) or 1.0

    blocks: list[dict] = []
    slide_roles: list[dict] = []
    whole_page_slides: list[int] = []
    shape_total = 0
    image_total = 0
    table_total = 0
    caption_total = 0

    for slide_idx, slide in enumerate(prs.slides, 1):
        shapes = list(_walk_shapes(slide.shapes))
        shape_total += len(shapes)
        title_shape = None
        try:
            title_shape = slide.shapes.title
        except Exception:  # noqa: BLE001
            title_shape = None
        title_id = title_shape.shape_id if title_shape is not None else None

        pictures: list[dict] = []
        for shape in shapes:
            if _is_picture(shape):
                bbox = _bbox_cm(shape)
                area_ratio = 0.0
                if bbox and bbox.get("width") and bbox.get("height"):
                    area_ratio = (bbox["width"] * bbox["height"]) / canvas_area
                pictures.append({"shape": shape, "bbox": bbox, "area_ratio": area_ratio})
        whole_page = len(pictures) == 1 and pictures[0]["area_ratio"] >= 0.9
        if whole_page:
            whole_page_slides.append(slide_idx)

        if title_shape is not None and getattr(title_shape, "has_text_frame", False):
            title_text = title_shape.text_frame.text.strip()
            if title_text:
                blocks.append(
                    make_block(
                        block_id=f"pptx-s{slide_idx}-title",
                        locator={"slide": slide_idx, "shape_id": title_shape.shape_id, "bbox_cm": _bbox_cm(title_shape)},
                        kind="heading",
                        text=title_text,
                        shape_name=title_shape.name,
                    )
                )

        for shape in shapes:
            if title_id is not None and shape.shape_id == title_id:
                continue
            bbox = _bbox_cm(shape)
            locator = {"slide": slide_idx, "shape_id": shape.shape_id, "bbox_cm": bbox}
            if _is_picture(shape):
                image_total += 1
                flags: list[str] = []
                content_type = None
                blob_size = None
                try:
                    content_type = shape.image.content_type
                    blob_size = len(shape.image.blob)
                except Exception:  # noqa: BLE001
                    flags.append("missing_image")
                if whole_page:
                    flags.append("whole_page_image_pending")
                shape_type_name = getattr(shape.shape_type, "name", str(shape.shape_type))
                blocks.append(
                    make_block(
                        block_id=f"pptx-s{slide_idx}-shape{shape.shape_id}-img",
                        locator=locator,
                        kind="image",
                        text="",
                        flags=flags,
                        shape_name=shape.name,
                        shape_type=shape_type_name,
                        content_type=content_type,
                        blob_size=blob_size,
                        area_ratio=round(next((p["area_ratio"] for p in pictures if p["shape"] is shape), 0.0), 4),
                    )
                )
                continue
            if getattr(shape, "has_table", False) and shape.has_table:
                table_total += 1
                table = shape.table
                for r_idx, row in enumerate(table.rows):
                    cells = []
                    for c_idx, cell in enumerate(row.cells):
                        cells.append(
                            {
                                "col": c_idx,
                                "text": cell.text or "",
                                "is_merge_origin": bool(getattr(cell, "is_merge_origin", False)),
                            }
                        )
                    blocks.append(
                        make_block(
                            block_id=f"pptx-s{slide_idx}-shape{shape.shape_id}-r{r_idx}",
                            locator={**locator, "row": r_idx},
                            kind="table_row",
                            text=" | ".join(c["text"] for c in cells),
                            shape_name=shape.name,
                            cells=cells,
                            column_count=len(cells),
                        )
                    )
                continue
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                # 与最近的上方图片建立图注关系（正下方且横向重叠）。
                related_picture = None
                if bbox and bbox.get("top") is not None:
                    for pic in pictures:
                        pb = pic["bbox"]
                        if not pb or pb.get("top") is None or pb.get("height") is None:
                            continue
                        pic_bottom = pb["top"] + pb["height"]
                        x_overlap = not (
                            (bbox.get("left") or 0) > (pb.get("left") or 0) + (pb.get("width") or 0)
                            or (pb.get("left") or 0) > (bbox.get("left") or 0) + (bbox.get("width") or 0)
                        )
                        if bbox["top"] >= pic_bottom - 0.1 and x_overlap:
                            related_picture = pic["shape"].shape_id
                for p_idx, paragraph in enumerate(shape.text_frame.paragraphs):
                    text = "".join(run.text for run in paragraph.runs) or paragraph.text or ""
                    if not text.strip():
                        continue
                    is_caption = bool(_CAPTION_RE.match(text.strip())) or related_picture is not None
                    kind = "caption" if is_caption else "paragraph"
                    if kind == "caption":
                        caption_total += 1
                    blocks.append(
                        make_block(
                            block_id=f"pptx-s{slide_idx}-shape{shape.shape_id}-p{p_idx}",
                            locator=locator,
                            kind=kind,
                            text=text,
                            shape_name=shape.name,
                            related_picture_shape_id=related_picture if kind == "caption" else None,
                        )
                    )
                continue
            # 无文本非图片形状（装饰/连接线等）登记为 paragraph 空块便于计数定位。
            shape_type_name = getattr(shape.shape_type, "name", str(shape.shape_type))
            blocks.append(
                make_block(
                    block_id=f"pptx-s{slide_idx}-shape{shape.shape_id}",
                    locator=locator,
                    kind="paragraph",
                    text="",
                    shape_name=shape.name,
                    shape_type=shape_type_name,
                )
            )

        # 页面角色提示：只按构成给 hint，不认定用途。
        total_image_ratio = sum(p["area_ratio"] for p in pictures)
        if total_image_ratio > 0.5:
            hint, basis = "album_page", "图片面积占比超过画布一半"
        elif pictures == [] and title_id is not None:
            hint, basis = "presentation_page", "标题加文字、无图片"
        elif not pictures:
            hint, basis = "unknown", "无标题占位且无图片，构成不足以判断"
        else:
            hint, basis = "unknown", "图文混合，比例未达阈值"
        slide_roles.append({"slide": slide_idx, "hint": hint, "basis": basis})

    summary = {
        **empty_summary,
        "slides": len(slide_roles),
        "shapes": shape_total,
        "images": image_total,
        "tables": table_total,
        "captions": caption_total,
        "whole_page_image_slides": whole_page_slides,
        "slide_roles": slide_roles,
        "canvas_cm": {"width": canvas_w_cm, "height": canvas_h_cm},
        "canvas_emu": {"width": canvas_w_emu, "height": canvas_h_emu},
    }
    return {
        **base,
        "status": "ok",
        "blocks": blocks,
        "summary": summary,
        "notes": [
            "坐标为厘米（EMU 原值见 summary.canvas_emu）",
            "整页位图只标 pending，不做 OCR、不臆测图内文字",
            "述标/图册为构成提示（hint），不认定文件用途",
        ],
    }


__all__ = ["extract_pptx"]
