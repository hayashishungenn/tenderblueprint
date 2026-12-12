"""统一结构块（S22b 四种格式提取器的共同返回契约）。

每个提取器返回 ``{status, blocks, summary, ...}``，其中 ``blocks``
是逐块定位的结构记录。块字段：

- ``block_id``：文档内唯一标识（格式前缀 + 定位序号）；
- ``locator``：定位字典（段落号 / 页码 / 幻灯片号 / 单元格坐标等，
  随格式而异，键名固定以便 S23 按定位回查源文）；
- ``kind``：paragraph / heading / list_item / table_row / caption /
  image / formula / cell / page 等；
- ``text``：源文原样文本，提取阶段不做语义改写、不替换变量；
- ``conditions`` / ``qualifiers``：附加条件与限定词列表。提取阶段
  一律原样保留（限定句仍在 ``text`` 里），此处只放结构附带信息
  （如样式名、数字格式），不做语义归并；
- ``flags``：问题标记，如 ``toc``、``revision_pending``、
  ``missing_image``、``no_text_layer``、``order_uncertain`` 等。

块之外的附加键（如标题级别、表格跨度、bbox、公式原式）按格式
需要附加，均为 JSON 安全类型。
"""

from __future__ import annotations

BLOCK_KINDS = (
    "paragraph",
    "heading",
    "list_item",
    "table_row",
    "caption",
    "image",
    "formula",
    "cell",
    "page",
)

FLAGS = (
    "toc",
    "revision_pending",
    "missing_image",
    "no_text_layer",
    "order_uncertain",
    "chart_candidate",
    "whole_page_image_pending",
    "merged_covered",
    "formula_no_cache",
)


def make_block(
    *,
    block_id: str,
    locator: dict,
    kind: str,
    text: str = "",
    conditions: list[str] | None = None,
    qualifiers: list[str] | None = None,
    flags: list[str] | None = None,
    **extra: object,
) -> dict:
    """构造一个统一结构块并做最小形状校验。"""
    if not block_id:
        raise ValueError("block_id 不能为空")
    if kind not in BLOCK_KINDS:
        raise ValueError(f"未知块类型: {kind}；允许: {list(BLOCK_KINDS)}")
    block: dict = {
        "block_id": block_id,
        "locator": dict(locator),
        "kind": kind,
        "text": text,
        "conditions": list(conditions or []),
        "qualifiers": list(qualifiers or []),
        "flags": list(flags or []),
    }
    block.update(extra)
    return block


__all__ = ["BLOCK_KINDS", "FLAGS", "make_block"]
