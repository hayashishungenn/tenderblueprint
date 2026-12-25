"""招标要求候选导入与确定性校验测试。"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.ingest.indexer import index_inputs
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


Q1_MARKER = "合成标记-MIRA-Q1-7F3A9C"
Q1_PAGE2 = f"第二页施工组织设计专项响应要求：{Q1_MARKER}。"


def _make_q1_two_page_pdf(project: Path) -> Path:
    typ = project / "build" / "mira_q1_pdf.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(
        '#set page(paper: "a4")\n'
        '#set text(font: ("SimSun", "Source Han Sans"), size: 12pt, lang: "zh")\n'
        "第一页通用说明，不包含后页标记。\n#pagebreak()\n"
        f"{Q1_PAGE2}\n",
        encoding="utf-8",
    )
    out = project / "input" / "tender.pdf"
    subprocess.run(
        ["typst", "compile", str(typ), str(out)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return out


def _make_q1_blank_pdf(project: Path) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    out = project / "input" / "blank.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as fh:
        writer.write(fh)
    return out


def _q1_candidate(source_id: str, **overrides) -> dict:
    candidate = {
        "category": "REQ",
        "text": "施工组织设计专项响应要求",
        "mandatory": True,
        "applicability": "applicable",
        "locator": {"page": 2, "clause": "3.2.1"},
        "excerpt": f"第二页施工组织设计专项响应要求：{Q1_MARKER}",
        "target_section": "施工部署",
    }
    candidate.update(overrides)
    return candidate


def _q1_preview(project: Path, source_id: str, raw: dict, name: str, capsys):
    batch = project / "build" / f"mira_q1_{name}.json"
    write_json(batch, {"source_id": source_id, "candidates": [raw]})
    code = main(
        ["req-import", "--project", str(project), "--file", str(batch), "--json"]
    )
    captured = capsys.readouterr()
    return code, json.loads(captured.out)


def test_mira_q1_native_pdf_index_relative_and_preview_candidates(tmp_path, capsys) -> None:
    project = tmp_path / "project"
    init_project(project, name="Q1原生PDF索引")
    _make_q1_two_page_pdf(project)
    _make_q1_blank_pdf(project)
    index_inputs(project)

    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    by_path = {item["path"]: item for item in sources}
    source_id = by_path["input/tender.pdf"]["source_id"]
    blank_id = by_path["input/blank.pdf"]["source_id"]
    index = json.loads((project / "analysis" / "index.json").read_text(encoding="utf-8"))
    pdf_index = next(item for item in index["sources"] if item["source_id"] == source_id)
    assert [p["page"] for p in pdf_index["pages"]] == [1, 2]
    page_one, page_two = pdf_index["pages"]
    assert page_one["text_path"] == f"analysis/text/{source_id}/p0001.txt"
    assert page_two["text_path"] == f"analysis/text/{source_id}/p0002.txt"
    for entry in (page_one, page_two):
        rel = entry["text_path"]
        assert not Path(rel).is_absolute()
        assert ":" not in rel and "\\" not in rel
        assert ".." not in rel.split("/")
        resolved = (project / rel).resolve()
        resolved.relative_to(project.resolve())
    first_text = (project / page_one["text_path"]).read_text(encoding="utf-8")
    second_text = (project / page_two["text_path"]).read_text(encoding="utf-8")
    assert Q1_MARKER not in first_text
    assert Q1_MARKER in second_text

    code, report = _q1_preview(project, source_id, _q1_candidate(source_id), "correct", capsys)
    assert code == 0
    assert report["counts"] == {"total": 1, "verified": 1, "needs_check": 0, "rejected": 0}
    assert report["candidates"][0]["status"] == "verified"
    assert not report["issues"]

    code, report = _q1_preview(
        project,
        source_id,
        _q1_candidate(source_id, locator={"clause": "3.2.1"}),
        "clause_only",
        capsys,
    )
    assert code == 0
    assert report["counts"]["verified"] == 1

    code, report = _q1_preview(
        project,
        source_id,
        _q1_candidate(source_id, locator={"page": 1, "clause": "3.2.1"}),
        "wrong_page",
        capsys,
    )
    assert code == 1
    assert report["counts"]["rejected"] == 1
    assert report["candidates"][0]["status"] == "rejected"
    assert any(issue["code"] == "excerpt_not_found" for issue in report["issues"])

    code, report = _q1_preview(
        project,
        source_id,
        _q1_candidate(
            source_id,
            excerpt="第二页施工组织设计专项响应要求：合成标记-MIRA-Q1-7F3A9D",
        ),
        "wrong_text",
        capsys,
    )
    assert code == 1
    assert report["counts"]["rejected"] == 1
    assert any(issue["code"] == "excerpt_not_found" for issue in report["issues"])

    code, report = _q1_preview(
        project,
        blank_id,
        _q1_candidate(
            blank_id,
            locator={"page": 1, "clause": "空白页"},
            excerpt="空白页没有可验证的原文摘录",
        ),
        "blank",
        capsys,
    )
    assert code == 0
    assert report["counts"] == {"total": 1, "verified": 0, "needs_check": 1, "rejected": 0}
    candidate = report["candidates"][0]
    assert candidate["status"] == "needs_check"
    assert any(
        warning["code"] == "excerpt_unverifiable"
        for warning in candidate["warnings"]
    )


def test_mira_q1_native_pdf_rejects_absolute_and_traversal_paths(tmp_path, capsys) -> None:
    project = tmp_path / "project"
    init_project(project, name="Q1路径守卫")
    _make_q1_two_page_pdf(project)
    index_inputs(project)
    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    source_id = next(item["source_id"] for item in sources if item["path"] == "input/tender.pdf")
    index_path = project / "analysis" / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    source_entry = next(item for item in index["sources"] if item["source_id"] == source_id)
    relative_page_file = project / source_entry["pages"][1]["text_path"]
    outside = tmp_path / "outside-q1.txt"
    outside.write_text(Q1_PAGE2, encoding="utf-8")

    for bad_path in (str(relative_page_file.resolve()), "../outside-q1.txt"):
        source_entry["pages"][1]["text_path"] = bad_path
        write_json(index_path, index)
        code, report = _q1_preview(
            project, source_id, _q1_candidate(source_id), "bad_path", capsys
        )
        assert code == 0
        assert report["counts"]["verified"] == 0
        candidate = report["candidates"][0]
        assert candidate["status"] == "needs_check"
        assert any(
            warning["code"] == "excerpt_unverifiable"
            for warning in candidate["warnings"]
        )

    index_inputs(project)
    restored = json.loads(index_path.read_text(encoding="utf-8"))
    restored_entry = next(item for item in restored["sources"] if item["source_id"] == source_id)
    assert restored_entry["pages"][1]["text_path"] == f"analysis/text/{source_id}/p0002.txt"
    code, report = _q1_preview(project, source_id, _q1_candidate(source_id), "restored", capsys)
    assert code == 0
    assert report["counts"]["verified"] == 1
