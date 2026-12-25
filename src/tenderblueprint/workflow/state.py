"""项目状态、原子写入与任务锁。"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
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
OWNERSHIP_MARKER_NAME = ".tenderblueprint-owned"
OWNERSHIP_MARKER_TOKEN = "tenderblueprint-owned-v1\n"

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


def _replace_staged_file(source: str, target: Path) -> None:
    for delay in (0.01, 0.02, 0.04, 0.08, 0.16, 0.32):
        try:
            os.replace(source, target)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)
    os.replace(source, target)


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
        _replace_staged_file(tmp_name, path)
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
        _replace_staged_file(tmp_name, path)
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


# ---------------------------------------------------------------------------
# R01：递归清理守卫（归属标记 / 允许根 / 链接逃逸）
# ---------------------------------------------------------------------------
# 守卫原则：只清理「能验证归属」的已存在目录。E2E 物化输出由
# mark_owned_directory 写入固定标记文件；标记引入前的旧物化输出以
# 通过 schema 校验的 project-state.json 为迁移归属证明（空文件/坏 JSON/
# 缺必填字段不算证明，仍须通过允许根校验）；项目固定子目录
# （analysis/xxx、typesetting/xxx、deliverables/xxx）以项目根的
# 有效 project-state.json 为归属证明，且目标解析后必须仍位于项目根内。
# 禁止根豁免只认显式声明的固定缓存根（cache_roots）：目标严格位于缓存根
# 内、且缓存根严格位于禁止根内时才豁免；普通 allowed 根（包括调用方给出
# 的目标父目录）不得参与豁免。禁止根本身、其祖先与未豁免的禁止根后代
# 始终拒绝。链接在原始词法路径上逐组件判定：目标自身是符号链接/junction
# 直接拒绝，匹配根以下的任何链接组件一律拒绝且不跟随删除。
# 拒绝时抛 ProjectError(code="unsafe_cleanup") 并点名目标，绝不静默跳过。


def _unsafe_cleanup(message: str, details: dict | None = None) -> ProjectError:
    payload = {"code": "unsafe_cleanup"}
    if details:
        payload.update(details)
    return ProjectError("unsafe_cleanup", message, payload)


def _norm_parts(path: Path) -> tuple[str, tuple[str, ...]]:
    """大小写不敏感地拆分路径（Windows 盘符/UNC 语义用 PureWindowsPath）。"""
    text = str(path)
    if path.drive or "\\" in text:
        win = PureWindowsPath(text)
        drive = (win.drive or "").casefold()
        parts = tuple(part.casefold() for part in win.parts if part not in ("\\", "/"))
        return drive, parts
    return "", tuple(part.casefold() for part in path.parts)


def _is_within(child: Path, parent: Path) -> bool:
    child_drive, child_parts = _norm_parts(child)
    parent_drive, parent_parts = _norm_parts(parent)
    if child_drive != parent_drive:
        # 无盘符路径（相对）不参与 containment 判断，主校验走 resolved 比较。
        if child_drive and parent_drive:
            return False
    return child_parts[: len(parent_parts)] == parent_parts


def _lexical_absolute(path: Path) -> Path:
    expanded = path.expanduser()
    try:
        absolute = expanded.resolve()
    except (OSError, RuntimeError):
        absolute = (Path.cwd() / expanded) if not expanded.is_absolute() else expanded
    return absolute


def _lexical_absolute_no_resolve(path: Path) -> Path:
    """绝对化但不解析符号链接/junction，保留原始词法组件（含 ``..``）。

    链接判定必须在这条原始路径上逐组件进行：先 resolve() 再查链接时
    链接组件已被解析掉，等于查不到。``Path`` 构造仍会折叠 ``.`` 与
    冗余分隔符，但 ``..`` 组件被保留，因而
    ``allowed/link/../proj`` 的 ``link`` 组件仍可被逐个检查到。
    """
    expanded = path.expanduser()
    if not expanded.is_absolute():
        expanded = Path.cwd() / expanded
    return expanded


def is_link_or_junction(path: Path) -> bool:
    """判断路径是否为符号链接/junction（须在未 ``resolve()`` 的词法路径上调用）。

    ``Path.is_symlink()`` 只覆盖符号链接；Windows junction 的
    ``is_symlink()`` 为 False，须同时检查 ``os.path.isjunction`` /
    ``Path.is_junction``（Python 3.12+）。调用方若已先 ``resolve()``，
    链接组件已被解析掉，本检查恒为 False，因此本函数仅应在原始
    词法路径上使用，docstring 与命名对此显式说明。
    """
    try:
        if path.is_symlink():
            return True
    except OSError:
        pass
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():  # type: ignore[operator]
                return True
        except OSError:
            pass
    try:
        if os.path.isjunction(path):  # type: ignore[attr-defined]
            return True
    except Exception:  # noqa: BLE001 - 非 Windows/旧版本无此 API
        pass
    try:
        st = path.lstat()
    except OSError:
        return False
    # FILE_ATTRIBUTE_REPARSE_POINT == 0x400
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)


_SINGLE_NAME_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def validate_single_name(name: str, *, pattern: re.Pattern | None = None) -> str:
    """校验单级路径组件名，拒绝空串、分隔符、``..``、盘符与控制字符。

    非法名称抛 ``ProjectError(code="unsafe_name")``。``pattern`` 给定时
    名称须 ``fullmatch`` 通过（常规单名放行后仍受分隔符等规则约束）。
    """
    if not isinstance(name, str) or not name:
        raise ProjectError("unsafe_name", "名称不能为空字符串", {"name": name})
    if name in (".", ".."):
        raise ProjectError("unsafe_name", f"名称不允许为当前/上级目录标记: {name!r}", {"name": name})
    if "/" in name or "\\" in name:
        raise ProjectError("unsafe_name", f"名称不得包含路径分隔符: {name!r}", {"name": name})
    if ".." in name:
        raise ProjectError("unsafe_name", f"名称不得包含 .. : {name!r}", {"name": name})
    if _SINGLE_NAME_CONTROL_RE.search(name):
        raise ProjectError("unsafe_name", f"名称不得包含控制字符: {name!r}", {"name": name})
    windows = PureWindowsPath(name)
    if windows.drive or windows.root or windows.is_absolute():
        raise ProjectError("unsafe_name", f"名称不得为盘符/UNC/绝对路径: {name!r}", {"name": name})
    if re.match(r"^[A-Za-z]:", name):
        raise ProjectError("unsafe_name", f"名称不得为盘符相对路径: {name!r}", {"name": name})
    if pattern is not None and not pattern.fullmatch(name):
        raise ProjectError("unsafe_name", f"名称不符合允许模式: {name!r}", {"name": name})
    return name


def assert_within(target: Path, parent: Path, *, allow_equal: bool = False) -> Path:
    """严格校验 ``resolve()`` 后的包含关系，越界抛 ``ProjectError(code="unsafe_path")``。

    返回解析后的目标绝对路径。``allow_equal=False``（默认）时目标
    等于父目录本身也拒绝（与清理/写入守卫一致，防止误删允许根）。
    """
    resolved_parent = parent.expanduser().resolve()
    try:
        resolved_target = target.expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        raise ProjectError(
            "unsafe_path", f"目标路径无法解析: {target}", {"target": str(target)}
        ) from exc
    if allow_equal:
        if resolved_target == resolved_parent or _is_within(resolved_target, resolved_parent):
            return resolved_target
        raise ProjectError(
            "unsafe_path",
            f"目标越出允许根: {resolved_target}（允许根: {resolved_parent}）",
            {"target": str(resolved_target), "allowed_root": str(resolved_parent)},
        )
    if _is_within(resolved_target, resolved_parent) and resolved_target != resolved_parent:
        return resolved_target
    raise ProjectError(
        "unsafe_path",
        f"目标须严格位于允许根内: {resolved_target}（允许根: {resolved_parent}）",
        {"target": str(resolved_target), "allowed_root": str(resolved_parent)},
    )


def _is_link_component(path: Path) -> bool:
    """判断路径组件是否为符号链接/junction（见 ``is_link_or_junction``）。"""
    return is_link_or_junction(path)


def _existing_link_components(path: Path, relative_to_root: Path | None = None) -> list[Path]:
    """返回 path 自身及已存在的祖先中是符号链接/junction 的组件。

    仅考察已存在的组件，不构造不存在的路径。
    """
    components: list[Path] = []
    current = path
    while True:
        try:
            is_link = _is_link_component(current)
        except OSError:
            is_link = False
        if is_link:
            components.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    return components


def _validate_cleanup_target(
    target: Path,
    allowed_roots: list[Path] | tuple[Path, ...],
    forbidden_roots: list[Path] | tuple[Path, ...] = (),
    cache_roots: list[Path] | tuple[Path, ...] = (),
) -> tuple[Path, Path, list[Path]]:
    """校验待清理目录：允许根包含、forbidden 排除、链接逃逸排除。

    判定顺序（S22d 缓存根模型）：
    1. 用户主目录：目标等于主目录或为主目录祖先时拒绝。
    2. 禁止根：目标等于禁止根、或为其祖先（含包含禁止根的目录）时拒绝；
       目标为禁止根后代时拒绝，但仅当该禁止根内存在一个显式声明的
       固定缓存根（``cache_roots``）、缓存根本身严格位于禁止根内部、
       且目标是该缓存根的真后代时豁免（合法缓存目录，如仓库根内的
       ``.research-cache``）。普通 ``allowed_roots``（包括目标父目录）
       不参与豁免：把目标父目录列入允许根不能借此删除禁止根后代。
       缓存根等于禁止根、为禁止根祖先、或目标不在任何缓存根内时
       均不豁免。
    3. 允许根：目标等于允许根本身、或为允许根祖先时拒绝；目标不在任一
       允许根内时拒绝（完全落在允许根之外）。
    4. 链接：在原始词法路径上逐组件检查符号链接/junction。目标自身
       是链接/junction 直接拒绝（不跟随删除）；匹配根以下的任何链接
       组件一律拒绝。词法路径与解析根不一致时回退到逐组件解析判定：
       任一链接组件解析后越出匹配根仍拒绝。

    返回 (resolved_target, resolved_allowed_root, link_components)。
    link_components 为原始词法路径上发现的链接组件（校验通过时为空）。
    """
    if not allowed_roots:
        raise _unsafe_cleanup(f"拒绝清理（未声明允许输出根）: {target}")
    resolved_target = _lexical_absolute(target)
    allowed_resolved = [_lexical_absolute(root) for root in allowed_roots]
    forbidden_resolved = [_lexical_absolute(root) for root in forbidden_roots]
    cache_resolved = [_lexical_absolute(root) for root in cache_roots]

    # 用户主目录：目标等于主目录或包含主目录（祖先）时拒绝；主目录的后代
    # （如系统临时目录、.research-cache）不因此拒绝，仍须通过允许根与归属校验。
    home = _lexical_absolute(Path.home())
    if resolved_target == home or _is_within(home, resolved_target):
        raise _unsafe_cleanup(
            f"拒绝清理受保护目录（用户主目录）: {resolved_target}（受保护: {home}）",
            {"target": str(resolved_target), "protected": str(home)},
        )
    for forbidden in forbidden_resolved:
        # 禁止根本身或其祖先（含包含禁止根的目录）一律拒绝：删除目标会连带禁止根。
        if resolved_target == forbidden or _is_within(forbidden, resolved_target):
            raise _unsafe_cleanup(
                f"拒绝清理受保护目录（禁止根）: {resolved_target}（受保护: {forbidden}）",
                {"target": str(resolved_target), "protected": str(forbidden)},
            )
        # 目标是禁止根后代：仅显式声明的固定缓存根严格位于该禁止根内部、
        # 且目标是该缓存根的真后代时豁免。allowed_roots 不参与豁免——
        # 否则 ``--project-dir examples/flow-hvac/sub`` 把父目录列入允许根
        # 即可删除禁止根内的源目录。
        if _is_within(resolved_target, forbidden):
            exempt = any(
                _is_within(cache_resolved_root, forbidden)
                and cache_resolved_root != forbidden
                and resolved_target != cache_resolved_root
                and _is_within(resolved_target, cache_resolved_root)
                and any(
                    resolved_target != allowed_root
                    and _is_within(resolved_target, allowed_root)
                    for allowed_root in allowed_resolved
                )
                for cache_resolved_root in cache_resolved
            )
            if not exempt:
                raise _unsafe_cleanup(
                    f"拒绝清理受保护目录（禁止根）: {resolved_target}（受保护: {forbidden}）",
                    {"target": str(resolved_target), "protected": str(forbidden)},
                )

    matched_root: Path | None = None
    for root_resolved in allowed_resolved:
        if resolved_target == root_resolved:
            raise _unsafe_cleanup(
                f"拒绝清理允许根本身: {resolved_target}",
                {"target": str(resolved_target), "allowed_root": str(root_resolved)},
            )
        # 祖先（含允许根的祖先、案例目录祖先）一律拒绝：目标既不是根内后代，
        # 又包含根，删除会连带根内其他内容。
        if _is_within(root_resolved, resolved_target):
            raise _unsafe_cleanup(
                f"拒绝清理祖先目录（包含允许根）: {resolved_target}（允许根: {root_resolved}）",
                {"target": str(resolved_target), "allowed_root": str(root_resolved)},
            )
        if _is_within(resolved_target, root_resolved):
            matched_root = root_resolved
            break
    if matched_root is None:
        raise _unsafe_cleanup(
            f"拒绝清理允许输出根之外的目录: {resolved_target}（允许根: {allowed_resolved[0]}）",
            {"target": str(resolved_target), "allowed_root": str(allowed_resolved[0])},
        )

    # 链接判定：在原始词法路径上逐组件检查（不得先 resolve 再查——
    # 解析后的路径上链接组件已消失）。目标自身是链接/junction 直接
    # 拒绝，不跟随解析后的路径删除；匹配根以下的任何链接组件一律拒绝。
    lexical_target = _lexical_absolute_no_resolve(target)
    if _is_link_component(lexical_target):
        try:
            lexical_resolved = lexical_target.resolve()
        except (OSError, RuntimeError):
            lexical_resolved = lexical_target
        raise _unsafe_cleanup(
            f"拒绝清理符号链接/junction 目标本身: {lexical_target}（链接组件: {lexical_target} → {lexical_resolved}）",
            {
                "target": str(resolved_target),
                "link": str(lexical_target),
                "link_target": str(lexical_resolved),
            },
        )
    lexical_allowed = [
        _lexical_absolute_no_resolve(root) for root in allowed_roots
    ]
    lexical_matched: Path | None = None
    for lexical_root in lexical_allowed:
        if _is_within(lexical_target, lexical_root):
            lexical_matched = lexical_root
            break
    components: list[Path] = []
    if lexical_matched is not None:
        # 收集匹配根以下（不含根本身）的词法组件，逐个查链接。
        below: list[Path] = []
        current = lexical_target
        while current != lexical_matched:
            below.append(current)
            parent = current.parent
            if parent == current:
                break
            current = parent
        for component in below:
            if _is_link_component(component):
                components.append(component)
        if components:
            first = components[0]
            try:
                first_resolved = first.resolve()
            except (OSError, RuntimeError):
                first_resolved = first
            raise _unsafe_cleanup(
                f"拒绝清理含符号链接/junction 组件的目录: {lexical_target}（链接组件: {first} → {first_resolved}）",
                {
                    "target": str(resolved_target),
                    "link": str(first),
                    "link_target": str(first_resolved),
                },
            )
    else:
        # 词法根与解析根不一致（匹配根的祖先本身含链接别名等情形）：
        # 在词法路径上逐组件查链接，任一组件解析后越出匹配根即拒绝。
        for component in _existing_link_components(lexical_target):
            try:
                component_resolved = component.resolve()
            except (OSError, RuntimeError):
                component_resolved = component
            if component_resolved == matched_root or _is_within(
                component_resolved, matched_root
            ):
                continue
            raise _unsafe_cleanup(
                f"拒绝清理经符号链接/junction 越出允许根的目录: {lexical_target}（链接组件: {component} → {component_resolved}）",
                {
                    "target": str(resolved_target),
                    "link": str(component),
                    "link_target": str(component_resolved),
                },
            )
    return resolved_target, matched_root, components


def _has_ownership_marker(target: Path) -> bool:
    marker = target / OWNERSHIP_MARKER_NAME
    try:
        if marker.is_symlink() or not marker.is_file():
            return False
        return marker.read_text(encoding="utf-8") == OWNERSHIP_MARKER_TOKEN
    except (OSError, UnicodeDecodeError):
        return False


def _has_project_state(target: Path) -> bool:
    """归属证明须是可读且通过 schema 校验的 project-state.json。

    只看文件存在不够：空文件、坏 JSON、缺必填字段的 ``{}`` 都不能
    证明目录由本工具生成。复用 load_state 校验（其解析根会跟随
    祖先链接，但本函数只在允许根/禁止根/逐组件链接校验之后调用，
    链接目标在调用点已被拒绝）。
    """
    state_path = target / STATE_FILENAME
    try:
        if state_path.is_symlink() or not state_path.is_file():
            return False
    except OSError:
        return False
    try:
        load_state(target)
    except Exception:
        return False
    return True


def mark_owned_directory(target: Path) -> Path:
    """为新建/已清空的输出目录写入固定归属标记。

    只允许在已校验位于允许范围内的目录上调用（由 reset/move 入口先校验）；
    本函数仅做写入，不做删除。返回已标记目录的解析路径。
    """
    resolved = _lexical_absolute(target)
    resolved.mkdir(parents=True, exist_ok=True)
    marker = resolved / OWNERSHIP_MARKER_NAME
    marker.write_text(OWNERSHIP_MARKER_TOKEN, encoding="utf-8", newline="\n")
    return resolved


def guarded_rmtree(
    target: Path,
    allowed_roots: list[Path] | tuple[Path, ...],
    ownership: str = "marker",
    forbidden_roots: list[Path] | tuple[Path, ...] = (),
    cache_roots: list[Path] | tuple[Path, ...] = (),
) -> bool:
    """带守卫地递归删除目录：不存在返回 False，已存在且通过校验返回 True。

    ownership:
    - ``"marker"``：目标根目录须含固定归属标记文件（E2E 物化输出）。旧缓存迁移：
      无标记但含通过 schema 校验的 ``project-state.json`` 的既有目录同样
      视为本工具生成的归属证明（标记机制引入前的物化输出由
      ``init_project`` 写入状态文件），仍须先通过调用方显式允许根/禁止根/
      固定缓存根/逐组件链接校验；两者皆无的任意目录仍拒绝。
    - ``"project_state"``：目标根目录须含通过 schema 校验的
      project-state.json（项目根校验后的固定子目录场景通常直接调
      reset_project_output_directory）。
    校验失败抛 ProjectError(code="unsafe_cleanup")，哨兵/原目录保持不变。
    禁止根豁免只认 ``cache_roots`` 中显式声明的固定缓存根（默认空，
    即无豁免），普通 allowed 根不参与豁免。
    """
    resolved_target, _matched, _components = _validate_cleanup_target(
        target,
        allowed_roots,
        forbidden_roots=forbidden_roots,
        cache_roots=cache_roots,
    )
    if not resolved_target.exists():
        return False
    if resolved_target.is_file() or resolved_target.is_symlink():
        raise _unsafe_cleanup(
            f"拒绝递归清理非目录目标: {resolved_target}",
            {"target": str(resolved_target)},
        )
    if ownership == "marker":
        # 旧缓存迁移：标记缺失但含 project-state.json 的目录是本工具的既有物化证明；
        # 无标记且无状态文件的任意目录仍拒绝（不整体关掉归属校验）。
        owned = _has_ownership_marker(resolved_target) or _has_project_state(
            resolved_target
        )
        proof = f"{OWNERSHIP_MARKER_NAME} 或 {STATE_FILENAME}"
    elif ownership == "project_state":
        owned = _has_project_state(resolved_target)
        proof = STATE_FILENAME
    else:
        raise _unsafe_cleanup(
            f"未知归属模式: {ownership!r}（目标: {resolved_target}）",
            {"target": str(resolved_target), "ownership": ownership},
        )
    if not owned:
        raise _unsafe_cleanup(
            f"拒绝清理无归属证明的目录（缺 {proof}）: {resolved_target}",
            {"target": str(resolved_target), "proof": proof},
        )
    # 目录内不得藏有任何符号链接/junction（即使解析后落在允许根内，
    # 也可能指向归属目录之外的其他输出；显式拒绝避免误删链接目标）。
    for child in resolved_target.rglob("*"):
        try:
            is_link = _is_link_component(child)
        except OSError:
            is_link = False
        if not is_link:
            continue
        try:
            child_resolved = child.resolve()
        except (OSError, RuntimeError):
            child_resolved = child
        raise _unsafe_cleanup(
            f"拒绝清理含符号链接/junction 的目录: {resolved_target}（链接: {child} → {child_resolved}）",
            {
                "target": str(resolved_target),
                "link": str(child),
                "link_target": str(child_resolved),
            },
        )
    shutil.rmtree(resolved_target)
    return True


def reset_owned_directory(
    target: Path,
    allowed_roots: list[Path] | tuple[Path, ...],
    ownership: str = "marker",
    forbidden_roots: list[Path] | tuple[Path, ...] = (),
    cache_roots: list[Path] | tuple[Path, ...] = (),
) -> Path:
    """校验后清理已归属输出并重建为空目录，最后重新写入归属标记。

    目标不存在时直接创建并标记；已存在时必须通过归属证明校验，
    无标记的既有目录直接拒绝（不创建、不删除、抛 unsafe_cleanup）。
    禁止根豁免只认 ``cache_roots``（默认空即无豁免），透传给内层守卫。
    """
    resolved_target, _matched, _components = _validate_cleanup_target(
        target,
        allowed_roots,
        forbidden_roots=forbidden_roots,
        cache_roots=cache_roots,
    )
    lexical_target = _lexical_absolute_no_resolve(target)
    if _is_link_component(lexical_target) or resolved_target.is_file():
        raise _unsafe_cleanup(
            f"拒绝覆盖非目录目标: {resolved_target}",
            {"target": str(resolved_target)},
        )
    if resolved_target.exists():
        guarded_rmtree(
            resolved_target,
            allowed_roots=[_matched],
            ownership=ownership,
            forbidden_roots=forbidden_roots,
            cache_roots=cache_roots,
        )
    resolved_target.mkdir(parents=True, exist_ok=True)
    return mark_owned_directory(resolved_target)


def _lexical_normalize_relative(relative: str) -> list[str]:
    """词法归一相对路径：反斜杠当分隔符，折叠 ``.``/``..``，大小写保留原样。

    返回归一后的组件栈；``..`` 越过起点、空路径等非法情形返回空列表
    的调用方须结合原文拒绝（本函数只做归一，不抛错）。
    组件的 ``..`` 处理：栈非空时弹出栈顶；栈为空时记为越界标记，
    使首段检查与空检查失败、由调用方拒绝。
    """
    parts: list[str] = []
    escaped = False
    for part in re.split(r"[\\/]+", relative):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            else:
                escaped = True
            continue
        parts.append(part)
    if escaped:
        # 越界标记：空栈使调用方按无效相对路径拒绝。
        return []
    return parts


def reset_project_output_directory(root: Path, relative: str) -> Path:
    """重置项目根内的固定输出子目录（analysis/xxx、typesetting/xxx 等）。

    守卫：项目根须含通过 schema 校验的 project-state.json（归属证明）；
    相对路径先词法归一（处理 ``.``/``..``/反斜杠/大小写折叠），拒绝空、
    ``.``、``..`` 与首段为 input（不区分大小写）的路径——故
    ``./input``、``INPUT``、``x/../input``、空串均拒绝；再经
    safe_project_path 限制在项目根内，并确认解析后位于项目根内且不
    在 root/input 下；链接在原始词法路径上逐组件检查，根以下的
    符号链接/junction 组件一律拒绝且不跟随删除。成功时返回已清空
    的目录（已创建）。
    """
    resolved_root = _lexical_absolute(root)
    if not _has_project_state(resolved_root):
        raise _unsafe_cleanup(
            f"拒绝在无项目状态（{STATE_FILENAME}）的根下重置输出目录: {resolved_root}（{relative}）",
            {"target": str(resolved_root / relative), "proof": STATE_FILENAME},
        )
    parts = _lexical_normalize_relative(relative)
    if not parts or parts[0].casefold() == "input":
        raise _unsafe_cleanup(
            f"拒绝清理项目输入根或无效相对路径: {resolved_root / relative}（归一组件: {parts}）",
            {"target": str(resolved_root / relative), "normalized": "/".join(parts)},
        )
    try:
        target = safe_project_path(resolved_root, relative)
    except ProjectError as exc:
        raise _unsafe_cleanup(
            f"拒绝清理越出项目根的输出（{exc.code}）: {resolved_root / relative}（{exc}）",
            {"target": str(resolved_root / relative), "reason": exc.code},
        ) from exc
    # safe_project_path 已保证解析后在根内；再确认不在根内 input 下
    # （大小写不敏感地比较解析后路径）。
    input_root = resolved_root / "input"
    if target == input_root or _is_within(target, input_root):
        raise _unsafe_cleanup(
            f"拒绝清理项目输入根: {target}（输入根: {input_root}）",
            {"target": str(target), "protected": str(input_root)},
        )
    if target == resolved_root or not _is_within(target, resolved_root):
        raise _unsafe_cleanup(
            f"拒绝清理项目根自身或根外输出: {target}（项目根: {resolved_root}）",
            {"target": str(target), "protected": str(resolved_root)},
        )
    # 链接判定：在原始词法路径（未解析的项目根 + 归一组件）上逐组件
    # 检查；根以下任一组件是符号链接/junction 即拒绝，不跟随删除。
    # 不能对 safe_project_path 的解析结果查链接（组件已被解析掉）。
    lexical_root = _lexical_absolute_no_resolve(root)
    lexical_target = lexical_root.joinpath(*parts)
    current = lexical_target
    while current != lexical_root:
        try:
            is_link = _is_link_component(current)
        except OSError:
            is_link = False
        if is_link:
            try:
                resolved_component = current.resolve()
            except (OSError, RuntimeError):
                resolved_component = current
            raise _unsafe_cleanup(
                f"拒绝清理含符号链接/junction 组件的输出: {lexical_target}（链接: {current} → {resolved_component}）",
                {
                    "target": str(target),
                    "link": str(current),
                    "link_target": str(resolved_component),
                },
            )
        parent = current.parent
        if parent == current:
            break
        current = parent
    if target.exists():
        if target.is_file() or target.is_symlink():
            raise _unsafe_cleanup(
                f"拒绝递归清理非目录目标: {target}",
                {"target": str(target)},
            )
        # 目标子树内不得藏有符号链接/junction：老版本 Python 的
        # shutil.rmtree 对 junction 的处理不一致，显式拒绝与
        # guarded_rmtree 的后代链接检查保持同一语义。
        for child in target.rglob("*"):
            if _is_link_component(child):
                try:
                    child_resolved = child.resolve()
                except (OSError, RuntimeError):
                    child_resolved = child
                raise _unsafe_cleanup(
                    f"拒绝清理含符号链接/junction 的输出: {target}（链接: {child} → {child_resolved}）",
                    {
                        "target": str(target),
                        "link": str(child),
                        "link_target": str(child_resolved),
                    },
                )
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    return target


def guarded_rmtree_quiet(
    target: Path,
    allowed_roots: list[Path] | tuple[Path, ...],
    forbidden_roots: list[Path] | tuple[Path, ...] = (),
) -> bool:
    """尽力清理：守卫失败只记录不抛异常（发布失败回滚/收尾专用）。

    独立的精确匹配清理（export 的 staging 由本进程同循环创建、路径确定）：
    允许根为 deliverables 父目录，归属证明为 staging/backup 目录名本身
    由 uuid 生成且含 manifest 或位于 deliverables 内；校验失败返回 False
    并把原因写到返回 False 的调用方日志（见 export._cleanup_quiet）。
    """
    resolved_target = _lexical_absolute(target)
    # 链接检查必须在原始词法路径上进行（先 resolve 再查等于查不到）：
    # 目标自身是链接/junction 时直接放弃清理，不跟随删除。
    lexical_target = _lexical_absolute_no_resolve(target)
    if _is_link_component(lexical_target):
        return False
    resolved_roots = [_lexical_absolute(root) for root in allowed_roots]
    if not any(_is_within(resolved_target, root) for root in resolved_roots):
        return False
    # R1.4：禁止根校验（任务：参数必须实际生效）；目标等于允许根本身拒绝，
    # 防止误删整个允许根（export staging 恒为允许根严格后代）。
    forbidden_resolved = [_lexical_absolute(root) for root in forbidden_roots]
    for forbidden in forbidden_resolved:
        if resolved_target == forbidden or _is_within(resolved_target, forbidden):
            return False
        if _is_within(forbidden, resolved_target):
            return False
    for root in resolved_roots:
        if resolved_target == root:
            return False
    if resolved_target.is_file():
        return False
    if not resolved_target.exists():
        return False
    components = _existing_link_components(lexical_target)
    for component in components:
        try:
            component_resolved = component.resolve()
        except (OSError, RuntimeError):
            component_resolved = component
        if not any(
            component_resolved == root or _is_within(component_resolved, root)
            for root in resolved_roots
        ):
            return False
    # R1.4：子树内不得藏有符号链接/junction（rmtree 对 junction 的
    # 处理随 Python 版本不一致，且链接子项指向允许根外时不得跟随删除）。
    try:
        for child in resolved_target.rglob("*"):
            if _is_link_component(child):
                return False
    except OSError:
        return False
    shutil.rmtree(resolved_target, ignore_errors=True)
    return not resolved_target.exists()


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
