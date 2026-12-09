"""项目状态、原子写入与任务锁。"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import __version__
from ..requirements.units import default_units
from ..schema import DATA_FILES, validate_document

STATE_FILENAME = "project-state.json"
SCHEMA_VERSION = "1.0.0"
LOCK_FILENAME = ".tenderblueprint.lock"

PROJECT_DIRS = (
    "input",
    "analysis",
    "data",
    "chapters",
    "plans",
    "assets",
    "typesetting/document",
    "typesetting/visual",
    "build",
    "review",
    "deliverables/public",
    "deliverables/internal",
)

STAGES = (
    "ingest",
    "analysis",
    "planning",
    "graphics",
    "typesetting",
    "evaluation",
    "review",
    "delivery",
)


class ProjectError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def safe_project_path(root: Path, relative: str) -> Path:
    """将相对路径限制在项目根目录内，拒绝绝对路径与 .. 越界。"""
    root = root.expanduser().resolve()
    candidate = Path(relative)
    if candidate.is_absolute() or candidate.drive:
        raise ProjectError("unsafe_path", f"不允许绝对路径: {relative}")
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ProjectError("unsafe_path", f"路径越出项目目录: {relative}") from exc
    return resolved


def init_project(root: Path, name: str | None = None) -> dict:
    root = root.expanduser().resolve()
    state_path = root / STATE_FILENAME
    if state_path.exists():
        raise ProjectError("project_exists", f"项目状态已存在，拒绝覆盖: {state_path}")
    root.mkdir(parents=True, exist_ok=True)
    for rel in PROJECT_DIRS:
        (root / rel).mkdir(parents=True, exist_ok=True)
    # 初始化空登记文件；已存在的文件不覆盖
    for filename in DATA_FILES:
        path = root / "data" / filename
        if not path.exists():
            atomic_write_json(path, default_units() if filename == "units.json" else [])

    now = utc_now()
    project_name = name or root.name
    state = {
        "schema_version": SCHEMA_VERSION,
        "project_id": str(uuid.uuid4()),
        "name": project_name,
        "status": "draft",
        "created_at": now,
        "updated_at": now,
        "tenderblueprint_version": __version__,
        "stages": {
            stage: {
                "status": "not_started",
                "started_at": None,
                "finished_at": None,
                "artifacts": [],
                "errors": [],
            }
            for stage in STAGES
        },
        "inputs": [],
        "artifacts": [],
        "build_records": [],
        "notes": "",
    }
    errors = validate_document(state, "project_state")
    if errors:
        raise ProjectError("invalid_state", "初始化的项目状态未通过 schema 校验", {"errors": errors})
    atomic_write_json(state_path, state)
    return state


def load_state(root: Path) -> dict:
    root = root.expanduser().resolve()
    state_path = root / STATE_FILENAME
    if not state_path.exists():
        raise ProjectError("state_missing", f"项目状态文件不存在: {state_path}")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProjectError("state_invalid_json", f"项目状态 JSON 解析失败: {exc}") from exc
    errors = validate_document(state, "project_state")
    if errors:
        raise ProjectError("state_schema", "项目状态未通过 schema 校验", {"errors": errors})
    return state


def save_state(root: Path, state: dict) -> None:
    state = dict(state)
    state["updated_at"] = utc_now()
    errors = validate_document(state, "project_state")
    if errors:
        raise ProjectError("invalid_state", "项目状态未通过 schema 校验", {"errors": errors})
    atomic_write_json(root.expanduser().resolve() / STATE_FILENAME, state)


def update_stage(
    root: Path,
    stage: str,
    status: str,
    artifacts: list[dict] | None = None,
    errors: list[dict] | None = None,
) -> dict:
    if stage not in STAGES:
        raise ProjectError("unknown_stage", f"未知阶段: {stage}")
    with ProjectLock(root, purpose=f"update-stage:{stage}"):
        state = load_state(root)
        record = state["stages"].setdefault(
            stage,
            {
                "status": "not_started",
                "started_at": None,
                "finished_at": None,
                "artifacts": [],
                "errors": [],
            },
        )
        if status == "in_progress" and not record.get("started_at"):
            record["started_at"] = utc_now()
        if status in ("completed", "blocked"):
            record["finished_at"] = utc_now()
        record["status"] = status
        if artifacts:
            record.setdefault("artifacts", []).extend(artifacts)
        if errors:
            record.setdefault("errors", []).extend(errors)
        save_state(root, state)
        return state


def state_summary(root: Path) -> dict:
    state = load_state(root)
    stages = {
        name: (record or {}).get("status", "unknown")
        for name, record in state.get("stages", {}).items()
    }
    return {
        "project_id": state.get("project_id"),
        "name": state.get("name"),
        "status": state.get("status"),
        "created_at": state.get("created_at"),
        "updated_at": state.get("updated_at"),
        "tenderblueprint_version": state.get("tenderblueprint_version"),
        "stages": stages,
        "input_count": len(state.get("inputs", [])),
        "artifact_count": len(state.get("artifacts", [])),
        "build_count": len(state.get("build_records", [])),
        "locked": (root.expanduser().resolve() / LOCK_FILENAME).exists(),
    }


class ProjectLock:
    """基于 O_EXCL 的进程级任务锁，防止并发写同一项目。"""

    def __init__(self, root: Path, purpose: str = ""):
        self.root = root.expanduser().resolve()
        self.path = self.root / LOCK_FILENAME
        self.purpose = purpose
        self._acquired = False

    def __enter__(self) -> "ProjectLock":
        self.root.mkdir(parents=True, exist_ok=True)
        payload = {
            "pid": os.getpid(),
            "purpose": self.purpose,
            "created_at": utc_now(),
        }
        try:
            with open(self.path, "x", encoding="utf-8", newline="\n") as fh:
                json.dump(payload, fh, ensure_ascii=False)
                fh.write("\n")
        except FileExistsError as exc:
            try:
                info = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                info = {}
            raise ProjectError(
                "project_locked",
                f"项目已被其他任务锁定: {self.path}",
                {"lock": info},
            ) from exc
        self._acquired = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._acquired:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            self._acquired = False
