"""点云报告（Phase 15）：无 GPU 三视图正交投影 SVG + 数值表 JSON/CSV。

SVG 直接由本模块生成（不依赖 matplotlib/Open3D 离屏渲染），图中标注
``concept_only`` 与工具链版本。报告只陈述数值与覆盖状态，缺口结论恒为
``unknown``（见 gaps.py）。
"""

from __future__ import annotations

import csv
import io as _io
import json
import platform
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from .gaps import coverage_gaps
from .io import PointCloudData, PointCloudError, require_numpy
from .stats import cloud_summary

__all__ = [
    "tool_versions",
    "orthographic_projections_svg",
    "numeric_table_csv",
    "write_report",
]

_PANELS = (("XY", (0, 1), "顶视 X–Y"), ("XZ", (0, 2), "正视 X–Z"), ("YZ", (1, 2), "侧视 Y–Z"))


def tool_versions() -> dict:
    """工具链版本（缺失后端写 unavailable，不猜测）。"""
    versions: dict[str, Any] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    for name, dist in (("numpy", "numpy"), ("laspy", "laspy"), ("lazrs", "lazrs"), ("open3d", "open3d")):
        try:
            from importlib.metadata import version

            versions[name] = version(dist)
        except Exception:
            versions[name] = "unavailable"
    try:
        from pyproj import __version__ as _pyproj_version

        versions["pyproj"] = _pyproj_version
    except Exception:
        versions["pyproj"] = "unavailable"
    return versions


def _subsample_for_plot(arr, max_points: int, seed: int):
    np = require_numpy()
    if arr.shape[0] <= max_points:
        return arr
    rng = np.random.default_rng(int(seed))
    chosen = np.sort(rng.choice(arr.shape[0], size=int(max_points), replace=False))
    return arr[chosen]


def orthographic_projections_svg(
    data_or_points,
    *,
    width: int = 1200,
    height: int = 760,
    max_points_plot: int = 20_000,
    seed: int = 0,
    title: str = "点云三视图正交投影（概念图）",
) -> str:
    """三视图正交投影 SVG 字符串（自包含，无外部资源、无 GPU 依赖）。"""
    np = require_numpy()
    from .stats import as_points

    arr = as_points(data_or_points)
    plot = _subsample_for_plot(arr, int(max_points_plot), int(seed))
    versions = tool_versions()
    panel_w = width // 3
    top = 56
    panel_h = height - top - 96

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="sans-serif">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="16" y="26" font-size="18" font-weight="bold">{escape(title)}</text>',
        f'<text x="16" y="46" font-size="12">concept_only · 点数 {arr.shape[0]}'
        f'（绘图抽样 {plot.shape[0]}） · python {escape(str(versions["python"]))}'
        f' · numpy {escape(str(versions["numpy"]))} · open3d {escape(str(versions["open3d"]))}</text>',
    ]
    for pi, (label, (ax0, ax1), caption) in enumerate(_PANELS):
        x0 = pi * panel_w + 24
        y0 = top
        w = panel_w - 40
        h = panel_h
        lo = plot[:, [ax0, ax1]].min(axis=0)
        hi = plot[:, [ax0, ax1]].max(axis=0)
        span = hi - lo
        scale = min(w / span[0] if span[0] > 0 else w, h / span[1] if span[1] > 0 else h)
        parts.append(
            f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#f7f7f7" stroke="#888888"/>'
        )
        parts.append(
            f'<text x="{x0}" y="{y0 - 8}" font-size="13">{escape(label)} {escape(caption)}</text>'
        )
        for px, py in plot[:, [ax0, ax1]]:
            sx = x0 + float(px - lo[0]) * scale
            sy = y0 + h - float(py - lo[1]) * scale
            parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="1" fill="#2456a6" opacity="0.55"/>')
        parts.append(
            f'<text x="{x0}" y="{y0 + h + 16}" font-size="11">'
            f'{label[0]}: {float(lo[0]):.3f}..{float(hi[0]):.3f} · '
            f'{label[1]}: {float(lo[1]):.3f}..{float(hi[1]):.3f}</text>'
        )
    parts.append(
        f'<text x="16" y="{height - 36}" font-size="12">'
        '未见/未扫区域结论: unknown（无点≠空间可用性证据）</text>'
    )
    parts.append(
        f'<text x="16" y="{height - 16}" font-size="11">'
        f'工具链: laspy {escape(str(versions["laspy"]))} · lazrs {escape(str(versions["lazrs"]))}'
        f' · pyproj {escape(str(versions["pyproj"]))} · 生成: TenderBlueprint pointcloud.report</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def numeric_table_csv(summary: dict) -> str:
    """数值表 CSV 文本：metric,value 两列（嵌套值 JSON 编码）。"""
    buffer = _io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["metric", "value"])

    def _emit(prefix: str, value: Any) -> None:
        if isinstance(value, dict):
            for k in sorted(value):
                _emit(f"{prefix}.{k}", value[k])
        elif isinstance(value, (list, tuple)):
            writer.writerow([prefix, json.dumps([float(v) if isinstance(v, float) else v for v in value], ensure_ascii=False)])
        else:
            writer.writerow([prefix, value])

    for key in sorted(summary):
        if key == "source_metadata":
            continue  # 源路径等不在数值表中回显
        _emit(key, summary[key])
    return buffer.getvalue()


def write_report(
    data_or_points,
    output_dir,
    *,
    voxel_size=None,
    low_density_max_points=None,
    gap_plane: str = "XY",
    seed: int = 0,
    max_points_plot: int = 20_000,
) -> dict:
    """写 projections.svg / summary.json / summary.csv，返回清单（含各文件路径与数值）。

    ``voxel_size`` 给定时额外计算体素密度与指定平面覆盖缺口（结论 unknown）。
    所有写入限定在 ``output_dir`` 内；已有同名文件会被覆盖（报告语义）。
    """
    np = require_numpy()  # noqa: F841 (确保后端可用性检查统一)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    summary = cloud_summary(
        data_or_points, voxel_size=voxel_size,
        low_density_max_points=low_density_max_points,
    )
    gaps = None
    if voxel_size is not None:
        gaps = coverage_gaps(
            data_or_points, voxel_size=voxel_size, plane=gap_plane,
            low_density_max_points=low_density_max_points,
        )

    svg_text = orthographic_projections_svg(
        data_or_points, max_points_plot=int(max_points_plot), seed=int(seed)
    )
    svg_path = out / "projections.svg"
    svg_path.write_text(svg_text, encoding="utf-8")

    report_doc: dict[str, Any] = {
        "concept_only": True,
        "tool_versions": tool_versions(),
        "seed": int(seed),
        "summary": summary,
        "coverage_gaps": gaps,
        "conclusion_for_unseen_regions": "unknown",
        "generated_by": "TenderBlueprint pointcloud.report",
        "gpu_used": False,
    }
    json_path = out / "summary.json"
    json_path.write_text(
        json.dumps(report_doc, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    csv_path = out / "summary.csv"
    csv_path.write_text(numeric_table_csv(summary), encoding="utf-8", newline="")

    return {
        "output_dir": str(out),
        "svg_path": str(svg_path),
        "json_path": str(json_path),
        "csv_path": str(csv_path),
        "concept_only": True,
        "tool_versions": report_doc["tool_versions"],
        "summary": summary,
        "coverage_gaps": gaps,
        "conclusion_for_unseen_regions": "unknown",
    }
