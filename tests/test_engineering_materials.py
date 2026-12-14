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
    assert get_concrete_grade("C30")["fc_MPa"] == 14.3
    assert get_timber("50x100")["fm_MPa"] > 0
    assert get_tie_bolt("M16")["tensile_design_N"] > 0
    rope = get_wire_rope(20)
    assert rope["breaking_force_kN"] >= 190
    cab = get_cable_spec(95, "Cu")
    assert cab["ampacity_A"] >= 200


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
