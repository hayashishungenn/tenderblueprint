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


def make_project(
    tmp_path: Path,
    expiry: str | None = "2028-01-01",
    evidence: str = "ev-1",
    validity_basis: str | None = None,
    certificates: list[dict] | None = None,
) -> Path:
    init_project(tmp_path, name="简历测试")
    write_json(
        tmp_path / "data" / "evidence.json",
        [{"evidence_id": "ev-1", "source_id": "src-1", "locator": {"page": 1}}],
    )
    if certificates is None:
        certificate: dict = {
            "name": "一级建造师",
            "number": "12345678",
            "evidence_id": evidence,
        }
        if expiry is not None:
            certificate["expiry"] = expiry
        if validity_basis is not None:
            certificate["validity_basis"] = validity_basis
        certificates = [certificate]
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
                "certificates": certificates,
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


def read_resume_person(project: Path) -> dict:
    path = project / "plans" / "resumes" / "p-1" / "person.json"
    return json.loads(path.read_text(encoding="utf-8"))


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


@pytest.mark.parametrize(
    "expiry,validity_basis",
    [
        ("长期有效", "注册证书载明"),
        ("长期", "发证规定长期有效"),
        ("永久", "发证规定永久有效"),
        (" 长期有效 ", "发证机关证明长期有效"),
        ("长期有效", "  注册证书载明  "),
        ("\t永久\n", "\t发证规定永久有效\n"),
    ],
)
def test_long_term_validity_with_basis_displays_valid(
    tmp_path, expiry: str, validity_basis: str
) -> None:
    project = make_project(tmp_path, expiry=expiry, validity_basis=validity_basis)
    report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert report["blockers"] is False
    cert = read_resume_person(project)["certificates"][0]
    assert cert["expiry"] == expiry
    assert cert["status"] == "有效"


@pytest.mark.parametrize(
    "expiry,validity_basis",
    [
        ("长期有效", None),
        ("长期有效", ""),
        ("长期有效", "   "),
        ("长期", None),
        ("永久", " \t\n "),
        (" 长期有效 ", ""),
    ],
)
def test_long_term_validity_without_basis_pending_review(
    tmp_path, expiry: str, validity_basis: str | None
) -> None:
    project = make_project(tmp_path, expiry=expiry, validity_basis=validity_basis)
    report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert report["blockers"] is False
    assert not any(i["code"] == "certificate_expired" for i in report["issues"])
    cert = read_resume_person(project)["certificates"][0]
    assert cert["expiry"] == expiry
    assert cert["status"] == "长期有效依据未提供"


@pytest.mark.parametrize(
    "expiry,validity_basis",
    [
        (None, None),
        ("", None),
        ("   ", None),
        (None, "long_term"),
        ("", "long_term"),
        ("   ", "long_term"),
        ("\t\n", "注册证书载明"),
    ],
)
def test_missing_expiry_validity_displays_not_provided(
    tmp_path, expiry: str | None, validity_basis: str | None
) -> None:
    project = make_project(tmp_path, expiry=expiry, validity_basis=validity_basis)
    report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert report["blockers"] is False
    assert report["issues"] == []
    cert = read_resume_person(project)["certificates"][0]
    assert cert["expiry"] == "未提供"
    assert cert["status"] == "有效期未提供"


@pytest.mark.parametrize(
    "expiry,expected_status,expected_blocker,expect_expired_issue",
    [
        ("2026-12-31", "有效", False, False),
        ("2026-12-30", "已过期", True, True),
        ("not-a-date", "日期无法解析", False, False),
    ],
)
def test_validity_boundary_and_invalid_date(
    tmp_path,
    expiry: str,
    expected_status: str,
    expected_blocker: bool,
    expect_expired_issue: bool,
) -> None:
    project = make_project(tmp_path, expiry=expiry)
    report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert report["blockers"] is expected_blocker
    assert (
        any(issue["code"] == "certificate_expired" for issue in report["issues"])
        is expect_expired_issue
    )
    if expect_expired_issue:
        expired = next(
            issue for issue in report["issues"] if issue["code"] == "certificate_expired"
        )
        assert expired["severity"] == "error"
        assert expired["person_id"] == "p-1"
        assert expired["certificate"] == "一级建造师"
    cert = read_resume_person(project)["certificates"][0]
    assert cert["expiry"] == expiry
    assert cert["status"] == expected_status


def test_validity_regular_and_anonymous_long_term_projection(tmp_path) -> None:
    basis = "注册证书载明长期有效（合成依据）"
    number = "CERT-SECRET-20261216"
    certificates = [
        {
            "name": "一级建造师",
            "number": number,
            "expiry": "长期有效",
            "validity_basis": basis,
            "evidence_id": "ev-1",
        },
        {
            "name": "注册安全工程师",
            "number": "CERT-SECRET-NOBASIS",
            "expiry": "长期",
            "evidence_id": "ev-1",
        },
    ]
    project = make_project(tmp_path, certificates=certificates)

    regular_report = build_resumes(project, base_date="2026-12-31", compile_pdf=False)
    assert regular_report["blockers"] is False
    regular_certs = read_resume_person(project)["certificates"]
    assert [c["status"] for c in regular_certs] == ["有效", "长期有效依据未提供"]
    assert [c["expiry"] for c in regular_certs] == ["长期有效", "长期"]
    assert [c["number"] for c in regular_certs] == [number, "CERT-SECRET-NOBASIS"]

    public_report = build_resumes(
        project, base_date="2026-12-31", anonymize=True, compile_pdf=False
    )
    assert public_report["blockers"] is False
    public_id = public_report["files"][0]["person_id"]
    public_data = json.loads(
        (
            project
            / "deliverables"
            / "public"
            / "personnel"
            / public_id
            / "person.json"
        ).read_text(encoding="utf-8")
    )
    assert public_data["name"] == "***"
    public_certs = public_data["certificates"]
    assert [c["number"] for c in public_certs] == ["***", "***"]
    assert [c["status"] for c in public_certs] == ["有效", "长期有效依据未提供"]
    assert [c["expiry"] for c in public_certs] == ["长期有效", "长期"]
    assert all("validity_basis" not in c for c in public_certs)
    serialized = json.dumps(public_data, ensure_ascii=False)
    assert basis not in serialized
    assert number not in serialized
    assert "CERT-SECRET-NOBASIS" not in serialized
