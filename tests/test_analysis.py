"""响应矩阵与覆盖诊断测试。"""

from __future__ import annotations

import json
from pathlib import Path

from tenderblueprint.cli import main
from tenderblueprint.requirements.matrix import build_response_matrix
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_analysis_project(tmp_path: Path, unaddressed: bool = True, open_conflict: bool = False) -> Path:
    init_project(tmp_path, name="响应矩阵测试")
    requirements = [
        {
            "req_id": "req-1",
            "text": "提供施工组织设计",
            "category": "MAND",
            "mandatory": True,
            "applicability": "applicable",
            "status": "verified",
            "evidence_ids": ["ev-1"],
            "target_section": "第1章",
        }
    ]
    if unaddressed:
        requirements.append(
            {
                "req_id": "req-2",
                "text": "提供深基坑专项方案",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "open",
                "evidence_ids": [],
                "target_section": "第5章",
            }
        )
    write_json(tmp_path / "data" / "requirements.json", requirements)
    write_json(
        tmp_path / "data" / "criteria.json",
        [
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-1"],
            }
        ],
    )
    write_json(
        tmp_path / "data" / "content_blocks.json",
        [
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "conflicts.json",
        [
            {
                "conflict_id": "conf-1",
                "topic": "评分分值不一致",
                "kind": "scoring_rule",
                "status": "open" if open_conflict else "resolved",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "open_questions.json",
        [
            {
                "question_id": "q-1",
                "topic": "工期",
                "question": "以哪份文件为准？",
                "blocking": False,
                "status": "open",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "missing_data.json",
        [{"missing_id": "miss-1", "description": "地勘报告", "status": "requested"}],
    )
    return tmp_path


def test_matrix_reports_unaddressed_mandatory(tmp_path) -> None:
    project = make_analysis_project(tmp_path)
    report = build_response_matrix(project)
    summary = report["summary"]
    assert summary["requirements"] == 2
    assert summary["mandatory_total"] == 2
    assert summary["mandatory_covered"] == 1
    assert summary["mandatory_coverage"] == 0.5
    assert summary["unaddressed_mandatory"] == 1
    assert summary["criteria_coverage"] == 1.0
    assert summary["missing_items"] == 1
    assert summary["blockers"] is True
    assert report["unaddressed_mandatory"][0]["req_id"] == "req-2"

    assert (project / "analysis" / "response-matrix.json").is_file()
    assert (project / "analysis" / "coverage.json").is_file()
    csv_text = (project / "analysis" / "response-matrix.csv").read_text(encoding="utf-8-sig")
    assert "req-1" in csv_text and "req-2" in csv_text
    state = load_state(project)
    assert state["stages"]["analysis"]["status"] == "needs_review"
    assert state["stages"]["analysis"]["artifacts"]


def test_open_conflict_blocks(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False, open_conflict=True)
    report = build_response_matrix(project)
    assert report["summary"]["open_conflicts"] == 1
    assert report["summary"]["blockers"] is True
    assert report["open_conflicts"] == ["conf-1"]


def test_no_blockers_stage_in_progress(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    report = build_response_matrix(project)
    assert report["summary"]["blockers"] is False
    assert load_state(project)["stages"]["analysis"]["status"] == "in_progress"


def test_analyze_cli_strict(tmp_path, capsys) -> None:
    project = make_analysis_project(tmp_path)
    code = main(["analyze", "--project", str(project), "--json"])
    assert code == 0
    capsys.readouterr()
    code = main(["analyze", "--project", str(project), "--strict"])
    assert code == 1


def test_boq_diagnostics(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    write_json(
        project / "data" / "boq_items.json",
        [
            {"item_id": "boq-1", "code": "0301", "description": "管道", "quantity": None, "unit": "m"},
            {"item_id": "boq-2", "code": "0301", "description": "阀门", "quantity": 3, "unit": "个"},
            {"item_id": "boq-3", "code": "0302", "description": "支架", "quantity": -1, "unit": "kg"},
            {"item_id": "boq-4", "code": "0303", "description": "特殊项", "quantity": 1, "unit": "怪单位"},
        ],
    )
    report = build_response_matrix(project)
    summary = report["summary"]
    assert summary["boq_items"] == 4
    assert summary["boq_quantity_missing"] == 1
    assert summary["boq_quantity_invalid"] == 1
    assert summary["duplicate_boq_codes"] == 1
    assert report["boq_quantity_missing"] == ["boq-1"]
    assert report["duplicate_boq_codes"] == ["0301"]
    assert summary["boq_unknown_units"] == 1
    assert report["boq_unknown_units"] == ["怪单位"]
