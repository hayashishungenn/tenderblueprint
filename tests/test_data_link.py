"""S18 正衡/表格/进度/平面同源数据链路测试（设备进场延期合成演练）。

手算口径见 examples/flow-equipment-delay/README.md 与 expected.json；
本文件只新增 S18 断言，不削弱 S05/S06 既有断言（两套旧案例原样复跑在
tests/test_work_packages.py / tests/test_content_slice.py）。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tenderblueprint.planning.data_link import (
    DataLinkError,
    apply_equipment_delay,
    build_data_link,
    build_diff_report,
    find_stale_dates,
    render_site_plan,
    validate_id_map,
    write_data_link_outputs,
    yard_occupancies,
)
from tenderblueprint.graphics.draw import draw_schedule
from tenderblueprint.planning.plan import build_plan
from tenderblueprint.planning.work_packages import compile_work_package_plan
from tenderblueprint.workflow.state import init_project

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "examples" / "flow-equipment-delay"


def load_case() -> tuple[dict, dict, dict, dict, dict]:
    payload = json.loads((CASE / "input.json").read_text(encoding="utf-8"))
    ids_doc = json.loads((CASE / "data" / "ids.json").read_text(encoding="utf-8"))
    site_doc = json.loads((CASE / "data" / "site.json").read_text(encoding="utf-8"))
    spec = json.loads((CASE / "variant.json").read_text(encoding="utf-8"))
    expected = json.loads((CASE / "expected.json").read_text(encoding="utf-8"))
    return payload, ids_doc, site_doc, spec, expected


def codes(issues: list[dict]) -> set[str]:
    return {i["code"] for i in issues if i.get("severity", "error") == "error"}


def rows_by_id(compiled: dict) -> dict[str, dict]:
    return {r["id"]: r for r in compiled["flow"]["schedule"]["activities"]}


# ---------------------------------------------------------------------------
# 基线：编译成功 + ID 映射闭合
# ---------------------------------------------------------------------------


def test_baseline_runs_and_id_mapping_closed() -> None:
    payload, ids_doc, _site, _spec, expected = load_case()
    result = compile_work_package_plan(payload)
    assert result["status"] == "ok", result["issues"]
    issues = validate_id_map(ids_doc, payload, result)
    assert issues == [], issues
    wps = {w["work_package_id"]: w for w in result["work_packages"]["work_packages"]}
    assert {k: v["duration_days"] for k, v in wps.items() if not v["milestone"]} == {
        k: v for k, v in expected["baseline"]["durations"].items()
    }
    figures = {f["figure_id"]: f for f in ids_doc["figures"]}
    assert set(figures) == {f"FIG-0{i}" for i in range(1, 8)}
    for fig in figures.values():
        assert fig["source"] and fig["unit"] and fig["body_ref"], fig


# ---------------------------------------------------------------------------
# 延期变体：总工期不变（总时差吸收）+ 堆场/峰值/交接更新
# ---------------------------------------------------------------------------


def test_delay_variant_absorbed_and_replanned() -> None:
    payload, ids_doc, _site, spec, expected = load_case()
    baseline = compile_work_package_plan(payload)
    assert baseline["status"] == "ok", baseline["issues"]
    variant_payload = apply_equipment_delay(payload, spec)
    # 输入不被就地修改：基线到货日期保持不变
    gated = next(
        w for w in payload["work_packages"]
        if w["work_package_id"] == spec["material_work_package_id"]
    )
    assert gated["materials"][0]["arrival_date"] == expected["baseline"][
        "equipment_arrival_date"
    ]
    gated_v = next(
        w for w in variant_payload["work_packages"]
        if w["work_package_id"] == spec["material_work_package_id"]
    )
    assert gated_v["materials"][0]["arrival_date"] == expected["variant"][
        "equipment_arrival_date"
    ]

    variant = compile_work_package_plan(variant_payload)
    assert variant["status"] == "ok", variant["issues"]
    assert validate_id_map(ids_doc, payload, variant) == []

    b_rows, v_rows = rows_by_id(baseline), rows_by_id(variant)
    assert baseline["flow"]["schedule"]["project_duration_workdays"] == (
        expected["baseline"]["project_duration_workdays"]
    )
    # 总时差吸收：总工期与完成日不变
    assert v_rows["MILE-COMPLETE"]["finish_date"] == (
        b_rows["MILE-COMPLETE"]["finish_date"]
    )
    assert variant["flow"]["schedule"]["project_duration_workdays"] == (
        baseline["flow"]["schedule"]["project_duration_workdays"]
    )
    # 卸货/搬运/就位(A区) 顺延，B区调试与完工里程碑不变
    for act, shift in expected["variant"]["start_shifts"].items():
        assert v_rows[act]["es"] - b_rows[act]["es"] == shift, act
    for act in expected["variant"]["unchanged_activities"]:
        assert v_rows[act]["start_date"] == b_rows[act]["start_date"], act
        assert v_rows[act]["finish_date"] == b_rows[act]["finish_date"], act

    diff = build_diff_report(baseline, variant, spec)
    assert diff["status"] == "ok"
    assert diff["total_duration_delta_workdays"] == 0
    assert diff["delay_workdays"] == spec["delay_workdays"]
    assert diff["absorbed_by"], diff
    assert "MOV-ZB" in diff["absorbed_by"]
    text = diff["explanation"]
    assert "PIP-ZB" in text and "总工期" in text

    yards = {y["segment_id"]: y for y in yard_occupancies(variant)}
    assert yards["ZA"]["arrival_date"] == expected["variant"]["equipment_arrival_date"]
    assert yards["ZA"]["end_date"] == expected["variant"]["yard_za_end"]
    assert yards["ZB"]["end_date"] == expected["variant"]["yard_zb_end"]
    assert yards["ZB"]["workdays"] > expected["baseline"]["yard_zb_workdays"]

    assert variant["labor"]["totals"]["labor_peak"] == expected["variant"]["labor_peak"]
    # 交接节点：PLC-ZB 前置边日期随重排更新（搬运完成日已变、开工日不变）
    edges = {
        (e["from_work_package_id"], e["to_work_package_id"]): e
        for e in variant["handover"]["edges"]
    }
    edge = edges[("MOV-ZB", "PLC-ZB")]
    assert edge["predecessor_finish_date"] == v_rows["MOV-ZB"]["finish_date"]
    assert edge["scheduled_start_date"] == v_rows["PLC-ZB"]["start_date"]


# ---------------------------------------------------------------------------
# 缺场地尺寸：只给示意与待核项，不生成精确几何
# ---------------------------------------------------------------------------


def test_missing_site_dimensions_schematic_only() -> None:
    payload, _ids, site_doc, spec, _expected = load_case()
    variant = compile_work_package_plan(apply_equipment_delay(payload, spec))
    assert variant["status"] == "ok", variant["issues"]
    site = render_site_plan(site_doc, variant)
    assert site["status"] == "schematic"
    assert site["pending_items"]
    assert site["boundary_area_m2"] is None
    assert site["checks_executed"] == []
    assert "待核" in site["svg"]
    assert "m²" not in site["svg"] and "㎡" not in site["svg"]


def test_precise_site_when_dimensions_given() -> None:
    pytest.importorskip("shapely")
    payload, _ids, site_doc, spec, _expected = load_case()
    variant = compile_work_package_plan(apply_equipment_delay(payload, spec))
    assert variant["status"] == "ok", variant["issues"]
    doc = copy.deepcopy(site_doc)
    doc["dimension_status"] = "provided"
    doc["calibrated"] = True
    doc["boundary"] = [[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]
    doc["features"] = [
        {
            "feature_id": "YARD-ZA",
            "kind": "material",
            "label": "临时堆场A",
            "coordinates": [[2, 2], [10, 2], [10, 8], [2, 8], [2, 2]],
        },
        {
            "feature_id": "YARD-ZB",
            "kind": "material",
            "label": "临时堆场B",
            "coordinates": [[18, 2], [26, 2], [26, 8], [18, 8], [18, 2]],
        },
    ]
    doc["routes"] = [
        {
            "feature_id": "ROUTE-01",
            "kind": "route",
            "label": "运输路线",
            "width_m": 4.0,
            "coordinates": [[6, 12], [24, 12]],
        }
    ]
    site = render_site_plan(doc, variant)
    assert site["status"] == "precise_checked", site
    assert site["boundary_area_m2"] == pytest.approx(600.0)
    assert site["checks_executed"]


# ---------------------------------------------------------------------------
# 负例：逐项拦截，不得静默通过
# ---------------------------------------------------------------------------


def test_missing_id_mapping_intercepted() -> None:
    payload, ids_doc, _site, _spec, _expected = load_case()
    broken = copy.deepcopy(ids_doc)
    broken["work_packages"] = [
        w for w in broken["work_packages"] if w["work_package_id"] != "MOV-ZA"
    ]
    issues = validate_id_map(broken, payload, compile_work_package_plan(payload))
    assert "missing_id_mapping" in codes(issues)
    assert any(i.get("work_package_id") == "MOV-ZA" for i in issues)


def test_unknown_quantity_unit_intercepted() -> None:
    payload, ids_doc, _site, _spec, _expected = load_case()
    broken = copy.deepcopy(payload)
    for item in broken["boq_items"]:
        if item["item_id"] == "BOQ-PIP-ZA":
            item["unit"] = "公顷"
    result = compile_work_package_plan(broken)
    issues = validate_id_map(ids_doc, broken, result)
    assert result["status"] != "ok"
    assert "unknown_unit" in (codes(issues) | codes(result["issues"]))


def test_invalid_reference_intercepted() -> None:
    payload, ids_doc, _site, _spec, _expected = load_case()
    broken = copy.deepcopy(ids_doc)
    broken["figures"][0]["activity_ids"] = ["NOPE-999"]
    issues = validate_id_map(broken, payload, compile_work_package_plan(payload))
    assert "invalid_reference" in codes(issues)


def test_unmapped_scoring_item_intercepted() -> None:
    payload, ids_doc, _site, _spec, _expected = load_case()
    broken = copy.deepcopy(ids_doc)
    broken["scoring_items"][0]["figure_ids"] = []
    issues = validate_id_map(broken, payload, compile_work_package_plan(payload))
    assert "unmapped_scoring_item" in codes(issues)


def test_undeclared_assumption_intercepted() -> None:
    payload, ids_doc, _site, _spec, _expected = load_case()
    broken = copy.deepcopy(payload)
    for wp in broken["work_packages"]:
        if wp["work_package_id"] == "PIP-ZA":
            wp["productivity"]["source_type"] = "assumption"
            wp["productivity"]["assumption_id"] = "A-GHOST-99"
    issues = validate_id_map(ids_doc, broken, compile_work_package_plan(broken))
    assert "undeclared_assumption" in codes(issues)
    report = build_data_link(broken, ids_doc, _site, _spec)
    assert report["status"] != "ok"


def test_stale_date_residual_intercepted() -> None:
    payload, _ids, _site, spec, expected = load_case()
    report = build_data_link(payload, _ids, _site, spec)
    assert report["status"] == "ok", report["issues"]
    clean = report["artifacts"]["variant/body.md"]
    assert find_stale_dates(report["baseline"], report["variant"], {"body.md": clean}) == []
    poisoned = clean + "\n卸货（UNL-ZA）计划开工 2026-12-14（旧版残留）。\n"
    issues = find_stale_dates(
        report["baseline"], report["variant"], {"body.md": poisoned}
    )
    assert "stale_date_residual" in codes(issues)
    assert expected["baseline"]["unload_za_start"] == "2026-12-14"


def test_huge_delay_failure_retained(tmp_path) -> None:
    payload, ids_doc, site_doc, spec, _expected = load_case()
    huge = dict(spec, delay_workdays=30)
    report = build_data_link(payload, ids_doc, site_doc, huge)
    assert report["status"] == "infeasible"
    assert report["variant"] is not None and report["variant"]["status"] == "infeasible"
    assert report["figures"] is None
    with pytest.raises(DataLinkError):
        write_data_link_outputs(tmp_path / "out", payload, ids_doc, site_doc, huge)
    written = json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))
    assert written["status"] == "infeasible"
    assert not (tmp_path / "out" / "variant" / "body.md").exists()


def test_variant_materializes_into_plan_draw_unchanged(tmp_path) -> None:
    """变体编译产物登记回 data/ 后经现有 plan/draw 复跑，结果同源（不削弱 S05 断言）。"""
    payload, _ids, _site, spec, _expected = load_case()
    variant = compile_work_package_plan(apply_equipment_delay(payload, spec))
    assert variant["status"] == "ok", variant["issues"]
    init_project(tmp_path, name="S18 plan/draw 复跑")
    doc = variant["work_packages"]

    def write_json(rel: str, data: object) -> None:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    write_json("data/activities.json", doc["activities"])
    write_json("data/resource_assignments.json", doc["resource_assignments"])
    write_json("data/resource_limits.json", doc["resource_limits"])
    write_json("data/calendars.json", payload.get("calendars") or [])
    report = build_plan(
        tmp_path,
        start_date=payload["contract"]["start_date"],
        calendar_id=payload.get("default_calendar_id"),
    )
    drawn = draw_schedule(tmp_path)
    assert Path(drawn["gantt"]).is_file()
    assert report["project_duration_workdays"] == 8
    rows = {r["id"]: r for r in report["activities"]}
    assert rows["PLC-ZB"]["start_date"] == "2026-12-22"
    assert rows["UNL-ZA"]["start_date"] == "2026-12-16"
    s18_rows = rows_by_id(variant)
    for act in ("UNL-ZA", "MOV-ZB", "PLC-ZB", "MILE-COMPLETE"):
        assert rows[act]["start_date"] == s18_rows[act]["start_date"]


# ---------------------------------------------------------------------------
# 交付物：七图 + 正文同源，元数据齐全
# ---------------------------------------------------------------------------


def test_outputs_written_with_figure_metadata(tmp_path) -> None:
    payload, ids_doc, site_doc, spec, expected = load_case()
    report = write_data_link_outputs(tmp_path / "out", payload, ids_doc, site_doc, spec)
    assert report["status"] == "ok", report["issues"]
    out = tmp_path / "out"
    for rel in (
        "report.json",
        "variant/FIG-01-zone-flow.json",
        "variant/FIG-02-handover.json",
        "variant/FIG-03-labor-curve.json",
        "variant/FIG-04-equipment-usage.json",
        "variant/FIG-05-gantt.svg",
        "variant/FIG-05-network.svg",
        "variant/FIG-06-site-plan.svg",
        "variant/FIG-07-diff-report.json",
        "variant/body.md",
    ):
        assert (out / rel).is_file(), rel
    meta = {f["figure_id"]: f for f in report["figures"]}
    assert set(meta) == {f"FIG-0{i}" for i in range(1, 8)}
    for fig in meta.values():
        assert fig["source"] and fig["unit"] and fig["body_ref"], fig
        assert fig["time_range"]["start"] == expected["variant"]["project_start_date"]
        assert fig["time_range"]["end"] == expected["variant"]["project_finish_date"]
    body = (out / "variant" / "body.md").read_text(encoding="utf-8")
    assert "FIG-05" in body
    assert expected["variant"]["unload_za_start"] in body
    gantt = (out / "variant" / "FIG-05-gantt.svg").read_text(encoding="utf-8")
    assert "UNL-ZA" in gantt and "PLC-ZB" in gantt
    diff = json.loads((out / "variant" / "FIG-07-diff-report.json").read_text(encoding="utf-8"))
    assert diff["total_duration_delta_workdays"] == 0
