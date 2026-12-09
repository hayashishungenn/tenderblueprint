"""视觉审核逐页状态回填。

页面由 review 渲染为 PNG；本模块只记录人工/视觉模型结论，不自动判断。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..workflow.state import atomic_write_json

VALID_STATUS = {"pending", "reviewed", "rejected"}


class VisualReviewError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def review_path(project_dir: Path) -> Path:
    return project_dir.expanduser().resolve() / "review" / "visual-review.json"


def load_visual_review(project_dir: Path) -> dict:
    path = review_path(project_dir)
    if not path.is_file():
        raise VisualReviewError("visual_review_missing", "缺少 review/visual-review.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VisualReviewError("visual_review_invalid", f"视觉审核记录解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise VisualReviewError("visual_review_invalid", "视觉审核记录必须是对象")
    return data


def update_page_status(
    project_dir: Path, page: int, status: str, note: str = ""
) -> dict:
    if status not in VALID_STATUS:
        raise VisualReviewError("invalid_status", f"状态无效: {status}")
    data = load_visual_review(project_dir)
    pages = data.get("pages") or []
    target = next((p for p in pages if p.get("page") == page), None)
    if target is None:
        raise VisualReviewError("page_not_found", f"视觉审核记录中没有第 {page} 页")
    target["status"] = status
    target["note"] = note
    data["status"] = (
        "reviewed"
        if pages and all(p.get("status") in ("reviewed", "rejected") for p in pages)
        else "pending"
    )
    atomic_write_json(review_path(project_dir), data)
    return data


def summary(data: dict) -> dict:
    pages = data.get("pages") or []
    counts: dict[str, int] = {}
    for page in pages:
        status = str(page.get("status") or "pending")
        counts[status] = counts.get(status, 0) + 1
    return {
        "status": data.get("status") or ("reviewed" if pages and not counts.get("pending") else "pending"),
        "pages": len(pages),
        "counts": counts,
        "rejected_pages": [p.get("page") for p in pages if p.get("status") == "rejected"],
    }
