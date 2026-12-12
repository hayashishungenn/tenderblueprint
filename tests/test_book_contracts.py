"""共享书籍契约与合成夹具测试（S28–S32 基线）。"""

from __future__ import annotations

import pytest

from tenderblueprint.distill.book_contracts import (
    BOOK_CONTRACT_VERSION,
    BOOK_ERROR_CODES,
    CARD_REQUIRED_FIELDS,
    CARD_STATUSES,
    PAGE_STATUSES,
    block_id,
    book_source_id,
    page_id,
    page_status_counts,
)

from book_fixtures import expected_status_totals, synthetic_books


def test_ids_are_stable_and_validated() -> None:
    digest = "0" * 64
    sid = book_source_id(digest)
    assert sid.startswith("dst-")
    assert page_id(sid, 1).endswith("#p1")
    assert block_id(sid, 3, 7).endswith("#p3#b07")
    with pytest.raises(ValueError):
        book_source_id("not-a-hash")
    with pytest.raises(ValueError):
        page_id(sid, 0)
    with pytest.raises(ValueError):
        block_id(sid, 1, 0)


def test_status_contract_is_exhaustive_and_counts_match() -> None:
    assert BOOK_CONTRACT_VERSION == "book-contract/1"
    assert len(set(PAGE_STATUSES)) == len(PAGE_STATUSES)
    assert len(set(CARD_STATUSES)) == 4
    assert len(set(CARD_REQUIRED_FIELDS)) == len(CARD_REQUIRED_FIELDS)
    assert len(set(BOOK_ERROR_CODES)) == len(BOOK_ERROR_CODES)

    books = synthetic_books()
    assert len(books) == 4
    statuses = [page["status"] for book in books for page in book["pages"]]
    counts = page_status_counts(statuses)
    assert counts == expected_status_totals()
    assert sum(counts.values()) == 8
    with pytest.raises(ValueError):
        page_status_counts(["unknown"])


def test_fixture_has_no_real_paths_or_absolute_paths() -> None:
    blob = repr(synthetic_books())
    for needle in ("C:\\", "D:\\", "/d/", "tenderblueprint-wt", "reference-library-books"):
        assert needle not in blob
    for book in synthetic_books():
        assert book["source_id"].startswith("dst-")
        for page in book["pages"]:
            assert page["page_id"].startswith(book["source_id"] + "#p")
            for block in page["blocks"]:
                assert block["block_id"].startswith(page["page_id"] + "#b")
