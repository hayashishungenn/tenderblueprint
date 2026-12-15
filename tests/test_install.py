"""Skill 安装/卸载脚本测试：哈希复验、路径安全、dry-run、force、幂等。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

from scripts.install import (
    BACKUP_ROOT,
    MANIFEST,
    SKILL_DIR,
    _safe_rel,
    install,
    uninstall,
)


def _json_stdout(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def _load_manifest(target: Path) -> dict:
    return json.loads((target / MANIFEST).read_text(encoding="utf-8"))


def _save_manifest(target: Path, manifest: dict) -> None:
    (target / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _symlink(src: Path, dst: Path, *, is_dir: bool = False) -> None:
    try:
        os.symlink(src, dst, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境无法创建符号链接（Windows 需开发者模式/提权）")


def _junction(src: Path, dst: Path) -> None:
    """创建 Windows Junction（无需提权）；非 Windows 或失败则跳过用例。"""
    import subprocess
    import sys

    if sys.platform != "win32":
        pytest.skip("Junction 仅 Windows 可用")
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    # 悬空 junction（目标不存在）时 dst.exists() 为 False（跟随链接），
    # 须以 lexists 判链接本身存在（mklink 返回 0 且输出 Junction created）。
    import os

    if proc.returncode != 0 or not os.path.lexists(dst):
        pytest.skip(f"当前环境无法创建 Junction: {proc.stderr.strip() or proc.stdout.strip()}")


def test_dry_run_does_not_write(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=True, force=False) == 0
    assert not target.exists()
    plan = _json_stdout(capsys)
    assert "SKILL.md" in plan["install"]
    assert "references/core/workflow.md" in plan["install"]


def test_install_and_uninstall(tmp_path) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    assert (target / "SKILL.md").is_file()
    assert (target / "references" / "core" / "workflow.md").is_file()
    manifest = _load_manifest(target)
    assert manifest["files"]
    # manifest 每个条目的 sha256 必须与安装后的实际文件一致。
    for entry in manifest["files"]:
        actual = hashlib.sha256((target / entry["path"]).read_bytes()).hexdigest()
        assert entry["sha256"] == actual
    unrelated = target / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    assert uninstall(target, dry_run=False) == 0
    assert not (target / "SKILL.md").exists()
    assert unrelated.is_file()
    assert not (target / MANIFEST).exists()
    # 目标目录本身（含保留文件）不得被删。
    assert target.is_dir()


def test_install_refuses_overwrite(tmp_path) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    (target / "SKILL.md").write_text("existing", encoding="utf-8")
    assert install(target, dry_run=False, force=False) == 2
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "existing"
    assert not (target / MANIFEST).exists()


def test_install_dry_run_refuses_overwrite_and_writes_nothing(tmp_path) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    (target / "SKILL.md").write_text("existing", encoding="utf-8")
    assert install(target, dry_run=True, force=False) == 2
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "existing"
    assert not (target / MANIFEST).exists()


def test_uninstall_without_manifest_is_idempotent(tmp_path, capsys) -> None:
    # 新语义：从未安装/已卸载时重复 uninstall 返回 0 且不删除任何文件。
    keep = tmp_path / "keep.txt"
    keep.write_text("mine", encoding="utf-8")
    assert uninstall(tmp_path, dry_run=False) == 0
    plan = _json_stdout(capsys)
    assert plan["already_uninstalled"] is True
    assert plan["removed"] == 0
    assert keep.read_text(encoding="utf-8") == "mine"


def test_repeated_uninstall_is_idempotent(tmp_path) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    unrelated = target / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    assert uninstall(target, dry_run=False) == 0
    assert uninstall(target, dry_run=False) == 0
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert not (target / "SKILL.md").exists()


def test_uninstall_keeps_modified_file_and_reports(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    (target / "SKILL.md").write_text("user edited", encoding="utf-8")

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    # 被用户改过的文件保留并报告 modified，未改的删除。
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "user edited"
    assert not (target / "references" / "core" / "workflow.md").exists()
    kept = {entry["path"]: entry for entry in report["keep"]}
    assert kept["SKILL.md"]["reason"] == "modified"
    assert kept["SKILL.md"]["expected_sha256"] != kept["SKILL.md"]["actual_sha256"]
    assert "references/core/workflow.md" in report["delete"]
    # 保留了修改文件，清单改写为仅剩保留条目；恢复原内容后可再次卸载干净。
    retained = _load_manifest(target)
    assert [entry["path"] for entry in retained["files"]] == ["SKILL.md"]
    (target / "SKILL.md").write_bytes((SKILL_DIR / "SKILL.md").read_bytes())
    assert uninstall(target, dry_run=False) == 0
    assert not (target / "SKILL.md").exists()
    assert not (target / MANIFEST).exists()


def test_uninstall_reports_missing_file(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    (target / "references" / "core" / "workflow.md").unlink()

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    assert "references/core/workflow.md" in report["missing"]
    assert not (target / "SKILL.md").exists()
    assert not (target / MANIFEST).exists()


def test_uninstall_dry_run_reports_delete_and_keep_without_writing(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    edited = target / "references" / "core" / "workflow.md"
    edited.write_text("user edited workflow", encoding="utf-8")
    manifest_before = (target / MANIFEST).read_bytes()

    assert uninstall(target, dry_run=True) == 0
    plan = _json_stdout(capsys)
    assert "SKILL.md" in plan["delete"]
    kept = {entry["path"]: entry for entry in plan["keep"]}
    assert kept["references/core/workflow.md"]["reason"] == "modified"
    # dry-run 不写任何东西。
    assert edited.read_text(encoding="utf-8") == "user edited workflow"
    assert (target / MANIFEST).read_bytes() == manifest_before
    assert (target / "SKILL.md").is_file()


def test_force_overwrite_backs_up_previous_content(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    (target / "SKILL.md").write_text("user edit v1", encoding="utf-8")

    assert install(target, dry_run=False, force=True) == 0
    report = _json_stdout(capsys)
    # 覆盖后内容回到源版本，旧内容已备份。
    assert (target / "SKILL.md").read_bytes() == (SKILL_DIR / "SKILL.md").read_bytes()
    backups = [Path(p) for p in report["backups"]]
    assert backups
    skill_backup = next(p for p in backups if p.name == "SKILL.md")
    assert skill_backup.read_text(encoding="utf-8") == "user edit v1"
    assert BACKUP_ROOT in skill_backup.as_posix()
    # 新 manifest 与覆盖后的文件哈希一致。
    for entry in _load_manifest(target)["files"]:
        actual = hashlib.sha256((target / entry["path"]).read_bytes()).hexdigest()
        assert entry["sha256"] == actual


def test_force_reinstall_identical_files_backs_up_only_manifest(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()

    assert install(target, dry_run=False, force=True) == 0
    report = _json_stdout(capsys)
    assert "SKILL.md" in report["identical"]
    # 内容没变的文件不产生内容备份；只有旧 manifest 被备份。
    assert report["backups"]
    assert all(Path(p).name == MANIFEST for p in report["backups"])
    assert not list((target / BACKUP_ROOT).rglob("SKILL.md"))


def test_install_dry_run_with_force_reports_plan_without_writing(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    skill_before = (target / "SKILL.md").read_bytes()
    manifest_before = (target / MANIFEST).read_bytes()

    assert install(target, dry_run=True, force=True) == 0
    plan = _json_stdout(capsys)
    assert "SKILL.md" in plan["identical"]
    assert plan["install"] == []
    assert (target / "SKILL.md").read_bytes() == skill_before
    assert (target / MANIFEST).read_bytes() == manifest_before
    assert not (target / BACKUP_ROOT).exists()


def test_manifest_corrupt_json_refuses_uninstall(tmp_path) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    (target / MANIFEST).write_text("{ not json", encoding="utf-8")

    assert uninstall(target, dry_run=False) == 1
    assert (target / "SKILL.md").is_file()
    assert (target / MANIFEST).read_text(encoding="utf-8") == "{ not json"


@pytest.mark.parametrize(
    "payload",
    [
        {"files": "not-a-list"},
        {"files": [{"path": "SKILL.md"}]},
        {"files": [{"path": "SKILL.md", "sha256": "xyz"}]},
        {"files": ["SKILL.md"]},
        ["top-level-list"],
    ],
)
def test_manifest_bad_structure_refuses_uninstall(tmp_path, payload) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    _save_manifest(target, payload)

    assert uninstall(target, dry_run=False) == 1
    assert (target / "SKILL.md").is_file()
    assert json.loads((target / MANIFEST).read_text(encoding="utf-8")) == payload


def test_manifest_path_traversal_never_deletes_outside(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    victim = tmp_path / "victim.txt"
    victim.write_text("do not delete", encoding="utf-8")
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()

    manifest = _load_manifest(target)
    victim_sha = _sha256_text("do not delete")
    manifest["files"].extend(
        [
            {"path": "../victim.txt", "sha256": victim_sha},
            {"path": victim.absolute().as_posix(), "sha256": victim_sha},
            {"path": "..\\victim.txt", "sha256": victim_sha},
            {"path": MANIFEST, "sha256": victim_sha},
        ]
    )
    _save_manifest(target, manifest)

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    # 目标外的文件和目标内的合法安装文件都按预期处理：外面的不动，合法的删除。
    assert victim.read_text(encoding="utf-8") == "do not delete"
    assert not (target / "SKILL.md").exists()
    invalid_paths = {entry["path"] for entry in report["invalid"]}
    assert "../victim.txt" in invalid_paths
    assert victim.absolute().as_posix() in invalid_paths
    assert "..\\victim.txt" in invalid_paths
    assert MANIFEST in invalid_paths


def test_uninstall_symlink_entry_kept_and_outside_untouched(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    outside = tmp_path / "outside.txt"
    outside.write_text("outside content", encoding="utf-8")
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    link = target / "SKILL.md"
    link.unlink()
    _symlink(outside, link)

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    kept = {entry["path"]: entry for entry in report["keep"]}
    assert kept["SKILL.md"]["reason"] == "symlink"
    assert link.is_symlink()
    assert outside.read_text(encoding="utf-8") == "outside content"


def test_install_symlink_destination_replaced_only_with_force(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("sentinel", encoding="utf-8")
    link = target / "SKILL.md"
    _symlink(outside, link)

    # 默认（无 --force）：拒绝，链接和外部文件都不动。
    assert install(target, dry_run=False, force=False) == 2
    assert link.is_symlink()
    assert outside.read_text(encoding="utf-8") == "sentinel"
    capsys.readouterr()

    # --force：替换链接本身为普通文件，外部文件不受影响，并明确报告。
    assert install(target, dry_run=False, force=True) == 0
    report = _json_stdout(capsys)
    assert "SKILL.md" in report["replace_symlinks"]
    assert not link.is_symlink()
    assert link.read_bytes() == (SKILL_DIR / "SKILL.md").read_bytes()
    assert outside.read_text(encoding="utf-8") == "sentinel"


def test_install_refuses_symlink_parent_escape(tmp_path) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    _symlink(outside_dir, target / "references", is_dir=True)

    # references/ 是逃逸到目标外的符号链接：整体预检拒绝，不产生部分写入。
    assert install(target, dry_run=False, force=True) == 2
    assert list(outside_dir.iterdir()) == []
    assert not (target / "SKILL.md").exists()


def test_install_target_must_not_be_source_dir(tmp_path) -> None:
    before = (SKILL_DIR / "SKILL.md").read_bytes()
    assert install(SKILL_DIR, dry_run=False, force=True) == 2
    assert (SKILL_DIR / "SKILL.md").read_bytes() == before


def test_uninstall_keeps_unrelated_nested_file_and_dirs(tmp_path) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    keep = target / "references" / "keep.txt"
    keep.write_text("keep", encoding="utf-8")

    assert uninstall(target, dry_run=False) == 0
    assert not (target / "references" / "core" / "workflow.md").exists()
    assert keep.read_text(encoding="utf-8") == "keep"
    # references 目录因仍含用户文件而保留。
    assert (target / "references").is_dir()


@pytest.mark.parametrize(
    "raw",
    [
        r"C:\Windows\win.ini",
        "C:/Windows/win.ini",
        "C:foo",
        r"\\server\share\x",
        "//server/share/x",
        r"\Windows\win.ini",
        "/etc/passwd",
        "../outside.txt",
        r"..\outside.txt",
        r"data\sources.json",
        "a/b\\c.txt",
        "data/../sources.json",
        "",
    ],
)
def test_safe_rel_rejects_windows_drive_unc_and_mixed_separators(raw) -> None:
    assert _safe_rel(raw) is None


@pytest.mark.parametrize(
    "raw", ["SKILL.md", "references/core/workflow.md", "references/sub/page.md"]
)
def test_safe_rel_accepts_portable_relative_paths(raw) -> None:
    assert _safe_rel(raw) == Path(raw)


def test_uninstall_manifest_windows_drive_and_unc_paths_never_delete_outside(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    victim = tmp_path / "victim.txt"
    victim.write_text("do not delete", encoding="utf-8")
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()

    raw_paths = [
        r"C:\victim.txt",
        "C:/victim.txt",
        "C:victim.txt",
        r"\\server\share\victim.txt",
        "//server/share/victim.txt",
        r"data\..\victim.txt",
    ]
    manifest = _load_manifest(target)
    victim_sha = _sha256_text("do not delete")
    manifest["files"].extend(
        {"path": raw_path, "sha256": victim_sha} for raw_path in raw_paths
    )
    _save_manifest(target, manifest)

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    assert victim.read_text(encoding="utf-8") == "do not delete"
    assert not (target / "SKILL.md").exists()
    invalid_paths = {entry["path"] for entry in report["invalid"]}
    assert set(raw_paths) <= invalid_paths


def test_install_dangling_symlink_destination_replaced_only_with_force(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    missing_outside = tmp_path / "missing-outside.txt"
    link = target / "SKILL.md"
    _symlink(missing_outside, link)

    assert install(target, dry_run=False, force=False) == 2
    assert link.is_symlink()
    assert not missing_outside.exists()
    capsys.readouterr()

    assert install(target, dry_run=False, force=True) == 0
    report = _json_stdout(capsys)
    assert "SKILL.md" in report["replace_symlinks"]
    assert not link.is_symlink()
    assert link.read_bytes() == (SKILL_DIR / "SKILL.md").read_bytes()
    assert not missing_outside.exists()


def test_uninstall_dangling_symlink_entry_kept_and_outside_untouched(
    tmp_path, capsys
) -> None:
    target = tmp_path / "skills"
    missing_outside = tmp_path / "missing-outside.txt"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    link = target / "SKILL.md"
    link.unlink()
    _symlink(missing_outside, link)

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    kept = {entry["path"]: entry for entry in report["keep"]}
    assert kept["SKILL.md"]["reason"] == "symlink"
    assert kept["SKILL.md"]["actual_sha256"] is None
    assert link.is_symlink()
    assert not missing_outside.exists()
    assert not (target / "references" / "core" / "workflow.md").exists()
    retained = _load_manifest(target)
    assert [entry["path"] for entry in retained["files"]] == ["SKILL.md"]


def test_install_dangling_parent_symlink_escape_is_refused(tmp_path) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    missing_outside_dir = tmp_path / "missing-outside"
    _symlink(missing_outside_dir, target / "references", is_dir=True)

    assert install(target, dry_run=False, force=True) == 2
    assert not missing_outside_dir.exists()
    assert not (target / "SKILL.md").exists()
    assert (target / "references").is_symlink()


def test_uninstall_parent_symlink_escape_never_deletes_outside(tmp_path, capsys) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    capsys.readouterr()
    workflow_bytes = (target / "references" / "core" / "workflow.md").read_bytes()
    outside_container = tmp_path / "outside-refs"
    (target / "references").rename(outside_container)
    _symlink(outside_container, target / "references", is_dir=True)
    outside_workflow = outside_container / "core" / "workflow.md"
    assert outside_workflow.read_bytes() == workflow_bytes

    assert uninstall(target, dry_run=False) == 0
    report = _json_stdout(capsys)
    assert outside_workflow.read_bytes() == workflow_bytes
    assert (target / "references").is_symlink()
    assert not (target / "SKILL.md").exists()
    invalid = {entry["path"]: entry for entry in report["invalid"]}
    assert invalid["references/core/workflow.md"]["reason"] == "path_escapes_target"


# --- S03：源定位与安装后运行器 -------------------------------------------


def _make_minimal_skill(parent: Path) -> Path:
    skill = parent / "src-skill"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text("minimal skill\n", encoding="utf-8")
    (skill / "references" / "note.md").write_text("note\n", encoding="utf-8")
    return skill


def test_install_explicit_skill_dir(tmp_path) -> None:
    source = _make_minimal_skill(tmp_path)
    target = tmp_path / "harness" / "skills"
    assert install(target, dry_run=False, force=False, skill_dir=source) == 0
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "minimal skill\n"
    assert (target / "references" / "note.md").is_file()
    manifest = _load_manifest(target)
    assert manifest["source"] == str(source.resolve())


def test_install_explicit_skill_dir_without_skill_md_refused(tmp_path) -> None:
    empty = tmp_path / "empty-skill"
    empty.mkdir()
    target = tmp_path / "harness" / "skills"
    assert install(target, dry_run=False, force=False, skill_dir=empty) == 1
    assert not (target / "SKILL.md").exists()


def test_install_env_skill_dir_override(tmp_path, monkeypatch) -> None:
    source = _make_minimal_skill(tmp_path)
    monkeypatch.setenv("TENDERBLUEPRINT_SKILL_DIR", str(source))
    target = tmp_path / "harness" / "skills"
    assert install(target, dry_run=False, force=False) == 0
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "minimal skill\n"


def test_installed_files_byte_identical_to_source(tmp_path) -> None:
    target = tmp_path / "harness" / "skills"
    assert install(target, dry_run=False, force=False) == 0
    for entry in _load_manifest(target)["files"]:
        rel = Path(entry["path"])
        assert (target / rel).read_bytes() == (SKILL_DIR / rel).read_bytes(), rel
    wrapper_rel = Path("scripts") / "run_tenderblueprint.py"
    assert (target / wrapper_rel).is_file()


def _load_wrapper_from(path: Path):
    spec = importlib.util.spec_from_file_location("tb_installed_wrapper", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_installed_wrapper_locates_runtime_and_runs_derive(tmp_path, capfd) -> None:
    target = tmp_path / "harness" / "skills"
    assert install(target, dry_run=False, force=False) == 0
    wrapper_path = target / "scripts" / "run_tenderblueprint.py"
    # 分发内容与源一致。
    assert wrapper_path.read_bytes() == (
        SKILL_DIR / "scripts" / "run_tenderblueprint.py"
    ).read_bytes()
    wrapper = _load_wrapper_from(wrapper_path)
    assert wrapper.locate_runtime() is not None
    assert wrapper.main(["derive", "--list", "--json"]) == 0
    assert '"boq"' in capfd.readouterr().out


def test_force_upgrade_prunes_stale_unchanged_keeps_modified(tmp_path, capsys) -> None:
    # S56：--force 升级清理旧清单中已移除的残留文件；未改删除（先备份），已改保留。
    source_v1 = _make_minimal_skill(tmp_path / "v1")
    (source_v1 / "references" / "old.md").write_text("old v1\n", encoding="utf-8")
    (source_v1 / "references" / "keep.md").write_text("keep v1\n", encoding="utf-8")
    target = tmp_path / "harness" / "skills"
    assert install(target, dry_run=False, force=False, skill_dir=source_v1) == 0
    capsys.readouterr()
    (target / "references" / "keep.md").write_text("user edited keep\n", encoding="utf-8")

    source_v2 = _make_minimal_skill(tmp_path / "v2")
    assert install(target, dry_run=False, force=True, skill_dir=source_v2) == 0
    report = _json_stdout(capsys)
    assert "references/old.md" in report["prune_delete"]
    assert report["prune_keep"]
    kept_paths = {entry["path"]: entry["reason"] for entry in report["prune_keep"]}
    assert kept_paths.get("references/keep.md") == "modified"
    assert not (target / "references" / "old.md").exists()
    assert (target / "references" / "keep.md").read_text(encoding="utf-8") == "user edited keep\n"
    # 已删除残留有备份。
    backups = [Path(p) for p in report["backups"]]
    assert any(p.name == "old.md" for p in backups)


def test_uninstall_reclaims_deep_empty_dirs(tmp_path) -> None:
    # S56：uninstall 向上递归回收深层空子目录（references/core/ 等分层目录删空后不留空壳）。
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    assert uninstall(target, dry_run=False) == 0
    assert not (target / "SKILL.md").exists()
    assert not (target / "references" / "core").exists()
    assert not (target / "references").exists()


# --- S61.1 共享卸载隔离 -----------------------------------------------------


def _make_shared_entity(root: Path) -> Path:
    """临时共享实体目录与清单（仅临时环境，禁止对真实 Harness 做卸载试验）。"""
    entity = root / "shared"
    entity.mkdir(parents=True)
    (entity / "SKILL.md").write_text("shared skill\n", encoding="utf-8")
    (entity / "note.txt").write_text("original note\n", encoding="utf-8")
    files = [
        {"path": "SKILL.md", "sha256": _sha256_text("shared skill\n")},
        {"path": "note.txt", "sha256": _sha256_text("original note\n")},
    ]
    (entity / MANIFEST).write_text(
        json.dumps({"version": 1, "target": str(entity), "files": files}, indent=2),
        encoding="utf-8",
    )
    return entity


def test_shared_uninstall_via_junction_keeps_entity(tmp_path, capsys) -> None:
    # S61.1：从 Junction 端卸载仅解除该链接，实体文件与哈希不变。
    entity = _make_shared_entity(tmp_path)
    before = {
        name: hashlib.sha256((entity / name).read_bytes()).hexdigest()
        for name in ("SKILL.md", "note.txt")
    }
    link_end = tmp_path / "link-end"
    _junction(entity, link_end)

    assert uninstall(link_end, dry_run=True) == 0
    plan = _json_stdout(capsys)
    assert plan["link_only"] is True
    assert plan["ancestor_link_ambiguous"] is False
    assert link_end.exists()
    assert (entity / "SKILL.md").exists()

    assert uninstall(link_end, dry_run=False) == 0
    report = _json_stdout(capsys)
    assert report["action"] == "uninstalled"
    assert report["link_only"] is True
    assert report["removed"] == 1
    assert not link_end.exists()
    for name, digest in before.items():
        assert (entity / name).exists()
        assert hashlib.sha256((entity / name).read_bytes()).hexdigest() == digest


def test_shared_uninstall_entity_end_honors_manifest_and_modified(tmp_path, capsys) -> None:
    # S61.1：实体端卸载仍按清单与哈希删除，用户修改的文件保留并报告。
    source = _make_minimal_skill(tmp_path / "src")
    entity = tmp_path / "shared"
    assert install(entity, dry_run=False, force=False, skill_dir=source) == 0
    capsys.readouterr()
    (entity / "references" / "note.md").write_text("user edited note\n", encoding="utf-8")

    assert uninstall(entity, dry_run=False) == 0
    report = _json_stdout(capsys)
    assert "SKILL.md" in report["delete"]
    kept = {entry["path"]: entry for entry in report["keep"]}
    assert kept["references/note.md"]["reason"] == "modified"
    assert not (entity / "SKILL.md").exists()
    assert (entity / "references" / "note.md").read_text(encoding="utf-8") == "user edited note\n"
    assert (entity / MANIFEST).exists()


def test_shared_uninstall_dangling_junction_only_unlinks(tmp_path, capsys) -> None:
    # S61.1：断链 Junction 卸载只解除链接本身，不创建缺失指向、不删实体。
    missing_target = tmp_path / "missing-target"
    dangling = tmp_path / "dangling-end"
    _junction(missing_target, dangling)

    assert uninstall(dangling, dry_run=False) == 0
    report = _json_stdout(capsys)
    assert report["link_only"] is True
    assert not dangling.exists()
    assert not missing_target.exists()
