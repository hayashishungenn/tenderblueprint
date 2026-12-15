"""C2 材料库：几何一致性全量校验、选型、查询与非法输入。"""
import math

import pytest

from tenderblueprint.engineering.materials import (
    get_cable_spec,
    get_concrete_grade,
    get_section,
    get_steel_grade,
    get_tie_bolt,
    get_timber,
    get_wire_rope,
    list_sections,
    select_min_section,
)


def test_section_counts_and_families():
    secs = list_sections()
    assert len(secs) >= 70
    fams = {s["family"] for s in secs}
    assert {"I-beam", "channel", "angle", "H-section", "tube", "pipe", "rhs"} <= fams


def test_geometric_consistency_all():
    for s in list_sections():
        A, Ix, Wx, ix, w = s["A_cm2"], s["Ix_cm4"], s["Wx_cm3"], s["ix_cm"], s["weight_kg_m"]
        h = s["h_mm"]
        assert A > 0 and Ix > 0 and Wx > 0
        assert abs(w - 0.785 * A) <= max(0.02 * w, 0.05), s["spec"]
        if s["family"] == "angle":
            # 角钢 Wx 按最大形心距 (h-z0)，非 h/2；ix 仍与 sqrt(Ix/A) 一致
            y = h / 10 - s.get("centroid_z0_cm", 0)
            assert abs(Wx - Ix / y) <= max(0.02 * Wx, 0.05), s["spec"]
        else:
            assert abs(Wx - Ix / (h / 10 / 2)) <= max(0.01 * Wx, 0.05), s["spec"]
        assert abs(ix - math.sqrt(Ix / A)) <= max(0.02 * ix, 0.02), s["spec"]


def test_required_specs_present():
    for spec in ("I20a", "I25a", "HW200x200", "HN300x150", "P48.3x3.2", "L63x6", "DN100", "RHS80x80x4.0"):
        assert get_section(spec)["spec"] == spec


def test_select_min_section():
    pick = select_min_section("I-beam", min_wx=185)
    assert pick is not None and pick["Wx_cm3"] >= 185
    assert select_min_section("I-beam", min_wx=10**9) is None


def test_material_grades():
    assert get_steel_grade("Q235B", 10)["f_MPa"] == 215
    assert get_steel_grade("Q235B", 30)["f_MPa"] == 205
    assert get_steel_grade("Q355B", 10)["f_MPa"] == 305
    assert get_steel_grade("Q355B", 50)["f_MPa"] == 290
    assert get_steel_grade("Q355B", 70)["f_MPa"] == 280
    assert get_steel_grade("Q355B", 90)["f_MPa"] == 270
    assert get_concrete_grade("C30")["fc_MPa"] == 14.3
    assert get_timber("50x100")["fm_MPa"] > 0
    rope = get_wire_rope(20)
    assert rope["breaking_force_kN"] >= 190
    cab = get_cable_spec(95, "Cu")
    assert cab["ampacity_A"] >= 200


# 独立标称值金标准（GB/T 706-2016 / GB/T 11263-2017 原表，审查复核值）
NOMINAL = {
    # spec: (A_cm2, Ix_cm4, Wx_cm3, Iy_cm4)
    "I16": (26.131, 1130, 141, 93.0),
    "I20a": (35.578, 2370, 237, 158),
    "I25a": (48.541, 5020, 402, 482),
    "[8": (10.24, 101.7, 25.4, 16.6),
    "[16a": (25.248, 1090, 136.25, 78.7),
    "[32a": (67.049, 7110, 444.38, 727),
    "L40x4": (3.086, 4.60, None, 4.60),
    "L125x10": (24.373, 36.5, None, 36.5),
    "HW200x200": (63.53, 4720, 472, 1600),
    "HN400x200": (85.22, 18900, 945, 754),
}


def test_nominal_gb_values():
    for spec, (A, Ix, Wx, Iy) in NOMINAL.items():
        s = get_section(spec)
        assert s["A_cm2"] == pytest.approx(A, rel=0.01), spec
        assert s["Ix_cm4"] == pytest.approx(Ix, rel=0.01), spec
        if Wx is not None:
            assert s["Wx_cm3"] == pytest.approx(Wx, rel=0.02), spec
        assert s["Iy_cm4"] == pytest.approx(Iy, rel=0.02), spec


def test_tie_bolt_q235_ftb170():
    # JGJ 162/GB 50017 Q235 普通螺栓 ft^b=170 MPa：M16 Aeff=157 -> 26690 N
    assert get_tie_bolt("M16")["tensile_design_N"] == pytest.approx(170 * 157, rel=1e-6)
    assert get_tie_bolt("M12")["tensile_design_N"] == pytest.approx(170 * 84.3, rel=1e-3)


def test_al_cable_R0_gbt3956():
    assert get_cable_spec(16, "Al")["R0_ohm_km"] == pytest.approx(1.91, rel=0.02)


def test_inner_diameter_rounding():
    assert get_section("P48.3x3.6")["inner_diameter_mm"] == pytest.approx(41.1, abs=1e-9)


def test_section_alias_phi_notations():
    # S57.3 真实招采写法回归：phi48x3.6 / Φ48×3.6 应命中库内 P48.3x3.6；
    # 壁厚未收录时仍抛错，不插值冒充标准值。
    assert get_section("phi48x3.6")["spec"] == "P48.3x3.6"
    assert get_section("Φ48×3.6")["spec"] == "P48.3x3.6"
    assert get_section("φ48x3.2")["spec"] == "P48.3x3.2"
    with pytest.raises(KeyError):
        get_section("phi48x3.5")


def test_invalid_inputs():
    with pytest.raises(KeyError):
        get_section("不存在XYZ")
    with pytest.raises(KeyError):
        get_concrete_grade("C99")
    with pytest.raises(KeyError):
        get_wire_rope(15)
    with pytest.raises(KeyError):
        get_cable_spec(999, "Cu")
    with pytest.raises((ValueError, KeyError)):
        get_steel_grade("Q235B", True)
