"""正式交付导出：评审闸门、PDF 校验、哈希归档与事务发布。

正式导出（draft=False）默认 fail-closed：
- review-plan / 视觉审核 / 评分报告 / 响应矩阵 / 页码索引 / 配置必须可解析且字段合法
- review-plan 每个角色任务必须 approved 且绑定当前 PDF 哈希，pending/rejected/synthetic 不得正式导出
- 严格暗标下 image_unscanned 必须有同版 PDF 逐页图像审查证据，否则阻断
- 逐页视觉审核必须覆盖当前 PDF 哈希的全部页面，合成回填不作为正式审核
- 审核结论必须绑定当前 PDF、评分报告、响应矩阵、页码索引与配置哈希
- 暗标策略从配置读取；缺失/冲突/损坏直接阻断，不默认明标
- 机器预筛报告（review/machine-prescreen.json）须与当前 PDF 哈希绑定且无 error；
  unavailable/failed/过期/结构错误阻断，warning/unknown 不阻断但不解除逐页审核
- build 报告逐块排版 failed 或 unverified(error) 阻断（报告缺失的历史项目跳过）
- 公开目录只含交付 PDF 与最小 manifest；内部记录单独保存

草稿导出（--draft）跳过正式闸门，输出到 deliverables/draft/。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import uuid
from pathlib import Path

from .anonymity import AnonymityError, scan_anonymity, write_anonymity_report
from .defects import VisualDefectError, validate_machine_prescreen
from .pdf import PdfQualityError, inspect_pdf
from .visual_review import image_review_evidence, validate_visual_review
from ..workflow.state import (
    ProjectError,
    ProjectLock,
    _is_link_component,
    atomic_write_json,
    guarded_rmtree,
    guarded_rmtree_quiet,
    load_state,
    save_state,
    utc_now,
)


class ExportError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _cleanup_quiet(target: Path, allowed_root: Path) -> None:
    """发布收尾清理：尽力删除本进程 staging/backup，守卫失败时保留现场并告警。

    路径由本进程以 uuid 在 deliverables 下确定创建；若组件被替换为越界链接
    或删除失败，目录原样保留并通过 export 警告（publish_warnings）上报，
    不再静默吞没。主异常路径由调用方继续抛出原始失败。
    """
    try:
        removed = guarded_rmtree_quiet(target, allowed_roots=[allowed_root])
    except Exception as exc:  # pragma: no cover - 守卫内部不应抛
        removed = False
        _ = exc
    if not removed and target.exists():
        raise ExportError(
            "export_cleanup_failed",
            f"导出临时目录清理失败（已保留现场）: {target}",
            {"target": str(target)},
        )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json_strict(path: Path, code: str, label: str) -> object:
    if not path.is_file():
        raise ExportError(f"{code}_missing", f"缺少{label}: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ExportError(
            "artifact_json_invalid", f"{label}解析失败: {path}: {exc}"
        ) from exc


def _pdf_info(path: Path) -> dict:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if not reader.pages:
            raise ExportError("pdf_empty", f"PDF 没有页面: {path}")
        box = reader.pages[0].mediabox
        return {
            "pages": len(reader.pages),
            "page_size_pt": [round(float(box.width), 2), round(float(box.height), 2)],
        }
    except ExportError:
        raise
    except Exception as exc:
        raise ExportError("pdf_invalid", f"PDF 无法读取: {path}: {exc}") from exc


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", value).strip("-")
    return cleaned[:60] or "tender"


def _validate_review_plan(
    plan: object, current: dict[str, str], required: list[str]
) -> dict:
    if not isinstance(plan, dict):
        raise ExportError("review_plan_invalid", "review-plan.json 必须是对象")
    blockers = plan.get("blockers")
    if not isinstance(blockers, bool):
        raise ExportError("review_blockers", "review-plan 缺少布尔 blockers 字段")
    if blockers:
        raise ExportError(
            "review_blockers",
            "评审仍有 P0/P1 或缺少正式 PDF，不能正式导出",
            {"blocking_issues": plan.get("blocking_issues", [])},
        )
    blocking_issues = plan.get("blocking_issues")
    if not isinstance(blocking_issues, list):
        raise ExportError("review_plan_invalid", "review-plan 缺少 blocking_issues 数组")
    if blocking_issues:
        raise ExportError(
            "review_plan_inconsistent",
            "review-plan 声明 blockers=false 但 blocking_issues 非空",
            {"blocking_issues": blocking_issues},
        )
    bound = plan.get("artifact_sha256")
    if not isinstance(bound, dict):
        raise ExportError(
            "review_plan_unbound", "review-plan 缺少 artifact_sha256，请重新运行 review"
        )
    mismatches = []
    for name in required:
        expected = bound.get(name)
        actual = current.get(name)
        if not isinstance(expected, str):
            raise ExportError(
                "review_plan_unbound",
                f"review-plan 未绑定 {name}，请重新运行 review",
                {"artifact": name},
            )
        if expected != actual:
            mismatches.append(
                {
                    "artifact": name,
                    "expected": expected[:12],
                    "actual": (actual or "")[:12],
                }
            )
    # 仅核对本次交付模式。签认后移走已绑定文件也须使签认失效。
    optional = ["composition_coverage", "draft_manifest"]
    optional.extend(f"{mode}_report" for mode in ("document", "visual") if f"{mode}_pdf" in current)
    for name in optional:
        # 旧工程允许评审后补充排版诊断，仍须通过排版检查。组稿必须绑定构建报告。
        if name.endswith("_report") and bound.get(name) is None and "composition_coverage" not in current:
            continue
        if bound.get(name) != current.get(name):
            mismatches.append({
                "artifact": name,
                "expected": str(bound.get(name) or "")[:12],
                "actual": (current.get(name) or "")[:12],
            })
    if mismatches:
        raise ExportError(
            "artifact_hash_mismatch",
            "评审后产物已变更，旧评审结论失效",
            {"mismatches": mismatches},
        )
    _validate_review_tasks(plan, current)
    return plan


_TASK_STATUSES = ("pending", "approved", "rejected")


def _validate_review_tasks(plan: dict, current: dict[str, str]) -> None:
    """严格校验角色签审任务：缺字段/类型错误/pending/rejected/synthetic/哈希不符一律阻断。

    独立于 plan 的 blockers 布尔值（手工把 blockers 改成 false 不能绕过）；
    synthetic 只允许 draft，正式导出不认作签认。
    visual_pdf_sha256 仅在本次导出包含图册（current 有 visual_pdf）时校验。
    """
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise ExportError(
            "review_tasks_missing",
            "review-plan 缺少非空 tasks 数组，请重新运行 review 并完成角色签审",
            {"tasks": tasks if isinstance(tasks, list) else None},
        )
    document_sha = current.get("document_pdf")
    check_document = "document_pdf" in current
    check_visual = "visual_pdf" in current
    visual_sha = current.get("visual_pdf") if check_visual else None
    for index, task in enumerate(tasks):
        role = task.get("role") if isinstance(task, dict) else None
        where = {"index": index, "role": role}
        if not isinstance(task, dict):
            raise ExportError(
                "review_task_invalid", f"review-plan 第 {index + 1} 项任务不是对象", where
            )
        if not isinstance(role, str) or not role.strip():
            raise ExportError(
                "review_task_invalid", f"review-plan 第 {index + 1} 项任务缺少角色", where
            )
        status = task.get("status")
        if status not in _TASK_STATUSES:
            raise ExportError(
                "review_task_status_invalid",
                f"{role} 任务 status 无效: {status!r}",
                {**where, "status": status},
            )
        if status == "pending":
            raise ExportError(
                "review_task_pending", f"{role} 任务尚未签审（pending）", where
            )
        if status == "rejected":
            raise ExportError(
                "review_task_rejected", f"{role} 任务被驳回（rejected）", where
            )
        synthetic = task.get("synthetic")
        if not isinstance(synthetic, bool):
            raise ExportError(
                "review_task_synthetic_invalid",
                f"{role} 任务 synthetic 必须是布尔值",
                where,
            )
        if synthetic:
            raise ExportError(
                "review_task_synthetic",
                f"{role} 任务是合成回填（synthetic），只能用于 draft，不能正式导出",
                where,
            )
        reviewer = task.get("reviewer")
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ExportError(
                "review_task_reviewer_missing", f"{role} 任务缺少 reviewer", where
            )
        reviewed_at = task.get("reviewed_at")
        if not isinstance(reviewed_at, str) or not reviewed_at.strip():
            raise ExportError(
                "review_task_reviewed_at_missing", f"{role} 任务缺少 reviewed_at", where
            )
        for field, expected in (
            ("document_pdf_sha256", document_sha),
            ("visual_pdf_sha256", visual_sha if check_visual else None),
        ):
            if field == "document_pdf_sha256" and not check_document:
                continue
            if field == "visual_pdf_sha256" and not check_visual:
                continue
            bound = task.get(field)
            if not isinstance(bound, str) or not bound:
                raise ExportError(
                    "review_task_hash_missing",
                    f"{role} 任务缺少 {field}，签审未绑定当前产物",
                    {**where, "field": field},
                )
            if bound != expected:
                raise ExportError(
                    "review_task_hash_mismatch",
                    f"{role} 任务 {field} 与当前产物不一致，签审已失效",
                    {
                        **where,
                        "field": field,
                        "expected": (expected or "")[:12],
                        "actual": bound[:12],
                    },
                )


def _image_unknowns_without_evidence(
    anonymity_report: dict, visual_review: object
) -> list[dict]:
    """严格暗标下，逐文件核对 image_unscanned 是否有同版 PDF 图像审查证据。"""
    lacking: list[dict] = []
    files = anonymity_report.get("files")
    if not isinstance(files, list):
        return [{"kind": "image_unscanned", "message": "暗标报告缺少 files 数组"}]
    for item in files:
        if not isinstance(item, dict):
            lacking.append({"kind": "image_unscanned", "message": "暗标报告文件条目无效"})
            continue
        unknowns = item.get("unknowns")
        if not isinstance(unknowns, list):
            continue
        image_unknowns = [
            u for u in unknowns if isinstance(u, dict) and u.get("kind") == "image_unscanned"
        ]
        if not image_unknowns:
            continue
        pages = sorted(
            {u.get("page") for u in image_unknowns if type(u.get("page")) is int}
        )
        if not pages:
            raw_pages = item.get("image_pages")
            if isinstance(raw_pages, list):
                pages = sorted({p for p in raw_pages if type(p) is int})
        file_text = str(item.get("file") or "")
        mode_hint = None
        if "visual" in file_text.replace("\\", "/"):
            mode_hint = "visual"
        elif "document" in file_text.replace("\\", "/"):
            mode_hint = "document"
        evidence = image_review_evidence(
            visual_review, item.get("sha256"), pages or None, mode_hint
        )
        if evidence is None:
            for unknown in image_unknowns:
                lacking.append(
                    {
                        **unknown,
                        "file": item.get("file"),
                        "sha256": item.get("sha256"),
                        "reason": "缺少绑定同一 PDF SHA-256 的逐页图像审查证据",
                    }
                )
    return lacking


def _validate_scoring(report: object) -> dict:
    if not isinstance(report, dict):
        raise ExportError("scoring_report_invalid", "scoring-report.json 必须是对象")
    if report.get("blockers") is not False:
        raise ExportError(
            "scoring_blockers",
            "评分报告存在阻塞或缺少布尔 blockers，不能正式导出",
            {"blockers": report.get("blockers")},
        )
    unknown_ids = report.get("unknown_ids")
    if not isinstance(unknown_ids, list) or any(
        not isinstance(item, str) for item in unknown_ids
    ):
        raise ExportError(
            "scoring_report_invalid", "评分报告 unknown_ids 必须是字符串数组"
        )
    total_max = report.get("total_max")
    if (
        isinstance(total_max, bool)
        or not isinstance(total_max, (int, float))
        or not math.isfinite(float(total_max))
    ):
        raise ExportError("scoring_report_invalid", "评分报告 total_max 必须是有限数值")
    return report


def _validate_matrix(report: object) -> dict:
    if not isinstance(report, dict):
        raise ExportError("response_matrix_invalid", "response-matrix.json 必须是对象")
    summary = report.get("summary")
    if not isinstance(summary, dict):
        raise ExportError("response_matrix_invalid", "响应矩阵缺少 summary 对象")
    if summary.get("blockers") is not False:
        raise ExportError(
            "response_matrix_blockers",
            "响应矩阵存在未覆盖强制项/否决项等阻塞，不能正式导出",
            {"blockers": summary.get("blockers")},
        )
    return report


def _validate_page_index(data: object, pages: int, visual: bool = False) -> list[dict]:
    if not isinstance(data, list) or not data:
        raise ExportError(
            "visual_page_index_invalid" if visual else "page_index_invalid",
            "页码索引为空或不是数组",
        )
    key = "pdf_page" if visual else "start_page"
    code = "visual_page_index_invalid" if visual else "page_index_invalid"
    numbers = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ExportError(code, f"页码索引第 {index + 1} 项不是对象")
        page = item.get(key)
        if type(page) is not int or not 1 <= page <= pages:
            raise ExportError(
                code,
                f"页码索引第 {index + 1} 项 {key} 无效: {page!r}",
                {"index": index, "page": page, "pages": pages},
            )
        numbers.append(page)
    if visual and numbers != list(range(1, pages + 1)):
        raise ExportError(
            "visual_page_index_invalid",
            "图册页码索引必须按 1..N 顺序且每页一项",
            {"pages": numbers, "pdf_pages": pages},
        )
    return data


def _validate_machine_prescreen_gate(
    prescreen: object, expected_modes: dict[str, dict], review_plan: object
) -> dict:
    """正式导出机器预筛门禁（ADR-0042）。

    报告文件存在性由 _load_json_strict 负责（machine_prescreen_missing）；
    本函数校验 scope/结构/状态/哈希/分类，并与 review-plan 中的
    machine_prescreen 摘要交叉核对。error 与 unavailable/failed 阻断，
    warning/unknown/not_implemented 不阻断（逐页审核仍须独立通过）。
    返回每模式计数摘要写入内部 manifest。
    """
    plan_section = (
        review_plan.get("machine_prescreen") if isinstance(review_plan, dict) else None
    )
    if not isinstance(plan_section, dict):
        raise ExportError(
            "machine_prescreen_invalid",
            "review-plan 缺少 machine_prescreen 摘要，请重新运行 review",
            {"reason": "review_plan_machine_prescreen_missing"},
        )
    expected_sha = {
        mode: str(data.get("sha256") or "") for mode, data in expected_modes.items()
    }
    try:
        return validate_machine_prescreen(prescreen, expected_sha, plan_section)
    except VisualDefectError as exc:
        raise ExportError(exc.code, str(exc), dict(exc.details)) from exc


def _validate_typography_gate(root: Path) -> dict | None:
    """逐块排版门禁（R3-04）：build 报告存在时校验 typography_checks。

    failed → typography_failed；unverified 且 typography_unverified 为
    error 级（strict_format）→ typography_unverified；unverified warning
    与 passed/skipped 放行。报告缺失（未走 build 的历史/合成项目）跳过，
    但 review-plan 已绑定 document_report 哈希时由哈希核对兜底防删改。
    """
    path = root / "build" / "document" / "report.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ExportError(
            "typography_report_invalid", f"build/document/report.json 解析失败: {exc}"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("typography_checks"), dict):
        raise ExportError(
            "typography_checks_invalid", "build 报告缺少 typography_checks 对象"
        )
    checks = data["typography_checks"]
    status = checks.get("status")
    problems = checks.get("problems") if isinstance(checks.get("problems"), list) else []
    if status == "failed":
        raise ExportError(
            "typography_failed",
            "PDF 逐块排版几何与配置不一致（failed），不能正式导出",
            {"problems": problems, "report": "build/document/report.json"},
        )
    if status == "unverified":
        issues = data.get("issues") if isinstance(data.get("issues"), list) else []
        if any(
            isinstance(item, dict)
            and item.get("code") == "typography_unverified"
            and item.get("severity") == "error"
            for item in issues
        ):
            raise ExportError(
                "typography_unverified",
                "PDF 排版几何未验证且 strict_format 要求严格格式（unverified），不能正式导出",
                {"problems": problems, "report": "build/document/report.json"},
            )
    elif status not in ("passed", "skipped"):
        raise ExportError(
            "typography_checks_invalid",
            f"typography_checks.status 无效: {status!r}",
            {"status": status, "report": "build/document/report.json"},
        )
    return {
        "status": status,
        "problems": problems,
        "report": "build/document/report.json",
        "report_sha256": _sha256(path),
    }


def _validate_input_bindings(
    root: Path, report: dict, label: str, names: tuple[str, ...]
) -> None:
    bound = report.get("input_sha256")
    if not isinstance(bound, dict):
        raise ExportError(
            f"{label}_unbound",
            f"{label} 未记录输入文件哈希，请重新生成",
        )
    mismatches = []
    for name in names:
        actual = _sha256(root / "data" / name) if (root / "data" / name).is_file() else None
        if bound.get(name) != actual:
            mismatches.append(
                {
                    "artifact": f"{label}_inputs:{name}",
                    "expected": str(bound.get(name))[:12],
                    "actual": (actual or "")[:12],
                }
            )
    if mismatches:
        raise ExportError(
            "artifact_hash_mismatch",
            f"{label} 生成后输入文件已变更，结论失效",
            {"mismatches": mismatches},
        )


def _bid_mode(config: object, label: str) -> str:
    if not isinstance(config, dict):
        raise ExportError("bid_mode_missing", f"{label} 必须是对象")
    mode = config.get("bid_mode")
    if mode not in ("bright", "anonymous"):
        raise ExportError(
            "bid_mode_missing",
            f"{label} 缺少合法 bid_mode（bright/anonymous）",
            {"config": label, "bid_mode": mode},
        )
    return mode


def _write_rejected_scan(root: Path, report: dict) -> str:
    """保留已交付清单引用的审核报告，另存本次阻断原因。"""
    if (root / "deliverables/public/manifest.json").exists():
        path = root / "review/anonymity-rejected.json"
        atomic_write_json(path, report)
    else:
        path = write_anonymity_report(root, report)
    return path.relative_to(root).as_posix()


def _check_output_pdfs(output_dir: Path, managed: set[str], *, strict: bool) -> None:
    """未登记文件不得覆盖或清理。暗标还需检查人员材料等子目录。"""
    dirs = [output_dir]
    while dirs:
        folder = dirs.pop()
        for path in folder.iterdir():
            if _is_link_component(path):
                raise ExportError("export_output_link", "交付目录含链接，需先核对")
            if path.is_dir():
                if strict:
                    dirs.append(path)
            elif path.suffix.lower() == ".pdf" and (
                folder != output_dir or path.name not in managed
            ):
                raise ExportError(
                    "export_unmanaged_pdf", "交付目录存在未登记 PDF，已保留文件并停止发布"
                )


def _managed_pdfs(output_dir: Path, record_path: Path, *, strict: bool) -> set[str]:
    """只接管公开清单、内部记录和实物哈希均一致的旧版 PDF。"""
    public = output_dir / "manifest.json"
    managed: set[str] = set()
    try:
        if _is_link_component(public) or _is_link_component(record_path):
            raise ValueError("清单或记录为链接")
        if public.exists():
            old = json.loads(public.read_text(encoding="utf-8"))
            if not isinstance(old, dict) or old.get("draft") is not (output_dir.name == "draft"):
                raise ValueError("清单类型错误")
            files = old.get("files")
            if not isinstance(files, list) or not files:
                raise ValueError("缺少受管文件")
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or record.get("public_manifest") != old:
                raise ValueError("公开清单与内部记录不一致")
            for item in files:
                name = item.get("output") if isinstance(item, dict) else None
                if (not isinstance(name, str) or Path(name).name != name
                        or not name.lower().endswith(".pdf") or name in managed):
                    raise ValueError("无效或重复文件名")
                path = output_dir / name
                if (_is_link_component(path) or not path.is_file()
                        or _sha256(path) != item.get("sha256")):
                    raise ValueError("受管文件缺失、被替换或为链接")
                managed.add(name)
        _check_output_pdfs(output_dir, managed, strict=strict)
    except (ValueError, OSError) as exc:
        raise ExportError(
            "export_previous_invalid", "旧交付清单、记录或 PDF 校验失败，已保留原件"
        ) from exc
    return managed


def _publish_staged(
    staging: Path, output_dir: Path, manifest: dict, record_path: Path, state: dict
) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    old_manifest_path = output_dir / "manifest.json"
    strict = manifest["anonymity"] is not None
    old_files = _managed_pdfs(output_dir, record_path, strict=strict)

    # 备份目录与公开目录平级，避免内部记录和旧明标暂时出现在公开目录。
    backup_dir = output_dir.parent / f".backup-{uuid.uuid4().hex}"
    backup_dir.mkdir()
    backups: dict[Path, Path] = {}
    published: list[Path] = []
    root = output_dir.parent.parent

    def backup(target: Path) -> None:
        if target.exists():
            if not target.is_file():
                raise ExportError("export_publish_failed", f"交付目标并非常规文件: {target}")
            saved = backup_dir / target.name
            os.replace(target, saved)
            backups[target] = saved

    def publish(source: Path, target: Path) -> None:
        backup(target)
        os.replace(source, target)
        published.append(target)

    try:
        current = {item["output"] for item in manifest["files"]}
        for name in old_files:
            if name not in current:
                backup(output_dir / name)
        for item in manifest["files"]:
            name = item["output"]
            target = output_dir / name
            publish(staging / name, target)
            if _sha256(target) != item["sha256"]:
                raise ExportError("export_publish_failed", "发布 PDF 与审核快照不一致")
        publish(staging / "internal" / record_path.name, record_path)
        if manifest["anonymity"] is not None:
            publish(staging / "review" / "anonymity-report.json",
                    root / "review" / "anonymity-report.json")
        _check_output_pdfs(output_dir, current, strict=strict)
        publish(staging / "manifest.json", old_manifest_path)
        # save_state 以原子替换结束。此前任一步失败均保留原状态并回滚文件。
        save_state(root, state)
    except Exception as exc:
        restore_errors = []
        for target in reversed(published):
            if target not in backups:
                try:
                    target.unlink(missing_ok=True)
                except OSError as restore_exc:
                    restore_errors.append({"target": str(target), "error": str(restore_exc)})
        for target, saved in reversed(backups.items()):
            try:
                os.replace(saved, target)
            except OSError as restore_exc:
                restore_errors.append({"target": str(target), "error": str(restore_exc)})
        # 恢复失败必须保留备份，供人工恢复。
        if not restore_errors:
            try:
                _cleanup_quiet(backup_dir, output_dir.parent)
            except ExportError as cleanup_exc:
                restore_errors.append({"target": str(backup_dir), "error": str(cleanup_exc)})
        raise ExportError(
            "export_publish_failed",
            f"交付发布失败: {exc}",
            {"restore_errors": restore_errors, "backup_dir": str(backup_dir)},
        ) from exc
    try:
        _cleanup_quiet(backup_dir, output_dir.parent)
    except ExportError as exc:
        return [{"code": exc.code, "message": str(exc)}]
    return []


def _validate_composition(path: Path, modes: dict, bid_modes: dict) -> None:
    from ..contracts import FORMAT_VERSIONS

    data = _load_json_strict(path, "coverage", "组稿覆盖报告")
    if (
        not isinstance(data, dict)
        or data.get("format") != "tenderblueprint-composition-coverage"
        or data.get("format_version") != FORMAT_VERSIONS["composition_coverage"]
        or data.get("needs_migration") is not False
        or not isinstance(data.get("adjudications"), list)
        or not isinstance(data.get("conflicts"), list)
    ):
        raise ExportError("coverage_invalid", "组稿覆盖报告无效或需要迁移")
    draft = data.get("draft")
    if (
        not isinstance(draft, dict)
        or draft.get("draft_only") is not False
        or draft.get("workspace") is not False
        or draft.get("module_ids") != []
        or data.get("synthetic") is not False
        or not isinstance(data.get("source"), dict)
        or data["source"].get("package_kind") == "public_synthetic"
    ):
        raise ExportError("draft_workspace", "草稿、模拟组稿或未确认身份的组稿禁止正式导出")
    layers = data.get("layers")
    summary = data.get("summary")
    if (
        not isinstance(layers, dict)
        or layers.get("structural_coverage") is not True
        or layers.get("content_ready") is not True
        or not isinstance(summary, dict)
        or summary.get("content_ready") is not True
        or summary.get("unresolved_conflicts") != 0
        or summary.get("required_pending_parameters") != 0
        or summary.get("project_blockers") != 0
        or data.get("project_blockers") != []
        or data.get("complete") is not True
        or (summary.get("mandatory_total") != 0 and data.get("mandatory_complete") is not True)
        or data.get("blocked") is not False
        or not isinstance(data.get("modes"), list)
        or any(mode not in data["modes"] or bid_modes[mode] != data.get("bid_mode") for mode in modes)
    ):
        raise ExportError("coverage_not_ready", "组稿尚有缺口、阻断项或交付模式不匹配")
    if "standards" not in data:
        raise ExportError("standards_invalid", "组稿缺少标准核查依据，请重新组稿")


def export_project(
    project_dir: Path,
    include_visual: bool = False,
    draft: bool = False,
    require_visual_review: bool = False,
    require_anonymity: bool = False,
    delivery_mode: str | None = None,
) -> dict:
    """按有效模式导出（S47）：delivery_mode=document/visual/both 时按该模式检查当前产物。

    纯图册（visual）不要求文字 PDF 与文字页码索引；旧模式残留条目由交付清单
    校验阻断。delivery_mode 为 None 时保持旧口径（文字必备，include_visual 增图册）。
    """
    if delivery_mode is not None and delivery_mode not in ("document", "visual", "both"):
        raise ExportError(
            "delivery_mode_invalid",
            f"未知交付模式: {delivery_mode!r}（支持 document/visual/both）",
            {"delivery_mode": delivery_mode},
        )
    want_document = delivery_mode in (None, "document", "both")
    want_visual = (delivery_mode in ("visual", "both")) if delivery_mode else include_visual
    effective_mode = "both" if (want_document and want_visual) else ("visual" if want_visual else "document")
    include_visual = want_visual
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="export"):
        state = load_state(root)
        document_pdf = root / "build" / "document" / "main.pdf"
        if want_document and not document_pdf.is_file():
            raise ExportError("document_pdf_missing", "缺少 build/document/main.pdf")
        visual_pdf = root / "build" / "visual" / "main.pdf"
        if include_visual and not visual_pdf.is_file():
            raise ExportError("visual_pdf_missing", "缺少 build/visual/main.pdf")

        review_path = root / "review" / "review-plan.json"
        visual_path = root / "review" / "visual-review.json"
        scoring_path = root / "review" / "scoring-report.json"
        matrix_path = root / "analysis" / "response-matrix.json"
        page_index_path = root / "build" / "document" / "page-index.json"
        visual_page_index_path = root / "build" / "visual" / "page-index.json"
        document_config_path = root / "data" / "document_config.json"
        visual_config_path = root / "data" / "visual_config.json"
        prescreen_path = root / "review" / "machine-prescreen.json"

        review_plan = None
        visual_review = None
        prescreen_summary: dict | None = None
        typography_summary: dict | None = None
        scoring_report = None
        matrix_report = None
        page_index = None
        document_config = None
        visual_config = None
        current_hashes: dict[str, str] = {}
        expected_modes: dict[str, dict] = {}
        bid_modes: dict[str, str] = {}

        document_info = _pdf_info(document_pdf) if want_document else {"pages": 0}
        if want_document:
            expected_modes["document"] = {
                "sha256": _sha256(document_pdf),
                "pages": document_info["pages"],
            }
            current_hashes["document_pdf"] = expected_modes["document"]["sha256"]
        if include_visual:
            visual_info = _pdf_info(visual_pdf)
            expected_modes["visual"] = {
                "sha256": _sha256(visual_pdf),
                "pages": visual_info["pages"],
            }
            current_hashes["visual_pdf"] = expected_modes["visual"]["sha256"]

        if not draft:
            from ..requirements.effective import PENDING_REL
            from ..standards.integration import formal_check

            pending = root / PENDING_REL
            if pending.exists() or pending.is_symlink():
                raise ExportError("addendum_pending", "补遗待审")
            formal_check(root)
            review_plan = _load_json_strict(
                review_path, "review_plan", "评审计划"
            )
            scoring_report = _load_json_strict(
                scoring_path, "scoring_report", "评分报告"
            )
            matrix_report = _load_json_strict(
                matrix_path, "response_matrix", "响应矩阵"
            )
            page_index = None
            if want_document:
                page_index = _load_json_strict(
                    page_index_path, "page_index", "页码索引"
                )
                document_config = _load_json_strict(
                    document_config_path, "document_config", "文档配置"
                )
                bid_modes["document"] = _bid_mode(document_config, "document_config.json")
            visual_review = _load_json_strict(
                visual_path, "visual_review", "视觉审核记录"
            )
            if include_visual:
                visual_config = _load_json_strict(
                    visual_config_path, "visual_config", "图册配置"
                )
                bid_modes["visual"] = _bid_mode(
                    visual_config, "visual_config.json"
                )
                if want_document and bid_modes["document"] != bid_modes["visual"]:
                    raise ExportError(
                        "bid_mode_conflict",
                        "文字型与图片型暗标策略不一致",
                        {"modes": bid_modes},
                    )
            current_hashes["review_plan"] = _sha256(review_path)
            current_hashes["scoring_report"] = _sha256(scoring_path)
            current_hashes["response_matrix"] = _sha256(matrix_path)
            if want_document:
                current_hashes["page_index"] = _sha256(page_index_path)
                current_hashes["document_config"] = _sha256(document_config_path)
            if include_visual:
                current_hashes["visual_config"] = _sha256(visual_config_path)
            required_artifacts = ["scoring_report", "response_matrix"]
            if want_document:
                required_artifacts += [
                    "document_pdf",
                    "page_index",
                    "document_config",
                ]
            if include_visual:
                required_artifacts.append("visual_pdf")
                required_artifacts.append("visual_config")
                required_artifacts.append("visual_page_index")
                visual_page_index = _load_json_strict(
                    visual_page_index_path, "visual_page_index", "图册页码索引"
                )
                _validate_page_index(
                    visual_page_index, visual_info["pages"], visual=True
                )
                current_hashes["visual_page_index"] = _sha256(
                    visual_page_index_path
                )
            coverage_path = root / "internal" / "coverage.json"
            marker = root / "internal" / "draft_manifest.json"
            if marker.exists() or _is_link_component(marker):
                raise ExportError("draft_workspace", "草稿工作区禁止正式导出")
            # R2.1.5：coverage 为链接时不跟随读取，直接 fail-closed。
            if _is_link_component(coverage_path):
                raise ExportError(
                    "export_output_link",
                    f"导出覆盖报告是符号链接/junction，拒绝跟随读取: {coverage_path}",
                    {"path": str(coverage_path)},
                )
            if coverage_path.exists():
                _validate_composition(coverage_path, expected_modes, bid_modes)
                current_hashes["composition_coverage"] = _sha256(coverage_path)
            for mode in expected_modes:
                report_path = root / "build" / mode / "report.json"
                if report_path.is_file():
                    current_hashes[f"{mode}_report"] = _sha256(report_path)
            _validate_review_plan(review_plan, current_hashes, required_artifacts)
            _validate_scoring(scoring_report)
            _validate_matrix(matrix_report)
            # R2.1.3：评分报告绑定 effective-requirements.json 时纳入校验
            # （补遗生效集变更不得绕过导出哈希门禁）。
            _scoring_names = ["criteria.json", "scoring_rules.json", "evidence.json", "sources.json"]
            _bound = scoring_report.get("input_sha256")
            if isinstance(_bound, dict) and "effective-requirements.json" in _bound:
                _scoring_names.append("effective-requirements.json")
            _validate_input_bindings(
                root,
                scoring_report,
                "scoring_report",
                tuple(_scoring_names),
            )
            _validate_input_bindings(
                root,
                matrix_report,
                "response_matrix",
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
            )
            if want_document:
                _validate_page_index(page_index, document_info["pages"])
            issues = validate_visual_review(
                root, visual_review, expected_modes
            )
            if issues:
                raise ExportError(
                    "visual_review_incomplete",
                    "视觉审核未覆盖当前 PDF 或存在无效页",
                    {"issues": issues},
                )
            # 机器预筛门禁（ADR-0042）：置于视觉审核之后，保证既有错误码次序不变；
            # 报告缺失 → machine_prescreen_missing，scope/结构/过期/不可用/error 各有专码。
            prescreen_report = _load_json_strict(
                prescreen_path, "machine_prescreen", "机器预筛报告"
            )
            prescreen_summary = _validate_machine_prescreen_gate(
                prescreen_report, expected_modes, review_plan
            )
            current_hashes["machine_prescreen"] = _sha256(prescreen_path)
            typography_summary = _validate_typography_gate(root) if want_document else None
            # S47 compose→build 正式验证绑定：项目含组稿 coverage 时，
            # 当前模式必须有 build 报告且页数与 PDF 一致，禁止复制文件冒充有效构建。
            if "composition_coverage" in current_hashes:
                from ..typesetting.delivery import check_build_binding

                for _mode in expected_modes:
                    _report_path = root / "build" / _mode / "report.json"
                    _report = None
                    if _report_path.is_file():
                        try:
                            _report = json.loads(_report_path.read_text(encoding="utf-8"))
                        except json.JSONDecodeError as _exc:
                            raise ExportError(
                                "build_report_invalid",
                                f"build/{_mode}/report.json 解析失败: {_exc}",
                            ) from _exc
                    _check = check_build_binding(
                        report=_report,
                        mode=_mode,
                        pdf_pages=expected_modes[_mode]["pages"],
                        pdf_sha256=expected_modes[_mode]["sha256"],
                    )
                    if not _check["ok"]:
                        _first = _check["errors"][0]
                        raise ExportError(
                            str(_first["code"]),
                            str(_first["message"]),
                            {"mode": _mode, "errors": _check["errors"]},
                        )

        anonymity_report = None
        anonymous = any(mode == "anonymous" for mode in bid_modes.values())
        scan_required = anonymous or require_anonymity
        output_root = (
            root / "deliverables" / "draft"
            if draft
            else root / "deliverables" / "public"
        )
        for directory in (output_root.parent, output_root, output_root.parent / "internal"):
            if _is_link_component(directory):
                raise ExportError("export_output_link", "交付目录为链接，已阻断发布")
        staging = (
            root
            / "deliverables"
            / f".{output_root.name}-staging-{uuid.uuid4().hex[:12]}"
        )
        # uuid 路径同循环内确定生成；若同名残留存在须先通过项目归属守卫清理，
        # 守卫失败直接阻断导出（不得静默删除未验证归属目录）。
        if staging.exists():
            try:
                guarded_rmtree(
                    staging,
                    allowed_roots=[root / "deliverables"],
                    ownership="project_state",
                )
            except ProjectError as exc:
                raise ExportError(exc.code, str(exc), exc.details) from exc
        staging.mkdir(parents=True)
        try:
            name = _slug(str(state.get("name") or "tender"))
            files = []
            internal_files = []
            snapshots = []
            _snapshot_kinds = []
            if want_document:
                _snapshot_kinds.append(("document", document_pdf, "technical-document"))
            if include_visual:
                _snapshot_kinds.append(("visual", visual_pdf, "technical-visual"))
            for kind, source, suffix in _snapshot_kinds:
                if source is None:
                    continue
                digest = expected_modes[kind]["sha256"]
                prefix = "" if scan_required else f"{name}-"
                stem = f"{prefix}{suffix}-{digest[:8]}" + (
                    "-DRAFT" if draft else ""
                )
                target = staging / f"{stem}.pdf"
                shutil.copy2(source, target)
                if _sha256(target) != digest:
                    raise ExportError(
                        "export_publish_failed",
                        f"{kind} PDF 与审核时的 PDF 哈希不一致",
                    )
                snapshots.append((kind, source, target, digest))

            if scan_required and not draft:
                pdfs = [target for _, _, target, _ in snapshots]
                try:
                    anonymity_report = scan_anonymity(root, pdf_paths=pdfs)
                except AnonymityError as exc:
                    raise ExportError(exc.code, str(exc), exc.details) from exc
                summary = anonymity_report["summary"]
                if summary["P0"] or summary["P1"]:
                    failure_report = _write_rejected_scan(root, anonymity_report)
                    raise ExportError(
                        "anonymity_hits",
                        "公开 PDF 命中姓名/证书号等身份信息，不能正式导出",
                        {"summary": summary, "report": failure_report},
                    )
                blocking_unknowns = [
                    unknown
                    for item in anonymity_report["files"]
                    for unknown in item.get("unknowns") or []
                    if not isinstance(unknown, dict)
                    or unknown.get("kind") != "image_unscanned"
                ]
                # 严格暗标（anonymous 或 require_anonymity 时才走到这里）：
                # image_unscanned 必须有绑定同一 PDF SHA 的逐页图像审查证据；
                # 报告先行写盘记录未知项，有证据才放行，无证据阻断。
                image_without_evidence = _image_unknowns_without_evidence(
                    anonymity_report, visual_review
                )
                if blocking_unknowns or image_without_evidence:
                    failure_report = _write_rejected_scan(root, anonymity_report)
                    raise ExportError(
                        "anonymity_unknown",
                        "身份排查存在未完成的检查项，不能正式导出",
                        {
                            "unknowns": blocking_unknowns + image_without_evidence,
                            "image_unknowns_without_evidence": image_without_evidence,
                            "report": failure_report,
                        },
                    )

                for item, pdf in zip(anonymity_report["files"], pdfs):
                    item["file"] = (output_root / pdf.name).as_posix()
                write_anonymity_report(staging, anonymity_report)

            for kind, source, target, digest in snapshots:
                info = _pdf_info(target)
                mode = bid_modes.get(kind, "bright")
                try:
                    # R2.1.2：require_anonymity 时即使 bid_mode 为 bright
                    # 也须按暗标口径检查（此前漏检作者/标题等身份项）。
                    checks = inspect_pdf(
                        target, anonymous=(mode == "anonymous" or require_anonymity)
                    )
                except PdfQualityError as exc:
                    raise ExportError(
                        "pdf_quality_failed",
                        f"{kind} PDF 机器检查失败: {exc}",
                        {"pdf_code": exc.code},
                    ) from exc
                quality_errors = [
                    i for i in checks["issues"] if i["severity"] == "error"
                ]
                if quality_errors and not draft:
                    raise ExportError(
                        "pdf_quality_failed",
                        f"{kind} PDF 未通过机器检查",
                        {"issues": quality_errors},
                    )
                files.append(
                    {
                        "kind": kind,
                        "output": target.name,
                        "sha256": digest,
                        "bytes": target.stat().st_size,
                        "pages": info["pages"],
                    }
                )
                internal_files.append(
                    {
                        "kind": kind,
                        "source": str(source.relative_to(root)).replace("\\", "/"),
                        "output": target.name,
                        "sha256": digest,
                        "bytes": target.stat().st_size,
                        **info,
                        "pdf_checks": checks,
                        "bid_mode": mode,
                    }
                )

            # S47 统一交付清单：源入口/成品/页数/摘要/页码索引/审核记录，按有效模式生成并校验。
            from ..typesetting.delivery import (
                build_delivery_manifest,
                validate_delivery_manifest,
            )

            _page_indexes: dict[str, list[int]] = {}
            if want_document and isinstance(page_index, list):
                _page_indexes["document"] = [
                    int(item["start_page"])
                    for item in page_index
                    if isinstance(item, dict) and type(item.get("start_page")) is int
                ]
            if include_visual and (root / "build" / "visual" / "page-index.json").is_file():
                try:
                    _vindex = json.loads(
                        (root / "build" / "visual" / "page-index.json").read_text(encoding="utf-8")
                    )
                except json.JSONDecodeError:
                    _vindex = None
                if isinstance(_vindex, list):
                    _page_indexes["visual"] = [
                        int(item["pdf_page"])
                        for item in _vindex
                        if isinstance(item, dict) and type(item.get("pdf_page")) is int
                    ]
            _delivery_entries = [
                {
                    "kind": item["kind"],
                    "source_entry": str(
                        next(
                            (src for k, src, _t, _d in snapshots if k == item["kind"]),
                            "",
                        )
                    ).replace("\\", "/"),
                    "output": item["output"],
                    "sha256": item["sha256"],
                    "pages": item["pages"],
                }
                for item in internal_files
            ]
            _delivery_manifest = build_delivery_manifest(
                mode=effective_mode,
                bid_mode=next(iter(bid_modes.values()), "bright") if bid_modes else "bright",
                entries=_delivery_entries,
                page_indexes=_page_indexes,
                review={
                    "review_plan_sha256": current_hashes.get("review_plan"),
                    "machine_prescreen": prescreen_summary,
                    "typography": typography_summary,
                    "visual_review_status": (visual_review or {}).get("status") if isinstance(visual_review, dict) else None,
                },
            )
            _expected_entries = [
                {"kind": e["kind"], "sha256": e["sha256"], "pages": e["pages"]}
                for e in _delivery_entries
            ]
            _manifest_check = validate_delivery_manifest(
                _delivery_manifest,
                expected_mode=effective_mode,
                expected_entries=_expected_entries,
            )
            if not _manifest_check["ok"]:
                _first = _manifest_check["errors"][0]
                raise ExportError(
                    str(_first["code"]),
                    str(_first["message"]),
                    {"errors": _manifest_check["errors"]},
                )

            public_manifest = {
                "generated_at": utc_now(),
                "draft": draft,
                "delivery_mode": effective_mode,
                "delivery_manifest": {
                    "format": _delivery_manifest["format"],
                    "format_version": _delivery_manifest["format_version"],
                    "delivery_mode": effective_mode,
                    "effective_modes": _delivery_manifest["effective_modes"],
                    "bid_mode": _delivery_manifest["bid_mode"],
                    "entries": [
                        {"kind": e["kind"], "output": e["output"], "sha256": e["sha256"], "pages": e["pages"]}
                        for e in _delivery_entries
                    ],
                },
                "files": files,
                "review_plan_sha256": current_hashes.get("review_plan"),
                "scoring_report_sha256": current_hashes.get("scoring_report")
                or (_sha256(scoring_path) if scoring_path.is_file() else None),
                "response_matrix_sha256": current_hashes.get("response_matrix")
                or (_sha256(matrix_path) if matrix_path.is_file() else None),
                "page_index_sha256": current_hashes.get("page_index")
                or (_sha256(page_index_path) if page_index_path.is_file() else None),
                "document_config_sha256": current_hashes.get("document_config")
                or (
                    _sha256(document_config_path)
                    if document_config_path.is_file()
                    else None
                ),
                "visual_config_sha256": current_hashes.get("visual_config")
                or (
                    _sha256(visual_config_path)
                    if visual_config_path.is_file()
                    else None
                ),
                "visual_review": (
                    {
                        "status": (visual_review or {}).get("status"),
                        "modes": {
                            mode: {
                                "sha256": (visual_review.get("documents") or {})
                                .get(mode, {})
                                .get("sha256"),
                                "pages": len(
                                    (visual_review.get("documents") or {})
                                    .get(mode, {})
                                    .get("pages")
                                    or []
                                ),
                            }
                            for mode in expected_modes
                        },
                    }
                    if visual_review is not None
                    else None
                ),
                "anonymity": (
                    {
                        "summary": anonymity_report["summary"],
                        "report": "review/anonymity-report.json",
                        "report_sha256": _sha256(
                            staging / "review" / "anonymity-report.json"
                        ),
                    }
                    if anonymity_report is not None
                    else None
                ),
                "machine_prescreen": (
                    {
                        "scope": "machine_prescreen_only",
                        "manual_review_required": True,
                        "modes": prescreen_summary,
                        "report_sha256": current_hashes.get("machine_prescreen"),
                    }
                    if prescreen_summary is not None
                    else None
                ),
            }
            internal_manifest = {
                "generated_at": utc_now(),
                "project_id": state.get("project_id"),
                "name": state.get("name"),
                "draft": draft,
                "delivery_mode": effective_mode,
                "delivery_manifest": _delivery_manifest,
                "files": internal_files,
                "hashes": current_hashes,
                "bid_modes": bid_modes,
                "machine_prescreen_summary": prescreen_summary,
                "typography_checks": typography_summary,
                "public_manifest": public_manifest,
            }
            atomic_write_json(staging / "manifest.json", public_manifest)
            internal_dir = root / "deliverables" / "internal"
            internal_dir.mkdir(parents=True, exist_ok=True)
            record_name = "draft-export-record.json" if draft else "export-record.json"
            record_path = internal_dir / record_name
            internal_manifest["publish_warnings"] = []
            atomic_write_json(staging / "internal" / record_name, internal_manifest)
            stage = state.setdefault("stages", {}).setdefault(
                "delivery",
                {"status": "not_started", "started_at": None, "finished_at": None,
                 "artifacts": [], "errors": []},
            )
            if not draft or stage.get("status") != "completed":
                stage["status"] = "needs_review" if draft else "completed"
                stage["started_at"] = stage.get("started_at") or utc_now()
                stage["finished_at"] = None if draft else utc_now()
            # 仅更新本模式的条目，保留另一模式的清单及内审记录。
            artifacts = {a["path"]: a for a in stage.get("artifacts", [])}
            for artifact_id, path in (
                ("draft-manifest" if draft else "public-manifest", output_root / "manifest.json"),
                ("draft-export-record" if draft else "export-record", record_path),
            ):
                rel = path.relative_to(root).as_posix()
                artifacts[rel] = {"artifact_id": artifact_id, "path": rel}
            stage["artifacts"] = list(artifacts.values())
            internal_manifest["publish_warnings"] = _publish_staged(
                staging, output_root, public_manifest, record_path, state
            )
        except Exception as exc:
            try:
                _cleanup_quiet(staging, root / "deliverables")
            except ExportError as cleanup_exc:
                exc.add_note(str(cleanup_exc))
            raise
        try:
            _cleanup_quiet(staging, root / "deliverables")
        except ExportError as exc:
            internal_manifest["publish_warnings"].append({"code": exc.code, "message": str(exc)})
        return internal_manifest
