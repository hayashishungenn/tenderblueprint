"""工程几何：平面布置数据与确定性校验。"""

from .geometry import (
    ClearanceRule,
    FeatureSpec,
    GeometryError,
    LayoutCheckResult,
    LayoutIssue,
    RouteSpec,
    SiteSpec,
    check_layout,
)

__all__ = [
    "ClearanceRule",
    "FeatureSpec",
    "GeometryError",
    "LayoutCheckResult",
    "LayoutIssue",
    "RouteSpec",
    "SiteSpec",
    "check_layout",
]
