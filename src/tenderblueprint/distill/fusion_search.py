"""S71 分专业检索与 42 类对照（复用 S45/S26 既有语义，不改其行为）。

- 检索：优先复用 distill.retrieval 的分词/别名与过滤语义，在内存卡片
  上做分专业过滤（discipline 精确匹配、review_status、revoked），
  命中率/误用评估沿用 evaluate_index 的口径框架（此处为卡片层轻量版，
  不另起 SQLite 索引）；当前招标/图纸/清单事实优先由调用方事实参数
  注入 checks，冲突时保留双方并标 conflict 组。
- 42 类对照：逐类报告历史做法、书籍依据、交叉支持、冲突、候选与
  已审数量；新专题（不在 42 类内）独立列示。
- 版本失效/撤销：revoked source_id 集合过滤；superseded 卡退出现行版。
- 缺私有库时纯模板仍可用：空卡集只返回缺口报告，不编造内容。
"""

from __future__ import annotations

import copy
import re
from collections import Counter

from .catalog_coverage import UNIT_DEFS
from .retrieval import tokenize
from .fusion_batch import FusionError

CATEGORIES42 = tuple(name for _cat, name, _groups in UNIT_DEFS)
CATEGORY_BY_UNIT = {name: cat for cat, name, _g in UNIT_DEFS}


def _topic_hit(alias: str, texts: list[str]) -> bool:
    return any(alias == t or alias in t or t in alias for t in texts if t)


def card_matches_unit(card: dict, groups) -> bool:
    texts = [
        str(card.get("topic") or ""),
        str(card.get("discipline") or ""),
        *[str(s) for s in (card.get("applicability") or [])],
    ]
    return all(any(_topic_hit(alias, texts) for alias in group) for group in groups)


def category_of_card(card: dict) -> str | None:
    for cat, name, groups in UNIT_DEFS:
        if card_matches_unit(card, groups):
            return name
    return None


def search_cards(cards: list[dict], query: str, *, discipline: str | None = None,
                 review_status: str | None = None, revoked_sources=None,
                 limit: int = 10) -> dict:
    """卡片层检索：分词打分 + 分专业过滤 + 撤销过滤。

    返回 {hits: [{card_id, score, matched, category, lane,
    review_status, evidence}], excluded, total}。命中无证据卡仍列出
    并标 evidence=[]，不冒充可引用。
    """
    revoked = set(revoked_sources or [])
    q_tokens = set(tokenize(query or ""))
    hits: list[dict] = []
    excluded: list[dict] = []
    for card in cards:
        cid = str(card.get("card_id") or "")
        if card.get("superseded"):
            excluded.append({"card_id": cid, "reason": "superseded"})
            continue
        if any(ev.get("source_id") in revoked for ev in (card.get("evidence") or [])):
            excluded.append({"card_id": cid, "reason": "revoked_source"})
            continue
        if discipline and str(card.get("discipline") or "") != discipline:
            continue
        if review_status and str(card.get("review_status") or "") != review_status:
            continue
        haystack = " ".join([
            str(card.get("topic") or ""),
            str(card.get("discipline") or ""),
            " ".join(str(x) for x in (card.get("applicability") or [])),
            " ".join(str(x) for x in (card.get("steps") or [])),
        ])
        c_tokens = set(tokenize(haystack))
        matched = sorted(q_tokens & c_tokens)
        if not matched:
            continue
        score = len(matched)
        hits.append({
            "card_id": cid,
            "score": score,
            "matched": matched,
            "category": category_of_card(card),
            "lane": card.get("lane", ""),
            "discipline": card.get("discipline", ""),
            "review_status": card.get("review_status", ""),
            "evidence": copy.deepcopy(card.get("evidence") or []),
            "topic": card.get("topic", ""),
        })
    hits.sort(key=lambda h: (-h["score"], h["card_id"]))
    return {"query": query, "hits": hits[: max(int(limit), 0)],
            "excluded": excluded, "total": len(hits)}


def evaluate_cards(cards: list[dict], queries: list[dict], *, limit: int = 5) -> dict:
    """轻量评测：正例命中、禁用反例误用、缺证据、撤回、参数替换计数。"""
    per_query: list[dict] = []
    hit = forbidden = missing_evidence = 0
    for query in queries:
        qid = str(query.get("id") or "")
        discipline = query.get("discipline")
        result = search_cards(cards, str(query.get("text") or query.get("query") or ""),
                              discipline=discipline,
                              revoked_sources=query.get("revoked_sources"),
                              limit=limit if limit > 0 else 5)
        hit_ids = {h["card_id"] for h in result["hits"]}
        relevant = {str(x) for x in (query.get("relevant") or query.get("relevant_card_ids") or [])}
        forbidden_ids = {str(x) for x in (query.get("forbidden") or query.get("forbidden_card_ids") or [])}
        forb_hits = sorted(hit_ids & forbidden_ids)
        forb_hits and None
        is_hit = bool(relevant and (hit_ids & relevant))
        if is_hit:
            hit += 1
        if forb_hits:
            forbidden += 1
        no_evidence = [h["card_id"] for h in result["hits"] if not h.get("evidence")]
        if no_evidence:
            missing_evidence += 1
        per_query.append({
            "id": qid, "hit": is_hit if relevant else None,
            "forbidden_hits": forb_hits,
            "no_evidence_top": no_evidence[:3],
            "top_card_ids": [h["card_id"] for h in result["hits"]],
        })
    solvable = sum(1 for q in queries if q.get("relevant") or q.get("relevant_card_ids"))
    return {
        "query_count": len(queries),
        "solvable_count": solvable,
        "hit_count": hit,
        "hit_rate": round(hit / solvable, 4) if solvable else None,
        "forbidden_query_count": forbidden,
        "missing_evidence_query_count": missing_evidence,
        "per_query": per_query,
        "note": "卡片层轻量评测（合成标注口径）；SQLite 索引级评测沿用 retrieval.evaluate_index",
    }


def build_category_report(history_cards: list[dict], book_cards: list[dict],
                          *, revoked_sources=None) -> dict:
    """42 类逐类对照：历史做法/书籍依据/交叉支持/冲突/候选/已审计数。

    冲突定义：同一类内历史与书籍卡主题同名但 steps 文本不一致
    （归一化空白后比较），保留双方 card_id 不合并；新专题单列。
    """
    revoked = set(revoked_sources or [])

    def usable(card: dict) -> bool:
        if card.get("superseded"):
            return False
        return not any(ev.get("source_id") in revoked for ev in (card.get("evidence") or []))

    hist = [c for c in history_cards if usable(c)]
    books = [c for c in book_cards if usable(c)]
    units: list[dict] = []
    for cat, name, groups in UNIT_DEFS:
        h_match = [c for c in hist if card_matches_unit(c, groups)]
        b_match = [c for c in books if card_matches_unit(c, groups)]
        conflicts: list[dict] = []
        for hc in h_match:
            for bc in b_match:
                if str(hc.get("topic") or "") == str(bc.get("topic") or ""):
                    hs = re.sub(r"\s+", "", " ".join(hc.get("steps") or []))
                    bs = re.sub(r"\s+", "", " ".join(bc.get("steps") or []))
                    if hs and bs and hs != bs:
                        conflicts.append({
                            "history_card_id": hc.get("card_id"),
                            "book_card_id": bc.get("card_id"),
                            "topic": hc.get("topic"),
                            "disposition": "retain_both_no_splice",
                        })
        units.append({
            "category": cat,
            "unit": name,
            "history_count": len(h_match),
            "book_count": len(b_match),
            "cross_support": len(h_match) > 0 and len(b_match) > 0,
            "history_card_ids": sorted(str(c.get("card_id")) for c in h_match),
            "book_card_ids": sorted(str(c.get("card_id")) for c in b_match),
            "conflicts": conflicts,
            "candidate_count": sum(1 for c in h_match + b_match if c.get("review_status") != "verified"),
            "verified_count": sum(1 for c in h_match + b_match if c.get("review_status") == "verified"),
            "blocked_count": sum(1 for c in (history_cards + book_cards)
                                  if category_of_card(c) == name and c.get("review_status") == "blocked"),
        })
    extra_topics: dict[str, list[str]] = {}
    for card in hist + books:
        if category_of_card(card) is None:
            extra_topics.setdefault(str(card.get("topic") or "(无主题)"), []).append(str(card.get("card_id")))
    summary = {
        "planned_units": len(UNIT_DEFS),
        "units_with_history": sum(1 for u in units if u["history_count"]),
        "units_with_books": sum(1 for u in units if u["book_count"]),
        "units_cross_supported": sum(1 for u in units if u["cross_support"]),
        "conflict_pairs": sum(len(u["conflicts"]) for u in units),
        "candidate_cards": sum(1 for c in hist + books if c.get("review_status") != "verified"),
        "verified_cards": sum(1 for c in hist + books if c.get("review_status") == "verified"),
        "extra_topic_count": len(extra_topics),
    }
    return {
        "format": "tenderblueprint-fusion-category-report/1",
        "units": units,
        "extra_topics": {k: sorted(v) for k, v in sorted(extra_topics.items())},
        "summary": summary,
        "note": "冲突保留双方不拼接；verified 仅接受可核查人工记录；缺私有库时计数为 0，不编造内容",
    }


def apply_parameter_replacement(card: dict, replacements: dict) -> dict:
    """参数替换：按 key 替换 value 并记录新旧；缺 key 显式报错不臆造。"""
    if not isinstance(replacements, dict) or not replacements:
        raise FusionError("parameter_replacement_required", "参数替换须给出 replacements（key→新值）")
    updated = copy.deepcopy(card)
    by_key = {p.get("key"): p for p in updated.get("parameters") or []}
    records: list[dict] = []
    for key, new_value in replacements.items():
        if key not in by_key:
            raise FusionError("parameter_key_missing", f"卡片缺少参数 key: {key}", {"key": key})
        old = by_key[key].get("value")
        by_key[key]["value"] = new_value
        records.append({"key": key, "old": old, "new": new_value})
    updated["parameter_replacements"] = records
    return updated


__all__ = [
    "CATEGORIES42",
    "CATEGORY_BY_UNIT",
    "apply_parameter_replacement",
    "build_category_report",
    "card_matches_unit",
    "category_of_card",
    "evaluate_cards",
    "search_cards",
]
