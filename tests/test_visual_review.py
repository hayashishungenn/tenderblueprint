"""视觉审核状态回填测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.quality.visual_review import (
    VisualReviewError,
    summary,
    update_page_status,
)
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    write_json(
        tmp_path / "review" / "visual-review.json",
        {
            "status": "pending",
            "pages": [
                {"page": 1, "status": "pending"},
                {"page": 2, "status": "pending"},
            ],
        },
    )
    return tmp_path


def test_update_status_and_summary(tmp_path) -> None:
    project = make_project(tmp_path)
    data = update_page_status(project, 1, "reviewed", "版面通过")
    assert data["pages"][0]["status"] == "reviewed"
    assert data["status"] == "pending"
    data = update_page_status(project, 2, "rejected", "图表遮挡")
    assert data["status"] == "reviewed"
    result = summary(data)
    assert result["counts"] == {"reviewed": 1, "rejected": 1}
    assert result["rejected_pages"] == [2]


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
