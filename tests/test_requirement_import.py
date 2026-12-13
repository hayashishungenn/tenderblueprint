"""招标要求候选导入与确定性校验测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.requirements.candidates import (
    RequirementImportError,
    import_requirements,
)
from tenderblueprint.requirements.matrix import build_response_matrix
from tenderblueprint.schema import validate_project
from tenderblueprint.workflow.state import init_project


SOURCE_ID = "src-tender"
PAGE_1 = "3.2.1 施工组织设计应包含进度计划、资源配置和总平面布置。\n3.2.1 施工组织设计应包括进度计划与资源配置。"
PAGE_2 = "评分办法：施工方案 10 分，进度计划 5 分。"


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, text: bool = True) -> Path:
    init_project(tmp_path, name="要求导入测试")
    write_json(
        tmp_path / "data" / "sources.json",
        [
            {
                "source_id": SOURCE_ID,
                "path": "input/tender.txt",
                "type": "txt",
                "sha256": hashlib.sha256(b"tender").hexdigest(),
                "page_count": 2,
                "status": "registered",
            }
        ],
    )
    pages = []
    for page, content in ((1, PAGE_1), (2, PAGE_2)):
        entry = {"page": page, "chars": len(content)}
        if text:
            rel = tmp_path / "analysis" / "text" / SOURCE_ID / f"p{page:04d}.txt"
            rel.parent.mkdir(parents=True, exist_ok=True)
            rel.write_text(content, encoding="utf-8")
            entry["text_path"] = rel.relative_to(tmp_path).as_posix()
        pages.append(entry)
    write_json(
        tmp_path / "analysis" / "index.json",
        {
            "sources": [
                {
                    "source_id": SOURCE_ID,
                    "path": "input/tender.txt",
                    "type": "txt",
                    "page_count": 2,
                    "pages": pages,
                }
            ]
        },
    )
    return tmp_path


def candidates() -> dict:
    return {
        "batch": "batch-1",
        "source_id": SOURCE_ID,
        "candidates": [
            {
                "category": "REQ",
                "text": "施工组织设计应包含进度计划、资源配置和总平面布置",
                "mandatory": True,
                "applicability": "applicable",
                "locator": {"page": 1, "clause": "3.2.1"},
                "excerpt": "施工组织设计应包含进度计划、资源配置和总平面布置",
                "target_section": "施工部署",
            },
            {
                "category": "SCORE",
                "text": "施工方案 10 分",
                "mandatory": False,
                "applicability": "applicable",
                "locator": {"page": 2, "clause": "评分办法"},
                "excerpt": "施工方案 10 分",
                "max_score": 10,
            },
        ],
    }


def test_dry_run_reports_without_writing(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = tmp_path / "batch.json"
    write_json(batch, candidates())
    report = import_requirements(project, batch)
    assert report["counts"] == {
        "total": 2,
        "verified": 2,
        "needs_check": 0,
        "rejected": 0,
    }
    assert report["committed"] is False
    assert json.loads((project / "data" / "requirements.json").read_text("utf-8")) == []
    saved = json.loads(
        (project / "analysis" / "requirement-import.json").read_text("utf-8")
    )
    assert saved["counts"]["verified"] == 2


def test_commit_writes_evidence_and_is_idempotent(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = tmp_path / "batch.json"
    write_json(batch, candidates())
    report = import_requirements(project, batch, commit=True)
    assert report["imported"] == 2
    requirements = json.loads(
        (project / "data" / "requirements.json").read_text("utf-8")
    )
    evidence = json.loads((project / "data" / "evidence.json").read_text("utf-8"))
    assert len(requirements) == 2
    assert len(evidence) == 2
    assert all(item["status"] == "open" for item in requirements)
    assert all(item["review_status"] == "verified" for item in evidence)
    assert all(item["evidence_ids"] for item in requirements)
    validation = validate_project(project)
    assert validation["valid"] is True, validation["errors"]

    matrix = build_response_matrix(project)
    rows = [r for r in matrix["rows"] if r["kind"] == "requirement"]
    assert rows and all(r["evidence_complete"] for r in rows)
    assert rows[0]["substantive_verified"] is False

    again = import_requirements(project, batch, commit=True)
    assert again["imported"] == 2
    assert len(json.loads((project / "data" / "requirements.json").read_text("utf-8"))) == 2
    assert len(json.loads((project / "data" / "evidence.json").read_text("utf-8"))) == 2


def test_bad_evidence_and_score_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = tmp_path / "bad.json"
    write_json(
        batch,
        {
            "source_id": SOURCE_ID,
            "candidates": [
                {
                    "category": "REQ",
                    "text": "不存在的原文",
                    "mandatory": True,
                    "applicability": "applicable",
                    "locator": {"page": 1, "clause": "9.9"},
                    "excerpt": "这段摘录在原文中不存在",
                },
                {
                    "category": "SCORE",
                    "text": "施工方案",
                    "mandatory": False,
                    "applicability": "applicable",
                    "locator": {"page": 2},
                },
            ],
        },
    )
    with pytest.raises(RequirementImportError) as exc:
        import_requirements(project, batch, commit=True)
    assert exc.value.code == "candidates_rejected"
    codes = {item["code"] for item in exc.value.details["issues"]}
    assert {"excerpt_not_found", "max_score_missing"} <= codes
    assert json.loads((project / "data" / "requirements.json").read_text("utf-8")) == []
    assert (project / "analysis" / "requirement-import.json").is_file()


def test_scanned_source_needs_explicit_allow(tmp_path) -> None:
    project = make_project(tmp_path, text=False)
    batch = tmp_path / "scan.json"
    write_json(
        batch,
        {
            "source_id": SOURCE_ID,
            "candidates": [
                {
                    "category": "MAND",
                    "text": "必须提交施工组织设计",
                    "mandatory": True,
                    "applicability": "applicable",
                    "locator": {"page": 1, "clause": "1.1"},
                    "excerpt": "必须提交施工组织设计",
                }
            ],
        },
    )
    with pytest.raises(RequirementImportError) as exc:
        import_requirements(project, batch, commit=True)
    assert exc.value.code == "no_verified_candidates"
    report = import_requirements(
        project, batch, commit=True, allow_needs_check=True
    )
    assert report["imported"] == 1
    evidence = json.loads((project / "data" / "evidence.json").read_text("utf-8"))
    assert evidence[0]["review_status"] == "needs_check"


def test_same_clause_different_text_creates_conflict(tmp_path) -> None:
    project = make_project(tmp_path)
    first = tmp_path / "first.json"
    write_json(first, candidates())
    import_requirements(project, first, commit=True)
    second = tmp_path / "second.json"
    write_json(
        second,
        {
            "source_id": SOURCE_ID,
            "candidates": [
                {
                    "category": "REQ",
                    "text": "施工组织设计应包括进度计划与资源配置",
                    "mandatory": True,
                    "applicability": "applicable",
                    "locator": {"page": 1, "clause": "3.2.1"},
                    "excerpt": "施工组织设计应包括进度计划与资源配置",
                }
            ],
        },
    )
    import_requirements(project, second, commit=True)
    conflicts = json.loads((project / "data" / "conflicts.json").read_text("utf-8"))
    assert len(conflicts) == 1
    assert conflicts[0]["kind"] == "source_precedence"
    assert conflicts[0]["status"] == "open"
    assert len(conflicts[0]["requirement_ids"]) == 2


def test_reimport_keeps_manual_rejection_and_source_revision(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = project / "batch.json"
    write_json(batch, candidates())
    import_requirements(project, batch, commit=True)
    path = project / "data" / "evidence.json"
    evidence = json.loads(path.read_text(encoding="utf-8"))
    assert all(e["source_sha256"] == hashlib.sha256(b"tender").hexdigest() for e in evidence)
    evidence[0].update(review_status="rejected", notes="审核拒绝", confidence=0.1)
    write_json(path, evidence)
    import_requirements(project, batch, commit=True)
    assert json.loads(path.read_text(encoding="utf-8")) == evidence
    assert build_response_matrix(project)["evidence_rejected"] == [evidence[0]["evidence_id"]]


def _snapshot(root):
    return {p.name: p.read_bytes() for p in (root / "data").glob("*.json")}


def _submit(root, *records):
    path = root / "batch.json"
    write_json(path, {"source_id": SOURCE_ID, "candidates": records})
    return import_requirements(root, path, commit=True)


@pytest.mark.parametrize("change", [
    {"text": "提供施工方案的新要求"},
    {"excerpt": "施工组织设计应包括进度计划与资源配置"},
    {"mandatory": False},
])
def test_candidate_id_collision_does_not_inherit_review(tmp_path, change):
    project = make_project(tmp_path)
    candidate = dict(candidates()["candidates"][0], candidate_id="A")
    _submit(project, candidate)
    path = project / "data/requirements.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    records[0].update(status="verified", notes="已核准", target_section="现场部署")
    write_json(path, records)
    before = _snapshot(project)
    replay = _submit(project, candidate)
    assert replay["candidates"][0]["already_applied"]
    assert _snapshot(project) == before
    with pytest.raises(RequirementImportError) as exc:
        _submit(project, dict(candidate, **change), candidates()["candidates"][1])
    assert exc.value.details["issues"][0]["code"] == "candidate_identity_conflict"
    assert _snapshot(project) == before


def test_short_ids_replacement_replay_forks_and_cycles(tmp_path):
    project = make_project(tmp_path)
    a = dict(candidates()["candidates"][0], candidate_id="A")
    b = dict(a, candidate_id="B", supersedes="req-A")
    c = dict(b, candidate_id="C")
    assert _submit(project, a)["candidates"][0]["req_id"] == "req-A"
    before = _snapshot(project)
    for batch in ((b, c), (dict(a, supersedes="req-A"),), (dict(a, candidate_id="cand-A"),)):
        with pytest.raises(RequirementImportError):
            _submit(project, *batch)
        assert _snapshot(project) == before
    assert _submit(project, b)["candidates"][0]["req_id"] == "req-B"
    before = _snapshot(project)
    _submit(project, b)
    assert _snapshot(project) == before
    for record in (c, dict(a, supersedes="req-B")):
        with pytest.raises(RequirementImportError):
            _submit(project, record)
        assert _snapshot(project) == before
    assert build_response_matrix(project)["summary"]["mandatory_total"] == 1


def test_reject_existing_cycle_before_candidate_registration(tmp_path):
    project = make_project(tmp_path)
    a = dict(candidates()["candidates"][0], candidate_id="A")
    _submit(project, a)
    path = project / "data/requirements.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    records[0].update(supersedes="req-A", superseded_by="req-A")
    write_json(path, records)
    before = _snapshot(project)
    with pytest.raises(RequirementImportError) as exc:
        _submit(project, dict(a, candidate_id="B"))
    assert exc.value.code == "requirement_chain_invalid"
    assert _snapshot(project) == before


def test_req_import_cli_dry_run(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    batch = tmp_path / "batch.json"
    write_json(batch, candidates())
    code = main(["req-import", "--project", str(project), "--file", str(batch), "--json"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["verified"] == 2
