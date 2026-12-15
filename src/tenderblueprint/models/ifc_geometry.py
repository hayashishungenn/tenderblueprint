"""IFC 三角网格几何（Phase 13）：世界坐标、单位换算、trimesh 统计。

精确/网格严格区分：本模块产物 geometry-asset.precision 固定为 "mesh"。
经 ifcopenshell.geom.iterator（use-world-coords）三角化：B-Rep 表面被离散为
三角面，存在三角化误差，不得冒充精确 B-Rep，也不得用于精确计量验收。

单位口径（实测 0.9.0.post1）：项目声明长度单位时，geom.iterator 输出已是 SI 米
（6000mm 板输出 x=6.0，iterator.unit_magnitude()=0.001 为已应用倍率）；
本模块不二次乘倍率。项目未声明长度单位时输出为文件原始数值，
登记 unit="unknown"、不给出米制字段语义之外的换算（bounds 数值即原始数值）。

IfcOpeningElement 是虚设体（洞口）不是实体：其几何已在宿主上布尔切除，
从网格统计中排除并登记 excluded 列表，不重复计数。
"""

from __future__ import annotations

from pathlib import Path

from ..schema import validate_document
from ..workflow.state import ProjectLock, atomic_write_json, load_state, utc_now
from ._common import (
    DEFAULT_MAX_MODEL_BYTES,
    ModelError,
    ensure_source_registered,
    ifc_global_id,
    require_bim,
    sanitize,
    stable_hash_id,
    upsert_registry,
)
from .ifc_source import _load_source, length_unit_info

__all__ = [
    "NOT_IMPLEMENTED",
    "extract_ifc_geometry",
    "extract_ifc_geometry_in_project",
]

NOT_IMPLEMENTED = [
    "ifc_brep_metric_validation",  # 网格体积/面积不替代 B-Rep 精确计量
    "mesh_deflection_error_bound_reporting",  # 未逐面报告三角化误差界
    "point_cloud_registration",
]

_DEFAULT_SETTINGS = {"use-world-coords": True, "weld-vertices": True}


def _manual_area(verts, faces) -> float:
    total = 0.0
    for i in range(0, len(faces) - 2, 3):
        a, b, c = faces[i], faces[i + 1], faces[i + 2]
        if max(a, b, c) * 3 + 2 >= len(verts):
            continue
        ax, ay, az = verts[a * 3:(a * 3) + 3]
        bx, by, bz = verts[b * 3:(b * 3) + 3]
        cx, cy, cz = verts[c * 3:(c * 3) + 3]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        total += 0.5 * (nx * nx + ny * ny + nz * nz) ** 0.5
    return total


def _manual_volume(verts, faces) -> float:
    total = 0.0
    for i in range(0, len(faces) - 2, 3):
        a, b, c = faces[i], faces[i + 1], faces[i + 2]
        if max(a, b, c) * 3 + 2 >= len(verts):
            continue
        ax, ay, az = verts[a * 3:(a * 3) + 3]
        bx, by, bz = verts[b * 3:(b * 3) + 3]
        cx, cy, cz = verts[c * 3:(c * 3) + 3]
        total += (
            ax * (by * cz - bz * cy)
            - ay * (bx * cz - bz * cx)
            + az * (bx * cy - by * cx)
        ) / 6.0
    return abs(total)


def _mesh_stats(verts, faces) -> dict:
    """trimesh 可用时用其体积/面积/封闭性；否则纯 Python 回退。"""
    losses = []
    try:
        import trimesh
    except Exception:
        return {
            "surface_area": _manual_area(verts, faces),
            "volume": _manual_volume(verts, faces),
            "watertight": None,
            "losses": ["trimesh_missing: 体积/面积由纯 Python 三角面求和回退"],
        }
    try:
        mesh = trimesh.Trimesh(
            vertices=[[verts[i], verts[i + 1], verts[i + 2]] for i in range(0, len(verts) - 2, 3)],
            faces=[[faces[i], faces[i + 1], faces[i + 2]] for i in range(0, len(faces) - 2, 3)],
            process=False,
        )
        watertight = bool(mesh.is_watertight)
        if not watertight:
            losses.append("mesh_not_watertight: 体积为三角面有向求和估计，仅供相对比较")
        return {
            "surface_area": float(mesh.area),
            "volume": float(mesh.volume),
            "watertight": watertight,
            "losses": losses,
        }
    except Exception as exc:
        return {
            "surface_area": _manual_area(verts, faces),
            "volume": _manual_volume(verts, faces),
            "watertight": None,
            "losses": [f"trimesh_failed_fallback_manual: {exc}"],
        }


def extract_ifc_geometry(
    source,
    model_id: str | None = None,
    revision_id: str | None = None,
    project_dir: Path | None = None,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
    elements: list[dict] | None = None,
    settings_override: dict | None = None,
) -> dict:
    """对 IFC 模型做世界坐标三角化并统计，返回报告（含 mesh geometry-asset）。

    elements 可选传入 model-element 记录列表，用于把 element_id 链接进网格条目。
    """
    require_bim()
    import ifcopenshell.geom

    if isinstance(source, (str, Path)):
        model, record = _load_source(source, project_dir=project_dir, max_bytes=max_bytes)
        model_id = model_id or record["model_id"]
        revision_id = revision_id or record["revision_id"]
        source_record = record
    else:
        if not hasattr(source, "by_type"):
            raise ModelError("invalid_source", "source 必须是 IFC 路径或 ifcopenshell file 对象")
        if not model_id or not revision_id:
            raise ModelError(
                "model_id_required",
                "传入已打开的 IFC 对象时必须显式给出 model_id 与 revision_id",
            )
        model = source
        source_record = {"length_scale_to_m": length_unit_info(model)["scale_to_m"]}
    unit_info = length_unit_info(model)
    declared = bool(unit_info["declared"] and unit_info["scale_to_m"] is not None)
    report_unit = "m" if declared else "unknown"

    settings_record = dict(_DEFAULT_SETTINGS)
    if settings_override:
        settings_record.update(settings_override)
    settings = ifcopenshell.geom.settings()
    for key, value in settings_record.items():
        try:
            settings.set(key, value)
        except Exception as exc:
            raise ModelError(
                "invalid_geom_setting", f"不支持的 geom 设置 {key}={value!r}: {exc}"
            ) from exc

    element_id_by_gid = {}
    if elements:
        for el in elements:
            gid = el.get("ifc_global_id")
            if gid:
                element_id_by_gid.setdefault(gid, el.get("element_id"))

    # Some native iterator builds crash on an IfcProject without a length unit.
    # Use a unit-scale identity only inside a disposable mesh input; the source
    # and the public report still have no physical unit.
    mesh_model = model
    if not unit_info["declared"] and model.by_type("IfcProject"):
        mesh_model = ifcopenshell.file.from_string(model.to_string())
        project = mesh_model.by_type("IfcProject")[0]
        length = mesh_model.create_entity(
            "IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE",
        )
        if project.UnitsInContext is None:
            project.UnitsInContext = mesh_model.create_entity(
                "IfcUnitAssignment", Units=[length],
            )
        else:
            project.UnitsInContext.Units = [*project.UnitsInContext.Units, length]

    iterator = ifcopenshell.geom.iterator(settings, mesh_model)
    try:
        iterator_unit_name = iterator.unit_name()
    except Exception:
        iterator_unit_name = None
    try:
        iterator_unit_magnitude = iterator.unit_magnitude()
    except Exception:
        iterator_unit_magnitude = None

    if mesh_model is not model:
        iterator_unit_name = None
        iterator_unit_magnitude = None

    entries = []
    failures = []
    excluded_openings = []
    losses: list[str] = []
    if not declared:
        losses.append(
            "unit_unknown: 项目未声明可换算长度单位，bounds/面积/体积为文件原始数值，不作米制解读"
        )
    for shape in iterator:
        verts = list(shape.geometry.verts or ())
        faces = list(shape.geometry.faces or ())
        try:
            entity = model.by_id(shape.id)
        except Exception:
            failures.append({"native_id": str(shape.id), "reason": "entity_not_found"})
            continue
        gid = ifc_global_id(entity)
        if entity.is_a("IfcOpeningElement"):
            excluded_openings.append(gid or f"#{entity.id()}")
            continue
        if not verts or not faces:
            failures.append({
                "ifc_global_id": gid,
                "native_id": str(entity.id()),
                "element_type": entity.is_a(),
                "reason": "empty_triangulation",
            })
            continue
        xs, ys, zs = verts[0::3], verts[1::3], verts[2::3]
        bounds_min = [min(xs), min(ys), min(zs)]
        bounds_max = [max(xs), max(ys), max(zs)]
        dimensions = [bounds_max[i] - bounds_min[i] for i in range(3)]
        stats = _mesh_stats(verts, faces)
        entry_losses = list(stats["losses"])
        entry = {
            "ifc_global_id": gid,
            "native_id": str(entity.id()),
            "element_type": entity.is_a(),
            "name": getattr(entity, "Name", None) or "",
            "vertex_count": len(xs),
            "face_count": len(faces) // 3,
            "bounds_min": bounds_min,
            "bounds_max": bounds_max,
            "dimensions": dimensions,
            "surface_area": stats["surface_area"],
            "volume": stats["volume"],
            "watertight": stats["watertight"],
            "losses": entry_losses,
        }
        if gid in element_id_by_gid:
            entry["element_id"] = element_id_by_gid[gid]
        entries.append(entry)

    # 完整性：有几何表示的非洞口产品若未被迭代器返回，登记 failure 而非静默遗漏。
    processed_ids = {e["native_id"] for e in entries}
    failure_ids = {f.get("native_id") for f in failures}
    excluded_ids = set(excluded_openings)
    for product in model.by_type("IfcProduct"):
        if getattr(product, "Representation", None) is None:
            continue
        if product.is_a("IfcOpeningElement"):
            continue
        pid = str(product.id())
        gid = ifc_global_id(product)
        if pid not in processed_ids and pid not in failure_ids and gid not in excluded_ids:
            failures.append({
                "ifc_global_id": gid,
                "native_id": pid,
                "element_type": product.is_a(),
                "reason": "not_returned_by_iterator",
            })
    try:
        had_error = bool(iterator.had_error_processing_elements())
    except Exception:
        had_error = False
    if had_error:
        losses.append("iterator_had_processing_errors: 部分构件几何处理失败，见 failures")

    settings_echo = dict(settings_record)
    settings_echo["iterator_unit_name"] = iterator_unit_name
    settings_echo["iterator_unit_magnitude"] = iterator_unit_magnitude
    asset = {
        "asset_id": stable_hash_id(
            "geo", f"{model_id}|{revision_id}|mesh|{sorted(settings_record.items())}"
        ),
        "source_kind": "model",
        "model_id": model_id,
        "revision_id": revision_id,
        "precision": "mesh",
        "simplification": (
            "ifcopenshell.geom.iterator 三角化（use-world-coords, weld-vertices）；"
            "B-Rep 表面离散为三角面，非精确几何"
        ),
        "unit": report_unit,
        "render_params": settings_echo,
        "objects": [e["ifc_global_id"] for e in entries if e.get("ifc_global_id")],
        "losses": [
            "triangulation_loss: 网格为 B-Rep 三角化近似，曲面/布尔面存在离散误差",
            *losses,
        ],
    }
    errors = validate_document(asset, "geometry_asset")
    if errors:
        raise ModelError(
            "schema_invalid", "网格资产未通过 geometry-asset schema", {"errors": errors}
        )
    entries.sort(key=lambda e: (e["element_type"], e["name"], e["native_id"]))
    report = {
        "scope": "ifc_geometry",
        "status": "failed" if failures else "passed",
        "model_id": model_id,
        "revision_id": revision_id,
        "generated_at": utc_now(),
        "unit": report_unit,
        "unit_declared": unit_info["symbol"] if declared else None,
        "length_scale_to_m": unit_info["scale_to_m"],
        "iterator_unit_name": iterator_unit_name,
        "iterator_unit_magnitude": iterator_unit_magnitude,
        "asset": asset,
        "elements": entries,
        "failures": failures,
        "excluded_opening_global_ids": excluded_openings,
        "counts": {
            "meshed": len(entries),
            "failed": len(failures),
            "excluded_openings": len(excluded_openings),
            "vertices_total": sum(e["vertex_count"] for e in entries),
            "faces_total": sum(e["face_count"] for e in entries),
        },
        "losses": losses,
        "not_implemented": list(NOT_IMPLEMENTED),
    }
    return sanitize(report)


def extract_ifc_geometry_in_project(
    project_dir: Path,
    relative_path: str,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """项目版网格统计：同时链接构件登记并 upsert geometry_assets 登记。

    报告写 analysis/model/geometry.json。
    """
    from .ifc_elements import extract_ifc_elements

    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="ifc-geometry"):
        load_state(root)
        model, record = _load_source(relative_path, project_dir=root, max_bytes=max_bytes)
        ensure_source_registered(root, record)
        elements_report = extract_ifc_elements(
            model, model_id=record["model_id"], revision_id=record["revision_id"]
        )
        upsert_registry(root, "model_elements.json", elements_report["elements"], "element_id")
        report = extract_ifc_geometry(
            model,
            model_id=record["model_id"],
            revision_id=record["revision_id"],
            elements=elements_report["elements"],
        )
        upsert_registry(root, "geometry_assets.json", [report["asset"]], "asset_id")
        atomic_write_json(root / "analysis" / "model" / "geometry.json", report)
        return report
