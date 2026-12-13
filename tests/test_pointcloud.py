"""Phase 15 点云管线测试：合成夹具（固定 seed）、LAS/LAZ/PLY/PCD 读取、统计、
降采样、配准、覆盖缺口、SVG/JSON 报告与显式负例。

全部为内存合成数据（房间壳体：墙/地 0.05 m 网格 + 5 mm 噪声、已知门洞），
不含真实项目资料与私有路径。坐标单位声明仅用于测试口径本身。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

needs_laspy = pytest.mark.skipif(importlib.util.find_spec("laspy") is None, reason="需要 laspy（extra: pointcloud）")
needs_open3d = pytest.mark.skipif(importlib.util.find_spec("open3d") is None, reason="需要 open3d（extra: pointcloud）")

LAS_OFFSET = np.array([500000.0, 4000000.0, 500.0])
LAS_SCALE = 0.001
WGS84_WKT = (
    'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
    'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]'
)


def _make_room_points(seed: int = 42) -> np.ndarray:
    """6×4×3 m 房间壳体（地+四墙，05m 网格，5mm 高斯噪声），南墙已知门洞。"""
    rng = np.random.default_rng(seed)
    parts: list[np.ndarray] = []
    xs = np.arange(0, 6.0001, 0.05)
    ys = np.arange(0, 4.0001, 0.05)
    zs = np.arange(0, 3.0001, 0.05)
    X, Y = np.meshgrid(xs, ys)
    parts.append(np.column_stack([X.ravel(), Y.ravel(), np.zeros(X.size)]))
    for xw in (0.0, 6.0):
        X2, Z2 = np.meshgrid(ys, zs)
        parts.append(np.column_stack([np.full(X2.size, xw), X2.ravel(), Z2.ravel()]))
    for yw in (0.0, 4.0):
        X3, Z3 = np.meshgrid(xs, zs)
        keep = np.ones(X3.size, dtype=bool)
        if yw == 0.0:  # 门洞：x∈[2.5,3.4]、z<=2.1 处不生成点
            keep = ~((X3.ravel() >= 2.5) & (X3.ravel() <= 3.4) & (Z3.ravel() <= 2.1))
        parts.append(np.column_stack([X3.ravel()[keep], np.full(int(keep.sum()), yw), Z3.ravel()[keep]]))
    # 非对称内部构件（柱面+台面），避免配准落入对称房间的等价解
    X4, Z4 = np.meshgrid(np.arange(1.0, 1.5001, 0.05), zs)
    parts.append(np.column_stack([X4.ravel(), np.full(X4.size, 3.0), Z4.ravel()]))
    X5, Y5 = np.meshgrid(np.arange(1.0, 1.5001, 0.05), np.arange(2.5, 3.0001, 0.05))
    parts.append(np.column_stack([X5.ravel(), Y5.ravel(), np.full(X5.size, 1.2)]))
    pts = np.vstack(parts).astype(np.float64)
    pts = pts + rng.normal(0.0, 0.005, pts.shape)
    return pts


def _make_wall_points() -> np.ndarray:
    """XZ 平面墙（6×3 m，0.05m 网格）+ 矩形门洞，y=0。"""
    xs = np.arange(0, 6.0001, 0.05)
    zs = np.arange(0, 3.0001, 0.05)
    X, Z = np.meshgrid(xs, zs)
    keep = ~((X >= 2.5) & (X <= 3.4) & (Z <= 2.1))
    return np.column_stack([X[keep], np.zeros(int(keep.sum())), Z[keep]]).astype(np.float64)


def _write_las(path: Path, points_local: np.ndarray, *, with_crs: bool = True) -> Path:
    laspy = pytest.importorskip("laspy")
    header = laspy.LasHeader(point_format=3, version="1.4")
    header.scales = np.array([LAS_SCALE] * 3)
    header.offsets = LAS_OFFSET
    if with_crs:
        from laspy.vlrs.known import WktCoordinateSystemVlr

        header.vlrs.append(WktCoordinateSystemVlr(WGS84_WKT))
    las = laspy.LasData(header)
    absolute = points_local + LAS_OFFSET
    las.x = absolute[:, 0]
    las.y = absolute[:, 1]
    las.z = absolute[:, 2]
    las.classification = np.where(points_local[:, 2] < 0.1, 2, 1).astype(np.uint8)
    las.return_number = np.ones(len(points_local), dtype=np.uint8)
    las.number_of_returns = np.ones(len(points_local), dtype=np.uint8)
    las.write(str(path))
    return path


def _write_open3d(path: Path, points: np.ndarray) -> Path:
    o3d = pytest.importorskip("open3d")
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(np.asarray(points, dtype=np.float64))
    assert o3d.io.write_point_cloud(str(path), pcd)
    return path


# ---------------------------------------------------------------------------
# 读取：LAS/LAZ 坐标还原、Header 对账、CRS、分类/回波
# ---------------------------------------------------------------------------

@needs_laspy
def test_las_read_restores_large_offset_coordinates(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import read_point_cloud

    src = _make_room_points()
    path = _write_las(tmp_path / "room.las", src)
    data = read_point_cloud(path, chunk_size=10_000)  # 小 chunk 强制多分块流式读取

    assert data.points.dtype == np.float64
    assert len(data) == len(src)
    assert data.metadata["header_point_count"] == len(src)
    assert data.metadata["point_count_measured"] == len(src)
    assert data.metadata["file_bytes"] == path.stat().st_size > 0
    assert data.metadata["point_format"] == 3
    assert data.metadata["scale"] == [LAS_SCALE] * 3
    assert data.metadata["offset"] == LAS_OFFSET.tolist()
    # scale=0.001 量化误差 ≤0.0005，容差取 0.0015
    assert float(np.abs(data.points - (src + LAS_OFFSET)).max()) <= 0.0015
    assert data.points[:, 0].min() > 499_999.0  # 大坐标已还原（未停留在局部坐标）
    assert data.classifications is not None
    assert set(np.unique(data.classifications).tolist()) <= {1, 2}
    assert data.return_numbers is not None and int(data.return_numbers.min()) == 1
    assert data.number_of_returns is not None
    crs = data.metadata["crs"]
    assert "WGS 84" in (crs["wkt"] or "")  # pyproj 不在 extra 内时保留 WKT、epsg=None
    assert crs["status"] in ("wkt_only", "epsg_known")
    if crs["status"] == "wkt_only":
        assert crs["epsg"] is None


@needs_laspy
def test_las_without_crs_is_unknown_not_guessed(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import read_point_cloud

    path = _write_las(tmp_path / "nocrs.las", _make_wall_points(), with_crs=False)
    data = read_point_cloud(path)
    assert data.metadata["crs"] == {"status": "unknown", "epsg": None, "wkt": None, "source": "none"}
    assert data.metadata["units"] == "unknown"
    assert data.metadata["measurement_allowed"] is False


@needs_laspy
@needs_open3d
def test_laz_read_roundtrip(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import read_point_cloud

    src = _make_room_points(seed=7)
    path = _write_las(tmp_path / "room.laz", src)
    data = read_point_cloud(path, chunk_size=20_000)
    assert len(data) == len(src)
    assert float(np.abs(data.points - (src + LAS_OFFSET)).max()) <= 0.0015


@needs_open3d
def test_ply_pcd_xyz_read_counts_and_bounds(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import read_point_cloud
    from tenderblueprint.pointcloud.stats import bounding_box

    src = _make_room_points()
    for ext in ("ply", "pcd", "xyz"):
        path = _write_open3d(tmp_path / f"room.{ext}", src)
        data = read_point_cloud(path)
        assert len(data) == len(src), ext
        assert data.metadata["header_point_count"] is None
        assert data.metadata["format"] == ext
        span = bounding_box(data)["span"]
        assert span[0] == pytest.approx(6.04, abs=0.1)
        assert span[1] == pytest.approx(4.04, abs=0.1)
        assert span[2] == pytest.approx(3.04, abs=0.1)


# ---------------------------------------------------------------------------
# 统计：包围盒/体素密度（调用方阈值）/重复点/单位纪律
# ---------------------------------------------------------------------------

def test_bounding_box_exact_for_known_points() -> None:
    from tenderblueprint.pointcloud.stats import bounding_box

    pts = np.array([[0.0, 0.0, 0.0], [6.0, 4.0, 3.0], [1.0, 2.0, 1.5]])
    bbox = bounding_box(pts)
    assert bbox["min"] == [0.0, 0.0, 0.0]
    assert bbox["max"] == [6.0, 4.0, 3.0]
    assert bbox["span"] == [6.0, 4.0, 3.0]
    assert bbox["point_count"] == 3


def test_voxel_density_max_boundary_belongs_to_last_cell() -> None:
    from tenderblueprint.pointcloud.stats import voxel_density

    corners = np.indices((2, 2, 2)).reshape(3, -1).T
    density = voxel_density(corners, 1.0, low_density_max_points=2)
    assert density["total_grid_voxels"] == density["occupied_voxels"] == 1
    assert density["occupancy_fraction"] == 1.0
    assert density["max_points_per_voxel"] == 8
    assert density["low_density_voxel_count"] == 0
    assert sum(density["points_per_voxel_histogram"]["counts"]) == 1
    line = voxel_density([(-1, 0, 0), (0, 0, 0), (1, 0, 0)], 1.0)
    assert line["grid_dims"] == [2, 1, 1]
    assert line["occupied_voxels"] == 2
    assert line["max_points_per_voxel"] == 2


def test_voxel_density_requires_caller_threshold_for_low_density() -> None:
    from tenderblueprint.pointcloud.stats import voxel_density

    pts = _make_room_points()
    no_threshold = voxel_density(pts, 0.1)
    assert no_threshold["low_density_status"] == "requires_caller_threshold"
    assert no_threshold["low_density_voxel_fraction"] is None
    with_threshold = voxel_density(pts, 0.1, low_density_max_points=2)
    assert with_threshold["low_density_status"] == "computed_with_caller_threshold"
    assert 0.0 <= with_threshold["low_density_voxel_fraction"] <= 1.0
    assert sum(with_threshold["points_per_voxel_histogram"]["counts"]) == with_threshold["occupied_voxels"]
    assert with_threshold["total_grid_voxels"] > with_threshold["occupied_voxels"]


def test_duplicate_points_are_counted_not_silently_dropped() -> None:
    from tenderblueprint.pointcloud.stats import duplicate_stats

    base = _make_wall_points()
    dup = np.vstack([base, base[:100]])
    stats = duplicate_stats(dup)
    assert stats["point_count"] == len(base) + 100
    assert stats["duplicate_point_count"] == 100
    assert stats["duplicate_fraction"] == pytest.approx(100 / (len(base) + 100))


@needs_laspy
def test_units_unknown_blocks_measurement_claim(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import PointCloudError, read_point_cloud
    from tenderblueprint.pointcloud.stats import cloud_summary

    path = _write_las(tmp_path / "units.las", _make_wall_points())
    data = read_point_cloud(path)  # 未声明单位：读取成功但禁止计量结论
    with pytest.raises(PointCloudError) as excinfo:
        cloud_summary(data, require_units=True)
    assert excinfo.value.code == "units_unknown"

    declared = read_point_cloud(path, units="m")
    summary = cloud_summary(declared, require_units=True)
    assert summary["units"] == "m" and summary["measurement_allowed"] is True


# ---------------------------------------------------------------------------
# 降采样与配准
# ---------------------------------------------------------------------------

@needs_open3d
def test_voxel_down_sample_retention_monotonic_and_deterministic() -> None:
    from tenderblueprint.pointcloud.process import voxel_down_sample

    pts = _make_room_points()
    fine = voxel_down_sample(pts, 0.1, seed=0)
    coarse = voxel_down_sample(pts, 0.25, seed=0)
    repeat = voxel_down_sample(pts, 0.1, seed=0)
    assert 0 < len(coarse.points) < len(fine.points) < len(pts)
    assert fine.retention_rate == pytest.approx(len(fine.points) / len(pts))
    assert coarse.retention_rate < fine.retention_rate
    assert np.array_equal(fine.points, repeat.points)  # 固定 seed/确定性算法同输入同输出
    assert fine.to_dict()["seed"] == 0


@needs_open3d
def test_registration_recovers_known_transform_with_outliers() -> None:
    from tenderblueprint.pointcloud.process import register_clouds

    rng = np.random.default_rng(11)
    src = _make_room_points()
    ang_z, ang_x = np.deg2rad(5.0), np.deg2rad(2.0)
    Rz = np.array([[np.cos(ang_z), -np.sin(ang_z), 0], [np.sin(ang_z), np.cos(ang_z), 0], [0, 0, 1.0]])
    Rx = np.array([[1.0, 0, 0], [0, np.cos(ang_x), -np.sin(ang_x)], [0, np.sin(ang_x), np.cos(ang_x)]])
    R_true = Rz @ Rx
    t_true = np.array([0.35, -0.2, 0.12])
    tgt_clean = src @ R_true.T + t_true + rng.normal(0.0, 0.002, src.shape)  # 独立小噪声
    n_out = int(round(0.2 * len(tgt_clean) / 0.8))  # 离群点约占总量 20%
    outliers = rng.uniform(low=[-1, -1, -0.5], high=[7, 5, 3.5], size=(n_out, 3))
    tgt = np.vstack([tgt_clean, outliers])
    rng.shuffle(tgt)
    src_shuffled = src.copy()
    rng.shuffle(src_shuffled)

    result = register_clouds(src_shuffled, tgt, voxel_size=0.05, seed=0)
    report = result.to_dict()
    T = np.asarray(report["transformation"])
    assert T.shape == (4, 4)
    cosang = np.clip((np.trace(T[:3, :3] @ R_true.T) - 1) / 2, -1, 1)
    rot_err_deg = float(np.rad2deg(np.arccos(cosang)))
    trans_err = float(np.linalg.norm(T[:3, 3] - t_true))
    assert rot_err_deg < 1.0
    assert trans_err < 0.05
    assert report["fitness"] >= 0.1
    assert report["inlier_rmse"] < 0.075
    assert report["overlap_fraction"] > 0.8
    assert report["correspondence_distance"]["count"] == len(src)
    assert report["correspondence_distance"]["p95"] < 0.1
    # Open3D 不报告实际迭代轮数：上限与实测字段分开，不冒充
    assert report["iteration_limit"] == 100 and report["backend_iterations"] is None


@needs_open3d
def test_registration_without_overlap_fails_explicitly() -> None:
    from tenderblueprint.pointcloud.process import RegistrationError, register_clouds

    # 几何上不可刚体对齐的一对：球壳面 vs 远处有限平面片（稠密点团会被平面插入
    # 造成伪高 fitness，故选特征与曲率都不同的确定性几何作无重叠负例）
    n = 800
    idx = np.arange(n)
    phi = np.arccos(1 - 2 * (idx + 0.5) / n)
    theta = np.pi * (1 + 5**0.5) * idx
    sphere = np.column_stack(
        [2 * np.sin(phi) * np.cos(theta), 2 * np.sin(phi) * np.sin(theta), 2 * np.cos(phi)]
    )
    gx, gy = np.meshgrid(np.arange(-1, 1.01, 0.1), np.arange(-1, 1.01, 0.1))
    plane = np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, 20.0)])
    with pytest.raises(RegistrationError) as excinfo:
        register_clouds(sphere, plane, voxel_size=0.1, seed=0,
                        min_fitness=0.5, min_overlap_fraction=0.5)
    assert excinfo.value.code == "no_overlap"
    assert excinfo.value.details["fitness"] < 0.5
    assert "transformation" not in excinfo.value.details  # 不返回单位阵/结果顶替


# ---------------------------------------------------------------------------
# 覆盖缺口：零密度只能 unknown
# ---------------------------------------------------------------------------

def test_coverage_gaps_zero_density_door_is_unknown_only() -> None:
    from tenderblueprint.pointcloud.gaps import coverage_gaps

    wall = _make_wall_points()
    gaps = coverage_gaps(wall, voxel_size=0.1, plane="XZ", low_density_max_points=1)
    assert gaps["conclusion"] == "unknown"
    assert gaps["zero_density_gap_cell_count"] > 100
    assert gaps["coverage_fraction_inside_hull"] < 1.0
    door_cells = [
        c for c in gaps["zero_density_gap_cells"]
        if 2.6 <= c["range_axis0"][0] <= 3.3 and c["range_axis1"][1] <= 2.0
    ]
    assert door_cells, "门洞区域应被列为零密度缺口格"
    dumped = json.dumps(gaps, ensure_ascii=False)
    for forbidden in ("无障碍", "可通行", "clear_space", "passable"):
        assert forbidden not in dumped


def test_coverage_gaps_room_top_view_conclusion_unknown() -> None:
    from tenderblueprint.pointcloud.gaps import coverage_gaps

    gaps = coverage_gaps(_make_room_points(), voxel_size=0.25, plane="XY")
    assert gaps["conclusion"] == "unknown"
    assert gaps["low_density_cells"] is None  # 未传调用方阈值则不判定低密度
    assert gaps["cells_inside_convex_hull"] > 0
    assert 0.0 <= gaps["coverage_fraction_inside_hull"] <= 1.0


# ---------------------------------------------------------------------------
# 报告：SVG 三视图 + JSON/CSV
# ---------------------------------------------------------------------------

@needs_laspy
@needs_open3d
def test_report_writes_svg_json_csv(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.report import write_report

    path = _write_las(tmp_path / "room.las", _make_room_points())
    from tenderblueprint.pointcloud.io import read_point_cloud

    data = read_point_cloud(path)
    result = write_report(data, tmp_path / "report", voxel_size=0.25, low_density_max_points=2, gap_plane="XY")
    assert result["concept_only"] is True
    assert result["conclusion_for_unseen_regions"] == "unknown"
    svg = Path(result["svg_path"]).read_text(encoding="utf-8")
    assert "concept_only" in svg and "<svg" in svg
    for label in ("XY", "XZ", "YZ"):
        assert label in svg
    assert result["tool_versions"]["laspy"] != "unavailable"
    assert result["tool_versions"]["open3d"] != "unavailable"
    doc = json.loads(Path(result["json_path"]).read_text(encoding="utf-8"))
    assert doc["concept_only"] is True and doc["gpu_used"] is False
    assert doc["coverage_gaps"]["conclusion"] == "unknown"
    csv_text = Path(result["csv_path"]).read_text(encoding="utf-8")
    assert csv_text.startswith("metric,value") and "point_count" in csv_text


# ---------------------------------------------------------------------------
# 负例：空/截断/不支持格式/缺失/参数非法（显式错误，不吞异常）
# ---------------------------------------------------------------------------

@needs_laspy
def test_empty_and_truncated_las_rejected(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import PointCloudError, read_point_cloud

    empty = tmp_path / "empty.las"
    empty.write_bytes(b"")
    with pytest.raises(PointCloudError) as e1:
        read_point_cloud(empty)
    assert e1.value.code == "empty_file"

    good = _write_las(tmp_path / "good.las", _make_wall_points())
    raw = good.read_bytes()
    truncated = tmp_path / "truncated.las"
    truncated.write_bytes(raw[: len(raw) // 2])
    with pytest.raises(PointCloudError) as e2:
        read_point_cloud(truncated)
    assert e2.value.code == "truncated_or_corrupt"


def test_missing_and_unsupported_format_rejected(tmp_path: Path) -> None:
    from tenderblueprint.pointcloud.io import PointCloudError, read_point_cloud

    with pytest.raises(PointCloudError) as e1:
        read_point_cloud(tmp_path / "missing.las")
    assert e1.value.code == "file_not_found"

    fake_rvt = tmp_path / "model.rvt"
    fake_rvt.write_bytes(b"not a point cloud")
    with pytest.raises(PointCloudError) as e2:
        read_point_cloud(fake_rvt)
    assert e2.value.code == "unsupported_format"


def test_invalid_voxel_and_plane_rejected() -> None:
    from tenderblueprint.pointcloud.gaps import coverage_gaps
    from tenderblueprint.pointcloud.io import PointCloudError
    from tenderblueprint.pointcloud.stats import voxel_density

    pts = _make_wall_points()
    with pytest.raises(PointCloudError) as e1:
        voxel_density(pts, 0)
    assert e1.value.code == "invalid_voxel_size"
    with pytest.raises(PointCloudError) as e2:
        coverage_gaps(pts, voxel_size=0.1, plane="AB")
    assert e2.value.code == "invalid_plane"
    with pytest.raises(PointCloudError) as e3:
        voxel_density(np.empty((0, 3)), 0.1)
    assert e3.value.code == "empty_point_cloud"
