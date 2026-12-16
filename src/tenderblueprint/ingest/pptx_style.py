"""PPTX 页面几何统计与样式提取（S99 脱敏版；旧入口 extract_pptx_style 保留）。

职责：逐页流式统计画布、母版/版式继承、主题色、直写字号与字体、
图表/图片几何占比、页眉页脚占位符，并按匿名 ID 输出台账。
禁止读取或输出正文、图片像素、备注与演讲者笔记、源路径与外链；
所有错误文本脱敏，不含盘符、文件名与 URL。

主题色解析：读取主题 XML 中 clrScheme 的 srgbClr/sysClr，并对
tint/shade/lumMod/lumOff/satMod 做确定性变换；alpha 不影响显示色；
未知变换或 sysClr 无映射时标记 unverified，不断言精确等值。
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from .visual_profile import apply_color_transform, aspect_class, parse_hex_color

EMU_PER_PT = 12700.0
EMU_PER_CM = 360000.0
# 与契约 960×540 的容差：33.867cm 换算为 960.009pt，属容差内。
CANVAS_TOLERANCE_PT = 1.0

_THEME_SUFFIX_RE = re.compile(r"theme\d+\.xml$", re.IGNORECASE)
_PRES_RELPART_RE = re.compile(r"theme", re.IGNORECASE)


def _emu_to_pt(emu: object) -> float | None:
    if emu is None:
        return None
    try:
        return float(emu) / EMU_PER_PT
    except (TypeError, ValueError):
        return None


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _read_theme_colors(prs) -> tuple[dict[str, str], list[str]]:
    """解析首个主题部件的 clrScheme；返回 (色键→#RRGGBB, 标注)。"""
    package = getattr(prs, "part", None)
    package = getattr(package, "package", None)
    if package is None:
        return {}, ["theme_part_missing"]
    theme_part = None
    for part in package.iter_parts():
        if _THEME_SUFFIX_RE.search(str(part.partname)):
            theme_part = part
            break
    if theme_part is None:
        return {}, ["theme_part_missing"]
    try:
        root = ET.fromstring(theme_part.blob)
    except Exception:
        return {}, ["theme_xml_unparseable"]
    notes: list[str] = []
    colors: dict[str, str] = {}
    scheme = None
    for elem in root.iter():
        if _localname(elem.tag) == "clrScheme":
            scheme = elem
            break
    if scheme is None:
        return {}, ["clrScheme_missing"]
    for color_elem in scheme:
        key = _localname(color_elem.tag)
        srgb = None
        sysclr = None
        transforms: list[tuple[str, float]] = []
        for child in color_elem.iter():
            name = _localname(child.tag)
            if name == "srgbClr" and srgb is None:
                srgb = child.get("val")
            elif name == "sysClr" and sysclr is None:
                sysclr = (child.get("val") or "").strip()
            elif name in ("tint", "shade", "lumMod", "lumOff", "satMod", "alpha"):
                try:
                    transforms.append((name, float(child.get("val", "0")) / 100000.0))
                except (TypeError, ValueError):
                    transforms.append((name, float("nan")))
        if srgb:
            hexv = parse_hex_color("#" + str(srgb).upper())
            if hexv:
                value, applied = apply_color_transform(hexv, transforms)
                colors[key] = value
                if transforms and not applied:
                    notes.append(f"{key}.transform_unverified")
                elif transforms:
                    notes.append(f"{key}.transform_applied")
                continue
        if sysclr:
            notes.append(f"{key}.sysClr_unmapped:{sysclr}")
            if sysclr.lower() in ("window", "windowtext"):
                colors[key] = "#FFFFFF" if sysclr.lower() == "window" else "#000000"
    notes.sort()
    return colors, notes


def _font_level_and_role(shape, is_title: bool) -> tuple[str, str]:
    """字体/字号标注来源层级与角色；主题占位符不在此展开。"""
    try:
        is_ph = bool(getattr(shape, "is_placeholder", False))
    except Exception:
        is_ph = False
    role = "title" if is_title else "body"
    if is_ph:
        try:
            ph_value = int(shape.placeholder_format.type)
        except Exception:
            ph_value = None
        if ph_value in (1, 3, 5):  # TITLE / CENTER_TITLE / VERTICAL_TITLE
            role = "title"
        elif ph_value == 4:  # SUBTITLE 归标题链
            role = "title"
        if ph_value in (2, 6):  # BODY / VERTICAL_BODY
            role = "body"
        return "placeholder_inherited", role
    return "direct", role


def _collect_fonts_and_sizes(prs) -> tuple[dict[str, int], Counter]:
    """直写 run 字体/字号计数（旧入口兼容）与角色×来源×字体×字号明细。"""
    legacy: dict[str, int] = {}
    detail: Counter = Counter()
    for slide in prs.slides:
        title_shape = None
        try:
            title_shape = slide.shapes.title
        except Exception:
            title_shape = None
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            level, role = _font_level_and_role(shape, shape is title_shape or bool(getattr(shape, "is_placeholder", False)))
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    name = run.font.name
                    size = run.font.size.pt if run.font.size else None
                    if name or size:
                        key = f"{name or 'inherit'}|{size or 'inherit'}"
                        legacy[key] = legacy.get(key, 0) + 1
                    detail[(level, role, name or "", size if size is not None else "")] += 1
    return legacy, detail


def _shape_area_ratio(shape, slide_w_pt: float, slide_h_pt: float) -> float:
    if not slide_w_pt or not slide_h_pt:
        return 0.0
    try:
        w = _emu_to_pt(shape.width) or 0.0
        h = _emu_to_pt(shape.height) or 0.0
    except Exception:
        return 0.0
    return (w * h) / (slide_w_pt * slide_h_pt)


def _collect_geometry(prs, slide_w_pt: float, slide_h_pt: float) -> dict:
    picture_area = 0.0
    chart_area = 0.0
    table_area = 0.0
    text_area = 0.0
    shape_count = 0
    image_count = 0
    chart_count = 0
    footer_placeholders = 0
    slide_number_placeholders = 0
    title_placeholders = 0
    body_placeholders = 0
    pagination_placeholders = 0
    layouts_used: Counter = Counter()
    masters_used: Counter = Counter()
    for slide in prs.slides:
        try:
            layout = slide.slide_layout
        except Exception:
            layout = None
        layout_name = (layout.name if layout is not None else "") or "<unnamed>"
        layouts_used[layout_name] += 1
        try:
            master = layout.slide_master if layout is not None else None
        except Exception:
            master = None
        masters_used[id(master) if master is not None else 0] += 1
        for shape in slide.shapes:
            shape_count += 1
            ratio = _shape_area_ratio(shape, slide_w_pt, slide_h_pt)
            try:
                st = shape.shape_type
            except Exception:
                st = None
            if st == 13:  # PICTURE
                image_count += 1
                picture_area += ratio
            elif getattr(shape, "has_chart", False) and shape.has_chart:
                chart_count += 1
                chart_area += ratio
            elif getattr(shape, "has_table", False) and shape.has_table:
                table_area += ratio
            elif getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                if str(shape.text if hasattr(shape, "text") else "").strip():
                    text_area += ratio
            if getattr(shape, "is_placeholder", False):
                try:
                    ph_type = shape.placeholder_format.type
                    ph_value = int(ph_type) if ph_type is not None else None
                except Exception:
                    ph_value = None
                if ph_value == 1:
                    title_placeholders += 1
                elif ph_value in (2, 6, 3):
                    body_placeholders += 1
                elif ph_value == 15:
                    footer_placeholders += 1
                elif ph_value == 13:
                    slide_number_placeholders += 1
                elif ph_value == 16:
                    pagination_placeholders += 1
    total_area = slide_w_pt * slide_h_pt if slide_w_pt and slide_h_pt else 0.0
    return {
        "shape_count": shape_count,
        "image_count": image_count,
        "chart_count": chart_count,
        "picture_area_ratio": round(picture_area, 4) if total_area else 0.0,
        "chart_area_ratio": round(chart_area, 4) if total_area else 0.0,
        "table_area_ratio": round(table_area, 4) if total_area else 0.0,
        "text_area_ratio": round(text_area, 4) if total_area else 0.0,
        "layouts_used": dict(layouts_used),
        "masters_used": len([k for k in masters_used if k != 0]),
        "placeholders": {
            "title": title_placeholders,
            "body": body_placeholders,
            "footer": footer_placeholders,
            "slide_number": slide_number_placeholders,
            "date": pagination_placeholders,
        },
    }


def _safe_error(exc: Exception) -> str:
    """错误文本脱敏：不含盘符、绝对路径、文件名、URL。

    python-pptx/zip 异常可能带源路径字面量；统一以异常类型名与
    通用文案替代，避免匿名台账泄漏。"""
    name = type(exc).__name__
    known = {
        "BadZipFile": "bad_zip",
        "LargeZipFile": "bad_zip",
        "InvalidKeyError": "invalid_key",
        "KeyError": "missing_part",
        "PackageNotFoundError": "package_not_found",
        "FileNotFoundError": "file_missing",
        "PermissionError": "permission_denied",
        "OSError": "io_error",
    }
    code = known.get(name, "unparseable")
    return f"{code} ({name})"


class PptxStyleError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def extract_pptx_style(path: Path) -> dict:
    """旧兼容入口（呼叫方保持不变）：返回脱敏统计，不抛异常。

    与新版 ``summarize_pptx`` 共用探测逻辑；旧字段保留，
    新增 ``canvas_pt``/``aspect``/``profile_source`` 等。
    """
    try:
        summary = summarize_pptx(path)
    except Exception as exc:  # pragma: no cover - summarize 已脱敏
        return {"status": "unparseable", "error": _safe_error(exc)}
    if summary["status"] != "ok":
        return {"status": "unparseable", "error": summary.get("error", "unparseable")}
    return {
        "status": "parsed",
        "slide_width_cm": summary["canvas_cm"]["width"],
        "slide_height_cm": summary["canvas_cm"]["height"],
        "canvas_pt": summary["canvas_pt"],
        "aspect": summary["aspect"],
        "slides": summary["slide_count"],
        "layouts": summary["layouts"],
        "shapes": summary["geometry"]["shape_count"],
        "images": summary["geometry"]["image_count"],
        "font_samples": [
            {"font_size": key, "runs": count}
            for key, count in sorted(summary["font_counts_legacy"].items(), key=lambda item: -item[1])[:20]
        ],
        "limitations": [
            "仅统计几何与直写字体样本；主题字体占位（+mn-lt 等）不展开",
            "SmartArt/动画/转场未解析；外链关系仅计数不回显目标",
        ],
        "profile_source": summary["profile_source"],
    }


def _zip_part_names(path: Path) -> list[str]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return zf.namelist()
    except Exception:
        return []


def _classify_zip(path: Path) -> str:
    """异常包分类（脱敏）：empty / truncated_zip / missing_presentation。"""
    try:
        size = path.stat().st_size
    except OSError:
        return "file_missing"
    if size == 0:
        return "empty_file"
    names = _zip_part_names(path)
    if not names:
        return "truncated_zip"
    if not any(n.endswith("ppt/presentation.xml") for n in names):
        return "missing_presentation"
    if not any(_THEME_SUFFIX_RE.search(n) for n in names):
        return "theme_missing"
    return "ok"


def summarize_pptx(path: Path, *, anonymous_id: str | None = None) -> dict:
    """逐页流式统计单个 PPTX（脱敏）。失败落入无法解析清单，不抛异常。

    匿名 ID 由调用方按扫描顺序生成；本函数不生成含路径的标识。
    返回字段只含数值、枚举与色值/字体名，不做正文或图片内容读取。
    """
    anon = anonymous_id or "anon-unknown"
    try:
        from pptx import Presentation
    except ImportError as exc:
        return {"anonymous_id": anon, "status": "parser_missing", "error": _safe_error(exc)}
    path = Path(path)
    zip_class = _classify_zip(path)
    if zip_class in ("empty_file", "truncated_zip", "missing_presentation", "file_missing"):
        return {
            "anonymous_id": anon,
            "status": "unparseable",
            "error_class": zip_class,
            "error": zip_class,
        }
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        return {
            "anonymous_id": anon,
            "status": "unparseable",
            "error_class": zip_class,
            "error": _safe_error(exc),
        }
    width_pt = _emu_to_pt(prs.slide_width)
    height_pt = _emu_to_pt(prs.slide_height)
    width_cm = round((prs.slide_width or 0) / EMU_PER_CM, 2) if prs.slide_width else None
    height_cm = round((prs.slide_height or 0) / EMU_PER_CM, 2) if prs.slide_height else None
    aspect = aspect_class(width_pt, height_pt)
    try:
        layouts_declared = [l.name for l in prs.slide_layouts]
    except Exception:
        layouts_declared = []
    try:
        masters_total = len(prs.slide_masters)
    except Exception:
        masters_total = 0
    theme_colors, theme_notes = _read_theme_colors(prs)
    legacy_fonts, font_detail = _collect_fonts_and_sizes(prs)
    geometry = _collect_geometry(prs, width_pt or 0.0, height_pt or 0.0)
    font_detail_list = [
        {"level": level, "role": role, "font": name, "size_pt": size, "runs": count}
        for (level, role, name, size), count in sorted(
            font_detail.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1], kv[0][2], str(kv[0][3]))
        )
    ]
    # 页数与版式分布逐页读取（流式枚举，不缓存正文）。
    slide_count = 0
    for _ in prs.slides:
        slide_count += 1
    return {
        "anonymous_id": anon,
        "status": "ok",
        "error_class": "",
        "error": "",
        "canvas_pt": {"width": round(width_pt, 2) if width_pt else None, "height": round(height_pt, 2) if height_pt else None},
        "canvas_cm": {"width": width_cm, "height": height_cm},
        "aspect": aspect,
        "slide_count": slide_count,
        "layouts": layouts_declared,
        "layouts_used": geometry.pop("layouts_used"),
        "masters_total": masters_total,
        "masters_used": geometry["masters_used"],
        "theme_colors": theme_colors,
        "theme_notes": theme_notes,
        "font_counts_legacy": legacy_fonts,
        "font_detail": font_detail_list,
        "geometry": geometry,
        "profile_source": "synthetic-or-anonymous",
    }


def fingerprint_geometry(summary: dict) -> str:
    """同源重复指纹：只用几何枚举项，不含正文 hash 与图片内容。"""
    geo = summary.get("geometry") or {}
    payload = "|".join([
        str(summary.get("aspect") or ""),
        str((summary.get("canvas_pt") or {}).get("width")),
        str((summary.get("canvas_pt") or {}).get("height")),
        str(summary.get("masters_total")),
        str(geo.get("image_count")),
        str(geo.get("chart_count")),
        str(geo.get("shape_count")),
        str(geo.get("picture_area_ratio")),
        str(geo.get("chart_area_ratio")),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_profile_candidate(summaries: list[dict]) -> dict:
    """由一组脱敏统计汇总出候选 profile（纯函数，不读文件）。

    规则：只取 16:9 且可解析的样本；非 16:9 在注记中计数、不拉伸；
    颜色/字体取最高频；页边距与网格无直接观测时标降级（见
    visual_profile.normalize_profile 的 degraded 口径）。
    """
    from .visual_profile import normalize_profile

    usable = [s for s in summaries if s.get("status") == "ok" and str(s.get("aspect") or "").startswith("16:9")]
    non169 = [s for s in summaries if s.get("status") == "ok" and not str(s.get("aspect") or "").startswith("16:9")]
    color_counter: Counter = Counter()
    title_fonts: Counter = Counter()
    body_fonts: Counter = Counter()
    for s in usable:
        tc = s.get("theme_colors") or {}
        for key in ("accent1", "dk1", "lt1"):
            if tc.get(key):
                color_counter[tc[key]] += 1
        for row in s.get("font_detail") or []:
            name = (row.get("font") or "").strip()
            if not name or name.startswith("+"):
                continue
            if row.get("role") == "title":
                title_fonts[name] += 1
            elif row.get("role") == "body":
                body_fonts[name] += 1
    primary = color_counter.most_common(1)[0][0] if color_counter else None
    title_chain = [n for n, _ in title_fonts.most_common(3)]
    body_chain = [n for n, _ in body_fonts.most_common(3)]
    raw: dict = {
        "version": 1,
        "canvas": {"unit": "pt", "width": 960.0, "height": 540.0},
        "colors": {"primary": primary, "text": None, "background": None},
        "fonts": {"title": title_chain or None, "body": body_chain or None},
        "notes": {"non_16x9_count": len(non169), "usable_count": len(usable)},
    }
    normalized = normalize_profile(raw)
    normalized["candidate_notes"] = raw["notes"]
    return normalized


__all__ = [
    "CANVAS_TOLERANCE_PT",
    "EMU_PER_PT",
    "PptxStyleError",
    "apply_color_transform",
    "aspect_class",
    "build_profile_candidate",
    "extract_pptx_style",
    "fingerprint_geometry",
    "summarize_pptx",
]
