"""S68-S69 批次交换契约（B 组）：sources/cards JSONL、清单发布与回退。

边界（与 S66-S72 任务书一致）：
- 私有批次只写调用方给定的 ``LOCALAPPDATA/TenderBlueprint/s66-s72/books``
  子目录（本模块不写死真实路径），每批 ``sources.jsonl`` + ``cards.jsonl``，
  原子发布 ``manifest.json``（批次、版本、相对路径、行数、SHA-256、完成
  状态与缺口）。下游只读已发布且校验通过的批次。
- 来源字段：``root_id、source_id、sha256、locator、status、reason``；
  卡片字段：``card_id、topic、discipline、applicability、exclusions、
  steps、checks、parameters、evidence、review_status``。卡片 ``evidence``
  为含 ``root_id、source_id、sha256、locator`` 的非空数组；``parameters``
  逐项含 ``value、unit、condition、status``，看不清不猜，恒 ``pending``。
- 留验 16 页隔离：article 命中留验页即 ``blocked``，不进提炼；C 冻结盲验
  清单前，B 只做清点、工具与测试，提炼排除留验族（任务书约定）。
- 稳定 ID 支持重复导入、失效与撤销：导入按 ``(root_id, source_id, sha256,
  locator)`` 幂等去重，撤销以新版本 manifest 标记，不删历史行。
- 本模块不接触 OCR 原文正文，不打印页内容；locator 只含页号/区域/块号。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

EXCHANGE_VERSION = "s68-exchange/1"
BATCH_KINDS = ("sources", "cards")

SOURCE_REQUIRED = ("root_id", "source_id", "sha256", "locator", "status", "reason")
CARD_REQUIRED = (
    "card_id", "topic", "discipline", "applicability", "exclusions",
    "steps", "checks", "parameters", "evidence", "review_status",
)
SOURCE_STATUSES = ("draft", "blocked", "ready")
CARD_REVIEW_STATUSES = ("draft", "blocked")
PARAMETER_STATUSES = ("pending", "verified")


class LibraryExchangeError(RuntimeError):
    """交换层错误，``code`` 为稳定错误码（同 book_contracts 风格）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _is_sha256(value) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value.lower())
    )


def validate_source(row: dict) -> None:
    """来源行校验：必填、哈希格式、状态枚举、定位非空、留验不放行。"""
    if not isinstance(row, dict):
        raise LibraryExchangeError("source_invalid", "来源行须为对象")
    for field in SOURCE_REQUIRED:
        if field not in row:
            raise LibraryExchangeError("source_field_missing", f"来源缺字段 {field}")
    if not _is_sha256(row.get("sha256")):
        raise LibraryExchangeError("source_sha_invalid", "sha256 须为 64 位十六进制")
    if row.get("status") not in SOURCE_STATUSES:
        raise LibraryExchangeError("source_status_invalid", f"未知来源状态 {row.get('status')!r}")
    locator = row.get("locator")
    if not isinstance(locator, dict) or not locator:
        raise LibraryExchangeError("source_locator_missing", "locator 须为非空对象")
    if row.get("status") == "blocked" and not str(row.get("reason") or "").strip():
        raise LibraryExchangeError("source_reason_missing", "blocked 来源须写 reason")


def validate_card(row: dict) -> None:
    """卡片行校验：必填、证据非空且逐项含四字段、参数逐项完整、状态受控。"""
    if not isinstance(row, dict):
        raise LibraryExchangeError("card_invalid", "卡片行须为对象")
    for field in CARD_REQUIRED:
        if field not in row:
            raise LibraryExchangeError("card_field_missing", f"卡片缺字段 {field}")
    if row.get("review_status") not in CARD_REVIEW_STATUSES:
        raise LibraryExchangeError(
            "card_status_invalid",
            f"卡片 review_status 仅允许 {CARD_REVIEW_STATUSES}，得 {row.get('review_status')!r}",
        )
    evidence = row.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise LibraryExchangeError("card_evidence_missing", "evidence 须为非空数组")
    for item in evidence:
        if not isinstance(item, dict):
            raise LibraryExchangeError("card_evidence_invalid", "evidence 项须为对象")
        for field in ("root_id", "source_id", "sha256", "locator"):
            if field not in item or item[field] in ("", None):
                raise LibraryExchangeError("card_evidence_field_missing", f"evidence 缺 {field}")
        if not _is_sha256(item.get("sha256")):
            raise LibraryExchangeError("card_evidence_sha_invalid", "evidence sha256 格式异常")
    for field in ("applicability", "exclusions", "steps", "checks"):
        if not isinstance(row.get(field), list):
            raise LibraryExchangeError("card_field_type", f"{field} 须为数组")
    params = row.get("parameters")
    if not isinstance(params, list):
        raise LibraryExchangeError("card_field_type", "parameters 须为数组")
    for item in params:
        if not isinstance(item, dict):
            raise LibraryExchangeError("card_parameter_invalid", "parameters 项须为对象")
        for field in ("value", "unit", "condition", "status"):
            if field not in item:
                raise LibraryExchangeError("card_parameter_field_missing", f"parameters 缺 {field}")
        if item.get("status") not in PARAMETER_STATUSES:
            raise LibraryExchangeError(
                "card_parameter_status_invalid", f"parameters.status 仅允许 {PARAMETER_STATUSES}"
            )
        if item.get("status") == "verified" and item.get("value") in ("", None):
            raise LibraryExchangeError("card_parameter_value_missing", "已核参数须有 value")


def source_key(row: dict) -> tuple:
    """幂等键：同一原件同一位置重复导入只计一行。"""
    return (
        str(row.get("root_id")),
        str(row.get("source_id")),
        str(row.get("sha256")).lower(),
        json.dumps(row.get("locator") or {}, sort_keys=True, ensure_ascii=False),
    )


def card_key(row: dict) -> tuple:
    return (str(row.get("card_id")),)


def dedupe_rows(rows: list[dict], kind: str) -> dict:
    """按 kind 去重（保留首次），返回去重行与重复计数；不改动原行内容。"""
    if kind not in BATCH_KINDS:
        raise LibraryExchangeError("batch_kind_invalid", f"未知批次类型 {kind!r}")
    key_fn = source_key if kind == "sources" else card_key
    seen: set[tuple] = set()
    kept: list[dict] = []
    duplicates = 0
    for row in rows:
        key = key_fn(row)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        kept.append(row)
    return {"rows": kept, "duplicates": duplicates}


def write_jsonl_atomic(path: Path | str, rows: list[dict]) -> dict:
    """UTF-8 JSONL 原子写入：同目录临时文件 + fsync + os.replace。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows]
    payload = ("\n".join(lines) + "\n").encode("utf-8") if lines else b""
    with tmp.open("wb") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, target)
    return {
        "file": target.name,
        "rows": len(rows),
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def read_jsonl(path: Path | str) -> list[dict]:
    target = Path(path)
    rows: list[dict] = []
    text = target.read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LibraryExchangeError(
                "jsonl_invalid", f"JSONL 第 {number} 行损坏", {"file": target.name, "line": number}
            ) from exc
        if not isinstance(value, dict):
            raise LibraryExchangeError(
                "jsonl_invalid", f"JSONL 第 {number} 行非对象", {"file": target.name, "line": number}
            )
        rows.append(value)
    return rows


def publish_batch(
    out_dir: Path | str,
    batch_id: str,
    sources: list[dict],
    cards: list[dict],
    *,
    held_page_ids: set[str] | None = None,
    gaps: list[str] | None = None,
) -> dict:
    """校验并原子发布一批：去重 -> 留验排除 -> 写 JSONL -> 写 manifest。

    留验页命中的来源强制 ``blocked`` 并记 reason ``held_out``，卡片证据
    命中留验页同样 ``blocked``。返回 manifest 对象（不含私有路径正文）。
    """
    held = set(held_page_ids or set())

    def is_held(row: dict) -> bool:
        locator = row.get("locator") or {}
        page_id = locator.get("page_id") if isinstance(locator, dict) else None
        return bool(page_id and page_id in held)

    clean_sources: list[dict] = []
    held_blocked = 0
    for row in sources:
        validate_source(row)
        item = dict(row)
        if is_held(item):
            item["status"] = "blocked"
            item["reason"] = "held_out"
            held_blocked += 1
        clean_sources.append(item)
    clean_cards: list[dict] = []
    for row in cards:
        validate_card(row)
        item = dict(row)
        # 卡片证据命中留验页：审查状态降为 blocked，不删行（可回退）。
        def _ev_held(ev: dict) -> bool:
            loc = ev.get("locator") or {}
            pid = loc.get("page_id") if isinstance(loc, dict) else None
            return bool(pid and pid in held)

        if any(_ev_held(ev) for ev in item.get("evidence") or []):
            item["review_status"] = "blocked"
            held_blocked += 1
        clean_cards.append(item)

    src_dedup = dedupe_rows(clean_sources, "sources")
    card_dedup = dedupe_rows(clean_cards, "cards")

    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    src_info = write_jsonl_atomic(target_dir / "sources.jsonl", src_dedup["rows"])
    card_info = write_jsonl_atomic(target_dir / "cards.jsonl", card_dedup["rows"])
    manifest = {
        "schema_version": EXCHANGE_VERSION,
        "batch_id": batch_id,
        "status": "published",
        "held_blocked": held_blocked,
        "duplicates": {
            "sources": src_dedup["duplicates"],
            "cards": card_dedup["duplicates"],
        },
        "files": {
            "sources.jsonl": {k: src_info[k] for k in ("rows", "bytes", "sha256")},
            "cards.jsonl": {k: card_info[k] for k in ("rows", "bytes", "sha256")},
        },
        "gaps": list(gaps or []),
    }
    manifest_path = target_dir / "manifest.json"
    tmp = manifest_path.with_name(f"manifest.json.tmp-{os.getpid()}")
    text = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, manifest_path)
    return manifest


def verify_batch(out_dir: Path | str) -> dict:
    """回读校验已发布批次：行数、哈希、逐行契约。任一不符报错不放行。"""
    target_dir = Path(out_dir)
    manifest_path = target_dir / "manifest.json"
    if not manifest_path.is_file():
        raise LibraryExchangeError("batch_manifest_missing", "批次缺少 manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != EXCHANGE_VERSION:
        raise LibraryExchangeError("batch_version_invalid", "批次版本不符")
    result = {"batch_id": manifest.get("batch_id"), "files": {}}
    for name, kind, validator in (
        ("sources.jsonl", "sources", validate_source),
        ("cards.jsonl", "cards", validate_card),
    ):
        path = target_dir / name
        expected = (manifest.get("files") or {}).get(name) or {}
        data = path.read_bytes() if path.is_file() else b""
        digest = hashlib.sha256(data).hexdigest()
        if digest != expected.get("sha256"):
            raise LibraryExchangeError("batch_hash_mismatch", f"{name} 哈希与清单不符")
        rows = read_jsonl(path)
        if len(rows) != expected.get("rows"):
            raise LibraryExchangeError("batch_rows_mismatch", f"{name} 行数与清单不符")
        for row in rows:
            validator(row)
        result["files"][name] = {"rows": len(rows), "sha256": digest}
    result["status"] = "verified"
    result["held_blocked"] = manifest.get("held_blocked", 0)
    result["gaps"] = manifest.get("gaps") or []
    return result


def mutually_exclusive_counts(page_statuses: list[str], total_pages: int) -> dict:
    """逐页互斥计数：各状态计数之和须等于原件总页数，否则报错。"""
    from collections import Counter

    counts = Counter(page_statuses)
    summed = sum(counts.values())
    if summed != total_pages:
        raise LibraryExchangeError(
            "page_count_mismatch",
            f"页状态合计 {summed} 与总页数 {total_pages} 不一致",
            {"total": total_pages, "sum": summed},
        )
    return {"total": total_pages, "counts": dict(counts)}


__all__ = [
    "BATCH_KINDS",
    "CARD_REQUIRED",
    "CARD_REVIEW_STATUSES",
    "EXCHANGE_VERSION",
    "PARAMETER_STATUSES",
    "SOURCE_REQUIRED",
    "SOURCE_STATUSES",
    "LibraryExchangeError",
    "card_key",
    "dedupe_rows",
    "mutually_exclusive_counts",
    "publish_batch",
    "read_jsonl",
    "source_key",
    "validate_card",
    "validate_source",
    "verify_batch",
    "write_jsonl_atomic",
]
