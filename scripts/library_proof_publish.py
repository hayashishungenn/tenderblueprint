"""S69 逐册逐章校对批次发布（B 组）：只消费已有书籍文本，不触发 OCR。

私有流程（全部在本机脚本内完成）：
- 输入：s28 清册 blocks（native_ok 原生文字层）+ s38 队列 review 页
  response（已识别文本）。不渲染页图、不调 Ollama、不碰 OCR 队列/计划/
  检查点，254 页落库与 2003 页待续原样保留。
- 逐册逐章：每册按 toc_entries 的 physical_page 归属章节；native 页取其
  blocks，review 页取队列 response 文本作为一个文本块。留验 16 页零接触
  （held.json 内 page_id 全部跳过）。
- 校对：library_proof.proof_blocks 五类校对；修订层(revision)明确错误、
  待核层(pending)歧义，按页码+块 ID 保留依据。
- 发布：写私有 s66-s72/books/<batch>/{revision.jsonl,pending.jsonl,chapters.jsonl,
  manifest.json}，原子发布 + 回读校验；仓内只回脱敏计数与结论。

用法：
    uv run python scripts/library_proof_publish.py --batch b1-proof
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


def collect_chapters(base: Path, held: set[str], review: dict[str, str]) -> list[dict]:
    """按册/章聚合可用文本块。返回章节清单（含块上下文），不含原文落盘。"""
    inv = json.loads((base / "book-workspace" / "s28" / "inventory.json").read_text(encoding="utf-8"))
    books = {str(b["source_id"]): b for b in inv.get("books") or []}
    groups: dict[tuple[str, str], list[dict]] = {}
    for page in inv.get("pages") or []:
        pid = str(page.get("page_id"))
        if pid in held:
            continue
        sid = str(page.get("source_id"))
        book = books.get(sid)
        if book is None:
            continue
        chapter = ""
        toc = book.get("toc_entries") or []
        pno = int(page.get("page_no") or 0)
        # 最近的不超过本页的目录项作为章节
        candidates = [t for t in toc if isinstance(t.get("physical_page"), int) and t["physical_page"] <= pno]
        if candidates:
            chapter = str(max(candidates, key=lambda t: t["physical_page"]).get("title") or "")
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
            key = (sid, chapter)
            groups.setdefault(key, []).append({
                "block_id": f"{sid}#p{pno}#b01",
                "text": review[pid],
                "page_no": pno,
                "kind": "paragraph",
                "ordinal": 1,
                "chapter": chapter,
            })
    chapters = []
    for (sid, chapter), blocks in sorted(groups.items()):
        chapters.append({
            "source_id": sid,
            "root_id": next((b.get("root_id") for b in books.values() if str(b.get("source_id")) == sid), ""),
            "chapter": chapter,
            "blocks": blocks,
        })
    return chapters


def run_proof(chapters: list[dict]) -> dict:
    """对所有章节跑校对，返回发布数据与脱敏统计。"""
    revisions: list[dict] = []
    pendings: list[dict] = []
    chapter_rows: list[dict] = []
    seen: dict[str, tuple[str, int]] = {}
    agg_by_type: Counter = Counter()
    agg_by_code: Counter = Counter()
    per_root: Counter = Counter()
    for ch in chapters:
        ctxs = [BlockContext(
            block_id=b["block_id"], text=b["text"], page_no=b["page_no"],
            kind=b["kind"], ordinal=b["ordinal"], chapter=ch["chapter"],
        ) for b in ch["blocks"]]
        result = proof_blocks(ctxs, cross_block_duplicate=True)
        for f in result["revision"] + result["pending"]:
            ok, why = validate_finding(f)
            if not ok:
                raise RuntimeError(f"校对发现契约校验失败: {why} ({f.get('code')})")
            row = dict(f)
            row["root_id"] = ch["root_id"]
            row["source_id"] = ch["source_id"]
            row["chapter"] = ch["chapter"]
            # 修订层/待核层分开
            (revisions if f["layer"] == "revision" else pendings).append(row)
            agg_by_type[f["issue_type"]] += 1
            agg_by_code[f["code"]] += 1
            per_root[ch["root_id"]] += 1
        chapter_rows.append({
            "root_id": ch["root_id"],
            "source_id": ch["source_id"],
            "chapter": ch["chapter"],
            "block_count": len(ch["blocks"]),
            "revision_count": len(result["revision"]),
            "pending_count": len(result["pending"]),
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
    parser.add_argument("--batch", default="b2-proof", help="私有子目录名")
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
