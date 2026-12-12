"""R01：递归清理的归属、允许根与链接逃逸防护（真实临时目录 + 哨兵文件）。

哨兵文件 sentinel.txt 在每次被拒绝的调用后必须原样保留在原处；
调用前实现不存在时本文件应导入失败（红灯），实现后全部用例必须真实执行删除防护。
Windows 符号链接权限不足时改用目录 junction（mklink /J），两者都不可用则按仓库惯例 skip。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tenderblueprint.workflow.state import (
    OWNERSHIP_MARKER_NAME,
    ProjectError,
    guarded_rmtree,
    init_project,
    mark_owned_directory,
    reset_owned_directory,
    reset_project_output_directory,
)

SENTINEL = "sentinel.txt"
SENTINEL_TEXT = "keep-me\n"


def _sentinel(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / SENTINEL
    path.write_text(SENTINEL_TEXT, encoding="utf-8")
    return path


def _assert_sentinel_intact(path: Path) -> None:
    assert path.is_file(), f"哨兵文件被删除: {path}"
    assert path.read_text(encoding="utf-8") == SENTINEL_TEXT


def _make_dir_link(link: Path, target: Path) -> None:
    """在 link 处创建指向 target 的目录链接；不可用时 skip（与仓库现有惯例一致）。"""
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform.startswith("win"):
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            timeout=60,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or b"").decode(
                "utf-8", errors="replace"
            ).strip()
            pytest.skip(f"Windows junction (mklink /J) 不可用，跳过链接逃逸用例: {detail}")
        return
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"符号链接不可用，跳过链接逃逸用例: {exc}")


def _assert_unsafe_cleanup(call) -> None:
    with pytest.raises(ProjectError) as excinfo:
        call()
    assert excinfo.value.code == "unsafe_cleanup", excinfo.value


# ---------------------------------------------------------------------------
# 允许根 / 祖先 / 用户目录 / 输入根
# ---------------------------------------------------------------------------


def test_guarded_rmtree_refuses_allowed_root_itself(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    sentinel = _sentinel(allowed)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(allowed, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)


def test_guarded_rmtree_refuses_user_home_and_ancestors(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    allowed.mkdir(parents=True)
    # 伪用户主目录（与真实 home 同位置关系：是允许根的祖先）+ 其哨兵。
    fake_home = tmp_path
    sentinel = _sentinel(fake_home / "home")
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            fake_home / "home", allowed_roots=[allowed], ownership="marker"
        )
    )
    _assert_sentinel_intact(sentinel)
    # 允许根的祖先本身同样拒绝。
    root_sentinel = _sentinel(tmp_path)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(tmp_path, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(root_sentinel)


def test_guarded_rmtree_refuses_outside_allowed_and_sibling(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    allowed.mkdir(parents=True)
    sibling = _sentinel(tmp_path / "other")
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            tmp_path / "other", allowed_roots=[allowed], ownership="marker"
        )
    )
    _assert_sentinel_intact(sentinel := sibling)


def test_guarded_rmtree_refuses_input_root_without_project_state(tmp_path: Path) -> None:
    # 固定子目录场景：项目根内 input/ 是输入根，没有 project-state 时不得删除。
    root = tmp_path / "proj"
    sentinel = _sentinel(root / "input")
    _assert_unsafe_cleanup(
        lambda: reset_project_output_directory(root, "input")
    )
    _assert_sentinel_intact(sentinel)


# ---------------------------------------------------------------------------
# 归属标记
# ---------------------------------------------------------------------------


def test_guarded_rmtree_refuses_unmarked_existing_directory(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    target = allowed / "proj"
    sentinel = _sentinel(target)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(target, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)
    assert not (target / "project-state.json").exists()


def test_guarded_rmtree_deletes_marked_owned_directory(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    target = allowed / "proj"
    _sentinel(target)
    mark_owned_directory(target)
    assert (target / OWNERSHIP_MARKER_NAME).is_file()
    assert guarded_rmtree(target, allowed_roots=[allowed], ownership="marker") is True
    assert not target.exists()


def test_reset_owned_directory_creates_marks_and_cleans(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    target = reset_owned_directory(
        allowed / "proj", allowed_roots=[allowed], ownership="marker"
    )
    assert target.is_dir()
    assert (target / OWNERSHIP_MARKER_NAME).is_file()
    _sentinel(target)
    again = reset_owned_directory(
        allowed / "proj", allowed_roots=[allowed], ownership="marker"
    )
    assert again == target
    assert not (target / SENTINEL).exists()
    assert (target / OWNERSHIP_MARKER_NAME).is_file()


def test_project_mode_requires_state_file_then_recognizes_fixed_subdir(
    tmp_path: Path,
) -> None:
    root = tmp_path / "proj"
    subdir = root / "analysis" / "drawings"
    sentinel = _sentinel(subdir)
    _assert_unsafe_cleanup(
        lambda: reset_project_output_directory(root, "analysis/drawings")
    )
    _assert_sentinel_intact(sentinel)
    # 项目状态文件是固定的归属证明；但须通过 schema 校验（"{}" 不算证明，
    # 见 S22d 用例）。此处用 init_project 写入有效状态后可重置固定子目录。
    init_project(root, name="清理守卫合成项目")
    result = reset_project_output_directory(root, "analysis/drawings")
    assert result == subdir.resolve()
    assert result.is_dir()
    assert not (result / SENTINEL).exists()


# ---------------------------------------------------------------------------
# 链接逃逸（符号链接 / junction）
# ---------------------------------------------------------------------------


def test_guarded_rmtree_refuses_directory_link_target(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    outside = tmp_path / "outside"
    sentinel = _sentinel(outside)
    link = allowed / "linkdir"
    _make_dir_link(link, outside)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(link, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)


def test_guarded_rmtree_refuses_intermediate_link_escape(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    outside = tmp_path / "outside"
    sentinel = _sentinel(outside / "sub")
    link = allowed / "link"
    _make_dir_link(link, outside)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            link / "sub", allowed_roots=[allowed], ownership="marker"
        )
    )
    _assert_sentinel_intact(sentinel)


def test_guarded_rmtree_refuses_descendant_link_escape(tmp_path: Path) -> None:
    allowed = tmp_path / "out"
    owned = allowed / "proj"
    owned.mkdir(parents=True)
    mark_owned_directory(owned)
    outside = tmp_path / "outside"
    sentinel = _sentinel(outside)
    _make_dir_link(owned / "inner-link", outside)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(owned, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)
    assert owned.is_dir()


def test_reset_project_output_refuses_escaping_intermediate_link(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    init_project(root, name="清理守卫链接合成项目")
    outside = tmp_path / "outside"
    sentinel = _sentinel(outside / "drawings")
    # init_project 已创建 analysis 目录，改成 junction 前先移除该空目录。
    import shutil as _shutil

    _shutil.rmtree(root / "analysis")
    _make_dir_link(root / "analysis", outside)
    _assert_unsafe_cleanup(
        lambda: reset_project_output_directory(root, "analysis/drawings")
    )
    _assert_sentinel_intact(sentinel)


# ---------------------------------------------------------------------------
# S22d：输入根词法绕过、无效状态证明、链接目标本身
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "relative",
    ["./input", "INPUT", "x/../input", "", ".", "..", "input", "Input/sub", r"input\sub", "./INPUT"],
)
def test_reset_project_output_refuses_input_bypasses(tmp_path: Path, relative: str) -> None:
    root = tmp_path / "proj"
    init_project(root, name="S22d 输入绕过合成项目")
    sentinel = _sentinel(root / "input")
    sub_sentinel = _sentinel(root / "input" / "sub")
    _assert_unsafe_cleanup(lambda: reset_project_output_directory(root, relative))
    _assert_sentinel_intact(sentinel)
    _assert_sentinel_intact(sub_sentinel)


@pytest.mark.parametrize(
    "state_text",
    ["", "坏 JSON 不是对象\n", "{}\n", '{"schema_version": "1.0.0"}\n'],
)
def test_guarded_rmtree_refuses_invalid_project_state_proof(tmp_path: Path, state_text: str) -> None:
    allowed = tmp_path / "cache"
    target = allowed / "proj"
    sentinel = _sentinel(target)
    (target / "project-state.json").write_text(state_text, encoding="utf-8")
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(target, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(target, allowed_roots=[allowed], ownership="project_state")
    )
    _assert_sentinel_intact(sentinel)
    # reset_project_output_directory 同样不把无效状态当作项目归属证明。
    _assert_unsafe_cleanup(
        lambda: reset_project_output_directory(target, "analysis/drawings")
    )
    _assert_sentinel_intact(sentinel)


def test_guarded_rmtree_refuses_link_target_pointing_inside_allowed(tmp_path: Path) -> None:
    # 目标自身是 junction（即使解析后落在允许根内也不跟随删除）。
    allowed = tmp_path / "out"
    real = allowed / "real"
    sentinel = _sentinel(real)
    link = allowed / "linkdir"
    _make_dir_link(link, real)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(link, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)
    _assert_unsafe_cleanup(
        lambda: reset_owned_directory(link, allowed_roots=[allowed], ownership="marker")
    )
    _assert_sentinel_intact(sentinel)


def test_reset_project_output_refuses_link_target_itself(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    init_project(root, name="S22d 链接目标合成项目")
    outside = tmp_path / "outside"
    sentinel = _sentinel(outside)
    _make_dir_link(root / "analysis" / "drawings", outside)
    _assert_unsafe_cleanup(
        lambda: reset_project_output_directory(root, "analysis/drawings")
    )
    _assert_sentinel_intact(sentinel)


def test_reset_project_output_refuses_descendant_link(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    init_project(root, name="S22d 后代链接合成项目")
    drawings = root / "analysis" / "drawings"
    _sentinel(drawings)
    outside = tmp_path / "outside"
    sentinel = _sentinel(outside)
    _make_dir_link(drawings / "inner-link", outside)
    _assert_unsafe_cleanup(
        lambda: reset_project_output_directory(root, "analysis/drawings")
    )
    _assert_sentinel_intact(sentinel)
