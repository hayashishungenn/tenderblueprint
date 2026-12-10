"""review 评审计划与 P0/P1 闸门测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.evaluation.review import (
    ROLE_TASKS,
    ReviewError,
    build_review_plan,
    update_issue_status,
    update_role_signoff,
)
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, issues: list[dict] | None = None) -> Path:
    init_project(tmp_path, name="评审测试")
    write_json(tmp_path / "data" / "issues.json", issues or [])
    return tmp_path


def add_artifacts(project: Path) -> None:
    from pypdf import PdfWriter

    pdf = project / "build" / "document" / "main.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with pdf.open("wb") as fh:
        writer.write(fh)
    write_json(
        project / "review" / "scoring-report.json",
        {"blockers": False, "unknown_ids": [], "total_max": 35},
    )
    write_json(
        project / "analysis" / "response-matrix.json",
        {"summary": {"blockers": False}, "rows": []},
    )
    write_json(project / "build" / "document" / "page-index.json", [])


def approve_all_roles(project: Path, reviewer: str = "测试评审人") -> dict:
    plan = None
    for item in ROLE_TASKS:
        plan = update_role_signoff(
            project, item["role"], "approved", reviewer=reviewer
        )
    assert plan is not None
    return plan


def approve_and_rebuild(project: Path, reviewer: str = "测试评审人") -> dict:
    approve_all_roles(project, reviewer=reviewer)
    return build_review_plan(project)


def test_review_plan_tasks(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_review_plan(project)
    assert len(report["tasks"]) == 8
    assert report["blockers"] is True  # 缺正式 PDF
    assert "document_pdf" in report["missing_artifacts"]
    assert (project / "review" / "review-plan.json").is_file()
    assert load_state(project)["stages"]["review"]["status"] == "needs_review"


def test_open_p1_blocks(tmp_path) -> None:
    project = make_project(
        tmp_path,
        [
            {
                "issue_id": "i-1",
                "priority": "P1",
                "description": "缺少设备进场路线",
                "status": "open",
            }
        ],
    )
    add_artifacts(project)
    report = build_review_plan(project)
    assert report["blockers"] is True
    assert report["blocking_issues"][0]["issue_id"] == "i-1"


def test_fixed_issues_and_artifacts_pass(tmp_path) -> None:
    project = make_project(
        tmp_path,
        [
            {
                "issue_id": "i-1",
                "priority": "P0",
                "description": "已整改",
                "status": "fixed",
            }
        ],
    )
    add_artifacts(project)
    build_review_plan(project)
    report = approve_and_rebuild(project)
    assert report["blockers"] is False
    assert all(
        task["status"] == "approved"
        and task["reviewer"]
        and task["reviewed_at"]
        and task["synthetic"] is False
        and task["document_pdf_sha256"]
        for task in report["tasks"]
    )
    assert load_state(project)["stages"]["review"]["status"] == "in_progress"


def test_invalid_issue_schema(tmp_path) -> None:
    project = make_project(tmp_path, [{"issue_id": "x"}])
    with pytest.raises(ReviewError) as exc:
        build_review_plan(project)
    assert exc.value.code == "issue_schema"


def test_review_cli_strict(tmp_path, capsys) -> None:
    project = make_project(
        tmp_path,
        [{"issue_id": "i-1", "priority": "P1", "description": "未整改", "status": "open"}],
    )
    assert main(["review", "--project", str(project), "--json"]) == 0
    capsys.readouterr()
    assert main(["review", "--project", str(project), "--strict"]) == 1


@pytest.mark.skipif(
    __import__("importlib.util", fromlist=["find_spec"]).find_spec("pypdfium2") is None,
    reason="需要 pypdfium2",
)
def test_visual_review_rendering(tmp_path) -> None:
    import shutil
    import subprocess

    if shutil.which("typst") is None:
        pytest.skip("需要 typst")
    project = make_project(tmp_path)
    add_artifacts(project)
    pdf = project / "build" / "document" / "main.pdf"
    typ = project / "build" / "render.typ"
    typ.write_text(
        '#set page(paper: "a4")\n#set text(font: ("SimSun",), lang: "zh")\n逐页审核测试\n',
        encoding="utf-8",
    )
    subprocess.run(
        ["typst", "compile", str(typ), str(pdf)], check=True, capture_output=True, timeout=60
    )
    report = build_review_plan(project)
    assert report["visual_review"]["status"] == "pending"
    assert report["visual_review"]["pages"] == 1
    assert (project / "review" / "rendered" / "document" / "page-0001.png").is_file()
    data = json.loads((project / "review" / "visual-review.json").read_text(encoding="utf-8"))
    assert data["pages"][0]["status"] == "pending"


def test_update_issue_status(tmp_path) -> None:
    project = make_project(
        tmp_path,
        [{"issue_id": "i-1", "priority": "P1", "description": "缺图", "status": "open"}],
    )
    add_artifacts(project)
    assert build_review_plan(project)["blockers"] is True
    issue = update_issue_status(project, "i-1", "verified", "补图并复核")
    assert issue["status"] == "verified"
    assert issue["status_history"][0]["from"] == "open"
    assert issue["status_history"][0]["to"] == "verified"
    assert issue["status_history"][0]["note"] == "补图并复核"
    build_review_plan(project)
    report = approve_and_rebuild(project)
    assert report["blockers"] is False


def test_update_issue_missing(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(ReviewError) as exc:
        update_issue_status(project, "missing", "fixed")
    assert exc.value.code == "issue_not_found"


def test_role_signoff_requires_reviewer(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    role = ROLE_TASKS[0]["role"]
    for status in ("approved", "rejected"):
        with pytest.raises(ReviewError) as exc:
            update_role_signoff(project, role, status, reviewer="  ")
        assert exc.value.code == "reviewer_required"


def test_role_signoff_invalid_status_and_role(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    with pytest.raises(ReviewError) as exc:
        update_role_signoff(project, ROLE_TASKS[0]["role"], "pass", reviewer="测试评审人")
    assert exc.value.code == "invalid_role_status"
    with pytest.raises(ReviewError) as exc:
        update_role_signoff(project, "不存在的角色", "approved", reviewer="测试评审人")
    assert exc.value.code == "role_task_unknown"


def test_role_signoff_pending_clears_fields_and_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    approve_all_roles(project)
    role = ROLE_TASKS[0]["role"]
    plan = update_role_signoff(project, role, "pending")
    task = next(item for item in plan["tasks"] if item["role"] == role)
    assert task["status"] == "pending"
    assert task["reviewer"] is None
    assert task["reviewed_at"] is None
    assert task["document_pdf_sha256"] is None
    assert task["visual_pdf_sha256"] is None
    assert plan["blockers"] is True


def test_role_signoff_rejected_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    approve_all_roles(project)
    role = ROLE_TASKS[1]["role"]
    plan = update_role_signoff(project, role, "rejected", reviewer="测试评审人")
    task = next(item for item in plan["tasks"] if item["role"] == role)
    assert task["status"] == "rejected"
    assert task["reviewer"] == "测试评审人"
    assert task["reviewed_at"]
    assert task["document_pdf_sha256"]
    assert plan["blockers"] is True


def test_role_signoff_synthetic_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    approve_all_roles(project)
    role = ROLE_TASKS[0]["role"]
    plan = update_role_signoff(
        project, role, "approved", reviewer="测试评审人", synthetic=True
    )
    task = next(item for item in plan["tasks"] if item["role"] == role)
    assert task["status"] == "approved"
    assert task["synthetic"] is True
    assert plan["blockers"] is True


def test_approved_signoff_preserved_on_rebuild(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    approved = approve_all_roles(project)
    by_role = {task["role"]: task for task in approved["tasks"]}
    report = build_review_plan(project)
    assert report["blockers"] is False
    for task in report["tasks"]:
        old = by_role[task["role"]]
        assert task["status"] == "approved"
        assert task["reviewer"] == old["reviewer"]
        assert task["reviewed_at"] == old["reviewed_at"]
        assert task["document_pdf_sha256"] == old["document_pdf_sha256"]


def test_signoff_invalidated_when_pdf_changes(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    approve_all_roles(project)
    pdf = project / "build" / "document" / "main.pdf"
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with pdf.open("wb") as fh:
        writer.write(fh)
    report = build_review_plan(project)
    assert report["blockers"] is True
    assert all(
        task["status"] == "pending"
        and task["reviewer"] is None
        and task["reviewed_at"] is None
        for task in report["tasks"]
    )


def test_signoff_invalidated_when_visual_pdf_appears(tmp_path) -> None:
    project = make_project(tmp_path)
    add_artifacts(project)
    build_review_plan(project)
    approve_all_roles(project)
    visual_pdf = project / "build" / "visual" / "main.pdf"
    visual_pdf.parent.mkdir(parents=True, exist_ok=True)
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=1280, height=720)
    with visual_pdf.open("wb") as fh:
        writer.write(fh)
    report = build_review_plan(project)
    assert report["blockers"] is True
    assert all(task["status"] == "pending" for task in report["tasks"])
