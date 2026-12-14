"""C11 金标准（整改后）：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_rc_beam_pass():
    ok = run_calculation("structural.rc_beam_flexure_shear", {"concrete_grade": "C30", "rebar_grade": "HRB400", "width_mm": 300, "height_mm": 600, "cover_mm": 40, "moment_kNm": 180, "shear_kN": 120, "provided_As_mm2": 1200, "stirrup_diameter_mm": 8, "stirrup_legs": 2, "stirrup_spacing_mm": 150})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results["xi"] == pytest.approx(0.144190, rel=1e-3, abs=1e-3)
    assert ok.results["As_req_mm2"] == pytest.approx(962.229, rel=1e-3, abs=1e-3)
    assert ok.results["As_min_mm2"] == pytest.approx(360.0, rel=1e-3, abs=1e-3)
    assert ok.results["V_limit_kN"] == pytest.approx(600.6, rel=1e-3, abs=1e-3)


def test_rc_beam_provided_insufficient_fail():
    bad = run_calculation("structural.rc_beam_flexure_shear", {"width_mm": 300, "height_mm": 600, "cover_mm": 40, "moment_kNm": 180, "shear_kN": 120, "provided_As_mm2": 800, "stirrup_spacing_mm": 150})
    assert bad.passed is False


def test_rc_beam_invalid():
    base = {"width_mm": 300, "height_mm": 600, "moment_kNm": 180, "shear_kN": 120}
    for v in INVALID + [-1.0]:
        p = dict(base); p["width_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.rc_beam_flexure_shear", p)


def test_rc_column_large_ecc_pass():
    ok = run_calculation("structural.rc_column_eccentric", {"concrete_grade": "C30", "rebar_grade": "HRB400", "width_mm": 500, "depth_mm": 500, "cover_mm": 50, "axial_load_kN": 800, "moment_kNm": 300, "provided_As_mm2": 1500})
    assert ok.passed is True
    assert ok.results["xi"] == pytest.approx(0.248640, rel=1e-3, abs=1e-3)
    assert ok.results["As_req_mm2"] == pytest.approx(1116.36, rel=1e-3, abs=2.0)
    assert ok.results["mu_N"] == pytest.approx(0.223776, rel=1e-3, abs=1e-3)
    assert ok.results["moment_point"] == "tensile"


def test_rc_column_fail():
    bad = run_calculation("structural.rc_column_eccentric", {"width_mm": 400, "depth_mm": 400, "axial_load_kN": 2500, "moment_kNm": 300, "provided_As_mm2": 800})
    assert bad.passed is False


def test_rc_column_invalid():
    base = {"width_mm": 500, "depth_mm": 500, "axial_load_kN": 1500, "moment_kNm": 120, "provided_As_mm2": 2500}
    for v in INVALID + [-1.0]:
        p = dict(base); p["axial_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.rc_column_eccentric", p)


def test_rc_crack_pass():
    ok = run_calculation("structural.rc_crack_deflection", {"concrete_grade": "C30", "rebar_grade": "HRB400", "width_mm": 300, "height_mm": 600, "cover_mm": 35, "provided_As_mm2": 1200, "bar_diameter_mm": 20, "moment_quasi_kNm": 90, "span_m": 6})
    assert ok.passed is True
    assert ok.results["sigma_sq_MPa"] == pytest.approx(152.578578, rel=1e-3, abs=1e-3)
    assert ok.results["rho_te"] == pytest.approx(0.013333, rel=1e-3, abs=1e-3)
    assert ok.results["psi"] == pytest.approx(0.391812, rel=1e-3, abs=1e-3)
    assert ok.results["w_max_mm"] == pytest.approx(0.105919, rel=1e-3, abs=1e-3)
    assert ok.results["deflection_mm"] == pytest.approx(8.226880, rel=1e-3, abs=1e-3)


def test_rc_crack_fail():
    bad = run_calculation("structural.rc_crack_deflection", {"width_mm": 250, "height_mm": 500, "provided_As_mm2": 600, "moment_quasi_kNm": 150, "span_m": 8})
    assert bad.passed is False


def test_rc_crack_invalid():
    base = {"width_mm": 300, "height_mm": 600, "provided_As_mm2": 1200, "moment_quasi_kNm": 90, "span_m": 6}
    for v in INVALID + [-1.0]:
        p = dict(base); p["moment_quasi_kNm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.rc_crack_deflection", p)


def test_rc_punching_pass():
    ok = run_calculation("structural.rc_punching_shear", {"concrete_grade": "C30", "rebar_grade": "HRB400", "slab_thickness_mm": 300, "cover_mm": 30, "column_width_mm": 500, "column_depth_mm": 500, "punching_load_kN": 400, "eta_factor": 1.0})
    assert ok.passed is True
    assert ok.results["um_mm"] == pytest.approx(3080.0, rel=1e-3, abs=1e-3)
    assert ok.results["Fl_cap_kN"] == pytest.approx(832.4316, rel=1e-3, abs=1e-3)


def test_rc_punching_with_stirrups_pass():
    ok = run_calculation("structural.rc_punching_shear", {"concrete_grade": "C30", "rebar_grade": "HRB400", "slab_thickness_mm": 300, "cover_mm": 30, "column_width_mm": 500, "column_depth_mm": 500, "punching_load_kN": 850, "eta_factor": 1.0, "punching_stirrup_area_mm2": 1000})
    assert ok.passed is True
    assert ok.results["mode"] == "with_stirrups"
    assert ok.results["Fl_cap_kN"] == pytest.approx(882.594, rel=1e-3, abs=1e-3)


def test_rc_punching_fail():
    bad = run_calculation("structural.rc_punching_shear", {"slab_thickness_mm": 200, "column_width_mm": 400, "column_depth_mm": 400, "punching_load_kN": 900})
    assert bad.passed is False


def test_rc_punching_invalid():
    base = {"slab_thickness_mm": 300, "column_width_mm": 500, "column_depth_mm": 500, "punching_load_kN": 400}
    for v in INVALID + [-1.0]:
        p = dict(base); p["punching_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.rc_punching_shear", p)


def test_masonry_pass():
    ok = run_calculation("structural.masonry_bearing", {"effective_height_m": 3.3, "wall_thickness_mm": 240, "wall_length_mm": 3000, "masonry_strength_MPa": 2.5, "axial_load_kN": 300, "bearing_length_mm": 240, "bearing_width_mm": 240, "local_load_kN": 40, "allowable_slenderness": 22})
    assert ok.passed is True
    assert ok.results["beta"] == pytest.approx(13.75, rel=1e-3, abs=1e-3)
    assert ok.results["phi"] == pytest.approx(0.779063, rel=1e-3, abs=1e-3)
    assert ok.results["cap_wall_kN"] == pytest.approx(1402.312842, rel=1e-3, abs=1e-3)
    assert ok.results["gamma_local"] == pytest.approx(1.428661, rel=1e-3, abs=1e-3)
    assert ok.results["cap_local_kN"] == pytest.approx(144.009, rel=1e-3, abs=1e-3)


def test_masonry_fail():
    bad = run_calculation("structural.masonry_bearing", {"effective_height_m": 6.6, "wall_thickness_mm": 240, "wall_length_mm": 2000, "masonry_strength_MPa": 1.5, "axial_load_kN": 800, "bearing_length_mm": 240, "bearing_width_mm": 240, "local_load_kN": 200})
    assert bad.passed is False


def test_masonry_invalid():
    base = {"effective_height_m": 3.3, "wall_thickness_mm": 240, "wall_length_mm": 3000, "masonry_strength_MPa": 2.5, "axial_load_kN": 300, "bearing_length_mm": 240, "bearing_width_mm": 240, "local_load_kN": 40}
    for v in INVALID + [-1.0]:
        p = dict(base); p["axial_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.masonry_bearing", p)


def test_shallow_pass():
    ok = run_calculation("structural.shallow_foundation", {"fak_kPa": 180, "foundation_width_m": 3, "foundation_length_m": 4, "depth_m": 1.5, "gamma_above_kN_m3": 18, "vertical_load_kN": 1800, "weak_fakz_kPa": 80, "weak_layer_depth_m": 2, "eta_b": 0.3, "eta_d": 1.0})
    assert ok.passed is True
    assert ok.results["fa_kPa"] == pytest.approx(198.0, rel=1e-3, abs=1e-3)
    assert ok.results["pz_kPa"] == pytest.approx(55.140143, rel=1e-3, abs=1e-3)
    assert ok.results["faz_kPa"] == pytest.approx(134.0, rel=1e-3, abs=1e-3)


def test_shallow_fail():
    bad = run_calculation("structural.shallow_foundation", {"fak_kPa": 120, "foundation_width_m": 2, "foundation_length_m": 2, "depth_m": 1.0, "gamma_above_kN_m3": 18, "vertical_load_kN": 1500, "weak_fakz_kPa": 50, "weak_layer_depth_m": 1.0})
    assert bad.passed is False


def test_shallow_invalid():
    base = {"fak_kPa": 180, "foundation_width_m": 3, "foundation_length_m": 4, "depth_m": 1.5, "gamma_above_kN_m3": 18, "vertical_load_kN": 1800, "weak_fakz_kPa": 80, "weak_layer_depth_m": 2}
    for v in INVALID + [-1.0]:
        p = dict(base); p["vertical_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.shallow_foundation", p)


def test_seismic_pass():
    ok = run_calculation("structural.seismic_base_shear", {"intensity_deg": 7, "design_group": 1, "site_class": "II", "period_s": 0.6, "structural_weight_kN": 20000})
    assert ok.passed is True
    assert ok.results["Tg_s"] == pytest.approx(0.35, rel=1e-3, abs=1e-3)
    assert ok.results["alpha1"] == pytest.approx(0.049251, rel=1e-3, abs=1e-3)
    assert ok.results["FEk_kN"] == pytest.approx(837.267, rel=1e-3, abs=1e-3)
    assert ok.results["lambda_actual"] == pytest.approx(0.041863, rel=1e-3, abs=1e-3)


def test_seismic_rising_pass():
    ok = run_calculation("structural.seismic_base_shear", {"intensity_deg": 7, "design_group": 1, "site_class": "II", "period_s": 0.05, "structural_weight_kN": 20000})
    assert ok.results["alpha1"] == pytest.approx(0.08 * 0.95, rel=1e-3, abs=1e-3)
    assert ok.results["segment"] == "rising"


def test_seismic_fail():
    bad = run_calculation("structural.seismic_base_shear", {"intensity_deg": 7, "design_group": 1, "site_class": "II", "period_s": 4.0, "structural_weight_kN": 20000})
    assert bad.passed is False


def test_seismic_invalid():
    base = {"intensity_deg": 7, "design_group": 1, "site_class": "II", "period_s": 0.6, "structural_weight_kN": 20000}
    for v in INVALID + [-1.0]:
        p = dict(base); p["structural_weight_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.seismic_base_shear", p)
