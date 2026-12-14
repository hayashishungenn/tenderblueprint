"""STEP 精确几何可选分支（Phase 13，cad extra / OCCT via OCP）。

- 缺 cad extra 时显式 not_implemented，不静默（任务书约定优先于 backend_missing）。
- 单位：OCCT 读取保留文件数值（read.step.unit.mode=0 时不转换），因此以
  STEPControl_Reader.FileUnits() 声明的长度单位为准换算到米；
  SystemLengthUnit() 在 mm/m 两类样例上均为 1.0，不用于换算，仅记录。
- 精确与网格区分：BRepGProp 体积/面积、Bnd_Box 包络为 B-Rep 结果（precision=b_rep，
  包络含 gap，见 losses）；BRepMesh 三角化统计为 precision=mesh。
- 视图：OCCT HLRBRep 隐藏线投影生成 SVG（CPU，无 GPU/VTK）。SVG 为投影线图，
  不冒充施工图。STEP 产品结构/名称（XCAF）解析不在本最小管线内（见 NOT_IMPLEMENTED）。
"""

from __future__ import annotations

from pathlib import Path

from ..schema import validate_document
from ..workflow.state import ProjectLock, load_state
from ._common import (
    DEFAULT_MAX_MODEL_BYTES,
    ModelError,
    cad_backend_available,
    ensure_source_registered,
    length_factor_by_name,
    model_id_for_sha,
    revision_id_for,
    resolve_model_path,
    sanitize,
    sha256_bytes,
    stable_hash_id,
)

__all__ = [
    "NOT_IMPLEMENTED",
    "cad_backend_available",
    "read_step_model",
    "register_step_source",
    "register_step_source_in_project",
]

NOT_IMPLEMENTED = [
    "step_product_structure_and_names_xcaf",  # 未解析 AP214/242 产品结构与名称
    "step_brep_editing",  # 只读与统计，不回写编辑后的 STEP
    "step_assembly_hierarchy",  # 装配层级未展开
]

_PROJECTIONS = {
    # name -> (view_dir(Z), x_dir) 投影器轴；平面坐标 (px, py) 直接来自 HLR 化实体
    "top": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "front": ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
    "side": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
}


def _require_cad() -> str:
    available, reason = cad_backend_available()
    if not available:
        raise ModelError(
            "not_implemented",
            f"STEP 支持需要可选 extra 'cad'（cadquery-ocp-novtk / OCCT）：{reason}。"
            "请安装：uv sync --extra cad",
            {"reason": reason, "missing_extra": "cad"},
        )
    return reason


def _load_shape(resolved: Path):
    """读取 STEP 并返回 (shape, declared_length_name, system_scale)。"""
    _require_cad()
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    status = reader.ReadFile(str(resolved))
    if "RetDone" not in str(status):
        raise ModelError(
            "unparseable", f"STEP 文件读取失败: {resolved.name}", {"status": str(status)}
        )
    declared_name = None
    try:
        import OCP.collections as ocp_collections

        seq_cls = ocp_collections.Sequence_TCollection_AsciiString
        len_units, _angle, _solid = seq_cls(), seq_cls(), seq_cls()
        reader.FileUnits(len_units, _angle, _solid)
        if len_units.Length() > 0:
            declared_name = len_units.Value(1).ToCString()
    except Exception:
        declared_name = None
    try:
        system_scale = float(reader.SystemLengthUnit())
    except Exception:
        system_scale = None
    if reader.NbRootsForTransfer() <= 0:
        raise ModelError("unparseable", f"STEP 文件无可转移根: {resolved.name}")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape is None or shape.IsNull():
        raise ModelError("unparseable", f"STEP 转移结果为空形状: {resolved.name}")
    return shape, declared_name, system_scale


def _source_record(resolved, stored, size, sha, declared_name, system_scale, backend_version):
    factor, symbol = length_factor_by_name(declared_name)
    losses = []
    if factor is None:
        losses.append(
            f"step_declared_unit_unknown: 声明长度单位 {declared_name!r} 无法换算到米，不作米制解读"
        )
    record = {
        "model_id": model_id_for_sha(sha),
        "name": resolved.stem,
        "format": "step",
        "source_path": stored,
        "sha256": sha,
        "units": symbol if factor is not None else "unknown",
        "coordinate_system": "step-model-local",
        "parse_capability": "verified" if factor is not None else "partial",
        "losses": losses,
        "status": "parsed" if factor is not None else "partial",
        "size_bytes": size,
        "step_declared_length_unit": declared_name,
        "step_reader_system_length_unit_scale": system_scale,
        "has_georeferencing": False,
        "cad_backend": {"name": "cadquery-ocp-novtk (OCP/OCCT)", "version": backend_version},
    }
    errors = validate_document(record, "model_source")
    if errors:
        raise ModelError(
            "schema_invalid", "STEP 源登记未通过 model-source schema", {"errors": errors}
        )
    record["revision_id"] = revision_id_for(record["model_id"], sha)
    return record


def register_step_source(
    source_path,
    project_dir: Path | None = None,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """登记 STEP 文件（声明单位/哈希），返回 model-source 兼容记录。"""
    backend_version = _require_cad()
    resolved, stored, size, sha = resolve_model_path(
        source_path,
        project_dir=project_dir,
        max_bytes=max_bytes,
        suffixes=(".step", ".stp"),
    )
    _shape, declared_name, system_scale = _load_shape(resolved)
    return _source_record(resolved, stored, size, sha, declared_name, system_scale, backend_version)


def register_step_source_in_project(
    project_dir: Path,
    relative_path: str,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """项目版 STEP 登记：持锁把 source+revision upsert 进 data/ 登记文件。"""
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="step-source-register"):
        load_state(root)
        record = register_step_source(
            relative_path, project_dir=root, max_bytes=max_bytes
        )
        ensure_source_registered(root, record)
        return record


def _count(shape, kind, explorer_cls, enum_value) -> int:
    explorer = explorer_cls(shape, enum_value)
    count = 0
    while explorer.More():
        count += 1
        explorer.Next()
    return count


def _hlr_svg(shape, factor, projection, deflection_file_units):
    """HLR 投影并离散为 SVG polyline 文本；返回 (svg_text, info)。"""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    view_dir, x_dir = _PROJECTIONS[projection]
    algo = HLRBRep_Algo()
    algo.Add(shape)
    algo.Projector(
        HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*view_dir), gp_Dir(*x_dir)))
    )
    algo.Update()
    algo.Hide()
    hlr = HLRBRep_HLRToShape(algo)

    groups = []
    for css_class, getter_names in (
        ("visible", ("VCompound", "Rg1LineVCompound", "RgNLineVCompound")),
        ("hidden", ("HCompound", "Rg1LineHCompound", "RgNLineHCompound")),
    ):
        polylines = []
        for name in getter_names:
            getter = getattr(hlr, name, None)
            if getter is None:
                continue
            try:
                compound = getter()
            except Exception:
                continue
            if compound is None or compound.IsNull():
                continue
            explorer = TopExp_Explorer(compound, TopAbs_EDGE)
            while explorer.More():
                edge = TopoDS.Edge(explorer.Current())
                try:
                    adaptor = BRepAdaptor_Curve(edge)
                    discretiser = GCPnts_QuasiUniformDeflection(
                        adaptor, float(deflection_file_units)
                    )
                    if not discretiser.IsDone() or discretiser.NbPoints() < 2:
                        explorer.Next()
                        continue
                    points = []
                    for i in range(1, discretiser.NbPoints() + 1):
                        p = discretiser.Value(i)
                        scale = factor if factor is not None else 1.0
                        points.append((p.X() * scale, p.Y() * scale))
                except Exception:
                    explorer.Next()
                    continue
                if len(points) >= 2:
                    polylines.append(points)
                explorer.Next()
        if polylines:
            groups.append((css_class, polylines))

    all_points = [pt for _cls, lines in groups for line in lines for pt in line]
    if not all_points:
        raise ModelError("render_failed", "HLR 投影未产生任何边")
    min_x = min(p[0] for p in all_points); max_x = max(p[0] for p in all_points)
    min_y = min(p[1] for p in all_points); max_y = max(p[1] for p in all_points)
    width = max(max_x - min_x, 1e-9); height = max(max_y - min_y, 1e-9)
    pad = 0.05 * max(width, height)
    # R1.7：polyline 输出 -y，viewBox 的 Y 起点须取 -max_y-pad；
    # 非对称 Y 区间若仍用 min_y-pad，点阵整体落入视口外完全空白。
    view_box = (
        f"{min_x - pad:.6f} {-max_y - pad:.6f} {width + 2 * pad:.6f} {height + 2 * pad:.6f}"
    )
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view_box}" '
        f'width="{width * 1000:.3f}mm" height="{height * 1000:.3f}mm">',
        "<title>STEP HLR projection (no GPU)</title>",
    ]
    # SVG y 轴向下：将模型平面 Y 翻转显示（viewBox 已含范围，翻转在坐标层完成）。
    for css_class, lines in groups:
        parts.append(f'<g class="{css_class}">')
        for line in lines:
            pts = " ".join(f"{x:.6f},{-y:.6f}" for x, y in line)
            dash = ' stroke-dasharray="4 2"' if css_class == "hidden" else ""
            parts.append(
                f'<polyline points="{pts}" fill="none" stroke="black" '
                f'stroke-width="0.01"{dash}/>'
            )
        parts.append("</g>")
    parts.append("</svg>")
    svg_text = "\n".join(parts) + "\n"
    info = {
        "edge_count": sum(len(lines) for _c, lines in groups),
        "bounds": [min_x, min_y, max_x, max_y],
        "view_box": view_box,
    }
    return svg_text, info


def read_step_model(
    source_path,
    model_id: str | None = None,
    revision_id: str | None = None,
    project_dir: Path | None = None,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
    mesh_deflection_m: float = 0.01,
    svg_projection: str = "top",
) -> dict:
    """读取 STEP：登记单位、精确 B-Rep 指标、三角化网格统计与 HLR SVG。

    mesh_deflection_m 为三角化/HLR 离散偏差（米，文件声明单位可换算时生效）。
    """
    backend_version = _require_cad()
    if svg_projection not in _PROJECTIONS:
        raise ModelError(
            "invalid_projection",
            f"不支持的 STEP 投影: {svg_projection}，期望 {sorted(_PROJECTIONS)}",
        )
    resolved, stored, size, sha = resolve_model_path(
        source_path,
        project_dir=project_dir,
        max_bytes=max_bytes,
        suffixes=(".step", ".stp"),
    )
    shape, declared_name, system_scale = _load_shape(resolved)
    record = _source_record(
        resolved, stored, size, sha, declared_name, system_scale, backend_version
    )
    model_id = model_id or record["model_id"]
    revision_id = revision_id or record["revision_id"]
    factor, symbol = length_factor_by_name(declared_name)
    unit = "m" if factor is not None else "unknown"
    losses: list[str] = list(record.get("losses") or [])

    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.Bnd import Bnd_Box
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    counts = {
        "solids": _count(shape, "solids", TopExp_Explorer, TopAbs_SOLID),
        "faces": _count(shape, "faces", TopExp_Explorer, TopAbs_FACE),
        "edges": _count(shape, "edges", TopExp_Explorer, TopAbs_EDGE),
    }

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, True)
    gap = float(box.GetGap())
    raw_min = [box.GetXMin(), box.GetYMin(), box.GetZMin()]
    raw_max = [box.GetXMax(), box.GetYMax(), box.GetZMax()]
    if factor is not None:
        bbox_min = [v * factor for v in raw_min]
        bbox_max = [v * factor for v in raw_max]
    else:
        bbox_min, bbox_max = raw_min, raw_max
        losses.append("brep_bbox_in_file_units: 无可换算声明单位，包络为文件原始数值")
    losses.append(
        f"brep_bbox_gap: Bnd_Box 含 gap={gap}（文件单位），包络非严格紧界"
    )

    volume_raw = None
    area_raw = None
    try:
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        volume_raw = float(props.Mass())
    except Exception as exc:
        losses.append(f"brep_volume_failed: {exc}")
    try:
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(shape, props)
        area_raw = float(props.Mass())
    except Exception as exc:
        losses.append(f"brep_surface_failed: {exc}")
    volume_m3 = volume_raw * factor ** 3 if (volume_raw is not None and factor) else None
    area_m2 = area_raw * factor ** 2 if (area_raw is not None and factor) else None

    # 三角化（网格）
    deflection_file = (mesh_deflection_m / factor) if factor else 0.01
    if factor is None:
        losses.append("mesh_deflection_in_file_units: 无单位换算，三角化偏差以文件单位 0.01 计")
    BRepMesh_IncrementalMesh(shape, float(deflection_file), False, 0.1, True)
    verts: list[float] = []
    faces_idx: list[int] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is not None:
            transform = location.Transformation()
            base = len(verts) // 3
            reversed_face = face.Orientation() == TopAbs_REVERSED
            for i in range(1, triangulation.NbNodes() + 1):
                point = triangulation.Node(i).Transformed(transform)
                scale = factor if factor is not None else 1.0
                verts.extend([point.X() * scale, point.Y() * scale, point.Z() * scale])
            for i in range(1, triangulation.NbTriangles() + 1):
                triangle = triangulation.Triangle(i)
                try:
                    n1, n2, n3 = triangle.Get()
                except Exception:
                    continue
                if reversed_face:
                    n2, n3 = n3, n2
                faces_idx.extend([base + n1 - 1, base + n2 - 1, base + n3 - 1])
        explorer.Next()

    mesh_stats: dict = {"watertight": None, "volume": None, "surface_area": None}
    if verts and faces_idx:
        try:
            import trimesh

            mesh = trimesh.Trimesh(
                vertices=[[verts[i], verts[i + 1], verts[i + 2]] for i in range(0, len(verts) - 2, 3)],
                faces=[[faces_idx[i], faces_idx[i + 1], faces_idx[i + 2]] for i in range(0, len(faces_idx) - 2, 3)],
                process=False,
            )
            mesh_stats = {
                "watertight": bool(mesh.is_watertight),
                "volume": float(mesh.volume),
                "surface_area": float(mesh.area),
            }
        except Exception as exc:
            losses.append(f"step_mesh_stats_failed: {exc}")
    else:
        losses.append("step_triangulation_empty: 无三角面产出")

    if verts:
        xs, ys, zs = verts[0::3], verts[1::3], verts[2::3]
        mesh_bounds_min = [min(xs), min(ys), min(zs)]
        mesh_bounds_max = [max(xs), max(ys), max(zs)]
    else:
        mesh_bounds_min = mesh_bounds_max = None

    svg_text, svg_info = _hlr_svg(shape, factor, svg_projection, deflection_file)
    svg_sha = sha256_bytes(svg_text.encode("utf-8"))
    view_dir, x_dir = _PROJECTIONS[svg_projection]
    view_record = {
        "view_id": stable_hash_id("view-step", f"{model_id}|{revision_id}|{svg_projection}"),
        "model_id": model_id,
        "revision_id": revision_id,
        "camera": {
            "projection": svg_projection,
            "backend": "OCCT HLRBRep (CPU)",
            "has_gpu": False,
            "view_direction": list(view_dir),
            "x_direction": list(x_dir),
            "edge_count": svg_info["edge_count"],
        },
        "clipping": {"kind": "hlr_projection", "projection": svg_projection, "has_gpu": False},
        "style": "svg_line",
        "objects": [],
        "output_sha256": svg_sha,
        "status": "rendered",
    }
    errors = validate_document(view_record, "model_view")
    if errors:
        raise ModelError(
            "schema_invalid", "STEP 视图记录未通过 model-view schema", {"errors": errors}
        )

    brep_asset = {
        "asset_id": stable_hash_id("geo-step-brep", f"{model_id}|{revision_id}|b_rep"),
        "source_kind": "model",
        "model_id": model_id,
        "revision_id": revision_id,
        "precision": "b_rep",
        "simplification": "OCCT BRepGProp 体积/面积积分与 Bnd_Box 包络（原始 B-Rep，未三角化）",
        "unit": unit,
        "render_params": {
            "reader": "STEPControl_Reader",
            "declared_length_unit": declared_name,
            "bbox_gap_file_units": gap,
        },
        "objects": [],
        "losses": ["brep_bbox_gap: 包络为 Bnd_Box 近似界（含 gap），非严格紧包络"],
    }
    mesh_asset = {
        "asset_id": stable_hash_id("geo-step-mesh", f"{model_id}|{revision_id}|mesh|{mesh_deflection_m}"),
        "source_kind": "model",
        "model_id": model_id,
        "revision_id": revision_id,
        "precision": "mesh",
        "simplification": f"BRepMesh_IncrementalMesh 三角化（deflection={mesh_deflection_m}m 或文件单位等值）",
        "unit": unit,
        "render_params": {"deflection_m": mesh_deflection_m, "declared_length_unit": declared_name},
        "objects": [],
        "losses": ["triangulation_loss: 网格为 B-Rep 三角化近似"],
    }
    for asset in (brep_asset, mesh_asset):
        errors = validate_document(asset, "geometry_asset")
        if errors:
            raise ModelError(
                "schema_invalid", "STEP 几何资产未通过 geometry-asset schema", {"errors": errors}
            )

    report = {
        "scope": "step_model",
        "status": "passed",
        "model_id": model_id,
        "revision_id": revision_id,
        "source": record,
        "unit": unit,
        "declared_length_unit": declared_name,
        "counts": counts,
        "brep": {
            "bbox_min": bbox_min,
            "bbox_max": bbox_max,
            "dimensions": [bbox_max[i] - bbox_min[i] for i in range(3)],
            "bbox_gap_file_units": gap,
            "volume_m3": volume_m3,
            "surface_area_m2": area_m2,
            "volume_raw_file_units3": volume_raw,
            "surface_area_raw_file_units2": area_raw,
        },
        "mesh": {
            "vertex_count": len(verts) // 3,
            "face_count": len(faces_idx) // 3,
            "bounds_min": mesh_bounds_min,
            "bounds_max": mesh_bounds_max,
            "dimensions": (
                [mesh_bounds_max[i] - mesh_bounds_min[i] for i in range(3)]
                if mesh_bounds_min is not None else None
            ),
            "volume": mesh_stats["volume"],
            "surface_area": mesh_stats["surface_area"],
            "watertight": mesh_stats["watertight"],
        },
        "assets": [brep_asset, mesh_asset],
        "view": view_record,
        "svg": svg_text,
        "svg_sha256": svg_sha,
        "svg_info": svg_info,
        "losses": losses,
        "not_implemented": list(NOT_IMPLEMENTED),
    }
    return sanitize(report)
