"""视觉审核逐页状态回填（v2：A4 文字版 + PDF/渲染哈希绑定）。

结构（review/visual-review.json）：
{
  "version": 2,
  "status": "pending" | "reviewed" | "rejected" | "unavailable",
  "documents": {
    "document": {"pdf": "build/document/main.pdf", "sha256": ..., "page_count": N,
                 "pages": [{"page":1,"png":...,"sha256":...,"status":"pending",...}]},
  },
  "pages": [...]   # document 页的兼容别名（旧读取方用）
}

规则：
- review 重新渲染时，若 PDF 哈希未变，保留已有 reviewing 结论（status/note/reviewer）。
- 合成回填必须标记 synthetic=true，正式导出不认作人工审核。
- 本模块只记录结论，不自动判断；校验在 export 的严格门禁里完成。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..workflow.state import atomic_write_json, utc_now

VALID_STATUS = {"pending", "reviewed", "rejected"}
MODES = ("document",)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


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


def _mode_pages(data: dict, mode: str) -> list[dict]:
    documents = data.get("documents") or {}
    doc = documents.get(mode) if isinstance(documents, dict) else None
    if isinstance(doc, dict) and isinstance(doc.get("pages"), list):
        return doc["pages"]
    if mode == "document" and isinstance(data.get("pages"), list):
        return data["pages"]
    return []


def _overall_status(documents: dict) -> str:
    all_pages: list[dict] = []
    any_doc = False
    for doc in documents.values():
        if isinstance(doc, dict):
            any_doc = True
            all_pages.extend(doc.get("pages") or [])
    if not any_doc or not all_pages:
        return "unavailable"
    statuses = [str(p.get("status") or "pending") for p in all_pages]
    if any(s == "rejected" for s in statuses):
        return "rejected"
    if all(s == "reviewed" for s in statuses):
        return "reviewed"
    return "pending"


def build_visual_review(rendered: dict[str, dict]) -> dict:
    """rendered: {mode: {"pdf": rel, "sha256":..., "pages":[...]}} -> v2 数据。"""
    documents: dict[str, dict] = {}
    for mode in MODES:
        doc = rendered.get(mode)
        if not doc:
            continue
        pages = doc.get("pages") or []
        documents[mode] = {
            "pdf": doc.get("pdf"),
            "sha256": doc.get("sha256"),
            "page_count": len(pages),
            "pages": pages,
        }
    data: dict = {
        "version": 2,
        "generated_at": utc_now(),
        "documents": documents,
        "pages": documents.get("document", {}).get("pages", []),
    }
    data["status"] = _overall_status(documents)
    return data


def merge_visual_review(existing: dict | None, rendered: dict[str, dict]) -> dict:
    """把新渲染结果与旧结论合并：PDF 哈希未变时保留逐页结论。"""
    data = build_visual_review(rendered)
    if not existing:
        return data
    old_documents = existing.get("documents") or {}
    for mode, doc in data["documents"].items():
        old_doc = old_documents.get(mode) if isinstance(old_documents, dict) else None
        if mode == "document" and not old_doc and isinstance(existing.get("pages"), list):
            old_doc = {"sha256": None, "pages": existing["pages"]}
        if not isinstance(old_doc, dict):
            continue
        if old_doc.get("sha256") != doc.get("sha256"):
            continue
        old_by_page = {
            p.get("page"): p for p in (old_doc.get("pages") or []) if isinstance(p, dict)
        }
        for page in doc["pages"]:
            old_page = old_by_page.get(page.get("page"))
            if old_page and old_page.get("sha256") == page.get("sha256"):
                for field in ("status", "note", "reviewer", "reviewed_at", "synthetic"):
                    if field in old_page:
                        page[field] = old_page[field]
    data["status"] = _overall_status(data["documents"])
    data["pages"] = data["documents"].get("document", {}).get("pages", [])
    return data


def attach_findings(root, review, previous, prescreen):
    from .anonymity import inspect_pdf_anonymity, load_terms

    pages = review.get("pages", [])
    if not pages:
        return {}
    findings = {p["page"]: ["正文及图表：缺字、遮挡、裁切、二维码与身份标识"] for p in pages}
    for issue in prescreen.get("documents", {}).get("document", {}).get("issues", []):
        if issue.get("page") in findings:
            findings[issue["page"]].append(f"页面预筛：{issue['code']}")
    scan = inspect_pdf_anonymity(root / "build/document/main.pdf", load_terms(root, None))
    for n in scan["image_pages"]:
        findings[n].append("图像：标识、水印、照片、二维码")
    for hit in scan["hits"]:
        findings[hit.get("page") or 1].append("身份疑点：" + hit["location"])
    old = {p["page"]: p for p in (previous or {}).get("pages", []) if isinstance(p, dict) and "page" in p}
    for page in pages:
        n = page["page"]
        prior = old.get(n, {})
        page["checks"] = sorted(set(findings[n]))
        page["history"] = prior.get("history", []) if isinstance(prior.get("history"), list) else []
        if prior.get("checks") != page["checks"]:
            page.update(status="pending", reviewer=None, reviewed_at=None, note="")
    _sync_legacy_alias(review)
    return {str(p["page"]): p["checks"] for p in pages}


def _sync_legacy_alias(data: dict) -> None:
    documents = data.get("documents")
    if isinstance(documents, dict) and isinstance(documents.get("document"), dict):
        data["pages"] = documents["document"].get("pages", [])
    data["status"] = _overall_status(documents if isinstance(documents, dict) else {})


def update_page_status(
    project_dir: Path,
    page: int,
    status: str,
    note: str = "",
    mode: str = "document",
    reviewer: str = "",
    synthetic: bool = False,
) -> dict:
    if status not in VALID_STATUS:
        raise VisualReviewError("invalid_status", f"状态无效: {status}")
    if mode not in MODES:
        raise VisualReviewError("invalid_mode", f"审核模式无效: {mode}")
    data = load_visual_review(project_dir)
    documents = data.get("documents")
    if not isinstance(documents, dict) or mode not in documents:
        if mode == "document" and isinstance(data.get("pages"), list):
            documents = {
                "document": {
                    "pdf": data.get("pdf"),
                    "sha256": data.get("sha256"),
                    "page_count": len(data["pages"]),
                    "pages": data["pages"],
                }
            }
            data["documents"] = documents
            data["version"] = 2
        else:
            raise VisualReviewError(
                "mode_not_found", f"视觉审核记录中没有 {mode} 模式（先运行 review）"
            )
    pages = _mode_pages(data, mode)
    target = next((p for p in pages if p.get("page") == page), None)
    if target is None:
        raise VisualReviewError("page_not_found", f"{mode} 视觉审核记录中没有第 {page} 页")
    target["status"] = status
    target["note"] = note
    target["reviewer"] = reviewer
    target["reviewed_at"] = utc_now()
    target["synthetic"] = bool(synthetic)
    if target.get("checks"):
        target.setdefault("history", []).append({
            key: target.get(key) for key in ("status", "reviewer", "note", "reviewed_at", "synthetic",
                                            "pdf_sha256", "sha256", "checks")
        })
    _sync_legacy_alias(data)
    atomic_write_json(review_path(project_dir), data)
    return data


def _png_ok(root: Path, page: dict) -> bool:
    png = page.get("png")
    sha = page.get("sha256")
    if not png or not isinstance(sha, str) or not _SHA256_RE.match(sha):
        return False
    path = Path(str(png))
    if not path.is_absolute():
        path = root / path
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, RuntimeError):
        return False
    if not path.is_file():
        return False
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest == sha


def validate_visual_review(
    root: Path, data: object, expected: dict[str, dict]
) -> list[dict]:
    """expected: {mode: {"sha256":..., "pages":int}}。返回问题列表，空=通过。"""
    issues: list[dict] = []

    def add(code: str, message: str, **extra) -> None:
        issues.append({"code": code, "message": message, **extra})

    if not isinstance(data, dict):
        return [{"code": "visual_review_invalid", "message": "视觉审核记录必须是对象"}]
    documents = data.get("documents")
    if not isinstance(documents, dict) or not documents:
        return [
            {
                "code": "visual_review_v1_unsupported",
                "message": "视觉审核记录缺少 documents A4 文字版结构（v2），请重新运行 review",
            }
        ]
    for mode, want in expected.items():
        doc = documents.get(mode)
        if not isinstance(doc, dict):
            add("visual_review_mode_missing", f"缺少 {mode} 模式视觉审核记录", mode=mode)
            continue
        if doc.get("sha256") != want.get("sha256"):
            add(
                "visual_review_stale_pdf",
                f"{mode} PDF 已变更，旧视觉审核结论失效",
                mode=mode,
            )
            continue
        pages = doc.get("pages")
        if not isinstance(pages, list):
            add("visual_review_pages_invalid", f"{mode} pages 必须是数组", mode=mode)
            continue
        if len(pages) != want.get("pages"):
            add(
                "visual_review_page_count_mismatch",
                f"{mode} 审核页数 {len(pages)} 与 PDF 页数 {want.get('pages')} 不一致",
                mode=mode,
            )
            continue
        numbers = [p.get("page") for p in pages if isinstance(p, dict)]
        if any(type(value) is not int for value in numbers) or numbers != list(
            range(1, len(pages) + 1)
        ):
            add("visual_review_page_numbers_invalid", f"{mode} 页码不连续或重复", mode=mode)
        for page in pages:
            if not isinstance(page, dict):
                add("visual_review_page_invalid", f"{mode} 页记录必须是对象", mode=mode)
                continue
            number = page.get("page")
            status = page.get("status")
            if status not in VALID_STATUS:
                add(
                    "visual_review_status_unknown",
                    f"{mode} 第 {number} 页状态未知: {status!r}",
                    mode=mode,
                    page=number,
                )
                continue
            synthetic = page.get("synthetic")
            if not isinstance(synthetic, bool):
                add(
                    "visual_review_synthetic_invalid",
                    f"{mode} 第 {number} 页 synthetic 必须是布尔值",
                    mode=mode,
                    page=number,
                )
                continue
            if synthetic:
                add(
                    "visual_review_synthetic",
                    f"{mode} 第 {number} 页是合成回填，不能作为正式视觉审核",
                    mode=mode,
                    page=number,
                )
                continue
            if status != "reviewed":
                add(
                    "visual_review_incomplete",
                    f"{mode} 第 {number} 页未完成审核（{status}）",
                    mode=mode,
                    page=number,
                )
                continue
            if not str(page.get("reviewer") or "").strip():
                add(
                    "visual_review_reviewer_missing",
                    f"{mode} 第 {number} 页缺少审核人",
                    mode=mode,
                    page=number,
                )
            if page.get("pdf_sha256") != want.get("sha256"):
                add(
                    "visual_review_pdf_sha_mismatch",
                    f"{mode} 第 {number} 页未绑定当前 PDF 哈希",
                    mode=mode,
                    page=number,
                )
            if not _png_ok(root, page):
                add(
                    "visual_review_render_stale",
                    f"{mode} 第 {number} 页渲染图缺失或哈希不匹配，结论失效",
                    mode=mode,
                    page=number,
                )
    return issues


def image_review_evidence(
    data: object,
    pdf_sha256: object,
    image_pages: object = None,
    mode_hint: str | None = None,
) -> dict | None:
    """返回同一 PDF SHA 的逐页图像审查证据，无完整证据时返回 None。

    证据要求目标页记录 status=reviewed、synthetic 非 True、reviewer 与
    reviewed_at 非空、页级 pdf_sha256 与文档级 sha256 均等于目标哈希。
    未检查的页不构成证据，不能写成通过。
    """
    if not isinstance(data, dict) or not isinstance(pdf_sha256, str) or not pdf_sha256:
        return None
    documents = data.get("documents")
    if not isinstance(documents, dict) or not documents:
        return None
    candidates: list[str] = []
    if mode_hint in MODES:
        candidates.append(mode_hint)
    candidates.extend(mode for mode in MODES if mode not in candidates)
    for mode in candidates:
        doc = documents.get(mode)
        if not isinstance(doc, dict) or doc.get("sha256") != pdf_sha256:
            continue
        pages = doc.get("pages")
        if not isinstance(pages, list) or not pages:
            continue
        by_page = {
            page.get("page"): page
            for page in pages
            if isinstance(page, dict) and type(page.get("page")) is int
        }
        if isinstance(image_pages, list) and image_pages:
            target = [p for p in image_pages if type(p) is int]
        else:
            target = sorted(by_page)
        if not target:
            continue
        records: list[dict] = []
        complete = True
        for page_number in target:
            record = by_page.get(page_number)
            if not isinstance(record, dict):
                complete = False
                break
            if record.get("status") != "reviewed":
                complete = False
                break
            if record.get("synthetic") is not False:
                complete = False
                break
            reviewer = record.get("reviewer")
            reviewed_at = record.get("reviewed_at")
            if not isinstance(reviewer, str) or not reviewer.strip():
                complete = False
                break
            if not isinstance(reviewed_at, str) or not reviewed_at.strip():
                complete = False
                break
            if record.get("pdf_sha256") != pdf_sha256:
                complete = False
                break
            records.append(
                {
                    "page": page_number,
                    "reviewer": reviewer,
                    "reviewed_at": reviewed_at,
                }
            )
        if complete and records:
            return {
                "source": "review/visual-review.json",
                "mode": mode,
                "pdf_sha256": pdf_sha256,
                "pages": [item["page"] for item in records],
                "reviewers": [item["reviewer"] for item in records],
                "reviewed_at": [item["reviewed_at"] for item in records],
                "synthetic": False,
            }
    return None


def summary(data: dict) -> dict:
    documents = data.get("documents") if isinstance(data.get("documents"), dict) else {}
    all_pages: list[dict] = []
    per_mode: dict[str, dict] = {}
    for mode, doc in documents.items():
        pages = (doc or {}).get("pages") or []
        all_pages.extend(pages)
        counts: dict[str, int] = {}
        for page in pages:
            status = str(page.get("status") or "pending")
            counts[status] = counts.get(status, 0) + 1
        per_mode[mode] = {
            "pages": len(pages),
            "counts": counts,
            "sha256": (doc or {}).get("sha256"),
            "rejected_pages": [
                p.get("page") for p in pages if p.get("status") == "rejected"
            ],
        }
    if not all_pages and isinstance(data.get("pages"), list):
        all_pages = data["pages"]
    counts = {}
    for page in all_pages:
        status = str(page.get("status") or "pending")
        counts[status] = counts.get(status, 0) + 1
    return {
        "status": _overall_status(documents) if documents else data.get("status"),
        "pages": len(all_pages),
        "counts": counts,
        "modes": per_mode,
        "rejected_pages": [p.get("page") for p in all_pages if p.get("status") == "rejected"],
    }
