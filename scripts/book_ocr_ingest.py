"""书籍 OCR 建库脚本（S29，不注册 CLI，仅显式路径/模型/参数调用）。

子命令：
- ``ocr-page``    单页识别（显式 PDF/页图 + 页号），JSON 报告到 stdout；
- ``ocr-sample``  每根 1 页接口试验（调试集，默认每根 1 页）；
- ``status``      读取私有工作区状态计数（不调用模型）；
- ``resume``      按私有 plan.json 续跑（已通过页零模型调用）。

隐私：真实路径、页图与识别文本只写 ``--work-dir`` 私有目录；
stdout 报告只含来源 ID、页号、状态、耗时、字符数与错误码，不含原文。
本脚本不进 ``[project.scripts]``，日常使用不经此入口。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 仓库根脚本直接运行时，源码在 src/ 下（与 pytest pythonpath 一致）。
_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.distill.book_contracts import book_source_id, page_id  # noqa: E402
from tenderblueprint.distill.book_ocr import (  # noqa: E402
    TASK_TYPES,
    BookOcrError,
    OcrQueue,
    OllamaClient,
    OllamaConfig,
    PageJob,
    RenderParams,
)
from tenderblueprint.ingest.indexer import sha256_file  # noqa: E402
from tenderblueprint.reflib.config import load_config  # noqa: E402

_TEXT_PAGE_MIN_ALNUM = 80  # 与任务书盘点口径一致：正文页优先（≥80 字）


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _client(args: argparse.Namespace) -> OllamaClient:
    return OllamaClient(
        OllamaConfig(
            base_url=args.base_url,
            model=args.model,
            connect_timeout=args.connect_timeout,
            read_timeout=args.read_timeout,
            prompt_version=args.prompt_version,
            api_style=args.api_style,
        )
    )


def _queue(args: argparse.Namespace, client: OllamaClient) -> OcrQueue:
    work = Path(args.work_dir).expanduser()
    return OcrQueue(
        client,
        cache_dir=work / "cache",
        state_path=work / "state.json",
    )


def _char_count_for_page(queue: OcrQueue, key: str) -> int | None:
    """从私有缓存统计字符数（只计数，不输出原文）。"""
    cached = queue.cache.get(key)
    if cached is None:
        return None
    total = 0
    for block in cached.get("blocks") or []:
        total += len(str(block.get("text") or ""))
    return total


def _redacted_pages(results: list[dict], queue: OcrQueue) -> list[dict]:
    out: list[dict] = []
    for r in results:
        row = {
            "page_id": r.get("page_id"),
            "status": r.get("status"),
            "attempts": r.get("attempts"),
            "retries": r.get("retries"),
            "elapsed_s": r.get("elapsed_s"),
            "error_code": r.get("error_code"),
            "resumed": r.get("resumed"),
        }
        if r.get("status") in ("ocr_ok", "review_required") and r.get("cache_key"):
            try:
                row["char_count"] = _char_count_for_page(queue, str(r["cache_key"]))
            except BookOcrError:
                row["char_count"] = None
        out.append(row)
    return out


def _job_from_pdf(args, pdf: Path, page_no: int, task: str) -> PageJob:
    digest = sha256_file(pdf)
    source_id = args.source_id or book_source_id(digest)
    return PageJob(
        page_id_value=page_id(source_id, page_no),
        page_no=page_no,
        source_id=source_id,
        file_sha256=digest,
        task_type=task,
        region=args.region,
        pdf_path=pdf,
        render=RenderParams(dpi=args.dpi) if args.dpi else None,
    )


def _cmd_ocr_page(args: argparse.Namespace) -> int:
    client = _client(args)
    info = client.probe_model()  # 缺模型/无 vision 在此显式失败，不发送图片
    queue = _queue(args, client)
    if args.image:
        from tenderblueprint.distill.book_ocr import image_bytes_to_pil

        image = image_bytes_to_pil(Path(args.image).expanduser().read_bytes())
        digest = args.file_sha256 or sha256_file(Path(args.image).expanduser())
        source_id = args.source_id or book_source_id(digest)
        job = PageJob(
            page_id_value=page_id(source_id, args.page),
            page_no=args.page,
            source_id=source_id,
            file_sha256=digest,
            task_type=args.task,
            region=args.region,
            image=image,
            render=RenderParams(dpi=args.dpi) if args.dpi else None,
        )
    else:
        job = _job_from_pdf(args, Path(args.pdf).expanduser().resolve(), args.page, args.task)
    report = queue.run([job])
    _emit(
        {
            "command": "ocr-page",
            "model": info.summary(),
            "status": report["status"],
            "model_call_count": report["model_call_count"],
            "pages": _redacted_pages(report["pages"], queue),
            "quality": report["quality"],
        }
    )
    return _exit_code(report)


def _first_text_page(pdf: Path, max_scan: int) -> int | None:
    """选正文页：第一个字母数字计数 ≥80 的物理页（避开纯空白/纯图）。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    try:
        reader = PdfReader(str(pdf))
        if reader.is_encrypted:
            return None
        total = len(reader.pages)
        for idx in range(min(total, max_scan)):
            try:
                text = reader.pages[idx].extract_text() or ""
            except Exception:  # noqa: BLE001 - 单页读失败跳过选页，不猜测
                continue
            count = sum(1 for ch in text if ch.isalnum())
            if count >= _TEXT_PAGE_MIN_ALNUM:
                return idx + 1
    except Exception:  # noqa: BLE001 - 文件不可读返回 None，报告列失败
        return None
    return None


def _sample_jobs(args: argparse.Namespace) -> tuple[list[PageJob], list[dict], dict]:
    """按配置四根各选 1 页（正文优先），返回 (jobs, skip_records, roots_meta)。"""
    cfg, cfg_path = load_config(args.config)
    jobs: list[PageJob] = []
    skips: list[dict] = []
    roots_meta: dict[str, dict] = {}
    for root in cfg.enabled_roots():
        root_path = Path(root.path).expanduser()
        pdfs = sorted(root_path.glob("*.pdf")) if root_path.is_dir() else []
        roots_meta[root.id] = {"pdf_count": len(pdfs), "label_present": bool(root.label)}
        if not root_path.is_dir():
            skips.append({"root_id": root.id, "status": "failed", "error_code": "book_root_unavailable"})
            continue
        picked: PageJob | None = None
        for pdf in pdfs:
            page_no = _first_text_page(pdf, args.max_scan_pages)
            if page_no is None:
                continue
            digest = sha256_file(pdf)
            source_id = book_source_id(digest)
            picked = PageJob(
                page_id_value=page_id(source_id, page_no),
                page_no=page_no,
                source_id=source_id,
                file_sha256=digest,
                task_type=args.task,
                region="full",
                pdf_path=pdf.resolve(),
                render=RenderParams(dpi=args.dpi) if args.dpi else None,
            )
            break
        if picked is None:
            skips.append(
                {"root_id": root.id, "status": "failed", "error_code": "book_page_unreadable"}
            )
        else:
            picked_page_root = root.id
            jobs.append(picked)
            # 页与根的对应只写私有 plan，stdout 用 root_id 对照（不写真实路径）。
            roots_meta[picked_page_root]["picked_page"] = picked.page_no
            roots_meta[picked_page_root]["picked_source_id"] = picked.source_id
    return jobs, skips, roots_meta


def _save_plan(work_dir: Path, jobs: list[PageJob], args) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    plan = {
        "schema_version": "book-ingest-plan/1",
        "model": args.model,
        "task_type": args.task,
        "jobs": [
            {
                "page_id": j.page_id_value,
                "page_no": j.page_no,
                "source_id": j.source_id,
                "file_sha256": j.file_sha256,
                "pdf_path": str(j.pdf_path) if j.pdf_path else None,
                "task_type": j.task_type,
                "region": j.region,
                "rotation": j.rotation,
                "render": j.resolved_render().to_dict(),
            }
            for j in jobs
        ],
    }
    from tenderblueprint.distill.book_ocr import write_json_atomic

    return write_json_atomic(work_dir / "plan.json", plan)


def _exit_code(report: dict) -> int:
    if report.get("status") == "paused":
        return 2
    if any(p.get("status") == "failed" for p in report.get("pages") or []):
        return 1
    return 0


def _cmd_ocr_sample(args: argparse.Namespace) -> int:
    client = _client(args)
    info = client.probe_model()
    jobs, skips, roots_meta = _sample_jobs(args)
    work_dir = Path(args.work_dir).expanduser()
    _save_plan(work_dir, jobs, args)
    queue = _queue(args, client)
    report = queue.run(jobs) if jobs else {"status": "completed", "pages": [], "model_call_count": 0, "quality": queue.quality_report([], total_retries=0, failures_by_category={})}
    _emit(
        {
            "command": "ocr-sample",
            "model": info.summary(),
            "roots": roots_meta,
            "skips": skips,
            "status": report["status"],
            "model_call_count": report["model_call_count"],
            "pages": _redacted_pages(report["pages"], queue),
            "quality": report["quality"],
        }
    )
    if skips:
        return 1
    return _exit_code(report)


def _cmd_resume(args: argparse.Namespace) -> int:
    client = _client(args)
    info = client.probe_model()
    work_dir = Path(args.work_dir).expanduser()
    plan_path = Path(args.plan).expanduser() if args.plan else work_dir / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    jobs: list[PageJob] = []
    for item in plan.get("jobs") or []:
        # 旧计划没有 render 字段，回退到当前任务默认值；新计划保留裁切参数。
        saved = dict(item.get("render") or {})
        saved.pop("renderer_version", None)  # 只使用当前渲染器版本生成缓存键
        if args.dpi:
            saved["dpi"] = args.dpi
        jobs.append(
            PageJob(
                page_id_value=str(item["page_id"]),
                page_no=int(item["page_no"]),
                source_id=str(item["source_id"]),
                file_sha256=str(item["file_sha256"]),
                task_type=str(item.get("task_type") or args.task),
                region=str(item.get("region") or "full"),
                pdf_path=Path(item["pdf_path"]) if item.get("pdf_path") else None,
                rotation=int(item.get("rotation", 0)),
                render=RenderParams(**saved) if saved else None,
            )
        )
    queue = _queue(args, client)
    report = queue.run(jobs)
    _emit(
        {
            "command": "resume",
            "model": info.summary(),
            "status": report["status"],
            "model_call_count": report["model_call_count"],
            "pages": _redacted_pages(report["pages"], queue),
            "quality": report["quality"],
        }
    )
    return _exit_code(report)


def _cmd_status(args: argparse.Namespace) -> int:
    client = _client(args)
    queue = _queue(args, client)
    snap = queue.status_snapshot()
    _emit(
        {
            "command": "status",
            "work_dir_set": True,
            "pages": snap["pages"],
            "status_counts": snap["status_counts"],
            "cache_bytes": snap["cache_bytes"],
            "peak_memory_bytes": snap["peak_memory_bytes"],
            "model_configured": client.config.model,
        }
    )
    return 0


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--base-url", default="http://127.0.0.1:11434", help="本机回环 Ollama 地址")
    p.add_argument("--model", default="AuditAid/PaddleOCR-VL-1.8-GGUF:latest", help="指定视觉模型（不自动下载/切换）")
    p.add_argument("--connect-timeout", type=float, default=5.0, help="探测连接超时（秒）")
    p.add_argument("--read-timeout", type=float, default=300.0, help="生成读超时（秒）")
    p.add_argument("--prompt-version", default="book-ocr-prompt/1")
    p.add_argument("--api-style", choices=["generate", "chat"], default="generate")
    p.add_argument("--task", choices=list(TASK_TYPES), default="body")
    p.add_argument("--region", default="full")
    p.add_argument("--dpi", type=int, default=0, help="0 表示按任务默认（正文 200，其余 300）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="书籍 OCR 建库脚本（S29 私有建库入口，不注册 CLI）")
    sub = parser.add_subparsers(dest="command", required=True)

    page = sub.add_parser("ocr-page", help="单页识别（显式 PDF 或页图）")
    _add_common(page)
    page.add_argument("--pdf", default="", help="PDF 绝对路径（与 --image 二选一）")
    page.add_argument("--image", default="", help="页图路径（与 --pdf 二选一）")
    page.add_argument("--page", type=int, required=True, help="PDF 物理页（从 1 起）")
    page.add_argument("--file-sha256", default="", help="显式文件哈希（缺省现算）")
    page.add_argument("--source-id", default="", help="显式来源 ID（缺省由哈希派生）")
    page.add_argument("--work-dir", required=True, help="私有工作目录（缓存/状态只写此处）")
    page.set_defaults(func=_cmd_ocr_page)

    sample = sub.add_parser("ocr-sample", help="每根 1 页接口试验（调试集）")
    _add_common(sample)
    sample.add_argument("--config", required=True, help="书籍私有配置 JSON 的显式路径")
    sample.add_argument("--work-dir", required=True, help="私有工作目录")
    sample.add_argument("--max-scan-pages", type=int, default=80, help="每册最多扫描前 N 页选正文页")
    sample.set_defaults(func=_cmd_ocr_sample)

    status = sub.add_parser("status", help="读取私有工作区状态（不调用模型）")
    _add_common(status)
    status.add_argument("--work-dir", required=True, help="私有工作目录")
    status.set_defaults(func=_cmd_status)

    resume = sub.add_parser("resume", help="按 plan.json 续跑（已通过页零调用）")
    _add_common(resume)
    resume.add_argument("--work-dir", required=True, help="私有工作目录")
    resume.add_argument("--plan", default="", help="plan.json 路径（缺省 work-dir/plan.json）")
    resume.set_defaults(func=_cmd_resume)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except BookOcrError as exc:
        _emit(
            {
                "command": args.command,
                "status": "failed",
                "error_code": exc.code,
                "message": str(exc),
                "details": {k: v for k, v in exc.details.items() if k not in ("path", "pdf_path")},
            }
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
