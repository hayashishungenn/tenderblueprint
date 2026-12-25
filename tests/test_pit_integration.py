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
        "redline_clearance_m": 5, "redline_source": "synthetic", "redline_verified": True,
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


def _slope_params():
    return {'slope_height_m': 6, 'slope_ratio_hv': 1.5, 'soil_unit_weight_kN_m3': 18,
            'cohesion_kPa': 15, 'friction_deg': 20, 'surcharge_kPa': 10}


def _slope_fail_params():
    return {'slope_height_m': 10, 'slope_ratio_hv': 0.5, 'soil_unit_weight_kN_m3': 20,
            'cohesion_kPa': 0, 'friction_deg': 10, 'surcharge_kPa': 30}


def _real_call(cid='safety.slope_stability', params=None, stage=None):
    params = params if params is not None else _slope_params()
    real = run_calculation(cid, dict(params)).to_dict()
    call = {"calc_id": cid, "params": dict(params), "results": dict(real["results"]),
            "checks": [dict(c) for c in real["checks"]], "passed": real["passed"]}
    if stage is not None:
        call["stage"] = stage
    return call


def _contract_params():
    p = _valid_contract()
    # 水位在最大坑深以下：本合成正例为截水/干坑底口径，不触发降水覆盖门（有水工况见漏降水反例）；
    # 同步加厚至7m使水位6m仍满足契约地下水比（总厚须覆盖水位与最大开挖深度5m）
    p["groundwater_depth_m"] = 6
    p["soil_layers"] = [{"thickness_m": 2, "unit_weight_kN_m3": 18}, {"thickness_m": 5, "unit_weight_kN_m3": 19}]
    p["construction_stages"] = [
        {"name": "open", "excavation_depth_m": 2, "support_state": "none", "water_state": "dry"},
        {"name": "strut", "excavation_depth_m": 4, "support_state": "strut", "water_state": "dry"},
        {"name": "cast", "excavation_depth_m": 5, "support_state": "cast", "water_state": "dry"},
    ]
    return p


def _valid_calls():
    """同工况真实正例：open 用 2m 边坡、strut 用钢撑、cast 用回筑装拆围檩（深度逐工况绑定）。"""
    return {
        "open": _real_call(params={**_slope_params(), 'slope_height_m': 2}),
        "strut": _real_call(cid='safety.pit_support_steel_strut',
                            params={'design_pressure_kPa': 20, 'horizontal_spacing_m': 4, 'vertical_spacing_m': 2,
                                    'section_spec': 'HW200x200', 'strut_length_m': 10, 'lateral_support_spacing_m': 3,
                                    'temperature_change_C': 10, 'prestress_force_kN': 100}),
        "cast": _real_call(cid='safety.pit_support_strut_assembly',
                           params={'strut_type': 'steel_waler', 'support_model': 'simply_supported', 'span_m': 8,
                                   'line_load_kN_m': 10, 'section_spec': 'I36a', 'support_level_depth_m': 3,
                                   'stages': [{'excavation_depth_m': 3, 'strut_status': 'installed',
                                               'bottom_slab_cast': False, 'permanent_strength_reached': False},
                                              {'excavation_depth_m': 5, 'strut_status': 'removed',
                                               'bottom_slab_cast': True, 'permanent_strength_reached': True}]}),
    }


def _base_sieve(schemes, contract=True):
    q = {"required_stages": ["open", "strut", "cast"], "schemes": schemes}
    if contract:
        q["contract_params"] = _contract_params()
    return q


def test_sieving_hard_constraints_first():
    # 正例用同工况真实组合：深度逐工况绑定、支撑工况用支撑族，不得单项冒充
    vc = _valid_calls()
    q = _base_sieve([
        {"scheme_id": "A", "quantity_m3": 100, "duration_d": 10, "construction_condition": "ok",
         "stage_calls": vc},
        {"scheme_id": "B", "quantity_m3": 80, "duration_d": 9, "construction_condition": "ok",
         "stage_calls": {"open": _real_call(params={**_slope_params(), 'slope_height_m': 2}),
                         "strut": _real_call(cid='safety.pit_support_steel_strut',
                                             params={'design_pressure_kPa': 200, 'horizontal_spacing_m': 8, 'vertical_spacing_m': 3,
                                                     'section_spec': 'I36a', 'strut_length_m': 8, 'lateral_support_spacing_m': 8,
                                                     'temperature_change_C': 10, 'prestress_force_kN': 0}),
                         "cast": _valid_calls()["cast"]}},
        {"scheme_id": "C", "quantity_m3": 90, "duration_d": 8,
         "stage_calls": {"open": vc["open"], "strut": vc["strut"]}},
    ])
    r = run_calculation("safety.pit_integration_sieving", q)
    assert r.passed is True
    assert r.results["feasible_scheme_ids"] == ["A"]
    assert r.results["ranked_scheme_ids"] == ["A"]
    rows = {x["scheme_id"]: x for x in r.results["scheme_rows"]}
    assert rows["B"]["feasible"] is False and any("checks" in s and "未通过" in s for s in rows["B"]["reject_reasons"])
    assert rows["C"]["feasible"] is False and any("无实调记录" in s for s in rows["C"]["reject_reasons"])
    assert rows["C"]["missing_dimensions"] and "施工条件" in rows["C"]["missing_dimensions"]
    # 未注册 calc_id 淘汰（结构门先于注册门：给完整两袋形状仍须注册）
    q2 = _base_sieve([{"scheme_id": "A", "quantity_m3": 100, "duration_d": 10, "construction_condition": "ok",
                       "stage_calls": {s: {**_real_call(), "calc_id": "safety.nonexistent"} for s in ("open", "strut", "cast")}}])
    r2 = run_calculation("safety.pit_integration_sieving", q2)
    assert r2.results["feasible_scheme_ids"] == []


def test_sieving_fake_matrix_F1_F8_P1():
    """adf F1–F8 + P1 矩阵：伪造/待核/空checks一律不可行，完整真实形状P1可行（R4）。"""
    def scheme(cid_calls):
        return _base_sieve([{"scheme_id": "X", "quantity_m3": 1, "duration_d": 1,
                             "construction_condition": "ok", "stage_calls": cid_calls}])

    def one(call):
        vc = _valid_calls()
        return scheme({"open": call, "strut": vc["strut"], "cast": vc["cast"]})

    def feas(q):
        return run_calculation("safety.pit_integration_sieving", q).results["feasible_scheme_ids"]

    real = _real_call(params={**_slope_params(), 'slope_height_m': 2})
    # F1 裸 passed+cid
    assert feas(one({"calc_id": "safety.slope_stability", "passed": True})) == []
    # F2 有 results 无 checks
    assert feas(one({"calc_id": "safety.slope_stability", "passed": True, "results": dict(real["results"])})) == []
    # F3 pending 非空 + contract_ready=False + sieving 自递归
    bad = _real_call()
    bad["results"] = {**bad["results"], "pending_items": ["x"], "contract_ready": False}
    assert feas(one(bad)) == []
    assert feas(one({**_real_call(), "calc_id": "safety.pit_integration_sieving", "params": _slope_params()})) == []
    # F4/F5 对照保持不可行：passed=1 / 'true'（bool 混淆不得经 True==1 通过）
    for v in (1, "true"):
        c = _real_call(params={**_slope_params(), 'slope_height_m': 2}); c["passed"] = v
        assert feas(one(c)) == []
    # F6 checks 全失败但 passed 谎报 True（以 checks 为准）
    c6 = _real_call(); c6["checks"] = [{**c6["checks"][0], "passed": False}]; c6["passed"] = True
    assert feas(one(c6)) == []
    # F7 checks 空列表
    c7 = _real_call(); c7["checks"] = []
    assert feas(one(c7)) == []
    # F8 width_ratio_pending / pending_items 待核（水泥土墙真实形状）
    wall = run_calculation('safety.pit_ground_cement_soil_wall',
                           {'excavation_depth_m': 4, 'wall_width_m': 1.0, 'cement_soil_strength_MPa': 1.5,
                            'layers': [{'thickness_m': 5, 'unit_weight_kN_m3': 18, 'cohesion_kPa': 10, 'friction_deg': 20}],
                            'water_depth_m': 5}).to_dict()
    assert wall["results"]["width_ratio_pending"] is True and wall["passed"] is False
    assert "cement_soil_wall_full_stability_not_implemented" in (wall["results"].get("pending_items") or [])
    c8 = {"calc_id": wall["calc_id"], "params": wall["params"], "results": dict(wall["results"]),
          "checks": [dict(c) for c in wall["checks"]], "passed": True}
    assert feas(one(c8)) == []
    c8b = _real_call(); c8b["results"] = {**c8b["results"], "pending_items": ["待核"]}
    assert feas(one(c8b)) == []
    # P1 完整真实形状可行（深度与 open 2m 绑定）
    assert feas(one(_real_call(params={**_slope_params(), 'slope_height_m': 2}))) == ["X"]
    # 空 pending_items / False 标志不误杀（R2 注）：但 results 多键与实调不一致仍须淘汰（签名严格）
    c9 = _real_call(); c9["results"] = {**c9["results"], "pending_items": [], "width_ratio_pending": False}
    assert feas(one(c9)) == []
    # bool/数值混淆、NaN/Infinity 声称一律与实调不一致
    for mut in (
        lambda c: c["results"].update(Ks=True),
        lambda c: c["results"].update(Ks=float("nan")),
        lambda c: c["results"].update(Ks=float("inf")),
        lambda c: c["checks"][0].update(actual=float("nan")),
        lambda c: c["checks"][0].update(passed=1),
    ):
        ctx = _real_call(); mut(ctx)
        assert feas(one(ctx)) == []


def test_sieving_wrong_discipline_and_stage_and_tamper():
    def feas(calls):
        return run_calculation("safety.pit_integration_sieving",
                                _base_sieve([{"scheme_id": "X", "quantity_m3": 1, "duration_d": 1,
                                              "construction_condition": "ok", "stage_calls": calls}])
                                ).results["feasible_scheme_ids"]

    _VC = _valid_calls()
    # 错专业：非基坑已注册 ID（暖通）
    hv = run_calculation('hvac.duct_hydraulics',
                         {'airflow_m3_h': 1000, 'duct_width_mm': 400, 'duct_height_mm': 300, 'duct_length_m': 10}).to_dict()
    hv_call = {"calc_id": hv["calc_id"], "params": hv["params"], "results": dict(hv["results"]),
               "checks": [dict(c) for c in hv["checks"]], "passed": hv["passed"]}
    assert feas({"open": hv_call, "strut": _VC["strut"], "cast": _VC["cast"]}) == []
    # 错工况：stage 与键不一致
    assert feas({"open": _real_call(params={**_slope_params(), 'slope_height_m': 2}, stage="strut"),
                 "strut": _VC["strut"], "cast": _VC["cast"]}) == []
    # 篡改签名：results 与实调不一致（open 深度绑定 2m）
    tam = _real_call(params={**_slope_params(), 'slope_height_m': 2}); tam["results"] = {**tam["results"], "Ks": 999.0}
    assert feas({"open": tam, "strut": _VC["strut"], "cast": _VC["cast"]}) == []
    # 错深度：坡高 6m 冒充 open 2m 工况
    wrong_d = _real_call(params={**_slope_params(), 'slope_height_m': 6})
    assert feas({"open": wrong_d, "strut": _VC["strut"], "cast": _VC["cast"]}) == []
    # 支撑错用：strut 工况仍用边坡（深度不合且缺 support 族覆盖）
    assert feas({"open": _VC["open"], "strut": _real_call(params={**_slope_params(), 'slope_height_m': 4}),
                 "cast": _VC["cast"]}) == []
    # 逐工况错位：open 放支撑、strut 放边坡（并集有support也须淘汰）
    assert feas({"open": _VC["strut"], "strut": _real_call(params={**_slope_params(), 'slope_height_m': 4}),
                 "cast": _VC["cast"]}) == []
    # 支撑标高深度非开挖深度：strut_assembly 的 support_level_depth_m<工况深度不按错深度淘汰（单项待核另计）
    waler = _real_call(cid='safety.pit_support_strut_assembly',
                       params={'strut_type': 'steel_waler', 'support_model': 'simply_supported', 'span_m': 8,
                               'line_load_kN_m': 40, 'section_spec': 'I36a', 'support_level_depth_m': 3,
                               'stages': [{'excavation_depth_m': 4, 'strut_status': 'installed',
                                           'bottom_slab_cast': False, 'permanent_strength_reached': False}]})
    # 仅验证深度门不误杀：该调用放入 strut 后因其他门（覆盖/ pending）可能待核，但不得以错深度淘汰
    r_waler = run_calculation("safety.pit_integration_sieving",
                              _base_sieve([{"scheme_id": "W2", "quantity_m3": 1, "duration_d": 1,
                                            "construction_condition": "ok",
                                            "stage_calls": {"open": _VC["open"], "strut": waler, "cast": _VC["cast"]}}]))
    assert not any("错深度" in s for s in r_waler.results["scheme_rows"][0]["reject_reasons"])
    # 同工况双需求单调用待核：strut 工况含支撑且 water_state=dewatered 时，单钢撑不足；同工况双项可满足
    wet2 = _contract_params(); wet2["groundwater_depth_m"] = 3
    for _s in wet2["construction_stages"]:
        if _s["name"] == "strut":
            _s["water_state"] = "dewatered"
    q1 = _base_sieve([{"scheme_id": "D", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                       "stage_calls": {"open": _VC["open"], "strut": _VC["strut"], "cast": _VC["cast"]}}])
    q1["contract_params"] = wet2
    assert run_calculation("safety.pit_integration_sieving", q1).results["feasible_scheme_ids"] == []
    sump = _real_call(cid='safety.pit_water_sump_inflow',
                      params={'catchment_area_m2': 1000, 'rainfall_intensity_m_d': 0.05,
                              'channel_bottom_width_m': 0.5, 'channel_side_slope': 1,
                              'channel_depth_m': 0.5, 'channel_length_m': 50})
    q2 = _base_sieve([{"scheme_id": "D", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                       "stage_calls": {"open": _VC["open"], "strut": [_VC["strut"], sump],
                                       "cast": [_VC["cast"], _real_call(cid='safety.pit_water_sump_inflow',
                                                    params={'catchment_area_m2': 1200, 'rainfall_intensity_m_d': 0.05,
                                                            'channel_bottom_width_m': 0.5, 'channel_side_slope': 1,
                                                            'channel_depth_m': 0.5, 'channel_length_m': 60})]}}])
    q2["contract_params"] = wet2
    r2 = run_calculation("safety.pit_integration_sieving", q2)
    assert r2.results["feasible_scheme_ids"] == ["D"]
    assert r2.results["scheme_rows"][0]["scope"] == "multi_family"
    # 同结果三贴：逐字复制同一 params 跨工况（重复签名）
    same = _real_call(params={**_slope_params(), 'slope_height_m': 2})
    assert feas({"open": same, "strut": _real_call(params={**_slope_params(), 'slope_height_m': 2}),
                 "cast": _real_call(params={**_slope_params(), 'slope_height_m': 2})}) == []
    # 编排三件套冒充（含 contract 本身）
    for cid in ("safety.pit_integration_contract", "safety.pit_integration_index"):
        c = _real_call(params={**_slope_params(), 'slope_height_m': 2}); c["calc_id"] = cid
        assert feas({"open": c, "strut": _VC["strut"], "cast": _VC["cast"]}) == []
    # 缺契约绑定：无 contract_params 时全待核不可行
    q = {"required_stages": ["open"], "schemes": [{"scheme_id": "X", "quantity_m3": 1, "duration_d": 1,
           "construction_condition": "ok", "stage_calls": {"open": _real_call()}}]}
    assert run_calculation("safety.pit_integration_sieving", q).results["feasible_scheme_ids"] == []
    # 漏降水覆盖：strut 工况 water_state=dewatered 且水位在坑深以上但无 water 族校核 → 待核（不得单项放行）
    wet = _contract_params(); wet["groundwater_depth_m"] = 3
    for _s in wet["construction_stages"]:
        if _s["name"] == "strut":
            _s["water_state"] = "dewatered"
    qw = _base_sieve([{"scheme_id": "W", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                       "stage_calls": _valid_calls()}])
    qw["contract_params"] = wet
    assert run_calculation("safety.pit_integration_sieving", qw).results["feasible_scheme_ids"] == []
    # dry+浅水位矛盾：自报 dry 不得豁免 gw<坑深（须 water 或待核）
    dry_shallow = _contract_params(); dry_shallow["groundwater_depth_m"] = 3
    qd = _base_sieve([{"scheme_id": "DS", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                       "stage_calls": _valid_calls()}])
    qd["contract_params"] = dry_shallow
    rd = run_calculation("safety.pit_integration_sieving", qd)
    assert rd.results["feasible_scheme_ids"] == []
    assert any("dry自报与浅水位矛盾" in s for s in rd.results["scheme_rows"][0]["reject_reasons"])
    # 未知状态拼错待核：支撑/水状态拼写错误不得放行
    for field, bad in (("support_state", "strtu"), ("water_state", "dewaterng")):
        badc = _contract_params()
        for _s in badc["construction_stages"]:
            if _s["name"] == "strut":
                _s[field] = bad
        qb = _base_sieve([{"scheme_id": "B1", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                           "stage_calls": _valid_calls()}])
        qb["contract_params"] = badc
        rb = run_calculation("safety.pit_integration_sieving", qb)
        assert rb.results["feasible_scheme_ids"] == []
        assert any("未知" in s and "待核" in s for s in rb.results["scheme_rows"][0]["reject_reasons"])
    # 合法 dry 深水位（W2b）：gw=5（总厚7内、>=最大坑深5）时 dry 不触发降水要求且可行
    deep = _contract_params(); deep["groundwater_depth_m"] = 5
    qdeep = _base_sieve([{"scheme_id": "DP", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                          "stage_calls": _valid_calls()}])
    qdeep["contract_params"] = deep
    assert run_calculation("safety.pit_integration_sieving", qdeep).results["feasible_scheme_ids"] == ["DP"]
    # gw 超总厚形状不可用（契约覆盖失败致 contract_verified=False，手册声明，不得冒充水门通过）
    over = _contract_params(); over["groundwater_depth_m"] = 9
    qo = _base_sieve([{"scheme_id": "OV", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                       "stage_calls": _valid_calls()}])
    qo["contract_params"] = over
    ro = run_calculation("safety.pit_integration_sieving", qo)
    assert ro.results["feasible_scheme_ids"] == [] and ro.results["contract_verified"] is False
    # 重复 scheme_id 直接拒绝（稳定码）
    dup = _base_sieve([
        {"scheme_id": "X", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok", "stage_calls": _valid_calls()},
        {"scheme_id": "X", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok", "stage_calls": _valid_calls()},
    ])
    with pytest.raises(EngineeringCalcError):
        run_calculation("safety.pit_integration_sieving", dup)


def test_sieving_no_feasible_explicit_empty():
    # 旧二字段来源口径已废止：缺 S86 契约绑定与实调一律不可行（不静默兼容为可行）
    q = {"required_stages": ["open"], "soil_source": "s", "soil_verified": True,
         "groundwater_source": "s", "groundwater_verified": True,
         "schemes": [{"scheme_id": "Z", "stage_calls": {"open": {"calc_id": "safety.slope_stability", "passed": True}}}]}
    r = run_calculation("safety.pit_integration_sieving", q)
    assert r.passed is False
    assert r.results["feasible_scheme_ids"] == [] and r.results["ranked_scheme_ids"] == []
    rows = {x["scheme_id"]: x for x in r.results["scheme_rows"]}
    assert rows["Z"]["unverified_records"]  # 旧格式自报明确记未验证，不授予可行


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
