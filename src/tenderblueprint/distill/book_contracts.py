"""书籍 OCR 与蒸馏共享契约（S28–S32 基线）。

本模块只固定跨分支不可随意改动的标识、状态、字段与错误码，避免
S28（页路由）、S29（OCR）、S30（方法卡）、S31（调用）、S32（验收）
各自定义一套口径。新增字段必须先兼容旧包，不得删除既有名称。

来源与页块 ID：
- 来源：沿用 ``distill.sources.source_id_for_sha256``（``dst-`` + 哈希前 12 位），
  改名不改 ID，换版保留旧引用；
- 页：``<source_id>#p<物理页，从 1 起>``；
- 块：``<source_id>#p<页>#b<页内序号，两位数>``。

页处置状态（互斥，合计须等于清册总页数）：
``native_ok`` 原生文字层通过；``ocr_ok`` OCR 通过；``ocr_pending`` 待识别；
``image_plate`` 图版；``blank`` 空白；``review_required`` 待人工复核；
``failed`` 失败；``skipped`` 跳过（须写原因）。
"""

from __future__ import annotations

from .sources import source_id_for_sha256

BOOK_CONTRACT_VERSION = "book-contract/1"

PAGE_STATUSES: tuple[str, ...] = (
    "native_ok",
    "ocr_ok",
    "ocr_pending",
    "image_plate",
    "blank",
    "review_required",
    "failed",
    "skipped",
)

# 卡片沿用 S23 模块状态；这里只固定名称，流转由 modules.py 负责。
CARD_STATUSES: tuple[str, ...] = ("candidate", "pending", "reusable", "retired")

# 卡片必填身份、条件、成果、证据与验证字段（任务书 S30 卡片契约）。
CARD_REQUIRED_FIELDS: tuple[str, ...] = (
    "capability_id",
    "version",
    "terms",
    "discipline",
    "division",
    "location",
    "process",
    "plan_types",
    "triggers",
    "requires",
    "excludes",
    "missing_questions",
    "variables",
    "predecessors",
    "interfaces",
    "body_blocks",
    "checks",
    "failures",
    "corrective_actions",
    "records",
    "visual_intent",
    "related_cards",
    "evidence",
    "review",
    "validation",
)

BOOK_ERROR_CODES: tuple[str, ...] = (
    "book_root_unavailable",
    "book_source_missing",
    "book_source_too_large",
    "book_page_unreadable",
    "book_page_status_invalid",
    "ocr_model_unavailable",
    "ocr_request_failed",
    "ocr_timeout",
    "ocr_response_invalid",
    "ocr_quality_below_threshold",
    "ocr_resume_state_invalid",
    "card_required_field_missing",
    "card_evidence_missing",
    "card_conflict",
    "card_not_reusable",
    "package_private_leak",
    "package_version_invalid",
)


def book_source_id(sha256: str) -> str:
    """书籍来源 ID：与既有蒸馏来源同一派生规则。"""
    digest = str(sha256).strip().lower()
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("sha256 必须是 64 位十六进制字符串")
    return source_id_for_sha256(digest)


def page_id(source_id: str, page_no: int) -> str:
    """页 ID：来源 ID + 从 1 起的 PDF 物理页。"""
    if not source_id:
        raise ValueError("source_id 不能为空")
    if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
        raise ValueError("page_no 必须是从 1 起的整数")
    return f"{source_id}#p{page_no}"


def block_id(source_id: str, page_no: int, ordinal: int) -> str:
    """块 ID：页内稳定序号（从 1 起，两位数，超过 99 自然扩位）。"""
    if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 1:
        raise ValueError("ordinal 必须是从 1 起的整数")
    return f"{page_id(source_id, page_no)}#b{ordinal:02d}"


def page_status_counts(statuses: list[str]) -> dict[str, int]:
    """统计页处置；未知状态直接报错，避免静默漏页。"""
    counts = {name: 0 for name in PAGE_STATUSES}
    for status in statuses:
        if status not in counts:
            raise ValueError(f"未知页状态: {status!r}")
        counts[status] += 1
    return counts


__all__ = [
    "BOOK_CONTRACT_VERSION",
    "BOOK_ERROR_CODES",
    "CARD_REQUIRED_FIELDS",
    "CARD_STATUSES",
    "PAGE_STATUSES",
    "block_id",
    "book_source_id",
    "page_id",
    "page_status_counts",
]
