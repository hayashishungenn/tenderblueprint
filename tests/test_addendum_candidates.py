"""补遗候选来源识别测试（T19）。

覆盖：typst 合成 PDF 首段文本/文件名命中、普通招标 PDF 不命中、
txt/docx 文本源命中、扫描 PDF 无文本与已有 OCR 文本两路、索引缺失/
损坏、单源字段缺失记错误、重复运行确定性与旧报告清理。
本模块只输出候选来源，不写 data/requirements 登记。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.requirements.addendum_extract import (
    NOT_IMPLEMENTED,
    AddendumExtractError,
    extract_addendum_candidates,
)
from tenderblueprint.workflow.state import init_project


needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")

TYPST_HEAD = (
    '#set page(paper: "a4", margin: 1.2cm)\n'
    '#set text(font: ("SimSun", "Source Han Sans"), size: 10pt, lang: "zh")\n'
)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="补遗候选测试")
    return tmp_path


def compile_pdf(project: Path, body: str, pdf_name: str) -> Path:
    typ = project / "build" / "gen.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(TYPST_HEAD + body, encoding="utf-8")
    out = project / "input" / pdf_name
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["typst", "compile", str(typ), str(out)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return out


def manual_index(project: Path, sources: list[dict]) -> None:
    """按 indexer 登记形态手工写 analysis/index.json（不经 ingest）。"""
    write_json(project / "analysis" / "index.json", {"sources": sources})


def write_text_page(project: Path, source_id: str, filename: str, text: str) -> str:
    rel = project / "analysis" / "text" / source_id / filename
    rel.parent.mkdir(parents=True, exist_ok=True)
    rel.write_text(text, encoding="utf-8")
    return rel.relative_to(project).as_posix()


def by_path(report: dict) -> dict[str, dict]:
    return {s["path"]: s for s in report["sources"]}


@needs_typst
def test_typst_pdf_first_segment_hit_and_ordinary_pdf_missed(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_pdf(
        project,
        "补遗：将原文件第3.2.1条改为施工总平面动态管理，其余内容不变。\n",
        "notice.pdf",
    )
    compile_pdf(
        project,
        "某机电安装工程招标文件正文。计划工期三百六十天，质量目标为合格。\n",
        "tender.pdf",
    )
    index = index_inputs(project)
    index_by_path = {e["path"]: e for e in index["sources"]}

    before_requirements = (project / "data" / "requirements.json").read_text(
        encoding="utf-8"
    )
    report = extract_addendum_candidates(project)

    assert report["summary"] == {
        "indexed_sources": 2,
        "candidates": 1,
        "text_unavailable": 0,
        "errors": 0,
    }
    assert report["errors"] == []
    assert report["not_implemented"] == NOT_IMPLEMENTED == [
        "semantic_entry_extraction",
        "automatic_priority_resolution",
        "ocr_of_unindexed_pages",
    ]
    # 普通招标 PDF 不命中，非候选源不写入 sources。
    assert [s["path"] for s in report["sources"]] == ["input/notice.pdf"]

    candidate = report["sources"][0]
    index_entry = index_by_path["input/notice.pdf"]
    assert candidate["source_id"] == index_entry["source_id"]
    assert candidate["type"] == "pdf"
    assert candidate["sha256"] == index_entry["sha256"]
    assert candidate["page_count"] == index_entry["page_count"] == 1
    assert candidate["text_chars"] == index_entry["text_chars"] > 0
    assert candidate["matched_terms"] == ["补遗"]
    assert candidate["match_locations"] == ["text"]
    assert candidate["evidence_pages"] == [
        {"page": 1, "text_path": index_entry["pages"][0]["text_path"]}
    ]
    assert "补遗" in candidate["first_page_excerpt"]
    assert len(candidate["first_page_excerpt"]) <= 500
    assert candidate["ocr_pages"] == []
    assert candidate["text_unavailable"] is False
    assert candidate["needs_ocr"] is False
    assert candidate["status"] == "candidate"
    assert candidate["needs_review"] is True
    assert "Agent" in candidate["note"]
    assert "T09" in candidate["note"]

    # 报告落盘且与返回值一致；本模块不写登记。
    written = read_json(project / "analysis" / "addendum-sources.json")
    assert written == report
    assert (
        project / "data" / "requirements.json"
    ).read_text(encoding="utf-8") == before_requirements


def test_docx_and_txt_text_sources_hit(tmp_path) -> None:
    docx = pytest.importorskip("docx")
    project = make_project(tmp_path)

    document = docx.Document()
    document.add_paragraph("答疑：请明确临时用电容量及接入点位置。")
    document.add_paragraph("本答疑与招标文件不一致时以本答疑为准。")
    docx_path = project / "input" / "答疑记录.docx"
    docx_path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(docx_path))

    (project / "input" / "补充通知.txt").write_text(
        "补充通知：开标时间顺延两天，投标保证金截止时间相应顺延。\n",
        encoding="utf-8",
    )
    # 文件名命中但正文不命中任何关键词：仅 filename 定位。
    (project / "input" / "变更公告.txt").write_text(
        "普通说明文字，记录现场踏勘集合时间与地点。\n",
        encoding="utf-8",
    )
    index_inputs(project)

    report = extract_addendum_candidates(project)
    candidates = by_path(report)
    assert report["summary"]["candidates"] == 3
    assert report["summary"]["errors"] == 0

    docx_candidate = candidates["input/答疑记录.docx"]
    assert docx_candidate["type"] == "docx"
    assert docx_candidate["matched_terms"] == ["答疑"]
    assert docx_candidate["match_locations"] == ["filename", "text"]
    assert docx_candidate["status"] == "candidate"
    assert docx_candidate["needs_review"] is True
    assert docx_candidate["text_unavailable"] is False
    assert len(docx_candidate["evidence_pages"]) == 1
    assert docx_candidate["evidence_pages"][0]["page"] == 1
    assert docx_candidate["evidence_pages"][0]["text_path"].endswith("document.txt")
    docx_text = (
        project / docx_candidate["evidence_pages"][0]["text_path"]
    ).read_text(encoding="utf-8")
    assert "答疑" in docx_text
    assert "答疑" in docx_candidate["first_page_excerpt"]

    txt_candidate = candidates["input/补充通知.txt"]
    assert txt_candidate["type"] == "txt"
    assert txt_candidate["matched_terms"] == ["补充通知"]
    assert txt_candidate["match_locations"] == ["filename", "text"]
    assert txt_candidate["evidence_pages"][0]["text_path"].endswith("source.txt")

    filename_only = candidates["input/变更公告.txt"]
    assert filename_only["matched_terms"] == ["变更公告"]
    assert filename_only["match_locations"] == ["filename"]
    assert filename_only["text_unavailable"] is False
    assert filename_only["evidence_pages"][0]["text_path"].endswith("source.txt")


def test_scanned_pdf_without_text_filename_hit_needs_ocr(tmp_path) -> None:
    project = make_project(tmp_path)
    pdf = project / "input" / "补遗扫描.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 scanned fixture")
    manual_index(
        project,
        [
            {
                "source_id": "src-scan",
                "path": "input/补遗扫描.pdf",
                "type": "pdf",
                "sha256": hashlib.sha256(b"%PDF-1.4 scanned fixture").hexdigest(),
                "page_count": 2,
                "text_chars": 0,
                "status": "scanned_or_no_text",
                "pages": [
                    {"page": 1, "chars": 0},
                    {"page": 2, "chars": 0},
                ],
            }
        ],
    )

    report = extract_addendum_candidates(project)

    assert report["summary"] == {
        "indexed_sources": 1,
        "candidates": 1,
        "text_unavailable": 1,
        "errors": 0,
    }
    candidate = report["sources"][0]
    assert candidate["matched_terms"] == ["补遗"]
    assert candidate["match_locations"] == ["filename"]
    assert candidate["text_unavailable"] is True
    assert candidate["needs_ocr"] is True
    assert candidate["evidence_pages"] == []
    assert candidate["first_page_excerpt"] == ""
    assert candidate["ocr_pages"] == []
    assert candidate["page_count"] == 2
    assert candidate["text_chars"] == 0
    assert candidate["status"] == "candidate"
    assert candidate["needs_review"] is True


def test_scanned_pdf_with_indexed_ocr_text_is_normal(tmp_path) -> None:
    project = make_project(tmp_path)
    pdf = project / "input" / "scan-ocr.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 ocr fixture")
    ocr_text = "补遗：OCR 识别文本改为施工总平面动态管理。"
    text_path = write_text_page(project, "src-ocr", "p0001.ocr.txt", ocr_text)
    manual_index(
        project,
        [
            {
                "source_id": "src-ocr",
                "path": "input/scan-ocr.pdf",
                "type": "pdf",
                "sha256": hashlib.sha256(b"%PDF-1.4 ocr fixture").hexdigest(),
                "page_count": 2,
                "text_chars": len(ocr_text),
                "status": "ocr_text",
                "ocr_pages": [1],
                "pages": [
                    {
                        "page": 1,
                        "chars": len(ocr_text),
                        "text_path": text_path,
                        "ocr": True,
                    },
                    {"page": 2, "chars": 0},
                ],
            }
        ],
    )

    report = extract_addendum_candidates(project)

    assert report["summary"]["candidates"] == 1
    assert report["summary"]["text_unavailable"] == 0
    candidate = report["sources"][0]
    assert candidate["matched_terms"] == ["补遗"]
    assert candidate["match_locations"] == ["text"]
    assert candidate["text_unavailable"] is False
    assert candidate["needs_ocr"] is False
    assert candidate["ocr_pages"] == [1]
    assert candidate["evidence_pages"] == [{"page": 1, "text_path": text_path}]
    assert "补遗" in candidate["first_page_excerpt"]


def test_missing_and_invalid_index_raise(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(AddendumExtractError) as exc:
        extract_addendum_candidates(project)
    assert exc.value.code == "index_missing"

    write = project / "analysis" / "index.json"
    write.parent.mkdir(parents=True, exist_ok=True)
    write.write_text("{损坏的 JSON", encoding="utf-8")
    with pytest.raises(AddendumExtractError) as exc:
        extract_addendum_candidates(project)
    assert exc.value.code == "index_invalid"

    write_json(write, {"no_sources": []})
    with pytest.raises(AddendumExtractError) as exc:
        extract_addendum_candidates(project)
    assert exc.value.code == "index_invalid"

    write_json(write, [1, 2, 3])
    with pytest.raises(AddendumExtractError) as exc:
        extract_addendum_candidates(project)
    assert exc.value.code == "index_invalid"


def test_single_source_missing_fields_recorded_as_errors(tmp_path) -> None:
    project = make_project(tmp_path)
    text = "补充通知：工期顺延七天。"
    text_path = write_text_page(project, "src-notice", "p0001.txt", text)
    manual_index(
        project,
        [
            {"path": "input/broken.pdf", "type": "pdf"},
            {
                "source_id": "src-notice",
                "path": "input/补充通知.txt",
                "type": "txt",
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "page_count": 1,
                "text_chars": len(text),
                "pages": [
                    {"page": 1, "chars": len(text), "text_path": text_path}
                ],
            },
            {"source_id": "src-broken"},
        ],
    )

    report = extract_addendum_candidates(project)

    assert report["summary"]["indexed_sources"] == 3
    assert report["summary"]["candidates"] == 1
    assert report["summary"]["errors"] == 2
    assert {e["code"] for e in report["errors"]} == {"source_fields_missing"}
    assert [s["source_id"] for s in report["sources"]] == ["src-notice"]


def test_repeat_run_deterministic_and_stale_report_cleaned(tmp_path) -> None:
    project = make_project(tmp_path)
    text = "答疑：施工顺序调整。"
    text_path = write_text_page(project, "src-qa", "p0001.txt", text)
    manual_index(
        project,
        [
            {
                "source_id": "src-qa",
                "path": "input/qa.txt",
                "type": "txt",
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "page_count": 1,
                "text_chars": len(text),
                "pages": [
                    {"page": 1, "chars": len(text), "text_path": text_path}
                ],
            }
        ],
    )
    report_path = project / "analysis" / "addendum-sources.json"
    write = report_path
    write.parent.mkdir(parents=True, exist_ok=True)
    write.write_text('{"stale": "old candidates must be replaced"}', encoding="utf-8")

    first = extract_addendum_candidates(project)
    written = read_json(report_path)
    assert written == first
    assert "stale" not in written

    second = extract_addendum_candidates(project)
    first_core = {k: v for k, v in first.items() if k != "generated_at"}
    second_core = {k: v for k, v in second.items() if k != "generated_at"}
    assert second_core == first_core
    assert read_json(report_path) == second


def test_write_report_false_keeps_existing_file(tmp_path) -> None:
    project = make_project(tmp_path)
    text = "补遗：改为动态管理。"
    text_path = write_text_page(project, "src-add", "p0001.txt", text)
    manual_index(
        project,
        [
            {
                "source_id": "src-add",
                "path": "input/addendum.txt",
                "type": "txt",
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "page_count": 1,
                "text_chars": len(text),
                "pages": [
                    {"page": 1, "chars": len(text), "text_path": text_path}
                ],
            }
        ],
    )
    report_path = project / "analysis" / "addendum-sources.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("sentinel", encoding="utf-8")

    report = extract_addendum_candidates(project, write_report=False)

    assert report["summary"]["candidates"] == 1
    assert report_path.read_text(encoding="utf-8") == "sentinel"


def test_first_page_excerpt_is_truncated(tmp_path) -> None:
    project = make_project(tmp_path)
    text = "补遗：" + ("测" * 2000)
    text_path = write_text_page(project, "src-long", "p0001.txt", text)
    manual_index(
        project,
        [
            {
                "source_id": "src-long",
                "path": "input/long.txt",
                "type": "txt",
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "page_count": 1,
                "text_chars": len(text),
                "pages": [
                    {"page": 1, "chars": len(text), "text_path": text_path}
                ],
            }
        ],
    )

    report = extract_addendum_candidates(project)

    candidate = report["sources"][0]
    assert candidate["matched_terms"] == ["补遗"]
    assert len(candidate["first_page_excerpt"]) == 500
    assert candidate["first_page_excerpt"].startswith("补遗：")
