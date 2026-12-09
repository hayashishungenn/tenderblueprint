"""政府手续计划检查测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.requirements.procedures import ProcedureError, build_procedure_plan
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, **overrides) -> Path:
    init_project(tmp_path, name="手续测试")
    item = {
        "procedure_id": "proc-1",
        "region": "某市",
        "matter": "施工许可证",
        "applicability": "applicable",
        "status": "planned",
        "responsible_party": "建设单位",
        "official_source_url": "https://example.gov.cn/item",
        "checked_at": "2026-12-09",
        "planned_finish": "2027-01-15",
        "dependencies": [],
    }
    item.update(overrides)
    write_json(tmp_path / "data" / "procedures.json", [item])
    return tmp_path


def test_valid_procedure_plan(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_procedure_plan(project, base_date="2026-12-31")
    assert report["blockers"] is False
    assert report["applicable"] == 1
    assert (project / "plans" / "procedure-plan.json").is_file()
    assert (project / "plans" / "procedure-plan.csv").is_file()
    timeline = (project / "plans" / "procedure-timeline.svg").read_text(encoding="utf-8")
    flow = (project / "plans" / "procedure-flow.svg").read_text(encoding="utf-8")
    assert "施工许可证" in timeline and "施工许可证" in flow
    assert "基准日" in timeline
    assert load_state(project)["stages"]["planning"]["status"] == "in_progress"


def test_missing_official_source_blocks(tmp_path) -> None:
    project = make_project(tmp_path, official_source_url="")
    report = build_procedure_plan(project, base_date="2026-12-31")
    assert report["blockers"] is True
    assert any(i["code"] == "procedure_missing_field" for i in report["issues"])
    assert load_state(project)["stages"]["planning"]["status"] == "needs_review"


def test_overdue_procedure_blocks(tmp_path) -> None:
    project = make_project(tmp_path, planned_finish="2026-01-01")
    report = build_procedure_plan(project, base_date="2026-12-31")
    assert report["blockers"] is True
    assert any(i["code"] == "procedure_overdue" for i in report["issues"])


def test_dependency_missing_blocks(tmp_path) -> None:
    project = make_project(tmp_path, dependencies=["proc-missing"])
    report = build_procedure_plan(project)
    assert report["blockers"] is True
    assert any(i["code"] == "procedure_dependency_missing" for i in report["issues"])


def test_invalid_procedure_schema(tmp_path) -> None:
    project = make_project(tmp_path, matter="")
    with pytest.raises(ProcedureError) as exc:
        build_procedure_plan(project)
    assert exc.value.code == "invalid_procedure"


def test_procedures_cli_strict(tmp_path, capsys) -> None:
    project = make_project(tmp_path, official_source_url="")
    assert main(["procedures", "--project", str(project), "--json"]) == 0
    capsys.readouterr()
    assert main(["procedures", "--project", str(project), "--strict"]) == 1
