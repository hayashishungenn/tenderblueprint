"""PDF 机器检查（Phase 8 基础）。

检查页数、页面尺寸、可检索文本、字体嵌入、元数据与注释/附件。
视觉压字、遮挡、审美仍需逐页渲染与人工/视觉模型复核。
"""

from __future__ import annotations

from pathlib import Path


class PdfQualityError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _font_embedded(font) -> bool:
    try:
        font = font.get_object()
    except Exception:
        return False
    descriptor = font.get("/FontDescriptor")
    if descriptor:
        try:
            descriptor = descriptor.get_object()
            if any(descriptor.get(k) for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                return True
        except Exception:
            pass
    for descendant in font.get("/DescendantFonts") or []:
        try:
            desc = descendant.get_object()
            fd = desc.get("/FontDescriptor")
            if fd:
                fd = fd.get_object()
                if any(fd.get(k) for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                    return True
        except Exception:
            continue
    return False


def inspect_pdf(path: Path, anonymous: bool = False) -> dict:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise PdfQualityError("pdf_unreadable", f"PDF 无法读取: {exc}") from exc
    pages = len(reader.pages)
    if pages == 0:
        return {
            "pages": 0,
            "issues": [{"code": "pdf_empty", "severity": "error", "message": "PDF 没有页面"}],
        }
    sizes = set()
    text_chars = 0
    fonts: dict[str, dict] = {}
    annotations = 0
    issues: list[dict] = []
    for page_index, page in enumerate(reader.pages, 1):
        try:
            box = page.mediabox
            sizes.add((round(float(box.width), 2), round(float(box.height), 2)))
        except Exception as exc:
            issues.append(
                {
                    "code": "pdf_page_box_failed",
                    "severity": "error",
                    "page": page_index,
                    "message": f"第 {page_index} 页尺寸读取失败: {exc}",
                }
            )
        try:
            text_chars += len((page.extract_text() or "").strip())
        except Exception as exc:
            issues.append(
                {
                    "code": "pdf_text_extract_failed",
                    "severity": "error",
                    "page": page_index,
                    "message": f"第 {page_index} 页文本提取失败: {exc}",
                }
            )
        try:
            annotations += len(page.get("/Annots") or [])
        except Exception as exc:
            issues.append(
                {
                    "code": "pdf_annotation_scan_failed",
                    "severity": "error",
                    "page": page_index,
                    "message": f"第 {page_index} 页注释读取失败: {exc}",
                }
            )
        try:
            resources = page.get("/Resources")
            resource_dict = resources.get_object() if resources else {}
            font_dict = resource_dict.get("/Font") if hasattr(resource_dict, "get") else None
            if font_dict:
                for name, font in font_dict.get_object().items():
                    key = str(name)
                    fonts[key] = {
                        "name": str(font.get_object().get("/BaseFont") or key),
                        "embedded": _font_embedded(font),
                    }
        except Exception as exc:
            issues.append(
                {
                    "code": "pdf_font_scan_failed",
                    "severity": "error",
                    "page": page_index,
                    "message": f"第 {page_index} 页字体信息读取失败: {exc}",
                }
            )
    metadata = {}
    try:
        if reader.metadata:
            metadata = {str(k): str(v) for k, v in reader.metadata.items()}
    except Exception as exc:
        issues.append(
            {
                "code": "pdf_metadata_scan_failed",
                "severity": "error",
                "message": f"PDF 元数据读取失败: {exc}",
            }
        )
    attachments = 0
    try:
        attachments = len(reader.attachments or {})
    except Exception as exc:
        issues.append(
            {
                "code": "pdf_attachment_scan_failed",
                "severity": "error",
                "message": f"PDF 附件枚举失败: {exc}",
            }
        )
    if text_chars == 0:
        issues.append({"code": "pdf_no_text", "severity": "error", "message": "PDF 无可检索文本"})
    if len(sizes) > 1:
        issues.append(
            {
                "code": "mixed_page_sizes",
                "severity": "error",
                "sizes": sorted(sizes),
                "message": "PDF 页面尺寸不一致",
            }
        )
    not_embedded = [f["name"] for f in fonts.values() if not f["embedded"]]
    if not_embedded:
        issues.append(
            {
                "code": "font_not_embedded",
                "severity": "error",
                "fonts": not_embedded,
                "message": "存在未嵌入字体",
            }
        )
    if anonymous:
        identity = {
            k: v
            for k, v in metadata.items()
            if k in ("/Author", "/Subject", "/Keywords", "/Title", "/Creator") and v.strip()
        }
        if identity:
            issues.append(
                {
                    "code": "anonymous_metadata",
                    "severity": "error",
                    "metadata": identity,
                    "message": "暗标 PDF 元数据含身份字段",
                }
            )
    if annotations:
        issues.append(
            {
                "code": "annotations_present",
                "severity": "error" if anonymous else "warning",
                "count": annotations,
                "message": "PDF 含注释，暗标下不能正式交付" if anonymous else "PDF 含注释，正式交付前需确认是否允许",
            }
        )
    if attachments:
        issues.append(
            {
                "code": "attachments_present",
                "severity": "error" if anonymous else "warning",
                "count": attachments,
                "message": "PDF 含附件，暗标下不能正式交付" if anonymous else "PDF 含附件，需确认是否允许及是否泄露身份",
            }
        )
    return {
        "pages": pages,
        "page_sizes_pt": sorted(sizes),
        "text_chars": text_chars,
        "fonts": sorted(fonts.values(), key=lambda f: f["name"]),
        "metadata": metadata,
        "annotations": annotations,
        "attachments": attachments,
        "issues": issues,
    }
