"""资源定位契约测试：源码模式、包内优先、缺失显式失败、版本校验、Skill 分发一致性。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

import tenderblueprint.resources as resources
from tenderblueprint import __version__
from tenderblueprint.resources import resource_root, skill_root

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SKILL_DIR = ROOT / "skills" / "tenderblueprint"


def _skill_md_text(version: str | None = __version__) -> str:
    version_line = f'  version: "{version}"\n' if version is not None else ""
    return (
        "---\n"
        "name: tenderblueprint\n"
        "description: 技术标编制测试技能\n"
        "license: MIT\n"
        "metadata:\n"
        f"{version_line}"
        "---\n\n# 测试技能\n"
    )


def _write_skill_md(directory: Path, version: str | None = __version__) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "SKILL.md"
    path.write_text(_skill_md_text(version), encoding="utf-8")
    return path


def _load_wrapper(path: Path):
    spec = importlib.util.spec_from_file_location("tb_run_wrapper", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- 源码布局 ------------------------------------------------------------


def test_source_layout_resource_roots_exist_with_markers() -> None:
    assert (resource_root("schemas") / "document-config.schema.json").is_file()
    assert (resource_root("templates") / "document" / "base.typ").is_file()
    assert (resource_root("templates") / "visual" / "base.typ").is_file()
    assert (resource_root("scripts") / "install.py").is_file()
    assert (resource_root("skills") / "tenderblueprint" / "SKILL.md").is_file()


def test_skill_root_in_source_layout() -> None:
    assert skill_root().resolve() == SOURCE_SKILL_DIR.resolve()


# --- 包内优先与源码回退 ----------------------------------------------------


def test_resource_root_prefers_packaged_over_source(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "fakeroot" / "src" / "tenderblueprint"
    packaged_schemas = package_root / "schemas"
    packaged_schemas.mkdir(parents=True)
    (packaged_schemas / "packaged-marker.txt").write_text("pkg", encoding="utf-8")
    # 源码回退位（parents[1] 下同名）放不同标记，证明包内优先。
    fallback_schemas = tmp_path / "fakeroot" / "src" / "schemas"
    fallback_schemas.mkdir(parents=True)
    (fallback_schemas / "fallback-marker.txt").write_text("src", encoding="utf-8")

    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    assert resource_root("schemas") == packaged_schemas


def test_resource_root_falls_back_to_source_root(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "repo" / "src" / "tenderblueprint"
    package_root.mkdir(parents=True)
    fallback_templates = tmp_path / "repo" / "templates"
    fallback_templates.mkdir()
    (fallback_templates / "marker.txt").write_text("src", encoding="utf-8")

    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    assert resource_root("templates") == fallback_templates


def test_resource_root_missing_raises_explicit_error(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "repo" / "src" / "tenderblueprint"
    package_root.mkdir(parents=True)
    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    with pytest.raises(FileNotFoundError, match="资源根不存在"):
        resource_root("templates")


@pytest.mark.parametrize(
    "raw",
    [
        "",
        " ",
        ".",
        "..",
        "../outside",
        "/etc/passwd",
        "a/b",
        r"a\b",
        r"C:\Windows\win.ini",
        "C:win.ini",
        "//server/share",
    ],
)
def test_resource_root_rejects_unsafe_names(raw) -> None:
    with pytest.raises(ValueError):
        resource_root(raw)


# --- skill_root 布局与版本校验 -------------------------------------------


def test_skill_root_nested_packaged_layout(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "site-packages" / "tenderblueprint"
    nested = package_root / "skills" / "tenderblueprint"
    _write_skill_md(nested)
    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    assert skill_root() == nested


def test_skill_root_flat_layout(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "pkg" / "tenderblueprint"
    flat = package_root / "skills"
    _write_skill_md(flat)
    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    assert skill_root() == flat


def test_skill_root_version_mismatch_raises(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "pkg" / "tenderblueprint"
    _write_skill_md(package_root / "skills" / "tenderblueprint", version="9.9.9")
    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    with pytest.raises(RuntimeError, match="版本"):
        skill_root()
    # 显式关闭校验时返回目录本身。
    assert skill_root(verify_version=False) == (
        package_root / "skills" / "tenderblueprint"
    )


def test_skill_root_missing_version_field_raises(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "pkg" / "tenderblueprint"
    _write_skill_md(
        package_root / "skills" / "tenderblueprint", version=None
    )
    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    with pytest.raises(RuntimeError, match="缺少版本"):
        skill_root()


def test_skill_root_missing_skill_md_raises(tmp_path, monkeypatch) -> None:
    package_root = tmp_path / "pkg" / "tenderblueprint"
    (package_root / "skills").mkdir(parents=True)
    monkeypatch.setattr(resources, "PACKAGE_ROOT", package_root)
    with pytest.raises(FileNotFoundError, match="SKILL.md"):
        skill_root()


# --- 源与分发一致性 --------------------------------------------------------


def test_install_skill_dir_matches_resources_skill_root() -> None:
    from scripts.install import SKILL_DIR

    assert SKILL_DIR.resolve() == skill_root().resolve()


def test_install_collect_matches_skill_root_files() -> None:
    from scripts.install import collect

    root = skill_root()
    expected = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and "__pycache__" not in path.parts
        and path.suffix != ".pyc"
    }
    actual = {path.as_posix() for path in collect()}
    assert actual == expected
    assert "scripts/run_tenderblueprint.py" in actual
    assert "references/core/tool-usage.md" in actual
    assert "references/authoring/reference-library.md" in actual


# --- 安装后运行器定位（run_tenderblueprint.py） ----------------------------


def test_wrapper_locates_runtime_in_current_env(monkeypatch) -> None:
    monkeypatch.delenv("TENDERBLUEPRINT_BIN", raising=False)
    wrapper = _load_wrapper(skill_root() / "scripts" / "run_tenderblueprint.py")
    located = wrapper.locate_runtime()
    assert located is not None
    assert located[0] in ("exec", "import")


def test_wrapper_env_bin_takes_priority(tmp_path, monkeypatch) -> None:
    fake_bin = tmp_path / "tb-bin"
    fake_bin.write_text("fake", encoding="utf-8")
    monkeypatch.setenv("TENDERBLUEPRINT_BIN", str(fake_bin))
    wrapper = _load_wrapper(skill_root() / "scripts" / "run_tenderblueprint.py")
    assert wrapper.locate_runtime() == ("exec", str(fake_bin))


def test_wrapper_missing_runtime_returns_2(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("TENDERBLUEPRINT_BIN", str(tmp_path / "no-such-bin"))
    monkeypatch.delenv("TENDERBLUEPRINT_SRC", raising=False)
    monkeypatch.delenv("UV_TOOL_DIR", raising=False)
    import _runtime as _rt  # noqa: E402 - 与 wrapper 共用同一模块对象

    monkeypatch.setattr(_rt.shutil, "which", lambda name, path=None: None)
    monkeypatch.setattr(_rt, "_uv_tool_site_packages", lambda: [])
    monkeypatch.setattr(_rt, "ensure_package_importable", lambda module="tenderblueprint": False)
    monkeypatch.setitem(sys.modules, "tenderblueprint.cli", None)
    wrapper = _load_wrapper(skill_root() / "scripts" / "run_tenderblueprint.py")
    assert wrapper.locate_runtime() is None
    assert wrapper.main(["doctor"]) == 2
    assert "未找到 TenderBlueprint 运行时" in capsys.readouterr().err


def test_wrapper_derive_list_smoke(capfd) -> None:
    wrapper = _load_wrapper(skill_root() / "scripts" / "run_tenderblueprint.py")
    assert wrapper.main(["derive", "--list", "--json"]) == 0
    out = capfd.readouterr().out
    assert '"boq"' in out
    assert '"rcpsp"' in out
