"""覆盖缺口分析（Phase 15）：未见/未扫区域只能标 unknown。

原理：把点云投影到二维平面（XY/XZ/YZ，由调用方选），在包围盒上建规则格。
凸包之外的格是扫描范围外；凸包之内零密度（及调用方定义的低密度）格是
覆盖缺口。缺口的唯一结论字段是 ``unknown``——零密度只能说明“没有点”，
不能说明该处不存在障碍/遮挡/物体（任务书第 21 节三维专项红线）。

本模块只输出结构化缺口数据（含格范围），缺口图绘制在 report.py。
注：模块输出不使用空间可用性结论词，以免被下游误读为结论。
"""

from __future__ import annotations

import math
from typing import Any

from .io import PointCloudError, require_numpy
from .stats import _check_voxel_size, as_points

__all__ = ["coverage_gaps", "PLANES", "MAX_GRID_CELLS"]

PLANES = ("XY", "XZ", "YZ")
_AXIS = {"XY": (0, 1), "XZ": (0, 2), "YZ": (1, 2)}


def _convex_hull_2d(points2d) -> list[tuple[float, float]]:
    """单调链凸包（去重后）。点集退化（面积为零）时抛显式错误。"""
    pts = sorted({(float(x), float(y)) for x, y in points2d})
    if len(pts) < 3:
        raise PointCloudError("degenerate_projection", "投影点不足以构成二维凸包（<3 个不同点）")

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        raise PointCloudError("degenerate_projection", "投影点共线，凸包面积为零，无法判定覆盖缺口")
    return hull


def _point_in_hull(px: float, py: float, hull: list[tuple[float, float]]) -> bool:
    """凸包为逆时针序时，点在所有有向边左侧（含边界）即在包内。"""
    n = len(hull)
    for i in range(n):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % n]
        if (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1) < -1e-12:
            return False
    return True


MAX_GRID_CELLS = 4_000_000


def coverage_gaps(data_or_points, *, voxel_size, plane: str = "XY", low_density_max_points=None, max_grid_cells: int = MAX_GRID_CELLS) -> dict:
    """计算指定投影平面上的覆盖缺口。

    - ``voxel_size`` 由调用方传入（与 stats 同口径，不内置项目阈值）。
    - ``low_density_max_points`` 可选，由调用方给出低密度格阈值。
    - ``max_grid_cells`` 上限保护（R3.6）：格数超限显式报错，不静默
      膨胀内存/超时（逐格判定循环格数不可控）。
    - 返回的 ``conclusion`` 恒为 ``"unknown"``。
    """
    np = require_numpy()
    size = _check_voxel_size(voxel_size)
    plane_up = str(plane).upper()
    if plane_up not in _AXIS:
        raise PointCloudError("invalid_plane", f"plane 只支持 {'/'.join(PLANES)}，实际 {plane!r}")
    if isinstance(max_grid_cells, bool) or int(max_grid_cells) <= 0:
        raise PointCloudError("invalid_threshold", "max_grid_cells 必须为正整数")
    ax0, ax1 = _AXIS[plane_up]
    arr = as_points(data_or_points)
    pts2d = arr[:, [ax0, ax1]]
    hull = _convex_hull_2d(pts2d)

    lo = pts2d.min(axis=0)
    hi = pts2d.max(axis=0)
    dims = [max(1, int(math.ceil(float(hi[k] - lo[k]) / size))) for k in (0, 1)]
    if dims[0] * dims[1] > int(max_grid_cells):
        raise PointCloudError(
            "grid_too_large",
            f"覆盖格数 {dims[0] * dims[1]} 超过上限 {int(max_grid_cells)}，请增大 voxel_size 或先降采样",
            {"grid_dims": dims, "max_grid_cells": int(max_grid_cells)},
        )
    idx = np.floor((pts2d - lo) / size).astype(np.int64)
    idx[:, 0] = np.clip(idx[:, 0], 0, dims[0] - 1)
    idx[:, 1] = np.clip(idx[:, 1], 0, dims[1] - 1)
    # 每格点数：用字典累加（格数由调用方 voxel_size 决定，合成规模可控；
    # 大规模使用时上层应先降采样再调用，本函数不静默截断点数）
    cell_counts: dict[tuple[int, int], int] = {}
    for a, b in idx:
        key = (int(a), int(b))
        cell_counts[key] = cell_counts.get(key, 0) + 1

    if low_density_max_points is not None:
        if isinstance(low_density_max_points, bool) or int(low_density_max_points) < 0:
            raise PointCloudError("invalid_threshold", "low_density_max_points 必须为非负整数")
        low_threshold: int | None = int(low_density_max_points)
    else:
        low_threshold = None

    gap_cells: list[dict] = []
    low_density_cells: list[dict] = []
    outside_hull_cells = 0
    inside_total = 0
    occupied_inside = 0
    for b in range(dims[1]):
        for a in range(dims[0]):
            cx = float(lo[0] + (a + 0.5) * size)
            cy = float(lo[1] + (b + 0.5) * size)
            if not _point_in_hull(cx, cy, hull):
                outside_hull_cells += 1
                continue
            inside_total += 1
            count = cell_counts.get((a, b), 0)
            cell_range = {
                "cell": [a, b],
                "range_axis0": [float(lo[0] + a * size), float(lo[0] + (a + 1) * size)],
                "range_axis1": [float(lo[1] + b * size), float(lo[1] + (b + 1) * size)],
                "point_count": int(count),
            }
            if count == 0:
                gap_cells.append(cell_range)
            else:
                occupied_inside += 1
                if low_threshold is not None and count <= low_threshold:
                    low_density_cells.append(cell_range)

    return {
        "plane": plane_up,
        "axes": [plane_up[0], plane_up[1]],
        "voxel_size": size,
        "grid_dims": dims,
        "total_grid_cells": int(dims[0] * dims[1]),
        "cells_inside_convex_hull": int(inside_total),
        "cells_outside_convex_hull": int(outside_hull_cells),
        "occupied_cells_inside_hull": int(occupied_inside),
        "coverage_fraction_inside_hull": (occupied_inside / inside_total) if inside_total else None,
        "zero_density_gap_cells": gap_cells,
        "zero_density_gap_cell_count": len(gap_cells),
        "low_density_cells": low_density_cells if low_threshold is not None else None,
        "low_density_cell_count": len(low_density_cells) if low_threshold is not None else None,
        "low_density_max_points": low_threshold,
        "convex_hull_2d": [[float(x), float(y)] for x, y in hull],
        "conclusion": "unknown",
        "conclusion_reason": "zero_or_low_density_means_no_returned_points_not_evidence_about_space",
    }
