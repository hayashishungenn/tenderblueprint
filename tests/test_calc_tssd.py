"""C12 金标准：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_rebar_anchorage_pass():
    ok = run_calculation("structural.rebar_anchorage_lap", {"rebar_grade": "HRB400", "concrete_grade": "C30", "bar_diameter_mm": 20, "cover_mm": 25, "seismic_grade": 2, "lap_percent": 50})
    assert ok.passed is True
    assert ok.results["lab_mm"] == pytest.approx(704.895105, rel=1e-3, abs=1e-3)
    assert ok.results["ll_mm"] == pytest.approx(1085.538462, rel=1e-3, abs=1e-3)
    assert ok.results["llE_mm"] == pytest.approx(1248.369231, rel=1e-3, abs=1e-3)


def test_rebar_anchorage_fail():
    bad = run_calculation("structural.rebar_anchorage_lap", {"rebar_grade": "HRB500", "concrete_grade": "C20", "bar_diameter_mm": 32, "cover_mm": 20, "seismic_grade": 1, "lap_percent": 100, "min_length_mm": 3000})
    assert bad.passed is False


def test_rebar_anchorage_invalid():
    base = {"rebar_grade": "HRB400", "concrete_grade": "C30", "bar_diameter_mm": 20, "cover_mm": 25, "seismic_grade": 2, "lap_percent": 50}
    for v in INVALID + [-1.0]:
        p = dict(base); p["bar_diameter_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.rebar_anchorage_lap", p)


def test_rebar_subst_pass():
    ok = run_calculation("structural.rebar_substitution", {"grade1": "HRB400", "diameter1_mm": 20, "count1": 4, "grade2": "HRB500", "diameter2_mm": 18, "count2": 5, "component_depth_mm": 600, "component_width_mm": 300, "cover_mm": 30, "stirrup_diameter_mm": 8})
    assert ok.passed is True
    assert ok.results["As1_mm2"] == pytest.approx(1256.637061, rel=1e-3, abs=1e-3)
    assert ok.results["As2_mm2"] == pytest.approx(1272.345025, rel=1e-3, abs=1e-3)
    assert ok.results["ratio_cap"] == pytest.approx(1.2234375, rel=1e-3, abs=1e-3)


def test_rebar_subst_fail():
    bad = run_calculation("structural.rebar_substitution", {"grade1": "HRB400", "diameter1_mm": 25, "count1": 4, "grade2": "HRB400", "diameter2_mm": 18, "count2": 3, "component_depth_mm": 600, "component_width_mm": 300, "cover_mm": 30, "stirrup_diameter_mm": 8})
    assert bad.passed is False


def test_rebar_subst_invalid():
    base = {"grade1": "HRB400", "diameter1_mm": 20, "count1": 4, "grade2": "HRB500", "diameter2_mm": 18, "count2": 5}
    for v in INVALID + [-1.0]:
        p = dict(base); p["diameter1_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.rebar_substitution", p)


def test_two_way_pass():
    ok = run_calculation("structural.two_way_slab", {"support_condition": "four_simple", "short_span_m": 4, "long_span_m": 5, "slab_thickness_mm": 120, "uniform_load_kN_m2": 8, "concrete_grade": "C30", "rebar_grade": "HRB400"})
    assert ok.passed is True
    assert ok.results["Mx_mid_kNm_m"] == pytest.approx(14.6656, rel=1e-3, abs=1e-3)
    assert ok.results["As_req_mm2_m"] == pytest.approx(452.641975, rel=1e-3, abs=1e-3)


def test_two_way_fail():
    bad = run_calculation("structural.two_way_slab", {"support_condition": "four_simple", "short_span_m": 4, "long_span_m": 9, "slab_thickness_mm": 100, "uniform_load_kN_m2": 10})
    assert bad.passed is False


def test_two_way_invalid():
    base = {"support_condition": "four_simple", "short_span_m": 4, "long_span_m": 5, "slab_thickness_mm": 120, "uniform_load_kN_m2": 8}
    for v in INVALID + [-1.0]:
        p = dict(base); p["uniform_load_kN_m2"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.two_way_slab", p)


def test_lintel_pass():
    ok = run_calculation("structural.lintel_canopy", {"mode": "lintel", "concrete_grade": "C30", "rebar_grade": "HRB400", "thickness_mm": 240, "span_m": 2.4, "line_load_kN_m": 12, "reinforcement_mm2": 500})
    assert ok.passed is True
    assert ok.results["M_kNm"] == pytest.approx(8.64, rel=1e-3, abs=1e-3)
    assert ok.results["As_req_mm2_m"] == pytest.approx(115.079518, rel=1e-3, abs=1e-3)
    assert ok.results["As_min_mm2_m"] == pytest.approx(420.0, rel=1e-3, abs=1e-3)


def test_lintel_fail():
    bad = run_calculation("structural.lintel_canopy", {"mode": "lintel", "thickness_mm": 240, "span_m": 3.6, "line_load_kN_m": 20, "reinforcement_mm2": 200})
    assert bad.passed is False


def test_lintel_invalid():
    base = {"mode": "lintel", "thickness_mm": 240, "span_m": 2.4, "line_load_kN_m": 12, "reinforcement_mm2": 500}
    for v in INVALID + [-1.0]:
        p = dict(base); p["line_load_kN_m"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.lintel_canopy", p)


def test_stair_pass():
    ok = run_calculation("structural.stair_slab", {"concrete_grade": "C30", "rebar_grade": "HRB400", "flight_horizontal_m": 3.6, "rise_per_step_mm": 170, "tread_mm": 260, "slab_thickness_mm": 120, "dead_load_kN_m2": 2.0, "live_load_kN_m2": 3.5, "support_condition": "both_pinned"})
    assert ok.passed is True
    assert ok.results["q_horiz_kN_m2"] == pytest.approx(11.20936, rel=1e-3, abs=1e-3)
    assert ok.results["M_mid_kNm_m"] == pytest.approx(18.159162, rel=1e-3, abs=1e-3)
    assert ok.results["As_req_mm2_m"] == pytest.approx(560.467976, rel=1e-3, abs=1e-3)


def test_stair_fail():
    bad = run_calculation("structural.stair_slab", {"flight_horizontal_m": 6.0, "rise_per_step_mm": 190, "tread_mm": 240, "slab_thickness_mm": 100, "dead_load_kN_m2": 2.0, "live_load_kN_m2": 5.0})
    assert bad.passed is False


def test_stair_invalid():
    base = {"flight_horizontal_m": 3.6, "rise_per_step_mm": 170, "tread_mm": 260, "slab_thickness_mm": 120, "dead_load_kN_m2": 2.0, "live_load_kN_m2": 3.5}
    for v in INVALID + [-1.0]:
        p = dict(base); p["flight_horizontal_m"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.stair_slab", p)


def test_bolt_pass():
    ok = run_calculation("structural.high_strength_bolt", {"bolt_diameter_mm": 20, "bolt_grade": "10.9", "friction_surfaces": 1, "slip_coeff": 0.45, "pretension_kN": 155, "shear_per_bolt_kN": 40, "tension_per_bolt_kN": 20, "connection_type": "friction"})
    assert ok.passed is True
    assert ok.results["Nv_cap_kN"] == pytest.approx(62.775, rel=1e-3, abs=1e-3)
    assert ok.results["Nt_cap_kN"] == pytest.approx(124.0, rel=1e-3, abs=1e-3)
    assert ok.results["util_comb"] == pytest.approx(0.798487, rel=1e-3, abs=1e-3)


def test_bolt_fail():
    bad = run_calculation("structural.high_strength_bolt", {"bolt_diameter_mm": 16, "bolt_grade": "8.8", "friction_surfaces": 1, "slip_coeff": 0.3, "pretension_kN": 100, "shear_per_bolt_kN": 60, "tension_per_bolt_kN": 50})
    assert bad.passed is False


def test_bolt_invalid():
    base = {"bolt_diameter_mm": 20, "bolt_grade": "10.9", "shear_per_bolt_kN": 40, "tension_per_bolt_kN": 20}
    for v in INVALID + [-1.0]:
        p = dict(base); p["shear_per_bolt_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.high_strength_bolt", p)


def test_purlin_pass():
    ok = run_calculation("structural.steel_purlin", {"section_spec": "[20a", "grade": "Q235B", "thickness_mm": 16, "span_m": 6, "spacing_m": 1.5, "roof_angle_deg": 10, "dead_load_kN_m2": 0.05, "live_load_kN_m2": 0.3})
    assert ok.passed is True
    assert ok.results["qx_kN_m"] == pytest.approx(0.517024, rel=1e-3, abs=1e-3)
    assert ok.results["sigma_MPa"] == pytest.approx(37.069016, rel=1e-3, abs=1e-3)
    assert ok.results["deflection_mm"] == pytest.approx(1.960801, rel=1e-3, abs=1e-3)


def test_purlin_fail():
    bad = run_calculation("structural.steel_purlin", {"section_spec": "[10", "grade": "Q235B", "thickness_mm": 16, "span_m": 8, "spacing_m": 2.0, "roof_angle_deg": 30, "dead_load_kN_m2": 0.2, "live_load_kN_m2": 0.8})
    assert bad.passed is False


def test_purlin_invalid():
    base = {"section_spec": "[20a", "span_m": 6, "spacing_m": 1.5, "roof_angle_deg": 10}
    for v in INVALID + [-1.0]:
        p = dict(base); p["span_m"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.steel_purlin", p)
