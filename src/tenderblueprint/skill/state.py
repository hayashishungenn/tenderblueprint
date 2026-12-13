"""S48 分步状态、断点比较、局部失效与三方冲突（核心状态机）。

步骤顺序（固定）：
input_registration → effective_requirements → standard_check →
material_selection → outline_and_length → content_and_figures →
compile_review → delivery_record

摘要类别（``digests`` 键）：inputs / templates / rules / standards /
requirements / scoring / material_policy / page_limit。恢复时仅使
受影响步骤及下游失效；人工修改（``manual_edits``）原样保留并在报告中
列出供三方裁决；证据/签认按其绑定的摘要类别过期。
原子保存带上一版备份（``<state>.bak``）：写盘失败不触碰旧文件，
损坏的当前文件可通过 :func:`load_last_good` 找回上版。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

FORMAT_NAME = "tenderblueprint-s48-state"
FORMAT_VERSION = "1.0"

STEPS = (
    "input_registration",
    "effective_requirements",
    "standard_check",
    "material_selection",
    "outline_and_length",
    "content_and_figures",
    "compile_review",
    "delivery_record",
)
STEP_LABELS = {
    "input_registration": "输入登记",
    "effective_requirements": "有效要求",
    "standard_check": "标准核查",
    "material_selection": "素材选择",
    "outline_and_length": "目录与篇幅",
    "content_and_figures": "正文与图表",
    "compile_review": "编译复核",
    "delivery_record": "交付记录",
}
DIGEST_CATEGORIES = (
    "inputs", "templates", "rules", "standards",
    "requirements", "scoring", "material_policy", "page_limit",
)
# 类别 → 最早受影响步骤下标。
_CATEGORY_EARLIEST = {
    "inputs": 0,
    "requirements": 1,
    "rules": 1,
    "standards": 2,
    "scoring": 3,
    "material_policy": 3,
    "templates": 4,
    "page_limit": 4,
}


class SkillStateError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def digest_of(value: object) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def new_state(project_id: str, digests: dict | None = None) -> dict:
    full = {cat: None for cat in DIGEST_CATEGORIES}
    if digests:
        full.update({k: digests[k] for k in digests if k in full})
    return {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "project_id": str(project_id),
        "digests": full,
        "steps": {s: {"status": "pending", "outputs": []} for s in STEPS},
        "manual_edits": {},
        "evidence": [],
        "signoffs": [],
        "page_index": [],
        "failures": [],
        "formal_authorized": False,
    }


def _step(state: dict, step: str) -> dict:
    if step not in STEPS:
        raise SkillStateError("unknown_step", f"未知步骤: {step}", {"step": step})
    return state.setdefault("steps", {}).setdefault(step, {"status": "pending", "outputs": []})


def mark_completed(state: dict, step: str, outputs: list[str] | None = None, digests: dict | None = None) -> dict:
    entry = _step(state, step)
    entry["status"] = "completed"
    entry["outputs"] = list(outputs or entry.get("outputs") or [])
    if digests:
        for key, value in digests.items():
            if key in DIGEST_CATEGORIES:
                state.setdefault("digests", {})[key] = value
    return state


def record_failure(state: dict, step: str, code: str, message: str) -> dict:
    entry = _step(state, step)
    entry["status"] = "failed"
    affected = STEPS[STEPS.index(step):]
    for downstream in affected[1:]:
        item = _step(state, downstream)
        if item.get("status") == "completed":
            item["status"] = "stale"
    for signoff in state.get("signoffs") or []:
        if signoff.get("step") in affected and signoff.get("status") == "verified":
            signoff["status"] = "expired"
    state.setdefault("failures", []).append({"step": step, "code": code, "message": str(message)})
    return state


def register_evidence(state: dict, evidence_id: str, categories: list[str]) -> dict:
    state.setdefault("evidence", []).append(
        {"evidence_id": str(evidence_id), "categories": list(categories), "status": "verified"}
    )
    return state


def register_signoff(state: dict, signoff_id: str, step: str, categories: list[str]) -> dict:
    state.setdefault("signoffs", []).append(
        {"signoff_id": str(signoff_id), "step": step, "categories": list(categories), "status": "verified"}
    )
    return state


def set_page_index(state: dict, entries: list[dict]) -> dict:
    state["page_index"] = copy.deepcopy(entries)
    return state


def record_manual_edit(state: dict, step: str, content_digest: str, note: str = "") -> dict:
    _step(state, step)
    state.setdefault("manual_edits", {})[step] = {
        "digest": str(content_digest), "note": str(note), "preserved": True,
    }
    return state


def invalidate_affected(state: dict, changed: dict | list[str] | tuple[str, ...], reason: str = "") -> dict:
    """使受影响步骤及下游失效；保留人工修改，过期证据/签认并报告。"""
    if isinstance(changed, dict):
        categories = [k for k in changed if k in DIGEST_CATEGORIES]
        new_values = {k: changed[k] for k in categories}
    else:
        categories = [c for c in changed if c in DIGEST_CATEGORIES]
        new_values = {}
    if not categories:
        return {
            "invalidated_steps": [], "preserved_steps": list(STEPS),
            "expired_evidence_ids": [], "expired_signoff_ids": [],
            "stale_pages": [], "preserved_manual_edits": [],
            "resume_from": first_incomplete_step(state), "reason": reason,
            "changed_categories": [],
        }
    earliest = min(_CATEGORY_EARLIEST[c] for c in categories)
    affected = list(STEPS[earliest:])
    preserved = list(STEPS[:earliest])
    invalidated: list[str] = []
    for step in affected:
        entry = state.setdefault("steps", {}).get(step)
        if entry and entry.get("status") == "completed":
            entry["status"] = "stale"
            invalidated.append(step)
        elif entry and entry.get("status") == "failed":
            entry["status"] = "stale"
            invalidated.append(step)
    expired_evidence: list[str] = []
    for ev in state.setdefault("evidence", []):
        if ev.get("status") == "verified" and set(ev.get("categories") or []) & set(categories):
            ev["status"] = "expired"
            expired_evidence.append(str(ev.get("evidence_id")))
    expired_signoffs: list[str] = []
    for so in state.setdefault("signoffs", []):
        if so.get("status") == "verified" and (
            set(so.get("categories") or []) & set(categories) or so.get("step") in affected
        ):
            so["status"] = "expired"
            expired_signoffs.append(str(so.get("signoff_id")))
    stale_pages = sorted({
        int(e["page"]) for e in (state.get("page_index") or [])
        if isinstance(e, dict) and e.get("step") in affected and isinstance(e.get("page"), int)
    })
    preserved_manual = [s for s in (state.get("manual_edits") or {}) if s in affected]
    for key, value in new_values.items():
        state.setdefault("digests", {})[key] = value
    return {
        "invalidated_steps": invalidated,
        "preserved_steps": preserved,
        "expired_evidence_ids": expired_evidence,
        "expired_signoff_ids": expired_signoffs,
        "stale_pages": stale_pages,
        "preserved_manual_edits": preserved_manual,
        "resume_from": affected[0] if invalidated else first_incomplete_step(state),
        "reason": reason,
        "changed_categories": categories,
    }


def first_incomplete_step(state: dict) -> str | None:
    steps = state.get("steps") or {}
    for step in STEPS:
        if (steps.get(step) or {}).get("status") != "completed":
            return step
    return None


def resume_compare(state: dict, current_digests: dict) -> dict:
    """断点比较输入/模板/规则/标准等摘要，仅失效受影响步骤及下游。"""
    stored = state.get("digests") or {}
    changed = {
        key: value for key, value in (current_digests or {}).items()
        if key in DIGEST_CATEGORIES and stored.get(key) != value
    }
    if not changed:
        nxt = first_incomplete_step(state)
        return {
            "changed_categories": [], "invalidated_steps": [],
            "preserved_steps": [s for s in STEPS if (state.get("steps") or {}).get(s, {}).get("status") == "completed"],
            "resume_from": nxt,
            "expired_evidence_ids": [], "expired_signoff_ids": [],
            "stale_pages": [], "preserved_manual_edits": [],
            "reason": "digests_unchanged",
        }
    report = invalidate_affected(state, changed, reason="digest_changed_on_resume")
    return report


def three_way_diff(base: object, local: object, incoming: object) -> dict:
    """三方比较：本地人工修改与上游新版本同时变化时输出冲突供选择。"""
    if local == incoming:
        status = "no_change"
    elif local == base:
        status = "take_incoming"
    elif incoming == base:
        status = "keep_local"
    else:
        status = "conflict"
    return {
        "status": status,
        "choice_required": status == "conflict",
        "base_digest": digest_of(base) if not isinstance(base, str) else base,
        "local_digest": digest_of(local) if not isinstance(local, str) else local,
        "incoming_digest": digest_of(incoming) if not isinstance(incoming, str) else incoming,
        "base": base, "local": local, "incoming": incoming,
    }


def resolve_three_way(diff: dict, choice: str | None = None) -> object:
    status = diff.get("status")
    if status == "take_incoming":
        return diff.get("incoming")
    if status == "keep_local":
        return diff.get("local")
    if status == "no_change":
        return diff.get("local")
    if choice == "local":
        return diff.get("local")
    if choice == "incoming":
        return diff.get("incoming")
    raise SkillStateError(
        "three_way_conflict_unresolved",
        "三方冲突未裁决：请选择 local（保留人工修改）或 incoming（接受新版本）",
        {"choice_required": True},
    )


def build_status_message(
    state: dict,
    unmet_requirements: list[str] | None = None,
    missing_figures: list[str] | None = None,
    must_confirm: list[str] | None = None,
    generated_files: list[str] | None = None,
) -> dict:
    """状态消息优先级：已生成文件 → 未满足技术要求 → 缺图 → 必须确认事实。"""
    files = list(generated_files) if generated_files is not None else []
    if generated_files is None:
        seen: set[str] = set()
        for step in STEPS:
            for out in ((state.get("steps") or {}).get(step) or {}).get("outputs") or []:
                if out not in seen:
                    seen.add(out)
                    files.append(out)
    has_verified_delivery_signoff = any(
        s.get("step") == "delivery_record" and s.get("status") == "verified"
        for s in (state.get("signoffs") or [])
    )
    formal_ready = bool(
        first_incomplete_step(state) is None
        and state.get("formal_authorized") is True
        and not (unmet_requirements or missing_figures or must_confirm)
        and has_verified_delivery_signoff
    )
    return {
        "generated_files": files,
        "unmet_requirements": list(unmet_requirements or []),
        "missing_figures": list(missing_figures or []),
        "must_confirm": list(must_confirm or []),
        "next_step": first_incomplete_step(state),
        "draft": not formal_ready,
        "formal_ready": formal_ready,
        "previous_version_available": bool(files),
    }


def _backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def save_state(path: Path | str, state: dict) -> Path:
    """原子保存并保留上一版备份；失败不触碰旧文件。"""
    target = Path(path)
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=str(parent), prefix=".s48-state-", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if target.is_file():
            shutil.copyfile(target, _backup_path(target))
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def load_state(path: Path | str) -> dict:
    target = Path(path)
    if target.is_dir():
        raise SkillStateError("state_unreadable", f"状态路径是目录，不可读: {target}")
    if not target.is_file():
        raise SkillStateError("state_missing", f"状态文件不存在: {target}")
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SkillStateError("state_unreadable", f"状态文件不可读: {exc}") from exc
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SkillStateError("state_corrupt", f"状态文件损坏: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("format") != FORMAT_NAME:
        raise SkillStateError("state_corrupt", "状态文件格式不符，拒绝当作有效状态")
    return doc


def load_last_good(path: Path | str) -> dict:
    """当前文件损坏/不可读时回退上一版备份；无备份则上抛原错误。"""
    try:
        return load_state(path)
    except SkillStateError:
        backup = _backup_path(Path(path))
        if backup.is_file():
            return load_state(backup)
        raise
