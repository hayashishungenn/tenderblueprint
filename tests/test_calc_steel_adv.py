"""C17 金标准：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_steel_beam_pass():
    ok = run_calculation("structural.steel_beam_stability", {"section_spec": "HN400x200", "steel_grade": "Q355B", "moment_kNm": 80, "unsupported_length_m": 3, "span_m": 6})
    assert ok.passed is True
    # 附录 C 双参数 φb（λy=100.86、βb=11.26），独立手算 φb=0.4006
    assert ok.results["phi_b"] == pytest.approx(0.400603, rel=1e-3, abs=1e-3)
    assert ok.results["beta_b"] == pytest.approx(11.260228, rel=1e-3, abs=1e-3)
    assert ok.results["stress_MPa"] == pytest.approx(211.322, rel=1e-3, abs=1e-3)
    assert ok.results["h0_tw"] == pytest.approx(46.75)
    assert ok.results["epsilon_k"] == pytest.approx(0.813617, rel=1e-3, abs=1e-3)


def test_steel_beam_fail():
    bad = run_calculation("structural.steel_beam_stability", {"section_spec": "HN400x200", "steel_grade": "Q355B", "moment_kNm": 250, "unsupported_length_m": 3, "span_m": 6})
    assert bad.passed is False


def test_steel_beam_invalid():
    base = {"section_spec": "HN400x200", "steel_grade": "Q355B", "moment_kNm": 80, "unsupported_length_m": 3}
    for v in INVALID + [-1.0]:
        p = dict(base); p["moment_kNm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.steel_beam_stability", p)
    p = dict(base); p["section_spec"] = "NOTEXIST"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.steel_beam_stability", p)


def test_plate_compactness_pass():
    ok = run_calculation("structural.steel_plate_compactness", {"section_spec": "HN400x200", "steel_grade": "Q355B", "required_class": "S3"})
    assert ok.passed is True
    # εk=√(235/fy)，fy=355 → 0.8136；翼缘 7.38≤9εk=7.32? 7.38>7.32 故 S2（独立手算）
    assert ok.results["epsilon_k"] == pytest.approx(0.813617, rel=1e-3, abs=1e-3)
    assert ok.results["flange_ratio"] == pytest.approx(7.384615, rel=1e-3, abs=1e-3)
    assert ok.results["section_class"] == "S2"


def test_plate_compactness_fail():
    bad = run_calculation("structural.steel_plate_compactness", {"section_spec": "HN400x200", "steel_grade": "Q355B", "required_class": "S3", "flange_b1_mm": 190, "flange_tf_mm": 13})
    assert bad.passed is False
    assert bad.results["flange_class"] == "S5"


def test_plate_compactness_invalid():
    base = {"section_spec": "HN400x200", "steel_grade": "Q355B", "required_class": "S3"}
    p = dict(base); p["required_class"] = "S9"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.steel_plate_compactness", p)
    p = dict(base); p["flange_tf_mm"] = -1.0
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.steel_plate_compactness", p)


def test_panel_zone_pass():
    ok = run_calculation("structural.steel_panel_zone", {"left_beam_moment_kNm": 300, "right_beam_moment_kNm": 300, "beam_depth_mm": 600, "column_shear_kN": 200, "column_depth_mm": 400, "web_thickness_mm": 14, "steel_grade": "Q355B"})
    assert ok.passed is True
    assert ok.results["Vpz_kN"] == pytest.approx(800.0)
    # P0：(4/3)·175·400·14/1000 = 1306.67 kN（hb 已消去，GB 50017 §12.3.3）
    assert ok.results["capacity_kN"] == pytest.approx(1306.667, rel=1e-3, abs=1e-3)
    assert ok.results["tw_limit_mm"] == pytest.approx(11.111, rel=1e-3, abs=1e-3)


def test_panel_zone_fail():
    bad = run_calculation("structural.steel_panel_zone", {"left_beam_moment_kNm": 800, "right_beam_moment_kNm": 800, "beam_depth_mm": 600, "column_shear_kN": 100, "column_depth_mm": 400, "web_thickness_mm": 8, "steel_grade": "Q355B"})
    assert bad.passed is False


def test_panel_zone_invalid():
    base = {"left_beam_moment_kNm": 300, "right_beam_moment_kNm": 300, "beam_depth_mm": 600, "column_shear_kN": 200, "column_depth_mm": 400, "web_thickness_mm": 14}
    for v in INVALID + [-1.0]:
        p = dict(base); p["web_thickness_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.steel_panel_zone", p)


def test_column_base_pass():
    ok = run_calculation("structural.steel_column_base", {"base_type": "exposed", "axial_load_kN": 1500, "moment_kNm": 200, "shear_kN": 100, "base_plate_length_mm": 600, "base_plate_width_mm": 500, "plate_thickness_mm": 40, "column_depth_mm": 400, "anchor_bolt_diameter_mm": 30, "anchor_bolt_tensile_design_kN": 200, "concrete_fc_MPa": 14.3})
    assert ok.passed is True
    assert ok.results["sigma_max_MPa"] == pytest.approx(12.0)
    assert ok.results["tp_req_mm"] == pytest.approx(34.933, rel=1e-3, abs=1e-3)


def test_column_base_embedded_pass():
    ok = run_calculation("structural.steel_column_base", {"base_type": "embedded", "axial_load_kN": 1200, "moment_kNm": 100, "shear_kN": 80, "base_plate_length_mm": 800, "base_plate_width_mm": 600, "plate_thickness_mm": 42, "column_depth_mm": 400, "anchor_bolt_diameter_mm": 30, "anchor_bolt_tensile_design_kN": 200, "concrete_fc_MPa": 14.3, "embed_depth_mm": 1200})
    assert ok.passed is True
    assert ok.results["embed_req_mm"] == pytest.approx(1000.0)


def test_column_base_fail():
    bad = run_calculation("structural.steel_column_base", {"base_type": "exposed", "axial_load_kN": 3000, "moment_kNm": 600, "shear_kN": 100, "base_plate_length_mm": 600, "base_plate_width_mm": 500, "plate_thickness_mm": 16, "column_depth_mm": 400, "anchor_bolt_diameter_mm": 24, "anchor_bolt_tensile_design_kN": 120, "concrete_fc_MPa": 14.3})
    assert bad.passed is False


def test_column_base_large_eccentricity_finite_fail():
    # e = M/N = 400/1000 = 0.4m = 400mm ≥ Lp/2 = 300mm：须返回有限不通过校核，不得抛 non_finite_check
    bad = run_calculation("structural.steel_column_base", {"base_type": "exposed", "axial_load_kN": 1000, "moment_kNm": 400, "shear_kN": 50, "base_plate_length_mm": 600, "base_plate_width_mm": 500, "plate_thickness_mm": 40, "column_depth_mm": 400, "anchor_bolt_diameter_mm": 30, "anchor_bolt_tensile_design_kN": 200, "concrete_fc_MPa": 14.3})
    assert bad.passed is False
    assert bad.results["e_mm"] == pytest.approx(400.0)
    assert bad.results["sigma_max_MPa"] == pytest.approx(1.0e6)
    assert bad.checks and all(c.unit for c in bad.checks)


def test_column_base_invalid():
    base = {"base_type": "exposed", "axial_load_kN": 1500, "moment_kNm": 200, "shear_kN": 100, "base_plate_length_mm": 600, "base_plate_width_mm": 500, "plate_thickness_mm": 40, "column_depth_mm": 400, "anchor_bolt_diameter_mm": 30, "concrete_fc_MPa": 14.3}
    for v in INVALID + [-1.0]:
        p = dict(base); p["plate_thickness_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.steel_column_base", p)


def test_space_truss_pass():
    ok = run_calculation("structural.space_truss_ball_joint", {"section_spec": "P48.3x3.6", "steel_grade": "Q235B", "member_force_kN": 40, "member_type": "compression", "effective_length_m": 2, "joint_type": "welded_ball", "ball_diameter_mm": 250, "ball_thickness_mm": 10, "tube_diameter_mm": 48})
    assert ok.passed is True
    assert ok.results["member_cap_kN"] == pytest.approx(43.69, rel=1e-2, abs=0.1)
    assert ok.results["joint_cap_kN"] == pytest.approx(114.87, rel=1e-2, abs=0.5)


def test_space_truss_fail():
    bad = run_calculation("structural.space_truss_ball_joint", {"section_spec": "P48.3x3.6", "steel_grade": "Q235B", "member_force_kN": 200, "member_type": "compression", "effective_length_m": 2, "joint_type": "welded_ball", "ball_diameter_mm": 250, "ball_thickness_mm": 10, "tube_diameter_mm": 48})
    assert bad.passed is False


def test_space_truss_invalid():
    base = {"section_spec": "P48.3x3.6", "member_force_kN": 40, "member_type": "compression", "effective_length_m": 2, "joint_type": "welded_ball"}
    for v in INVALID:
        p = dict(base); p["member_force_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.space_truss_ball_joint", p)
    p = dict(base); p["joint_type"] = "bolted_ball"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.space_truss_ball_joint", p)


def test_portal_frame_pass():
    # 弱轴摇摆柱 + 平面外稳定纳入校核后的通过工况（原 120kN·m 工况弱轴 λc=168 不通过，已改小工况）
    ok = run_calculation("structural.portal_frame_rafter", {"section_spec": "HN400x200", "steel_grade": "Q355B", "rafter_moment_kNm": 60, "rafter_shear_kN": 40, "out_of_plane_length_m": 2, "column_axial_kN": 300, "column_length_m": 4, "span_m": 12})
    assert ok.passed is True
    assert ok.results["sigma_MPa"] == pytest.approx(60.469, rel=1e-3, abs=1e-3)
    assert ok.results["tau_MPa"] == pytest.approx(20.053, rel=1e-3, abs=1e-3)
    assert ok.results["sigma_out_MPa"] == pytest.approx(101.233, rel=1e-3, abs=1e-3)
    assert ok.results["lambda_col"] == pytest.approx(134.476, rel=1e-3, abs=1e-3)


def test_portal_frame_fail():
    bad = run_calculation("structural.portal_frame_rafter", {"section_spec": "HN200x100", "steel_grade": "Q355B", "rafter_moment_kNm": 500, "rafter_shear_kN": 400, "out_of_plane_length_m": 6, "column_axial_kN": 1500, "column_length_m": 8, "span_m": 18})
    assert bad.passed is False


def test_portal_frame_invalid():
    base = {"section_spec": "HN400x200", "rafter_moment_kNm": 120, "rafter_shear_kN": 80, "out_of_plane_length_m": 3, "column_axial_kN": 400, "column_length_m": 5, "span_m": 12}
    for v in INVALID:
        p = dict(base); p["column_axial_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.portal_frame_rafter", p)
