"""MSPDI 最小交换切片测试（导出/导入往返与显式拒绝）。"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tenderblueprint.interchange.mspdi import (
    MspdiError,
    activities_to_mspdi,
    export_project_mspdi,
    mspdi_to_internal,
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


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _count(root: ET.Element, parent_tag: str, child_tag: str) -> int:
    parent = next(e for e in root.iter() if _local(e.tag) == parent_tag)
    return sum(1 for c in parent if _local(c.tag) == child_tag)


def test_export_is_parseable_and_counts_match() -> None:
    xml_text = activities_to_mspdi(ACTIVITIES, ASSIGNMENTS)
    root = ET.fromstring(xml_text)
    assert _local(root.tag) == "Project"
    assert _count(root, "Tasks", "Task") == len(ACTIVITIES)
    # 资源按 (kind, trade, unit) 去重：管道工/人、调试设备/套、管材/米 = 3
    assert _count(root, "Resources", "Resource") == 3
    assert _count(root, "Assignments", "Assignment") == len(ASSIGNMENTS)
    assert "PT24H00M0S" in xml_text  # 3 工作日 = 24 小时
    assert "<Start>" not in xml_text and "<Finish>" not in xml_text


def test_round_trip_key_fields() -> None:
    xml_text = activities_to_mspdi(ACTIVITIES, ASSIGNMENTS)
    parsed = mspdi_to_internal(xml_text)

    assert len(parsed["activities"]) == len(ACTIVITIES)
    by_id = {item["id"]: item for item in parsed["activities"]}
    for original in ACTIVITIES:
        restored = by_id[original["id"]]
        assert restored["name"] == original["name"]
        assert restored["duration_days"] == original["duration_days"]
        assert bool(restored.get("milestone")) is bool(original.get("milestone"))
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
    # assignment_id 无字符串位置往返位，导入时重生成（ADR-0027 明示）
    assert all(a["assignment_id"].startswith("mspdi-") for a in parsed["assignments"])
    assert {r["resource_kind"] for r in parsed["resources"]} == {
        "labor",
        "equipment",
        "material",
    }


def _handwritten_mspdi(link_lag: int) -> str:
    """独立手写 MSPDI 夹具（不经过本模块导出）：两任务，B 以 FS 依赖 A。"""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Project xmlns="http://schemas.microsoft.com/project">'
        "<Tasks>"
        "<Task><UID>1</UID><ID>1</ID><Name>甲</Name><Duration>PT8H00M0S</Duration>"
        "<Milestone>0</Milestone></Task>"
        "<Task><UID>2</UID><ID>2</ID><Name>乙</Name><Duration>PT8H00M0S</Duration>"
        "<Milestone>0</Milestone>"
        "<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>1</Type>"
        f"<LinkLag>{link_lag}</LinkLag><LagFormat>7</LagFormat></PredecessorLink>"
        "</Task>"
        "</Tasks>"
        "<Resources></Resources><Assignments></Assignments>"
        "</Project>"
    )


@pytest.mark.parametrize(
    ("link_lag", "expected_lag_days"),
    [(4800, 1), (0, 0), (-4800, -1), (9600, 2)],
)
def test_import_handwritten_linklag_in_tenths_of_minute(
    link_lag: int, expected_lag_days: int
) -> None:
    # LinkLag 单位为十分之一分钟（Microsoft Learn LinkLag 元素页）：
    # 1 工作日 = 480 分钟 = 4800（十分之一分钟）；0/±1 工作日分别 0/±4800。
    parsed = mspdi_to_internal(_handwritten_mspdi(link_lag))
    by_id = {item["id"]: item for item in parsed["activities"]}
    predecessors = by_id["2"]["predecessors"]
    assert predecessors == [
        {"id": "1", "type": "FS", "lag_days": expected_lag_days}
    ]


@pytest.mark.parametrize("link_lag", [4801, 480, 4799, -4801])
def test_import_handwritten_non_integer_workday_lag_rejected(link_lag: int) -> None:
    # 非 4800 倍数（含旧错误口径下 1 工作日的 480）不是整数工作日，显式拒绝。
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(_handwritten_mspdi(link_lag))
    assert excinfo.value.code == "non_integer_workday_lag"
    assert excinfo.value.details["lag_tenths"] == link_lag


def test_export_linklag_text_in_tenths_of_minute() -> None:
    # 导出 XML 文本断言（不靠自产自读）：ACTIVITIES 时距 0/1/-1/2 工作日
    # 应分别写成 0/4800/-4800/9600（十分之一分钟），LagFormat=7 表示“天”。
    xml_text = activities_to_mspdi(ACTIVITIES, ASSIGNMENTS)
    assert "<LinkLag>0</LinkLag>" in xml_text
    assert "<LinkLag>4800</LinkLag>" in xml_text
    assert "<LinkLag>-4800</LinkLag>" in xml_text
    assert "<LinkLag>9600</LinkLag>" in xml_text
    assert "<LinkLag>480</LinkLag>" not in xml_text
    assert "<LagFormat>7</LagFormat>" in xml_text


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_export_project_reads_data_files(tmp_path: Path) -> None:
    _write_json(tmp_path / "data" / "activities.json", ACTIVITIES)
    _write_json(tmp_path / "data" / "resource_assignments.json", ASSIGNMENTS)
    xml_text = export_project_mspdi(tmp_path)
    parsed = mspdi_to_internal(xml_text)
    assert [a["id"] for a in parsed["activities"]] == ["A", "B", "C", "D"]


def test_invalid_xml_rejected() -> None:
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal("<Project><Tasks>")
    assert excinfo.value.code == "invalid_xml"
    # 商业 .mpp 二进制不走 XML 解析，同样显式拒绝
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(b"\xd0\xcf\x11\xe0mpp-binary")
    assert excinfo.value.code == "invalid_xml"


def test_unknown_predecessor_rejected() -> None:
    xml_text = (
        '<?xml version="1.0"?>'
        '<Project xmlns="http://schemas.microsoft.com/project"><Tasks>'
        "<Task><UID>1</UID><Name>甲</Name><Duration>PT8H0M0S</Duration>"
        "<PredecessorLink><PredecessorUID>99</PredecessorUID>"
        "<Type>1</Type><LinkLag>0</LinkLag></PredecessorLink></Task>"
        "</Tasks></Project>"
    )
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(xml_text)
    assert excinfo.value.code == "unknown_predecessor"


def test_missing_uid_rejected() -> None:
    xml_text = (
        '<?xml version="1.0"?>'
        '<Project xmlns="http://schemas.microsoft.com/project"><Tasks>'
        "<Task><Name>甲</Name><Duration>PT8H0M0S</Duration></Task>"
        "</Tasks></Project>"
    )
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(xml_text)
    assert excinfo.value.code == "missing_uid"


def test_unsupported_fields_rejected() -> None:
    # 导出侧：日历/约束等不在支持域的内部字段非空即拒绝
    with pytest.raises(MspdiError) as excinfo:
        activities_to_mspdi(
            [{"id": "A", "name": "甲", "duration_days": 1, "calendar_id": "cal-1"}]
        )
    assert excinfo.value.code == "unsupported_field"
    assert "calendar_id" in excinfo.value.details["fields"]

    with pytest.raises(MspdiError) as excinfo:
        activities_to_mspdi(
            ACTIVITIES,
            [{**ASSIGNMENTS[0], "start_day": 0}],
        )
    assert excinfo.value.code == "unsupported_field"

    # 导入侧：实际日期元素非空即拒绝
    xml_text = (
        '<?xml version="1.0"?>'
        '<Project xmlns="http://schemas.microsoft.com/project"><Tasks>'
        "<Task><UID>1</UID><Name>甲</Name><Duration>PT8H0M0S</Duration>"
        "<ActualStart>2026-01-01T08:00:00</ActualStart></Task>"
        "</Tasks></Project>"
    )
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(xml_text)
    assert excinfo.value.code == "unsupported_field"

    # 导入侧：未知依赖 Type 数值码拒绝
    xml_text = activities_to_mspdi(ACTIVITIES[:2], []).replace("<Type>1</Type>", "<Type>99</Type>")
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(xml_text)
    assert excinfo.value.code == "unsupported_dependency_type"

    # 导入侧：非整数工作日工期（90 分钟）拒绝
    xml_text = (
        '<?xml version="1.0"?>'
        '<Project xmlns="http://schemas.microsoft.com/project"><Tasks>'
        "<Task><UID>1</UID><Name>甲</Name><Duration>PT1H30M0S</Duration></Task>"
        "</Tasks></Project>"
    )
    with pytest.raises(MspdiError) as excinfo:
        mspdi_to_internal(xml_text)
    assert excinfo.value.code == "non_integer_workday_duration"


def test_export_unknown_activity_assignment_rejected() -> None:
    with pytest.raises(MspdiError) as excinfo:
        activities_to_mspdi(
            ACTIVITIES,
            [{**ASSIGNMENTS[0], "activity_id": "ZZZ"}],
        )
    assert excinfo.value.code == "unknown_activity"
