"""历史标书结构提取（S22b）：来源表 + 四格式结构块，不做语义蒸馏。

边界见 ADR-0044：只做结构定位（标题树/段落/表格/图注/页/幻灯片/
单元格），不生成正文、不改写原文、不动 reflib 文件级索引。
输入按不可信数据只读处理；私有路径与正文只留在本机私有目录。
"""

from .blocks import BLOCK_KINDS, FLAGS, make_block
from .docx import extract_docx
from .pdf import extract_pdf
from .extract import extract_structure
from .pptx import extract_pptx
from .xlsx import extract_xlsx
from .sources import (
    EXTRACTOR_VERSION,
    SUPPORTED_FORMATS,
    DistillError,
    classify_format,
    register_source,
    register_sources,
    source_id_for_sha256,
    unsupported_sources,
)

__all__ = [
    "BLOCK_KINDS",
    "EXTRACTOR_VERSION",
    "FLAGS",
    "SUPPORTED_FORMATS",
    "DistillError",
    "classify_format",
    "extract_docx",
    "extract_pdf",
    "extract_pptx",
    "extract_structure",
    "extract_xlsx",
    "make_block",
    "register_source",
    "register_sources",
    "source_id_for_sha256",
    "unsupported_sources",
]
