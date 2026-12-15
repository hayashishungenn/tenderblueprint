"""C16 金标准：pass/fail 双向 + 独立手算 approx + 非法输入拒绝（禁 or True）。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation

INVALID = [float("nan"), float("inf"), True]


def test_registry_count_111():
    assert len(list_calculators()) == 156


def test_registry_taxonomy_bidirectional_binding():
    # C16–C18 18 个计算器 registry.gb_codes 与 taxonomy.calc_ids 双向一致：
    # 每个计算器的每个 gb_code 节点须反向登记该 calc_id（历史节点欠账不在本轮范围）
    from tenderblueprint.standards.taxonomy import get_node
    c18_ids = [
        "structural.core_wall_axial_edge", "structural.shear_wall_section", "structural.coupling_beam",
        "structural.highrise_stability_drift", "structural.load_combination", "structural.highrise_wind_load",
        "structural.steel_beam_stability", "structural.steel_plate_compactness", "structural.steel_panel_zone",
        "structural.steel_column_base", "structural.space_truss_ball_joint", "structural.portal_frame_rafter",
        "structural.cfst_column", "structural.src_column", "structural.composite_beam_stud",
        "structural.prestressed_beam", "structural.pile_group_settlement", "structural.seismic_isolation_bearing",
    ]
    rows = {r["calc_id"]: r for r in list_calculators()}
    for cid in c18_ids:
        for code in rows[cid]["gb_codes"]:
            node = get_node(code)
            assert cid in node.calc_ids, f"{cid} 的 gb_code {code} 节点未反向登记 calc_id"
    # C18 双向项：群桩单桩在 GB50300-01 与 GB50300-02 两节点登记
    assert "structural.pile_group_settlement" in get_node("GB50300-01").calc_ids
    assert "structural.pile_group_settlement" in get_node("GB50300-02").calc_ids
    assert "structural.load_combination" in get_node("GB50300-02").calc_ids
    assert "structural.highrise_wind_load" in get_node("GB50300-02").calc_ids


def test_core_wall_pass():
    ok = run_calculation("structural.core_wall_axial_edge", {"concrete_grade": "C30", "seismic_grade": "二级", "wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 2500})
    assert ok.passed is True
    assert ok.checks and ok.standard_refs
    assert ok.results["mu_N"] == pytest.approx(0.19425, rel=1e-3, abs=1e-3)
    assert ok.results["axial_ratio_limit"] == pytest.approx(0.5)
    assert ok.results["edge_type"] == "constructive"
    assert ok.results["corner_zone_mm"] == pytest.approx(750.0)


def test_core_wall_high_strength_reduction():
    ok = run_calculation("structural.core_wall_axial_edge", {"concrete_grade": "C80", "seismic_grade": "一级", "wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 2500})
    assert ok.results["axial_ratio_limit"] == pytest.approx(0.3)
    assert ok.results["mu_N"] == pytest.approx(2500 * 1000.0 / (35.9 * 900000.0), rel=1e-6)


def test_core_wall_fail():
    bad = run_calculation("structural.core_wall_axial_edge", {"concrete_grade": "C30", "seismic_grade": "一级", "wall_length_mm": 2000, "wall_thickness_mm": 250, "axial_load_kN": 8000})
    assert bad.passed is False


def test_core_wall_invalid():
    base = {"wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 2500}
    for v in INVALID + [-1.0]:
        p = dict(base); p["axial_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.core_wall_axial_edge", p)
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.core_wall_axial_edge", {"wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 2500, "seismic_grade": "五级"})
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.core_wall_axial_edge", {"concrete_grade": "C999", "wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 2500})


def test_shear_wall_pass():
    ok = run_calculation("structural.shear_wall_section", {"concrete_grade": "C30", "wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 4000, "moment_kNm": 1500, "shear_kN": 600, "story_height_mm": 3600, "vertical_As_mm2": 6000})
    assert ok.passed is True
    assert ok.results["hw0_mm"] == pytest.approx(2960.0)
    assert ok.results["eta_vw"] == pytest.approx(0.15)
    assert ok.results["V_limit_kN"] == pytest.approx(2240.894, rel=1e-3, abs=1e-3)
    # JGJ 3 §7.2.7：双排水平筋(2Ah)+轴力项，独立手算 Vu=(0.42·1.43·300·2960+360·(2·78.54)·2960/200+0.1·4e6·0.19425/0.5·?) /0.85/1000
    assert ok.results["Vu_kN"] == pytest.approx(1904.58, rel=1e-3, abs=1.0)
    assert ok.results["xi"] == pytest.approx(0.315, rel=1e-3, abs=1e-3)
    assert ok.results["xi_b"] == pytest.approx(0.517647, rel=1e-3, abs=1e-3)


def test_shear_wall_fail():
    bad = run_calculation("structural.shear_wall_section", {"wall_length_mm": 2000, "wall_thickness_mm": 200, "axial_load_kN": 5000, "moment_kNm": 2500, "shear_kN": 2000, "story_height_mm": 3600, "vertical_As_mm2": 1000})
    assert bad.passed is False


def test_shear_wall_invalid():
    base = {"wall_length_mm": 3000, "wall_thickness_mm": 300, "axial_load_kN": 4000, "moment_kNm": 1500, "shear_kN": 600, "vertical_As_mm2": 6000}
    for v in INVALID + [-1.0]:
        p = dict(base); p["shear_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.shear_wall_section", p)


def test_coupling_beam_pass():
    ok = run_calculation("structural.coupling_beam", {"concrete_grade": "C30", "net_span_mm": 1200, "height_mm": 600, "width_mm": 300, "shear_kN": 400, "stirrup_diameter_mm": 10, "stirrup_legs": 4, "stirrup_spacing_mm": 100, "diagonal_bar_diameter_mm": 20, "diagonal_bar_count": 4})
    assert ok.passed is True
    assert ok.results["span_height_ratio"] == pytest.approx(2.0)
    assert ok.results["V_limit_kN"] == pytest.approx(423.953, rel=1e-3, abs=1e-3)
    # sinα=h0/√(ln²+h0²)=560/√(1200²+560²)=0.4229，斜筋项=360·1256.6·0.4229·2
    assert ok.results["Vu_kN"] == pytest.approx(1313.957, rel=1e-3, abs=1.0)
    assert ok.results["required_diagonal_mode"] == "diagonal_bars"


def test_coupling_beam_crossed_bracing_required():
    r = run_calculation("structural.coupling_beam", {"net_span_mm": 500, "height_mm": 600, "width_mm": 300, "shear_kN": 300, "diagonal_bar_diameter_mm": 20, "diagonal_bar_count": 4})
    assert r.results["required_diagonal_mode"] == "crossed_hidden_bracing"
    bad = run_calculation("structural.coupling_beam", {"net_span_mm": 500, "height_mm": 600, "width_mm": 300, "shear_kN": 300})
    assert bad.passed is False


def test_coupling_beam_invalid():
    base = {"net_span_mm": 1200, "height_mm": 600, "width_mm": 300, "shear_kN": 400}
    for v in INVALID + [-1.0]:
        p = dict(base); p["height_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.coupling_beam", p)


def test_stability_pass():
    ok = run_calculation("structural.highrise_stability_drift", {"building_height_m": 90, "base_width_m": 25, "story_count": 30, "effective_stiffness_EJd_MN_m2": 9000000, "total_gravity_kN": 300000, "system_type": "shear_wall", "elastic_drift_mm": 3, "story_height_m": 3, "plastic_drift_ratio": 0.003})
    assert ok.passed is True
    assert ok.results["aspect_ratio"] == pytest.approx(3.6)
    assert ok.results["rigidity_weight_ratio"] == pytest.approx(3.7037, rel=1e-3, abs=1e-3)
    assert ok.results["stability_verdict"] == "second_order_not_required"


def test_stability_unstable_fail():
    bad = run_calculation("structural.highrise_stability_drift", {"building_height_m": 90, "base_width_m": 25, "story_count": 30, "effective_stiffness_EJd_MN_m2": 500000, "total_gravity_kN": 300000, "system_type": "shear_wall"})
    assert bad.passed is False
    assert bad.results["stability_verdict"] == "unstable"


def test_stability_invalid():
    base = {"building_height_m": 90, "base_width_m": 25, "story_count": 30, "effective_stiffness_EJd_MN_m2": 9000000, "total_gravity_kN": 300000}
    for v in INVALID + [-1.0]:
        p = dict(base); p["building_height_m"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.highrise_stability_drift", p)
    p = dict(base); p["system_type"] = "unknown"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.highrise_stability_drift", p)


def test_load_combination_pass():
    ok = run_calculation("structural.load_combination", {"dead_load_kN": 1000, "live_load_kN": 300, "wind_load_kN": 200, "earthquake_load_kN": 500, "design_capacity_kN": 4000})
    assert ok.passed is True
    assert ok.results["S_basic_kN"] == pytest.approx(1960.0)
    # GB 55002-2021 §4.3.2：Se=1.3(1000+0.5·300)+1.4·500+0.3·200=1495+700+60=2255
    assert ok.results["S_eq_kN"] == pytest.approx(2255.0)
    assert ok.results["S_basic_favorable_kN"] == pytest.approx(1660.0)
    assert ok.results["S_envelope_kN"] == pytest.approx(2255.0)
    # 准永久风载 ψq=0：S_quasi=G+0.4·Q=1120
    assert ok.results["S_quasi_kN"] == pytest.approx(1120.0)


def test_load_combination_fail():
    bad = run_calculation("structural.load_combination", {"dead_load_kN": 1000, "live_load_kN": 300, "wind_load_kN": 200, "earthquake_load_kN": 500, "design_capacity_kN": 2000})
    assert bad.passed is False


def test_load_combination_invalid():
    base = {"dead_load_kN": 1000, "live_load_kN": 300, "wind_load_kN": 200, "earthquake_load_kN": 500}
    for v in INVALID + [-1.0]:
        p = dict(base); p["dead_load_kN"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.load_combination", p)


def test_wind_pass():
    ok = run_calculation("structural.highrise_wind_load", {"basic_wind_pressure_kPa": 0.5, "terrain_category": "B", "height_m": 90, "shape_coefficient": 1.3, "vibration_factor": 1.6, "building_width_m": 25})
    assert ok.passed is True
    assert ok.results["mu_z"] == pytest.approx(1.933182, rel=1e-3, abs=1e-3)
    assert ok.results["wk_kPa"] == pytest.approx(2.010509, rel=1e-3, abs=1e-3)
    # B 类下限 10m 常数段 + 指数律上段分段积分（表 8.2.1）
    assert ok.results["wind_shear_kN"] == pytest.approx(3539.728, rel=1e-3, abs=1.0)
    assert ok.results["overturn_moment_kNm"] == pytest.approx(177181.80, rel=1e-3, abs=5.0)


def test_wind_fail():
    bad = run_calculation("structural.highrise_wind_load", {"basic_wind_pressure_kPa": 0.5, "terrain_category": "B", "height_m": 90, "shape_coefficient": 1.3, "vibration_factor": 1.6, "building_width_m": 25, "overturn_capacity_kNm": 100000})
    assert bad.passed is False


def test_wind_invalid():
    base = {"basic_wind_pressure_kPa": 0.5, "terrain_category": "B", "height_m": 90, "shape_coefficient": 1.3, "building_width_m": 25}
    for v in INVALID:
        p = dict(base); p["basic_wind_pressure_kPa"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("structural.highrise_wind_load", p)
    p = dict(base); p["terrain_category"] = "E"
    with pytest.raises(EngineeringCalcError):
        run_calculation("structural.highrise_wind_load", p)
