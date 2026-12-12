"""二维三维一致性检查（Phase 13）。

检查项：
- GlobalId/元素集合（重复、缺失、二维独有、分范围集合一致性）；
- 单位声明与坐标系声明（缺失按调用方 require_* 规则 fail-closed）；
- 空间层级（回溯到 IfcProject、层级次序 Project<Site<Building<Storey<Space）；
- mesh 包络（世界坐标 bounds）与二维轮廓（shapely 多边形）边界对比；
- Qto 面积/体积与二维面积、mesh 体积对比——仅当调用方显式提供阈值
  （area_relative_tolerance / volume_relative_tolerance）与可比数量名时执行，
  本模块不内置任何规范数值阈值；未提供阈值记 checks_skipped + info，不得据此宣称一致。

阈值键（thresholds dict，全部由调用方传入）：
- envelope_tolerance_m: float，mesh 包络与二维轮廓各边最大允许差（米）
- area_relative_tolerance: float，Qto 面积与二维多边形面积相对差上限
- volume_relative_tolerance: float，Qto 体积与 mesh 体积相对差上限
- area_quantity_names / volume_quantity_names: list[str]，数量名（"." 后段）白名单；
  或在二维特征上声明 area_quantity/volume_quantity 指定可比数量全名
- require_unit: bool（默认 True），require_coordinate_system: bool（默认 True）
- require_georeferencing: bool（默认 False，模型 local 坐标合法但需显式声明）
- require_same_elements: bool（默认 True）；scope_global_ids 限定集合一致性范围

输出报告结构与 engineering.geometry.LayoutCheckResult 口径一致
（issues + checks_executed/skipped）。项目版写 analysis/model-consistency.json。
"""

from __future__ import annotations

from pathlib import Path

from ..workflow.state import ProjectLock, atomic_write_json, load_state, utc_now
from ._common import (
    ModelError,
    finite_float,
    length_factor_by_name,
    sanitize,
)
from .ifc_elements import SPATIAL_RANK

__all__ = [
    "NOT_IMPLEMENTED",
    "check_consistency",
    "check_consistency_in_project",
]

NOT_IMPLEMENTED = [
    "collision_and_clearance_phase14",  # 碰撞/净高属 Phase 14，未在此实现
    "mesh_volume_vs_qto_without_threshold",  # 无调用方阈值时体积对比不执行
    "georeferenced_alignment_transformation",  # 不做坐标系配准变换
    "two_dimensional_dwg_direct_reading",  # 二维轮廓由调用方以 layout-feature 兼容结构传入
]

_SPATIAL_TYPES = set(SPATIAL_RANK)


def _issue(code, severity, message, object_ids, value=None, threshold=None, unit=None):
    return {
        "code": code,
        "severity": severity,
        "message": message,
        "object_ids": list(object_ids),
        "value": None if value is None else sanitize(value),
        "threshold": threshold,
        "unit": unit,
    }


def _is_unknown(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("", "unknown", "none", "null")
    return False


def _unwrap_elements(elements) -> list[dict]:
    if isinstance(elements, dict):
        inner = elements.get("elements")
        if isinstance(inner, list):
            return [e for e in inner if isinstance(e, dict)]
    if isinstance(elements, (list, tuple)):
        return [e for e in elements if isinstance(e, dict)]
    raise ModelError("invalid_elements", "elements 必须是构件列表或含 elements 的报告 dict")


def _unwrap_mesh(mesh_summary) -> tuple[dict[str, dict], str | None]:
    """返回 gid → mesh 条目 与 mesh 单位（m / mm / unknown...）。"""
    if mesh_summary is None:
        return {}, None
    unit = None
    entries = []
    if isinstance(mesh_summary, dict):
        unit = mesh_summary.get("unit")
        entries = mesh_summary.get("elements") or []
    elif isinstance(mesh_summary, (list, tuple)):
        entries = list(mesh_summary)
    by_gid = {}
    for entry in entries:
        if isinstance(entry, dict) and entry.get("ifc_global_id"):
            by_gid[entry["ifc_global_id"]] = entry
    return by_gid, unit


def _coords_from_feature(item):
    """从 layout-feature 兼容结构（或裸坐标）提取首环坐标与声明单位。"""
    if isinstance(item, (list, tuple)):
        return item, None, None
    if not isinstance(item, dict):
        return None, None, None
    unit = item.get("unit") or item.get("units")
    feature_id = item.get("feature_id") or item.get("id")
    declared_quantity = item.get("area_quantity")
    declared_volume = item.get("volume_quantity")
    geom = item.get("geometry")
    coords = None
    if isinstance(geom, dict):
        coords = geom.get("coordinates")
    if coords is None:
        coords = item.get("coordinates") or item.get("polygon")
    extra = {
        "unit": unit,
        "feature_id": feature_id,
        "area_quantity": declared_quantity,
        "volume_quantity": declared_volume,
    }
    return coords, unit, extra


def _normalise_2d(two_dimensional, issues):
    """返回 key → {ring_m, feature_id, area_quantity, volume_quantity}。

    key 优先 GlobalId，其次 feature_id。单位未知/缺失登记 error 并跳过该特征的
    数值检查（fail-closed，不按米猜测）。坐标按声明单位换算到米。
    """
    result: dict[str, dict] = {}
    if two_dimensional is None:
        return result
    items = []
    if isinstance(two_dimensional, dict):
        # {gid: item_or_coords}
        for key, value in two_dimensional.items():
            if isinstance(value, dict) and ("geometry" in value or "coordinates" in value or "unit" in value):
                item = dict(value)
                item.setdefault("ifc_global_id", key)
            else:
                item = {"ifc_global_id": key, "coordinates": value}
            items.append(item)
    elif isinstance(two_dimensional, (list, tuple)):
        items = list(two_dimensional)
    else:
        raise ModelError("invalid_2d_input", "two_dimensional 必须是列表或 dict")

    for item in items:
        if not isinstance(item, (dict, list, tuple)):
            continue
        coords, unit, extra = _coords_from_feature(item)
        gid = None
        feature_id = None
        if isinstance(item, dict):
            gid = item.get("ifc_global_id") or item.get("global_id")
            feature_id = item.get("feature_id") or item.get("id")
        key = gid or feature_id
        if not key:
            issues.append(_issue(
                "two_dimensional_without_id", "error",
                "二维特征缺少 ifc_global_id/feature_id，无法与三维构件对账",
                [], unit=unit,
            ))
            continue
        if coords is None:
            issues.append(_issue(
                "two_dimensional_without_geometry", "error",
                f"二维特征 {key} 缺少几何坐标", [key],
            ))
            continue
        # Polygon 坐标为 [ring]，LineString/裸点列为 [[x,y],...]；只取首环作轮廓。
        ring = coords
        if (
            isinstance(coords, (list, tuple)) and coords
            and isinstance(coords[0], (list, tuple)) and coords[0]
            and isinstance(coords[0][0], (list, tuple))
        ):
            ring = coords[0]
        factor, _symbol = (None, None)
        if unit is None:
            issues.append(_issue(
                "two_dimensional_unit_missing", "error",
                f"二维特征 {key} 未声明单位，不按米猜测，数值检查跳过",
                [key],
            ))
            continue
        factor, _ = length_factor_by_name(unit)
        if factor == 1.0 and str(unit).strip().lower() in ("m", "metre", "meter"):
            factor = 1.0
        elif factor is None:
            issues.append(_issue(
                "two_dimensional_unit_unknown", "error",
                f"二维特征 {key} 单位 {unit!r} 无法换算到米，数值检查跳过",
                [key], unit=str(unit),
            ))
            continue
        ring_m = []
        bad = False
        for point in ring:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                bad = True
                break
            x = finite_float(point[0]); y = finite_float(point[1])
            if x is None or y is None:
                bad = True
                break
            ring_m.append((x * factor, y * factor))
        if bad or len(ring_m) < 3:
            issues.append(_issue(
                "two_dimensional_geometry_invalid", "error",
                f"二维特征 {key} 坐标无效或不足 3 个点", [key],
            ))
            continue
        result[key] = {
            "ring_m": ring_m,
            "feature_id": feature_id or key,
            "area_quantity": (extra or {}).get("area_quantity"),
            "volume_quantity": (extra or {}).get("volume_quantity"),
            "unit": unit,
        }
    return result


def _shapely_polygon(ring_m, key, issues):
    try:
        from shapely.geometry import Polygon
    except ImportError as exc:
        raise ModelError(
            "missing_dependency",
            "二维轮廓检查需要 shapely，请安装 extra: geometry（uv sync --extra geometry）",
        ) from exc
    try:
        poly = Polygon(ring_m)
    except Exception:
        issues.append(_issue(
            "invalid_2d_polygon", "error", f"二维特征 {key} 多边形构造失败", [key]
        ))
        return None
    if not poly.is_valid or poly.area <= 0:
        issues.append(_issue(
            "invalid_2d_polygon", "error",
            f"二维特征 {key} 多边形无效（自交/退化）", [key], value=float(poly.area), unit="m2",
        ))
        return None
    return poly


def _quantity_candidates(element, feature_info, thresholds, kind: str) -> list[tuple[str, dict]]:
    quantities = element.get("quantities") or {}
    if not isinstance(quantities, dict):
        return []
    declared = feature_info.get(f"{kind}_quantity") if feature_info else None
    if declared:
        entry = quantities.get(declared)
        return [(declared, entry)] if isinstance(entry, dict) else []
    names = thresholds.get(f"{kind}_quantity_names")
    if not names:
        return []
    wanted = set(names)
    out = []
    for key, entry in quantities.items():
        if key.rsplit(".", 1)[-1] in wanted and isinstance(entry, dict):
            out.append((key, entry))
    return out


def check_consistency(
    elements,
    *,
    two_dimensional=None,
    mesh_summary=None,
    thresholds: dict | None = None,
    model_source: dict | None = None,
) -> dict:
    """执行二维三维一致性检查并返回报告（不写文件；项目版见 check_consistency_in_project）。"""
    thresholds = dict(thresholds or {})
    # elements 为抽取报告 dict 时，默认继承其 source 声明（单位/坐标系）；显式 model_source 优先。
    if (
        model_source is None
        and isinstance(elements, dict)
        and isinstance(elements.get("source"), dict)
    ):
        model_source = {"model_id": elements.get("model_id"), **elements["source"]}
    issues: list[dict] = []
    executed: list[str] = []
    skipped: list[str] = []

    element_list = _unwrap_elements(elements)
    source = model_source or {}
    first_unit = None
    for el in element_list:
        if el.get("unit"):
            first_unit = el["unit"]
            break
    declared_unit = source.get("units") or source.get("length_unit") or first_unit
    coordinate_system = source.get("coordinate_system")
    model_id = source.get("model_id")
    if not model_id and element_list:
        model_id = element_list[0].get("model_id")

    require_unit = thresholds.get("require_unit", True)
    require_cs = thresholds.get("require_coordinate_system", True)
    require_georef = thresholds.get("require_georeferencing", False)
    if require_unit:
        executed.append("unit_declaration")
        if _is_unknown(declared_unit):
            issues.append(_issue(
                "missing_unit_declaration", "error",
                "模型未声明长度单位（缺失/unknown），禁止按米解读坐标与数量",
                [model_id] if model_id else [],
            ))
    # require_* 为 False 表示调用方明确豁免：不记 skipped（状态 passed 仍须无 error），
    # 豁免事实由 thresholds 回显可追溯。
    if require_cs:
        executed.append("coordinate_system_declaration")
        if _is_unknown(coordinate_system):
            issues.append(_issue(
                "missing_coordinate_system", "error",
                "模型未声明坐标系，禁止进行跨源坐标对比",
                [model_id] if model_id else [],
            ))
    if require_georef:
        executed.append("georeferencing_declaration")
        has_georef = bool(
            source.get("has_georeferencing")
            or (isinstance(coordinate_system, str) and ("crs" in coordinate_system.lower() or "map-conversion" in coordinate_system.lower() or "latlon" in coordinate_system.lower()))
        )
        if not has_georef:
            issues.append(_issue(
                "missing_georeferencing", "error",
                "调用方要求地理参照，但模型未声明 CRS/MapConversion/经纬度",
                [model_id] if model_id else [],
            ))

    # GlobalId 集合与空间层级
    executed.append("global_id_set")
    executed.append("spatial_hierarchy")
    by_gid: dict[str, list[dict]] = {}
    element_keys = set()
    for el in element_list:
        eid = el.get("element_id") or el.get("ifc_global_id") or "?"
        element_keys.add(eid)
        gid = el.get("ifc_global_id")
        if gid in ("$", ""):
            gid = None
        if gid:
            by_gid.setdefault(gid, []).append(el)
            element_keys.add(gid)
        else:
            issues.append(_issue(
                "missing_global_id", "error",
                f"构件 {eid} 缺少 GlobalId，无法二维三维对账", [eid],
            ))
        hierarchy = el.get("spatial_hierarchy")
        if hierarchy is None:
            if "spatial_hierarchy" not in skipped:
                skipped.append("spatial_hierarchy_per_element")
                issues.append(_issue(
                    "spatial_hierarchy_not_provided", "info",
                    "构件记录未提供 spatial_hierarchy，层级次序检查跳过该构件",
                    [eid],
                ))
        elif isinstance(hierarchy, list):
            ranks = []
            for label in hierarchy:
                type_name = str(label).split(":", 1)[0]
                if type_name in SPATIAL_RANK:
                    ranks.append(SPATIAL_RANK[type_name])
            if ranks != sorted(ranks):
                issues.append(_issue(
                    "spatial_hierarchy_order", "error",
                    f"构件 {eid} 空间链次序不符合 Project<Site<Building<Storey<Space",
                    [eid],
                ))
            if el.get("element_type") not in (None, "IfcProject"):
                has_project = any(str(x).startswith("IfcProject:") for x in hierarchy)
                if not has_project:
                    issues.append(_issue(
                        "missing_project_in_hierarchy", "error",
                        f"构件 {eid} 空间链未回溯到 IfcProject（{'空链/悬空' if not hierarchy else '链中无 Project'}）",
                        [eid],
                    ))
    for gid, dupes in sorted(by_gid.items()):
        if len(dupes) > 1:
            issues.append(_issue(
                "duplicate_global_id", "error",
                f"GlobalId 重复: {gid}（{len(dupes)} 个构件）",
                [d.get("element_id") or gid for d in dupes],
            ))

    mesh_by_gid, mesh_unit = _unwrap_mesh(mesh_summary)
    mesh_factor = None
    if mesh_unit:
        mesh_factor, _ = length_factor_by_name(mesh_unit)
        if mesh_factor is None and str(mesh_unit).lower() == "m":
            mesh_factor = 1.0
    if mesh_summary is not None:
        executed.append("mesh_index")
        if mesh_factor is None:
            issues.append(_issue(
                "mesh_unit_unknown", "error",
                f"mesh 单位 {mesh_unit!r} 无法换算到米，包络/体积对比跳过",
                [model_id] if model_id else [], unit=str(mesh_unit) if mesh_unit else None,
            ))
            skipped.append("mesh_envelope_vs_2d")
            skipped.append("mesh_volume_vs_qto")
    else:
        skipped.append("mesh_index")

    features = _normalise_2d(two_dimensional, issues) if two_dimensional is not None else {}
    if two_dimensional is not None:
        executed.append("two_dimensional_index")
    else:
        skipped.append("two_dimensional_checks")

    # 二维独有元素（无论范围如何，引用不存在元素恒为错误）与集合一致性
    if two_dimensional is not None:
        executed.append("element_set_2d_vs_3d")
        unknown_2d = sorted(set(features) - element_keys)
        for key in unknown_2d:
            issues.append(_issue(
                "element_missing_in_3d", "error",
                f"二维特征 {key} 在三维构件集中不存在",
                [key],
            ))
        require_same = thresholds.get("require_same_elements", True)
        if require_same:
            scope = thresholds.get("scope_global_ids")
            expected = set(scope) if scope else {g for g in by_gid}
            missing_in_2d = sorted(expected - set(features))
            for gid in missing_in_2d:
                owner = (by_gid.get(gid) or [{}])[0]
                issues.append(_issue(
                    "element_missing_in_2d", "error",
                    f"三维构件 {gid} 在二维特征集中不存在（集合范围 per thresholds）",
                    [owner.get("element_id") or gid],
                ))
        else:
            skipped.append("element_set_2d_vs_3d_scope")

    envelope_tol = finite_float(thresholds.get("envelope_tolerance_m"))
    area_tol = finite_float(thresholds.get("area_relative_tolerance"))
    volume_tol = finite_float(thresholds.get("volume_relative_tolerance"))
    checks_2d = 0
    for gid, element_group in sorted(by_gid.items()):
        element = element_group[0]
        feature = features.get(gid)
        if feature is None:
            # 以 element_id 为键的二维特征兜底匹配
            feature = features.get(element.get("element_id") or "")
        if feature is None:
            continue
        checks_2d += 1
        poly = _shapely_polygon(feature["ring_m"], gid, issues)
        if poly is None:
            continue
        executed.append(f"2d_polygon:{gid}")
        object_id = element.get("element_id") or gid

        # mesh 包络 vs 二维轮廓
        mesh_entry = mesh_by_gid.get(gid)
        if mesh_entry is not None and mesh_factor is not None:
            if envelope_tol is None:
                skipped.append(f"mesh_envelope_vs_2d:{gid}")
                issues.append(_issue(
                    "envelope_threshold_not_provided", "info",
                    f"未提供 envelope_tolerance_m，构件 {gid} 包络对比未执行",
                    [object_id, feature["feature_id"]],
                ))
            else:
                executed.append(f"mesh_envelope_vs_2d:{gid}")
                bmin = mesh_entry.get("bounds_min") or []
                bmax = mesh_entry.get("bounds_max") or []
                if len(bmin) >= 2 and len(bmax) >= 2:
                    mb_min = (float(bmin[0]) * mesh_factor, float(bmin[1]) * mesh_factor)
                    mb_max = (float(bmax[0]) * mesh_factor, float(bmax[1]) * mesh_factor)
                    pb = poly.bounds  # (minx, miny, maxx, maxy)
                    diffs = [
                        abs(mb_min[0] - pb[0]), abs(mb_min[1] - pb[1]),
                        abs(mb_max[0] - pb[2]), abs(mb_max[1] - pb[3]),
                    ]
                    worst = max(diffs)
                    if worst > envelope_tol:
                        issues.append(_issue(
                            "mesh_envelope_mismatch", "error",
                            f"构件 {gid} mesh 包络与二维轮廓不一致（最大边差 {worst:.4f}m）",
                            [object_id, feature["feature_id"]],
                            value=worst, threshold=envelope_tol, unit="m",
                        ))
        elif mesh_entry is None and mesh_summary is not None and mesh_factor is not None:
            skipped.append(f"mesh_envelope_vs_2d:{gid}:no_mesh_entry")

        # Qto 面积 vs 二维面积
        area_candidates = _quantity_candidates(element, feature, thresholds, "area")
        if area_tol is None and area_candidates:
            skipped.append(f"qto_area_vs_2d:{gid}")
            issues.append(_issue(
                "area_threshold_not_provided", "info",
                f"未提供 area_relative_tolerance，构件 {gid} 数量面积对比未执行",
                [object_id],
            ))
        elif area_candidates:
            executed.append(f"qto_area_vs_2d:{gid}")
            for qkey, qentry in area_candidates:
                converted = finite_float(qentry.get("converted_value"))
                if converted is None or qentry.get("converted_unit") != "m2":
                    issues.append(_issue(
                        "qto_area_not_convertible", "error",
                        f"构件 {gid} 数量 {qkey} 无米制面积换算值",
                        [object_id],
                    ))
                    continue
                denom = max(abs(converted), abs(poly.area), 1e-12)
                rel = abs(converted - poly.area) / denom
                if rel > area_tol:
                    issues.append(_issue(
                        "qto_area_mismatch", "error",
                        f"构件 {gid} 数量 {qkey}={converted:.4f}m2 与二维面积 {poly.area:.4f}m2 不一致（相对差 {rel:.4f}）",
                        [object_id, feature["feature_id"]],
                        value=rel, threshold=area_tol, unit="relative",
                    ))

        # Qto 体积 vs mesh 体积
        if mesh_entry is not None and mesh_factor is not None:
            volume_candidates = _quantity_candidates(element, feature, thresholds, "volume")
            mesh_volume = finite_float(mesh_entry.get("volume"))
            if volume_tol is None and volume_candidates:
                skipped.append(f"mesh_volume_vs_qto:{gid}")
            elif volume_candidates and mesh_volume is not None:
                executed.append(f"mesh_volume_vs_qto:{gid}")
                mesh_volume_m3 = mesh_volume * (mesh_factor ** 3)
                for qkey, qentry in volume_candidates:
                    converted = finite_float(qentry.get("converted_value"))
                    if converted is None or qentry.get("converted_unit") != "m3":
                        continue
                    denom = max(abs(converted), abs(mesh_volume_m3), 1e-12)
                    rel = abs(converted - mesh_volume_m3) / denom
                    if rel > volume_tol:
                        issues.append(_issue(
                            "mesh_volume_mismatch", "error",
                            f"构件 {gid} 数量 {qkey}={converted:.4f}m3 与 mesh 体积 {mesh_volume_m3:.4f}m3 不一致（相对差 {rel:.4f}）",
                            [object_id], value=rel, threshold=volume_tol, unit="relative",
                        ))

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")
    info_count = sum(1 for i in issues if i["severity"] == "info")
    if error_count:
        status = "failed"
    elif skipped:
        status = "partial"
    else:
        status = "passed"
    report = {
        "scope": "ifc_2d_3d_consistency",
        "status": status,
        "model_id": model_id,
        "generated_at": utc_now(),
        "unit": declared_unit if not _is_unknown(declared_unit) else "unknown",
        "coordinate_system": coordinate_system if not _is_unknown(coordinate_system) else "unknown",
        "thresholds": sanitize(thresholds),
        "summary": {
            "element_count": len(element_list),
            "global_id_count": len(by_gid),
            "two_dimensional_count": len(features),
            "mesh_entry_count": len(mesh_by_gid),
            "mesh_unit": mesh_unit,
            "matched_2d_3d": checks_2d,
            "error_count": error_count,
            "warning_count": warning_count,
            "info_count": info_count,
        },
        "issues": issues,
        "checks_executed": executed,
        "checks_skipped": sorted(set(skipped)),
        "not_implemented": list(NOT_IMPLEMENTED),
    }
    return sanitize(report)


def check_consistency_in_project(
    project_dir: Path,
    elements,
    *,
    two_dimensional=None,
    mesh_summary=None,
    thresholds: dict | None = None,
    model_source: dict | None = None,
) -> dict:
    """项目版一致性检查：持项目锁执行并写 analysis/model-consistency.json。"""
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="model-consistency"):
        load_state(root)
        report = check_consistency(
            elements,
            two_dimensional=two_dimensional,
            mesh_summary=mesh_summary,
            thresholds=thresholds,
            model_source=model_source,
        )
        atomic_write_json(root / "analysis" / "model-consistency.json", report)
        return report
