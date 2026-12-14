"""BIM 多专业协同薄层（Phase 14，ADR-0053）。

在 Phase 13（ADR-0051）的 IFC 管线之上做协同：多源对齐预检、可选物理合并、
碰撞（intersection/collision/clearance）、允许接触白名单、竖直射线净高、
构件量与清单映射候选、版本差异、4D 时间窗可见集、轻量化三投影 SVG。

几何内核不自研：碰撞用 IfcOpenShell 族 ``ifcclash``（OCCT 三角 BVH 树）、
合并用 ``ifcpatch`` MergeProjects、差异用 ``ifcdiff``（内部 DeepDiff）、
三角化复用 Phase 13 的 ``geom.iterator`` 口径、网格统计复用 Phase 13 报告。
自研仅限业务薄层：对齐判定、白名单分类、净高竖直射线、量算来源优先级与
清单映射候选、4D 映射解释、最小 BCF 2.1 写出与 SVG 投影绘制。其中
clearance（三维最短距离）与净高（竖直距离）是两种不同量，本模块显式区分，
不得互换解读；模型量（Qto/计数/网格）不得冒充清单计量量。

全部阈值（净高下限、clearance、网格步长、对齐容差等）由调用方传入，
本模块不内置任何规范数值。缺可选依赖时按功能显式报 ``backend_missing``
（extra: bim-coordination），编译期不引入对核心默认依赖的污染。
"""

from __future__ import annotations

import json
import logging
import math
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

from ..planning.cpm import Activity, CPMError, Dependency, DependencyType, compute_cpm
from ..workflow.state import atomic_write_json, atomic_write_text, utc_now
from ._common import (
    DEFAULT_MAX_MODEL_BYTES,
    ModelError,
    finite_float,
    ifc_global_id,
    require_bim,
    sanitize,
    sha256_file,
)
from .ifc_elements import SPATIAL_RANK, extract_ifc_elements
from .ifc_geometry import extract_ifc_geometry
from .ifc_source import _load_source, length_unit_info

__all__ = [
    "NOT_IMPLEMENTED",
    "check_model_alignment",
    "merge_ifc_models",
    "run_clash_detection",
    "export_clashes_bcf",
    "check_net_height",
    "load_boq_mapping",
    "compute_quantities",
    "compare_ifc_versions",
    "map_4d_activities",
    "render_coordination_svg",
    "coordination_backend_available",
]

NOT_IMPLEMENTED = [
    "georeferenced_reprojection",  # 只做对齐预检，不做坐标系变换/重投影（同 P13）
    "bcf_certified_writer",  # BCF 为最小 2.1 子集写出（无快照图），未做认证兼容验证
    "physical_merge_by_default",  # 默认不物理合并；合并须显式调用 merge_ifc_models
    "gb_boq_code_table",  # 不内置 GB 清单编码表；编码/项目特征由调用方映射 JSON 给出
    "cost_5d_pricing",  # 只做量→清单映射候选，不做计价/成本（5D 单价不在本批）
    "true_hidden_surface_svg",  # SVG 为深度排序的填充三角面投影，非遮挡剔除渲染
    "ifc5d_quantify_unit_provenance",  # ifc5d.quantify 输出单位混合，数值路径不依赖它
]

_CLASH_MODES = ("intersection", "collision", "clearance")
_PROJECTIONS = ("top", "front", "left")
_DEFAULT_PALETTE = ["#8ecae6", "#ffb703", "#90be6d", "#f28482", "#bdb2ff", "#ffc8dd"]
_BCF_NS = "http://www.open-buildingsmart.org/bcf/2.1"


# ---------------------------------------------------------------------------
# 后端可用性与源规格归一
# ---------------------------------------------------------------------------

def _module_version(name: str) -> str | None:
    try:
        import importlib.metadata

        return importlib.metadata.version(name)
    except Exception:
        return None


def coordination_backend_available() -> tuple[bool, dict]:
    """检测协同可选后端，返回 (核心可用, {模块: 版本或原因})。

    核心指碰撞链（ifcclash）；合并/差异的缺失在各函数入口单独报错，
    python-fcl/deepdiff 仅为辅助（辅检/差异摘要），缺失不阻断主路径。
    """
    import importlib.util

    modules = {
        "ifcopenshell": "ifcopenshell",
        "ifcclash": "ifcclash",
        "ifcdiff": "ifcdiff",
        "ifcpatch": "ifcpatch",
        "ifc5d": "ifc5d",
        "fcl": "python-fcl",
        "deepdiff": "deepdiff",
    }
    detail: dict = {}
    for mod, dist in modules.items():
        if importlib.util.find_spec(mod) is None:
            detail[mod] = f"未安装（{dist}）"
        else:
            detail[mod] = _module_version(dist) or "已安装（版本未知）"
    core = all(
        importlib.util.find_spec(m) is not None
        for m in ("ifcopenshell", "ifcclash")
    )
    return core, detail


def _require_clash() -> None:
    require_bim()
    import importlib.util

    # R3.1：先查顶层 find_spec，避免 ifcclash 包缺失时在子模块查询
    # 抛出原生 ModuleNotFoundError（上层捕获的是 ModelError）。
    if importlib.util.find_spec("ifcclash") is None:
        raise ModelError(
            "backend_missing",
            "缺少可选后端 ifcclash，无法做碰撞检测。"
            "请安装：uv sync --extra bim-coordination",
            {"missing": "ifcclash", "missing_extra": "bim-coordination"},
        )
    try:
        has_sub = importlib.util.find_spec("ifcclash.ifcclash") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        has_sub = False
    if not has_sub:
        raise ModelError(
            "backend_missing",
            "缺少可选后端 ifcclash.ifcclash，无法做碰撞检测。"
            "请安装：uv sync --extra bim-coordination",
            {"missing": "ifcclash.ifcclash", "missing_extra": "bim-coordination"},
        )


def _require_module(mod_name: str, dist: str, purpose: str):
    require_bim()
    import importlib

    try:
        return importlib.import_module(mod_name)
    except Exception as exc:
        raise ModelError(
            "backend_missing",
            f"缺少可选后端 {dist}，无法{purpose}。"
            "请安装：uv sync --extra bim-coordination",
            {"missing": dist, "missing_extra": "bim-coordination", "error": str(exc)},
        ) from exc


def _f(value) -> float | None:
    return finite_float(value)


def _normalize_sources(sources, *, name: str = "sources") -> list[dict]:
    """归一源规格列表：元素可为路径、(path, discipline) 或含 path 的 dict。"""
    if sources is None:
        raise ModelError("invalid_source", f"{name} 不得为空")
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if not isinstance(sources, (list, tuple)) or not sources:
        raise ModelError("invalid_source", f"{name} 必须是非空列表（路径或 dict）")
    specs: list[dict] = []
    for idx, item in enumerate(sources):
        discipline = ""
        label = ""
        selector = None
        selector_mode = None
        if isinstance(item, (str, Path)):
            path = Path(item)
        elif isinstance(item, (list, tuple)) and item:
            path = Path(item[0])
            if len(item) > 1:
                discipline = str(item[1])
        elif isinstance(item, dict):
            raw = item.get("path") or item.get("source_path") or item.get("file")
            if not raw:
                raise ModelError(
                    "invalid_source", f"{name}[{idx}] 缺少 path/file 字段"
                )
            path = Path(raw)
            discipline = str(item.get("discipline") or "")
            label = str(item.get("label") or "")
            selector = item.get("selector")
            selector_mode = item.get("selector_mode") or item.get("mode")
        else:
            raise ModelError(
                "invalid_source", f"{name}[{idx}] 无法识别的源规格: {type(item).__name__}"
            )
        label = label or discipline or path.stem
        discipline = discipline or label
        specs.append(
            {
                "path": path,
                "label": label,
                "discipline": discipline,
                "selector": selector,
                "selector_mode": selector_mode,
                "index": idx,
            }
        )
    return specs


def _spec_public(spec: dict) -> dict:
    return {
        "label": spec["label"],
        "discipline": spec["discipline"],
        "source_path": spec["path"].name,
        "selector": spec.get("selector"),
        "selector_mode": spec.get("selector_mode"),
    }


def _issue(code: str, severity: str, message: str, **extra) -> dict:
    issue = {"code": code, "severity": severity, "message": message}
    issue.update(sanitize(extra))
    return issue


# ---------------------------------------------------------------------------
# 对齐预检（共享世界坐标/单位）
# ---------------------------------------------------------------------------

def _world_origin_m(model, scale_to_m):
    """取模型世界原点（米）：优先 MapConversion 派生，其次根空间布置链平移。"""
    losses: list[str] = []
    import ifcopenshell.util.geolocation as geolocation

    try:
        info = geolocation.get_crs(model) if hasattr(geolocation, "get_crs") else None
    except Exception:
        info = None
    has_map = bool(model.by_type("IfcMapConversion"))
    if has_map:
        try:
            origin = geolocation.auto_xyz2enh(
                model, 0, 0, 0, should_return_in_map_units=False
            )
            return [float(origin[0]), float(origin[1]), float(origin[2])], "map_conversion", losses
        except Exception as exc:
            losses.append(f"map_conversion_origin_failed: {exc}")
    # 无地理参照：沿 Project→Site（或首个空间元素）的 ObjectPlacement 链
    # 累积平移（旋转仅记录于 losses，不做配准变换）。
    root = None
    for cls in ("IfcSite", "IfcBuildingStorey", "IfcBuilding"):
        found = model.by_type(cls)
        if found:
            root = found[0]
            break
    if root is None:
        losses.append("world_origin_unknown: 无 Site/Building/Storey 可定位原点")
        return None, "unknown", losses
    try:
        import numpy as np
        import ifcopenshell.util.placement as placement_util

        # get_local_placement 已递归合成 PlacementRelTo，重复累乘会重复计入父级变换。
        placement = getattr(root, "ObjectPlacement", None)
        matrix = placement_util.get_local_placement(placement)
        origin = matrix[:3, 3]
        # 检测链上旋转：存在非单位旋转时原点平移仍可比，但朝向不做配准。
        linear = matrix[:3, :3]
        if not np.allclose(linear, np.eye(3), atol=1e-9):
            losses.append(
                "world_origin_chain_has_rotation: 原点链含旋转，仅比较平移分量，朝向不配准"
            )
        values = [float(v) for v in origin]
        if scale_to_m is not None:
            values = [v * float(scale_to_m) for v in values]
        else:
            losses.append("world_origin_in_file_units: 未声明单位，原点为文件数值")
        return values, "placement_chain", losses
    except Exception as exc:
        losses.append(f"world_origin_failed: {exc}")
        return None, "unknown", losses


def _source_precheck(spec: dict) -> tuple[dict, object | None]:
    """打开单个源并提取对齐所需事实；失败记录为 info.error 而非抛出。"""
    info = {
        **_spec_public(spec),
        "loaded": False,
        "error": None,
    }
    try:
        model, record = _load_source(spec["path"])
    except ModelError as exc:
        info["error"] = {"code": exc.code, "message": str(exc)}
        return info, None
    except Exception as exc:  # pragma: no cover - 打开异常兜底
        info["error"] = {"code": "unparseable", "message": str(exc)}
        return info, None
    require = length_unit_info(model)
    scale = require.get("scale_to_m")
    try:
        import ifcopenshell.util.geolocation as geolocation

        grid_north = float(geolocation.get_grid_north(model))
    except Exception:
        grid_north = None
    origin, origin_method, origin_losses = _world_origin_m(model, scale)
    info.update(
        {
            "loaded": True,
            "model_id": record["model_id"],
            "revision_id": record.get("revision_id"),
            "sha256": record.get("sha256"),
            "ifc_schema": record.get("ifc_schema"),
            "units": record.get("units"),
            "length_scale_to_m": scale,
            "unit_declared": bool(require.get("declared") and scale is not None),
            "coordinate_system": record.get("coordinate_system"),
            "has_georeferencing": bool(record.get("has_georeferencing")),
            "projected_crs_names": record.get("projected_crs_names") or [],
            "has_map_conversion": bool(record.get("has_map_conversion")),
            "world_origin": origin,
            "world_origin_method": origin_method,
            "grid_north_deg": grid_north,
            "losses": list(require.get("losses") or []) + origin_losses,
        }
    )
    return info, model


def check_model_alignment(
    sources,
    *,
    origin_tolerance_m: float = 0.001,
    angle_tolerance_deg: float = 1e-6,
) -> dict:
    """多源世界坐标/单位兼容性预检（不改写任何模型）。

    判定：全部源声明可换算长度单位且倍率一致；坐标系键一致（同为模型
    local，或同为同一已命名 CRS）；世界原点逐分量在容差内；网格北向在
    容差内。任一不满足即 ``aligned=False`` 并列出逐源问题，由调用方
    决定报错还是标记未对齐——本函数不静默放行。
    """
    require_bim()
    specs = _normalize_sources(sources)
    infos: list[dict] = []
    models: list = []
    for spec in specs:
        info, model = _source_precheck(spec)
        infos.append(info)
        models.append(model)

    issues: list[dict] = []
    for info in infos:
        if not info["loaded"]:
            issues.append(
                _issue(
                    "source_load_failed",
                    "error",
                    f"源 {info['label']} 加载失败: {(info.get('error') or {}).get('message')}",
                    source_labels=[info["label"]],
                    error=info.get("error"),
                )
            )
            continue
        if not info["unit_declared"]:
            issues.append(
                _issue(
                    "missing_length_unit",
                    "error",
                    f"源 {info['label']} 未声明可换算的长度单位，不按米猜测",
                    source_labels=[info["label"]],
                    losses=info.get("losses"),
                )
            )
        if info["world_origin"] is None:
            issues.append(
                _issue(
                    "world_origin_unknown",
                    "error",
                    f"源 {info['label']} 无法定位世界原点",
                    source_labels=[info["label"]],
                )
            )

    loaded = [i for i in infos if i["loaded"]]
    if loaded:
        ref = loaded[0]
        for other in loaded[1:]:
            pair = [ref["label"], other["label"]]
            if (
                ref["unit_declared"]
                and other["unit_declared"]
                and not math.isclose(
                    float(ref["length_scale_to_m"]),
                    float(other["length_scale_to_m"]),
                    rel_tol=1e-9,
                    abs_tol=1e-12,
                )
            ):
                issues.append(
                    _issue(
                        "length_unit_mismatch",
                        "error",
                        f"长度单位倍率不一致: {ref['label']}={ref['length_scale_to_m']} "
                        f"vs {other['label']}={other['length_scale_to_m']}",
                        source_labels=pair,
                    )
                )
            ref_key = ref["coordinate_system"] if ref["has_georeferencing"] else "ifc-model-local"
            other_key = (
                other["coordinate_system"] if other["has_georeferencing"] else "ifc-model-local"
            )
            if ref_key != other_key:
                issues.append(
                    _issue(
                        "coordinate_system_mismatch",
                        "error",
                        f"坐标系不一致: {ref['label']}={ref_key} vs {other['label']}={other_key}",
                        source_labels=pair,
                    )
                )
            if (
                ref["world_origin"] is not None
                and other["world_origin"] is not None
                and any(
                    abs(a - b) > origin_tolerance_m
                    for a, b in zip(ref["world_origin"], other["world_origin"])
                )
            ):
                issues.append(
                    _issue(
                        "origin_mismatch",
                        "error",
                        f"世界原点不一致（容差 {origin_tolerance_m} m）: "
                        f"{ref['label']}={ref['world_origin']} vs {other['label']}={other['world_origin']}",
                        source_labels=pair,
                        origin_tolerance_m=origin_tolerance_m,
                    )
                )
            # R3.1：角度差做 360° 周期归一化（359° 与 1° 差 2° 非 358°）。
            _ang_a = ref["grid_north_deg"]
            _ang_b = other["grid_north_deg"]
            _ang_diff = abs((_ang_a - _ang_b) % 360.0) if (_ang_a is not None and _ang_b is not None) else 0.0
            _ang_diff = min(_ang_diff, 360.0 - _ang_diff)
            if (
                _ang_a is not None
                and _ang_b is not None
                and _ang_diff > angle_tolerance_deg
            ):
                issues.append(
                    _issue(
                        "grid_north_mismatch",
                        "error",
                        f"网格北向不一致: {ref['label']}={ref['grid_north_deg']} "
                        f"vs {other['label']}={other['grid_north_deg']}",
                        source_labels=pair,
                    )
                )

    has_error = any(i["severity"] == "error" for i in issues)
    losses: list[str] = []
    if len(specs) == 1:
        losses.append("single_source: 仅一个源，对齐结论不具跨源意义")
    if loaded and not any(i["has_georeferencing"] for i in loaded):
        losses.append(
            "no_georeferencing: 全部源为模型 local 坐标，原点一致仅说明布置链原点重合"
        )
    aligned = not has_error and len(loaded) == len(specs) and len(specs) >= 1
    status = "failed" if has_error else ("partial" if len(specs) == 1 else "passed")
    return sanitize(
        {
            "scope": "bim_alignment_precheck",
            "status": status,
            "aligned": aligned,
            "generated_at": utc_now(),
            "tolerances": {
                "origin_tolerance_m": origin_tolerance_m,
                "angle_tolerance_deg": angle_tolerance_deg,
            },
            "sources": infos,
            "issues": issues,
            "losses": losses,
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )


def _require_aligned(alignment: dict) -> None:
    if not alignment.get("aligned"):
        raise ModelError(
            "coordinate_misalignment",
            "多源模型未对齐（单位/坐标系/世界原点不一致），拒绝继续协同计算",
            {"issues": alignment.get("issues")},
        )


def _gid_source_map(specs: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    """汇总各源 GlobalId→来源标签（首源标签优先，重复显式登记）。"""
    mapping: dict[str, dict] = {}
    duplicates: list[dict] = []
    seen: dict[str, list[str]] = {}
    for spec in specs:
        model, _record = _load_source(spec["path"])
        for entity in model.by_type("IfcProduct"):
            gid = ifc_global_id(entity)
            if not gid:
                continue
            seen.setdefault(gid, []).append(spec["label"])
            if gid not in mapping:
                mapping[gid] = {
                    "source_label": spec["label"],
                    "discipline": spec["discipline"],
                    "source_path": spec["path"].name,
                    "element_type": entity.is_a(),
                    "name": getattr(entity, "Name", None) or "",
                }
    for gid, labels in sorted(seen.items()):
        if len(labels) > 1:
            duplicates.append(
                _issue(
                    "duplicate_global_id_across_sources",
                    "error",
                    f"GlobalId 在多个源中重复: {gid}（{labels}）",
                    global_id=gid,
                    source_labels=labels,
                )
            )
    return mapping, duplicates


# ---------------------------------------------------------------------------
# 可选物理合并（ifcpatch MergeProjects）
# ---------------------------------------------------------------------------

def merge_ifc_models(
    sources,
    *,
    output_path=None,
    require_aligned: bool = True,
    origin_tolerance_m: float = 0.001,
) -> dict:
    """显式物理合并多源 IFC（默认协同路径不合并，此函数才调用 MergeProjects）。

    合并前记录每个 GlobalId 的来源标签/专业；次模型的 IfcProject 将被
    MergeProjects 并入主项目后删除，其 GlobalId 不会出现在合并文件中，
    报告的 ``merged_project_global_ids`` 显式列出而不是静默丢失。
    """
    require_bim()
    ifcpatch = _require_module("ifcpatch", "ifcpatch", "合并 IFC 模型")
    specs = _normalize_sources(sources)
    if len(specs) < 2:
        raise ModelError("invalid_source", "物理合并至少需要两个源")
    alignment = check_model_alignment(
        [s["path"] for s in specs], origin_tolerance_m=origin_tolerance_m
    )
    # check 按 label 重跑会丢失 discipline，报告中以本函数 specs 为准
    alignment["sources"] = [dict(a, discipline=s["discipline"]) for a, s in zip(alignment["sources"], specs)]
    if require_aligned:
        _require_aligned(alignment)
    gid_map, dup_issues = _gid_source_map(specs)
    # IfcProject 不是 IfcProduct，不在 gid_map 内，单独登记（合并时被并入主项目）
    project_gids: set[str] = set()
    for spec in specs:
        proj_model, _proj_record = _load_source(spec["path"])
        for project in proj_model.by_type("IfcProject"):
            gid = ifc_global_id(project)
            if gid:
                project_gids.add(gid)

    main_model, _record = _load_source(specs[0]["path"])
    other_paths = [str(s["path"].expanduser().resolve()) for s in specs[1:]]
    merged = ifcpatch.execute(
        {
            "file": main_model,
            "recipe": "MergeProjects",
            "arguments": [other_paths],
        }
    )
    output_name = None
    output_sha = None
    verifier_model = merged
    if output_path is not None:
        out = Path(output_path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        ifcpatch.write(merged, out)
        output_name = out.name
        output_sha = sha256_file(out)
        import ifcopenshell

        verifier_model = ifcopenshell.open(str(out))
    if verifier_model is None or isinstance(verifier_model, str):
        raise ModelError("merge_failed", "MergeProjects 未返回模型对象")

    merged_gids = {
        ifc_global_id(e)
        for e in verifier_model.by_type("IfcProduct")
        if ifc_global_id(e)
    }
    expected_gids = set(gid_map) - project_gids
    missing = sorted(expected_gids - merged_gids)
    issues = list(dup_issues)
    if missing:
        issues.append(
            _issue(
                "merged_gid_missing",
                "error",
                f"合并后缺失 {len(missing)} 个 GlobalId（不含已合并的次项目）",
                global_ids=missing,
            )
        )
    status = "failed" if issues else "passed"
    return sanitize(
        {
            "scope": "bim_merge",
            "status": status,
            "generated_at": utc_now(),
            "alignment": alignment,
            "sources": [_spec_public(s) for s in specs],
            "global_id_source_map": gid_map,
            "duplicate_global_ids": [d["global_id"] for d in dup_issues],
            "merged_project_global_ids": sorted(project_gids),
            "counts": {
                "sources": len(specs),
                "global_ids_before": len(gid_map),
                "global_ids_after": len(merged_gids),
                "missing_after_merge": len(missing),
            },
            "output_path": output_name,
            "output_sha256": output_sha,
            "issues": issues,
            "losses": [
                "merge_projects_keeps_duplicate_spatial_hierarchies: "
                "MergeProjects 保留各源 Site/Building 层级，不做层级融合"
            ],
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )


# ---------------------------------------------------------------------------
# 三角化（Phase 13 同口径，供净高/SVG/FCL 辅检复用）
# ---------------------------------------------------------------------------

def _triangulate(specs: list[dict]) -> list[dict]:
    """按 Phase 13 设置（use-world-coords/weld）逐源三角化，返回网格条目。"""
    require_bim()
    import numpy as np
    import ifcopenshell
    import ifcopenshell.geom

    results: list[dict] = []
    for spec in specs:
        model, record = _load_source(spec["path"])
        unit_info = length_unit_info(model)
        declared = bool(unit_info["declared"] and unit_info["scale_to_m"] is not None)
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        settings.set("weld-vertices", True)
        iterator = ifcopenshell.geom.iterator(settings, model)
        entries = []
        excluded = []
        for shape in iterator:
            verts = list(shape.geometry.verts or ())
            faces = list(shape.geometry.faces or ())
            try:
                entity = model.by_id(shape.id)
            except Exception:
                continue
            gid = ifc_global_id(entity)
            if entity.is_a("IfcOpeningElement"):
                excluded.append(gid or f"#{entity.id()}")
                continue
            if not verts or not faces:
                continue
            entries.append(
                {
                    "ifc_global_id": gid,
                    "native_id": str(entity.id()),
                    "element_type": entity.is_a(),
                    "name": getattr(entity, "Name", None) or "",
                    "discipline": spec["discipline"],
                    "source_label": spec["label"],
                    "verts": np.asarray(verts, dtype=float).reshape(-1, 3),
                    "faces": np.asarray(faces, dtype=np.int64).reshape(-1, 3),
                }
            )
        results.append(
            {
                "spec": spec,
                "model_id": record["model_id"],
                "unit": "m" if declared else "unknown",
                "entries": entries,
                "excluded_opening_global_ids": excluded,
            }
        )
    return results


def _fcl_aux_distance(entry_a: dict, entry_b: dict) -> dict:
    """FCL 辅检单点对距离（失败显式记 error，不影响主引擎结论）。"""
    try:
        import fcl as fcl_module
        import numpy as np
    except Exception as exc:
        return {"available": False, "error": f"fcl_missing: {exc}"}

    def _obj(entry):
        model = fcl_module.BVHModel()
        model.beginModel(len(entry["verts"]), len(entry["faces"]))
        model.addSubModel(
            np.ascontiguousarray(entry["verts"], dtype=np.float64),
            np.ascontiguousarray(entry["faces"], dtype=np.int32),
        )
        model.endModel()
        return fcl_module.CollisionObject(model)

    try:
        obj_a = _obj(entry_a)
        obj_b = _obj(entry_b)
        request = fcl_module.CollisionRequest()
        result = fcl_module.CollisionResult()
        fcl_module.collide(obj_a, obj_b, request, result)
        dist_request = fcl_module.DistanceRequest(enable_nearest_points=True)
        dist_result = fcl_module.DistanceResult()
        distance = fcl_module.distance(obj_a, obj_b, dist_request, dist_result)
        return {
            "available": True,
            "is_collision": bool(result.is_collision),
            "distance_m": float(distance),
        }
    except Exception as exc:
        return {"available": True, "error": f"fcl_distance_failed: {exc}"}


# ---------------------------------------------------------------------------
# 碰撞（ifcclash：intersection/collision/clearance）
# ---------------------------------------------------------------------------

def _normalize_allowed_pairs(allowed_pairs) -> list[dict]:
    if not allowed_pairs:
        return []
    normalized = []
    for idx, item in enumerate(allowed_pairs):
        if isinstance(item, dict):
            entry = {
                "a_class": str(item.get("a_class") or item.get("a") or "*"),
                "b_class": str(item.get("b_class") or item.get("b") or "*"),
                "allow_touching": bool(item.get("allow_touching", True)),
                "reason": str(item.get("reason") or ""),
            }
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            entry = {
                "a_class": str(item[0]),
                "b_class": str(item[1]),
                "allow_touching": bool(item[2]) if len(item) > 2 else True,
                "reason": str(item[3]) if len(item) > 3 else "",
            }
        else:
            raise ModelError(
                "invalid_allowed_pair",
                f"allowed_pairs[{idx}] 无法识别，应为 dict 或 (a_class, b_class[, allow_touching])",
            )
        normalized.append(entry)
    return normalized


def _match_allowed_pair(rules: list[dict], a_class: str, b_class: str) -> dict | None:
    for rule in rules:
        if not rule["allow_touching"]:
            continue
        a_ok = rule["a_class"] == "*" or rule["a_class"] == a_class
        b_ok = rule["b_class"] == "*" or rule["b_class"] == b_class
        a_rev = rule["a_class"] == "*" or rule["a_class"] == b_class
        b_rev = rule["b_class"] == "*" or rule["b_class"] == a_class
        if (a_ok and b_ok) or (a_rev and b_rev):
            return rule
    return None


def _is_touching(result: dict, touch_tolerance_m: float) -> bool:
    """体积重叠（pierce/protrusion）永不算贴合；其余以距离≈0 判贴合。"""
    if str(result.get("type")) in ("protrusion", "pierce"):
        return False
    distance = _f(result.get("distance"))
    return distance is not None and abs(distance) <= touch_tolerance_m


def run_clash_detection(
    a_sources,
    b_sources=None,
    *,
    mode: str = "collision",
    allow_touching: bool = False,
    allowed_pairs=None,
    clearance_m: float | None = None,
    tolerance_m: float = 0.0,
    check_all: bool = False,
    clash_set_name: str = "coordination-clash",
    require_aligned: bool = True,
    origin_tolerance_m: float = 0.001,
    touch_tolerance_m: float = 1e-7,
    aux_fcl_verify: bool = False,
    output_path=None,
    bcf_path=None,
) -> dict:
    """多文件 a/b 组碰撞检测（薄封装 ifcclash 引擎，不物理合并）。

    - mode=intersection 需 tolerance_m；clearance 需 clearance_m（米，
      声明单位换算后口径）；collision 的全局 allow_touching 表示
      “贴合是否豁免”（默认 False：贴合也报告）。
    - allowed_pairs 为逐类对白名单：命中类对的贴合归入
      allowed_touching_contacts；白名单类对出现体积重叠时仍为碰撞并记
      warning，白名单不豁免穿透。
    - 上游实测（0.9.0.post1，见 ADR-0053）：collision 模式引擎参数
      allow_touching=True 返回穿透+贴合的超集、False 仅返回穿透，
      方向与参数名直觉相反。本函数以双跑差集区分穿透与贴合：
      False 集为穿透、True 集减 False 集为贴合，公开参数语义独立于
      上游参数名。intersection 以 protrusion/pierce 判穿透，
      clearance 模式不做贴合豁免分类（距离 0 无法区分贴合与重叠）。
    - aux_fcl_verify=True 时用 python-fcl 对结果点对做辅检距离
      （仅记录，不覆盖主引擎结论；辅检缺失显式记 losses）。
    """
    _require_clash()
    if mode not in _CLASH_MODES:
        raise ModelError(
            "invalid_clash_mode",
            f"不支持的碰撞模式: {mode!r}，期望 {list(_CLASH_MODES)}",
        )
    if mode == "clearance" and (clearance_m is None or _f(clearance_m) is None):
        raise ModelError("invalid_clearance", "clearance 模式必须给出 clearance_m")
    if _f(tolerance_m) is None or float(tolerance_m) < 0:
        raise ModelError("invalid_tolerance", "tolerance_m 必须是非负数")
    if _f(touch_tolerance_m) is None or float(touch_tolerance_m) < 0:
        raise ModelError("invalid_touch_tolerance", "touch_tolerance_m 必须是非负数")

    a_specs = _normalize_sources(a_sources, name="a_sources")
    b_specs = _normalize_sources(b_sources, name="b_sources") if b_sources else []
    if not b_specs:
        raise ModelError(
            "invalid_source",
            "碰撞检测必须提供 b 组源（a/b 分组对比）；组内自检不做支持："
            "上游同组自检会产生正反对重复结果且分类不一致（实测）",
        )
    all_specs = a_specs + b_specs
    alignment = check_model_alignment(
        [s["path"] for s in all_specs], origin_tolerance_m=origin_tolerance_m
    )
    alignment["sources"] = [
        dict(a, discipline=s["discipline"])
        for a, s in zip(alignment["sources"], all_specs)
    ]
    if require_aligned:
        _require_aligned(alignment)
    gid_map, dup_issues = _gid_source_map(all_specs)

    from ifcclash.ifcclash import Clasher, ClashSettings

    logger = logging.getLogger("tenderblueprint.ifcclash")
    logger.setLevel(logging.WARNING)
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    settings = ClashSettings()
    settings.logger = logger
    settings.output = str(output_path) if output_path else ""

    def _source_dict(spec: dict) -> dict:
        entry: dict = {"file": str(spec["path"].expanduser().resolve())}
        if spec.get("selector"):
            entry["selector"] = str(spec["selector"])
            entry["mode"] = str(spec.get("selector_mode") or "i")
        elif spec.get("selector_mode"):
            entry["mode"] = str(spec["selector_mode"])
        return entry

    def _run_engine(engine_allow_touching: bool) -> dict:
        clash_set: dict = {
            "name": clash_set_name,
            "a": [_source_dict(s) for s in a_specs],
            "mode": mode,
            "check_all": bool(check_all),
            "allow_touching": bool(engine_allow_touching),
            "tolerance": float(tolerance_m),
            "clearance": float(clearance_m) if clearance_m is not None else 0.0,
        }
        if b_specs:
            clash_set["b"] = [_source_dict(s) for s in b_specs]
        clasher = Clasher(settings)
        clasher.clash_sets = [clash_set]
        clasher.clash()
        return clash_set.get("clashes") or {}

    penetration_keys: set[tuple[str, str]] | None = None
    engine_passes = 1
    if mode == "collision":
        # 双跑差集：True 超集（含贴合）减 False 集（仅穿透）= 贴合对。
        raw_results = _run_engine(True)
        raw_penetration = _run_engine(False)
        engine_passes = 2
        penetration_keys = {
            (
                str(v.get("a_global_id") or ""),
                str(v.get("b_global_id") or ""),
            )
            for v in raw_penetration.values()
        }
        for key, value in raw_penetration.items():
            raw_results.setdefault(key, value)
    else:
        raw_results = _run_engine(False)

    pair_rules = _normalize_allowed_pairs(allowed_pairs)
    mesh_by_gid: dict[str, dict] = {}
    if aux_fcl_verify:
        for group in _triangulate(all_specs):
            for entry in group["entries"]:
                if entry["ifc_global_id"] and entry["ifc_global_id"] not in mesh_by_gid:
                    mesh_by_gid[entry["ifc_global_id"]] = entry

    issues: list[dict] = list(dup_issues)
    losses: list[str] = []
    if mode == "collision":
        losses.append(
            "collision_engine_double_pass: 上游 allow_touching=True 为含贴合超集、"
            "False 仅穿透（0.9.0 实测方向与参数名相反），本层双跑取差集区分两者"
        )
    clashes: list[dict] = []
    allowed: list[dict] = []
    for raw in raw_results.values():
        raw_clean = sanitize(dict(raw))
        a_gid = str(raw_clean.get("a_global_id") or "")
        b_gid = str(raw_clean.get("b_global_id") or "")
        a_class = str(raw_clean.get("a_ifc_class") or "")
        b_class = str(raw_clean.get("b_ifc_class") or "")
        rule = _match_allowed_pair(pair_rules, a_class, b_class)
        if penetration_keys is not None:
            is_penetration = (a_gid, b_gid) in penetration_keys
            touching = not is_penetration
        else:
            is_penetration = str(raw_clean.get("type")) in ("protrusion", "pierce")
            touching = (
                _is_touching(raw_clean, float(touch_tolerance_m))
                if mode == "intersection"
                else False
            )
        record = {
            "a_global_id": a_gid,
            "b_global_id": b_gid,
            "a_ifc_class": a_class,
            "b_ifc_class": b_class,
            "a_name": raw_clean.get("a_name") or "",
            "b_name": raw_clean.get("b_name") or "",
            "a_source_label": (gid_map.get(a_gid) or {}).get("source_label"),
            "b_source_label": (gid_map.get(b_gid) or {}).get("source_label"),
            "type": raw_clean.get("type"),
            "p1": raw_clean.get("p1"),
            "p2": raw_clean.get("p2"),
            "distance": raw_clean.get("distance"),
            "clash_set": clash_set_name,
            "mode": mode,
            "is_touching": touching,
            "is_penetration": is_penetration,
            "matched_allowed_pair": rule,
        }
        if aux_fcl_verify:
            entry_a = mesh_by_gid.get(a_gid)
            entry_b = mesh_by_gid.get(b_gid)
            if entry_a is None or entry_b is None:
                record["aux_fcl"] = {"available": False, "error": "mesh_not_found_for_aux"}
                losses.append(f"aux_fcl_mesh_missing: {a_gid}/{b_gid}")
            else:
                record["aux_fcl"] = sanitize(_fcl_aux_distance(entry_a, entry_b))
                if not record["aux_fcl"].get("available"):
                    losses.append(f"aux_fcl_unavailable: {record['aux_fcl'].get('error')}")
        if touching and (allow_touching or rule is not None):
            record["classification"] = "allowed_touching"
            allowed.append(record)
        else:
            record["classification"] = "clash"
            if rule is not None and not touching:
                issues.append(
                    _issue(
                        "allow_touching_whitelist_does_not_cover_penetration",
                        "warning",
                        f"类对 {a_class}/{b_class} 在白名单内，但结果为穿透/重叠"
                        f"（type={record['type']}），不按允许接触豁免",
                        a_global_id=a_gid,
                        b_global_id=b_gid,
                    )
                )
            clashes.append(record)

    clashes.sort(key=lambda r: (r["a_global_id"], r["b_global_id"]))
    allowed.sort(key=lambda r: (r["a_global_id"], r["b_global_id"]))
    declared_units = all(
        s.get("unit_declared") for s in alignment["sources"] if s.get("loaded")
    )
    report = {
        "scope": "bim_clash_detection",
        "status": "issues_found" if clashes else "passed",
        "generated_at": utc_now(),
        "mode": mode,
        "clash_set_name": clash_set_name,
        "distance_unit": "m" if declared_units else "unknown_file_units",
        "distance_semantics": (
            "ifcclash 引擎在 geom.iterator 世界坐标（声明单位时为米）下给出"
            "的最近点距离；intersection/collision 重叠时为 0 并以 type 区分"
        ),
        "parameters": {
            "allow_touching": bool(allow_touching),
            "allowed_pairs": pair_rules,
            "clearance_m": None if clearance_m is None else float(clearance_m),
            "tolerance_m": float(tolerance_m),
            "check_all": bool(check_all),
            "touch_tolerance_m": float(touch_tolerance_m),
            "aux_fcl_verify": bool(aux_fcl_verify),
            "engine_passes": engine_passes,
        },
        "alignment": {
            "aligned": alignment["aligned"],
            "status": alignment["status"],
            "issues": alignment["issues"],
        },
        "sources": {
            "a": [_spec_public(s) for s in a_specs],
            "b": [_spec_public(s) for s in b_specs],
        },
        "clashes": clashes,
        "allowed_touching_contacts": allowed,
        "counts": {
            "engine_results": len(raw_results),
            "clashes": len(clashes),
            "allowed_touching": len(allowed),
        },
        "issues": issues,
        "losses": losses,
        "outputs": {},
        "not_implemented": list(NOT_IMPLEMENTED),
    }
    report = sanitize(report)
    if output_path is not None:
        out = Path(output_path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(out, report)
        report["outputs"]["json_path"] = out.name
        report["outputs"]["json_sha256"] = sha256_file(out)
    if bcf_path is not None:
        bcf_info = export_clashes_bcf(clashes, bcf_path, title=clash_set_name)
        report["outputs"]["bcf_path"] = bcf_info["path_name"]
        report["outputs"]["bcf_sha256"] = bcf_info["sha256"]
        report["outputs"]["bcf_topic_count"] = bcf_info["topic_count"]
    return report


# ---------------------------------------------------------------------------
# 最小 BCF 2.1 写出（zip + markup/viewpoint，无快照）
# ---------------------------------------------------------------------------

def _bcf_element(parent, tag: str, text: str | None = None, **attrs):
    element = ET.SubElement(parent, f"{{{_BCF_NS}}}{tag}", attrs)
    if text is not None:
        element.text = str(text)
    return element


def _bcf_coord(parent, tag: str, xyz) -> None:
    node = _bcf_element(parent, tag)
    _bcf_element(node, "X", f"{float(xyz[0]):.6f}")
    _bcf_element(node, "Y", f"{float(xyz[1]):.6f}")
    _bcf_element(node, "Z", f"{float(xyz[2]):.6f}")


def export_clashes_bcf(clashes, output_path, *, title: str = "coordination-clashes") -> dict:
    """把碰撞结果写为最小 BCF 2.1 zip（markup + viewpoint，无快照图）。

    每个碰撞一个 Topic，viewpoint.bcfv 的 Selection 含双 GlobalId，
    Camera 指向 p1。仅承诺结构可解析（zip/XML/GUID 齐全），不承诺
    任何第三方查看器认证兼容；快照与评论不在本子集内。
    """
    ET.register_namespace("", _BCF_NS)
    ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")
    out = Path(output_path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    project_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"tenderblueprint-bcf:{title}"))
    created = utc_now()

    project_info = ET.Element(
        f"{{{_BCF_NS}}}ProjectInfo",
        {
            f"{{http://www.w3.org/2001/XMLSchema-instance}}schemaLocation": (
                "http://www.open-buildingsmart.org/bcf/2.1 project.xsd"
            )
        },
    )
    project_node = _bcf_element(project_info, "Project", ProjectId=project_id)
    _bcf_element(project_node, "Name", title)

    entries: dict[str, bytes] = {
        "bcf.version": b"2.1\n",
        "project.bcfp": ET.tostring(project_info, encoding="utf-8", xml_declaration=True),
    }
    topic_count = 0
    for clash in clashes or []:
        a_gid = str(clash.get("a_global_id") or "")
        b_gid = str(clash.get("b_global_id") or "")
        topic_guid = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"{title}|{a_gid}|{b_gid}|{clash.get('type')}|{clash.get('distance')}",
            )
        )
        viewpoint_guid = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"{topic_guid}|viewpoint")
        )
        a_label = f"{clash.get('a_ifc_class')}/{clash.get('a_name')}"
        b_label = f"{clash.get('b_ifc_class')}/{clash.get('b_name')}"
        # 每 Topic 独立 markup.bcf 置于 <topic-guid>/ 目录（BCF 2.1 布局）
        markup = ET.Element(
            f"{{{_BCF_NS}}}Markup",
            {
                f"{{http://www.w3.org/2001/XMLSchema-instance}}schemaLocation": (
                    "http://www.open-buildingsmart.org/bcf/2.1 markup.xsd"
                )
            },
        )
        _bcf_element(markup, "Header")
        topic = _bcf_element(
            markup,
            "Topic",
            Guid=topic_guid,
            TopicType="Clash",
            TopicStatus="Open",
        )
        _bcf_element(topic, "Title", f"{a_label} and {b_label}")
        _bcf_element(
            topic,
            "Description",
            f"mode={clash.get('mode')} type={clash.get('type')} "
            f"distance={clash.get('distance')} a={a_gid} b={b_gid}",
        )
        _bcf_element(topic, "CreationDate", created)
        _bcf_element(topic, "CreationAuthor", "TenderBlueprint")
        viewpoints = _bcf_element(topic, "ViewPoints")
        _bcf_element(viewpoints, "ViewPoint", Guid=viewpoint_guid)
        topic_count += 1

        info = ET.Element(f"{{{_BCF_NS}}}VisualizationInfo", {"Guid": viewpoint_guid})
        components = _bcf_element(info, "Components")
        selection = _bcf_element(components, "Selection")
        if a_gid:
            _bcf_element(selection, "Component", IfcGuid=a_gid)
        if b_gid and b_gid != a_gid:
            _bcf_element(selection, "Component", IfcGuid=b_gid)
        camera = _bcf_element(info, "Camera")
        setup = _bcf_element(camera, "CameraSetup")
        perspective = _bcf_element(setup, "PerspectiveCamera")
        p1 = clash.get("p1") or [0.0, 0.0, 0.0]
        _bcf_coord(perspective, "CameraPosition", p1)
        _bcf_coord(perspective, "CameraDirection", [0.0, 0.0, -1.0])
        _bcf_coord(perspective, "CameraUpVector", [0.0, 1.0, 0.0])
        _bcf_element(perspective, "AspectRatio", "1.0")
        _bcf_element(perspective, "FieldOfView", "60.0")
        entries[f"{topic_guid}/viewpoint.bcfv"] = ET.tostring(
            info, encoding="utf-8", xml_declaration=True
        )
        entries[f"{topic_guid}/markup.bcf"] = ET.tostring(
            markup, encoding="utf-8", xml_declaration=True
        )
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries.items()):
            archive.writestr(name, data)
    return {
        "path_name": out.name,
        "sha256": sha256_file(out),
        "topic_count": topic_count,
        "entries": sorted(entries),
        "subset": "BCF 2.1 minimal: bcf.version/project.bcfp/<topic>/{markup.bcf,viewpoint.bcfv}; no snapshot",
    }


# ---------------------------------------------------------------------------
# 净高（clearance 预筛 + 竖直射线网格）
# ---------------------------------------------------------------------------

def _vertical_z_at(entry: dict, x: float, y: float, np_module):
    """竖直射线与单构件三角网的交点 z 列表（XY 投影重心的面）。"""
    import numpy as np

    verts = entry["verts"]
    faces = entry["faces"]
    if len(faces) == 0:
        return []
    tri = verts[faces]  # (m,3,3)
    x0, y0 = tri[:, 0, 0], tri[:, 0, 1]
    x1, y1 = tri[:, 1, 0], tri[:, 1, 1]
    x2, y2 = tri[:, 2, 0], tri[:, 2, 1]
    denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    mask = np.abs(denom) > 1e-12
    if not mask.any():
        return []
    tri2 = tri[mask]
    denom2 = denom[mask]
    u = ((tri2[:, 1, 1] - tri2[:, 2, 1]) * (x - tri2[:, 2, 0])
         + (tri2[:, 2, 0] - tri2[:, 1, 0]) * (y - tri2[:, 2, 1])) / denom2
    v = ((tri2[:, 2, 1] - tri2[:, 0, 1]) * (x - tri2[:, 2, 0])
         + (tri2[:, 0, 0] - tri2[:, 2, 0]) * (y - tri2[:, 2, 1])) / denom2
    w = 1.0 - u - v
    inside = (u >= -1e-9) & (v >= -1e-9) & (w >= -1e-9)
    if not inside.any():
        return []
    tri3 = tri2[inside]
    # R1.6：u、v、w 分别对应顶点 0、1、2，须按序加权。
    z = u[inside] * tri3[:, 0, 2] + v[inside] * tri3[:, 1, 2] + w[inside] * tri3[:, 2, 2]
    return [float(v) for v in z]


def check_net_height(
    sources,
    *,
    region: dict,
    grid_step_m: float,
    min_height_m: float,
    floor_global_ids=None,
    floor_z_m: float | None = None,
    prescreen_clearance_m: float | None = None,
    require_aligned: bool = True,
    origin_tolerance_m: float = 0.001,
) -> dict:
    """竖直射线网格净高检查（阈值/步长全部由调用方给出）。

    净高口径：网格点竖直向上至首个上方三角面的距离（减 floor 参考面）。
    floor_z_m 与 floor_global_ids 二选一（后者取楼板顶面交点、按点变化）。
    clearance 仅作可选预筛信息给出（最近点三维距离），与净高不可互换：
    例如风管近梁 1mm 时 clearance=0.001m，但梁底净高仍可为 2.2m。
    """
    require_bim()
    specs = _normalize_sources(sources)
    alignment = check_model_alignment(
        [s["path"] for s in specs], origin_tolerance_m=origin_tolerance_m
    )
    alignment["sources"] = [
        dict(a, discipline=s["discipline"])
        for a, s in zip(alignment["sources"], specs)
    ]
    if require_aligned:
        _require_aligned(alignment)
    if floor_global_ids is None and floor_z_m is None:
        raise ModelError(
            "invalid_floor_reference",
            "必须给出 floor_global_ids（楼板构件）或 floor_z_m（参考标高）之一",
        )
    step = _f(grid_step_m)
    minimum = _f(min_height_m)
    if step is None or step <= 0:
        raise ModelError("invalid_grid_step", "grid_step_m 必须为正数")
    if minimum is None or minimum < 0:
        raise ModelError("invalid_min_height", "min_height_m 必须是非负数")
    try:
        x_min = float(region["x_min_m"])
        x_max = float(region["x_max_m"])
        y_min = float(region["y_min_m"])
        y_max = float(region["y_max_m"])
    except Exception as exc:
        raise ModelError(
            "invalid_region",
            "region 必须含数值字段 x_min_m/x_max_m/y_min_m/y_max_m",
            {"error": str(exc)},
        ) from exc
    if x_max < x_min or y_max < y_min:
        raise ModelError("invalid_region", "region 上限不得小于下限")

    import numpy as np

    groups = _triangulate(specs)
    entries: list[dict] = []
    for group in groups:
        for entry in group["entries"]:
            verts = entry["verts"]
            entry["bounds_min"] = [float(v) for v in verts.min(axis=0)] if len(verts) else None
            entry["bounds_max"] = [float(v) for v in verts.max(axis=0)] if len(verts) else None
            entries.append(entry)
    floor_ids = set(floor_global_ids or [])
    floor_entries = {e["ifc_global_id"]: e for e in entries if e["ifc_global_id"] in floor_ids}
    missing_floor = sorted(floor_ids - set(floor_entries))
    # 候选构件按_xy 包络预筛（与 region 相交才参与射线）。
    def _in_region(entry) -> bool:
        bmin, bmax = entry["bounds_min"], entry["bounds_max"]
        if bmin is None:
            return False
        return not (bmax[0] < x_min or bmin[0] > x_max or bmax[1] < y_min or bmin[1] > y_max)

    overhead_candidates = [
        e for e in entries if _in_region(e) and e["ifc_global_id"] not in floor_ids
    ]
    floor_candidates = [e for e in floor_entries.values() if _in_region(e)] if floor_ids else []

    nx = int(math.floor((x_max - x_min) / step + 1e-9)) + 1
    ny = int(math.floor((y_max - y_min) / step + 1e-9)) + 1
    xs = [x_min + i * step for i in range(nx)]
    ys = [y_min + i * step for i in range(ny)]

    flagged: list[dict] = []
    pair_agg: dict[tuple, dict] = {}
    stats = {
        "grid_points": nx * ny,
        "cells_with_overhead": 0,
        "cells_open_above": 0,
        "cells_below_min": 0,
        "cells_floor_missing": 0,
    }
    eps = 1e-7
    for x in xs:
        for y in ys:
            if floor_ids:
                best_floor_z = None
                best_floor_gid = None
                for entry in floor_candidates:
                    hits = _vertical_z_at(entry, x, y, np)
                    if hits:
                        z_top = max(hits)
                        if best_floor_z is None or z_top > best_floor_z:
                            best_floor_z = z_top
                            best_floor_gid = entry["ifc_global_id"]
                if best_floor_z is None:
                    stats["cells_floor_missing"] += 1
                    continue
                floor_z = best_floor_z
                floor_gid = best_floor_gid
            else:
                floor_z = float(floor_z_m)
                floor_gid = None
            best_over = None  # (z, entry)
            for entry in overhead_candidates:
                hits = [z for z in _vertical_z_at(entry, x, y, np) if z > floor_z + eps]
                if hits:
                    z_low = min(hits)
                    if best_over is None or z_low < best_over[0]:
                        best_over = (z_low, entry)
            if best_over is None:
                stats["cells_open_above"] += 1
                continue
            stats["cells_with_overhead"] += 1
            overhead_z, overhead_entry = best_over
            headroom = overhead_z - floor_z
            if headroom < minimum:
                stats["cells_below_min"] += 1
                cell = {
                    "x_m": float(x),
                    "y_m": float(y),
                    "floor_z_m": float(floor_z),
                    "overhead_z_m": float(overhead_z),
                    "headroom_m": float(headroom),
                    "floor_global_id": floor_gid,
                    "overhead_global_id": overhead_entry["ifc_global_id"],
                    "overhead_class": overhead_entry["element_type"],
                    "overhead_name": overhead_entry["name"],
                    "below_min_height": True,
                }
                flagged.append(cell)
                key = (overhead_entry["ifc_global_id"], floor_gid, float(floor_z))
                agg = pair_agg.setdefault(
                    key,
                    {
                        "overhead_global_id": overhead_entry["ifc_global_id"],
                        "overhead_class": overhead_entry["element_type"],
                        "overhead_name": overhead_entry["name"],
                        "floor_global_id": floor_gid,
                        "floor_z_m": float(floor_z),
                        "cell_count": 0,
                        "min_headroom_m": None,
                    },
                )
                agg["cell_count"] += 1
                agg["min_headroom_m"] = (
                    float(headroom)
                    if agg["min_headroom_m"] is None
                    else min(agg["min_headroom_m"], float(headroom))
                )

    prescreen = None
    losses: list[str] = []
    if prescreen_clearance_m is not None:
        if len(specs) >= 2:
            try:
                pre = run_clash_detection(
                    [specs[0]["path"]],
                    [s["path"] for s in specs[1:]],
                    mode="clearance",
                    clearance_m=float(prescreen_clearance_m),
                    clash_set_name="net-height-prescreen",
                    require_aligned=False,
                )
                pairs = [
                    {
                        "a_global_id": r["a_global_id"],
                        "b_global_id": r["b_global_id"],
                        "a_ifc_class": r["a_ifc_class"],
                        "b_ifc_class": r["b_ifc_class"],
                        "type": r["type"],
                        "distance": r["distance"],
                    }
                    for r in (pre["clashes"] + pre["allowed_touching_contacts"])
                ]
                prescreen = {
                    "clearance_m": float(prescreen_clearance_m),
                    "pair_count": len(pairs),
                    "pairs": pairs,
                    "candidate_global_ids": sorted(
                        {p["a_global_id"] for p in pairs} | {p["b_global_id"] for p in pairs}
                    ),
                    "semantics": "预筛为跨源最近点三维距离，仅作候选提示，不决定净高格元",
                }
            except ModelError as exc:
                losses.append(f"prescreen_unavailable: {exc.code}: {exc}")
                prescreen = {"clearance_m": float(prescreen_clearance_m), "error": str(exc)}
        else:
            losses.append("prescreen_skipped_single_source: 单源不做跨源 clearance 预筛")
            prescreen = {"clearance_m": float(prescreen_clearance_m), "skipped": True}
    losses.append(
        "clearance不等于净高: clearance 是 mesh 间三维最短距离，净高是竖直射线距离，数值不可互换"
    )
    issues: list[dict] = []
    if missing_floor:
        issues.append(
            _issue(
                "floor_global_id_not_found",
                "error",
                f"floor_global_ids 中未找到构件: {missing_floor}",
                global_ids=missing_floor,
            )
        )
    pairs_sorted = sorted(
        pair_agg.values(), key=lambda p: (p["overhead_global_id"] or "", p["floor_global_id"] or "")
    )
    status = "failed" if issues else ("issues_found" if flagged else "passed")
    if stats["cells_floor_missing"]:
        status = "partial" if not issues else status
    return sanitize(
        {
            "scope": "bim_net_height",
            "status": status,
            "generated_at": utc_now(),
            "parameters": {
                "region": {
                    "x_min_m": x_min,
                    "x_max_m": x_max,
                    "y_min_m": y_min,
                    "y_max_m": y_max,
                },
                "grid_step_m": float(step),
                "min_height_m": float(minimum),
                "floor_global_ids": sorted(floor_ids) if floor_ids else None,
                "floor_z_m": None if floor_z_m is None else float(floor_z_m),
                "grid_nx": nx,
                "grid_ny": ny,
            },
            "headroom_semantics": "竖直向上首个三角面交点 z 减 floor 参考面 z",
            "clearance_semantics": "三维 mesh 最短距离；与净高不可互换",
            "prescreen": prescreen,
            "cells_below_min": flagged,
            "pairs": pairs_sorted,
            "counts": stats,
            "min_headroom_m": min((c["headroom_m"] for c in flagged), default=None),
            "issues": issues,
            "losses": losses,
            "sources": [_spec_public(s) for s in specs],
            "alignment": {"aligned": alignment["aligned"], "issues": alignment["issues"]},
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )


# ---------------------------------------------------------------------------
# 构件量与清单映射候选
# ---------------------------------------------------------------------------

def _validate_mapping_rules(rules) -> list[dict]:
    if isinstance(rules, dict):
        rules = rules.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ModelError("invalid_mapping_rule", "映射规则必须是非空列表")
    normalized = []
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ModelError("invalid_mapping_rule", f"rules[{idx}] 必须是 dict")
        ifc_class = rule.get("ifc_class")
        quantity = rule.get("quantity") or {}
        if not ifc_class or not str(ifc_class).strip():
            raise ModelError("invalid_mapping_rule", f"rules[{idx}] 缺少 ifc_class")
        if not isinstance(quantity, dict) or quantity.get("kind") not in (
            "qto",
            "count",
            "mesh_volume",
            "mesh_area",
        ):
            raise ModelError(
                "invalid_mapping_rule",
                f"rules[{idx}].quantity.kind 必须为 qto/count/mesh_volume/mesh_area",
            )
        if quantity["kind"] == "qto" and not quantity.get("name"):
            raise ModelError("invalid_mapping_rule", f"rules[{idx}] qto 量缺少 name")
        normalized.append(
            {
                "rule_id": str(rule.get("rule_id") or f"rule-{idx}"),
                "ifc_class": str(ifc_class),
                "condition": rule.get("condition") or {},
                "quantity": dict(quantity),
                "boq_code": str(rule.get("boq_code") or ""),
                "project_feature": str(rule.get("project_feature") or ""),
                "unit": str(rule.get("unit") or ""),
            }
        )
    return normalized


def load_boq_mapping(path) -> list[dict]:
    """读取清单映射 JSON（{"rules":[...]} 或 [...]），校验后返回规则列表。"""
    p = Path(path).expanduser()
    if not p.is_file():
        raise ModelError("source_missing", f"映射文件不存在: {p.name}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ModelError(
            "mapping_invalid", f"映射 JSON 无法读取: {p.name}", {"error": str(exc)}
        ) from exc
    return _validate_mapping_rules(data)


def _property_value(element: dict, dotted: str):
    props = element.get("properties") or {}
    for section in ("instance", "type"):
        psets = props.get(section) or {}
        if "." in dotted:
            pset_name, prop_name = dotted.split(".", 1)
            if isinstance(psets.get(pset_name), dict) and prop_name in psets[pset_name]:
                return psets[pset_name][prop_name]
    return None


def _rule_matches(rule: dict, element: dict, selector_gids: set | None) -> bool:
    if element.get("element_type") != rule["ifc_class"]:
        return False
    condition = rule.get("condition") or {}
    if not isinstance(condition, dict):
        return False
    if "selector" in condition and selector_gids is not None:
        if element.get("ifc_global_id") not in selector_gids:
            return False
    if "name" in condition and (element.get("name") or "") != str(condition["name"]):
        return False
    if "name_contains" in condition and str(condition["name_contains"]) not in (
        element.get("name") or ""
    ):
        return False
    if "name_prefix" in condition and not (element.get("name") or "").startswith(
        str(condition["name_prefix"])
    ):
        return False
    props = condition.get("property") or {}
    if isinstance(props, dict):
        for key, expected in props.items():
            if str(_property_value(element, str(key))) != str(expected):
                return False
    quantities = condition.get("quantity_present") or []
    element_quantities = element.get("quantities") or {}
    for wanted in quantities if isinstance(quantities, list) else [quantities]:
        if not any(k == wanted or k.endswith("." + str(wanted)) for k in element_quantities):
            return False
    return True


def compute_quantities(sources, mapping_rules, *, require_aligned: bool = True) -> dict:
    """按映射规则计算模型量：Qto 具名量 > 选择器 COUNT > 网格量。

    每条规则按 kind 取量（qto 须具名且可换算；count 为选择器命中的
    构件数、逐构件记 1；mesh_* 取 Phase 13 三角网格统计）。同 GlobalId
    跨源重复只计一次（首源为准并登记重复）。全部结果为模型量，
    ``is_boq_quantity`` 恒 False——清单量须按招标清单计量规则另行复核。
    """
    require_bim()
    specs = _normalize_sources(sources)
    alignment = check_model_alignment([s["path"] for s in specs])
    alignment["sources"] = [
        dict(a, discipline=s["discipline"])
        for a, s in zip(alignment["sources"], specs)
    ]
    if require_aligned:
        _require_aligned(alignment)
    rules = _validate_mapping_rules(mapping_rules)

    import ifcopenshell
    import ifcopenshell.util.selector as selector_util

    # R3.1：选择器按 (source_idx, query) 分别缓存。旧实现按源合并
    # 全部 query 的 gid 并集，不同 query 共用同一集合造成串扰。
    selector_cache: dict[tuple[int, str], set] = {}
    selector_errors: dict[int, str] = {}
    used_selectors = [
        str((r.get("condition") or {}).get("selector"))
        for r in rules
        if isinstance(r.get("condition"), dict) and r["condition"].get("selector")
    ]
    models = [ifcopenshell.open(str(s["path"].expanduser().resolve())) for s in specs]

    def _selector_gids(source_idx: int, query: str) -> set:
        key = (source_idx, query)
        if key in selector_cache:
            return selector_cache[key]
        gids: set = set()
        try:
            for entity in selector_util.filter_elements(models[source_idx], query):
                gid = ifc_global_id(entity)
                if gid:
                    gids.add(gid)
        except Exception as exc:
            selector_errors[source_idx] = f"selector_failed {query}: {exc}"
        selector_cache[key] = gids
        return gids

    selector_gids_by_source: dict[int, set] = {}
    for idx in range(len(models)):
        merged: set = set()
        for query in used_selectors:
            merged |= _selector_gids(idx, query)
        selector_gids_by_source[idx] = merged

    seen_gids: dict[str, str] = {}
    element_records: list[dict] = []
    issues: list[dict] = []
    for idx, message in sorted(selector_errors.items()):
        issues.append(
            _issue(
                "selector_failed",
                "error",
                f"源 {specs[idx]['label']} 选择器求值失败: {message}",
                source_label=specs[idx]["label"],
            )
        )
    unmapped: list[dict] = []
    unresolved: list[dict] = []
    per_rule: dict[str, dict] = {
        r["rule_id"]: {
            "rule_id": r["rule_id"],
            "ifc_class": r["ifc_class"],
            "condition": r["condition"],
            "quantity": r["quantity"],
            "boq_code": r["boq_code"],
            "project_feature": r["project_feature"],
            "unit": r["unit"],
            "element_global_ids": [],
            "element_count": 0,
            "total_value": 0.0,
            "quantity_source_counts": {},
            "is_model_quantity_only": False,
            "is_boq_quantity": False,
        }
        for r in rules
    }

    for idx, spec in enumerate(specs):
        elements_report = extract_ifc_elements(spec["path"])
        geometry_report = extract_ifc_geometry(spec["path"])
        mesh_by_gid = {
            e["ifc_global_id"]: e
            for e in geometry_report["elements"]
            if e.get("ifc_global_id")
        }
        for element in elements_report["elements"]:
            if element.get("element_type") in SPATIAL_RANK:
                continue
            gid = element.get("ifc_global_id") or ""
            if not gid:
                issues.append(
                    _issue(
                        "missing_global_id",
                        "error",
                        f"构件缺少 GlobalId，无法去重计数: {element.get('name')}",
                        element_id=element.get("element_id"),
                    )
                )
                continue
            if gid in seen_gids:
                issues.append(
                    _issue(
                        "duplicate_global_id_counted_once",
                        "warning",
                        f"GlobalId 重复出现，只计一次（首次来源 {seen_gids[gid]}，重复来源 {spec['label']}）",
                        global_id=gid,
                        source_labels=[seen_gids[gid], spec["label"]],
                    )
                )
                continue
            seen_gids[gid] = spec["label"]
            matched = [
                r
                for r in rules
                if _rule_matches(r, element, selector_gids_by_source.get(idx))
            ]
            if not matched:
                unmapped.append(
                    {
                        "ifc_global_id": gid,
                        "element_type": element.get("element_type"),
                        "name": element.get("name"),
                        "discipline": spec["discipline"],
                    }
                )
                continue
            rule = matched[0]
            if len(matched) > 1:
                issues.append(
                    _issue(
                        "multiple_mapping_rules_match",
                        "warning",
                        f"构件 {gid} 命中多条规则 {[r['rule_id'] for r in matched]}，取首条 {rule['rule_id']}",
                        global_id=gid,
                        rule_ids=[r["rule_id"] for r in matched],
                    )
                )
            kind = rule["quantity"]["kind"]
            value = None
            quantity_unit = None
            source_kind = None
            error_msg = None
            unit_mismatch = False
            if idx in selector_errors and (rule.get("condition") or {}).get("selector"):
                error_msg = selector_errors[idx]
            elif kind == "qto":
                wanted = str(rule["quantity"]["name"])
                quantities = element.get("quantities") or {}
                hits = [
                    q
                    for full, q in quantities.items()
                    if full == wanted or full.endswith("." + wanted)
                ]
                if not hits:
                    error_msg = f"qto_missing: {wanted}"
                elif hits[0].get("converted_value") is None:
                    error_msg = f"qto_unit_not_convertible: {wanted}"
                else:
                    value = float(hits[0]["converted_value"])
                    quantity_unit = hits[0].get("converted_unit")
                    source_kind = "qto"
                    if rule["unit"] and quantity_unit and rule["unit"] != quantity_unit:
                        unit_mismatch = True
                        error_msg = (
                            f"unit_mismatch: 映射单位 {rule['unit']} != Qto 换算单位 {quantity_unit}"
                        )
            elif kind == "count":
                value = 1.0
                quantity_unit = rule["unit"] or "count"
                source_kind = "selector_count"
            elif kind in ("mesh_volume", "mesh_area"):
                mesh = mesh_by_gid.get(gid)
                if mesh is None:
                    error_msg = f"mesh_missing: {gid}"
                else:
                    value = float(mesh["volume"] if kind == "mesh_volume" else mesh["surface_area"])
                    # R3.1：单位未知时不硬编码 m2/m3——网格在文件单位
                    # 下计算，标注 unknown 并由 rule 单位比对判 mismatch。
                    quantity_unit = mesh.get("unit") or "unknown"
                    source_kind = kind
                    if rule["unit"] and quantity_unit != "unknown" and rule["unit"] != quantity_unit:
                        unit_mismatch = True
                        error_msg = (
                            f"unit_mismatch: 映射单位 {rule['unit']} != 网格单位 {quantity_unit}"
                        )
            record = {
                "ifc_global_id": gid,
                "element_type": element.get("element_type"),
                "name": element.get("name"),
                "discipline": spec["discipline"],
                "source_label": spec["label"],
                "rule_id": rule["rule_id"],
                "boq_code": rule["boq_code"],
                "project_feature": rule["project_feature"],
                "mapping_unit": rule["unit"],
                "quantity_source": source_kind,
                "value": value,
                "quantity_unit": quantity_unit,
                "is_model_quantity": True,
                "is_boq_quantity": False,
                "resolved": error_msg is None and value is not None,
            }
            if record["resolved"]:
                agg = per_rule[rule["rule_id"]]
                agg["element_global_ids"].append(gid)
                agg["total_value"] = float(agg["total_value"]) + float(value)
                agg["quantity_source_counts"][source_kind] = (
                    agg["quantity_source_counts"].get(source_kind, 0) + 1
                )
                if source_kind in ("mesh_volume", "mesh_area"):
                    agg["is_model_quantity_only"] = True
                element_records.append(record)
            else:
                unresolved.append({**record, "error": error_msg})
                issues.append(
                    _issue(
                        "quantity_unresolved",
                        "error",
                        f"构件 {gid}（{rule['rule_id']}）量无法解析: {error_msg}",
                        global_id=gid,
                        rule_id=rule["rule_id"],
                        unit_mismatch=unit_mismatch,
                    )
                )
    for agg in per_rule.values():
        agg["element_global_ids"] = sorted(agg["element_global_ids"])
        agg["element_count"] = len(agg["element_global_ids"])
    if unmapped:
        issues.append(
            _issue(
                "unmapped_elements",
                "warning",
                f"{len(unmapped)} 个物理构件未命中任何映射规则",
                global_ids=[u["ifc_global_id"] for u in unmapped],
            )
        )
    status = "failed" if any(i["severity"] == "error" for i in issues) else "passed"
    if unmapped and status == "passed":
        status = "partial"
    return sanitize(
        {
            "scope": "bim_quantity_boq_mapping",
            "status": status,
            "generated_at": utc_now(),
            "alignment": {"aligned": alignment["aligned"], "issues": alignment["issues"]},
            "rules": rules,
            "by_rule": [per_rule[r["rule_id"]] for r in rules],
            "elements": element_records,
            "unresolved": unresolved,
            "unmapped_elements": unmapped,
            "issues": issues,
            "losses": [
                "quantities_are_model_quantities: Qto/选择器计数/网格量均为模型量，"
                "清单量须按清单计量规则复核后另行确定，本结果不冒充清单量"
            ],
            "sources": [_spec_public(s) for s in specs],
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )


# ---------------------------------------------------------------------------
# 版本差异（ifcdiff + 类计数 + Qto 增量）
# ---------------------------------------------------------------------------

def compare_ifc_versions(
    old_source,
    new_source,
    *,
    relationships=None,
    require_aligned: bool = True,
) -> dict:
    """按 GlobalId 做新旧版本差异（薄封装 ifcdiff）。

    报告含增/删/改集合、按类计数、Qto（换算值）增量汇总；同名同类
    的删+增对登记 ``possible_global_id_regenerated`` 告警（候选而非
    确认，须人工核对名称/几何后决定）。DeepDiff 仅用于改动构件的
    属性增量路径摘要，缺失时显式记 loss。
    """
    require_bim()
    ifcdiff_module = _require_module("ifcdiff", "ifcdiff", "比较 IFC 版本")
    import ifcopenshell

    old_spec = _normalize_sources([old_source], name="old_source")[0]
    new_spec = _normalize_sources([new_source], name="new_source")[0]
    alignment = check_model_alignment([old_spec["path"], new_spec["path"]])
    if require_aligned:
        _require_aligned(alignment)
    allowed_relationships = {
        "geometry",
        "attributes",
        "type",
        "property",
        "container",
        "aggregate",
        "classification",
    }
    rels = list(relationships) if relationships else ["attributes", "geometry", "property"]
    bad = [r for r in rels if r not in allowed_relationships]
    if bad:
        raise ModelError(
            "invalid_relationship",
            f"不支持的差异关系类型: {bad}，期望 {sorted(allowed_relationships)}",
        )
    old_model = ifcopenshell.open(str(old_spec["path"].expanduser().resolve()))
    new_model = ifcopenshell.open(str(new_spec["path"].expanduser().resolve()))
    differ = ifcdiff_module.IfcDiff(old_model, new_model, rels)
    differ.diff()
    added = sorted(str(g) for g in differ.added_elements)
    deleted = sorted(str(g) for g in differ.deleted_elements)
    changed_register = sanitize(dict(differ.change_register))
    changed = sorted(changed_register.keys())

    old_elements = extract_ifc_elements(old_spec["path"])["elements"]
    new_elements = extract_ifc_elements(new_spec["path"])["elements"]
    old_by_gid = {e["ifc_global_id"]: e for e in old_elements if e.get("ifc_global_id")}
    new_by_gid = {e["ifc_global_id"]: e for e in new_elements if e.get("ifc_global_id")}

    by_class: dict[str, dict] = {}

    def _bucket(cls: str) -> dict:
        return by_class.setdefault(
            cls, {"added": 0, "deleted": 0, "changed": 0, "unchanged": 0}
        )

    for gid in added:
        cls = (new_by_gid.get(gid) or {}).get("element_type") or "unknown"
        _bucket(cls)["added"] += 1
    for gid in deleted:
        cls = (old_by_gid.get(gid) or {}).get("element_type") or "unknown"
        _bucket(cls)["deleted"] += 1
    for gid in changed:
        cls = (new_by_gid.get(gid) or old_by_gid.get(gid) or {}).get("element_type") or "unknown"
        _bucket(cls)["changed"] += 1
    common = (set(old_by_gid) & set(new_by_gid)) - set(changed)
    for gid in common:
        cls = (new_by_gid.get(gid) or {}).get("element_type") or "unknown"
        _bucket(cls)["unchanged"] += 1

    # Qto 增量（换算值口径；仅对两侧均可换算的量计数值差）
    qto_totals: dict[tuple, dict] = {}
    qto_rows: list[dict] = []
    union_gids = sorted(set(old_by_gid) | set(new_by_gid))
    for gid in union_gids:
        old_el = old_by_gid.get(gid) or {}
        new_el = new_by_gid.get(gid) or {}
        cls = new_el.get("element_type") or old_el.get("element_type") or "unknown"
        old_q = old_el.get("quantities") or {}
        new_q = new_el.get("quantities") or {}
        for qname in sorted(set(old_q) | set(new_q)):
            old_val = (old_q.get(qname) or {}).get("converted_value")
            new_val = (new_q.get(qname) or {}).get("converted_value")
            unit = (new_q.get(qname) or old_q.get(qname) or {}).get("converted_unit")
            if old_val is not None:
                key = (cls, qname, unit)
                bucket = qto_totals.setdefault(
                    key, {"element_type": cls, "quantity": qname, "unit": unit, "old_total": 0.0, "new_total": 0.0}
                )
                bucket["old_total"] += float(old_val)
            if new_val is not None:
                key = (cls, qname, unit)
                bucket = qto_totals.setdefault(
                    key, {"element_type": cls, "quantity": qname, "unit": unit, "old_total": 0.0, "new_total": 0.0}
                )
                bucket["new_total"] += float(new_val)
            if old_val != new_val and (old_val is not None or new_val is not None):
                qto_rows.append(
                    {
                        "ifc_global_id": gid,
                        "element_type": cls,
                        "quantity": qname,
                        "unit": unit,
                        "old_value": old_val,
                        "new_value": new_val,
                        "delta": None
                        if old_val is None or new_val is None
                        else float(new_val) - float(old_val),
                    }
                )
    for bucket in qto_totals.values():
        bucket["delta"] = float(bucket["new_total"]) - float(bucket["old_total"])

    issues: list[dict] = []
    regen_candidates = []
    for gid_del in deleted:
        old_el = old_by_gid.get(gid_del) or {}
        for gid_add in added:
            new_el = new_by_gid.get(gid_add) or {}
            if (
                old_el.get("element_type") == new_el.get("element_type")
                and old_el.get("name")
                and old_el.get("name") == new_el.get("name")
            ):
                regen_candidates.append(
                    {
                        "deleted_global_id": gid_del,
                        "added_global_id": gid_add,
                        "element_type": old_el.get("element_type"),
                        "name": old_el.get("name"),
                    }
                )
    if regen_candidates:
        issues.append(
            _issue(
                "possible_global_id_regenerated",
                "warning",
                "疑似 GlobalId 被重新生成（同名同类构件一删一增），"
                "按 GlobalId 的差异会误报为删除+新增，须人工核对后决定是否更新映射",
                candidates=regen_candidates,
            )
        )

    losses: list[str] = []
    property_summaries: list[dict] = []
    try:
        from deepdiff import DeepDiff
    except Exception as exc:
        losses.append(f"deepdiff_missing: 属性差异路径摘要不可用（{exc}）")
        DeepDiff = None  # type: ignore[assignment]
    if DeepDiff is not None:
        for gid in changed:
            old_el = old_by_gid.get(gid)
            new_el = new_by_gid.get(gid)
            if old_el is None or new_el is None:
                continue
            diff = DeepDiff(
                sanitize(old_el.get("properties") or {}),
                sanitize(new_el.get("properties") or {}),
                ignore_order=True,
            )
            if diff:
                property_summaries.append(
                    {
                        "ifc_global_id": gid,
                        "element_type": new_el.get("element_type"),
                        "name": new_el.get("name"),
                        "deepdiff_categories": sorted(str(k) for k in diff.keys()),
                        "changed_paths": sorted(
                            str(p) for cat in diff.values() for p in (cat.keys() if isinstance(cat, dict) else [])
                        )[:20],
                    }
                )
    return sanitize(
        {
            "scope": "bim_version_diff",
            "status": "issues_found" if regen_candidates else "passed",
            "generated_at": utc_now(),
            "relationships": rels,
            "alignment": {"aligned": alignment["aligned"], "issues": alignment["issues"]},
            "old_source": _spec_public(old_spec),
            "new_source": _spec_public(new_spec),
            "added_global_ids": added,
            "deleted_global_ids": deleted,
            "changed_global_ids": changed,
            "change_register": changed_register,
            "counts": {
                "added": len(added),
                "deleted": len(deleted),
                "changed": len(changed),
                "common": len(set(old_by_gid) & set(new_by_gid)),
            },
            "by_class": by_class,
            "qto_totals": sorted(
                qto_totals.values(),
                key=lambda b: (b["element_type"], b["quantity"], str(b["unit"])),
            ),
            "qto_deltas": qto_rows,
            "property_change_summaries": property_summaries,
            "possible_global_id_regenerated": regen_candidates,
            "issues": issues,
            "losses": losses,
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )


# ---------------------------------------------------------------------------
# 4D（外部映射 + CPM 时间窗，不侵入 CPM 内核）
# ---------------------------------------------------------------------------

def _coerce_activities(activities) -> list[Activity]:
    if activities is None or (isinstance(activities, (list, tuple)) and not activities):
        raise ModelError("invalid_activities", "活动列表不得为空")
    coerced: list[Activity] = []
    for item in activities:
        if isinstance(item, Activity):
            coerced.append(item)
        elif isinstance(item, dict):
            preds = []
            for dep in item.get("predecessors") or ():
                if isinstance(dep, Dependency):
                    preds.append(dep)
                elif isinstance(dep, dict):
                    preds.append(
                        Dependency(
                            predecessor_id=str(dep["predecessor_id"]),
                            type=DependencyType(dep.get("type") or dep.get("relationship") or "FS"),
                            lag=int(dep.get("lag") or 0),
                        )
                    )
                else:
                    preds.append(Dependency(predecessor_id=str(dep)))
            coerced.append(
                Activity(
                    id=str(item["id"]),
                    duration=int(item["duration"]),
                    name=str(item.get("name") or ""),
                    predecessors=tuple(preds),
                    milestone=bool(item.get("milestone") or False),
                )
            )
        else:
            raise ModelError(
                "invalid_activities",
                f"活动无法识别的类型: {type(item).__name__}（须为 CPM Activity 或 dict）",
            )
    return coerced


def _normalize_4d_mapping(mapping) -> dict[str, dict]:
    if isinstance(mapping, (str, Path)):
        p = Path(mapping).expanduser()
        if not p.is_file():
            raise ModelError("source_missing", f"4D 映射文件不存在: {p.name}")
        try:
            mapping = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ModelError(
                "mapping_invalid", f"4D 映射 JSON 无法读取: {p.name}", {"error": str(exc)}
            ) from exc
    normalized: dict[str, dict] = {}
    if isinstance(mapping, list):
        for entry in mapping:
            if not isinstance(entry, dict) or not entry.get("activity_id"):
                raise ModelError("invalid_4d_mapping", "列表形式的映射每项须含 activity_id")
            normalized[str(entry["activity_id"])] = {
                "global_ids": [str(g) for g in (entry.get("global_ids") or [])],
                "mode": str(entry.get("mode") or "active"),
            }
        return normalized
    if not isinstance(mapping, dict):
        raise ModelError("invalid_4d_mapping", "4D 映射须为 dict 或列表")
    for activity_id, entry in mapping.items():
        if isinstance(entry, dict):
            normalized[str(activity_id)] = {
                "global_ids": [str(g) for g in (entry.get("global_ids") or [])],
                "mode": str(entry.get("mode") or "active"),
            }
        elif isinstance(entry, (list, tuple)):
            normalized[str(activity_id)] = {
                "global_ids": [str(g) for g in entry],
                "mode": "active",
            }
        else:
            raise ModelError(
                "invalid_4d_mapping",
                f"活动 {activity_id} 的映射值须为 dict 或 GlobalId 列表",
            )
    return normalized


def map_4d_activities(
    activities,
    mapping,
    *,
    known_global_ids=None,
    sources=None,
) -> dict:
    """用 planning.cpm 计算时间窗（不改 CPM 内核），给出逐时刻可见构件集。

    映射形态：``{activity_id: {"global_ids": [...], "mode": ...}}``
    （activity_id 即现有 CPM Activity.id）。mode：active=活动窗内
    [ES,EF) 可见；from_start=ES 起一直可见；until_finish=EF 前可见
    （临时设施）。未映射活动、映射指向未知活动/未知 GlobalId、同一
    GlobalId 映射多活动均显式登记，不静默丢弃。
    """
    coerced = _coerce_activities(activities)
    try:
        cpm_result = compute_cpm(coerced)
    except CPMError as exc:
        raise ModelError(exc.code, str(exc), {"details": exc.details}) from exc
    normalized = _normalize_4d_mapping(mapping)
    activity_ids = {a.id for a in coerced}

    known: set | None = None
    losses: list[str] = []
    if known_global_ids is not None:
        known = {str(g) for g in known_global_ids}
    if sources is not None:
        require_bim()
        derived: set = set()
        for spec in _normalize_sources(sources):
            report = extract_ifc_elements(spec["path"])
            for element in report["elements"]:
                if element.get("element_type") not in SPATIAL_RANK and element.get(
                    "ifc_global_id"
                ):
                    derived.add(str(element["ifc_global_id"]))
        known = derived if known is None else (known | derived)
    if known is None:
        losses.append("known_global_ids_not_checked: 未提供已知 GlobalId 集合，跳过未知构件校验")

    issues: list[dict] = []
    valid_modes = {"active", "from_start", "until_finish"}
    windows: dict[str, dict] = {}
    gid_to_activities: dict[str, list[str]] = {}
    for activity_id, entry in normalized.items():
        if activity_id not in activity_ids:
            issues.append(
                _issue(
                    "mapping_for_unknown_activity",
                    "error",
                    f"4D 映射引用未知活动: {activity_id}",
                    activity_id=activity_id,
                )
            )
            continue
        times = cpm_result.activities[activity_id]
        mode = entry["mode"]
        if mode not in valid_modes:
            issues.append(
                _issue(
                    "invalid_4d_mode",
                    "error",
                    f"活动 {activity_id} 的 mode 不支持: {mode!r}，期望 {sorted(valid_modes)}",
                    activity_id=activity_id,
                )
            )
            continue
        for gid in entry["global_ids"]:
            gid_to_activities.setdefault(gid, []).append(activity_id)
            if known is not None and gid not in known:
                issues.append(
                    _issue(
                        "unknown_global_id",
                        "error",
                        f"活动 {activity_id} 映射的 GlobalId 不在已知模型中: {gid}",
                        activity_id=activity_id,
                        global_id=gid,
                    )
                )
        windows[activity_id] = {
            "activity_id": activity_id,
            "es": times.es,
            "ef": times.ef,
            "ls": times.ls,
            "lf": times.lf,
            "total_float": times.total_float,
            "critical": times.critical,
            "mode": mode,
            "global_ids": sorted(entry["global_ids"]),
        }
    for activity_id in sorted(activity_ids):
        if activity_id not in normalized:
            issues.append(
                _issue(
                    "unmapped_activity",
                    "warning",
                    f"活动未做 4D 映射: {activity_id}",
                    activity_id=activity_id,
                )
            )
    conflicts = []
    for gid, aids in sorted(gid_to_activities.items()):
        if len(set(aids)) > 1:
            conflicts.append({"global_id": gid, "activity_ids": sorted(set(aids))})
            issues.append(
                _issue(
                    "global_id_mapped_to_multiple_activities",
                    "warning",
                    f"GlobalId 被多个活动映射: {gid} -> {sorted(set(aids))}",
                    global_id=gid,
                    activity_ids=sorted(set(aids)),
                )
            )

    def _visible(entry: dict, t: int) -> bool:
        if entry["mode"] == "active":
            return entry["es"] <= t < entry["ef"]
        if entry["mode"] == "from_start":
            return t >= entry["es"]
        return t < entry["ef"]  # until_finish

    timeline = []
    for t in range(cpm_result.project_duration):
        visible: set = set()
        for entry in windows.values():
            if _visible(entry, t):
                visible.update(entry["global_ids"])
        timeline.append({"time": t, "visible_global_ids": sorted(visible)})
    status = "failed" if any(i["severity"] == "error" for i in issues) else (
        "partial" if issues else "passed"
    )
    return sanitize(
        {
            "scope": "bim_4d_mapping",
            "status": status,
            "generated_at": utc_now(),
            "cpm": {
                "project_duration": cpm_result.project_duration,
                "critical_activities": cpm_result.critical_activities,
                "activities": {
                    aid: times.as_dict() for aid, times in cpm_result.activities.items()
                },
            },
            "activity_windows": windows,
            "timeline": timeline,
            "conflicts": conflicts,
            "unmapped_activity_ids": sorted(
                a for a in activity_ids if a not in normalized
            ),
            "issues": issues,
            "losses": losses,
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )


# ---------------------------------------------------------------------------
# 轻量化三投影 SVG（复用三角化、无 GPU）
# ---------------------------------------------------------------------------

def render_coordination_svg(
    sources,
    *,
    projection: str = "top",
    clash_global_ids=None,
    discipline_colors: dict | None = None,
    output_path=None,
    width_px: int = 1200,
    height_px: int = 800,
    max_faces: int = 500000,
    require_aligned: bool = True,
    origin_tolerance_m: float = 0.001,
) -> dict:
    """多源三角面正投影 SVG：顶（top）/正（front）/左（left）。

    填充色按专业，碰撞构件（clash_global_ids）红色覆盖；深度按三角面
    质心深度排序绘制（近似遮挡）。正交投影、无尺寸标注、无 GPU、
    SVG 自包含（无外部引用/图片）。
    """
    require_bim()
    if projection not in _PROJECTIONS:
        raise ModelError(
            "invalid_projection",
            f"不支持的投影类型: {projection!r}，期望 {list(_PROJECTIONS)}",
        )
    specs = _normalize_sources(sources)
    alignment = check_model_alignment(
        [s["path"] for s in specs], origin_tolerance_m=origin_tolerance_m
    )
    alignment["sources"] = [
        dict(a, discipline=s["discipline"])
        for a, s in zip(alignment["sources"], specs)
    ]
    if require_aligned:
        _require_aligned(alignment)
    clash_ids = {str(g) for g in (clash_global_ids or [])}

    groups = _triangulate(specs)
    disciplines: list[str] = []
    for spec in specs:
        if spec["discipline"] not in disciplines:
            disciplines.append(spec["discipline"])
    colors = dict(discipline_colors or {})
    for idx, discipline in enumerate(disciplines):
        colors.setdefault(discipline, _DEFAULT_PALETTE[idx % len(_DEFAULT_PALETTE)])

    # 收集投影三角面：(depth_sort_key, h1,v1,h2,v2,h3,v3, fill, entry)
    triangles: list[dict] = []
    total_faces = 0
    drawn_elements = 0
    all_h: list[float] = []
    all_v: list[float] = []
    for group in groups:
        for entry in group["entries"]:
            drawn_elements += 1
            verts = entry["verts"]
            gid = entry["ifc_global_id"] or ""
            fill = "#e5383b" if gid in clash_ids else colors[entry["discipline"]]
            for face in entry["faces"]:
                total_faces += 1
                if total_faces > max_faces:
                    raise ModelError(
                        "too_many_triangles",
                        f"三角面总数超过上限 {max_faces}，请按 include 范围缩小源或提高 max_faces",
                        {"max_faces": max_faces},
                    )
                tri = verts[list(face)]
                xs, ys, zs = tri[:, 0], tri[:, 1], tri[:, 2]
                if projection == "top":
                    hs, vs, depth = xs, ys, float(zs.mean())
                    sort_key = depth  # 低面先画（远端），高面后画（近端）
                elif projection == "front":
                    hs, vs, depth = xs, zs, float(ys.mean())
                    sort_key = -depth  # y 大者为远端，先画
                else:  # left：水平轴为 y，纵轴为 z，深度为 x
                    hs, vs, depth = ys, zs, float(xs.mean())
                    sort_key = -depth
                triangles.append(
                    {
                        "sort": sort_key,
                        "h": [float(v) for v in hs],
                        "v": [float(v) for v in vs],
                        "fill": fill,
                        "gid": gid,
                        "class": entry["element_type"],
                        "name": entry["name"],
                    }
                )
                all_h.extend(float(v) for v in hs)
                all_v.extend(float(v) for v in vs)
    if not triangles:
        raise ModelError("no_triangulated_elements", "没有可投影的三角面")
    h_min, h_max = min(all_h), max(all_h)
    v_min, v_max = min(all_v), max(all_v)
    header = 56
    margin = 24
    plot_w = float(width_px)
    plot_h = max(1.0, float(height_px) - header - margin)
    span_h = max(h_max - h_min, 1e-9)
    span_v = max(v_max - v_min, 1e-9)
    scale = min((plot_w - 2 * margin) / span_h, plot_h / span_v)
    origin_x = margin
    origin_y = header + plot_h  # v 轴向上，翻转至 SVG 向下坐标

    def _sx(h: float) -> float:
        return origin_x + (h - h_min) * scale

    def _sy(v: float) -> float:
        return origin_y - (v - v_min) * scale

    triangles.sort(key=lambda t: t["sort"])
    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(width_px)}" '
        f'height="{int(height_px)}" viewBox="0 0 {int(width_px)} {int(height_px)}">'
    )
    title = f"BIM coordination {projection} projection (orthographic, mesh)"
    parts.append(f"<title>{_xml_escape(title)}</title>")
    parts.append(
        f'<text x="12" y="22" font-size="16" font-family="sans-serif">'
        f"{_xml_escape(title)}</text>"
    )
    legend_x = 12
    for discipline in disciplines:
        parts.append(
            f'<rect x="{legend_x}" y="30" width="12" height="12" '
            f'fill="{_xml_escape(colors[discipline])}"/>'
            f'<text x="{legend_x + 16}" y="40" font-size="12" font-family="sans-serif">'
            f"{_xml_escape(discipline)}</text>"
        )
        legend_x += 16 + 8 + len(discipline) * 8 + 16
    if clash_ids:
        parts.append(
            f'<rect x="{legend_x}" y="30" width="12" height="12" fill="#e5383b"/>'
            f'<text x="{legend_x + 16}" y="40" font-size="12" font-family="sans-serif">clash</text>'
        )
    for tri in triangles:
        points = " ".join(
            f"{_sx(h):.2f},{_sy(v):.2f}" for h, v in zip(tri["h"], tri["v"])
        )
        parts.append(
            f'<polygon points="{points}" fill="{_xml_escape(tri["fill"])}" '
            f'stroke="rgba(0,0,0,0.25)" stroke-width="0.3"/>'
        )
    parts.append("</svg>")
    svg_text = "\n".join(parts) + "\n"
    from ._common import sha256_bytes

    svg_sha = sha256_bytes(svg_text.encode("utf-8"))
    if output_path is not None:
        out = Path(output_path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out, svg_text)
    return sanitize(
        {
            "scope": "bim_coordination_svg",
            "status": "rendered",
            "projection": projection,
            "svg": svg_text,
            "svg_sha256": svg_sha,
            "generated_at": utc_now(),
            "disciplines": disciplines,
            "discipline_colors": colors,
            "clash_global_ids": sorted(clash_ids),
            "bounds": {
                "h_min": float(h_min),
                "h_max": float(h_max),
                "v_min": float(v_min),
                "v_max": float(v_max),
                "unit": "m" if all(
                    s.get("unit_declared") for s in alignment["sources"] if s.get("loaded")
                ) else "unknown_file_units",
            },
            "counts": {
                "elements": drawn_elements,
                "triangles": len(triangles),
                "clash_elements_drawn": sum(
                    1 for g in groups for e in g["entries"] if e["ifc_global_id"] in clash_ids
                ),
            },
            "alignment": {"aligned": alignment["aligned"], "issues": alignment["issues"]},
            "losses": [
                "orthographic_filled_mesh_only: 填充三角面正投影，无尺寸/标高标注，不得冒充施工图",
                "painter_depth_sort_by_centroid: 按面质心深度排序，非精确隐藏面剔除",
            ],
            "not_implemented": list(NOT_IMPLEMENTED),
        }
    )
