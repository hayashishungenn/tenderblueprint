"""S86/S93/S94 集成金标准：手算基准 + 通过/失败/边界/缺参/量纲/异常/扰动/不适用反例。"""
import pytest

from tenderblueprint.engineering.calc.base import EngineeringCalcError
from tenderblueprint.engineering.calc.registry import list_calculators, run_calculation


def _valid_contract():
    return {
        "soil_layers": [{"thickness_m": 2, "unit_weight_kN_m3": 18}, {"thickness_m": 3, "unit_weight_kN_m3": 19}],
        "soil_source": "synthetic", "soil_verified": True,
        "groundwater_depth_m": 3,
        "groundwater_source": "synthetic", "groundwater_verified": True,
        "surcharge_kPa": 10,
        "surcharge_source": "synthetic", "surcharge_verified": True,
        "adjacent_conditions": ["building"],
        "adjacent_source": "synthetic", "adjacent_verified": True,
        "redline_clearance_m": 5, "redline_source": "synthetic",
        "excavation_depth_m": 5,
        "construction_stages": [
            {"name": "s1", "excavation_depth_m": 2, "support_state": "none", "water_state": "dry"},
            {"name": "s2", "excavation_depth_m": 5, "support_state": "strut", "water_state": "dry"},
        ],
    }


def test_contract_pass_handcalc():
    # 手算: sigma=2*18+3*19=93; gw=3 总厚5 -> 坑底水压 9.81*(5-3)=19.62
    ok = run_calculation("safety.pit_integration_contract", _valid_contract())
    assert ok.passed is True
    assert ok.results["sigma_v_kPa"] == pytest.approx(93.0)
    assert ok.results["water_pressure_at_base_kPa"] == pytest.approx(19.62)
    assert ok.results["contract_ready"] is True


def test_contract_missing_source_pending_and_clearance_fail():
    p = _valid_contract()
    p.pop("soil_source")
    p["soil_verified"] = False
    r = run_calculation("safety.pit_integration_contract", p)
    assert r.passed is False
    assert r.results["contract_ready"] is False
    assert r.passed is False  # 待核须绑定显式失败项，passed 不得单独读作就绪（S86 复核 I2）
    assert any("土层" in s for s in r.results["pending_items"])
    p2 = _valid_contract()
    p2["redline_clearance_m"] = 1.0  # 小于坑深一半筛查线（系数待核）→待核，但不写成规范硬判失败
    r2 = run_calculation("safety.pit_integration_contract", p2)
    assert r2.results["contract_ready"] is False
    assert any("筛查线" in s for s in r2.results["pending_items"])


def test_contract_invalid_inputs():
    for mutate in (
        lambda p: p["soil_layers"][0].update(thickness_m=-1),
        lambda p: p["soil_layers"][0].update(unit_weight_kN_m3=float("inf")),
        lambda p: p.update(groundwater_depth_m="x"),
        lambda p: p.update(surcharge_kPa=True),
        lambda p: p["construction_stages"].reverse(),
        lambda p: p.update(unknown_field=1),
    ):
        p = _valid_contract()
        mutate(p)
        with pytest.raises(EngineeringCalcError):
            run_calculation("safety.pit_integration_contract", p)


def test_sieving_hard_constraints_first():
    q = {
        "required_stages": ["open", "strut", "cast"],
        "soil_source": "synth", "soil_verified": True,
        "groundwater_source": "synth", "groundwater_verified": True,
        "schemes": [
            {"scheme_id": "A", "quantity_m3": 100, "duration_d": 10, "construction_condition": "ok",
             "stage_calls": {s: {"calc_id": "safety.pit_integration_contract", "passed": True} for s in ("open", "strut", "cast")}},
            {"scheme_id": "B", "quantity_m3": 80, "duration_d": 9, "construction_condition": "ok",
             "stage_calls": {"open": {"calc_id": "safety.pit_integration_contract", "passed": True},
                             "strut": {"calc_id": "safety.pit_integration_contract", "passed": False},
                             "cast": {"calc_id": "safety.pit_integration_contract", "passed": True}}},
            {"scheme_id": "C", "quantity_m3": 90, "duration_d": 8,
             "stage_calls": {"open": {"calc_id": "safety.pit_integration_contract", "passed": True},
                             "strut": {"calc_id": "safety.pit_integration_contract", "passed": True}}},
        ],
    }
    r = run_calculation("safety.pit_integration_sieving", q)
    assert r.passed is True
    assert r.results["feasible_scheme_ids"] == ["A"]
    assert r.results["ranked_scheme_ids"] == ["A"]
    rows = {x["scheme_id"]: x for x in r.results["scheme_rows"]}
    assert rows["B"]["feasible"] is False and any("未通过" in s for s in rows["B"]["reject_reasons"])
    assert rows["C"]["feasible"] is False and any("无计算调用" in s for s in rows["C"]["reject_reasons"])
    assert rows["C"]["missing_dimensions"] and "施工条件" in rows["C"]["missing_dimensions"]
    # 未注册 calc_id 标待核淘汰
    q2 = dict(q)
    q2["schemes"] = [dict(q["schemes"][0])]
    q2["schemes"][0] = dict(q2["schemes"][0])
    q2["schemes"][0]["stage_calls"] = {s: {"calc_id": "safety.nonexistent", "passed": True} for s in ("open", "strut", "cast")}
    r2 = run_calculation("safety.pit_integration_sieving", q2)
    assert r2.results["feasible_scheme_ids"] == []


def test_sieving_no_feasible_explicit_empty():
    q = {"required_stages": ["open"], "soil_source": "s", "soil_verified": True,
         "groundwater_source": "s", "groundwater_verified": True,
         "schemes": [{"scheme_id": "Z", "stage_calls": {}}]}
    r = run_calculation("safety.pit_integration_sieving", q)
    assert r.passed is False
    assert r.results["feasible_scheme_ids"] == [] and r.results["ranked_scheme_ids"] == []


def test_index_sketch_boundary_and_traceability():
    idx = {"calc_records": [{"calc_id": "safety.pit_integration_contract", "stage": "s1", "source_ref": "synth"}],
           "drawing_class": "section_sketch", "is_construction_drawing": False, "resource_plan_source": "synth"}
    ok = run_calculation("safety.pit_integration_index", idx)
    assert ok.passed is True
    bad = dict(idx, is_construction_drawing=True)
    r = run_calculation("safety.pit_integration_index", bad)
    assert r.passed is False
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.pit_integration_index", dict(idx, calc_records=[{"calc_id": "x", "stage": "s1"}]))
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.pit_integration_index", dict(idx, drawing_class="construction_drawing"))
    # 未注册 calc_id 不得静默通过（S86 复核 I1）：passed=False 且 unregistered 列示
    fake = dict(idx, calc_records=[{"calc_id": "safety.nope_fake", "stage": "s1", "source_ref": "synth"}])
    rf = run_calculation("safety.pit_integration_index", fake)
    assert rf.passed is False and rf.results["unregistered_calc_ids"] == ["safety.nope_fake"]


def test_registry_and_boundary_perturbation():
    ids = {r["calc_id"] for r in list_calculators(discipline="safety")}
    assert {"safety.pit_integration_contract", "safety.pit_integration_sieving", "safety.pit_integration_index"} <= ids
    # 扰动: 超载增大不改变 sigma（口径分离）；净距恰为坑深一半不触发待核（界值计入通过侧）
    p = _valid_contract()
    p["redline_clearance_m"] = 1.0
    assert run_calculation("safety.pit_integration_contract", p).results["contract_ready"] is False
    p["redline_clearance_m"] = 4.0
    r = run_calculation("safety.pit_integration_contract", p)
    assert r.passed is True and r.results["sigma_v_kPa"] == pytest.approx(93.0)
    p["redline_clearance_m"] = 2.5
    assert run_calculation("safety.pit_integration_contract", p).results["contract_ready"] is True
