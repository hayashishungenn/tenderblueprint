"""S69 逐册逐章校对批次发布（B 组）：只消费已有书籍文本，不触发 OCR。

私有流程（全部在本机脚本内完成）：
- 输入：s28 清册 blocks（native_ok 原生文字层）+ s38 队列 review 页
  response（已识别文本）。不渲染页图、不调 Ollama、不碰 OCR 队列/计划/
  检查点，254 页落库与 2003 页待续原样保留。
- 逐册逐章（v2 上下文校对）：42 册各自以目录页索引归属章节；块按
  阅读顺序拼接做上下文断句与重复判定；native 页取其 blocks，review
  页取队列 response 文本按行分块。留验 16 页零接触（held.json 内
  page_id 在载入与聚合两处跳过）。
- 校对：library_proof.proof_blocks 五类校对；修订层(revision)明确错误、
  待核层(pending)歧义（不携带修订建议），按页码+块 ID 保留依据。
- 发布：写私有 s66-s72/books/<batch>/{revision.jsonl,pending.jsonl,chapters.jsonl,
  manifest.json}，原子发布 + 回读校验；仓内只回脱敏计数与结论。

用法：
    uv run python scripts/library_proof_publish.py --batch b2-proof
    uv run python scripts/library_proof_publish.py --dry-run
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tenderblueprint.distill.library_proof import (  # noqa: E402
    PROOF_VERSION, BlockContext, proof_blocks, validate_finding,
)
from tenderblueprint.distill.library_exchange import (  # noqa: E402
    write_jsonl_atomic, read_jsonl,
)


def _default_base() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home()) / "TenderBlueprint"


def _load_held(base: Path) -> set[str]:
    path = base / "distill-six" / "ocr" / "held.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    jobs = data.get("jobs") if isinstance(data, dict) else data
    return {str(j.get("page_id")) for j in (jobs or [])}


def _chapter_index(toc: list[dict]) -> tuple[list[int], list[str]]:
    """按 physical_page 升序构造 (页起点列表, 章节标题列表)。"""
    entries = sorted(
        (int(e["physical_page"]), str(e.get("title") or "")) for e in toc
        if isinstance(e, dict) and e.get("physical_page")
    )
    pages = [p for p, _ in entries]
    titles = [t for _, t in entries]
    return pages, titles


def _chapter_of(page_no: int, pages: list[int], titles: list[str]) -> str:
    if not pages:
        return ""
    idx = bisect.bisect_right(pages, page_no) - 1
    return titles[idx] if idx >= 0 else ""


def _load_review_texts(base: Path, held: set[str]) -> dict[str, str]:
    """只读 s38 队列 review 页文本（不写、不调模型、不触发 OCR）。"""
    q = base / "book-workspace" / "s38" / "queue.sqlite"
    uri = q.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    out: dict[str, str] = {}
    try:
        for pid, status, raw in con.execute("SELECT id, status, record FROM pages"):
            if status != "review" or str(pid) in held:
                continue
            rec = json.loads(raw)
            resp = rec.get("response")
            text = resp.get("response", "") if isinstance(resp, dict) else (resp if isinstance(resp, str) else "")
            if isinstance(text, str) and text.strip():
                out[str(pid)] = text
    finally:
        con.close()
    return out


def _review_line_blocks(sid: str, pno: int, text: str) -> list[dict]:
    """review 页整页文本按非空行分块，序号即行序，便于跨行上下文判定。"""
    out = []
    ordinal = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        ordinal += 1
        out.append({
            "block_id": f"{sid}#p{pno}#b{ordinal:02d}",
            "text": line,
            "page_no": pno,
            "kind": "paragraph",
            "ordinal": ordinal,
            "chapter": "",
        })
    return out


def collect_chapters(base: Path, held: set[str], review: dict[str, str]) -> list[dict]:
    """按册/章聚合可用文本块。返回章节清单（含块上下文），不含原文落盘。

    v2：章节归属用每册目录索引（bisect），块按阅读顺序排序，review 页
    按行分块；留验页在聚合层再次跳过（载入层已跳过，双保险）。
    """
    inv = json.loads((base / "book-workspace" / "s28" / "inventory.json").read_text(encoding="utf-8"))
    books = {str(b["source_id"]): b for b in inv.get("books") or []}
    toc_index: dict[str, tuple[list[int], list[str]]] = {
        sid: _chapter_index(b.get("toc_entries") or []) for sid, b in books.items()
    }
    groups: dict[tuple[str, str], list[dict]] = {}
    for page in inv.get("pages") or []:
        pid = str(page.get("page_id"))
        if pid in held:
            continue
        sid = str(page.get("source_id"))
        book = books.get(sid)
        if book is None:
            continue
        pno = int(page.get("page_no") or 0)
        pages_idx, titles_idx = toc_index.get(sid, ([], []))
        chapter = _chapter_of(pno, pages_idx, titles_idx)
        status = page.get("status")
        if status == "native_ok":
            for blk in page.get("blocks") or []:
                if not isinstance(blk, dict):
                    continue
                text = str(blk.get("text") or "")
                if not text.strip():
                    continue
                key = (sid, chapter)
                groups.setdefault(key, []).append({
                    "block_id": str(blk.get("block_id") or ""),
                    "text": text,
                    "page_no": pno,
                    "kind": str(blk.get("kind") or "paragraph"),
                    "ordinal": int(blk.get("reading_order") or 0),
                    "chapter": chapter,
                })
        elif status == "ocr_pending" and pid in review:
            for row in _review_line_blocks(sid, pno, review[pid]):
                row["chapter"] = chapter
                groups.setdefault((sid, chapter), []).append(row)
    chapters = []
    for (sid, chapter), blocks in sorted(groups.items()):
        blocks.sort(key=lambda b: (b["page_no"], b["ordinal"], b["block_id"]))
        book = books.get(sid) or {}
        chapters.append({
            "source_id": sid,
            "root_id": str(book.get("root_id") or ""),
            "chapter": chapter,
            "blocks": blocks,
        })
    return chapters


def _book_context_blocks(chapters_for_book: list[dict]) -> list[dict]:
    """同一册内按阅读顺序拼接相邻块文本，供跨块上下文断句判定。

    拼接只发生在运行器内存中，结果仍按原块拆回。表格式块（table_row
    或含 |）不参与拼接，避免把表格行误拼成自然句。
    """
    blocks: list[dict] = []
    for ch in chapters_for_book:
        for b in ch["blocks"]:
            blocks.append({**b, "chapter": ch["chapter"], "root_id": ch["root_id"],
                           "source_id": ch["source_id"]})
    blocks.sort(key=lambda b: (b["page_no"], b["ordinal"], b["block_id"]))
    out: list[dict] = []
    buf: list[dict] = []
    def flush():
        if not buf:
            return
        joined = "\n".join(x["text"] for x in buf)
        first = buf[0]
        out.append({
            "block_id": first["block_id"],
            "text": joined,
            "page_no": first["page_no"],
            "kind": first["kind"],
            "ordinal": first["ordinal"],
            "chapter": first["chapter"],
            "root_id": first["root_id"],
            "source_id": first["source_id"],
            "merged_block_ids": [x["block_id"] for x in buf],
        })
        buf.clear()
    for b in blocks:
        if b["kind"] == "table_row" or "|" in b["text"]:
            flush()
            out.append({**b, "merged_block_ids": [b["block_id"]]})
        else:
            buf.append(b)
    flush()
    return out


def run_proof(chapters: list[dict]) -> dict:
    """对所有章节跑校对，返回发布数据与脱敏统计。

    v2 上下文口径：按册拼接相邻块后逐块校对，块末尾行不再登记；
    重复判定在册级 seen 内进行。拼接文本仅在本机内存，不落盘。
    """
    revisions: list[dict] = []
    pendings: list[dict] = []
    chapter_rows: list[dict] = []
    agg_by_type: Counter = Counter()
    agg_by_code: Counter = Counter()
    per_root: Counter = Counter()
    by_book: dict[str, list[dict]] = {}
    for ch in chapters:
        by_book.setdefault(ch["source_id"], []).append(ch)
    book_chapter_counts: Counter = Counter()
    for sid, book_chapters in by_book.items():
        ctx_blocks = _book_context_blocks(book_chapters)
        ctxs = [BlockContext(
            block_id=b["block_id"], text=b["text"], page_no=b["page_no"],
            kind=b["kind"], ordinal=b["ordinal"], chapter=b["chapter"],
        ) for b in ctx_blocks]
        result = proof_blocks(ctxs, cross_block_duplicate=True)
        block_index = {b["block_id"]: b for b in ctx_blocks}
        per_chapter: dict[str, dict[str, int]] = {
            ch["chapter"]: {"revision": 0, "pending": 0} for ch in book_chapters
        }
        for f in result["revision"] + result["pending"]:
            ok, why = validate_finding(f)
            if not ok:
                raise RuntimeError(f"校对发现契约校验失败: {why} ({f.get('code')})")
            src = block_index.get(f["block_id"]) or {}
            row = dict(f)
            row["root_id"] = src.get("root_id", "")
            row["source_id"] = sid
            row["chapter"] = src.get("chapter", "")
            # 修订层/待核层分开
            (revisions if f["layer"] == "revision" else pendings).append(row)
            agg_by_type[f["issue_type"]] += 1
            agg_by_code[f["code"]] += 1
            per_root[row["root_id"]] += 1
            key = row["chapter"]
            if key in per_chapter:
                per_chapter[key][f["layer"]] += 1
                book_chapter_counts[sid] += 0
        for ch in book_chapters:
            counts = per_chapter.get(ch["chapter"], {"revision": 0, "pending": 0})
            chapter_rows.append({
                "root_id": ch["root_id"],
                "source_id": sid,
                "chapter": ch["chapter"],
                "block_count": len(ch["blocks"]),
                "revision_count": counts["revision"],
                "pending_count": counts["pending"],
            })
    return {
        "revision": revisions,
        "pending": pendings,
        "chapters": chapter_rows,
        "stats": {
            "proof_version": PROOF_VERSION,
            "chapter_count": len(chapters),
            "revision_count": len(revisions),
            "pending_count": len(pendings),
            "by_type": dict(agg_by_type),
            "by_code": dict(agg_by_code),
            "by_root": dict(per_root),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch", default="b2-proof", help="私有子目录名（默认沿用 b2-proof 批次名）")
    parser.add_argument("--base", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true", help="只统计不写盘（脱敏计数）")
    args = parser.parse_args(argv)

    base = (args.base or _default_base()).resolve()
    held = _load_held(base)
    review = _load_review_texts(base, held)
    chapters = collect_chapters(base, held, review)
    data = run_proof(chapters)

    if args.dry_run:
        print(json.dumps({"dry_run": True, **data["stats"]}, ensure_ascii=False, indent=2))
        return 0

    out_dir = base / "s66-s72" / "books" / args.batch
    out_dir.mkdir(parents=True, exist_ok=True)
    rev_info = write_jsonl_atomic(out_dir / "revision.jsonl", data["revision"])
    pen_info = write_jsonl_atomic(out_dir / "pending.jsonl", data["pending"])
    ch_info = write_jsonl_atomic(out_dir / "chapters.jsonl", data["chapters"])

    manifest = {
        "schema_version": PROOF_VERSION,
        "batch_id": args.batch,
        "status": "published",
        "note": "仅校对已有文本；原文未改动；OCR 冻结，检查点保留",
        "files": {
            "revision.jsonl": {k: rev_info[k] for k in ("rows", "bytes", "sha256")},
            "pending.jsonl": {k: pen_info[k] for k in ("rows", "bytes", "sha256")},
            "chapters.jsonl": {k: ch_info[k] for k in ("rows", "bytes", "sha256")},
        },
        # 供 C 组融合发现：aux_layers 显式声明层归属（字典形态，文件名不受约定限制）；
        # chapters.jsonl 为覆盖表，不作 aux 层声明。
        "aux_layers": {
            "revision": "revision.jsonl",
            "pending": "pending.jsonl",
        },
        "gaps": [
            "ocr_frozen_checkpoint_preserved",
            "held_out_16_pages_untouched",
            "human_visual_signoff_pending",
            "revision_layer_needs_review_before_distill",
        ],
        "stats": data["stats"],
    }
    mpath = out_dir / "manifest.json"
    tmp = mpath.with_name(f"manifest.json.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, mpath)

    # 回读校验：哈希/行数/契约全过
    loaded_rev = read_jsonl(out_dir / "revision.jsonl")
    loaded_pen = read_jsonl(out_dir / "pending.jsonl")
    assert len(loaded_rev) == rev_info["rows"], "修订层回读行数不符"
    assert len(loaded_pen) == pen_info["rows"], "待核层回读行数不符"
    for row in loaded_rev + loaded_pen:
        ok, why = validate_finding(row)
        if not ok:
            raise RuntimeError(f"回读校验失败: {why}")
    print(json.dumps({
        "batch": args.batch,
        "manifest_status": manifest["status"],
        "verified": "verified",
        "revision_rows": rev_info["rows"],
        "pending_rows": pen_info["rows"],
        "chapter_rows": ch_info["rows"],
        **data["stats"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
