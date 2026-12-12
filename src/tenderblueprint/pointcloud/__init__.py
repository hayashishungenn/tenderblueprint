"""点云最小真实管线（Phase 15，ADR-0052）：LAS/LAZ/PLY/PCD 读取、统计、
降采样、配准、覆盖缺口与无 GPU 报告。

懒加载：未安装 pointcloud extra 时本包仍可 import，调用具体函数才报
``backend_missing``；核心流程不依赖本包。不可见区域结论恒为 ``unknown``。
"""

from __future__ import annotations

__all__ = [
    "PointCloudError",
    "PointCloudData",
    "read_point_cloud",
    "read_las",
    "read_open_point_cloud",
    "bounding_box",
    "voxel_density",
    "cloud_summary",
    "duplicate_stats",
    "voxel_down_sample",
    "register_clouds",
    "RegistrationError",
    "coverage_gaps",
    "orthographic_projections_svg",
    "write_report",
    "tool_versions",
]

_LAZY = {
    "PointCloudError": (".io", "PointCloudError"),
    "PointCloudData": (".io", "PointCloudData"),
    "read_point_cloud": (".io", "read_point_cloud"),
    "read_las": (".io", "read_las"),
    "read_open_point_cloud": (".io", "read_open_point_cloud"),
    "bounding_box": (".stats", "bounding_box"),
    "voxel_density": (".stats", "voxel_density"),
    "cloud_summary": (".stats", "cloud_summary"),
    "duplicate_stats": (".stats", "duplicate_stats"),
    "voxel_down_sample": (".process", "voxel_down_sample"),
    "register_clouds": (".process", "register_clouds"),
    "RegistrationError": (".process", "RegistrationError"),
    "coverage_gaps": (".gaps", "coverage_gaps"),
    "orthographic_projections_svg": (".report", "orthographic_projections_svg"),
    "write_report": (".report", "write_report"),
    "tool_versions": (".report", "tool_versions"),
}


def __getattr__(name: str):
    if name in _LAZY:
        from importlib import import_module

        module_path, attr = _LAZY[name]
        return getattr(import_module(module_path, __package__), attr)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
