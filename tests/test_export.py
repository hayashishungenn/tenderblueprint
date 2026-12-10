"""export 正式交付闸门、哈希与草稿测试。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")

from tenderblueprint.cli import main
from tenderblueprint.quality.export import ExportError, export_project
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_pdf(path: Path, text: bool = True, content: str = "合成测试 PDF") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text:
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        with path.open("wb") as fh:
            writer.write(fh)
        return
    typ = path.with_suffix(".typ")
    typ.write_text(
        '#set page(paper: "a4")\n#set text(font: ("SimSun",), lang: "zh")\n'
        f"{content}\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["typst", "compile", str(typ), str(path)], check=True, capture_output=True, timeout=60
    )


def make_project(tmp_path: Path, formal: bool = True) -> Path:
    init_project(tmp_path, name="交付测试")
    make_pdf(tmp_path / "build" / "document" / "main.pdf")
    if formal:
        write_json(tmp_path / "review" / "review-plan.json", {"blockers": False, "blocking_issues": []})
        write_json(tmp_path / "review" / "scoring-report.json", {"total_max": 35})
        write_json(tmp_path / "analysis" / "response-matrix.json", {"rows": []})
        write_json(tmp_path / "build" / "document" / "page-index.json", [])
    return tmp_path


def test_formal_export(tmp_path) -> None:
    project = make_project(tmp_path)
    manifest = export_project(project)
    assert manifest["draft"] is False
    assert manifest["files"][0]["pages"] == 1
    assert len(manifest["files"][0]["sha256"]) == 64
    assert (project / "deliverables" / "public" / "manifest.json").is_file()
    assert (project / "deliverables" / "internal" / "export-record.json").is_file()
    assert load_state(project)["stages"]["delivery"]["status"] == "completed"


def test_draft_export_without_review(tmp_path) -> None:
    project = make_project(tmp_path, formal=False)
    manifest = export_project(project, draft=True)
    assert manifest["draft"] is True
    assert "-DRAFT" in manifest["files"][0]["output"]
    assert load_state(project)["stages"]["delivery"]["status"] == "needs_review"


def test_formal_requires_review(tmp_path) -> None:
    project = make_project(tmp_path, formal=False)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_plan_missing"


def test_blockers_prevent_formal(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "review" / "review-plan.json",
        {"blockers": True, "blocking_issues": [{"issue_id": "i-1"}]},
    )
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_blockers"


def test_missing_visual_pdf(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(ExportError) as exc:
        export_project(project, include_visual=True)
    assert exc.value.code == "visual_pdf_missing"


def test_export_cli(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    assert main(["export", "--project", str(project), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["draft"] is False


def test_pdf_quality_blocks_blank(tmp_path) -> None:
    project = make_project(tmp_path)
    make_pdf(project / "build" / "document" / "main.pdf", text=False)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "pdf_quality_failed"
    assert any(i["code"] == "pdf_no_text" for i in exc.value.details["issues"])


def test_require_visual_review_passes(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "review" / "visual-review.json",
        {"status": "reviewed", "pages": [{"page": 1, "status": "reviewed"}]},
    )
    manifest = export_project(project, require_visual_review=True)
    assert manifest["visual_review"]["status"] == "reviewed"


def test_require_visual_review_blocks_pending(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "review" / "visual-review.json",
        {"status": "pending", "pages": [{"page": 1, "status": "pending"}]},
    )
    with pytest.raises(ExportError) as exc:
        export_project(project, require_visual_review=True)
    assert exc.value.code == "visual_review_incomplete"


def test_export_blocks_anonymity_hits(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "persons.json",
        [{"person_id": "p1", "name": "张三", "role": "项目经理"}],
    )
    make_pdf(project / "build" / "document" / "main.pdf", content="项目经理：张三")
    with pytest.raises(ExportError) as exc:
        export_project(project, require_anonymity=True)
    assert exc.value.code == "anonymity_hits"
    assert exc.value.details["summary"]["P0"] == 1
    report = json.loads(
        (project / "review" / "anonymity-report.json").read_text(encoding="utf-8")
    )
    assert report["summary"]["hits"] >= 1

    make_pdf(project / "build" / "document" / "main.pdf", content="项目经理：已脱敏")
    manifest = export_project(project, require_anonymity=True)
    assert manifest["anonymity"]["summary"]["hits"] == 0
    assert (project / "deliverables" / "public" / "manifest.json").is_file()


def test_anonymity_cli_strict(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "persons.json",
        [{"person_id": "p1", "name": "张三", "role": "项目经理"}],
    )
    make_pdf(project / "build" / "document" / "main.pdf", content="项目经理：张三")
    pdf = str(project / "build" / "document" / "main.pdf")
    assert main(["anonymity", "--project", str(project), "--pdf", pdf, "--json"]) == 0
    capsys.readouterr()
    assert main(["anonymity", "--project", str(project), "--pdf", pdf, "--strict", "--json"]) == 1
