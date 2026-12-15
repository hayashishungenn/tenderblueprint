"""S60.1 排版几何 pdfplumber 词框兜底测试。

覆盖三条路径：
- Poppler 缺失（pdftotext 不在 PATH）自动切 pdfplumber 测量；
- Xpdf 非 -bbox 输出自动切 pdfplumber；
- 双后端均缺失仍返回 unverified（fail-closed 不弱化）。
样本为合成 PDF（typst 或 pypdfium2 渲染的最小 PDF），不涉真实项目。
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

from tenderblueprint.cli import _minimal_smoke_pdf
from tenderblueprint.typesetting import document as doc_module
from tenderblueprint.typesetting.document import (
    _bbox_pages,
    _measure_typography,
    _pdfplumber_bbox_pages,
)

needs_pdfplumber = pytest.mark.skipif(
    importlib.util.find_spec("pdfplumber") is None,
    reason="需要 pdfplumber（extra: tables）",
)


def _write_smoke(tmp_path: Path) -> Path:
    pdf = tmp_path / "smoke.pdf"
    pdf.write_bytes(_minimal_smoke_pdf())
    return pdf


@needs_pdfplumber
def test_pdfplumber_bbox_pages_extracts_words(tmp_path) -> None:
    pdf = _write_smoke(tmp_path)
    pages, sizes, version = _pdfplumber_bbox_pages(pdf)
    assert pages and sizes
    assert version is not None and "pdfplumber" in version and "fallback" in version
    texts = " ".join(w["text"] for page in pages for w in page)
    assert "Doctor" in texts or "Smoke" in texts
    word = pages[0][0]
    assert set(word) >= {"xMin", "yMin", "xMax", "yMax", "text", "order"}
    assert word["xMax"] > word["xMin"]


@needs_pdfplumber
def test_bbox_pages_fallback_when_pdftotext_missing(tmp_path, monkeypatch) -> None:
    """pdftotext 缺失时 _bbox_pages 走 pdfplumber 兜底而非空结果。"""
    pdf = _write_smoke(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    pages, sizes, version = _bbox_pages(pdf)
    assert pages and sizes
    assert version is not None and "pdfplumber" in version
    assert "fallback" in version


@needs_pdfplumber
def test_bbox_pages_fallback_when_xpdf_no_bbox(tmp_path, monkeypatch) -> None:
    """Xpdf 式 -bbox 无词框输出时自动切 pdfplumber。"""
    pdf = _write_smoke(tmp_path)
    real_which = shutil.which

    def fake_which(name: str):
        if name == "pdftotext":
            return "pdftotext"
        return real_which(name)

    monkeypatch.setattr(shutil, "which", fake_which)

    def fake_run(cmd, **kwargs):
        class _Proc:
            returncode = 1
            stdout = "Doctor Smoke\n"
            stderr = ""

        return _Proc()

    monkeypatch.setattr(doc_module.subprocess, "run", fake_run)
    pages, sizes, version = _bbox_pages(pdf)
    assert pages and sizes
    assert version is not None and "pdfplumber" in version


def test_bbox_pages_unverified_when_both_backends_missing(tmp_path, monkeypatch) -> None:
    """双后端均缺失时返回空词框，上层维持 unverified（fail-closed）。"""
    pdf = _write_smoke(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(doc_module, "_PDFPLUMBER_BBOX_CALLABLE", lambda p: ([], [], None))
    pages, sizes, version = _bbox_pages(pdf)
    assert pages == [] and sizes == []
    measured = _measure_typography(
        pdf,
        font_size_pt=10.5,
        indent_em=2,
        body_start_page=1,
        margin_x_cm=2.5,
        target_pitch_pt=17.03,
        font_body="SimSun",
        font_heading="SimHei",
    )
    assert measured["status"] == "unverified"
    assert measured["problems"]


@needs_pdfplumber
def test_measure_typography_via_fallback_not_unverified_due_to_missing_pdftotext(
    tmp_path, monkeypatch
) -> None:
    """pdftotext 缺失但 pdfplumber 可用时不再因工具缺失直接 unverified。

    最小冒烟 PDF 仅含英文单词、无正文段样本，仍可能因无样本 unverified，
    但 problems 不应包含「工具缺失」类根因；重点验证兜底路径被走通
    （tool 字段标注 pdfplumber fallback）。
    """
    pdf = _write_smoke(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    measured = _measure_typography(
        pdf,
        font_size_pt=10.5,
        indent_em=2,
        body_start_page=1,
        margin_x_cm=2.5,
        target_pitch_pt=17.03,
        font_body="SimSun",
        font_heading="SimHei",
    )
    # 兜底走通后 tool 含 pdfplumber；无正文样本时可为 unverified 但根因不同
    tool_text = str(measured.get("tool") or "")
    assert "pdfplumber" in tool_text
