#!/usr/bin/env python3
"""用 gh CLI 执行 Phase 0 补充检索：重名项目与关键词候选。

用法: python scripts/research/gh_search.py
输出: docs/research/name-collisions.json
      docs/research/github-search-samples.json
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "docs" / "research"

COLLISIONS = ["TenderAtlas", "TenderMatrix", "TenderCraft", "TenderStudio", "TenderKit"]
KEYWORDS = [
    "标书 in:name,description",
    "技术标 in:name,description",
    "施工组织设计 in:name,description",
    "招投标 in:name,description",
    "bid-writing in:name,description",
    "bid review in:name,description",
    "RFP evaluation in:name,description",
    "tender generation in:name,description",
    "construction tender in:name,description",
    "procurement agent skill in:name,description",
    "topic:bid-writing",
    "topic:tender-writing",
    "topic:tender-document",
    "topic:bid-document",
    "topic:proposal-generation",
]


def gh_search(query: str, limit: int) -> dict:
    cmd = [
        "gh",
        "api",
        "search/repositories",
        "--method",
        "GET",
        "-f",
        f"q={query}",
        "-f",
        "sort=stars",
        "-f",
        "order=desc",
        "-f",
        f"per_page={limit}",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=90)
    item = {
        "query": query,
        "status": "ok" if proc.returncode == 0 else f"error_{proc.returncode}",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "candidates": [],
    }
    if proc.returncode != 0:
        item["error"] = (proc.stderr or "")[:400]
        return item
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        item["status"] = "parse_error"
        item["error"] = str(exc)
        return item
    for r in data.get("items", []):
        lic = (r.get("license") or {}).get("spdx_id")
        item["candidates"].append(
            {
                "full_name": r.get("full_name"),
                "html_url": r.get("html_url"),
                "description": (r.get("description") or "")[:240],
                "stars": r.get("stargazers_count"),
                "pushed_at": r.get("pushed_at"),
                "license": lic,
                "archived": r.get("archived"),
                "language": r.get("language"),
            }
        )
    return item


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    collision_results = []
    for name in COLLISIONS:
        res = gh_search(f"{name} in:name", 5)
        collision_results.append(res)
        print(f"[collision] {name}: {len(res['candidates'])} 个候选 ({res['status']})")
        time.sleep(2)
    (OUT_DIR / "name-collisions.json").write_text(
        json.dumps(collision_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    keyword_results = []
    for term in KEYWORDS:
        res = gh_search(term, 10)
        keyword_results.append(res)
        print(f"[keyword] {term}: {len(res['candidates'])} 个候选 ({res['status']})")
        time.sleep(2)
    (OUT_DIR / "github-search-samples.json").write_text(
        json.dumps(keyword_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
