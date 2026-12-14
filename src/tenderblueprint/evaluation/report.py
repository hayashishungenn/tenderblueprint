"""评分报告：项目 criteria + scoring_rules → ScoreReport。

程序只做确定性汇总；评分理由、证据审查与主观判断由评审 Agent/专家完成。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from ..contracts import FORMAT_VERSIONS
from ..requirements.matrix import SCOREABLE_STATUS, SOURCE_UNUSABLE_STATUS
from ..requirements.effective import PENDING_REL
from ..schema import RegistryError, load_registry_data, validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)
from .scoring import Criterion, GroupRule, ScoreError, score_criteria


class EvaluationError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _load(path: Path, required: bool = False):
    if not path.exists():
        if required:
            raise EvaluationError("file_missing", f"缺少文件: {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EvaluationError("invalid_json", f"JSON 解析失败: {path}: {exc}") from exc


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _registry(root: Path, filename: str, schema: str) -> dict[str, dict]:
    try:
        rows = load_registry_data(root / "data" / filename, schema)["items"]
    except RegistryError as exc:
        raise EvaluationError(exc.code, str(exc), exc.details) from exc
    result = {}
    for row in rows:
        key = row[f"{schema}_id"]
        if key in result:
            raise EvaluationError("duplicate_id", f"{filename} 重复登记 ID: {key}")
        result[key] = row
    return result


def _evidence_issues(root: Path, items: list[dict]) -> dict[str, dict]:
    """独立评分只接受已复核且来源仍有效的证据，保留缺证项的理论上界。"""
    evidence = _registry(root, "evidence.json", "evidence")
    sources = _registry(root, "sources.json", "source")
    parents = {item.get("parent_id") for item in items}
    issues = {}
    for item in items:
        cid = item["criterion_id"]
        if cid in parents:
            continue
        reasons = []
        status = item.get("status")
        if status not in SCOREABLE_STATUS:
            reasons.append("criterion_not_scored")
        ids = item.get("evidence_ids", [])
        if not ids:
            reasons.append("no_evidence")
        for eid in ids:
            ev = evidence.get(eid)
            if not ev:
                reasons.append("evidence_missing")
            elif ev.get("review_status") != "verified":
                reasons.append("evidence_unverified")
            else:
                src = sources.get(ev["source_id"])
                if not src or src.get("status") in SOURCE_UNUSABLE_STATUS:
                    reasons.append("evidence_source_missing")
                elif "source_sha256" in ev and ev["source_sha256"] != src["sha256"]:
                    reasons.append("evidence_source_changed")
        if reasons:
            # 尚未评分的草稿允许显式保留 0 至满分区间，但不计入已知覆盖。
            blocked = (
                status in SCOREABLE_STATUS
                or status == "needs_evidence"
                or any(reason.startswith("evidence_") for reason in reasons)
                or (item.get("score_low") or 0) > 0
            )
            issues[cid] = {
                "code": "criterion_needs_review",
                "severity": "error" if blocked else "warning",
                "criterion_id": cid,
                "reasons": sorted(set(reasons)),
                "message": f"{cid} 评分状态或证据不完整，暂不计入确定分",
            }
    return issues


def _resolve_groups(items: list[dict], rules_data: dict) -> list[GroupRule]:
    """条目可为隐式分组声明封顶，也可补充显式规则未指定的封顶。"""
    rules: dict[str, GroupRule] = {}
    memberships: dict[str, str] = {}
    for entry in rules_data.get("groups", []):
        gid = entry["group_id"]
        if gid in rules:
            raise ScoreError("duplicate_group", f"分组规则重复: {gid}")
        members = tuple(entry.get("members", []))
        rules[gid] = GroupRule(gid, entry.get("mode", "sum"), entry.get("cap"), members)
        for cid in members:
            memberships[cid] = gid
    for item in items:
        if "group_cap" not in item:
            continue
        cid = item["criterion_id"]
        mutex = item.get("mutex_group")
        gid = f"__mutex__{mutex}" if mutex else item.get("group") or memberships.get(cid)
        if not gid:
            raise ScoreError("missing_cap_group", f"{cid} 的封顶未指定分组")
        rule = rules.get(gid) or GroupRule(gid, "mutex" if mutex else "sum")
        cap = item["group_cap"]
        if rule.cap is not None and rule.cap != cap:
            raise ScoreError("conflicting_group_cap", f"分组 {gid} 的封顶不一致")
        rules[gid] = replace(rule, cap=cap)
    return list(rules.values())


def _apply_effective_linkage(
    root: Path, criteria_items: list[dict]
) -> tuple[list[dict], dict, list[dict]]:
    """有效要求联动（S43）：冻结/删除退出、核准分值覆盖、未核分值待核。

    读取 analysis/effective-requirements.json（不存在返回原样）。
    删除项与待审冻结项（含其子项）退出本次汇总并保留在报告
    ``effective_requirements`` 分组备查；核准有效分值与 criteria
    基线不一致时以有效值为准并记 effective_score_applied；
    分值未核项清空确定分界、标 needs_evidence，走既有待核区间
    口径（确定分 0）。本函数不写任何登记文件。
    """
    path = root / "analysis" / "effective-requirements.json"
    if not path.is_file():
        return criteria_items, {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EvaluationError(
            "effective_invalid_json", f"有效要求报告解析失败: {path}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise EvaluationError("effective_invalid", "有效要求报告须为 JSON 对象")
    all_reqs: list[dict] = []
    for key in ("requirements", "frozen", "history"):
        rows = data.get(key)
        if isinstance(rows, list):
            all_reqs.extend(r for r in rows if isinstance(r, dict))
    deleted_ids: set[str] = set()
    frozen_ids: set[str] = set()
    for rec in all_reqs:
        refs = [str(c) for c in (rec.get("criterion_refs") or [])]
        if rec.get("deleted"):
            deleted_ids.update(refs)
        elif rec.get("frozen"):
            frozen_ids.update(refs)
    pending = data.get("pending_diff")
    if isinstance(pending, dict):
        for entry in pending.get("entries") or []:
            if isinstance(entry, dict):
                frozen_ids.update(str(c) for c in (entry.get("criterion_ids") or []))
    frozen_ids.difference_update(deleted_ids)
    removed = set(deleted_ids) | set(frozen_ids)
    # 父项被移除时子项一并退出，避免悬空 parent 报错冒充正常汇总
    changed = True
    while changed:
        changed = False
        for item in criteria_items:
            parent = item.get("parent_id")
            cid = str(item.get("criterion_id") or "")
            if parent and str(parent) in removed and cid and cid not in removed:
                removed.add(cid)
                frozen_ids.add(cid)
                changed = True
    active_by_criterion: dict[str, list[dict]] = {}
    for rec in all_reqs:
        if rec.get("effective") is False or rec.get("frozen") or rec.get("deleted"):
            continue
        for cid in rec.get("criterion_refs") or []:
            active_by_criterion.setdefault(str(cid), []).append(rec)
    issues: list[dict] = []
    applied: dict[str, dict] = {}
    unverified: list[str] = []
    result_items: list[dict] = []
    for item in criteria_items:
        cid = str(item.get("criterion_id") or "")
        if cid in removed:
            continue
        new_item = dict(item)
        linked = active_by_criterion.get(cid) or []
        # R3.9：math.isfinite 校验——NaN/Inf 分值不得进入满分集合。
        import math as _math

        values = {
            float(r["score_value"]) for r in linked
            if isinstance(r.get("score_value"), (int, float))
            and not isinstance(r.get("score_value"), bool)
            and _math.isfinite(float(r["score_value"]))
        }
        if len(values) > 1:
            issues.append({
                "code": "conflicting_effective_score", "severity": "error",
                "criterion_id": cid,
                "message": f"{cid} 多条有效要求给出不同满分 {sorted(values)!r}，需人工裁决",
            })
        elif len(values) == 1:
            new_max = next(iter(values))
            new_max = int(new_max) if new_max == int(new_max) else new_max
            old_max = item.get("max_score")
            if isinstance(old_max, (int, float)) and float(new_max) != float(old_max):
                applied[cid] = {"from": old_max, "to": new_max}
                issues.append({
                    "code": "effective_score_applied", "severity": "warning",
                    "criterion_id": cid,
                    "message": f"{cid} 有效满分 {new_max} 覆盖 criteria 基线 {old_max}",
                })
                new_item["max_score"] = new_max
                for bound in ("score_low", "score_high"):
                    value = new_item.get(bound)
                    if isinstance(value, (int, float)) and float(value) > float(new_max):
                        new_item[bound] = None
                if new_item.get("score_high") is None and item.get("score_high") is not None:
                    new_item["status"] = "needs_evidence"
        elif linked and all(r.get("score_value") is None for r in linked):
            unverified.append(cid)
            new_item["status"] = "needs_evidence"
            new_item["score_low"] = None
            new_item["score_high"] = None
        for rec in linked:
            if rec.get("mutex_group"):
                new_item["mutex_group"] = rec["mutex_group"]
            if rec.get("group_cap") is not None:
                new_item["group_cap"] = rec["group_cap"]
        result_items.append(new_item)
    deleted_max_sum = 0.0
    for item in criteria_items:
        if str(item.get("criterion_id") or "") in deleted_ids and isinstance(
            item.get("max_score"), (int, float)
        ):
            deleted_max_sum += float(item["max_score"])
    applied_delta = sum(float(v["to"]) - float(v["from"]) for v in applied.values())
    summary = {
        "format_version": FORMAT_VERSIONS["effective_requirements"],
        "source_format_version": data.get("format_version"),
        "applied": applied,
        "frozen_criterion_ids": sorted(frozen_ids & {str(i.get("criterion_id")) for i in criteria_items}),
        "deleted_criterion_ids": sorted(deleted_ids & {str(i.get("criterion_id")) for i in criteria_items}),
        "unverified_criterion_ids": sorted(set(unverified)),
        "declared_delta": applied_delta - deleted_max_sum,
        "old_simple_total": sum(
            float(i["max_score"]) for i in criteria_items
            if isinstance(i.get("max_score"), (int, float))
        ),
        "new_simple_total": sum(
            float(i["max_score"]) for i in result_items
            if isinstance(i.get("max_score"), (int, float))
        ),
        "has_frozen": bool(frozen_ids & {str(i.get("criterion_id")) for i in criteria_items}),
    }
    return result_items, summary, issues


def build_scoring_report(project_dir: Path, *, use_effective: bool = False) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="score"):
        state = load_state(root)
        # 核准或驳回后才移除待审记录。记录损坏时也须阻断旧分值。
        pending = root / PENDING_REL
        if pending.exists() or pending.is_symlink():
            raise EvaluationError("addendum_pending", "补遗差异待处理，请核准或驳回后重新评分")
        crit_data = _load(root / "data" / "criteria.json", required=True)
        rules_path = root / "data" / "scoring_rules.json"
        rules_data = _load(rules_path, required=True) if rules_path.exists() else {}

        errors = validate_document(rules_data, "scoring_rules")
        if errors:
            raise EvaluationError(
                "rules_schema", "评分规则未通过 schema 校验", {"errors": errors}
            )
        criteria_items = crit_data.get("items") if isinstance(crit_data, dict) else crit_data
        if not isinstance(criteria_items, list):
            raise EvaluationError("invalid_structure", "criteria.json 必须是数组或 items 数组")
        for index, item in enumerate(criteria_items):
            messages = validate_document(item, "criterion")
            if messages:
                raise EvaluationError(
                    "criterion_schema",
                    "评分项未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
        effective_summary: dict = {}
        effective_issues: list[dict] = []
        if use_effective:
            criteria_items, effective_summary, effective_issues = _apply_effective_linkage(
                root, criteria_items
            )
        if effective_summary:
            kept_ids = {str(i.get("criterion_id")) for i in criteria_items}
            if isinstance(rules_data.get("groups"), list):
                rules_data = {
                    **rules_data,
                    "groups": [
                        {**g, "members": [m for m in (g.get("members") or []) if str(m) in kept_ids]}
                        if isinstance(g, dict) else g
                        for g in rules_data["groups"]
                    ],
                }
            declared = rules_data.get("declared_total")
            if isinstance(declared, (int, float)) and not isinstance(declared, bool):
                if effective_summary.get("has_frozen"):
                    rules_data = {**rules_data, "declared_total": None}
                elif effective_summary.get("declared_delta"):
                    old_simple = float(effective_summary.get("old_simple_total") or 0)
                    if abs(float(declared) - old_simple) <= 0.005:
                        adjusted = float(declared) + float(effective_summary["declared_delta"])
                    else:
                        # 基线本身已被改坏（如满分被篡改）：按有效满分重算
                        # 简单合计，不对失配的旧声明套用增量以免为负。
                        adjusted = float(effective_summary.get("new_simple_total") or 0)
                    if adjusted < 0:
                        adjusted = None
                    rules_data = {
                        **rules_data,
                        "declared_total": (
                            int(adjusted) if isinstance(adjusted, (int, float))
                            and adjusted == int(adjusted) else adjusted
                        ),
                    }
        pending = _evidence_issues(root, criteria_items)
        criteria = []
        try:
            for item in criteria_items:
                criterion = Criterion(
                    id=item["criterion_id"],
                    max_score=item["max_score"],
                    score_low=item.get("score_low"),
                    score_high=item.get("score_high"),
                    kind=item["kind"],
                    group=item.get("group"),
                    mutex_group=item.get("mutex_group"),
                    parent_id=item.get("parent_id"),
                    is_summary=bool(item.get("is_summary")),
                    evidence_ids=tuple(item.get("evidence_ids") or ()),
                )
                if criterion.id in pending:
                    # R3.9：待核项清空上下界前先校验——原区间必须合法
                    # （low<=high<=max），非法区间显式报错而非静默清空掩盖。
                    lo = criterion.score_low
                    hi = criterion.score_high
                    if lo is not None and hi is not None and float(lo) > float(hi):
                        raise EvaluationError(
                            "bounds_invalid",
                            f"待核项 {criterion.id} 评分区间非法（low>high）: {lo} > {hi}",
                            {"criterion_id": criterion.id},
                        )
                    if hi is not None and float(hi) > float(criterion.max_score):
                        raise EvaluationError(
                            "bounds_invalid",
                            f"待核项 {criterion.id} 评分上限超过满分: {hi} > {criterion.max_score}",
                            {"criterion_id": criterion.id},
                        )
                    criterion.bounds()  # 不因降级为待核而放过非法区间。
                    criterion = replace(criterion, score_low=None, score_high=None)
                criteria.append(criterion)
            report = score_criteria(
                criteria,
                groups=_resolve_groups(criteria_items, rules_data),
                declared_total=rules_data.get("declared_total"),
                precision=int(rules_data.get("precision", 2)),
            )
        except ScoreError as exc:
            raise EvaluationError(exc.code, str(exc), exc.details) from exc

        report.issues.extend(effective_issues)
        report.issues.extend(pending.values())
        for cid in pending:
            detail = report.criteria[cid]
            detail.update(status="needs_review", score_low=0, score_high=detail["max_score"])
        blockers = any(i.get("severity") in ("blocker", "error") for i in report.issues)
        input_names = (
            "criteria.json",
            "scoring_rules.json",
            "evidence.json",
            "sources.json",
        )
        result = {
            "generated_at": utc_now(),
            "mode": "tender_simulation",
            "input_sha256": {
                **{name: _file_sha256(root / "data" / name) for name in input_names},
                **(
                    {"effective-requirements.json": _file_sha256(
                        root / "analysis" / "effective-requirements.json"
                    )}
                    if effective_summary else {}
                ),
            },
            "criteria_count": len(criteria),
            "declared_total": report.declared_total,
            "total_max": report.total_max,
            "certain_score": report.certain_score,
            "conservative_low": report.conservative_low,
            "optimistic_high": report.optimistic_high,
            "coverage": report.coverage,
            "unknown_ids": report.unknown_ids,
            "issues": report.issues,
            "criteria": report.criteria,
            "blockers": blockers,
            **({"effective_requirements": effective_summary} if effective_summary else {}),
            "limitations": [
                "仅汇总已登记评分项，不自动抽取评分规则",
                "主观分需评委证据审查，不由本程序判定",
                "不能以模拟分代替正式评委得分",
            ],
        }
        review = root / "review"
        review.mkdir(parents=True, exist_ok=True)
        atomic_write_json(review / "scoring-report.json", result)

        stage = state.setdefault("stages", {}).setdefault(
            "evaluation",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", []) if a.get("path") != "review/scoring-report.json"
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "scoring-report", "path": "review/scoring-report.json"}
        ]
        save_state(root, state)
        return result
