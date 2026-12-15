"""DXF 图纸几何索引抽取（可选后端 ezdxf，最小生产切片）。

仅做几何索引：图层、单位头信息、范围、块定义与布局中的实体几何。
本模块不做标定：报告头中 scale 固定为 unverified，
measurement_allowed=false；只有后续图框/标定证据才能允许计量。

后端为可选依赖 ezdxf（extra: ingest）。未安装时显式抛
backend_missing，不返回空结果冒充成功。核心 ingest 流程不依赖本模块。
不支持的实体类型只登记计数（unsupported_types + notes），不解析几何，
不静默丢弃；代理对象与 XREF 块同样只登记。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import shutil
from pathlib import Path

from ..workflow.state import (
    ProjectError,
    ProjectLock,
    atomic_write_json,
    reset_project_output_directory,
    utc_now,
)

__all__ = [
    "DrawingExtractionError",
    "drawing_backend_available",
    "extract_drawings",
    "SUPPORTED_ENTITY_TYPES",
]

SUPPORTED_ENTITY_TYPES = (
    "LINE",
    "LWPOLYLINE",
    "POLYLINE",
    "CIRCLE",
    "ARC",
    "ELLIPSE",
    "TEXT",
    "MTEXT",
    "INSERT",
    "DIMENSION",
    "POINT",
    "SPLINE",
    "HATCH",
    "3DFACE",
)

_SUPPORTED_SET = frozenset(SUPPORTED_ENTITY_TYPES)

# $INSUNITS 代码到单位名称（符号形式）。0/未知一律记 unknown，不猜测。
_INSUNITS_NAMES = {
    1: "in",
    2: "ft",
    3: "mi",
    4: "mm",
    5: "cm",
    6: "m",
    7: "km",
    8: "microinch",
    9: "mil",
    10: "yd",
    11: "angstrom",
    12: "nm",
    13: "micron",
    14: "dm",
    15: "dam",
    16: "hm",
    17: "Gm",
    18: "au",
    19: "ly",
    20: "pc",
    21: "us_survey_ft",
    22: "us_survey_in",
    23: "us_survey_yd",
    24: "us_survey_mi",
}

# ezdxf 对未设置范围写出的哨兵值（1e+20 / -1e+20），量级超过真实图纸坐标。
_EXTENTS_SENTINEL = 1e19

_SCALE_UNVERIFIED = {
    "status": "unverified",
    "units_source": "header",
    "measurement_allowed": False,
}


class DrawingExtractionError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def drawing_backend_available() -> tuple[bool, str]:
    """检测 ezdxf 是否可导入，返回 (可用, 版本或原因)。"""
    try:
        import ezdxf
    except ImportError as exc:
        return False, f"未安装 ezdxf: {exc}"
    except Exception as exc:  # pragma: no cover - 导入期异常
        return False, f"ezdxf 导入失败: {exc}"
    version = getattr(ezdxf, "__version__", None) or "unknown"
    return True, str(version)


def _finite_float(value, default=None):
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _finite_int(value, default=None):
    number = _finite_float(value, None)
    if number is None:
        return default
    return int(number)


def _point(value):
    """Vec3/序列 -> {"x": float, "y": float, "z": float|None}，非有限值记 None。"""
    if value is None:
        return None
    try:
        if hasattr(value, "x") and hasattr(value, "y"):
            x, y = value.x, value.y
            z = getattr(value, "z", None)
        else:
            seq = list(value)
            x = seq[0] if len(seq) > 0 else None
            y = seq[1] if len(seq) > 1 else None
            z = seq[2] if len(seq) > 2 else None
    except Exception:
        return None
    return {"x": _finite_float(x), "y": _finite_float(y), "z": _finite_float(z)}


def _dxf(entity, name: str, default=None):
    dxf = getattr(entity, "dxf", None)
    if dxf is None:
        return default
    try:
        if dxf.hasattr(name):
            return dxf.get(name)
    except Exception:
        return default
    return default


def _sanitize(obj):
    """递归替换非有限浮点为 None，保证写入的 JSON 不含 NaN/Infinity。"""
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {key: _sanitize(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(item) for item in obj]
    return obj


def _stable_entity_id(source_id: str, layout_name: str, handle, entity_type: str, index: int) -> str:
    payload = "|".join(
        [str(source_id), str(layout_name), str(handle or ""), str(entity_type), str(index)]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"ent-{digest[:16]}"


def _safe_filename(source_id: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(source_id)).strip("._")
    return safe or "unknown"


def _bbox_record(entity, bbox_module):
    if bbox_module is None:
        return None
    try:
        extents = bbox_module.extents([entity], fast=False)
    except TypeError:
        try:
            extents = bbox_module.extents([entity])
        except Exception:
            return None
    except Exception:
        return None
    try:
        if not extents.has_data:
            return None
        min_point = _point(extents.extmin)
        max_point = _point(extents.extmax)
    except Exception:
        return None
    if min_point is None or max_point is None:
        return None
    values = [min_point["x"], min_point["y"], min_point["z"], max_point["x"], max_point["y"], max_point["z"]]
    if any(v is None for v in values):
        return None
    return {
        "min": min_point,
        "max": max_point,
        "xmin": min_point["x"],
        "ymin": min_point["y"],
        "zmin": min_point["z"],
        "xmax": max_point["x"],
        "ymax": max_point["y"],
        "zmax": max_point["z"],
    }


def _dimension_measurement(entity):
    meas = None
    getter = getattr(entity, "get_measurement", None)
    if callable(getter):
        try:
            raw = getter()
        except Exception:
            raw = None
        if isinstance(raw, bool):
            meas = None
        elif isinstance(raw, (int, float)):
            meas = _finite_float(raw)
        elif raw is not None and hasattr(raw, "x") and hasattr(raw, "y"):
            meas = _point(raw)
        elif raw is not None:
            meas = _finite_float(raw)
    if meas is None:
        actual = _dxf(entity, "actual_measurement")
        if actual is not None:
            meas = _finite_float(actual)
    return meas


def _entity_geometry(entity, entity_type: str) -> dict:
    """按实体类型抽取几何字段；不支持的类型由调用方登记，不进入这里。"""
    if entity_type == "LINE":
        return {
            "start": _point(_dxf(entity, "start")),
            "end": _point(_dxf(entity, "end")),
        }
    if entity_type == "LWPOLYLINE":
        points = []
        for raw in entity.get_points("xyb"):
            seq = list(raw)
            points.append(
                {
                    "x": _finite_float(seq[0]) if len(seq) > 0 else None,
                    "y": _finite_float(seq[1]) if len(seq) > 1 else None,
                    "bulge": _finite_float(seq[2]) if len(seq) > 2 else 0.0,
                }
            )
        return {"points": points, "closed": bool(getattr(entity, "closed", False))}
    if entity_type == "POLYLINE":
        points = []
        for vertex in getattr(entity, "vertices", []) or []:
            points.append(_point(_dxf(vertex, "location")))
        closed = None
        if hasattr(entity, "is_closed"):
            try:
                closed = bool(entity.is_closed)
            except Exception:
                closed = None
        if closed is None:
            flags = _finite_int(_dxf(entity, "flags"), 0) or 0
            closed = bool(flags & 1)
        return {"points": points, "closed": closed}
    if entity_type == "CIRCLE":
        return {
            "center": _point(_dxf(entity, "center")),
            "radius": _finite_float(_dxf(entity, "radius")),
        }
    if entity_type == "ARC":
        return {
            "center": _point(_dxf(entity, "center")),
            "radius": _finite_float(_dxf(entity, "radius")),
            "start_angle": _finite_float(_dxf(entity, "start_angle")),
            "end_angle": _finite_float(_dxf(entity, "end_angle")),
        }
    if entity_type == "ELLIPSE":
        start = _finite_float(_dxf(entity, "start_param"))
        end = _finite_float(_dxf(entity, "end_param"))
        return {
            "center": _point(_dxf(entity, "center")),
            "major_axis": _point(_dxf(entity, "major_axis")),
            "ratio": _finite_float(_dxf(entity, "ratio")),
            "start": start,
            "end": end,
            "start_param": start,
            "end_param": end,
        }
    if entity_type == "TEXT":
        return {
            "text": str(_dxf(entity, "text", "") or ""),
            "insert": _point(_dxf(entity, "insert")),
            "height": _finite_float(_dxf(entity, "height")),
            "rotation": _finite_float(_dxf(entity, "rotation"), 0.0),
        }
    if entity_type == "MTEXT":
        plain = None
        plain_getter = getattr(entity, "plain_text", None)
        if callable(plain_getter):
            try:
                plain = plain_getter()
            except Exception:
                plain = None
        if plain is None:
            plain = getattr(entity, "text", None) or _dxf(entity, "text", "")
        plain_text = str(plain or "")
        height = _finite_float(_dxf(entity, "char_height"))
        if height is None:
            height = _finite_float(_dxf(entity, "height"))
        return {
            "plain_text": plain_text,
            "text": plain_text,
            "insert": _point(_dxf(entity, "insert")),
            "height": height,
            "rotation": _finite_float(_dxf(entity, "rotation"), 0.0),
        }
    if entity_type == "INSERT":
        xscale = _finite_float(_dxf(entity, "xscale"), 1.0)
        yscale = _finite_float(_dxf(entity, "yscale"), 1.0)
        zscale = _finite_float(_dxf(entity, "zscale"), 1.0)
        block_name = str(_dxf(entity, "name", "") or "")
        return {
            "block": block_name,
            "block_name": block_name,
            "insert": _point(_dxf(entity, "insert")),
            "rotation": _finite_float(_dxf(entity, "rotation"), 0.0),
            "xscale": xscale,
            "yscale": yscale,
            "zscale": zscale,
            "scales": {"x": xscale, "y": yscale, "z": zscale},
        }
    if entity_type == "DIMENSION":
        measurement = _dimension_measurement(entity)
        dimtype_raw = _dxf(entity, "dimtype")
        dimtype = _finite_int(dimtype_raw)
        if dimtype is None and dimtype_raw is not None:
            dimtype = dimtype_raw
        return {
            "dimtype": dimtype,
            "measurement": measurement,
            "actual_measurement": copy.deepcopy(measurement),
            "text": str(_dxf(entity, "text", "") or ""),
            "defpoint": _point(_dxf(entity, "defpoint")),
        }
    if entity_type == "POINT":
        return {"location": _point(_dxf(entity, "location"))}
    if entity_type == "SPLINE":
        control_raw = _dxf(entity, "n_control_points")
        fit_raw = _dxf(entity, "n_fit_points")
        if control_raw is None:
            try:
                control_raw = len(list(entity.control_points))
            except Exception:
                control_raw = 0
        if fit_raw is None:
            try:
                fit_raw = len(list(entity.fit_points))
            except Exception:
                fit_raw = 0
        return {
            "degree": _finite_int(_dxf(entity, "degree")),
            "control_point_count": _finite_int(control_raw, 0),
            "fit_point_count": _finite_int(fit_raw, 0),
        }
    if entity_type == "HATCH":
        pattern = _dxf(entity, "pattern_name")
        try:
            path_count = len(entity.paths)
        except Exception:
            path_count = 0
        return {
            "pattern_name": str(pattern) if pattern is not None else None,
            "boundary_path_count": path_count,
        }
    if entity_type == "3DFACE":
        vertices = []
        for i in range(4):
            value = _dxf(entity, f"vtx{i}")
            if value is not None:
                vertices.append(_point(value))
        return {"vertices": vertices}
    # 调用方已按 SUPPORTED_ENTITY_TYPES 过滤，此处仅作防御
    raise ValueError(f"unsupported entity type: {entity_type}")


def _layer_flag(layer, method_name: str) -> bool:
    method = getattr(layer, method_name, None)
    if callable(method):
        try:
            return bool(method())
        except Exception:
            return False
    return False


def _layer_record(layer) -> dict:
    color = _finite_int(_dxf(layer, "color"))
    linetype = _dxf(layer, "linetype")
    return {
        "name": str(_dxf(layer, "name", "") or ""),
        "color": color,
        "linetype": str(linetype) if linetype is not None else None,
        "lineweight": _finite_int(_dxf(layer, "lineweight")),
        "frozen": _layer_flag(layer, "is_frozen"),
        "locked": _layer_flag(layer, "is_locked"),
        "off": _layer_flag(layer, "is_off"),
    }


def _block_is_xref(block_layout) -> bool:
    record = getattr(block_layout, "block_record", None)
    if record is not None:
        try:
            return bool(record.is_xref)
        except Exception:
            pass
        block_entity = getattr(record, "block", None)
        if block_entity is not None:
            try:
                return bool(block_entity.is_xref)
            except Exception:
                pass
    return False


def _block_xref_path(block_layout):
    record = getattr(block_layout, "block_record", None)
    candidates = []
    if record is not None:
        candidates.append(record)
        block_entity = getattr(record, "block", None)
        if block_entity is not None:
            candidates.append(block_entity)
    for candidate in candidates:
        path = _dxf(candidate, "xref_path")
        if path:
            return str(path)
    return None


def _block_record(block_layout) -> dict:
    try:
        entity_count = len(list(block_layout))
    except Exception:
        entity_count = 0
    return {
        "name": str(getattr(block_layout, "name", "") or ""),
        "base_point": _point(getattr(block_layout, "base_point", None)),
        "entity_count": entity_count,
        "is_xref": _block_is_xref(block_layout),
        "xref_path": _block_xref_path(block_layout),
    }


def _header_point(doc, var_name: str):
    try:
        raw = doc.header.get(var_name)
    except Exception:
        return None
    point = _point(raw)
    if point is None:
        return None
    values = [point["x"], point["y"], point["z"]]
    if any(v is None for v in values):
        return None
    # ezdxf 未设置范围时写出 1e+20 量级哨兵值，按缺失处理
    if any(abs(v) >= _EXTENTS_SENTINEL for v in values):
        return None
    return point


def _extents_record(doc):
    extmin = _header_point(doc, "$EXTMIN")
    extmax = _header_point(doc, "$EXTMAX")
    if extmin is None and extmax is None:
        return None
    return {"extmin": extmin, "extmax": extmax, "min": extmin, "max": extmax}


def _units_record(doc):
    try:
        raw = doc.header.get("$INSUNITS")
    except Exception:
        raw = None
    code = _finite_int(raw)
    if code is None or code == 0:
        name = "unknown"
    else:
        name = _INSUNITS_NAMES.get(code, "unknown")
    return code, name


def _empty_detail(source_id: str, rel_path: str, status: str) -> dict:
    code, name = None, "unknown"
    return {
        "source_id": source_id,
        "path": rel_path,
        "status": status,
        "dxfversion": None,
        "units": {"code": code, "name": name},
        "units_code": code,
        "units_name": name,
        "measurement": None,
        "extents": None,
        "scale": dict(_SCALE_UNVERIFIED),
        "layers": [],
        "blocks": [],
        "layouts": [],
        "xrefs": [],
        "unsupported_types": {},
        "entity_count": 0,
        "layer_count": 0,
        "block_count": 0,
        "notes": [],
        "errors": [],
        "entities": [],
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_drawings(
    project_dir: Path,
    sources: list[str] | None = None,
    write_report: bool = True,
    *,
    convert_dwg: bool = False,
    dwg_converter: str | Path | None = None,
    dwg_tool: str = "auto",
    dwg_commercial_license_confirmed: bool = False,
) -> dict:
    """抽取项目 DXF 的几何索引，返回报告并（可选）写入 analysis/drawings/。

    sources 为 source_id 或相对路径（如 input/plan.dxf）过滤列表；
    None 表示全部符合条件的 DXF 源。返回值含完整实体明细；
    写入的 analysis/drawings/index.json 为汇总与每源摘要（不含实体明细）。

    ``convert_dwg`` 为真时（S60.3），对索引中 ``type == "dwg"`` 的来源
    经 ``interchange.dwg_adapter`` 转换到 ``analysis/converted/dwg/``
    后按既有 DXF 管线索引；无可用转换器时显式登记
    ``dwg_conversion_unavailable`` 不崩溃。转换许可门禁与
    ``measurement_allowed=false`` 不变。
    """
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="extract-drawings"):
        available, version_or_reason = drawing_backend_available()
        if not available:
            raise DrawingExtractionError(
                "backend_missing",
                (
                    f"缺少可选后端 ezdxf，无法抽取 DXF 图纸几何（{version_or_reason}）。"
                    "请安装：pip install ezdxf 或 uv sync --extra ingest"
                ),
                {"reason": version_or_reason},
            )
        backend_version = version_or_reason
        import ezdxf

        try:
            from ezdxf import bbox as bbox_module
        except Exception:  # pragma: no cover - ezdxf 版本差异
            bbox_module = None

        index_path = root / "analysis" / "index.json"
        if not index_path.is_file():
            raise DrawingExtractionError(
                "index_missing",
                f"缺少资料索引 {index_path}，请先运行 ingest 生成索引后再抽取图纸",
                {"index_path": str(index_path)},
            )
        try:
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise DrawingExtractionError(
                "index_invalid",
                f"资料索引无法读取: {exc}",
                {"index_path": str(index_path), "error": str(exc)},
            ) from exc
        index_sources = index_data.get("sources") if isinstance(index_data, dict) else None
        if not isinstance(index_sources, list):
            raise DrawingExtractionError(
                "index_invalid",
                "资料索引缺少 sources 数组，请重新运行 ingest",
                {"index_path": str(index_path)},
            )

        wanted: set[str] | None = None
        if sources is not None:
            known_ids = {entry.get("source_id") for entry in index_sources if isinstance(entry, dict)}
            known_paths = {entry.get("path") for entry in index_sources if isinstance(entry, dict)}
            normalized: list[str] = []
            unknown: list[str] = []
            for item in sources:
                key = str(item).replace("\\", "/")
                normalized.append(key)
                if key not in known_ids and key not in known_paths:
                    unknown.append(str(item))
            if unknown:
                raise DrawingExtractionError(
                    "unknown_source",
                    f"未知的 sources 过滤器: {', '.join(unknown)}",
                    {"unknown": unknown},
                )
            wanted = set(normalized)

        report_sources: list[dict] = []
        errors: list[dict] = []
        dwg_unavailable_count = 0
        dwg_converted_count = 0

        # S60.3 DWG 前置转换：convert_dwg 时把 dwg 来源转 DXF 并合入待索引列表，
        # 转换产物按源 SHA-256 缓存至 analysis/converted/dwg/，绝不写 input/。
        entries_to_index: list[dict] = []
        if convert_dwg:
            from ..interchange.dwg_adapter import DwgAdapterError, convert_dwg_to_dxf

            for entry in index_sources:
                if not isinstance(entry, dict):
                    continue
                if str(entry.get("type") or "").lower() != "dwg":
                    continue
                dwg_sid = str(entry.get("source_id") or "")
                dwg_rel = str(entry.get("path") or "")
                if wanted is not None and dwg_sid not in wanted and dwg_rel not in wanted:
                    continue
                dwg_abs = root / dwg_rel
                try:
                    dwg_abs.resolve().relative_to(root)
                except ValueError:
                    entries_to_index.append(entry)
                    continue
                if not dwg_abs.is_file():
                    entries_to_index.append(entry)
                    continue
                try:
                    dwg_sha = _sha256_file(dwg_abs)
                except OSError:
                    entries_to_index.append(entry)
                    continue
                cache_dir = root / "analysis" / "converted" / "dwg" / dwg_sha[:16]
                cache_dir.mkdir(parents=True, exist_ok=True)
                cached_dxf = cache_dir / (dwg_abs.stem + ".dxf")
                conv: dict | None = None
                conv_error: str | None = None
                conv_code: str | None = None
                if cached_dxf.is_file() and cached_dxf.stat().st_size > 0:
                    conv = {
                        "dxf_path": str(cached_dxf),
                        "tool": {"name": "cached", "kind": "cache"},
                        "cached": True,
                    }
                else:
                    try:
                        conv = convert_dwg_to_dxf(
                            dwg_abs,
                            cache_dir,
                            tool=dwg_tool,
                            tool_path=dwg_converter,
                            commercial_license_confirmed=dwg_commercial_license_confirmed,
                        )
                    except DwgAdapterError as exc:
                        conv_error = str(exc)
                        conv_code = exc.code
                    except Exception as exc:
                        conv_error = str(exc)
                        conv_code = "conversion_failed"
                if conv is None or not Path(str(conv.get("dxf_path") or "")).is_file():
                    dwg_unavailable_count += 1
                    unavail_detail = _empty_detail(dwg_sid, dwg_rel, "error")
                    unavail_detail["dwg_conversion_unavailable"] = True
                    unavail_detail["converted_from_source_id"] = dwg_sid
                    unavail_detail["scale"] = dict(_SCALE_UNVERIFIED)
                    unavail_detail["notes"] = [
                        "dwg_conversion_unavailable: "
                        + (f"{conv_code}: {conv_error}" if conv_error else "转换器未生成 DXF")
                        + "；measurement_allowed=false"
                    ]
                    unavail_detail["errors"] = [
                        {
                            "source_id": dwg_sid,
                            "path": dwg_rel,
                            "code": "dwg_conversion_unavailable",
                            "message": unavail_detail["notes"][0],
                        }
                    ]
                    errors.append(dict(unavail_detail["errors"][0]))
                    report_sources.append(unavail_detail)
                    continue
                dwg_converted_count += 1
                try:
                    conv_rel = Path(str(conv["dxf_path"])).resolve().relative_to(root).as_posix()
                except ValueError:
                    conv_rel = str(conv.get("dxf_path") or "")
                synthetic = {
                    **entry,
                    "type": "dxf",
                    "path": conv_rel,
                    "source_id": dwg_sid,
                    "source_status": "registered",
                    "status": "parsed",
                    "converted_from_source_id": dwg_sid,
                    "converted_from_path": dwg_rel,
                    "converter": (conv.get("tool") or {}).get("name") if isinstance(conv, dict) else None,
                    "measurement_allowed": False,
                    "_dwg_conv": conv,
                }
                entries_to_index.append(synthetic)

        for entry in index_sources:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("type") or "").lower() != "dxf":
                continue
            entries_to_index.append(entry)
        # 按 path+source_id 去重（dwg 合成项 path 为转换后 dxf，与原 dxf 不冲突）
        _seen_keys: set[tuple[str, str]] = set()
        _deduped: list[dict] = []
        for _e in entries_to_index:
            _k = (str(_e.get("source_id") or ""), str(_e.get("path") or ""))
            if _k in _seen_keys:
                continue
            _seen_keys.add(_k)
            _deduped.append(_e)
        entries_to_index = _deduped

        for entry in entries_to_index:
            source_id = str(entry.get("source_id") or "")
            rel_path = str(entry.get("path") or "")
            if wanted is not None and source_id not in wanted and rel_path not in wanted:
                # DWG 合成项 path 为转换后路径，wanted 按原 dwg 路径过滤时
                # 经 converted_from_path 交叉命中
                if str(entry.get("converted_from_path") or "") not in wanted:
                    continue

            detail = _empty_detail(source_id, rel_path, "ok")
            # S60.3：DWG 转换溯源字段（合成 DXF 项）
            if entry.get("converted_from_source_id"):
                detail["converted_from_source_id"] = entry["converted_from_source_id"]
                detail["converted_from_path"] = entry.get("converted_from_path")
                detail["converter"] = entry.get("converter")
                detail["measurement_allowed"] = False
                detail["scale"] = dict(_SCALE_UNVERIFIED)

            def record_error(code: str, message: str, **extra) -> None:
                item = {
                    "source_id": source_id,
                    "path": rel_path,
                    "code": code,
                    "message": message,
                }
                item.update(extra)
                errors.append(item)
                detail["errors"].append(dict(item))

            source_status = entry.get("source_status")
            entry_status = entry.get("status")
            if source_status is None and entry_status is None:
                eligible = True
            else:
                eligible = source_status == "registered" or entry_status == "parsed"
            if not eligible:
                if entry_status in ("unparseable", "parser_missing") or source_status == "unparseable":
                    code = "unparseable"
                    message = f"DXF 无法解析，未抽取图纸几何: {rel_path}"
                else:
                    code = "source_unparseable"
                    message = (
                        f"源状态非 registered/parsed（{source_status}/{entry_status}），"
                        f"跳过图纸抽取: {rel_path}"
                    )
                notes_text = entry.get("notes") or ""
                if notes_text:
                    message = f"{message}；{notes_text}"
                record_error(code, message)
                detail["status"] = "error"
                detail["notes"] = [message]
                report_sources.append(detail)
                continue

            dxf_path = root / rel_path
            try:
                dxf_path.resolve().relative_to(root)
            except ValueError:
                record_error("unsafe_path", f"源路径越出项目目录: {rel_path}")
                detail["status"] = "error"
                detail["notes"] = [f"源路径越出项目目录: {rel_path}"]
                report_sources.append(detail)
                continue
            if not dxf_path.is_file():
                record_error("source_missing", f"源文件不存在: {rel_path}")
                detail["status"] = "error"
                detail["notes"] = [f"源文件不存在: {rel_path}"]
                report_sources.append(detail)
                continue

            try:
                doc = ezdxf.readfile(str(dxf_path))
            except Exception as exc:
                record_error("unparseable", f"DXF 读取失败: {exc}")
                detail["status"] = "error"
                detail["notes"] = [f"DXF 读取失败: {exc}"]
                report_sources.append(detail)
                continue

            try:
                detail["dxfversion"] = str(doc.dxfversion) if getattr(doc, "dxfversion", None) else None
                units_code, units_name = _units_record(doc)
                detail["units"] = {"code": units_code, "name": units_name}
                detail["units_code"] = units_code
                detail["units_name"] = units_name
                try:
                    measurement_raw = doc.header.get("$MEASUREMENT")
                except Exception:
                    measurement_raw = None
                detail["measurement"] = _finite_int(measurement_raw)
                detail["extents"] = _extents_record(doc)
                detail["scale"] = dict(_SCALE_UNVERIFIED)

                layers = []
                try:
                    for layer in doc.layers:
                        layers.append(_layer_record(layer))
                except Exception:
                    layers = []
                detail["layers"] = layers

                # 块登记：列出全部块名供 INSERT 引用校验，明细排除布局块与匿名块
                all_block_names_upper: set[str] = set()
                try:
                    all_blocks = list(doc.blocks)
                except Exception:
                    all_blocks = []
                for block_layout in all_blocks:
                    try:
                        all_block_names_upper.add(str(block_layout.name).upper())
                    except Exception:
                        continue
                block_records: list[dict] = []
                xref_names: list[str] = []
                xref_upper: set[str] = set()
                for block_layout in all_blocks:
                    try:
                        name = str(block_layout.name or "")
                    except Exception:
                        continue
                    if name.upper() in ("*MODEL_SPACE", "*PAPER_SPACE"):
                        continue
                    if name.startswith("*"):
                        continue
                    record = _block_record(block_layout)
                    block_records.append(record)
                    if record.get("is_xref"):
                        xref_names.append(record["name"])
                        xref_upper.add(record["name"].upper())
                detail["blocks"] = block_records
                detail["xrefs"] = xref_names

                layout_pairs: list[tuple] = []
                layout_records: list[dict] = []
                try:
                    layouts = list(doc.layouts)
                except Exception:
                    layouts = []
                for layout in layouts:
                    try:
                        layout_entities = list(layout)
                    except Exception:
                        layout_entities = []
                    is_model = bool(getattr(layout, "is_modelspace", False))
                    layout_records.append(
                        {
                            "name": str(getattr(layout, "name", "") or ""),
                            "entity_count": len(layout_entities),
                            "kind": "modelspace" if is_model else "paperspace",
                            "is_modelspace": is_model,
                            "is_paperspace": not is_model,
                        }
                    )
                    layout_pairs.append((layout, layout_entities))
                detail["layouts"] = layout_records

                entities: list[dict] = []
                unsupported: dict[str, int] = {}
                missing_block_names: set[str] = set()

                for layout, layout_entities in layout_pairs:
                    layout_name = str(getattr(layout, "name", "") or "")
                    is_model = bool(getattr(layout, "is_modelspace", False))
                    layout_kind = "modelspace" if is_model else "paperspace"
                    for entity_index, entity in enumerate(layout_entities):
                        try:
                            entity_type = str(entity.dxftype())
                        except Exception:
                            entity_type = type(entity).__name__
                        handle_raw = _dxf(entity, "handle")
                        handle = str(handle_raw) if handle_raw is not None else None
                        layer_raw = _dxf(entity, "layer", "0")
                        record = {
                            "entity_id": _stable_entity_id(
                                source_id, layout_name, handle, entity_type, entity_index
                            ),
                            "source_id": source_id,
                            "layout": layout_name,
                            "layout_type": layout_kind,
                            "type": entity_type,
                            "layer": str(layer_raw) if layer_raw is not None else "0",
                            "handle": handle,
                            "index": entity_index,
                            "bbox": _bbox_record(entity, bbox_module),
                        }
                        if entity_type not in _SUPPORTED_SET:
                            unsupported[entity_type] = unsupported.get(entity_type, 0) + 1
                            entities.append(record)
                            continue
                        try:
                            record.update(_entity_geometry(entity, entity_type))
                        except Exception as exc:
                            record_error(
                                "entity_failed",
                                f"实体解析失败 ({entity_type}): {exc}",
                                layout=layout_name,
                                handle=handle,
                                type=entity_type,
                                entity_type=entity_type,
                            )
                            record["error"] = str(exc)
                            entities.append(record)
                            continue
                        if entity_type == "INSERT":
                            block_name = str(record.get("block") or "")
                            if block_name.upper() in xref_upper:
                                record["is_xref"] = True
                            if block_name and block_name.upper() not in all_block_names_upper:
                                missing_block_names.add(block_name)
                                record["block_missing"] = True
                                record_error(
                                    "block_missing",
                                    f"INSERT 引用的块不存在: {block_name}",
                                    layout=layout_name,
                                    handle=handle,
                                    type=entity_type,
                                    entity_type=entity_type,
                                    block=block_name,
                                )
                        entities.append(record)

                detail["entities"] = entities
                detail["unsupported_types"] = {
                    key: unsupported[key] for key in sorted(unsupported)
                }
                detail["entity_count"] = len(entities)
                detail["layer_count"] = len(layers)
                detail["block_count"] = len(block_records)

                notes: list[str] = [
                    "scale unverified: units from header only; "
                    "measurement_allowed=false; calibration required before measuring"
                ]
                for type_name in sorted(unsupported):
                    notes.append(
                        f"unsupported entity type: {type_name} ({unsupported[type_name]}); "
                        "registered only, geometry not extracted"
                    )
                for block_name in sorted(missing_block_names):
                    notes.append(f"block_missing: {block_name}")
                for xref_name in xref_names:
                    notes.append(f"xref block registered (not expanded): {xref_name}")
                detail["notes"] = notes
                if detail["errors"]:
                    detail["status"] = "partial"
            except Exception as exc:
                # 整源非实体级失败：记 unparseable 并继续其他源，不静默吞没
                record_error("unparseable", f"DXF 抽取失败: {exc}")
                detail["status"] = "error"
                # 保留已登记的错误与说明，实体明细可能不完整
                detail["notes"] = [f"DXF 抽取失败: {exc}"]
                detail["entity_count"] = len(detail.get("entities") or [])
                detail["layer_count"] = len(detail.get("layers") or [])
                detail["block_count"] = len(detail.get("blocks") or [])
            report_sources.append(detail)

        for detail in report_sources:
            safe_name = _safe_filename(detail["source_id"])
            detail["detail_path"] = f"analysis/drawings/{safe_name}.json"

        summary = {
            "sources": len(report_sources),
            "entities": sum(len(d.get("entities") or []) for d in report_sources),
            "layers": sum(len(d.get("layers") or []) for d in report_sources),
            "blocks": sum(len(d.get("blocks") or []) for d in report_sources),
            "xrefs": sum(len(d.get("xrefs") or []) for d in report_sources),
            "unsupported_entities": sum(
                sum((d.get("unsupported_types") or {}).values()) for d in report_sources
            ),
            "errors": len(errors),
            # S60.3 DWG 转换汇总（未开启 convert_dwg 时为 0）
            "dwg_converted": dwg_converted_count if convert_dwg else 0,
            "dwg_conversion_unavailable": dwg_unavailable_count if convert_dwg else 0,
        }
        report = {
            "status": "ok" if not errors else "partial",
            "generated_at": utc_now(),
            "backend_version": backend_version,
            "summary": summary,
            "sources": report_sources,
            "errors": errors,
        }
        report = _sanitize(report)

        if write_report:
            try:
                drawings_dir = reset_project_output_directory(root, "analysis/drawings")
            except ProjectError as exc:
                raise DrawingExtractionError(exc.code, str(exc), exc.details) from exc
            for detail in report["sources"]:
                safe_name = _safe_filename(detail["source_id"])
                atomic_write_json(drawings_dir / f"{safe_name}.json", detail)
            index_report = {
                "status": report["status"],
                "generated_at": report["generated_at"],
                "backend_version": report["backend_version"],
                "summary": report["summary"],
                "sources": [
                    {k: v for k, v in detail.items() if k != "entities"}
                    for detail in report["sources"]
                ],
                "errors": report["errors"],
            }
            atomic_write_json(drawings_dir / "index.json", index_report)
        return report
