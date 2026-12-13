"""S39 使用合成文字与尺寸，避免使用留验数据。"""

import pytest

from tenderblueprint.distill.batch_screen import flags, retry_boxes


@pytest.mark.parametrize(("text", "reason", "expected"), [
    ("", "stop", ["empty_output"]),
    (" \n\ufeff\u200b", "length", ["truncated", "empty_output"]),
    ("施工说明", "max_tokens", ["truncated"]),
    ("图号", "", ["abnormal_status"]),
    ("\ufffd图例", "error", ["abnormal_status", "garbled"]),
    ("混\0凝土", "stop", ["garbled"]),
    ("锟斤拷", "stop", ["garbled"]),
    ("---|---", "stop", ["symbols_only"]),
    (None, "stop", ["malformed_body"]),
    ("墙体构造\n" * 6, "stop", ["repeat_run"]),
    ("尺寸复核" * 12, "length", ["truncated", "repeat_inline"]),
    ("同一段\n另一个段\n" * 8, "stop", ["repeat_blocks"]),
    ("表 1\n序号\t名称\n01 钢筋\n序号\t名称\n02 砌体", "stop", []),
    ("屋面", "stop", []),
    ("公式 Φ ≥ 2 ± 1", "stop", []),
])
def test_screen(text, reason, expected):
    assert flags(text, reason) == expected


def test_reading_order_and_overlap():
    assert retry_boxes(101, 81, columns=2, overlap=5) == [
        (0, 0, 50, 43), (0, 38, 50, 81),
        (50, 0, 101, 43), (50, 38, 101, 81),
    ]


@pytest.mark.parametrize(("cols", "rows"), [(1, 1), (1, 7), (2, 3), (5, 2)])
def test_coverage(cols, rows):
    boxes = retry_boxes(5, 7, columns=cols, rows=rows)
    pixels = set()
    for x, y, right, bottom in boxes:
        assert 0 <= x < right <= 5 and 0 <= y < bottom <= 7
        pixels.update((i, j) for i in range(x, right) for j in range(y, bottom))
    assert len(pixels) == 35
    assert len(set(boxes)) == cols * rows


@pytest.mark.parametrize("kwargs", [
    {"rows": 0}, {"columns": 101}, {"columns": True}, {"rows": 3.2},
    {"overlap": -1}, {"rows": 20, "columns": 20},
])
def test_invalid(kwargs):
    with pytest.raises(ValueError):
        retry_boxes(100, 100, **kwargs)
