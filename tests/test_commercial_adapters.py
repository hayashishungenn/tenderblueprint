"""Phase 15 商业宿主探针与开放格式导出测试。

全部合成：假安装目录（临时目录中的空 exe 文件名）只用于验证探针状态机，
不启动任何宿主、不联网、不验证许可证。缺宿主时必须 not_installed；
开放格式导出不得冒充 RVT/SKP/MAX/NWD 原生格式。
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

needs_open3d = pytest.mark.skipif(
    importlib.util.find_spec("open3d") is None, reason="需要 open3d（extra: pointcloud）"
)

FIXED_NOW = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _empty_registry(spec):
    return []


def _fake_install(root: Path, subdir: str, exe_name: str) -> Path:
    install_dir = root / subdir
    install_dir.mkdir(parents=True, exist_ok=True)
    (install_dir / exe_name).write_bytes(b"synthetic-placeholder-not-a-real-binary")
    return install_dir


def _small_points() -> np.ndarray:
    rng = np.random.default_rng(5)
    return rng.normal(0.0, 1.0, size=(200, 3)).astype(np.float64)


# ---------------------------------------------------------------------------
# 探针：无宿主 / 假安装 / 版本不一致 / 别名 / 未知宿主
# ---------------------------------------------------------------------------

def test_probe_not_installed_when_no_evidence(tmp_path: Path) -> None:
    from tenderblueprint.interchange.commercial_adapters import probe_host

    result = probe_host(
        "Revit",
        install_roots=[tmp_path / "empty-root"],
        registry_probe=_empty_registry,
        now=FIXED_NOW,
    )
    assert result["status"] == "not_installed"
    assert result["host"] == "revit"
    assert result["host_version"] is None
    assert result["evidence"] == []
    assert result["license_status"] == "unverified"
    assert result["checked_at"] == "2026-01-01T00:00:00Z"


def test_probe_fake_install_is_unverified_never_available(tmp_path: Path) -> None:
    from tenderblueprint.interchange.commercial_adapters import probe_host

    _fake_install(tmp_path, "Autodesk/Revit 2025", "Revit.exe")
    result = probe_host(
        "revit",
        install_roots=[tmp_path],
        registry_probe=_empty_registry,
        expected_version="2025",
        now=FIXED_NOW,
    )
    # 版本吻合也只能到 installed_unverified：许可证从未核实，不写 available
    assert result["status"] == "installed_unverified"
    assert result["status"] != "available"
    assert result["host_version"] == "2025"
    assert any("Revit.exe" in item for item in result["evidence"])
    assert result["license_status"] == "unverified"


def test_probe_version_mismatch(tmp_path: Path) -> None:
    from tenderblueprint.interchange.commercial_adapters import probe_host

    _fake_install(tmp_path, "Autodesk/Revit 2025", "Revit.exe")
    result = probe_host(
        "revit",
        install_roots=[tmp_path],
        registry_probe=_empty_registry,
        expected_version="2024",
        now=FIXED_NOW,
    )
    assert result["status"] == "version_mismatch"
    assert result["host_version"] == "2025"
    assert result["expected_version"] == "2024"


def test_probe_aliases_and_unknown_host() -> None:
    from tenderblueprint.interchange.commercial_adapters import probe_host

    for alias, canonical in (
        ("3dsmax", "3ds_max"),
        ("3DS Max", "3ds_max"),
        ("SketchUp", "sketchup"),
        ("Navisworks", "navisworks"),
    ):
        result = probe_host(alias, install_roots=[], registry_probe=_empty_registry, now=FIXED_NOW)
        assert result["host"] == canonical, alias
        assert result["status"] == "not_installed", alias

    unknown = probe_host("blender", install_roots=[], registry_probe=_empty_registry, now=FIXED_NOW)
    assert unknown["status"] == "not_implemented"
    assert unknown["host_version"] is None


def test_probe_all_hosts_shape_without_hosts() -> None:
    from tenderblueprint.interchange.commercial_adapters import probe_all_hosts

    results = probe_all_hosts(install_roots=[], registry_probe=_empty_registry, now=FIXED_NOW)
    assert [r["host"] for r in results] == ["revit", "sketchup", "3ds_max", "navisworks"]
    assert all(r["status"] == "not_installed" for r in results)
    assert all(r["checked_at"] == "2026-01-01T00:00:00Z" for r in results)


def test_probe_real_environment_returns_well_formed_dict() -> None:
    """真实环境探测只断言结构与状态枚举（本机是否装有宿主不预设）。"""
    from tenderblueprint.interchange.commercial_adapters import PROBE_STATUSES, probe_host

    result = probe_host("revit")
    assert result["status"] in PROBE_STATUSES
    assert {"status", "host_version", "evidence", "checked_at"} <= set(result)
    assert isinstance(result["evidence"], list)
    assert result["checked_at"].endswith("Z")


# ---------------------------------------------------------------------------
# 开放格式导出：PLY 真实写出并标注生成方；原生格式显式拒绝不落盘
# ---------------------------------------------------------------------------

@needs_open3d
def test_export_open_format_ply_is_marked_not_native(tmp_path: Path) -> None:
    from tenderblueprint.interchange.commercial_adapters import export_open_format

    points = _small_points()
    out = tmp_path / "cloud.ply"
    report = export_open_format(points, out)
    assert out.is_file() and out.stat().st_size > 0
    assert out.read_bytes().startswith(b"ply")
    assert report["generated_by"] == "TenderBlueprint"
    assert report["is_native_source_format"] is False
    assert report["native_compatibility_claimed"] is False
    assert report["host_required"] is False
    assert report["point_count"] == len(points)
    assert report["format"] == "ply"
    # 读回点数对账（开放格式自往返）
    import open3d as o3d

    back = o3d.io.read_point_cloud(str(out))
    assert len(back.points) == len(points)


@pytest.mark.parametrize("filename", ["model.rvt", "model.skp", "scene.max", "work.nwd", "drawing.dwg"])
def test_export_native_commercial_formats_rejected_and_not_written(tmp_path: Path, filename: str) -> None:
    from tenderblueprint.interchange.commercial_adapters import (
        CommercialAdapterError,
        export_open_format,
    )

    out = tmp_path / filename
    with pytest.raises(CommercialAdapterError) as excinfo:
        export_open_format(_small_points(), out)
    assert excinfo.value.code == "native_format_not_supported"
    assert not out.exists()


@pytest.mark.parametrize("filename", ["model.ifc", "cloud.glb"])
def test_export_ifc_glb_not_implemented_not_faked(tmp_path: Path, filename: str) -> None:
    from tenderblueprint.interchange.commercial_adapters import (
        CommercialAdapterError,
        export_open_format,
    )

    out = tmp_path / filename
    with pytest.raises(CommercialAdapterError) as excinfo:
        export_open_format(_small_points(), out)
    assert excinfo.value.code == "not_implemented"
    assert not out.exists()


def test_export_format_extension_mismatch_rejected(tmp_path: Path) -> None:
    from tenderblueprint.interchange.commercial_adapters import (
        CommercialAdapterError,
        export_open_format,
    )

    out = tmp_path / "cloud.ply"
    with pytest.raises(CommercialAdapterError) as excinfo:
        export_open_format(_small_points(), out, format="xyz")
    assert excinfo.value.code == "unsupported_format"
    assert not out.exists()


def test_navisworks_contract_is_contract_only() -> None:
    from tenderblueprint.interchange.commercial_adapters import navisworks_plugin_contract

    contract = navisworks_plugin_contract()
    assert contract["host"] == "navisworks"
    assert contract["status"] == "not_implemented"
    stages = contract["transaction_stages"]
    assert any(stage.startswith("clash_test") for stage in stages)
    assert any(stage.startswith("cleanup") for stage in stages)
    guarantees = " ".join(contract["python_side_guarantees"])
    assert ".nwd" in guarantees and "不写" in guarantees
    assert "native_compatibility_claimed=false" in guarantees
