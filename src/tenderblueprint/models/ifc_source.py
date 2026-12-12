"""IFC 源登记（Phase 13）：sha256、schema、单位、项目名、地理参照有无、losses。

输出与 schemas/model-source.schema.json 兼容（validate_document 校验）。
单位只认文件自身声明：无 UnitsInContext 或无 LENGTHUNIT 时登记 unknown 并记 loss，
绝不默认按米处理（ifcopenshell.util.unit.calculate_unit_scale 在无单位时返回 1，
本模块不直接信任该返回值，先查声明存在性）。
"""

from __future__ import annotations

from pathlib import Path

from ..schema import validate_document
from ..workflow.state import ProjectLock, load_state
from ._common import (
    DEFAULT_MAX_MODEL_BYTES,
    ModelError,
    ensure_source_registered,
    ifc_global_id,
    model_id_for_sha,
    require_bim,
    resolve_model_path,
    revision_id_for,
    unit_symbol_and_factor,
)

__all__ = [
    "NOT_IMPLEMENTED",
    "register_ifc_source",
    "register_ifc_source_in_project",
]

# 明确未实现项（不静默假装支持）。
NOT_IMPLEMENTED = [
    "ifc_zip_package",  # .ifczip 压缩包未实现
    "ifc_brep_editing",  # IFC 精确 B-Rep 不编辑；几何仅三角化网格
    "georeferencing_reprojection",  # 只登记有无地理参照，不做坐标转换/重投影
    "ifc4x3_infrastructure_verified",  # IFC4X3 桥隧等未经验证
    "doctor_optional_modules_registration",  # bim/cad 未登记进 cli.OPTIONAL_MODULES（本批文件范围限制）
]


def _open_model(path: Path):
    require_bim()
    import ifcopenshell

    try:
        return ifcopenshell.open(str(path))
    except Exception as exc:
        raise ModelError(
            "unparseable", f"IFC 文件无法解析: {path.name}", {"error": str(exc)}
        ) from exc


def length_unit_info(model) -> dict:
    """读取项目声明的长度单位（仅认 UnitsInContext 中的 LENGTHUNIT）。"""
    info = {
        "declared": False,
        "name": None,
        "symbol": None,
        "scale_to_m": None,
        "losses": [],
    }
    projects = model.by_type("IfcProject")
    if not projects:
        info["losses"].append("missing_ifc_project")
        return info
    context = getattr(projects[0], "UnitsInContext", None)
    if context is None:
        info["losses"].append("missing_length_unit: 无 UnitsInContext 声明，不按米猜测")
        return info
    for unit in getattr(context, "Units", None) or ():
        if getattr(unit, "UnitType", None) != "LENGTHUNIT":
            continue
        symbol, factor = unit_symbol_and_factor(unit, 1)
        info["declared"] = True
        info["name"] = getattr(unit, "Name", None)
        info["symbol"] = symbol
        info["scale_to_m"] = factor
        if factor is None:
            info["losses"].append(
                "unknown_length_unit_form: 长度单位形式不支持换算（派生/上下文单位），米制换算未执行"
            )
        return info
    info["losses"].append("missing_length_unit: UnitsInContext 中无 LENGTHUNIT")
    return info


def _georef_info(model) -> dict:
    crs_names = [
        c.Name for c in model.by_type("IfcProjectedCRS") if getattr(c, "Name", None)
    ]
    has_map = bool(model.by_type("IfcMapConversion"))
    has_latlon = any(
        getattr(site, "RefLatitude", None) is not None
        or getattr(site, "RefLongitude", None) is not None
        for site in model.by_type("IfcSite")
    )
    has_georef = bool(crs_names or has_map or has_latlon)
    if crs_names:
        coordinate_system = "ifc-projected-crs:" + ",".join(sorted(crs_names))
    elif has_map:
        coordinate_system = "ifc-map-conversion"
    elif has_latlon:
        coordinate_system = "ifc-site-latlon"
    else:
        coordinate_system = "ifc-model-local"
    return {
        "has_georeferencing": has_georef,
        "coordinate_system": coordinate_system,
        "projected_crs_names": crs_names,
        "has_map_conversion": has_map,
    }


def _source_record(model, resolved: Path, stored: str, size: int, sha: str, backend_version: str) -> dict:
    projects = model.by_type("IfcProject")
    if not projects:
        raise ModelError(
            "missing_ifc_project", "IFC 文件缺少 IfcProject，无法登记模型源"
        )
    project = projects[0]
    unit_info = length_unit_info(model)
    georef = _georef_info(model)
    losses = list(unit_info["losses"])
    if not georef["has_georeferencing"]:
        losses.append(
            "no_georeferencing: 未声明 CRS/MapConversion/站点经纬度，坐标为模型local坐标"
        )
    declared = bool(unit_info["declared"] and unit_info["scale_to_m"] is not None)
    record = {
        "model_id": model_id_for_sha(sha),
        "name": project.Name or resolved.stem,
        "format": "ifc",
        "source_path": stored,
        "sha256": sha,
        "units": unit_info["symbol"] if declared else "unknown",
        "coordinate_system": georef["coordinate_system"],
        "parse_capability": "verified" if declared else "partial",
        "losses": losses,
        "status": "parsed" if declared else "partial",
        # 以下为 additionalProperties 扩展（schema 允许），记录可复现的登记事实：
        "size_bytes": size,
        "ifc_schema": str(getattr(model, "schema", "") or ""),
        "project_name": project.Name or "",
        "project_global_id": ifc_global_id(project),
        "length_unit": unit_info["symbol"],
        "length_unit_declared_name": unit_info["name"],
        "length_scale_to_m": unit_info["scale_to_m"],
        "has_georeferencing": georef["has_georeferencing"],
        "projected_crs_names": georef["projected_crs_names"],
        "has_map_conversion": georef["has_map_conversion"],
        "bim_backend": {"name": "ifcopenshell", "version": backend_version},
    }
    errors = validate_document(record, "model_source")
    if errors:
        raise ModelError(
            "schema_invalid", "IFC 源登记未通过 model-source schema", {"errors": errors}
        )
    return record


def _load_source(source_path, project_dir=None, max_bytes=DEFAULT_MAX_MODEL_BYTES):
    """打开 IFC 并返回 (model, source_record)。包内其它模块复用，避免重复登记逻辑。"""
    from ._common import bim_backend_available

    resolved, stored, size, sha = resolve_model_path(
        source_path, project_dir=project_dir, max_bytes=max_bytes, suffixes=(".ifc",)
    )
    model = _open_model(resolved)
    _, version = bim_backend_available()
    record = _source_record(model, resolved, stored, size, sha, version)
    record["revision_id"] = revision_id_for(record["model_id"], sha)
    return model, record


def register_ifc_source(
    source_path,
    project_dir: Path | None = None,
    discipline: str = "",
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """登记一个 IFC 文件，返回 model-source 兼容记录（含 revision_id 扩展字段）。

    project_dir 给定时源文件必须位于项目内（路径安全检查）；不给定时只存文件名。
    本函数不写文件；写项目登记见 register_ifc_source_in_project。
    """
    _, record = _load_source(source_path, project_dir=project_dir, max_bytes=max_bytes)
    if discipline:
        record["discipline"] = discipline
    return record


def register_ifc_source_in_project(
    project_dir: Path,
    relative_path: str,
    discipline: str = "",
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """项目版登记：持项目锁校验状态，把 source+revision upsert 进 data/ 登记文件。"""
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="ifc-source-register"):
        load_state(root)
        _, record = _load_source(
            relative_path, project_dir=root, max_bytes=max_bytes
        )
        if discipline:
            record["discipline"] = discipline
        ensure_source_registered(root, record)
        return record
