"""S48 全新安装演练测试：wheel 内容检查 + 仓外 venv 安装（显式开启）。

仓外 venv 安装演练耗时且依赖本机 uv 缓存，默认跳过并给出开启方式；
脚本入口可直接实跑：
  uv run python scripts/s48_handover_drill.py --work-dir <仓外目录>
开启本测试：S48_RUN_FRESH_INSTALL=1 uv run --extra dev pytest tests/test_s48_wheel_install.py::test_fresh_install_drill_in_venv -q
"""
from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _uv() -> str | None:
    return shutil.which("uv")


def _build_wheel(tmp_path: Path) -> Path:
    uv = _uv()
    if uv is None:
        pytest.skip("uv 不可用，无法构建 wheel（仓外安装演练阻塞，原因已记录于本 skip）")
    dist = tmp_path / "dist"
    proc = subprocess.run(
        [uv, "build", "--wheel", "--out-dir", str(dist)],
        cwd=str(REPO_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=600,
    )
    assert proc.returncode == 0, f"wheel 构建失败（不得伪造通过）:\n{proc.stderr[-2000:]}"
    wheels = sorted(dist.glob("*.whl"))
    assert wheels, "wheel 构建未产出 .whl"
    return wheels[0]


def test_wheel_contains_skill_core_and_resources(tmp_path):
    wheel = _build_wheel(tmp_path)
    with zipfile.ZipFile(wheel) as zf:
        names = set(zf.namelist())
    for expected in (
        "tenderblueprint/skill/__init__.py",
        "tenderblueprint/skill/intent.py",
        "tenderblueprint/skill/state.py",
        "tenderblueprint/skill/capability.py",
        "tenderblueprint/skill/region.py",
        "tenderblueprint/skill/drills.py",
        "tenderblueprint/skills/tenderblueprint/SKILL.md",
        "tenderblueprint/skills/tenderblueprint/references/core/routing-and-state.md",
        "tenderblueprint/skills/tenderblueprint/references/engineering/engineering-calculations.md",
        "tenderblueprint/skills/tenderblueprint/scripts/_runtime.py",
        "tenderblueprint/skills/tenderblueprint/scripts/intent_entry.py",
        "tenderblueprint/skills/tenderblueprint/scripts/s48_entry.py",
        "tenderblueprint/templates/document/base.typ",
        "tenderblueprint/templates/visual/base.typ",
        "tenderblueprint/engineering/data/steel_sections.json",
        "tenderblueprint/engineering/data/construction_materials.json",
        "tenderblueprint/standards/data/standards_catalog.json",
    ):
        assert expected in names, f"wheel 缺少 {expected}"
    assert any(n.startswith("tenderblueprint/schemas/") and n.endswith(".json") for n in names)
    assert not any("__pycache__" in n or n.endswith(".pyc") for n in names), "wheel 不得含 __pycache__/.pyc"


@pytest.mark.skipif(
    os.environ.get("S48_RUN_FRESH_INSTALL") != "1",
    reason="仓外 venv 安装演练默认跳过；设置 S48_RUN_FRESH_INSTALL=1 开启，或运行 scripts/s48_handover_drill.py 实跑",
)
def test_fresh_install_drill_in_venv(tmp_path):
    from tenderblueprint.skill.drills import fresh_install_drill

    result = fresh_install_drill(tmp_path / "fresh-install")
    assert result["status"] == "passed", str(result.get("details"))[:3000]
    projects = result["details"]["projects"]
    for key in ("pure_template", "single_chapter", "dual_document", "dual_visual"):
        assert projects[key]["pdf_exists"] is True
    assert "site-packages" in str(result["details"].get("imported_from") or "")
    assert str(REPO_ROOT) not in str(result["details"].get("imported_from") or "")
