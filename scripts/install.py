#!/usr/bin/env python3
"""TenderBlueprint Skill 安装/卸载（安全增强版）。

- ``--dry-run`` 只打印计划（install/replace/keep/delete 等清单），不写任何文件。
- 默认拒绝覆盖已存在文件；只有显式 ``--force`` 才覆盖，且覆盖前先把旧文件
  备份到 ``<target>/.tenderblueprint-backups/<UTC 时间戳>/`` 下并在输出中报告。
  备份不进 manifest，卸载不会删除备份。
- 安装清单 manifest 记录每个安装文件的 sha256。卸载前逐个复验：
  哈希一致才删除；哈希不符（modified）、符号链接、非普通文件一律保留并报告。
  若保留了文件，manifest 改写为仅剩的保留/非法条目，便于再次审计。
- 路径安全：源内与 manifest 内路径必须是目标目录内的相对路径，拒绝绝对路径、
  盘符/UNC、反斜杠穿越、``..`` 越界与符号链接逃逸；安装到源目录内部或包含
  源目录的目标目录同样拒绝。所有预检在写入前完成，预检失败不产生部分写入。
- 幂等：重复 uninstall（包括从未安装、已卸载）返回 0 且不删除任何文件；
  重复 install 在 ``--force`` 下对内容相同的文件不报错、不产生文件备份
  （仅旧 manifest 会被备份）。manifest 结构损坏时卸载退出 1，不删任何文件。
- 退出码：0 成功（含“已卸载”“保留修改文件”的报告型结果），
  1 读取失败/清单损坏/复制失败并已回滚，2 预检拒绝（冲突或路径不安全）。

不新增外部依赖，只用标准库。源 Skill 目录经 ``--skill-dir``、
环境变量 ``TENDERBLUEPRINT_SKILL_DIR`` 或脚本位置自动定位（见
``resolve_skill_dir``），与当前工作目录无关。复制中途失败会删除本次新建文件、
用备份恢复被覆盖文件、按原目标恢复被替换的符号链接（仅限本次运行内记录的变化）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]


def _is_skill_dir(candidate: Path) -> bool:
    return (candidate / "SKILL.md").is_file()


def resolve_skill_dir(explicit: Path | None = None) -> Path:
    """定位源 Skill 目录，与当前工作目录无关。

    优先级：显式 ``--skill-dir`` 参数 > 环境变量 ``TENDERBLUEPRINT_SKILL_DIR``
    > 按脚本位置自动定位。自动定位覆盖两种分发布局：
    源码布局（``<repo>/scripts/install.py`` → ``<repo>/skills/tenderblueprint``）
    与 wheel 包内布局（``<pkg>/scripts/install.py`` →
    ``<pkg>/skills/tenderblueprint``），以及扁平 ``skills`` 布局与
    脚本被复制进 Skill ``scripts/`` 的情形。显式指定的目录缺少
    ``SKILL.md`` 时直接报错，不静默回退。
    """
    chosen = explicit
    if chosen is None:
        env = os.environ.get("TENDERBLUEPRINT_SKILL_DIR")
        if env:
            chosen = Path(env)
    if chosen is not None:
        chosen = Path(chosen).expanduser()
        if not _is_skill_dir(chosen):
            raise FileNotFoundError(f"指定的 Skill 目录缺少 SKILL.md: {chosen}")
        return chosen.resolve()
    script_dir = Path(__file__).resolve().parent
    candidates = [
        script_dir.parent / "skills" / "tenderblueprint",
        script_dir.parent / "skills",
        script_dir.parent,
        script_dir / "tenderblueprint",
    ]
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if _is_skill_dir(candidate):
            return candidate.resolve()
    tried = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"无法定位源 Skill 目录（缺少 SKILL.md，已查: {tried}）；"
        "请用 --skill-dir 或 TENDERBLUEPRINT_SKILL_DIR 指定"
    )


def _default_skill_dir() -> Path:
    try:
        return resolve_skill_dir()
    except (OSError, RuntimeError):
        return ROOT / "skills" / "tenderblueprint"


SKILL_DIR = _default_skill_dir()


def _select_source_dir(skill_dir: Path | None) -> Path:
    if skill_dir is not None:
        return resolve_skill_dir(Path(skill_dir))
    if os.environ.get("TENDERBLUEPRINT_SKILL_DIR"):
        return resolve_skill_dir()
    return SKILL_DIR
MANIFEST = ".tenderblueprint-install.json"
MANIFEST_VERSION = 1
BACKUP_ROOT = ".tenderblueprint-backups"
_SHA256_RE = re.compile(r"[0-9a-fA-F]{64}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 64), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _posix(rel: Path) -> str:
    return rel.as_posix()


def _lexists(path: Path) -> bool:
    return os.path.lexists(path)


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _safe_rel(raw: object) -> Path | None:
    """把清单/外部给出的相对路径解析为安全的内部相对路径，不安全返回 None。

    manifest 中路径以 POSIX 形式存储；反斜杠在 Windows 上是分隔符，
    因此含反斜杠的条目一律拒绝，避免 ``..\\evil`` 之类穿越。
    """
    if not isinstance(raw, str) or not raw:
        return None
    if "\\" in raw:
        return None
    if (
        PureWindowsPath(raw).drive
        or PureWindowsPath(raw).root
        or PureWindowsPath(raw).is_absolute()
    ):
        return None
    posix = PurePosixPath(raw)
    if posix.is_absolute():
        return None
    parts = posix.parts
    if not parts or any(part in ("..", "") for part in parts):
        return None
    return Path(*parts)


def _resolved_within(base: Path, candidate: Path) -> bool:
    return candidate.resolve().is_relative_to(base.resolve())


def _parent_resolved_within(base: Path, candidate: Path) -> bool:
    """仅父目录参与解析后 containment 检查。

    候选路径的末端本身（叶节点符号链接）不跟随解析：末端链接由
    install/uninstall 分别按“替换链接本身 / 保留链接”处理，绝不
    跟随其指向目标写入或删除。父目录若经符号链接/junction 逃逸
    到 base 之外，则在此被拦截。
    """
    return candidate.parent.resolve().is_relative_to(base.resolve())


_SKIP_DIRS = {"__pycache__", ".git", ".svn", ".mypy_cache", ".pytest_cache"}


def collect(skill_dir: Path | None = None) -> list[Path]:
    """收集源 Skill 的全部普通文件（相对路径）。

    源目录中出现符号链接（文件或目录）直接拒绝，不跟随解析，
    避免把目标目录外的文件伪装成本项目 Skill 内容装入。
    构建产物（``__pycache__`` 与 ``*.pyc``）不收集，不装入目标目录。
    """
    base = _select_source_dir(skill_dir)
    skill_md = base / "SKILL.md"
    if skill_md.is_symlink() or not skill_md.is_file():
        raise FileNotFoundError(f"源 Skill 缺少 SKILL.md 或其为符号链接: {skill_md}")
    rels: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        filenames.sort()
        for name in list(dirnames):
            entry = Path(dirpath) / name
            if name in _SKIP_DIRS:
                dirnames.remove(name)
                continue
            if entry.is_symlink():
                raise ValueError(f"源 Skill 目录含符号链接，拒绝安装: {entry}")
        for name in filenames:
            if name.endswith(".pyc"):
                continue
            entry = Path(dirpath) / name
            if entry.is_symlink():
                raise ValueError(f"源 Skill 文件为符号链接，拒绝安装: {entry}")
            if entry.is_file():
                rels.append(entry.relative_to(base))
    return sorted(rels)


def _atomic_write_json(path: Path, data: object) -> None:
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=".tenderblueprint-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2))
            fh.write("\n")
        try:
            os.chmod(tmp_name, 0o644)
        except OSError:
            pass
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _empty_plan_lists() -> dict[str, list]:
    return {
        "install": [],
        "replace": [],
        "keep": [],
        "delete": [],
        "missing": [],
        "invalid": [],
        "backups": [],
        "conflicts": [],
        "files": [],
        "prune_delete": [],
        "prune_keep": [],
    }


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _read_old_manifest(target: Path) -> dict[str, str]:
    """读取旧安装清单的 path->sha256 映射；损坏或缺失返回空映射。"""
    path = target / MANIFEST
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        return {}
    out: dict[str, str] = {}
    for item in data["files"]:
        if not isinstance(item, dict):
            continue
        rel_raw = item.get("path")
        sha_raw = item.get("sha256")
        if not isinstance(rel_raw, str) or not isinstance(sha_raw, str):
            continue
        if not _SHA256_RE.fullmatch(sha_raw):
            continue
        rel = _safe_rel(rel_raw)
        if rel is None or rel == Path(MANIFEST):
            continue
        out[_posix(rel)] = sha_raw.lower()
    return out


def _cleanup_empty_dirs(target: Path, start_dirs: set[Path]) -> None:
    """向上递归清理空目录直至 target（不含 target），不跟随符号链接。

    按深度从深到浅逐层尝试：父目录在子目录删除后才可能变空，
    因此不以 seen 跳过父目录（父目录可能是另一条链的起点）。
    """
    queue = sorted(start_dirs, key=lambda p: len(p.parts), reverse=True)
    for start in queue:
        current = start
        while current != target:
            if current.is_symlink():
                break
            if not _resolved_within(target, current):
                break
            try:
                current.rmdir()
            except OSError:
                break
            if current.parent == current:
                break
            current = current.parent


def install(
    target: Path,
    dry_run: bool = False,
    force: bool = False,
    skill_dir: Path | None = None,
) -> int:
    target = target.expanduser().resolve()
    try:
        source_dir = _select_source_dir(skill_dir)
        files = collect(source_dir)
        source_hashes = {rel: sha256(source_dir / rel) for rel in files}
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"无法读取源 Skill: {exc}", file=sys.stderr)
        return 1

    src = source_dir.resolve()
    if (
        target == src
        or target.is_relative_to(src)
        or src.is_relative_to(target)
    ):
        print(
            "拒绝安装：目标目录位于源 Skill 目录内，或目标目录包含源 Skill 目录",
            file=sys.stderr,
        )
        return 2
    if _lexists(target) and not target.is_dir():
        print(f"目标不是目录: {target}", file=sys.stderr)
        return 2

    to_install: list[Path] = []
    overwrite: list[Path] = []  # 已存在普通文件且内容与源不同
    identical: list[Path] = []  # 已存在普通文件且内容与源相同
    replace_links: list[Path] = []  # 已存在符号链接，仅 --force 时替换链接本身
    unsafe: list[Path] = []
    conflicts: list[Path] = []
    for rel in files:
        dst = target / rel
        # 父目录逃逸（父链中的符号链接/junction）先拦截；末端链接本身
        # 不参与解析后 containment，避免指向目标外的链接被误判为
        # unsafe 而无法按“仅替换链接本身”处理。悬空末端链接同样适用。
        if not _parent_resolved_within(target, dst):
            unsafe.append(rel)
            continue
        if dst.is_symlink():
            conflicts.append(rel)
            replace_links.append(rel)
            continue
        # 非链接叶子仍保留解析后 containment 检查（覆盖 junction
        # 叶节点、不存在叶节点的父链展开等情形）。
        if not _resolved_within(target, dst):
            unsafe.append(rel)
            continue
        if not _lexists(dst):
            to_install.append(rel)
            continue
        conflicts.append(rel)
        if dst.is_dir():
            unsafe.append(rel)
        elif dst.is_file():
            if sha256(dst) == source_hashes[rel]:
                identical.append(rel)
            else:
                overwrite.append(rel)
        else:
            unsafe.append(rel)

    manifest_path = target / MANIFEST
    manifest_exists = _lexists(manifest_path)
    if manifest_exists:
        conflicts.append(Path(MANIFEST))

    # --force 升级时清理旧清单中已不在新清单内的残留文件（目录整理/重命名产生）：
    # 哈希一致者备份后删除，被用户修改者保留并提示。不带 --force 时不清理，
    # 缺文件/符号链接/非普通文件一律保留并报告缺失或保留原因。
    old_manifest = _read_old_manifest(target)
    new_paths = {_posix(rel) for rel in files}
    prune_delete: list[Path] = []
    prune_keep: list[dict[str, object]] = []
    prune_missing: list[str] = []
    if old_manifest:
        for posix_rel, expected_sha in sorted(old_manifest.items()):
            if posix_rel in new_paths:
                continue
            rel = Path(*PurePosixPath(posix_rel).parts)
            dst = target / rel
            entry: dict[str, object] = {
                "path": posix_rel,
                "expected_sha256": expected_sha,
            }
            if not _parent_resolved_within(target, dst):
                prune_keep.append({**entry, "reason": "path_escapes_target"})
                continue
            if dst.is_symlink():
                prune_keep.append({**entry, "reason": "symlink", "actual_sha256": None})
                continue
            if not _resolved_within(target, dst):
                prune_keep.append({**entry, "reason": "path_escapes_target"})
                continue
            if not _lexists(dst):
                prune_missing.append(posix_rel)
                continue
            if not dst.is_file():
                prune_keep.append({**entry, "reason": "not_a_file", "actual_sha256": None})
                continue
            actual_sha = sha256(dst)
            if actual_sha == expected_sha:
                if force:
                    prune_delete.append(rel)
                else:
                    prune_keep.append({**entry, "reason": "stale_unchanged_no_force", "actual_sha256": actual_sha})
            else:
                prune_keep.append({**entry, "reason": "modified", "actual_sha256": actual_sha})

    # --force 覆盖前的备份目录（计划阶段只计算，不创建）。
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = target / BACKUP_ROOT / stamp
    need_backup = bool(force and (overwrite or manifest_exists or prune_delete))
    if need_backup:
        suffix = 2
        base_dir = backup_dir
        while _lexists(backup_dir):
            backup_dir = base_dir.parent / f"{stamp}-{suffix}"
            suffix += 1
    planned_backups = (
        [str(backup_dir / rel) for rel in overwrite]
        + [str(backup_dir / rel) for rel in prune_delete]
        + ([str(backup_dir / MANIFEST)] if manifest_exists else [])
        if need_backup
        else []
    )

    plan: dict[str, object] = {
        "action": "install",
        "dry_run": dry_run,
        "force": force,
        "source": str(source_dir),
        "target": str(target),
        "files": [_posix(rel) for rel in files],
        "install": [_posix(rel) for rel in to_install],
        "replace": [_posix(rel) for rel in overwrite + identical + replace_links],
        "overwrite": [_posix(rel) for rel in overwrite],
        "identical": [_posix(rel) for rel in identical],
        "replace_symlinks": [_posix(rel) for rel in replace_links],
        "unsafe": [_posix(rel) for rel in unsafe],
        "conflicts": [_posix(rel) for rel in conflicts],
        "keep": prune_keep,
        "delete": [_posix(rel) for rel in prune_delete],
        "missing": prune_missing,
        "invalid": [],
        "prune_delete": [_posix(rel) for rel in prune_delete],
        "prune_keep": prune_keep,
        "backups": planned_backups,
        "backup_dir": str(backup_dir) if need_backup else None,
    }

    if unsafe:
        _print_json(plan)
        print("存在无法安全写入的目标路径，拒绝安装：", file=sys.stderr)
        for rel in unsafe:
            print(f"  - {_posix(rel)}", file=sys.stderr)
        return 2
    if conflicts and not force:
        _print_json(plan)
        print(
            "目标已存在以下文件，拒绝覆盖（确认要覆盖请使用 --force，旧文件会先备份）：",
            file=sys.stderr,
        )
        for rel in conflicts:
            print(f"  - {_posix(rel)}", file=sys.stderr)
        return 2
    if dry_run:
        _print_json(plan)
        return 0

    created: list[Path] = []
    backups_made: dict[Path, Path] = {}
    links_replaced: dict[Path, tuple[str, bool]] = {}
    prune_deleted: list[Path] = []
    overwrite_set = set(overwrite)
    try:
        target.mkdir(parents=True, exist_ok=True)
        for rel in files:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            existed = _lexists(dst)
            if dst.is_symlink():
                # 只替换链接本身，绝不跟随链接写入其指向的目标。
                links_replaced[rel] = (os.readlink(dst), dst.is_dir())
                dst.unlink()
            elif existed and rel in overwrite_set:
                backup_path = backup_dir / rel
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup_path)
                backups_made[rel] = backup_path
            shutil.copy2(source_dir / rel, dst)
            if not existed:
                created.append(dst)
            if dst.is_symlink() or sha256(dst) != source_hashes[rel]:
                raise OSError(f"安装后哈希校验失败: {_posix(rel)}")

        # --force 升级清理：备份后删除旧清单残留文件，删除前复验哈希与链接状态。
        for rel in prune_delete:
            dst = target / rel
            if dst.is_symlink() or not dst.is_file():
                continue
            backup_path = backup_dir / rel
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, backup_path)
            backups_made[rel] = backup_path
            dst.unlink()
            prune_deleted.append(rel)
        if prune_deleted:
            _cleanup_empty_dirs(target, {(target / rel).parent for rel in prune_deleted})

        if manifest_exists:
            if manifest_path.is_symlink():
                links_replaced[Path(MANIFEST)] = (
                    os.readlink(manifest_path),
                    manifest_path.is_dir(),
                )
                manifest_path.unlink()
            elif manifest_path.is_file():
                backup_path = backup_dir / MANIFEST
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(manifest_path, backup_path)
                backups_made[Path(MANIFEST)] = backup_path
            else:
                raise OSError("目标安装清单不是普通文件，拒绝覆盖")

        manifest = {
            "version": MANIFEST_VERSION,
            "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": str(source_dir),
            "target": str(target),
            "files": [
                {"path": _posix(rel), "sha256": source_hashes[rel]} for rel in files
            ],
        }
        _atomic_write_json(manifest_path, manifest)
    except OSError as exc:
        # 回滚本次运行的改动：删新建文件、恢复被覆盖文件、恢复被替换的符号链接。
        for path in reversed(created):
            try:
                path.unlink()
            except OSError:
                pass
        for rel, backup_path in backups_made.items():
            try:
                shutil.copy2(backup_path, target / rel)
            except OSError:
                pass
        for rel, (link_target, was_dir) in links_replaced.items():
            dst = target / rel
            try:
                if _lexists(dst):
                    dst.unlink()
                dst.symlink_to(link_target, target_is_directory=was_dir)
            except OSError:
                pass
        for rel in prune_deleted:
            backup_path = backups_made.get(rel)
            if backup_path is not None:
                try:
                    dst = target / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(backup_path, dst)
                except OSError:
                    pass
        _print_json(
            {
                "action": "install_failed",
                "target": str(target),
                "error": str(exc),
                "rolled_back": True,
                "prune_delete": [_posix(rel) for rel in prune_deleted],
                "backups": [str(p) for p in backups_made.values()],
            }
        )
        print(f"安装失败，已回滚本次操作: {exc}", file=sys.stderr)
        return 1

    result = {
        "action": "installed",
        "target": str(target),
        "count": len(files),
        "install": plan["install"],
        "replace": plan["replace"],
        "overwrite": plan["overwrite"],
        "identical": plan["identical"],
        "replace_symlinks": plan["replace_symlinks"],
        "keep": prune_keep,
        "delete": [_posix(rel) for rel in prune_deleted],
        "prune_delete": [_posix(rel) for rel in prune_deleted],
        "prune_keep": prune_keep,
        "missing": prune_missing,
        "backups": [str(p) for p in backups_made.values()],
        "backup_dir": str(backup_dir) if backups_made else None,
    }
    if prune_keep:
        print(
            "升级时发现旧版残留文件已被用户修改，已保留（未删除）：",
            file=sys.stderr,
        )
        for entry in prune_keep:
            print(f"  - {entry.get('path')}（{entry.get('reason')}）", file=sys.stderr)
    _print_json(result)
    return 0


def uninstall(target: Path, dry_run: bool = False) -> int:
    target = target.expanduser().resolve()
    manifest_path = target / MANIFEST

    base_plan = _empty_plan_lists()
    if not _lexists(manifest_path):
        # 幂等：从未安装或已经卸载过，都视为“无事可做”，不报错、不动任何文件。
        _print_json(
            {
                "action": "uninstall",
                "dry_run": dry_run,
                "target": str(target),
                "already_uninstalled": True,
                "removed": 0,
                **base_plan,
            }
        )
        return 0
    if manifest_path.is_symlink() or not manifest_path.is_file():
        print(f"安装清单不是普通文件，拒绝卸载: {manifest_path}", file=sys.stderr)
        return 1
    try:
        raw_text = manifest_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"安装清单读取失败: {exc}", file=sys.stderr)
        return 1
    try:
        manifest = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        print(f"安装清单解析失败: {exc}", file=sys.stderr)
        return 1
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        print("安装清单结构损坏（缺少 files 列表），拒绝卸载", file=sys.stderr)
        return 1

    parsed: list[tuple[Path, str]] = []
    invalid: list[dict[str, object]] = []
    warnings: list[str] = []
    seen: set[Path] = set()
    for item in manifest["files"]:
        if not isinstance(item, dict):
            print("安装清单结构损坏（条目不是对象），拒绝卸载", file=sys.stderr)
            return 1
        raw_path = item.get("path")
        raw_sha = item.get("sha256")
        if (
            not isinstance(raw_path, str)
            or not isinstance(raw_sha, str)
            or not _SHA256_RE.fullmatch(raw_sha)
        ):
            print("安装清单结构损坏（条目缺少合法 path/sha256），拒绝卸载", file=sys.stderr)
            return 1
        rel = _safe_rel(raw_path)
        if rel is None:
            invalid.append({"path": raw_path, "reason": "unsafe_path"})
            continue
        if rel == Path(MANIFEST):
            invalid.append({"path": raw_path, "reason": "manifest_self_reference"})
            continue
        if rel in seen:
            warnings.append(f"清单中路径重复，已跳过后续条目: {_posix(rel)}")
            continue
        seen.add(rel)
        parsed.append((rel, raw_sha.lower()))

    to_delete: list[Path] = []
    keep: list[dict[str, object]] = []
    missing: list[str] = []
    for rel, expected_sha in parsed:
        dst = target / rel
        entry: dict[str, object] = {
            "path": _posix(rel),
            "expected_sha256": expected_sha,
        }
        # 父目录逃逸先拦截；末端链接保留不删除（reason=symlink），
        # 绝不跟随指向目标外/悬空的链接。不跟随判定的次序与
        # install 对齐：先父目录、再末端链接、最后非链接叶子解析。
        if not _parent_resolved_within(target, dst):
            invalid.append({**entry, "reason": "path_escapes_target"})
            continue
        if dst.is_symlink():
            keep.append({**entry, "reason": "symlink", "actual_sha256": None})
            continue
        if not _resolved_within(target, dst):
            invalid.append({**entry, "reason": "path_escapes_target"})
            continue
        if not _lexists(dst):
            missing.append(_posix(rel))
            continue
        if not dst.is_file():
            keep.append({**entry, "reason": "not_a_file", "actual_sha256": None})
            continue
        actual_sha = sha256(dst)
        entry["actual_sha256"] = actual_sha
        if actual_sha == expected_sha:
            to_delete.append(rel)
        else:
            keep.append({**entry, "reason": "modified"})

    plan: dict[str, object] = {
        "action": "uninstall",
        "dry_run": dry_run,
        "target": str(target),
        "files": [_posix(rel) for rel, _ in parsed]
        + [str(item.get("path")) for item in invalid],
        "install": [],
        "replace": [],
        "keep": keep,
        "delete": [_posix(rel) for rel in to_delete],
        "missing": missing,
        "invalid": invalid,
        "backups": [],
        "conflicts": [],
        "warnings": warnings,
    }
    if dry_run:
        _print_json(plan)
        return 0

    removed = 0
    for rel in to_delete:
        dst = target / rel
        # 删除前再确认一次不是符号链接，避免预检后被替换为链接而误删外部文件；
        # 到清单外的最后检查仍存在时间窗口，残余风险见模块说明，本函数只是尽量收敛。
        if dst.is_symlink() or not dst.is_file():
            continue
        dst.unlink()
        removed += 1

    # R2.5.27：keep 条目键名为 expected_sha256（非 sha256），旧写法
    # 按 sha256 取值恒落空导致非法条目在保留清单改写时丢键；invalid
    # 条目无 sha256 字段时取 expected_sha256，仍无则跳过（不伪造）。
    retained_entries: list[dict[str, object]] = [
        {"path": entry["path"], "sha256": entry["expected_sha256"]} for entry in keep
    ]
    for _item in invalid:
        if not isinstance(_item.get("path"), str):
            continue
        _sha = _item.get("sha256") or _item.get("expected_sha256")
        if isinstance(_sha, str):
            retained_entries.append({"path": _item["path"], "sha256": _sha})
    manifest_retained = False
    if retained_entries:
        retained_manifest = {
            **manifest,
            "version": MANIFEST_VERSION,
            "target": str(target),
            "files": retained_entries,
        }
        try:
            _atomic_write_json(manifest_path, retained_manifest)
            manifest_retained = True
        except OSError as exc:
            print(f"保留清单改写失败（文件本身未被误删）: {exc}", file=sys.stderr)
            manifest_retained = True
    else:
        manifest_path.unlink()

    # 只清理因删除而变空的内部目录，绝不删目标目录本身，也不跟随符号链接。
    # 向上递归至 target（不含 target），确保分层子目录删空后不留空壳。
    candidate_dirs = {(target / rel).parent for rel in to_delete}
    _cleanup_empty_dirs(target, candidate_dirs)

    _print_json(
        {
            "action": "uninstalled",
            "target": str(target),
            "removed": removed,
            "manifest_retained": manifest_retained,
            **plan,
        }
    )
    return 0


def main() -> int:
    _configure_stdio_utf8()
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "uninstall"):
        p = sub.add_parser(name)
        p.add_argument("--target", required=True, help="目标目录")
        p.add_argument("--dry-run", action="store_true", help="只打印计划")
        if name == "install":
            p.add_argument(
                "--force",
                action="store_true",
                help="允许覆盖已有文件（覆盖前先备份旧文件）",
            )
            p.add_argument(
                "--skill-dir",
                help="源 Skill 目录（缺省按脚本位置或 TENDERBLUEPRINT_SKILL_DIR 定位）",
            )
    args = parser.parse_args()
    if args.command == "install":
        return install(
            Path(args.target),
            args.dry_run,
            args.force,
            Path(args.skill_dir) if args.skill_dir else None,
        )
    return uninstall(Path(args.target), args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
