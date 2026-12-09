"""招标技术标模拟评分与内部质量评分汇总。

v4.2 P0-04：
- 最高可达分按分组规则（封顶/取最高/互斥）计算，不简单相加叶子最高分
- 父子环、重复/冲突分组、无效成员、非有限数值显式拒绝
- 未知分数不当满分或零分；区间、下界、上界与覆盖率分别输出
- 使用原始分制；总分与声明总分不一致为阻塞项
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


class ScoreError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass(frozen=True)
class Criterion:
    """评分项。score_low/score_high 为模拟分区间；未知则留空。"""

    id: str
    max_score: float
    score: float | None = None
    score_low: float | None = None
    score_high: float | None = None
    kind: str = "subjective"
    group: str | None = None
    mutex_group: str | None = None
    parent_id: str | None = None
    is_summary: bool = False
    evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.id:
            raise ScoreError("invalid_criterion", "评分项 ID 不能为空")
        for name, value in (
            ("max_score", self.max_score),
            ("score", self.score),
            ("score_low", self.score_low),
            ("score_high", self.score_high),
        ):
            if value is None:
                continue
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ScoreError("invalid_number", f"{self.id} 的 {name} 必须是数值")
            if not math.isfinite(float(value)):
                raise ScoreError("non_finite_score", f"{self.id} 的 {name} 不是有限数值")
            if value < 0:
                raise ScoreError("negative_score", f"{self.id} 的 {name} 不能为负")
        if self.kind not in ("objective", "subjective"):
            raise ScoreError("invalid_kind", f"{self.id} 的 kind 无效: {self.kind}")

    def bounds(self) -> tuple[Decimal | None, Decimal | None]:
        lo = self.score_low if self.score_low is not None else self.score
        hi = self.score_high if self.score_high is not None else self.score
        if lo is None and hi is None:
            return None, None
        if lo is None:
            lo = hi
        if hi is None:
            hi = lo
        dlo, dhi = Decimal(str(lo)), Decimal(str(hi))
        if dhi < dlo:
            raise ScoreError("invalid_range", f"{self.id} 的分数区间上下界颠倒")
        return dlo, dhi


@dataclass(frozen=True)
class GroupRule:
    """分组规则。mode: sum（累加后封顶）/ max（取最高）/ mutex（互斥取一项）。"""

    group_id: str
    mode: str = "sum"
    cap: float | None = None
    members: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.mode not in ("sum", "max", "mutex"):
            raise ScoreError("invalid_group_mode", f"分组 {self.group_id} 的 mode 无效")
        if self.cap is not None:
            if not isinstance(self.cap, (int, float)) or isinstance(self.cap, bool):
                raise ScoreError("invalid_cap", f"分组 {self.group_id} 的封顶必须是数值")
            if not math.isfinite(float(self.cap)) or self.cap < 0:
                raise ScoreError("invalid_cap", f"分组 {self.group_id} 的封顶无效")


INTERNAL_QUALITY_WEIGHTS: dict[str, int] = {
    "响应完整性": 20,
    "工程针对性": 15,
    "技术正确性及可施工性": 20,
    "图纸清单一致性": 10,
    "进度资源合理性": 10,
    "质量安全风险": 10,
    "图文表达": 10,
    "排版一致性": 5,
}


@dataclass
class ScoreReport:
    declared_total: float | None
    total_max: float
    certain_score: float
    conservative_low: float
    optimistic_high: float
    coverage: float
    unknown_ids: list[str]
    issues: list[dict] = field(default_factory=list)
    criteria: dict[str, dict] = field(default_factory=dict)
    precision: int = 2

    def as_dict(self) -> dict:
        return {
            "declared_total": self.declared_total,
            "total_max": self.total_max,
            "certain_score": self.certain_score,
            "conservative_low": self.conservative_low,
            "optimistic_high": self.optimistic_high,
            "coverage": self.coverage,
            "unknown_ids": self.unknown_ids,
            "issues": self.issues,
            "criteria": self.criteria,
            "precision": self.precision,
        }


def _q(value: Decimal, precision: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)


def score_criteria(
    criteria: list[Criterion],
    groups: list[GroupRule] | None = None,
    declared_total: float | None = None,
    precision: int = 2,
    total_tolerance: float = 0.005,
) -> ScoreReport:
    """汇总评分项；最高可达分按分组规则计算。"""
    if not criteria:
        raise ScoreError("empty_criteria", "评分项列表为空")
    if precision < 0 or precision > 6:
        raise ScoreError("invalid_precision", "precision 必须在 0..6 之间")
    if declared_total is not None and (
        not math.isfinite(float(declared_total)) or declared_total < 0
    ):
        raise ScoreError("invalid_declared_total", "声明总分必须是有限非负数")

    by_id: dict[str, Criterion] = {}
    for c in criteria:
        if c.id in by_id:
            raise ScoreError("duplicate_criterion", f"评分项 ID 重复: {c.id}")
        by_id[c.id] = c

    # 父子关系、环检测
    children: dict[str, list[str]] = {}
    for c in criteria:
        if c.parent_id:
            if c.parent_id not in by_id:
                raise ScoreError("unknown_parent", f"{c.id} 的父项不存在: {c.parent_id}")
            if c.parent_id == c.id:
                raise ScoreError("parent_cycle", f"{c.id} 的父项指向自身")
            children.setdefault(c.parent_id, []).append(c.id)
    for c in criteria:
        seen = {c.id}
        current = c
        while current.parent_id:
            parent_id = current.parent_id
            if parent_id in seen:
                raise ScoreError(
                    "parent_cycle", f"父子评分项存在环: {c.id}", {"cycle_at": parent_id}
                )
            seen.add(parent_id)
            current = by_id[parent_id]

    issues: list[dict] = []
    effective: list[Criterion] = []
    for c in criteria:
        has_children = c.id in children
        if has_children and not c.is_summary:
            issues.append(
                {
                    "code": "summary_parent_not_marked",
                    "severity": "error",
                    "criterion_id": c.id,
                    "message": "存在子评分项但未标记为汇总项",
                }
            )
        if has_children:
            child_max = sum(by_id[cid].max_score for cid in children[c.id])
            if abs(child_max - c.max_score) > total_tolerance:
                issues.append(
                    {
                        "code": "parent_child_max_mismatch",
                        "severity": "warning",
                        "criterion_id": c.id,
                        "parent_max": c.max_score,
                        "children_max": round(child_max, 6),
                        "message": "父项最高分与直接子项最高分合计不一致",
                    }
                )
            continue
        effective.append(c)
    effective_ids = {c.id for c in effective}
    if not effective:
        raise ScoreError("no_effective_criteria", "没有可计分的叶子评分项")

    bounds: dict[str, tuple[Decimal | None, Decimal | None]] = {}
    for c in effective:
        lo, hi = c.bounds()
        if lo is not None and lo > Decimal(str(c.max_score)):
            issues.append(
                {
                    "code": "score_exceeds_max",
                    "severity": "error",
                    "criterion_id": c.id,
                    "message": "评分值超过该评分项最高分",
                }
            )
        if hi is not None and hi > Decimal(str(c.max_score)):
            issues.append(
                {
                    "code": "score_exceeds_max",
                    "severity": "error",
                    "criterion_id": c.id,
                    "message": "评分区间上界超过该评分项最高分",
                }
            )
        bounds[c.id] = (lo, hi)

    # 分组解析：显式 group、互斥组、GroupRule.members
    group_rules: dict[str, GroupRule] = {}
    for g in groups or []:
        if g.group_id in group_rules:
            raise ScoreError("duplicate_group", f"分组规则重复: {g.group_id}")
        group_rules[g.group_id] = g

    group_of: dict[str, str] = {}
    for c in effective:
        if c.group and c.mutex_group:
            raise ScoreError(
                "conflicting_group_assignment",
                f"{c.id} 不能同时属于 group 与 mutex_group",
            )
        if c.group:
            group_of[c.id] = c.group
        elif c.mutex_group:
            gid = f"__mutex__{c.mutex_group}"
            group_of[c.id] = gid
            group_rules.setdefault(gid, GroupRule(group_id=gid, mode="mutex"))
    for rule in group_rules.values():
        for mid in rule.members:
            if mid not in by_id:
                raise ScoreError(
                    "unknown_group_member",
                    f"分组 {rule.group_id} 引用了不存在的评分项: {mid}",
                )
            if mid not in effective_ids:
                raise ScoreError(
                    "group_member_not_effective",
                    f"分组 {rule.group_id} 的成员 {mid} 是父项/汇总项，不能直接计分",
                )
            if mid in group_of and group_of[mid] != rule.group_id:
                issues.append(
                    {
                        "code": "conflicting_group_assignment",
                        "severity": "error",
                        "criterion_id": mid,
                        "group": rule.group_id,
                        "message": "评分项同时被分配到不同分组",
                    }
                )
            group_of[mid] = rule.group_id

    grouped: dict[str, list[Criterion]] = {}
    ungrouped: list[Criterion] = []
    for c in effective:
        gid = group_of.get(c.id)
        if gid:
            grouped.setdefault(gid, []).append(c)
        else:
            ungrouped.append(c)
    for gid, members in grouped.items():
        if not members:
            issues.append(
                {
                    "code": "empty_group",
                    "severity": "error",
                    "group": gid,
                    "message": "分组规则没有可计分成员",
                }
            )

    def group_max(members: list[Criterion], rule: GroupRule) -> Decimal:
        caps = Decimal(str(rule.cap)) if rule.cap is not None else None
        if rule.mode == "sum":
            value = sum((Decimal(str(c.max_score)) for c in members), Decimal(0))
        else:
            value = max((Decimal(str(c.max_score)) for c in members), default=Decimal(0))
        return min(value, caps) if caps is not None else value

    total_max_d = sum(
        (Decimal(str(c.max_score)) for c in ungrouped), Decimal(0)
    ) + sum(
        (
            group_max(members, group_rules.get(gid) or GroupRule(group_id=gid))
            for gid, members in grouped.items()
        ),
        Decimal(0),
    )
    total_max = _q(total_max_d, precision)
    if declared_total is not None:
        declared_d = Decimal(str(declared_total))
        if abs(declared_d - total_max_d) > Decimal(str(total_tolerance)):
            issues.append(
                {
                    "code": "total_mismatch",
                    "severity": "blocker",
                    "declared_total": declared_total,
                    "computed_total_max": float(total_max),
                    "message": "规则约束下的最高可达分与原始评分表总分不一致",
                }
            )

    # 互斥计分冲突（已给分/区间）
    for gid, members in grouped.items():
        rule = group_rules.get(gid) or GroupRule(group_id=gid)
        if rule.mode != "mutex":
            continue
        selected = [
            c.id for c in members if bounds[c.id][1] is not None and bounds[c.id][1] > 0
        ]
        if len(selected) > 1:
            issues.append(
                {
                    "code": "mutex_violation",
                    "severity": "error",
                    "group": gid,
                    "criteria": selected,
                    "message": "互斥评分组同时选择了多个计分项",
                }
            )

    def aggregate(members: list[Criterion]) -> tuple[Decimal, Decimal, Decimal]:
        known = Decimal(0)
        low = Decimal(0)
        high = Decimal(0)
        for c in members:
            lo, hi = bounds[c.id]
            if lo is None or hi is None:
                high += Decimal(str(c.max_score))
                continue
            high += hi
            low += lo
            known += lo
        return known, low, high

    agg_known = agg_low = agg_high = Decimal(0)
    unknown_ids: list[str] = []
    detail: dict[str, dict] = {}
    known_max_d = Decimal(0)

    for c in effective:
        lo, hi = bounds[c.id]
        if lo is None:
            unknown_ids.append(c.id)
        detail[c.id] = {
            "max_score": c.max_score,
            "kind": c.kind,
            "score_low": None if lo is None else float(lo),
            "score_high": None if hi is None else float(hi),
            "group": group_of.get(c.id),
            "mutex_group": c.mutex_group,
            "parent_id": c.parent_id,
            "evidence_ids": list(c.evidence_ids),
            "status": "unknown" if lo is None else "scored",
        }

    for c in ungrouped:
        k, lo, hi = aggregate([c])
        agg_known += k
        agg_low += lo
        agg_high += hi
        if bounds[c.id][0] is not None:
            known_max_d += Decimal(str(c.max_score))

    for gid, members in grouped.items():
        rule = group_rules.get(gid) or GroupRule(group_id=gid)
        k, lo, hi = aggregate(members)
        if rule.mode in ("max", "mutex"):
            selected = [
                c for c in members
                if bounds[c.id][1] is not None and bounds[c.id][1] > 0
            ]
            pool = selected or members
            k = max((bounds[c.id][0] or Decimal(0)) for c in pool)
            lo = max((bounds[c.id][0] or Decimal(0)) for c in pool)
            hi = max(
                (
                    bounds[c.id][1]
                    if bounds[c.id][1] is not None
                    else Decimal(str(c.max_score))
                )
                for c in pool
            )
        if rule.cap is not None:
            cap = Decimal(str(rule.cap))
            if k > cap or lo > cap or hi > cap:
                issues.append(
                    {
                        "code": "group_cap_applied",
                        "severity": "info",
                        "group": gid,
                        "cap": rule.cap,
                        "message": "分组得分超过封顶值，已按封顶计",
                    }
                )
            k, lo, hi = min(k, cap), min(lo, cap), min(hi, cap)
        detail.setdefault("_groups", {})[gid] = {
            "mode": rule.mode,
            "cap": rule.cap,
            "members": [c.id for c in members],
            "max_score": float(group_max(members, rule)),
            "known": float(k),
            "low": float(lo),
            "high": float(hi),
        }
        agg_known += k
        agg_low += lo
        agg_high += hi
        # 已知计分项对最高可达分的贡献
        known_members = [c for c in members if bounds[c.id][0] is not None]
        if known_members:
            if rule.mode == "sum":
                km = sum((Decimal(str(c.max_score)) for c in known_members), Decimal(0))
            else:
                km = max(Decimal(str(c.max_score)) for c in known_members)
            if rule.cap is not None:
                km = min(km, Decimal(str(rule.cap)))
            known_max_d += km

    coverage = (
        float(min(Decimal(1), known_max_d / total_max_d)) if total_max_d > 0 else 0.0
    )

    return ScoreReport(
        declared_total=declared_total,
        total_max=float(_q(total_max, precision)),
        certain_score=float(_q(agg_known, precision)),
        conservative_low=float(_q(agg_low, precision)),
        optimistic_high=float(_q(agg_high, precision)),
        coverage=round(coverage, 4),
        unknown_ids=unknown_ids,
        issues=issues,
        criteria=detail,
        precision=precision,
    )
