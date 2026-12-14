"""IFC/STEP 可选模型管线的共享基础（Phase 13，ADR-0051）。

约定（与既有 ingest/drawings、engineering/geometry 一致）：
- 缺可选后端显式报错（backend_missing / STEP 为 not_implemented），不返回空结果。
- 路径安全：项目模式下源文件必须位于项目根内（复用 workflow.state.safe_project_path）；
  模型源大小上限默认 100 MiB（与 distill 包 MAX_ARCHIVE_TOTAL_BYTES 同量级），调用方覆盖。
- 输出不写绝对私有路径：项目模式存相对路径，独立模式只存文件名。
- 单位换算只使用文件自身声明的单位；声明未知时不猜测、不静默改写原值。
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import math
from enum import Enum
from pathlib import Path

from ..workflow.state import ProjectError, atomic_write_json, safe_project_path

DEFAULT_MAX_MODEL_BYTES = 100 * 1024 * 1024

# SI 前缀到倍率（用于按单位实体自身声明换算，不使用项目长度单位代替数量单位）。
PREFIX_FACTORS = {
    "ATTO": 1e-18, "FEMTO": 1e-15, "PICO": 1e-12, "NANO": 1e-9,
    "MICRO": 1e-6, "MILLI": 1e-3, "CENTI": 1e-2, "DECI": 1e-1,
    None: 1.0, "": 1.0,
    "DECA": 1e1, "HECTO": 1e2, "KILO": 1e3, "MEGA": 1e6,
    "GIGA": 1e9, "TERA": 1e12, "PETA": 1e15, "EXA": 1e18,
}
PREFIX_SYMBOLS = {
    "ATTO": "a", "FEMTO": "f", "PICO": "p", "NANO": "n", "MICRO": "µ",
    "MILLI": "m", "CENTI": "c", "DECI": "d", None: "", "": "",
    "DECA": "da", "HECTO": "h", "KILO": "k", "MEGA": "M",
    "GIGA": "G", "TERA": "T", "PETA": "P", "EXA": "E",
}
# 长度单位名（归一化：小写、去空格/下划线）→ 米换算倍率与符号（STEP 声明单位用）。
LENGTH_UNIT_BY_NAME = {
    "mm": (0.001, "mm"), "millimetre": (0.001, "mm"), "millimeter": (0.001, "mm"),
    "cm": (0.01, "cm"), "centimetre": (0.01, "cm"), "centimeter": (0.01, "cm"),
    "m": (1.0, "m"), "metre": (1.0, "m"), "meter": (1.0, "m"),
    "km": (1000.0, "km"), "kilometre": (1000.0, "km"), "kilometer": (1000.0, "km"),
    "in": (0.0254, "in"), "inch": (0.0254, "in"),
    "ft": (0.3048, "ft"), "foot": (0.3048, "ft"), "feet": (0.3048, "ft"),
    "yd": (0.9144, "yd"), "yard": (0.9144, "yd"),
    "mi": (1609.344, "mi"), "mile": (1609.344, "mi"),
    "um": (1e-6, "µm"), "micrometre": (1e-6, "µm"), "micrometer": (1e-6, "µm"),
    "dm": (0.1, "dm"), "decimetre": (0.1, "dm"), "decimeter": (0.1, "dm"),
}


class ModelError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def bim_backend_available() -> tuple[bool, str]:
    """检测 ifcopenshell 是否可导入，返回 (可用, 版本或原因)。"""
    if importlib.util.find_spec("ifcopenshell") is None:
        return False, "未安装 ifcopenshell"
    try:
        import ifcopenshell
    except Exception as exc:  # pragma: no cover - 导入期异常
        return False, f"ifcopenshell 导入失败: {exc}"
    return True, str(getattr(ifcopenshell, "version", None) or "unknown")


def cad_backend_available() -> tuple[bool, str]:
    """检测 OCP（cad extra）是否可导入，返回 (可用, 版本或原因)。"""
    if importlib.util.find_spec("OCP") is None:
        return False, "未安装 cadquery-ocp-novtk（OCP）"
    try:
        import OCP  # noqa: F401
    except Exception as exc:  # pragma: no cover - 导入期异常
        return False, f"OCP 导入失败: {exc}"
    try:
        version = importlib.metadata.version("cadquery-ocp-novtk")
    except Exception:
        version = "unknown"
    return True, str(version)


def require_bim() -> str:
    """IFC 后端缺失时按既有约定报错（backend_missing），返回版本号。"""
    available, reason = bim_backend_available()
    if not available:
        raise ModelError(
            "backend_missing",
            f"缺少可选后端 ifcopenshell，无法处理 IFC 模型（{reason}）。"
            "请安装：uv sync --extra bim",
            {"reason": reason, "missing_extra": "bim"},
        )
    return reason


def ifc_global_id(entity) -> str:
    """取实体 GlobalId：STEP `$` 空值在部分读取路径下返回字面 '$'，统一归一为空串。"""
    gid = getattr(entity, "GlobalId", None)
    if gid is None or gid in ("", "$"):
        return ""
    return str(gid)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sanitize(obj):
    """递归清洗为 JSON 安全值：非有限浮点变 None，枚举取 value，其余未知对象转字符串。"""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Enum):
        return sanitize(obj.value)
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [sanitize(v) for v in obj]
    # ifcopenshell 包装值等：优先 wrappedValue
    wrapped = getattr(obj, "wrappedValue", None)
    if wrapped is not None and not callable(wrapped):
        return sanitize(wrapped)
    return str(obj)


def finite_float(value, default=None):
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def model_id_for_sha(sha256: str) -> str:
    return f"model-{sha256[:12]}"


def revision_id_for(model_id: str, sha256: str) -> str:
    return f"{model_id}-r{sha256[:12]}"


def stable_hash_id(prefix: str, payload: str) -> str:
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:16]}"


def resolve_model_path(
    source_path,
    project_dir: Path | None = None,
    max_bytes: int = DEFAULT_MAX_MODEL_BYTES,
    suffixes: tuple[str, ...] = (".ifc",),
) -> tuple[Path, str, int, str]:
    """解析模型源路径并做安全/大小检查，返回 (resolved, stored_path, size, sha256)。

    项目模式（project_dir 给定）：绝对路径必须位于项目根内；相对路径经
    safe_project_path 校验（拒绝绝对路径、盘符、UNC 与 .. 越界）。stored_path 为
    项目相对 POSIX 路径。独立模式：stored_path 只存文件名，不外泄绝对路径。
    """
    raw = Path(source_path).expanduser()
    if project_dir is not None:
        root = Path(project_dir).expanduser().resolve()
        if raw.is_absolute():
            resolved = raw.resolve()
            try:
                stored = resolved.relative_to(root).as_posix()
            except ValueError as exc:
                raise ModelError(
                    "unsafe_path", f"模型源路径越出项目目录: {raw.name}"
                ) from exc
        else:
            try:
                resolved = safe_project_path(root, str(raw))
            except ProjectError as exc:
                raise ModelError(
                    "unsafe_path", f"模型源路径不安全: {raw}", {"detail": str(exc)}
                ) from exc
            stored = resolved.relative_to(root).as_posix()
    else:
        resolved = raw.resolve()
        stored = resolved.name
    suffix = resolved.suffix.lower()
    allowed = {s.lower() for s in suffixes}
    if suffix not in allowed:
        raise ModelError(
            "unsupported_suffix",
            f"不支持的模型文件后缀 {suffix or '（无）'}，期望 {sorted(allowed)}",
            {"suffix": suffix, "allowed": sorted(allowed)},
        )
    if not resolved.is_file():
        raise ModelError("source_missing", f"模型源文件不存在: {stored}")
    size = resolved.stat().st_size
    if max_bytes is not None and size > max_bytes:
        raise ModelError(
            "file_too_large",
            f"模型源文件过大: {size} 字节，上限 {max_bytes} 字节",
            {"size": size, "max_bytes": max_bytes},
        )
    return resolved, stored, size, sha256_file(resolved)


def load_registry_items(path: Path) -> list[dict]:
    """受控读取登记数组；文件缺失返回 []，损坏 JSON/结构显式报错（不静默当空）。"""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ModelError(
            "registry_invalid", f"登记文件无法读取: {path.name}", {"error": str(exc)}
        ) from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        items = data["items"]
    elif isinstance(data, list):
        items = data
    else:
        raise ModelError(
            "registry_invalid", f"登记文件结构不正确: {path.name}"
        )
    return [i for i in items if isinstance(i, dict)]


def upsert_registry(root: Path, filename: str, records: list[dict], id_field: str) -> list[dict]:
    """按 id_field upsert 登记文件（保持原有顺序，新记录追加），原子写入。"""
    path = Path(root) / "data" / filename
    items = load_registry_items(path)
    positions = {item.get(id_field): idx for idx, item in enumerate(items)}
    for record in records:
        key = record.get(id_field)
        if key in positions:
            items[positions[key]] = record
        else:
            positions[key] = len(items)
            items.append(record)
    atomic_write_json(path, items)
    return items


def ensure_source_registered(root: Path, source_record: dict) -> dict:
    """把 model-source 记录及其 revision upsert 进项目登记（根目录须已持锁）。"""
    sha = source_record.get("sha256") or ""
    model_id = source_record["model_id"]
    revision = {
        "revision_id": revision_id_for(model_id, sha),
        "model_id": model_id,
        "sha256": sha,
        "version": str(source_record.get("ifc_schema") or source_record.get("format") or ""),
        "status": "current",
    }
    upsert_registry(root, "model_sources.json", [source_record], "model_id")
    upsert_registry(root, "model_revisions.json", [revision], "revision_id")
    return revision


def length_factor_by_name(unit_name) -> tuple[float | None, str | None]:
    """按单位名（STEP 声明/二维特征单位）返回 (米倍率, 符号)，未知返回 (None, None)。"""
    if not unit_name or not isinstance(unit_name, str):
        return None, None
    key = unit_name.strip().lower().replace(" ", "").replace("_", "")
    if key in LENGTH_UNIT_BY_NAME:
        return LENGTH_UNIT_BY_NAME[key]
    if unit_name.strip() in LENGTH_UNIT_BY_NAME:
        return LENGTH_UNIT_BY_NAME[unit_name.strip()]
    return None, None


def si_factor(name, prefix, dimension: int) -> float | None:
    """SI 单位实体本身（名称+前缀）到 SI 基准的倍率；非米基名称返回 None。"""
    if name not in ("METRE", "SQUARE_METRE", "CUBIC_METRE"):
        if name == "LITRE" and dimension == 3 and prefix in (None, ""):
            return 1e-3
        return None
    mult = PREFIX_FACTORS.get(prefix, None)
    if mult is None:
        return None
    return mult ** dimension


def si_symbol(name, prefix, dimension: int) -> str | None:
    base = {"METRE": "m", "SQUARE_METRE": "m2", "CUBIC_METRE": "m3"}.get(name)
    if base is None:
        if name == "LITRE" and dimension == 3:
            return f"{PREFIX_SYMBOLS.get(prefix, '')}L"
        return None
    return f"{PREFIX_SYMBOLS.get(prefix, '')}{base}"


def unit_symbol_and_factor(unit_entity, dimension: int) -> tuple[str | None, float | None]:
    """从 IFC 单位实体（SI / 换算基单位）得出符号与到 SI 基准倍率。

    IfcDerivedUnit / IfcContextDependentUnit 返回 (None, None)，由调用方登记 loss，
    不猜测倍率。
    """
    if unit_entity is None:
        return None, None
    try:
        if unit_entity.is_a("IfcSIUnit"):
            name = getattr(unit_entity, "Name", None)
            prefix = getattr(unit_entity, "Prefix", None)
            return si_symbol(name, prefix, dimension), si_factor(name, prefix, dimension)
        if unit_entity.is_a("IfcConversionBasedUnit"):
            conversion = getattr(unit_entity, "ConversionFactor", None)
            if conversion is None:
                return getattr(unit_entity, "Name", None), None
            # R3.5：解包 IfcMeasureValue 的 wrappedValue（直接取
            # ValueComponent 对象会把实体对象当数值，换算恒 None）。
            _vc = getattr(conversion, "ValueComponent", None)
            _raw_value = getattr(_vc, "wrappedValue", _vc)
            value = finite_float(_raw_value)
            base_unit = getattr(conversion, "UnitComponent", None)
            if value is None or base_unit is None:
                return getattr(unit_entity, "Name", None), None
            _, base_factor = unit_symbol_and_factor(base_unit, dimension)
            if base_factor is None:
                return getattr(unit_entity, "Name", None), None
            return getattr(unit_entity, "Name", None), value * base_factor
    except Exception:
        return None, None
    return None, None
