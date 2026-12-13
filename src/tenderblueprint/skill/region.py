"""S48 地域切换比较（合成档案）：标准标签、材料候选、评分与受影响页。

仅比较调用方提供的档案字段，不编造标准号/数值；档案应自带
``verification`` 状态，未核实的标准标签保留 ``pending_verification``
并进入必须确认项。地区现行标准的选择与核查归 S44，本模块只做差异与
失效范围计算。
"""
from __future__ import annotations

from .state import invalidate_affected


def _set_diff(old: list, new: list) -> dict:
    old_set = {str(x) for x in (old or [])}
    new_set = {str(x) for x in (new or [])}
    return {"added": sorted(new_set - old_set), "removed": sorted(old_set - new_set)}


def compare_region_profiles(old: dict, new: dict, page_index: dict | None = None) -> dict:
    page_index = page_index or {}
    standards = _set_diff(old.get("standards") or [], new.get("standards") or [])
    local_rules = _set_diff(old.get("local_rules") or [], new.get("local_rules") or [])
    materials = _set_diff(old.get("material_candidates") or [], new.get("material_candidates") or [])
    forbidden = _set_diff(old.get("forbidden_materials") or [], new.get("forbidden_materials") or [])
    old_scoring = {str(k): v for k, v in (old.get("scoring") or {}).items()}
    new_scoring = {str(k): v for k, v in (new.get("scoring") or {}).items()}
    scoring_changed = {
        cid: {"old": old_scoring.get(cid), "new": new_scoring.get(cid)}
        for cid in sorted(set(old_scoring) | set(new_scoring))
        if old_scoring.get(cid) != new_scoring.get(cid)
    }
    location_changed = old.get("location") != new.get("location")
    building_changed = old.get("building_type") != new.get("building_type")
    page_limit_changed = old.get("page_limit") != new.get("page_limit")

    categories: list[str] = []
    if standards["added"] or standards["removed"] or local_rules["added"] or local_rules["removed"] or location_changed or building_changed:
        categories.append("standards")
    if materials["added"] or materials["removed"] or forbidden["added"] or forbidden["removed"]:
        categories.append("material_policy")
    if scoring_changed:
        categories.append("scoring")
    if page_limit_changed:
        categories.append("page_limit")

    affected_pages: set[int] = set()
    topics_for_pages: set[str] = set()
    if "material_policy" in categories:
        topics_for_pages.update(materials["added"] + materials["removed"] + forbidden["added"] + forbidden["removed"])
    if "scoring" in categories:
        topics_for_pages.update(scoring_changed.keys())
    if "standards" in categories:
        topics_for_pages.update(standards["added"] + standards["removed"])
    for key in topics_for_pages:
        for page in page_index.get(key) or []:
            if isinstance(page, int):
                affected_pages.add(page)
    if "page_limit" in categories:
        for pages in page_index.values():
            affected_pages.update(p for p in (pages or []) if isinstance(p, int))

    must_confirm: list[str] = []
    if new.get("verification") == "pending_verification" or old.get("verification") == "pending_verification":
        must_confirm.append("合成档案标准标签为待核实状态，不得写入正文作为现行条文依据")
    if location_changed:
        must_confirm.append(f"项目所在地由{old.get('location')}切换为{new.get('location')}，适用标准集须按S44重新核查")

    return {
        "from_location": old.get("location"),
        "to_location": new.get("location"),
        "from_building_type": old.get("building_type"),
        "to_building_type": new.get("building_type"),
        "building_type_changed": building_changed,
        "standards": standards,
        "local_rules": local_rules,
        "material_candidates": materials,
        "forbidden_materials": forbidden,
        "scoring_changed": scoring_changed,
        "page_limit": {"old": old.get("page_limit"), "new": new.get("page_limit"), "changed": page_limit_changed},
        "changed_categories": categories,
        "affected_pages": sorted(affected_pages),
        "synthetic": bool(old.get("synthetic") or new.get("synthetic")),
        "must_confirm": must_confirm,
    }


def region_switch_invalidation(state: dict, comparison: dict, reason: str = "region_switch") -> dict:
    """按比较结果使受影响步骤及下游失效（state 为 S48 分步状态）。"""
    return invalidate_affected(state, list(comparison.get("changed_categories") or []), reason=reason)
