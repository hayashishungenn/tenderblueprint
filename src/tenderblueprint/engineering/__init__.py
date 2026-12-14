"""工程几何：平面布置数据与确定性校验；calc 为七大专业计算引擎，materials 为型钢材料库。"""

from . import calc, materials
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
    "calc",
    "materials",
]
