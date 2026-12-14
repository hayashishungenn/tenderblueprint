"""C15 金标准：22G101 平法钢筋算量与定尺下料，独立手算 approx + fail + 非法输入拒绝。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import run_calculation

INVALID = [float("nan"), float("inf"), True]


def _expect_invalid(calc_id, base, mutate_key):
    for v in INVALID + [-1.0]:
        p = dict(base)
        p[mutate_key] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation(calc_id, p)


def test_registry_93_and_ids():
    from tenderblueprint.engineering.calc.registry import list_calculators

    rows = list_calculators()
    assert len(rows) == 93
    ids = {r["calc_id"] for r in rows}
    for cid in [
        "rebar.column_takeoff", "rebar.beam_takeoff", "rebar.slab_takeoff",
        "rebar.shear_wall_takeoff", "rebar.foundation_takeoff",
        "rebar.stair_takeoff", "rebar.cutting_stock",
    ]:
        assert cid in ids
    # 分类绑定：7 个新计算器挂在 GB50300-02（foundation 亦挂 GB50300-01）
    from tenderblueprint.standards.taxonomy import get_node

    both = set(get_node("GB50300-02").calc_ids)
    for cid in [
        "rebar.column_takeoff", "rebar.beam_takeoff", "rebar.slab_takeoff",
        "rebar.shear_wall_takeoff", "rebar.foundation_takeoff",
        "rebar.stair_takeoff", "rebar.cutting_stock",
    ]:
        assert cid in both
    assert "rebar.foundation_takeoff" in set(get_node("GB50300-01").calc_ids)
    assert len(list_calculators(discipline="structural")) == 24


def _sched(r, name):
    for item in r.results["rebar_schedule"]:
        if item["item_name"] == name:
            return item
    raise AssertionError(f"missing schedule item {name}")


COLUMN_PASS = {"column_width_mm": 600, "column_depth_mm": 600, "clear_height_mm": 3600,
               "longitudinal_diameter_mm": 20, "longitudinal_count": 8, "longitudinal_grade": "HRB400",
               "stirrup_diameter_mm": 8, "stirrup_grade": "HPB300",
               "stirrup_spacing_dense_mm": 100, "stirrup_spacing_sparse_mm": 200,
               "inner_tie_count": 0, "column_position": "middle", "connection_type": "lap",
               "stirrup_hook": "135", "cover_mm": 25, "concrete_grade": "C30", "seismic_grade": 2, "lap_percent": 25}


def test_column_pass():
    # 手算：laE=1.15*0.14*(360/1.43)*20=810.629371；llE=1.2*laE=972.755245
    # Lenc=max(3600/6,600,500)=600；n_enc=2*(ceil(600/100)+1)=14；n_sparse=ceil(2400/200)+1=13
    # 纵筋单长=3600+972.755=4572.755；外箍单长=2*(550+550)+2*(1.9*8+80)=2390.4
    r = run_calculation("rebar.column_takeoff", dict(COLUMN_PASS))
    assert r.passed is True
    assert r.results["laE_mm"] == pytest.approx(810.629371, rel=1e-3, abs=1e-3)
    assert r.results["llE_mm"] == pytest.approx(972.755245, rel=1e-3, abs=1e-3)
    assert r.results["enc_len_mm"] == pytest.approx(600.0, rel=1e-3, abs=1e-3)
    assert r.results["stirrup_levels"] == 27
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(4572.755245, rel=1e-3, abs=1e-3)
    assert _sched(r, "箍筋（外箍）")["single_length_mm"] == pytest.approx(2390.4, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(115.770351, rel=1e-3, abs=1e-3)
    assert r.results["steel_content_kg_m3"] == pytest.approx(89.328974, rel=1e-3, abs=1e-3)


def test_column_bottom_straight_anchor_pass():
    p = dict(COLUMN_PASS)
    p["column_position"] = "bottom"
    p["foundation_depth_mm"] = 1000
    r = run_calculation("rebar.column_takeoff", p)
    assert r.results["bottom_anchor_mode"] == "straight"
    # 底层一端加密：Lenc=600，n_enc=ceil(600/100)+1=7，非加密 3000→16，合计 23
    assert r.results["stirrup_levels"] == 23
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(3600 + 810.629371 + 972.755245, rel=1e-3, abs=1e-3)


def test_column_top_bent_anchor_pass():
    p = dict(COLUMN_PASS)
    p["column_position"] = "top"
    r = run_calculation("rebar.column_takeoff", p)
    assert r.results["bottom_anchor_mode"] == "none"
    assert r.results["longitudinal_single_length_mm"] == pytest.approx(3600 + 12 * 20 + 972.755245, rel=1e-3, abs=1e-3)


def test_column_fail():
    p = dict(COLUMN_PASS)
    p["max_steel_content_kg_m3"] = 50.0
    assert run_calculation("rebar.column_takeoff", p).passed is False


def test_column_invalid():
    _expect_invalid("rebar.column_takeoff", dict(COLUMN_PASS), "clear_height_mm")


BEAM_PASS = {"beam_width_mm": 300, "beam_height_mm": 600, "net_span_mm": 6000, "support_width_mm": 400,
             "top_diameter_mm": 20, "top_count": 2, "top_grade": "HRB400", "first_row_count": 2, "second_row_count": 2,
             "bottom_diameter_mm": 22, "bottom_count": 2, "bottom_grade": "HRB400",
             "waist_diameter_mm": 12, "waist_count_per_side": 1, "waist_type": "construction", "waist_grade": "HRB400",
             "stirrup_diameter_mm": 8, "stirrup_grade": "HPB300",
             "stirrup_spacing_dense_mm": 100, "stirrup_spacing_sparse_mm": 200,
             "stirrup_hook": "135", "cover_mm": 25, "concrete_grade": "C30", "seismic_grade": 2}


def test_beam_pass():
    # 手算：可用直锚 400-25=375 < laE20=810.629 → 弯锚 375+15*20=675；下部 375+330=705
    # 上通长 6000+2*675=7350；一排 6000/3+675=2675；二排 1500+675=2175；腰筋 6000+2*180=6360
    # 箍筋加密 max(1.5*600,500)=900，n_enc_one=ceil((900-50)/100)+1=10，非加密 floor(4200/200)=21，合计 41
    # 箍筋单长 2*(250+550)+2*(15.2+80)=1790.4
    r = run_calculation("rebar.beam_takeoff", dict(BEAM_PASS))
    assert r.passed is True
    assert r.results["anchor_mode_top"] == "bent"
    assert r.results["anchor_mode_bottom"] == "bent"
    assert r.results["anchorage_top_mm"] == pytest.approx(675.0, rel=1e-3, abs=1e-3)
    assert r.results["anchorage_bottom_mm"] == pytest.approx(705.0, rel=1e-3, abs=1e-3)
    assert r.results["top_single_length_mm"] == pytest.approx(7350.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "支座负筋（第一排）")["single_length_mm"] == pytest.approx(2675.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "支座负筋（第二排）")["single_length_mm"] == pytest.approx(2175.0, rel=1e-3, abs=1e-3)
    assert r.results["stirrup_count"] == 41
    assert _sched(r, "箍筋")["single_length_mm"] == pytest.approx(1790.4, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(168.703654, rel=1e-3, abs=1e-3)
    assert r.results["steel_content_kg_m3"] == pytest.approx(156.207087, rel=1e-3, abs=1e-3)


def test_beam_straight_anchor_pass():
    p = dict(BEAM_PASS)
    p["support_width_mm"] = 1200
    r = run_calculation("rebar.beam_takeoff", p)
    assert r.results["anchor_mode_top"] == "straight"
    assert r.results["anchorage_top_mm"] == pytest.approx(810.629371, rel=1e-3, abs=1e-3)
    assert r.results["top_single_length_mm"] == pytest.approx(6000 + 2 * 810.629371, rel=1e-3, abs=1e-3)


def test_beam_fail():
    p = dict(BEAM_PASS)
    p["max_steel_content_kg_m3"] = 100.0
    assert run_calculation("rebar.beam_takeoff", p).passed is False


def test_beam_invalid():
    _expect_invalid("rebar.beam_takeoff", dict(BEAM_PASS), "net_span_mm")


SLAB_PASS = {"slab_length_mm": 6000, "slab_width_mm": 4500, "slab_thickness_mm": 140,
             "spacing_x_mm": 150, "spacing_y_mm": 200, "bottom_diameter_mm": 10, "bottom_grade": "HRB400",
             "negative_diameter_mm": 10, "negative_grade": "HRB400", "negative_extend_mm": 1200,
             "dist_diameter_mm": 8, "dist_grade": "HPB300", "cover_mm": 20, "concrete_grade": "C30"}


def test_slab_pass():
    # 手算：start_x=min(150/2,50)=50，start_y=min(200/2,50)=50
    # n_x=ceil((4500-100)/200)+1=23；n_y=ceil((6000-100)/150)+1=41
    # 负筋单长=1200+(140-20)=1320，根数 2*41=82；分布筋=floor(1200/150)+1 每端×2=18
    r = run_calculation("rebar.slab_takeoff", dict(SLAB_PASS))
    assert r.passed is True
    assert r.results["bottom_x_count"] == 23
    assert r.results["bottom_y_count"] == 41
    assert r.results["negative_single_length_mm"] == pytest.approx(1320.0, rel=1e-3, abs=1e-3)
    assert r.results["dist_count"] == 18
    assert r.results["total_weight_kg"] == pytest.approx(306.549786, rel=1e-3, abs=1e-3)
    assert r.results["steel_content_kg_m2"] == pytest.approx(11.353696, rel=1e-3, abs=1e-3)
    assert r.results["rho_x"] == pytest.approx(0.002805, rel=1e-3, abs=1e-3)


def test_slab_fail():
    p = dict(SLAB_PASS)
    p["max_steel_kg_m2"] = 5.0
    assert run_calculation("rebar.slab_takeoff", p).passed is False


def test_slab_invalid():
    _expect_invalid("rebar.slab_takeoff", dict(SLAB_PASS), "slab_length_mm")


WALL_PASS = {"wall_length_mm": 5000, "wall_height_mm": 3200, "wall_thickness_mm": 200,
             "vertical_diameter_mm": 12, "vertical_spacing_mm": 200, "vertical_grade": "HRB400",
             "horizontal_diameter_mm": 12, "horizontal_spacing_mm": 200, "horizontal_grade": "HRB400",
             "tie_diameter_mm": 6, "tie_spacing_mm": 600, "tie_grade": "HPB300",
             "layout": "rectangular", "vertical_lap": False, "cover_mm": 20, "concrete_grade": "C30", "seismic_grade": 2}


def test_shear_wall_pass():
    # 手算：n_v_one=ceil((5000-100)/200)+1=26；n_h_one=ceil((3200-100)/200)+1=17
    # 拉筋列=floor((5000-40)/600)+1=9，行=floor((3200-40)/600)+1=6，矩形 54；单长=(200-40)+2*(1.9*6+75)=332.8
    r = run_calculation("rebar.shear_wall_takeoff", dict(WALL_PASS))
    assert r.passed is True
    assert r.results["vertical_count"] == 52
    assert r.results["horizontal_count"] == 34
    assert r.results["tie_count_rectangular"] == 54
    assert r.results["tie_count"] == 54
    assert r.results["tie_single_length_mm"] == pytest.approx(332.8, rel=1e-3, abs=1e-3)
    assert r.results["vertical_single_length_mm"] == pytest.approx(3160.0, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(299.820064, rel=1e-3, abs=1e-3)
    assert r.results["steel_content_kg_m3"] == pytest.approx(93.69377, rel=1e-3, abs=1e-3)


def test_shear_wall_plum_and_lap():
    p = dict(WALL_PASS)
    p["layout"] = "plum_blossom"
    p["vertical_lap"] = True
    r = run_calculation("rebar.shear_wall_takeoff", p)
    assert r.results["tie_count"] == 108
    assert r.results["tie_count_rectangular"] == 54
    # llE(Φ12 C30 二级 25%) = 1.2*486.377622 = 583.653147；竖筋单长 = 3160+583.653
    assert r.results["vertical_lap_mm"] == pytest.approx(583.653147, rel=1e-3, abs=1e-3)
    assert r.results["vertical_single_length_mm"] == pytest.approx(3743.653147, rel=1e-3, abs=1e-3)


def test_shear_wall_fail():
    p = dict(WALL_PASS)
    p["max_steel_content_kg_m3"] = 50.0
    assert run_calculation("rebar.shear_wall_takeoff", p).passed is False


def test_shear_wall_invalid():
    _expect_invalid("rebar.shear_wall_takeoff", dict(WALL_PASS), "wall_length_mm")


FOUND_PASS = {"foundation_length_mm": 3000, "foundation_width_mm": 2600, "thickness_mm": 600,
              "foundation_type": "independent", "bottom_x_diameter_mm": 16, "bottom_x_spacing_mm": 150, "bottom_x_grade": "HRB400",
              "bottom_y_diameter_mm": 16, "bottom_y_spacing_mm": 150, "bottom_y_grade": "HRB400",
              "include_top": False, "apply_09_rule": True, "cover_mm": 40, "concrete_grade": "C30"}


def test_foundation_pass():
    # 手算：n_x=ceil((2600-100)/150)+1=18；n_y=ceil((3000-100)/150)+1=21
    # 两向边长均≥2500 → 第一根满长、其余 0.9L（2920 / 2520）
    r = run_calculation("rebar.foundation_takeoff", dict(FOUND_PASS))
    assert r.passed is True
    assert r.results["bottom_x_count"] == 18
    assert r.results["bottom_y_count"] == 21
    assert r.results["apply_09_x"] is True
    assert r.results["apply_09_y"] is True
    assert _sched(r, "底板筋（X向）（满长第一根）")["single_length_mm"] == pytest.approx(2920.0, rel=1e-3, abs=1e-3)
    assert _sched(r, "底板筋（X向）（0.9L缩减）")["single_length_mm"] == pytest.approx(2628.0, rel=1e-3, abs=1e-3)
    assert r.results["total_weight_kg"] == pytest.approx(150.806252, rel=1e-3, abs=1e-3)
    assert r.results["steel_content_kg_m3"] == pytest.approx(32.223558, rel=1e-3, abs=1e-3)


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


STAIR_PASS = {"horizontal_net_span_mm": 3600, "flight_rise_mm": 1800, "flight_width_mm": 1200, "slab_thickness_mm": 140,
              "bottom_diameter_mm": 12, "bottom_spacing_mm": 150, "bottom_grade": "HRB400",
              "top_diameter_mm": 10, "top_spacing_mm": 150, "top_grade": "HRB400", "top_mode": "negative",
              "dist_diameter_mm": 8, "dist_spacing_mm": 200, "dist_grade": "HPB300",
              "cover_mm": 20, "concrete_grade": "C30", "seismic_grade": 2}


def test_stair_pass():
    # 手算：slope=√(3600²+1800²)=4024.922359，cosα=0.894427
    # laE12=486.377622；下部单长=4024.922-2*20/0.894427+2*486.378=4952.956
    # n_bot=ceil((1200-100)/150)+1=9；负筋单长=(3600/5)/0.894427+(140-20)=924.984
    # n_dist=ceil((4024.922-100)/200)+1=21
    r = run_calculation("rebar.stair_takeoff", dict(STAIR_PASS))
    assert r.passed is True
    assert r.results["slope_length_mm"] == pytest.approx(4024.922359, rel=1e-3, abs=1e-3)
    assert r.results["cos_alpha"] == pytest.approx(0.894427, rel=1e-3, abs=1e-3)
    assert r.results["bottom_single_length_mm"] == pytest.approx(4952.956245, rel=1e-3, abs=1e-3)
    assert r.results["top_single_length_mm"] == pytest.approx(924.984472, rel=1e-3, abs=1e-3)
    assert r.results["bottom_count"] == 9
    assert r.results["dist_count"] == 21
    assert r.results["total_weight_kg"] == pytest.approx(59.497577, rel=1e-3, abs=1e-3)
    assert r.results["steel_content_kg_m3"] == pytest.approx(87.989833, rel=1e-3, abs=1e-3)


def test_stair_through_mode():
    p = dict(STAIR_PASS)
    p["top_mode"] = "through"
    r = run_calculation("rebar.stair_takeoff", p)
    assert r.results["top_mode"] == "through"
    # laE10=1.15*0.14*(360/1.43)*10=405.314685
    expect = 4024.922359 - 40 / 0.894427 + 2 * 405.314685
    assert r.results["top_single_length_mm"] == pytest.approx(expect, rel=1e-3, abs=0.01)


def test_stair_fail():
    p = dict(STAIR_PASS)
    p["max_steel_content_kg_m3"] = 30.0
    assert run_calculation("rebar.stair_takeoff", p).passed is False


def test_stair_invalid():
    _expect_invalid("rebar.stair_takeoff", dict(STAIR_PASS), "horizontal_net_span_mm")


CUT_PASS = {"demands": [{"length_mm": 6000, "count": 3, "label": "梁纵筋"},
                        {"length_mm": 4500, "count": 2, "label": "板底筋"},
                        {"length_mm": 3000, "count": 4, "label": "箍筋长边"},
                        {"length_mm": 2400, "count": 5, "label": "箍筋短边"}],
            "diameter_mm": 20, "grade": "HRB400", "stock_length_mm": 12000, "kerf_mm": 0, "max_waste_percent": 20}


def test_cutting_pass():
    # 手算：净长 51000，FFD/BFD 均 5 根（余 0/1500/1500/1200/4800），损耗 15.0%
    # 净重 51*2.468=125.868，毛重 60*2.468=148.08
    r = run_calculation("rebar.cutting_stock", dict(CUT_PASS))
    assert r.passed is True
    assert r.results["stock_bar_count"] == 5
    assert r.results["ffd_stock_count"] == 5
    assert r.results["bfd_stock_count"] == 5
    assert r.results["chosen_strategy"] == "bfd"
    assert r.results["waste_percent"] == pytest.approx(15.0, rel=1e-3, abs=1e-3)
    assert r.results["net_weight_kg"] == pytest.approx(125.868, rel=1e-3, abs=1e-3)
    assert r.results["gross_weight_kg"] == pytest.approx(148.08, rel=1e-3, abs=1e-3)
    assert r.results["total_net_length_mm"] == pytest.approx(51000.0, rel=1e-3, abs=1e-3)
    rems = sorted(b["remainder_mm"] for b in r.results["bars"])
    assert rems == pytest.approx([0.0, 1200.0, 1500.0, 1500.0, 4800.0], rel=1e-3, abs=1e-3)
    assert _sched(r, "梁纵筋")["count"] == 3


def test_cutting_kerf_and_zero_waste():
    p = dict(CUT_PASS)
    p["demands"] = [{"length_mm": 6000, "count": 1, "label": "试件"}]
    p["kerf_mm"] = 10
    p["max_waste_percent"] = 60
    r = run_calculation("rebar.cutting_stock", p)
    assert r.results["stock_bar_count"] == 1
    assert r.results["bars"][0]["used_length_mm"] == pytest.approx(6010.0, rel=1e-3, abs=1e-3)
    assert r.results["bars"][0]["remainder_mm"] == pytest.approx(5990.0, rel=1e-3, abs=1e-3)


def test_cutting_fail_high_waste():
    # 净长 7000*2+6000*2=26000；7000 与 6000 不能同桶、两个 6000 同桶 → 3 根料，损耗 27.78% > 默认上限 5% → fail（不抛错）
    r = run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 7000, "count": 2}, {"length_mm": 6000, "count": 2}],
                                               "diameter_mm": 12, "grade": "HRB400"})
    assert r.results["stock_bar_count"] == 3
    assert r.results["waste_percent"] == pytest.approx(27.777778, rel=1e-3, abs=0.01)
    assert r.passed is False


def test_cutting_overlong_rejected():
    with pytest.raises(EngineeringCalcError):
        run_calculation("rebar.cutting_stock", {"demands": [{"length_mm": 13000, "count": 1}], "diameter_mm": 12})


def test_cutting_invalid():
    for v in INVALID + [-1.0]:
        p = dict(CUT_PASS)
        p["diameter_mm"] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation("rebar.cutting_stock", p)
    for bad in ([], "x", [{"length_mm": -5, "count": 1}], [{"length_mm": 100, "count": 1.5}], [{"length_mm": 100}]):
        p = dict(CUT_PASS)
        p["demands"] = bad
        with pytest.raises(EngineeringCalcError):
            run_calculation("rebar.cutting_stock", p)
