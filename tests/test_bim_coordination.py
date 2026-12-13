"""BIM 多专业协同测试（Phase 14）：合成两专业 IFC 现场生成，无真实项目数据。

夹具几何（文件单位 mm 声明，世界坐标为米）：
- 建筑（arch）：WallArch(x0..3000,y3800..4000,z200..2900)、四根风管；
- 结构（struct）：SlabStruct(6000×4000×200，顶面 z=200)、ColumnStruct 与墙
  重叠、BeamFar/BeamNear/BeamPen（梁底 z=2400）分别与风管相距 100mm、
  1mm、穿透 1mm；DuctLow 底面 z=1200 为低净高对象。
版本 v2：墙移动 100mm 且 ReferenceID 改为 W-02、删除 DuctFar、新增
AddedColumn、墙 Qto 体积改为 1.8（制造非零 Qto 增量）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from tenderblueprint.models import (
    ModelError,
    check_model_alignment,
    check_net_height,
    compare_ifc_versions,
    compute_quantities,
    coordination_backend_available,
    load_boq_mapping,
    map_4d_activities,
    merge_ifc_models,
    render_coordination_svg,
    run_clash_detection,
)
from tenderblueprint.planning.cpm import Activity, Dependency, DependencyType


def _has(mod: str) -> bool:
    return importlib.util.find_spec(mod) is not None


needs_bim = pytest.mark.skipif(not _has("ifcopenshell"), reason="需要 ifcopenshell（extra: bim）")
needs_clash = pytest.mark.skipif(
    not (_has("ifcopenshell") and _has("ifcclash.ifcclash")),
    reason="需要 ifcclash（extra: bim-coordination）",
)
needs_diff = pytest.mark.skipif(
    not (_has("ifcopenshell") and _has("ifcdiff")),
    reason="需要 ifcdiff（extra: bim-coordination）",
)
needs_merge = pytest.mark.skipif(
    not (_has("ifcopenshell") and _has("ifcpatch")),
    reason="需要 ifcpatch（extra: bim-coordination）",
)
needs_fcl = pytest.mark.skipif(not _has("fcl"), reason="需要 python-fcl（extra: bim-coordination）")


# ---------------------------------------------------------------------------
# 合成夹具
# ---------------------------------------------------------------------------

def _base_model(include_unit: bool = True, site_offset_mm=(0, 0, 0), gid_overrides=None):
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.geometry
    import ifcopenshell.api.project
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.unit

    api = ifcopenshell.api
    model = api.project.create_file(version="IFC4")
    project = api.root.create_entity(model, ifc_class="IfcProject", name="Coord Synthetic Project")
    site = api.root.create_entity(model, ifc_class="IfcSite", name="Coord Site")
    building = api.root.create_entity(model, ifc_class="IfcBuilding", name="Coord Building")
    storey = api.root.create_entity(model, ifc_class="IfcBuildingStorey", name="Level 1")
    for product, parent in [(site, project), (building, site), (storey, building)]:
        api.aggregate.assign_object(model, products=[product], relating_object=parent)
    storey.Elevation = 0.0
    # 版本夹具须保住空间实体 GlobalId，否则 diff 会把 Site/Building/Storey
    # 误报为删+增；此处按名称应用 overrides 中命中的空间/项目 GlobalId。
    spatial_named = {
        "Coord Synthetic Project": project,
        "Coord Site": site,
        "Coord Building": building,
        "Level 1": storey,
    }
    for name, entity in spatial_named.items():
        if gid_overrides and name in gid_overrides:
            entity.GlobalId = gid_overrides[name]

    volume_m3 = None
    if include_unit:
        length_mm = api.unit.add_si_unit(model, unit_type="LENGTHUNIT", prefix="MILLI")
        area_m2 = api.unit.add_si_unit(model, unit_type="AREAUNIT", prefix=None)
        volume_m3 = api.unit.add_si_unit(model, unit_type="VOLUMEUNIT", prefix=None)
        api.unit.assign_unit(model, units=[length_mm, area_m2, volume_m3])
    ctx = api.context.add_context(
        model, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW"
    )

    def pt(x, y, z=0.0):
        return model.createIfcCartesianPoint((float(x), float(y), float(z)))

    def placement(rel_to, loc):
        ax = model.createIfcAxis2Placement3D(pt(*loc), None, None)
        return model.createIfcLocalPlacement(rel_to, ax)

    site_place = placement(None, site_offset_mm)
    site.ObjectPlacement = site_place
    building_place = placement(site_place, (0, 0, 0))
    building.ObjectPlacement = building_place
    storey_place = placement(building_place, (0, 0, 0))
    storey.ObjectPlacement = storey_place

    def rect_profile(width, height):
        pos2d = model.createIfcAxis2Placement2D(
            pt(width / 2, height / 2), model.createIfcDirection((1.0, 0.0))
        )
        return model.createIfcRectangleProfileDef(
            "AREA", None, pos2d, float(width), float(height)
        )

    def box(cls, name, w_mm, d_mm, height_m, loc, zx=None):
        entity = api.root.create_entity(model, ifc_class=cls, name=name)
        entity.ObjectPlacement = placement(storey_place, loc)
        kwargs = {"placement_zx_axes": zx} if zx else {}
        rep = api.geometry.add_profile_representation(
            model, ctx, rect_profile(w_mm, d_mm), depth=height_m, cardinal_point=None, **kwargs
        )
        api.geometry.assign_representation(model, entity, rep)
        api.spatial.assign_container(model, products=[entity], relating_structure=storey)
        return entity

    return {
        "api": api,
        "model": model,
        "storey": storey,
        "volume_m3": volume_m3,
        "box": box,
    }


def _apply_gid_overrides(named: dict, overrides: dict | None) -> None:
    for name, gid in (overrides or {}).items():
        if name in named:
            named[name].GlobalId = gid


def build_arch(path: Path, **kwargs) -> Path:
    """建筑专业：墙 + 风管。kwargs 见模块 docstring 的 v2 说明。"""
    gid_overrides = kwargs.pop("gid_overrides", None)
    wall_dx = kwargs.pop("wall_dx_mm", 0)
    wall_reference = kwargs.pop("wall_reference", "W-01")
    wall_qto_volume = kwargs.pop("wall_qto_volume", 1.62)
    exclude_duct_far = kwargs.pop("exclude_duct_far", False)
    add_column = kwargs.pop("add_column", False)
    if kwargs:
        raise TypeError(f"build_arch 未知参数: {kwargs}")

    import ifcopenshell.api.pset as pset_api

    env = _base_model(gid_overrides=gid_overrides)
    api, model, box = env["api"], env["model"], env["box"]
    named = {}
    named["WallArch"] = box("IfcWall", "WallArch", 3000, 200, 2.7, (wall_dx, 3800, 200))
    duct_zx = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    if not exclude_duct_far:
        named["DuctFar"] = box("IfcDuctSegment", "DuctFar", 400, 300, 2.0, (500, 1000, 2000), zx=duct_zx)
    named["DuctNear"] = box("IfcDuctSegment", "DuctNear", 400, 300, 2.0, (500, 1600, 2099), zx=duct_zx)
    named["DuctPen"] = box("IfcDuctSegment", "DuctPen", 400, 300, 2.0, (500, 2200, 2101), zx=duct_zx)
    named["DuctLow"] = box("IfcDuctSegment", "DuctLow", 400, 300, 2.0, (500, 3000, 1200), zx=duct_zx)
    if add_column:
        named["AddedColumn"] = box("IfcColumn", "AddedColumn", 400, 400, 3.0, (4500, 1000, 200))

    wall = named["WallArch"]
    pset = pset_api.add_pset(model, product=wall, name="Pset_WallCommon")
    pset_api.edit_pset(model, pset=pset, properties={"ReferenceID": wall_reference, "LoadBearing": True})
    qto = pset_api.add_qto(model, product=wall, name="Qto_WallBaseQuantities")
    pset_api.edit_qto(model, qto=qto, properties={"NetVolume": float(wall_qto_volume), "NetArea": 8.1})
    for rel in wall.IsDefinedBy or ():
        if rel.is_a("IfcRelDefinesByProperties") and rel.RelatingPropertyDefinition.is_a(
            "IfcElementQuantity"
        ):
            for quantity in rel.RelatingPropertyDefinition.Quantities or ():
                if quantity.Name == "NetVolume" and env["volume_m3"] is not None:
                    quantity.Unit = env["volume_m3"]

    _apply_gid_overrides(named, gid_overrides)
    out = Path(path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(out))
    return out


def build_struct(path: Path, **kwargs) -> Path:
    """结构专业：板（墙支承其上）+ 柱（与墙重叠）+ 三根梁（梁底 z=2400）。"""
    include_unit = kwargs.pop("include_unit", True)
    site_offset = kwargs.pop("site_offset_mm", (0, 0, 0))
    if kwargs:
        raise TypeError(f"build_struct 未知参数: {kwargs}")

    import ifcopenshell.api.pset as pset_api

    env = _base_model(include_unit=include_unit, site_offset_mm=site_offset)
    model, box = env["model"], env["box"]
    named = {}
    named["SlabStruct"] = box("IfcSlab", "SlabStruct", 6000, 4000, 0.2, (0, 0, 0))
    named["ColumnStruct"] = box("IfcColumn", "ColumnStruct", 400, 400, 3.0, (2800, 3800, 0))
    named["BeamFar"] = box("IfcBeam", "BeamFar", 4000, 400, 0.3, (0, 1000, 2400))
    named["BeamNear"] = box("IfcBeam", "BeamNear", 4000, 400, 0.3, (0, 1600, 2400))
    named["BeamPen"] = box("IfcBeam", "BeamPen", 4000, 400, 0.3, (0, 2200, 2400))

    slab = named["SlabStruct"]
    qto = pset_api.add_qto(model, product=slab, name="Qto_SlabBaseQuantities")
    pset_api.edit_qto(model, qto=qto, properties={"NetVolume": 4.8, "NetArea": 24.0})
    for rel in slab.IsDefinedBy or ():
        if rel.is_a("IfcRelDefinesByProperties") and rel.RelatingPropertyDefinition.is_a(
            "IfcElementQuantity"
        ):
            for quantity in rel.RelatingPropertyDefinition.Quantities or ():
                if env["volume_m3"] is not None and quantity.Name == "NetVolume":
                    quantity.Unit = env["volume_m3"]

    out = Path(path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(out))
    return out


def gid_by_name(path: Path) -> dict[str, str]:
    import ifcopenshell

    model = ifcopenshell.open(str(path))
    result = {}
    for entity in model.by_type("IfcProduct"):
        if getattr(entity, "Name", None) and getattr(entity, "GlobalId", None):
            result[entity.Name] = entity.GlobalId
    return result


def make_pair(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    arch = build_arch(tmp_path / "arch.ifc")
    struct = build_struct(tmp_path / "struct.ifc")
    gids = {**gid_by_name(arch), **gid_by_name(struct)}
    return arch, struct, gids


def find_pair(records: list[dict], a_name: str, b_name: str) -> dict | None:
    for record in records:
        if record.get("a_name") == a_name and record.get("b_name") == b_name:
            return record
        if record.get("a_name") == b_name and record.get("b_name") == a_name:
            return record
    return None


def issue_codes(report: dict) -> list[str]:
    return [i["code"] for i in report.get("issues", [])]


# ---------------------------------------------------------------------------
# 后端可用性与对齐预检
# ---------------------------------------------------------------------------

@needs_bim
def test_coordination_backend_available_report() -> None:
    # 本机已 uv sync --all-extras 实际安装，核心链应可用；无依赖环境下
    # needs_bim 仅保证 ifcopenshell，核心结论随 ifcclash 有无而定。
    available, detail = coordination_backend_available()
    assert set(detail) == {"ifcopenshell", "ifcclash", "ifcdiff", "ifcpatch", "ifc5d", "fcl", "deepdiff"}
    assert available is _has("ifcclash.ifcclash")


@needs_bim
@pytest.mark.parametrize("rotated, expected", [(False, [12., 0., 0.]), (True, [10., 2., 0.])])
def test_world_origin_applies_parent_once(rotated, expected) -> None:
    from tenderblueprint.models.coordination import _world_origin_m

    model = _base_model(site_offset_mm=(2000, 0, 0))["model"]
    site = model.by_type("IfcSite")[0]
    origin = model.createIfcCartesianPoint((10000., 0., 0.))
    x_axis = model.createIfcDirection((0., 1., 0.)) if rotated else None
    z_axis = model.createIfcDirection((0., 0., 1.)) if rotated else None
    axis = model.createIfcAxis2Placement3D(origin, z_axis, x_axis)
    site.ObjectPlacement.PlacementRelTo = model.createIfcLocalPlacement(None, axis)
    point, method, losses = _world_origin_m(model, 0.001)
    assert point == pytest.approx(expected)
    assert method == "placement_chain"
    assert any("world_origin_chain_has_rotation" in s for s in losses) == rotated


@needs_bim
def test_alignment_same_origin_passes(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    report = check_model_alignment(
        [{"path": arch, "discipline": "arch"}, {"path": struct, "discipline": "struct"}]
    )
    assert report["aligned"] is True
    assert report["status"] == "passed"
    assert [s["units"] for s in report["sources"]] == ["mm", "mm"]
    assert all(s["world_origin"] == pytest.approx([0.0, 0.0, 0.0]) for s in report["sources"])
    assert [s["discipline"] for s in report["sources"]] == ["arch", "struct"]


@needs_bim
def test_alignment_site_offset_mismatch_and_clash_refuses(tmp_path: Path) -> None:
    arch = build_arch(tmp_path / "arch.ifc")
    struct = build_struct(tmp_path / "struct.ifc", site_offset_mm=(5000, 0, 0))
    report = check_model_alignment([arch, struct])
    assert report["aligned"] is False
    assert "origin_mismatch" in issue_codes(report)
    with pytest.raises(ModelError) as excinfo:
        run_clash_detection([arch], [struct], mode="collision")
    assert excinfo.value.code == "coordinate_misalignment"


@needs_bim
def test_alignment_missing_unit_fails(tmp_path: Path) -> None:
    arch = build_arch(tmp_path / "arch.ifc")
    struct = build_struct(tmp_path / "struct.ifc", include_unit=False)
    report = check_model_alignment([arch, struct])
    assert report["aligned"] is False
    assert "missing_length_unit" in issue_codes(report)


# ---------------------------------------------------------------------------
# 物理合并（显式调用，非默认路径）
# ---------------------------------------------------------------------------

@needs_merge
def test_merge_projects_records_global_id_sources(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    out = tmp_path / "merged.ifc"
    report = merge_ifc_models(
        [{"path": arch, "discipline": "arch"}, {"path": struct, "discipline": "struct"}],
        output_path=out,
    )
    assert report["status"] == "passed", report["issues"]
    assert out.is_file()
    assert report["output_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    mapping = report["global_id_source_map"]
    assert mapping[gids["WallArch"]]["discipline"] == "arch"
    assert mapping[gids["ColumnStruct"]]["discipline"] == "struct"
    assert len(report["merged_project_global_ids"]) == 2
    merged_gids = set(gid_by_name(out).values())
    assert gids["WallArch"] in merged_gids
    assert gids["ColumnStruct"] in merged_gids
    assert report["counts"]["missing_after_merge"] == 0


# ---------------------------------------------------------------------------
# 碰撞：collision/intersection/clearance 与允许接触白名单
# ---------------------------------------------------------------------------

@needs_clash
def test_collision_overlap_and_allowed_touching_whitelist(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    report = run_clash_detection(
        [arch],
        [struct],
        mode="collision",
        allow_touching=False,
        allowed_pairs=[
            {
                "a_class": "IfcWall",
                "b_class": "IfcSlab",
                "allow_touching": True,
                "reason": "墙体支承于结构板顶，面接触为设计意图（合成规则）",
            }
        ],
    )
    wall_column = find_pair(report["clashes"], "WallArch", "ColumnStruct")
    assert wall_column is not None, report["clashes"]
    assert wall_column["a_global_id"] == gids["WallArch"]
    assert wall_column["b_global_id"] == gids["ColumnStruct"]
    assert wall_column["a_ifc_class"] == "IfcWall"
    assert wall_column["b_ifc_class"] == "IfcColumn"
    assert wall_column["p1"] is not None and wall_column["p2"] is not None
    assert wall_column["type"] in ("protrusion", "pierce", "collision")

    # 板墙贴合在白名单下归 allowed，且不再出现在 clashes 中
    assert find_pair(report["clashes"], "WallArch", "SlabStruct") is None
    touching = find_pair(report["allowed_touching_contacts"], "WallArch", "SlabStruct")
    assert touching is not None, report
    assert touching["is_touching"] is True
    assert touching["matched_allowed_pair"]["a_class"] == "IfcWall"

    # 风管穿透梁 1mm 必须为碰撞（白名单不覆盖该类对）
    pen = find_pair(report["clashes"], "DuctPen", "BeamPen")
    assert pen is not None
    assert report["status"] == "issues_found"


@needs_clash
def test_clash_requires_b_group(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    with pytest.raises(ModelError) as excinfo:
        run_clash_detection([arch, struct], mode="collision")
    assert excinfo.value.code == "invalid_source"


@needs_clash
def test_collision_touching_without_whitelist_is_reported(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    report = run_clash_detection([arch], [struct], mode="collision", allow_touching=False)
    touching = find_pair(report["clashes"], "WallArch", "SlabStruct")
    assert touching is not None, report["clashes"]
    assert touching["is_touching"] is True


@needs_clash
def test_collision_global_allow_touching_suppresses_touch_only(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    report = run_clash_detection([arch], [struct], mode="collision", allow_touching=True)
    assert find_pair(report["clashes"], "WallArch", "SlabStruct") is None
    assert find_pair(report["allowed_touching_contacts"], "WallArch", "SlabStruct") is not None
    # 体积重叠不因全局 allow_touching 被豁免
    assert find_pair(report["clashes"], "WallArch", "ColumnStruct") is not None


@needs_clash
def test_intersection_mode_known_overlaps(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    report = run_clash_detection(
        [arch], [struct], mode="intersection", tolerance_m=0.0, check_all=False
    )
    assert find_pair(report["clashes"], "WallArch", "ColumnStruct") is not None
    assert find_pair(report["clashes"], "DuctPen", "BeamPen") is not None
    assert find_pair(report["clashes"], "DuctNear", "BeamNear") is None
    assert find_pair(report["clashes"], "DuctFar", "BeamFar") is None


@needs_clash
def test_clearance_mode_boundaries_1mm_and_100mm(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    near_run = run_clash_detection(
        [arch], [struct], mode="clearance", clearance_m=0.05, clash_set_name="near"
    )
    near = find_pair(near_run["clashes"], "DuctNear", "BeamNear")
    assert near is not None, near_run["clashes"]
    assert near["distance"] == pytest.approx(0.001, abs=1e-6)
    assert find_pair(near_run["clashes"], "DuctFar", "BeamFar") is None

    far_run = run_clash_detection(
        [arch], [struct], mode="clearance", clearance_m=0.101, clash_set_name="far"
    )
    far = find_pair(far_run["clashes"], "DuctFar", "BeamFar")
    assert far is not None
    assert far["distance"] == pytest.approx(0.100, abs=1e-6)


@needs_clash
@needs_fcl
def test_clash_aux_fcl_verify(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    report = run_clash_detection(
        [arch], [struct], mode="collision", aux_fcl_verify=True
    )
    record = find_pair(report["clashes"], "WallArch", "ColumnStruct")
    assert record is not None
    assert record["aux_fcl"]["available"] is True
    assert record["aux_fcl"]["is_collision"] is True
    assert record["aux_fcl"]["distance_m"] == pytest.approx(0.0, abs=1e-6)


@needs_clash
def test_clash_json_and_minimal_bcf_outputs(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    json_out = tmp_path / "clashes.json"
    bcf_out = tmp_path / "clashes.bcf"
    report = run_clash_detection(
        [arch],
        [struct],
        mode="collision",
        output_path=json_out,
        bcf_path=bcf_out,
    )
    assert json_out.is_file() and bcf_out.is_file()
    assert report["outputs"]["json_sha256"] == hashlib.sha256(json_out.read_bytes()).hexdigest()
    assert report["outputs"]["bcf_sha256"] == hashlib.sha256(bcf_out.read_bytes()).hexdigest()
    saved = json.loads(json_out.read_text(encoding="utf-8"))
    assert saved["counts"]["clashes"] == report["counts"]["clashes"] > 0

    with zipfile.ZipFile(bcf_out) as archive:
        names = archive.namelist()
        assert "bcf.version" in names
        assert archive.read("bcf.version").decode("utf-8").strip() == "2.1"
        assert "project.bcfp" in names
        topic_markups = [n for n in names if n.endswith("/markup.bcf")]
        viewpoints = [n for n in names if n.endswith("/viewpoint.bcfv")]
        assert len(topic_markups) == report["counts"]["clashes"]
        assert len(viewpoints) == report["counts"]["clashes"]
        ns = {"b": "http://www.open-buildingsmart.org/bcf/2.1"}
        found_wall_column = False
        for name in viewpoints:
            root = ET.fromstring(archive.read(name))
            guids = {
                c.get("IfcGuid")
                for c in root.findall(".//b:Components//b:Component", ns)
            }
            if guids == {gids["WallArch"], gids["ColumnStruct"]}:
                found_wall_column = True
        assert found_wall_column
        for name in topic_markups:
            root = ET.fromstring(archive.read(name))
            assert root.findall(".//b:Topic", ns)


# ---------------------------------------------------------------------------
# 净高：竖直射线网格 + clearance≠净高
# ---------------------------------------------------------------------------

@needs_bim
def test_net_height_low_duct_cells_and_pairs(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    report = check_net_height(
        [arch, struct],
        region={"x_min_m": 0.75, "x_max_m": 2.25, "y_min_m": 3.05, "y_max_m": 3.35},
        grid_step_m=0.5,
        min_height_m=1.5,
        floor_global_ids=[gids["SlabStruct"]],
        prescreen_clearance_m=0.15,
    )
    # xs=0.75,1.25,1.75,2.25；ys 以 0.5 步进自 3.05 起只有 3.05 在界内+端点 3.35
    # 界内检查：ny=floor(0.30/0.5)+1=1，故仅 y=3.05 一行 4 格。
    assert report["counts"]["grid_points"] == 4
    assert report["counts"]["cells_below_min"] == 4
    assert report["min_headroom_m"] == pytest.approx(1.0, abs=1e-6)
    assert len(report["pairs"]) == 1
    pair = report["pairs"][0]
    assert pair["overhead_global_id"] == gids["DuctLow"]
    assert pair["floor_global_id"] == gids["SlabStruct"]
    assert pair["cell_count"] == 4
    assert pair["min_headroom_m"] == pytest.approx(1.0, abs=1e-6)
    assert all(c["headroom_m"] == pytest.approx(1.0, abs=1e-6) for c in report["cells_below_min"])
    # clearance 预筛与净高数值不可互换：预筛含风管-梁 1mm 距离，
    # 而净高格元给出的是竖直距离（低点 1.0m），两者口径不同已显式标注。
    assert report["prescreen"] is not None
    prescreen_pairs = {
        (p["a_global_id"], p["b_global_id"]): p for p in report["prescreen"]["pairs"]
    }
    key = (gids["DuctNear"], gids["BeamNear"])
    assert key in prescreen_pairs
    assert prescreen_pairs[key]["distance"] == pytest.approx(0.001, abs=1e-6)
    assert any("clearance不等于净高" in loss for loss in report["losses"])


@needs_bim
def test_net_height_beam_lane_not_below_threshold(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    # BeamNear 车道：首个上方构件为 DuctNear（底 2.099），净高 1.899m，
    # 高于调用方阈值 1.5m 故不标红——与 clearance 的 0.001m 形成对照。
    report = check_net_height(
        [arch, struct],
        region={"x_min_m": 0.75, "x_max_m": 2.25, "y_min_m": 1.75, "y_max_m": 1.75},
        grid_step_m=0.5,
        min_height_m=1.5,
        floor_global_ids=[gids["SlabStruct"]],
    )
    assert report["counts"]["grid_points"] == 4
    assert report["counts"]["cells_with_overhead"] == 4
    assert report["counts"]["cells_below_min"] == 0
    assert report["cells_below_min"] == []


@needs_bim
def test_net_height_requires_floor_reference(tmp_path: Path) -> None:
    arch, _struct, _gids = make_pair(tmp_path)
    with pytest.raises(ModelError) as excinfo:
        check_net_height(
            [arch],
            region={"x_min_m": 0.0, "x_max_m": 1.0, "y_min_m": 0.0, "y_max_m": 1.0},
            grid_step_m=0.5,
            min_height_m=1.5,
        )
    assert excinfo.value.code == "invalid_floor_reference"


# ---------------------------------------------------------------------------
# 构件量与清单映射候选
# ---------------------------------------------------------------------------

def _mapping_rules() -> list[dict]:
    return [
        {
            "rule_id": "wall-qto",
            "ifc_class": "IfcWall",
            "condition": {"name_contains": "WallArch"},
            "quantity": {"kind": "qto", "name": "NetVolume"},
            "boq_code": "SYN-WALL-001",
            "project_feature": "合成墙体（映射候选，模型量口径）",
            "unit": "m3",
        },
        {
            "rule_id": "slab-qto",
            "ifc_class": "IfcSlab",
            "condition": {"name_contains": "SlabStruct"},
            "quantity": {"kind": "qto", "name": "NetVolume"},
            "boq_code": "SYN-SLAB-001",
            "project_feature": "合成结构板（映射候选，模型量口径）",
            "unit": "m3",
        },
        {
            "rule_id": "beam-count",
            "ifc_class": "IfcBeam",
            "condition": {"selector": "IfcBeam"},
            "quantity": {"kind": "count"},
            "boq_code": "SYN-BEAM-001",
            "project_feature": "合成梁（选择器计数）",
            "unit": "根",
        },
        {
            "rule_id": "column-mesh",
            "ifc_class": "IfcColumn",
            "condition": {"name_contains": "ColumnStruct"},
            "quantity": {"kind": "mesh_volume"},
            "boq_code": "SYN-COL-001",
            "project_feature": "合成柱（网格模型量）",
            "unit": "m3",
        },
    ]


@needs_bim
def test_quantities_qto_count_mesh_and_mapping_json(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    mapping_path = tmp_path / "boq-mapping.json"
    mapping_path.write_text(
        json.dumps({"rules": _mapping_rules()}, ensure_ascii=False), encoding="utf-8"
    )
    rules = load_boq_mapping(mapping_path)
    report = compute_quantities([arch, struct], rules)
    by_rule = {r["rule_id"]: r for r in report["by_rule"]}

    assert by_rule["wall-qto"]["total_value"] == pytest.approx(1.62)
    assert by_rule["wall-qto"]["quantity_source_counts"] == {"qto": 1}
    assert by_rule["wall-qto"]["element_global_ids"] == [gids["WallArch"]]

    assert by_rule["slab-qto"]["total_value"] == pytest.approx(4.8)
    assert by_rule["slab-qto"]["quantity_source_counts"] == {"qto": 1}

    assert by_rule["beam-count"]["total_value"] == pytest.approx(3.0)
    assert by_rule["beam-count"]["element_count"] == 3
    assert by_rule["beam-count"]["quantity_source_counts"] == {"selector_count": 3}
    assert set(by_rule["beam-count"]["element_global_ids"]) == {
        gids["BeamFar"],
        gids["BeamNear"],
        gids["BeamPen"],
    }

    assert by_rule["column-mesh"]["total_value"] == pytest.approx(0.48, abs=1e-6)
    assert by_rule["column-mesh"]["quantity_source_counts"] == {"mesh_volume": 1}
    assert by_rule["column-mesh"]["is_model_quantity_only"] is True

    # 模型量不得冒充清单量
    assert all(r["is_boq_quantity"] is False for r in report["by_rule"])
    assert all(e["is_boq_quantity"] is False and e["is_model_quantity"] is True for e in report["elements"])
    assert any("不得冒充清单量" in loss or "模型量" in loss for loss in report["losses"])
    # 风管未配置规则 → 显式未映射清单
    unmapped_names = {u["name"] for u in report["unmapped_elements"]}
    assert {"DuctFar", "DuctNear", "DuctPen", "DuctLow"} <= unmapped_names


@needs_bim
def test_quantities_duplicate_global_id_counted_once(tmp_path: Path) -> None:
    arch, struct, _gids = make_pair(tmp_path)
    report = compute_quantities([arch, arch, struct], _mapping_rules())
    by_rule = {r["rule_id"]: r for r in report["by_rule"]}
    assert by_rule["wall-qto"]["total_value"] == pytest.approx(1.62)
    assert by_rule["wall-qto"]["element_count"] == 1
    assert "duplicate_global_id_counted_once" in issue_codes(report)


@needs_bim
def test_quantities_invalid_rule_rejected(tmp_path: Path) -> None:
    arch, _struct, _gids = make_pair(tmp_path)
    with pytest.raises(ModelError) as excinfo:
        compute_quantities([arch], [{"ifc_class": "IfcWall", "quantity": {"kind": "bogus"}}])
    assert excinfo.value.code == "invalid_mapping_rule"


# ---------------------------------------------------------------------------
# 版本差异：移动/删除/属性改动/新增 与 GlobalId 重生成告警
# ---------------------------------------------------------------------------

@needs_diff
def test_version_diff_move_delete_change_add(tmp_path: Path) -> None:
    arch_v1 = build_arch(tmp_path / "arch-v1.ifc")
    gids_v1 = gid_by_name(arch_v1)
    overrides = {name: gid for name, gid in gids_v1.items() if name != "AddedColumn"}
    arch_v2 = build_arch(
        tmp_path / "arch-v2.ifc",
        gid_overrides=overrides,
        wall_dx_mm=100,
        wall_reference="W-02",
        wall_qto_volume=1.8,
        exclude_duct_far=True,
        add_column=True,
    )
    gids_v2 = gid_by_name(arch_v2)
    report = compare_ifc_versions(arch_v1, arch_v2)
    assert report["counts"]["deleted"] == 1
    assert report["deleted_global_ids"] == [gids_v1["DuctFar"]]
    assert report["counts"]["added"] == 1
    assert report["added_global_ids"] == [gids_v2["AddedColumn"]]
    assert gids_v1["WallArch"] in report["changed_global_ids"]
    assert report["by_class"]["IfcDuctSegment"]["deleted"] == 1
    assert report["by_class"]["IfcColumn"]["added"] == 1
    assert report["by_class"]["IfcWall"]["changed"] == 1

    wall_qto = [
        r for r in report["qto_deltas"]
        if r["ifc_global_id"] == gids_v1["WallArch"] and r["quantity"].endswith("NetVolume")
    ]
    assert wall_qto and wall_qto[0]["old_value"] == pytest.approx(1.62)
    assert wall_qto[0]["new_value"] == pytest.approx(1.8)
    assert wall_qto[0]["delta"] == pytest.approx(0.18)
    wall_total = next(
        r for r in report["qto_totals"]
        if r["element_type"] == "IfcWall" and r["quantity"].endswith("NetVolume")
    )
    assert wall_total["delta"] == pytest.approx(0.18)


@needs_diff
def test_version_diff_global_id_regenerated_warning(tmp_path: Path) -> None:
    import ifcopenshell.guid as guid_module

    arch_v1 = build_arch(tmp_path / "arch-v1.ifc")
    gids_v1 = gid_by_name(arch_v1)
    overrides = dict(gids_v1)
    new_wall_gid = guid_module.new()
    overrides["WallArch"] = new_wall_gid
    arch_v3 = build_arch(tmp_path / "arch-v3.ifc", gid_overrides=overrides)
    report = compare_ifc_versions(arch_v1, arch_v3)
    assert gids_v1["WallArch"] in report["deleted_global_ids"]
    assert new_wall_gid in report["added_global_ids"]
    candidates = report["possible_global_id_regenerated"]
    assert candidates == [
        {
            "deleted_global_id": gids_v1["WallArch"],
            "added_global_id": new_wall_gid,
            "element_type": "IfcWall",
            "name": "WallArch",
        }
    ]
    assert "possible_global_id_regenerated" in issue_codes(report)


# ---------------------------------------------------------------------------
# 4D：CPM 时间窗可见集、未映射/未知/冲突负例
# ---------------------------------------------------------------------------

@needs_bim
def test_4d_two_activities_cpm_windows(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    activities = [
        Activity(id="A-slab", duration=3, name="结构板"),
        Activity(
            id="B-wall",
            duration=2,
            name="墙体",
            predecessors=(Dependency("A-slab", DependencyType.FS),),
        ),
    ]
    mapping = {
        "A-slab": {"global_ids": [gids["SlabStruct"]], "mode": "from_start"},
        "B-wall": {"global_ids": [gids["WallArch"], gids["ColumnStruct"]], "mode": "active"},
    }
    report = map_4d_activities(activities, mapping, sources=[arch, struct])
    assert report["status"] == "passed", report["issues"]
    assert report["cpm"]["project_duration"] == 5
    assert report["activity_windows"]["A-slab"]["es"] == 0
    assert report["activity_windows"]["A-slab"]["ef"] == 3
    assert report["activity_windows"]["B-wall"]["es"] == 3
    assert report["activity_windows"]["B-wall"]["ef"] == 5
    timeline = {row["time"]: row["visible_global_ids"] for row in report["timeline"]}
    assert timeline[0] == [gids["SlabStruct"]]
    assert timeline[2] == [gids["SlabStruct"]]
    assert timeline[3] == sorted([gids["SlabStruct"], gids["WallArch"], gids["ColumnStruct"]])
    assert timeline[4] == timeline[3]


@needs_bim
def test_4d_unmapped_unknown_and_conflict_cases() -> None:
    activities = [
        Activity(id="A", duration=2),
        Activity(id="B", duration=2, predecessors=(Dependency("A"),)),
        Activity(id="C", duration=1, predecessors=(Dependency("B"),)),
    ]
    mapping = {
        "A": {"global_ids": ["1" * 22], "mode": "active"},
        "B": {"global_ids": ["1" * 22, "0" * 22], "mode": "active"},
        "Z9": {"global_ids": ["1" * 22], "mode": "active"},
    }
    report = map_4d_activities(
        activities, mapping, known_global_ids={"1" * 22}
    )
    codes = issue_codes(report)
    assert "mapping_for_unknown_activity" in codes
    assert "unknown_global_id" in codes
    assert "unmapped_activity" in codes
    assert "global_id_mapped_to_multiple_activities" in codes
    assert report["unmapped_activity_ids"] == ["C"]
    assert report["conflicts"] == [
        {"global_id": "1" * 22, "activity_ids": ["A", "B"]}
    ]
    assert report["status"] == "failed"


# ---------------------------------------------------------------------------
# 轻量化 SVG：三投影与碰撞着色
# ---------------------------------------------------------------------------

@needs_bim
def test_coordination_svg_three_projections_and_clash_color(tmp_path: Path) -> None:
    arch, struct, gids = make_pair(tmp_path)
    clash_ids = [gids["WallArch"], gids["ColumnStruct"]]
    outputs = {}
    for projection in ("top", "front", "left"):
        out = tmp_path / f"{projection}.svg"
        result = render_coordination_svg(
            [{"path": arch, "discipline": "arch"}, {"path": struct, "discipline": "struct"}],
            projection=projection,
            clash_global_ids=clash_ids,
            output_path=out,
        )
        outputs[projection] = result
        svg = result["svg"]
        assert svg.lstrip().startswith("<svg")
        assert "<polygon" in svg
        assert "#e5383b" in svg
        assert "arch" in svg and "struct" in svg
        assert hashlib.sha256(out.read_bytes()).hexdigest() == result["svg_sha256"]
        assert result["counts"]["triangles"] > 0
        assert result["counts"]["clash_elements_drawn"] == 2
    # 顶投影纵轴为 y（最大约 4.2m），正投影纵轴为 z（最大 3.0m）
    assert outputs["front"]["bounds"]["v_max"] == pytest.approx(3.0, abs=1e-6)
    assert outputs["top"]["bounds"]["v_max"] == pytest.approx(4.2, abs=1e-6)
    with pytest.raises(ModelError) as excinfo:
        render_coordination_svg([arch], projection="perspective")
    assert excinfo.value.code == "invalid_projection"
