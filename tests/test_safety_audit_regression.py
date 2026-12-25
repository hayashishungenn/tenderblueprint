import pytest

from tenderblueprint.engineering.calc import pit_ground, pit_integration, pit_support, pit_water, registry
from tenderblueprint.engineering.calc.base import EngineeringCalcError
from test_pit_integration import _base_sieve, _valid_calls
from test_pit_support import _assy_base, _emb_base, _secant_base, _steel_base
from test_safety_standard_and_drawings import _bowl_pass, _disklock_pass, _fastener_pass, _portal_pass


@pytest.mark.parametrize("gw,crack", [(2.5, 0), (7.5, 0), (2.5, 1)])
def test_embedment_invariant_under_explicit_layer_split(gw, crack):
    params = _emb_base(water_mode="hydrostatic", groundwater_depth_m=gw)
    layer = params["soil_layers"][0]
    layer.update(saturated_unit_weight_kN_m3=20, friction_deg=0, cohesion_kPa=9 * crack)
    original = pit_support.embedment(params)
    bounds = sorted({0, gw, 11, crack})
    params["soil_layers"] = [dict(layer, thickness_m=b-a) for a, b in zip(bounds, bounds[1:])]
    split = pit_support.embedment(params)
    for name in ("Ea_kN_m", "Ep_kN_m", "Mov_kNm_m", "Mp_kNm_m", "Kov"):
        assert original.results[name] == pytest.approx(split.results[name])


@pytest.mark.parametrize("case", ["strength", "slab", "regression", "skip"])
def test_stage_lifecycle(case):
    params = _assy_base()
    first, second, _ = params["stages"]
    if case == "strength":
        second["permanent_strength_reached"] = True
    elif case == "skip":
        second["strut_status"] = "not_installed"
    else:
        first["bottom_slab_cast"] = True
        if case == "regression":
            first["permanent_strength_reached"] = True
            second["bottom_slab_cast"] = True
    result = pit_support.strut_assembly(params)
    assert not result.passed
    assert result.results["stage_violation_count"] == 1
    assert any(stage["reasons"] for stage in result.results["stages"])


@pytest.mark.parametrize("fn,params", [
    (pit_support.steel_strut, dict(_steel_base(), lateral_support_spacing_m=17)),
    (pit_support.strut_assembly, _assy_base(concrete_grade="C30")),
    (pit_support.stacked, dict(_secant_base(), row_spacing_m=1)),
    (pit_support.stacked, dict(_secant_base(), link_beam_capacity_kN=None)),
])
def test_reject_inconsistent_support_parameters(fn, params):
    with pytest.raises(EngineeringCalcError):
        fn(params)


@pytest.mark.parametrize("kind,sample", [
    ("fastener", _fastener_pass), ("disklock", _disklock_pass),
    ("bowl", _bowl_pass), ("portal", _portal_pass),
])
def test_check_groups_keep_every_failure(kind, sample):
    result = registry.run_calculation("safety.scaffold_" + kind, sample())
    groups = result.results["check_groups"]
    assert list(groups) == ["legacy", "standard"]
    assert "lambda" in groups["legacy"]["result_keys"]
    assert "lambda_standard" in groups["standard"]["result_keys"]
    assert any("legacy" in line and "阻断" in line for line in result.assumptions)
    assert all(group["names"] for group in groups.values())
    assert sum((group["names"] for group in groups.values()), []) == [c.name for c in result.checks]
    assert all(group["passed"] for group in groups.values()) == all(c.passed for c in result.checks)
    assert not result.results["final_conclusion_allowed"]


def test_zero_combination_does_not_erase_axial_load():
    params = dict(_bowl_pass(), dead_load_kN=0, live_load_kN=0)
    with pytest.raises(EngineeringCalcError):
        registry.run_calculation("safety.scaffold_bowl", params)


def test_bowl_material_conflict_and_split_node_checks():
    params = dict(_bowl_pass(), node_shear_kN=10)
    with pytest.raises(EngineeringCalcError, match="steel_grade"):
        registry.run_calculation("safety.scaffold_bowl", dict(params, steel_grade="Q355B"))
    result = registry.run_calculation("safety.scaffold_bowl", params)
    assert not result.results["check_groups"]["legacy"]["passed"]
    assert result.results["check_groups"]["standard"]["passed"]
    assert not result.passed


@pytest.mark.parametrize("flag,key,category", [
    ("has_cantilever_scaffold", "cantilever_segment_height_m", "scaffold"),
    ("is_crane_install", "tower_height_m", "crane"),
    ("is_curtain_wall_install", "curtain_wall_height_m", "curtain_wall"),
])
def test_hazard_flag_conflict(flag, key, category):
    with pytest.raises(EngineeringCalcError, match=flag):
        registry.run_calculation("safety.hazardous_classifier", {"category": category, flag: False, key: 20})


def test_registry_normalizes_before_duplicate_check(monkeypatch):
    monkeypatch.setattr(registry, "_REGISTRY", registry._REGISTRY.copy())
    with pytest.raises(EngineeringCalcError) as exc:
        registry._reg(" safety.scaffold_bowl ", "safety", ["GB"], ["ref"], "test", ["x"], dict)
    assert exc.value.code == "duplicate_calc_id"
    assert registry.run_calculation_batch([{"calc_id": "safety.scaffold_bowl", "params": None}])[0]["code"] == "invalid_params"


def test_incomplete_scheme_and_missing_installation():
    calls = _valid_calls()
    row = dict(scheme_id="B", quantity_m3=1, duration_d=2, stage_calls=calls)
    params = _base_sieve([row, dict(row, scheme_id="C", construction_condition="ok"),
                          dict(row, scheme_id="A", construction_condition="ok")])
    result = pit_integration.pit_integration_sieving(params)
    assert result.results["ranked_scheme_ids"] == ["A", "C"]
    assert result.results["unranked_scheme_ids"] == ["B"]
    assembly = _assy_base()
    assembly["stages"] = [assembly["stages"][-1]]
    assembly["stages"][0]["excavation_depth_m"] = 5
    calls["cast"] = registry.run_calculation("safety.pit_support_strut_assembly", assembly).to_dict()
    assert not calls["cast"]["passed"]
    assert not pit_integration.pit_integration_sieving(params).results["feasible_scheme_ids"]


def test_index_trace_isolated_and_unique():
    record = dict(calc_id="safety.pit_integration_contract", stage="stage", source_ref="synthetic")
    params = dict(calc_records=[record], drawing_class="plan_sketch", is_construction_drawing=False,
                  resource_plan_source="synthetic")
    result = pit_integration.pit_integration_index(params)
    record["stage"] = "changed"
    assert result.params["calc_records"][0]["stage"] == "stage"
    params["calc_records"].append(dict(record, stage=" changed "))
    with pytest.raises(EngineeringCalcError):
        pit_integration.pit_integration_index(params)


@pytest.mark.parametrize("extra", [
    {"saturated_unit_weight_kN_m3": 9},
    {"gamma_sat_kN_m3": 20, "gamma_submerged_kN_m3": 10},
])
def test_submerged_weight_must_be_positive_and_unambiguous(extra):
    with pytest.raises(EngineeringCalcError):
        pit_ground._parse_layers([dict(_emb_base()["soil_layers"][0], **extra)])


@pytest.mark.parametrize("key,bad", [
    ("max_wells", None), ("max_wells", True), ("max_wells", 2.5), ("max_wells", "3"),
    ("yield_safety_factor", 0.5), ("aquifer_layers", [{"thickness_m": 8, "permeability_m_d": 15}]),
])
def test_depressurization_rejects_silent_fallback(key, bad):
    params = dict(confined_head_m=8, aquifer_thickness_m=8, permeability_m_d=15,
                  pit_length_m=30, pit_width_m=30, required_drawdown_m=5, single_well_capacity_m3_d=300)
    pit_water.confined_depressurization(params)
    with pytest.raises(EngineeringCalcError):
        pit_water.confined_depressurization(dict(params, **{key: bad}))


@pytest.mark.parametrize("u,expected", [(0.05, 2.467898488509974), (1, 0.2193839343955203), (2, 0.0489005107080611)])
def test_theis_well_function(u, expected):
    result = pit_water.theis_drawdown(dict(pumping_rate_m3_d=1, transmissivity_m2_d=1, storage_coeff=0.25,
                                          distance_m=4, elapsed_time_d=1/u, target_drawdown_m=0.01))
    assert result.results["W_u"] == pytest.approx(expected, abs=1e-13)
    assert result.passed == (u < 2)


def test_column_timber_modulus_controls_only_rib_deflection():
    params = dict(pouring_speed_m_h=2, temperature_C=25, pouring_height_m=3, column_width_m=0.6,
                  column_height_m=3, rib_spacing_m=0.2, rib_spec="50x100", hoop_spec="[10",
                  hoop_spacing_m=0.5, tie_spec="M14")
    a, b = [registry.run_calculation("safety.formwork_column", dict(params, timber_E_MPa=e)).results
            for e in (5000, 10000)]
    assert a["deflection_rib_mm"] == pytest.approx(2*b["deflection_rib_mm"])
    assert a["deflection_panel_mm"] == b["deflection_panel_mm"]


def test_platform_cannot_override_larger_pull():
    params = dict(section_spec="I20a", cantilever_length_m=1.5, anchor_length_m=2, platform_load_kN_per_m2=5,
                  platform_width_m=2, sub_beam_spacing_m=0.8, sub_beam_load_kN_per_m=4, rope_diameter_mm=18,
                  rope_angle_deg=60, ring_diameter_mm=20, ring_load_kN=20, anchor_load_kN=0.1)
    result = registry.run_calculation("safety.unloading_platform", params)
    assert result.results["anchor_demand_kN"] == result.results["N_pull_kN"] > 0.1
    assert result.results["professional_review_required"]


@pytest.mark.parametrize("field", ["joint_water_pressure_kPa", "joint_seal_capacity_kPa"])
def test_missing_joint_field_is_named(field):
    params = _secant_base()
    params[field] = None
    with pytest.raises(EngineeringCalcError) as exc:
        pit_support.stacked(params)
    assert exc.value.code == "pending_verification"
    assert exc.value.details["param"] == field


def test_anchor_derived_free_length_and_invalid_total():
    params = dict(anchor_length_m=20, bond_length_m=8, grout_diameter_mm=150, bond_strength_kPa=120,
                  design_tensile_kN=300, strand_area_mm2=800, strand_strength_MPa=1320, locking_load_kN=200)
    result = pit_ground.prestressed_anchor(params)
    assert result.results["free_length_m"] == 12
    assert result.results["free_length_derived"]
    for invalid in (20, 21):
        with pytest.raises(EngineeringCalcError, match="自由段"):
            pit_ground.prestressed_anchor(dict(params, bond_length_m=invalid))


def test_index_rejects_registered_unrelated_calculation():
    record = dict(calc_id="safety.scaffold_bowl", stage="stage", source_ref="synthetic")
    result = pit_integration.pit_integration_index(dict(calc_records=[record], drawing_class="plan_sketch",
                                                       is_construction_drawing=False, resource_plan_source="synthetic"))
    assert not result.passed
    assert result.results["out_of_scope_calc_ids"] == ["safety.scaffold_bowl"]
    assert not result.results["unregistered_calc_ids"]


def test_confined_heave_missing_spacing_and_ambiguous_drawdown():
    params = dict(confined_head_m=6, soil_layers=[dict(thickness_m=4, unit_weight_kN_m3=19)])
    result = registry.run_calculation("safety.confined_water_heave", params)
    assert not result.results["spacing_checked"] and result.results["well_spacing_m"] is None
    with pytest.raises(EngineeringCalcError, match="well_spacing_m"):
        registry.run_calculation("safety.confined_water_heave", dict(params, allowable_spacing_m=10))
    result = registry.run_calculation("safety.confined_water_heave", dict(params, drawdown_required_m=3))
    assert not result.passed
    assert "drawdown_required_as_available_unverified" in result.results["pending_items"]


def test_conflicting_head_sources_and_missing_safety_limit():
    params = dict(soil_layers=[dict(thickness_m=4, unit_weight_kN_m3=19)],
                  stages=[dict(remaining_cover_m=3)], confined_head_m=5)
    with pytest.raises(EngineeringCalcError, match="承压水头来源重复"):
        pit_water.heave_staged(dict(params, confined_head_height_m=2))
    with pytest.raises(EngineeringCalcError, match="required_K"):
        pit_water.piping_critical_gradient(dict(hydraulic_gradient=1, solids_specific_gravity=2.6,
                                                 void_ratio=1, required_K=None))


def test_hoist_foundation_rejects_inactive_parameters():
    params = dict(machine_weight_kN=150, foundation_length_m=3.5, foundation_width_m=3,
                  foundation_thickness_mm=400, um_mm=5200)
    with pytest.raises(EngineeringCalcError, match="slab_capacity_kPa"):
        registry.run_calculation("safety.hoist_foundation", dict(params, slab_capacity_kPa=30))
    with pytest.raises(EngineeringCalcError, match="soil_capacity_kPa"):
        registry.run_calculation("safety.hoist_foundation", dict(params, on_basement_roof=True, soil_capacity_kPa=30))
