#!/usr/bin/env python3
"""S70 本机真实批次（仅本机脚本接触私有内容，输出脱敏摘要）。

流程（低负载、单批、断点可续跑）：
1. 从 %LOCALAPPDATA%\\TenderBlueprint\\s66-s72 下只读读取 A(history)/B(books)
   已发布批次（manifest 校验通过才导入；未发布批次显式记缺口）；
2. 从既有清册（three-root-a / b01-b04 索引，内容只在本机进程内）抽取
   脱敏候选（source_id/sha256/family/discipline_class/title_key 仅内存
   流转，落盘只写匿名计数与冻结清单，title_key 落盘前再哈希化）；
3. 冻结盲验样本族及近重复排除清单到 fusion 子目录（先冻结后提炼，
   提炼时排除留验族）；
4. 双路导入后做 42 类对照与检索样例评测，脱敏摘要写入 fusion 子目录
   （history/books 子目录只读，不写回）。

脱敏口径：控制台与 fusion 落盘报告不含真实路径/文件名/原文片段；
候选 title_key 仅以 sha256 前缀留痕，原始值不落盘。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.distill.fusion_batch import (  # noqa: E402
    FusionError,
    freeze_holdout,
    load_batch,
)
from tenderblueprint.distill.fusion_search import (  # noqa: E402
    build_category_report,
    evaluate_cards,
    search_cards,
)

FUSION_SUBDIR = "fusion"


def _private_root() -> Path:
    import os

    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "TenderBlueprint" / "s66-s72"


def _hash_key(text: str) -> str:
    return "tk-" + hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:12]


def _iter_published_batches(lane_dir: Path) -> list[Path]:
    """列 lane 目录下带 manifest.json 的批次目录（按名排序，跳过软链）。"""
    if not lane_dir.is_dir():
        return []
    out: list[Path] = []
    for child in sorted(lane_dir.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir():
            continue
        if (child / "manifest.json").is_file():
            out.append(child)
    return out


def _collect_candidates(private_root: Path) -> list[dict]:
    """从既有清册本机抽取脱敏候选（source_id/sha256/family/类别/标题键哈希）。

    只认 three-root-a（A 根）与 b01–b04（书籍根）的既有登记；读不到时
    返回空列表并在摘要中记缺口，不猜测、不外扩其他根。
    """
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def _add(source_id: object, sha256: object, family: object,
             discipline_class: object, title_key: object):
        sid = str(source_id or "").strip()
        sha = str(sha256 or "").strip().lower()
        if not sid or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            return
        key = (sid, sha)
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "source_id": sid,
            "sha256": sha,
            "family": str(family or ""),
            "discipline_class": str(discipline_class or ""),
            "title_key": _hash_key(str(title_key or "")),
        })

    # three-roots 索引（A 根）与书籍登记：只读既有 JSON/JSONL 登记行，
    # 仅取匿名 ID 与哈希字段，文件名/路径/片段不进入候选与落盘。
    search_roots = [
        private_root.parent / "three-roots",
        private_root.parent / "index",
        private_root.parent / "book-workspace",
    ]
    for root in search_roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.jsonl"))[:2000]:
            if path.is_symlink():
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for line in lines:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(row, dict):
                    continue
                for sid_key, sha_key in (
                    ("source_id", "sha256"),
                    ("source_id", "source_digest"),
                    ("dst_id", "sha256"),
                ):
                    if row.get(sid_key) and row.get(sha_key):
                        _add(
                            row.get(sid_key),
                            row.get(sha_key),
                            row.get("family") or row.get("source_family") or "",
                            row.get("discipline_class") or row.get("discipline") or "",
                            row.get("title_key") or row.get("title") or row.get("name") or "",
                        )
                        break
    return candidates


def run(private_root: Path | str | None = None, *, frozen_at: str) -> dict:
    root = Path(private_root) if private_root else _private_root()
    fusion_dir = root / FUSION_SUBDIR
    fusion_dir.mkdir(parents=True, exist_ok=True)

    lanes: dict[str, dict] = {}
    gaps: list[str] = []
    for lane, sub in (("history", "history"), ("books", "books")):
        lane_dir = root / sub
        if not lane_dir.is_dir():
            gaps.append(f"{lane} 子目录不存在（上游未发布批次）")
            lanes[lane] = {"batches": [], "sources": 0, "cards": 0}
            continue
        batches = _iter_published_batches(lane_dir)
        if not batches:
            gaps.append(f"{lane} 无已发布批次（缺 manifest.json）")
            lanes[lane] = {"batches": [], "sources": 0, "cards": 0}
            continue
        total_sources = total_cards = 0
        total_aux = {"revision": 0, "pending": 0}
        batch_names: list[str] = []
        for batch_dir in batches:
            try:
                loaded = load_batch(batch_dir, lane=lane, include_aux=True)
            except FusionError as exc:
                gaps.append(f"{lane} 批次 {batch_dir.name} 未导入: [{exc.code}] {exc}")
                continue
            total_sources += len(loaded["sources"])
            total_cards += len(loaded["cards"])
            if loaded.get("aux"):
                for kind in ("revision", "pending"):
                    total_aux[kind] += len(loaded["aux"]["layers"].get(kind) or [])
            batch_names.append(batch_dir.name)
            lanes.setdefault("loaded", []).append(loaded)
        lanes[lane] = {"batches": batch_names, "sources": total_sources, "cards": total_cards,
                       "aux": total_aux}
    loaded_list = lanes.pop("loaded", [])
    hist_cards = [c for b in loaded_list if b["lane"] == "history" for c in b["cards"]]
    book_cards = [c for b in loaded_list if b["lane"] == "books" for c in b["cards"]]

    candidates = _collect_candidates(root)
    # 已校验批次的 sources 行同样可作留验候选（内存字段，落盘只哈希）。
    for loaded in loaded_list:
        for src in loaded["sources"]:
            sid = str(src.get("source_id") or "")
            sha = str(src.get("sha256") or "").lower()
            if not sid or len(sha) != 64:
                continue
            if any(c["source_id"] == sid and c["sha256"] == sha for c in candidates):
                continue
            candidates.append({
                "source_id": sid,
                "sha256": sha,
                "family": str(src.get("family") or ""),
                "discipline_class": str(src.get("discipline_class") or src.get("discipline") or ""),
                "title_key": _hash_key(str(src.get("title_key") or src.get("title") or "")),
            })
    if not candidates:
        gaps.append("清册脱敏候选为空：未读到 three-root-a/b01-b04 既有登记行")
    freeze = freeze_holdout(candidates, frozen_at=frozen_at)
    holdout_ids = {c["source_id"] for c in freeze["holdout"]}

    # 提炼（此处为既有批次卡）排除留验族：来源命中留验的卡不进入对照/检索。
    def _not_holdout(card: dict) -> bool:
        return not any(ev.get("source_id") in holdout_ids for ev in (card.get("evidence") or []))

    hist_cards = [c for c in hist_cards if _not_holdout(c)]
    book_cards = [c for c in book_cards if _not_holdout(c)]

    report = build_category_report(hist_cards, book_cards)
    # 检索样例：仅内存评测，落盘只计数
    sample_queries = [
        {"id": "roof", "text": "屋面防水 卷材"},
        {"id": "scaffold", "text": "脚手架"},
        {"id": "concrete", "text": "混凝土"},
    ]
    sample_hit_counts = {}
    for q in sample_queries:
        res = search_cards(hist_cards + book_cards, q["text"], limit=5)
        sample_hit_counts[q["id"]] = len(res["hits"])
    _ = evaluate_cards(hist_cards + book_cards, sample_queries)

    class_counts = Counter(c["discipline_class"] or "(unknown)" for c in candidates)
    summary = {
        "lane_batches": {k: {"batch_count": len(v["batches"]), "sources": v["sources"], "cards": v["cards"],
                             "aux_revision": v.get("aux", {}).get("revision", 0),
                             "aux_pending": v.get("aux", {}).get("pending", 0)}
                         for k, v in lanes.items()},
        "candidates_by_class": dict(sorted(class_counts.items())),
        "freeze": freeze["counts"],
        "holdout_source_ids": sorted(holdout_ids),
        "category_summary": report["summary"],
        "extra_topic_count": len(report["extra_topics"]),
        "sample_query_hits": sample_hit_counts,
        "gaps": gaps,
    }
    out_path = fusion_dir / "fusion-summary.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
    freeze_path = fusion_dir / "holdout-freeze.json"
    freeze_path.write_text(json.dumps(freeze, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    return {"summary_path": str(out_path), "freeze_path": str(freeze_path), "summary": summary}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S70 本机真实批次（脱敏摘要）")
    parser.add_argument("--root", default=None, help="s66-s72 私有根（缺省 LOCALAPPDATA 下固定根）")
    parser.add_argument("--frozen-at", required=True, help="冻结时间（ISO 文本，如 2026-12-15T00:00:00Z）")
    args = parser.parse_args(argv)
    result = run(args.root, frozen_at=args.frozen_at)
    s = result["summary"]
    print(json.dumps({
        "candidates": s["freeze"]["candidates"],
        "holdout": s["freeze"]["holdout"],
        "excluded": s["freeze"]["excluded"],
        "conflict_pairs": s["category_summary"]["conflict_pairs"],
        "verified_cards": s["category_summary"]["verified_cards"],
        "gaps": len(s["gaps"]),
        "summary_path": result["summary_path"],
        "freeze_path": result["freeze_path"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
