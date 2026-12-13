"""关键路径法（CPM）计算核心。

Phase 0 PoC 范围：
- 活动网络：FS / SS / FF / SF 四种逻辑关系与时距（整数工作日）
- 拓扑排序与循环依赖检测
- 前推/后推，ES/EF/LS/LF，总时差、自由时差、关键活动
- 悬空依赖、重复依赖、负时差等问题显式报告

当前明确限制（不得在文档中宣称已支持）：
- 不处理多日历、非工作日历、资源平衡（Phase 3）
- 时间单位为整数工作日，不使用日历日期
- 不自动压缩工期
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

DEPENDENCY_TYPES = ("FS", "SS", "FF", "SF")


class CPMError(ValueError):
    """CPM 输入无效或网络不可计算。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class DependencyType(str, Enum):
    FS = "FS"
    SS = "SS"
    FF = "FF"
    SF = "SF"


@dataclass(frozen=True)
class Dependency:
    """前置关系。lag 为整数工作日，可为零或负值（负值为提前量）。"""

    predecessor_id: str
    type: DependencyType = DependencyType.FS
    lag: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.type, DependencyType):
            object.__setattr__(self, "type", DependencyType(self.type))
        if not isinstance(self.lag, int) or isinstance(self.lag, bool):
            raise CPMError(
                "invalid_lag", f"时距必须为整数工作日: {self.predecessor_id} lag={self.lag!r}"
            )


@dataclass(frozen=True)
class Activity:
    """一个计划活动。duration 为整数工作日，里程碑为 0。

    ``calendar_id`` 仅记录活动登记的日历引用：单日历 CPM 忽略该字段，
    多日历排程（planning/multi_calendar.py）按此字段分组。
    """

    id: str
    duration: int
    name: str = ""
    predecessors: tuple[Dependency, ...] = ()
    milestone: bool = False
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise CPMError("invalid_activity_id", "活动 ID 不能为空")
        if not isinstance(self.duration, int) or isinstance(self.duration, bool):
            raise CPMError("invalid_duration", f"工期必须为整数工作日: {self.id}")
        if self.duration < 0:
            raise CPMError("invalid_duration", f"工期不能为负: {self.id}={self.duration}")
        if self.milestone and self.duration != 0:
            raise CPMError("invalid_milestone", f"里程碑工期必须为 0: {self.id}")
        if self.calendar_id is not None:
            if not isinstance(self.calendar_id, str) or not self.calendar_id.strip():
                raise CPMError(
                    "invalid_calendar_id", f"活动日历 ID 必须为非空字符串: {self.id}"
                )
            object.__setattr__(self, "calendar_id", self.calendar_id.strip())


@dataclass
class ActivityTimes:
    id: str
    name: str
    duration: int
    milestone: bool
    es: int
    ef: int
    ls: int
    lf: int
    total_float: int
    free_float: int
    critical: bool

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "duration": self.duration,
            "milestone": self.milestone,
            "es": self.es,
            "ef": self.ef,
            "ls": self.ls,
            "lf": self.lf,
            "total_float": self.total_float,
            "free_float": self.free_float,
            "critical": self.critical,
        }


@dataclass
class CPMResult:
    project_duration: int
    activities: dict[str, ActivityTimes]
    critical_activities: list[str]
    issues: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "project_duration": self.project_duration,
            "activities": {k: v.as_dict() for k, v in self.activities.items()},
            "critical_activities": self.critical_activities,
            "issues": self.issues,
        }


def _topological_order(
    activities: dict[str, Activity], preds: dict[str, list[Dependency]]
) -> list[str]:
    indegree = {aid: len(preds[aid]) for aid in activities}
    # 去重后的后继表；重复依赖在 validate 阶段已处理
    successors: dict[str, list[str]] = {aid: [] for aid in activities}
    for aid, deps in preds.items():
        for dep in deps:
            successors[dep.predecessor_id].append(aid)

    queue = sorted([aid for aid, deg in indegree.items() if deg == 0])
    order: list[str] = []
    while queue:
        node = queue.pop(0)
        order.append(node)
        for succ in successors[node]:
            indegree[succ] -= 1
            if indegree[succ] == 0:
                queue.append(succ)
        queue.sort()
    if len(order) != len(activities):
        remaining = sorted(set(activities) - set(order))
        raise CPMError(
            "cycle_detected",
            "活动网络存在循环依赖，无法计算",
            {"activities": remaining},
        )
    return order


def _validate(activities: dict[str, Activity]) -> dict[str, list[Dependency]]:
    preds: dict[str, list[Dependency]] = {}
    for aid, act in activities.items():
        seen: set[tuple[str, str]] = set()
        deps: list[Dependency] = []
        for dep in act.predecessors:
            if dep.predecessor_id == aid:
                raise CPMError("self_dependency", f"活动不能依赖自身: {aid}")
            if dep.predecessor_id not in activities:
                raise CPMError(
                    "unknown_predecessor",
                    f"活动 {aid} 的前置活动不存在: {dep.predecessor_id}",
                )
            key = (dep.predecessor_id, dep.type.value)
            if key in seen:
                raise CPMError(
                    "duplicate_dependency",
                    f"活动 {aid} 存在重复前置关系: {dep.predecessor_id} {dep.type.value}",
                )
            seen.add(key)
            deps.append(dep)
        preds[aid] = deps
    return preds


def compute_cpm(activities: list[Activity]) -> CPMResult:
    """计算 CPM，返回各活动时间参数与关键活动。

    抛出的 CPMError 带稳定 code，便于 CLI 与测试断言。
    """
    if not activities:
        raise CPMError("empty_network", "活动列表为空")

    by_id: dict[str, Activity] = {}
    for act in activities:
        if act.id in by_id:
            raise CPMError("duplicate_activity_id", f"活动 ID 重复: {act.id}")
        by_id[act.id] = act

    preds = _validate(by_id)
    order = _topological_order(by_id, preds)

    es: dict[str, int] = {}
    ef: dict[str, int] = {}
    for aid in order:
        act = by_id[aid]
        start = 0
        for dep in preds[aid]:
            p = by_id[dep.predecessor_id]
            if dep.type is DependencyType.FS:
                required = ef[p.id] + dep.lag
            elif dep.type is DependencyType.SS:
                required = es[p.id] + dep.lag
            elif dep.type is DependencyType.FF:
                required = ef[p.id] + dep.lag - act.duration
            else:  # SF
                required = es[p.id] + dep.lag - act.duration
            start = max(start, required)
        es[aid] = start
        ef[aid] = start + act.duration

    project_duration = max(ef.values())

    ls: dict[str, int] = {}
    lf: dict[str, int] = {}
    for aid in reversed(order):
        act = by_id[aid]
        finish = project_duration
        for succ_id in by_id:
            for dep in preds[succ_id]:
                if dep.predecessor_id != aid:
                    continue
                s = by_id[succ_id]
                if dep.type is DependencyType.FS:
                    bound = ls[succ_id] - dep.lag
                elif dep.type is DependencyType.SS:
                    bound = ls[succ_id] - dep.lag
                elif dep.type is DependencyType.FF:
                    bound = lf[succ_id] - dep.lag
                else:  # SF
                    bound = lf[succ_id] - dep.lag
                if dep.type in (DependencyType.FS, DependencyType.FF):
                    finish = min(finish, bound)
                else:
                    # SS/SF 约束的是开始时间，换算为对本活动完成时间的上界
                    finish = min(finish, bound + act.duration)
        lf[aid] = finish
        ls[aid] = finish - act.duration

    issues: list[dict] = []
    successors: dict[str, list[tuple[str, Dependency]]] = {aid: [] for aid in by_id}
    for succ_id, deps in preds.items():
        for dep in deps:
            successors[dep.predecessor_id].append((succ_id, dep))

    times: dict[str, ActivityTimes] = {}
    for aid in order:
        act = by_id[aid]
        total_float = ls[aid] - es[aid]
        # 所有活动都受项目完工日限制，SS、SF 等关系可能允许前置晚于后继完成。
        free_float = project_duration - ef[aid]
        if successors[aid]:
            successor_slack = min(
                # FS/SS 约束紧后开始；FF/SF 约束紧后完成
                (
                    es[succ_id] - (ef[aid] + dep.lag)
                    if dep.type is DependencyType.FS
                    else es[succ_id] - (es[aid] + dep.lag)
                    if dep.type is DependencyType.SS
                    else ef[succ_id] - (ef[aid] + dep.lag)
                    if dep.type is DependencyType.FF
                    else ef[succ_id] - (es[aid] + dep.lag)
                )
                for succ_id, dep in successors[aid]
            )
            free_float = min(free_float, successor_slack)

        if total_float < 0:
            issues.append(
                {
                    "code": "negative_total_float",
                    "severity": "error",
                    "activity_id": aid,
                    "total_float": total_float,
                    "message": "总时差为负，网络或时距约束不一致",
                }
            )
        if free_float < 0:
            issues.append(
                {
                    "code": "negative_free_float",
                    "severity": "error",
                    "activity_id": aid,
                    "free_float": free_float,
                    "message": "自由时差为负，前后活动时间约束冲突",
                }
            )
        times[aid] = ActivityTimes(
            id=aid,
            name=act.name,
            duration=act.duration,
            milestone=act.milestone,
            es=es[aid],
            ef=ef[aid],
            ls=ls[aid],
            lf=lf[aid],
            total_float=total_float,
            free_float=free_float,
            critical=total_float == 0,
        )

    critical = [aid for aid in order if times[aid].critical]
    if len(critical) > 1:
        # 仅提示，不视为错误：多关键路径是合法结果
        issues.append(
            {
                "code": "multiple_critical_paths",
                "severity": "info",
                "activities": critical,
                "message": "存在多个总时差为 0 的活动，可能有多条关键路径",
            }
        )

    return CPMResult(
        project_duration=project_duration,
        activities=times,
        critical_activities=critical,
        issues=issues,
    )
