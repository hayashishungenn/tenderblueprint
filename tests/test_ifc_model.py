"""IFC 模型管线测试（Phase 13）：全部合成 IFC 由 models.synthetic 现场生成。

覆盖：源登记/路径安全/缺单位、空间层级、pset 与类型 pset、Qto 原值与换算、
世界坐标与旋转/嵌套放置、mesh 统计、无 GPU SVG 视图与哈希、一致性检查、
负例 fail-closed、项目登记与 validate_project 引用完整性。
"""

from __future__ import annotations

import hashlib
import importlib.util
import math
from pathlib import Path

import pytest

from tenderblueprint.models import (
    ModelError,
    build_synthetic_ifc,
    check_consistency,
    check_consistency_in_project,
    extract_ifc_elements,
    extract_ifc_elements_in_project,
    extract_ifc_geometry,
    extract_ifc_geometry_in_project,
    register_ifc_source,
    register_ifc_source_in_project,
    render_ifc_view,
    render_ifc_view_in_project,
    verify_output_sha256,
)
from tenderblueprint.models import _common as models_common
from tenderblueprint.schema import validate_document, validate_project
from tenderblueprint.workflow.state import init_project

needs_bim = pytest.mark.skipif(
    importlib.util.find_spec("ifcopenshell") is None,
    reason="需要 ifcopenshell（extra: bim）",
)


def build(tmp_path: Path, name: str = "synthetic.ifc", **kwargs) -> Path:
    path = tmp_path / name
    build_synthetic_ifc(path, **kwargs)
    return path


def by_name(elements: list[dict], name: str) -> dict:
    return next(e for e in elements if e["name"] == name)


def issue_codes(report: dict) -> list[str]:
    return [i["code"] for i in report.get("issues", [])]


def mesh_entry(geometry: dict, name: str) -> dict:
    return next(e for e in geometry["elements"] if e["name"] == name)


def ring_feature(gid: str, points, **extra):
    feature = {
        "feature_id": f"feat-{gid[:8]}",
        "ifc_global_id": gid,
        "geometry": {"type": "Polygon", "coordinates": [[[x, y] for x, y in points]]},
        "unit": "m",
    }
    feature.update(extra)
    return feature


@needs_bim
def test_source_registration_mm(tmp_path: Path) -> None:
    path = build(tmp_path)
    record = register_ifc_source(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert record["sha256"] == digest
    assert record["format"] == "ifc"
    assert record["units"] == "mm"
    assert record["ifc_schema"] == "IFC4"
    assert record["name"] == "Synthetic Project"
    assert record["source_path"] == "synthetic.ifc"  # 独立模式只存文件名
    assert record["has_georeferencing"] is False
    assert any("no_georeferencing" in loss for loss in record["losses"])
    assert record["status"] == "parsed"
    assert validate_document(record, "model_source") == []
    # 稳定标识：同文件二次登记一致
    again = register_ifc_source(path)
    assert again["model_id"] == record["model_id"]
    assert again["revision_id"] == record["revision_id"]


@needs_bim
def test_source_path_safety_in_project(tmp_path: Path) -> None:
    init_project(tmp_path, name="Synthetic")
    path = tmp_path / "input" / "model.ifc"
    build_synthetic_ifc(path)
    record = register_ifc_source_in_project(tmp_path, "input/model.ifc")
    assert record["source_path"] == "input/model.ifc"
    # 绝对路径在项目内亦可（纯函数模式，项目目录约束）
    pure = register_ifc_source(path, project_dir=tmp_path)
    assert pure["source_path"] == "input/model.ifc"
    # 越界相对路径与项目外绝对路径均拒绝
    for bad in ("../outside.ifc", "input/../../outside.ifc"):
        with pytest.raises(ModelError) as excinfo:
            register_ifc_source_in_project(tmp_path, bad)
        assert excinfo.value.code == "unsafe_path"
    outside = tmp_path.parent / "outside-model.ifc"
    build_synthetic_ifc(outside)
    with pytest.raises(ModelError) as excinfo:
        register_ifc_source(outside, project_dir=tmp_path)
    assert excinfo.value.code == "unsafe_path"


@needs_bim
def test_source_missing_too_large_wrong_suffix(tmp_path: Path) -> None:
    with pytest.raises(ModelError) as excinfo:
        register_ifc_source(tmp_path / "missing.ifc")
    assert excinfo.value.code == "source_missing"

    path = build(tmp_path)
    with pytest.raises(ModelError) as excinfo:
        register_ifc_source(path, max_bytes=10)
    assert excinfo.value.code == "file_too_large"

    txt = tmp_path / "model.txt"
    txt.write_bytes(path.read_bytes())
    with pytest.raises(ModelError) as excinfo:
        register_ifc_source(txt)
    assert excinfo.value.code == "unsupported_suffix"


@needs_bim
def test_missing_unit_is_explicit_not_defaulted_to_metres(tmp_path: Path) -> None:
    path = build(tmp_path, include_unit=False)
    source_bytes = path.read_bytes()
    record = register_ifc_source(path)
    assert record["units"] == "unknown"
    assert record["status"] == "partial"
    assert any("missing_length_unit" in loss for loss in record["losses"])

    report = extract_ifc_elements(path)
    wall = by_name(report["elements"], "Synthetic Wall")
    net_area = wall["quantities"]["Qto_WallBaseQuantities.NetArea"]
    assert net_area["value"] == 6210000.0  # 原值保留
    # 墙数量自带 mm² 单位：不依赖项目单位，仍可按自身单位换算（unit_source=quantity）
    assert net_area["converted_value"] == pytest.approx(6.21)
    assert net_area["unit_source"] == "quantity"
    # 板数量无自带单位且项目未声明：不得猜测，converted_value=None
    slab = by_name(report["elements"], "Synthetic Slab")
    slab_area = slab["quantities"]["Qto_SlabBaseQuantities.NetArea"]
    assert slab_area["value"] == 24.0
    assert slab_area["converted_value"] is None
    geometry = extract_ifc_geometry(path)
    assert geometry["unit"] == "unknown"
    assert geometry["unit_declared"] is None
    assert geometry["length_scale_to_m"] is None
    assert geometry["iterator_unit_name"] is None
    assert geometry["iterator_unit_magnitude"] is None
    assert path.read_bytes() == source_bytes
    slab = mesh_entry(geometry, "Synthetic Slab")
    assert slab["dimensions"][0] == pytest.approx(6000.0)  # 原始文件数值，非米

    consistency = check_consistency(report, model_source=record, thresholds={})
    assert "missing_unit_declaration" in issue_codes(consistency)
    assert consistency["status"] == "failed"


@needs_bim
def test_elements_spatial_hierarchy(tmp_path: Path) -> None:
    path = build(tmp_path)
    report = extract_ifc_elements(path)
    assert report["status"] == "passed"
    assert report["counts"]["spatial"] == 5  # Project/Site/Building/Storey/Space
    duct = by_name(report["elements"], "Synthetic Duct")
    types = [h.split(":", 1)[0] for h in duct["spatial_hierarchy"]]
    assert types == [
        "IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcSpace",
    ]
    opening = by_name(report["elements"], "Synthetic Door Opening")
    assert opening["spatial_hierarchy"][-1].startswith("IfcWall:")
    space = by_name(report["elements"], "Room A")
    assert space["spatial_hierarchy"][-1].startswith("IfcSpace:")
    hierarchy_types = [r["element_type"] for r in report["spatial_hierarchy"]]
    assert hierarchy_types == [
        "IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcSpace",
    ]
    for element in report["elements"]:
        assert validate_document(element, "model_element") == []
        assert len(element["ifc_global_id"]) == 22


@needs_bim
def test_elements_psets_instance_and_type(tmp_path: Path) -> None:
    report = extract_ifc_elements(build(tmp_path))
    wall = by_name(report["elements"], "Synthetic Wall")
    props = wall["properties"]
    assert props["instance"]["Pset_WallCommon"]["ReferenceID"] == "W-01"
    assert props["instance"]["Pset_WallCommon"]["LoadBearing"] is True
    assert props["type"]["TB_SyntheticWallType"]["FireRating"] == "EI60"
    # 同名属性在实例/类型各自保留，不互相覆盖
    assert props["type"]["TB_SyntheticWallType"]["ReferenceID"] == "WT-01"
    assert props["type_name"] == "Synthetic Wall Type"
    duct = by_name(report["elements"], "Synthetic Duct")
    assert duct["properties"]["instance"]["TB_SyntheticDuct"]["ReferenceID"] == "D-01"
    assert duct["properties"]["type"] == {}


@needs_bim
def test_elements_quantities_preserve_original_and_convert(tmp_path: Path) -> None:
    report = extract_ifc_elements(build(tmp_path))
    wall = by_name(report["elements"], "Synthetic Wall")
    area = wall["quantities"]["Qto_WallBaseQuantities.NetArea"]
    assert area["value"] == 6210000.0 and area["unit"] == "mm2"
    assert area["converted_value"] == pytest.approx(6.21)
    assert area["converted_unit"] == "m2"
    assert area["unit_source"] == "quantity"
    volume = wall["quantities"]["Qto_WallBaseQuantities.NetVolume"]
    assert volume["converted_value"] == pytest.approx(1.242)

    slab = by_name(report["elements"], "Synthetic Slab")
    slab_area = slab["quantities"]["Qto_SlabBaseQuantities.NetArea"]
    assert slab_area["value"] == 24.0 and slab_area["unit"] == "m2"
    assert slab_area["converted_value"] == pytest.approx(24.0)

    space = by_name(report["elements"], "Room A")
    assert space["quantities"]["Qto_SpaceBaseQuantities.GrossFloorArea"]["converted_value"] == pytest.approx(24.0)


@needs_bim
@pytest.mark.parametrize("with_units", [True, False])
def test_quantity_inherits_only_matching_project_unit(tmp_path: Path, with_units: bool) -> None:
    import ifcopenshell

    path = build(tmp_path)
    model = ifcopenshell.open(str(path))
    slab = model.by_type("IfcSlab")[0]
    for rel in slab.IsDefinedBy:
        if rel.RelatingPropertyDefinition.is_a("IfcElementQuantity"):
            for quantity in rel.RelatingPropertyDefinition.Quantities:
                quantity.Unit = None
    if not with_units:
        context = model.by_type("IfcProject")[0].UnitsInContext
        context.Units = [u for u in context.Units if u.UnitType == "LENGTHUNIT"]
    model.write(str(path))
    report = extract_ifc_elements(path)
    quantities = by_name(report["elements"], "Synthetic Slab")["quantities"]
    for key, unit, value in (("NetArea", "m2", 24.0), ("NetVolume", "m3", 4.8)):
        item = quantities[f"Qto_SlabBaseQuantities.{key}"]
        assert item["value"] == pytest.approx(value)
        if with_units:
            assert item["unit_source"] == "project"
            assert item["unit"] == item["converted_unit"] == unit
            assert item["converted_value"] == pytest.approx(value)
        else:
            assert item["unit_source"] == "missing"
            assert item["unit"] is item["converted_value"] is item["converted_unit"] is None
            assert any(f"quantity_unit_missing: Qto_SlabBaseQuantities.{key}" in s for s in report["losses"])
    # 墙体显式单位为平方毫米，优先于项目声明。
    wall = by_name(report["elements"], "Synthetic Wall")["quantities"]
    assert wall["Qto_WallBaseQuantities.NetArea"]["converted_value"] == pytest.approx(6.21)


@needs_bim
def test_elements_duplicate_global_id_negative(tmp_path: Path) -> None:
    path = build(tmp_path, name="dup.ifc", duplicate_global_id=True)
    report = extract_ifc_elements(path)
    assert report["status"] == "failed"
    assert "duplicate_global_id" in issue_codes(report)
    assert len(report["duplicate_global_ids"]) == 1
    element_ids = [e["element_id"] for e in report["elements"]]
    assert len(element_ids) == len(set(element_ids))  # 内部 ID 仍唯一


@needs_bim
def test_elements_dangling_negative(tmp_path: Path) -> None:
    path = build(tmp_path, name="dangling.ifc", dangling=True)
    report = extract_ifc_elements(path)
    assert "dangling_element" in issue_codes(report)
    dangling = by_name(report["elements"], "Synthetic Dangling Wall")
    assert dangling["element_id"] in report["dangling_element_ids"]
    consistency = check_consistency(report, thresholds={})
    assert "missing_project_in_hierarchy" in issue_codes(consistency)


@needs_bim
def test_elements_missing_global_id_negative(tmp_path: Path) -> None:
    path = build(tmp_path, name="nogid.ifc", missing_global_id=True)
    report = extract_ifc_elements(path)
    assert "missing_global_id" in issue_codes(report)
    column = by_name(report["elements"], "Synthetic Column")
    assert column["ifc_global_id"] == ""


@needs_bim
def test_geometry_world_bounds_volumes_and_mesh_asset(tmp_path: Path) -> None:
    path = build(tmp_path)
    report = extract_ifc_elements(path)
    geometry = extract_ifc_geometry(path, elements=report["elements"])
    assert geometry["status"] == "passed"
    assert geometry["unit"] == "m"
    assert geometry["failures"] == []
    assert len(geometry["excluded_opening_global_ids"]) == 1
    assert geometry["asset"]["precision"] == "mesh"
    assert geometry["asset"]["unit"] == "m"
    assert validate_document(geometry["asset"], "geometry_asset") == []

    slab = mesh_entry(geometry, "Synthetic Slab")
    assert slab["bounds_min"] == pytest.approx([0.0, 0.0, 0.0])
    assert slab["dimensions"] == pytest.approx([6.0, 4.0, 0.2])
    assert slab["volume"] == pytest.approx(4.8)
    assert slab["element_id"] == by_name(report["elements"], "Synthetic Slab")["element_id"]

    column = mesh_entry(geometry, "Synthetic Column")
    assert column["bounds_min"] == pytest.approx([4.5, 3.0, 0.2])
    assert column["dimensions"] == pytest.approx([0.4, 0.4, 3.0])
    assert column["volume"] == pytest.approx(0.48)

    # 风管放置相对 Space 嵌套：世界坐标原点应叠加 Space 放置（此处 Space 在原点，风管偏置 1.5m）
    duct = mesh_entry(geometry, "Synthetic Duct")
    assert duct["bounds_min"] == pytest.approx([1.5, 1.5, 2.5])
    assert duct["dimensions"] == pytest.approx([2.0, 0.4, 0.3])

    wall = mesh_entry(geometry, "Synthetic Wall")
    assert wall["volume"] == pytest.approx(1.242)  # 门洞墙实体积（3×2.7−0.9×2.1）×0.2
    assert wall["watertight"] is True


@needs_bim
def test_geometry_rotated_wall_world_bbox(tmp_path: Path) -> None:
    geometry = extract_ifc_geometry(build(tmp_path))
    rotated = mesh_entry(geometry, "Synthetic Rotated Wall")
    cos45 = math.cos(math.radians(45))
    sin45 = math.sin(math.radians(45))
    expected_min_x = 1.0 - 0.2 * sin45
    expected_max_x = 1.0 + 3.0 * cos45
    expected_max_y = 3.0 * sin45 + 0.2 * cos45
    assert rotated["bounds_min"][0] == pytest.approx(expected_min_x, abs=1e-3)
    assert rotated["bounds_max"][0] == pytest.approx(expected_max_x, abs=1e-3)
    assert rotated["bounds_max"][1] == pytest.approx(expected_max_y, abs=1e-3)
    assert rotated["dimensions"][2] == pytest.approx(2.7)
    assert rotated["volume"] == pytest.approx(1.62)


@needs_bim
def test_view_floorplan_svg_and_hash(tmp_path: Path) -> None:
    path = build(tmp_path)
    result = render_ifc_view(path, projection="floorplan")
    svg = result["svg"]
    assert svg.lstrip().startswith("<svg")
    assert "<path" in svg
    view = result["view"]
    assert view["status"] == "rendered"
    assert view["camera"]["has_gpu"] is False
    assert view["clipping"]["projection"] == "floorplan"
    assert view["clipping"]["section_height_from_storeys"] is True
    assert len(view["objects"]) == 6  # 6 个实体（洞口虚设体默认排除）
    assert view["output_sha256"] == hashlib.sha256(svg.encode("utf-8")).hexdigest()
    assert result["svg_sha256"] == view["output_sha256"]
    assert validate_document(view, "model_view") == []


@needs_bim
def test_view_section_and_custom_height_honesty(tmp_path: Path) -> None:
    path = build(tmp_path)
    section = render_ifc_view(path, projection="section")
    assert section["view"]["clipping"]["auto_section"] is True

    custom = render_ifc_view(path, projection="floorplan", clipping={"height_m": 1.2})
    assert custom["view"]["clipping"]["requested"] == {"height_m": 1.2}
    assert custom["view"]["clipping"]["custom_height_applied"] is False
    assert any("custom_clipping_height_not_applied" in loss for loss in custom["losses"])

    with pytest.raises(ModelError) as excinfo:
        render_ifc_view(path, projection="perspective")
    assert excinfo.value.code == "invalid_projection"


@needs_bim
def test_view_include_filter_and_unknown_global_id(tmp_path: Path) -> None:
    path = build(tmp_path)
    report = extract_ifc_elements(path)
    column_gid = by_name(report["elements"], "Synthetic Column")["ifc_global_id"]
    only = render_ifc_view(path, include_global_ids=[column_gid])
    assert only["view"]["objects"] == [column_gid]
    assert only["view"]["camera"]["include_entities"] == ["IfcColumn"]
    with pytest.raises(ModelError) as excinfo:
        render_ifc_view(path, include_global_ids=["0" * 22])
    assert excinfo.value.code == "unknown_global_id"


@needs_bim
def test_view_output_path_and_tamper_detection(tmp_path: Path) -> None:
    path = build(tmp_path)
    out = tmp_path / "plan.svg"
    result = render_ifc_view(path, output_path=out)
    assert out.is_file()
    assert verify_output_sha256(result["view"], out) is True
    out.write_text(out.read_text(encoding="utf-8") + "<!-- tampered -->\n", encoding="utf-8")
    assert verify_output_sha256(result["view"], out) is False


@needs_bim
def test_consistency_pass_scoped(tmp_path: Path) -> None:
    path = build(tmp_path)
    source = register_ifc_source(path)
    elements = extract_ifc_elements(path)
    geometry = extract_ifc_geometry(path, elements=elements["elements"])
    slab = by_name(elements["elements"], "Synthetic Slab")
    wall = by_name(elements["elements"], "Synthetic Wall")
    features = [
        ring_feature(
            slab["ifc_global_id"], [(0, 0), (6, 0), (6, 4), (0, 4)],
            area_quantity="Qto_SlabBaseQuantities.NetArea",
            volume_quantity="Qto_SlabBaseQuantities.NetVolume",
        ),
        ring_feature(wall["ifc_global_id"], [(0, 3.8), (3, 3.8), (3, 4.0), (0, 4.0)]),
    ]
    report = check_consistency(
        elements,
        two_dimensional=features,
        mesh_summary=geometry,
        model_source=source,
        thresholds={
            "envelope_tolerance_m": 0.01,
            "area_relative_tolerance": 0.01,
            "volume_relative_tolerance": 0.05,
            "scope_global_ids": [slab["ifc_global_id"], wall["ifc_global_id"]],
        },
    )
    assert report["status"] == "passed", report["issues"]
    assert report["summary"]["error_count"] == 0
    assert any(
        item.startswith(f"mesh_volume_vs_qto:{slab['ifc_global_id']}")
        for item in report["checks_executed"]
    )


@needs_bim
def test_consistency_envelope_and_area_mismatch_locates(tmp_path: Path) -> None:
    path = build(tmp_path)
    source = register_ifc_source(path)
    elements = extract_ifc_elements(path)
    geometry = extract_ifc_geometry(path, elements=elements["elements"])
    slab = by_name(elements["elements"], "Synthetic Slab")
    shifted = ring_feature(
        slab["ifc_global_id"], [(1, 0), (7, 0), (7, 4), (1, 4)],
        area_quantity="Qto_SlabBaseQuantities.NetArea",
    )
    report = check_consistency(
        elements,
        two_dimensional=[shifted],
        mesh_summary=geometry,
        model_source=source,
        thresholds={
            "envelope_tolerance_m": 0.01,
            "area_relative_tolerance": 0.01,
            "scope_global_ids": [slab["ifc_global_id"]],
        },
    )
    assert report["status"] == "failed"
    envelope = next(i for i in report["issues"] if i["code"] == "mesh_envelope_mismatch")
    assert slab["element_id"] in envelope["object_ids"]

    shrunk = ring_feature(
        slab["ifc_global_id"], [(0, 0), (3, 0), (3, 4), (0, 4)],
        area_quantity="Qto_SlabBaseQuantities.NetArea",
    )
    report2 = check_consistency(
        elements,
        two_dimensional=[shrunk],
        mesh_summary=geometry,
        model_source=source,
        thresholds={
            "envelope_tolerance_m": 0.01,
            "area_relative_tolerance": 0.01,
            "scope_global_ids": [slab["ifc_global_id"]],
        },
    )
    assert "qto_area_mismatch" in issue_codes(report2)


@needs_bim
def test_consistency_without_thresholds_is_partial_not_passed(tmp_path: Path) -> None:
    path = build(tmp_path)
    source = register_ifc_source(path)
    elements = extract_ifc_elements(path)
    geometry = extract_ifc_geometry(path, elements=elements["elements"])
    slab = by_name(elements["elements"], "Synthetic Slab")
    features = [
        ring_feature(
            slab["ifc_global_id"], [(0, 0), (6, 0), (6, 4), (0, 4)],
            area_quantity="Qto_SlabBaseQuantities.NetArea",
        )
    ]
    report = check_consistency(
        elements,
        two_dimensional=features,
        mesh_summary=geometry,
        model_source=source,
        thresholds={"scope_global_ids": [slab["ifc_global_id"]]},
    )
    assert report["status"] == "partial"
    assert any("envelope" in item for item in report["checks_skipped"])
    assert "mesh_envelope_mismatch" not in issue_codes(report)


def test_consistency_missing_unit_coordinate_fail_closed() -> None:
    elements = [
        {
            "element_id": "mel-test0001",
            "model_id": "model-test",
            "revision_id": "model-test-r1",
            "ifc_global_id": "0" * 22,
            "element_type": "IfcWall",
            "name": "Pure Wall",
            "spatial_hierarchy": ["IfcProject:P", "IfcBuildingStorey:L1"],
            "unit": "unknown",
        }
    ]
    report = check_consistency(elements, model_source={}, thresholds={})
    assert report["status"] == "failed"
    codes = issue_codes(report)
    assert "missing_unit_declaration" in codes
    assert "missing_coordinate_system" in codes


def test_consistency_pure_duplicate_and_unknown_2d() -> None:
    base = {
        "model_id": "model-test",
        "revision_id": "model-test-r1",
        "element_type": "IfcWall",
        "spatial_hierarchy": [],
        "unit": "mm",
    }
    dup_gid = "1" * 22
    elements = [
        {**base, "element_id": "mel-a", "ifc_global_id": dup_gid, "name": "A"},
        {**base, "element_id": "mel-b", "ifc_global_id": dup_gid, "name": "B"},
    ]
    source = {"model_id": "model-test", "units": "mm", "coordinate_system": "ifc-model-local"}
    unknown_feature = ring_feature("2" * 22, [(0, 0), (1, 0), (1, 1), (0, 1)])
    report = check_consistency(
        elements,
        two_dimensional=[unknown_feature],
        model_source=source,
        thresholds={"require_same_elements": False},
    )
    codes = issue_codes(report)
    assert "duplicate_global_id" in codes
    assert "element_missing_in_3d" in codes
    assert "missing_project_in_hierarchy" in codes
    assert report["status"] == "failed"


@needs_bim
def test_project_integration_and_validate(tmp_path: Path) -> None:
    init_project(tmp_path, name="Synthetic")
    ifc_path = tmp_path / "input" / "synthetic.ifc"
    build_synthetic_ifc(ifc_path)

    source = register_ifc_source_in_project(tmp_path, "input/synthetic.ifc")
    elements = extract_ifc_elements_in_project(tmp_path, "input/synthetic.ifc")
    geometry = extract_ifc_geometry_in_project(tmp_path, "input/synthetic.ifc")
    view = render_ifc_view_in_project(
        tmp_path, "input/synthetic.ifc", projection="floorplan"
    )
    svg_path = tmp_path / view["view"]["output_path"]
    assert svg_path.is_file()
    assert verify_output_sha256(view["view"], svg_path) is True

    slab = by_name(elements["elements"], "Synthetic Slab")
    features = [
        ring_feature(slab["ifc_global_id"], [(0, 0), (6, 0), (6, 4), (0, 4)])
    ]
    consistency = check_consistency_in_project(
        tmp_path,
        elements,
        two_dimensional=features,
        mesh_summary=geometry,
        model_source=source,
        thresholds={
            "envelope_tolerance_m": 0.01,
            "scope_global_ids": [slab["ifc_global_id"]],
        },
    )
    assert (tmp_path / "analysis" / "model-consistency.json").is_file()
    assert consistency["summary"]["error_count"] == 0

    validation = validate_project(tmp_path)
    assert validation["valid"] is True, validation["errors"]


@needs_bim
def test_backend_missing_is_explicit(tmp_path: Path, monkeypatch) -> None:
    path = build(tmp_path)
    monkeypatch.setattr(
        models_common, "bim_backend_available", lambda: (False, "simulated missing")
    )
    with pytest.raises(ModelError) as excinfo:
        register_ifc_source(path)
    assert excinfo.value.code == "backend_missing"


@needs_bim
def test_extract_from_open_model_requires_explicit_ids(tmp_path: Path) -> None:
    import ifcopenshell

    path = build(tmp_path)
    model = ifcopenshell.open(str(path))
    with pytest.raises(ModelError) as excinfo:
        extract_ifc_elements(model)
    assert excinfo.value.code == "model_id_required"
    report = extract_ifc_elements(model, model_id="model-test", revision_id="model-test-r1")
    assert report["counts"]["elements"] == 12
    assert report["elements"][0]["model_id"] == "model-test"
