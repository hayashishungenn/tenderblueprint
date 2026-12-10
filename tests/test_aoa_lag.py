"""双代号 FS 正时距等待虚工作测试（T25）。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tenderblueprint.graphics.aoa import AOAError, aoa_svg, build_aoa
from tenderblueprint.graphics.draw import GraphicsError, draw_schedule
from tenderblueprint.planning.plan import build_plan
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def chain_report(lag: int = 2, project_duration: int | None = None) -> dict:
    if project_duration is None:
        project_duration = 3 + lag + 2
    return {
        "project_duration_workdays": project_duration,
        "activities": [
            {"id": "A", "name": "基础施工", "duration": 3, "critical": True, "predecessors": ""},
            {
                "id": "B",
                "name": "后续施工",
                "duration": 2,
                "critical": True,
                "predecessors": f"A:FS:{lag}",
            },
        ],
    }


def event_by_node(model: dict, node_id: str) -> dict:
    return next(event for event in model["events"] if event["node_id"] == node_id)


def test_fs_positive_lag_chain_inserts_wait_virtual_activity() -> None:
    model = build_aoa(chain_report(lag=2))
    assert model["project_duration"] == 7
    # start, s:A, f:A, wait:A->B 的结束事件, s:B, f:B, end
    assert model["event_count"] == 7
    assert [event["number"] for event in model["events"]] == list(range(1, 8))
    assert event_by_node(model, "f:A")["earliest"] == 3
    wait_event = event_by_node(model, "wait-node:A->B")
    assert wait_event["kind"] == "wait"
    assert wait_event["virtual"] is True
    assert wait_event["earliest"] == 5
    # B 开始 = A 完成 + lag = 3 + 2
    assert event_by_node(model, "s:B")["earliest"] == 5
    assert event_by_node(model, "f:B")["earliest"] == 7
    assert event_by_node(model, "end")["earliest"] == 7
    assert all(
        event["virtual"] is False
        for event in model["events"]
        if event["node_id"] != "wait-node:A->B"
    )

    waits = [edge for edge in model["edges"] if edge["kind"] == "wait"]
    assert len(waits) == 1
    wait = waits[0]
    assert wait["duration"] == 2
    assert wait["lag"] == 2
    assert wait["label"] == "等待2天"
    assert wait["virtual"] is True
    assert wait["critical"] is False
    assert wait["virtual_activity_id"] == "wait:A->B"
    assert wait["predecessor_id"] == "A"
    assert wait["successor_id"] == "B"
    assert wait["from"] == event_by_node(model, "f:A")["number"]
    assert wait["to"] == wait_event["number"]

    assert model["wait_count"] == 1
    assert model["virtual_activity_count"] == 1
    assert model["dummy_count"] == 3
    assert len(model["virtual_activities"]) == 1
    virtual = model["virtual_activities"][0]
    assert virtual["id"] == "wait:A->B"
    assert virtual["type"] == "wait"
    assert virtual["lag"] == 2
    assert virtual["duration"] == 2
    assert virtual["from_event"] == event_by_node(model, "f:A")["number"]
    assert virtual["to_event"] == wait_event["number"]
    assert virtual["predecessor_id"] == "A"
    assert virtual["successor_id"] == "B"
    assert "FS 时距 2 天" in virtual["reason"]
    assert "再开始 B" in virtual["reason"]

    critical_activities = [
        edge["activity_id"]
        for edge in model["edges"]
        if edge["kind"] == "activity" and edge["critical"]
    ]
    assert critical_activities == ["A", "B"]
    assert all(
        edge["virtual"] is (edge["kind"] != "activity") for edge in model["edges"]
    )


def test_fs_zero_lag_regression_has_no_wait() -> None:
    model = build_aoa(chain_report(lag=0))
    assert model["project_duration"] == 5
    assert model["event_count"] == 6
    assert event_by_node(model, "s:B")["earliest"] == 3
    assert model["virtual_activities"] == []
    assert model["wait_count"] == 0
    assert model["dummy_count"] == 3
    assert not [edge for edge in model["edges"] if edge["kind"] == "wait"]
    svg = aoa_svg(model)
    assert "双代号网络计划（FS、零时距）" in svg
    assert "aoa-wait-edge" not in svg
    assert "等待" not in svg


def test_multiple_predecessors_positive_lags_are_independent() -> None:
    report = {
        "project_duration_workdays": 7,
        "activities": [
            {"id": "A", "duration": 3, "critical": True, "predecessors": ""},
            {"id": "C", "duration": 4, "critical": True, "predecessors": ""},
            {"id": "D", "duration": 1, "critical": False, "predecessors": ""},
            {
                "id": "B",
                "duration": 2,
                "critical": True,
                "predecessors": "A:FS:2;C:FS:1;D:FS:0",
            },
        ],
    }
    model = build_aoa(report)
    # 两个并行活动各一个等待事件，不合并共享
    assert model["event_count"] == 12
    assert model["project_duration"] == 7
    assert event_by_node(model, "s:B")["earliest"] == 5
    assert event_by_node(model, "wait-node:A->B")["earliest"] == 5
    assert event_by_node(model, "wait-node:C->B")["earliest"] == 5
    assert [item["id"] for item in model["virtual_activities"]] == [
        "wait:A->B",
        "wait:C->B",
    ]
    waits = [edge for edge in model["edges"] if edge["kind"] == "wait"]
    assert len(waits) == 2
    assert {edge["from_node"] for edge in waits} == {"f:A", "f:C"}
    assert len({edge["to_node"] for edge in waits}) == 2
    assert {edge["lag"] for edge in waits} == {1, 2}
    critical_activities = {
        edge["activity_id"]
        for edge in model["edges"]
        if edge["kind"] == "activity" and edge["critical"]
    }
    assert critical_activities == {"A", "C", "B"}


def test_same_predecessor_multiple_positive_lags_are_independent() -> None:
    report = {
        "project_duration_workdays": 9,
        "activities": [
            {"id": "A", "duration": 3, "critical": True, "predecessors": ""},
            {"id": "B", "duration": 2, "critical": False, "predecessors": "A:FS:2"},
            {"id": "C", "duration": 1, "critical": True, "predecessors": "A:FS:5"},
        ],
    }
    model = build_aoa(report)
    assert model["event_count"] == 10
    assert model["project_duration"] == 9
    assert event_by_node(model, "s:B")["earliest"] == 5
    assert event_by_node(model, "s:C")["earliest"] == 8
    waits = [edge for edge in model["edges"] if edge["kind"] == "wait"]
    assert [edge["virtual_activity_id"] for edge in waits] == [
        "wait:A->B",
        "wait:A->C",
    ]
    assert {edge["from_node"] for edge in waits} == {"f:A"}
    assert len({edge["to_node"] for edge in waits}) == 2


@pytest.mark.parametrize(
    ("dependency_type", "lag", "reason_fragment"),
    [
        ("SS", 0, "SS"),
        ("FF", 0, "FF"),
        ("SF", 0, "SF"),
        ("SS", 2, "SS"),
        ("FS", -1, "负时距"),
        ("FS", -2, "负时距"),
    ],
)
def test_unsupported_dependencies_rejected_with_details(
    dependency_type: str, lag: int, reason_fragment: str
) -> None:
    report = chain_report(lag=lag)
    report["activities"][1]["predecessors"] = f"A:{dependency_type}:{lag}"
    with pytest.raises(AOAError) as exc:
        build_aoa(report)
    assert exc.value.code == "aoa_unsupported_dependency"
    dependencies = exc.value.details["dependencies"]
    assert len(dependencies) == 1
    detail = dependencies[0]
    assert detail["activity_id"] == "B"
    assert detail["predecessor_id"] == "A"
    assert detail["type"] == dependency_type
    assert detail["lag"] == lag
    assert reason_fragment in detail["reason"]


def test_multiple_unsupported_dependencies_all_listed() -> None:
    report = {
        "activities": [
            {"id": "A", "duration": 3, "predecessors": ""},
            {"id": "C", "duration": 2, "predecessors": ""},
            {"id": "B", "duration": 2, "predecessors": "A:SS:0;C:FS:-1"},
        ]
    }
    with pytest.raises(AOAError) as exc:
        build_aoa(report)
    assert exc.value.code == "aoa_unsupported_dependency"
    dependencies = exc.value.details["dependencies"]
    assert [(item["predecessor_id"], item["type"], item["lag"]) for item in dependencies] == [
        ("A", "SS", 0),
        ("C", "FS", -1),
    ]
    assert all(item["activity_id"] == "B" for item in dependencies)
    assert "仅支持 FS" in dependencies[0]["reason"]
    assert "负时距" in dependencies[1]["reason"]


def test_wait_svg_uses_dashed_light_style_not_solid_activity() -> None:
    model = build_aoa(chain_report(lag=2))
    svg = aoa_svg(model)
    assert "等待2天" in svg
    assert "等待虚工作" in svg
    lines = svg.splitlines()
    wait_lines = [line for line in lines if "aoa-wait-edge" in line]
    assert len(wait_lines) == 1
    wait_line = wait_lines[0]
    assert 'stroke-dasharray="3 3"' in wait_line
    assert 'data-virtual="true"' in wait_line
    assert 'data-kind="wait"' in wait_line
    assert 'stroke="#C19A2E"' in wait_line
    assert 'stroke="#C0392B"' not in wait_line
    activity_lines = [line for line in lines if "aoa-activity-edge" in line]
    critical_lines = [line for line in activity_lines if 'stroke="#C0392B"' in line]
    assert len(critical_lines) == 2
    assert all("stroke-dasharray" not in line for line in critical_lines)
    assert 'class="aoa-wait-event"' in svg
    assert 'stroke-dasharray="4 3"' in svg


def test_build_and_svg_are_deterministic() -> None:
    report = chain_report(lag=2)
    first = build_aoa(copy.deepcopy(report))
    second = build_aoa(copy.deepcopy(report))
    assert first == second
    assert aoa_svg(first) == aoa_svg(second)
    assert json.dumps(first, ensure_ascii=False, sort_keys=True) == json.dumps(
        second, ensure_ascii=False, sort_keys=True
    )


def test_draw_schedule_end_to_end_fs_positive_lag(tmp_path: Path) -> None:
    init_project(tmp_path, name="AOA 正时距测试")
    write_json(
        tmp_path / "data" / "activities.json",
        [
            {"id": "A", "name": "基础施工", "duration_days": 3},
            {
                "id": "B",
                "name": "后续施工",
                "duration_days": 2,
                "predecessors": [{"id": "A", "type": "FS", "lag_days": 2}],
            },
        ],
    )
    build_plan(tmp_path)
    schedule = json.loads((tmp_path / "plans" / "schedule.json").read_text("utf-8"))
    by_id = {item["id"]: item for item in schedule["activities"]}
    assert by_id["B"]["es"] == 5
    assert by_id["B"]["ef"] == 7
    assert by_id["A"]["critical"] is True
    assert by_id["B"]["critical"] is True

    result = draw_schedule(tmp_path)
    aoa_result = result["aoa"]
    assert aoa_result["status"] == "generated"
    assert aoa_result["events"] == 7
    assert aoa_result["waits"] == 1
    assert aoa_result["virtual_activities"] == 1
    assert Path(aoa_result["svg"]).is_file()
    model = json.loads((tmp_path / "plans" / "network-aoa.json").read_text("utf-8"))
    assert model["event_count"] == 7
    assert event_by_node(model, "s:B")["earliest"] == 5
    assert model["virtual_activities"][0]["id"] == "wait:A->B"
    assert model["virtual_activities"][0]["lag"] == 2
    svg = (tmp_path / "plans" / "network-aoa.svg").read_text(encoding="utf-8")
    assert "等待2天" in svg
    assert "aoa-wait-edge" in svg


def test_draw_schedule_end_to_end_negative_lag_unsupported(tmp_path: Path) -> None:
    init_project(tmp_path, name="AOA 负时距测试")
    write_json(
        tmp_path / "data" / "activities.json",
        [
            {"id": "A", "duration_days": 3},
            {
                "id": "B",
                "duration_days": 2,
                "predecessors": [{"id": "A", "type": "FS", "lag_days": -1}],
            },
        ],
    )
    build_plan(tmp_path)
    result = draw_schedule(tmp_path)
    assert result["aoa"]["status"] == "unsupported"
    assert result["aoa"]["code"] == "aoa_unsupported_dependency"
    detail = result["aoa"]["details"]["dependencies"][0]
    assert detail == {
        "activity_id": "B",
        "predecessor_id": "A",
        "type": "FS",
        "lag": -1,
        "reason": "FS 负时距 -1 天为提前量，无法用正持续的等待虚工作等价表示",
    }
    assert not (tmp_path / "plans" / "network-aoa.svg").exists()
    with pytest.raises(GraphicsError) as exc:
        draw_schedule(tmp_path, require_aoa=True)
    assert exc.value.code == "aoa_unsupported_dependency"
    assert exc.value.details["dependencies"][0]["reason"] == detail["reason"]
