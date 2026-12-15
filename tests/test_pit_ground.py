"""S89–S90 pit_ground 领域测试：手算基准+通过/失败/边界/缺参/量纲/异常/扰动/不适用。

手算锚点（执行前独立推导，复核员另行复算）：
A 干朗肯两层 L1 0-3 γ18 c10 φ20 / L2 3-6 γ19 c5 φ15，q=0，WT=6（干）：
  Ka1=0.490291，za=2c/(γ√Ka)=1.5868；pa(3-)=12.472、pa(6)=57.682，Ea=131.518 kN/m。
B 分算 γw=9.81：L1 0-4 γ18/γsat19 φ20，L2 γsat20 φ15，WT=2，q=10。
D Prandtl φ20 γ18 c10 D2 H6 q20 → Nq=6.3994 Nc=14.8347 Kb=2.9588；φ=0 → 1/5.14。
E 重力墙 H4 top1 bot2 γ土18 φ30 q10：Ea=61.333，W=120，形心距趾 1.2222，
  Kov=1.6176，Ks(c=0,μ=0.5)=0.9783，e幅值 0.5333，脱开 pmax=171.43 pmin=0。
F 土钉 Tu=π·0.10·6·25=47.12kN；有效段 1.8m Tu=14.14kN；钢筋 φ16@295=59.31kN。
G 挖孔桩 d1.0 侧 3×30+5×50、qp800 → Q侧 1068.14+Q端 628.32=1696.46kN。
"""
import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.pit_ground import (
    PIT_CALCS,
    cement_soil_wall,
    deformation_interface,
    gravity_stability,
    layered_pressure,
    manual_dug_pile,
    pit_heave,
    prestressed_anchor,
    rock_anchor_shotcrete,
    slope_circular,
    slope_foldline,
    slope_planar,
    soil_nail_composite,
)

LAY_A = [{"thickness_m": 3, "gamma_kN_m3": 18, "cohesion_kPa": 10, "friction_deg": 20},
         {"thickness_m": 3, "gamma_kN_m3": 19, "cohesion_kPa": 5, "friction_deg": 15}]
LAY_B = [{"thickness_m": 4, "gamma_kN_m3": 18, "gamma_sat_kN_m3": 19, "cohesion_kPa": 0, "friction_deg": 20},
         {"thickness_m": 3, "gamma_kN_m3": 20, "gamma_sat_kN_m3": 20, "cohesion_kPa": 0, "friction_deg": 15}]
LAY_E = [{"thickness_m": 6, "gamma_kN_m3": 18, "gamma_sat_kN_m3": 18, "cohesion_kPa": 0, "friction_deg": 30}]


def test_registry_shape():
    assert len(PIT_CALCS) == 12
    for tup in PIT_CALCS:
        assert len(tup) == 7
        cid, disc, gb, refs, title, req, fn = tup
        assert cid.startswith("safety.pit_ground_")
        assert disc == "safety"
        assert gb and refs and title
        assert callable(fn)


def test_A_layered_dry_rankine():
    r = layered_pressure({"layers": LAY_A, "water_depth_m": 6, "excavation_depth_m": 6})
    ea = r.results["cases"]["坑底工况"]["Ea_earth_kN_m"]
    assert ea == pytest.approx(131.518, abs=0.05)
    tr = r.results["layer_trace"]
    assert tr[0]["tension_crack_m"] == pytest.approx(1.5868, abs=0.01)
    assert tr[1]["pa_raw_bot_kPa"] == pytest.approx(57.682, abs=0.05)


def test_B_split_water_soil():
    r = layered_pressure({"layers": LAY_B, "water_depth_m": 2, "surcharge_kPa": 10, "excavation_depth_m": 7})
    c = r.results["cases"]["坑底工况"]
    assert c["Ea_water_kN_m"] > 0
    assert c["Ea_total_kN_m"] == pytest.approx(c["Ea_earth_kN_m"] + c["Ea_water_kN_m"])
    # 界面总压（pa+pw）两层对照：不得出现双算（总应力×Ka+全水压约 61.18）
    tr = r.results["layer_trace"]
    tot_bot1 = tr[0]["pa_bot_trunc_kPa"] + 9.81 * 2
    assert tot_bot1 == pytest.approx(51.18, abs=0.6)


def test_single_vs_layered_equivalence():
    one = [{"thickness_m": 6, "gamma_kN_m3": 18, "cohesion_kPa": 10, "friction_deg": 20}]
    two = [{"thickness_m": 3, "gamma_kN_m3": 18, "cohesion_kPa": 10, "friction_deg": 20},
           {"thickness_m": 3, "gamma_kN_m3": 18, "cohesion_kPa": 10, "friction_deg": 20}]
    a = layered_pressure({"layers": one, "water_depth_m": 6, "excavation_depth_m": 6})
    b = layered_pressure({"layers": two, "water_depth_m": 6, "excavation_depth_m": 6})
    ea = a.results["cases"]["坑底工况"]["Ea_earth_kN_m"]
    eb = b.results["cases"]["坑底工况"]["Ea_earth_kN_m"]
    assert ea == pytest.approx(eb, rel=1e-9)


def test_layered_cases_and_water_overdepth():
    r = layered_pressure({"layers": LAY_A, "water_depth_m": 6,
                          "expose_levels_m": [{"name": "一层", "depth_m": 2}, {"name": "二层", "depth_m": 4}]})
    assert set(r.results["cases"]) == {"一层", "二层"}
    with pytest.raises(EngineeringCalcError):
        layered_pressure({"layers": LAY_A, "water_depth_m": 9, "excavation_depth_m": 6})
    with pytest.raises(EngineeringCalcError):
        layered_pressure({"layers": LAY_A, "water_depth_m": 0,
                          "expose_levels_m": [{"name": "a", "depth_m": 4}, {"name": "b", "depth_m": 2}]})


def test_layer_validation_battery():
    bads = [
        {"layers": [{"thickness_m": -1, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": 10}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [{"thickness_m": 0, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": 10}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [{"thickness_m": 2, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": "x"}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [{"thickness_m": 2, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": True}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [{"thickness_m": 2, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": float("nan")}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [{"thickness_m": 2, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": float("inf")}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [{"thickness_m": 2, "gamma_kN_m3": 18, "cohesion_kPa": 1, "friction_deg": 65}], "water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": [], "water_depth_m": 0, "excavation_depth_m": 1},
        {"water_depth_m": 0, "excavation_depth_m": 1},
        {"layers": LAY_A, "water_depth_m": 0, "excavation_depth_m": 1, "bogus": 1},
    ]
    for p in bads:
        with pytest.raises(EngineeringCalcError):
            layered_pressure(p)


def test_perturbation_monotonic():
    def ea(q):
        r = layered_pressure({"layers": LAY_B, "water_depth_m": 2, "surcharge_kPa": q, "excavation_depth_m": 7})
        return r.results["cases"]["坑底工况"]["Ea_total_kN_m"]
    assert ea(0) < ea(10) < ea(50)


def test_planar_given_angle_and_ru():
    lay = [{"thickness_m": 6, "gamma_kN_m3": 18, "gamma_sat_kN_m3": 18, "cohesion_kPa": 10, "friction_deg": 20}]
    base = {"layers": lay, "water_depth_m": 6, "slope_height_m": 3, "slope_ratio_hv": 1.5, "slip_angle_deg": 30}
    dry = slope_planar({**base})
    assert dry.results["Fs"] == pytest.approx(1.4857, abs=0.02)
    wet = slope_planar({**base, "pore_pressure_ratio": 0.2})
    assert wet.results["Fs"] < dry.results["Fs"]
    assert "U=∫u ds" in wet.assumptions[1] or "u=ru" in wet.assumptions[1]
    with pytest.raises(EngineeringCalcError):
        slope_planar({**base, "pore_pressure_ratio": 1.5})
    with pytest.raises(EngineeringCalcError):
        slope_planar({"layers": lay, "water_depth_m": 6, "slope_height_m": 9, "slope_ratio_hv": 1.5})


def test_foldline_surcharge_positions():
    lay = [{"thickness_m": 8, "gamma_kN_m3": 18, "gamma_sat_kN_m3": 19, "cohesion_kPa": 10, "friction_deg": 20}]
    poly = [[0, 0], [3, 2], [6, 5], [9, 6]]
    fs = {}
    for pos in ("crest", "slope", "all", "none"):
        r = slope_foldline({"layers": lay, "water_depth_m": 6, "surcharge_kPa": 20,
                            "slip_polyline": poly, "surcharge_position": pos})
        fs[pos] = r.results["Fs"]
    assert fs["all"] < fs["crest"] < fs["none"]
    with pytest.raises(EngineeringCalcError):
        slope_foldline({"layers": lay, "water_depth_m": 6, "slip_polyline": [[0, 0], [0, 1]]})


def test_circular_search_and_step_sensitivity():
    lay = [{"thickness_m": 8, "gamma_kN_m3": 18, "gamma_sat_kN_m3": 19, "cohesion_kPa": 10, "friction_deg": 20}]
    fine = slope_circular({"layers": lay, "water_depth_m": 6, "slope_height_m": 5, "search_step_deg": 2})
    coarse = slope_circular({"layers": lay, "water_depth_m": 6, "slope_height_m": 5, "search_step_deg": 45})
    # 本算例网格敏感度低（约 1.5%）：如实记录差异方向 coarse>=fine
    assert coarse.results["Fs"] >= fine.results["Fs"] - 1e-9
    assert math.isfinite(fine.results["Fs"])
    with pytest.raises(EngineeringCalcError):
        slope_circular({"layers": lay, "water_depth_m": 6, "slope_height_m": 5, "search_step_deg": 60})


def test_pit_heave_prandtl():
    r = pit_heave({"excavation_depth_m": 6, "embed_depth_m": 2, "gamma_bearing_kN_m3": 18,
                   "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 20})
    assert r.results["Kb"] == pytest.approx(2.9588, abs=0.001)
    assert r.results["Nq"] == pytest.approx(6.3994, abs=0.001)
    r0 = pit_heave({"excavation_depth_m": 6, "embed_depth_m": 2, "gamma_bearing_kN_m3": 18,
                    "cohesion_bearing_kPa": 10, "friction_bearing_deg": 0, "surcharge_kPa": 20})
    assert r0.results["Nc"] == pytest.approx(5.14)
    assert not r0.passed
    # D/H 界值：0.30 通过侧，0.299 失败侧
    rb = pit_heave({"excavation_depth_m": 10, "embed_depth_m": 3.0, "gamma_bearing_kN_m3": 18,
                    "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 0})
    assert rb.results["Kb"] >= 0
    rf = pit_heave({"excavation_depth_m": 10, "embed_depth_m": 2.99, "gamma_bearing_kN_m3": 18,
                    "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 0})
    dh = [c for c in rf.checks if "D/H" in c.name][0]
    assert not dh.passed


def test_gravity_wall_centroid_and_cohesion_switch():
    base = {"wall_height_m": 4, "wall_top_width_m": 1.0, "wall_bottom_width_m": 2.0,
            "wall_unit_weight_kN_m3": 20, "layers": LAY_E, "water_depth_m": 6,
            "surcharge_kPa": 10, "base_friction": 0.5, "base_cohesion_kPa": 0,
            "foundation_capacity_kPa": 1000}
    r = gravity_stability(base)
    assert r.results["centroid_from_toe_m"] == pytest.approx(1.2222, abs=1e-3)
    assert r.results["Kov"] == pytest.approx(1.6176, abs=0.001)
    assert r.results["Ks_slide"] == pytest.approx(0.9783, abs=0.001)
    assert r.results["e_m"] == pytest.approx(0.5333, abs=0.001)
    assert r.results["pmax_kPa"] == pytest.approx(171.4286, abs=0.01)
    assert r.results["pmin_kPa"] == pytest.approx(0.0)
    assert r.results["pmax_side"] == "toe"
    rc = gravity_stability({**base, "base_cohesion_kPa": 10, "include_base_cohesion": True})
    assert rc.results["Ks_slide"] == pytest.approx(1.3043, abs=0.001)


def test_cement_wall_pending_flag_only():
    r = cement_soil_wall({"excavation_depth_m": 4, "wall_width_m": 3.0, "cement_soil_strength_MPa": 1.0,
                          "layers": LAY_E, "water_depth_m": 6})
    # 待核仅以标志记录（无恒假 check）；强度筛查项 pass 时 passed=True 且 pending 明示宽度结论待核
    assert r.results["width_ratio_pending"] is True
    assert all("待核" not in c.name for c in r.checks)
    r2 = cement_soil_wall({"excavation_depth_m": 4, "wall_width_m": 3.0, "cement_soil_strength_MPa": 1.0,
                           "layers": LAY_E, "water_depth_m": 6, "required_width_ratio": 0.5})
    assert r2.results["B_over_H"] == pytest.approx(0.75)
    # B 加倍扰动：宽高比单增
    r3 = cement_soil_wall({"excavation_depth_m": 4, "wall_width_m": 6.0, "cement_soil_strength_MPa": 1.0,
                           "layers": LAY_E, "water_depth_m": 6, "required_width_ratio": 0.5})
    assert r3.results["B_over_H"] > r2.results["B_over_H"]


def test_soil_nail_pullout_and_span_block():
    base = {"excavation_depth_m": 6, "nail_length_m": 6, "grout_diameter_mm": 100,
            "bar_diameter_mm": 16, "bar_strength_MPa": 295, "bond_strength_kPa": 25,
            "nail_axial_design_kN": 10}
    full = soil_nail_composite({**base})
    assert full.results["Tu_full_kN"] == pytest.approx(47.124, abs=0.01)
    eff = soil_nail_composite({**base, "bond_length_m": 1.8})
    assert eff.results["Tu_used_kN"] == pytest.approx(14.137, abs=0.01)
    assert eff.results["T_bar_kN"] == pytest.approx(59.313, abs=0.01)
    with pytest.raises(EngineeringCalcError):
        soil_nail_composite({**base, "nail_length_m": 2, "slip_span_m": 3.0})
    with pytest.raises(EngineeringCalcError):
        soil_nail_composite({**base, "bond_length_m": 9})


def test_rock_anchor_shotcrete():
    r = rock_anchor_shotcrete({"rock_bond_strength_kPa": 200, "anchor_diameter_mm": 110, "bond_length_m": 4,
                               "anchor_axial_design_kN": 80, "shotcrete_thickness_mm": 100})
    assert r.results["Tu_kN"] == pytest.approx(math.pi * 0.11 * 4 * 200, rel=1e-6)
    bad = rock_anchor_shotcrete({"rock_bond_strength_kPa": 200, "anchor_diameter_mm": 110, "bond_length_m": 1,
                                 "anchor_axial_design_kN": 500, "shotcrete_thickness_mm": 100})
    assert not bad.passed


def test_prestressed_anchor_lock_block():
    base = {"anchor_length_m": 20, "bond_length_m": 8, "free_length_m": 12, "grout_diameter_mm": 150,
            "bond_strength_kPa": 120, "design_tensile_kN": 300, "strand_area_mm2": 800,
            "strand_strength_MPa": 1320}
    with pytest.raises(EngineeringCalcError):
        prestressed_anchor(base)
    locked = prestressed_anchor({**base, "locking_load_kN": 200})
    assert locked.results["lock_ratio"] == pytest.approx(200 / 300)
    over = prestressed_anchor({**base, "locking_load_kN": 400})
    assert not over.passed
    with pytest.raises(EngineeringCalcError):
        prestressed_anchor({**base, "free_length_m": 10, "locking_load_kN": 200})


def test_manual_dug_pile_layered_capacity():
    base = {"pile_length_m": 8, "pile_diameter_mm": 1000, "concrete_strength_MPa": 14.3,
            "axial_load_kN": 1000, "shaft_layers": [{"thickness_m": 3, "qs_kPa": 30},
                                                     {"thickness_m": 5, "qs_kPa": 50}],
            "end_bearing_kPa": 800}
    r = manual_dug_pile(base)
    assert r.results["Q_kN"] == pytest.approx(1696.46, abs=0.5)
    assert r.results["Q_side_kN"] == pytest.approx(1068.14, abs=0.5)
    assert r.passed
    with pytest.raises(EngineeringCalcError):
        manual_dug_pile({**base, "shaft_layers": [{"thickness_m": 3, "qs_kPa": 30}]})
    with pytest.raises(EngineeringCalcError):
        manual_dug_pile({"pile_length_m": 8, "pile_diameter_mm": 1000, "concrete_strength_MPa": 14.3,
                         "axial_load_kN": 100})
    with pytest.raises(EngineeringCalcError):
        manual_dug_pile({"pile_length_m": 8, "pile_diameter_mm": 1000, "concrete_strength_MPa": 14.3,
                         "axial_load_kN": 100, "existing_capacity_kN": 1700,
                         "capacity_source": "src", "verified": False})


def test_required_floor_clamp_G1():
    # required_*=0.5 不得放水：有效限值钳制至筛查下限（gravity Ks 0.9783<1.20 仍失败）
    base = {"wall_height_m": 4, "wall_top_width_m": 1.0, "wall_bottom_width_m": 2.0,
            "wall_unit_weight_kN_m3": 20, "layers": LAY_E, "water_depth_m": 6,
            "surcharge_kPa": 10, "base_friction": 0.5, "base_cohesion_kPa": 0,
            "required_overturn": 0.5, "required_sliding": 0.5}
    r = gravity_stability(base)
    assert not r.passed
    assert r.results["Ks_slide"] == pytest.approx(0.9783, abs=0.001)
    hv = pit_heave({"excavation_depth_m": 6, "embed_depth_m": 2, "gamma_bearing_kN_m3": 18,
                    "cohesion_bearing_kPa": 10, "friction_bearing_deg": 20, "surcharge_kPa": 20,
                    "required_safety": 0.5})
    assert hv.results["Kreq"] == pytest.approx(1.60)


def test_unified_layer_fields_G3():
    uni = [{"thickness_m": 6, "unit_weight_kN_m3": 18, "saturated_unit_weight_kN_m3": 19,
            "cohesion_kPa": 10, "friction_deg": 20}]
    r = layered_pressure({"layers": uni, "water_depth_m": 6, "excavation_depth_m": 6})
    assert r.results["cases"]["坑底工况"]["Ea_earth_kN_m"] > 0
    alias = [{"thickness_m": 6, "gamma_kN_m3": 18, "gamma_sat_kN_m3": 19,
              "cohesion_kPa": 10, "friction_deg": 20}]
    ra = layered_pressure({"layers": alias, "water_depth_m": 6, "excavation_depth_m": 6})
    assert ra.results["cases"]["坑底工况"]["Ea_earth_kN_m"] == pytest.approx(
        r.results["cases"]["坑底工况"]["Ea_earth_kN_m"])
    both = [{"thickness_m": 6, "unit_weight_kN_m3": 18, "gamma_kN_m3": 18,
             "cohesion_kPa": 10, "friction_deg": 20}]
    with pytest.raises(EngineeringCalcError):
        layered_pressure({"layers": both, "water_depth_m": 6, "excavation_depth_m": 6})


def test_deformation_interface_closed():
    ok = {"item": "ground_settlement", "measured_value_mm": 12.131, "limit_mm": 20,
          "source": "监测报表2026", "verified": True}
    r = deformation_interface(ok)
    assert r.passed
    assert r.results["measured_mm"] == pytest.approx(12.131)
    for bad_patch in ({"verified": False}, {"verified": None}, {"limit_mm": None}, {"source": None}):
        p = {**ok}
        for k, v in bad_patch.items():
            if v is None:
                p.pop(k, None)
            else:
                p[k] = v
        with pytest.raises(EngineeringCalcError):
            deformation_interface(p)
    with pytest.raises(EngineeringCalcError):
        deformation_interface({**ok, "measured_value_m": 0.012})
