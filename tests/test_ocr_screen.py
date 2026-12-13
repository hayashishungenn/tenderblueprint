"""S33 仅读调试集，输出脱敏原因。"""

import json

import pytest

from tenderblueprint.distill.ocr_screen import screen_debug, screen_lines


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (["", "  "], ["empty_output"]),
        (["屋面"], []),
        (["列名", "数据甲", "列名", "数据乙", "列名", "数据丙"], []),
        (["|---|" * 15], []),
        (["施工流程示例" * 10], ["repeat_inline"]),
        (["防水"] * 20, ["repeat_run"]),
        (["施工", "准备"] * 15, ["repeat_blocks"]),
    ],
)
def test_lines(lines, expected):
    assert screen_lines(lines) == expected


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def sample(base, category="body"):
    (base / "cache").mkdir()
    job = dict(
        page_id="book-1#p1",
        category=category,
        root_id="b01",
        source_id="book-1",
        task_type="body",
        page_no=1,
        file_sha256="a" * 64,
    )
    write(base / "debug.json", {"jobs": [job]})
    return dict(job, status="ocr_ok", blocks=[{"text": "不进入报告的正文"}])


def test_debug_comparison_and_privacy(tmp_path):
    page = sample(tmp_path)
    cache = tmp_path / "cache" / "key.json"
    write(cache, page)
    original = cache.read_bytes()
    write(
        tmp_path / "compare-book-1#p1.json",
        {"id": page["page_id"], "metric": [100, 50, 0, 0, "length"], "body": "重复内容\n" * 12},
    )
    (tmp_path / "held.json").write_text("不应读取", encoding="utf-8")
    result = screen_debug(tmp_path)
    assert result["long"]["total"] == 1
    assert result["long"]["flagged"] == 0
    assert result["short"]["flagged"] == 1
    assert result["short"]["reasons"] == {"truncated": 1, "repeat_run": 1}
    assert result["allow_auto_insert"] is False
    assert result["review_status"] == "pending"
    assert cache.read_bytes() == original
    assert "不进入报告的正文" not in str(result)
    assert "重复内容" not in str(result)


def test_blank_not_in_short(tmp_path):
    page = sample(tmp_path, "blank_candidate_unverified")
    write(tmp_path / "cache" / "key.json", dict(page, blocks=[]))
    result = screen_debug(tmp_path)
    assert result["short"]["total"] == 0
    assert result["long"]["reasons"] == {"empty_output": 1, "blank_candidate": 1}


def test_corrupt_records_and_missing_sources(tmp_path):
    page = sample(tmp_path)
    result = screen_debug(tmp_path)
    assert result["long"]["reasons"] == {"missing_cache": 1}
    assert result["short"]["reasons"] == {"missing_comparison": 1}
    cache = tmp_path / "cache" / "key.json"
    write(cache, dict(page, file_sha256="b" * 64))
    assert screen_debug(tmp_path)["long"]["reasons"] == {"source_mismatch": 1}
    write(cache, dict(page, status="review_required", blocks=[{}], truncated=True))
    assert screen_debug(tmp_path)["long"]["reasons"] == {
        "abnormal_status": 1, "malformed_blocks": 1, "truncated": 1
    }
    write(cache.with_name("another.json"), page)
    assert screen_debug(tmp_path)["long"]["reasons"] == {"ambiguous_cache": 1}


def test_duplicate_page(tmp_path):
    page = sample(tmp_path)
    write(tmp_path / "debug.json", {"jobs": [page, page]})
    with pytest.raises(ValueError, match="重复"):
        screen_debug(tmp_path)
