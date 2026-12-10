"""独立评审协议：分角色任务、P0/P1 闸门与交付前置件检查。

本命令不替代评审模型或专家；只生成可审核任务、汇总已有问题与缺失产物。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..quality.render import RenderError, render_pdf_pages
from ..quality.visual_review import (
    VisualReviewError,
    build_visual_review,
    load_visual_review,
    merge_visual_review,
    summary as visual_summary,
)
from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)


class ReviewError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


ROLE_TASKS = [
    {
        "role": "招投标合规",
        "scope": ["MAND", "DISQ", "FORMAT", "TPL"],
        "checks": ["强制章节", "否决条款", "暗标", "提交格式与页数"],
    },
    {
        "role": "工程技术",
        "scope": ["REQ"],
        "checks": ["工艺与重难点", "设备参数", "方案可施工性"],
    },
    {
        "role": "图纸与清单",
        "scope": ["BoQ", "drawing"],
        "checks": ["数量单位", "图纸版本", "施工边界"],
    },
    {
        "role": "施工组织与计划",
        "scope": ["plan", "layout"],
        "checks": ["平面布置", "关键路径", "资源峰值", "工期约束"],
    },
    {
        "role": "质量安全",
        "scope": ["quality", "safety"],
        "checks": ["危险源", "质量控制点", "专项措施", "验收"],
    },
    {
        "role": "人员与手续",
        "scope": ["personnel", "procedures"],
        "checks": ["资格有效期", "真实证据", "手续适用性", "责任主体"],
    },
    {
        "role": "视觉与排版",
        "scope": ["PDF", "visual"],
        "checks": ["逐页审核", "字体/页码/图表", "暗标身份", "可检索文本"],
    },
    {
        "role": "综合评标",
        "scope": ["score", "evidence"],
        "checks": ["实际分制", "证据与页码", "主观区间", "废标门槛"],
    },
]


def _items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReviewError("invalid_json", f"{filename} 解析失败: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    if isinstance(data, list):
        return data
    raise ReviewError("invalid_structure", f"{filename} 必须是数组或 items 数组")


def build_review_plan(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="review"):
        state = load_state(root)
        issues = _items(root, "issues.json")
        for index, issue in enumerate(issues):
            messages = validate_document(issue, "issue")
            if messages:
                raise ReviewError(
                    "issue_schema",
                    "问题登记未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
        open_issues = [
            i for i in issues if i.get("status") not in ("fixed", "verified", "waived")
        ]
        blocking_issues = [
            i for i in open_issues if i.get("priority") in ("P0", "P1")
        ]

        artifacts = {
            "document_pdf": root / "build" / "document" / "main.pdf",
            "visual_pdf": root / "build" / "visual" / "main.pdf",
            "scoring_report": root / "review" / "scoring-report.json",
            "response_matrix": root / "analysis" / "response-matrix.json",
            "page_index": root / "build" / "document" / "page-index.json",
            "visual_page_index": root / "build" / "visual" / "page-index.json",
            "document_config": root / "data" / "document_config.json",
            "visual_config": root / "data" / "visual_config.json",
        }
        present = {name: path.is_file() for name, path in artifacts.items()}
        missing = [name for name, exists in present.items() if not exists]

        def _sha(path: Path) -> str | None:
            if not path.is_file():
                return None
            digest = hashlib.sha256()
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()

        artifact_sha256 = {name: _sha(path) for name, path in artifacts.items()}

        rendered: dict[str, dict] = {}
        render_errors: dict[str, str] = {}
        for mode, key in (("document", "document_pdf"), ("visual", "visual_pdf")):
            if not present[key]:
                continue
            pdf = artifacts[key]
            try:
                pages = render_pdf_pages(
                    pdf, root / "review" / "rendered" / mode
                )
            except RenderError as exc:
                render_errors[mode] = str(exc)
                continue
            rendered[mode] = {
                "pdf": str(pdf.relative_to(root)).replace("\\", "/"),
                "sha256": artifact_sha256[key],
                "pages": pages,
            }
        existing_visual = None
        try:
            existing_visual = load_visual_review(root)
        except VisualReviewError as exc:
            if exc.code != "visual_review_missing":
                raise ReviewError(
                    "visual_review_invalid",
                    f"既有视觉审核记录无法读取，拒绝覆盖: {exc}",
                ) from exc
        if rendered:
            merged = merge_visual_review(existing_visual, rendered)
        else:
            merged = build_visual_review({})
            merged["error"] = render_errors or "缺少可渲染的 PDF"
        if render_errors:
            merged["render_errors"] = render_errors
        atomic_write_json(root / "review" / "visual-review.json", merged)
        visual_review = merged

        tasks = []
        for item in ROLE_TASKS:
            tasks.append(
                {
                    "role": item["role"],
                    "scope": item["scope"],
                    "checks": item["checks"],
                    "inputs": [
                        name for name, exists in present.items() if exists
                    ],
                    "status": "pending",
                }
            )
        required_present = all(
            present[key]
            for key in ("document_pdf", "scoring_report", "response_matrix", "page_index")
        )
        blockers = bool(blocking_issues or not required_present or render_errors)
        report = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "open_issues": len(open_issues),
            "blocking_issues": [
                {
                    "issue_id": i.get("issue_id"),
                    "priority": i.get("priority"),
                    "description": i.get("description"),
                    "status": i.get("status"),
                }
                for i in blocking_issues
            ],
            "artifacts": present,
            "artifact_sha256": artifact_sha256,
            "missing_artifacts": missing,
            "visual_review": {
                **visual_summary(visual_review),
                "error": visual_review.get("error"),
                "render_errors": visual_review.get("render_errors"),
            },
            "tasks": tasks,
            "blockers": blockers,
            "notes": [
                "本计划不替代评审模型或专家签认",
                "P0/P1 未解决不得标记正式可交付",
                "正式 PDF 必须与评分报告、响应矩阵、页码索引对应同一哈希",
            ],
        }
        review = root / "review"
        review.mkdir(parents=True, exist_ok=True)
        atomic_write_json(review / "review-plan.json", report)

        stage = state.setdefault("stages", {}).setdefault(
            "review",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", []) if a.get("path") != "review/review-plan.json"
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "review-plan", "path": "review/review-plan.json"},
            {"artifact_id": "visual-review", "path": "review/visual-review.json"},
        ]
        save_state(root, state)
        return report


def update_issue_status(
    project_dir: Path,
    issue_id: str,
    status: str,
    recheck_result: str = "",
) -> dict:
    valid = {"open", "fixing", "fixed", "verified", "waived", "blocked"}
    if status not in valid:
        raise ReviewError("invalid_issue_status", f"问题状态无效: {status}")
    root = project_dir.expanduser().resolve()
    issues = _items(root, "issues.json")
    target = next((i for i in issues if i.get("issue_id") == issue_id), None)
    if target is None:
        raise ReviewError("issue_not_found", f"问题不存在: {issue_id}")
    for index, issue in enumerate(issues):
        messages = validate_document(issue, "issue")
        if messages:
            raise ReviewError(
                "issue_schema", "问题登记未通过 schema 校验", {"index": index, "errors": messages}
            )
    previous = target.get("status")
    target.setdefault("status_history", []).append(
        {
            "from": previous,
            "to": status,
            "at": utc_now(),
            "note": recheck_result,
        }
    )
    target["status"] = status
    if recheck_result:
        target["recheck_result"] = recheck_result
        target["recheck_at"] = utc_now()
    atomic_write_json(root / "data" / "issues.json", issues)
    return target
