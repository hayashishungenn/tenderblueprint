"""点云处理（Phase 15）：体素降采样与 FPFH+ICP 配准。

- 降采样：Open3D ``voxel_down_sample``（体素质心平均，确定性）；
  ``seed`` 固定写入结果以保证调用可复现（Open3D 体素降采样本身不依赖随机数，
  seed 字段用于上层流水线统一记录运行参数）。
- 配准：FPFH 特征 + 双全局候选（RANSAC 高迭代与 FGR，均为 Open3D）
  → 按 fitness 选优 → ICP 精配准（Open3D point-to-point），返回 fitness /
  inlier RMSE / 对应距离统计 / 变换矩阵 / 重叠占比。单次 RANSAC 低迭代
  在平面壳体上实测会落入对称错解，故候选选优不依赖单一全局结果。
  无重叠或失败显式抛 ``registration_failed``（含诊断值），
  禁止用单位阵或上次结果顶替冒充配准成功。
- 迭代次数：Open3D RegistrationResult 不暴露实际迭代轮数，故同时报告
  ``iteration_limit``（配置上限）与 ``backend_iterations=None``（后端未报告），
  不把上限冒充为实测轮数。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .io import PointCloudData, PointCloudError, require_numpy
from .stats import _check_voxel_size, as_points

__all__ = [
    "DownSampleResult",
    "RegistrationResult",
    "RegistrationError",
    "voxel_down_sample",
    "register_clouds",
]


class RegistrationError(PointCloudError):
    """配准失败（无重叠/不收敛/变换非法）。details 含本次诊断数值。"""


@dataclass
class DownSampleResult:
    points: Any  # numpy.ndarray float64 (M, 3)
    voxel_size: float
    seed: int
    input_count: int
    backend: str

    @property
    def retention_rate(self) -> float:
        return (len(self.points) / self.input_count) if self.input_count else 0.0

    def to_dict(self) -> dict:
        return {
            "voxel_size": self.voxel_size,
            "seed": self.seed,
            "input_count": self.input_count,
            "output_count": int(len(self.points)),
            "retention_rate": self.retention_rate,
            "backend": self.backend,
        }


@dataclass
class RegistrationResult:
    transformation: Any  # numpy.ndarray (4,4)，把 source 变换到 target 坐标系
    fitness: float
    inlier_rmse: float
    overlap_fraction: float
    correspondence_distances: Any  # numpy.ndarray：source→target 最近邻距离（变换后）
    voxel_size: float
    seed: int
    backend: str
    iteration_limit: int
    diagnostics: dict

    def to_dict(self) -> dict:
        import numpy as _np  # 已由 require_numpy 保证可用性脉络

        dists = _np.asarray(self.correspondence_distances, dtype=_np.float64)
        return {
            "transformation": [[float(v) for v in row] for row in _np.asarray(self.transformation)],
            "fitness": float(self.fitness),
            "inlier_rmse": float(self.inlier_rmse),
            "overlap_fraction": float(self.overlap_fraction),
            "voxel_size": self.voxel_size,
            "seed": self.seed,
            "backend": self.backend,
            "iteration_limit": self.iteration_limit,
            "backend_iterations": None,
            "correspondence_distance": {
                "count": int(dists.size),
                "mean": float(dists.mean()) if dists.size else None,
                "median": float(_np.median(dists)) if dists.size else None,
                "p95": float(_np.percentile(dists, 95)) if dists.size else None,
                "max": float(dists.max()) if dists.size else None,
            },
            **self.diagnostics,
        }


def _open3d_pcd(np, arr):
    import open3d as o3d

    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(np.asarray(arr, dtype=np.float64))
    return pcd


def voxel_down_sample(data_or_points, voxel_size, *, seed: int = 0) -> DownSampleResult:
    """体素降采样（Open3D 质心平均）。seed 固定记录；结果确定性可复现。"""
    np = require_numpy()
    size = _check_voxel_size(voxel_size)
    arr = as_points(data_or_points)
    try:
        import open3d as o3d  # noqa: F401
    except ImportError as exc:
        raise PointCloudError(
            "backend_missing",
            f"open3d 未安装，无法体素降采样（请安装 pointcloud extra）: {exc}",
        ) from exc
    pcd = _open3d_pcd(np, arr)
    down = pcd.voxel_down_sample(size)
    out = np.asarray(down.points, dtype=np.float64)
    if out.shape[0] == 0:
        raise PointCloudError("empty_point_cloud", "降采样后无有效点（voxel_size 异常）")
    return DownSampleResult(
        points=out, voxel_size=size, seed=int(seed),
        input_count=int(arr.shape[0]), backend="open3d",
    )


def register_clouds(
    source,
    target,
    *,
    voxel_size: float = 0.05,
    seed: int = 0,
    max_icp_iterations: int = 100,
    ransac_max_iterations: int = 100_000,
    min_fitness: float = 0.1,
    min_overlap_fraction: float = 0.1,
    max_correspondence_distance: float | None = None,
) -> RegistrationResult:
    """FPFH 全局配准（RANSAC/FGR 双候选选优）+ ICP 精配准，把 source 对齐到 target。

    返回的 ``transformation`` 满足 ``target ≈ transformation · source``。
    任一失败判据（fitness/重叠低于调用方下限、变换非刚体、无对应）都抛
    ``RegistrationError`` 并附诊断值，绝不返回单位阵冒充成功。
    """
    np = require_numpy()
    size = _check_voxel_size(voxel_size)
    src = as_points(source)
    tgt = as_points(target)
    if src.shape[0] < 10 or tgt.shape[0] < 10:
        raise RegistrationError(
            "insufficient_points",
            f"配准点数不足（source={src.shape[0]}, target={tgt.shape[0]}，各至少 10）",
        )
    if max_correspondence_distance is None:
        max_corr = size * 1.5
    else:
        max_corr = float(max_correspondence_distance)
        if not math.isfinite(max_corr) or max_corr <= 0:
            raise RegistrationError("invalid_distance", "max_correspondence_distance 必须为正有限数")
    try:
        import open3d as o3d
    except ImportError as exc:
        raise PointCloudError(
            "backend_missing",
            f"open3d 未安装，无法配准（请安装 pointcloud extra）: {exc}",
        ) from exc

    # Open3D RANSAC 使用内部随机数；固定 seed 保证同输入可复现
    try:
        o3d.utility.random.seed(int(seed))
    except Exception:
        pass

    def _prepare(arr):
        pcd = _open3d_pcd(np, arr)
        down = pcd.voxel_down_sample(size)
        radius_normal = size * 2.0
        down.estimate_normals(
            o3d.geometry.KDTreeSearchParamHybrid(radius=radius_normal, max_nn=30)
        )
        fpfh = o3d.pipelines.registration.compute_fpfh_feature(
            down,
            o3d.geometry.KDTreeSearchParamHybrid(radius=size * 5.0, max_nn=100),
        )
        return down, fpfh

    try:
        src_down, src_fpfh = _prepare(src)
        tgt_down, tgt_fpfh = _prepare(tgt)
        if len(src_down.points) < 10 or len(tgt_down.points) < 10:
            raise RegistrationError(
                "insufficient_points",
                f"降采样后点数不足（source_down={len(src_down.points)}, target_down={len(tgt_down.points)}）",
                {"voxel_size": size},
            )
        estimation = o3d.pipelines.registration.TransformationEstimationPointToPoint(False)
        criteria = o3d.pipelines.registration.RANSACConvergenceCriteria(
            int(ransac_max_iterations), 0.999
        )
        global_result = o3d.pipelines.registration.registration_ransac_based_on_feature_matching(
            src_down, tgt_down, src_fpfh, tgt_fpfh, True, max_corr, estimation,
            3, [o3d.pipelines.registration.CorrespondenceCheckerBasedOnEdgeLength(0.9),
                o3d.pipelines.registration.CorrespondenceCheckerBasedOnDistance(max_corr)],
            criteria,
        )
        fgr_option = o3d.pipelines.registration.FastGlobalRegistrationOption(
            maximum_correspondence_distance=float(max_corr)
        )
        fgr_result = o3d.pipelines.registration.registration_fgr_based_on_feature_matching(
            src_down, tgt_down, src_fpfh, tgt_fpfh, fgr_option
        )
        # 双候选在同一降采样点云上按 fitness（平手比 RMSE）选优，
        # 避免单一全局方法在对称/平面结构上落入错解后被 ICP 锁死。
        candidate_reports: dict[str, dict[str, float]] = {}
        for cand_name, cand_result in (("ransac", global_result), ("fgr", fgr_result)):
            cand_T = np.asarray(cand_result.transformation, dtype=np.float64)
            if cand_T.shape != (4, 4) or not np.isfinite(cand_T).all():
                candidate_reports[cand_name] = {"fitness": 0.0, "inlier_rmse": 1e30}
                continue
            ev = o3d.pipelines.registration.evaluate_registration(
                src_down, tgt_down, max_corr, cand_T
            )
            candidate_reports[cand_name] = {
                "fitness": float(ev.fitness),
                "inlier_rmse": float(ev.inlier_rmse),
            }
        selected_method = max(
            candidate_reports,
            key=lambda n: (candidate_reports[n]["fitness"], -candidate_reports[n]["inlier_rmse"]),
        )
        global_result = global_result if selected_method == "ransac" else fgr_result
        initial = np.asarray(global_result.transformation, dtype=np.float64)

        src_full = _open3d_pcd(np, src)
        tgt_full = _open3d_pcd(np, tgt)
        src_full.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=size * 2.0, max_nn=30))
        tgt_full.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=size * 2.0, max_nn=30))
        icp_criteria = o3d.pipelines.registration.ICPConvergenceCriteria(
            max_iteration=int(max_icp_iterations)
        )
        icp_result = o3d.pipelines.registration.registration_icp(
            src_full, tgt_full, max_corr, initial,
            o3d.pipelines.registration.TransformationEstimationPointToPoint(False),
            icp_criteria,
        )
        transform = np.asarray(icp_result.transformation, dtype=np.float64)
    except RegistrationError:
        raise
    except Exception as exc:
        raise RegistrationError(
            "registration_failed", f"FPFH/ICP 配准执行失败: {exc}", {"voxel_size": size, "seed": int(seed)}
        ) from exc

    if transform.shape != (4, 4) or not np.isfinite(transform).all():
        raise RegistrationError("registration_failed", "配准返回非法变换矩阵", {"transformation": transform.tolist()})
    rotation = transform[:3, :3]
    det = float(np.linalg.det(rotation))
    ortho_err = float(np.max(np.abs(rotation @ rotation.T - np.eye(3))))
    if abs(det - 1.0) > 1e-3 or ortho_err > 1e-3:
        raise RegistrationError(
            "registration_failed",
            f"配准变换不是刚体变换（det={det:.6f}, ortho_err={ortho_err:.2e}）",
            {"det": det, "orthogonality_error": ortho_err},
        )

    # 后端 fitness/inlier_rmse（在原始点云、max_corr 阈值下评估；
    # 必须传入 transform，否则 Open3D 默认按单位阵评估而得到错误 fitness）
    evaluated = o3d.pipelines.registration.evaluate_registration(
        src_full, tgt_full, max_corr, transform
    )
    fitness = float(evaluated.fitness)
    inlier_rmse = float(evaluated.inlier_rmse)

    # 对应距离与重叠占比：变换后 source 到 target 的最近邻距离（Open3D）
    transformed_pcd = _open3d_pcd(np, src)
    transformed_pcd.transform(transform)
    dists = np.asarray(transformed_pcd.compute_point_cloud_distance(tgt_full), dtype=np.float64)
    overlap = float((dists <= max_corr).mean()) if dists.size else 0.0

    diagnostics = {
        "max_correspondence_distance": float(max_corr),
        "rotation_determinant": det,
        "orthogonality_error": ortho_err,
        "source_point_count": int(src.shape[0]),
        "target_point_count": int(tgt.shape[0]),
        "global_fitness": float(global_result.fitness),
        "global_inlier_rmse": float(global_result.inlier_rmse),
        "global_method_selected": selected_method,
        "global_candidates": candidate_reports,
        "ransac_max_iterations": int(ransac_max_iterations),
    }
    if fitness < float(min_fitness) or overlap < float(min_overlap_fraction) or dists.size == 0:
        raise RegistrationError(
            "no_overlap" if (fitness < float(min_fitness) or overlap < float(min_overlap_fraction)) else "registration_failed",
            "配准未达调用方下限：fitness 或重叠占比过低，判定无有效重叠（不返回单位阵顶替）",
            {
                "fitness": fitness,
                "inlier_rmse": inlier_rmse,
                "overlap_fraction": overlap,
                "min_fitness": float(min_fitness),
                "min_overlap_fraction": float(min_overlap_fraction),
                **diagnostics,
            },
        )
    return RegistrationResult(
        transformation=transform,
        fitness=fitness,
        inlier_rmse=inlier_rmse,
        overlap_fraction=overlap,
        correspondence_distances=dists,
        voxel_size=size,
        seed=int(seed),
        backend="open3d_fpfh_ransac_fgr_icp",
        iteration_limit=int(max_icp_iterations),
        diagnostics=diagnostics,
    )
