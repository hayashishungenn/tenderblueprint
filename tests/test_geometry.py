"""平面布置几何校验测试。"""

from __future__ import annotations

import pytest

from tenderblueprint.engineering.geometry import (
    ClearanceRule,
    FeatureSpec,
    GeometryError,
    RouteSpec,
    SiteSpec,
    check_layout,
)

SITE = ((0, 0), (100, 0), (100, 80), (0, 80))


def test_valid_layout() -> None:
    site = SiteSpec(
        boundary=SITE,
        features=(
            FeatureSpec(id="office", kind="facility", exterior=((5, 5), (25, 5), (25, 20), (5, 20))),
            FeatureSpec(id="store", kind="facility", exterior=((5, 25), (25, 25), (25, 40), (5, 40))),
        ),
        routes=(RouteSpec(id="road", points=((40, 10), (40, 70)), width_m=4),),
        clearance_rules=(ClearanceRule("facility", "route", 3.0),),
    )
    result = check_layout(site)
    assert not result.has_errors
    assert result.boundary_area_m2 == 8000
    assert "clearance:office:road" in result.checks_executed


def test_feature_outside_boundary() -> None:
    site = SiteSpec(
        boundary=SITE,
        features=(FeatureSpec(id="out", kind="facility", exterior=((90, 70), (110, 70), (110, 90), (90, 90))),),
    )
    result = check_layout(site)
    codes = {i.code for i in result.issues}
    assert "feature_outside_boundary" in codes
    assert result.has_errors


def test_feature_overlap() -> None:
    site = SiteSpec(
        boundary=SITE,
        features=(
            FeatureSpec(id="a", kind="facility", exterior=((10, 10), (30, 10), (30, 30), (10, 30))),
            FeatureSpec(id="b", kind="facility", exterior=((20, 20), (40, 20), (40, 40), (20, 40))),
        ),
    )
    result = check_layout(site)
    overlap = [i for i in result.issues if i.code == "feature_overlap"]
    assert overlap
    assert overlap[0].value == pytest.approx(100.0)
    assert set(overlap[0].object_ids) == {"a", "b"}


def test_route_collision_and_clearance() -> None:
    site = SiteSpec(
        boundary=SITE,
        features=(FeatureSpec(id="a", kind="facility", exterior=((10, 10), (30, 10), (30, 30), (10, 30))),),
        routes=(RouteSpec(id="road", points=((0, 20), (50, 20)), width_m=2),),
        clearance_rules=(ClearanceRule("facility", "route", 3.0),),
    )
    result = check_layout(site)
    assert any(i.code == "route_feature_collision" for i in result.issues)
    assert any(i.code == "clearance_violation" for i in result.issues)


def test_uncalibrated_is_info_not_error() -> None:
    site = SiteSpec(boundary=SITE, calibrated=False)
    result = check_layout(site)
    info = [i for i in result.issues if i.code == "uncalibrated_base"]
    assert info and info[0].severity == "info"
    assert not result.has_errors


def test_no_clearance_rules_is_not_pass() -> None:
    site = SiteSpec(boundary=SITE)
    result = check_layout(site)
    assert "clearance" in result.checks_skipped
    assert any(i.code == "clearance_not_checked" for i in result.issues)


def test_invalid_geometry_rejected() -> None:
    with pytest.raises(GeometryError):
        check_layout(SiteSpec(boundary=((0, 0), (1, 1), (2, 2))))
    with pytest.raises(GeometryError):
        check_layout(SiteSpec(boundary=SITE, routes=(RouteSpec(id="r", points=((0, 0),), width_m=1),)))


@pytest.mark.parametrize("y", [8, 9])
def test_clearance_from_road_edges(y) -> None:
    site = SiteSpec(
        boundary=((0, 0), (20, 0), (20, 20), (0, 20)),
        features=(FeatureSpec(id="F", kind="facility", exterior=(
            (5, y), (7, y), (7, y + 2), (5, y + 2),
        )),),
        routes=(RouteSpec(id="R", points=((3, 5), (15, 5)), width_m=4),),
        clearance_rules=(ClearanceRule("facility", "route", 2.0),),
    )
    result = check_layout(site)
    assert "clearance:F:R" in result.checks_executed
    if y == 8:
        assert [(i.code, i.value) for i in result.issues] == [("clearance_violation", 1.0)]
    else:
        assert result.issues == []


def test_clearance_between_roads_uses_both_widths() -> None:
    result = check_layout(SiteSpec(
        boundary=SITE,
        routes=(
            RouteSpec(id="R1", points=((3, 5), (15, 5)), width_m=4),
            RouteSpec(id="R2", points=((3, 9), (15, 9)), width_m=2),
        ),
        clearance_rules=(ClearanceRule("route", "route", 2.0),),
    ))
    assert [(i.code, i.value) for i in result.issues] == [("clearance_violation", 1.0)]
