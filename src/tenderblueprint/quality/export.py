"""正式交付导出：评审闸门、PDF 校验、哈希归档与内部记录。

默认只导出正式 PDF；--draft 允许未过闸门时导出并标注 DRAFT。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from .anonymity import AnonymityError, scan_anonymity, write_anonymity_report
from .pdf import inspect_pdf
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
        review_plan = {}
        if review_path.is_file():
            try:
                review_plan = json.loads(review_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                review_plan = {}
        formal_required = [
            root / "review" / "scoring-report.json",
            root / "analysis" / "response-matrix.json",
            root / "build" / "document" / "page-index.json",
        ]
        visual_review_data = {}
        visual_path = root / "review" / "visual-review.json"
        if visual_path.is_file():
            try:
                visual_review_data = json.loads(visual_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                visual_review_data = {}
        if require_visual_review and not draft:
            pages = visual_review_data.get("pages") or []
            pending = [p.get("page") for p in pages if p.get("status") == "pending"]
            rejected = [p.get("page") for p in pages if p.get("status") == "rejected"]
            if not pages or pending or rejected:
                raise ExportError(
                    "visual_review_incomplete",
                    "视觉审核未完成或存在 rejected 页面",
                    {"pending": pending, "rejected": rejected},
                )
        if not draft:
            if not review_path.is_file():
                raise ExportError("review_plan_missing", "正式导出前必须运行 review")
            if review_plan.get("blockers"):
                raise ExportError(
                    "review_blockers",
                    "评审仍有 P0/P1 或缺少正式 PDF，不能正式导出",
                    {"blocking_issues": review_plan.get("blocking_issues", [])},
                )
            missing = [str(p.relative_to(root)) for p in formal_required if not p.is_file()]
            if missing:
                raise ExportError(
                    "formal_artifacts_missing",
                    "正式导出缺少评分/响应矩阵/页码索引",
                    {"missing": missing},
                )

        anonymous = False
        config_path = root / "data" / "document_config.json"
        if config_path.is_file():
            try:
                anonymous = (
                    json.loads(config_path.read_text(encoding="utf-8")).get("bid_mode")
                    == "anonymous"
                )
            except json.JSONDecodeError:
                anonymous = False

        anonymity_report = None
        if require_anonymity:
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

        public_dir = root / "deliverables" / "public"
        internal_dir = root / "deliverables" / "internal"
        public_dir.mkdir(parents=True, exist_ok=True)
        internal_dir.mkdir(parents=True, exist_ok=True)
        name = _slug(str(state.get("name") or "tender"))
        files = []
        for kind, source, suffix in (
            ("document", document_pdf, "technical-document"),
            ("visual", visual_pdf if include_visual else None, "technical-visual"),
        ):
            if source is None:
                continue
            digest = _sha256(source)
            info = _pdf_info(source)
            checks = inspect_pdf(source, anonymous=anonymous and kind == "document")
            quality_errors = [i for i in checks["issues"] if i["severity"] == "error"]
            if quality_errors and not draft:
                raise ExportError(
                    "pdf_quality_failed",
                    f"{kind} PDF 未通过机器检查",
                    {"issues": quality_errors},
                )
            stem = f"{name}-{suffix}-{digest[:8]}" + ("-DRAFT" if draft else "")
            target = public_dir / f"{stem}.pdf"
            shutil.copy2(source, target)
            files.append(
                {
                    "kind": kind,
                    "source": str(source.relative_to(root)).replace("\\", "/"),
                    "output": str(target.relative_to(root)).replace("\\", "/"),
                    "sha256": digest,
                    "bytes": target.stat().st_size,
                    **info,
                    "pdf_checks": checks,
                }
            )

        manifest = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "name": state.get("name"),
            "draft": draft,
            "files": files,
            "review_plan_sha256": _sha256(review_path) if review_path.is_file() else None,
            "scoring_report_sha256": (
                _sha256(root / "review" / "scoring-report.json")
                if (root / "review" / "scoring-report.json").is_file()
                else None
            ),
            "visual_review": {
                "status": visual_review_data.get("status"),
                "pages": len(visual_review_data.get("pages") or []),
            },
            "response_matrix_sha256": (
                _sha256(root / "analysis" / "response-matrix.json")
                if (root / "analysis" / "response-matrix.json").is_file()
                else None
            ),
            "anonymity": (
                {
                    "report": "review/anonymity-report.json",
                    "summary": anonymity_report["summary"],
                    "sha256": _sha256(root / "review" / "anonymity-report.json"),
                }
                if anonymity_report is not None
                else None
            ),
        }
        atomic_write_json(public_dir / "manifest.json", manifest)
        atomic_write_json(internal_dir / "export-record.json", manifest)

        stage = state.setdefault("stages", {}).setdefault(
            "delivery",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if draft else "completed"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["finished_at"] = None if draft else utc_now()
        existing = [
            a for a in stage.get("artifacts", []) if a.get("path") != "deliverables/public/manifest.json"
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "public-manifest", "path": "deliverables/public/manifest.json"},
            {"artifact_id": "export-record", "path": "deliverables/internal/export-record.json"},
        ]
        save_state(root, state)
        return manifest
