"""机器预筛接入 review/export 门禁集成测试（S07 / ADR-0042）。

真实小 PDF 由 typst 现场生成（合成样本）：正常正文、越界文本、
重复页、极小字号、空白页。覆盖：报告生成与哈希绑定、PDF 改变失效、
error 阻断、warning/unknown 不阻断、缺依赖 unavailable、
export 缺失/过期/结构错误、机器通过不设置 reviewed、待核清单分类，
以及 R3-04 逐块排版 failed/unverified 门禁。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.evaluation.review import (
    ROLE_TASKS,
    build_review_plan,
    update_role_signoff,
)
from tenderblueprint.quality.defects import (
    VisualDefectError,
    classify_issues,
    validate_machine_prescreen,
)
from tenderblueprint.quality.export import ExportError, export_project
from tenderblueprint.quality.visual_review import update_page_status
from tenderblueprint.workflow.state import init_project

needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
needs_pdfium = pytest.mark.skipif(
    importlib.util.find_spec("pypdfium2") is None
    or importlib.util.find_spec("PIL") is None,
    reason="需要 pypdfium2 与 Pillow（extra: render）",
)

TYPST_HEAD = (
    '#set page(paper: "a4", margin: 2cm)\n'
    '#set text(font: ("SimSun", "Source Han Sans"), size: 10.5pt, lang: "zh")\n'
)
DENSE_BODY = "施工组织设计正文测试段落，包含足够行数的合成内容。" * 16 + "\n"
OUTSIDE_BODY = "#place(top+left, dx: -2.5cm, dy: -0.5cm)[OutsideText]\n" + DENSE_BODY
DUPLICATE_BODY = DENSE_BODY + "#pagebreak()\n" + DENSE_BODY
TINY_BODY = "#set text(size: 2pt)\nTiny tiny text 1234567890\n#set text(size: 10.5pt)\n" + DENSE_BODY


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_pdf(target: Path, body: str, tmp_path: Path, name: str = "src") -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    typ = tmp_path / name / f"{target.parent.name}.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(TYPST_HEAD + body, encoding="utf-8")
    subprocess.run(
        ["typst", "compile", str(typ), str(target)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return target


def make_review_project(tmp_path: Path, body: str = DENSE_BODY) -> Path:
    init_project(tmp_path, name="预筛评审测试")
    write_json(tmp_path / "data" / "issues.json", [])
    compile_pdf(tmp_path / "build" / "document" / "main.pdf", body, tmp_path)
    write_json(
        tmp_path / "review" / "scoring-report.json",
        {"blockers": False, "unknown_ids": [], "total_max": 35},
    )
    write_json(
        tmp_path / "analysis" / "response-matrix.json",
        {"summary": {"blockers": False}, "rows": []},
    )
    write_json(tmp_path / "build" / "document" / "page-index.json", [])
    return tmp_path


def data_hashes(project: Path, names: tuple[str, ...]) -> dict[str, str | None]:
    result = {}
    for name in names:
        path = project / "data" / name
        result[name] = file_sha256(path) if path.is_file() else None
    return result


def approve_all_roles(project: Path, reviewer: str = "测试审核人") -> dict:
    plan = None
    for item in ROLE_TASKS:
        plan = update_role_signoff(project, item["role"], "approved", reviewer=reviewer)
    assert plan is not None
    return plan


def make_formal_project(
    tmp_path: Path, body: str = DENSE_BODY, approve_visual: bool = True
) -> Path:
    init_project(tmp_path, name="预筛交付测试")
    write_json(
        tmp_path / "data" / "document_config.json",
        {
            "title": "预筛交付测试",
            "bid_mode": "bright",
            "chapters": [{"id": "ch1", "path": "chapters/01.typ"}],
        },
    )
    compile_pdf(tmp_path / "build" / "document" / "main.pdf", body, tmp_path, name="formal")
    from test_export import synthetic_build_report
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
    build_review_plan(tmp_path)
    if approve_visual:
        data = load_json(tmp_path / "review" / "visual-review.json")
        for mode, doc in (data.get("documents") or {}).items():
            for page in doc.get("pages") or []:
                update_page_status(
                    tmp_path,
                    page["page"],
                    "reviewed",
                    "测试逐页检查",
                    mode=mode,
                    reviewer="测试审核人",
                )
    approve_all_roles(tmp_path)
    return tmp_path


def tamper_plan_blockers(project: Path) -> None:
    """模拟手工把 blockers 改 false：独立门禁（任务/预筛/排版）必须兜底阻断。"""
    path = project / "review" / "review-plan.json"
    plan = load_json(path)
    plan["blockers"] = False
    write_json(path, plan)


def prescreen_report(project: Path) -> dict:
    return load_json(project / "review" / "machine-prescreen.json")


# ---------------------------------------------------------------------------
# 分类纯函数
# ---------------------------------------------------------------------------


def test_classify_issues_buckets() -> None:
    grouped = classify_issues(
        [
            {"code": "text_outside_page", "severity": "error", "page": 1},
            {"code": "tiny_text", "severity": "warning", "page": 1},
            {"code": "blank_page", "severity": "info", "page": 2},
            {"code": "text_box_unavailable", "severity": "warning", "page": 3},
        ]
    )
    assert [i["code"] for i in grouped["error"]] == ["text_outside_page"]
    assert [i["code"] for i in grouped["warning"]] == ["tiny_text", "blank_page"]
    assert [i["code"] for i in grouped["unknown"]] == ["text_box_unavailable"]


# ---------------------------------------------------------------------------
# review 生成报告与待核清单
# ---------------------------------------------------------------------------


@needs_typst
@needs_pdfium
def test_prescreen_report_generated_and_bound(tmp_path) -> None:
    project = make_review_project(tmp_path)
    report = build_review_plan(project)
    data = prescreen_report(project)
    pdf = project / "build" / "document" / "main.pdf"
    assert data["scope"] == "machine_prescreen_only"
    assert data["manual_review_required"] is True
    assert data["reviewed"] is False
    assert data["pdf_sha256"] == file_sha256(pdf)
    assert set(data["parameters"]) == {
        "dpi",
        "edge_margin_pt",
        "blank_ink_ratio",
        "tiny_font_pt",
        "duplicate_pages",
    }
    assert data["tool_versions"]["pypdfium2"] not in ("", "unknown", "missing")
    assert data["tool_versions"]["Pillow"] not in ("", "unknown", "missing")
    entry = data["documents"]["document"]
    assert entry["status"] == "ok"
    assert entry["pdf_sha256"] == file_sha256(pdf)
    for key in ("error", "warning", "unknown", "not_implemented"):
        assert isinstance(entry[key], list)
    assert "overlap_detection" in entry["not_implemented"]
    assert data["summary"]["status"] == "ok"
    plan_section = report["machine_prescreen"]
    assert plan_section["pdf_sha256"] == file_sha256(pdf)
    assert plan_section["status"] == "ok"
    assert plan_section["todo"]["blocking"] == []
    assert "overlap_detection" in plan_section["todo"]["not_implemented"]
    # 机器预筛不得把页面标为已审核。
    visual = load_json(project / "review" / "visual-review.json")
    assert visual["status"] == "pending"
    assert all(page["status"] == "pending" for page in visual["pages"])


@needs_typst
@needs_pdfium
def test_prescreen_pdf_change_invalidates_old_report(tmp_path) -> None:
    project = make_review_project(tmp_path)
    build_review_plan(project)
    first_sha = prescreen_report(project)["pdf_sha256"]
    pdf = project / "build" / "document" / "main.pdf"
    compile_pdf(pdf, TINY_BODY, tmp_path, name="changed")
    report = build_review_plan(project)
    second_sha = prescreen_report(project)["pdf_sha256"]
    assert second_sha == file_sha256(pdf)
    assert second_sha != first_sha
    assert report["machine_prescreen"]["pdf_sha256"] == second_sha


@needs_typst
@needs_pdfium
def test_prescreen_error_todo_is_p1_blocking(tmp_path) -> None:
    project = make_review_project(tmp_path, body=OUTSIDE_BODY)
    report = build_review_plan(project)
    assert report["machine_prescreen"]["summary"]["blocking"] is True
    blocking = report["machine_prescreen"]["todo"]["blocking"]
    assert [item["code"] for item in blocking] == ["text_outside_page"]
    assert blocking[0]["priority"] == "P1"
    assert blocking[0]["blocking"] is True
    assert blocking[0]["page"] == 1
    # 完成逐页与角色签审后，预筛 error 仍阻断（update_role_signoff 重算兜底）。
    data = load_json(project / "review" / "visual-review.json")
    for mode, doc in (data.get("documents") or {}).items():
        for page in doc.get("pages") or []:
            update_page_status(
                project, page["page"], "reviewed", "已逐页检查",
                mode=mode, reviewer="测试审核人",
            )
    plan = approve_all_roles(project)
    assert plan["blockers"] is True


@needs_typst
@needs_pdfium
def test_prescreen_duplicate_and_blank_are_warning_todo(tmp_path) -> None:
    project = make_review_project(tmp_path, body=DUPLICATE_BODY)
    report = build_review_plan(project)
    section = report["machine_prescreen"]
    assert section["summary"]["blocking"] is False
    assert section["todo"]["blocking"] == []
    warnings = section["todo"]["warning"]
    assert any(item["code"] == "duplicate_page" for item in warnings)
    assert all(item["blocking"] is False for item in warnings)

    blank = make_review_project(tmp_path / "blank", body="")
    blank_report = build_review_plan(blank)
    blank_section = blank_report["machine_prescreen"]
    assert blank_section["summary"]["blocking"] is False
    assert any(
        item["code"] == "blank_page" for item in blank_section["todo"]["warning"]
    )


@needs_typst
@needs_pdfium
def test_prescreen_tiny_text_warning_todo(tmp_path) -> None:
    project = make_review_project(tmp_path, body=TINY_BODY)
    report = build_review_plan(project)
    section = report["machine_prescreen"]
    assert section["summary"]["blocking"] is False
    assert any(item["code"] == "tiny_text" for item in section["todo"]["warning"])


@needs_pdfium
def test_prescreen_missing_dependency_is_unknown_unavailable(tmp_path, monkeypatch) -> None:
    init_project(tmp_path, name="缺依赖测试")
    write_json(tmp_path / "data" / "issues.json", [])
    from pypdf import PdfWriter

    pdf = tmp_path / "build" / "document" / "main.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with pdf.open("wb") as fh:
        writer.write(fh)
    write_json(
        tmp_path / "review" / "scoring-report.json",
        {"blockers": False, "unknown_ids": [], "total_max": 35},
    )
    write_json(
        tmp_path / "analysis" / "response-matrix.json",
        {"summary": {"blockers": False}, "rows": []},
    )
    write_json(tmp_path / "build" / "document" / "page-index.json", [])

    def fake_detect(path, **kwargs):
        raise VisualDefectError("dependency_missing", "未安装 pypdfium2，无法渲染 PDF 页面")

    monkeypatch.setattr(
        "tenderblueprint.quality.defects.detect_pdf_defects", fake_detect
    )
    report = build_review_plan(tmp_path)
    data = prescreen_report(tmp_path)
    entry = data["documents"]["document"]
    assert entry["status"] == "unavailable"
    assert entry["unknown"][0]["code"] == "dependency_missing"
    assert "render" in entry["unknown"][0]["message"]  # 安装提示明确可执行
    assert entry["reviewed"] is False
    section = report["machine_prescreen"]
    assert section["status"] == "unavailable"
    assert section["summary"]["blocking"] is True
    assert any(
        item["code"] == "dependency_missing" for item in section["todo"]["unknown"]
    )
    assert report["blockers"] is True
    visual = load_json(tmp_path / "review" / "visual-review.json")
    assert visual["status"] != "reviewed"


# ---------------------------------------------------------------------------
# export 门禁
# ---------------------------------------------------------------------------


@needs_typst
@needs_pdfium
def test_export_missing_prescreen_blocks(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    (project / "review" / "machine-prescreen.json").unlink()
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "machine_prescreen_missing"


@needs_typst
@needs_pdfium
def test_export_prescreen_stale_hash_blocks(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    path = project / "review" / "machine-prescreen.json"
    data = load_json(path)
    data["documents"]["document"]["pdf_sha256"] = "0" * 64
    write_json(path, data)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "machine_prescreen_stale"
    assert exc.value.details["mode"] == "document"


@needs_typst
@needs_pdfium
def test_export_prescreen_scope_invalid_blocks(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    path = project / "review" / "machine-prescreen.json"
    data = load_json(path)
    data["scope"] = "passed"
    write_json(path, data)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "machine_prescreen_scope_invalid"


@needs_typst
@needs_pdfium
def test_export_prescreen_structure_invalid_blocks(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    path = project / "review" / "machine-prescreen.json"
    data = load_json(path)
    data["documents"]["document"]["issues"] = "broken"
    write_json(path, data)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "machine_prescreen_invalid"


@needs_typst
@needs_pdfium
def test_export_prescreen_error_blocks_despite_plan_tamper(tmp_path) -> None:
    project = make_formal_project(tmp_path, body=OUTSIDE_BODY)
    tamper_plan_blockers(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "machine_prescreen_error"
    assert exc.value.details["mode"] == "document"
    assert exc.value.details["issues"][0]["code"] == "text_outside_page"


@needs_typst
@needs_pdfium
def test_export_warning_does_not_block(tmp_path) -> None:
    project = make_formal_project(tmp_path, body=TINY_BODY)
    manifest = export_project(project)
    assert manifest["draft"] is False
    modes = manifest["public_manifest"]["machine_prescreen"]["modes"]
    assert modes["document"]["status"] == "ok"
    assert modes["document"]["warning_count"] >= 1
    assert manifest["machine_prescreen_summary"]["document"]["warning_count"] >= 1


@needs_typst
@needs_pdfium
def test_machine_pass_does_not_replace_visual_review(tmp_path) -> None:
    project = make_formal_project(tmp_path, approve_visual=False)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "visual_review_incomplete"
    visual = load_json(project / "review" / "visual-review.json")
    assert all(page["status"] == "pending" for page in visual["pages"])


@needs_typst
@needs_pdfium
def test_export_prescreen_unavailable_blocks(tmp_path, monkeypatch) -> None:
    def fake_detect(path, **kwargs):
        raise VisualDefectError("dependency_missing", "未安装 pypdfium2，无法渲染 PDF 页面")

    monkeypatch.setattr(
        "tenderblueprint.quality.defects.detect_pdf_defects", fake_detect
    )
    project = make_formal_project(tmp_path)
    tamper_plan_blockers(project)
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "machine_prescreen_unavailable"
    assert exc.value.details["mode"] == "document"


@needs_typst
@needs_pdfium
def test_validate_prescreen_rejects_reviewed_claim(tmp_path) -> None:
    project = make_review_project(tmp_path)
    build_review_plan(project)
    data = prescreen_report(project)
    data["reviewed"] = True
    with pytest.raises(VisualDefectError) as exc:
        validate_machine_prescreen(
            data,
            {"document": data["pdf_sha256"]},
            {"documents": {"document": {"pdf_sha256": data["pdf_sha256"]}}},
        )
    assert exc.value.code == "machine_prescreen_invalid"


# ---------------------------------------------------------------------------
# R3-04 逐块排版门禁（export 侧）
# ---------------------------------------------------------------------------


def write_typography_report(project: Path, status: str, severity: str | None) -> None:
    issues = []
    if severity is not None:
        issues = [
            {
                "code": "typography_unverified",
                "severity": severity,
                "message": "PDF 排版几何未验证",
            }
        ]
    write_json(
        project / "build" / "document" / "report.json",
        {
            **load_json(project / "build/document/report.json"),
            "typography_checks": {
                "status": status,
                "problems": ["正文块样本不足，排版几何未验证"],
            },
            "issues": issues,
        },
    )
    build_review_plan(project)
    approve_all_roles(project)


@needs_typst
@needs_pdfium
def test_export_typography_failed_blocks(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    write_typography_report(project, "failed", "error")
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "typography_failed"


@needs_typst
@needs_pdfium
def test_export_typography_unverified_error_blocks(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    write_typography_report(project, "unverified", "error")
    with pytest.raises(ExportError) as exc:
        export_project(project)
    assert exc.value.code == "typography_unverified"


@needs_typst
@needs_pdfium
def test_export_typography_unverified_warning_allows(tmp_path) -> None:
    project = make_formal_project(tmp_path)
    write_typography_report(project, "unverified", "warning")
    manifest = export_project(project)
    assert manifest["draft"] is False
    assert manifest["typography_checks"]["status"] == "unverified"
