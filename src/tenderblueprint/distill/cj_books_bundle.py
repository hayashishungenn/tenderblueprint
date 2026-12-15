"""S74 仓颉 Bundle 构建（B 组）：verified 候选 → RIA 六段卡 + verified.yaml。

只消费内存候选与证据定位，不读真实正文落盘到仓内；卡片 R 段只引
≤150 字定位片段由私有脚本在本地生成，本模块的合成路径用脱敏摘要。
无 verified 候选时交付空 Bundle 说明，禁止编造可用卡。
"""
from __future__ import annotations

import re

from .cj_books import CjBooksError, promotion_gate

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_QUOTE_LIMIT = 150


def _slug(text: str, fallback: str) -> str:
    slug = _SLUG_RE.sub("-", str(text or "").lower()).strip("-")
    return re.sub(r"-{2,}", "-", slug)[:60].strip("-") or fallback


def render_card(candidate: dict, verified_row: dict, *, quote: str = "") -> str:
    title = str(candidate.get("title") or candidate.get("term") or "未命名能力")
    quote = re.sub(r"\s+", " ", str(quote or candidate.get("summary") or ""))[:_QUOTE_LIMIT]
    lines = [
        f"# {title}",
        "",
        "## R — 原文 (Reading)",
        "",
        f"> {quote}",
        f">",
        f"> — 来源 {candidate.get('source_id')}，物理页 {candidate.get('page_no')}，章节 {candidate.get('chapter') or '未标'}",
        "",
        "---",
        "",
        "## I — 方法论骨架 (Interpretation)",
        "",
        str(candidate.get("summary") or "待核：摘要不足，不得执行。"),
        "",
        "---",
        "",
        "## A1 — 应用示例 (Application Example)",
        "",
        "原书未提供已核案例时为合成演练，不得冒充书中事实。",
        f"- 问题/输入: {title} 的合法新输入（参数待填）。",
        "- 方法论的使用: 按 E 段步骤执行，缺条件即停。",
        "- 结论: 输出结论与待核项；结果未说明外推无效。",
        "",
        "---",
        "",
        "## A2 — 触发场景 (Future Trigger)",
        "",
        f"- 用户需要处理“{title}”类工程任务且条件齐全时调用。",
        "- 语言信号: 标题关键词、专业/工序词与交付物词共现。",
        "- 与相邻能力的区分: 仅处理本卡契约内的交付物，不替代相邻专业卡。",
        "",
        "---",
        "",
        "## E — 可执行步骤 (Execution)",
        "",
        "**必需输入**: 项目条件、适用范围、参数与单位；缺失先询问，不猜值。",
        "**交付物与完成标准**: 结论、步骤、检查项与待核清单四者齐全。",
        "",
        "1. 核对适用与禁用条件；命中禁用即停（判停）。",
        "2. 按步骤执行并逐项记录输入、分支与输出，完成标准为交付物齐全。",
        "3. 复核数值、单位与定位，无法核验列待核。",
        "",
        "---",
        "",
        "## B — 边界 (Boundary)",
        "",
        "- 命中禁用条件、依据不足或参数缺失时停用本卡。",
        "- 不搬用旧规范数值、旧项目特例与无出处参数。",
        "- 与相邻能力冲突时保留双方适用范围，项目要求优先。",
        "",
    ]
    return "\n".join(lines)


def build_bundle(verified_rows: list[dict], candidates_by_id: dict[str, dict], *, bundle_id: str = "bundle.cj-books", title: str = "仓颉工程书籍蒸馏（B组）") -> dict:
    if not re.match(r"^bundle\.[a-z0-9-]+$", bundle_id):
        raise CjBooksError("bundle_id_invalid", f"bundle_id 不合法: {bundle_id}")
    capabilities: list[dict] = []
    used: set[str] = set()
    for row in verified_rows:
        if row.get("decision") != "verified":
            continue
        cand = candidates_by_id.get(str(row.get("id") or ""))
        if cand is None:
            raise CjBooksError("candidate_missing", f"verified 候选缺失: {row.get('id')}")
        base_slug = _slug(str(cand.get("title") or cand.get("id") or "cap"), "capability")
        slug = base_slug
        n = 2
        while slug in used:
            slug = f"{base_slug}-{n}"
            n += 1
        used.add(slug)
        promo = promotion_gate(row)
        title_text = str(cand.get("title") or cand.get("term") or slug)[:80]
        capabilities.append({
            "capability_id": f"cap.cj-books.{slug}",
            "revision": 1,
            "status": "active",
            "slug": slug,
            "title": title_text,
            "importance": "medium",
            "importance_rationale": "任务映射: B组书籍候选经三重验证，见 verified 记录与任务清单",
            "one_liner": str(cand.get("summary") or title_text)[:120],
            "intents": [title_text],
            "keywords": [title_text, "工程书籍", "仓颉"],
            "also_read": [],
            "card": f"cards/{slug}.md",
            "frontmatter": {
                "description": f"何时调用:{title_text}类任务且条件齐全时;何时不用:条件缺失、命中禁用或需人工签认时。trigger:{title_text}",
                "tags": ["engineering-book", "cangjie"],
            },
            "source_evidence": [{
                "source_id": str(cand.get("source_id") or ""),
                "version_id": "",
                "location": f"p{cand.get('page_no')} {cand.get('block_id')}",
            }],
            "promotion": promo,
            "resources": [],
        })
    return {
        "schema_version": 1,
        "bundle_id": bundle_id,
        "book": {"title": title, "source_pack": "cj-books", "baseline_tag": "s74"},
        "entry": {
            "name": "cj-books-entry",
            "description": "B组工程书籍仓颉能力入口:按工程任务路由到最小能力卡,条件不足时降级待核,不冒充已执行。",
            "core_principles": ["条件齐全才执行", "来源可定位才采信", "缺参数列待核不猜值", "冲突保留双方范围"],
            "out_of_scope": ["无库降级说明", "工程人工签认", "OCR与二次识别"],
            "stop_conditions": ["命中禁用条件", "关键参数缺失", "来源无法定位"],
        },
        "router_entry": {
            "name": "cj-books-router",
            "description": "B组工程书籍来源路由入口:把工程任务意图分发到对应能力卡,未命中时返回待核与缺口,不强行套卡。",
        },
        "promotion_budget": 8,
        "capabilities": capabilities,
    }


__all__ = ["build_bundle", "render_card"]
