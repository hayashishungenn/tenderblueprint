"""Skill 安装/卸载脚本测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.install import MANIFEST, install, uninstall


def test_dry_run_does_not_write(tmp_path) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=True, force=False) == 0
    assert not target.exists()


def test_install_and_uninstall(tmp_path) -> None:
    target = tmp_path / "skills"
    assert install(target, dry_run=False, force=False) == 0
    assert (target / "SKILL.md").is_file()
    assert (target / "references" / "workflow.md").is_file()
    manifest = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["files"]
    unrelated = target / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    assert uninstall(target, dry_run=False) == 0
    assert not (target / "SKILL.md").exists()
    assert unrelated.is_file()
    assert not (target / MANIFEST).exists()


def test_install_refuses_overwrite(tmp_path) -> None:
    target = tmp_path / "skills"
    target.mkdir()
    (target / "SKILL.md").write_text("existing", encoding="utf-8")
    assert install(target, dry_run=False, force=False) == 2
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "existing"


def test_uninstall_without_manifest(tmp_path) -> None:
    assert uninstall(tmp_path, dry_run=False) == 1
