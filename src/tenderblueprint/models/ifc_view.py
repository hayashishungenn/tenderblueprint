"""IFC 平面/剖面 SVG 视图（Phase 13，无 GPU）。

使用 ifcopenshell.draw 生成线图 SVG：绘图后端为 CPU 的 HLR（隐藏线消除）+
SVG 序列化，不引入 VTK/OpenGL。SVG 只是线图（无尺寸标注），不得冒充带标注的
施工图。剖切设置写入 model-view.clipping 并如实区分后端实际生效项与仅记录的请求项：
- floorplan：draw.main 在 auto_floorplan 时以 section-height-from-storeys 剖切；
- section：draw.main 的 auto_section（storey 派生剖切面，后端未报告确切高度）；
- elevation：auto_elevation 正投影。
调用方传入的 clipping.height_m 本版本无法传递给 draw.main，登记
custom_height_applied=false 并记 loss，不假装已按该高度剖切。

实测（0.9.0.post1）：cells=True 的单元合并路径在合成模型上触发上游
AttributeError，故默认 cells=False（线条直出），并登记 loss。

include_entities 约束为显式选择：按 GlobalId 或类名选实例，实际实例过滤经
geom.iterator(include=[...]) 传入 draw.main；draw_settings.include_entities
同步写为所选实例的类名集合（便于追溯），不以空字符串表示"全部"。
"""

from __future__ import annotations

import re
from pathlib import Path

from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    atomic_write_text,
    load_state,
    utc_now,
)
from ._common import (
    DEFAULT_MAX_MODEL_BYTES,
    ModelError,
    ensure_source_registered,
    ifc_global_id,
    require_bim,
    sanitize,
    sha256_bytes,
    sha256_file,
    stable_hash_id,
    upsert_registry,
)
from .ifc_source import _load_source

__all__ = [
    "NOT_IMPLEMENTED",
    "PROJECTIONS",
    "render_ifc_view",
    "render_ifc_view_in_project",
    "verify_output_sha256",
]

NOT_IMPLEMENTED = [
    "custom_section_height_m",  # draw.main 不暴露自定义剖切高度（见模块docstring）
    "dimension_annotations_in_svg",  # SVG 无尺寸/标高标注
    "perspective_camera_rendering",  # 仅轴测无关的正投影平面/剖面/立面线图
    "draw_cells_merging",  # cells=True 上游在本机版本触发错误，默认直出线条
]

PROJECTIONS = ("floorplan", "section", "elevation")


def verify_output_sha256(view_record: dict, svg_path: Path) -> bool:
    """复算文件 sha256 并与视图记录中的 output_sha256 比对（资产失效检测）。"""
    expected = view_record.get("output_sha256")
    if not expected or not Path(svg_path).is_file():
        return False
    return sha256_file(Path(svg_path)) == expected


def _select_instances(model, include_global_ids, include_classes):
    products = [
        p for p in model.by_type("IfcProduct") if getattr(p, "Representation", None)
    ]
    losses = []
    if include_global_ids:
        selected = []
        unknown = []
        for gid in include_global_ids:
            try:
                entity = model.by_guid(gid)
            except Exception:
                unknown.append(gid)
                continue
            if getattr(entity, "Representation", None) is None:
                unknown.append(gid)
                continue
            selected.append(entity)
        if unknown:
            raise ModelError(
                "unknown_global_id",
                f"include_global_ids 中未找到（或无几何表示）: {unknown}",
                {"unknown_global_ids": unknown},
            )
        return selected, losses
    if include_classes:
        classes = [c.strip() for c in include_classes if str(c).strip()]
        if not classes:
            raise ModelError("invalid_include_classes", "include_classes 不能为空列表")
        selected = []
        seen = set()
        for cls in classes:
            try:
                found = model.by_type(cls)
            except Exception as exc:
                raise ModelError(
                    "invalid_include_classes", f"未知 IFC 类: {cls}", {"error": str(exc)}
                ) from exc
            for entity in found:
                if getattr(entity, "Representation", None) is None:
                    continue
                if entity.id() not in seen:
                    seen.add(entity.id())
                    selected.append(entity)
        return selected, losses
    selected = [p for p in products if not p.is_a("IfcOpeningElement")]
    if len(selected) != len(products):
        losses.append(
            "opening_elements_excluded_by_default: 洞口虚设体默认不参与绘图，显式 include_global_ids 可纳入"
        )
    return selected, losses


def render_ifc_view(
    source,
    model_id: str | None = None,
    revision_id: str | None = None,
    project_dir: Path | None = None,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
    projection: str = "floorplan",
    include_global_ids: list[str] | None = None,
    include_classes: list[str] | None = None,
    clipping: dict | None = None,
    width_mm: float = 420.0,
    height_mm: float = 297.0,
    scale: float = 0.01,
    output_path: Path | None = None,
) -> dict:
    """生成单张 SVG 线图并返回 model-view 兼容记录与 SVG 文本。

    output_path 给定时把 SVG 原子写入该文件（纯函数模式，路径由调用方负责）；
    记录 output_path 仅存文件名，项目版包装会改写为项目相对路径。
    """
    require_bim()
    if projection not in PROJECTIONS:
        raise ModelError(
            "invalid_projection",
            f"不支持的投影类型: {projection}，期望 {list(PROJECTIONS)}",
        )
    import ifcopenshell.draw
    import ifcopenshell.geom
    import ifcopenshell.ifcopenshell_wrapper as wrapper

    if isinstance(source, (str, Path)):
        model, record = _load_source(source, project_dir=project_dir, max_bytes=max_bytes)
        model_id = model_id or record["model_id"]
        revision_id = revision_id or record["revision_id"]
    else:
        if not hasattr(source, "by_type"):
            raise ModelError("invalid_source", "source 必须是 IFC 路径或 ifcopenshell file 对象")
        if not model_id or not revision_id:
            raise ModelError(
                "model_id_required",
                "传入已打开的 IFC 对象时必须显式给出 model_id 与 revision_id",
            )
        model = source

    instances, select_losses = _select_instances(model, include_global_ids, include_classes)
    if not instances:
        raise ModelError("no_renderable_elements", "没有可渲染的带几何表示的构件")
    objects = []
    missing_gid_count = 0
    for entity in instances:
        gid = ifc_global_id(entity)
        if gid:
            objects.append(gid)
        else:
            missing_gid_count += 1
            objects.append(f"#{entity.id()}")

    geom_settings = ifcopenshell.geom.settings(ELEMENT_HIERARCHY=True)
    geom_settings.set("dimensionality", wrapper.SURFACES_AND_SOLIDS)
    geom_settings.set("iterator-output", wrapper.NATIVE)
    geom_settings.set("apply-default-materials", True)
    geom_settings.set("use-world-coords", True)
    iterator = ifcopenshell.geom.iterator(geom_settings, model, include=instances)

    selected_classes = sorted({e.is_a() for e in instances})
    draw_settings = ifcopenshell.draw.draw_settings(
        width=float(width_mm),
        height=float(height_mm),
        scale=float(scale),
        auto_floorplan=projection in ("floorplan", "section"),
        auto_section=projection == "section",
        auto_elevation=projection == "elevation",
        cells=False,
        include_entities=",".join(selected_classes),
    )
    try:
        data = ifcopenshell.draw.main(draw_settings, [model], iterators=[iterator])
    except Exception as exc:
        raise ModelError(
            "render_failed", f"ifcopenshell.draw 渲染失败: {exc}", {"error": str(exc)}
        ) from exc
    svg_bytes = data if isinstance(data, (bytes, bytearray)) else str(data).encode("utf-8")
    svg_text = bytes(svg_bytes).decode("utf-8", errors="replace")
    # 归一化尾换行，使 atomic_write_text 落盘字节与 output_sha256 严格一致。
    if not svg_text.endswith("\n"):
        svg_text += "\n"
    svg_bytes = svg_text.encode("utf-8")
    if "<svg" not in svg_text:
        raise ModelError("render_failed", "渲染输出不包含 <svg> 根元素")
    svg_sha = sha256_bytes(bytes(svg_bytes))

    requested = dict(clipping or {})
    clipping_record = {
        "projection": projection,
        "backend": "ifcopenshell.draw",
        "has_gpu": False,
        "cells_merging": False,
        "auto_floorplan": projection in ("floorplan", "section"),
        "auto_section": projection == "section",
        "auto_elevation": projection == "elevation",
        "section_height_from_storeys": projection in ("floorplan", "section"),
        "requested": requested,
    }
    losses = list(select_losses)
    if "height_m" in requested:
        clipping_record["custom_height_applied"] = False
        losses.append(
            "custom_clipping_height_not_applied: draw.main 不支持自定义剖切高度，已按后端 storey 派生剖切记录，原请求保留在 requested"
        )
    if missing_gid_count:
        losses.append(f"instances_without_global_id: {missing_gid_count} 个实例无 GlobalId，以 native id 标记")
    losses.append("svg_line_drawing_only: 无尺寸/标高标注，不得冒充施工图")
    losses.append("draw_cells_disabled: cells=False 直出线条（cells=True 上游在本机版本报错）")

    root_match = re.search(r"<svg\b[^>]*>", svg_text)
    root_tag = root_match.group(0) if root_match else ""
    def _attr(name):
        m = re.search(rf'\b{name}="([^"]*)"', root_tag)
        return m.group(1) if m else None

    view_id = stable_hash_id(
        "view",
        f"{model_id}|{revision_id}|{projection}|{sorted(objects)}|{requested}|{width_mm}x{height_mm}@{scale}",
    )
    view_record = {
        "view_id": view_id,
        "model_id": model_id,
        "revision_id": revision_id,
        "camera": {
            "projection": projection,
            "backend": "ifcopenshell.draw (CPU HLR + SVG)",
            "has_gpu": False,
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "scale": float(scale),
            "include_entities": selected_classes,
        },
        "clipping": clipping_record,
        "style": "svg_line",
        "objects": objects,
        "output_sha256": svg_sha,
        "status": "rendered",
        # 扩展事实：
        "svg_path_count": svg_text.count("<path"),
        "svg_group_count": svg_text.count("<g"),
        "svg_root_width": _attr("width"),
        "svg_root_height": _attr("height"),
        "svg_view_box": _attr("viewBox"),
        "generated_at": utc_now(),
    }
    if output_path is not None:
        out = Path(output_path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out, svg_text)
        view_record["output_path"] = out.name
    errors = validate_document(view_record, "model_view")
    if errors:
        raise ModelError(
            "schema_invalid", "视图记录未通过 model-view schema", {"errors": errors}
        )
    return sanitize({
        "view": view_record,
        "svg": svg_text,
        "svg_sha256": svg_sha,
        "losses": losses,
        "not_implemented": list(NOT_IMPLEMENTED),
    })


def render_ifc_view_in_project(
    project_dir: Path,
    relative_path: str,
    projection: str = "floorplan",
    include_global_ids: list[str] | None = None,
    include_classes: list[str] | None = None,
    clipping: dict | None = None,
    width_mm: float = 420.0,
    height_mm: float = 297.0,
    scale: float = 0.01,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
) -> dict:
    """项目版视图：SVG 写 assets/model/<view_id>.svg，登记 data/model_views.json。

    报告（不含 SVG 全文）写 analysis/model/view-<view_id>.json。
    """
    root = Path(project_dir).expanduser().resolve()
    with ProjectLock(root, purpose="ifc-view"):
        load_state(root)
        model, record = _load_source(relative_path, project_dir=root, max_bytes=max_bytes)
        ensure_source_registered(root, record)
        result = render_ifc_view(
            model,
            model_id=record["model_id"],
            revision_id=record["revision_id"],
            projection=projection,
            include_global_ids=include_global_ids,
            include_classes=include_classes,
            clipping=clipping,
            width_mm=width_mm,
            height_mm=height_mm,
            scale=scale,
        )
        view_record = result["view"]
        svg_path = root / "assets" / "model" / f"{view_record['view_id']}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(svg_path, result["svg"])
        view_record["output_path"] = svg_path.relative_to(root).as_posix()
        # 文件落盘后复算哈希，确保记录与资产一致（不一致直接报错，不写登记）。
        if not verify_output_sha256(view_record, svg_path):
            raise ModelError("asset_hash_mismatch", "视图 SVG 落盘后哈希不一致，拒绝登记")
        upsert_registry(root, "model_views.json", [view_record], "view_id")
        report = dict(result)
        report.pop("svg", None)
        atomic_write_json(root / "analysis" / "model" / f"view-{view_record['view_id']}.json", report)
        return result
