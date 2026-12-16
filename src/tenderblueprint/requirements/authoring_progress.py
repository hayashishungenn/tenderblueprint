"""流程步序状态（S105）：九步确认、驳回、断点续跑与输入变化失效。

步序形态借鉴 railwise-cn/tender-master（MIT，固定 SHA
``d294415de623e858182d60a1df50e36548e772d9``）九步流程，本实现自研：
``ingest → parse → baseline → scoring_outline → risk_ledger →
draft_chapters → merge → quality_review → typeset``，与
``workflow.state.STAGES`` 语义对齐（ingest/analysis/planning/
evaluation/typesetting 的本地中间步骤），不另建平行状态机。

状态语义只用 ``contracts.REVIEW_STATUSES`` 五值（unreviewed/
pending_review/verified/rejected/expired），禁止混入
``evaluation/review.TASK_STATUSES`` 的 approved；``verified``（确认推进）
必须带 ``reviewer``；驳回经 ``reject_step`` 进 ``rejected`` 并清空该步
及其全部下游确认（不删旧目录产物，置 downstream_stale）。跳步（未确认
前序直接确认后序）抛 ``step_skip``。

门禁：推进到 ``scoring_outline`` 之后任一步须先有本轮 outline 产物
且 ``outline_ready``，否则抛 ``outline_not_ready``，不得越 outline 步。

输入绑定：每步记录 ``input_digest``（由调用方传入，通常取评分目录
``input_digest``，后者已含 pending 与登记文件级摘要）；输入摘要变化时，
``invalidate_stale`` 把摘要不一致的已确认步级联置为 ``pending_review``
（失效待重做），不静默沿用旧确认。断点续跑仅当进度 current_digest 与
传入摘要一致；不一致由 ``resume_step`` 回退到 scoring_outline 步重建，
禁止续旧步。

落盘文件 ``analysis/authoring-progress.json``，经 ``atomic_write_json``
原子写；项目写路径走 ``ProjectLock``（复用补遗重放锁口径）。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from ..contracts import REVIEW_STATUSES, is_known
from ..skill.state import STEPS as SKILL_STEPS
from ..workflow.state import STAGES as WORKFLOW_STAGES
from ..workflow.state import ProjectLock, atomic_write_json, utc_now
from .addendum import _replay_lock

PROGRESS_REL = "analysis/authoring-progress.json"

# 九步序：索引即推进序，跳步判定以此为准（常量钉死，禁 9/10 步并存）。
STEPS = (
    "ingest",
    "parse",
    "baseline",
    "scoring_outline",
    "risk_ledger",
    "draft_chapters",
    "merge",
    "quality_review",
    "typeset",
)
assert len(STEPS) == 9, "S105 步序常量须恰为九步"
STEP_INDEX = {name: i for i, name in enumerate(STEPS)}

# 子步 → workflow.STAGES 粗阶段映射（只读对账，禁写子步名进 project-state stages 键）
STEP_STAGE_MAP = {
    "ingest": "ingest",
    "parse": "analysis",
    "baseline": "analysis",
    "scoring_outline": "analysis",
    "risk_ledger": "analysis",
    "draft_chapters": "planning",
    "merge": "evaluation",
    "quality_review": "review",
    "typeset": "typesetting",
}
assert set(STEP_STAGE_MAP.values()) <= set(WORKFLOW_STAGES), "子步映射须落在 STAGES 内"
assert set(STEP_STAGE_MAP) == set(STEPS), "映射须覆盖全部子步"

# 既有 Skill 一句话八步映射（只读对账，不替换上行九步确认语义；待复核裁决是否切换）：
# scoring_outline 为 outline_and_length 子产物，其余子步按语义归位。
SKILL_STEP_MAP = {
    "ingest": "input_registration",
    "parse": "effective_requirements",
    "baseline": "effective_requirements",
    "scoring_outline": "outline_and_length",
    "risk_ledger": "standard_check",
    "draft_chapters": "content_and_figures",
    "merge": "compile_review",
    "quality_review": "compile_review",
    "typeset": "delivery_record",
}
assert set(SKILL_STEP_MAP.values()) <= set(SKILL_STEPS), "Skill 映射须落在既有八步内"
assert set(SKILL_STEP_MAP) == set(STEPS), "Skill 映射须覆盖全部子步"

_DOWNSTREAM = {
    name: STEPS[i + 1:] for i, name in enumerate(STEPS)
}


class AuthoringProgressError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _blank_step(name: str) -> dict:
    return {
        "step": name,
        "stage": STEP_STAGE_MAP.get(name, ""),
        "skill_step": SKILL_STEP_MAP.get(name, ""),
        "status": "pending_review",
        "reviewer": "",
        "reviewed_at": None,
        "reject_reason": "",
        "input_digest": "",
        "artifact_path": "",
    }


def new_progress(project_id: str = "") -> dict:
    """空进度（九步全部 pending_review），供纯函数路径与项目路径共用。"""
    return {
        "format": "tenderblueprint-authoring-progress",
        "project_id": str(project_id or ""),
        "generated_at": utc_now(),
        "current_digest": "",
        "downstream_stale": False,
        "outline_ready": False,
        "steps": [_blank_step(name) for name in STEPS],
    }


def _require_step_name(step: str) -> str:
    name = str(step or "").strip()
    if name not in STEP_INDEX:
        raise AuthoringProgressError(
            "step_unknown", f"未知步骤 {name!r}；允许步骤: {list(STEPS)}"
        )
    return name


def _step_record(progress: dict, name: str) -> dict:
    for rec in progress.get("steps") or []:
        if isinstance(rec, dict) and rec.get("step") == name:
            return rec
    raise AuthoringProgressError("progress_invalid", f"进度缺少步骤记录: {name}")


def _check_progress_shape(progress: dict) -> None:
    if not isinstance(progress, dict):
        raise AuthoringProgressError("progress_invalid", "进度记录必须是对象")
    steps = progress.get("steps")
    if not isinstance(steps, list):
        raise AuthoringProgressError("progress_invalid", "进度 steps 必须是数组")
    names = [str(s.get("step") or "") for s in steps if isinstance(s, dict)]
    if len(names) != len(STEPS) or set(names) != set(STEPS):
        raise AuthoringProgressError(
            "progress_invalid", "进度 steps 须恰含九步齐全且无重复"
        )
    for rec in steps:
        if not isinstance(rec, dict):
            continue
        status = str(rec.get("status") or "")
        if not is_known(status, REVIEW_STATUSES):
            raise AuthoringProgressError(
                "progress_invalid",
                f"步骤 {rec.get('step')} 状态 {status!r} 不在 REVIEW_STATUSES 内（禁止混入 approved 等字典）",
            )


def _touch(progress: dict) -> dict:
    progress["generated_at"] = utc_now()
    return progress


def _reset_downstream(progress: dict, name: str) -> list[str]:
    """驳回/失效时重置 name 之后的全部已确认步，返回被重置步名。"""
    reset: list[str] = []
    for later in _DOWNSTREAM[name]:
        rec = _step_record(progress, later)
        if rec.get("status") == "verified":
            rec["status"] = "pending_review"
            rec["reviewer"] = ""
            rec["reviewed_at"] = None
            rec["input_digest"] = ""
            rec["artifact_path"] = ""
            reset.append(later)
    return reset


def _first_pending(progress: dict) -> str | None:
    for rec in progress.get("steps") or []:
        if isinstance(rec, dict) and rec.get("status") != "verified":
            return str(rec.get("step") or "")
    return None


def resume_step(progress: dict, *, current_digest: str = "") -> str | None:
    """断点续跑入口：返回第一个未确认步（全部确认返回 None）。

    传入 ``current_digest`` 且与进度 ``current_digest`` 不一致时，
    回退到 scoring_outline 步重建，禁止续旧步（失效语义见
    ``invalidate_stale``，本函数只定位不改写）。
    """
    _check_progress_shape(progress)
    digest = str(current_digest or "").strip()
    if digest and str(progress.get("current_digest") or "") != digest:
        return "scoring_outline"
    return _first_pending(progress)


def confirm_step(
    progress: dict,
    step: str,
    *,
    reviewer: str = "",
    input_digest: str = "",
    artifact_path: str = "",
    synthetic: bool = False,
    outline_ready: bool | None = None,
) -> dict:
    """确认一步推进：须带 reviewer 且全部前序已 verified，否则抛错阻断。

    确认时绑定当次 ``input_digest``（缺省沿用进度 ``current_digest``）。
    outline 真源（钉死）：进度 ``outline_ready`` 仅为本地缓存，真源是
    目录文件的 ``summary.outline_ready``；确认 ``scoring_outline`` 步时
    必须显式传入 ``outline_ready=True``（调用方以目录核验结果为准），
    未传或 False 均抛 ``outline_not_ready``，禁止以确认动作自证就绪。
    本步确认成功后才把该核验结果同步进进度缓存。
    重复确认语义（钉死）：同一 reviewer 且 digest、artifact_path 均不变
    时幂等返回；三者任一变化（换 reviewer、改 digest、改 artifact_path）
    更新本步后级联重置全部下游已确认步至 pending_review 并清空确认
    字段，下游不得以旧 reviewer、旧 digest 保持 verified；resume 回退
    到最早失效步。与 ``invalidate_stale`` 共用同一级联口径。
    """
    _check_progress_shape(progress)
    name = _require_step_name(step)
    reviewer_text = str(reviewer or "").strip()
    if not reviewer_text:
        raise AuthoringProgressError(
            "reviewer_required", f"{name} 确认推进必须提供 reviewer"
        )
    if synthetic:
        raise AuthoringProgressError(
            "synthetic_not_confirmable",
            f"{name} 合成确认不认作正式确认（synthetic=true），须真实 reviewer 复核后推进",
        )
    idx = STEP_INDEX[name]
    # outline 步本身：真源在目录文件，禁止本地自证
    if name == "scoring_outline" and outline_ready is not True:
        raise AuthoringProgressError(
            "outline_not_ready",
            "门禁阻断：确认 scoring_outline 须显式传入 outline_ready=True"
            "（真源为目录文件 summary.outline_ready，进度布尔仅缓存）",
            {"step": name},
        )
    outline_idx = STEP_INDEX["scoring_outline"]
    # outline 门禁：越过 scoring_outline 的推进须本轮 outline_ready
    if idx > outline_idx:
        outline_rec = _step_record(progress, "scoring_outline")
        if outline_rec.get("status") != "verified" or not progress.get("outline_ready"):
            raise AuthoringProgressError(
                "outline_not_ready",
                f"门禁阻断：{name} 位于 scoring_outline 之后，须 outline 步 verified 且 outline_ready=true",
                {"step": name},
            )
    if progress.get("downstream_stale") and idx > outline_idx:
        raise AuthoringProgressError(
            "outline_not_ready",
            f"门禁阻断：下游已标 downstream_stale，{name} 不得推进，须重算目录并重确认"
        )
    for prev in STEPS[:idx]:
        prev_rec = _step_record(progress, prev)
        if prev_rec.get("status") != "verified":
            raise AuthoringProgressError(
                "step_skip",
                f"跳步阻断：{name} 的前序 {prev} 未确认（状态 {prev_rec.get('status')!r}）",
                {"step": name, "unfinished": prev},
            )
    rec = _step_record(progress, name)
    digest = str(input_digest or "").strip() or str(progress.get("current_digest") or "")
    if rec.get("status") == "verified":
        unchanged = (
            rec.get("reviewer") == reviewer_text
            and (not digest or rec.get("input_digest") == digest)
            and (not artifact_path or rec.get("artifact_path") == str(artifact_path))
        )
        if unchanged:
            return progress
        rec["reviewer"] = reviewer_text
        rec["reviewed_at"] = utc_now()
        if digest:
            rec["input_digest"] = digest
        if artifact_path:
            rec["artifact_path"] = str(artifact_path)
        reset = _reset_downstream(progress, name)
        for later in reset:
            later_rec = _step_record(progress, later)
            later_rec["reject_reason"] = f"上游 {name} 重确认变更，级联失效待重做"
        return _touch(progress)
    rec["status"] = "verified"
    rec["reviewer"] = reviewer_text
    rec["reviewed_at"] = utc_now()
    rec["reject_reason"] = ""
    rec["input_digest"] = digest
    rec["artifact_path"] = str(artifact_path or "")
    if name == "scoring_outline":
        # 同步目录核验结果进本地缓存（真源仍在目录文件，非自证）
        progress["outline_ready"] = True
        progress["downstream_stale"] = False
        if digest:
            progress["current_digest"] = digest
    return _touch(progress)


def reject_step(progress: dict, step: str, *, reason: str = "") -> dict:
    """驳回一步：该步进 rejected（须带理由），并级联重置全部下游确认。"""
    _check_progress_shape(progress)
    name = _require_step_name(step)
    reason_text = str(reason or "").strip()
    if not reason_text:
        raise AuthoringProgressError(
            "reject_reason_required", f"{name} 驳回必须提供 reason"
        )
    rec = _step_record(progress, name)
    rec["status"] = "rejected"
    rec["reviewer"] = ""
    rec["reviewed_at"] = utc_now()
    rec["reject_reason"] = reason_text
    rec["input_digest"] = ""
    rec["artifact_path"] = ""
    _reset_downstream(progress, name)
    # 驳回不删旧目录产物，但置 downstream_stale 并阻止越 outline 推进
    progress["downstream_stale"] = True
    if STEP_INDEX[name] <= STEP_INDEX["scoring_outline"]:
        progress["outline_ready"] = False
    return _touch(progress)


def invalidate_stale(
    progress: dict, *, current_digest: str, reason: str = ""
) -> dict:
    """输入变化失效：摘要与已确认步绑定的 digest 不一致时级联失效。

    ``current_digest`` 为当前输入摘要（评分目录 input_digest）。最早的
    摘要不一致已确认步及其全部下游一并回退 pending_review，返回更新后
    的进度；无变化时原样返回（仅刷新时间戳的副本不写盘）。摘要为空
    时无法证明一致性，全部已确认步失效（fail-closed）。
    """
    _check_progress_shape(progress)
    digest = str(current_digest or "").strip()
    progress = copy.deepcopy(progress)
    progress["current_digest"] = digest
    reason_text = str(reason or "输入摘要变化，下游确认失效待重做")
    changed = False
    for name in STEPS:
        rec = _step_record(progress, name)
        if rec.get("status") != "verified":
            continue
        bound = str(rec.get("input_digest") or "")
        if not bound or bound != digest:
            rec["status"] = "pending_review"
            rec["reviewer"] = ""
            rec["reviewed_at"] = None
            rec["reject_reason"] = reason_text
            rec["input_digest"] = ""
            rec["artifact_path"] = ""
            _reset_downstream(progress, name)
            changed = True
            break
    if changed:
        _touch(progress)
    return progress


def progress_summary(progress: dict) -> dict:
    _check_progress_shape(progress)
    counts = {status: 0 for status in REVIEW_STATUSES}
    for rec in progress.get("steps") or []:
        status = str(rec.get("status") or "")
        if is_known(status, REVIEW_STATUSES):
            counts[status] += 1
    resume = _first_pending(progress)
    done = counts.get("verified", 0) == len(STEPS)
    return {
        "verified": counts.get("verified", 0),
        "pending_review": counts.get("pending_review", 0),
        "rejected": counts.get("rejected", 0),
        "resume_step": resume,
        "completed": done,
        "current_digest": str(progress.get("current_digest") or ""),
    }


# ---------------------------------------------------------------------------
# 项目级落盘（原子写 + 项目锁，复用补遗重放锁口径）
# ---------------------------------------------------------------------------

def load_progress(project_dir: Path, *, allow_new: bool = True) -> dict | None:
    """加载进度；文件损坏抛 progress_invalid，禁静默新建覆盖。

    allow_new=True（默认）时仅文件缺失返回 None，由调用方新建；
    文件存在但结构损坏一律抛错，不静默覆盖留痕断点。
    """
    root = Path(project_dir).expanduser().resolve()
    path = root / PROGRESS_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AuthoringProgressError(
            "progress_invalid_json", f"流程进度解析失败: {exc}"
        ) from exc
    _check_progress_shape(data)
    return data


def _project_id_of(root: Path) -> str:
    from ..workflow.state import load_state
    try:
        return str(load_state(root).get("project_id") or "")
    except Exception:  # noqa: BLE001 - 无状态文件时进度仍可独立落盘
        return ""


def _load_or_new(root: Path) -> dict:
    existing = load_progress(root)
    if existing is not None:
        return existing
    return new_progress(_project_id_of(root))


def save_progress(project_dir: Path, progress: dict, *, _lock: ProjectLock | None = None) -> dict:
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "authoring-progress", _lock) as lock:
        _check_progress_shape(progress)
        saved = copy.deepcopy(progress)
        if not saved.get("project_id"):
            saved["project_id"] = _project_id_of(lock.root)
        atomic_write_json(lock.root / PROGRESS_REL, saved)
        return saved


def confirm_step_in_project(
    project_dir: Path,
    step: str,
    *,
    reviewer: str = "",
    input_digest: str = "",
    artifact_path: str = "",
    outline_ready: bool | None = None,
    _lock: ProjectLock | None = None,
) -> dict:
    """项目级确认一步：加载（或新建）进度 → confirm → 原子落盘。

    确认 scoring_outline 时 outline_ready 缺省由目录文件
    summary.outline_ready 核验；显式传 False 仍阻断，禁自证。
    """
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "authoring-progress", _lock) as lock:
        progress = _load_or_new(lock.root)
        ready = outline_ready
        if str(step or "").strip() == "scoring_outline" and ready is None:
            ready = _outline_ready_from_file(lock.root)
        updated = confirm_step(
            progress, step, reviewer=reviewer,
            input_digest=input_digest, artifact_path=artifact_path,
            outline_ready=ready,
        )
        atomic_write_json(lock.root / PROGRESS_REL, copy.deepcopy(updated))
        return updated


def _outline_ready_from_file(root: Path) -> bool | None:
    path = root / "analysis" / "scoring-outline.json"
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    summary = doc.get("summary") if isinstance(doc, dict) else None
    if isinstance(summary, dict):
        return summary.get("outline_ready") is True
    return doc.get("summary", {}).get("outline_ready") is True if isinstance(doc, dict) else None


def reject_step_in_project(
    project_dir: Path, step: str, *, reason: str = "", _lock: ProjectLock | None = None
) -> dict:
    """项目级驳回一步：加载（或新建）进度 → reject → 原子落盘。"""
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "authoring-progress", _lock) as lock:
        progress = _load_or_new(lock.root)
        updated = reject_step(progress, step, reason=reason)
        atomic_write_json(lock.root / PROGRESS_REL, copy.deepcopy(updated))
        return updated


def invalidate_in_project(
    project_dir: Path, *, current_digest: str, reason: str = "", _lock: ProjectLock | None = None
) -> dict:
    """项目级输入失效：加载进度 → 失效级联 → 原子落盘（无变化也落盘以留痕）。"""
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "authoring-progress", _lock) as lock:
        progress = _load_or_new(lock.root)
        updated = invalidate_stale(progress, current_digest=current_digest, reason=reason)
        atomic_write_json(lock.root / PROGRESS_REL, copy.deepcopy(updated))
        return updated


__all__ = [
    "PROGRESS_REL",
    "STEP_INDEX",
    "STEP_STAGE_MAP",
    "STEPS",
    "AuthoringProgressError",
    "confirm_step",
    "confirm_step_in_project",
    "invalidate_in_project",
    "invalidate_stale",
    "load_progress",
    "new_progress",
    "progress_summary",
    "reject_step",
    "reject_step_in_project",
    "resume_step",
    "save_progress",
]
