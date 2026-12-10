"""项目状态、原子写入与任务锁。"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

from .. import __version__
from .. import resources
from ..requirements.units import default_units
from ..resources import resource_root
from ..schema import DATA_FILES, validate_document

_BASE_RESOURCE_ROOT = resource_root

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

# init 生成的合成登记样例：位于 data/samples/，不属于 DATA_FILES 根登记。
PROJECT_SAMPLE_FILES = (
    "sources.sample.json",
    "evidence.sample.json",
    "requirements.sample.json",
    "criteria.sample.json",
    "boq_items.sample.json",
    "activities.sample.json",
    "calendars.sample.json",
    "README.md",
)
# 兼容别名
SAMPLE_FILES = PROJECT_SAMPLE_FILES
PROJECT_SAMPLES_DIRNAME = "samples"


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


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if text and not text.endswith("\n"):
        text = text + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _resolve_resource_root(name: str) -> Path:
    """解析 templates 等包内资源根，兼容对 resources/state 的 monkeypatch。"""
    current = getattr(resources, "resource_root", None)
    if current is not None and current is not _BASE_RESOURCE_ROOT:
        return Path(current(name))
    patched = globals().get("resource_root")
    if patched is not None and patched is not _BASE_RESOURCE_ROOT:
        return Path(patched(name))
    return Path(_BASE_RESOURCE_ROOT(name))


def _project_samples_source_dir() -> Path:
    return _resolve_resource_root("templates") / "project-samples"


def _require_project_samples_dir() -> Path:
    source_dir = _project_samples_source_dir()
    missing = [
        filename
        for filename in PROJECT_SAMPLE_FILES
        if not (source_dir / filename).is_file()
    ]
    if not source_dir.is_dir() or missing:
        raise ProjectError(
            "samples_missing",
            f"初始登记样例模板缺失: {source_dir}",
            {"source_dir": str(source_dir), "missing": missing},
        )
    return source_dir


def copy_project_samples(root: Path) -> list[Path]:
    """把 templates/project-samples 复制到 root/data/samples（不覆盖已存在文件）。

    先完整读取全部样例再逐个原子写入，任一样例缺失/不可读时不写半套。
    返回本次实际写入的目标路径列表；已存在文件跳过且不返回。
    """
    root = root.expanduser().resolve()
    source_dir = _require_project_samples_dir()
    contents = {
        filename: (source_dir / filename).read_text(encoding="utf-8")
        for filename in PROJECT_SAMPLE_FILES
    }
    dest_dir = root / "data" / PROJECT_SAMPLES_DIRNAME
    dest_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename in PROJECT_SAMPLE_FILES:
        dest = dest_dir / filename
        if dest.exists():
            continue
        atomic_write_text(dest, contents[filename])
        written.append(dest)
    return written


# 兼容别名（内部复制 helper）
copy_init_samples = copy_project_samples
init_project_samples = copy_project_samples


def safe_project_path(root: Path, relative: str) -> Path:
    """将相对路径限制在项目根目录内，拒绝绝对路径与 .. 越界。

    词法判断用 PureWindowsPath/PurePosixPath，与当前宿主无关：
    在 POSIX 宿主上 ``C:\\Windows\\win.ini`` 若只用宿主 Path 判断会
    被当作普通相对文件名而放行，因此先拒绝 Windows 盘符（含盘符
    相对 ``C:foo``）、UNC（``\\\\server\\share\\x``、``//server/share``）
    与根目录路径，并把 ``\\`` 与 ``/`` 均按分隔符做 ``..`` 深度
    检查（拦截 ``..\\outside``、混合分隔符穿越）。合法相对路径
    （含反斜杠分隔的 ``data\\sources.json``）统一归一化为 ``/``
    分隔后在宿主上解析，仍受解析后 containment 检查约束。
    """
    root = root.expanduser().resolve()
    windows = PureWindowsPath(relative)
    posix = PurePosixPath(relative)
    if windows.drive or windows.root or windows.is_absolute() or posix.is_absolute():
        raise ProjectError("unsafe_path", f"不允许绝对路径: {relative}")
    depth = 0
    for part in re.split(r"[\\/]+", relative):
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                raise ProjectError("unsafe_path", f"路径越出项目目录: {relative}")
        else:
            depth += 1
    candidate = Path(relative.replace("\\", "/"))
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
    # 样例模板缺失时在创建任何项目文件前报错，不写半套样例/半成品项目。
    _require_project_samples_dir()
    root.mkdir(parents=True, exist_ok=True)
    for rel in PROJECT_DIRS:
        (root / rel).mkdir(parents=True, exist_ok=True)
    # 初始化空登记文件；已存在的文件不覆盖
    for filename in DATA_FILES:
        path = root / "data" / filename
        if not path.exists():
            atomic_write_json(path, default_units() if filename == "units.json" else [])
    # 合成登记样例隔离在 data/samples/，不计入 DATA_FILES 根登记；已存在不覆盖。
    copy_project_samples(root)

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
