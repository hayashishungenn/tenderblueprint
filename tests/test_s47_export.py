"""S47 交付侧：纯图册/双模式正式导出、模式切换残留与 compose→build 绑定。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")

from tenderblueprint.evaluation.review import ROLE_TASKS, build_review_plan, update_role_signoff
from tenderblueprint.quality.export import ExportError, export_project
from tenderblueprint.quality.visual_review import update_page_status
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def data_hashes(project: Path, names: tuple[str, ...]) -> dict[str, str | None]:
    result = {}
    for name in names:
        path = project / "data" / name
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    return result


def make_pdf(path: Path, content: str = "合成测试 PDF") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    typ = path.with_suffix(".typ")
    typ.write_text(
        '#set page(paper: "a4")\n#set text(font: ("SimSun",), lang: "zh")\n' f"{content}\n",
        encoding="utf-8",
    )
    subprocess.run(["typst", "compile", str(typ), str(path)], check=True, capture_output=True, timeout=60)


def strip_creator_metadata(path: Path) -> None:
    """暗标样本去 Creator 元数据（顺序须在 review 签认之前）。"""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(path))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    meta = {k: v for k, v in dict(reader.metadata or {}).items() if k not in ("/Creator", "/Author", "/Producer")}
    writer.add_metadata(meta)
    with path.open("wb") as fh:
        writer.write(fh)


def approve_all_roles(project: Path) -> None:
    plan = None
    for item in ROLE_TASKS:
        plan = update_role_signoff(project, item["role"], "approved", reviewer="测试审核人")
    assert plan is not None


def refresh_review(project: Path) -> None:
    build_review_plan(project)
    data = json.loads((project / "review" / "visual-review.json").read_text(encoding="utf-8"))
    for mode, doc in (data.get("documents") or {}).items():
        for page in doc.get("pages") or []:
            update_page_status(project, page["page"], "reviewed", "测试逐页检查", mode=mode, reviewer="测试审核人")
    approve_all_roles(project)


def make_both_project(tmp_path: Path, bid_mode: str = "bright") -> Path:
    init_project(tmp_path, name="S47交付合成")
    write_json(tmp_path / "data" / "document_config.json", {
        "title": "S47交付合成", "bid_mode": bid_mode,
        "chapters": [{"id": "ch1", "path": "chapters/01.typ"}],
    })
    write_json(tmp_path / "data" / "visual_config.json", {
        "bid_mode": bid_mode, "theme": "engineering", "pages": [{"id": "p1", "path": "pages/p1.typ", "title": "图册页"}],
    })
    if bid_mode == "anonymous":
        write_json(tmp_path / "data" / "persons.json", [{"person_id": "p1", "name": "合成审核人甲", "role": "项目经理"}])
    make_pdf(tmp_path / "build" / "document" / "main.pdf", "合成文字页")
    make_pdf(tmp_path / "build" / "visual" / "main.pdf", "合成图册页")
    if bid_mode == "anonymous":
        strip_creator_metadata(tmp_path / "build" / "document" / "main.pdf")
        strip_creator_metadata(tmp_path / "build" / "visual" / "main.pdf")
    write_json(tmp_path / "review" / "scoring-report.json", {
        "blockers": False, "unknown_ids": [], "total_max": 35,
        "input_sha256": data_hashes(tmp_path, ("criteria.json", "scoring-rules.json", "evidence.json", "sources.json") if False else ("criteria.json", "scoring_rules.json", "evidence.json", "sources.json")),
    })
    write_json(tmp_path / "analysis" / "response-matrix.json", {
        "summary": {"blockers": False}, "rows": [],
        "input_sha256": data_hashes(tmp_path, (
            "requirements.json", "criteria.json", "evidence.json", "content_blocks.json",
            "conflicts.json", "open_questions.json", "missing_data.json", "boq_items.json", "units.json",
        )),
    })
    write_json(tmp_path / "build" / "document" / "page-index.json", [{"chapter_id": "ch1", "title": "正文", "start_page": 1}])
    write_json(tmp_path / "build" / "visual" / "page-index.json", [{"page_id": "p1", "title": "图册页", "pdf_page": 1}])
    refresh_review(tmp_path)
    return tmp_path


def drop_document_artifacts(project: Path) -> None:
    for rel in ("build/document/main.pdf", "build/document/page-index.json", "build/document/report.json", "data/document_config.json"):
        target = project / rel
        if target.exists():
            target.unlink()


@pytest.mark.parametrize("bid_mode", ["bright", "anonymous"])
def test_pure_visual_formal_export_without_document_pdf(tmp_path: Path, bid_mode: str) -> None:
    project = make_both_project(tmp_path, bid_mode=bid_mode)
    drop_document_artifacts(project)
    manifest = export_project(project, delivery_mode="visual", require_anonymity=(bid_mode == "anonymous"))
    assert manifest["delivery_mode"] == "visual"
    assert [f["kind"] for f in manifest["files"]] == ["visual"]
    assert manifest["delivery_manifest"]["effective_modes"] == ["visual"]
    assert [e["kind"] for e in manifest["delivery_manifest"]["entries"]] == ["visual"]
    public = json.loads((project / "deliverables" / "public" / "manifest.json").read_text(encoding="utf-8"))
    assert public["delivery_mode"] == "visual"
    assert [f["kind"] for f in public["files"]] == ["visual"]
    assert [e["kind"] for e in public["delivery_manifest"]["entries"]] == ["visual"]
    assert (project / "deliverables" / "public" / public["files"][0]["output"]).is_file()


def test_both_to_visual_switch_leaves_only_visual_in_delivery(tmp_path: Path) -> None:
    project = make_both_project(tmp_path)
    both = export_project(project, delivery_mode="both")
    assert {f["kind"] for f in both["files"]} == {"document", "visual"}
    drop_document_artifacts(project)
    visual = export_project(project, delivery_mode="visual")
    assert [f["kind"] for f in visual["files"]] == ["visual"]
    public = json.loads((project / "deliverables" / "public" / "manifest.json").read_text(encoding="utf-8"))
    assert [f["kind"] for f in public["files"]] == ["visual"]
    # 审核范围同样只按当前图册：内部清单条目与公开清单一致，无文字残留。
    assert [e["kind"] for e in visual["delivery_manifest"]["entries"]] == ["visual"]


def test_pure_visual_missing_visual_pdf_and_invalid_mode(tmp_path: Path) -> None:
    project = make_both_project(tmp_path)
    drop_document_artifacts(project)
    (project / "build" / "visual" / "main.pdf").unlink()
    with pytest.raises(ExportError) as exc:
        export_project(project, delivery_mode="visual")
    assert exc.value.code == "visual_pdf_missing"
    with pytest.raises(ExportError) as mode_exc:
        export_project(project, delivery_mode="tablet")
    assert mode_exc.value.code == "delivery_mode_invalid"


def test_draft_pure_visual_without_document(tmp_path: Path) -> None:
    init_project(tmp_path, name="S47草稿合成")
    make_pdf(tmp_path / "build" / "visual" / "main.pdf", "合成图册页")
    manifest = export_project(tmp_path, draft=True, delivery_mode="visual")
    assert manifest["delivery_mode"] == "visual"
    assert [f["kind"] for f in manifest["files"]] == ["visual"]


def publishable_coverage() -> dict:
    return {
        "format": "tenderblueprint-composition-coverage", "format_version": "1.1",
        "needs_migration": False, "synthetic": False,
        "source": {"package_kind": "private"},
        "standards": {"profile": None, "blocks": [], "digest": None, "passed": True},
        "draft": {"draft_only": False, "workspace": False, "module_ids": []},
        "layers": {"structural_coverage": True, "content_ready": True, "release_ready": False},
        "summary": {"content_ready": True, "unresolved_conflicts": 0,
                    "required_pending_parameters": 0, "project_blockers": 0},
        "complete": True, "mandatory_complete": True, "blocked": False,
        "project_blockers": [], "modes": ["document", "visual"], "bid_mode": "bright",
        "conflicts": [], "adjudications": [],
    }


def build_report(project: Path, mode: str) -> dict:
    return {
        "mode": mode, "pages": 1, "blockers": False,
        "pdf_sha256": hashlib.sha256((project / "build" / mode / "main.pdf").read_bytes()).hexdigest(),
        "typography_checks": {"status": "skipped", "problems": []},
    }


@pytest.mark.parametrize("mode", ["document", "visual"])
def test_compose_output_requires_build_report_binding(tmp_path: Path, mode: str) -> None:
    project = make_both_project(tmp_path)
    write_json(project / "internal" / "coverage.json", publishable_coverage())
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project, delivery_mode=mode)
    assert exc.value.code == "build_report_missing"
    report = project / "build" / mode / "report.json"
    current = build_report(project, mode)
    for digest in (None, "0" * 64):
        write_json(report, dict(current, pdf_sha256=digest))
        refresh_review(project)
        with pytest.raises(ExportError) as exc:
            export_project(project, delivery_mode=mode)
        assert exc.value.code == "build_pdf_mismatch"
    write_json(report, current)
    refresh_review(project)
    manifest = export_project(project, delivery_mode=mode)
    assert [f["kind"] for f in manifest["files"]] == [mode]
    coverage = project / "internal" / "coverage.json"
    coverage.rename(coverage.with_suffix(".saved"))
    with pytest.raises(ExportError) as exc:
        export_project(project, delivery_mode=mode)
    assert exc.value.code == "artifact_hash_mismatch"


@pytest.mark.parametrize("mode", ["document", "visual"])
def test_removed_bound_report_blocks_only_its_mode(tmp_path: Path, mode: str) -> None:
    project = make_both_project(tmp_path)
    report = project / "build" / mode / "report.json"
    write_json(report, build_report(project, mode))
    refresh_review(project)
    report.rename(report.with_suffix(".saved"))
    with pytest.raises(ExportError) as exc:
        export_project(project, delivery_mode=mode)
    assert exc.value.code == "artifact_hash_mismatch"
    other = "visual" if mode == "document" else "document"
    assert export_project(project, delivery_mode=other)["delivery_mode"] == other


def test_composition_draft_identity_and_incomplete_content(tmp_path: Path) -> None:
    project = make_both_project(tmp_path)
    write_json(project / "build/visual/report.json", build_report(project, "visual"))
    coverage = project / "internal/coverage.json"
    for patch, code in (
        ({"layers": {"structural_coverage": True, "content_ready": False}}, "coverage_not_ready"),
        ({"project_blockers": ["pending"]}, "coverage_not_ready"),
        ({"synthetic": True}, "draft_workspace"),
        ({"source": {"package_kind": "public_synthetic"}}, "draft_workspace"),
        ({"draft": {"draft_only": False, "workspace": True, "module_ids": []}}, "draft_workspace"),
        ({"format_version": "1.0"}, "coverage_invalid"),
    ):
        write_json(coverage, {**publishable_coverage(), **patch})
        refresh_review(project)
        with pytest.raises(ExportError) as exc:
            export_project(project, delivery_mode="visual")
        assert exc.value.code == code
    legacy = publishable_coverage()
    legacy.pop("standards")
    write_json(coverage, legacy)
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project, delivery_mode="visual")
    assert exc.value.code == "standards_invalid"
    write_json(coverage, publishable_coverage())
    write_json(project / "internal/draft_manifest.json", {"draft_only": True})
    refresh_review(project)
    with pytest.raises(ExportError) as exc:
        export_project(project, delivery_mode="visual")
    assert exc.value.code == "draft_workspace"
    assert export_project(project, delivery_mode="visual", draft=True)["draft"]
