"""S28–S32 共享合成书籍夹具（不含真实资料）。

四本合成书各两页，覆盖原生文字、OCR、图版、空白、待复核与失败状态，
供 S28 页路由、S29 OCR 队列、S30 卡片、S31 调用和 S32 验收共同使用。
页面内容全部为合成施工文本与图注，不含真实项目名、人员或私有路径。
"""

from __future__ import annotations

from tenderblueprint.distill.book_contracts import block_id, book_source_id, page_id

_HASHES = {
    "b01": "a" * 64,
    "b02": "b" * 64,
    "b03": "c" * 64,
    "b04": "d" * 64,
}


def _page(source_id: str, page_no: int, status: str, blocks: list[tuple[str, str, str]]) -> dict:
    return {
        "page_id": page_id(source_id, page_no),
        "page_no": page_no,
        "status": status,
        "blocks": [
            {
                "block_id": block_id(source_id, page_no, idx),
                "kind": kind,
                "text": text,
                "locator": {"page": page_no, "ordinal": idx},
            }
            for idx, (kind, text, _note) in enumerate(blocks, start=1)
        ],
    }


def synthetic_books() -> list[dict]:
    """返回四本合成书；每本含 source_id 与两页。"""
    specs = {
        "b01": [
            (1, "native_ok", [("paragraph", "屋面防水基层应平整、干燥，阴阳角做成圆弧。", "")]),
            (2, "image_plate", [("caption", "图 1 屋面穿出管节点做法", "图版")]),
        ],
        "b02": [
            (1, "native_ok", [("paragraph", "防水层收头应固定牢固，密封材料封边。", "")]),
            (2, "ocr_ok", [("paragraph", "附加层宽度按设计要求，不得小于规范限值。", "OCR 合成")]),
        ],
        "b03": [
            (1, "review_required", [("paragraph", "雨后应检查基层含水率，合格后方可施工。", "")]),
            (2, "blank", []),
        ],
        "b04": [
            (1, "failed", []),
            (2, "ocr_ok", [("table_row", "检查项目 | 控制要求 | 检查方法", "OCR 合成")]),
        ],
    }
    books: list[dict] = []
    for root, pages in specs.items():
        source_id = book_source_id(_HASHES[root])
        books.append(
            {
                "root": root,
                "source_id": source_id,
                "pages": [_page(source_id, pno, status, blocks) for pno, status, blocks in pages],
            }
        )
    return books


def expected_status_totals() -> dict[str, int]:
    """四本合成书的状态计数（S28 对账用，含零值状态）。"""
    from tenderblueprint.distill.book_contracts import PAGE_STATUSES

    totals: dict[str, int] = {name: 0 for name in PAGE_STATUSES}
    for book in synthetic_books():
        for page in book["pages"]:
            totals[page["status"]] += 1
    return totals


__all__ = ["expected_status_totals", "synthetic_books"]
