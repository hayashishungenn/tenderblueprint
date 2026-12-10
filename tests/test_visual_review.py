"""视觉审核状态回填测试。"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.quality.visual_review import (
    VisualReviewError,
    image_review_evidence,
    summary,
    update_page_status,
    validate_visual_review,
)
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    pages = [
        {"page": 1, "status": "pending", "sha256": "a" * 64},
        {"page": 2, "status": "pending", "sha256": "b" * 64},
    ]
    write_json(
        tmp_path / "review" / "visual-review.json",
        {
            "version": 2,
            "status": "pending",
            "documents": {
                "document": {"sha256": "c" * 64, "pages": pages},
                "visual": {
                    "sha256": "d" * 64,
                    "pages": [{"page": 1, "status": "pending", "sha256": "e" * 64}],
                },
            },
            "pages": pages,
        },
    )
    return tmp_path


def test_update_status_and_summary(tmp_path) -> None:
    project = make_project(tmp_path)
    data = update_page_status(project, 1, "reviewed", "版面通过")
    assert data["documents"]["document"]["pages"][0]["status"] == "reviewed"
    assert data["status"] == "pending"
    data = update_page_status(project, 2, "rejected", "图表遮挡")
    assert data["status"] == "rejected"
    result = summary(data)
    assert result["modes"]["document"]["counts"] == {"reviewed": 1, "rejected": 1}
    assert result["rejected_pages"] == [2]


def test_modes_are_isolated(tmp_path) -> None:
    project = make_project(tmp_path)
    update_page_status(project, 1, "rejected", "文档页问题")
    data = update_page_status(project, 1, "reviewed", "图册页通过", mode="visual")
    assert data["documents"]["document"]["pages"][0]["status"] == "rejected"
    assert data["documents"]["visual"]["pages"][0]["status"] == "reviewed"


def test_invalid_page(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(VisualReviewError) as exc:
        update_page_status(project, 9, "reviewed")
    assert exc.value.code == "page_not_found"


def test_invalid_status(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(VisualReviewError) as exc:
        update_page_status(project, 1, "pass")
    assert exc.value.code == "invalid_status"


def test_invalid_mode(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(VisualReviewError) as exc:
        update_page_status(project, 1, "reviewed", mode="print")
    assert exc.value.code == "invalid_mode"


def _valid_visual_review(tmp_path: Path):
    """构造一份通过校验的 v2 数据：doc.sha256、页级 pdf_sha256、PNG 哈希三方绑定。"""
    from PIL import Image

    pdf_sha = hashlib.sha256(b"fake-pdf-bytes").hexdigest()
    png_path = tmp_path / "renders" / "page-001.png"
    png_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color=(255, 255, 255)).save(png_path)
    png_sha = hashlib.sha256(png_path.read_bytes()).hexdigest()
    page = {
        "page": 1,
        "status": "reviewed",
        "reviewer": "测试审核人",
        "reviewed_at": "2026-01-01T00:00:00Z",
        "synthetic": False,
        "pdf_sha256": pdf_sha,
        "png": "renders/page-001.png",
        "sha256": png_sha,
    }
    doc = {
        "pdf": "build/document/main.pdf",
        "sha256": pdf_sha,
        "page_count": 1,
        "pages": [page],
    }
    data = {"version": 2, "status": "reviewed", "documents": {"document": doc}, "pages": [page]}
    expected = {"document": {"sha256": pdf_sha, "pages": 1}}
    return data, expected, pdf_sha


def _codes(issues: list[dict]) -> set[str]:
    return {issue["code"] for issue in issues}


def test_validate_visual_review_ok(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    assert validate_visual_review(tmp_path, data, expected) == []


def test_validate_visual_review_stale_pdf(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["sha256"] = "0" * 64
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_stale_pdf"
    }


def test_validate_visual_review_page_count_mismatch(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    expected = copy.deepcopy(expected)
    expected["document"]["pages"] = 2
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_page_count_mismatch"
    }


def test_validate_visual_review_page_bool_invalid(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["page"] = True
    data["pages"][0]["page"] = True
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_page_numbers_invalid"
    }


def test_validate_visual_review_synthetic_string_invalid(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["synthetic"] = "true"
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_synthetic_invalid"
    }


def test_validate_visual_review_reviewer_missing(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["reviewer"] = ""
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_reviewer_missing"
    }


def test_validate_visual_review_png_missing(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["png"] = "renders/missing.png"
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_render_stale"
    }


def test_validate_visual_review_png_hash_mismatch(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["sha256"] = "0" * 64
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_render_stale"
    }


def test_validate_visual_review_v1_unsupported(tmp_path) -> None:
    _, expected, _ = _valid_visual_review(tmp_path)
    data = {"version": 1, "pages": [{"page": 1, "status": "reviewed"}]}
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_v1_unsupported"
    }


def test_validate_visual_review_page_pdf_sha_mismatch(tmp_path) -> None:
    data, expected, _ = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["pdf_sha256"] = "0" * 64
    assert _codes(validate_visual_review(tmp_path, data, expected)) == {
        "visual_review_pdf_sha_mismatch"
    }


def test_image_review_evidence_same_version_ok(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    evidence = image_review_evidence(data, pdf_sha, [1], "document")
    assert evidence is not None
    assert evidence["pages"] == [1]
    assert evidence["pdf_sha256"] == pdf_sha
    assert evidence["synthetic"] is False
    assert evidence["reviewers"] == ["测试审核人"]


def test_image_review_evidence_sha_mismatch_none(tmp_path) -> None:
    data, _, _ = _valid_visual_review(tmp_path)
    assert image_review_evidence(data, "0" * 64, [1], "document") is None


def test_image_review_evidence_synthetic_none(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["synthetic"] = True
    assert image_review_evidence(data, pdf_sha, [1], "document") is None


def test_image_review_evidence_reviewer_missing_none(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["reviewer"] = ""
    assert image_review_evidence(data, pdf_sha, [1], "document") is None


def test_image_review_evidence_reviewed_at_missing_none(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["reviewed_at"] = None
    assert image_review_evidence(data, pdf_sha, [1], "document") is None


def test_image_review_evidence_page_pdf_sha_mismatch_none(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["pdf_sha256"] = "0" * 64
    assert image_review_evidence(data, pdf_sha, [1], "document") is None


def test_image_review_evidence_pending_none(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    data = copy.deepcopy(data)
    data["documents"]["document"]["pages"][0]["status"] = "pending"
    assert image_review_evidence(data, pdf_sha, [1], "document") is None


def test_image_review_evidence_missing_page_none(tmp_path) -> None:
    data, _, pdf_sha = _valid_visual_review(tmp_path)
    assert image_review_evidence(data, pdf_sha, [1, 2], "document") is None
