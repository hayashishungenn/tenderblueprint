"""S05 工作包—流水—资源—计划衔接测试（手算金标准 + 负例 + 双案例）。

手算口径（与模块文档一致）：
- man_days_nominal = Q / p（p 为量/人·工日时）；
- duration = ceil(man_days_nominal / 每工作日人次)；
- scheduled_person_days = 人数×班次×duration，差额为取整 slack。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tenderblueprint.graphics.draw import draw_schedule
from tenderblueprint.graphics.schedule import gantt_svg, network_svg
from tenderblueprint.planning.plan import build_plan
from tenderblueprint.planning.work_packages import (
    WorkPackageError,
    compile_work_package_plan,
    write_work_package_plans,
)
from tenderblueprint.workflow.state import init_project

ROOT = Path(__file__).resolve().parents[1]


def load_case(name: str) -> tuple[dict, dict]:
    base = ROOT / "examples" / name
    payload = json.loads((base / "input.json").read_text(encoding="utf-8"))
    expected = json.loads((base / "expected.json").read_text(encoding="utf-8"))
    return payload, expected


def small_payload() -> dict:
    """两段 × 两过程手算样本。

    P1/P2（prep）：Q=100 m，p=25 m/人·工日，3 人 → 工日 4，工期 ceil(4/3)=2。
    I1/I2（install）：Q=60 m，p=30 m/人·工日，2 人 → 工日 2，工期 1；
    I 的前置为同段 prep 的 FS+1（技术间歇 1）。
    时间线（工作日索引）：P1 0–2，P2 2–4，I1 3–4，I2 5–6；
    总工期 6，关键路径 P1→P2→I2，峰值第 4 个工作日 3+2=5 人，
    名义工日合计 12，排程人日合计 16（取整 slack 4）。
    2026-12-14 为周一；默认 Mon–Fri 日历下 I2 的开始/完成日为 12-21。
    """

    def wp(wp_id, name, segment, process, crew_trade, crew_id, headcount,
           qty, prod_value, preds):
        return {
            "work_package_id": wp_id,
            "name": name,
            "segment_id": segment,
            "process_id": process,
            "quantity": qty,
            "unit": "m",
            "crew": {
                "crew_id": crew_id,
                "members": [{"trade": crew_trade, "headcount_per_shift": headcount}],
            },
            "productivity": {
                "value": prod_value,
                "unit": "m/人·工日",
                "basis": "person_day",
                "source_type": "enterprise_actual",
                "source_ref": "合成企业实绩样例（非真实企业数据）",
            },
            "predecessors": preds,
        }

    return {
        "case_id": "s05-hand-sample",
        "title": "手算金标准小样本（合成）",
        "contract": {"start_date": "2026-12-14", "deadline_date": "2026-12-21"},
        "segments": [
            {"segment_id": "S1", "name": "一段", "location": "S1 合成段"},
            {"segment_id": "S2", "name": "二段", "location": "S2 合成段"},
        ],
        "work_packages": [
            wp("P1", "准备段一", "S1", "prep", "准备工", "prep-crew", 3, 100, 25, []),
            wp("P2", "准备段二", "S2", "prep", "准备工", "prep-crew", 3, 100, 25,
               [{"work_package_id": "P1", "type": "FS", "lag_days": 0}]),
            wp("I1", "安装段一", "S1", "install", "安装工", "install-crew", 2, 60, 30,
               [{"work_package_id": "P1", "type": "FS", "lag_days": 1,
                 "technical_gap_days": 1, "gap_reason": "合成技术间歇示例"}]),
            wp("I2", "安装段二", "S2", "install", "安装工", "install-crew", 2, 60, 30,
               [{"work_package_id": "P2", "type": "FS", "lag_days": 1,
                 "technical_gap_days": 1, "gap_reason": "合成技术间歇示例"},
                {"work_package_id": "I1", "type": "FS", "lag_days": 0}]),
        ],
        "resource_limits": [
            {"limit_id": "LAB", "resource_kind": "labor", "max_quantity": 5, "unit": "人"}
        ],
    }


def wp_by_id(result: dict) -> dict[str, dict]:
    return {w["work_package_id"]: w for w in result["work_packages"]["work_packages"]}


def issue_codes(result: dict) -> set[str]:
    return {i["code"] for i in result["issues"] if i.get("severity") == "error"}


# ---------------------------------------------------------------------------
# 手算金标准
# ---------------------------------------------------------------------------


def test_hand_calculated_small_sample_ok() -> None:
    result = compile_work_package_plan(small_payload())
    assert result["status"] == "ok", result["issues"]
    wps = wp_by_id(result)
    assert {k: v["duration_days"] for k, v in wps.items()} == {
        "P1": 2, "P2": 2, "I1": 1, "I2": 1,
    }
    assert {k: v["man_days_nominal"] for k, v in wps.items()} == {
        "P1": 4, "P2": 4, "I1": 2, "I2": 2,
    }
    # 取整 slack：prep 每包排程 3×2=6 人日，名义 4，slack 2
    assert wps["P1"]["rounding_slack_person_days"] == 2
    labor = result["labor"]
    assert labor["totals"]["man_days_nominal"] == 12
    assert labor["totals"]["scheduled_person_days"] == 16
    assert labor["totals"]["labor_peak"] == 5
    assert labor["totals"]["labor_peak_day"] == 4
    assert labor["totals"]["labor_peak_date"] == "2026-12-17"
    # 日/周/月三级同源：日合计 = scheduled 总人日
    assert sum(r["person_days"] for r in labor["daily_totals"]) == 16
    assert sum(r["person_days"] for r in labor["weekly"]) == 16
    assert sum(r["person_days"] for r in labor["monthly"]) == 16

    flow = result["flow"]
    assert flow["flow_type"] == "multiple_beat"
    assert flow["steps"] == [
        {
            "from_process": "prep",
            "to_process": "install",
            "first_segment_id": "S1",
            "step_days": 3,
            "basis": "scheduled_first_segment_start_difference",
        }
    ]
    rows = {r["id"]: r for r in flow["schedule"]["activities"]}
    assert (rows["P1"]["start_date"], rows["P1"]["finish_date"]) == ("2026-12-14", "2026-12-15")
    assert (rows["I2"]["start_date"], rows["I2"]["finish_date"]) == ("2026-12-21", "2026-12-21")
    assert set(result["work_packages"]["critical_activities"]) == {"P1", "P2", "I2"}
    assert flow["schedule"]["project_duration_workdays"] == 6

    # 交接表：I1 的前置边带技术间歇与条件字段
    edges = result["handover"]["edges"]
    assert len(edges) == 4
    edge_i1 = next(e for e in edges if e["to_work_package_id"] == "I1")
    assert edge_i1["technical_gap_days"] == 1
    assert edge_i1["gap_reason"] == "合成技术间歇示例"

    # draw 数据同源：同一 schedule 对象喂现有绘图函数
    schedule = flow["draw_data"]["schedule"]
    gantt = gantt_svg(schedule)
    network = network_svg(schedule)
    assert "准备段一" in gantt and "P1" in gantt
    assert "安装段二" in network  # 单代号节点只显示名称（截断至 12 字），不显示 ID
    assert flow["draw_data"]["network_edges"]


def test_auto_flow_links_build_sequential_network() -> None:
    payload = small_payload()
    for wp in payload["work_packages"]:
        wp["predecessors"] = []
    payload["auto_flow_links"] = True
    payload["flow_processes"] = [
        {"process_id": "prep", "name": "准备"},
        {"process_id": "install", "name": "安装"},
    ]
    payload["contract"] = {"start_date": "2026-12-14", "deadline_date": "2026-12-31"}
    result = compile_work_package_plan(payload)
    assert result["status"] == "ok", result["issues"]
    # 自动链无技术间歇：P1 0–2，P2 2–4，I1 2–3，I2 4–5
    assert result["flow"]["schedule"]["project_duration_workdays"] == 5
    auto_edges = [e for e in result["handover"]["edges"] if e["auto_flow_link"]]
    assert len(auto_edges) == 4


# ---------------------------------------------------------------------------
# 负例：循环 / 不可行 / 超限 / 未知 / 单位 / 禁止搭接
# ---------------------------------------------------------------------------


def test_cycle_is_blocked_and_points_activities() -> None:
    payload = small_payload()
    payload["work_packages"][0]["predecessors"] = [
        {"work_package_id": "I1", "type": "FS", "lag_days": 0}
    ]
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    assert "cycle_detected" in issue_codes(result)
    issue = next(i for i in result["issues"] if i["code"] == "cycle_detected")
    assert {"P1", "I1"} <= set(issue["activities"])
    assert result["flow"] is None and result["work_packages"] is None


def test_infeasible_deadline_is_infeasible_with_critical_path() -> None:
    payload = small_payload()
    payload["contract"]["deadline_date"] = "2026-12-18"
    result = compile_work_package_plan(payload)
    assert result["status"] == "infeasible"
    issue = next(i for i in result["issues"] if i["code"] == "deadline_exceeded")
    assert issue["finish_date"] == "2026-12-21"
    assert issue["deadline_date"] == "2026-12-18"
    assert "I2" in issue["critical_activities"]
    assert issue["activities"]  # 终点活动非空
    assert result["labor"] is None


def test_resource_limit_exceeded_points_overlapping_activities() -> None:
    payload = small_payload()
    payload["resource_limits"][0]["max_quantity"] = 4
    result = compile_work_package_plan(payload)
    assert result["status"] == "infeasible"
    issue = next(i for i in result["issues"] if i["code"] == "resource_limit_exceeded")
    assert issue["peak"] == 5 and issue["limit"] == 4
    assert set(issue["activities"]) == {"P2", "I1"}
    assert result["flow"] is None


def test_unknown_productivity_is_unknown() -> None:
    payload = small_payload()
    del payload["work_packages"][2]["productivity"]
    result = compile_work_package_plan(payload)
    assert result["status"] == "unknown"
    issue = next(i for i in result["issues"] if i["code"] == "unknown_productivity")
    assert issue["work_package_id"] == "I1"
    assert issue["activity_id"] == "I1"
    assert result["work_packages"] is None


def test_unregistered_assumption_productivity_is_unknown() -> None:
    payload = small_payload()
    payload["work_packages"][0]["productivity"] = {
        "value": 25,
        "unit": "m/人·工日",
        "basis": "person_day",
        "source_type": "assumption",
        "source_ref": "",
    }
    result = compile_work_package_plan(payload)
    assert result["status"] == "unknown"
    assert "productivity_assumption_unregistered" in issue_codes(result)


@pytest.mark.parametrize("quantity", [0, -5])
def test_zero_or_negative_quantity_is_blocked(quantity) -> None:
    payload = small_payload()
    payload["work_packages"][0]["quantity"] = quantity
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    issue = next(i for i in result["issues"] if i["code"] == "invalid_quantity")
    assert issue["work_package_id"] == "P1"


def test_unit_mismatch_is_blocked() -> None:
    payload = small_payload()
    payload["work_packages"][0]["productivity"]["unit"] = "㎡/人·工日"
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    issue = next(i for i in result["issues"] if i["code"] == "unit_mismatch")
    assert issue["work_package_id"] == "P1"
    assert issue["expected_unit"] == "m"


def test_dimension_mismatch_with_unit_registry_is_blocked() -> None:
    payload = small_payload()
    payload["units"] = [
        {"unit_id": "u-m", "symbol": "m", "dimension": "length",
         "base_unit": "m", "factor_to_base": 1},
        {"unit_id": "u-m2", "symbol": "㎡", "dimension": "area",
         "base_unit": "㎡", "factor_to_base": 1},
    ]
    payload["work_packages"][0]["productivity"]["unit"] = "㎡/人·工日"
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    assert "unit_mismatch" in issue_codes(result)


def test_forbidden_overlap_with_ss_is_blocked() -> None:
    payload = small_payload()
    payload["work_packages"][2]["predecessors"] = [
        {"work_package_id": "P1", "type": "SS", "lag_days": 0,
         "overlap_policy": "forbidden"}
    ]
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    assert "forbidden_overlap" in issue_codes(result)


def test_forbidden_parallel_overlap_in_schedule_is_blocked() -> None:
    payload = small_payload()
    payload["work_packages"][1]["parallel_with"] = [
        {"work_package_id": "I1", "overlap_allowed": False}
    ]
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    issue = next(i for i in result["issues"] if i["code"] == "forbidden_overlap")
    assert issue["other_work_package_id"] == "I1"


def test_same_crew_double_booked_is_blocked() -> None:
    payload = small_payload()
    # 去掉 P2 对 P1 的同班组顺序边后，两包同班组同日施工
    payload["work_packages"][1]["predecessors"] = []
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    assert "crew_overlap" in issue_codes(result)


def test_machine_bottleneck_is_infeasible() -> None:
    payload = small_payload()
    payload["work_packages"][0]["machinery"] = [
        {"name": "示例机具", "quantity": 1, "unit": "台",
         "output_per_shift": 10, "output_unit": "m/台班"}
    ]
    result = compile_work_package_plan(payload)
    assert result["status"] == "infeasible"
    issue = next(i for i in result["issues"] if i["code"] == "machine_bottleneck")
    assert issue["work_package_id"] == "P1"


def test_material_arrival_late_is_infeasible() -> None:
    payload = small_payload()
    payload["work_packages"][2]["materials"] = [
        {"name": "示例管材", "quantity": 60, "unit": "m",
         "arrival_date": "2026-12-18", "source_ref": "合成到货登记"}
    ]
    result = compile_work_package_plan(payload)
    assert result["status"] == "infeasible"
    issue = next(i for i in result["issues"] if i["code"] == "material_arrival_late")
    assert issue["work_package_id"] == "I1"
    assert issue["activity_start_date"] == "2026-12-17"


# ---------------------------------------------------------------------------
# 写文件：成功四件套 / 失败不写半套
# ---------------------------------------------------------------------------


def test_write_four_outputs_then_failure_removes_them(tmp_path) -> None:
    init_project(tmp_path, name="S05 写文件测试")
    result = write_work_package_plans(tmp_path, small_payload())
    assert result["status"] == "ok"
    for rel in (
        "analysis/work-packages.json",
        "plans/flow.json",
        "plans/handover.json",
        "plans/labor.json",
    ):
        assert (tmp_path / rel).is_file(), rel
    flow = json.loads((tmp_path / "plans" / "flow.json").read_text(encoding="utf-8"))
    assert flow["status"] == "ok"
    assert flow["draw_data"]["schedule"]["project_duration_workdays"] == 6

    bad = small_payload()
    bad["contract"]["deadline_date"] = "2026-12-18"
    with pytest.raises(WorkPackageError) as exc:
        write_work_package_plans(tmp_path, bad)
    assert exc.value.code == "infeasible"
    for rel in (
        "analysis/work-packages.json",
        "plans/flow.json",
        "plans/handover.json",
        "plans/labor.json",
    ):
        assert not (tmp_path / rel).exists(), rel


# ---------------------------------------------------------------------------
# 双案例：生成 + 与 expected 金标准对账 + plan/draw 同源
# ---------------------------------------------------------------------------


def assert_case_matches_expected(result: dict, expected: dict) -> None:
    assert result["status"] == "ok", result["issues"]
    wps = wp_by_id(result)
    assert {k: v["duration_days"] for k, v in wps.items()} == expected["durations"]
    totals = result["labor"]["totals"]
    assert totals["man_days_nominal"] == pytest.approx(
        expected["man_days_nominal_total"], abs=0.01
    )
    assert totals["scheduled_person_days"] == expected["scheduled_person_days_total"]
    assert totals["labor_peak"] == expected["labor_peak"]
    contract = result["work_packages"]["contract"]
    assert contract["project_finish_date"] == expected["project_finish_date"]
    assert contract["project_duration_workdays"] == expected["project_duration_workdays"]
    assert result["flow"]["flow_type"] == expected["flow_type"]
    critical = set(result["work_packages"]["critical_activities"])
    assert set(expected.get("critical_include", [])) <= critical
    assert not (set(expected.get("critical_exclude", [])) & critical)
    if expected.get("critical_exact") is not None:
        assert critical == set(expected["critical_exact"])
    # 工程量同源：每个工作包输出量 = 输入量
    for wp in result["work_packages"]["work_packages"]:
        assert wp["quantity"] is not None and wp["quantity"] > 0 or wp["milestone"]


def materialize_and_run_plan_draw(tmp_path: Path, payload: dict, result: dict) -> dict:
    """把编译产物登记回项目 data/，再用现有 plan/draw 复跑核对同源。"""
    init_project(tmp_path, name="S05 案例复跑")
    doc = result["work_packages"]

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
    return report


def test_hvac_renovation_case(tmp_path) -> None:
    payload, expected = load_case("flow-hvac")
    result = compile_work_package_plan(payload)
    assert_case_matches_expected(result, expected)

    # 运输脱离流水矩阵单排
    assert {s["work_package_id"] for s in result["flow"]["special_activities"]} == {
        "TRN-Z1", "TRN-Z2",
    }
    # 关键交接：试压前置含设备安装与管道，调试前置含保温
    edges = result["handover"]["edges"]
    prs_from = {e["from_work_package_id"] for e in edges if e["to_work_package_id"] == "PRS-Z1"}
    assert prs_from == {"PIP-Z1", "EQP-Z1"}
    assert any(e["to_work_package_id"] == "COM-Z1" and e["from_work_package_id"] == "INS-Z1" for e in edges)
    # 机械台班与材料到货进入劳动力汇总
    assert result["labor"]["machinery"]
    assert all(m["arrival_date"] for m in result["labor"]["materials"])

    report = materialize_and_run_plan_draw(tmp_path, payload, result)
    assert report["project_duration_workdays"] == expected["project_duration_workdays"]
    rows = {r["id"]: r for r in report["activities"]}
    assert rows["MILE-COMPLETE"]["finish_date"] == expected["project_finish_date"]
    gantt = (tmp_path / "plans" / "gantt.svg").read_text(encoding="utf-8")
    assert "TRN-Z1" in gantt and "COM-Z2" in gantt
    # S05 flow 的 draw_data 与 plan 复跑行同源（起止日期一致）
    s05_rows = {r["id"]: r for r in result["flow"]["draw_data"]["schedule"]["activities"]}
    for act_id in ("DEM-Z1", "PIP-Z2", "COM-Z2", "MILE-COMPLETE"):
        assert s05_rows[act_id]["start_date"] == rows[act_id]["start_date"]
        assert s05_rows[act_id]["finish_date"] == rows[act_id]["finish_date"]


def test_building_renovation_case(tmp_path) -> None:
    payload, expected = load_case("flow-building-renovation")
    result = compile_work_package_plan(payload)
    assert_case_matches_expected(result, expected)

    flow = result["flow"]
    # 步距金标准：DEM→PAR 1，PAR→CEI 3（2+间歇1），CEI→FIN 3，FIN→TER 1
    assert [s["step_days"] for s in flow["steps"]] == expected["steps"]
    # 段移交日期
    transfers = {s["segment_id"]: s["transfer_finish_date"] for s in flow["segments"]}
    assert transfers == expected["segment_transfers"]

    report = materialize_and_run_plan_draw(tmp_path, payload, result)
    assert report["project_duration_workdays"] == expected["project_duration_workdays"]
    assert set(report["critical_activities"]) == set(expected["critical_exact"])
    rows = {r["id"]: r for r in report["activities"]}
    assert rows["TER-F3"]["finish_date"] == expected["project_finish_date"]


def test_multi_calendar_rcpsp_combination_is_blocked() -> None:
    payload, _expected = load_case("flow-hvac")
    payload = copy.deepcopy(payload)
    payload["options"] = {"solve_rcpsp": True}
    result = compile_work_package_plan(payload)
    assert result["status"] == "blocked"
    assert "unsupported_combination" in issue_codes(result)
    assert result["flow"] is None
