"""S68 首批交换批次发布：清册计数 + s38/s51 状态 -> sources.jsonl（脱敏）。

只写 ``LOCALAPPDATA/TenderBlueprint/s66-s72/books/<batch>`` 私有目录；
仓内只回计数与校验结论。留验 16 页在来源行标 blocked（held_out），
CER 缺人工稿标 unavailable。卡片需逐册提炼后由后续批次补入，本批
cards.jsonl 为空数组发布（不臆造卡片），manifest.gaps 明列缺口。
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tenderblueprint.distill.library_exchange import publish_batch, verify_batch  # noqa: E402
from scripts import book_regions as regions_mod  # noqa: E402


def _default_base() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home()) / "TenderBlueprint"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch", default="b1-inventory", help="批次名（私有子目录名）")
    parser.add_argument("--base", type=Path, default=None)
    args = parser.parse_args(argv)

    base = (args.base or _default_base()).resolve()
    inventory = json.loads(
        (base / "book-workspace" / "s28" / "inventory.json").read_text(encoding="utf-8")
    )
    held = regions_mod.load_held(base / "distill-six" / "ocr" / "held.json")
    books = {b["source_id"]: b for b in inventory.get("books") or []}

    # s38 终态映射到来源 status：review->ready（待审草稿），isolated->blocked（待分区处理）。
    queue_db = base / "book-workspace" / "s38" / "queue.sqlite"
    final_status: dict[str, str] = {}
    con = sqlite3.connect(f"file:{queue_db}?mode=ro", uri=True)
    try:
        for pid, status in con.execute("SELECT id, status FROM pages"):
            final_status[str(pid)] = "blocked" if status == "isolated" else "ready"
    finally:
        con.close()

    sources: list[dict] = []
    status_counter: Counter[str] = Counter()
    for page in inventory.get("pages") or []:
        book = books.get(page["source_id"]) or {}
        pid = str(page["page_id"])
        inv_status = page.get("status")
        if pid in held:
            status, reason = "blocked", "held_out"
        elif inv_status == "native_ok":
            status, reason = "ready", ""
        elif inv_status == "ocr_pending":
            status = final_status.get(pid, "blocked")
            reason = "" if status == "ready" else "isolated_pending_region_retry"
        elif inv_status == "image_plate":
            status, reason = "blocked", "image_plate"
        elif inv_status == "blank":
            status, reason = "blocked", "blank"
        else:
            status, reason = "blocked", f"unknown_status:{inv_status}"
        status_counter[status] += 1
        sources.append({
            "root_id": page.get("root_id"),
            "source_id": page.get("source_id"),
            "sha256": book.get("sha256"),
            "locator": {"page_id": pid, "page": page.get("page_no")},
            "status": status,
            "reason": reason,
        })

    gaps = [
        "cards_not_yet_extracted",
        "cer_unavailable_no_human_reference",
        "isolated_pages_pending_region_retry",
        "blind_holdout_frozen_by_C_pending",
    ]
    out_dir = base / "s66-s72" / "books" / args.batch
    manifest = publish_batch(out_dir, args.batch, sources, [], held_page_ids=set(held), gaps=gaps)
    checked = verify_batch(out_dir)

    per_root: Counter[str] = Counter()
    for row in sources:
        per_root[str(row["root_id"])] += 1
    print(json.dumps({
        "batch": args.batch,
        "manifest_status": manifest["status"],
        "verified": checked["status"],
        "sources_rows": manifest["files"]["sources.jsonl"]["rows"],
        "cards_rows": manifest["files"]["cards.jsonl"]["rows"],
        "held_blocked": manifest["held_blocked"],
        "status_counts": dict(status_counter),
        "per_root": dict(per_root),
        "gaps": gaps,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
