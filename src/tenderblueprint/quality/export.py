"""正式交付导出：评审闸门、PDF 校验、哈希归档与事务发布。

正式导出（draft=False）默认 fail-closed：
- review-plan / 视觉审核 / 评分报告 / 响应矩阵 / 页码索引 / 配置必须可解析且字段合法
- 逐页视觉审核必须覆盖当前 PDF 哈希的全部页面，合成回填不作为正式审核
- 审核结论必须绑定当前 PDF、评分报告、响应矩阵、页码索引与配置哈希
- 暗标策略从配置读取；缺失/冲突/损坏直接阻断，不默认明标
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
from .pdf import PdfQualityError, inspect_pdf
from .visual_review import validate_visual_review
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)


class ExportError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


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
    if mismatches:
        raise ExportError(
            "artifact_hash_mismatch",
            "评审后产物已变更，旧评审结论失效",
            {"mismatches": mismatches},
        )
    return plan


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


def _publish_staged(
    staging: Path, output_dir: Path, manifest: dict
) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    old_manifest_path = output_dir / "manifest.json"
    old_files: list[str] = []
    try:
        old_data = json.loads(old_manifest_path.read_text(encoding="utf-8"))
        if isinstance(old_data, dict):
            old_files = [
                str(item.get("output"))
                for item in old_data.get("files") or []
                if isinstance(item, dict)
                and item.get("output")
                and Path(str(item["output"])).name == str(item["output"])
                and str(item["output"]).lower().endswith(".pdf")
            ]
    except Exception:
        old_files = []

    backup_dir = output_dir / f".backup-{uuid.uuid4().hex[:12]}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backups: dict[Path, Path] = {}
    staged_files = {
        item.name: item for item in staging.iterdir() if item.is_file()
    }
    published: list[Path] = []

    def backup(target: Path) -> None:
        if target.exists():
            saved = backup_dir / target.name
            shutil.move(str(target), str(saved))
            backups[target] = saved

    try:
        for name, source in staged_files.items():
            if name == "manifest.json":
                continue
            target = output_dir / name
            backup(target)
            os.replace(source, target)
            published.append(target)
        manifest_source = staged_files.get("manifest.json")
        if manifest_source is not None:
            backup(old_manifest_path)
            os.replace(manifest_source, old_manifest_path)
    except Exception as exc:
        for target in published:
            try:
                target.unlink()
            except OSError:
                pass
        restore_errors = []
        for target, saved in backups.items():
            try:
                if target.exists():
                    target.unlink()
                shutil.move(str(saved), str(target))
            except OSError as restore_exc:
                restore_errors.append(
                    {"target": str(target), "error": str(restore_exc)}
                )
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise ExportError(
            "export_publish_failed",
            f"公开交付发布失败: {exc}",
            {"restore_errors": restore_errors},
        ) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(backup_dir, ignore_errors=True)

    warnings: list[dict] = []
    current = {Path(item["output"]).name for item in manifest.get("files") or []}
    for name in old_files:
        if Path(name).name in current:
            continue
        stale = output_dir / Path(name).name
        if stale.is_file():
            try:
                stale.unlink()
            except OSError as exc:
                warnings.append(
                    {
                        "code": "export_stale_cleanup_failed",
                        "file": str(stale),
                        "message": str(exc),
                    }
                )
    return warnings


def export_project(
    project_dir: Path,
    include_visual: bool = False,
    draft: bool = False,
    require_visual_review: bool = False,
    require_anonymity: bool = False,
) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="export"):
        state = load_state(root)
        document_pdf = root / "build" / "document" / "main.pdf"
        if not document_pdf.is_file():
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

        review_plan = None
        visual_review = None
        scoring_report = None
        matrix_report = None
        document_config = None
        visual_config = None
        current_hashes: dict[str, str] = {}
        expected_modes: dict[str, dict] = {}
        bid_modes: dict[str, str] = {}

        document_info = _pdf_info(document_pdf)
        expected_modes["document"] = {
            "sha256": _sha256(document_pdf),
            "pages": document_info["pages"],
        }
        current_hashes["document_pdf"] = _sha256(document_pdf)
        if include_visual:
            visual_info = _pdf_info(visual_pdf)
            expected_modes["visual"] = {
                "sha256": _sha256(visual_pdf),
                "pages": visual_info["pages"],
            }
            current_hashes["visual_pdf"] = _sha256(visual_pdf)

        if not draft:
            review_plan = _load_json_strict(
                review_path, "review_plan", "评审计划"
            )
            scoring_report = _load_json_strict(
                scoring_path, "scoring_report", "评分报告"
            )
            matrix_report = _load_json_strict(
                matrix_path, "response_matrix", "响应矩阵"
            )
            page_index = _load_json_strict(
                page_index_path, "page_index", "页码索引"
            )
            visual_review = _load_json_strict(
                visual_path, "visual_review", "视觉审核记录"
            )
            document_config = _load_json_strict(
                document_config_path, "document_config", "文档配置"
            )
            bid_modes["document"] = _bid_mode(document_config, "document_config.json")
            if include_visual:
                visual_config = _load_json_strict(
                    visual_config_path, "visual_config", "图册配置"
                )
                bid_modes["visual"] = _bid_mode(
                    visual_config, "visual_config.json"
                )
                if bid_modes["document"] != bid_modes["visual"]:
                    raise ExportError(
                        "bid_mode_conflict",
                        "文字型与图片型暗标策略不一致",
                        {"modes": bid_modes},
                    )
            current_hashes["review_plan"] = _sha256(review_path)
            current_hashes["scoring_report"] = _sha256(scoring_path)
            current_hashes["response_matrix"] = _sha256(matrix_path)
            current_hashes["page_index"] = _sha256(page_index_path)
            current_hashes["document_config"] = _sha256(document_config_path)
            if include_visual:
                current_hashes["visual_config"] = _sha256(visual_config_path)
            required_artifacts = [
                "document_pdf",
                "scoring_report",
                "response_matrix",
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
            _validate_review_plan(review_plan, current_hashes, required_artifacts)
            _validate_scoring(scoring_report)
            _validate_matrix(matrix_report)
            _validate_input_bindings(
                root,
                scoring_report,
                "scoring_report",
                ("criteria.json", "scoring_rules.json", "evidence.json", "sources.json"),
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

        anonymity_report = None
        anonymous = any(mode == "anonymous" for mode in bid_modes.values())
        scan_required = anonymous or require_anonymity
        if scan_required and not draft:
            pdfs = [document_pdf] + ([visual_pdf] if include_visual else [])
            try:
                anonymity_report = scan_anonymity(root, pdf_paths=pdfs)
            except AnonymityError as exc:
                raise ExportError(exc.code, str(exc), exc.details) from exc
            write_anonymity_report(root, anonymity_report)
            summary = anonymity_report["summary"]
            if summary["P0"] or summary["P1"]:
                raise ExportError(
                    "anonymity_hits",
                    "公开 PDF 命中姓名/证书号等身份信息，不能正式导出",
                    {"summary": summary, "report": "review/anonymity-report.json"},
                )
            blocking_unknowns = [
                unknown
                for item in anonymity_report["files"]
                for unknown in item.get("unknowns") or []
                if unknown.get("kind") != "image_unscanned"
            ]
            if blocking_unknowns:
                raise ExportError(
                    "anonymity_unknown",
                    "身份排查存在未完成的检查项，不能正式导出",
                    {
                        "unknowns": blocking_unknowns,
                        "report": "review/anonymity-report.json",
                    },
                )

        output_root = (
            root / "deliverables" / "draft"
            if draft
            else root / "deliverables" / "public"
        )
        staging = (
            root
            / "deliverables"
            / f".{output_root.name}-staging-{uuid.uuid4().hex[:12]}"
        )
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        try:
            name = _slug(str(state.get("name") or "tender"))
            files = []
            internal_files = []
            for kind, source, suffix in (
                ("document", document_pdf, "technical-document"),
                ("visual", visual_pdf if include_visual else None, "technical-visual"),
            ):
                if source is None:
                    continue
                digest = _sha256(source)
                info = _pdf_info(source)
                mode = bid_modes.get(kind, "bright")
                try:
                    checks = inspect_pdf(source, anonymous=mode == "anonymous")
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
                prefix = "" if anonymous else f"{name}-"
                stem = f"{prefix}{suffix}-{digest[:8]}" + (
                    "-DRAFT" if draft else ""
                )
                target = staging / f"{stem}.pdf"
                shutil.copy2(source, target)
                if _sha256(target) != digest:
                    raise ExportError(
                        "export_publish_failed",
                        f"{kind} PDF 复制后哈希不一致",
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

            public_manifest = {
                "generated_at": utc_now(),
                "draft": draft,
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
                            root / "review" / "anonymity-report.json"
                        ),
                    }
                    if anonymity_report is not None
                    else None
                ),
            }
            internal_manifest = {
                "generated_at": utc_now(),
                "project_id": state.get("project_id"),
                "name": state.get("name"),
                "draft": draft,
                "files": internal_files,
                "hashes": current_hashes,
                "bid_modes": bid_modes,
                "public_manifest": public_manifest,
            }
            atomic_write_json(staging / "manifest.json", public_manifest)
            internal_dir = root / "deliverables" / "internal"
            internal_dir.mkdir(parents=True, exist_ok=True)
            publish_warnings = _publish_staged(
                staging, output_root, public_manifest
            )
            internal_manifest["publish_warnings"] = publish_warnings
            atomic_write_json(
                internal_dir / "export-record.json", internal_manifest
            )
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

        stage = state.setdefault("stages", {}).setdefault(
            "delivery",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if draft else "completed"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["finished_at"] = None if draft else utc_now()
        existing = [
            a
            for a in stage.get("artifacts", [])
            if a.get("path") not in (
                "deliverables/public/manifest.json",
                "deliverables/draft/manifest.json",
            )
        ]
        stage["artifacts"] = existing + [
            {
                "artifact_id": "public-manifest" if not draft else "draft-manifest",
                "path": (
                    "deliverables/public/manifest.json"
                    if not draft
                    else "deliverables/draft/manifest.json"
                ),
            },
            {"artifact_id": "export-record", "path": "deliverables/internal/export-record.json"},
        ]
        save_state(root, state)
        return internal_manifest
