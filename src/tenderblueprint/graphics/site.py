"""施工平面布置图生成与几何校验。

输入 data/layout_features.json：
- kind=site_boundary 的 Polygon 作为场地边界
- Polygon 作为设施/建筑
- LineString 作为道路，需 width_m
输出 plans/site-layout.svg 与 plans/site-checks.json。
未标定底图只作概念示意；不内置虚构净距阈值。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

from ..engineering.geometry import (
    FeatureSpec,
    GeometryError,
    RouteSpec,
    SiteSpec,
    check_layout,
)
from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)

FONT = "SimSun, Source Han Sans, Microsoft YaHei"
_METRES_PER_UNIT = {"m": 1.0, "mm": 0.001}
BOUNDARY_KINDS = {"site_boundary", "boundary", "场地边界"}
COLORS = {
    "site_boundary": ("#FFFFFF", "#12304A"),
    "building": ("#D7E1EA", "#12304A"),
    "facility": ("#CDD8E2", "#12304A"),
    "material": ("#E8E0C8", "#8A6D1F"),
    "office": ("#DDE7D5", "#3D6B35"),
    "route": ("none", "#E8A33D"),
}


class SiteDrawError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _load(root: Path) -> list[dict]:
    path = root / "data" / "layout_features.json"
    if not path.exists():
        raise SiteDrawError("layout_missing", "缺少 data/layout_features.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SiteDrawError("layout_invalid", f"布置数据解析失败: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data = data["items"]
    if not isinstance(data, list):
        raise SiteDrawError("layout_invalid", "布置数据必须是数组")
    return data


def _polygon_ring(item: dict, scale: float = 1.0) -> list[tuple[float, float]]:
    geom = item.get("geometry") or {}
    coords = geom.get("coordinates")
    if geom.get("type") != "Polygon" or not isinstance(coords, list) or not coords:
        raise SiteDrawError(
            "invalid_geometry", f"{item.get('feature_id')} 不是 Polygon"
        )
    if len(coords) > 1:
        raise SiteDrawError(
            "polygon_holes_unsupported",
            f"{item.get('feature_id')} 含内环（洞），当前版本未实现，需显式处理",
        )
    ring = coords[0]
    points = []
    for point in ring:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            raise SiteDrawError("invalid_geometry", f"{item.get('feature_id')} 坐标无效")
        x, y = float(point[0]), float(point[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise SiteDrawError(
                "non_finite_coordinate", f"{item.get('feature_id')} 含非有限坐标"
            )
        points.append((x * scale, y * scale))
    return points


def _line(item: dict, scale: float = 1.0) -> list[tuple[float, float]]:
    geom = item.get("geometry") or {}
    coords = geom.get("coordinates")
    if geom.get("type") != "LineString" or not isinstance(coords, list):
        raise SiteDrawError(
            "invalid_geometry", f"{item.get('feature_id')} 不是 LineString"
        )
    points = []
    for point in coords:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            raise SiteDrawError("invalid_geometry", f"{item.get('feature_id')} 坐标无效")
        x, y = float(point[0]), float(point[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise SiteDrawError(
                "non_finite_coordinate", f"{item.get('feature_id')} 含非有限坐标"
            )
        points.append((x * scale, y * scale))
    return points


def _coordinate_unit(item: dict) -> str:
    """解析局部坐标单位，空值留给场地级继承规则处理。"""
    system = str(item.get("coordinate_system") or "")
    unit = str(item.get("unit", ""))
    if system not in ("", "m", "mm", "local-m", "local-mm"):
        raise SiteDrawError(
            "unsupported_coordinate_system",
            f"{item['feature_id']} 使用不支持的坐标系: {system}",
        )
    system_unit = system.removeprefix("local-")
    if unit and (unit not in _METRES_PER_UNIT or (system_unit and system_unit != unit)):
        raise SiteDrawError(
            "unit_mismatch",
            f"{item['feature_id']} 单位无效或与坐标系不一致: {unit} / {system}",
        )
    return unit or system_unit


def draw_site(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="draw-site"):
        state = load_state(root)
        for stale in (
            root / "plans" / "site-layout.svg",
            root / "plans" / "site-checks.json",
        ):
            if stale.exists():
                stale.unlink()
        items = _load(root)
        for index, item in enumerate(items):
            messages = validate_document(item, "layout_feature")
            if messages:
                raise SiteDrawError(
                    "invalid_layout",
                    "布置数据未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
        boundaries = [i for i in items if i.get("kind") in BOUNDARY_KINDS]
        if not boundaries:
            raise SiteDrawError(
                "site_boundary_missing", "缺少 kind=site_boundary 的场地边界"
            )
        if len(boundaries) > 1:
            raise SiteDrawError(
                "multiple_boundaries",
                "存在多个场地边界；须明确阶段或拆分项目，不得取第一个",
            )
        boundary_item = boundaries[0]
        calibrated = bool(boundary_item.get("calibrated", False))
        coordinate_system = str(boundary_item.get("coordinate_system") or "")
        unit = str(boundary_item.get("unit") or "")
        if calibrated:
            boundary_unit = _coordinate_unit(boundary_item)
            if not boundary_unit:
                raise SiteDrawError(
                    "calibration_unit_missing",
                    "已标定但缺少 coordinate_system/unit，无法确定坐标尺度",
                )
            # 只有全场采用同一单位，未声明的设施和道路才可继承边界单位。
            units = [_coordinate_unit(item) for item in items]
            if "" in units and len(set(units) - {""}) > 1:
                missing = [item["feature_id"] for item, u in zip(items, units) if not u]
                raise SiteDrawError(
                    "calibration_unit_missing",
                    f"场地混用米和毫米，须单独声明坐标单位: {', '.join(missing)}",
                )
            scale = _METRES_PER_UNIT[boundary_unit]
            unit = "m"
        else:
            scale = 1.0
            units = [""] * len(items)
            coordinate_system = coordinate_system or "unknown"
            unit = unit or "unknown"
        boundary = _polygon_ring(boundary_item, scale)
        features = []
        routes = []
        for item, declared in zip(items, units):
            if item is boundary_item:
                continue
            item_scale = _METRES_PER_UNIT.get(declared, scale)
            if item.get("geometry", {}).get("type") == "Polygon":
                features.append(
                    FeatureSpec(
                        id=str(item.get("feature_id")),
                        kind=str(item.get("kind") or "facility"),
                        exterior=tuple(_polygon_ring(item, item_scale)),
                        stage=item.get("stage"),
                        label=str(item.get("purpose") or ""),
                    )
                )
            elif item.get("geometry", {}).get("type") == "LineString":
                width = item.get("width_m") or (item.get("properties") or {}).get("width_m")
                if not isinstance(width, (int, float)) or width <= 0:
                    raise SiteDrawError(
                        "route_width_missing",
                        f"道路 {item.get('feature_id')} 缺少有效 width_m",
                    )
                routes.append(
                    RouteSpec(
                        id=str(item.get("feature_id")),
                        points=tuple(_line(item, item_scale)),
                        width_m=float(width),
                        kind=str(item.get("kind") or "route"),
                        stage=item.get("stage"),
                    )
                )

        stages = {str(i.get("stage")) for i in items if i.get("stage")}
        site = SiteSpec(
            boundary=tuple(boundary),
            features=tuple(features),
            routes=tuple(routes),
            calibrated=calibrated,
            coordinate_system=coordinate_system,
            note=unit,
        )
        try:
            check = check_layout(site)
        except GeometryError as exc:
            raise SiteDrawError(f"geometry_{exc.code}", str(exc), exc.details) from exc

        svg = _render_site_svg(site, check)
        plans = root / "plans"
        plans.mkdir(parents=True, exist_ok=True)
        svg_path = plans / "site-layout.svg"
        checks_path = plans / "site-checks.json"
        svg_path.write_text(svg, encoding="utf-8", newline="\n")
        mixed_stages = len(stages) > 1
        atomic_write_json(
            checks_path,
            {
                "generated_at": utc_now(),
                "calibrated": calibrated,
                "coordinate_system": coordinate_system,
                "unit": unit,
                "concept_only": not calibrated,
                "mixed_stages": mixed_stages,
                **check.as_dict(),
            },
        )

        stage = state.setdefault("stages", {}).setdefault(
            "graphics",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if check.has_errors else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", []) if a.get("path") not in ("plans/site-layout.svg", "plans/site-checks.json")
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "site-layout", "path": "plans/site-layout.svg"},
            {"artifact_id": "site-checks", "path": "plans/site-checks.json"},
        ]
        save_state(root, state)
        return {
            "generated_at": utc_now(),
            "features": len(features),
            "routes": len(routes),
            "errors": len([i for i in check.issues if i.severity == "error"]),
            "warnings": len([i for i in check.issues if i.severity == "warning"]),
            "calibrated": site.calibrated,
            "coordinate_system": coordinate_system,
            "concept_only": not calibrated,
            "mixed_stages": mixed_stages,
            "svg": str(svg_path),
            "checks": str(checks_path),
            "svg_bytes": len(svg.encode("utf-8")),
        }


def _render_site_svg(site: SiteSpec, check) -> str:
    points = list(site.boundary)
    for feature in site.features:
        points.extend(feature.exterior)
    for route in site.routes:
        points.extend(route.points)
    minx = min(p[0] for p in points)
    maxx = max(p[0] for p in points)
    miny = min(p[1] for p in points)
    maxy = max(p[1] for p in points)
    width, height = 1100, 760
    margin, top_margin, legend = 40, 76, 84
    dx = max(maxx - minx, 1e-6)
    dy = max(maxy - miny, 1e-6)
    scale = min(
        (width - margin * 2) / dx,
        (height - top_margin - margin - legend) / dy,
    )

    def tx(x: float) -> float:
        return margin + (x - minx) * scale

    def ty(y: float) -> float:
        return top_margin + (maxy - y) * scale

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#F4F6F8"/>',
        f'<text x="{margin}" y="26" font-family="{FONT}" font-size="18" font-weight="bold" fill="#12304A">施工平面布置示意</text>',
        f'<text x="{margin}" y="44" font-family="{FONT}" font-size="10" fill="#6B7785">数据源 data/layout_features.json；'
        + (
            "概念性施工布置示意，尺寸及站位待现场复核（底图未标定）"
            if not site.calibrated
            else f"已标定；坐标基准 {site.coordinate_system}，单位 {site.note}"
        )
        + "</text>",
    ]
    boundary_points = " ".join(f"{tx(x):.2f},{ty(y):.2f}" for x, y in site.boundary)
    parts.append(
        f'<polygon points="{boundary_points}" fill="#FFFFFF" stroke="#12304A" stroke-width="2"/>'
    )
    for feature in site.features:
        fill, stroke = COLORS.get(feature.kind, COLORS["facility"])
        pts = " ".join(f"{tx(x):.2f},{ty(y):.2f}" for x, y in feature.exterior)
        parts.append(
            f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.2" opacity="0.95"/>'
        )
        cx = sum(p[0] for p in feature.exterior) / len(feature.exterior)
        cy = sum(p[1] for p in feature.exterior) / len(feature.exterior)
        parts.append(
            f'<text x="{tx(cx):.2f}" y="{ty(cy):.2f}" font-family="{FONT}" font-size="10" fill="#12304A" text-anchor="middle">{escape(feature.label or feature.id)}</text>'
        )
    for route in site.routes:
        pts = " ".join(f"{tx(x):.2f},{ty(y):.2f}" for x, y in route.points)
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="#E8A33D" stroke-width="{max(route.width_m * scale, 2):.2f}" stroke-opacity="0.75" stroke-linecap="square"/>'
        )
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="#FFFFFF" stroke-width="1" stroke-dasharray="8 8"/>'
        )
        mx = sum(p[0] for p in route.points) / len(route.points)
        my = sum(p[1] for p in route.points) / len(route.points)
        parts.append(
            f'<text x="{tx(mx):.2f}" y="{ty(my) - 6:.2f}" font-family="{FONT}" font-size="10" fill="#8A5A10" text-anchor="middle">{escape(route.id)}</text>'
        )
    errors = [i for i in check.issues if i.severity == "error"]
    legend_y = height - legend + 14
    parts.append(
        f'<text x="{margin}" y="{legend_y}" font-family="{FONT}" font-size="11" fill="#12304A">'
        f'设施 {len(site.features)} · 道路 {len(site.routes)} · 检查错误 {len(errors)} · '
        f'场地面积 {check.boundary_area_m2:.1f} m²</text>'
    )
    parts.append(
        f'<rect x="{margin}" y="{legend_y + 12}" width="16" height="10" fill="#D7E1EA" stroke="#12304A"/>'
        f'<text x="{margin + 22}" y="{legend_y + 21}" font-family="{FONT}" font-size="10" fill="#12304A">建筑/设施</text>'
        f'<line x1="{margin + 100}" y1="{legend_y + 17}" x2="{margin + 140}" y2="{legend_y + 17}" stroke="#E8A33D" stroke-width="8"/>'
        f'<text x="{margin + 146}" y="{legend_y + 21}" font-family="{FONT}" font-size="10" fill="#12304A">临时道路</text>'
    )
    if site.calibrated:
        bar_m = 10
        bar_len = bar_m * scale
        bx, by = width - margin - bar_len - 60, legend_y + 17
        parts.append(
            f'<line x1="{bx:.2f}" y1="{by:.2f}" x2="{bx + bar_len:.2f}" y2="{by:.2f}" stroke="#12304A" stroke-width="2"/>'
            f'<line x1="{bx:.2f}" y1="{by - 4:.2f}" x2="{bx:.2f}" y2="{by + 4:.2f}" stroke="#12304A"/>'
            f'<line x1="{bx + bar_len:.2f}" y1="{by - 4:.2f}" x2="{bx + bar_len:.2f}" y2="{by + 4:.2f}" stroke="#12304A"/>'
            f'<text x="{bx + bar_len / 2:.2f}" y="{by - 7:.2f}" font-family="{FONT}" font-size="9" fill="#12304A" text-anchor="middle">10 m</text>'
        )
    if errors:
        parts.append(
            f'<text x="{margin}" y="{legend_y + 44}" font-family="{FONT}" font-size="10" fill="#C0392B">存在几何错误，详见 plans/site-checks.json</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)
