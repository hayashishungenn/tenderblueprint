"""S73–S79 整合匹配（main 独占）：42 类对账、能力落点、冲突表。

确定性的部分：把一路或两路 Bundle 的 active 能力与原 42 类
（``distill.catalog_coverage.UNIT_DEFS``）做主题匹配，输出
逐类「施工来源、书籍依据、共同支持、缺口」。不写正文、
不猜合并关系：同义能力的合并由 main 结合交接包审计文件做
人工裁决（保留多来源与稳定 capability_id），本模块只给出
候选分组与冲突标记。

语义边界：关键词命中只作候选，不作通过结论。缺主题匹配的
类别列入缺口并标记待核；禁止用模板把缺失写成已覆盖。
本模块不读取私有正文，只消费已校验的 Bundle 元数据
（title、intents、keywords、one_liner）与交接报告计数。
"""

from __future__ import annotations

import re
from pathlib import Path

from .catalog_coverage import UNIT_DEFS
from .cangjie_common import validate_handoff

_TOPIC_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    unit: groups for (_cat, unit, groups) in UNIT_DEFS
}
_CATEGORY_OF: dict[str, str] = {unit: cat for (cat, unit, _g) in UNIT_DEFS}

# 首批四任务到 42 类单元的固定映射（确定性口径）。
FIRST_BATCH_TASKS: dict[str, str] = {
    "roofing-waterproofing": "屋面防水",
    "scaffold": "安全文明",
    "hvac-commissioning": "暖通",
    "schedule-resources": "资源计划",
}


def first_batch_status(capabilities: list[dict]) -> dict:
    """首批四任务是否有 active 能力命中对应 42 类单元。"""
    matched_units = _matched_units(capabilities)
    result: dict = {}
    for task_id, unit in FIRST_BATCH_TASKS.items():
        result[task_id] = {
            "unit": unit,
            "category": _CATEGORY_OF.get(unit),
            "capability_ids": sorted(matched_units.get(unit, [])),
            "status": "supported" if matched_units.get(unit) else "missing",
        }
    return result


def _capability_topics(capability: dict) -> list[str]:
    topics: list[str] = []
    for field in ("title", "one_liner"):
        value = capability.get(field)
        if value:
            topics.append(str(value))
    for field in ("intents", "keywords"):
        for value in capability.get(field) or []:
            topics.append(str(value))
    description = str((capability.get("frontmatter") or {}).get("description") or "")
    if description:
        topics.append(description)
    return topics


def _topic_hit(alias: str, topics: list[str]) -> bool:
    return any(alias == t or alias in t or t in alias for t in topics if t)


def capability_units(capability: dict) -> list[str]:
    """单能力命中的 42 类单元（主题全组命中才算）。"""
    topics = _capability_topics(capability)
    units: list[str] = []
    for unit, groups in _TOPIC_GROUPS.items():
        if all(any(_topic_hit(alias, topics) for alias in group) for group in groups):
            units.append(unit)
    return units


def _matched_units(capabilities: list[dict]) -> dict[str, list[str]]:
    matched: dict[str, list[str]] = {}
    for capability in capabilities:
        if not isinstance(capability, dict):
            continue
        if capability.get("status") not in (None, "active"):
            continue
        cap_id = str(capability.get("capability_id") or "")
        for unit in capability_units(capability):
            matched.setdefault(unit, []).append(cap_id)
    return matched


def coverage_reconciliation(
    history_caps: list[dict],
    book_caps: list[dict],
) -> dict:
    """42 类逐类对账：施工来源、书籍依据、共同支持、缺口。"""
    history_matched = _matched_units(history_caps)
    book_matched = _matched_units(book_caps)
    rows: list[dict] = []
    for category, unit, _groups in UNIT_DEFS:
        hist = sorted(set(history_matched.get(unit, [])))
        books = sorted(set(book_matched.get(unit, [])))
        if hist and books:
            status = "joint_support"
        elif hist:
            status = "history_only"
        elif books:
            status = "book_only"
        else:
            status = "gap"
        rows.append(
            {
                "category": category,
                "unit": unit,
                "status": status,
                "history_capabilities": hist,
                "book_capabilities": books,
                "common_support": sorted(set(hist) & set(books)),
                "gap_reason": (
                    "施工与书籍两路均无 active 能力命中该单元；"
                    "关键词模板不得伪造覆盖，需回两路审计文件补读或列缺口"
                    if status == "gap"
                    else ""
                ),
            }
        )
    summary = {
        "unit_count": len(rows),
        "joint_support": sum(1 for r in rows if r["status"] == "joint_support"),
        "history_only": sum(1 for r in rows if r["status"] == "history_only"),
        "book_only": sum(1 for r in rows if r["status"] == "book_only"),
        "gap": sum(1 for r in rows if r["status"] == "gap"),
    }
    return {"units": rows, "summary": summary}


def semantic_groups(capabilities: list[dict]) -> list[dict]:
    """同义候选分组：关键词集合高重叠的能力列为合并候选（不定案）。"""
    active = [
        c
        for c in capabilities
        if isinstance(c, dict) and c.get("status") in (None, "active")
    ]
    groups: list[dict] = []
    used: set[int] = set()
    for i, left in enumerate(active):
        if i in used:
            continue
        left_kw = {
            str(k).lower()
            for k in list(left.get("keywords") or []) + list(left.get("intents") or [])
        }
        members = [left]
        for j in range(i + 1, len(active)):
            if j in used:
                continue
            right = active[j]
            right_kw = {
                str(k).lower()
                for k in list(right.get("keywords") or []) + list(right.get("intents") or [])
            }
            if not left_kw or not right_kw:
                continue
            overlap = len(left_kw & right_kw) / max(1, len(left_kw | right_kw))
            if overlap >= 0.5:
                members.append(right)
                used.add(j)
        if len(members) > 1:
            used.add(i)
            groups.append(
                {
                    "candidate_group": len(groups) + 1,
                    "capability_ids": [str(m.get("capability_id") or "") for m in members],
                    "slugs": [str(m.get("slug") or "") for m in members],
                    "note": "关键词重叠达候选阈值，合并须由 main 人工裁决并保留多来源",
                }
            )
    return groups


def build_conflict_table(
    history_caps: list[dict],
    book_caps: list[dict],
    *,
    notes: list[dict] | None = None,
) -> list[dict]:
    """冲突表：同单元两路口径并列，不自动裁决适用范围。"""
    rows = coverage_reconciliation(history_caps, book_caps)["units"]
    table: list[dict] = []
    for row in rows:
        if row["status"] in ("joint_support", "history_only", "book_only"):
            table.append(
                {
                    "unit": row["unit"],
                    "category": row["category"],
                    "conflict_type": "dual_source_parallel" if row["status"] == "joint_support" else "single_source",
                    "history_capabilities": row["history_capabilities"],
                    "book_capabilities": row["book_capabilities"],
                    "resolution": "保留双方适用范围并列；项目要求与有效补遗优先，见各能力卡边界段",
                    "status": "needs_review",
                }
            )
    for note in notes or []:
        table.append(
            {
                "unit": str(note.get("unit") or ""),
                "category": _CATEGORY_OF.get(str(note.get("unit") or ""), ""),
                "conflict_type": str(note.get("conflict_type") or "manual_note"),
                "history_capabilities": list(note.get("history_capabilities") or []),
                "book_capabilities": list(note.get("book_capabilities") or []),
                "resolution": str(note.get("resolution") or "待人工裁决"),
                "status": str(note.get("status") or "needs_review"),
            }
        )
    return table


def integration_preview(
    history_bundle_dir: Path | None,
    book_bundle_dir: Path | None,
    *,
    cangjie_root: str | Path | None = None,
) -> dict:
    """A/B 交接包到齐后调用：校验两路并生成整合预览报告（脱敏）。"""
    preview: dict = {"history": None, "books": None, "ready": False, "errors": []}
    caps_by_kind: dict[str, list[dict]] = {}
    for kind, bundle_dir in (("history", history_bundle_dir), ("books", book_bundle_dir)):
        if bundle_dir is None:
            preview[kind] = {"status": "awaiting_handoff"}
            continue
        report = validate_handoff(
            Path(bundle_dir), kind=kind, cangjie_root=cangjie_root
        )
        # S83 分级：structure_ok 为结构预览通过；actual_ok（报告 ok）
        # 还须每个 active 能力都有 verified 证据关联。两者分列，
        # 不再以结构通过冒充实际通过。
        preview[kind] = {
            "status": "validated" if report["ok"] else "invalid",
            "ok": report["ok"],
            "structure_ok": bool(report.get("structure_ok")),
            "actual_ok": bool(report["ok"]),
            "errors": report["errors"],
            "capability_count": report["capability_count"],
            "active_count": report["active_count"],
            "promoted_count": report["promoted_count"],
            "router_count": report["router_count"],
            "evidence": report["evidence"],
        }
        is_empty_ok = bool(report.get("empty_bundle")) and report["ok"]
        if not report["ok"]:
            preview["errors"].extend(f"{kind}:{err}" for err in report["errors"])
            # 结构预览仍可生成对账（脱敏），但 ready 保持假。
            try:
                from .cangjie_common import load_yaml_file

                bundle = load_yaml_file(Path(bundle_dir) / "verified.yaml")
                caps_by_kind[kind] = [
                    c for c in (bundle.get("capabilities") or []) if isinstance(c, dict)
                ]
            except Exception:  # noqa: BLE001 - 预览失败不阻断分级结论
                caps_by_kind[kind] = []
        else:
            from .cangjie_common import load_yaml_file

            bundle = load_yaml_file(Path(bundle_dir) / "verified.yaml")
            caps_by_kind[kind] = [
                c for c in (bundle.get("capabilities") or []) if isinstance(c, dict)
            ]
            if is_empty_ok:
                preview[kind]["status"] = "validated_empty"
    # ready 只认实际通过（actual_ok）；结构预览通过不置 ready。
    preview["ready"] = (
        preview["history"] is not None
        and preview["books"] is not None
        and preview["history"].get("status") in ("validated", "validated_empty")
        and preview["books"].get("status") in ("validated", "validated_empty")
    )
    both_loaded = bool(caps_by_kind.get("history")) or bool(caps_by_kind.get("books"))
    if both_loaded and (
        (preview["history"] or {}).get("structure_ok")
        or (preview["books"] or {}).get("structure_ok")
    ):
        history_caps = caps_by_kind.get("history", [])
        book_caps = caps_by_kind.get("books", [])
        preview["coverage_42"] = coverage_reconciliation(history_caps, book_caps)
        preview["first_batch"] = first_batch_status(history_caps + book_caps)
        preview["semantic_groups"] = semantic_groups(history_caps + book_caps)
        preview["conflicts"] = build_conflict_table(history_caps, book_caps)
    if preview["ready"]:
        history_caps = caps_by_kind.get("history", [])
        book_caps = caps_by_kind.get("books", [])
        preview["coverage_42"] = coverage_reconciliation(history_caps, book_caps)
        preview["first_batch"] = first_batch_status(history_caps + book_caps)
        preview["semantic_groups"] = semantic_groups(history_caps + book_caps)
        preview["conflicts"] = build_conflict_table(history_caps, book_caps)
    return preview


__all__ = [
    "FIRST_BATCH_TASKS",
    "build_conflict_table",
    "capability_units",
    "coverage_reconciliation",
    "first_batch_status",
    "integration_preview",
    "semantic_groups",
]
