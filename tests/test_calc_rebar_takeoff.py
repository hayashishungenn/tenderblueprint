"""C15 金标准（整改后）：22G101 平法钢筋算量与定尺下料，独立手算 approx + fail + 非法输入。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import get_calculator, run_calculation

INVALID = [float("nan"), float("inf"), True]


def _expect_invalid(calc_id, base, mutate_key):
    for v in INVALID + [-1.0]:
        p = dict(base)
        p[mutate_key] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation(calc_id, p)


def _sched(r, name):
    for item in r.results["rebar_schedule"]:
        if item["item_name"] == name:
            return item
    raise AssertionError(f"missing schedule item {name}")


def test_registry_93_and_ids():
    from tenderblueprint.engineering.calc.registry import list_calculators

    rows = list_calculators()
    assert len(rows) == 136
    ids = {r["calc_id"] for r in rows}
    for cid in [
        "rebar.column_takeoff", "rebar.beam_takeoff", "rebar.slab_takeoff",
        "rebar.shear_wall_takeoff", "rebar.foundation_takeoff",
        "rebar.stair_takeoff", "rebar.cutting_stock",
    ]:
        assert cid in ids
    from tenderblueprint.standards.taxonomy import get_node

    both = set(get_node("GB50300-02").calc_ids)
    for cid in [
        "rebar.column_takeoff", "rebar.beam_takeoff", "rebar.slab_takeoff",
        "rebar.shear_wall_takeoff", "rebar.foundation_takeoff",
        "rebar.stair_takeoff", "rebar.cutting_stock",
    ]:
        assert cid in both
    assert "rebar.foundation_takeoff" in set(get_node("GB50300-01").calc_ids)
    assert len(list_calculators(discipline="structural")) == 43


# ---- required_params 最小集契约：仅必填项能跑通（可选走默认）----
COLUMN_MIN = {"column_width_mm": 600, "column_depth_mm": 600, "clear_height_mm": 3600,
              "longitudinal_diameter_mm": 20, "stirrup_diameter_mm": 8,
              "stirrup_spacing_dense_mm": 100, "stirrup_spacing_sparse_mm": 200}
BEAM_MIN = {"beam_width_mm": 300, "beam_height_mm": 600, "net_span_mm": 6000, "support_width_mm": 400,
            "top_diameter_mm": 20, "bottom_diameter_mm": 22, "stirrup_diameter_mm": 8,
            "stirrup_spacing_dense_mm": 100, "stirrup_spacing_sparse_mm": 200}
SLAB_MIN = {"slab_length_mm": 6000, "slab_width_mm": 4500, "slab_thickness_mm": 140,
            "spacing_x_mm": 150, "spacing_y_mm": 200, "bottom_diameter_mm": 10}
WALL_MIN = {"wall_length_mm": 5000, "wall_height_mm": 3200, "wall_thickness_mm": 200,
            "vertical_diameter_mm": 12, "vertical_spacing_mm": 200,
            "horizontal_diameter_mm": 12, "horizontal_spacing_mm": 200,
            "tie_diameter_mm": 6, "tie_spacing_mm": 600}
FOUND_MIN = {"foundation_length_mm": 3000, "foundation_width_mm": 2600, "thickness_mm": 600,
             "bottom_x_diameter_mm": 16, "bottom_x_spacing_mm": 150,
             "bottom_y_diameter_mm": 16, "bottom_y_spacing_mm": 150}
STAIR_MIN = {"horizontal_net_span_mm": 3600, "flight_rise_mm": 1800, "flight_width_mm": 1200, "slab_thickness_mm": 140,
             "bottom_diameter_mm": 12, "bottom_spacing_mm": 150,
             "top_diameter_mm": 10, "top_spacing_mm": 150,
             "dist_diameter_mm": 8, "dist_spacing_mm": 200}
CUT_MIN = {"demands": [{"length_mm": 3000, "count": 2}], "diameter_mm": 12}


def test_required_params_minimal_sets():
    cases = [
        ("rebar.column_takeoff", COLUMN_MIN), ("rebar.beam_takeoff", BEAM_MIN),
        ("rebar.slab_takeoff", SLAB_MIN), ("rebar.shear_wall_takeoff", WALL_MIN),
        ("rebar.foundation_takeoff", FOUND_MIN), ("rebar.stair_takeoff", STAIR_MIN),
        ("rebar.cutting_stock", CUT_MIN),
    ]
    for cid, minimal in cases:
        req = get_calculator(cid)["required_params"]
        assert set(req) <= set(minimal), (cid, req)
        r = run_calculation(cid, dict(minimal))
        assert r.results["rebar_schedule"]


COLUMN_PASS = {"column_width_mm": 600, "column_depth_mm": 600, "clear_height_mm": 3600,
               "longitudinal_diameter_mm": 20, "longitudinal_count": 12, "longitudinal_grade": "HRB400",
               "stirrup_diameter_mm": 8, "stirrup_grade": "HPB300",
               "stirrup_spacing_dense_mm": 100, "stirrup_spacing_sparse_mm": 200,
               "inner_tie_count": 0, "column_position": "middle", "connection_type": "lap",
               "stirrup_hook": "135", "cover_mm": 25, "concrete_grade": "C30", "seismic_grade": 2, "lap_percent": 25}


def test_column_pass():
    # 手算：laE=1.15*0.14*(360/1.43)*20=810.629371；llE=1.2*laE=972.755245
    # middle 两端加密 max(3600/6,600,500)=600；n_enc=2*(ceil(600/100)+1)=14
    # 非加密 2400→max(0,ceil(2400/200)-1)=11，合计 25；纵筋单长=3600+972.755=4572.755
    # 外箍单长=2*(550+550)+2*(1.9*8+80)=2390.4；12Φ20 ρ=12*π*400/4/360000=0.010472≥0.007(二级)
    r = run_calculation("rebar.column_takeoff", dict(COLUMN_PASS))
    assert r.passed is True
    assert r.results["laE_mm"] == pytest.approx(810.629371, rel=1e-3, abs=1e-3)
    assert r.results["llE_mm"] == pytest.approx(972.755245, rel=1e-3, abs=1e-3)
    assert r.results["enc_len_bot_mm"] == pytest.approx(600.0, rel=1e-3, abs=1e-3)
    assert r.results["enc_len_top_mm"] == pytest.approx(600.0, rel=1e-3, abs=1e-3)
    assert r.results["stirrup_levels"] == 25
    assert r.results["sparse_stirrup_count"] == 11
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(4572.755245, rel=1e-3, abs=1e-3)
    assert _sched(r, "箍筋（外箍）")["single_length_mm"] == pytest.approx(2390.4, rel=1e-3, abs=1e-3)
    assert r.results["rho"] == pytest.approx(0.010471976, rel=1e-3, abs=1e-6)
    assert r.results["rho_min"] == pytest.approx(0.007, rel=1e-3, abs=1e-9)
    assert r.results["total_weight_kg"] == pytest.approx(158.8838, rel=1e-3, abs=0.01)


def test_column_bottom_bent_anchor():
    # fd=500 ≥0.6laE(486.378) → 弯锚 500+max(6*20,150)=650；下端加密 max(3600/3,600,500)=1200→13 根
    p = dict(COLUMN_PASS)
    p["column_position"] = "bottom"
    p["foundation_depth_mm"] = 500
    r = run_calculation("rebar.column_takeoff", p)
    assert r.results["bottom_anchor_mode"] == "bent"
    assert r.results["enc_len_bot_mm"] == pytest.approx(1200.0, rel=1e-3, abs=1e-3)
    assert r.results["enc_stirrup_count"] == 20
    assert r.results["stirrup_levels"] == 28
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(3600 + 650 + 972.755245, rel=1e-3, abs=0.01)
    # fd=300 <0.6laE → 深+15d=300+300=600
    p2 = dict(COLUMN_PASS)
    p2["column_position"] = "bottom"
    p2["foundation_depth_mm"] = 300
    r2 = run_calculation("rebar.column_takeoff", p2)
    assert r2.results["bottom_anchor_mode"] == "bent15"
    assert r2.results["longitudinal_single_length_mm"] == pytest.approx(3600 + 600 + 972.755245, rel=1e-3, abs=0.01)


def test_column_bottom_straight_anchor():
    p = dict(COLUMN_PASS)
    p["column_position"] = "bottom"
    p["foundation_depth_mm"] = 1000
    r = run_calculation("rebar.column_takeoff", p)
    assert r.results["bottom_anchor_mode"] == "straight"
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(3600 + 810.629371 + 972.755245, rel=1e-3, abs=0.01)


def test_column_non_bottom_foundation_depth_validated():
    # 非 bottom 也须校验 foundation_depth_mm 有限正数：负数/bool 拒绝
    p = dict(COLUMN_PASS)
    p["foundation_depth_mm"] = -5
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.column_takeoff", p)


def test_column_mechanical_no_lap():
    p = dict(COLUMN_PASS)
    p["connection_type"] = "mechanical"
    r = run_calculation("rebar.column_takeoff", p)
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(3600.0, rel=1e-3, abs=1e-3)
    assert r.passed is True


def test_column_fail():
    p = dict(COLUMN_PASS)
    p["max_steel_content_kg_m3"] = 50.0
    assert run_calculation("rebar.column_takeoff", p).passed is False
    # 8Φ20 ρ=0.006981 < 二级 0.007 → fail
    p2 = dict(COLUMN_PASS)
    p2["longitudinal_count"] = 8
    r2 = run_calculation("rebar.column_takeoff", p2)
    assert r2.results["rho"] == pytest.approx(0.006981317, rel=1e-3, abs=1e-6)
    assert r2.passed is False


def test_column_invalid():
    _expect_invalid("rebar.column_takeoff", dict(COLUMN_PASS), "clear_height_mm")
    p = dict(COLUMN_PASS)
    p["longitudinal_diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.column_takeoff", p)


BEAM_PASS = {"beam_width_mm": 300, "beam_height_mm": 600, "net_span_mm": 6000, "support_width_mm": 400,
             "top_diameter_mm": 20, "top_count": 2, "top_grade": "HRB400", "first_row_count": 2, "second_row_count": 2,
             "bottom_diameter_mm": 22, "bottom_count": 2, "bottom_grade": "HRB400",
             "waist_diameter_mm": 12, "waist_count_per_side": 1, "waist_type": "construction", "waist_grade": "HRB400",
             "stirrup_diameter_mm": 8, "stirrup_grade": "HPB300",
             "stirrup_spacing_dense_mm": 100, "stirrup_spacing_sparse_mm": 200,
             "stirrup_hook": "135", "cover_mm": 25, "concrete_grade": "C30", "seismic_grade": 2}


def test_beam_pass():
    # 手算：可用直锚 400-25=375 < laE20=810.629 且 ≥0.4laE → 弯锚 375+300=675；下部 375+330=705
    # 上通长 7350；一排 2675；二排 2175；构造腰筋 6360
    # 箍筋加密 max(1.5*600,500)=900，n_enc_one=ceil(850/100)+1=10，非加密 max(0,ceil(4200/200)-1)=20，合计 40
    # 箍筋单长 2*(250+550)+2*(15.2+80)=1790.4；ρbot=2*π*22²/4/(300*600)=0.004224
    r = run_calculation("rebar.beam_takeoff", dict(BEAM_PASS))
    assert r.passed is True
    assert r.results["anchor_mode_top"] == "bent"
    assert r.results["anchor_mode_bottom"] == "bent"
    assert r.results["anchorage_top_mm"] == pytest.approx(675.0, rel=1e-3, abs=1e-3)
    assert r.results["anchorage_bottom_mm"] == pytest.approx(705.0, rel=1e-3, abs=1e-3)
    assert r.results["top_single_length_mm"] == pytest.approx(7350.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "支座负筋（第一排）")["single_length_mm"] == pytest.approx(2675.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "支座负筋（第二排）")["single_length_mm"] == pytest.approx(2175.0, rel=1e-3, abs=1e-3)
    assert r.results["stirrup_count"] == 40
    assert r.results["sparse_stirrup_count"] == 20
    assert _sched(r, "箍筋")["single_length_mm"] == pytest.approx(1790.4, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(167.996661, rel=1e-3, abs=0.01)
    assert r.results["rho_bot"] == pytest.approx(0.004223697, rel=1e-3, abs=1e-6)


def test_beam_torsion_waist():
    # 抗扭腰筋复用支座锚固：Φ12 laE=486.378 >375 → 弯锚 375+180=555，单长 6000+2*555=7110
    p = dict(BEAM_PASS)
    p["waist_type"] = "torsion"
    r = run_calculation("rebar.beam_takeoff", p)
    assert r.results["waist_single_length_mm"] == pytest.approx(7110.0, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(169.329381, rel=1e-3, abs=0.01)


def test_beam_seismic1_enc():
    # 一级加密 max(2*600,500)=1200，n_enc_one=ceil(1150/100)+1=13；非加密 3600→ceil(18)-1=17
    p = dict(BEAM_PASS)
    p["seismic_grade"] = 1
    r = run_calculation("rebar.beam_takeoff", p)
    assert r.results["enc_len_mm"] == pytest.approx(1200.0, rel=1e-3, abs=1e-3)
    assert r.results["stirrup_count"] == 43


def test_beam_straight_anchor():
    p = dict(BEAM_PASS)
    p["support_width_mm"] = 1200
    r = run_calculation("rebar.beam_takeoff", p)
    assert r.results["anchor_mode_top"] == "straight"
    assert r.results["anchorage_top_mm"] == pytest.approx(810.629371, rel=1e-3, abs=1e-3)


def test_beam_fail():
    p = dict(BEAM_PASS)
    p["max_steel_content_kg_m3"] = 100.0
    assert run_calculation("rebar.beam_takeoff", p).passed is False
    # 下部仅 1Φ12：ρbot=π*144/4/180000=0.000628 < ρmin → fail
    p2 = dict(BEAM_PASS)
    p2["bottom_diameter_mm"] = 12
    p2["bottom_count"] = 1
    assert run_calculation("rebar.beam_takeoff", p2).passed is False


def test_beam_invalid():
    _expect_invalid("rebar.beam_takeoff", dict(BEAM_PASS), "net_span_mm")
    p = dict(BEAM_PASS)
    p["top_diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.beam_takeoff", p)
    # 直段不足 0.4laE：bc=300 → avail 275 < 0.4*810.629=324.3 → 拒绝
    p2 = dict(BEAM_PASS)
    p2["support_width_mm"] = 300
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.beam_takeoff", p2)


SLAB_PASS = {"slab_length_mm": 6000, "slab_width_mm": 4500, "slab_thickness_mm": 140,
             "spacing_x_mm": 150, "spacing_y_mm": 200, "bottom_diameter_mm": 10, "bottom_grade": "HRB400",
             "negative_diameter_mm": 10, "negative_grade": "HRB400", "negative_extend_mm": 1200,
             "dist_diameter_mm": 8, "dist_grade": "HPB300", "cover_mm": 20, "concrete_grade": "C30"}


def test_slab_pass():
    # 手算：start_x=start_y=50；n_x=ceil((4500-100)/200)+1=23；n_y=ceil((6000-100)/150)+1=41
    # 负筋单长=1200+(140-40)=1300，根数 2*41=82；分布筋默认间距 200：2*(floor(1200/200)+1)=14
    r = run_calculation("rebar.slab_takeoff", dict(SLAB_PASS))
    assert r.passed is True
    assert r.results["bottom_x_count"] == 23
    assert r.results["bottom_y_count"] == 41
    assert r.results["negative_single_length_mm"] == pytest.approx(1300.0, rel=1e-3, abs=1e-3)
    assert r.results["dist_count"] == 14
    assert r.results["start_x_mm"] == pytest.approx(50.0, rel=1e-3, abs=1e-3)
    assert r.results["start_y_mm"] == pytest.approx(50.0, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(296.123967, rel=1e-3, abs=0.01)
    assert r.results["steel_content_kg_m2"] == pytest.approx(10.967554, rel=1e-3, abs=0.01)


def test_slab_dist_spacing():
    p = dict(SLAB_PASS)
    p["dist_spacing_mm"] = 150
    r = run_calculation("rebar.slab_takeoff", p)
    assert r.results["dist_count"] == 18
    assert r.results["total_weight_kg"] == pytest.approx(305.537906, rel=1e-3, abs=0.01)


def test_slab_fail():
    p = dict(SLAB_PASS)
    p["max_steel_kg_m2"] = 5.0
    assert run_calculation("rebar.slab_takeoff", p).passed is False
    # 两端延伸重叠（2*1200=2400 < 4500 不重叠；extend=2500 → 5000>4500）拒绝
    p2 = dict(SLAB_PASS)
    p2["negative_extend_mm"] = 2500
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.slab_takeoff", p2)


def test_slab_invalid():
    _expect_invalid("rebar.slab_takeoff", dict(SLAB_PASS), "slab_length_mm")
    p = dict(SLAB_PASS)
    p["bottom_diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.slab_takeoff", p)


WALL_PASS = {"wall_length_mm": 5000, "wall_height_mm": 3200, "wall_thickness_mm": 200,
             "vertical_diameter_mm": 12, "vertical_spacing_mm": 200, "vertical_grade": "HRB400",
             "horizontal_diameter_mm": 12, "horizontal_spacing_mm": 200, "horizontal_grade": "HRB400",
             "tie_diameter_mm": 6, "tie_spacing_mm": 600, "tie_grade": "HPB300",
             "layout": "rectangular", "vertical_lap": False, "cover_mm": 20, "concrete_grade": "C30", "seismic_grade": 2}


def test_shear_wall_pass():
    # 手算：n_v_one=ceil((5000-100)/200)+1=26；n_h_one=ceil((3200-100)/200)+1=17
    # 拉筋列=floor((5000-40)/600)+1=9，行=floor((3200-40)/600)+1=6，矩形 54；单长=(200-40)+2*(1.9*6+75)=332.8
    # 双排配筋率 ρ=2*(π12²/4)*(1000/200)/(1000*200)=0.005655 ≥ ρmin 0.0025(二级)
    r = run_calculation("rebar.shear_wall_takeoff", dict(WALL_PASS))
    assert r.passed is True
    assert r.results["vertical_count"] == 52
    assert r.results["horizontal_count"] == 34
    assert r.results["tie_count_rectangular"] == 54
    assert r.results["tie_count"] == 54
    assert r.results["tie_single_length_mm"] == pytest.approx(332.8, rel=1e-3, abs=1e-3)
    assert r.results["vertical_single_length_mm"] == pytest.approx(3160.0, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(299.820064, rel=1e-3, abs=0.01)
    assert r.results["steel_content_kg_m3"] == pytest.approx(93.69377, rel=1e-3, abs=0.01)
    assert r.results["rho_v"] == pytest.approx(0.005654867, rel=1e-3, abs=1e-6)
    assert r.results["rho_h"] == pytest.approx(0.005654867, rel=1e-3, abs=1e-6)
    assert r.results["rho_min_v"] == pytest.approx(0.0025, rel=1e-3, abs=1e-9)


def test_shear_wall_plum_and_lap():
    p = dict(WALL_PASS)
    p["layout"] = "plum_blossom"
    p["vertical_lap"] = True
    r = run_calculation("rebar.shear_wall_takeoff", p)
    assert r.results["tie_count"] == 108
    assert r.results["tie_count_rectangular"] == 54
    assert r.results["vertical_lap_mm"] == pytest.approx(583.653147, rel=1e-3, abs=0.01)
    assert r.results["vertical_single_length_mm"] == pytest.approx(3743.653147, rel=1e-3, abs=0.01)
    assert r.results["total_weight_kg"] == pytest.approx(330.777162, rel=1e-3, abs=0.01)


def test_shear_wall_fail():
    p = dict(WALL_PASS)
    p["vertical_spacing_mm"] = 500
    p["horizontal_spacing_mm"] = 500
    assert run_calculation("rebar.shear_wall_takeoff", p).passed is False
    p2 = dict(WALL_PASS)
    p2["max_steel_content_kg_m3"] = 50.0
    assert run_calculation("rebar.shear_wall_takeoff", p2).passed is False


def test_shear_wall_invalid():
    _expect_invalid("rebar.shear_wall_takeoff", dict(WALL_PASS), "wall_length_mm")
    p = dict(WALL_PASS)
    p["vertical_diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.shear_wall_takeoff", p)


FOUND_PASS = {"foundation_length_mm": 3000, "foundation_width_mm": 2600, "thickness_mm": 600,
              "foundation_type": "independent", "bottom_x_diameter_mm": 16, "bottom_x_spacing_mm": 150, "bottom_x_grade": "HRB400",
              "bottom_y_diameter_mm": 16, "bottom_y_spacing_mm": 150, "bottom_y_grade": "HRB400",
              "include_top": False, "apply_09_rule": True, "cover_mm": 40, "concrete_grade": "C30"}


def test_foundation_pass():
    # 手算：n_x=ceil((2600-100)/150)+1=18；n_y=ceil((3000-100)/150)+1=21
    # 两向≥2500：两侧最外侧 2 根满长（2920/2520），其余 0.9*全边（2700/2340）
    r = run_calculation("rebar.foundation_takeoff", dict(FOUND_PASS))
    assert r.passed is True
    assert r.results["bottom_x_count"] == 18
    assert r.results["bottom_y_count"] == 21
    assert r.results["apply_09_x"] is True
    assert r.results["apply_09_y"] is True
    assert _sched(r, "底板筋（X向）（满长最外侧）")["count"] == 2
    assert _sched(r, "底板筋（X向）（满长最外侧）")["single_length_mm"] == pytest.approx(2920.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "底板筋（X向）（0.9边长缩减）")["single_length_mm"] == pytest.approx(2700.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "底板筋（X向）（0.9边长缩减）")["count"] == 16
    assert _sched(r, "底板筋（Y向）（0.9边长缩减）")["single_length_mm"] == pytest.approx(2340.0, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(155.645901, rel=1e-3, abs=0.01)
    assert r.results["steel_content_kg_m3"] == pytest.approx(33.257671, rel=1e-3, abs=0.01)
    assert r.results["rho_y"] == pytest.approx(0.002234021, rel=1e-3, abs=1e-6)


def test_foundation_include_top_no_reduce():
    # 顶板全满长（w(16)=1.57952）：X 18×2.92 + Y 21×2.52 = 109.123968kg
    p = dict(FOUND_PASS)
    p["include_top"] = True
    r = run_calculation("rebar.foundation_takeoff", p)
    assert _sched(r, "顶板筋（X向）")["single_length_mm"] == pytest.approx(2920.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "顶板筋（X向）")["count"] == 18
    assert r.results["total_weight_kg"] == pytest.approx(322.253670, rel=1e-3, abs=0.01)


def test_foundation_small_side_no_09():
    p = dict(FOUND_PASS)
    p["foundation_width_mm"] = 2000
    r = run_calculation("rebar.foundation_takeoff", p)
    assert r.results["apply_09_x"] is True
    assert r.results["apply_09_y"] is False


def test_foundation_fail():
    p = dict(FOUND_PASS)
    p["max_steel_content_kg_m3"] = 10.0
    assert run_calculation("rebar.foundation_takeoff", p).passed is False


def test_foundation_invalid():
    _expect_invalid("rebar.foundation_takeoff", dict(FOUND_PASS), "foundation_length_mm")
    p = dict(FOUND_PASS)
    p["bottom_x_diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.foundation_takeoff", p)


STAIR_PASS = {"horizontal_net_span_mm": 3600, "flight_rise_mm": 1800, "flight_width_mm": 1200, "slab_thickness_mm": 140,
              "bottom_diameter_mm": 12, "bottom_spacing_mm": 150, "bottom_grade": "HRB400",
              "top_diameter_mm": 10, "top_spacing_mm": 150, "top_grade": "HRB400", "top_mode": "negative",
              "dist_diameter_mm": 8, "dist_spacing_mm": 200, "dist_grade": "HPB300",
              "cover_mm": 20, "concrete_grade": "C30", "seismic_grade": 2}


def test_stair_pass():
    # 手算：slope=√(3600²+1800²)=4024.922359，cosα=0.894427
    # laE12=486.377622；下部单长=slope+2*laE=4997.678（不再扣保护层）；n_bot=9
    # 负筋单长=(3600/5)/0.894427+(140-40)=904.984；n_dist=ceil((4024.922-100)/200)+1=21
    r = run_calculation("rebar.stair_takeoff", dict(STAIR_PASS))
    assert r.passed is True
    assert r.results["slope_length_mm"] == pytest.approx(4024.922359, rel=1e-3, abs=1e-3)
    assert r.results["cos_alpha"] == pytest.approx(0.894427, rel=1e-3, abs=1e-3)
    assert r.results["bottom_single_length_mm"] == pytest.approx(4997.677604, rel=1e-3, abs=0.01)
    assert r.results["top_single_length_mm"] == pytest.approx(904.984472, rel=1e-3, abs=0.01)
    assert r.results["bottom_count"] == 9
    assert r.results["dist_count"] == 21
    assert r.results["total_weight_kg"] == pytest.approx(59.633064, rel=1e-3, abs=0.01)
    assert r.results["steel_content_kg_m3"] == pytest.approx(88.190201, rel=1e-3, abs=0.01)


def test_stair_through_mode():
    p = dict(STAIR_PASS)
    p["top_mode"] = "through"
    r = run_calculation("rebar.stair_takeoff", p)
    assert r.results["top_mode"] == "through"
    expect = 4024.922359 + 2 * 405.314685
    assert r.results["top_single_length_mm"] == pytest.approx(expect, rel=1e-3, abs=0.01)


def test_stair_fail():
    p = dict(STAIR_PASS)
    p["max_steel_content_kg_m3"] = 30.0
    assert run_calculation("rebar.stair_takeoff", p).passed is False


def test_stair_invalid():
    _expect_invalid("rebar.stair_takeoff", dict(STAIR_PASS), "horizontal_net_span_mm")
    p = dict(STAIR_PASS)
    p["bottom_diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.stair_takeoff", p)


CUT_PASS = {"demands": [{"length_mm": 6000, "count": 3, "label": "梁纵筋"},
                        {"length_mm": 4500, "count": 2, "label": "板底筋"},
                        {"length_mm": 3000, "count": 4, "label": "箍筋长边"},
                        {"length_mm": 2400, "count": 5, "label": "箍筋短边"}],
            "diameter_mm": 20, "grade": "HRB400", "stock_length_mm": 12000, "kerf_mm": 0, "max_waste_percent": 20}


def test_cutting_pass():
    # 手算：净长 51000，FFD/BFD 均 5 根（余 0/1500/1500/1200/4800），损耗 15.0%
    r = run_calculation("rebar.cutting_stock", dict(CUT_PASS))
    assert r.passed is True
    assert r.results["stock_bar_count"] == 5
    assert r.results["bfd_stock_count"] == 5
    assert r.results["chosen_strategy"] == "bfd"
    assert r.results["waste_percent"] == pytest.approx(15.0, rel=1e-3, abs=1e-3)
    assert r.results["net_weight_kg"] == pytest.approx(125.868, rel=1e-3, abs=1e-3)
    assert r.results["gross_weight_kg"] == pytest.approx(148.08, rel=1e-3, abs=1e-3)
    rems = sorted(b["remainder_mm"] for b in r.results["bars"])
    assert rems == pytest.approx([0.0, 1200.0, 1500.0, 1500.0, 4800.0], rel=1e-3, abs=1e-3)
    assert _sched(r, "梁纵筋")["count"] == 3


def test_cutting_kerf_crosscut():
    # 横切口径：单件 6000 + kerf10：used=6010（计尾料切口），余料=12000-6000-10=5990
    r = run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 6000, "count": 1, "label": "试件"}],
                                                "diameter_mm": 20, "kerf_mm": 10, "max_waste_percent": 60})
    assert r.results["stock_bar_count"] == 1
    assert r.results["bars"][0]["used_length_mm"] == pytest.approx(6010.0, rel=1e-3, abs=1e-3)
    assert r.results["bars"][0]["remainder_mm"] == pytest.approx(5990.0, rel=1e-3, abs=1e-3)
    # 整根直用：length==stock 允许占用（余料按 max(0, stock-S-k*kerf)=0）
    r2 = run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 12000, "count": 1, "label": "整根"}],
                                                 "diameter_mm": 12, "kerf_mm": 10, "max_waste_percent": 60})
    assert r2.results["stock_bar_count"] == 1
    assert r2.results["bars"][0]["remainder_mm"] == pytest.approx(0.0, rel=1e-3, abs=1e-3)


def test_cutting_fail_high_waste():
    # 净长 26000，7000 与 6000 不同桶、双 6000 同桶 → 3 根，损耗 27.78% > 默认 5% → fail
    r = run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 7000, "count": 2}, {"length_mm": 6000, "count": 2}],
                                               "diameter_mm": 12, "grade": "HRB400"})
    assert r.results["stock_bar_count"] == 3
    assert r.results["waste_percent"] == pytest.approx(27.777778, rel=1e-3, abs=0.01)
    assert r.passed is False


def test_cutting_max_waste_zero():
    # 零损耗：2×6000 恰满 1 根 → waste 0 通过；加 1 件 3000 → 2 根 waste 25% → fail（构造项不畸形）
    ok = run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 6000, "count": 2}], "diameter_mm": 12, "max_waste_percent": 0})
    assert ok.results["waste_percent"] == pytest.approx(0.0, rel=1e-3, abs=1e-9)
    assert ok.passed is True
    bad = run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 6000, "count": 2}, {"length_mm": 3000, "count": 1}], "diameter_mm": 12, "max_waste_percent": 0})
    assert bad.passed is False
    chk = [c for c in bad.to_dict()["checks"] if "损耗率" in c["name"]][0]
    assert chk["limit"] == 0.0
    assert chk["utilization"] == 999.0


def test_cutting_big_count_rejected():
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 100, "count": 20000}], "diameter_mm": 12})


def test_cutting_overlong_rejected():
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 13000, "count": 1}], "diameter_mm": 12})


def test_cutting_invalid():
    for v in INVALID + [-1.0]:
        p = dict(CUT_PASS)
        p["diameter_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("rebar.cutting_stock", p)
    p = dict(CUT_PASS)
    p["diameter_mm"] = 15
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.cutting_stock", p)
    for bad in ([], "x", [{"length_mm": -5, "count": 1}], [{"length_mm": 100, "count": 1.5}], [{"length_mm": 100}]):
        p = dict(CUT_PASS)
        p["demands"] = bad
        with pytest.raises(EngineeringCalcError):
            run_calculation("rebar.cutting_stock", p)
