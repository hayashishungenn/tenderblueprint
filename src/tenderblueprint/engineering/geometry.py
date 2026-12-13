"""施工平面布置几何校验（Phase 0 PoC）。

范围：
- 场地边界有效性、设施越界、设施交叠
- 道路中心线与道路体越界、道路与设施碰撞
- 显式声明的净距规则校验；未提供阈值的检查标记为未执行，不使用内置虚构阈值
- 概念性底图（未标定）显式标记，不宣称精确尺寸

依赖：shapely（可选 extra: geometry）。坐标单位为米，坐标系由调用方明确。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class GeometryError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _shapely():
    try:
        from shapely.geometry import LineString, Polygon
        from shapely.ops import unary_union
    except ImportError as exc:  # pragma: no cover - 环境缺依赖
        raise GeometryError(
            "missing_dependency",
            "几何校验需要 shapely，请安装 extra: geometry（uv sync --extra geometry）",
        ) from exc
    return Polygon, LineString, unary_union


def _polygon(coords: list[tuple[float, float]], label: str):
    Polygon, _, _ = _shapely()
    if len(coords) < 3:
        raise GeometryError("invalid_polygon", f"{label} 至少需要 3 个顶点")
    ring = list(coords)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    poly = Polygon(ring)
    if not poly.is_valid:
        raise GeometryError(
            "invalid_polygon", f"{label} 的边界无效（自交或退化）", {"wkt": poly.wkt[:300]}
        )
    if poly.area <= 0:
        raise GeometryError("degenerate_polygon", f"{label} 面积为 0")
    return poly


@dataclass(frozen=True)
class FeatureSpec:
    """平面设施。exterior 为米制坐标，逆时针或顺时针均可。"""

    id: str
    kind: str
    exterior: tuple[tuple[float, float], ...]
    stage: str | None = None
    label: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RouteSpec:
    id: str
    points: tuple[tuple[float, float], ...]
    width_m: float
    kind: str = "route"
    stage: str | None = None
    label: str = ""


@dataclass(frozen=True)
class ClearanceRule:
    """按对象 kind 声明的净距要求（米）。例如 facility-route=1.5。"""

    first_kind: str
    second_kind: str
    min_distance_m: float

    def matches(self, a: str, b: str) -> bool:
        return (self.first_kind, self.second_kind) == (a, b) or (
            self.first_kind,
            self.second_kind,
        ) == (b, a)


@dataclass(frozen=True)
class SiteSpec:
    boundary: tuple[tuple[float, float], ...]
    features: tuple[FeatureSpec, ...] = ()
    routes: tuple[RouteSpec, ...] = ()
    clearance_rules: tuple[ClearanceRule, ...] = ()
    calibrated: bool = True
    coordinate_system: str = "local-m"
    note: str = ""


@dataclass
class LayoutIssue:
    code: str
    severity: str  # error / warning / info
    message: str
    object_ids: list[str]
    value: float | None = None
    threshold: float | None = None
    unit: str | None = None

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "object_ids": self.object_ids,
            "value": None if self.value is None else round(self.value, 4),
            "threshold": self.threshold,
            "unit": self.unit,
        }


@dataclass
class LayoutCheckResult:
    boundary_area_m2: float
    features: dict[str, dict]
    routes: dict[str, dict]
    issues: list[LayoutIssue]
    checks_executed: list[str]
    checks_skipped: list[str]

    def as_dict(self) -> dict:
        return {
            "boundary_area_m2": round(self.boundary_area_m2, 3),
            "features": self.features,
            "routes": self.routes,
            "issues": [i.as_dict() for i in self.issues],
            "checks_executed": self.checks_executed,
            "checks_skipped": self.checks_skipped,
        }

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)


def check_layout(site: SiteSpec, area_tolerance: float = 1e-6) -> LayoutCheckResult:
    """执行确定性几何检查。面积单位 m²，距离单位 m。"""
    _, LineString, unary_union = _shapely()
    issues: list[LayoutIssue] = []
    executed: list[str] = []
    skipped: list[str] = []

    boundary = _polygon(list(site.boundary), "场地边界")
    if not site.calibrated:
        issues.append(
            LayoutIssue(
                code="uncalibrated_base",
                severity="info",
                message="底图未标定，结果仅作概念性布置示意，尺寸及站位需现场复核",
                object_ids=["boundary"],
            )
        )

    feature_geoms: dict[str, Any] = {}
    feature_kinds: dict[str, str] = {}
    feature_info: dict[str, dict] = {}
    seen: set[str] = set()
    for f in site.features:
        if f.id in seen:
            raise GeometryError("duplicate_object_id", f"设施 ID 重复: {f.id}")
        seen.add(f.id)
        poly = _polygon(list(f.exterior), f"设施 {f.id}")
        feature_geoms[f.id] = poly
        feature_kinds[f.id] = f.kind
        feature_info[f.id] = {
            "kind": f.kind,
            "stage": f.stage,
            "label": f.label,
            "area_m2": round(poly.area, 3),
            "bounds": [round(v, 3) for v in poly.bounds],
        }
        executed.append(f"feature_boundary:{f.id}")
        if not boundary.covers(poly):
            outside = poly.difference(boundary)
            issues.append(
                LayoutIssue(
                    code="feature_outside_boundary",
                    severity="error",
                    message=f"设施 {f.id} 越出场地边界",
                    object_ids=[f.id, "boundary"],
                    value=outside.area,
                    threshold=area_tolerance,
                    unit="m2",
                )
            )

    route_info: dict[str, dict] = {}
    route_geoms: dict[str, Any] = {}
    for r in site.routes:
        if r.id in seen:
            raise GeometryError("duplicate_object_id", f"对象 ID 重复: {r.id}")
        seen.add(r.id)
        if r.width_m <= 0:
            raise GeometryError("invalid_route_width", f"道路 {r.id} 宽度必须为正")
        if len(r.points) < 2:
            raise GeometryError("invalid_route", f"道路 {r.id} 至少需要 2 个点")
        line = LineString(list(r.points))
        if line.length <= 0:
            raise GeometryError("degenerate_route", f"道路 {r.id} 长度为 0")
        body = line.buffer(r.width_m / 2.0)
        # 净距、越界及碰撞均采用同一道路占地面，中心线仅用于计算长度。
        route_geoms[r.id] = body
        route_info[r.id] = {
            "kind": r.kind,
            "stage": r.stage,
            "label": r.label,
            "width_m": r.width_m,
            "length_m": round(line.length, 3),
            "area_m2": round(body.area, 3),
        }
        executed.append(f"route_boundary:{r.id}")
        outside = body.difference(boundary)
        if outside.area > area_tolerance:
            issues.append(
                LayoutIssue(
                    code="route_outside_boundary",
                    severity="error",
                    message=f"道路 {r.id} 道路体越出场地边界",
                    object_ids=[r.id, "boundary"],
                    value=outside.area,
                    threshold=area_tolerance,
                    unit="m2",
                )
            )
        for fid, poly in feature_geoms.items():
            inter = body.intersection(poly)
            if inter.area > area_tolerance:
                issues.append(
                    LayoutIssue(
                        code="route_feature_collision",
                        severity="error",
                        message=f"道路 {r.id} 与设施 {fid} 发生碰撞",
                        object_ids=[r.id, fid],
                        value=inter.area,
                        threshold=area_tolerance,
                        unit="m2",
                    )
                )

    ids = list(feature_geoms) + list(route_geoms)
    for i, first in enumerate(ids):
        for second in ids[i + 1 :]:
            a = feature_geoms.get(first) or route_geoms.get(first)
            b = feature_geoms.get(second) or route_geoms.get(second)
            if first in feature_geoms and second in feature_geoms:
                inter = a.intersection(b)
                if inter.area > area_tolerance:
                    issues.append(
                        LayoutIssue(
                            code="feature_overlap",
                            severity="error",
                            message=f"设施 {first} 与 {second} 交叠",
                            object_ids=[first, second],
                            value=inter.area,
                            threshold=area_tolerance,
                            unit="m2",
                        )
                    )

    if not site.clearance_rules:
        skipped.append("clearance")
        issues.append(
            LayoutIssue(
                code="clearance_not_checked",
                severity="info",
                message="未配置安全净距阈值，净距检查未执行；不得据此判定布置合规",
                object_ids=[],
            )
        )
    else:
        for i, first in enumerate(ids):
            for second in ids[i + 1 :]:
                kind_a = feature_kinds.get(first) or route_info[first]["kind"]
                kind_b = feature_kinds.get(second) or route_info[second]["kind"]
                rule = next(
                    (r for r in site.clearance_rules if r.matches(kind_a, kind_b)),
                    None,
                )
                if rule is None:
                    continue
                a = feature_geoms.get(first) or route_geoms[first]
                b = feature_geoms.get(second) or route_geoms[second]
                dist = a.distance(b)
                executed.append(f"clearance:{first}:{second}")
                if dist < rule.min_distance_m - 1e-9:
                    issues.append(
                        LayoutIssue(
                            code="clearance_violation",
                            severity="error",
                            message=(
                                f"{first} 与 {second} 净距 {dist:.3f}m "
                                f"小于要求 {rule.min_distance_m:.3f}m"
                            ),
                            object_ids=[first, second],
                            value=dist,
                            threshold=rule.min_distance_m,
                            unit="m",
                        )
                    )

    return LayoutCheckResult(
        boundary_area_m2=boundary.area,
        features=feature_info,
        routes=route_info,
        issues=issues,
        checks_executed=executed,
        checks_skipped=skipped,
    )
