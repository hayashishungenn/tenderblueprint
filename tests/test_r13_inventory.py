"""合成清册与分栏检查，全程离线。"""

import pytest

from scripts.book_batch import page_retry_boxes, validate_pages
from tenderblueprint.distill.book_contracts import page_id


BOOK = dict(source_id="s", root_id="A", page_count=2, sha256="a" * 64)


def row(number):
    return dict(source_id="s", root_id="A", page_no=number, page_id=page_id("s", number))


@pytest.mark.parametrize("change", [
    dict(page_no=1), dict(page_no=0), dict(page_no=3), dict(page_no=True),
    dict(root_id="B"), dict(source_id="other"), row(1),
])
def test_corrupt_mapping(change):
    with pytest.raises(ValueError):
        validate_pages([BOOK], [row(1), row(2) | change])


def test_duplicate_file_and_missing_page():
    books = [BOOK, BOOK | dict(root_id="B")]
    validate_pages(books, [row(1), row(2)])
    with pytest.raises(ValueError, match="缺页"):
        validate_pages(books, [row(1)])
    with pytest.raises(ValueError, match="冲突"):
        validate_pages([BOOK, BOOK | dict(page_count=1)], [row(1), row(2)])


def test_column_bounds():
    page = dict(flags=["order_uncertain"], status="ocr_pending")
    boxes = page_retry_boxes(page, (1000, 1200))
    assert [(b[0], b[2]) for b in boxes] == [(0, 500)] * 2 + [(500, 1000)] * 2
    assert len(page_retry_boxes(dict(flags=[]), (1000, 1200))) == 2
