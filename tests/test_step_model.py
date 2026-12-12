"""STEP 可选分支测试（Phase 13）：合成盒体由 OCP 现场生成/读取。

覆盖：声明单位（M/MM）换算、B-Rep 精确指标与网格统计区分、HLR SVG、
缺 cad extra 时 not_implemented、路径/后缀错误。
"""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

from tenderblueprint.models import (
    ModelError,
    build_synthetic_step,
    read_step_model,
    register_step_source,
)
from tenderblueprint.models import step_model as step_module
from tenderblueprint.schema import validate_document

needs_cad = pytest.mark.skipif(
    importlib.util.find_spec("OCP") is None,
    reason="需要 OCP（extra: cad）",
)


@needs_cad
def test_step_metre_box_brep_and_mesh(tmp_path: Path) -> None:
    path = build_synthetic_step(tmp_path / "box.step", size_m=(2.0, 1.0, 0.5), unit="M")
    record = register_step_source(path)
    assert record["units"] == "m"
    assert record["step_declared_length_unit"] == "metre"
    assert record["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert validate_document(record, "model_source") == []

    report = read_step_model(path)
    assert report["counts"] == {"solids": 1, "faces": 6, "edges": 24}
    assert report["brep"]["dimensions"] == pytest.approx([2.0, 1.0, 0.5], abs=1e-4)
    assert report["brep"]["volume_m3"] == pytest.approx(1.0, rel=1e-6)
    assert report["brep"]["surface_area_m2"] == pytest.approx(7.0, rel=1e-6)
    # 网格统计独立于 B-Rep 指标
    assert report["mesh"]["vertex_count"] == 24
    assert report["mesh"]["face_count"] == 12
    assert report["mesh"]["volume"] == pytest.approx(1.0, rel=1e-6)
    precisions = {asset["precision"] for asset in report["assets"]}
    assert precisions == {"b_rep", "mesh"}
    for asset in report["assets"]:
        assert validate_document(asset, "geometry_asset") == []


@needs_cad
def test_step_mm_declared_converts_to_metres(tmp_path: Path) -> None:
    path = build_synthetic_step(tmp_path / "boxmm.step", size_m=(2.0, 1.0, 0.5), unit="MM")
    record = register_step_source(path)
    assert record["units"] == "mm"
    assert record["step_declared_length_unit"] == "millimetre"
    report = read_step_model(path)
    assert report["brep"]["dimensions"] == pytest.approx([2.0, 1.0, 0.5], abs=1e-4)
    assert report["brep"]["volume_m3"] == pytest.approx(1.0, rel=1e-6)
    assert report["mesh"]["dimensions"] == pytest.approx([2.0, 1.0, 0.5], abs=1e-6)


@needs_cad
def test_step_hlr_svg_no_gpu(tmp_path: Path) -> None:
    path = build_synthetic_step(tmp_path / "box.step")
    report = read_step_model(path, svg_projection="top")
    svg = report["svg"]
    assert svg.lstrip().startswith("<svg")
    assert svg.count("<polyline") >= 4
    assert report["view"]["camera"]["has_gpu"] is False
    assert report["view"]["clipping"] == {
        "kind": "hlr_projection", "projection": "top", "has_gpu": False,
    }
    assert report["svg_sha256"] == hashlib.sha256(svg.encode("utf-8")).hexdigest()
    assert validate_document(report["view"], "model_view") == []

    front = read_step_model(path, svg_projection="front")
    assert front["svg"] != svg
    assert front["svg"].count("<polyline") >= 4

    with pytest.raises(ModelError) as excinfo:
        read_step_model(path, svg_projection="perspective")
    assert excinfo.value.code == "invalid_projection"


@needs_cad
def test_step_errors(tmp_path: Path) -> None:
    with pytest.raises(ModelError) as excinfo:
        register_step_source(tmp_path / "missing.step")
    assert excinfo.value.code == "source_missing"

    txt = tmp_path / "box.txt"
    build_synthetic_step(txt.with_suffix(".step"))
    txt.write_bytes(txt.with_suffix(".step").read_bytes())
    with pytest.raises(ModelError) as excinfo:
        register_step_source(txt)
    assert excinfo.value.code == "unsupported_suffix"


def test_step_missing_cad_is_not_implemented(tmp_path: Path, monkeypatch) -> None:
    # 用已生成夹具的路径占位：缺后端检查在读文件前执行
    placeholder = tmp_path / "box.step"
    placeholder.write_bytes(
        b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
    )
    monkeypatch.setattr(
        step_module, "cad_backend_available", lambda: (False, "simulated missing")
    )
    with pytest.raises(ModelError) as excinfo:
        register_step_source(placeholder)
    assert excinfo.value.code == "not_implemented"
    with pytest.raises(ModelError) as excinfo:
        read_step_model(placeholder)
    assert excinfo.value.code == "not_implemented"
    with pytest.raises(ModelError) as excinfo:
        build_synthetic_step(tmp_path / "other.step")
    assert excinfo.value.code == "not_implemented"
