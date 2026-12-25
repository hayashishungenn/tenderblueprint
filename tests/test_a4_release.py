"""真实编译，审核记录限定于合成工程。"""
import hashlib
import json
import shutil

import pytest
from pypdf import PdfReader

from tenderblueprint.typesetting.document import build_document
from test_export import ExportError, export_project, make_project, refresh_review, write_json

pytestmark = pytest.mark.skipif(not shutil.which("typst"), reason="需要 Typst")


def build_case(root, **options):
    make_project(root)
    config = root / "data/document_config.json"
    data = json.loads(config.read_bytes())
    data["chapters"][0]["title"] = "工作计划"
    write_json(config, {**data, **options})
    chapter = root / "chapters/01.typ"
    chapter.parent.mkdir(exist_ok=True)
    chapter.write_text(
        '= 工作计划\n\n#include "/detail.typ"\n\n'
        + "本工程工期为90天，项目经理负责施工现场进度管理，按周组织计划核查。" * 15,
        encoding="utf-8",
    )
    (root / "detail.typ").write_text("进度控制", encoding="utf-8")
    report = build_document(root)
    refresh_review(root)
    return report


def test_reject_over_limit(tmp_path):
    report = build_case(tmp_path, max_pages=1)
    assert report["blockers"] and report["pages"] > 1
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "page_limit_exceeded"
    assert not list((tmp_path / "deliverables/public").glob("*.pdf"))


def test_effective_requirement_binding(tmp_path):
    build_case(tmp_path)
    effective = tmp_path / "analysis/effective-requirements.json"
    write_json(effective, {"requirements": [], "frozen": [], "history": []})
    scoring = tmp_path / "review/scoring-report.json"
    data = json.loads(scoring.read_bytes())
    data["input_sha256"][effective.name] = hashlib.sha256(effective.read_bytes()).hexdigest()
    write_json(scoring, data)
    refresh_review(tmp_path)
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "build_inputs_changed"
    build_document(tmp_path)
    refresh_review(tmp_path)
    export_project(tmp_path)
    write_json(effective, {"requirements": [{"req_id": "must", "effective": True}]})
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "artifact_hash_mismatch"
    refresh_review(tmp_path)
    plan = json.loads((tmp_path / "review/review-plan.json").read_bytes())
    assert plan["blockers"] and plan["writing_audit"]["status"] == "blocked"
    audit = json.loads((tmp_path / "analysis/writing-audit.json").read_bytes())
    assert any(issue["code"] == "coverage_missing" for issue in audit["issues"])


def test_reject_stale_chapter(tmp_path):
    assert not build_case(tmp_path)["blockers"]
    (tmp_path / "unrelated.txt").write_bytes(b"notes")
    export_project(tmp_path)
    public = tmp_path / "deliverables/public"
    before = {p.name: p.read_bytes() for p in public.iterdir() if p.is_file()}
    chapter = tmp_path / "chapters/01.typ"
    chapter.write_text(chapter.read_text(encoding="utf-8").replace("90", "120"), encoding="utf-8")
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "build_inputs_changed"
    assert {p.name: p.read_bytes() for p in public.iterdir() if p.is_file()} == before
    build_document(tmp_path)
    with pytest.raises(ExportError):
        export_project(tmp_path)
    refresh_review(tmp_path)
    export_project(tmp_path)
    pdf, = public.glob("*.pdf")
    text = "".join(page.extract_text() for page in PdfReader(pdf).pages)
    assert "120" in text and "90" not in text
    (tmp_path / "detail.typ").unlink()
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "build_inputs_changed"


def test_source_edit_during_publication(tmp_path, monkeypatch):
    build_case(tmp_path)
    copy = shutil.copy2

    def change_after_copy(source, target):
        result = copy(source, target)
        (tmp_path / "detail.typ").write_text("变更", encoding="utf-8")
        return result

    monkeypatch.setattr(shutil, "copy2", change_after_copy)
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "build_inputs_changed"
    assert not list((tmp_path / "deliverables/public").glob("*.pdf"))


def test_unbound_ordinary_build(tmp_path):
    make_project(tmp_path)
    path = tmp_path / "build/document/report.json"
    report = json.loads(path.read_bytes())
    path.unlink()
    refresh_review(tmp_path)
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "build_report_missing"
    del report["fixture"], report["build_inputs"]
    write_json(path, report)
    refresh_review(tmp_path)
    with pytest.raises(ExportError) as exc:
        export_project(tmp_path)
    assert exc.value.code == "build_inputs_changed"


def test_commitment_requires_matching_pdf_and_evidence(tmp_path):
    from tenderblueprint.evaluation.review import build_review_plan
    from tenderblueprint.requirements.authoring_progress import confirm_step_in_project, load_progress

    build_case(tmp_path)
    evidence = [{"evidence_id": "e1", "source_id": "s1", "review_status": "verified",
                 "locator": {"page": 1}, "excerpt": "合成工期依据"}]
    write_json(tmp_path / "data/evidence.json", evidence)
    write_json(tmp_path / "data/engineering_facts.json", [
        {"fact_id": "duration", "value": 90, "unit": "日历天", "status": "confirmed",
         "evidence_ids": ["e1"], "subject": "施工工期"}])
    text = "本工程总工期承诺为90日历天。"
    write_json(tmp_path / "data/content_blocks.json", [
        {"block_id": "b1", "chapter": "ch1", "status": "draft",
         "fact_ids": ["duration"], "requirement_ids": ["r1"], "text": text}])
    detail = tmp_path / "detail.typ"
    detail.write_text('#metadata((block_id: "b1"))\n' + text, encoding="utf-8")
    build_document(tmp_path)
    assert build_review_plan(tmp_path)["writing_audit"]["status"] == "checked"
    detail.write_text(detail.read_text(encoding="utf-8").replace("90", "120"), encoding="utf-8")
    build_document(tmp_path)
    audit = build_review_plan(tmp_path)["writing_audit"]
    assert audit["summary"]["by_code"]["commitment_text_mismatch"] == 1
    confirm_step_in_project(tmp_path, "ingest", reviewer="审查测试", input_digest="prior")
    evidence[0]["review_status"] = "rejected"
    write_json(tmp_path / "data/evidence.json", evidence)
    assert build_review_plan(tmp_path)["writing_audit"]["status"] == "blocked"
    assert load_progress(tmp_path)["steps"][0]["status"] == "pending_review"
