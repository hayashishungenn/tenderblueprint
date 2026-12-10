"""评分报告：项目 criteria + scoring_rules → ScoreReport。

程序只做确定性汇总；评分理由、证据审查与主观判断由评审 Agent/专家完成。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..schema import validate_document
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


def _items(data, filename: str) -> list[dict]:
    if data is None:
        return []
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    if isinstance(data, list):
        return data
    raise EvaluationError("invalid_structure", f"{filename} 必须是数组或 items 数组")


def build_scoring_report(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="score"):
        state = load_state(root)
        crit_data = _load(root / "data" / "criteria.json", required=True)
        rules_data = _load(root / "data" / "scoring_rules.json") or {}

        errors = validate_document(rules_data, "scoring_rules")
        if errors:
            raise EvaluationError(
                "rules_schema", "评分规则未通过 schema 校验", {"errors": errors}
            )
        criteria_items = _items(crit_data, "criteria.json")
        criteria = []
        for index, item in enumerate(criteria_items):
            messages = validate_document(item, "criterion")
            if messages:
                raise EvaluationError(
                    "criterion_schema",
                    "评分项未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
            criteria.append(
                Criterion(
                    id=str(item.get("criterion_id")),
                    max_score=float(item.get("max_score")),
                    score=None,
                    score_low=item.get("score_low"),
                    score_high=item.get("score_high"),
                    kind=str(item.get("kind") or "subjective"),
                    group=item.get("group"),
                    mutex_group=item.get("mutex_group"),
                    parent_id=item.get("parent_id"),
                    is_summary=bool(item.get("is_summary")),
                    evidence_ids=tuple(item.get("evidence_ids") or ()),
                )
            )
        groups = [
            GroupRule(
                group_id=str(g.get("group_id")),
                mode=str(g.get("mode") or "sum"),
                cap=g.get("cap"),
                members=tuple(g.get("members") or ()),
            )
            for g in rules_data.get("groups") or []
        ]
        try:
            report = score_criteria(
                criteria,
                groups=groups,
                declared_total=rules_data.get("declared_total"),
                precision=int(rules_data.get("precision") or 2),
            )
        except ScoreError as exc:
            raise EvaluationError(exc.code, str(exc), exc.details) from exc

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
