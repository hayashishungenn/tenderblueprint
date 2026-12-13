"""评分报告：项目 criteria + scoring_rules → ScoreReport。

程序只做确定性汇总；评分理由、证据审查与主观判断由评审 Agent/专家完成。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from ..requirements.matrix import SCOREABLE_STATUS, SOURCE_UNUSABLE_STATUS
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


def build_scoring_report(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="score"):
        state = load_state(root)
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
                name: _file_sha256(root / "data" / name) for name in input_names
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
