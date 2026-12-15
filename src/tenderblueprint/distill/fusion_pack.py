"""S71 离线重建与空库纯模板（断开原始根不读原件）。

- 离线包重建：只读已导入的 fusion-summary/holdout-freeze 与内存卡片，
  输出 42 类对照与检索样例；resolver=None 时来源状态 unverified，
  不回读原件、不联网。基于 retrieval.normalize_revoked 语义处理撤销。
- 空库纯模板：无卡时返回 42 类全 no_sample 的报告与缺口说明，
  照常可供 main 接入的纯模板入口使用（不编造正文）。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from .fusion_batch import FusionError
from .fusion_search import build_category_report, search_cards
from .retrieval import normalize_revoked


def rebuild_offline(hist_cards: list[dict], book_cards: list[dict], *,
                    revocations=None, resolver=None) -> dict:
    """离线重建：只读内存卡与已存摘要口径，不读原始根。

    resolver 给定时按 retrieval 语义核验来源哈希状态（ok/changed/
    missing）；为空时状态 unverified。revocations 经 normalize_revoked
    归一后从对照与检索中排除（retain 计数但标 blocked）。
    """
    revoked = normalize_revoked(revocations)
    applied = sorted(revoked)

    def _source_status(card: dict, source_id: str) -> str:
        if source_id in revoked:
            return "revoked"
        if resolver is None:
            return "unverified"
        data = None
        try:
            data = resolver(source_id)
        except Exception:
            return "unverified"
        if data is None:
            return "missing"
        import hashlib

        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        expected = ""
        for ev in (card.get("evidence") or []):
            if ev.get("source_id") == source_id:
                expected = str(ev.get("sha256") or "")
                break
        if not expected:
            return "unverified"
        return "ok" if hashlib.sha256(raw).hexdigest() == expected else "changed"

    statuses: dict[str, str] = {}
    for card in hist_cards + book_cards:
        for ev in (card.get("evidence") or []):
            sid = str(ev.get("source_id") or "")
            if sid and sid not in statuses:
                statuses[sid] = _source_status(card, sid)

    report = build_category_report(hist_cards, book_cards, revoked_sources=revoked)
    sample = search_cards(hist_cards + book_cards, "屋面防水 卷材",
                          revoked_sources=revoked, limit=5)
    return {
        "format": "tenderblueprint-fusion-rebuild/1",
        "offline": True,
        "revoked_applied": applied,
        "source_statuses": statuses,
        "category_summary": report["summary"],
        "extra_topic_count": len(report["extra_topics"]),
        "sample_hit_count": len(sample["hits"]),
    }


def empty_library_template() -> dict:
    """空库纯模板：42 类全缺口报告（纯模板仍可用，不编造）。"""
    report = build_category_report([], [])
    return {
        "available": False,
        "reason": "empty_library",
        "category_report": report,
        "note": "缺私有库时纯模板入口照常可用；42 类计数为 0，等待 A/B 已发布批次增量导入",
    }


def load_fusion_summary(fusion_dir: Path | str) -> dict:
    """读取 fusion 子目录落盘摘要（仅元数据文件，不读原件）。"""
    base = Path(fusion_dir)
    path = base / "fusion-summary.json"
    if not path.is_file():
        raise FusionError("summary_missing", f"融合摘要不存在: {path.name}", {"file": path.name})
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FusionError("summary_invalid", f"融合摘要不可读: {exc}") from exc
    if not isinstance(doc, dict):
        raise FusionError("summary_invalid", "融合摘要必须是对象")
    return copy.deepcopy(doc)


__all__ = [
    "empty_library_template",
    "load_fusion_summary",
    "rebuild_offline",
]
