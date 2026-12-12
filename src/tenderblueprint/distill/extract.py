"""统一结构提取分发（S22b）：先登记来源，再按格式提取。

不支持格式不抛异常冒充失败、也不假成功：返回
``status=unsupported/needs_conversion``、空 blocks 与 ``next_step``，
调用方必须显式处理缺口（禁止静默跳过）。
"""

from __future__ import annotations

from pathlib import Path

from .docx import extract_docx
from .pdf import extract_pdf
from .pptx import extract_pptx
from .sources import EXTRACTOR_VERSION, register_source
from .xlsx import extract_xlsx

_EXTRACTORS = {
    "docx": extract_docx,
    "pdf": extract_pdf,
    "pptx": extract_pptx,
    "xlsx": extract_xlsx,
}


def extract_structure(path: Path | str, root: Path | str | None = None) -> dict:
    """登记并提取单个历史文件的结构（DOCX/PDF/PPTX/XLSX）。

    ``root`` 给定时执行授权根包含校验（拒绝符号链接/junction 逃逸）；
    返回统一结构 ``{source_id, format, status, blocks, summary, source}``。
    """
    record = register_source(path, root=root)
    fmt = record["format"]
    if record["status"] != "registered" or fmt not in _EXTRACTORS:
        return {
            "source_id": record["source_id"],
            "path": record["path"],
            "format": fmt,
            "extractor_version": EXTRACTOR_VERSION,
            "status": record["status"],
            "next_step": record.get("next_step"),
            "blocks": [],
            "summary": {},
            "source": record,
        }
    return _EXTRACTORS[fmt](Path(record["path"]), source=record)


__all__ = ["extract_structure"]
