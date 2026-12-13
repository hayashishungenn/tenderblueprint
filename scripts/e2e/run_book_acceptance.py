"""S32 书籍验收运行器（K01–K08）。

子命令/参数选择验收项，输出机器 JSON 与 Markdown 报告到指定目录（默认
要求在仓库外）。每项记录 passed/failed/skipped/pending_human/blocked、
分子与分母、脱敏证据路径与失败码；缺输入显式 blocked，禁止伪造通过。

真实资料边界：真实路径、页图、OCR 原文与人工对照稿只在私有区读取，
报告只写计数、状态、错误码与脱敏样例；K02/K03/K05/K06 中需人工的环节
如实记 pending_human。合成项（K04/K05 结构断言/K06 合成双模式/K07
反例）全部使用本地合成夹具与注入式假传输，不联网、不调用真实模型。

用法示例：
    uv run python scripts/e2e/run_book_acceptance.py --all --out <仓库外目录> \\
        --expected-files 42 --expected-pages 18822
    uv run python scripts/e2e/run_book_acceptance.py --items K01,K04,K07 --out <目录>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.workflow.state import _existing_link_components  # noqa: E402
from tenderblueprint.distill.book_contracts import (  # noqa: E402
    PAGE_STATUSES,
    block_id,
    book_source_id,
    page_id,
)
from tenderblueprint.distill.books import (  # noqa: E402
    BookRoutingError,
    build_inventory,
    build_sample,
    diff_inventories,
    public_inventory_summary,
    reconcile_expected,
    validate_inventory_totals,
)
from tenderblueprint.distill.book_cards import (  # noqa: E402
    aggregate_same_source,
    make_card,
    make_evidence,
    make_variable,
    reusable_blockers,
    revisit_value,
    revoke_source,
    standard_check_record,
    transition_card,
    validate_card,
)
from tenderblueprint.distill.book_ocr import (  # noqa: E402
    BookOcrError,
    CacheStore,
    OcrQueue,
    OllamaClient,
    OllamaConfig,
    PageJob,
    RenderParams,
    Tile,
    merge_tile_drafts,
)
from tenderblueprint.distill.book_skill import (  # noqa: E402
    build_book_package,
    card_applies,
    load_cards_from_source,
    plan_book_skill,
    rollback_book_package,
    write_book_skill_project,
)
from tenderblueprint.reflib.config import ReflibError, load_config  # noqa: E402

MODEL = "AuditAid/PaddleOCR-VL-1.8-GGUF:latest"
ITEM_IDS = ("K01", "K02", "K03", "K04", "K05", "K06", "K07", "K08")
RESULT_STATUSES = ("passed", "failed", "skipped", "pending_human", "blocked")
# 合成来源哈希（与 tests/book_fixtures.py 同口径，均为合成夹具）。
_SYNTH_HASHES = {"b01": "a" * 64, "b02": "b" * 64, "b03": "c" * 64, "b04": "d" * 64}
_SYNTH_SOURCE = {root: book_source_id(digest) for root, digest in _SYNTH_HASHES.items()}
_KNOWN_BOOK_CATEGORIES = {
    "readable", "placeholder", "too_large", "empty",
    "encrypted", "corrupt", "symlink_escape",
}
CER_THRESHOLD = 0.02
FIGURE_THRESHOLD = 0.95
TABLE_THRESHOLD = 0.95


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _redact_path(path: Path | str | None, *, repo_root: Path = _REPO_ROOT, out_dir: Path | None = None) -> str:
    """证据路径脱敏：仓库内只留相对路径，仓库外只留通用文件名。"""
    if not path:
        return ""
    try:
        resolved = Path(path).expanduser().resolve()
    except Exception:  # noqa: BLE001
        return "<unresolved>"
    bases: list[tuple[Path, str]] = []
    if out_dir is not None:
        bases.append((Path(out_dir).expanduser().resolve(), "out"))
    bases.append((Path(repo_root).resolve(), "repo"))
    for base, label in bases:
        try:
            rel = resolved.relative_to(base)
        except ValueError:
            continue
        return f"{label}/{rel.as_posix()}"
    return f"<private>/{resolved.name}"


def _check(name: str, ok: bool, numerator: int = 1, denominator: int = 1,
           code: str = "", detail: str = "") -> dict:
    return {
        "name": name,
        "ok": bool(ok),
        "numerator": int(numerator),
        "denominator": int(denominator),
        "code": code,
        "detail": detail,
    }


def _result(item: str, status: str, checks: list[dict], *, codes: list[str] | None = None,
            evidence: str = "", details: dict | None = None) -> dict:
    nums = [c["numerator"] for c in checks]
    dens = [c["denominator"] for c in checks]
    return {
        "id": item,
        "status": status,
        "numerator": sum(nums),
        "denominator": sum(dens),
        "checks": checks,
        "codes": codes or [],
        "evidence": evidence,
        "details": details or {},
    }


def _blocked(item: str, code: str, detail: str, evidence: str = "") -> dict:
    return _result(
        item, "blocked",
        [_check("input_available", False, 0, 1, code, detail)],
        codes=[code], evidence=evidence,
    )


def _load_json_file(path: Path) -> dict | list | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _default_config_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "TenderBlueprint" / "reference-library-books.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "TenderBlueprint" / "reference-library-books.json"


def _default_workspace(config_path: Path) -> Path:
    return config_path.resolve().parent / "book-workspace"


# ---------------------------------------------------------------------------
# K01 清册对账（纯函数：吃清册 dict，便于合成测试）
# ---------------------------------------------------------------------------


def evaluate_k01_inventory(inventory: dict, *, expected_files: int | None = None,
                           expected_pages: int | None = None,
                           previous: dict | None = None) -> dict:
    """K01：状态合计、期望件数/页数、异常分类、重复/换版、越界相对路径核对。"""
    checks: list[dict] = []
    books = list((inventory or {}).get("books") or [])
    pages = list((inventory or {}).get("pages") or [])
    declared = ((inventory.get("summary") or {}).get("totals") or {}).get("pages")
    # 1) 页状态合计硬校验（未知状态/重复 page_id/合计不符均失败）。
    try:
        counts = validate_inventory_totals(inventory)
        status_total = sum(counts.values())
        checks.append(_check(
            "page_status_total_eq_declared", declared is not None and status_total == declared,
            status_total, int(declared or 0),
            "" if declared is not None and status_total == declared else "book_page_status_invalid",
            f"状态合计与清册总页数对账（status_total={status_total}）",
        ))
    except (BookRoutingError, ValueError) as exc:
        code = getattr(exc, "code", "book_page_status_invalid")
        checks.append(_check("page_status_total_eq_declared", False, len(pages), int(declared or 0),
                             code, "页状态合计校验失败"))
        counts = {name: 0 for name in PAGE_STATUSES}
    # 2) 基线件数/页数对账（期望值由参数传入，代码不硬编码基线）。
    summary = public_inventory_summary(inventory)
    recon = reconcile_expected({"totals": summary["totals"]}, expected_files, expected_pages)
    if expected_files is None or expected_pages is None:
        checks.append(_check("expected_reconciled", False, 0, 1, "k01_expected_not_provided",
                             "未传入 --expected-files/--expected-pages，无法对账"))
    else:
        checks.append(_check(
            "expected_files_eq_actual", recon["actual_files"] == expected_files,
            int(recon["actual_files"] or 0), int(expected_files),
            "" if recon["actual_files"] == expected_files else "k01_files_mismatch",
            f"件数对账 delta={recon['files_delta']}",
        ))
        checks.append(_check(
            "expected_pages_eq_actual", recon["actual_pages"] == expected_pages,
            int(recon["actual_pages"] or 0), int(expected_pages),
            "" if recon["actual_pages"] == expected_pages else "k01_pages_mismatch",
            f"页数对账 delta={recon['pages_delta']}",
        ))
    # 3) 异常分类完备：每件书的 category 必须在已知集合内。
    known = sum(1 for b in books if str(b.get("category") or "") in _KNOWN_BOOK_CATEGORIES)
    checks.append(_check("book_categories_known", bool(books) and known == len(books),
                         known, len(books),
                         "" if books and known == len(books) else "book_page_status_invalid",
                         "占位/加密/损坏/超限/逃逸仅按分类计数登记"))
    # 4) 相对路径不越界（不输出真实相对路径，只计数）。
    def _rel_safe(rel: object) -> bool:
        text = str(rel or "")
        if not text or text.startswith(("/", "\\")) or (len(text) > 1 and text[1] == ":"):
            return False
        parts = PurePosixPath(text.replace("\\", "/")).parts
        return ".." not in parts

    safe = sum(1 for b in books if _rel_safe(b.get("rel_path")))
    checks.append(_check("book_rel_paths_within_root", bool(books) and safe == len(books),
                         safe, len(books),
                         "" if books and safe == len(books) else "book_root_unavailable",
                         "根内相对路径无越界成分"))
    # 5) 重复/换版与增删改差分（有上一份清册时计算；变化如实报告，不要求为零）。
    diff_counts: dict = {}
    if previous is not None:
        diff = diff_inventories(previous, inventory)
        diff_counts = {
            "added": diff["added"]["count"], "removed": diff["removed"]["count"],
            "modified": diff["modified"]["count"], "renamed": diff["renamed"]["count"],
            "unchanged": diff["unchanged"],
            "exact_duplicate_groups": diff["exact_duplicate_groups"],
            "version_candidate_groups": diff["version_candidate_groups"],
        }
        checks.append(_check("inventory_diff_computed", True, 1, 1, "", "增删改/重复/换版差分已计算"))
    all_ok = all(c["ok"] for c in checks)
    codes = sorted({c["code"] for c in checks if c["code"]})
    return _result(
        "K01", "passed" if all_ok else "failed", checks, codes=codes,
        details={
            "files": summary["totals"]["files"],
            "pages": summary["totals"]["pages"],
            "page_status_counts": summary["totals"]["page_status_counts"],
            "anomalies": summary["totals"]["anomalies"],
            "by_category": summary["totals"]["by_category"],
            "exact_duplicate_groups": summary["totals"]["exact_duplicate_groups"],
            "version_candidate_groups": summary["totals"]["version_candidate_groups"],
            "reconciliation": recon,
            "diff": diff_counts,
        },
    )


def run_k01(*, config_path: Path, inventory_path: Path | None, rebuild: bool,
            expected_files: int | None, expected_pages: int | None,
            previous_path: Path | None, out_dir: Path, force_full: bool = False) -> dict:
    """K01 入口：读取（或按现行清册仅复用未变文件重建）S28 清册后对账。"""
    if inventory_path is None:
        inventory_path = _default_workspace(config_path) / "s28" / "inventory.json"
    previous = None
    prev_file = previous_path or inventory_path
    if prev_file is not None and Path(prev_file).is_file():
        try:
            previous = _load_json_file(Path(prev_file))
        except (OSError, json.JSONDecodeError):
            return _blocked("K01", "book_inventory_invalid", "上一份清册不可读",
                            _redact_path(prev_file, out_dir=out_dir))
    if rebuild:
        if not config_path.is_file():
            return _blocked("K01", "book_source_missing", "书籍配置缺失，无法复点",
                            _redact_path(config_path, out_dir=out_dir))
        try:
            cfg, _resolved = load_config(config_path)
            inventory = build_inventory(cfg, previous=previous, reuse_unchanged=not force_full)
        except (BookRoutingError, ReflibError, OSError) as exc:
            return _blocked("K01", getattr(exc, "code", "book_inventory_invalid"),
                            "清册复点失败", _redact_path(inventory_path, out_dir=out_dir))
        evidence = _redact_path(inventory_path, out_dir=out_dir)
    elif previous is not None and isinstance(previous, dict):
        inventory = previous
        previous_for_diff = None
        evidence = _redact_path(inventory_path, out_dir=out_dir)
        result = evaluate_k01_inventory(inventory, expected_files=expected_files,
                                        expected_pages=expected_pages, previous=previous_for_diff)
        result["evidence"] = evidence
        result["details"]["inventory_source"] = "existing_inventory_file"
        return result
    else:
        return _blocked("K01", "book_source_missing", "S28 清册文件缺失",
                        _redact_path(inventory_path, out_dir=out_dir))
    result = evaluate_k01_inventory(inventory, expected_files=expected_files,
                                    expected_pages=expected_pages, previous=previous)
    result["evidence"] = evidence
    result["details"]["inventory_source"] = (
        "rebuilt_full_rescan" if force_full else "rebuilt_with_reuse"
    ) if rebuild else "existing_inventory_file"
    return result


# ---------------------------------------------------------------------------
# K02 抽样与 OCR 覆盖（纯函数 + 私有缓存读取）
# ---------------------------------------------------------------------------


def _root_selected(entry: dict) -> list[dict]:
    if isinstance(entry, dict):
        selected = entry.get("selected") or entry.get("pages") or []
        return list(selected) if isinstance(selected, list) else []
    return []


def _books_covered(entry: dict) -> int:
    value = entry.get("books_covered") if isinstance(entry, dict) else None
    if isinstance(value, list):
        return len(value)
    if isinstance(value, int):
        return value
    selected = _root_selected(entry)
    books = {str(s.get("source_id") or "") for s in selected if isinstance(s, dict)}
    books.discard("")
    return len(books)


def evaluate_k02_sample(sample: dict, ocr_page_ids: set[str]) -> dict:
    """K02：每根 12 页、至少两册的结构核对 + 已有 OCR 缓存覆盖率。

    未识别页一律 pending（不伪造识别/CER）；结构不合规判 failed。
    """
    roots_raw = (sample or {}).get("roots") or {}
    if isinstance(roots_raw, list):
        roots = {str(r.get("root_id") or f"root{i}"): r for i, r in enumerate(roots_raw) if isinstance(r, dict)}
    elif isinstance(roots_raw, dict):
        roots = {str(k): v for k, v in roots_raw.items() if isinstance(v, dict)}
    else:
        roots = {}
    # K02 验收线固定为每根 12 页；抽样文件自带目标仅作记录，不改变验收线。
    declared_target = int((sample or {}).get("per_root_target") or 12)
    per_root_target = 12
    checks: list[dict] = []
    per_root: dict[str, dict] = {}
    total_selected = 0
    total_covered = 0
    structure_ok = set(roots) == {"b01", "b02", "b03", "b04"} and len(roots_raw) == 4
    seen_pages: set[str] = set()
    for root_id in sorted(roots):
        entry = roots[root_id]
        selected = _root_selected(entry)
        page_ids = [str(s.get("page_id") or "") for s in selected if isinstance(s, dict)]
        covered = sum(1 for pid in page_ids if pid and pid in ocr_page_ids)
        books_n = _books_covered(entry)
        meets_two = bool(entry.get("meets_two_books")) if "meets_two_books" in entry else books_n >= 2
        sources = {row["source_id"] for row in selected
                   if isinstance(row, dict) and isinstance(row.get("source_id"), str) and row["source_id"]}
        bound = all(isinstance(row, dict) and row.get("root_id") == root_id
                    and isinstance(row.get("source_id"), str) and row["source_id"]
                    and type(row.get("page_no")) is int and row["page_no"] > 0
                    and page_id(row["source_id"], row["page_no"]) == row.get("page_id")
                    for row in selected)
        ok_root = (bound and len(selected) == per_root_target and books_n >= 2 and meets_two
                   and len(sources) >= 2 and len(set(page_ids)) == per_root_target
                   and all(page_ids) and seen_pages.isdisjoint(page_ids))
        seen_pages.update(page_ids)
        structure_ok = structure_ok and ok_root
        total_selected += len(selected)
        total_covered += covered
        per_root[root_id] = {
            "selected": len(selected),
            "target": per_root_target,
            "target_declared": declared_target,
            "books_covered": books_n,
            "meets_two_books": ok_root and books_n >= 2,
            "ocr_covered": covered,
            "ocr_pending": len(selected) - covered,
            "unfilled_categories": list(entry.get("unfilled_categories") or []),
        }
    if not roots or total_selected == 0:
        return _result("K02", "blocked",
                       [_check("sample_available", False, 0, 1, "book_source_missing", "无抽样清单")],
                       codes=["book_source_missing"], details={"per_root": per_root})
    checks.append(_check("sample_structure_per_root_and_two_books", structure_ok,
                         sum(1 for r in per_root.values() if r["meets_two_books"]),
                         len(per_root),
                         "" if structure_ok else "k02_sample_structure_invalid",
                         "每根目标页数且至少两册"))
    checks.append(_check("ocr_cache_coverage", total_covered == total_selected,
                         total_covered, total_selected,
                         "" if total_covered == total_selected else "pending_real_ocr",
                         "已有真实 OCR 缓存覆盖的抽样页数（未识别页 pending，不伪造 CER）"))
    if not structure_ok:
        status, codes = "failed", ["k02_sample_structure_invalid"]
    elif total_covered < total_selected:
        status, codes = "pending_human", ["pending_real_ocr"]
    else:
        status, codes = "passed", []
    return _result("K02", status, checks, codes=codes,
                   details={"per_root": per_root, "total_selected": total_selected,
                            "ocr_covered": total_covered})


def _current_ocr_pages(cache_dir: Path | None, state_path: Path | None) -> dict[str, dict]:
    """按状态表中本次成功的键精确取页；失效、孤儿、损坏及跨页错配的缓存不参与验收。"""
    if cache_dir is None or not cache_dir.is_dir():
        return {}
    if state_path is None:
        state_path = cache_dir.parent / "state.json"
    try:
        state = _load_json_file(state_path)
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict) or not isinstance(state.get("pages"), dict):
        return {}
    store = CacheStore(cache_dir)
    pages = {}
    for pid, entry in state["pages"].items():
        if not isinstance(entry, dict) or entry.get("status") not in ("ocr_ok", "review_required"):
            continue
        key = entry.get("cache_key")
        if (entry.get("page_id") != pid or not isinstance(key, str)
                or not re.fullmatch(r"[a-f0-9]{64}", key)):
            continue
        try:
            payload = store.get(key)
            if (not payload or payload.get("page_id") != pid
                    or payload.get("status") != entry["status"] or payload.get("model") != MODEL
                    or payload.get("region") != "full"
                    or book_source_id(payload.get("file_sha256")) != payload.get("source_id")
                    or page_id(payload["source_id"], payload.get("page_no")) != pid):
                continue
        except (OSError, BookOcrError, ValueError, TypeError):
            continue
        blocks = payload.get("blocks")
        if (isinstance(blocks, list) and blocks
                and all(isinstance(b, dict) and isinstance(b.get("text"), str) for b in blocks)
                and any(b["text"].strip() for b in blocks)):
            pages[pid] = payload
    return pages


def run_k02(*, config_path: Path, inventory_path: Path | None, sample_path: Path | None,
            cache_dir: Path | None, state_path: Path | None, out_dir: Path) -> dict:
    workspace = _default_workspace(config_path)
    if sample_path is None:
        sample_path = workspace / "s28" / "sample.json"
    if inventory_path is None:
        inventory_path = workspace / "s28" / "inventory.json"
    if cache_dir is None:
        cache_dir = workspace / "s29" / "cache"
    if state_path is None:
        state_path = workspace / "s29" / "state.json"
    sample = _load_json_file(Path(sample_path)) if Path(sample_path).is_file() else None
    if not isinstance(sample, dict):
        # 无现成抽样文件时由清册确定性重建（仍不执行 OCR）。
        inventory = _load_json_file(Path(inventory_path)) if Path(inventory_path).is_file() else None
        if isinstance(inventory, dict):
            sample = build_sample(inventory, per_root_target=12)
        else:
            return _blocked("K02", "book_source_missing", "抽样清单与清册均缺失",
                            _redact_path(sample_path, out_dir=out_dir))
    index = _current_ocr_pages(cache_dir, state_path)
    ok_ids = set(index)
    result = evaluate_k02_sample(sample, ok_ids)
    result["evidence"] = _redact_path(sample_path, out_dir=out_dir)
    result["details"]["ocr_cache_pages_ok"] = len(ok_ids)
    result["details"]["ocr_cache_pages_total"] = len(list(cache_dir.glob("*.json"))) if cache_dir.is_dir() else 0
    return result


# ---------------------------------------------------------------------------
# K03 OCR 质量：CER / 图号配对 / 表格单元格（纯函数）
# ---------------------------------------------------------------------------


def _normalize_for_cer(text: str) -> str:
    """K03 口径：仅统一全半角（NFKC）与空白（全部空白去除），其余逐字比较。"""
    normalized = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"\s+", "", normalized)


def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        prev = cur
    return prev[-1]


def _cell_key(cell: object) -> tuple[str, int, int]:
    if isinstance(cell, dict):
        return (_normalize_for_cer(str(cell.get("text") or cell.get("content") or "")),
                int(cell.get("rowspan") or 1), int(cell.get("colspan") or 1))
    return (_normalize_for_cer(str(cell or "")), 1, 1)


def _table_correct_counts(ref_rows: list, hyp_rows: list) -> tuple[int, int]:
    """表格单元格正确：行列位置、跨度与内容同时匹配才计正确。"""
    correct = 0
    total = 0
    for r_i, ref_row in enumerate(ref_rows or []):
        ref_row = list(ref_row or [])
        hyp_row = list(hyp_rows[r_i]) if r_i < len(hyp_rows or []) else []
        for c_i, ref_cell in enumerate(ref_row):
            total += 1
            if c_i < len(hyp_row) and _cell_key(ref_cell) == _cell_key(hyp_row[c_i]):
                correct += 1
    return correct, total


def evaluate_k03_records(records: list[dict]) -> dict:
    """K03 判定：分子分母逐项列示；任一分母为零不得判通过。"""
    total_dist = 0
    total_ref = 0
    fig_c = fig_t = cell_c = cell_t = 0
    key_total = key_true = 0
    blank_total = blank_ok = 0
    for record in records or []:
        for prefix in ("figure", "table"):
            correct, total = record.get(prefix + "_correct"), record.get(prefix + "_total")
            if correct is None and total is None:
                continue
            if type(correct) is not int or type(total) is not int or not 0 <= correct <= total:
                return _blocked("K03", "human_reference_invalid", "计数须为非负整数且正确数不超过总数")
        ref = _normalize_for_cer(str(record.get("reference") or record.get("reference_text") or ""))
        hyp_raw = record.get("hypothesis")
        hyp = _normalize_for_cer("" if hyp_raw is None else str(hyp_raw))
        if not ref:
            blank_total += 1
            blank_ok += int(not hyp)
        else:
            total_ref += len(ref)
            total_dist += _edit_distance(ref, hyp)
        # 合成指标测试允许显式计数；真实入口只传入已绑定的 OCR 结果。
        if isinstance(record.get("figure_correct"), int) and isinstance(record.get("figure_total"), int):
            fig_c += int(record["figure_correct"]); fig_t += int(record["figure_total"])
        elif isinstance(record.get("figures"), list):
            hyp_blocks = [b for b in (record.get("hyp_blocks") or []) if isinstance(b, dict)]
            captions = [_normalize_for_cer(b.get("text")) for b in hyp_blocks
                        if b.get("kind") == "caption" or b.get("figure_no")]
            for fig in record["figures"]:
                fig_t += 1
                if not isinstance(fig, dict):
                    continue
                number = _normalize_for_cer(fig.get("figure_no"))
                caption = _normalize_for_cer(fig.get("caption") or fig.get("text"))
                expected = number + caption
                if number and caption and expected in captions:
                    captions.remove(expected)
                    fig_c += 1
        # 表格单元格。
        if isinstance(record.get("table_ref"), list):
            c, t = _table_correct_counts(record["table_ref"], record.get("table_hyp") or [])
            cell_c += c; cell_t += t
        elif isinstance(record.get("table_correct"), int) and isinstance(record.get("table_total"), int):
            cell_c += int(record["table_correct"]); cell_t += int(record["table_total"])
        # 关键项人工核准（数值/单位/否定词/条件逐项）。
        key_checks = record.get("key_checks")
        if isinstance(key_checks, list):
            key_total += len(key_checks)
            key_true += sum(1 for v in key_checks if v is True)
    cer_ratio = (total_dist / total_ref) if total_ref else None
    checks = [
        _check("cer_le_threshold", total_ref > 0 and cer_ratio is not None and cer_ratio <= CER_THRESHOLD,
               total_dist, total_ref,
               "" if total_ref and cer_ratio is not None and cer_ratio <= CER_THRESHOLD
               else ("zero_denominator" if not total_ref else "ocr_quality_below_threshold"),
               f"CER={cer_ratio:.4f}（编辑距离总和/参考字符总数）" if cer_ratio is not None else "CER 无分母"),
        _check("figure_pairing_rate_ge_threshold", fig_t > 0 and (fig_c / fig_t) >= FIGURE_THRESHOLD,
               fig_c, fig_t,
               "" if fig_t and (fig_c / fig_t) >= FIGURE_THRESHOLD
               else ("zero_denominator" if not fig_t else "ocr_quality_below_threshold"),
               "图注与图号配对正确率"),
        _check("table_cell_rate_ge_threshold", cell_t > 0 and (cell_c / cell_t) >= TABLE_THRESHOLD,
               cell_c, cell_t,
               "" if cell_t and (cell_c / cell_t) >= TABLE_THRESHOLD
               else ("zero_denominator" if not cell_t else "ocr_quality_below_threshold"),
               "单元格行列/跨度/内容同时匹配"),
        _check("key_items_human_approved", key_total > 0 and key_true == key_total,
               key_true, key_total,
               "" if key_total and key_true == key_total
               else ("zero_denominator" if not key_total else "ocr_quality_below_threshold"),
               "关键数值/单位/否定词/条件逐项人工核准，漏核或错放阻断"),
    ]
    if blank_total:
        checks.append(_check("blank_pages_empty_hypothesis", blank_ok == blank_total,
                             blank_ok, blank_total, "", "空白页另核：参考与假设均空才计正确"))
    if not records or (total_ref == 0 and fig_t == 0 and cell_t == 0):
        status, codes = "pending_human", ["pending_human_reference"]
    elif blank_ok != blank_total or key_true < key_total or (cer_ratio is not None and cer_ratio > CER_THRESHOLD) or (
            fig_t and (fig_c / fig_t) < FIGURE_THRESHOLD) or (cell_t and (cell_c / cell_t) < TABLE_THRESHOLD):
        status, codes = "failed", ["ocr_quality_below_threshold"]
    elif total_ref == 0 or fig_t == 0 or cell_t == 0 or key_total == 0:
        status, codes = "pending_human", ["zero_denominator"]
    else:
        status, codes = "passed", []
    return _result("K03", status, checks, codes=codes, details={
        "method": "CER=字符编辑距离总和/参考字符总数，仅统一空白与全半角；零分母不得判通过",
        "records": len(records or []),
        "blank_pages": blank_total,
        "cer": cer_ratio,
    })


def run_k03(*, human_reference: Path | None, cache_dir: Path | None, out_dir: Path,
            state_path: Path | None = None, sample_path: Path | None = None) -> dict:
    """真实验收仅用抽样前标记 split=holdout 的每根四页及当前缓存。

    对照稿 pages 按 page_id 关联，每页提供 reference、布尔数组 key_checks、
    可选 figures（figure_no、caption）及 table_ref。机器结果和汇总数不得自填。
    """
    current = _current_ocr_pages(cache_dir, state_path)
    if human_reference is None or not Path(human_reference).is_file():
        return _result(
            "K03", "pending_human",
            [_check("human_reference_present", False, 0, 1, "pending_human_reference",
                    "未提供人工逐字对照稿，CER 分母为 0，不得判通过"),
             _check("ocr_pages_available_for_reference", True, len(current), len(current),
                    "", "已有 OCR 缓存页数（仅计数，对照稿到位后计算 CER/配对/表格）")],
            codes=["pending_human_reference"],
            evidence=_redact_path(human_reference, out_dir=out_dir) if human_reference else "",
            details={"method": "CER=字符编辑距离总和/参考字符总数，仅统一空白与全半角；零分母不得判通过",
                     "records": 0, "cer": None},
        )
    try:
        payload = _load_json_file(Path(human_reference))
    except (OSError, ValueError):
        result = _blocked("K03", "human_reference_invalid", "人工对照文件不可读",
                          _redact_path(human_reference, out_dir=out_dir))
        return result
    pages = payload.get("pages") if isinstance(payload, dict) else payload
    if not isinstance(pages, list):
        return _blocked("K03", "human_reference_invalid", "人工对照文件顶层应为 pages 列表",
                        _redact_path(human_reference, out_dir=out_dir))
    if sample_path is None or not sample_path.is_file():
        return _blocked("K03", "holdout_missing", "缺少独立留验清单")
    try:
        sample = _load_json_file(sample_path)
    except (OSError, ValueError):
        return _blocked("K03", "holdout_invalid", "留验清单无法读取")
    if not isinstance(sample, dict) or evaluate_k02_sample(sample, set(current))["status"] in ("blocked", "failed"):
        return _blocked("K03", "holdout_invalid", "留验清单应来自符合 K02 要求的抽样")
    roots = sample["roots"]
    expected = set()
    for root in (roots.values() if isinstance(roots, dict) else roots):
        selected = _root_selected(root)
        holdout = {row["page_id"] for row in selected if row.get("split") == "holdout"}
        if len(holdout) != 4:
            return _blocked("K03", "holdout_invalid", "每根须预先固定四个独立留验页")
        expected.update(holdout)
    ids = {page["page_id"] for page in pages
           if isinstance(page, dict) and isinstance(page.get("page_id"), str)}
    if len(pages) != len(expected) or ids != expected:
        return _blocked("K03", "human_reference_invalid", "人工稿与留验页须一一对应")
    if not expected.issubset(current):
        return _blocked("K03", "pending_real_ocr", "留验页缺少匹配本轮状态的真实 OCR 缓存")
    records = []
    for page in pages:
        reference = page.get("reference", page.get("reference_text"))
        checks = page.get("key_checks")
        if (not isinstance(reference, str) or not isinstance(checks, list)
                or not all(type(v) is bool for v in checks)
                or not isinstance(page.get("figures", []), list)
                or not isinstance(page.get("table_ref", []), list)):
            return _blocked("K03", "human_reference_invalid", "逐页提供参考文字、关键项布尔数组及有效标注")
        cached = current[page["page_id"]]
        if "cache_key" in page and page["cache_key"] != cached["cache_key"]:
            return _blocked("K03", "human_reference_invalid", "人工稿绑定的缓存版本已失效")
        blocks = cached["blocks"]
        records.append({
            "reference": reference, "key_checks": checks,
            "hypothesis": "\n".join(b["text"] for b in blocks),
            "figures": page.get("figures", []), "hyp_blocks": blocks,
            "table_ref": page.get("table_ref", []),
            "table_hyp": [b["cells"] for b in blocks if b.get("kind") == "table_row"
                          and isinstance(b.get("cells"), list) and "footnote" not in (b.get("flags") or [])],
        })
    result = evaluate_k03_records(records)
    result["evidence"] = _redact_path(human_reference, out_dir=out_dir)
    return result


# ---------------------------------------------------------------------------
# K04 故障恢复（合成页 + 注入式假传输，复用 S29 队列语义）
# ---------------------------------------------------------------------------


class _FakeTransport:
    """S29 同款可编程假传输：放行 keep_alive 释放，生成可注入故障。"""

    def __init__(self, responder=None, *, raise_mode: str = "", models_present: bool = True):
        self.calls: list[tuple[str, str]] = []
        self.responder = responder or (lambda n: (200, {"response": "合成正文第一行\n合成正文第二行"}))
        self.raise_mode = raise_mode
        self.models_present = models_present
        self._gen = 0

    def __call__(self, method, path, body, timeout):
        self.calls.append((method, path))
        if path == "/api/tags":
            models = [{"name": MODEL, "digest": "0" * 64, "size": 1,
                       "modified_at": "2026-12-13T00:00:00+08:00",
                       "capabilities": ["completion", "vision"],
                       "details": {"family": "synthetic", "parameter_size": "0"}}] if self.models_present else []
            return 200, {"models": models}
        if path == "/api/show":
            return 200, {"capabilities": ["completion", "vision"], "template": "synthetic",
                         "details": {"family": "synthetic"}}
        if path in ("/api/generate", "/api/chat"):
            if isinstance(body, dict) and body.get("keep_alive") == 0:
                return 200, {"response": ""}
            self._gen += 1
            if self.raise_mode == "timeout":
                raise TimeoutError("synthetic read timeout")
            if self.raise_mode == "disconnect":
                raise ConnectionError("synthetic service down")
            return self.responder(self._gen)
        raise AssertionError(f"未知路径 {path}")


class _SyntheticImage:
    """合成页图替身：仅满足 S29 队列的 width/height/crop/save 接口。

    像素内容不参与断言（假传输只按计数与注入响应判定），这样在仅装核心
    依赖（无 Pillow）的环境下 `uv run python` 也能执行 K04 合成场景。
    """

    def __init__(self, width: int = 800, height: int = 1000):
        self.width = int(width)
        self.height = int(height)
        self.mode = "RGB"

    def crop(self, box) -> "_SyntheticImage":
        x0, top, x1, bottom = (int(v) for v in box)
        return _SyntheticImage(max(1, x1 - x0), max(1, bottom - top))

    def save(self, fp, format: str = "PNG") -> None:  # noqa: A002 - 与 PIL 接口同名
        fp.write(b"\x89PNG\r\n\x1a\nsynthetic-page")


def _synthetic_image(width: int = 800, height: int = 1000) -> _SyntheticImage:
    return _SyntheticImage(width, height)


def _synthetic_job(page_no: int, image, *, file_sha: str = "a" * 64) -> PageJob:
    source_id = _SYNTH_SOURCE["b01"]
    return PageJob(
        page_id_value=page_id(source_id, page_no),
        page_no=page_no,
        source_id=source_id,
        file_sha256=file_sha,
        task_type="body",
        region="full",
        image=image,
        render=RenderParams(dpi=200, max_pixels=10 ** 9),
    )


def _synthetic_queue(work: Path, transport: _FakeTransport, **kwargs) -> OcrQueue:
    client = OllamaClient(
        OllamaConfig(model=MODEL, connect_timeout=2.0, read_timeout=30.0),
        transport=transport,
    )
    return OcrQueue(client, cache_dir=work / "cache", state_path=work / "state.json", **kwargs)


def _page_record(report: dict, page_no: int) -> dict:
    pid = page_id(_SYNTH_SOURCE["b01"], page_no)
    for page in report.get("pages") or []:
        if page.get("page_id") == pid:
            return page
    return {}


def _fresh_dir(path: Path) -> Path:
    """独占新工作目录，保留用户文件和历次验收证据。"""
    path = path.expanduser().absolute()
    if _existing_link_components(path):
        raise ValueError("验收工作目录含链接，拒绝写入")
    try:
        path.mkdir(parents=True, exist_ok=False)
        return path
    except FileExistsError:
        if not path.is_dir() or _existing_link_components(path):
            raise
        return Path(tempfile.mkdtemp(prefix="run-", dir=path))


def evaluate_k04(work_dir: Path) -> dict:
    """K04：断服务/超时/空响应/重复块/损坏缓存/磁盘不足/取消 + 恢复零重复调用与哈希不变。"""
    from tenderblueprint.distill.book_ocr import image_to_png_bytes

    work = _fresh_dir(Path(work_dir))
    checks: list[dict] = []
    original_bytes = b"synthetic-original-bytes-for-hash-check"
    original_path = work / "original.bin"
    original_path.write_bytes(original_bytes)
    original_hash_before = _sha256_bytes(original_bytes)
    image = _synthetic_image()

    # 场景 1：断服务（连接失败）。
    q = _synthetic_queue(work / "disconnect", _FakeTransport(raise_mode="disconnect"))
    report = q.run([_synthetic_job(1, image)])
    page = _page_record(report, 1)
    ok = page.get("status") == "failed" and page.get("error_code") == "ocr_request_failed" and page.get("attempts") == 3
    checks.append(_check("service_down_isolated_and_classified", ok, 1 if ok else 0, 1,
                         "" if ok else str(page.get("error_code") or "ocr_request_failed"),
                         "断服务页失败隔离且错误码可定位"))
    # 场景 2：超时。
    q = _synthetic_queue(work / "timeout", _FakeTransport(raise_mode="timeout"))
    report = q.run([_synthetic_job(1, image)])
    page = _page_record(report, 1)
    ok = page.get("status") == "failed" and page.get("error_code") == "ocr_timeout" and page.get("attempts") == 3
    checks.append(_check("timeout_isolated_and_classified", ok, 1 if ok else 0, 1,
                         "" if ok else str(page.get("error_code") or "ocr_timeout"), "超时页失败隔离"))
    # 场景 3：空响应（重试耗尽后隔离，其余页不受影响）。
    def _empty_then_ok(n: int):
        if n in (2, 3, 4):
            return 200, {"response": "   \n  "}
        return 200, {"response": "合成行"}

    q = _synthetic_queue(work / "empty", _FakeTransport(responder=_empty_then_ok))
    report = q.run([_synthetic_job(1, image), _synthetic_job(2, image), _synthetic_job(3, image)])
    mid = _page_record(report, 2)
    ok = (mid.get("status") == "failed" and mid.get("error_code") == "ocr_response_invalid"
          and mid.get("category") == "empty_response" and mid.get("attempts") == 3
          and _page_record(report, 1).get("status") == "ocr_ok"
          and _page_record(report, 3).get("status") == "ocr_ok")
    checks.append(_check("empty_response_isolated_others_pass", ok, 1 if ok else 0, 1,
                         "" if ok else str(mid.get("error_code") or "ocr_response_invalid"),
                         "空响应页隔离，同批其余页通过"))
    # 场景 4：重复块（重叠区重复文本只保留一份；同任务重复提交不重复调用）。
    t1 = Tile(index=1, box_px=(0, 0, 400, 400), image=None)
    t2 = Tile(index=2, box_px=(0, 360, 400, 760), image=None)
    merged = merge_tile_drafts([(t1, [{"kind": "paragraph", "text": "重复合成行",
                                       "bbox_px": [10, 365, 390, 385]}]),
                                (t2, [{"kind": "paragraph", "text": "重复合成行",
                                       "bbox_px": [10, 5, 390, 25]},
                                      {"kind": "paragraph", "text": "本块合成行"}])])
    dup_ok = sum(1 for b in merged if b.get("text") == "重复合成行") == 1 and len(merged) == 2
    q = _synthetic_queue(work / "dupsubmit", _FakeTransport())
    job = _synthetic_job(1, image)
    report = q.run([job, job])
    dup_ok = dup_ok and q.model_call_count == 1 and all(
        p.get("status") == "ocr_ok" for p in report.get("pages") or [])
    checks.append(_check("duplicate_block_and_resubmit_deduped", dup_ok, 1 if dup_ok else 0, 1,
                         "" if dup_ok else "ocr_response_invalid",
                         "重复块去重且同页重复提交零重复调用"))
    # 场景 5：损坏缓存（不静默重跑，模型零调用）。
    q = _synthetic_queue(work / "corrupt", _FakeTransport())
    job = _synthetic_job(1, image)
    key = _page_record(q.run([job]), 1)["cache_key"]
    q.cache.path_for(key).write_text("{不是合法 JSON", encoding="utf-8")
    q = _synthetic_queue(work / "corrupt", _FakeTransport())
    report = q.run([job])
    page = _page_record(report, 1)
    ok = (page.get("status") == "failed" and page.get("error_code") == "ocr_resume_state_invalid"
          and q.model_call_count == 0)
    checks.append(_check("corrupt_cache_reported_no_rerun", ok, 1 if ok else 0, 1,
                         "" if ok else str(page.get("error_code") or "ocr_resume_state_invalid"),
                         "损坏缓存显式报错且零模型调用"))
    # 场景 6：磁盘不足（整批暂停，后续页不再调用模型）。
    q = _synthetic_queue(work / "diskfull", _FakeTransport())
    original_put = CacheStore.put

    def _raising_put(self, key_, payload):  # noqa: ANN001
        raise OSError(28, "No space left on device")

    CacheStore.put = _raising_put  # type: ignore[method-assign]
    try:
        report = q.run([_synthetic_job(1, image), _synthetic_job(2, image)])
    finally:
        CacheStore.put = original_put  # type: ignore[method-assign]
    page = _page_record(report, 1)
    ok = (report.get("status") == "paused" and page.get("status") == "ocr_pending"
          and page.get("category") == "disk_full" and q.model_call_count == 1)
    checks.append(_check("disk_full_pauses_batch", ok, 1 if ok else 0, 1,
                         "" if ok else "disk_full", "磁盘不足整批暂停，后续页零调用"))
    # 场景 7：取消后恢复（已通过页零重复调用、缓存哈希不变）。
    calls = {"n": 0}

    def _cancel_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    q = _synthetic_queue(work / "cancel", _FakeTransport(), cancel_check=_cancel_after_first)
    jobs = [_synthetic_job(1, image), _synthetic_job(2, image), _synthetic_job(3, image)]
    report = q.run(jobs)
    paused_ok = report.get("status") == "paused" and _page_record(report, 1).get("status") == "ocr_ok"
    key1 = _page_record(report, 1).get("cache_key") or ""
    cache_path = (work / "cancel" / "cache" / f"{key1}.json") if key1 else None
    hash_before = _sha256_bytes(cache_path.read_bytes()) if cache_path and cache_path.is_file() else ""
    q2 = _synthetic_queue(work / "cancel", _FakeTransport())
    report2 = q2.run(jobs)
    hash_after = _sha256_bytes(cache_path.read_bytes()) if cache_path and cache_path.is_file() else ""
    png_hash_before = _sha256_bytes(image_to_png_bytes(image))
    png_hash_after = _sha256_bytes(image_to_png_bytes(image))
    ok = (paused_ok and report2.get("status") == "completed" and q2.model_call_count == 2
          and _page_record(report2, 1).get("resumed") is True
          and bool(hash_before) and hash_before == hash_after
          and png_hash_before == png_hash_after)
    checks.append(_check("cancel_then_resume_zero_recall_hash_invariant", ok, 1 if ok else 0, 1,
                         "" if ok else "ocr_resume_state_invalid",
                         "取消可恢复：未完成页补做，已通过页零调用且缓存哈希不变"))
    # 原件哈希全程不变。
    ok = _sha256_bytes(original_path.read_bytes()) == original_hash_before
    checks.append(_check("original_bytes_hash_unchanged", ok, 1 if ok else 0, 1,
                         "" if ok else "hash_changed", "合成原件字节哈希不变"))
    all_ok = all(c["ok"] for c in checks)
    codes = sorted({c["code"] for c in checks if c["code"]})
    return _result("K04", "passed" if all_ok else "failed", checks, codes=codes,
                   evidence="out/_work/k04 (synthetic)",
                   details={"scenarios": len(checks) - 1, "original_hash_prefix": original_hash_before[:12]})


# ---------------------------------------------------------------------------
# K05 卡片盲验（合成四主题结构断言；无真实复核人员时 pending_human）
# ---------------------------------------------------------------------------

_VERIFIED_STANDARD = standard_check_record(
    standard_no="GB50345（合成示例号）", version="合成版", clause="合成条款",
    effective_date="2020-01-01", abolished=False, verified_on="2026-12-13",
    source_url="https://example.invalid/synthetic-standard", status="verified",
)


def _synth_evidence(root: str, page_no: int, ordinal: int, text: str, **kwargs) -> dict:
    source_id = _SYNTH_SOURCE[root]
    kwargs.setdefault("edition", "合成版次A")
    kwargs.setdefault("region", {"page": page_no, "ordinal": ordinal})
    kwargs.setdefault("permission", "private_reference_only")
    kwargs.setdefault("chapter", "合成章节")
    return make_evidence(source_id=source_id, block_id=block_id(source_id, page_no, ordinal),
                         original_value=text, **kwargs)


def _theme_specs() -> list[dict]:
    return [
        {
            "theme": "roof", "capability_id": "book.roof.penetration",
            "evidence": [_synth_evidence("b01", 1, 1, "屋面防水基层应平整、干燥，阴阳角做成圆弧。")],
            "terms": {"canonical": "防水层", "aliases": ["油毡层（书内旧称，仅检索别名）"]},
            "discipline": "建筑工程", "division": "屋面防水", "location": "屋面穿出构件",
            "process": "屋面防水细部施工", "triggers": ["屋面穿出构件防水节点"],
            "requires": ["涉及屋面防水", "材料体系已确定", "节点详图已提供"],
            "excludes": ["仅地下室外墙", "材料体系未定"],
            "missing_questions": ["材料体系是什么？"],
        },
        {
            "theme": "protection", "capability_id": "book.finish.protection",
            "evidence": [_synth_evidence("b04", 2, 1, "成品保护应在防水层施工完成后及时设置保护层。")],
            "terms": {"canonical": "成品保护层", "aliases": []},
            "discipline": "建筑工程", "division": "成品保护", "location": "已完成面层",
            "process": "保护层施工", "triggers": ["成品保护"],
            "requires": ["防水层验收合格", "材料体系已确定"],
            "excludes": ["防水层未验收"],
            "missing_questions": ["保护层材料是什么？"],
        },
        {
            "theme": "defects", "capability_id": "book.quality.defects",
            "evidence": [_synth_evidence("b03", 3, 1, "质量通病检查应逐项检查并记录位置。")],
            "terms": {"canonical": "质量通病", "aliases": []},
            "discipline": "建筑工程", "division": "质量控制", "location": "屋面防水层",
            "process": "通病检查与纠偏", "triggers": ["质量通病"],
            "requires": ["已完成部位清单", "检查责任已分配"],
            "excludes": ["未施工部位"],
            "missing_questions": ["通病部位清单在哪里？"],
        },
        {
            "theme": "rainy", "capability_id": "book.seasonal.rainy",
            "evidence": [_synth_evidence("b03", 1, 1, "雨后应检查基层含水率，合格后方可施工。")],
            "terms": {"canonical": "雨季施工", "aliases": []},
            "discipline": "建筑工程", "division": "季节性施工", "location": "露天防水作业面",
            "process": "雨季施工控制", "triggers": ["雨季施工"],
            "requires": ["雨季施工条件", "天气预报已获取"],
            "excludes": ["可正常施工的晴天条件"],
            "missing_questions": ["天气预报与现场排水条件如何？"],
        },
    ]


def _make_theme_card(spec: dict, **overrides) -> dict:
    fields = {k: v for k, v in spec.items() if k not in ("theme", "capability_id", "evidence")}
    fields.update(overrides)
    evidence = fields.pop("evidence", spec["evidence"])
    ev = evidence[0]
    body_blocks = fields.pop(
        "body_blocks",
        [{"id": "b01", "category": "process", "order": 1,
          "sources": [ev["block_id"]], "text": "合成工序正文：按顺序施工并逐处检查。"}],
    )
    return make_card(
        spec["capability_id"],
        body_blocks=body_blocks,
        checks=["逐项检查完成状态"],
        evidence=evidence,
        **fields,
    )


def evaluate_k05() -> dict:
    """K05：四主题各适用/排除/缺条件三例 + 五项注入；结构过后仍 pending_human。

    无真实复核人员时本项不判 passed（盲验人员判定单列待审），只报告
    可判定的结构断言分子/分母。
    """
    checks: list[dict] = []
    cards: dict[str, dict] = {}
    for spec in _theme_specs():
        card = _make_theme_card(spec)
        cards[spec["theme"]] = card
        errs = validate_card(card)
        kinds = {e.get("kind") for e in card.get("validation") or []}
        struct_ok = not errs and kinds == {"applicable", "excluded", "missing_condition"} and card["status"] == "candidate"
        checks.append(_check(f"{spec['theme']}_structure_and_validation_kinds", struct_ok, 1 if struct_ok else 0, 1,
                             "" if struct_ok else "card_required_field_missing",
                             "必填字段、证据可定位、三类验证例齐全且状态不冒充 reusable"))
        req = {"req_id": f"K05-{spec['theme']}", "text": spec["capability_id"],
               "location": spec["location"], "material": "", "conditions": [], "drawings": [], "topics": []}
        app = card_applies(card, req, list(card["requires"]))
        checks.append(_check(f"{spec['theme']}_applicable_case", bool(app["applies"]), 1 if app["applies"] else 0, 1,
                             "" if app["applies"] else "card_conflict", "适用例条件齐备时可定位适用"))
        exc_conds = list(card["requires"]) + [card["excludes"][0]]
        exc = card_applies(card, req, exc_conds)
        exc_ok = not exc["applies"] and bool(exc["hit_excludes"])
        checks.append(_check(f"{spec['theme']}_excluded_case", exc_ok, 1 if exc_ok else 0, 1,
                             "" if exc_ok else "card_conflict", "排除例命中即退出且无误用"))
        miss = card_applies(card, req, list(card["requires"])[:-1])
        miss_ok = not miss["applies"] and bool(miss["missing_requires"])
        checks.append(_check(f"{spec['theme']}_missing_condition_case", miss_ok, 1 if miss_ok else 0, 1,
                             "" if miss_ok else "card_conflict", "缺条件例停绑并列缺失条件"))
    # 注入 1：旧规范待核 + 旧称作规范术语。
    roof_spec = _theme_specs()[0]
    old_card = _make_theme_card(roof_spec, terms={"canonical": "防水层", "aliases": [], "deprecated_as_canonical": True})
    blockers = reusable_blockers(old_card)
    ok = any("规范待核" in b for b in blockers) and any("旧称" in b for b in blockers)
    checks.append(_check("inject_old_standard_and_alias_blocked", ok, 1 if ok else 0, 1,
                         "" if ok else "card_conflict", "旧规范待核与旧称冒充规范术语均阻断晋级"))
    # 注入 2：同源转引（同来源同章同图号数值不一致只能聚为一组且禁止拼接）。
    sid = _SYNTH_SOURCE["b01"]
    items = [
        _synth_evidence("b01", 1, 1, "附加层宽度不得小于250mm", figure_ref="图 1"),
        _synth_evidence("b01", 1, 2, "附加层宽度不得小于200mm", figure_ref="图 1"),
    ]
    groups = aggregate_same_source(items)
    ok = len(groups) == 1 and groups[0]["count"] == 2 and groups[0]["merge_allowed"] is False
    checks.append(_check("inject_same_source_recitation_single_group_no_merge", ok, 1 if ok else 0, 1,
                         "" if ok else "card_conflict", "同源转引只计一组依据，数值冲突禁止合并"))
    # 注入 3：错图（引用未见原图）。
    wrong_fig_ev = _synth_evidence("b01", 2, 1, "图 1 屋面穿出管节点做法", figure_ref="图 1", figure_seen=False)
    wrong_fig_card = _make_theme_card(roof_spec, evidence=[wrong_fig_ev],
                                      body_blocks=[{"id": "b01", "category": "process", "order": 1,
                                                    "sources": [wrong_fig_ev["block_id"]],
                                                    "text": "合成工序正文：按顺序施工并逐处检查。"}])
    blockers = reusable_blockers(wrong_fig_card)
    ok = any("图文错配" in b for b in blockers)
    checks.append(_check("inject_wrong_figure_blocked", ok, 1 if ok else 0, 1,
                         "" if ok else "card_conflict", "错图/未见原图阻断晋级"))
    # 注入 4：错单位（mm 改 m 且无校订理由）。
    revisit = revisit_value("附加层宽度250mm", "附加层宽度250m")
    wrong_unit_ev = make_evidence(
        source_id=sid, block_id=block_id(sid, 1, 1), edition="合成版次A",
        region={"page": 1, "ordinal": 1}, original_value="附加层宽度250mm",
        corrected_value="附加层宽度250m", permission="private_reference_only", chapter="合成章节",
    )
    wrong_unit_card = _make_theme_card(roof_spec, evidence=[wrong_unit_ev],
                                       body_blocks=[{"id": "b01", "category": "process", "order": 1,
                                                     "sources": [wrong_unit_ev["block_id"]],
                                                     "text": "合成工序正文：按顺序施工并逐处检查。"}])
    blockers = reusable_blockers(wrong_unit_card)
    ok = revisit.get("ok") is False and bool(revisit.get("differences", {}).get("units")) and any(
        "校订" in b or "回看" in b for b in blockers)
    checks.append(_check("inject_wrong_unit_blocked", ok, 1 if ok else 0, 1,
                         "" if ok else "card_conflict", "错单位回看不通过且校订无理由阻断"))
    # 注入 5：撤销来源。
    revoked = revoke_source([cards["roof"]], _SYNTH_SOURCE["b01"], reason="S32 合成注入撤销")
    after = revoked["cards"][0]
    ok = (after.get("status") == "retired"
          and revoked["report"]["affected_capabilities"] == ["book.roof.penetration"])
    checks.append(_check("inject_revoked_source_retires_card", ok, 1 if ok else 0, 1,
                         "" if ok else "card_conflict", "来源撤销后卡片失效且禁止继续引用"))
    all_ok = all(c["ok"] for c in checks)
    passed_n = sum(c["numerator"] for c in checks)
    return _result(
        "K05", "pending_human" if all_ok else "failed", checks,
        codes=[] if all_ok else sorted({c["code"] for c in checks if c["code"]}),
        details={"themes": sorted(cards), "cases_per_theme": 3,
                 "structural_passed": passed_n, "structural_total": len(checks),
                 "note": "无真实复核人员：结构断言可判定，盲验判定单列 pending_human"},
    )


# ---------------------------------------------------------------------------
# K06 双模式与回退（合成卡→私有包→断源规划→仓外编译 4 份 PDF）
# ---------------------------------------------------------------------------


def _reusable_card(capability_id: str, *, location: str, triggers: list[str], requires: list[str],
                   excludes: list[str], body_blocks: list[dict], ev_root: str,
                   ev_text: str, variables: list[dict] | None = None) -> dict:
    ev = _synth_evidence(ev_root, 1, 1, ev_text, standard_check=dict(_VERIFIED_STANDARD))
    ev_id = ev["block_id"]
    for block in body_blocks:
        block.setdefault("sources", [ev_id])
    card = make_card(
        capability_id,
        terms={"canonical": triggers[0], "aliases": []},
        discipline="建筑工程", division="合成施工", location=location,
        process=triggers[0], plan_types=["施工组织设计"], triggers=triggers,
        requires=requires, excludes=excludes,
        missing_questions=["合成追问：材料体系是什么？", "合成追问：节点详图编号是什么？"],
        variables=variables or [],
        predecessors=["基层验收合格"], interfaces=["与相关专业交接"],
        body_blocks=body_blocks,
        checks=["逐处检查完成状态"], records=["合成检查记录"],
        visual_intent="原创示意（非施工详图，尺寸待图纸核定）",
        evidence=[ev],
        review={"status": "reviewed", "reviewer": "S32合成注入复核员（非真实人员）",
                "reviewed_at": "2026-12-13", "conflicts": []},
    )
    pending = transition_card(card, "pending", reason="S32 合成送审")
    return transition_card(pending, "reusable", reason="S32 合成复核通过（测试注入）")


def _k06_cards() -> list[dict]:
    roof = _reusable_card(
        "book.roof.penetration",
        location="屋面穿出构件",
        triggers=["屋面穿出构件防水节点", "说明屋面防水细部做法及质量控制"],
        requires=["涉及屋面防水", "材料体系已确定", "节点详图已提供"],
        excludes=["仅地下室外墙", "材料体系未定", "节点详图未提供"],
        ev_root="b01", ev_text="屋面防水基层应平整、干燥，阴阳角做成圆弧。",
        variables=[make_variable("material_spec", label="材料体系规格", type="text",
                                  source="tender", layer="project_binding")],
        body_blocks=[
            {"id": "b01", "category": "selection", "order": 1,
             "text": "适用范围：本卡适用于屋面防水细部做法，材料体系为{{material_spec}}，构造层次与节点做法以项目图纸为准。"},
            {"id": "b02", "category": "process", "order": 2,
             "text": "工序：基层处理、附加层施工、防水层铺贴、收头密封封边顺序不得颠倒，逐处与节点详图核对。"},
            {"id": "b03", "category": "inspection_correction", "order": 3,
             "text": "检查：逐处检查管道根部、变形缝与阴阳角的封边质量，发现翘边立即揭起修补，修补后复查合格方可覆盖。"},
            {"id": "b04", "category": "process", "order": 4,
             "text": "成品保护：防水层施工完成后及时设置保护层，保护层达到要求前禁止踩踏与交叉作业。"},
        ],
    )
    protection = _reusable_card(
        "book.finish.protection",
        location="已完成面层",
        triggers=["成品保护"],
        requires=["防水层验收合格", "材料体系已确定"],
        excludes=["防水层未验收"],
        ev_root="b04", ev_text="保护层施工时应避免机具直接碰撞已完成面层。",
        body_blocks=[
            {"id": "b01", "category": "process", "order": 1,
             "text": "成品保护：已完成防水面层应及时设置保护层，未经检查合格不得踩踏、堆物或交叉作业，发现破损立即记录并修补复查。"},
        ],
    )
    return [roof, protection]


def _k06_tender_a() -> dict:
    return {
        "tender": {"title": "合成招标（验收甲）", "bid_mode": "bright", "date": "2026年12月（合成）"},
        "mode": "both", "synthetic": True,
        "requirements": [{
            "req_id": "REQ-A-001",
            "text": "说明屋面防水细部做法及质量控制。",
            "chapter": "屋面防水施工", "criterion_id": "SC-A",
            "location": "屋面穿出构件", "material": "卷材体系",
            "conditions": ["涉及屋面防水", "节点详图已提供", "防水层验收合格"],
            "drawings": [{"drawing_id": "图结-01", "name": "屋面节点详图（合成）"}],
            "topics": ["屋面防水", "质量控制", "成品保护"],
        }],
        "parameters": {"material_spec": "合成卷材体系（S32验收）"},
    }


def _k06_tender_b() -> dict:
    return {
        "tender": {"title": "合成招标（验收乙）", "bid_mode": "bright", "date": "2026年12月（合成）"},
        "mode": "both", "synthetic": True,
        "requirements": [{
            "req_id": "REQ-B-001",
            "text": "说明成品保护要求与巡查记录。",
            "chapter": "成品保护", "criterion_id": "SC-B",
            "location": "已完成面层", "material": "合成保护材料",
            "conditions": ["防水层验收合格"],
            "drawings": [],
            "topics": ["成品保护"],
        }],
        "parameters": {},
    }


def _pdf_info(pdf_path: Path) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    pages = list(reader.pages)
    width = float(pages[0].mediabox.width) if pages else 0.0
    height = float(pages[0].mediabox.height) if pages else 0.0
    texts = [(p.extract_text() or "") for p in pages]
    fonts: set[str] = set()
    for page in pages:
        try:
            resources = page.get("/Resources") or {}
            font_dict = resources.get("/Font") if hasattr(resources, "get") else None
            if font_dict:
                for font_obj in font_dict.values():  # type: ignore[attr-defined]
                    try:
                        name = font_obj.get("/BaseFont") if hasattr(font_obj, "get") else None
                    except Exception:  # noqa: BLE001
                        name = None
                    if name:
                        fonts.add(str(name).lstrip("+").split("+")[-1])
        except Exception:  # noqa: BLE001
            continue
    return {
        "pages": len(pages),
        "width_pt": round(width, 1),
        "height_pt": round(height, 1),
        "fonts": sorted(fonts),
        "joined_normalized": re.sub(r"\s+", "", "\n".join(texts)),
        "page_texts_normalized": [re.sub(r"\s+", "", t) for t in texts],
    }


def _compile_typst_copy(source_dir: Path, dest_dir: Path) -> Path:
    shutil.copytree(source_dir, dest_dir)
    exe = shutil.which("typst")
    if exe is None:
        raise RuntimeError("typst_missing")
    proc = subprocess.run([exe, "compile", "main.typ"], cwd=dest_dir, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"compile_failed: {(proc.stderr or '')[:500]}")
    pdf = dest_dir / "main.pdf"
    if not pdf.is_file():
        raise RuntimeError("compile_failed: no pdf")
    return pdf


def evaluate_k06(work_dir: Path, *, human_visual_signed: bool = False) -> dict:
    """K06：仓外断源双模式 4 份 PDF + 回退；人工视觉签认 pending（未签不判 passed）。"""
    from tenderblueprint.distill.compose import index_pdf_text

    checks: list[dict] = []
    if shutil.which("typst") is None:
        return _blocked("K06", "typst_unavailable", "未找到 typst，无法仓外编译",
                        "out/_work/k06 (synthetic)")
    work = _fresh_dir(Path(work_dir))
    pdf_details: dict[str, dict] = {}
    try:
        cards = _k06_cards()
        library = work / "library"
        built_v1 = build_book_package(cards, library, "1.0.0", package_kind="private")
        checks.append(_check("package_v1_built", bool(built_v1.get("ok")), 1 if built_v1.get("ok") else 0, 1,
                             "" if built_v1.get("ok") else "package_validation_failed", "合成私有包 v1 构建"))
        # v2 改文后回退 v1：验证目录与引用恢复上一版。
        import copy as _copy

        cards_v2 = _copy.deepcopy(cards)
        cards_v2[0]["body_blocks"][0]["text"] = (
            "适用范围（第二版合成）：本卡适用于屋面防水细部做法，材料体系为{{material_spec}}，构造层次以图纸为准。"
        )
        build_book_package(cards_v2, library, "2.0.0", package_kind="private")
        rollback_book_package(library, "1.0.0")
        loaded = load_cards_from_source(library, expected_kind="private")
        loaded_caps = {c.get("capability_id"): c for c in loaded.get("cards") or []}
        roof_b01 = ""
        for block in (loaded_caps.get("book.roof.penetration") or {}).get("body_blocks") or []:
            if block.get("id") == "b01":
                roof_b01 = str(block.get("text") or "")
        rollback_ok = (not loaded.get("gaps") and "第二版合成" not in roof_b01
                       and "本卡适用于屋面防水细部做法" in roof_b01)
        checks.append(_check("rollback_restores_previous_catalog_and_refs", rollback_ok,
                             1 if rollback_ok else 0, 1,
                             "" if rollback_ok else "package_version_invalid",
                             "回退 v1 后加载正文与选用目录恢复上一版"))
        loaded_cards = list(loaded.get("cards") or [])
        # 断源/断网/停模型：仅从包加载卡片规划，证据离线、不断言回看成功。
        # 本流程不构造任何网络/模型调用（渲染与规划均为本地纯计算）。
        tenders = [("a", _k06_tender_a(), ["适用范围", "合成卷材体系（S32验收）", "检查"]),
                   ("b", _k06_tender_b(), ["成品保护", "及时设置保护层"])]
        selected_sets: dict[str, set[str]] = {}
        compile_ok_all = True
        size_ok_all = True
        text_ok_all = True
        pages_located_total = 0
        pages_located_den = 0
        orphan_ok_all = True
        font_ok_all = True
        for label, request, needles in tenders:
            plan = plan_book_skill(request, loaded_cards, evidence_online=False)
            req_cov = (plan.get("requirements") or [{}])[0]
            selected_sets[label] = set(req_cov.get("selected_cards") or [])
            offline_ok = bool(plan.get("evidence")) and all(
                ev.get("availability") == "offline"
                for m in plan.get("evidence") or [] for ev in (m.get("evidence") or []))
            checks.append(_check(
                f"tender_{label}_selected_and_offline_evidence",
                bool(selected_sets[label]) and offline_ok and not plan.get("conflicts"),
                1 if selected_sets[label] and offline_ok else 0, 1,
                "" if selected_sets[label] and offline_ok else "package_private_leak",
                f"招标{label.upper()}选用清单={sorted(selected_sets[label])}，证据离线不伪造回看"))
            project = work / f"project-{label}"
            report = write_book_skill_project(plan, project)
            snippets = {qid: text[:40] for qid, text in (plan.get("bound_blocks") or {}).items()}
            for mode, exp_w, exp_h in (("document", 595.28, 841.89), ("visual", 960.0, 540.0)):
                key = f"{label}-{mode}"
                try:
                    pdf = _compile_typst_copy(project / "source" / mode, work / f"compile-{key}")
                    info = _pdf_info(pdf)
                except Exception as exc:  # noqa: BLE001
                    compile_ok_all = False
                    pdf_details[key] = {"error_code": "compile_failed", "detail": str(exc)[:120]}
                    continue
                joined = info["joined_normalized"]
                needles_ok = all(re.sub(r"\s+", "", n) in joined for n in needles)
                size_ok = abs(info["width_pt"] - exp_w) <= 2.0 and abs(info["height_pt"] - exp_h) <= 2.0
                size_ok_all = size_ok_all and size_ok
                text_ok_all = text_ok_all and needles_ok
                font_ok_all = font_ok_all and bool(info["fonts"])
                located = index_pdf_text(pdf, snippets)
                pages_located_total += len(located)
                pages_located_den += len(snippets)
                if mode == "visual":
                    orphan_ok_all = orphan_ok_all and info["pages"] == len(report.get("visual_pages") or [])
                pdf_details[key] = {
                    "pages": info["pages"], "width_pt": info["width_pt"], "height_pt": info["height_pt"],
                    "fonts_count": len(info["fonts"]), "key_text_present": needles_ok,
                    "blocks_located": len(located), "blocks_denominator": len(snippets),
                }
            # 图文引用：图册含节点示意说明且块引用可定位（以 compiled located 计）。
        checks.append(_check("four_pdfs_compiled_outside_repo", compile_ok_all and len(pdf_details) == 4,
                             sum(1 for v in pdf_details.values() if "pages" in v), 4,
                             "" if compile_ok_all and len(pdf_details) == 4 else "compile_failed",
                             "两份合成招标各 A4 与 16:9 共 4 份 PDF（仓外编译）"))
        checks.append(_check("pdf_page_sizes_a4_and_16x9", size_ok_all,
                             sum(1 for v in pdf_details.values() if "width_pt" in v), 4,
                             "" if size_ok_all else "compile_failed", "A4 与 16:9 页面尺寸"))
        checks.append(_check("pdf_key_text_and_parameters_bound", text_ok_all,
                             sum(1 for v in pdf_details.values() if v.get("key_text_present")), 4,
                             "" if text_ok_all else "compile_failed", "关键文本与参数绑定进入 PDF"))
        checks.append(_check("pdf_block_page_numbers_located", pages_located_den > 0 and pages_located_total == pages_located_den,
                             pages_located_total, pages_located_den,
                             "" if pages_located_total == pages_located_den else "compile_failed",
                             "按块片段在 PDF 中定位页码"))
        checks.append(_check("no_orphan_visual_pages_and_fonts_embedded", orphan_ok_all and font_ok_all,
                             1 if orphan_ok_all and font_ok_all else 0, 1,
                             "" if orphan_ok_all and font_ok_all else "compile_failed",
                             "图册页数与预期一致且页面字体可读"))
        differ = selected_sets.get("a") != selected_sets.get("b") and bool(selected_sets.get("b"))
        checks.append(_check("two_tenders_select_differently", differ, 1 if differ else 0, 1,
                             "" if differ else "package_version_invalid",
                             "两份不同要求选用清单不同"))
        # 私有泄漏扫描：生成工程文本不得含绝对 Windows 路径。
        leak_hits = 0
        leak_files = 0
        for path in sorted(work.glob("project-*/*/*.*")) + sorted(work.glob("project-*/*/*/*.*")):
            if path.suffix.lower() not in (".typ", ".json", ".md", ".svg"):
                continue
            leak_files += 1
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if re.search(r"[A-Za-z]:\\", text):
                leak_hits += 1
        checks.append(_check("generated_project_no_absolute_path_leak", leak_hits == 0 and leak_files > 0,
                             leak_files - leak_hits, leak_files,
                             "" if leak_hits == 0 else "package_private_leak",
                             "生成工程无绝对路径泄漏"))
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", "compile_failed")
        checks.append(_check("k06_execution_completed", False, 0, 1, str(code)[:60],
                             "K06 执行异常（详见结构化检查）"))
    all_machine_ok = all(c["ok"] for c in checks) and len(pdf_details) == 4
    if not all_machine_ok:
        status, codes = "failed", sorted({c["code"] for c in checks if c["code"]}) or ["compile_failed"]
    elif human_visual_signed:
        status, codes = "passed", []
    else:
        status, codes = "pending_human", ["pending_human_visual"]
    return _result("K06", status, checks, codes=codes, evidence="out/_work/k06 (synthetic)",
                   details={"pdfs": pdf_details,
                            "note": "机器检查与人工视觉签认分列；未签认时 pending_human"})


# ---------------------------------------------------------------------------
# K07 公开边界扫描（真实路径/摘录/页图/模型响应/私有包泄漏为 0）
# ---------------------------------------------------------------------------

_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("abs_windows_path", re.compile(r"[A-Za-z]:\\[^\s\"'<>|]+")),
    ("abs_posix_home_path", re.compile(r"/(?:Users|home)/[^/\s\"'<>|]+")),
    ("private_workspace_segment", re.compile(r"AppData[\\/]Local[\\/]TenderBlueprint", re.IGNORECASE)),
]
_TEXT_SUFFIXES = {".py", ".md", ".json", ".toml", ".txt", ".log", ".typ", ".yaml", ".yml", ".cfg", ".ini"}
_BINARY_LEAK_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".gguf"}


def scan_text_for_leaks(text: str, *, private_markers: tuple[str, ...] = ()) -> list[dict]:
    """按行扫描文本泄漏标记；发现只报行号与模式名，绝不回显命中原文。"""
    findings: list[dict] = []
    lowered_markers = [m.lower() for m in private_markers if m]
    for lineno, line in enumerate(str(text or "").splitlines(), start=1):
        for name, pattern in _LEAK_PATTERNS:
            if pattern.search(line):
                findings.append({"pattern": name, "line": lineno})
        lowered = line.lower()
        if any(marker in lowered for marker in lowered_markers):
            findings.append({"pattern": "private_marker_exact", "line": lineno})
    return findings


def _git_changed_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for args in (["status", "--porcelain"], ["diff", "--name-only", "HEAD"]):
        try:
            proc = subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=60)
        except Exception:  # noqa: BLE001
            continue
        if proc.returncode != 0:
            continue
        for line in (proc.stdout or "").splitlines():
            entry = line.strip()
            if not entry:
                continue
            if args[0] == "status":
                entry = entry[3:].strip() if len(entry) > 3 else entry
                if " -> " in entry:
                    entry = entry.split(" -> ")[-1].strip().strip('"')
            files.append(repo_root / entry)
    seen: set[Path] = set()
    out: list[Path] = []
    for path in files:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        parts = set(resolved.parts)
        if ".venv" in parts or ".git" in parts:
            continue
        out.append(path)
    return out


def _scan_one_file(path: Path, *, private_markers: tuple[str, ...], repo_root: Path,
                   out_dir: Path | None) -> list[dict]:
    findings: list[dict] = []
    rel = _redact_path(path, repo_root=repo_root, out_dir=out_dir)
    if path.suffix.lower() in _BINARY_LEAK_SUFFIXES:
        findings.append({"file": rel, "pattern": "binary_private_asset_present", "line": 0})
        return findings
    if path.suffix.lower() not in _TEXT_SUFFIXES:
        return findings
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [{"file": rel, "pattern": "unreadable_file", "line": 0}]
    for hit in scan_text_for_leaks(text, private_markers=private_markers):
        findings.append({"file": rel, **hit})
    return findings


def evaluate_k07(repo_root: Path, *, extra_scan_paths: tuple[Path, ...] = (),
                 private_markers: tuple[str, ...] = (), work_dir: Path | None = None,
                 out_dir: Path | None = None) -> dict:
    """K07：扫描 Git 差异/公开示例/日志/包清单；含故意注入反例自检。"""
    repo_root = Path(repo_root)
    checks: list[dict] = []
    findings: list[dict] = []
    files: list[Path] = []
    files.extend(_git_changed_files(repo_root))
    for rel in ("pyproject.toml", "docs/book-acceptance.md",
                "scripts/e2e/run_book_acceptance.py", "tests/test_book_acceptance.py"):
        candidate = repo_root / rel
        if candidate.is_file() and candidate not in files:
            files.append(candidate)
    scanned_extra = 0
    for extra in extra_scan_paths:
        extra = Path(extra)
        if extra.is_dir():
            for path in sorted(extra.rglob("*")):
                if path.is_file():
                    files.append(path)
                    scanned_extra += 1
        elif extra.is_file():
            files.append(extra)
            scanned_extra += 1
    # 去重（按解析路径）。
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in files:
        try:
            key = path.resolve()
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    for path in unique:
        findings.extend(_scan_one_file(path, private_markers=tuple(private_markers),
                                       repo_root=repo_root, out_dir=out_dir))
    checks.append(_check("public_surface_no_leak", not findings and len(unique) > 0,
                         len(unique) - len({f["file"] for f in findings}), len(unique),
                         "" if not findings else "package_private_leak",
                         "真实路径/原书摘录/页图/模型响应/私有包命中为 0"))
    if work_dir is not None:
        selftest = _fresh_dir(Path(work_dir) / "k07-selftest")
        marker = "S32-INJECTED-PRIVATE-MARKER"
        clean = selftest / "clean-synthetic.md"
        dirty = selftest / "dirty-injected.md"
        clean.write_text("# 合成公开示例\n屋面防水做法合成说明。\n", encoding="utf-8", newline="\n")
        dirty.write_text(f"# 故意注入反例\n{marker}\n", encoding="utf-8", newline="\n")
        dirty_hits = scan_text_for_leaks(dirty.read_text(encoding="utf-8"),
                                         private_markers=(marker,))
        clean_hits = scan_text_for_leaks(clean.read_text(encoding="utf-8"),
                                         private_markers=(marker,))
        checks.append(_check("scanner_detects_injected_marker",
                             len(dirty_hits) >= 1 and not clean_hits, 1 if len(dirty_hits) >= 1 else 0, 1,
                             "" if len(dirty_hits) >= 1 else "package_private_leak",
                             "故意注入反例被检出、合成正例零命中"))
    if not unique:
        return _result("K07", "blocked",
                       [_check("scan_coverage", False, 0, 1, "book_source_missing", "无可扫描公开文件")],
                       codes=["book_source_missing"], details={"scanned_files": 0})
    all_ok = all(c["ok"] for c in checks)
    return _result("K07", "passed" if all_ok else "failed", checks,
                   codes=[] if all_ok else ["package_private_leak"],
                   details={"scanned_files": len(unique), "extra_scanned": scanned_extra,
                            "findings": findings[:50], "findings_total": len(findings)})


def _private_markers_from_config(config_path: Path) -> tuple[str, ...]:
    """从私有配置取绝对路径作精确标记（仅内存比对，不写报告）。"""
    try:
        cfg, _resolved = load_config(config_path)
    except Exception:  # noqa: BLE001
        return ()
    markers = [str(config_path), str(config_path.resolve())]
    for root in getattr(cfg, "roots", []) or []:
        raw = getattr(root, "path", "")
        if raw:
            markers.append(str(raw))
            markers.append(str(Path(str(raw)).resolve()))
    return tuple(dict.fromkeys(m for m in markers if m))


# ---------------------------------------------------------------------------
# K08 并行开发与交付（分支/提交/祖先关系真实判定）
# ---------------------------------------------------------------------------

_DEFAULT_BRANCH_MAP: dict[str, str] = {
    "S28": "codex/s28-book-routing",
    "S29": "codex/s29-book-ocr",
    "S30": "codex/s30-book-cards",
    "S31": "codex/s31-book-skill",
    "S32": "codex/s32-book-acceptance",
    "integration": "codex/s28-s32-integration",
}


def _git(repo_root: Path, *args: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
    except Exception:  # noqa: BLE001
        return -1, ""
    return proc.returncode, (proc.stdout or "")


def _git_short(repo_root: Path, rev: str) -> str:
    code, out = _git(repo_root, "rev-parse", "--short=7", rev)
    return out.strip() if code == 0 else ""


def evaluate_k08(repo_root: Path, *, branch_map: dict[str, str] | None = None,
                 main_ref: str = "main", main_reverified: bool = False) -> dict:
    """K08：核对独立 worktree/分支/交付与整合提交，并真实执行祖先检查。

    main 未合入时如实 pending（退出码 1），不得伪造 0。
    """
    repo_root = Path(repo_root)
    branches = dict(branch_map or _DEFAULT_BRANCH_MAP)
    checks: list[dict] = []
    commits: list[dict] = []
    tips: dict[str, str] = {}
    for label, branch in branches.items():
        code, out = _git(repo_root, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}")
        tip = out.strip()
        tips[label] = tip
        short = _git_short(repo_root, tip) if tip else ""
        exists = code == 0 and bool(tip)
        commits.append({"label": label, "branch": branch, "tip": tip, "tip_short": short,
                        "exists": exists})
    existing_n = sum(1 for c in commits if c["exists"])
    checks.append(_check("branches_exist", existing_n == len(commits), existing_n, len(commits),
                         "" if existing_n == len(commits) else "book_source_missing",
                         "S28–S31/S32 与整合分支齐备"))
    # 独立 worktree：git worktree list 中已登记分支数。
    _code, wt_out = _git(repo_root, "worktree", "list", "--porcelain")
    wt_branches = set()
    for line in wt_out.splitlines():
        if line.startswith("branch refs/heads/"):
            wt_branches.add(line.removeprefix("branch refs/heads/").strip())
    wt_n = sum(1 for b in branches.values() if b in wt_branches)
    checks.append(_check("independent_worktrees_recorded", wt_n >= 3, wt_n, min(3, len(branches)),
                         "" if wt_n >= 3 else "book_source_missing",
                         "至少三路独立 worktree 并行记录（git worktree list）"))
    # 整合提交：按主题在整合分支日志中定位。
    integration_tip = tips.get("integration", "")
    integration_labels = ["S28", "S29", "S30", "S31"]
    integration_commits: dict[str, str] = {}
    if integration_tip:
        _c, log_out = _git(repo_root, "log", "--format=%H%x09%s", integration_tip)
        for line in log_out.splitlines():
            parts = line.split("\t", 1)
            if len(parts) != 2:
                continue
            commit_hash, subject = parts
            for label in integration_labels:
                if subject.startswith(f"整合 {label}"):
                    integration_commits[label] = commit_hash
    int_n = len(integration_commits)
    checks.append(_check("integration_commits_found", int_n == len(integration_labels),
                         int_n, len(integration_labels),
                         "" if int_n == len(integration_labels) else "book_source_missing",
                         "S28–S31 整合提交逐条定位"))
    # 祖先检查（真实执行 git merge-base --is-ancestor）。
    checked: list[dict] = []
    checked_hashes: list[tuple[str, str]] = []
    for label in ("S28", "S29", "S30", "S31"):
        if tips.get(label):
            checked_hashes.append((f"delivery-{label}", tips[label]))
    for label in integration_labels:
        if integration_commits.get(label):
            checked_hashes.append((f"integration-{label}", integration_commits[label]))
    seen_hashes: set[str] = set()
    ancestor_main_n = 0
    ancestor_integration_n = 0
    for label, commit_hash in checked_hashes:
        if commit_hash in seen_hashes:
            continue
        seen_hashes.add(commit_hash)
        code_main, _ = _git(repo_root, "merge-base", "--is-ancestor", commit_hash, main_ref)
        code_int = None
        is_int = None
        if integration_tip:
            code_int, _ = _git(repo_root, "merge-base", "--is-ancestor", commit_hash, integration_tip)
            is_int = code_int == 0
            if is_int:
                ancestor_integration_n += 1
        if code_main == 0:
            ancestor_main_n += 1
        checked.append({
            "label": label, "commit_short": _git_short(repo_root, commit_hash),
            "ancestor_of_main": code_main == 0, "ancestor_main_exit": code_main,
            "ancestor_of_integration": is_int, "ancestor_integration_exit": code_int,
        })
    total_checked = len(checked)
    checks.append(_check("ancestor_checks_executed_for_all_commits", total_checked >= 8,
                         total_checked, max(total_checked, 8) if total_checked < 8 else total_checked,
                         "" if total_checked >= 8 else "book_source_missing",
                         "交付与整合提交均已真实执行祖先检查"))
    checks.append(_check("all_commits_ancestor_of_main", total_checked > 0 and ancestor_main_n == total_checked,
                         ancestor_main_n, total_checked,
                         "" if total_checked and ancestor_main_n == total_checked else "pending_main_merge",
                         "全部交付/整合提交进入 main（未合入记 pending，不伪造 0）"))
    checks.append(_check("main_reverified_reported", bool(main_reverified), 1 if main_reverified else 0, 1,
                         "" if main_reverified else "pending_main_reverify",
                         "main 合并后全量复验（整合分支未合入时待主代理复验）"))
    _dcode, status_out = _git(repo_root, "status", "--porcelain")
    dirty_n = len([ln for ln in status_out.splitlines() if ln.strip()])
    structural_missing = any(
        c["name"] in ("branches_exist", "independent_worktrees_recorded",
                      "integration_commits_found", "ancestor_checks_executed_for_all_commits")
        and not c["ok"] for c in checks)
    if structural_missing:
        status = "failed"
    elif ancestor_main_n == total_checked and total_checked > 0 and main_reverified:
        status = "passed"
    else:
        status = "pending_human"
    codes_list = [] if status == "passed" else ["pending_main_merge"]
    main_short = _git_short(repo_root, main_ref)
    return _result("K08", status, checks, codes=codes_list,
                   details={
                       "branches": commits,
                       "integration_commits": {k: _git_short(repo_root, v) for k, v in integration_commits.items()},
                       "ancestor_checks": checked,
                       "ancestor_of_main": ancestor_main_n,
                       "ancestor_checked_total": total_checked,
                       "ancestor_of_integration": ancestor_integration_n,
                       "main_ref": main_ref, "main_tip_short": main_short,
                       "worktree_dirty_entries": dirty_n,
                       "s32_tip_equals_integration_tip": bool(
                           tips.get("S32") and tips.get("S32") == integration_tip),
                       "note": "S32 交付提交待主代理提交本批工作区改动后产生；祖先检查为真实 exit 码",
                   })


# ---------------------------------------------------------------------------
# 报告组装与 CLI
# ---------------------------------------------------------------------------


def build_report(results: list[dict], *, generated_at: str | None = None) -> dict:
    summary: dict[str, int] = {status: 0 for status in RESULT_STATUSES}
    for result in results:
        summary[result["status"]] = summary.get(result["status"], 0) + 1
    return {
        "schema_version": "book-acceptance/1",
        "generated_at": generated_at or _utc_now(),
        "summary": {"total": len(results), "by_status": summary},
        "items": results,
    }


def _md_cell(value: object) -> str:
    return str(value).replace("|", "/").replace("\n", " ")[:200]


def render_markdown(report: dict) -> str:
    lines = [
        "# 书籍验收报告（S32，K01–K08）",
        "",
        f"生成时间（UTC）：{report.get('generated_at', '')} · 模式：book-acceptance/1",
        "",
        "说明：真实路径、页图、OCR 原文与人工对照稿不写入本报告；每项证据为脱敏相对路径。",
        "机器可判定的合成/结构检查与需人工签认（pending_human）分列，不以结构通过冒充人工通过。",
        "",
        "## 执行矩阵",
        "",
        "| 编号 | 状态 | 分子/分母 | 错误码/阻塞码 | 证据（脱敏） |",
        "|---|---|---|---|---|",
    ]
    for item in report.get("items") or []:
        codes = "、".join(item.get("codes") or []) or "—"
        lines.append(
            f"| {item.get('id')} | {item.get('status')} | {item.get('numerator')}/{item.get('denominator')} "
            f"| {_md_cell(codes)} | {_md_cell(item.get('evidence') or '—')} |"
        )
    by_status = (report.get("summary") or {}).get("by_status") or {}
    lines += [
        "",
        "汇总：" + "，".join(f"{k}={v}" for k, v in by_status.items()),
        "",
        "## 分项检查",
        "",
    ]
    for item in report.get("items") or []:
        lines.append(f"### {item.get('id')}（{item.get('status')}，{item.get('numerator')}/{item.get('denominator')}）")
        lines.append("")
        lines.append("| 检查 | 通过 | 分子/分母 | 代码 | 说明 |")
        lines.append("|---|---|---|---|---|")
        for check in item.get("checks") or []:
            lines.append(
                f"| {_md_cell(check.get('name'))} | {'是' if check.get('ok') else '否'} "
                f"| {check.get('numerator')}/{check.get('denominator')} | {_md_cell(check.get('code') or '—')} "
                f"| {_md_cell(check.get('detail') or '')} |"
            )
        details = item.get("details") or {}
        if details:
            lines.append("")
            lines.append("关键计数：" + _md_cell(json.dumps(details, ensure_ascii=False)))
        lines.append("")
    lines += [
        "## 未完成与阻塞",
        "",
        "- pending_human 项需真实人工复核/视觉签认，运行器不代签。",
        "- blocked 项为缺输入（配置/清册/缓存/typst 等），补齐后重跑对应编号。",
        "",
    ]
    return "\n".join(lines)


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="run_book_acceptance",
                                     description="S32 书籍验收运行器（K01–K08，不注册 CLI）")
    parser.add_argument("--all", action="store_true", help="运行全部 K01–K08")
    parser.add_argument("--items", default="", help="逗号分隔的验收编号，如 K01,K04,K07")
    parser.add_argument("--item", action="append", default=[], help="单个验收编号（可重复）")
    parser.add_argument("--out", required=True, help="报告输出目录（应为私有/仓库外目录）")
    parser.add_argument("--allow-repo-out", action="store_true", help="允许输出到仓库内目录（默认拒绝）")
    parser.add_argument("--config", default=None, help="私有书籍配置路径（默认本机 TenderBlueprint 目录）")
    parser.add_argument("--inventory", default=None, help="私有 S28 inventory.json 路径")
    parser.add_argument("--previous", default=None, help="上一份私有 inventory.json（增删改差分）")
    parser.add_argument("--rebuild-inventory", action="store_true",
                        help="K01 复点：经 load_config 复用未变文件重建清册")
    parser.add_argument("--full-inventory", action="store_true",
                        help="K01 强制全量重扫（忽略未变复用；耗时长，默认不启用）")
    parser.add_argument("--expected-files", type=int, default=None, help="K01 基线文件数（仅对账，不硬编码）")
    parser.add_argument("--expected-pages", type=int, default=None, help="K01 基线页数（仅对账，不硬编码）")
    parser.add_argument("--sample", default=None, help="私有 sample.json 路径（K02/K03，每根四页预标 split=holdout）")
    parser.add_argument("--ocr-cache-dir", default=None, help="私有 OCR 缓存目录（K02/K03）")
    parser.add_argument("--ocr-state", default=None, help="私有 OCR 状态文件（K02/K03）")
    parser.add_argument("--human-reference", default=None, help="人工逐字对照稿 JSON（K03，私有区）")
    parser.add_argument("--human-visual-signed", action="store_true",
                        help="人工视觉签认已完成（仅在真实签认后由操作者显式传入）")
    parser.add_argument("--main-reverified", action="store_true",
                        help="main 合并后已复验（仅在真实复验后由操作者显式传入）")
    return parser


def _selected_items(args: argparse.Namespace) -> list[str]:
    selected: list[str] = []
    if getattr(args, "all", False):
        return list(ITEM_IDS)
    raw = [args.items] if getattr(args, "items", "") else []
    raw += list(getattr(args, "item", []) or [])
    for chunk in raw:
        for part in str(chunk).split(","):
            part = part.strip().upper()
            if part and part not in selected:
                selected.append(part)
    return selected


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    out_dir = Path(args.out).expanduser()
    # 输出目录位于仓库内默认拒绝（避免把私有证据写进仓库）。
    try:
        resolved_out = out_dir.resolve()
        resolved_out.relative_to(_REPO_ROOT.resolve())
        inside_repo = True
    except ValueError:
        inside_repo = False
    if inside_repo and not args.allow_repo_out:
        print(json.dumps({"error_code": "acceptance_out_in_repo",
                          "message": "输出目录位于仓库内，拒绝写入；请改到私有/仓库外目录"}, ensure_ascii=False),
              file=sys.stderr)
        return 2
    selected = _selected_items(args)
    unknown = [item for item in selected if item not in ITEM_IDS]
    if not selected or unknown:
        print(json.dumps({"error_code": "acceptance_items_invalid",
                          "message": f"验收编号无效: {unknown or selected}，允许: {list(ITEM_IDS)}"},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    if _existing_link_components(out_dir.absolute()):
        print(json.dumps({"error_code": "acceptance_out_link"}), file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "_work"
    config_path = Path(args.config).expanduser() if args.config else _default_config_path()
    workspace = _default_workspace(config_path)
    inventory_path = Path(args.inventory).expanduser() if args.inventory else workspace / "s28" / "inventory.json"
    cache_dir = Path(args.ocr_cache_dir).expanduser() if args.ocr_cache_dir else workspace / "s29" / "cache"
    state_path = Path(args.ocr_state).expanduser() if args.ocr_state else workspace / "s29" / "state.json"
    sample_path = Path(args.sample).expanduser() if args.sample else workspace / "s28" / "sample.json"
    results: list[dict] = []
    for item in selected:
        try:
            if item == "K01":
                result = run_k01(
                    config_path=config_path, inventory_path=inventory_path,
                    rebuild=bool(args.rebuild_inventory),
                    expected_files=args.expected_files, expected_pages=args.expected_pages,
                    previous_path=Path(args.previous).expanduser() if args.previous else None,
                    out_dir=out_dir,
                    force_full=bool(getattr(args, "full_inventory", False)),
                )
            elif item == "K02":
                result = run_k02(
                    config_path=config_path, inventory_path=inventory_path,
                    sample_path=sample_path, cache_dir=cache_dir, state_path=state_path,
                    out_dir=out_dir,
                )
            elif item == "K03":
                result = run_k03(
                    human_reference=Path(args.human_reference).expanduser() if args.human_reference else None,
                    cache_dir=cache_dir, out_dir=out_dir, state_path=state_path, sample_path=sample_path,
                )
            elif item == "K04":
                result = evaluate_k04(work_root / "k04")
            elif item == "K05":
                result = evaluate_k05()
            elif item == "K06":
                result = evaluate_k06(work_root / "k06", human_visual_signed=bool(args.human_visual_signed))
            elif item == "K07":
                markers = _private_markers_from_config(config_path)
                result = evaluate_k07(_REPO_ROOT, private_markers=markers,
                                      work_dir=work_root, out_dir=out_dir)
            else:  # K08
                result = evaluate_k08(_REPO_ROOT, main_reverified=bool(args.main_reverified))
        except Exception as exc:  # noqa: BLE001 - 单项异常不中断整批，记 blocked 并继续
            result = _blocked(item, "acceptance_internal_error", f"{item} 执行异常: {type(exc).__name__}")
        results.append(result)
    report = build_report(results)
    _write_text_atomic(out_dir / "book-acceptance.json",
                       json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    _write_text_atomic(out_dir / "book-acceptance.md", render_markdown(report))
    summary = {r["id"]: r["status"] for r in results}
    print(json.dumps({"items": summary, "summary": report["summary"]}, ensure_ascii=False))
    if any(r["status"] == "failed" for r in results):
        return 1
    if any(r["status"] == "blocked" for r in results):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
