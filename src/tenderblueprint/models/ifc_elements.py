"""IFC 构件与空间层级抽取（Phase 13）。

遍历 IfcProject→Site→Building→Storey→Space；构件经 ContainedInSpatialStructure
（及聚合/嵌套/填充/虚设关系）回溯空间链。读取实例 pset、类型 pset、Qto：
数量保留原值、原单位，并按数量自身单位（缺失时按项目声明单位）给出米制换算值，
任一环节缺单位都不静默改写，converted_value=None 并记录 unit_source。

输出 model-element 兼容记录：稳定 element_id、ifc_global_id、native_id、类型、
名称、空间链、properties、quantities。结构性问题（GlobalId 重复/缺失、悬空构件、
未回溯到 Project）登记为 issues（error），不抛异常吞没整批，但结果 status 明确失败。
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

from ..schema import validate_document
from ..workflow.state import ProjectLock, atomic_write_json, load_state, utc_now
from ._common import (
    DEFAULT_MAX_MODEL_BYTES,
    ModelError,
    ensure_source_registered,
    finite_float,
    ifc_global_id,
    require_bim,
    revision_id_for,
    sanitize,
    unit_symbol_and_factor,
    upsert_registry,
)
from .ifc_source import _load_source, length_unit_info

__all__ = [
    "NOT_IMPLEMENTED",
    "SPATIAL_RANK",
    "extract_ifc_elements",
    "extract_ifc_elements_in_project",
]

NOT_IMPLEMENTED = [
    "nested_assembly_decomposition_beyond_get_parent",  # 仅用 util.element.get_parent 的标准关系链
    "material_layer_quantities",  # 材料层厚度不单独计量（Phase 14）
    "type_pset_inheritance_for_ifc2x3_typedby",  # IFC2X3 类型关系形式未验证
]

SPATIAL_RANK = {
    "IfcProject": 0,
    "IfcSite": 1,
    "IfcBuilding": 2,
    "IfcBuildingStorey": 3,
    "IfcSpace": 4,
}
_SPATIAL_CLASSES = ["IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcSpace"]

_QUANTITY_META = [
    # (类名片段, 值属性, 维数, 换算单位, 种类)
    ("IfcQuantityLength", "LengthValue", 1, "m", "length"),
    ("IfcQuantityArea", "AreaValue", 2, "m2", "area"),
    ("IfcQuantityVolume", "VolumeValue", 3, "m3", "volume"),
    ("IfcQuantityCount", "CountValue", 0, "count", "count"),
    ("IfcQuantityWeight", "WeightValue", None, "kg", "weight"),
    ("IfcQuantityTime", "TimeValue", None, "s", "time"),
]


def _label(entity) -> str:
    name = getattr(entity, "Name", None) or ifc_global_id(entity) or entity.id()
    return f"{entity.is_a()}:{name}"


def _ancestor_chain(entity, get_parent) -> list:
    """返回 root→直接父级的祖先链（不含自身）。"""
    chain = []
    seen = set()
    current = entity
    while True:
        try:
            parent = get_parent(current)
        except Exception:
            break
        if parent is None or parent.id() in seen:
            break
        seen.add(parent.id())
        chain.append(parent)
        current = parent
    chain.reverse()
    return chain


def _clean_psets(raw: dict) -> dict:
    cleaned = {}
    for pset_name, props in (raw or {}).items():
        if not isinstance(props, dict):
            cleaned[str(pset_name)] = sanitize(props)
            continue
        cleaned[str(pset_name)] = {
            str(k): sanitize(v) for k, v in props.items() if k != "id"
        }
    return cleaned


def _quantity_value(quantity, attr: str):
    return finite_float(getattr(quantity, attr, None))


def _project_quantity_units(model, length_info: dict) -> dict:
    """沿用项目长度声明，独立取面积、体积声明，缺失量纲留空。"""
    projects = model.by_type("IfcProject")
    context = getattr(projects[0], "UnitsInContext", None) if projects else None
    dimensions = {"AREAUNIT": 2, "VOLUMEUNIT": 3}
    units = {}
    if length_info.get("declared"):
        units[1] = (length_info["symbol"], length_info["scale_to_m"])
    for unit in getattr(context, "Units", None) or ():
        dimension = dimensions.get(getattr(unit, "UnitType", None))
        if dimension is not None:
            units[dimension] = unit_symbol_and_factor(unit, dimension)
    return units


def _extract_quantities(entity, length_info: dict, *, project_units: dict | None = None) -> tuple[dict, list[str]]:
    if project_units is None:
        project_units = _project_quantity_units(entity.file, length_info)
    quantities: dict = {}
    losses: list[str] = []
    for rel in getattr(entity, "IsDefinedBy", None) or ():
        try:
            if not rel.is_a("IfcRelDefinesByProperties"):
                continue
            definition = rel.RelatingPropertyDefinition
            definitions = (
                list(definition.wrappedValue)
                if definition.is_a("IfcPropertySetDefinitionSet")
                else [definition]
            )
        except Exception:
            continue
        for definition in definitions:
            if not definition.is_a("IfcElementQuantity"):
                continue
            set_name = getattr(definition, "Name", None) or "Qto"
            for quantity in getattr(definition, "Quantities", None) or ():
                qname = getattr(quantity, "Name", None)
                if not qname:
                    continue
                key = f"{set_name}.{qname}"
                if quantity.is_a("IfcPhysicalComplexQuantity"):
                    sub = {}
                    for sub_q in getattr(quantity, "HasQuantities", None) or ():
                        sub_name = getattr(sub_q, "Name", None)
                        if sub_name:
                            sub[sub_name] = sanitize(getattr(sub_q, "wrappedValue", str(sub_q)))
                    quantities[key] = {
                        "value": sub,
                        "unit": None,
                        "converted_value": None,
                        "converted_unit": None,
                        "quantity_type": "complex",
                        "unit_source": "missing",
                    }
                    losses.append(f"complex_quantity_not_converted: {key}")
                    continue
                meta = next(
                    ((a, d, u, k) for cls, a, d, u, k in _QUANTITY_META if quantity.is_a(cls)),
                    None,
                )
                if meta is None:
                    losses.append(f"unknown_quantity_class: {key} ({quantity.is_a()})")
                    continue
                attr, dimension, converted_unit, kind = meta
                value = _quantity_value(quantity, attr)
                if value is None:
                    losses.append(f"quantity_value_missing: {key}")
                    continue
                unit_entity = getattr(quantity, "Unit", None)
                unit_source = "missing"
                symbol = None
                factor = None
                if unit_entity is not None:
                    symbol, factor = unit_symbol_and_factor(unit_entity, dimension or 1)
                    unit_source = "quantity"
                    if dimension == 0:
                        factor = 1.0
                        converted = value
                    elif dimension is None:
                        converted = value * factor if factor is not None else None
                    else:
                        converted = value * factor if factor is not None else None
                elif dimension == 0:
                    symbol, factor, converted = "count", 1.0, value
                    unit_source = "count"
                elif dimension in project_units:
                    symbol, factor = project_units[dimension]
                    converted = value * factor if factor is not None else None
                    unit_source = "project"
                else:
                    converted = None
                    if dimension in (1, 2, 3):
                        losses.append(f"quantity_unit_missing: {key}")
                if converted is None and unit_source in ("quantity", "project") and factor is None:
                    losses.append(f"quantity_unit_not_convertible: {key}")
                quantities[key] = {
                    "value": value,
                    "unit": symbol,
                    "converted_value": None if converted is None else sanitize(converted),
                    "converted_unit": converted_unit if converted is not None else None,
                    "quantity_type": kind,
                    "unit_source": unit_source,
                }
    return quantities, losses


def _properties(entity, get_psets, get_type) -> tuple[dict, list[str]]:
    losses = []
    try:
        instance_psets = get_psets(entity, psets_only=True, should_inherit=False)
    except Exception as exc:
        instance_psets = {}
        losses.append(f"pset_read_failed: {exc}")
    type_psets: dict = {}
    type_entity = None
    try:
        type_entity = get_type(entity)
    except Exception:
        type_entity = None
    if type_entity is not None and type_entity.id() != entity.id():
        try:
            type_psets = get_psets(type_entity, psets_only=True, should_inherit=False)
        except Exception as exc:
            losses.append(f"type_pset_read_failed: {exc}")
    properties = {
        "instance": _clean_psets(instance_psets),
        "type": _clean_psets(type_psets),
    }
    if type_entity is not None:
        properties["type_name"] = getattr(type_entity, "Name", None) or ""
        properties["type_global_id"] = ifc_global_id(type_entity)
        properties["type_element_type"] = type_entity.is_a()
    return sanitize(properties), losses


def extract_ifc_elements(
    source,
    model_id: str | None = None,
    revision_id: str | None = None,
    project_dir: Path | None = None,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """抽取空间层级与构件，返回报告（含 elements/issues/losses）。

    source 为 IFC 路径（str/Path）或已打开的 ifcopenshell file 对象；
    传文件对象时必须显式给出 model_id 与 revision_id（不虚构稳定标识来源）。
    """
    require_bim()
    import ifcopenshell.util.element as element_util

    if isinstance(source, (str, Path)):
        model, record = _load_source(
            source, project_dir=project_dir, max_bytes=max_bytes
        )
        model_id = model_id or record["model_id"]
        revision_id = revision_id or record["revision_id"]
        source_info = {
            "sha256": record.get("sha256"),
            "ifc_schema": record.get("ifc_schema"),
            "units": record.get("units"),
            "coordinate_system": record.get("coordinate_system"),
            "length_scale_to_m": record.get("length_scale_to_m"),
        }
        unit_info = length_unit_info(model)
    else:
        if not hasattr(source, "by_type"):
            raise ModelError("invalid_source", "source 必须是 IFC 路径或 ifcopenshell file 对象")
        if not model_id or not revision_id:
            raise ModelError(
                "model_id_required",
                "传入已打开的 IFC 对象时必须显式给出 model_id 与 revision_id",
            )
        model = source
        unit_info = length_unit_info(model)
        source_info = {
            "sha256": None,
            "ifc_schema": str(getattr(model, "schema", "") or ""),
            "units": unit_info["symbol"] if unit_info["declared"] else "unknown",
            "coordinate_system": "ifc-model-local",
            "length_scale_to_m": unit_info["scale_to_m"],
        }

    losses: list[str] = list(unit_info.get("losses") or [])
    project_units = _project_quantity_units(model, unit_info)

    projects = model.by_type("IfcProject")
    spatial_entities = []
    for cls in _SPATIAL_CLASSES:
        spatial_entities.extend(model.by_type(cls))
    physical = list(model.by_type("IfcElement"))
    entities = []
    seen_ids = set()
    for entity in list(projects) + spatial_entities + physical:
        if entity.id() in seen_ids:
            continue
        seen_ids.add(entity.id())
        entities.append(entity)
    # 稳定排序：先空间层级（rank、名称、native id），再其余按类型/名称/native id。
    def sort_key(ent):
        return (
            SPATIAL_RANK.get(ent.is_a(), 99),
            ent.is_a(),
            getattr(ent, "Name", None) or "",
            ent.id(),
        )

    entities.sort(key=sort_key)

    global_ids = [ifc_global_id(e) for e in entities]
    duplicate_gids = {g for g, c in Counter(g for g in global_ids if g).items() if c > 1}
    occurrence: dict[str, int] = {}
    elements = []
    issues = []
    for entity in entities:
        gid = ifc_global_id(entity)
        is_spatial = entity.is_a() in SPATIAL_RANK
        ancestors = _ancestor_chain(entity, element_util.get_parent)
        hierarchy_entities = ancestors + ([entity] if is_spatial and not entity.is_a("IfcProject") else [])
        hierarchy = [_label(a) for a in hierarchy_entities]
        # element_id：GlobalId 存在时由其派生；重复时按同组内排序加序号，保证唯一且稳定。
        base_payload = f"{model_id}|{gid or 'native:' + str(entity.id())}|{entity.is_a()}"
        element_id = "mel-" + hashlib.sha256(base_payload.encode("utf-8")).hexdigest()[:16]
        if gid in duplicate_gids:
            occ = occurrence.get(gid, 0)
            occurrence[gid] = occ + 1
            if occ:
                element_id = f"{element_id}-d{occ + 1}"
        properties, pset_losses = _properties(entity, element_util.get_psets, element_util.get_type)
        losses.extend(pset_losses)
        quantities, q_losses = _extract_quantities(entity, unit_info, project_units=project_units)
        losses.extend(q_losses)
        record_el = {
            "element_id": element_id,
            "model_id": model_id,
            "revision_id": revision_id,
            "native_id": str(entity.id()),
            "ifc_global_id": gid,
            "spatial_hierarchy": hierarchy,
            "element_type": entity.is_a(),
            "name": getattr(entity, "Name", None) or "",
            "properties": properties,
            "quantities": sanitize(quantities),
            "unit": unit_info["symbol"] if unit_info["declared"] and unit_info["symbol"] else "unknown",
            "source_status": "native",
        }
        if not gid:
            issues.append({
                "code": "missing_global_id",
                "severity": "error",
                "message": f"{entity.is_a()} {record_el['name'] or record_el['native_id']} 缺少 GlobalId",
                "object_ids": [element_id],
            })
        if not entity.is_a("IfcProject"):
            rooted = any(a.is_a("IfcProject") for a in hierarchy_entities)
            if not rooted:
                issues.append({
                    "code": "dangling_element",
                    "severity": "error",
                    "message": (
                        f"{entity.is_a()} {record_el['name'] or record_el['native_id']} "
                        "未回溯到 IfcProject（悬空构件）"
                    ),
                    "object_ids": [element_id],
                })
        errors = validate_document(record_el, "model_element")
        if errors:
            raise ModelError(
                "schema_invalid",
                f"构件记录未通过 model-element schema: {element_id}",
                {"errors": errors},
            )
        elements.append(record_el)

    for gid in sorted(duplicate_gids):
        dup_ids = [e["element_id"] for e in elements if e.get("ifc_global_id") == gid]
        issues.append({
            "code": "duplicate_global_id",
            "severity": "error",
            "message": f"GlobalId 重复: {gid}（{len(dup_ids)} 个构件）",
            "object_ids": dup_ids,
        })

    hierarchy_records = []
    for entity in list(projects) + spatial_entities:
        hierarchy_records.append({
            "element_type": entity.is_a(),
            "name": getattr(entity, "Name", None) or "",
            "ifc_global_id": ifc_global_id(entity),
            "native_id": str(entity.id()),
        })
    hierarchy_records.sort(
        key=lambda r: (SPATIAL_RANK.get(r["element_type"], 99), r["name"], r["native_id"])
    )
    has_errors = any(i["severity"] == "error" for i in issues)
    report = {
        "scope": "ifc_elements",
        "status": "failed" if has_errors else "passed",
        "model_id": model_id,
        "revision_id": revision_id,
        "generated_at": utc_now(),
        "source": source_info,
        "counts": {
            "elements": len(elements),
            "spatial": sum(1 for e in elements if e["element_type"] in SPATIAL_RANK),
            "physical": sum(1 for e in elements if e["element_type"] not in SPATIAL_RANK),
            "with_global_id": sum(1 for e in elements if e.get("ifc_global_id")),
            "with_quantities": sum(1 for e in elements if e.get("quantities")),
        },
        "spatial_hierarchy": hierarchy_records,
        "elements": elements,
        "issues": issues,
        "duplicate_global_ids": sorted(duplicate_gids),
        "dangling_element_ids": [
            oid for i in issues if i["code"] == "dangling_element" for oid in i["object_ids"]
        ],
        "losses": losses,
        "not_implemented": list(NOT_IMPLEMENTED),
    }
    return sanitize(report)


def extract_ifc_elements_in_project(
    project_dir: Path,
    relative_path: str,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """项目版抽取：持锁登记源与 revision，把构件 upsert 进 data/model_elements.json。

    详细报告写 analysis/model/elements.json。
    """
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="ifc-elements"):
        load_state(root)
        model, record = _load_source(relative_path, project_dir=root, max_bytes=max_bytes)
        ensure_source_registered(root, record)
        report = extract_ifc_elements(
            model,
            model_id=record["model_id"],
            revision_id=record["revision_id"],
        )
        upsert_registry(root, "model_elements.json", report["elements"], "element_id")
        atomic_write_json(root / "analysis" / "model" / "elements.json", report)
        return report
