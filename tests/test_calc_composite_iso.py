"""C18 金标准：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_cfst_pass():
    ok = run_calculation("structural.cfst_column", {"concrete_grade": "C40", "steel_grade": "Q355B", "outer_diameter_mm": 600, "wall_thickness_mm": 16, "column_length_m": 6, "axial_load_kN": 8000})
    assert ok.passed is True
    assert ok.results["alpha_sc"] == pytest.approx(0.11585, rel=1e-3, abs=1e-3)
    assert ok.results["theta"] == pytest.approx(1.84996, rel=1e-3, abs=1e-3)
    # 表 6.1.2 圆管：B=0.176·355/213+0.974=1.267，C=−0.104·19.1/14.4+0.031=−0.107；fsc=(1.212+1.267θ−0.107θ²)·19.1
    assert ok.results["f_sc_MPa"] == pytest.approx(60.939, rel=1e-3, abs=1e-3)
    assert ok.results["N0_kN"] == pytest.approx(17230.05, rel=1e-3, abs=1.0)


def test_cfst_fail():
    bad = run_calculation("structural.cfst_column", {"concrete_grade": "C30", "steel_grade": "Q355B", "outer_diameter_mm": 400, "wall_thickness_mm": 10, "column_length_m": 8, "axial_load_kN": 8000})
    assert bad.passed is False


def test_cfst_invalid():
    base = {"outer_diameter_mm": 600, "wall_thickness_mm": 16, "column_length_m": 6, "axial_load_kN": 8000}
    for v in INVALID + [-1.0]:
        p = dict(base); p["outer_diameter_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.cfst_column", p)
    p = dict(base); p["section_shape"] = "triangular"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.cfst_column", p)


def test_src_pass():
    ok = run_calculation("structural.src_column", {"steel_section_spec": "HM200x150", "concrete_grade": "C30", "steel_grade": "Q355B", "column_width_mm": 600, "column_depth_mm": 600, "axial_load_kN": 3000, "moment_kNm": 200, "steel_area_mm2": 20000})
    assert ok.passed is True
    assert ok.results["alpha"] == pytest.approx(0.055556, rel=1e-3, abs=1e-3)
    assert ok.results["mu_N"] == pytest.approx(3000 * 1000.0 / (14.3 * 340000 + 305 * 20000), rel=1e-6)
    # 压弯相关：Nu=10962kN，Mu 估算 1644.3kN·m，N/Nu+M/Mu=0.3953
    assert ok.results["Nu_kN"] == pytest.approx(10962.0)
    assert ok.results["interaction_N_M"] == pytest.approx(0.395305, rel=1e-3, abs=1e-3)


def test_src_fail():
    bad = run_calculation("structural.src_column", {"steel_section_spec": "HM200x150", "concrete_grade": "C30", "steel_grade": "Q355B", "column_width_mm": 500, "column_depth_mm": 500, "axial_load_kN": 5000, "moment_kNm": 300})
    assert bad.passed is False


def test_src_invalid():
    base = {"steel_section_spec": "HM200x150", "column_width_mm": 600, "column_depth_mm": 600, "axial_load_kN": 3000, "moment_kNm": 200}
    for v in INVALID:
        p = dict(base); p["column_width_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.src_column", p)
    p = dict(base); p["steel_section_spec"] = "NOTEXIST"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.src_column", p)


def test_stud_pass():
    ok = run_calculation("structural.composite_beam_stud", {"concrete_grade": "C30", "stud_diameter_mm": 19, "beam_steel_area_mm2": 10000, "concrete_slab_thickness_mm": 120, "effective_width_mm": 2000, "shear_span_length_m": 4, "provided_stud_count": 45, "stud_tensile_strength_MPa": 400})
    assert ok.passed is True
    # P0：Nv2=0.7·283.53·400/1000=79.388 < Nv1=79.854，控制值 79.388
    assert ok.results["Nv_c_kN"] == pytest.approx(79.388, rel=1e-3, abs=1e-3)
    assert ok.results["Vs_kN"] == pytest.approx(3050.0)
    assert ok.results["nf_required"] == pytest.approx(39.0)


def test_stud_fail():
    bad = run_calculation("structural.composite_beam_stud", {"concrete_grade": "C30", "stud_diameter_mm": 19, "beam_steel_area_mm2": 10000, "concrete_slab_thickness_mm": 120, "effective_width_mm": 2000, "shear_span_length_m": 4, "provided_stud_count": 10, "stud_tensile_strength_MPa": 400})
    assert bad.passed is False


def test_stud_invalid():
    base = {"stud_diameter_mm": 19, "beam_steel_area_mm2": 10000, "concrete_slab_thickness_mm": 120, "effective_width_mm": 2000, "shear_span_length_m": 4, "provided_stud_count": 45, "stud_tensile_strength_MPa": 400}
    for v in INVALID + [-1.0]:
        p = dict(base); p["stud_diameter_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.composite_beam_stud", p)
    p = dict(base); p["stud_height_mm"] = 50
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.composite_beam_stud", p)


def test_prestressed_pass():
    ok = run_calculation("structural.prestressed_beam", {"concrete_grade": "C40", "width_mm": 300, "height_mm": 700, "strand_area_mm2": 3000, "sigma_con_MPa": 1395, "transfer_length_m": 10, "moment_design_kNm": 800, "tension_load_MPa": 2.0})
    assert ok.passed is True
    # Ep=195000：σl1=4·195000/(10·1000)=78.0 MPa（非 Es 的 80.0）
    assert ok.results["sigma_l1_MPa"] == pytest.approx(78.0)
    assert ok.results["sigma_pc_avg_MPa"] > 0
    assert ok.results["crack_residual_MPa"] < 0
    assert ok.results["crack_residual_MPa"] == pytest.approx(2.0 - ok.results["sigma_pc_avg_MPa"], rel=1e-6)


def test_prestressed_fail():
    bad = run_calculation("structural.prestressed_beam", {"concrete_grade": "C40", "width_mm": 300, "height_mm": 700, "strand_area_mm2": 500, "sigma_con_MPa": 1395, "transfer_length_m": 3, "moment_design_kNm": 1500, "tension_load_MPa": 5.0})
    assert bad.passed is False


def test_prestressed_invalid():
    base = {"width_mm": 300, "height_mm": 700, "strand_area_mm2": 3000, "sigma_con_MPa": 1395, "moment_design_kNm": 800}
    for v in INVALID + [-1.0]:
        p = dict(base); p["sigma_con_MPa"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.prestressed_beam", p)


def test_pile_pass():
    ok = run_calculation("structural.pile_group_settlement", {"pile_diameter_mm": 600, "pile_count": 9, "pile_length_m": 20, "layers": [{"thickness_m": 10, "qsik_kPa": 40}, {"thickness_m": 10, "qsik_kPa": 60}], "tip_resistance_kPa": 1500, "vertical_load_kN": 8000, "cap_thickness_mm": 800, "cap_width_m": 5, "cap_length_m": 5, "punching_load_kN": 500, "soil_modulus_MPa": 60})
    assert ok.passed is True
    # P0：Quk=2309.07，Ra=Quk/2=1154.54；群桩 0.85·9·1154.54=8832.2 ≥ 8000
    assert ok.results["Quk_kN"] == pytest.approx(2309.07, rel=1e-3, abs=1.0)
    assert ok.results["Ra_kN"] == pytest.approx(1154.54, rel=1e-3, abs=1.0)
    assert ok.results["settlement_mm"] == pytest.approx(26.6667, rel=1e-3, abs=1e-3)


def test_pile_fail():
    bad = run_calculation("structural.pile_group_settlement", {"pile_diameter_mm": 400, "pile_count": 4, "pile_length_m": 12, "layers": [{"thickness_m": 12, "qsik_kPa": 30}], "tip_resistance_kPa": 800, "vertical_load_kN": 9000, "cap_thickness_mm": 600, "cap_width_m": 3, "cap_length_m": 3, "punching_load_kN": 2000, "soil_modulus_MPa": 8})
    assert bad.passed is False


def test_pile_invalid():
    base = {"pile_diameter_mm": 600, "pile_count": 9, "pile_length_m": 20, "layers": [{"thickness_m": 10, "qsik_kPa": 40}], "tip_resistance_kPa": 1500, "vertical_load_kN": 9000, "cap_thickness_mm": 800, "cap_width_m": 5, "cap_length_m": 5, "punching_load_kN": 500}
    for v in INVALID:
        p = dict(base); p["pile_count"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.pile_group_settlement", p)
    p = dict(base); p["layers"] = []
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.pile_group_settlement", p)


def test_isolation_pass():
    ok = run_calculation("structural.seismic_isolation_bearing", {"building_class": "B", "bearing_area_mm2": 200000, "vertical_load_kN": 1800, "max_compression_kN": 3000, "min_tension_kN": 50, "horizontal_displacement_mm": 200, "rubber_thickness_mm": 150})
    assert ok.passed is True
    assert ok.results["sigma_long_MPa"] == pytest.approx(9.0)
    assert ok.results["sigma_max_MPa"] == pytest.approx(15.0)
    assert ok.results["shear_strain"] == pytest.approx(1.33333, rel=1e-3, abs=1e-3)
    # 仅传面积时等效圆径 D=√(4A/π)=504.6mm，剪应变限值 min(0.55D,3Tr)/Tr=277.5/150=1.850
    assert ok.results["D_mm"] == pytest.approx(504.6265, rel=1e-3, abs=1e-3)
    assert ok.results["shear_limit"] == pytest.approx(1.850297, rel=1e-3, abs=1e-3)


def test_isolation_fail():
    bad = run_calculation("structural.seismic_isolation_bearing", {"building_class": "A", "bearing_area_mm2": 100000, "vertical_load_kN": 1800, "max_compression_kN": 4000, "min_tension_kN": 200, "horizontal_displacement_mm": 500, "rubber_thickness_mm": 100})
    assert bad.passed is False


def test_isolation_no_diameter_triggers_055D():
    # 仅传面积 200000mm²：等效圆径 D=504.6mm，0.55D=277.5mm < 3Tr=450mm，剪应变限值由 0.55D 控制
    r = run_calculation("structural.seismic_isolation_bearing", {"building_class": "B", "bearing_area_mm2": 200000, "vertical_load_kN": 1800, "horizontal_displacement_mm": 270, "rubber_thickness_mm": 150})
    assert r.results["D_mm"] == pytest.approx(504.6265, rel=1e-3, abs=1e-3)
    assert r.results["shear_limit"] == pytest.approx(0.55 * 504.6265 / 150.0, rel=1e-3, abs=1e-3)
    assert r.results["shear_strain"] == pytest.approx(1.8)
    assert r.passed is True
    # S2 校核：小于 5.0 不通过
    bad = run_calculation("structural.seismic_isolation_bearing", {"building_class": "B", "bearing_area_mm2": 200000, "vertical_load_kN": 1800, "horizontal_displacement_mm": 200, "rubber_thickness_mm": 150, "second_shape_factor": 4.0})
    assert bad.passed is False


def test_isolation_invalid():
    base = {"building_class": "B", "bearing_area_mm2": 200000, "vertical_load_kN": 1800, "horizontal_displacement_mm": 200, "rubber_thickness_mm": 150}
    for v in INVALID:
        p = dict(base); p["vertical_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.seismic_isolation_bearing", p)
    p = dict(base); p["building_class"] = "D"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.seismic_isolation_bearing", p)
