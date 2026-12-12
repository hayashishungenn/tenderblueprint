"""PDF 结构提取（S22b）：页码、文本块、图表页候选与跨页关系。

- 实际页序号（1 起）与印刷页标签（PdfReader.page_labels 可得时才填，
  不可得时为 None，不编造）；
- 文本块：优先 pdfplumber 词框分组为行（bbox + 页内顺序）；
  pdfplumber 不可用时回退 pypdf visitor（bbox 为近似值并注明）；
- 无文本层页单列 ``no_text_layer``；含图片且图文比失衡的页标
  ``chart_candidate``（仅候选，不认定图表语义）；
- 多栏阅读顺序存疑：页中央存在无词穿越的竖向空带、且两侧同行
  高度重叠时，整页文本块标 ``order_uncertain``，并在 summary 的
  ``page_candidates`` 中保留页级候选（不强行排出唯一顺序）；
- 跨页关系只给候选（summary.cross_page_relations）：非文本页夹在
  文本页之间、前页末行无终止标点疑似续接、印刷标签重复。

输入只读；加密 PDF 显式返回 ``encrypted``，不尝试解密、不假成功。
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path

from .blocks import make_block
from .sources import EXTRACTOR_VERSION, DistillError, register_source

_TERMINAL_PUNCT = "。！？.!?：:；;，,、"


@contextmanager
def _silence_pypdf():
    logger = logging.getLogger("pypdf")
    old = logger.disabled
    logger.disabled = True
    try:
        yield
    finally:
        logger.disabled = old


def _round2(value: float) -> float:
    return round(float(value), 2)


def _bbox(x0: float, top: float, x1: float, bottom: float) -> dict:
    return {"x0": _round2(x0), "top": _round2(top), "x1": _round2(x1), "bottom": _round2(bottom)}


def _is_multicolumn(words: list[dict], page_width: float) -> bool:
    """中央空带 + 两侧同高重叠 => 多栏存疑（单栏长行穿越空带则不判）。"""
    lo, hi = page_width * 0.47, page_width * 0.53
    left = [w for w in words if w["x1"] <= lo]
    right = [w for w in words if w["x0"] >= hi]
    if not left or not right:
        return False
    if any(w["x0"] < hi and w["x1"] > lo for w in words):
        return False
    for lw in left:
        for rw in right:
            if lw["top"] < rw["bottom"] and rw["top"] < lw["bottom"]:
                return True
    return False


def _group_lines(words: list[dict]) -> list[dict]:
    """按 top 聚类把词分成行，行 bbox 为词框并集。"""
    ordered = sorted(words, key=lambda w: (w["top"], w["x0"]))
    lines: list[list[dict]] = []
    for word in ordered:
        if lines and abs(word["top"] - lines[-1][0]["top"]) <= 3.0:
            lines[-1].append(word)
        else:
            lines.append([word])
    result: list[dict] = []
    for line_words in lines:
        line_words.sort(key=lambda w: w["x0"])
        result.append(
            {
                "text": " ".join(w["text"] for w in line_words),
                "bbox": _bbox(
                    min(w["x0"] for w in line_words),
                    min(w["top"] for w in line_words),
                    max(w["x1"] for w in line_words),
                    max(w["bottom"] for w in line_words),
                ),
            }
        )
    return result


def _empty_summary() -> dict:
    return {
        "pages": 0,
        "text_pages": 0,
        "no_text_pages": [],
        "chart_candidate_pages": [],
        "order_uncertain_pages": [],
        "page_candidates": [],
        "cross_page_relations": [],
        "printed_labels": [],
        "backend": None,
    }


def extract_pdf(path: Path | str, root: Path | str | None = None, source: dict | None = None) -> dict:
    """提取 PDF 结构，返回 {status, blocks, summary, source}。"""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - pypdf 为核心依赖
        raise DistillError("backend_missing", f"缺少核心依赖 pypdf: {exc}") from exc

    target = Path(path)
    record = source or register_source(target, root=root)
    base = {
        "source_id": record["source_id"],
        "path": record["path"],
        "format": "pdf",
        "extractor_version": EXTRACTOR_VERSION,
        "source": record,
    }
    summary = _empty_summary()

    with _silence_pypdf():
        try:
            reader = PdfReader(str(target))
        except Exception as exc:  # noqa: BLE001
            return {**base, "status": "unparseable", "error": f"PDF 打开失败（{type(exc).__name__}）", "blocks": [], "summary": summary}
        if reader.is_encrypted:
            return {**base, "status": "encrypted", "blocks": [], "summary": summary}
        try:
            labels: list[str | None] = list(reader.page_labels)
        except Exception:  # noqa: BLE001 - 标签不可得时保留 None，不编造
            labels = [None] * len(reader.pages)
        page_count = len(reader.pages)

    summary["pages"] = page_count
    summary["printed_labels"] = labels

    blocks: list[dict] = []
    page_text_last_first: dict[int, tuple[str, str]] = {}
    text_page_set: set[int] = set()

    try:
        import pdfplumber
    except ImportError:
        pdfplumber = None  # type: ignore[assignment]

    if pdfplumber is not None:
        summary["backend"] = "pdfplumber"
        with pdfplumber.open(str(target)) as pdf:
            for page_idx, page in enumerate(pdf.pages, 1):
                printed = labels[page_idx - 1] if page_idx - 1 < len(labels) else None
                page_flags: list[str] = []
                try:
                    words = page.extract_words(x_tolerance=2, y_tolerance=2) or []
                except Exception:  # noqa: BLE001 - 单页失败显式标无文本层待核
                    words = []
                    page_flags.append("no_text_layer")
                lines = _group_lines(words) if words else []
                images = []
                try:
                    images = page.images or []
                except Exception:  # noqa: BLE001
                    images = []
                page_text = "\n".join(ln["text"] for ln in lines).strip()
                uncertain = bool(words) and _is_multicolumn(words, float(page.width))
                if uncertain:
                    summary["order_uncertain_pages"].append(page_idx)
                # 图表候选：有图且（近无文本 或 图片面积占比偏高）。
                page_area = float(page.width) * float(page.height) or 1.0
                image_area = sum(
                    max(0.0, float(im.get("x1", 0)) - float(im.get("x0", 0)))
                    * max(0.0, float(im.get("bottom", 0)) - float(im.get("top", 0)))
                    for im in images
                )
                chart_candidate = bool(images) and (len(page_text) < 200 or image_area / page_area > 0.25)
                if chart_candidate:
                    summary["chart_candidate_pages"].append(page_idx)
                if page_text:
                    text_page_set.add(page_idx)
                    page_text_last_first[page_idx] = (lines[0]["text"], lines[-1]["text"])
                elif "no_text_layer" not in page_flags:
                    page_flags.append("no_text_layer")
                if not page_text:
                    summary["no_text_pages"].append(page_idx)
                    flags = list(page_flags)
                    if chart_candidate:
                        flags.append("chart_candidate")
                    blocks.append(
                        make_block(
                            block_id=f"pdf-p{page_idx:04d}",
                            locator={"page": page_idx, "printed_page": printed},
                            kind="page",
                            text="",
                            flags=flags,
                        )
                    )
                page_block_ids: list[str] = []
                for order, line in enumerate(lines):
                    flags = ["order_uncertain"] if uncertain else []
                    block = make_block(
                        block_id=f"pdf-p{page_idx:04d}-b{order:03d}",
                        locator={
                            "page": page_idx,
                            "printed_page": printed,
                            "bbox": line["bbox"],
                            "order": order,
                        },
                        kind="paragraph",
                        text=line["text"],
                        flags=flags,
                    )
                    blocks.append(block)
                    page_block_ids.append(block["block_id"])
                for img_idx, im in enumerate(images):
                    flags = ["chart_candidate"] if chart_candidate else []
                    blocks.append(
                        make_block(
                            block_id=f"pdf-p{page_idx:04d}-img{img_idx}",
                            locator={
                                "page": page_idx,
                                "printed_page": printed,
                                "bbox": _bbox(
                                    float(im.get("x0", 0)),
                                    float(im.get("top", 0)),
                                    float(im.get("x1", 0)),
                                    float(im.get("bottom", 0)),
                                ),
                            },
                            kind="image",
                            text="",
                            flags=flags,
                        )
                    )
                if uncertain:
                    summary["page_candidates"].append(
                        {"page": page_idx, "printed_page": printed, "block_ids": page_block_ids}
                    )
    else:
        # 回退 pypdf：按 visitor 坐标粗分行，bbox 为近似值并注明。
        summary["backend"] = "pypdf-fallback"
        with _silence_pypdf():
            for page_idx, page in enumerate(reader.pages, 1):
                printed = labels[page_idx - 1] if page_idx - 1 < len(labels) else None
                fragments: list[tuple[float, float, str]] = []

                def _visitor(text, cm, tm, font_dict, font_size, _f=fragments):
                    if text and text.strip():
                        _f.append((float(tm[4]), float(tm[5]), text.strip()))

                try:
                    page.extract_text(visitor_text=_visitor)
                except Exception:  # noqa: BLE001
                    pass
                mb = page.mediabox
                page_height = float(mb.height)
                if not fragments:
                    summary["no_text_pages"].append(page_idx)
                    blocks.append(
                        make_block(
                            block_id=f"pdf-p{page_idx:04d}",
                            locator={"page": page_idx, "printed_page": printed},
                            kind="page",
                            text="",
                            flags=["no_text_layer"],
                        )
                    )
                    continue
                text_page_set.add(page_idx)
                fragments.sort(key=lambda f: (-f[1], f[0]))
                lines_text: list[str] = []
                cur_y: float | None = None
                cur: list[tuple[float, float, str]] = []
                for frag in fragments:
                    if cur_y is None or abs(frag[1] - cur_y) <= 3.0:
                        cur.append(frag)
                        cur_y = frag[1] if cur_y is None else cur_y
                    else:
                        lines_text.append(" ".join(f[2] for f in sorted(cur)))
                        cur, cur_y = [frag], frag[1]
                if cur:
                    lines_text.append(" ".join(f[2] for f in sorted(cur)))
                if lines_text:
                    page_text_last_first[page_idx] = (lines_text[0], lines_text[-1])
                for order, line_text in enumerate(lines_text):
                    blocks.append(
                        make_block(
                            block_id=f"pdf-p{page_idx:04d}-b{order:03d}",
                            locator={
                                "page": page_idx,
                                "printed_page": printed,
                                "bbox": None,
                                "bbox_note": f"pypdf 回退近似坐标，页高 {page_height}",
                                "order": order,
                            },
                            kind="paragraph",
                            text=line_text,
                            flags=[],
                        )
                    )

    summary["text_pages"] = len(text_page_set)
    relations: list[dict] = []
    for page_no in summary["no_text_pages"]:
        if any(p < page_no for p in text_page_set) and any(p > page_no for p in text_page_set):
            relations.append({"type": "non_text_page_between_text", "page": page_no})
    for page_no in sorted(text_page_set):
        nxt = page_no + 1
        if nxt in page_text_last_first and page_no in page_text_last_first:
            last_text = page_text_last_first[page_no][1].rstrip()
            if last_text and last_text[-1] not in _TERMINAL_PUNCT:
                relations.append({"type": "possible_continuation", "pages": [page_no, nxt]})
    seen_labels: dict[str, list[int]] = {}
    for idx, label in enumerate(labels, 1):
        if label:
            seen_labels.setdefault(label, []).append(idx)
    for label, pages in sorted(seen_labels.items()):
        if len(pages) > 1:
            relations.append({"type": "duplicate_printed_label", "label": label, "pages": pages})
    summary["cross_page_relations"] = relations

    return {
        **base,
        "status": "ok",
        "blocks": blocks,
        "summary": summary,
        "notes": [
            "印刷页标签仅在可得时填写，不可得为 None",
            "跨页关系为结构候选，需后续批次结合语义确认",
            "多栏存疑页保留页级候选，不强行确定阅读顺序",
        ],
    }


__all__ = ["extract_pdf"]
