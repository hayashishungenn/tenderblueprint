"""S68 真实分区重识别驱动（B 组独占 OCR）：复用 s51 分区与 s38 识别口径。

边界：
- 只读 s38 ``queue.sqlite`` 与 s28 清册/配置；结果只写独立 s51
  ``regions.sqlite`` 的 ``attempts`` 表，不覆盖 s38，不写已发布批次。
- 留验 16 页零接触：计划外页、留验页一律跳过并计数，不渲染不识别。
- 单写入者 + 进程锁守卫；可断点续跑（已登记区跳过）；每页最多两轮，
  每轮在内存压力（可用 < 3GiB）时保存进度并暂停，不抢锁不自动重启。
- 识别复用 ``book_batch.recognize`` 的模型/参数/渲染口径（本机回环
  Ollama 校验由该模块负责）；本脚本不直调外部服务，不打印页正文，
  报告只含 page_id、区域、问题码、耗时与结论计数。
- 处理范围由 s51 ``plan.json`` 的全量隔离页顺序决定（``pages`` 含
  2,257 页），跳过留验页、已修复页与已达两轮上限的页；``--limit``
  只限制本轮实际处理页数。40 页试验集已跑两轮，续跑自动跳过。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tenderblueprint.distill.batch_screen import flags as screen_flags  # noqa: E402
from scripts import book_regions as regions_mod  # noqa: E402
import scripts.book_batch as book_batch  # noqa: E402

_MEMORY_FLOOR_BYTES = 3 * 1024**3
_MIN_FREE_BYTES = 5 * 1024**3


def _default_base() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home()) / "TenderBlueprint"


def _inside_base(path: Path, base: Path) -> bool:
    try:
        resolved = path.resolve()
        root = base.resolve()
        return resolved == root or root in resolved.parents
    except Exception:  # noqa: BLE001
        return False


def load_plan_pages(plan_path: Path) -> dict:
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    trial_ids = list(data.get("trial_page_ids") or [])
    pages = {str(p["page_id"]): p for p in data.get("pages") or []}
    return {"trial_ids": trial_ids, "pages": pages}


def load_held_set(base: Path) -> set[str]:
    held_path = base / "distill-six" / "ocr" / "held.json"
    return regions_mod.load_held(held_path)


def load_inventory_jobs(base: Path) -> tuple[dict, dict]:
    """只读 s28 清册 + 配置，返回 page_id -> (pdf_path, page_record)。"""
    data = json.loads((base / "book-workspace" / "s28" / "inventory.json").read_text(encoding="utf-8"))
    config = json.loads((base / "reference-library-books.json").read_text(encoding="utf-8"))
    roots = {r["id"]: Path(r["path"]).resolve() for r in config.get("roots") or []}
    books = {b["source_id"]: b for b in data.get("books") or []}
    by_page: dict[str, tuple[Path, dict]] = {}
    for page in data.get("pages") or []:
        book = books.get(page["source_id"])
        if book is None:
            continue
        root_path = roots.get(page["root_id"])
        if root_path is None:
            continue
        pdf_path = (root_path / book["rel_path"]).resolve()
        if not pdf_path.is_relative_to(root_path):
            raise ValueError("原件路径越界，拒绝运行")
        by_page[str(page["page_id"])] = (pdf_path, page)
    return by_page, books


def memory_available() -> int | None:
    try:
        import psutil  # type: ignore

        return int(psutil.virtual_memory().available)
    except Exception:  # noqa: BLE001
        return None


def attempt_page(
    *,
    conn: sqlite3.Connection,
    pdf_path: Path,
    page_record: dict,
    page_plan: dict,
    round_no: int,
    recognize_fn,
) -> dict:
    """渲染整页 -> 按计划分区逐区识别 -> 逐区登记 attempt。返回本页小结。"""
    page_no = int(page_record["page_no"])
    image = regions_mod.render_page_image(pdf_path, page_no)
    page_id = str(page_record["page_id"])
    plan_regions = page_plan.get("regions") or []
    # 尺寸以实际渲染为准（计划尺寸来自 s38 记录，渲染口径与之同源）；分区
    # 框若与实际尺寸不一致，跳过该页并记为 invalid_size，不猜测缩放。
    if image.size != tuple(page_plan.get("size") or ()):
        return {"page_id": page_id, "status": "invalid_size", "regions": 0, "round": round_no}
    done_regs = 0
    pending_skipped = 0
    for region in plan_regions:
        if region.get("pending"):
            pending_skipped += 1
            continue
        box = region.get("box")
        if not box:
            pending_skipped += 1
            continue
        # 断点续跑：该区该轮已登记则跳过（record_attempt 会拒绝重复）。
        exists = conn.execute(
            "SELECT 1 FROM attempts WHERE page_id=? AND round_no=? AND region_id=?",
            (page_id, round_no, str(region["id"])),
        ).fetchone()
        if exists is not None:
            done_regs += 1
            continue
        crop = image.crop(tuple(box))
        buf = io.BytesIO()
        crop.save(buf, format="PNG")
        started = time.monotonic()
        response, _size, _attempts = recognize_fn(buf.getvalue(), page_record)
        elapsed = time.monotonic() - started
        text = response.get("response", "") if isinstance(response, dict) else ""
        reason = response.get("done_reason", "") if isinstance(response, dict) else ""
        issues = screen_flags(text if isinstance(text, str) else "", reason if isinstance(reason, str) else "")
        if reason == "token_repeat_limit" and "token_repeat_limit" not in issues:
            issues.append("token_repeat_limit")
        regions_mod.record_attempt(
            conn, page_id, round_no, str(region["id"]), text, issues=list(issues), elapsed=elapsed
        )
        done_regs += 1
    return {
        "page_id": page_id,
        "status": "attempted",
        "regions": len(plan_regions),
        "done": done_regs,
        "pending_skipped": pending_skipped,
        "round": round_no,
    }


def recognize_png(png_bytes: bytes, _page_record: dict):
    """复用 book_batch 的 base64 识别口径（模型缺失由既有校验报错）。"""
    import base64

    req = dict(book_batch.CONFIG, images=[base64.b64encode(png_bytes).decode()])
    for attempt in range(3):
        try:
            result = book_batch.api("generate", req)
            if result.get("error") or not result.get("done"):
                raise RuntimeError("模型返回异常")
            return result, None, attempt + 1
        except book_batch.HTTPError as exc:  # noqa: BLE001 - 与 recognize 同口径保留
            if exc.code != 500 or b"token repeat limit reached" not in exc.read(4096):
                raise
            return {"response": "", "done_reason": "token_repeat_limit"}, None, attempt + 1
        except TimeoutError:
            if attempt == 2:
                raise
    raise RuntimeError("unreachable")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=40, help="本轮最多处理页数（不扩大试验集）")
    parser.add_argument("--base", type=Path, default=None, help="私有基址（默认 LOCALAPPDATA/TenderBlueprint）")
    parser.add_argument("--dry-run", action="store_true", help="只清点不识别不写库")
    args = parser.parse_args(argv)

    base = (args.base or _default_base()).resolve()
    s38dir = base / "book-workspace" / "s38"
    s51dir = base / "book-workspace" / "s51"
    plan_path = s51dir / "plan.json"
    regions_db = s51dir / "regions.sqlite"
    queue_path = s38dir / "queue.sqlite"

    plan = load_plan_pages(plan_path)
    held = load_held_set(base)
    # 全量计划顺序（trial 40 页在前，其余隔离页随后按 plan 顺序）；留验一律剔除。
    ordered_ids = list(plan["trial_ids"]) + [
        pid for pid in plan["pages"] if pid not in set(plan["trial_ids"])
    ]
    work_ids = [pid for pid in ordered_ids if pid not in held]
    held_skipped = len(ordered_ids) - len(work_ids)
    limit = max(0, int(args.limit))

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "plan_total": len(ordered_ids),
            "work_after_held_filter": len(work_ids),
            "held_skipped": held_skipped,
            "limit": limit,
            "first_page_ids": work_ids[:5],
        }, ensure_ascii=False))
        return 0

    by_page, _books = load_inventory_jobs(base)
    missing = [pid for pid in work_ids if pid not in by_page]
    if missing:
        print(json.dumps({"error": "inventory_missing", "count": len(missing)}, ensure_ascii=False))
        return 2

    conn = regions_mod.open_regions_db(regions_db, source_queue=queue_path)
    lock_path = base / "book-workspace" / "s68" / "retry.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_fh = open(lock_path, "a+b")  # noqa: SIM115 - 进程退出自动释放
    try:
        import msvcrt

        try:
            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            try:
                conn.close()
            finally:
                lock_fh.close()
            print(json.dumps({"error": "lock_busy", "message": "已有写入者，拒绝并发"}, ensure_ascii=False))
            return 3
    except ImportError:  # 非 Windows 兜底：无锁继续（本机为 Windows，正常走上面分支）
        pass

    # 排序快照：先第一轮（未尝试页），再第二轮（已尝试且未修复页）；
    # 已修复页与已达两轮上限页跳过（不计入本轮 limit）。
    rounds_map = {
        str(pid): int(max_round or 0)
        for pid, max_round in conn.execute(
            "SELECT page_id, MAX(round_no) FROM attempts GROUP BY page_id"
        )
    }
    outcome_map = {
        str(pid): outcome
        for pid, outcome in conn.execute("SELECT page_id, outcome FROM pages")
    }
    pass_round1 = [pid for pid in work_ids if rounds_map.get(pid, 0) == 0]
    pass_round2 = [
        pid for pid in work_ids
        if rounds_map.get(pid, 0) == 1 and outcome_map.get(pid) != "repaired"
    ]
    ordered_work = pass_round1 + pass_round2
    skipped_done = len(work_ids) - len(ordered_work)

    summaries: list[dict] = []
    paused_reason = ""
    try:
        for pid in ordered_work:
            if len(summaries) >= limit:
                break
            next_round = int(rounds_map.get(pid, 0)) + 1
            avail = memory_available()
            if avail is not None and avail < _MEMORY_FLOOR_BYTES:
                paused_reason = "memory_pressure"
                break
            try:
                import shutil

                if shutil.disk_usage(s51dir).free < _MIN_FREE_BYTES:
                    paused_reason = "disk_low"
                    break
            except OSError:
                pass
            pdf_path, page_record = by_page[pid]
            page_plan = plan["pages"].get(pid) or {}
            try:
                summary = attempt_page(
                    conn=conn,
                    pdf_path=pdf_path,
                    page_record=page_record,
                    page_plan=page_plan,
                    round_no=next_round,
                    recognize_fn=recognize_png,
                )
            except Exception as exc:  # noqa: BLE001 - 单页隔离整批不中断
                summary = {
                    "page_id": pid, "status": "failed",
                    "error": type(exc).__name__, "round": next_round,
                }
            summaries.append(summary)
            outcome_row = conn.execute("SELECT outcome FROM pages WHERE page_id=?", (pid,)).fetchone()
            summary["outcome"] = outcome_row[0] if outcome_row else None
            rounds_map[pid] = next_round
        stats = regions_mod.comparison_stats(conn)
    finally:
        try:
            conn.close()
        finally:
            lock_fh.close()

    print(json.dumps({
        "processed": len(summaries),
        "skipped_done": skipped_done,
        "limit": limit,
        "paused": paused_reason or None,
        "held_skipped": held_skipped,
        "summaries": summaries,
        "comparison": stats,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
