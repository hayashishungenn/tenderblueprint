"""独立评审协议：分角色任务、P0/P1 闸门与交付前置件检查。

本命令不替代评审模型或专家；只生成可审核任务、汇总已有问题与缺失产物。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..quality.defects import run_machine_prescreen
from ..quality.render import RenderError, render_pdf_pages
from ..quality.visual_review import (
    attach_findings,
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


TASK_STATUSES = ("pending", "approved", "rejected")
REQUIRED_ARTIFACT_KEYS = (
    "document_pdf",
    "scoring_report",
    "response_matrix",
    "page_index",
)
SIGNOFF_FIELDS = (
    "status",
    "reviewer",
    "reviewed_at",
    "document_pdf_sha256",
    "synthetic",
)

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


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pdf_hashes(root: Path) -> dict[str, str | None]:
    return {
        "document_pdf": _sha256_file(root / "build" / "document" / "main.pdf"),
    }


def _tasks_blocking(tasks: object) -> bool:
    if not isinstance(tasks, list) or not tasks:
        return True
    for task in tasks:
        if not isinstance(task, dict):
            return True
        if task.get("status") != "approved" or task.get("synthetic") is True:
            return True
    return False


def _preserved_signoff(
    old: object, document_pdf_sha256: str | None
) -> dict | None:
    """仅当旧签审完整且哈希与当前 PDF 一致时保留；否则视为失效重新待审。"""
    if not isinstance(old, dict):
        return None
    if old.get("status") not in ("approved", "rejected"):
        return None
    reviewer = old.get("reviewer")
    reviewed_at = old.get("reviewed_at")
    if not isinstance(reviewer, str) or not reviewer.strip():
        return None
    if not isinstance(reviewed_at, str) or not reviewed_at.strip():
        return None
    if not isinstance(old.get("synthetic"), bool):
        return None
    if old.get("document_pdf_sha256") != document_pdf_sha256:
        return None
    return {
        "status": old["status"],
        "reviewer": reviewer,
        "reviewed_at": reviewed_at,
        "document_pdf_sha256": document_pdf_sha256,
        "synthetic": old["synthetic"],
    }


def _required_present(present: dict) -> bool:
    """必需产物齐备判定（build_review_plan 与 update_role_signoff 共用，R2.1.1）。
    """
    required_keys = list(REQUIRED_ARTIFACT_KEYS)
    return all(present.get(key, False) for key in required_keys)


def _prescreen_content_hash(root: Path) -> str | None:
    """预筛内容哈希：去 generated_at 后规范化序列化（R2.1.4 配套）。

    build_review_plan 每次重算预筛并写入新 generated_at，整文件
    哈希必然变化；签审失效判定须以预筛内容（PDF 哈希/问题清单）
    为准，时间戳变化不使签审失效，内容变化仍失效。
    """
    path = root / "review" / "machine-prescreen.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    cleaned = {k: v for k, v in data.items() if k != "generated_at"}
    import hashlib as _hl

    payload = json.dumps(cleaned, ensure_ascii=False, sort_keys=True)
    return _hl.sha256(payload.encode("utf-8")).hexdigest()


def _existing_signoffs(root: Path, hashes: dict) -> dict[str, dict]:
    path = root / "review" / "review-plan.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        return {}
    previous = data.get("artifact_sha256")
    # R2.1.4：评分/矩阵/配置/页码索引/预筛任一变更都使既有签审失效，
    # 否则评分或展示配置改版后旧签认被误保留为 approved。预筛以
    # 内容哈希（去 generated_at）判定，避免时间戳刷新恒失效。
    _keys = (
        "document_report", "composition_coverage", "draft_manifest", "authoring_progress",
        "scoring_report", "response_matrix", "document_config",
        "page_index",
    )
    _prescreen_now = _prescreen_content_hash(root)
    _prescreen_prev = previous.get("machine_prescreen_content") if isinstance(previous, dict) else None
    _prescreen_ok = (
        _prescreen_now is None and _prescreen_prev is None
    ) or _prescreen_now == _prescreen_prev
    if not isinstance(previous, dict) or not _prescreen_ok or any(
        previous.get(key) != hashes.get(key) for key in _keys
    ):
        return {}
    result: dict[str, dict] = {}
    for task in data["tasks"]:
        if isinstance(task, dict) and isinstance(task.get("role"), str):
            result[task["role"]] = task
    return result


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


def _typography_summary(root: Path) -> dict:
    """读取 build/document/report.json 的逐块排版结论（R3-04）。

    failed → blocking；unverified 仅当 build 报告中
    typography_unverified 为 error 级（strict_format）时 blocking，
    否则只列 problems 待核；报告缺失（历史/合成项目未走 build）不阻断，
    报告存在但结构无效按阻断处理。
    """
    rel = "build/document/report.json"
    path = root / rel
    if not path.is_file():
        return {"status": "missing", "problems": [], "blocking": False, "report": rel}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "invalid",
            "problems": [f"{rel} 解析失败: {exc}"],
            "blocking": True,
            "report": rel,
        }
    if not isinstance(data, dict) or not isinstance(data.get("typography_checks"), dict):
        return {
            "status": "invalid",
            "problems": [f"{rel} 缺少 typography_checks 对象"],
            "blocking": True,
            "report": rel,
        }
    checks = data["typography_checks"]
    status = checks.get("status")
    problems = [str(item) for item in checks.get("problems") or []]
    if status not in ("passed", "failed", "unverified", "skipped"):
        return {
            "status": "invalid",
            "problems": problems + [f"typography_checks.status 无效: {status!r}"],
            "blocking": True,
            "report": rel,
        }
    blocking = status == "failed"
    if status == "unverified":
        issues = data.get("issues") if isinstance(data.get("issues"), list) else []
        blocking = any(
            isinstance(item, dict)
            and item.get("code") == "typography_unverified"
            and item.get("severity") == "error"
            for item in issues
        )
    return {
        "status": status,
        "problems": problems,
        "blocking": blocking,
        "report": rel,
        "tool": checks.get("tool"),
        "mode": checks.get("mode"),
    }


def _plan_typography_blocking(plan: object) -> bool:
    if not isinstance(plan, dict):
        return False
    section = plan.get("typography_checks")
    if not isinstance(section, dict):
        return False
    return section.get("blocking") is True or section.get("status") in (
        "failed",
        "invalid",
    )


def _prescreen_plan_section(report: dict, report_sha256: str | None) -> dict:
    """评审计划中的机器预筛摘要与待核清单（error→P1 阻断，warning 非阻断）。"""
    todo_blocking: list[dict] = []
    todo_warning: list[dict] = []
    todo_unknown: list[dict] = []

    def _item(mode: str, issue: dict, priority, blocking: bool, action: str) -> dict:
        return {
            "mode": mode,
            "code": issue.get("code"),
            "severity": issue.get("severity"),
            "page": issue.get("page"),
            "message": issue.get("message"),
            "priority": priority,
            "blocking": blocking,
            "action": action,
        }

    documents = report.get("documents") if isinstance(report.get("documents"), dict) else {}
    for mode, entry in documents.items():
        if not isinstance(entry, dict):
            continue
        for issue in entry.get("error") or []:
            if isinstance(issue, dict):
                todo_blocking.append(
                    _item(
                        mode,
                        issue,
                        "P1",
                        True,
                        "整改源文件后重新运行 review 并复核；正式导出阻断",
                    )
                )
        for issue in entry.get("warning") or []:
            if isinstance(issue, dict):
                todo_warning.append(
                    _item(mode, issue, None, False, "人工核查后决定是否整改，不阻断导出")
                )
        for issue in entry.get("unknown") or []:
            if isinstance(issue, dict):
                todo_unknown.append(
                    _item(mode, issue, None, False, "该项机器未检查，须在逐页审核中补查")
                )
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    return {
        "report": "review/machine-prescreen.json",
        "report_sha256": report_sha256,
        "scope": report.get("scope"),
        "manual_review_required": True,
        "status": summary.get("status"),
        "pdf_sha256": report.get("pdf_sha256"),
        "summary": summary,
        "documents": summary.get("documents") or {},
        "todo": {
            "blocking": todo_blocking,
            "warning": todo_warning,
            "unknown": todo_unknown,
            "not_implemented": list(summary.get("not_implemented") or []),
        },
    }


def _plan_prescreen_blocking(plan: object) -> bool:
    if not isinstance(plan, dict):
        return False
    section = plan.get("machine_prescreen")
    if not isinstance(section, dict):
        return False
    summary = section.get("summary") if isinstance(section.get("summary"), dict) else {}
    if summary.get("blocking") is True:
        return True
    todo = section.get("todo") if isinstance(section.get("todo"), dict) else {}
    if todo.get("blocking"):
        return True
    return section.get("status") in ("unavailable", "failed")


def _review_authoring(root: Path, lock: ProjectLock) -> dict:
    from ..requirements.authoring_progress import PROGRESS_REL, invalidate_in_project
    from ..requirements.scoring_outline import load_scoring_outline, project_input_hashes
    from .writing_audit import build_writing_audit_report

    outline = load_scoring_outline(root)
    stale = outline is not None and outline.get("input_hashes") != project_input_hashes(root)
    if (root / PROGRESS_REL).is_file():
        digest = outline.get("input_digest") if outline and not stale else ""
        invalidate_in_project(root, current_digest=digest or "", reason="编制依据变化，请复核评分目录", _lock=lock)
    if stale:
        return {"status": "blocked", "reason": "评分目录输入变化，请更新目录并重新确认"}
    if not ((root / "analysis/effective-requirements.json").is_file()
            or any(_items(root, name) for name in ("engineering_facts.json", "content_blocks.json", "requirements.json"))):
        return {"status": "not_applicable", "reason": "无登记要求、事实及响应块"}
    audit = build_writing_audit_report(root, _lock=lock, verify_pdf=True)
    if _items(root, "requirements.json") and not (root / "analysis/effective-requirements.json").is_file():
        return {"status": "blocked", "reason": "缺少生效要求清单，请先核对招标要求及补遗"}
    return {"status": "blocked" if audit["blocking"] else "checked", "summary": audit["summary"],
            "sha256": _sha256_file(root / "analysis/writing-audit.json")}


def build_review_plan(project_dir: Path) -> dict:
    from ..requirements.authoring_progress import AuthoringProgressError
    from ..requirements.effective import EffectiveError
    from ..requirements.scoring_outline import ScoringOutlineError
    from .writing_audit import WritingAuditError

    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="review") as lock:
        state = load_state(root)
        try:
            writing = _review_authoring(root, lock)
        except (AuthoringProgressError, EffectiveError, ScoringOutlineError, WritingAuditError) as exc:
            raise ReviewError(exc.code, str(exc), exc.details) from exc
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
            "scoring_report": root / "review" / "scoring-report.json",
            "response_matrix": root / "analysis" / "response-matrix.json",
            "page_index": root / "build" / "document" / "page-index.json",
            "document_config": root / "data" / "document_config.json",
            "machine_prescreen": root / "review" / "machine-prescreen.json",
            "composition_coverage": root / "internal" / "coverage.json",
            "draft_manifest": root / "internal" / "draft_manifest.json",
            "document_report": root / "build" / "document" / "report.json",
        }
        present = {name: path.is_file() for name, path in artifacts.items()}

        # 机器预筛每次 review 对当前 PDF 重算并覆盖旧报告（ADR-0042）；
        # 预筛不写 visual-review、不把任何页面标为已审核。
        prescreen_pdfs = {"document": artifacts["document_pdf"]} if present["document_pdf"] else {}
        prescreen_report = run_machine_prescreen(
            root, prescreen_pdfs, generated_at=utc_now()
        )
        prescreen_path = artifacts["machine_prescreen"]
        atomic_write_json(prescreen_path, prescreen_report)
        present["machine_prescreen"] = prescreen_path.is_file()
        machine_prescreen = _prescreen_plan_section(
            prescreen_report, _sha256_file(prescreen_path)
        )
        typography = _typography_summary(root)
        missing = [name for name, exists in present.items() if not exists and name not in ("composition_coverage", "draft_manifest")]

        artifact_sha256 = {
            name: _sha256_file(path) for name, path in artifacts.items()
        }
        # R2.1.4 配套：预筛内容哈希（去 generated_at）供签审失效判定。
        artifact_sha256["machine_prescreen_content"] = _prescreen_content_hash(root)
        artifact_sha256["authoring_progress"] = _sha256_file(root / "analysis/authoring-progress.json")

        rendered: dict[str, dict] = {}
        render_errors: dict[str, str] = {}
        for mode, pdf in prescreen_pdfs.items():
            try:
                pages = render_pdf_pages(
                    pdf, root / "review" / "rendered" / mode
                )
            except RenderError as exc:
                render_errors[mode] = str(exc)
                continue
            rendered[mode] = {
                "pdf": str(pdf.relative_to(root)).replace("\\", "/"),
                "sha256": artifact_sha256["document_pdf"],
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
        page_checks = attach_findings(root, merged, existing_visual, prescreen_report)
        atomic_write_json(root / "review" / "visual-review.json", merged)
        visual_review = merged

        existing_signoffs = {} if writing["status"] == "blocked" else _existing_signoffs(root, artifact_sha256)
        tasks = []
        for item in ROLE_TASKS:
            signoff = _preserved_signoff(
                existing_signoffs.get(item["role"]),
                artifact_sha256.get("document_pdf"),
            )
            if signoff is None:
                signoff = {
                    "status": "pending",
                    "reviewer": None,
                    "reviewed_at": None,
                    "document_pdf_sha256": None,
                    "synthetic": False,
                }
            tasks.append(
                {
                    "role": item["role"],
                    "scope": item["scope"],
                    "checks": item["checks"],
                    "inputs": [
                        name for name, exists in present.items() if exists
                    ],
                    **signoff,
                }
            )
        required_present = _required_present(present)
        blockers = bool(
            blocking_issues
            or not required_present
            or render_errors
            or _tasks_blocking(tasks)
            or bool((prescreen_report.get("summary") or {}).get("blocking"))
            or typography["blocking"]
            or writing["status"] == "blocked"
        )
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
            "writing_audit": writing,
            "page_checks": page_checks,
            "artifact_sha256": artifact_sha256,
            "missing_artifacts": missing,
            "visual_review": {
                **visual_summary(visual_review),
                "error": visual_review.get("error"),
                "render_errors": visual_review.get("render_errors"),
            },
            "machine_prescreen": machine_prescreen,
            "typography_checks": typography,
            "tasks": tasks,
            "blockers": blockers,
            "notes": [
                "本计划不替代评审模型或专家签认",
                "P0/P1 未解决不得标记正式可交付",
                "正式 PDF 必须与评分报告、响应矩阵、页码索引对应同一哈希",
                "角色任务未全部 approved（含 pending/rejected/synthetic）不得标记正式可交付",
                "机器预筛通过不表示页面已审核；error 为 P1 阻断待核，warning 非阻断，unknown/not_implemented 须逐页审核补查",
                "机器预筛报告绑定当前 PDF 哈希，PDF 变化后重新运行 review；逐块排版 failed 或 unverified(error) 阻断正式可交付",
            ],
        }
        schema_errors = validate_document(report, "review_plan")
        if schema_errors:
            raise ReviewError(
                "review_plan_schema",
                "评审计划未通过 schema 校验",
                {"errors": schema_errors},
            )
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
            a
            for a in stage.get("artifacts", [])
            if a.get("path")
            not in (
                "review/review-plan.json",
                "review/visual-review.json",
                "review/machine-prescreen.json",
            )
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "review-plan", "path": "review/review-plan.json"},
            {"artifact_id": "visual-review", "path": "review/visual-review.json"},
            {"artifact_id": "machine-prescreen", "path": "review/machine-prescreen.json"},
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


def update_role_signoff(
    project_dir: Path,
    role: str,
    status: str,
    reviewer: str = "",
    synthetic: bool = False,
) -> dict:
    """回填单个角色的签审记录，并按当前状态重算 blockers。

    approved/rejected 必须提供 reviewer，绑定当前 PDF 哈希；
    pending 清空签审字段。synthetic 只记录标记，正式导出不认作签认。
    返回更新后的完整 review-plan 报告。
    """
    roles = [item["role"] for item in ROLE_TASKS]
    if role not in roles:
        raise ReviewError(
            "role_task_unknown", f"评审角色未知: {role}", {"role": role, "roles": roles}
        )
    if status not in TASK_STATUSES:
        raise ReviewError(
            "invalid_role_status",
            f"角色签审状态无效: {status}",
            {"status": status, "valid": list(TASK_STATUSES)},
        )
    if not isinstance(reviewer, str):
        raise ReviewError("reviewer_invalid", "reviewer 必须是字符串")
    reviewer_text = reviewer.strip()
    if status in ("approved", "rejected") and not reviewer_text:
        raise ReviewError(
            "reviewer_required",
            f"{role} 标记 {status} 必须提供 reviewer",
            {"role": role, "status": status},
        )
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="review"):
        load_state(root)
        plan_path = root / "review" / "review-plan.json"
        if not plan_path.is_file():
            raise ReviewError(
                "review_plan_missing", "缺少评审计划，请先运行 review 生成计划"
            )
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ReviewError(
                "review_plan_invalid", f"评审计划解析失败: {exc}"
            ) from exc
        if not isinstance(plan, dict) or not isinstance(plan.get("tasks"), list):
            raise ReviewError("review_plan_invalid", "评审计划缺少 tasks 数组")
        hashes = _pdf_hashes(root)
        target = None
        for task in plan["tasks"]:
            if not isinstance(task, dict):
                continue
            # 旧版任务缺签审字段时补默认值，不编造 reviewer/时间/哈希
            for field, default in (
                ("status", "pending"),
                ("reviewer", None),
                ("reviewed_at", None),
                ("document_pdf_sha256", None),
                ("synthetic", False),
            ):
                task.setdefault(field, default)
            if task.get("role") == role:
                target = task
        if target is None:
            raise ReviewError(
                "role_task_unknown",
                f"评审计划中没有角色任务: {role}",
                {"role": role},
            )
        if status == "pending":
            target.update(
                status="pending",
                reviewer=None,
                reviewed_at=None,
                document_pdf_sha256=None,
                synthetic=bool(synthetic),
            )
        else:
            target.update(
                status=status,
                reviewer=reviewer_text,
                reviewed_at=utc_now(),
                document_pdf_sha256=hashes["document_pdf"],
                synthetic=bool(synthetic),
            )
        present_now = {
            "document_pdf": (root / "build" / "document" / "main.pdf").is_file(),
            "scoring_report": (root / "review" / "scoring-report.json").is_file(),
            "response_matrix": (root / "analysis" / "response-matrix.json").is_file(),
            "page_index": (root / "build" / "document" / "page-index.json").is_file(),
        }
        required_present = _required_present(present_now)
        blocking_issues = plan.get("blocking_issues")
        visual = plan.get("visual_review") if isinstance(plan.get("visual_review"), dict) else {}
        plan["blockers"] = bool(
            not isinstance(blocking_issues, list)
            or blocking_issues
            or not required_present
            or visual.get("render_errors")
            or _tasks_blocking(plan["tasks"])
            or _plan_prescreen_blocking(plan)
            or _plan_typography_blocking(plan)
            or (plan.get("writing_audit") or {}).get("status") == "blocked"
        )
        atomic_write_json(plan_path, plan)
        return plan
