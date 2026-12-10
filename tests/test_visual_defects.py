"""PDF 自动视觉缺陷机器预筛测试（quality/defects.py）。

样本全部由 typst CLI 现场生成（合成 PDF），覆盖：正常页无 error、
空白页、页边墨量、字符框越界、极小字号、重复页、坏/加密 PDF、
缺失依赖的跳过条件与重复运行确定性。
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.quality.defects import VisualDefectError, detect_pdf_defects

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

# 足量正文：单行墨量占比低于空白阈值，需多行文本才能使页面非空白。
DENSE_BODY = "施工组织设计正文测试段落，包含足够行数的合成内容。" * 16 + "\n"


def compile_pdf(tmp_path: Path, body: str, name: str = "sample") -> Path:
    typ = tmp_path / f"{name}.typ"
    typ.write_text(TYPST_HEAD + body, encoding="utf-8")
    pdf = tmp_path / f"{name}.pdf"
    subprocess.run(
        ["typst", "compile", str(typ), str(pdf)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return pdf


def codes(result: dict) -> list[str]:
    return [issue["code"] for issue in result["issues"]]


def issues_by_code(result: dict, code: str) -> list[dict]:
    return [issue for issue in result["issues"] if issue["code"] == code]


@needs_typst
@needs_pdfium
def test_normal_page_has_no_error(tmp_path) -> None:
    pdf = compile_pdf(tmp_path, DENSE_BODY)
    result = detect_pdf_defects(pdf)
    assert result["page_count"] == 1
    assert result["pdf_sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert result["parameters"] == {
        "dpi": 150,
        "edge_margin_pt": 18.0,
        "blank_ink_ratio": 0.002,
        "tiny_font_pt": 4.0,
        "duplicate_pages": True,
    }
    page = result["pages"][0]
    assert page["page"] == 1
    assert page["width_pt"] > 0 and page["height_pt"] > 0
    assert page["ink_ratio"] >= 0.002
    assert page["text_chars"] > 0
    errors = [i for i in result["issues"] if i["severity"] == "error"]
    assert errors == []
    assert result["summary"]["by_severity"]["error"] == 0
    # 机器预筛边界：不代表已人工审核，不登记 reviewed。
    assert result["scope"] == "machine_prescreen_only"
    assert result["manual_review_required"] is True
    assert result["reviewed"] is False
    assert result["not_implemented"] == [
        "overlap_detection",
        "overprint_detection",
        "font_substitution",
        "image_text_logo",
        "pdfa_validation",
    ]


@needs_typst
@needs_pdfium
def test_blank_page_reported_as_info(tmp_path) -> None:
    pdf = compile_pdf(tmp_path, "")
    result = detect_pdf_defects(pdf)
    blank = issues_by_code(result, "blank_page")
    assert len(blank) == 1
    assert blank[0]["severity"] == "info"
    assert blank[0]["page"] == 1
    assert result["summary"]["blank_pages"] == [1]
    # 空白页不直接判失败。
    assert not [i for i in result["issues"] if i["severity"] == "error"]


@needs_typst
@needs_pdfium
def test_edge_ink_when_content_near_page_edge(tmp_path) -> None:
    # typst 实际行为（PoC 实测）：place 到距页边约 6pt 处，字符框仍在页内，
    # 但其墨迹落入默认 18pt 页边带，故命中 edge_ink 而非越界。
    body = "#place(top+left, dx: -1.8cm, dy: -1.8cm)[EdgeText]\n" + DENSE_BODY
    pdf = compile_pdf(tmp_path, body)
    result = detect_pdf_defects(pdf)
    edge = issues_by_code(result, "edge_ink")
    assert len(edge) == 1
    assert edge[0]["severity"] == "warning"
    assert edge[0]["page"] == 1
    assert edge[0]["edge_ink_pixels"] > 0
    assert "text_outside_page" not in codes(result)


@needs_typst
@needs_pdfium
def test_text_outside_page_when_place_beyond_edge(tmp_path) -> None:
    # typst 实际行为（PoC 实测）：文本对象未被裁切，字符框负坐标可被读到，
    # 渲染只画出页内部分；组件据此报 text_outside_page（error）。
    body = "#place(top+left, dx: -2.5cm, dy: -0.5cm)[OutsideText]\n" + DENSE_BODY
    pdf = compile_pdf(tmp_path, body)
    result = detect_pdf_defects(pdf)
    outside = issues_by_code(result, "text_outside_page")
    assert len(outside) == 1
    assert outside[0]["severity"] == "error"
    assert outside[0]["char_count"] >= 1
    assert outside[0]["examples"]


@needs_typst
@needs_pdfium
def test_tiny_text_detected(tmp_path) -> None:
    body = "#set text(size: 2pt)\nTiny tiny text 1234567890\n"
    pdf = compile_pdf(tmp_path, body)
    result = detect_pdf_defects(pdf)
    tiny = issues_by_code(result, "tiny_text")
    assert len(tiny) == 1
    assert tiny[0]["severity"] == "warning"
    assert tiny[0]["tiny_char_count"] >= 1
    assert tiny[0]["min_height_pt"] < 4.0


@needs_typst
@needs_pdfium
def test_duplicate_pages_detected(tmp_path) -> None:
    body = DENSE_BODY + "#pagebreak()\n" + DENSE_BODY
    pdf = compile_pdf(tmp_path, body)
    result = detect_pdf_defects(pdf)
    assert result["page_count"] == 2
    duplicate = issues_by_code(result, "duplicate_page")
    assert len(duplicate) == 1
    assert duplicate[0]["severity"] == "warning"
    assert duplicate[0]["page"] == 2
    assert duplicate[0]["duplicate_of"] == 1
    assert result["summary"]["duplicate_groups"] == [[1, 2]]

    disabled = detect_pdf_defects(pdf, duplicate_pages=False)
    assert issues_by_code(disabled, "duplicate_page") == []
    assert disabled["summary"]["duplicate_groups"] == []


@needs_typst
@needs_pdfium
def test_blank_duplicate_pages_not_flagged_as_duplicate(tmp_path) -> None:
    pdf = compile_pdf(tmp_path, "#pagebreak()\n")
    # 空文档在 typst 下可能只有一页；无论页数，空白页不计重复。
    result = detect_pdf_defects(pdf)
    assert issues_by_code(result, "duplicate_page") == []


@needs_pdfium
def test_unreadable_pdf_raises(tmp_path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf")
    with pytest.raises(VisualDefectError) as exc:
        detect_pdf_defects(bad)
    assert exc.value.code == "pdf_unreadable"


@needs_typst
@needs_pdfium
def test_encrypted_pdf_raises(tmp_path) -> None:
    from pypdf import PdfReader, PdfWriter

    source = compile_pdf(tmp_path, DENSE_BODY)
    reader = PdfReader(str(source))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password="secret123", owner_password="owner123")
    encrypted = tmp_path / "encrypted.pdf"
    with encrypted.open("wb") as fh:
        writer.write(fh)
    with pytest.raises(VisualDefectError) as exc:
        detect_pdf_defects(encrypted)
    assert exc.value.code == "pdf_encrypted"


@needs_pdfium
def test_missing_pdf_raises(tmp_path) -> None:
    with pytest.raises(VisualDefectError) as exc:
        detect_pdf_defects(tmp_path / "missing.pdf")
    assert exc.value.code == "pdf_not_found"


@needs_pdfium
def test_invalid_parameter_raises(tmp_path) -> None:
    dummy = tmp_path / "dummy.pdf"
    dummy.write_bytes(b"not a pdf yet")
    with pytest.raises(VisualDefectError) as exc:
        detect_pdf_defects(dummy, dpi=0)
    assert exc.value.code == "invalid_parameter"


@needs_typst
@needs_pdfium
def test_deterministic_repeated_runs(tmp_path) -> None:
    body = "#place(top+left, dx: -1.8cm, dy: -1.8cm)[EdgeText]\n" + DENSE_BODY
    pdf = compile_pdf(tmp_path, body)
    first = detect_pdf_defects(pdf)
    second = detect_pdf_defects(pdf)
    assert first == second
