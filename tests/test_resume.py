"""简历生成测试。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.requirements.resume import ResumeError, build_resumes
from tenderblueprint.workflow.state import init_project, load_state

needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, expiry: str = "2028-01-01", evidence: str = "ev-1") -> Path:
    init_project(tmp_path, name="简历测试")
    write_json(
        tmp_path / "data" / "evidence.json",
        [{"evidence_id": "ev-1", "source_id": "src-1", "locator": {"page": 1}}],
    )
    write_json(
        tmp_path / "data" / "persons.json",
        [
            {
                "person_id": "p-1",
                "name": "张三",
                "role": "项目经理",
                "professional_title": "高级工程师",
                "education": "本科",
                "major": "建筑环境与设备工程",
                "years_experience": 15,
                "registration_category": "一级建造师（机电）",
                "availability": "中标后 7 日内到岗",
                "certificates": [
                    {
                        "name": "一级建造师",
                        "number": "12345678",
                        "expiry": expiry,
                        "evidence_id": evidence,
                    }
                ],
                "work_history": [
                    {
                        "project": "某医院机电安装工程",
                        "role": "项目经理",
                        "period": "2020-2023",
                        "description": "负责机电安装与调试",
                    }
                ],
                "performance": [
                    {"name": "某医院机电安装工程", "role": "项目经理", "period": "2020-2023"}
                ],
                "evidence_ids": [evidence],
            }
        ],
    )
    return tmp_path


@needs_typst
def test_resume_generates_json_typ_and_pdf(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_resumes(project, base_date="2026-12-31")
    assert report["count"] == 1
    assert report["blockers"] is False
    person_dir = project / "plans" / "resumes" / "p-1"
    assert (person_dir / "person.json").is_file()
    assert (person_dir / "resume.typ").is_file()
    assert (person_dir / "resume.pdf").is_file()
    from pypdf import PdfReader

    text = PdfReader(str(person_dir / "resume.pdf")).pages[0].extract_text() or ""
    assert "张三" in text
    assert "项目经理" in text
    assert "一级建造师" in text
    assert (project / "plans" / "resumes" / "index.json").is_file()
    assert load_state(project)["stages"]["planning"]["status"] == "in_progress"


def test_resume_no_pdf(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert report["files"][0]["typ"].endswith("resume.typ")
    assert "pdf" not in report["files"][0]
    assert not (project / "plans" / "resumes" / "p-1" / "resume.pdf").exists()


def test_expired_certificate_blocks(tmp_path) -> None:
    project = make_project(tmp_path, expiry="2025-01-01")
    report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert report["blockers"] is True
    assert any(i["code"] == "certificate_expired" for i in report["issues"])


def test_anonymized_resume_data(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_resumes(
        project, base_date="2026-12-31", anonymize=True, compile_pdf=False
    )
    assert not (project / "plans" / "resumes" / "p-1").exists()
    public_id = report["files"][0]["person_id"]
    assert public_id.startswith("P-") and public_id != "p-1"
    person_dir = project / "deliverables" / "public" / "personnel" / public_id
    data = json.loads((person_dir / "person.json").read_text(encoding="utf-8"))
    assert data["name"] == "***"
    assert data["certificates"][0]["number"] == "***"
    assert data["evidence_ids"] == []
    assert data["work_history"][0]["project"].startswith("项目")
    assert "description" not in data["work_history"][0]
    serialized = json.dumps(data, ensure_ascii=False)
    for forbidden in ("张三", "12345678", "某医院", "ev-1"):
        assert forbidden not in serialized


def test_invalid_base_date(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(ResumeError) as exc:
        build_resumes(project, base_date="2026-99-99", compile_pdf=False)
    assert exc.value.code == "invalid_base_date"


@needs_typst
def test_resume_cli_strict(tmp_path, capsys) -> None:
    project = make_project(tmp_path, expiry="2025-01-01")
    assert main(
        [
            "resume",
            "--project",
            str(project),
            "--base-date",
            "2026-12-31",
            "--no-pdf",
            "--json",
        ]
    ) == 0
    capsys.readouterr()
    assert main(
        [
            "resume",
            "--project",
            str(project),
            "--base-date",
            "2026-12-31",
            "--no-pdf",
            "--strict",
        ]
    ) == 1


@needs_typst
def test_public_pdf_has_no_private_identity(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_resumes(project, base_date="2026-12-31", anonymize=True)
    pdf = project / report["files"][0]["pdf"]
    from pypdf import PdfReader

    text = PdfReader(str(pdf)).pages[0].extract_text() or ""
    for forbidden in ("张三", "12345678", "某医院", "ev-1", "TenderBlueprint", "证据 ID"):
        assert forbidden not in text
    assert "项目经理" in text and "一级建造师" in text
