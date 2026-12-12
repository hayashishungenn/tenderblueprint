"""人员资格矩阵测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.requirements.personnel import (
    PersonnelError,
    _cert_status,
    build_personnel_plan,
)
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(
    tmp_path: Path,
    expiry: str | None = "2027-06-30",
    evidence: str = "ev-1",
    validity_basis: str | None = None,
) -> Path:
    init_project(tmp_path, name="人员测试")
    write_json(
        tmp_path / "data" / "evidence.json",
        [{"evidence_id": "ev-1", "source_id": "src-1", "locator": {"page": 1}}],
    )
    write_json(
        tmp_path / "data" / "personnel_requirements.json",
        [
            {
                "position_id": "pos-pm",
                "title": "项目经理",
                "headcount": 1,
                "required_certificates": ["一级建造师"],
                "reports_to": "",
            }
        ],
    )
    certificate: dict = {
        "name": "一级建造师",
        "number": "XXXX",
        "evidence_id": evidence,
    }
    if expiry is not None:
        certificate["expiry"] = expiry
    if validity_basis is not None:
        certificate["validity_basis"] = validity_basis
    write_json(
        tmp_path / "data" / "persons.json",
        [
            {
                "person_id": "p-1",
                "name": "张三",
                "role": "项目经理",
                "position_id": "pos-pm",
                "certificates": [certificate],
                "evidence_ids": [evidence],
            }
        ],
    )
    return tmp_path


def test_valid_personnel_matrix(tmp_path) -> None:
    project = make_project(tmp_path)
    report = build_personnel_plan(project, base_date="2026-12-31")
    assert report["blockers"] is False
    row = report["rows"][0]
    assert row["valid"] == 1
    assert row["gap"] == 0
    assert row["valid_persons"] == ["p-1"]
    assert (project / "plans" / "personnel-matrix.json").is_file()
    assert (project / "plans" / "personnel-matrix.csv").is_file()
    assert (project / "plans" / "org-chart.svg").is_file()
    assert "项目经理" in (project / "plans" / "org-chart.svg").read_text(encoding="utf-8")
    assert load_state(project)["stages"]["planning"]["status"] == "in_progress"


def test_expired_certificate_blocks(tmp_path) -> None:
    project = make_project(tmp_path, expiry="2025-01-01")
    report = build_personnel_plan(project, base_date="2026-12-31")
    assert report["blockers"] is True
    codes = {i["code"] for i in report["issues"]}
    assert "certificate_expired" in codes and "position_gap" in codes
    assert load_state(project)["stages"]["planning"]["status"] == "needs_review"


@pytest.mark.parametrize(
    "expiry,validity_basis,expected_valid,expected_status",
    [
        (None, None, 0, "unknown"),
        ("", None, 0, "unknown"),
        ("not-a-date", None, 0, "invalid_date"),
        ("2025-01-01", None, 0, "expired"),
        ("2027-06-30", None, 1, "valid"),
        ("长期有效", None, 0, "unknown"),
        ("长期有效", "", 0, "unknown"),
        ("长期有效", "   ", 0, "unknown"),
        ("长期", None, 0, "unknown"),
        ("永久", None, 0, "unknown"),
        ("长期有效", "发证机关证明长期有效", 1, "valid"),
        ("长期", "发证规定长期有效", 1, "valid"),
        ("永久", "发证规定永久有效", 1, "valid"),
    ],
)
def test_certificate_expiry_qualification(
    tmp_path, expiry, validity_basis, expected_valid, expected_status
) -> None:
    from datetime import date

    cert: dict = {}
    if expiry is not None:
        cert["expiry"] = expiry
    if validity_basis is not None:
        cert["validity_basis"] = validity_basis
    assert _cert_status(cert, date(2026, 12, 31)) == expected_status

    project = make_project(tmp_path, expiry=expiry, validity_basis=validity_basis)
    report = build_personnel_plan(project, base_date="2026-12-31")
    row = report["rows"][0]
    assert row["valid"] == expected_valid
    assert row["gap"] == 1 - expected_valid
    assert report["blockers"] is (expected_valid == 0)
    codes = {i["code"] for i in report["issues"]}
    if expected_valid == 0:
        assert "position_gap" in codes
        assert row["invalid_persons"][0]["unverified_certificates"] == ["一级建造师"]
        if expected_status == "expired":
            assert "certificate_expired" in codes
        else:
            assert "certificate_expiry_unknown" in codes
            warning = next(
                i for i in report["issues"] if i["code"] == "certificate_expiry_unknown"
            )
            assert warning["severity"] == "warning"
    else:
        assert row["valid_persons"] == ["p-1"]
        assert "position_gap" not in codes


def test_missing_evidence_blocks(tmp_path) -> None:
    project = make_project(tmp_path, evidence="ev-missing")
    report = build_personnel_plan(project, base_date="2026-12-31")
    assert report["blockers"] is True
    assert any(i["code"] == "evidence_missing" for i in report["issues"])
    assert report["rows"][0]["valid"] == 0


def test_anonymized_output(tmp_path) -> None:
    project = make_project(tmp_path)
    build_personnel_plan(project, base_date="2026-12-31", anonymize=True)
    public = json.loads(
        (project / "plans" / "personnel-matrix-public.json").read_text(encoding="utf-8")
    )
    assert public["rows"][0]["valid_persons"][0].startswith("P-")
    assert "p-1" not in public["rows"][0]["valid_persons"]


def test_invalid_base_date(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(PersonnelError) as exc:
        build_personnel_plan(project, base_date="2026-13-40")
    assert exc.value.code == "invalid_base_date"


def test_personnel_cli_strict(tmp_path, capsys) -> None:
    project = make_project(tmp_path, expiry="2025-01-01")
    assert main(
        ["personnel", "--project", str(project), "--base-date", "2026-12-31", "--json"]
    ) == 0
    capsys.readouterr()
    assert main(
        [
            "personnel",
            "--project",
            str(project),
            "--base-date",
            "2026-12-31",
            "--strict",
        ]
    ) == 1


def test_org_chart_hierarchy(tmp_path) -> None:
    project = make_project(tmp_path)
    reqs = json.loads(
        (project / "data" / "personnel_requirements.json").read_text(encoding="utf-8")
    )
    reqs.append(
        {
            "position_id": "pos-tech",
            "title": "技术负责人",
            "headcount": 1,
            "reports_to": "pos-pm",
            "required_certificates": [],
        }
    )
    write_json(project / "data" / "personnel_requirements.json", reqs)
    persons = json.loads((project / "data" / "persons.json").read_text(encoding="utf-8"))
    persons.append(
        {
            "person_id": "p-2",
            "name": "李四",
            "role": "技术负责人",
            "position_id": "pos-tech",
            "certificates": [],
            "evidence_ids": ["ev-1"],
        }
    )
    write_json(project / "data" / "persons.json", persons)
    build_personnel_plan(project, base_date="2026-12-31")
    svg = (project / "plans" / "org-chart.svg").read_text(encoding="utf-8")
    assert "项目经理" in svg and "技术负责人" in svg
    assert "李四" in svg
