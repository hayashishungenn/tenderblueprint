"""有效评分联动（S43）：有效要求 ↔ criteria / scoring_rules。

语义（与 evaluation/report.py 一致的确定分口径）：
- 有效满分取核准后有效 scoring 要求的 score_value；criteria.json 的
  max_score 仅为基线。补遗改分未核准时旧项冻结隔离（不进分母），
  核准后新满分（10→6）生效，旧 10 只存历史；删除后该项退出分母。
- 分值未核（score_value 空、仅 score_range）：不产生确定分，只计
  待核区间 [low, high]；上界为空时下界按 0、上界不计乐观值。
- 缺证据/证据未核/来源失效：确定分为 0，区间 [0, 有效满分]，
  与 report._evidence_issues 同口径（本模块复用其分组解析
  _resolve_groups 与 scoring.score_criteria 的封顶/互斥计算）。
- 互斥组与组封顶：scoring_rules.groups + 条目 mutex_group/group_cap
  合并解析；有效要求带来的 mutex/group_cap 覆盖在核准后生效。
项目级 ``sync_criteria_to_effective`` 在核准后把有效值写回
criteria/scoring_rules（失败由 effective.approve 整套回滚兜底）。
未核准（pending diff）阶段不写回，视图层直接冻结排除。
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from ..contracts import FORMAT_VERSIONS
from ..evaluation.report import _resolve_groups
from ..evaluation.scoring import Criterion, GroupRule, ScoreError, score_criteria
from ..requirements.matrix import SCOREABLE_STATUS, SOURCE_UNUSABLE_STATUS
from ..schema import RegistryError, load_registry_data
from ..workflow.state import ProjectLock, atomic_write_json, utc_now
from .addendum import _replay_lock
from .effective import PENDING_REL, load_effective_report

SCORING_EFFECT_REL = "analysis/scoring-effect.json"


class ScoringEffectError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _issue(code: str, severity: str, message: str, criterion_id: str = "") -> dict:
    item = {"code": code, "severity": severity, "message": message}
    if criterion_id:
        item["criterion_id"] = criterion_id
    return item


def _evidence_reasons(item: dict, evidence_map: dict, source_map: dict) -> list[str]:
    """与 evaluation.report._evidence_issues 同口径的证据判定。"""
    reasons: list[str] = []
    if item.get("status") not in SCOREABLE_STATUS:
        reasons.append("criterion_not_scored")
    ids = item.get("evidence_ids") or []
    if not ids:
        reasons.append("no_evidence")
    for eid in ids:
        ev = evidence_map.get(eid)
        if not ev:
            reasons.append("evidence_missing")
        elif ev.get("review_status") != "verified":
            reasons.append("evidence_unverified")
        else:
            src = source_map.get(ev.get("source_id"))
            if not src or src.get("status") in SOURCE_UNUSABLE_STATUS:
                reasons.append("evidence_source_missing")
            elif "source_sha256" in ev and ev["source_sha256"] != src.get("sha256"):
                reasons.append("evidence_source_changed")
    return sorted(set(reasons))


def _plain_items(data: object, label: str) -> list[dict]:
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ScoringEffectError("invalid_structure", f"{label} 必须是数组或 items 数组")
    return [dict(i) for i in items if isinstance(i, dict)]


def compute_scoring_effect(
    *,
    criteria_items: list[dict],
    rules_data: dict | None = None,
    effective_reqs: list[dict] | None = None,
    evidence_items: list[dict] | None = None,
    source_items: list[dict] | None = None,
    frozen_criterion_ids: list[str] | tuple[str, ...] | None = None,
    deleted_criterion_ids: list[str] | tuple[str, ...] | None = None,
    pending_diff: dict | None = None,
) -> dict:
    """纯计算有效评分视图（无文件 I/O）。

    frozen/deleted 既可由参数显式给出，也可由有效记录的
    frozen/deleted 标记与 pending_diff 条目推导；三者并集。
    返回含 criteria_effective/frozen/deleted/pending_unverified、
    分母与确定分/区间汇总及 issues。
    """
    rules_data = copy.deepcopy(rules_data or {})
    reqs = copy.deepcopy(effective_reqs or [])
    evidence_map = {str(e.get("evidence_id")): e for e in evidence_items or [] if e.get("evidence_id")}
    source_map = {str(s.get("source_id")): s for s in source_items or [] if s.get("source_id")}
    by_criterion: dict[str, list[dict]] = {}
    for rec in reqs:
        for cid in rec.get("criterion_refs") or []:
            by_criterion.setdefault(str(cid), []).append(rec)

    frozen_ids = set(str(c) for c in (frozen_criterion_ids or []))
    deleted_ids = set(str(c) for c in (deleted_criterion_ids or []))
    for rec in reqs:
        refs = [str(c) for c in (rec.get("criterion_refs") or [])]
        if rec.get("deleted"):
            deleted_ids.update(refs)
        elif rec.get("frozen"):
            frozen_ids.update(refs)
    pending_touched: set[str] = set()
    if pending_diff:
        for entry in pending_diff.get("entries") or []:
            pending_touched.update(str(c) for c in (entry.get("criterion_ids") or []))
    frozen_ids.update(pending_touched)
    deleted_ids.difference_update(frozen_ids)

    # 父项删除/冻结时级联子项，避免悬空 parent_id 或整视图计算失败。
    parent_of = {
        str(item.get("criterion_id")): str(item.get("parent_id") or "")
        for item in criteria_items or []
        if item.get("criterion_id")
    }
    changed = True
    while changed:
        changed = False
        for cid, parent in parent_of.items():
            if not parent:
                continue
            if parent in deleted_ids and cid not in deleted_ids:
                deleted_ids.add(cid)
                frozen_ids.discard(cid)
                changed = True
            elif parent in frozen_ids and cid not in frozen_ids and cid not in deleted_ids:
                frozen_ids.add(cid)
                changed = True

    issues: list[dict] = []
    effective_items: list[dict] = []
    effective_records: list[dict] = []
    frozen_records: list[dict] = []
    deleted_records: list[dict] = []
    pending_unverified: list[dict] = []
    known_criteria: list[Criterion] = []
    rule_items: list[dict] = []
    declared_delta = 0.0
    pending_high_total = 0.0
    pending_declared_subtract = 0.0

    for item in criteria_items or []:
        cid = str(item.get("criterion_id") or "")
        if not cid:
            continue
        base_max = item.get("max_score")
        if cid in deleted_ids:
            deleted_records.append({
                "criterion_id": cid, "max_score": base_max,
                "reason": "deleted_by_addendum",
            })
            if isinstance(base_max, (int, float)) and not isinstance(base_max, bool):
                declared_delta -= float(base_max)
            continue
        if cid in frozen_ids:
            frozen_records.append({
                "criterion_id": cid, "max_score": base_max,
                "reason": "pending_addendum_frozen",
            })
            continue
        linked = by_criterion.get(cid) or []
        active_linked = [r for r in linked if r.get("effective") is not False and not r.get("frozen") and not r.get("deleted")]
        # 仅历史（已替代/已删除）记录链到该项时按冻结/删除处理已在上文排除；
        # 若全部链到记录均为历史版本又未显式标记，以基线满分计并记 issue。
        values = {
            float(r["score_value"]) for r in active_linked
            if isinstance(r.get("score_value"), (int, float))
            and not isinstance(r.get("score_value"), bool)
            and math.isfinite(float(r["score_value"]))
        }
        eff_item = copy.deepcopy(item)
        if len(values) > 1:
            issues.append(_issue(
                "conflicting_effective_score", "error",
                f"{cid} 多条有效要求给出不同满分 {sorted(values)!r}，需人工裁决",
                cid,
            ))
            effective_max = base_max
        elif len(values) == 1:
            effective_max = next(iter(values))
            if effective_max == int(effective_max):
                effective_max = int(effective_max)
            if isinstance(base_max, (int, float)) and float(effective_max) != float(base_max):
                issues.append(_issue(
                    "effective_score_applied", "warning",
                    f"{cid} 有效满分 {effective_max} 覆盖 criteria 基线 {base_max}（补遗核准后生效）",
                    cid,
                ))
                declared_delta += float(effective_max) - float(base_max)
                eff_item["max_score"] = effective_max
        elif active_linked and all(r.get("score_value") is None for r in active_linked):
            ranges = [r.get("score_range") for r in active_linked if isinstance(r.get("score_range"), dict)]
            if ranges:
                lows = [float(r["low"]) for r in ranges if isinstance(r.get("low"), (int, float))]
                highs = [float(r["high"]) for r in ranges if isinstance(r.get("high"), (int, float))]
                low = min(lows) if lows else 0.0
                high = max(highs) if highs else None
            else:
                low, high = 0.0, None
            if high is None:
                issues.append(_issue(
                    "score_range_open", "warning",
                    f"{cid} 分值未核且区间上界为空，不产生确定分", cid,
                ))
            pending_unverified.append({
                "criterion_id": cid,
                "score_range": {"low": low, "high": high},
                "req_ids": [str(r.get("req_id")) for r in active_linked],
            })
            if high is not None:
                pending_high_total += float(high)
                pending_declared_subtract += float(high)
            elif isinstance(base_max, (int, float)) and not isinstance(base_max, bool):
                pending_declared_subtract += float(base_max)
            eff_item["status"] = "needs_evidence"
            eff_item["score_low"] = None
            eff_item["score_high"] = None
            rule_items.append(eff_item)
            effective_records.append({
                **copy.deepcopy(item),
                "effective_max_score": None,
                "effective_status": "pending_unverified",
                "score_range": {"low": low, "high": high},
                "req_ids": [str(r.get("req_id")) for r in active_linked],
            })
            continue
        else:
            effective_max = base_max
        # 有效要求带来的互斥/封顶覆盖（核准后记录字段）
        for rec in active_linked:
            if rec.get("mutex_group"):
                eff_item["mutex_group"] = rec["mutex_group"]
            if rec.get("group_cap") is not None:
                eff_item["group_cap"] = rec["group_cap"]
            if rec.get("group"):
                eff_item["group"] = rec["group"]
        if (isinstance(effective_max, bool) or not isinstance(effective_max, (int, float))
                or not math.isfinite(float(effective_max)) or float(effective_max) < 0):
            issues.append(_issue("effective_max_invalid", "error",
                                 f"{cid} 有效满分无效: {effective_max!r}", cid))
            continue
        reasons = _evidence_reasons(eff_item, evidence_map, source_map)
        low = eff_item.get("score_low")
        high = eff_item.get("score_high")
        uncertain = bool(reasons)
        if not uncertain and (low is None or high is None):
            uncertain = True
            reasons = ["criterion_not_scored"]
        if not uncertain and float(high) > float(effective_max):
            issues.append(_issue(
                "stale_score_bound_exceeds_max", "warning",
                f"{cid} 旧分界 {high} 超过新有效满分 {effective_max}，按待核区间重算",
                cid,
            ))
            uncertain = True
        if uncertain:
            scored_low = scored_high = None
            if reasons:
                issues.append(_issue(
                    "criterion_needs_review", "error" if (
                        eff_item.get("status") in SCOREABLE_STATUS
                        or any(r.startswith("evidence_") for r in reasons)
                    ) else "warning",
                    f"{cid} 确定分为 0，区间 [0, {effective_max}]（{', '.join(reasons)}）",
                    cid,
                ))
        else:
            scored_low, scored_high = low, high
        try:
            criterion = Criterion(
                id=cid,
                max_score=float(effective_max),
                score_low=scored_low,
                score_high=scored_high,
                kind=str(eff_item.get("kind") or "subjective"),
                group=eff_item.get("group"),
                mutex_group=eff_item.get("mutex_group"),
                parent_id=eff_item.get("parent_id"),
                is_summary=bool(eff_item.get("is_summary")),
                evidence_ids=tuple(eff_item.get("evidence_ids") or ()),
            )
            criterion.bounds()
        except ScoreError as exc:
            issues.append(_issue(exc.code, "error", f"{cid}: {exc}", cid))
            continue
        known_criteria.append(criterion)
        rule_items.append(eff_item)
        effective_items.append(eff_item)
        effective_records.append({
            **copy.deepcopy(item),
            "effective_max_score": effective_max,
            "effective_status": "pending_review" if uncertain else "verified",
            "req_ids": [str(r.get("req_id")) for r in active_linked],
            "evidence_reasons": reasons,
            "group": eff_item.get("group"),
            "mutex_group": eff_item.get("mutex_group"),
            "group_cap": eff_item.get("group_cap"),
        })

    declared = rules_data.get("declared_total")
    if pending_touched:
        declared_effective = None
    elif isinstance(declared, (int, float)) and not isinstance(declared, bool):
        declared_effective = float(declared) + declared_delta
        declared_effective = int(declared_effective) if declared_effective == int(declared_effective) else declared_effective
    else:
        declared_effective = None

    total_max = certain = conservative = optimistic = 0.0
    coverage = 0.0
    unknown_ids: list[str] = []
    score_issues: list[dict] = []
    if known_criteria:
        # 只保留有效成员的分组规则；封顶/互斥解析与 report 同口径
        known_ids = {c.id for c in known_criteria}
        filtered_rules: dict = {"groups": []}
        for group in rules_data.get("groups") or []:
            members = [m for m in (group.get("members") or []) if str(m) in known_ids]
            entry = dict(group)
            entry["members"] = members
            filtered_rules["groups"].append(entry)
        try:
            groups = _resolve_groups(rule_items, filtered_rules)
        except ScoreError as exc:
            raise ScoringEffectError(exc.code, str(exc), exc.details) from exc
        groups = [
            GroupRule(g.group_id, g.mode, g.cap,
                      tuple(m for m in g.members if m in known_ids))
            for g in groups
        ]
        declared_check = declared_effective
        if isinstance(declared_check, (int, float)) and pending_declared_subtract:
            declared_check = float(declared_check) - pending_declared_subtract
            if declared_check < 0:
                declared_check = None
            elif declared_check == int(declared_check):
                declared_check = int(declared_check)
        try:
            report = score_criteria(
                known_criteria, groups=groups,
                declared_total=declared_check,
                precision=int(rules_data.get("precision", 2)),
            )
        except ScoreError as exc:
            raise ScoringEffectError(exc.code, str(exc), exc.details) from exc
        total_max = report.total_max
        certain = report.certain_score
        conservative = report.conservative_low
        optimistic = report.optimistic_high
        coverage = report.coverage
        unknown_ids = list(report.unknown_ids)
        score_issues = list(report.issues)
    optimistic_total = optimistic + pending_high_total
    return {
        "format": "tenderblueprint-effective-requirements",
        "format_version": FORMAT_VERSIONS["effective_requirements"],
        "generated_at": utc_now(),
        "criteria_effective": effective_records,
        "frozen": frozen_records,
        "deleted": deleted_records,
        "pending_unverified": pending_unverified,
        "total_max": total_max,
        "certain_score": certain,
        "conservative_low": conservative,
        "optimistic_high": optimistic_total,
        "declared_total_effective": declared_effective,
        "coverage": coverage,
        "unknown_ids": unknown_ids,
        "denominator": {
            "known_count": len(known_criteria),
            "pending_unverified_count": len(pending_unverified),
            "frozen_count": len(frozen_records),
            "deleted_count": len(deleted_records),
        },
        "issues": issues + score_issues,
    }


def _load_items(root: Path, filename: str, schema: str) -> list[dict]:
    try:
        return load_registry_data(root / "data" / filename, schema)["items"]
    except RegistryError as exc:
        raise ScoringEffectError(exc.code, str(exc), exc.details) from exc


def build_scoring_effect_from_project(
    project_dir: Path, *, write: bool = False, _lock: ProjectLock | None = None,
) -> dict:
    """由项目登记 + 有效要求报告计算有效评分视图（可选写盘）。"""
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "scoring-effect", _lock) as lock:
        return _scoring_effect_locked(lock, write)


def _scoring_effect_locked(lock: ProjectLock, write: bool) -> dict:
    root = lock.root
    criteria = _load_items(root, "criteria.json", "criterion")
    evidence = _load_items(root, "evidence.json", "evidence")
    sources = _load_items(root, "sources.json", "source")
    rules_path = root / "data" / "scoring_rules.json"
    rules_data: dict = {}
    if rules_path.is_file():
        try:
            rules_data = json.loads(rules_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ScoringEffectError("invalid_json", f"JSON 解析失败: {rules_path}: {exc}") from exc
        if not isinstance(rules_data, dict):
            rules_data = {}
    effective_report = load_effective_report(root)
    if effective_report is None:
        from .effective import build_effective_report_from_project
        effective_report = build_effective_report_from_project(root, write=True, _lock=lock)
    pending_diff = effective_report.get("pending_diff")
    if pending_diff is None:
        pending_path = root / PENDING_REL
        if pending_path.is_file():
            try:
                pending = json.loads(pending_path.read_text(encoding="utf-8"))
                pending_diff = pending.get("diff") if isinstance(pending, dict) else None
            except json.JSONDecodeError as exc:
                raise ScoringEffectError("pending_invalid", f"待审差异解析失败: {exc}") from exc
    all_reqs: list[dict] = []
    for key in ("requirements", "frozen", "history"):
        all_reqs.extend(effective_report.get(key) or [])
    frozen_ids: list[str] = []
    deleted_ids: list[str] = []
    for rec in all_reqs:
        if rec.get("deleted"):
            deleted_ids.extend(str(c) for c in (rec.get("criterion_refs") or []))
        elif rec.get("frozen"):
            frozen_ids.extend(str(c) for c in (rec.get("criterion_refs") or []))
    view = compute_scoring_effect(
        criteria_items=criteria,
        rules_data=rules_data,
        effective_reqs=all_reqs,
        evidence_items=evidence,
        source_items=sources,
        frozen_criterion_ids=frozen_ids,
        deleted_criterion_ids=deleted_ids,
        pending_diff=pending_diff,
    )
    view["project_id"] = str(effective_report.get("project_id") or "")
    if write:
        atomic_write_json(root / SCORING_EFFECT_REL, copy.deepcopy(view))
    return view


def sync_criteria_to_effective(
    project_dir: Path, effective_report: dict, *, _lock: ProjectLock | None = None,
) -> dict:
    """核准后把有效满分/互斥/封顶与删除写回 criteria 与 scoring_rules。

    删除项从 criteria.json 移除（历史保留在有效要求报告的
    history/frozen 组）；分值未核项状态置 needs_evidence、旧分界
    超新满分时清空分界。调用方（effective.approve）已备份整套文件，
    本函数失败直接抛出由其回滚。
    """
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "scoring-sync", _lock) as lock:
        return _sync_criteria_locked(lock, effective_report)


def _sync_criteria_locked(lock: ProjectLock, effective_report: dict) -> dict:
    root = lock.root
    pending = root / PENDING_REL
    if pending.exists() or pending.is_symlink():
        raise ScoringEffectError("addendum_pending", "补遗处于待审状态，暂停同步评分登记")
    criteria_path = root / "data" / "criteria.json"
    rules_path = root / "data" / "scoring_rules.json"
    if not criteria_path.is_file():
        return {"updated": [], "removed": [], "declared_before": None, "declared_after": None}
    criteria = _load_items(root, "criteria.json", "criterion")
    rules_data: dict = {}
    if rules_path.is_file():
        rules_data = json.loads(rules_path.read_text(encoding="utf-8"))
        if not isinstance(rules_data, dict):
            rules_data = {}
    all_reqs: list[dict] = []
    for key in ("requirements", "frozen", "history"):
        all_reqs.extend((effective_report or {}).get(key) or [])
    active_reqs = [r for r in all_reqs if r.get("effective")]
    deleted_criteria: set[str] = set()
    for rec in all_reqs:
        if rec.get("deleted"):
            deleted_criteria.update(str(c) for c in (rec.get("criterion_refs") or []))
    by_criterion: dict[str, list[dict]] = {}
    for rec in active_reqs:
        for cid in rec.get("criterion_refs") or []:
            by_criterion.setdefault(str(cid), []).append(rec)
    declared_before = rules_data.get("declared_total")
    declared_delta = 0.0
    updated: list[str] = []
    removed: list[str] = []
    # R2.3.14：删除父评分项时须级联删除子项（parent_id 指向已删项
    # 会形成悬空引用，下游评分解析失败）。先预扫父子关系。
    _parent_of = {
        str(it.get("criterion_id") or ""): str(it.get("parent_id") or "")
        for it in criteria
        if isinstance(it, dict)
    }
    _cascade_deleted: set[str] = set(deleted_criteria)
    _changed = True
    while _changed:
        _changed = False
        for _cid, _pid in _parent_of.items():
            if _cid and _pid in _cascade_deleted and _cid not in _cascade_deleted:
                _cascade_deleted.add(_cid)
                _changed = True
    new_criteria: list[dict] = []
    for item in criteria:
        cid = str(item.get("criterion_id") or "")
        if cid in _cascade_deleted:
            removed.append(cid)
            if isinstance(item.get("max_score"), (int, float)):
                declared_delta -= float(item["max_score"])
            continue
        new_item = copy.deepcopy(item)
        linked = by_criterion.get(cid) or []
        values = {
            float(r["score_value"]) for r in linked
            if isinstance(r.get("score_value"), (int, float))
            and not isinstance(r.get("score_value"), bool)
        }
        if len(values) == 1:
            new_max = next(iter(values))
            new_max = int(new_max) if new_max == int(new_max) else new_max
            if isinstance(item.get("max_score"), (int, float)) and float(new_max) != float(item["max_score"]):
                declared_delta += float(new_max) - float(item["max_score"])
                new_item["max_score"] = new_max
                if isinstance(new_item.get("score_low"), (int, float)) and float(new_item["score_low"]) > float(new_max):
                    new_item["score_low"] = None
                if isinstance(new_item.get("score_high"), (int, float)) and float(new_item["score_high"]) > float(new_max):
                    new_item["score_high"] = None
                    new_item["status"] = "needs_evidence"
                updated.append(cid)
        elif linked and all(r.get("score_value") is None for r in linked):
            if new_item.get("status") != "needs_evidence":
                new_item["status"] = "needs_evidence"
                updated.append(cid)
        for rec in linked:
            if rec.get("mutex_group"):
                new_item["mutex_group"] = rec["mutex_group"]
            if rec.get("group_cap") is not None:
                new_item["group_cap"] = rec["group_cap"]
        new_criteria.append(new_item)
    new_rules = copy.deepcopy(rules_data)
    if isinstance(declared_before, (int, float)) and not isinstance(declared_before, bool):
        declared_after = float(declared_before) + declared_delta
        new_rules["declared_total"] = (
            int(declared_after) if declared_after == int(declared_after) else declared_after
        )
    else:
        declared_after = declared_before
    if removed and isinstance(new_rules.get("groups"), list):
        for group in new_rules["groups"]:
            if isinstance(group, dict) and isinstance(group.get("members"), list):
                group["members"] = [m for m in group["members"] if str(m) not in set(removed)]
    # 有效组封顶同步到显式规则（条目级 group_cap 已写回 criteria；
    # 显式 groups 的 cap 以条目声明为准由 report 解析核对一致性）
    atomic_write_json(criteria_path, new_criteria)
    if rules_path.is_file() or declared_before is not None:
        atomic_write_json(rules_path, new_rules)
    return {
        "updated": sorted(set(updated)),
        "removed": sorted(set(removed)),
        "declared_before": declared_before,
        "declared_after": declared_after,
    }


def load_scoring_effect(project_dir: Path) -> dict | None:
    root = Path(project_dir).expanduser().resolve()
    path = root / SCORING_EFFECT_REL
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScoringEffectError("scoring_effect_invalid", f"解析失败: {exc}") from exc


__all__ = [
    "SCORING_EFFECT_REL",
    "ScoringEffectError",
    "build_scoring_effect_from_project",
    "compute_scoring_effect",
    "load_scoring_effect",
    "sync_criteria_to_effective",
]
