"""DXF 原生输出（ezdxf，Phase 11）。

从施工平面/分区/线段/矩形/文字数据结构写 DXF（ezdxf，MIT）：
图层、颜色、单位（mm，$INSUNITS=4）、文字样式；写出前后均以
``ezdxf`` audit 作为 fail-closed 检查，审计有错误即拒绝落盘。

计量语义沿用 ``ingest/drawings.py``：仅头部单位不足以计量，
``measurement_allowed=false`` 直到有标定证据（见 ADR-0049）。
示意坐标不得冒充精确计量。
"""

from __future__ import annotations

import math
import os
from pathlib import Path

__all__ = ["DxfNativeError", "write_dxf", "inspect_dxf", "scale_unverified"]

SUPPORTED_ENTITY_TYPES = ("line", "lwpolyline", "rectangle", "circle", "arc", "text", "point", "zone")

# 与 ingest/drawings.py 的 _SCALE_UNVERIFIED 同形（保持语义一致）
def scale_unverified() -> dict:
    return {"status": "unverified", "units_source": "header", "measurement_allowed": False}


class DxfNativeError(ValueError):
    """DXF 原生输出输入无效/审计失败/后端缺失。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _require_backend():
    try:
        import ezdxf  # noqa: F401
    except ImportError as exc:
        raise DxfNativeError(
            "backend_missing", f"ezdxf 未安装，无法生成 DXF: {exc}"
        ) from exc
    return ezdxf


def _finite(value, label: str, index: int) -> float:
    if isinstance(value, bool) or value is None:
        raise DxfNativeError("invalid_entity", f"entities[{index}] {label} 必须为有限数值: {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise DxfNativeError("invalid_entity", f"entities[{index}] {label} 必须为有限数值: {value!r}") from None
    if not math.isfinite(number):
        raise DxfNativeError("invalid_entity", f"entities[{index}] {label} 必须为有限数值: {value!r}")
    return number


def _point(value, label: str, index: int) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise DxfNativeError("invalid_entity", f"entities[{index}] {label} 必须为 [x, y]（可带 z）: {value!r}")
    x = _finite(value[0], f"{label}.x", index)
    y = _finite(value[1], f"{label}.y", index)
    return (x, y)


def _validate_layer_name(name, index_label: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise DxfNativeError("invalid_entity", f"{index_label} 图层名不能为空")
    if any(ch in name for ch in '<>/\\":;?*|~='):
        raise DxfNativeError("invalid_entity", f"{index_label} 图层名含 DXF 禁用字符: {name!r}")
    return name


def _validate_entities(entities) -> list[dict]:
    if not isinstance(entities, (list, tuple)) or not entities:
        raise DxfNativeError("invalid_entities", "entities 必须为非空列表")
    out = []
    for index, ent in enumerate(entities):
        if not isinstance(ent, dict):
            raise DxfNativeError("invalid_entity", f"entities[{index}] 必须为对象")
        etype = ent.get("type")
        if etype not in SUPPORTED_ENTITY_TYPES:
            raise DxfNativeError(
                "unsupported_entity_type",
                f"entities[{index}] 不支持的实体类型: {etype!r}（只支持 {'/'.join(SUPPORTED_ENTITY_TYPES)}）",
                {"index": index, "type": str(etype)},
            )
        layer = ent.get("layer")
        if layer is not None:
            _validate_layer_name(layer, f"entities[{index}]")
        color = ent.get("color")
        if color is not None and (not isinstance(color, int) or isinstance(color, bool) or not (1 <= color <= 255)):
            raise DxfNativeError("invalid_entity", f"entities[{index}] color 必须为 1-255 整数: {color!r}")
        # 按类型校验坐标/参数
        if etype == "line":
            _point(ent.get("start"), "start", index)
            _point(ent.get("end"), "end", index)
        elif etype == "lwpolyline":
            pts = ent.get("points")
            if not isinstance(pts, (list, tuple)) or len(pts) < 2:
                raise DxfNativeError("invalid_entity", f"entities[{index}] lwpolyline.points 至少 2 个点")
            for p in pts:
                _point(p, "points[]", index)
        elif etype == "rectangle":
            if ent.get("corner1") is not None or ent.get("corner2") is not None:
                _point(ent.get("corner1"), "corner1", index)
                _point(ent.get("corner2"), "corner2", index)
            elif ent.get("points"):
                for p in ent["points"]:
                    _point(p, "points[]", index)
            else:
                raise DxfNativeError("invalid_entity", f"entities[{index}] rectangle 需要 corner1/corner2 或 points")
        elif etype == "circle":
            _point(ent.get("center"), "center", index)
            radius = _finite(ent.get("radius"), "radius", index)
            if radius <= 0:
                raise DxfNativeError("invalid_entity", f"entities[{index}] radius 必须为正: {radius}")
        elif etype == "arc":
            _point(ent.get("center"), "center", index)
            if _finite(ent.get("radius"), "radius", index) <= 0:
                raise DxfNativeError("invalid_entity", f"entities[{index}] radius 必须为正")
            _finite(ent.get("start_angle", 0), "start_angle", index)
            _finite(ent.get("end_angle", 0), "end_angle", index)
        elif etype == "text":
            if not isinstance(ent.get("text"), str) or not ent["text"]:
                raise DxfNativeError("invalid_entity", f"entities[{index}] text.text 不能为空")
            _point(ent.get("insert"), "insert", index)
            height = ent.get("height", 250)
            if _finite(height, "height", index) <= 0:
                raise DxfNativeError("invalid_entity", f"entities[{index}] height 必须为正")
        elif etype == "point":
            _point(ent.get("location") or ent.get("insert") or ent.get("center"), "location", index)
        elif etype == "zone":
            # zone = 矩形分区 + 可选标签文字
            rect = ent.get("rect")
            if rect is not None:
                if not isinstance(rect, (list, tuple)) or len(rect) < 2:
                    raise DxfNativeError("invalid_entity", f"entities[{index}] zone.rect 必须为 [[x1,y1],[x2,y2]]")
                _point(rect[0], "rect[0]", index)
                _point(rect[1], "rect[1]", index)
            elif ent.get("corner1") is not None:
                _point(ent.get("corner1"), "corner1", index)
                _point(ent.get("corner2"), "corner2", index)
            else:
                raise DxfNativeError("invalid_entity", f"entities[{index}] zone 需要 rect 或 corner1/corner2")
            if ent.get("label") is not None and not isinstance(ent["label"], str):
                raise DxfNativeError("invalid_entity", f"entities[{index}] zone.label 必须为字符串")
            if ent.get("text_height") is not None and _finite(ent["text_height"], "text_height", index) <= 0:
                raise DxfNativeError("invalid_entity", f"entities[{index}] text_height 必须为正")
        out.append(ent)
    return out


def _rect_points(corner1, corner2):
    x1, y1 = corner1
    x2, y2 = corner2
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def write_dxf(entities, output_path, *, layers=None, units: str = "mm", text_style: str = "TENDER_CN", text_font: str = "simsun.ttc", measurement_allowed: bool = False, calibration_evidence: str | None = None) -> dict:
    """由实体列表生成 DXF（单位 mm），audit fail-closed，返回结构报告。

    entities: [{"type":"line","start":[x,y],"end":[x,y],"layer":...,"color":...},
               {"type":"rectangle","corner1":[...],"corner2":[...],...},
               {"type":"lwpolyline","points":[[x,y],...],"close":bool,...},
               {"type":"circle","center":[...],"radius":...,...},
               {"type":"arc","center":[...],"radius":...,"start_angle":...,"end_angle":...,...},
               {"type":"text","text":...,"insert":[x,y],"height":250,...},
               {"type":"point","location":[x,y],...},
               {"type":"zone","rect":[[x1,y1],[x2,y2]],"label":...,"layer":...}（分区：矩形+标签）]
    layers: [{"name":...,"color":7}] 额外图层定义（实体引用图层亦自动建）
    measurement_allowed/calibration_evidence: 计量许可须附标定证据，
        无证据要求计量许可显式报错；报告 scale 结构与 drawings.py 一致。
    """
    ezdxf = _require_backend()
    if units != "mm":
        raise DxfNativeError("unsupported_units", f"本切片只支持单位 mm: {units!r}")
    if measurement_allowed and not (calibration_evidence and str(calibration_evidence).strip()):
        raise DxfNativeError(
            "measurement_not_allowed",
            "measurement_allowed=true 必须提供非空 calibration_evidence（标定证据）；示意坐标不得冒充精确计量",
        )
    validated = _validate_entities(entities)

    doc = ezdxf.new(dxfversion="R2010", setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4  # mm
    doc.header["$MEASUREMENT"] = 1

    # 文字样式（仅登记字体名，不校验本机字体存在；AutoCAD 缺字体时替代显示）
    if text_style not in doc.styles:
        style = doc.styles.add(text_style, font=text_font)
    else:
        style = doc.styles.get(text_style)
    doc.header["$TEXTSTYLE"] = text_style

    # 图层：显式定义 + 实体引用自动补建
    layer_defs: dict[str, dict] = {}
    for item in layers or []:
        if not isinstance(item, dict) or not item.get("name"):
            raise DxfNativeError("invalid_layer", f"layers 项必须含 name: {item!r}")
        layer_defs[str(item["name"])] = item
    for ent in validated:
        lname = ent.get("layer")
        if lname and lname not in layer_defs:
            layer_defs[lname] = {"name": lname, "color": ent.get("color", 7)}
        if ent.get("type") == "zone":
            # zone 的标签图层缺省同区图层
            pass
    for name, spec in layer_defs.items():
        _validate_layer_name(name, "layers")
        if name in doc.layers:
            continue
        doc.layers.add(name, color=int(spec.get("color", 7)))

    msp = doc.modelspace()
    entity_count = 0
    for index, ent in enumerate(validated):
        etype = ent["type"]
        attribs: dict = {}
        if ent.get("layer"):
            attribs["layer"] = ent["layer"]
        if ent.get("color") is not None:
            attribs["color"] = int(ent["color"])

        if etype == "line":
            msp.add_line(_point(ent["start"], "start", index), _point(ent["end"], "end", index), dxfattribs=attribs)
        elif etype == "lwpolyline":
            points = [_point(p, "points[]", index) for p in ent["points"]]
            msp.add_lwpolyline(points, close=bool(ent.get("close", False)), dxfattribs=attribs)
        elif etype == "rectangle":
            if ent.get("corner1") is not None:
                points = _rect_points(_point(ent["corner1"], "corner1", index), _point(ent["corner2"], "corner2", index))
            else:
                points = [_point(p, "points[]", index) for p in ent["points"]]
            msp.add_lwpolyline(points, close=True, dxfattribs=attribs)
        elif etype == "circle":
            msp.add_circle(_point(ent["center"], "center", index), radius=float(ent["radius"]), dxfattribs=attribs)
        elif etype == "arc":
            msp.add_arc(
                _point(ent["center"], "center", index),
                radius=float(ent["radius"]),
                start_angle=float(ent.get("start_angle", 0)),
                end_angle=float(ent.get("end_angle", 360)),
                dxfattribs=attribs,
            )
        elif etype == "text":
            text_attribs = dict(attribs)
            text_attribs.setdefault("style", text_style)
            text_attribs["height"] = float(ent.get("height", 250))
            if ent.get("rotation") is not None:
                text_attribs["rotation"] = float(ent["rotation"])
            text_ent = msp.add_text(ent["text"], dxfattribs=text_attribs)
            text_ent.dxf.insert = _point(ent["insert"], "insert", index)
        elif etype == "point":
            loc = ent.get("location") or ent.get("insert") or ent.get("center")
            msp.add_point(_point(loc, "location", index), dxfattribs=attribs)
        elif etype == "zone":
            if ent.get("rect") is not None:
                c1 = _point(ent["rect"][0], "rect[0]", index)
                c2 = _point(ent["rect"][1], "rect[1]", index)
            else:
                c1 = _point(ent["corner1"], "corner1", index)
                c2 = _point(ent["corner2"], "corner2", index)
            points = _rect_points(c1, c2)
            msp.add_lwpolyline(points, close=True, dxfattribs=attribs)
            entity_count += 1
            label = ent.get("label") or ent.get("name")
            if label:
                text_attribs = dict(attribs)
                text_attribs.setdefault("style", text_style)
                text_attribs["height"] = float(ent.get("text_height", 250))
                label_ent = msp.add_text(str(label), dxfattribs=text_attribs)
                # R3.4：标签 Y 取 max_y 落于矩形左上角内侧。
                # _rect_points 顺序为 (x1,y1)(x2,y1)(x2,y2)(x1,y2)，
                # points[1][1] 是 y1（下沿），旧写法把标签放到矩形外下方。
                _max_y = max(p[1] for p in points)
                label_ent.dxf.insert = (points[0][0] + 50, _max_y - float(ent.get("text_height", 250)) - 50)
        entity_count += 1

    # 写出前审计（fail-closed）
    auditor = doc.audit()
    errors = list(getattr(auditor, "errors", []) or [])
    if errors:
        raise DxfNativeError(
            "audit_failed",
            f"DXF 审计发现 {len(errors)} 个错误，拒绝写出",
            {"error_count": len(errors)},
        )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp.dxf")
    try:
        doc.saveas(str(tmp_path))
        # 落盘复审：读回再 audit，有错误删临时文件并报错
        verify_doc = ezdxf.readfile(str(tmp_path))
        verify_auditor = verify_doc.audit()
        verify_errors = list(getattr(verify_auditor, "errors", []) or [])
        if verify_errors:
            raise DxfNativeError(
                "audit_failed",
                f"DXF 落盘复审发现 {len(verify_errors)} 个错误，拒绝交付",
                {"error_count": len(verify_errors)},
            )
        os.replace(tmp_path, output_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    report = inspect_dxf(output_path)
    # 报告侧的计量许可：DXF 文件本身不含标定证据，inspect 恒 unverified；
    # writer 在调用方给出证据时才在自身报告中标记 verified（见返回 scale_override 说明）
    if measurement_allowed:
        report["writer_scale"] = {
            "status": "verified_by_caller_evidence",
            "units_source": "header",
            "measurement_allowed": True,
            "calibration_evidence": str(calibration_evidence),
        }
    report["limitations"] = [
        "scale unverified: units from header only; measurement_allowed=false; calibration required before measuring",
        "仅支持本模块的实体类型，块/XREF/DIMENSION 等不在写入切片内",
        "文字字体 simsun.ttc 为登记名，目标 CAD 缺字体时以替代字体显示",
    ]
    return report


def _entity_record(entity) -> dict:
    dxftype = entity.dxftype()
    record: dict = {"type": dxftype, "layer": entity.dxf.layer if entity.dxf.hasattr("layer") else None}
    dxf = entity.dxf
    try:
        if dxftype == "LINE":
            record["start"] = [float(dxf.start.x), float(dxf.start.y)]
            record["end"] = [float(dxf.end.x), float(dxf.end.y)]
        elif dxftype in ("LWPOLYLINE", "POLYLINE"):
            points = []
            if dxftype == "LWPOLYLINE":
                for point in entity.get_points():
                    points.append([float(point[0]), float(point[1])])
                record["closed"] = bool(entity.closed)
            else:
                for vertex in entity.vertices:
                    points.append([float(vertex.dxf.location.x), float(vertex.dxf.location.y)])
                record["closed"] = bool(entity.is_closed)
            record["points"] = points
        elif dxftype == "CIRCLE":
            record["center"] = [float(dxf.center.x), float(dxf.center.y)]
            record["radius"] = float(dxf.radius)
        elif dxftype == "ARC":
            record["center"] = [float(dxf.center.x), float(dxf.center.y)]
            record["radius"] = float(dxf.radius)
            record["start_angle"] = float(dxf.start_angle)
            record["end_angle"] = float(dxf.end_angle)
        elif dxftype == "TEXT":
            record["text"] = entity.dxf.text
            record["insert"] = [float(dxf.insert.x), float(dxf.insert.y)]
            record["height"] = float(dxf.height)
            record["style"] = dxf.style if dxf.hasattr("style") else None
        elif dxftype == "MTEXT":
            record["text"] = entity.text
            record["insert"] = [float(dxf.insert.x), float(dxf.insert.y)]
        elif dxftype == "POINT":
            record["location"] = [float(dxf.location.x), float(dxf.location.y)]
    except Exception:
        # 单实体几何读取失败只缺该条几何字段，不整文件失败（审计已把门）
        record["geometry_error"] = True
    return record


def inspect_dxf(path) -> dict:
    """读回 DXF 结构报告：单位、图层、实体类型/数量/坐标、审计错误数。"""
    ezdxf = _require_backend()
    path = Path(path)
    if not path.exists():
        raise DxfNativeError("file_missing", f"DXF 不存在: {path}", {"path": str(path)})
    try:
        doc = ezdxf.readfile(str(path))
    except Exception as exc:
        raise DxfNativeError("invalid_dxf", f"DXF 无法解析: {path}: {exc}", {"path": str(path)}) from exc

    auditor = doc.audit()
    audit_errors = list(getattr(auditor, "errors", []) or [])
    units_code = int(doc.header.get("$INSUNITS", 0) or 0)
    units_name = "mm" if units_code == 4 else {1: "in", 2: "ft", 5: "cm", 6: "m"}.get(units_code, "unknown")

    entities = [_entity_record(e) for e in doc.modelspace()]
    by_type: dict[str, int] = {}
    layers_set: set[str] = set()
    for record in entities:
        by_type[record["type"]] = by_type.get(record["type"], 0) + 1
        if record.get("layer"):
            layers_set.add(record["layer"])
    layer_names = sorted(layer.dxf.name for layer in doc.layers)

    return {
        "path": str(path),
        "units": {"code": units_code, "name": units_name},
        "layers": layer_names,
        "entity_layers": sorted(layers_set),
        "entities": entities,
        "entity_count": len(entities),
        "entities_by_type": by_type,
        "audit_error_count": len(audit_errors),
        "scale": scale_unverified(),
    }
