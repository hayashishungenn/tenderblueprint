"""S42–S48 共享契约：稳定 ID、状态字典与报告格式版本。

本模块只提供常量与纯函数，供 S42–S48 各批共用，不在各批实现中复制
状态字符串。字段语义见 ``docs/architecture/s42-s48-contracts.md``。
修改本文件需要主代理统一合并，各批次只读引用。
"""

from __future__ import annotations

import hashlib
import unicodedata

CONTRACT_VERSION = "1.0"

# 要求、裁决与覆盖分层（S42/S43/S46/S47 共用）。
REQUIREMENT_CLASSES = (
    "technical_mandatory",
    "disqualifying",
    "scoring",
    "format",
    "general",
    "separate",
)
OBLIGATIONS = ("must", "must_not", "may")
ADJUDICATION_STATUSES = (
    "allowed",
    "forbidden",
    "conditional_unknown",
    "conflict",
)
COVERAGE_LAYERS = ("structural_coverage", "content_ready", "release_ready")

# 标准记录与项目决定（S44/S48 共用）。
STANDARD_EVENT_TYPES = (
    "publish",
    "revision",
    "partial_repeal",
    "replace",
    "transition",
)
STANDARD_DECISION_STATUSES = ("selected", "excluded", "pending")
STANDARD_CHECK_STAGES = ("selection", "content", "formal_export")

# 历史原文复用候选与审核状态（S45/S46/S48 共用）。
REUSE_CANDIDATE_KINDS = ("verbatim", "variable", "reference")
REVIEW_STATUSES = ("unreviewed", "pending_review", "verified", "rejected", "expired")

# 报告格式版本；旧报告按缺少的必需字段进入待迁移，不静默补默认值。
FORMAT_VERSIONS = {
    "composition_coverage": "1.1",
    "composition_pending": "1.1",
    "composition_gaps": "1.1",
    "composition_conflicts": "1.0",
    "project_snapshot": "1.0",
    "effective_requirements": "1.0",
    "standards_records": "1.0",
    "retrieval_index": "1.0",
    "plan_quality": "1.0",
    "delivery_manifest": "1.0",
}

# 交付层只由正式导出审核计算；草稿、合成与未审结果恒为否。
_DRAFT_DENY = ("synthetic", "draft", "unreviewed")


def stable_id(prefix: str, *parts: object, length: int = 12) -> str:
    """按规范化后的稳定字段生成可复算 ID；不把页码或章节序号作身份。"""
    if not prefix or not str(prefix).strip():
        raise ValueError("stable_id 需要非空前缀")
    payload = "\x1f".join(
        unicodedata.normalize("NFC", str(part).strip()) for part in parts
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{str(prefix).strip()}-{digest[:length]}"


def coverage_layers(
    *, structural: bool, content: bool, release: bool = False
) -> dict:
    """返回三层覆盖状态；release 仅在正式导出审核通过时由调用方置真。"""
    return {
        "structural_coverage": bool(structural),
        "content_ready": bool(content),
        "release_ready": bool(release and structural and content),
    }


def is_known(value: str, allowed: tuple[str, ...]) -> bool:
    """状态字符串白名单检查；未知状态一律返回否，由调用方转待核。"""
    return isinstance(value, str) and value in allowed


__all__ = [
    "ADJUDICATION_STATUSES",
    "CONTRACT_VERSION",
    "COVERAGE_LAYERS",
    "FORMAT_VERSIONS",
    "OBLIGATIONS",
    "REQUIREMENT_CLASSES",
    "REUSE_CANDIDATE_KINDS",
    "REVIEW_STATUSES",
    "STANDARD_CHECK_STAGES",
    "STANDARD_DECISION_STATUSES",
    "STANDARD_EVENT_TYPES",
    "coverage_layers",
    "is_known",
    "stable_id",
]
