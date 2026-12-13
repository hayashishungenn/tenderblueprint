"""S53 书籍方法卡试点：四专业各一张内部草稿卡 + 42 类差异 + 撤销失效。

职责边界（任务书 S53、S30 卡片契约）：
- 按房建、改造、机电、防水各选一个有证据的工序制卡；只消费调用方
  传入的已定位页块（原生文本或已识别页），不读真实书籍、不写私有
  路径、不联网、不调用任何模型（本模块无模型客户端参数）；
- 16 页留验页（``split=holdout`` / ``holdout`` 标记 / 调用方显式
  留验页清册）硬拒绝，禁止用于制卡；
- 显式闸门：证据未全部复核（``review.status=reviewed`` 且复核人、
  时间齐全）时卡片停在 ``candidate`` + ``internal_draft`` 内部草稿
  态；复核齐全也只到 ``verified_candidate``，最多经
  ``promote_to_pending`` 显式送审，禁止自动晋级 ``reusable``；
- ``formal_write`` 无条件拒绝：试点模块没有写入正式库的权限，
  任何卡片（包括已复核合成卡）都不得经本模块落入正式库；
- 历史 42 类候选与试点卡按 ``catalog_coverage.UNIT_DEFS`` 逐单元
  比对，报告新增/修订/暂缓与重叠，不生成空模块凑数；
- 撤销来源后正文与图表派生视图同步失效：``mark_sources_revoked``
  标记并退役，``build_derived_views`` 对已撤销卡返回空正文/空图表，
  旧视图快照经 ``views_stale`` 可检出失效。本轮已人工复核真实页
  为 0，真实卡只能到内部草稿；仓内只放本模块与合成测试。
"""

from __future__ import annotations

import copy
import re

from .book_cards import (
    BookCardError,
    generate_candidate_from_blocks,
    normalize_book_block,
    parse_block_ref,
    reusable_blockers,
    revoke_source,
    transition_card,
)
from .book_contracts import CARD_REQUIRED_FIELDS, CARD_STATUSES, page_id
from .catalog_coverage import UNIT_DEFS, build_catalog_coverage, module_matches_unit

# S53 四专业（固定四选一门禁；与卡片 discipline 字段对齐）。
PILOT_DISCIPLINES: tuple[str, ...] = ("房建", "改造", "机电", "防水")

# 可制卡的页面处置：已核原生文本或已识别页；其余状态只降级为内部
# 草稿待核（空白/失败页无可用文本，直接拒绝）。
ELIGIBLE_PAGE_STATUSES: tuple[str, ...] = ("native_ok", "ocr_ok")
UNUSABLE_PAGE_STATUSES: tuple[str, ...] = ("blank", "failed")

# 试点卡 17 个必填记录字段（任务书 S53 每张记录清单的显式化）：
# 来源摘要、物理页、图表定位、工序、检查、异常、图名、适用条件与
# 待核项须逐项在场；其余为卡片身份、正文/图表、证据、复核与状态闸门。
PILOT_REQUIRED_FIELDS: tuple[str, ...] = (
    "capability_id",
    "version",
    "discipline",
    "process",
    "source_summary",
    "physical_pages",
    "figure_locator",
    "figure_name",
    "checks",
    "failures",
    "applicability",
    "pending_items",
    "evidence",
    "body_blocks",
    "visual_intent",
    "review",
    "status",
)

_HOLDOUT_FLAGS = {"holdout", "留验", "留验页", "is_holdout"}
_ABS_PATH_RE = re.compile(
    r"[A-Za-z]:[\\/]|\\\\[^\s\"']+|/(?:Users|home|private|var/folders)/|file://",
    re.IGNORECASE,
)


class PilotError(BookCardError):
    """试点错误，``code`` 为稳定机器码（沿用 BookCardError 形状）。"""


def _contains_abs_path(text: str) -> bool:
    return bool(_ABS_PATH_RE.search(str(text or "")))


def _page_id_of_block(block_id: str) -> str:
    try:
        source_id, page_no, _ordinal = parse_block_ref(str(block_id or ""))
    except BookCardError:
        return ""
    return page_id(source_id, page_no)


def is_holdout_block(block: dict, holdout_page_ids=()) -> bool:
    """页块是否为留验页：显式清册、split/holdout 字段或标记任一命中。"""
    if not isinstance(block, dict):
        return False
    pid = _page_id_of_block(str(block.get("block_id") or ""))
    if pid and pid in {str(x) for x in (holdout_page_ids or ())}:
        return True
    if str(block.get("split") or "") == "holdout":
        return True
    if block.get("holdout") is True or block.get("is_holdout") is True:
        return True
    flags = {str(f) for f in (block.get("flags") or [])}
    if flags & _HOLDOUT_FLAGS:
        return True
    return str(block.get("page_status") or block.get("status") or "") in {
        "holdout",
        "留验",
        "留验页",
    }


def assert_no_holdout(blocks: list[dict], holdout_page_ids=()) -> None:
    """留验页硬拒绝：命中即抛错，绝不降级为草稿放行。"""
    for block in blocks or []:
        if is_holdout_block(block, holdout_page_ids):
            pid = _page_id_of_block(str(block.get("block_id") or "")) or "unknown-page"
            raise PilotError(
                "pilot_holdout_page_forbidden",
                f"留验页禁止用于制卡: {pid}（16 页留验集只供独立评测）",
                {"page_id": pid},
            )


def evidence_is_verified(evidence: dict) -> bool:
    """单条证据已复核：status=reviewed 且复核人、复核时间显式齐全。"""
    review = (evidence or {}).get("review") or {}
    return (
        review.get("status") == "reviewed"
        and bool(str(review.get("reviewer") or "").strip())
        and bool(str(review.get("reviewed_at") or "").strip())
    )


def card_evidence_verified(card: dict) -> bool:
    """卡片全部证据均已复核（无证据不算已核）。"""
    evidence = list((card or {}).get("evidence") or [])
    return bool(evidence) and all(evidence_is_verified(ev) for ev in evidence)


def _inject_block_reviews(card: dict, blocks: list[dict]) -> None:
    """把页块上显式登记的复核信息注入对应证据（不伪造，缺则不动）。"""
    reviews = {
        str(b.get("block_id") or ""): b.get("review")
        for b in blocks or []
        if isinstance(b, dict) and isinstance(b.get("review"), dict)
    }
    for ev in card.get("evidence") or []:
        review = reviews.get(str(ev.get("block_id") or ""))
        if review:
            ev.setdefault("review", {}).update(copy.deepcopy(review))


def _figure_info(normalized_blocks: list[dict]) -> tuple[str, str]:
    """图表定位与图名：优先图注/图版块，其次带图号引用块；无图回第一页待核。"""
    candidates = [
        b
        for b in normalized_blocks
        if b.get("kind") in ("caption", "image") or b.get("figure_ref")
    ]
    if candidates:
        chosen = next(
            (b for b in candidates if b.get("kind") in ("caption", "image")),
            candidates[0],
        )
        name = str(chosen.get("figure_ref") or "").strip()
        text = " ".join(str(chosen.get("text") or "").split())
        if text and name not in text:
            name = f"{name} {text}" if name else text
        elif text:
            name = text
        name = name[:80].strip() or "（图名待原页核对）"
        return str(chosen.get("block_id") or ""), name
    first = normalized_blocks[0] if normalized_blocks else {}
    locator = _page_id_of_block(str(first.get("block_id") or "")) or "（无定位，待补）"
    return locator, "（无图，图名待原页核对）"


def _source_summary(normalized_blocks: list[dict], evidence: list[dict]) -> str:
    """脱敏来源摘要：只含匿名来源 ID、版次、物理页与块数，不含原文与路径。"""
    sources = sorted({str(ev.get("source_id") or "") for ev in evidence if ev.get("source_id")})
    editions = sorted({str(ev.get("edition") or "") for ev in evidence if ev.get("edition")})
    pages = sorted({int(ev["page_no"]) for ev in evidence if isinstance(ev.get("page_no"), int)})
    statuses = sorted(
        {str(b.get("source_status") or "") for b in normalized_blocks if b.get("source_status")}
    )
    return (
        f"来源 {','.join(sources) or '未登记'}；版次 {','.join(editions) or '未登记'}；"
        f"物理页 {','.join(str(p) for p in pages) or '未知'}；"
        f"页块 {len(normalized_blocks)} 块；页面状态 {','.join(statuses) or '未登记'}；"
        f"证据 {len(evidence)} 条"
    )


def validate_pilot_card(card: dict) -> list[str]:
    """试点 17 字段与闸门校验（结构层）；晋级阻断另见 reusable_blockers。"""
    errors: list[str] = []
    if not isinstance(card, dict):
        return ["试点卡须为字典"]
    for field in PILOT_REQUIRED_FIELDS:
        if field not in card:
            errors.append(f"试点卡缺少必填字段: {field}")
    if errors:
        return errors
    if card.get("discipline") not in PILOT_DISCIPLINES:
        errors.append(f"试点专业不合法（须为 {list(PILOT_DISCIPLINES)}）: {card.get('discipline')!r}")
    if card.get("status") not in CARD_STATUSES:
        errors.append(f"试点卡状态不合法: {card.get('status')!r}")
    elif card.get("status") == "reusable":
        errors.append("试点卡禁止自动晋级 reusable，须停在 candidate/pending 经显式闸门")
    for field in ("capability_id", "version", "process", "source_summary",
                  "figure_locator", "figure_name", "visual_intent"):
        if not str(card.get(field) or "").strip():
            errors.append(f"试点卡字段为空: {field}")
    pages = card.get("physical_pages")
    if (
        not isinstance(pages, list)
        or not pages
        or any(isinstance(p, bool) or not isinstance(p, int) or p < 1 for p in pages)
    ):
        errors.append("试点卡 physical_pages 须为非空物理页清单（从 1 起）")
    for field in ("checks", "failures", "evidence", "body_blocks"):
        if not isinstance(card.get(field), list) or not card.get(field):
            errors.append(f"试点卡字段须为非空列表: {field}")
    applicability = card.get("applicability")
    if not isinstance(applicability, dict) or not applicability.get("requires") or not applicability.get("excludes"):
        errors.append("试点卡 applicability 须含 requires/excludes 适用条件")
    if not isinstance(card.get("pending_items"), list):
        errors.append("试点卡 pending_items 须为列表（待核项）")
    elif card.get("draft_tier") == "internal_draft" and not card.get("pending_items"):
        errors.append("内部草稿必须列出待核项（pending_items 非空）")
    review = card.get("review")
    if not isinstance(review, dict) or "status" not in review:
        errors.append("试点卡 review 须含 status 复核状态")
    if card.get("formal_write_allowed") is not False:
        errors.append("试点卡 formal_write_allowed 必须为 False（禁止写入正式库）")
    for field in ("source_summary", "figure_name"):
        if _contains_abs_path(str(card.get(field) or "")):
            errors.append(f"试点卡字段含私有路径形文本，拒绝出卡: {field}")
    return errors


def build_pilot_card(
    *,
    capability_id: str,
    discipline: str,
    blocks: list[dict],
    card_fields: dict | None = None,
    source_meta: dict | None = None,
    holdout_page_ids=(),
    permission: str = "private_reference_only",
) -> dict:
    """由页块生成一张四专业试点卡（确定性生成，不调用模型）。

    留验页直接拒绝；空白/失败或无可用文本拒绝（缺证据）；证据未全部
    复核时停在 candidate 内部草稿。生成结果恒带 17 字段与待核清单，
    且 ``formal_write_allowed=False``。
    """
    if discipline not in PILOT_DISCIPLINES:
        raise PilotError(
            "pilot_discipline_invalid",
            f"试点专业须为 {list(PILOT_DISCIPLINES)}: {discipline!r}",
            {"discipline": str(discipline)},
        )
    if not blocks:
        raise PilotError("card_evidence_missing", "无页块证据，拒绝生成试点卡", {})
    assert_no_holdout(blocks, holdout_page_ids)
    normalized = [normalize_book_block(b, source_meta=source_meta) for b in blocks]
    usable = [
        b
        for b in normalized
        if str(b.get("text") or "").strip() and b.get("source_status") not in UNUSABLE_PAGE_STATUSES
    ]
    if not usable:
        raise PilotError(
            "card_evidence_missing",
            "页块无可用文本（空白/失败页不得制卡），拒绝生成试点卡",
            {"block_count": len(normalized)},
        )
    fields = copy.deepcopy(card_fields or {})
    topic = str(fields.get("process") or "")
    card = generate_candidate_from_blocks(
        capability_id=capability_id,
        topic=topic,
        blocks=blocks,
        source_meta=source_meta,
        permission=permission,
        card_fields=fields,
    )
    _inject_block_reviews(card, blocks)
    if not card.get("evidence"):
        raise PilotError("card_evidence_missing", "生成卡无可定位证据，拒绝出卡", {})
    verified = card_evidence_verified(card)
    tier = "verified_candidate" if verified else "internal_draft"
    figure_locator, figure_name = _figure_info(normalized)
    pending: list[str] = []
    if not verified:
        pending.append(
            "证据未全部复核（review.status≠reviewed 或缺复核人/时间），仅内部草稿，"
            "禁止晋级与写入正式库"
        )
    for blocker in reusable_blockers(card):
        if blocker not in pending:
            pending.append(blocker)
    for extra in fields.get("pending_items") or []:
        text = str(extra)
        if text and text not in pending:
            pending.append(text)
    physical_pages = sorted(
        {int(ev["page_no"]) for ev in card["evidence"] if isinstance(ev.get("page_no"), int)}
    )
    card.update(
        {
            "source_summary": _source_summary(normalized, card["evidence"]),
            "physical_pages": physical_pages,
            "figure_locator": figure_locator,
            "figure_name": figure_name,
            "applicability": {
                "requires": list(card.get("requires") or []),
                "excludes": list(card.get("excludes") or []),
                "missing_questions": list(card.get("missing_questions") or []),
            },
            "pending_items": pending,
            "evidence_verified": verified,
            "draft_tier": tier,
            "formal_write_allowed": False,
        }
    )
    errors = validate_pilot_card(card)
    if errors:
        raise PilotError(
            "pilot_card_invalid",
            f"试点卡校验未通过: {'; '.join(errors)}",
            {"errors": errors, "capability_id": capability_id},
        )
    return card


def build_four_discipline_drafts(specs: dict[str, dict]) -> dict[str, dict]:
    """四专业各一张：specs 须恰含房建/改造/机电/防水四专业（不多不少）。"""
    keys = set(specs or {})
    if keys != set(PILOT_DISCIPLINES):
        raise PilotError(
            "pilot_discipline_missing",
            f"试点须四专业各一张（房建、改造、机电、防水），实得: {sorted(keys)}",
            {"missing": sorted(set(PILOT_DISCIPLINES) - keys), "extra": sorted(keys - set(PILOT_DISCIPLINES))},
        )
    cards: dict[str, dict] = {}
    seen_ids: set[str] = set()
    for discipline in PILOT_DISCIPLINES:
        spec = specs[discipline] or {}
        capability_id = str(spec.get("capability_id") or "")
        if capability_id in seen_ids:
            raise PilotError(
                "pilot_card_invalid",
                f"试点 capability_id 重复: {capability_id}",
                {"capability_id": capability_id},
            )
        seen_ids.add(capability_id)
        cards[discipline] = build_pilot_card(
            capability_id=capability_id,
            discipline=discipline,
            blocks=list(spec.get("blocks") or []),
            card_fields=spec.get("card_fields"),
            source_meta=spec.get("source_meta"),
            holdout_page_ids=spec.get("holdout_page_ids") or (),
            permission=str(spec.get("permission") or "private_reference_only"),
        )
    return cards


def promote_to_pending(card: dict, *, reason: str = "") -> dict:
    """显式送审：仅证据全部复核的卡可由 candidate 送 pending（不自动晋级）。"""
    if not card_evidence_verified(card):
        raise PilotError(
            "pilot_evidence_unverified",
            f"卡片 {card.get('capability_id')} 证据未全部复核，禁止送审晋级（仅内部草稿）",
            {"capability_id": str(card.get("capability_id") or "")},
        )
    return transition_card(card, "pending", reason=reason or "试点送审（证据已复核）")


def formal_write(card: dict, destination=None) -> dict:
    """正式写入闸门：无条件拒绝且不落盘（试点无正式库写入权限）。

    无论证据是否复核都报错；``destination`` 仅作登记、绝不写入。
    正式晋级须走 book_cards 的 transition_card + reusable_blockers
    上游流程，不由试点模块代劳。
    """
    verified = card_evidence_verified(card)
    raise PilotError(
        "pilot_formal_write_forbidden",
        "试点卡禁止写入正式库（formal_write 无条件拒绝，不落盘）",
        {
            "capability_id": str((card or {}).get("capability_id") or ""),
            "evidence_verified": verified,
            "draft_tier": str((card or {}).get("draft_tier") or ""),
            "formal_write_allowed": False,
        },
    )


def mark_sources_revoked(cards: list[dict], source_ids, *, reason: str = "") -> dict:
    """撤销标记：逐来源退役引用卡片并登记 revoked_sources（不改入参）。"""
    updated = copy.deepcopy(list(cards or []))
    reports: list[dict] = []
    for source_id in sorted({str(s) for s in (source_ids or []) if str(s).strip()}):
        result = revoke_source(updated, source_id, reason=reason or "来源撤销")
        updated = result["cards"]
        reports.append(result["report"])
    return {
        "cards": updated,
        "reports": reports,
        "revoked_sources": sorted({str(s) for s in (source_ids or []) if str(s).strip()}),
        "affected_capabilities": sorted(
            {cid for report in reports for cid in (report.get("affected_capabilities") or [])}
        ),
    }


def is_card_valid(card: dict, revoked_sources=None) -> bool:
    """卡片是否仍可引用：非 retired 且证据来源与撤销清单无交集。"""
    if not isinstance(card, dict) or card.get("status") == "retired":
        return False
    revoked = set(revoked_sources or ()) | {str(s) for s in (card.get("revoked_sources") or [])}
    if not revoked:
        return True
    evidence_sources = {str(ev.get("source_id") or "") for ev in (card.get("evidence") or [])}
    return not (revoked & evidence_sources)


def build_derived_views(card: dict) -> dict:
    """派生视图（正文 + 图表）：撤销/退役后同步失效，返回空正文与空图表。"""
    revoked = sorted({str(s) for s in (card.get("revoked_sources") or [])})
    valid = is_card_valid(card)
    if not valid:
        return {
            "capability_id": str(card.get("capability_id") or ""),
            "card_status": str(card.get("status") or ""),
            "revoked_sources": revoked,
            "valid": False,
            "invalidated": True,
            "reason": "来源已撤销或卡片已退役，正文与图表同步失效，禁止继续引用",
            "body": [],
            "figures": [],
        }
    figures = [
        {
            "figure_name": str(card.get("figure_name") or ""),
            "figure_locator": str(card.get("figure_locator") or ""),
            "visual_intent": str(card.get("visual_intent") or ""),
            "block_ids": [str(ev.get("block_id") or "") for ev in (card.get("evidence") or []) if ev.get("figure_ref")],
        }
    ]
    return {
        "capability_id": str(card.get("capability_id") or ""),
        "card_status": str(card.get("status") or ""),
        "revoked_sources": revoked,
        "valid": True,
        "invalidated": False,
        "reason": "",
        "body": copy.deepcopy(list(card.get("body_blocks") or [])),
        "figures": figures,
    }


def views_stale(view: dict, card: dict) -> bool:
    """旧派生视图是否已失效：快照状态/撤销清单变化或现卡已无效即为陈旧。"""
    if not isinstance(view, dict):
        return True
    if str(view.get("card_status") or "") != str(card.get("status") or ""):
        return True
    if {str(s) for s in (view.get("revoked_sources") or [])} != {
        str(s) for s in (card.get("revoked_sources") or [])
    }:
        return True
    return bool(view.get("valid")) and not is_card_valid(card)


def _topics_of(item: dict) -> list[str]:
    if not isinstance(item, dict):
        return []
    topics = [str(t) for t in (item.get("topics") or []) if str(t).strip()]
    if topics:
        return topics
    return [str(item.get(k) or "") for k in ("discipline", "division", "process") if str(item.get(k) or "").strip()]


def _item_id(item: dict) -> str:
    return str((item or {}).get("capability_id") or (item or {}).get("module_id") or "")


def build_42_class_report(
    pilot_cards,
    history=None,
    *,
    coverage: dict | None = None,
) -> dict:
    """42 类差异报告：逐单元新增/修订/暂缓 + 重叠（只读既有统计）。"""
    pilots = [c for c in (pilot_cards.values() if isinstance(pilot_cards, dict) else pilot_cards or []) if isinstance(c, dict)]
    histories = [h for h in (history or []) if isinstance(h, dict)]
    if coverage is None:
        coverage = build_catalog_coverage([], None)
    coverage_status = {
        str(u.get("unit_id") or ""): str(u.get("status") or "")
        for u in (coverage.get("units") or [])
        if isinstance(u, dict)
    }

    def matched_units(item: dict) -> list[str]:
        probe = {"topics": _topics_of(item)}
        return [
            f"{category}/{unit_name}"
            for category, unit_name, groups in UNIT_DEFS
            if module_matches_unit(probe, groups)
        ]

    pilot_units: dict[str, list[str]] = {_item_id(c): matched_units(c) for c in pilots}
    history_units: dict[str, list[str]] = {_item_id(h): matched_units(h) for h in histories}
    # 多单元重叠：同一卡命中 ≥2 单元，或同一单元被多张试点/历史卡命中。
    multi_match: dict[str, list[str]] = {}
    for cid, units in {**pilot_units, **history_units}.items():
        if cid and len(units) > 1:
            multi_match[cid] = units
    unit_pilot_hits: dict[str, list[str]] = {}
    for cid, units in pilot_units.items():
        for unit_id in units:
            unit_pilot_hits.setdefault(unit_id, []).append(cid)

    rows: list[dict] = []
    for category, unit_name, groups in UNIT_DEFS:
        unit_id = f"{category}/{unit_name}"
        probe_groups = groups
        pilot_ids = sorted(
            _item_id(c)
            for c in pilots
            if _item_id(c) and module_matches_unit({"topics": _topics_of(c)}, probe_groups)
        )
        history_ids = sorted(
            _item_id(h)
            for h in histories
            if _item_id(h) and module_matches_unit({"topics": _topics_of(h)}, probe_groups)
        )
        if pilot_ids and history_ids:
            action = "修订"
            reason = "试点卡与历史候选同属本单元，修订合并核查（不自动晋级）"
        elif pilot_ids:
            action = "新增"
            reason = "试点新增覆盖本单元（内部草稿/候选，待复核）"
        else:
            action = "暂缓"
            reason = "试点未覆盖本单元，空缺暂缓，待补齐所需资料后另行制卡"
        overlap_with = sorted(
            {
                other
                for cid in pilot_ids + history_ids
                for other in multi_match.get(cid, [])
                if other != unit_id
            }
            | ({unit_id} if len(unit_pilot_hits.get(unit_id, [])) > 1 else set())
        )
        if len(unit_pilot_hits.get(unit_id, [])) > 1:
            overlap_with = sorted(set(overlap_with) - {unit_id})
        rows.append(
            {
                "category": category,
                "unit": unit_name,
                "unit_id": unit_id,
                "action": action,
                "pilot_capability_ids": pilot_ids,
                "history_ids": history_ids,
                "coverage_status": coverage_status.get(unit_id, ""),
                "overlap": bool(overlap_with) or len(unit_pilot_hits.get(unit_id, [])) > 1,
                "overlap_with": overlap_with,
                "reason": reason,
            }
        )
    summary = {
        "planned": len(rows),
        "added": sum(1 for r in rows if r["action"] == "新增"),
        "revised": sum(1 for r in rows if r["action"] == "修订"),
        "deferred": sum(1 for r in rows if r["action"] == "暂缓"),
        "overlap_units": sorted(r["unit_id"] for r in rows if r["overlap"]),
        "multi_match_capabilities": sorted(multi_match),
    }
    return {
        "format": "tenderblueprint-pilot-42-class-diff",
        "format_version": "1.0",
        "summary": summary,
        "units": rows,
        "note": (
            "按 catalog_coverage 固定 42 单元逐项比对试点卡与历史候选："
            "同单元为修订、试点独有为新增、无试点为暂缓；重叠单元单独标记，"
            "不自动晋级、不生成空模块。"
        ),
    }


def summarize_pilot_cards(cards) -> dict:
    """脱敏汇总：计数与结论，不含正文、原文与私有路径。"""
    items = list(cards.values()) if isinstance(cards, dict) else list(cards or [])
    by_discipline: dict[str, int] = {}
    by_tier: dict[str, int] = {}
    for card in items:
        by_discipline[str(card.get("discipline") or "")] = by_discipline.get(str(card.get("discipline") or ""), 0) + 1
        tier = str(card.get("draft_tier") or ("verified_candidate" if card_evidence_verified(card) else "internal_draft"))
        by_tier[tier] = by_tier.get(tier, 0) + 1
    return {
        "card_count": len(items),
        "by_discipline": by_discipline,
        "by_tier": by_tier,
        "verified_count": sum(1 for c in items if card_evidence_verified(c)),
        "internal_draft_count": sum(1 for c in items if not card_evidence_verified(c)),
        "formal_write_allowed": False,
        "required_fields_per_card": len(PILOT_REQUIRED_FIELDS),
        "book_required_fields": len(CARD_REQUIRED_FIELDS),
    }


__all__ = [
    "ELIGIBLE_PAGE_STATUSES",
    "PILOT_DISCIPLINES",
    "PILOT_REQUIRED_FIELDS",
    "UNUSABLE_PAGE_STATUSES",
    "PilotError",
    "assert_no_holdout",
    "build_42_class_report",
    "build_derived_views",
    "build_four_discipline_drafts",
    "build_pilot_card",
    "card_evidence_verified",
    "evidence_is_verified",
    "formal_write",
    "is_card_valid",
    "is_holdout_block",
    "mark_sources_revoked",
    "promote_to_pending",
    "summarize_pilot_cards",
    "validate_pilot_card",
    "views_stale",
]
