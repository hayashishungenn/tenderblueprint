"""P2 状态契约、来源门禁与原子输出回归（软件契约，不是工程验算）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from tenderblueprint.engineering.calc import safety_standard as ss
from tenderblueprint.engineering.calc.base import (
    CalcResult, CheckItem, EngineeringCalcError, canonical_status, check_ge, check_le,
    ratio_or_fail,
)
from tenderblueprint.engineering.calc.drawings import (
    _effective_status, build_drawing_spec, render_drawing_svg, render_svg_to_png, write_drawing,
)
from tenderblueprint.engineering.calc.registry import run_calculation
from tenderblueprint.engineering.calc.report import (
    _fmt, render_calc_markdown, render_calc_typst,
)
from tenderblueprint.schema import load_registry_data, validate_document, _load_registry


def _good_result(**kw):
    args = dict(calc_id="safety.demo", discipline="safety", title="t",
                standard_refs=["GB 55023-2022"], assumptions=["synthetic"],
                params={"x": 1}, results={"v": 1.0},
                checks=[CheckItem("a", 1.0, 2.0, "kN", 0.5, True)])
    args.update(kw)
    return CalcResult(**args)


@pytest.mark.parametrize("key,value", [
    ("review_status", None), ("delivery_status", None), ("output_status", None),
    ("review_status", " trial_only_pending_professional_review "),
    ("construction_use_allowed", True), ("professional_review_required", False),
    ("final_conclusion_allowed", True),
])
def test_explicit_invalid_status_is_not_defaulted(key, value):
    r = _good_result(results={key: value})
    assert r.passed is False
    with pytest.raises(EngineeringCalcError) as exc:
        r.to_dict()
    assert exc.value.code == f"invalid_{key}"
    payload = _good_result().to_dict()
    payload["results"][key] = value
    assert canonical_status(payload)["status"] == "invalid"
    assert validate_document(payload, "engineering_calc_result")


def test_pending_delivery_without_items():
    d = _good_result(results={"delivery_status": "pending_professional_review"}).to_dict()
    assert d["passed"] is False and d["results"]["output_status"] == "pending"
    assert canonical_status(d)["pending_reasons"] == ["pending_professional_review"]


def test_post_commit_cleanup_cannot_undo_publication(tmp_path, monkeypatch):
    from tenderblueprint.engineering.calc.drawings import _commit_files_transaction, _stage_text

    paths = [tmp_path / "first", tmp_path / "second"]
    for path in paths:
        path.write_bytes(b"before")
    unlink = Path.unlink

    def deny_second_backup(path, *args, **kwargs):
        if path.name.startswith(".second.bak."):
            raise PermissionError("backup locked")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", deny_second_backup)
        _commit_files_transaction([(path, _stage_text(path, "after")) for path in paths])
    assert [path.read_bytes() for path in paths] == [b"after", b"after"]


def test_check_ge_actual_zero_no_fake_utilization_or_note_conflict():
    ci = check_ge("zero", 0.0, 0.0, "-")
    d = ci.to_dict()
    assert d["actual"] == 0.0 and d["limit"] == 0.0
    assert d["utilization"] is None and d["passed"] is False and d["note"]
    payload = {"calc_id": "x", "discipline": "s", "title": "t", "standard_refs": ["GB"],
               "assumptions": ["a"], "params": {}, "results": {}, "checks": [d], "passed": False}
    assert canonical_status(payload)["status"] == "fail"
    assert validate_document(payload, "engineering_calc_result") == []
    # 正值为上限隐含非负时仍正常；负数/负限值拒绝
    assert check_ge("pos", 2.0, 1.0, "kN").passed is True
    assert check_ge("negactual", -1.0, 0.0, "kN").passed is False
    with pytest.raises(EngineeringCalcError) as ei:
        check_ge("neglimit", 1.0, -1.0, "kN")
    assert ei.value.code == "negative_limit"
    with pytest.raises(EngineeringCalcError) as ei2:
        check_le("neglimit", 1.0, -1.0, "kN")
    assert ei2.value.code == "negative_limit"


def test_huge_int_and_ratio_overflow_are_classified_not_raw_overflow():
    payload = {"calc_id": "x", "discipline": "s", "title": "t", "standard_refs": ["GB"],
               "assumptions": [], "params": {}, "results": {},
               "checks": [{"name": "c", "actual": 10**400, "limit": 1, "unit": "", "utilization": 1, "passed": True}],
               "passed": True}
    st = canonical_status(payload)
    assert st["status"] == "invalid" and any("non_finite" in x for x in st["invalid_reasons"])
    with pytest.raises(EngineeringCalcError) as ei:
        _good_result(params={"huge": 10**400}).to_dict()
    assert ei.value.code == "non_finite_result"
    with pytest.raises(EngineeringCalcError) as ei2:
        ratio_or_fail(1e308, 1e-308, "溢出")
    assert ei2.value.code == "non_finite_result"


def test_checkitem_strict_bool_and_note_contract():
    with pytest.raises(EngineeringCalcError) as ei:
        CheckItem("c", 1, 2, "", 0.5, "false").to_dict()  # type: ignore[arg-type]
    assert ei.value.code == "invalid_check_item"
    with pytest.raises(EngineeringCalcError):
        CheckItem("c", 1, 2, "", 0.5, True, "note").to_dict()
    with pytest.raises(EngineeringCalcError):
        CheckItem("c", 1, 2, "", None, False, "").to_dict()
    assert CheckItem("c", 0, 0, "", None, False, "不可计算").to_dict()["utilization"] is None


@pytest.mark.parametrize("res", [
    {"delivery_status": "blocked_unverified_model"},
    {"delivery_status": " blocked "},
    {"review_status": "blocked"},
])
def test_blocked_status_not_downgraded_or_whitespace_washed(res):
    r = CalcResult("x", "s", "t", ["GB"], ["a"], {}, res, [CheckItem("c", 1, 2, "", 0.5, True)])
    d = r.to_dict()
    assert d["passed"] is False and d["results"]["output_status"] == "blocked"
    assert d["results"]["review_status"] == "blocked_unverified_model"
    assert d["results"]["delivery_status"] == "blocked_unverified_model"
    assert d["results"]["blocked_reasons"]
    assert r.passed is False


@pytest.mark.parametrize("res", [{"blocked_reasons": None}, {"blocked_reasons": []}, {"blocked_reasons": "x"}])
def test_invalid_blocked_records_rejected(res):
    r = CalcResult("x", "s", "t", ["GB"], ["a"], {}, res, [CheckItem("c", 1, 2, "", 0.5, True)])
    with pytest.raises(EngineeringCalcError) as ei:
        r.to_dict()
    assert ei.value.code == "invalid_blocked_reasons"
    assert r.passed is False


def test_calcresult_strict_types_and_status_overrides():
    for bad in ("reason", [None], [123]):
        r = CalcResult("x", "s", "t", ["GB"], ["a"], {}, {}, [CheckItem("c", 1, 2, "", 0.5, True)], bad)  # type: ignore[arg-type]
        with pytest.raises(EngineeringCalcError) as ei:
            r.to_dict()
        assert ei.value.code == "invalid_blocked_reasons"
    for bad_pending in ("pending", False, 1, {"x": 1}):
        r = CalcResult("x", "s", "t", ["GB"], ["a"], {}, {"pending_items": bad_pending}, [CheckItem("c", 1, 2, "", 0.5, True)])
        with pytest.raises(EngineeringCalcError) as ei:
            r.to_dict()
        assert ei.value.code == "invalid_pending_items"
    for key, bad in (("results", []), ("params", [])):
        kw = {key: bad}
        r = CalcResult("x", "s", "t", ["GB"], ["a"], **kw, checks=[CheckItem("c", 1, 2, "", 0.5, True)])
        with pytest.raises(EngineeringCalcError):
            r.to_dict()
    # 未阻断时 unknown/approved/final 状态拒绝
    with pytest.raises(EngineeringCalcError) as ei:
        _good_result(results={"delivery_status": "final"}).to_dict()
    assert ei.value.code == "invalid_delivery_status"
    with pytest.raises(EngineeringCalcError) as ei2:
        _good_result(results={"review_status": "approved"}).to_dict()
    assert ei2.value.code == "invalid_review_status"
    # caller 提供的 output_status 与实际不符拒绝
    with pytest.raises(EngineeringCalcError) as ei3:
        _good_result(results={"output_status": "fail"}).to_dict()
    assert ei3.value.code == "invalid_output_status"
    # 阻断 + 越权最终标记：阻断保留、终态强制 false
    d = _good_result(results={"blocked_reasons": ["x"], "review_status": "approved",
                              "delivery_status": "final", "final_conclusion_allowed": True}).to_dict()
    assert d["passed"] is False and d["results"]["output_status"] == "blocked"
    assert d["results"]["delivery_status"] == "blocked_unverified_model"
    assert d["results"]["final_conclusion_allowed"] is False
    assert d["results"]["construction_use_allowed"] is False
    assert d["results"]["professional_review_required"] is True


def test_report_non_object_precision_complex_cycle_and_paths():
    for bad in (None, [], "bad"):
        md = render_calc_markdown(bad)
        typ = render_calc_typst(bad)
        assert "结果不是对象" in md and "结果不是对象" in typ
    class BadTD:
        to_dict = ["not", "callable"]
    assert "结果不是对象" in render_calc_markdown(BadTD())
    # 数值精度: 1.0004 与 1.0000 必须可区分
    assert _fmt(1.0004) != _fmt(1.0)
    # 复杂数非有限与循环结构不崩溃且显式失效
    assert "非有限/失效" in render_calc_markdown({"calc_id": "x", "results": {"z": complex(float("nan"), 1)}})
    cyc: list = []
    cyc.append(cyc)
    d = {"calc_id": "x", "results": {"c": cyc}}
    st = canonical_status({**_base_payload(), "results": {"c": cyc}})
    assert st["status"] == "invalid" and any("cyclic" in x for x in st["invalid_reasons"])
    assert "循环" in render_calc_markdown(d) or "非法" in render_calc_markdown(d)
    # Windows 路径在 Markdown 行内代码中不双写反斜杠
    d = _good_result().to_dict()
    md = render_calc_markdown(d, figures=[{"svg": r"C:\tmp\a.svg", "png": r"C:\tmp\a.png"}])
    assert r"C:\tmp\a.svg" in md and r"C:\\tmp\a.svg" not in md
    assert render_calc_markdown(d, figures=object())  # 非可迭代 figures 不崩溃


def _base_payload():
    return {"calc_id": "x", "discipline": "s", "title": "t", "standard_refs": ["GB"],
            "assumptions": ["a"], "params": {}, "results": {},
            "checks": [{"name": "a", "actual": 1.0, "limit": 2.0, "unit": "-", "utilization": 0.5, "passed": True}],
            "passed": True}


def test_drawing_status_consistency_binding_and_atomic_rollback(tmp_path, monkeypatch):
    p = {"height_m": 8, "step_m": 1.8, "longitudinal_spacing_m": 1.5, "transverse_spacing_m": 1.0,
         "tube_spec": "P48.3x3.6", "vertical_load_kN_per_m2": 2.0, "wind_pressure_kPa": 0.3,
         "gk_kN_per_m": 0.35, "tie_spacing_m": 3.6, "foundation_capacity_kPa": 300}
    r = run_calculation("safety.scaffold_fastener", p)
    spec = build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_elevation", result=r)
    # write_drawing(spec, None)：SVG 与持久化 spec 同步为 unverified/blocked，不再残留 screening_pass
    sp_svg, sp_spec = tmp_path / "u.svg", tmp_path / "u.json"
    outd = write_drawing(spec, None, svg_path=sp_svg, spec_path=sp_spec)
    svg = sp_svg.read_text(encoding="utf-8")
    persisted = json.loads(sp_spec.read_text(encoding="utf-8"))
    assert outd["layout_issues"] == []
    assert "未绑定计算结果" in svg and "screening_pass" not in svg
    assert persisted["_output_status"] == "unverified" and persisted["_result_passed"] is False
    assert persisted["_delivery_blocked"] is True
    assert persisted["calc_result_hash"] == ""
    altered = r.to_dict()
    altered["assumptions"].append("changed")
    with pytest.raises(ValueError, match="calc_result_hash"):
        render_drawing_svg(spec, altered)
    with pytest.raises(ValueError, match="invalid_drawing_flags"):
        render_drawing_svg({**spec, "construction_drawing": True}, r)
    with pytest.raises(RuntimeError, match="多个输出"):
        write_drawing(spec, r, svg_path=sp_spec, spec_path=sp_spec)
    assert json.loads(sp_spec.read_text(encoding="utf-8")) == persisted
    # params 与 result 不一致拒绝
    r2 = run_calculation("safety.scaffold_fastener", {**p, "height_m": 24, "tie_spacing_m": 3.0})
    with pytest.raises(ValueError, match="params"):
        build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_elevation", result=r2)
    # geometry/input_hash 篡改拒绝
    sp = build_drawing_spec("safety.scaffold_fastener", p, "scaffold_fastener_elevation", result=r)
    with pytest.raises(ValueError, match="input_hash"):
        render_drawing_svg({**sp, "params": {**sp["params"], "height_m": 9}}, r)
    bad_geo = {**sp, "geometry": {"height_m": -1}}
    # input_hash 也随之不匹配；两种拒绝均可接受但必须 ValueError
    with pytest.raises(ValueError):
        render_drawing_svg(bad_geo, r)
    # PNG 子像素/溢出在浏览器前校验
    with pytest.raises(ValueError, match="invalid_png_size"):
        render_svg_to_png(tmp_path / "none.svg", tmp_path / "x.png", width=1, height=1, scale=0.5)
    with pytest.raises(ValueError, match="invalid_png_size"):
        render_svg_to_png(tmp_path / "none.svg", tmp_path / "x.png", width=1e308, height=700, scale=2.0)
    # 原子回滚：第二目标替换失败时，第一目标保持旧内容
    target_json = tmp_path / "out.json"; target_md = tmp_path / "out.md"
    target_json.write_text("OLDJSON", encoding="utf-8")
    target_md.write_text("OLDMD", encoding="utf-8")
    import tenderblueprint.engineering.calc.drawings as dw
    real_replace = os.replace
    calls = {"n": 0}
    def flaky_replace(src, dst):
        if str(dst).endswith("out.md"):
            raise OSError("simulated replace failure")
        return real_replace(src, dst)
    monkeypatch.setattr(dw.os, "replace", flaky_replace)
    staged = []
    try:
        from tenderblueprint.engineering.calc.drawings import _commit_files_transaction, _stage_text
        staged = [(target_json, _stage_text(target_json, "NEWJSON")), (target_md, _stage_text(target_md, "NEWMD"))]
        with pytest.raises(RuntimeError, match="drawing_atomic_commit_failed"):
            _commit_files_transaction(staged)
    finally:
        for _t, tp in staged:
            tp.unlink(missing_ok=True)
    assert target_json.read_text(encoding="utf-8") == "OLDJSON"
    assert target_md.read_text(encoding="utf-8") == "OLDMD"
    assert not list(tmp_path.glob("*.bak.*"))


def test_safety_standard_domains_immutability_and_review_fields():
    with pytest.raises(EngineeringCalcError) as ei:
        ss.phi_jgj231_q355(float("nan"))
    assert ei.value.code == "non_finite_param"
    for bad in (float("inf"), float("-inf")):
        with pytest.raises(EngineeringCalcError) as e2:
            ss.phi_jgj231_q355(bad)
        assert e2.value.code == "non_finite_param"
    for bad in (-1.0, 250.1):
        with pytest.raises(EngineeringCalcError) as e3:
            ss.phi_jgj231_q355(bad)
        assert e3.value.code == "param_out_of_range"
    assert isinstance(ss.Q355_PHI_TABLE, tuple) and len(ss.Q355_PHI_TABLE) == 251
    assert all(b <= a + 1e-12 for a, b in zip(ss.Q355_PHI_TABLE, ss.Q355_PHI_TABLE[1:]))
    assert ss.phi_jgj231_q355(0) == 1.0 and ss.phi_jgj231_q355(250) == ss.Q355_PHI_TABLE[250]
    with pytest.raises(EngineeringCalcError):
        ss.wind_load_kPa(float("nan"))
    with pytest.raises(EngineeringCalcError):
        ss.wind_load_kPa(-1.0)
    with pytest.raises(EngineeringCalcError):
        ss.min_live_load_kPa("not-a-usage")
    with pytest.raises(EngineeringCalcError):
        ss.review_fields(False, "pending")
    legacy = ss.review_fields(False, [])
    assert legacy["review_notes"] == ["standard_mode_not_enabled_screening_only"]
    std = ss.review_fields(True, ["standard_mode_not_enabled", "phi_pending"])
    assert std.get("review_notes") is None and std["pending_items"] == ["phi_pending"]


def test_pit_integration_coverage_only_validated_calls_and_pending_flags():
    from tenderblueprint.engineering.calc.pit_integration import _claim_pending, _pending_flags, _result_signature_matches
    contract = {
        "soil_layers": [{"thickness_m": 5, "unit_weight_kN_m3": 18}],
        "soil_source": "synthetic", "soil_verified": True,
        "groundwater_depth_m": 5, "groundwater_source": "synthetic", "groundwater_verified": True,
        "surcharge_kPa": 0, "surcharge_source": "synthetic", "surcharge_verified": True,
        "adjacent_conditions": ["building"], "adjacent_source": "synthetic", "adjacent_verified": True,
        "redline_clearance_m": 5, "redline_source": "synthetic", "redline_verified": True,
        "construction_stages": [{"name": "s1", "excavation_depth_m": 5, "support_state": "strut", "water_state": "dry"}],
    }
    slope_p = {"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
               "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 0}
    slope = run_calculation("safety.slope_stability", slope_p).to_dict()
    slope_call = {"calc_id": "safety.slope_stability", "params": slope_p, "results": slope["results"],
                  "checks": slope["checks"], "passed": slope["passed"]}
    # 失败/被篡改的支撑调用不得计入 support 族覆盖
    st_p = {"design_pressure_kPa": 20, "horizontal_spacing_m": 4, "vertical_spacing_m": 2,
            "section_spec": "HW200x200", "strut_length_m": 10, "lateral_support_spacing_m": 3,
            "temperature_change_C": 10, "prestress_force_kN": 100}
    st = run_calculation("safety.pit_support_steel_strut", st_p).to_dict()
    bad_support = {"calc_id": "safety.pit_support_steel_strut", "params": st_p,
                   "results": st["results"], "checks": st["checks"], "passed": False}
    q = {"required_stages": ["s1"], "contract_params": contract,
         "schemes": [{"scheme_id": "X", "quantity_m3": 1, "duration_d": 1, "construction_condition": "ok",
                      "stage_calls": {"s1": [slope_call, bad_support]}}]}
    r = run_calculation("safety.pit_integration_sieving", q)
    row = r.results["scheme_rows"][0]
    assert r.results["feasible_scheme_ids"] == []
    assert row["stage_families"]["s1"] == ["ground"]
    assert "support" not in row["check_families"]
    assert any("support" in x for x in row["reject_reasons"])
    # 畸形 results / blocked 记录 / 缺 params 签名
    assert _claim_pending({"results": None})
    assert _claim_pending({"results": []})
    assert "results非法" in _pending_flags(None)  # type: ignore[arg-type]
    assert _pending_flags({"blocked_reasons": ["x"]})
    assert _pending_flags({"blocked_reasons": []})
    actual = run_calculation("safety.slope_stability", slope_p).to_dict()
    claimed = json.loads(json.dumps(actual)); claimed.pop("params")
    assert _result_signature_matches(claimed, actual) is False


def test_cli_transaction_preserves_old_outputs_on_failure(tmp_path, capsys, monkeypatch):
    from tenderblueprint.cli import main
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"slope_height_m": 5, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18,
                             "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}), encoding="utf-8")
    out_json = tmp_path / "r.json"; out_md = tmp_path / "r.md"
    out_json.write_text("OLDJSON", encoding="utf-8")
    out_md.write_text("OLDMD", encoding="utf-8")
    # out_md 指向目录使提交失败；r.json 旧内容必须保留
    out_md.unlink(); out_md.mkdir()
    rc = main(["calc", "--id", "safety.slope_stability", "--input", str(p),
               "--out-json", str(out_json), "--out-md", str(out_md), "--json"])
    err = json.loads(capsys.readouterr().out)
    assert rc == 1 and err["ok"] is False and err["code"] == "calc_output_write_failed"
    assert out_json.read_text(encoding="utf-8") == "OLDJSON"
    assert out_md.is_dir()
    # NaN 输入严格拒绝
    bad = tmp_path / "bad.json"
    bad.write_text('{"slope_height_m": NaN, "slope_ratio_hv": 1.5, "soil_unit_weight_kN_m3": 18, "cohesion_kPa": 15, "friction_deg": 20, "surcharge_kPa": 10}', encoding="utf-8")
    rc2 = main(["calc", "--id", "safety.slope_stability", "--input", str(bad), "--json"])
    e2 = json.loads(capsys.readouterr().out)
    assert rc2 == 1 and e2["code"] == "non_finite_param"


def test_schema_robustness_and_io_errors(tmp_path):
    # 非法 checks name 不得让语义校验崩溃
    bad = {**_base_payload()}
    bad["checks"] = [{"name": ["bad"], "actual": 1, "limit": 2, "unit": "", "utilization": 0.5, "passed": True}]
    errs = validate_document(bad, "engineering_calc_result")
    assert isinstance(errs, list) and errs
    # 非 UTF-8 登记文件 -> RegistryError，布满错误时带 total/truncated
    bad_utf = tmp_path / "gbk.json"
    bad_utf.write_bytes("测试".encode("gbk"))
    with pytest.raises(Exception) as ei:
        load_registry_data(bad_utf, "project_state")
    assert getattr(ei.value, "code", None) == "invalid_encoding"
    data_err = tmp_path / "many.json"
    data_err.write_text(json.dumps([{} for _ in range(25)]), encoding="utf-8")
    with pytest.raises(Exception) as ei2:
        load_registry_data(data_err, "project_state")
    details = getattr(ei2.value, "details", {}) or {}
    assert details.get("total_errors", 0) >= 25 and details.get("truncated") is True and len(details.get("errors", [])) == 20
    items, err = _load_registry(bad_utf)
    assert items == [] and err and "UTF-8" in err
