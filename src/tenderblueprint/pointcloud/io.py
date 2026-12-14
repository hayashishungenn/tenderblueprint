"""点云读取（Phase 15）：LAS/LAZ 流式分块、PLY/PCD/XYZ 读取。

设计要点（见 docs/adr/0052-pointcloud-commercial-adapters.md）：

- LAS/LAZ 用 ``laspy.open().chunk_iterator`` 流式读取，禁止整文件
  一次性 ``laspy.read`` 大文件整读；坐标由 laspy 的 ScaledArrayView
  按 header 的 scale/offset 还原为 float64 真实坐标。
- PLY/PCD/XYZ 用 Open3D ``read_point_cloud``（可选 extra ``pointcloud``）。
- 文件字节数、Header 点数、实测点数、点格式、分类/回波均记录在
  ``metadata`` 中；Header 点数与实测不一致视为截断/损坏，显式报错。
- CRS 从 LAS VLR/WKT 提取：装有 pyproj 时解析 EPSG，未装时保留 WKT
  原文且 epsg=None；无 VLR 时 status=``unknown``，不臆测坐标系。
- 单位：读取方未声明时写 ``unknown`` 且 ``measurement_allowed=False``；
  调用方声明单位（``units``）仅原样记录，不做未经依据的换算。
- 大坐标全程 float64，禁止 float32 中间量。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "PointCloudError",
    "PointCloudData",
    "read_point_cloud",
    "read_las",
    "read_open_point_cloud",
    "SUPPORTED_EXTENSIONS",
]

SUPPORTED_EXTENSIONS = (".las", ".laz", ".ply", ".pcd", ".xyz")

_np: Any = None


def _require_numpy():
    global _np
    if _np is None:
        try:
            import numpy as _numpy

            _np = _numpy
        except ImportError as exc:
            raise PointCloudError(
                "backend_missing",
                f"numpy 未安装，点云功能不可用（请安装 pointcloud extra）: {exc}",
            ) from exc
    return _np


class PointCloudError(ValueError):
    """点云输入无效/后端缺失/文件损坏。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass
class PointCloudData:
    """内存点云：坐标 (N,3) float64 + 可选逐点字段 + 来源元数据。"""

    points: Any  # numpy.ndarray, dtype float64, shape (N, 3)
    metadata: dict = field(default_factory=dict)
    classifications: Any = None  # numpy.ndarray | None
    return_numbers: Any = None
    number_of_returns: Any = None
    intensities: Any = None

    def __len__(self) -> int:
        return int(self.points.shape[0])

    def to_dict(self) -> dict:
        """可 JSON 序列化的摘要（不含点坐标数组本身）。"""
        return {
            "metadata": dict(self.metadata),
            "point_count": len(self),
            "has_classification": self.classifications is not None,
            "has_return_numbers": self.return_numbers is not None,
            "has_number_of_returns": self.number_of_returns is not None,
            "has_intensities": self.intensities is not None,
        }


def _validate_path(path: Path) -> Path:
    p = Path(path)
    if not p.is_file():
        raise PointCloudError("file_not_found", f"点云文件不存在: {p}")
    if p.stat().st_size == 0:
        raise PointCloudError("empty_file", f"点云文件为空（0 字节）: {p}")
    return p


def _finalize(points, metadata: dict, **fields) -> PointCloudData:
    np = _require_numpy()
    arr = np.asarray(points, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 3:
        raise PointCloudError(
            "invalid_point_cloud", f"点坐标形状必须为 (N, 3)，实际 {arr.shape}"
        )
    if arr.shape[0] == 0:
        raise PointCloudError("empty_point_cloud", "点云没有有效点")
    if not np.isfinite(arr).all():
        bad = int((~np.isfinite(arr).all(axis=1)).sum())
        raise PointCloudError(
            "invalid_point_cloud",
            f"点云含 {bad} 个非有限坐标点，拒绝继续",
            {"nonfinite_points": bad},
        )
    metadata = dict(metadata)
    metadata.setdefault("point_count_measured", int(arr.shape[0]))
    metadata.setdefault("dtype", "float64")
    return PointCloudData(points=arr, metadata=metadata, **fields)


def _crs_from_header(header) -> dict:
    """从 VLR 中提取 WKT；pyproj 可用时解析 EPSG，否则 epsg=None。"""
    wkt: str | None = None
    for vlr in getattr(header, "vlrs", []) or []:
        # WktCoordinateSystemVlr 的 WKT 文本在 .string 属性（laspy 2.7 实测）
        candidate = getattr(vlr, "string", None)
        if isinstance(candidate, str) and candidate.strip():
            wkt = candidate.strip()
            break
        candidate = getattr(vlr, "crs_wkt", None)
        if isinstance(candidate, str) and candidate.strip():
            wkt = candidate.strip()
            break
    if not wkt:
        return {"status": "unknown", "epsg": None, "wkt": None, "source": "none"}
    epsg = None
    status = "wkt_only"
    try:
        from pyproj import CRS  # type: ignore[import-not-found]

        parsed = CRS.from_wkt(wkt)
        epsg_obj = parsed.to_epsg()
        epsg = int(epsg_obj) if epsg_obj is not None else None
        status = "epsg_known" if epsg is not None else "wkt_only"
    except ImportError:
        status = "wkt_only"  # pyproj 未安装（不在 pointcloud extra 内）：保留 WKT
    except Exception:
        status = "wkt_unparseable"
    return {"status": status, "epsg": epsg, "wkt": wkt, "source": "vlr_wkt"}


MAX_POINTS = 50_000_000


def read_las(path, *, chunk_size: int = 1_000_000, units: str | None = None, max_points: int = MAX_POINTS) -> PointCloudData:
    """流式读取 LAS/LAZ（laspy chunk_iterator），坐标已按 scale/offset 还原。

    R3.6：``max_points`` 护栏——点数超过上限显式报错（防大文件全量
    vstack 峰值翻倍 OOM）；同时按 header point_count 预检上限。
    """
    np = _require_numpy()
    p = _validate_path(Path(path))
    if chunk_size <= 0:
        raise PointCloudError("invalid_chunk_size", "chunk_size 必须为正整数")
    if isinstance(max_points, bool) or int(max_points) <= 0:
        raise PointCloudError("invalid_chunk_size", "max_points 必须为正整数")
    _max_points = int(max_points)
    try:
        import laspy
    except ImportError as exc:
        raise PointCloudError(
            "backend_missing",
            f"laspy 未安装，无法读取 LAS/LAZ（请安装 pointcloud extra）: {exc}",
        ) from exc

    chunks: list[Any] = []
    classifications: list[Any] = []
    return_numbers: list[Any] = []
    number_of_returns: list[Any] = []
    intensities: list[Any] = []
    _total_seen = 0
    has_classification = has_returns = has_intensity = False
    header_count: int | None = None
    header_meta: dict[str, Any] = {}
    try:
        with laspy.open(str(p)) as reader:
            header = reader.header
            header_count = int(header.point_count)
            header_meta = {
                "point_format": int(header.point_format.id),
                "point_format_name": str(header.point_format),
                "scale": [float(v) for v in np.asarray(header.scales, dtype=np.float64)],
                "offset": [float(v) for v in np.asarray(header.offsets, dtype=np.float64)],
                "crs": _crs_from_header(header),
                "las_version": str(getattr(header, "version", "unknown")),
            }
            # laspy 的 dimensions 是 DimensionInfo 对象列表，须取 .name 比较
            dims = (
                {getattr(d, "name", str(d)) for d in header.point_format.dimensions}
                if hasattr(header.point_format, "dimensions")
                else set()
            )
            has_classification = "classification" in dims
            has_returns = "return_number" in dims
            has_intensity = "intensity" in dims
            # R3.6：按 header point_count 预检（避免全量读完才发现超限）。
            if header_count is not None and header_count > _max_points:
                raise PointCloudError(
                    "point_count_too_large",
                    f"LAS 点数 {header_count} 超过上限 {_max_points}，拒绝读取",
                    {"point_count": header_count, "max_points": _max_points},
                )
            for chunk in reader.chunk_iterator(chunk_size):
                _total_seen += len(chunk.x)
                if _total_seen > _max_points:
                    raise PointCloudError(
                        "point_count_too_large",
                        f"LAS 实测点数超过上限 {_max_points}，中止读取",
                        {"measured": _total_seen, "max_points": _max_points},
                    )
                # chunk.x/y/z 为 ScaledArrayView，已应用 scale+offset（float64）
                arr = np.column_stack(
                    [
                        np.asarray(chunk.x, dtype=np.float64),
                        np.asarray(chunk.y, dtype=np.float64),
                        np.asarray(chunk.z, dtype=np.float64),
                    ]
                )
                chunks.append(arr)
                if has_classification:
                    classifications.append(np.asarray(chunk.classification))
                if has_returns:
                    return_numbers.append(np.asarray(chunk.return_number))
                    if "number_of_returns" in dims:
                        number_of_returns.append(np.asarray(chunk.number_of_returns))
                if has_intensity:
                    intensities.append(np.asarray(chunk.intensity))
    except PointCloudError:
        raise
    except Exception as exc:  # 截断/损坏/后端不支持的压缩等一律显式报错并保留原异常链
        raise PointCloudError(
            "truncated_or_corrupt",
            f"LAS/LAZ 读取失败（可能截断或损坏）: {p}: {exc}",
            {"path": str(p)},
        ) from exc

    if not chunks:
        raise PointCloudError("empty_point_cloud", f"LAS/LAZ 无有效点分块: {p}")
    points = np.vstack(chunks) if len(chunks) > 1 else chunks[0]
    measured = int(points.shape[0])
    if header_count is not None and measured != header_count:
        raise PointCloudError(
            "truncated_or_corrupt",
            f"LAS Header 点数 {header_count} 与实测 {measured} 不一致，文件可能截断",
            {"header_point_count": header_count, "measured_point_count": measured},
        )

    metadata = {
        "format": p.suffix.lower().lstrip("."),
        "source_path": str(p),
        "file_bytes": int(p.stat().st_size),
        "header_point_count": header_count,
        "point_count_header": header_count,
        **header_meta,
        "units": units if units else "unknown",
        "units_status": "declared_by_caller" if units else "unknown",
        "measurement_allowed": bool(units),
        "chunk_size": int(chunk_size),
        "backend": "laspy",
    }
    return _finalize(
        points,
        metadata,
        classifications=np.concatenate(classifications) if has_classification and classifications else None,
        return_numbers=np.concatenate(return_numbers) if has_returns and return_numbers else None,
        number_of_returns=np.concatenate(number_of_returns) if number_of_returns else None,
        intensities=np.concatenate(intensities) if has_intensity and intensities else None,
    )


def read_open_point_cloud(path, *, units: str | None = None) -> PointCloudData:
    """PLY/PCD/XYZ 读取（Open3D）。开放格式无 Header 点数/分类字段保证。"""
    np = _require_numpy()
    p = _validate_path(Path(path))
    try:
        import open3d as o3d
    except ImportError as exc:
        raise PointCloudError(
            "backend_missing",
            f"open3d 未安装，无法读取 {p.suffix}（请安装 pointcloud extra）: {exc}",
        ) from exc
    try:
        pcd = o3d.io.read_point_cloud(str(p))
    except Exception as exc:
        raise PointCloudError(
            "truncated_or_corrupt", f"{p.suffix} 读取失败（可能截断或损坏）: {p}: {exc}"
        ) from exc
    arr = np.asarray(pcd.points, dtype=np.float64)
    metadata = {
        "format": p.suffix.lower().lstrip("."),
        "source_path": str(p),
        "file_bytes": int(p.stat().st_size),
        "header_point_count": None,
        "point_count_header": None,
        "point_format": p.suffix.lower().lstrip(".").upper(),
        "crs": {"status": "unknown", "epsg": None, "wkt": None, "source": "none"},
        "units": units if units else "unknown",
        "units_status": "declared_by_caller" if units else "unknown",
        "measurement_allowed": bool(units),
        "has_colors": bool(pcd.has_colors()),
        "has_normals": bool(pcd.has_normals()),
        "backend": "open3d",
    }
    return _finalize(arr, metadata)


def read_point_cloud(path, *, chunk_size: int = 1_000_000, units: str | None = None) -> PointCloudData:
    """按扩展名分发读取点云；不支持的格式（含商业原生格式）显式报错。"""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".las", ".laz"):
        return read_las(p, chunk_size=chunk_size, units=units)
    if ext in (".ply", ".pcd", ".xyz"):
        return read_open_point_cloud(p, units=units)
    raise PointCloudError(
        "unsupported_format",
        f"不支持的点云格式 {ext or '(无扩展名)'}：仅支持 LAS/LAZ/PLY/PCD/XYZ；"
        "RVT/SKP/MAX/NWD 等商业原生格式不在本读取器支持域内（见 ADR-0052）",
        {"extension": ext, "supported": list(SUPPORTED_EXTENSIONS)},
    )


# 仅供其它模块复用 numpy 懒加载（保持核心环境 import 本包不失败）
require_numpy = _require_numpy
