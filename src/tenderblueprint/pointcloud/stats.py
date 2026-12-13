"""点云统计（Phase 15）：包围盒、体素占用/密度统计。

阈值纪律：体素边长与低密度阈值一律由调用方传入，本模块不内置任何
项目级阈值（见 ADR-0052）。未传低密度阈值时相关字段写 ``None`` 并注明
``requires_caller_threshold``，不猜测。
"""

from __future__ import annotations

import math
from typing import Any

from .io import PointCloudData, PointCloudError, require_numpy

__all__ = [
    "as_points",
    "bounding_box",
    "voxel_density",
    "duplicate_stats",
    "cloud_summary",
]

# 报告用直方图分桶（计数分布的分桶口径，不是项目阈值判定）
HISTOGRAM_EDGES = (1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000)


def as_points(data_or_points) -> Any:
    """接受 PointCloudData 或 (N,3) 数组/list，返回 float64 数组并校验。"""
    np = require_numpy()
    if isinstance(data_or_points, PointCloudData):
        arr = np.asarray(data_or_points.points, dtype=np.float64)
    else:
        arr = np.asarray(data_or_points, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 3:
        raise PointCloudError("invalid_point_cloud", f"点坐标形状必须为 (N, 3)，实际 {arr.shape}")
    if arr.shape[0] == 0:
        raise PointCloudError("empty_point_cloud", "点云没有有效点")
    if not np.isfinite(arr).all():
        raise PointCloudError("invalid_point_cloud", "点云含非有限坐标")
    return arr


def _check_voxel_size(voxel_size) -> float:
    if isinstance(voxel_size, bool) or voxel_size is None:
        raise PointCloudError("invalid_voxel_size", "voxel_size 必须由调用方传入正数")
    try:
        size = float(voxel_size)
    except (TypeError, ValueError, OverflowError):
        raise PointCloudError("invalid_voxel_size", f"voxel_size 非数值: {voxel_size!r}") from None
    if not math.isfinite(size) or size <= 0:
        raise PointCloudError("invalid_voxel_size", f"voxel_size 必须为正有限数: {size}")
    return size


def bounding_box(data_or_points) -> dict:
    """轴对齐包围盒：min/max/span/center（坐标单位与输入一致）。"""
    np = require_numpy()
    arr = as_points(data_or_points)
    lo = arr.min(axis=0)
    hi = arr.max(axis=0)
    return {
        "min": [float(v) for v in lo],
        "max": [float(v) for v in hi],
        "span": [float(v) for v in (hi - lo)],
        "center": [float(v) for v in ((lo + hi) / 2.0)],
        "point_count": int(arr.shape[0]),
    }


def _voxel_counts(arr, voxel_size: float) -> tuple[Any, Any, tuple[int, int, int]]:
    """返回 (唯一体素键, 每体素点数, 三轴格数)。原点取包围盒最小值。"""
    np = require_numpy()
    lo = arr.min(axis=0)
    idx = np.floor((arr - lo) / voxel_size).astype(np.int64)
    dims = tuple(int(math.ceil(float(span) / voxel_size)) if span > 0 else 1 for span in (arr.max(axis=0) - lo))
    # span 为 0 的轴格数为 1；最大值点落在最后一格
    np.clip(idx, 0, np.asarray(dims) - 1, out=idx)
    keys, counts = np.unique(idx, axis=0, return_counts=True)
    return keys, counts, dims


def voxel_density(data_or_points, voxel_size, *, low_density_max_points=None) -> dict:
    """体素占用与密度统计。

    ``low_density_max_points`` 由调用方给出（每体素点数 <= 该值记为低密度格）；
    未给出时低密度相关字段为 None，不内置默认项目阈值。
    """
    np = require_numpy()
    size = _check_voxel_size(voxel_size)
    arr = as_points(data_or_points)
    _keys, counts, dims = _voxel_counts(arr, size)
    total_grid = int(dims[0] * dims[1] * dims[2])
    occupied = int(counts.shape[0])
    histogram_counts: list[int] = []
    edges = list(HISTOGRAM_EDGES)
    for i, edge in enumerate(edges):
        nxt = edges[i + 1] if i + 1 < len(edges) else None
        if nxt is None:
            histogram_counts.append(int((counts >= edge).sum()))
        else:
            histogram_counts.append(int(((counts >= edge) & (counts < nxt)).sum()))
    result: dict[str, Any] = {
        "voxel_size": size,
        "grid_dims": [int(d) for d in dims],
        "total_grid_voxels": total_grid,
        "occupied_voxels": occupied,
        "occupancy_fraction": (occupied / total_grid) if total_grid else None,
        "mean_points_per_occupied_voxel": float(counts.mean()) if occupied else None,
        "max_points_per_voxel": int(counts.max()) if occupied else None,
        "points_per_voxel_histogram": {
            "bin_edges_lower_inclusive": edges,
            "counts": histogram_counts,
            "note": "分桶口径仅用于报告分布，不是低密度/合格判定阈值",
        },
    }
    if low_density_max_points is None:
        result["low_density_max_points"] = None
        result["low_density_voxel_fraction"] = None
        result["low_density_status"] = "requires_caller_threshold"
    else:
        if isinstance(low_density_max_points, bool) or int(low_density_max_points) < 0:
            raise PointCloudError("invalid_threshold", "low_density_max_points 必须为非负整数")
        threshold = int(low_density_max_points)
        low = int((counts <= threshold).sum())
        result["low_density_max_points"] = threshold
        result["low_density_voxel_fraction"] = (low / occupied) if occupied else None
        result["low_density_voxel_count"] = low
        result["low_density_status"] = "computed_with_caller_threshold"
    return result


def duplicate_stats(data_or_points) -> dict:
    """重复点统计（精确重复行）。不静默去重，保留率由调用方判断。"""
    np = require_numpy()
    arr = as_points(data_or_points)
    unique_count = int(np.unique(arr, axis=0).shape[0])
    total = int(arr.shape[0])
    return {
        "point_count": total,
        "unique_point_count": unique_count,
        "duplicate_point_count": total - unique_count,
        "duplicate_fraction": ((total - unique_count) / total) if total else None,
    }


def cloud_summary(data_or_points, *, voxel_size=None, low_density_max_points=None, require_units: bool = False) -> dict:
    """汇总：点数/包围盒/重复点/（可选）体素密度/单位状态。

    ``require_units=True`` 且来源单位未知时显式报错 ``units_unknown``，
    防止把单位不明的坐标当作已确认计量结果；默认仅标记不报错（读取层）。
    """
    np = require_numpy()
    arr = as_points(data_or_points)
    metadata = dict(data_or_points.metadata) if isinstance(data_or_points, PointCloudData) else {}
    units = metadata.get("units", "unknown")
    if require_units and (not units or units == "unknown"):
        raise PointCloudError(
            "units_unknown",
            "点云单位未知（读取时未声明），拒绝作计量结论；请以 units 参数声明后再调用",
            {"units": units},
        )
    bbox = bounding_box(arr)
    span = bbox["span"]
    volume = float(span[0] * span[1] * span[2]) if all(s > 0 for s in span) else None
    summary: dict[str, Any] = {
        "point_count": int(arr.shape[0]),
        "bounding_box": bbox,
        "span": span,
        "volume_by_bbox": volume,
        "points_per_volume_by_bbox": (int(arr.shape[0]) / volume) if volume else None,
        "units": units,
        "units_status": metadata.get("units_status", "unknown"),
        "measurement_allowed": bool(metadata.get("measurement_allowed", False)),
        "duplicates": duplicate_stats(arr),
        "source_metadata": metadata,
    }
    if voxel_size is not None:
        summary["voxel_density"] = voxel_density(
            arr, voxel_size, low_density_max_points=low_density_max_points
        )
    return summary
