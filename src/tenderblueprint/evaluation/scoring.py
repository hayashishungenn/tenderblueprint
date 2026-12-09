"""招标技术标模拟评分与内部质量评分汇总。

设计约束（任务书 §16）：
- 使用招标文件原始分制，不擅自换算为 100 分
- 父子评分项不得重复加总
- 分组封顶、互斥、取最高值规则显式建模
- 未知分数既不按满分也不按零分计入确定性总分；同时给出保守下界与乐观上界
- 总分与原始评分表不一致时列为阻塞问题
- 所有舍入使用显式精度与 ROUND_HALF_UP
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


class ScoreError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass(frozen=True)
class Criterion:
    """评分项。

    score_low/score_high 表示模拟分区间；精确分请令两者相等或使用 score。
    max_score 为该评分项最高分；kind: objective（客观可复算）/ subjective（主观）。
    mutex_group 表示同一组内只能选择一项计分；group 用于封顶或取最高规则。
    parent_id 指向父项；父项作为汇总项时不参与重复加总。
    """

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
            if value is not None and value < 0:
                raise ScoreError("negative_score", f"{self.id} 的 {name} 不能为负")
        if self.kind not in ("objective", "subjective"):
            raise ScoreError("invalid_kind", f"{self.id} 的 kind 无效: {self.kind}")

    def bounds(self) -> tuple[Decimal | None, Decimal | None]:
        """返回 (低值, 高值)；未知返回 (None, None)。"""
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
        if self.cap is not None and self.cap < 0:
            raise ScoreError("invalid_cap", f"分组 {self.group_id} 的封顶不能为负")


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
    quantum = Decimal(1).scaleb(-precision)
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _dec(value: float | Decimal | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:  # pragma: no cover - 输入已由 dataclass 限制
        raise ScoreError("invalid_number", f"无法解析数值: {value!r}") from exc


def score_criteria(
    criteria: list[Criterion],
    groups: list[GroupRule] | None = None,
    declared_total: float | None = None,
    precision: int = 2,
    total_tolerance: float = 0.005,
) -> ScoreReport:
    """汇总评分项，返回确定性值、保守下界、乐观上界、覆盖率与问题列表。"""
    if not criteria:
        raise ScoreError("empty_criteria", "评分项列表为空")
    if precision < 0 or precision > 6:
        raise ScoreError("invalid_precision", "precision 必须在 0..6 之间")

    by_id: dict[str, Criterion] = {}
    for c in criteria:
        if c.id in by_id:
            raise ScoreError("duplicate_criterion", f"评分项 ID 重复: {c.id}")
        by_id[c.id] = c

    issues: list[dict] = []
    children: dict[str, list[str]] = {}
    for c in criteria:
        if c.parent_id:
            if c.parent_id not in by_id:
                raise ScoreError("unknown_parent", f"{c.id} 的父项不存在: {c.parent_id}")
            children.setdefault(c.parent_id, []).append(c.id)

    # 有效评分项：叶子项；汇总父项本身不重复计分
    effective: list[Criterion] = []
    for c in criteria:
        has_children = c.id in children
        if has_children and not c.is_summary:
            issues.append(
                {
                    "code": "summary_parent_not_marked",
                    "severity": "error",
                    "criterion_id": c.id,
                    "message": "存在子评分项但未标记为汇总项，存在重复加总风险",
                }
            )
        if has_children:
            child_max = sum(
                (by_id[cid].max_score for cid in children[c.id]), start=0.0
            )
            if abs(child_max - c.max_score) > total_tolerance:
                issues.append(
                    {
                        "code": "parent_child_max_mismatch",
                        "severity": "warning",
                        "criterion_id": c.id,
                        "parent_max": c.max_score,
                        "children_max": round(child_max, 6),
                        "message": "父项最高分与子项最高分合计不一致",
                    }
                )
            continue
        effective.append(c)

    # 每个有效项的分值上下界
    bounds: dict[str, tuple[Decimal | None, Decimal | None]] = {}
    for c in effective:
        lo, hi = c.bounds()
        if lo is not None and lo > Decimal(str(c.max_score)):
            issues.append(
                {
                    "code": "score_exceeds_max",
                    "severity": "error",
                    "criterion_id": c.id,
                    "score": float(lo),
                    "max_score": c.max_score,
                    "message": "评分值超过该评分项最高分",
                }
            )
        if hi is not None and hi > Decimal(str(c.max_score)):
            issues.append(
                {
                    "code": "score_exceeds_max",
                    "severity": "error",
                    "criterion_id": c.id,
                    "score": float(hi),
                    "max_score": c.max_score,
                    "message": "评分区间上界超过该评分项最高分",
                }
            )
        bounds[c.id] = (lo, hi)

    # 以排除父项后的有效项计算最高分
    total_max_d = sum((Decimal(str(c.max_score)) for c in effective), Decimal(0))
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
                    "message": "评分项最高分合计与原始评分表总分不一致，需核对补遗与层级",
                }
            )

    # 互斥组：按 criterion.mutex_group 聚合
    mutex_selected: dict[str, list[str]] = {}
    for c in effective:
        if c.mutex_group:
            lo, hi = bounds[c.id]
            if hi is not None and hi > 0:
                mutex_selected.setdefault(c.mutex_group, []).append(c.id)
    for gid, ids in mutex_selected.items():
        if len(ids) > 1:
            issues.append(
                {
                    "code": "mutex_violation",
                    "severity": "error",
                    "group": gid,
                    "criteria": ids,
                    "message": "互斥评分组同时选择了多个计分项",
                }
            )

    group_rules: dict[str, GroupRule] = {}
    for g in groups or []:
        if g.group_id in group_rules:
            raise ScoreError("duplicate_group", f"分组规则重复: {g.group_id}")
        group_rules[g.group_id] = g
    for rule in group_rules.values():
        for mid in rule.members:
            if mid not in by_id:
                raise ScoreError(
                    "unknown_group_member",
                    f"分组 {rule.group_id} 引用了不存在的评分项: {mid}",
                )

    def aggregate(members: list[Criterion]) -> tuple[Decimal, Decimal, Decimal]:
        """返回 (确定值合计, 下界合计, 上界合计)，未知项不计入确定值与下界。"""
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
            if lo == hi:
                known += lo
            else:
                # 区间未知精确值：确定值取保守下界
                known += lo
        return known, low, high

    visited: set[str] = set()
    agg_known = agg_low = agg_high = Decimal(0)
    unknown_ids: list[str] = []
    detail: dict[str, dict] = {}

    for c in effective:
        lo, hi = bounds[c.id]
        if lo is None:
            unknown_ids.append(c.id)
        detail[c.id] = {
            "max_score": c.max_score,
            "kind": c.kind,
            "score_low": None if lo is None else float(lo),
            "score_high": None if hi is None else float(hi),
            "group": c.group,
            "mutex_group": c.mutex_group,
            "parent_id": c.parent_id,
            "evidence_ids": list(c.evidence_ids),
            "status": "unknown" if lo is None else "scored",
        }

    # 分组聚合；未声明分组的项按单项处理
    group_of: dict[str, str] = {}
    for c in effective:
        if c.group:
            group_of[c.id] = c.group
    for rule in group_rules.values():
        for mid in rule.members:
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

    for c in ungrouped:
        k, lo, hi = aggregate([c])
        agg_known += k
        agg_low += lo
        agg_high += hi

    for gid, members in grouped.items():
        rule = group_rules.get(gid) or GroupRule(group_id=gid, mode="sum")
        k, lo, hi = aggregate(members)
        if rule.mode == "sum":
            pass
        elif rule.mode in ("max", "mutex"):
            # 取已选成员中的最高值；未选时上界取组内最高可能分
            selected = [
                c
                for c in members
                if bounds[c.id][1] is not None and bounds[c.id][1] > 0
            ]
            if rule.mode == "mutex" and len(selected) > 1:
                issues.append(
                    {
                        "code": "group_mutex_violation",
                        "severity": "error",
                        "group": gid,
                        "criteria": [c.id for c in selected],
                        "message": "分组规则为互斥，但多个成员同时计分",
                    }
                )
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
            "known": float(k),
            "low": float(lo),
            "high": float(hi),
        }
        agg_known += k
        agg_low += lo
        agg_high += hi

    coverage = (
        float((total_max_d - sum(
            Decimal(str(by_id[cid].max_score)) for cid in unknown_ids
        )) / total_max_d)
        if total_max_d > 0
        else 0.0
    )
    # 含分组规则时用上界/最高分衡量覆盖率更稳妥，这里给出评分项层面的覆盖率
    coverage = max(0.0, min(1.0, coverage))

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
