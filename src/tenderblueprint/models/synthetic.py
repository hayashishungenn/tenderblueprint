"""合成 IFC/STEP 夹具生成器（仅测试与演示，无真实项目数据）。

IFC4 最小模型（单位 mm）：
IfcProject→Site→Building→Storey→Space；板、门洞墙（三盒体拼装及门楣）、旋转 45°
墙、柱、门板、风管（嵌套于 Space 放置）；实例/类型 pset 与 Qto（含非项目单位 mm²/mm³
与项目 m²/m³ 两种数量单位）。负例开关：无单位、GlobalId 重复、悬空构件、GlobalId 缺失。

夹具简化声明：门洞墙用三盒体拼装而非布尔切除——实测 OCCT 对布尔切除墙的
正/back 面三角化不完整（面积缺失，见 ADR-0051）；门洞构件（IfcOpeningElement）
独立存在并以 IfcRelVoidsElement 关联墙体。此简化只影响夹具几何统计口径，
不影响被测管线逻辑。
"""

from __future__ import annotations

import math
from pathlib import Path

from ._common import ModelError

__all__ = ["build_synthetic_ifc", "build_synthetic_step"]


def _require_ifcopenshell_api():
    from ._common import require_bim

    require_bim()
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.geometry
    import ifcopenshell.api.project
    import ifcopenshell.api.pset
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.type
    import ifcopenshell.api.unit

    return ifcopenshell


def build_synthetic_ifc(
    path: Path,
    *,
    include_unit: bool = True,
    duplicate_global_id: bool = False,
    dangling: bool = False,
    missing_global_id: bool = False,
) -> Path:
    """生成合成 IFC4 文件并写入 path，返回路径。负例选项互不冲突（可组合）。"""
    ifc = _require_ifcopenshell_api()
    api = ifc.api
    model = api.project.create_file(version="IFC4")
    project = api.root.create_entity(model, ifc_class="IfcProject", name="Synthetic Project")
    site = api.root.create_entity(model, ifc_class="IfcSite", name="Synthetic Site")
    building = api.root.create_entity(model, ifc_class="IfcBuilding", name="Synthetic Building")
    storey = api.root.create_entity(model, ifc_class="IfcBuildingStorey", name="Level 1")
    space = api.root.create_entity(model, ifc_class="IfcSpace", name="Room A")
    for product, parent in [(site, project), (building, site), (storey, building), (space, storey)]:
        api.aggregate.assign_object(model, products=[product], relating_object=parent)
    storey.Elevation = 0.0

    area_m2 = volume_m3 = None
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

    def placement(rel_to, loc, axis=None, ref=None):
        ax = model.createIfcAxis2Placement3D(
            pt(*loc),
            model.createIfcDirection(axis) if axis else None,
            model.createIfcDirection(ref) if ref else None,
        )
        return model.createIfcLocalPlacement(rel_to, ax)

    site_place = placement(None, (0, 0, 0))
    site.ObjectPlacement = site_place
    building_place = placement(site_place, (0, 0, 0))
    building.ObjectPlacement = building_place
    storey_place = placement(building_place, (0, 0, 0))
    storey.ObjectPlacement = storey_place
    space_place = placement(storey_place, (0, 0, 0))
    space.ObjectPlacement = space_place

    def rect_profile(width, height, centre=None):
        cx, cy = centre if centre is not None else (width / 2, height / 2)
        pos2d = model.createIfcAxis2Placement2D(pt(cx, cy), model.createIfcDirection((1.0, 0.0)))
        return model.createIfcRectangleProfileDef("AREA", None, pos2d, float(width), float(height))

    def box_product(cls, name, profile, depth_m, place, container, zx=None):
        entity = api.root.create_entity(model, ifc_class=cls, name=name)
        entity.ObjectPlacement = place
        kwargs = {"placement_zx_axes": zx} if zx else {}
        rep = api.geometry.add_profile_representation(
            model, ctx, profile, depth=depth_m, cardinal_point=None, **kwargs
        )
        api.geometry.assign_representation(model, entity, rep)
        if container is not None:
            api.spatial.assign_container(model, products=[entity], relating_structure=container)
        return entity

    wall_zx = ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0))

    # 板：6000×4000mm，高 200mm（顶面即脚手面）
    slab = box_product(
        "IfcSlab", "Synthetic Slab", rect_profile(6000, 4000), 0.2,
        placement(storey_place, (0, 0, 0)), storey,
    )
    # 门洞墙：左段+右段+门楣三盒体，墙体范围 x 0..3000、y 3800..4000、z 0..2700
    wall = api.root.create_entity(model, ifc_class="IfcWall", name="Synthetic Wall")
    wall.ObjectPlacement = placement(storey_place, (0, 4000, 0))
    items = []
    for centre, w, h in [((525, 1350), 1050, 2700), ((2475, 1350), 1050, 2700), ((1500, 2400), 900, 600)]:
        rep = api.geometry.add_profile_representation(
            model, ctx, rect_profile(w, h, centre=centre), depth=0.2,
            cardinal_point=None, placement_zx_axes=wall_zx,
        )
        items.append(rep.Items[0])
    wall_rep = model.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", items)
    wall.Representation = model.createIfcProductDefinitionShape(None, None, [wall_rep])
    api.spatial.assign_container(model, products=[wall], relating_structure=storey)
    # 门洞构件（虚设体）+ 关联
    opening = box_product(
        "IfcOpeningElement", "Synthetic Door Opening", rect_profile(900, 2100), 0.4,
        placement(storey_place, (1050, 4200, 0)), None, zx=wall_zx,
    )
    model.createIfcRelVoidsElement(
        ifc.guid.new(), wall.OwnerHistory, "door opening", None, wall, opening
    )
    # 门板：恰填洞口
    box_product(
        "IfcDoor", "Synthetic Door", rect_profile(900, 2100), 0.04,
        placement(storey_place, (1050, 3920, 0)), storey, zx=wall_zx,
    )
    # 旋转墙：局部原点 (1000,0,200)，绕 Z 45°
    c45 = (math.cos(math.radians(45)), math.sin(math.radians(45)), 0.0)
    rotated_wall = box_product(
        "IfcWall", "Synthetic Rotated Wall", rect_profile(3000, 200), 2.7,
        placement(storey_place, (1000, 0, 200), axis=(0.0, 0.0, 1.0), ref=c45), storey,
    )
    # 柱
    column = box_product(
        "IfcColumn", "Synthetic Column", rect_profile(400, 400), 3.0,
        placement(storey_place, (4500, 3000, 200)), storey,
    )
    # 风管：放置相对 Space（嵌套），沿 +X 长 2000，截面 400×300
    duct = box_product(
        "IfcDuctSegment", "Synthetic Duct", rect_profile(400, 300), 2.0,
        placement(space_place, (1500, 1500, 2500)), space,
        zx=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    )

    # 类型 pset（与实例同名属性，验证合并口径不覆盖）
    wall_type = api.root.create_entity(model, ifc_class="IfcWallType", name="Synthetic Wall Type")
    api.type.assign_type(model, related_objects=[wall], relating_type=wall_type, should_map_representations=False)
    type_pset = api.pset.add_pset(model, product=wall_type, name="TB_SyntheticWallType")
    api.pset.edit_pset(model, pset=type_pset, properties={"FireRating": "EI60", "ReferenceID": "WT-01"})

    # 实例 pset
    pset = api.pset.add_pset(model, product=wall, name="Pset_WallCommon")
    api.pset.edit_pset(model, pset=pset, properties={"ReferenceID": "W-01", "LoadBearing": True})
    slab_pset = api.pset.add_pset(model, product=slab, name="Pset_SlabCommon")
    api.pset.edit_pset(model, pset=slab_pset, properties={"ReferenceID": "S-01"})
    duct_pset = api.pset.add_pset(model, product=duct, name="TB_SyntheticDuct")
    api.pset.edit_pset(model, pset=duct_pset, properties={"ReferenceID": "D-01"})

    # 数量：墙用 mm²/mm³（显式数量单位），板/空间用项目 m²/m³；两者换算链都须正确。
    area_mm2 = api.unit.add_si_unit(model, unit_type="AREAUNIT", prefix="MILLI")
    volume_mm3 = api.unit.add_si_unit(model, unit_type="VOLUMEUNIT", prefix="MILLI")
    wall_qto = api.pset.add_qto(model, product=wall, name="Qto_WallBaseQuantities")
    api.pset.edit_qto(model, qto=wall_qto, properties={"NetArea": 6210000.0, "NetVolume": 1242000000.0})
    slab_qto = api.pset.add_qto(model, product=slab, name="Qto_SlabBaseQuantities")
    api.pset.edit_qto(model, qto=slab_qto, properties={"NetArea": 24.0, "NetVolume": 4.8})
    space_qto = api.pset.add_qto(model, product=space, name="Qto_SpaceBaseQuantities")
    api.pset.edit_qto(model, qto=space_qto, properties={"GrossFloorArea": 24.0})

    def set_quantity_units(entity, mapping):
        for rel in entity.IsDefinedBy or ():
            if rel.is_a("IfcRelDefinesByProperties"):
                definition = rel.RelatingPropertyDefinition
                if definition.is_a("IfcElementQuantity"):
                    for quantity in definition.Quantities or ():
                        unit = mapping.get(quantity.Name)
                        if unit is not None:
                            quantity.Unit = unit

    set_quantity_units(wall, {"NetArea": area_mm2, "NetVolume": volume_mm3})
    if area_m2 is not None:
        set_quantity_units(slab, {"NetArea": area_m2, "NetVolume": volume_m3})
        set_quantity_units(space, {"GrossFloorArea": area_m2})

    if duplicate_global_id:
        rotated_wall.GlobalId = wall.GlobalId
    if dangling:
        box_product(
            "IfcWall", "Synthetic Dangling Wall", rect_profile(1000, 200), 2.7,
            placement(storey_place, (0, 2000, 200)), None,
        )

    out = Path(path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(out))
    if missing_global_id:
        # 结构化写入后按 STEP 文本把柱的 GlobalId 置空（$），构造缺失负例（仅本夹具文件）。
        text = out.read_text(encoding="utf-8")
        column_gid = column.GlobalId
        if column_gid and text.count(column_gid) == 1:
            out.write_text(text.replace(column_gid, "$"), encoding="utf-8", newline="\n")
        else:  # pragma: no cover - 夹具内部一致性保护
            raise ModelError("fixture_error", "missing_global_id 夹具构造失败：GlobalId 出现次数异常")
    return out


def build_synthetic_step(path: Path, *, size_m=(2.0, 1.0, 0.5), unit: str = "M") -> Path:
    """生成合成 STEP 盒体（声明单位 M 或 MM），返回路径。缺 cad 时 not_implemented。"""
    from .step_model import _require_cad

    _require_cad()
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_StepModelType, STEPControl_Writer

    unit = str(unit).upper()
    if unit not in ("M", "MM"):
        raise ModelError("invalid_step_unit", f"夹具仅支持 M/MM 声明单位，收到 {unit!r}")
    sx, sy, sz = (float(v) for v in size_m)
    if unit == "MM":
        sx, sy, sz = sx * 1000.0, sy * 1000.0, sz * 1000.0
    out = Path(path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = STEPControl_Writer()
    previous = Interface_Static.CVal_s("write.step.unit")
    try:
        Interface_Static.SetCVal_s("write.step.unit", unit)
        writer.Transfer(
            BRepPrimAPI_MakeBox(sx, sy, sz).Shape(),
            STEPControl_StepModelType.STEPControl_AsIs,
        )
        status = writer.Write(str(out))
    finally:
        # 还原进程内静态参数，避免污染后续调用方
        try:
            Interface_Static.SetCVal_s("write.step.unit", previous or "MM")
        except Exception:
            pass
    if "RetDone" not in str(status):
        raise ModelError("fixture_error", f"STEP 夹具写入失败: {status}")
    return out
