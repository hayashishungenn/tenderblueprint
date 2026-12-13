"""S39 离线标记疑似异常，不修改 OCR 原文或推断审核结论。"""

import re

from .ocr_screen import screen_lines

# 排除正常换行、制表符，保留对替代符、代理码位、私用字形及常见误解码痕迹的提示。
_BROKEN = re.compile(
    r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\uf8ff]"
    r"|(?:锟斤拷|ï¿½|烫烫烫|屯屯屯)|(?:[ÃÂ][\x80-\xbf]){2,}"
)
_INVISIBLE = str.maketrans("", "", "\ufeff\u200b\u200c\u200d\u2060")


def flags(text: str, reason: str) -> list[str]:
    """接收单页返回与 Ollama 停止原因，多项异常可共存。"""
    found = []
    if reason in ("length", "max_tokens", "max_output_tokens"):
        found.append("truncated")
    elif reason != "stop":
        found.append("abnormal_status")
    if not isinstance(text, str):
        return found + ["malformed_body"]
    payload = text.translate(_INVISIBLE)
    if _BROKEN.search(payload):
        found.append("garbled")
    if payload.strip() and not any(ch.isalnum() for ch in payload):
        # 仅标点、分隔线或特殊符号的结果留给人工判断，可能来自公式。
        found.append("symbols_only")
    found.extend(screen_lines(payload.splitlines()))
    return found


def retry_boxes(
    width: int,
    height: int,
    *,
    columns: int = 1,
    rows: int = 2,
    overlap: int = 24,
) -> list[tuple[int, int, int, int]]:
    """按列从左至右、列内从上至下生成原图半开裁剪框。

    适用于等宽栏。列间不借用文字，纵向相邻块的公共像素行数最多为
    overlap，且小于最短块高度。非等宽栏、跨栏图表需单独提供版面定位。
    """
    if any(type(x) is not int for x in (width, height, columns, rows, overlap)):
        raise ValueError("像素尺寸和分区数须为整数")
    if not (1 <= columns <= width and 1 <= rows <= height and overlap >= 0):
        raise ValueError("分区须有正面积，重叠量须非负")
    if rows * columns > 256:
        raise ValueError("单页重试分区超过上限 256")
    common = min(overlap, height // rows - 1)
    before = common // 2
    after = common - before
    return [
        (
            col * width // columns,
            max(0, row * height // rows - before),
            (col + 1) * width // columns,
            min(height, (row + 1) * height // rows + after),
        )
        for col in range(columns)
        for row in range(rows)
    ]
