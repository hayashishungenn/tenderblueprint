"""C19 金标准计算器复算（独立手算→写入断言，禁照抄实现返回值）。"""

import math

import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation
from tenderblueprint.standards.taxonomy import get_node

INVALID = [float("nan"), float("inf"), True]
C19 = [
    "fire.sprinkler_hydraulics", "fire.extinguisher_config", "fire.gas_suppression",
    "mep.seismic_bracing", "hvac.cleanroom_airflow", "power.industrial_pipe_wall",
    "power.gas_pipe_hydraulics", "structural.rc_strengthening_cfrp",
    "inspection.rebound_strength", "arch.acoustics_reverberation",
]
REBOUND = [32, 33, 31, 34, 30, 32, 33, 31, 34, 32, 30, 33, 31, 32, 33, 34]


def _expect_invalid(calc_id, base, key):
    for v in INVALID + [-1.0]:
        p = dict(base)
        p[key] = v
        with pytest.raises(EngineeringCalcError):
            run_calculation(calc_id, p)


def test_registry_133_and_bidirectional_c19():
    assert len(list_calculators()) == 136
    assert len(list_calculators(discipline="structural")) == 43
    assert len(list_calculators(discipline="safety")) == 39
    rows = {r["calc_id"]: r for r in list_calculators()}
    assert set(C19) <= set(rows)
    for cid in C19:
        for code in rows[cid]["gb_codes"]:
            assert cid in get_node(code).calc_ids, f"{cid} 的 {code} 节点未反向登记"
    from tenderblueprint.standards.taxonomy import list_nodes
    tax_ids = set()
    for n in list_nodes():
        tax_ids.update(n.calc_ids)
    assert set(C19) <= tax_ids


def test_sprinkler():
    base = {"hazard_level": "moderate_ii", "design_area_m2": 160, "spray_density_L_min_m2": 8,
            "provided_flow_L_s": 22, "most_remote_pressure_MPa": 0.12}
    ok = run_calculation("fire.sprinkler_hydraulics", base)
    assert ok.passed is True
    assert ok.results["Q_req_L_s"] == pytest.approx(8 * 160 / 60, rel=1e-3)
    d = dict(base); d["hazard_level"] = "light"; d["spray_density_L_min_m2"] = 3
    assert run_calculation("fire.sprinkler_hydraulics", d).passed is False
    _expect_invalid("fire.sprinkler_hydraulics", base, "design_area_m2")


def test_extinguisher():
    # GB 50140：中危 U=75、K=1.0（无消火栓）→ Q=1.0×500/75=6.667A；单具 3A 需 3 具；轻危保护距离 25m
    base = {"hazard_level": "moderate", "protected_area_m2": 500, "extinguisher_rating_A": 3,
            "provided_count": 3, "provided_max_distance_m": 18}
    ok = run_calculation("fire.extinguisher_config", base)
    assert ok.passed is True
    assert ok.results["Q_req_A"] == pytest.approx(1.0 * 500 / 75, rel=1e-3)
    assert ok.results["n_min"] == pytest.approx(math.ceil((500 / 75) / 3), rel=1e-3)
    d = dict(base); d["provided_count"] = 2
    assert run_calculation("fire.extinguisher_config", d).passed is False
    d2 = dict(base); d2["K_factor"] = 0.9
    ok2 = run_calculation("fire.extinguisher_config", d2)
    assert ok2.passed is True
    assert ok2.results["Q_req_A"] == pytest.approx(0.9 * 500 / 75, rel=1e-3)
    _expect_invalid("fire.extinguisher_config", base, "protected_area_m2")


def test_gas_hfc227():
    # GB 50370 式 3.3.14：S=0.1269+0.000513×20=0.13716，W=100×8.5/(0.13716×91.5)=67.73kg
    base = {"agent": "HFC227", "net_volume_m3": 100, "cylinder_capacity_kg": 40,
            "provided_cylinders": 12, "provided_vent_area_m2": 0.6}
    ok = run_calculation("fire.gas_suppression", base)
    assert ok.passed is True
    S = 0.1269 + 0.000513 * 20
    W = 100 * 8.5 / (S * 91.5)
    assert ok.results["W_kg"] == pytest.approx(W, rel=1e-3)
    assert ok.results["S_m3_kg"] == pytest.approx(S, rel=1e-3)
    d = dict(base); d["provided_cylinders"] = 1
    assert run_calculation("fire.gas_suppression", d).passed is False
    _expect_invalid("fire.gas_suppression", base, "net_volume_m3")


def test_gas_ig541():
    # GB 50370 式 3.4.2：S=0.65799+0.00239×20=0.70579，W=100/S·ln(100/62.5)=66.59kg
    base = {"agent": "IG541", "net_volume_m3": 100, "cylinder_capacity_kg": 40,
            "provided_cylinders": 12, "provided_vent_area_m2": 0.6}
    ok = run_calculation("fire.gas_suppression", base)
    assert ok.passed is True
    S = 0.65799 + 0.00239 * 20
    W = 100 / S * math.log(100.0 / 62.5)
    assert ok.results["W_kg"] == pytest.approx(W, rel=1e-3)
    d = dict(base); d["provided_cylinders"] = 1
    assert run_calculation("fire.gas_suppression", d).passed is False


def test_seismic():
    base = {"gravity_load_kN": 10, "alpha_max": 0.2, "brace_count": 2, "brace_capacity_kN": 5,
            "anchor_shear_capacity_kN": 5, "anchor_tensile_capacity_kN": 5}
    ok = run_calculation("mep.seismic_bracing", base)
    assert ok.passed is True
    assert ok.results["F_kN"] == pytest.approx(2.0, rel=1e-3)
    assert ok.results["N_brace_kN"] == pytest.approx(2.0 / (2 * math.sin(math.radians(45))), rel=1e-3)
    d = dict(base); d["brace_capacity_kN"] = 1
    assert run_calculation("mep.seismic_bracing", d).passed is False
    _expect_invalid("mep.seismic_bracing", base, "gravity_load_kN")


def test_cleanroom():
    base = {"iso_class": 8, "room_area_m2": 50, "room_height_m": 3,
            "provided_supply_airflow_m3_h": 4000, "positive_pressure_Pa": 12, "provided_hepa_count": 4}
    ok = run_calculation("hvac.cleanroom_airflow", base)
    assert ok.passed is True
    assert ok.results["Q_req_m3_h"] == pytest.approx(20 * 150, rel=1e-3)
    d = dict(base); d["positive_pressure_Pa"] = 5
    assert run_calculation("hvac.cleanroom_airflow", d).passed is False
    _expect_invalid("hvac.cleanroom_airflow", base, "room_area_m2")


def test_pipe_wall():
    base = {"design_pressure_MPa": 2.0, "outer_diameter_mm": 219, "allowable_stress_MPa": 110,
            "nominal_wall_mm": 6, "provided_hydrotest_pressure_MPa": 3.0}
    ok = run_calculation("power.industrial_pipe_wall", base)
    assert ok.passed is True
    t = 2.0 * 219 / (2 * 110 * 0.85 + 2 * 2.0 * 0.4) + 1.5
    assert ok.results["t_req_mm"] == pytest.approx(t, rel=1e-3)
    # 环向应力按有效壁厚 t_eff=t_nom−C=4.5mm：σ=P·Di/(2·t_eff)=2×207/9=46.0MPa
    assert ok.results["hoop_stress_MPa"] == pytest.approx(2.0 * (219 - 12) / (2 * 4.5), rel=1e-3)
    d = dict(base); d["nominal_wall_mm"] = 3
    assert run_calculation("power.industrial_pipe_wall", d).passed is False
    _expect_invalid("power.industrial_pipe_wall", base, "outer_diameter_mm")


def test_gas_pipe():
    base = {"flow_m3_h": 100, "pipe_inner_diameter_mm": 80, "pipe_length_m": 50,
            "allowable_pressure_drop_kPa": 0.5}
    ok = run_calculation("power.gas_pipe_hydraulics", base)
    assert ok.passed is True
    A = math.pi * 0.08 ** 2 / 4
    v = (100 / 3600) / A
    assert ok.results["velocity_m_s"] == pytest.approx(v, rel=1e-3)
    assert ok.results["pressure_drop_kPa"] == pytest.approx(0.02 * (50 / 0.08) * 0.75 * v * v / 2 / 1000, rel=1e-3)
    d = dict(base); d["allowable_pressure_drop_kPa"] = 0.01
    assert run_calculation("power.gas_pipe_hydraulics", d).passed is False
    _expect_invalid("power.gas_pipe_hydraulics", base, "pipe_length_m")


def test_cfrp():
    base = {"beam_width_mm": 250, "beam_height_mm": 500, "existing_capacity_kNm": 100,
            "cfrp_area_mm2": 200, "cfrp_strength_MPa": 1500, "moment_demand_kNm": 220}
    ok = run_calculation("structural.rc_strengthening_cfrp", base)
    assert ok.passed is True
    add = 200 * 1500 * 0.85 * 500 / 1e6
    assert ok.results["Mu_add_kNm"] == pytest.approx(add, rel=1e-3)
    assert ok.results["cfrp_strain"] == pytest.approx(1500 / 230000, rel=1e-3)
    d = dict(base); d["existing_capacity_kNm"] = 50
    assert run_calculation("structural.rc_strengthening_cfrp", d).passed is False
    _expect_invalid("structural.rc_strengthening_cfrp", base, "cfrp_strength_MPa")


def test_rebound():
    # JGJ/T 23 附录 A：Rm=(去3高3低后10点均值)=32.2，fcu=0.0345·Rm^1.94·10^(−0.0176d)，d=0 时 29.04MPa
    base = {"rebound_values": REBOUND, "required_strength_MPa": 15}
    ok = run_calculation("inspection.rebound_strength", base)
    assert ok.passed is True
    mid = sorted(REBOUND)[3:13]
    Rm = sum(mid) / len(mid)
    assert ok.results["Rm"] == pytest.approx(Rm, rel=1e-3)
    assert ok.results["f_est_MPa"] == pytest.approx(0.0345 * Rm ** 1.94, rel=1e-3)
    d = dict(base); d["required_strength_MPa"] = 40
    assert run_calculation("inspection.rebound_strength", d).passed is False
    with pytest.raises(EngineeringCalcError):
        run_calculation("inspection.rebound_strength", {"rebound_values": [True] * 16, "required_strength_MPa": 10})
    _expect_invalid("inspection.rebound_strength", base, "required_strength_MPa")


def test_acoustics():
    base = {"room_volume_m3": 200, "total_surface_m2": 200, "avg_absorption_coeff": 0.5,
            "target_T60_s": 1.0, "provided_partition_Rw_dB": 50, "required_partition_Rw_dB": 45}
    ok = run_calculation("arch.acoustics_reverberation", base)
    assert ok.passed is True
    assert ok.results["T60_s"] == pytest.approx(0.161 * 200 / 100, rel=1e-3)
    d = dict(base); d["avg_absorption_coeff"] = 0.1
    assert run_calculation("arch.acoustics_reverberation", d).passed is False
    _expect_invalid("arch.acoustics_reverberation", base, "room_volume_m3")
