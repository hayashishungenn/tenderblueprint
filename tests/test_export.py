"""export 正式交付闸门、哈希绑定、事务发布与草稿测试。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")

from tenderblueprint.cli import main
from tenderblueprint.evaluation.review import (
    ROLE_TASKS,
    build_review_plan,
    update_role_signoff,
)
from tenderblueprint.quality.export import ExportError, export_project
from tenderblueprint.quality.visual_review import update_page_status
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def data_hashes(project: Path, names: tuple[str, ...]) -> dict[str, str | None]:
    result = {}
    for name in names:
        path = project / "data" / name
        result[name] = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        )
    return result


def strip_creator_metadata(path: Path) -> None:
    """R2.1.2 后 require_anonymity 按暗标检查：去 Typst 默认 Creator。

    须在 review 签认（refresh_review）之前调用，否则 PDF 哈希变化
    使签认失效。与 test_s47_export.strip_creator_metadata 同口径。
    """
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(path))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    meta = {
        k: v for k, v in dict(reader.metadata or {}).items()
        if k not in ("/Creator", "/Author", "/Producer", "/Title", "/Subject", "/Keywords")
    }
    writer.add_metadata(meta)
    with path.open("wb") as fh:
        writer.write(fh)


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


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def approve_all_roles(project: Path, reviewer: str = "测试审核人") -> dict:
    plan = None
    for item in ROLE_TASKS:
        plan = update_role_signoff(
            project, item["role"], "approved", reviewer=reviewer
        )
    assert plan is not None
    return plan


def load_review_plan(project: Path) -> dict:
    return json.loads(
        (project / "review" / "review-plan.json").read_text(encoding="utf-8")
    )


def write_review_plan(project: Path, plan: dict) -> None:
    write_json(project / "review" / "review-plan.json", plan)


def synthetic_build_report(project: Path) -> dict:
    from pypdf import PdfReader
    from tenderblueprint.typesetting.build_inputs import authoring_inputs, source_inputs, project_hashes

    config = json.loads((project / "data/document_config.json").read_bytes())
    for rel in ["typesetting/document/main.typ", *(ch["path"] for ch in config["chapters"])]:
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("合成测试 PDF", encoding="utf-8")
    pdf = project / "build/document/main.pdf"
    return {
        "fixture": True, "mode": "document", "pages": len(PdfReader(pdf).pages),
        "pdf_sha256": file_sha256(pdf), "blockers": False,
        "typography_checks": {"status": "skipped", "problems": []},
        "build_inputs": {"version": 1, **source_inputs(project, config),
                         "authoring": authoring_inputs(project),
                         "compiler": project_hashes(project, ["typesetting/document/main.typ"])},
    }


def refresh_review(project: Path, reviewer: str = "测试审核人") -> None:
    report = project / "build/document/report.json"
    if report.is_file() and json.loads(report.read_bytes()).get("fixture"):
        write_json(report, synthetic_build_report(project))
    build_review_plan(project)
    data = json.loads(
        (project / "review" / "visual-review.json").read_text(encoding="utf-8")
    )
    for mode, doc in (data.get("documents") or {}).items():
        for page in doc.get("pages") or []:
            update_page_status(
                project,
                page["page"],
                "reviewed",
                "测试逐页检查",
                mode=mode,
                reviewer=reviewer,
            )
    approve_all_roles(project, reviewer=reviewer)


def make_project(tmp_path: Path, formal: bool = True) -> Path:
    init_project(tmp_path, name="交付测试")
    write_json(
        tmp_path / "data" / "document_config.json",
        {
            "title": "交付测试",
            "bid_mode": "bright",
            "chapters": [{"id": "ch1", "path": "chapters/01.typ"}],
        },
    )
    make_pdf(tmp_path / "build" / "document" / "main.pdf")
    if formal:
        write_json(tmp_path / "build/document/report.json", synthetic_build_report(tmp_path))
        write_json(
            tmp_path / "review" / "scoring-report.json",
            {
                "blockers": False,
                "unknown_ids": [],
                "total_max": 35,
                "input_sha256": data_hashes(
                    tmp_path,
                    ("criteria.json", "scoring_rules.json", "evidence.json", "sources.json"),
                ),
            },
        )
        write_json(
            tmp_path / "analysis" / "response-matrix.json",
            {
                "summary": {"blockers": False},
                "rows": [],
                "input_sha256": data_hashes(
                    tmp_path,
                    (
                        "requirements.json",
                        "criteria.json",
                        "evidence.json",
                        "content_blocks.json",
                        "conflicts.json",
                        "open_questions.json",
                        "missing_data.json",
                        "boq_items.json",
                        "units.json",
                    ),
                ),
            },
        )
        write_json(
            tmp_path / "build" / "document" / "page-index.json",
            [{"chapter_id": "ch1", "title": "正文", "start_page": 1}],
        )
        refresh_review(tmp_path)
    return tmp_path


def test_formal_export(tmp_path) -> None:
    project = make_project(tmp_path)
    manifest = export_project(project)
    assert manifest["draft"] is False
    assert manifest["files"][0]["pages"] == 1
    assert len(manifest["files"][0]["sha256"]) == 64
    assert (project / "deliverables" / "public" / "manifest.json").is_file()
    assert (project / "deliverables" / "internal" / "export-record.json").is_file()
    public = json.loads(
        (project / "deliverables" / "public" / "manifest.json").read_text("utf-8")
    )
    assert "project_id" not in public and "name" not in public
    assert "source" not in public["files"][0]
    assert "pdf_checks" not in public["files"][0]
    assert load_state(project)["stages"]["delivery"]["status"] == "completed"


def test_draft_export_without_review(tmp_path) -> None:
    project = make_project(tmp_path, formal=False)
    manifest = export_project(project, draft=True)
    assert manifest["draft"] is True
    assert "-DRAFT" in manifest["files"][0]["output"]
    assert (project / "deliverables" / "draft" / "manifest.json").is_file()
    assert not (project / "deliverables" / "public" / "manifest.json").exists()
    assert load_state(project)["stages"]["delivery"]["status"] == "needs_review"


def test_formal_requires_review(tmp_path) -> None:
    project = make_project(tmp_path, formal=False)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_plan_missing"


def test_blockers_prevent_formal(tmp_path) -> None:
    project = make_project(tmp_path)
    path = project / "review" / "review-plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["blockers"] = True
    plan["blocking_issues"] = [{"issue_id": "i-1"}]
    write_json(path, plan)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_blockers"


def test_bad_review_json_fails_closed(tmp_path) -> None:
    project = make_project(tmp_path)
    (project / "review" / "review-plan.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "artifact_json_invalid"




def test_export_cli(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    assert main(["export", "--project", str(project), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["draft"] is False


def test_pdf_quality_blocks_blank(tmp_path) -> None:
    project = make_project(tmp_path)
    make_pdf(project / "build" / "document" / "main.pdf", text=False)
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "pdf_quality_failed"
    assert any(i["code"] == "pdf_no_text" for i in exc.value.details["issues"])


def test_formal_export_requires_visual_review(tmp_path) -> None:
    project = make_project(tmp_path)
    (project / "review" / "visual-review.json").unlink()
    build_review_plan(project)
    approve_all_roles(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "visual_review_incomplete"


def test_stale_pdf_blocks_after_review(tmp_path) -> None:
    project = make_project(tmp_path)
    make_pdf(project / "build" / "document" / "main.pdf", content="评审后改动")
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "artifact_hash_mismatch"
    mismatches = exc.value.details.get("mismatches") or []
    assert any(item.get("artifact") == "document_pdf" for item in mismatches)


def test_synthetic_review_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    data = json.loads(
        (project / "review" / "visual-review.json").read_text(encoding="utf-8")
    )
    data["documents"]["document"]["pages"][0]["synthetic"] = True
    write_json(project / "review" / "visual-review.json", data)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert any(
        i["code"] == "visual_review_synthetic"
        for i in exc.value.details["issues"]
    )


def test_export_blocks_anonymity_hits(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "persons.json",
        [{"person_id": "p1", "name": "张三", "role": "项目经理"}],
    )
    make_pdf(project / "build" / "document" / "main.pdf", content="项目经理：张三")
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project, require_anonymity=True)
    assert exc.value.code == "anonymity_hits"
    assert exc.value.details["summary"]["P0"] == 1
    report = json.loads(
        (project / "review" / "anonymity-report.json").read_text(encoding="utf-8")
    )
    assert report["summary"]["hits"] >= 1

    make_pdf(project / "build" / "document" / "main.pdf", content="项目经理：已脱敏")
    # R2.1.2：require_anonymity 按暗标检查 Creator，去元数据后签认。
    strip_creator_metadata(project / "build" / "document" / "main.pdf")
    refresh_review(project)
    manifest = export_project(project, require_anonymity=True)
    assert manifest["public_manifest"]["anonymity"]["summary"]["hits"] == 0


def test_anonymous_policy_requires_scan(tmp_path) -> None:
    project = make_project(tmp_path)
    config = json.loads(
        (project / "data" / "document_config.json").read_text(encoding="utf-8")
    )
    config["bid_mode"] = "anonymous"
    write_json(project / "data" / "document_config.json", config)
    refresh_review(project)
    write_json(
        project / "data" / "persons.json",
        [{"person_id": "p1", "name": "张三", "role": "项目经理"}],
    )
    make_pdf(project / "build" / "document" / "main.pdf", content="项目经理：张三")
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "anonymity_hits"


def test_missing_bid_mode_fails_closed(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "document_config.json",
        {"title": "交付测试", "chapters": [{"path": "x.typ"}]},
    )
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "bid_mode_missing"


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


Q3_TERM = "合成禁用词-Q3-7A9F"


def _q3_project(tmp_path: Path) -> tuple[Path, Path]:
    project = tmp_path / "project"
    project.mkdir()
    init_project(project, name="Q3暗标书签测试")
    terms = tmp_path / "mira_q3_terms.json"
    write_json(terms, {"terms": [{"term": Q3_TERM, "severity": "P0"}]})
    return project, terms


def _q3_pdf(path: Path, outlines: list[tuple[str, int, object | None]] | None = None) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    writer.add_metadata({"/Title": "合成无敏感词文档", "/Author": "合成测试"})
    for title, page_number, parent in outlines or []:
        writer.add_outline_item(
            title=title,
            page_number=page_number,
            parent=parent,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _q3_run(project: Path, pdf: Path, terms: Path, capsys) -> tuple[int, dict]:
    code = main(
        [
            "anonymity",
            "--project",
            str(project),
            "--pdf",
            str(pdf),
            "--terms",
            str(terms),
            "--strict",
            "--json",
        ]
    )
    capsys.readouterr()
    report = json.loads(
        (project / "review" / "anonymity-report.json").read_text(encoding="utf-8")
    )
    return code, report


def test_mira_q3_anonymity_outline_clean_and_deep_term(tmp_path, capsys) -> None:
    project, terms = _q3_project(tmp_path)
    pdf_dir = tmp_path / "q3_pdfs"

    no_bookmark = _q3_pdf(pdf_dir / "mira_q3_none.pdf")
    one_level = _q3_pdf(
        pdf_dir / "mira_q3_one.pdf",
        [("一级书签", 0, None)],
    )

    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    writer.add_metadata({"/Title": "合成中文多级文档", "/Author": "合成测试"})
    parent = writer.add_outline_item(title="第一章", page_number=0)
    child = writer.add_outline_item(title="第一章第一节", page_number=1, parent=parent)
    writer.add_outline_item(title="第一章第一节第一目", page_number=0, parent=child)
    nested_cn = pdf_dir / "mira_q3_nested_cn.pdf"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    with nested_cn.open("wb") as fh:
        writer.write(fh)

    deep_writer = PdfWriter()
    deep_writer.add_blank_page(width=595, height=842)
    deep_writer.add_blank_page(width=595, height=842)
    deep_writer.add_metadata({"/Title": "合成深层书签文档", "/Author": "合成测试"})
    deep_parent = deep_writer.add_outline_item(title="普通一级书签", page_number=0)
    deep_child = deep_writer.add_outline_item(
        title="普通二级书签", page_number=1, parent=deep_parent
    )
    deep_writer.add_outline_item(
        title=Q3_TERM, page_number=0, parent=deep_child
    )
    deep_term = pdf_dir / "mira_q3_deep_term.pdf"
    with deep_term.open("wb") as fh:
        deep_writer.write(fh)

    for pdf in (no_bookmark, one_level, nested_cn):
        code, report = _q3_run(project, pdf, terms, capsys)
        assert code == 0
        summary = report["summary"]
        assert summary["unknowns"] == 0
        assert summary["complete"] is True
        assert summary["hits"] == 0
        assert not any(
            unknown.get("kind") == "outline_scan_failed"
            for item in report["files"]
            for unknown in item.get("unknowns") or []
        )

    code, report = _q3_run(project, deep_term, terms, capsys)
    assert code == 1
    summary = report["summary"]
    assert summary["unknowns"] == 0
    assert summary["complete"] is True
    assert summary["P0"] >= 1
    bookmark_hits = [
        hit
        for item in report["files"]
        for hit in item["hits"]
        if hit["location"] == "书签" and hit["term"] == Q3_TERM and hit["severity"] == "P0"
    ]
    assert bookmark_hits
    assert not any(
        unknown.get("kind") == "outline_scan_failed"
        for item in report["files"]
        for unknown in item.get("unknowns") or []
    )


def test_mira_q3_anonymity_outline_read_failure_blocks(tmp_path, capsys, monkeypatch) -> None:
    project, terms = _q3_project(tmp_path)
    pdf = _q3_pdf(tmp_path / "q3_failure.pdf", [("一级书签", 0, None)])

    def fail_outline(_items):
        raise RuntimeError("合成书签读取失败")

    monkeypatch.setattr("tenderblueprint.quality.anonymity._outline_titles", fail_outline)
    code, report = _q3_run(project, pdf, terms, capsys)
    assert code == 1
    summary = report["summary"]
    assert summary["unknowns"] >= 1
    assert summary["complete"] is False
    unknowns = [
        unknown
        for item in report["files"]
        for unknown in item.get("unknowns") or []
    ]
    assert any(unknown.get("kind") == "outline_scan_failed" for unknown in unknowns)


def test_mira_q3_outline_unknown_blocks_export(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    report = _fake_anonymity_report("outline_scan_failed")

    def fake_scan(root, pdf_paths=None, terms_path=None):
        return report

    monkeypatch.setattr("tenderblueprint.quality.export.scan_anonymity", fake_scan)
    with pytest.raises(ExportError) as exc:
        export_project(project, require_anonymity=True)
    assert exc.value.code == "anonymity_unknown"




def test_transaction_preserves_public_on_pdf_failure(tmp_path) -> None:
    project = make_project(tmp_path)
    refresh_review(project)
    export_project(project)
    public = project / "deliverables" / "public"
    before = {
        path.name: path.read_bytes() for path in public.iterdir() if path.is_file()
    }
    (project / "build" / "document" / "main.pdf").write_bytes(b"broken-pdf")
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code in ("pdf_invalid", "artifact_hash_mismatch")
    after = {
        path.name: path.read_bytes() for path in public.iterdir() if path.is_file()
    }
    assert after == before
    assert not list((project / "deliverables").glob(".*-staging-*"))


def test_scoring_and_matrix_blockers_stop_formal(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "review" / "scoring-report.json",
        {"blockers": True, "unknown_ids": [], "total_max": 35},
    )
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "scoring_blockers"

    project = make_project(tmp_path / "matrix")
    write_json(
        project / "analysis" / "response-matrix.json",
        {"summary": {"blockers": True}, "rows": []},
    )
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "response_matrix_blockers"


def test_invalid_page_index_stops_formal(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "build" / "document" / "page-index.json",
        [{"chapter_id": "ch1", "start_page": 9}],
    )
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "page_index_invalid"


def test_review_plan_inconsistent_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    path = project / "review" / "review-plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["blockers"] = False
    plan["blocking_issues"] = [{"issue_id": "p1", "priority": "P1"}]
    write_json(path, plan)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_plan_inconsistent"


def test_changed_input_invalidates_scoring(tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(project / "data" / "evidence.json", [{"evidence_id": "late"}])
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "artifact_hash_mismatch"
    artifacts = {item["artifact"] for item in exc.value.details["mismatches"]}
    assert any("scoring_report_inputs:evidence.json" == a for a in artifacts) or any(
        "response_matrix_inputs:evidence.json" == a for a in artifacts
    )


def test_visual_page_bool_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    path = project / "review" / "visual-review.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["documents"]["document"]["pages"][0]["page"] = True
    write_json(path, data)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "visual_review_incomplete"
    assert any(
        item["code"] == "visual_review_page_numbers_invalid"
        for item in exc.value.details["issues"]
    )


def test_publish_rollback_restores_previous_export(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    refresh_review(project)
    export_project(project)
    public = project / "deliverables" / "public"
    before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in public.iterdir()
        if path.is_file()
    }

    import tenderblueprint.quality.export as export_module

    real_replace = export_module.os.replace

    def failing_replace(source, target):
        if Path(target).suffix == ".pdf":
            raise OSError("simulated PDF publish failure")
        return real_replace(source, target)

    monkeypatch.setattr(export_module.os, "replace", failing_replace)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "export_publish_failed"
    after = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in public.iterdir()
        if path.is_file()
    }
    assert after == before


def _fake_anonymity_report(kind: str, sha256: str = "a" * 64) -> dict:
    is_image = kind == "image_unscanned"
    return {
        "generated_at": "2026-01-01T00:00:00Z",
        "project_id": None,
        "summary": {
            "files": 1,
            "terms": 1,
            "hits": 0,
            "P0": 0,
            "P1": 0,
            "unknowns": 1,
            "image_pages": 1 if is_image else 0,
            "complete": False,
        },
        "terms": [
            {
                "term": "张三",
                "category": "person_name",
                "severity": "P0",
                "source": "persons.json",
            }
        ],
        "files": [
            {
                "file": "build/document/main.pdf",
                "sha256": sha256,
                "pages": 1,
                "hits": [],
                "hit_count": 0,
                "unknowns": [
                    {
                        "kind": kind,
                        "message": "x",
                        **({"page": 1} if is_image else {}),
                    }
                ],
                "complete": False,
                "image_pages": [1] if is_image else [],
            }
        ],
        "limitations": ["机器未命中不能证明暗标合规，必须结合逐页视觉审核"],
    }


def test_anonymity_non_image_unknown_blocks(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    report = _fake_anonymity_report("metadata_scan_failed")

    def fake_scan(root, pdf_paths=None, terms_path=None):
        return report

    monkeypatch.setattr(
        "tenderblueprint.quality.export.scan_anonymity", fake_scan
    )
    with pytest.raises(ExportError) as exc:
        export_project(project, require_anonymity=True)
    assert exc.value.code == "anonymity_unknown"


def test_anonymity_image_unknown_allows(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    strip_creator_metadata(project / "build" / "document" / "main.pdf")
    # R2.1.4 后签审哈希含各配置/预筛，去元数据后须刷新签认。
    refresh_review(project)
    document_sha = file_sha256(project / "build" / "document" / "main.pdf")
    report = _fake_anonymity_report("image_unscanned", sha256=document_sha)

    def fake_scan(root, pdf_paths=None, terms_path=None):
        return report

    monkeypatch.setattr(
        "tenderblueprint.quality.export.scan_anonymity", fake_scan
    )
    manifest = export_project(project, require_anonymity=True)
    assert manifest["draft"] is False
    assert manifest["public_manifest"]["anonymity"]["summary"]["hits"] == 0
    assert manifest["public_manifest"]["anonymity"]["summary"]["P0"] == 0
    assert manifest["public_manifest"]["anonymity"]["summary"]["P1"] == 0


def test_r303_all_roles_approved_formal_export_succeeds(tmp_path) -> None:
    project = make_project(tmp_path)
    plan = load_review_plan(project)
    document_sha = file_sha256(project / "build" / "document" / "main.pdf")
    assert plan["blockers"] is False
    assert [task["role"] for task in plan["tasks"]] == [
        item["role"] for item in ROLE_TASKS
    ]
    for task in plan["tasks"]:
        assert task["status"] == "approved"
        assert task["reviewer"]
        assert task["reviewed_at"]
        assert task["document_pdf_sha256"] == document_sha
        assert task["synthetic"] is False
    manifest = export_project(project)
    assert manifest["draft"] is False


def test_r303_task_tampering_blocks_formal_export(tmp_path) -> None:
    project = make_project(tmp_path)
    original = load_review_plan(project)
    cases = [
        ("pending", lambda task: task.update(status="pending"), "review_task_pending"),
        (
            "rejected",
            lambda task: task.update(status="rejected"),
            "review_task_rejected",
        ),
        (
            "missing_reviewer",
            lambda task: task.update(reviewer=None),
            "review_task_reviewer_missing",
        ),
        (
            "blank_reviewer",
            lambda task: task.update(reviewer="  "),
            "review_task_reviewer_missing",
        ),
        (
            "missing_reviewed_at",
            lambda task: task.update(reviewed_at=None),
            "review_task_reviewed_at_missing",
        ),
        (
            "missing_document_hash",
            lambda task: task.pop("document_pdf_sha256", None),
            "review_task_hash_missing",
        ),
        (
            "null_document_hash",
            lambda task: task.update(document_pdf_sha256=None),
            "review_task_hash_missing",
        ),
        (
            "document_hash_mismatch",
            lambda task: task.update(document_pdf_sha256="0" * 64),
            "review_task_hash_mismatch",
        ),
        (
            "synthetic_true",
            lambda task: task.update(synthetic=True),
            "review_task_synthetic",
        ),
        (
            "synthetic_not_bool",
            lambda task: task.update(synthetic="false"),
            "review_task_synthetic_invalid",
        ),
        (
            "invalid_status",
            lambda task: task.update(status="pass"),
            "review_task_status_invalid",
        ),
    ]
    for label, mutate, expected_code in cases:
        plan = json.loads(json.dumps(original))
        # 模拟手工篡改：只改任务字段并保持 blockers=false，任务校验必须独立阻断
        plan["blockers"] = False
        mutate(plan["tasks"][0])
        write_review_plan(project, plan)
        with pytest.raises(ExportError) as exc:
            export_project(project)
        assert exc.value.code == expected_code, label
    write_review_plan(project, original)




def test_r303_pending_signoff_via_api_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    role = ROLE_TASKS[0]["role"]
    plan = update_role_signoff(project, role, "pending")
    task = next(item for item in plan["tasks"] if item["role"] == role)
    assert task["status"] == "pending"
    assert task["reviewer"] is None
    assert plan["blockers"] is True
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_blockers"


def test_r303_rejected_signoff_via_api_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    role = ROLE_TASKS[0]["role"]
    plan = update_role_signoff(project, role, "rejected", reviewer="测试审核人")
    task = next(item for item in plan["tasks"] if item["role"] == role)
    assert task["status"] == "rejected"
    assert plan["blockers"] is True
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_blockers"


def test_r303_synthetic_signoff_via_api_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    role = ROLE_TASKS[0]["role"]
    plan = update_role_signoff(
        project, role, "approved", reviewer="测试审核人", synthetic=True
    )
    task = next(item for item in plan["tasks"] if item["role"] == role)
    assert task["synthetic"] is True
    assert plan["blockers"] is True
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "review_blockers"


def test_r303_strict_image_unscanned_without_evidence_blocks(
    tmp_path, monkeypatch
) -> None:
    project = make_project(tmp_path)
    report = _fake_anonymity_report("image_unscanned", sha256="b" * 64)

    def fake_scan(root, pdf_paths=None, terms_path=None):
        return report

    monkeypatch.setattr(
        "tenderblueprint.quality.export.scan_anonymity", fake_scan
    )
    with pytest.raises(ExportError) as exc:
        export_project(project, require_anonymity=True)
    assert exc.value.code == "anonymity_unknown"
    assert exc.value.details["image_unknowns_without_evidence"]
    written = json.loads(
        (project / "review" / "anonymity-report.json").read_text(encoding="utf-8")
    )
    assert written["files"][0]["unknowns"][0]["kind"] == "image_unscanned"


def test_r303_strict_image_unscanned_with_evidence_allows(
    tmp_path, monkeypatch
) -> None:
    project = make_project(tmp_path)
    strip_creator_metadata(project / "build" / "document" / "main.pdf")
    refresh_review(project)
    document_sha = file_sha256(project / "build" / "document" / "main.pdf")
    report = _fake_anonymity_report("image_unscanned", sha256=document_sha)

    def fake_scan(root, pdf_paths=None, terms_path=None):
        return report

    monkeypatch.setattr(
        "tenderblueprint.quality.export.scan_anonymity", fake_scan
    )
    manifest = export_project(project, require_anonymity=True)
    assert manifest["draft"] is False
    assert manifest["public_manifest"]["anonymity"]["summary"]["hits"] == 0


def test_r303_non_strict_image_unscanned_record_does_not_block(
    tmp_path, monkeypatch
) -> None:
    project = make_project(tmp_path)
    report = _fake_anonymity_report("image_unscanned", sha256="b" * 64)
    write_json(project / "review" / "anonymity-report.json", report)
    calls = []

    def fake_scan(root, pdf_paths=None, terms_path=None):
        calls.append(True)
        return report

    monkeypatch.setattr(
        "tenderblueprint.quality.export.scan_anonymity", fake_scan
    )
    manifest = export_project(project)
    assert manifest["draft"] is False
    assert calls == []
    assert manifest["public_manifest"]["anonymity"] is None
    written = json.loads(
        (project / "review" / "anonymity-report.json").read_text(encoding="utf-8")
    )
    assert written["files"][0]["unknowns"][0]["kind"] == "image_unscanned"


def test_r303_stale_signoff_after_pdf_change_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    make_pdf(project / "build" / "document" / "main.pdf", content="评审后改动")
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "artifact_hash_mismatch"
    mismatches = exc.value.details.get("mismatches") or []
    assert any(item.get("artifact") == "document_pdf" for item in mismatches)
    plan = build_review_plan(project)
    assert plan["blockers"] is True
    assert all(task["status"] == "pending" for task in plan["tasks"])
