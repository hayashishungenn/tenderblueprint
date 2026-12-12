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
from .modules import (
    BLOCK_ORIGINS,
    MODULE_STATUSES,
    TRANSITIONS,
    ModuleDistillError,
    bind_parameters,
    compare_paragraphs,
    effective_vote_count,
    escape_typst_literal,
    find_parameters,
    make_block_record,
    make_module,
    make_parameter,
    module_applies,
    normalize_text,
    parse_body_markdown,
    parameterize_text,
    render_body_markdown,
    render_diff_markdown,
    reusable_blockers,
    scan_residuals,
    select_modules,
    text_hash,
    transition_module,
    validate_module,
    write_module_workspace,
)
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
    "BLOCK_ORIGINS",
    "EXTRACTOR_VERSION",
    "FLAGS",
    "MODULE_STATUSES",
    "SUPPORTED_FORMATS",
    "TRANSITIONS",
    "DistillError",
    "ModuleDistillError",
    "bind_parameters",
    "classify_format",
    "compare_paragraphs",
    "effective_vote_count",
    "escape_typst_literal",
    "extract_docx",
    "extract_pdf",
    "extract_pptx",
    "extract_structure",
    "extract_xlsx",
    "find_parameters",
    "make_block",
    "make_block_record",
    "make_module",
    "make_parameter",
    "module_applies",
    "normalize_text",
    "parse_body_markdown",
    "parameterize_text",
    "register_source",
    "register_sources",
    "render_body_markdown",
    "render_diff_markdown",
    "reusable_blockers",
    "scan_residuals",
    "select_modules",
    "source_id_for_sha256",
    "text_hash",
    "transition_module",
    "unsupported_sources",
    "validate_module",
    "write_module_workspace",
]
