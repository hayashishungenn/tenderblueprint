"""XER 最小交换切片测试（导出/导入往返与显式拒绝）。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tenderblueprint.interchange.xer import (
    XERError,
    activities_to_xer,
    export_xer,
    import_xer,
    xer_to_internal,
)

ACTIVITIES = [
    {"id": "A", "name": "施工准备", "duration_days": 3},
    {
        "id": "B",
        "name": "主干管安装",
        "duration_days": 2,
        "predecessors": [{"id": "A", "type": "FS", "lag_days": 0}],
    },
    {
        "id": "C",
        "name": "调试验收",
        "duration_days": 1,
        "predecessors": [
            {"id": "B", "type": "FF", "lag_days": 1},
            {"id": "A", "type": "SS", "lag_days": -1},
        ],
    },
    {
        "id": "D",
        "name": "里程碑交工",
        "duration_days": 0,
        "milestone": True,
        "predecessors": [{"id": "C", "type": "SF", "lag_days": 2}],
    },
]

ASSIGNMENTS = [
    {
        "assignment_id": "r1",
        "activity_id": "A",
        "resource_kind": "labor",
        "trade": "管道工",
        "quantity": 5,
        "unit": "人",
    },
    {
        "assignment_id": "r2",
        "activity_id": "B",
        "resource_kind": "labor",
        "trade": "管道工",
        "quantity": 3,
        "unit": "人",
    },
    {
        "assignment_id": "r3",
        "activity_id": "C",
        "resource_kind": "equipment",
        "trade": "调试设备",
        "quantity": 2,
        "unit": "套",
    },
    {
        "assignment_id": "r4",
        "activity_id": "C",
        "resource_kind": "material",
        "trade": "管材",
        "quantity": 12.5,
        "unit": "米",
    },
]

MINIMAL_XER = (
    "%T\tPROJECT\n"
    "%F\tproj_id\tproj_short_name\n"
    "%R\t1\tDemo\n"
    "%T\tCALENDAR\n"
    "%F\tclndr_id\tclndr_name\tday_hr_cnt\tweek_hr_cnt\n"
    "%R\t1\tDefault\t8\t40\n"
    "%T\tTASK\n"
    "%F\ttask_id\ttask_code\ttask_name\ttarget_drtn_hr_cnt\n"
    "%R\t1\tA\t甲\t16\n"
    "%R\t2\tB\t乙\t8\n"
    "%T\tTASKPRED\n"
    "%F\ttask_id\tpred_task_id\tpred_type\tlag_hr_cnt\n"
    "%R\t2\t1\tPR_FS\t0\n"
    "%T\tRSRC\n"
    "%F\trsrc_id\trsrc_name\trsrc_kind\tunit_name\n"
    "%R\t1\t管道工\tlabor\t人\n"
    "%T\tTASKRSRC\n"
    "%F\ttask_id\trsrc_id\ttarget_qty_per_hr\n"
    "%R\t1\t1\t5\n"
    "%E\n"
)


def test_export_contains_tables_fields_records_and_end() -> None:
    text = activities_to_xer(ACTIVITIES, ASSIGNMENTS)
    for table in ("PROJECT", "CALENDAR", "TASK", "TASKPRED", "RSRC", "TASKRSRC"):
        assert f"%T\t{table}" in text
    assert "%F\ttask_id\ttask_code\ttask_name\ttarget_drtn_hr_cnt" in text
    assert "%F\ttask_id\tpred_task_id\tpred_type\tlag_hr_cnt" in text
    assert "%F\trsrc_id\trsrc_name\trsrc_kind\tunit_name" in text
    assert "%F\ttask_id\trsrc_id\ttarget_qty_per_hr" in text
    assert "%R\t1\tA\t施工准备\t24" in text  # 3 工作日 = 24 小时
    assert "%R\t2\t1\tPR_FS\t0" in text
    assert "%R\t3\t2\tPR_FF\t8" in text  # lag 1 工作日 = 8 小时
    assert "%R\t3\t1\tPR_SS\t-8" in text
    assert "管道工\tlabor\t人" in text
    assert text.rstrip().endswith("%E")


def test_round_trip_key_fields(tmp_path: Path) -> None:
    output = export_xer(
        {"activities": ACTIVITIES, "assignments": ASSIGNMENTS}, tmp_path / "plan.xer"
    )
    parsed = import_xer(output)

    assert len(parsed["activities"]) == len(ACTIVITIES)
    by_id = {item["id"]: item for item in parsed["activities"]}
    for original in ACTIVITIES:
        restored = by_id[original["id"]]
        assert restored["name"] == original["name"]
        assert restored["duration_days"] == original["duration_days"]
        restored_deps = {
            (d["id"], d["type"], d["lag_days"]) for d in restored.get("predecessors", [])
        }
        original_deps = {
            (d["id"], d["type"], d.get("lag_days", 0))
            for d in original.get("predecessors", [])
        }
        assert restored_deps == original_deps

    assert len(parsed["assignments"]) == len(ASSIGNMENTS)

    def key(item: dict) -> tuple:
        return (
            item["activity_id"],
            item["resource_kind"],
            item.get("trade", ""),
            float(item["quantity"]),
            item.get("unit", ""),
        )

    assert sorted(map(key, parsed["assignments"])) == sorted(map(key, ASSIGNMENTS))
    # assignment_id 无往返位，导入时重生成（ADR-0038 明示）
    assert all(a["assignment_id"].startswith("xer-") for a in parsed["assignments"])


def test_dependency_type_mapping_all_four() -> None:
    activities = [
        {"id": "A", "name": "甲", "duration_days": 1},
        {
            "id": "B",
            "name": "乙",
            "duration_days": 1,
            "predecessors": [
                {"id": "A", "type": "FS", "lag_days": 0},
                {"id": "A", "type": "SS", "lag_days": 1},
                {"id": "A", "type": "FF", "lag_days": 2},
                {"id": "A", "type": "SF", "lag_days": 3},
            ],
        },
    ]
    text = activities_to_xer(activities)
    for code in ("PR_FS", "PR_SS", "PR_FF", "PR_SF"):
        assert code in text
    parsed = xer_to_internal(text)
    restored = parsed["activities"][1]
    assert {(d["type"], d["lag_days"]) for d in restored["predecessors"]} == {
        ("FS", 0),
        ("SS", 1),
        ("FF", 2),
        ("SF", 3),
    }


def test_workday_hour_boundary() -> None:
    # 1 工作日 = 8 小时边界：8 小时可导入，12 小时工期与 4 小时时距拒绝
    parsed = xer_to_internal(MINIMAL_XER)
    assert parsed["activities"][0]["duration_days"] == 2  # 16 小时
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t1\tA\t甲\t16", "%R\t1\tA\t甲\t12"))
    assert excinfo.value.code == "invalid_xer"
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t2\t1\tPR_FS\t0", "%R\t2\t1\tPR_FS\t4"))
    assert excinfo.value.code == "invalid_xer"


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_export_project_reads_data_files(tmp_path: Path) -> None:
    _write_json(tmp_path / "data" / "activities.json", ACTIVITIES)
    _write_json(tmp_path / "data" / "resource_assignments.json", ASSIGNMENTS)
    output = export_xer(tmp_path, tmp_path / "out" / "plan.xer")
    parsed = import_xer(output)
    assert [a["id"] for a in parsed["activities"]] == ["A", "B", "C", "D"]
    assert len(parsed["assignments"]) == len(ASSIGNMENTS)


def test_missing_task_or_taskpred_rejected() -> None:
    without_task = (
        "%T\tTASKPRED\n%F\ttask_id\tpred_task_id\tpred_type\tlag_hr_cnt\n%E\n"
    )
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(without_task)
    assert excinfo.value.code == "invalid_xer"

    without_taskpred = MINIMAL_XER.replace(
        "%T\tTASKPRED\n%F\ttask_id\tpred_task_id\tpred_type\tlag_hr_cnt\n%R\t2\t1\tPR_FS\t0\n",
        "",
    )
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(without_taskpred)
    assert excinfo.value.code == "invalid_xer"


def test_unknown_table_and_field_rejected() -> None:
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%T\tRSRC", "%T\tFOO"))
    assert excinfo.value.code == "invalid_xer"

    with pytest.raises(XERError) as excinfo:
        xer_to_internal(
            MINIMAL_XER.replace(
                "%F\ttask_id\ttask_code\ttask_name\ttarget_drtn_hr_cnt",
                "%F\ttask_id\ttask_code\ttask_name\ttarget_drtn_hr_cnt\tbogus",
            )
        )
    assert excinfo.value.code == "invalid_xer"


def test_duplicate_task_id_rejected() -> None:
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t2\tB\t乙\t8", "%R\t1\tB\t乙\t8"))
    assert excinfo.value.code == "invalid_xer"

    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t2\tB\t乙\t8", "%R\t2\tA\t乙\t8"))
    assert excinfo.value.code == "invalid_xer"


def test_dangling_predecessor_rejected() -> None:
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t2\t1\tPR_FS\t0", "%R\t2\t99\tPR_FS\t0"))
    assert excinfo.value.code == "invalid_xer"


def test_field_count_mismatch_rejected() -> None:
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t1\tA\t甲\t16", "%R\t1\tA\t甲"))
    assert excinfo.value.code == "invalid_xer"


def test_illegal_lag_rejected() -> None:
    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t2\t1\tPR_FS\t0", "%R\t2\t1\tPR_FS\tabc"))
    assert excinfo.value.code == "invalid_xer"

    with pytest.raises(XERError) as excinfo:
        xer_to_internal(MINIMAL_XER.replace("%R\t2\t1\tPR_FS\t0", "%R\t2\t1\tPR_XX\t0"))
    assert excinfo.value.code == "invalid_xer"


def test_tab_or_newline_in_name_rejected_on_export() -> None:
    with pytest.raises(XERError):
        activities_to_xer([{"id": "A", "name": "坏\t名", "duration_days": 1}])
    with pytest.raises(XERError):
        activities_to_xer([{"id": "A", "name": "坏\n名", "duration_days": 1}])
    with pytest.raises(XERError):
        activities_to_xer([{"id": "A\tB", "name": "甲", "duration_days": 1}])


def test_unsupported_field_rejected() -> None:
    with pytest.raises(XERError) as excinfo:
        activities_to_xer(
            [{"id": "A", "name": "甲", "duration_days": 1, "calendar_id": "cal-1"}]
        )
    assert excinfo.value.code == "unsupported_field"


def test_deterministic_and_input_not_mutated() -> None:
    activities = copy.deepcopy(ACTIVITIES)
    assignments = copy.deepcopy(ASSIGNMENTS)
    first = activities_to_xer(activities, assignments)
    second = activities_to_xer(activities, assignments)
    assert first == second
    assert activities == ACTIVITIES
    assert assignments == ASSIGNMENTS
