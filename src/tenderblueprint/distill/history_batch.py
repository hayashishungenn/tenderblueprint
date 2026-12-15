"""历史施组本机批处理（S66–S67）：只读扫描 A 根、增量补提、断点续跑。

仅本机脚本接触私有内容；产物只回脱敏统计（计数/状态/覆盖率），不回文件名、
绝对路径或正文。公开接口只接受已登记的 ``root_id`` 与私有配置路径，
真实路径只在进程内存中经 ``reflib.load_config`` 读取，不写入任何产物。

低负载：单进程单写入者，``--limit``/``--max-seconds`` 可分段续跑；
进度写私有检查点（rel_path → source_id 状态），中断后重跑跳过已完成件。
扫描页交 B 组：图片与无文本层 PDF 只登记 ``scanned_pending_b``，不启动 OCR。
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..reflib.config import load_config
from ..reflib.indexer import _iter_root_files, _is_lock_temp, _is_offline_placeholder, is_placeholder_name
from .extract import extract_structure
from .history_extract import (
    NON_CONSTRUCTION_MARKERS,
    PROCESS_STATUSES,
    build_cards_for_source,
    classify_source,
    dedupe_mapping,
    publish_batch,
    validate_batch,
)
from .sources import source_id_for_sha256

BATCH_VERSION = "1.0.0"
DEFAULT_ROOT_ID = "three-root-a"
# 单件提取超时（秒）：大部件（如数百 MB 的 pptx/pdf）在全量 OCR 展开后
# 会长时间占满单核且工作集膨胀，超时即登记 unparseable 跳过并保留原因，
# 不让单件拖死整批。可用 keyword ``extract_timeout_seconds`` 覆盖。
DEFAULT_EXTRACT_TIMEOUT_SECONDS = 120.0
CHECKPOINT_SAVE_EVERY = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_private_out() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "TenderBlueprint" / "s66-s72" / "history"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _root_for(root_id: str, config_path: Path | str | None):
    cfg, _resolved = load_config(config_path)
    for r in cfg.enabled_roots():
        if r.id == root_id:
            return r
    available = [r.id for r in cfg.enabled_roots()]
    raise ValueError(
        f"私有配置中无启用的根 {root_id!r}（可用: {available}）；"
        "带 three-root 的配置须显式传 --config 指向 reference-library-three-roots.json"
    )


def load_holdout_exclusions(freeze_path: Path | str | None = None) -> dict[str, set[str]]:
    """读取 C 组冻结的留验排除清单（只读本机私有 fusion/holdout-freeze.json）。

    清单结构：``holdout``（1 条）+ ``exclusions``（同 sha/family/title_key
    近重复排除）。返回按 ``sha256/source_id/family/title_key`` 索引的集合，
    供提炼前排除留验族；文件缺失返回空集合（不臆造排除）。仅本机调用，
    不把真实路径或清单原文写入产物，只回计数。
    """
    if freeze_path is None:
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        freeze_path = root / "TenderBlueprint" / "s66-s72" / "fusion" / "holdout-freeze.json"
    p = Path(freeze_path)
    empty: dict[str, set[str]] = {"sha256": set(), "source_id": set(), "family": set(), "title_key": set()}
    if not p.is_file():
        return empty
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return empty
    out: dict[str, set[str]] = {"sha256": set(), "source_id": set(), "family": set(), "title_key": set()}
    for entry in list(data.get("holdout") or []) + list(data.get("exclusions") or []):
        if not isinstance(entry, dict):
            continue
        for key in out:
            val = str(entry.get(key) or "").strip()
            if val:
                out[key].add(val.lower() if key in ("sha256", "title_key") else val)
    return out


def _is_holdout_excluded(sid: str, digest: str, excl: dict[str, set[str]]) -> bool:
    return (
        digest.lower() in excl.get("sha256", set())
        or sid in excl.get("source_id", set())
    )


def _load_checkpoint(path: Path) -> dict:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("done"), dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {"done": {}, "updated_at": ""}


def _save_checkpoint(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = _now()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def _extract_with_timeout(path: Path, root_path: Path, timeout: float) -> dict:
    """在守护线程中提取单件，超时抛 TimeoutError。

    纯 Python 提取无法被信号/线程强杀，超时后守护线程继续后台运行至自
    然结束（结果丢弃）；主线程立即登记跳过并继续后续件，不让大部件
    （数百 MB 的 pptx/pdf 经 python-pptx/pdfplumber 展开后可占数 GB
    工作集、单核满载数分钟）拖死整批。守护线程在进程退出时被终止。
    """
    result_q: queue.Queue = queue.Queue(maxsize=1)

    def _target() -> None:
        try:
            result_q.put(("ok", extract_structure(path, root=root_path)))
        except Exception as exc:  # noqa: BLE001 - 异常回传主线程登记
            result_q.put(("err", exc))

    worker = threading.Thread(target=_target, daemon=True, name="history-extract")
    worker.start()
    try:
        kind, payload = result_q.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError(f"extract timeout {timeout:.0f}s") from None
    if kind == "err":
        raise payload
    return payload


def run_batch(
    *,
    root_id: str = DEFAULT_ROOT_ID,
    config_path: Path | str | None = None,
    out_dir: Path | str | None = None,
    limit: int | None = None,
    max_seconds: float | None = None,
    batch_id: str | None = None,
    only_exts: tuple[str, ...] | None = None,
    extract_limit_pages: int | None = None,
    holdout_freeze: Path | str | None = None,
    extract_timeout_seconds: float = DEFAULT_EXTRACT_TIMEOUT_SECONDS,
) -> dict:
    """只读扫描 A 根并逐件定状态/提炼，发布一批并返回脱敏汇总。

    - ``limit``：最多处理件数（None 全量）；``max_seconds``：时间预算；
      两者任一到限即发布当前批（任务书：单写入者、低负载、可断点续跑）。
    - 已检查点完成的件直接复用状态行，不重复提取（增量补提）。
    - 每件输入恰一个最终状态；重复件保留各自出处（locator 含相对位置匿名摘要）。
    """
    started = time.monotonic()
    root = _root_for(root_id, config_path)
    root_path = Path(root.path).expanduser()
    if not root_path.is_dir():
        raise ValueError(f"授权根不存在或不可达: {root_id}")
    allowed = {f.lower().lstrip(".") for f in root.allowed_formats}
    out = Path(out_dir) if out_dir else default_private_out()
    out.mkdir(parents=True, exist_ok=True)
    batch = batch_id or f"history-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    batch_dir = out / batch
    checkpoint_path = out / "checkpoint.json"
    checkpoint = _load_checkpoint(checkpoint_path)
    done: dict = checkpoint.setdefault("done", {})
    holdout_excl = load_holdout_exclusions(holdout_freeze)

    summary = Counter()
    sources: list[dict] = []
    cards: list[dict] = []
    _since_save = 0
    # 恢复已完成行的卡片需重提？检查点只存状态行摘要；已完成件在续跑时
    # 跳过提取并以检查点行补入 sources（卡片由首跑批次保留，不在本批重复发布）。
    # 为保证每批自包含，续跑批次只含本段增量，下游按批增量接续。
    iter_summary: dict = {"skipped_dirs": 0, "symlink_dirs_skipped": 0, "outside_root_files": 0, "files_seen": 0}
    scanned = list(_iter_root_files(root, iter_summary))

    def _maybe_save(force: bool = False) -> None:
        nonlocal _since_save
        if force or _since_save >= CHECKPOINT_SAVE_EVERY:
            _save_checkpoint(checkpoint_path, checkpoint)
            _since_save = 0

    for path, rel, special in scanned:
        if limit is not None and summary["processed"] >= limit:
            break
        if max_seconds is not None and (time.monotonic() - started) >= max_seconds and summary["processed"] > 0:
            break
        _maybe_save()
        summary["files_seen"] += 1
        # 检查点命中：跳过并计 resumed（不重复提取）
        if rel in done:
            summary["resumed"] += 1
            continue
        ext = path.suffix.lower().lstrip(".")
        # 占位/锁文件/逃逸：只登记状态，不读内容、不哈希（与 reflib 一致）
        if special == "symlink_escape":
            row = {"root_id": root_id, "source_id": "", "sha256": "", "locator": {"kind": "symlink_escape"},
                   "status": "unparseable", "reason": "链接解析后越出授权根，未读取内容"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        if _is_lock_temp(path.name):
            row = {"root_id": root_id, "source_id": "", "sha256": "", "locator": {"kind": "lock_temp"},
                   "status": "unparseable", "reason": "锁文件/临时文件，未读取内容"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        if is_placeholder_name(path.name) or _is_offline_placeholder(path):
            row = {"root_id": root_id, "source_id": "", "sha256": "", "locator": {"kind": "placeholder"},
                   "status": "unparseable", "reason": "云同步占位文件，未触发下载、未读取内容"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        try:
            st = path.stat()
        except OSError as exc:
            row = {"root_id": root_id, "source_id": "", "sha256": "", "locator": {"kind": "stat_failed"},
                   "status": "unparseable", "reason": f"无法 stat（{type(exc).__name__}）"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        if ext not in allowed:
            row = {"root_id": root_id, "source_id": "", "sha256": "", "locator": {"kind": "format_not_allowed", "ext": ext},
                   "status": "unparseable", "reason": f"扩展名 {ext or '(无)'} 不在允许格式内，仅登记元数据"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        if st.st_size == 0:
            row = {"root_id": root_id, "source_id": "", "sha256": "", "locator": {"kind": "empty", "ext": ext},
                   "status": "unparseable", "reason": "零字节文件"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        if only_exts is not None and ext not in only_exts:
            summary["skipped_ext"] += 1
            continue

        # 旧格式先定 needs_conversion（不算哈希外的深读）
        pre = classify_source(ext=ext)
        # 图片直接交 B（不哈希深读正文；哈希仍需算以便去重，低负载下只算哈希）
        digest = _sha256_file(path)
        sid = source_id_for_sha256(digest)
        locator = {"rel_sha": hashlib.sha256(rel.encode("utf-8")).hexdigest()[:12], "ext": ext, "size_bytes": st.st_size}
        if pre["status"] == "needs_conversion":
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "needs_conversion", "reason": pre["reason"]}
            sources.append(row); done[rel] = row; _since_save += 1; summary["needs_conversion"] += 1; summary["processed"] += 1
            continue
        if pre["status"] == "scanned_pending_b":
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "scanned_pending_b", "reason": pre["reason"]}
            sources.append(row); done[rel] = row; _since_save += 1; summary["scanned_pending_b"] += 1; summary["processed"] += 1
            continue

        # 可提取格式（pdf/docx/pptx/xlsx/txt 等）：走统一结构提取（单件超时跳过，防大部件卡死整批）
        try:
            extracted = _extract_with_timeout(path, root_path, extract_timeout_seconds)
        except TimeoutError:
            summary["extract_timeout"] += 1
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "unparseable", "reason": f"单件提取超过 {extract_timeout_seconds:.0f}s 已跳过（守护线程后台继续，进程退出即终止），保留待后续大文件专项处理"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        except Exception as exc:  # noqa: BLE001 - 单件失败不阻断整批，显式登记
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "unparseable", "reason": f"提取失败（{type(exc).__name__}）"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        blocks = extracted.get("blocks") or []
        ex_status = extracted.get("status", "")
        if ex_status in ("unsupported", "needs_conversion"):
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "needs_conversion" if ex_status == "needs_conversion" else "unparseable",
                   "reason": extracted.get("next_step") or f"提取器返回 {ex_status}"}
            sources.append(row); done[rel] = row; _since_save += 1
            summary[row["status"]] += 1; summary["processed"] += 1
            continue
        if ex_status == "encrypted":
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "unparseable", "reason": "文件已加密，未尝试解密"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue
        if ex_status == "unparseable":
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "unparseable", "reason": extracted.get("error") or "提取器判定不可解析"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["unparseable"] += 1; summary["processed"] += 1
            continue

        has_text = any((b.get("text") or "").strip() for b in blocks)
        no_text_pages = (extracted.get("summary") or {}).get("no_text_pages") or []
        if not has_text:
            # 无文本层（扫描 PDF 等）：交 B 组，不启动第二个 OCR
            reason = "无可提取文本层（扫描页），单列交 B 组统一排队" if ext == "pdf" else "无可提取文本，单列交 B 组或待复核"
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "scanned_pending_b", "reason": reason}
            sources.append(row); done[rel] = row; _since_save += 1; summary["scanned_pending_b"] += 1; summary["processed"] += 1
            continue

        # 文本存在：非施组标记优先，次之九专题识别
        name_hits = [m for m in NON_CONSTRUCTION_MARKERS if m in rel]
        if name_hits:
            pre2 = classify_source(ext=ext, name_blocked_markers=tuple(name_hits))
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "not_construction", "reason": pre2["reason"]}
            sources.append(row); done[rel] = row; _since_save += 1; summary["not_construction"] += 1; summary["processed"] += 1
            continue

        # C 组留验冻结排除：命中 holdout/exclusions（同 sha/source_id）不提炼卡片，
        # 只登记 not_construction 并注明留验排除（保留出处，不进 fusion 语料）。
        if _is_holdout_excluded(sid, digest, holdout_excl):
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "not_construction", "reason": "命中C组留验冻结排除清单（同sha/source_id），提炼时排除留验族"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["not_construction"] += 1; summary["processed"] += 1; summary["holdout_excluded"] += 1
            continue
        source_rec = {"source_id": sid, "sha256": digest}
        result = build_cards_for_source(source_rec, blocks, root_id=root_id)
        if not result["identified"]:
            row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
                   "status": "not_construction", "reason": "; ".join(result["gaps"]) or "未识别为施组"}
            sources.append(row); done[rel] = row; _since_save += 1; summary["not_construction"] += 1; summary["processed"] += 1
            continue
        for card in result["cards"]:
            cards.append(card)
        row = {"root_id": root_id, "source_id": sid, "sha256": digest, "locator": locator,
               "status": "extracted",
               "reason": f"已识别施组并提炼 {len(result['cards'])} 张专题卡（覆盖 {result['coverage']['covered_count']} 域）",
               "coverage": {d: result["coverage"]["domains"][d]["hits"] for d in result["coverage"]["covered"]},
               "toc_titles": [t["title"] for t in result["toc"][:40]],
               "gaps": result["gaps"]}
        sources.append(row); done[rel] = row; _since_save += 1; summary["extracted"] += 1; summary["processed"] += 1

    # 保存检查点（已完成件下次跳过；增量已每 50 件落盘防长批丢失）
    _maybe_save(force=True)

    manifest = publish_batch(batch_dir, sources, cards, batch_id=batch, version=BATCH_VERSION,
                             holdout_excluded=int(summary.get("holdout_excluded", 0)))
    report = validate_batch(batch_dir)
    # 发布后按扫描绝对顺序裁剪检查点：仅保留已发布批次覆盖的前缀（计数以已发布
    # manifest 总行数为准），未发布部分（含已提取未落盘卡片）不在检查点留痕，
    # 下次续跑从该水位重处理，杜绝卡片静默丢失。检查点键顺序由扫描序决定，
    # 与本批写入顺序一致（逐件追加）。
    try:
        from .history_extract import HISTORY_CONTRACT_VERSION as _hcv  # noqa: F401
        published_total = 0
        for _d in sorted(p for p in out.iterdir() if p.is_dir()):
            _m = _d / "manifest.json"
            if _m.is_file():
                try:
                    _mj = json.loads(_m.read_text(encoding="utf-8"))
                    published_total += int(_mj.get("sources_total") or 0)
                except (json.JSONDecodeError, OSError, ValueError):
                    continue
        if published_total and len(done) > published_total:
            keys = list(done.keys())
            checkpoint["done"] = {k: done[k] for k in keys[:published_total]}
            _maybe_save(force=True)
    except Exception:
        pass
    dedupe = dedupe_mapping(sources)
    elapsed = round(time.monotonic() - started, 3)
    public = {
        "batch_id": batch,
        "root_id": root_id,
        "version": BATCH_VERSION,
        "elapsed_seconds": elapsed,
        "files_seen": summary.get("files_seen", 0),
        "processed": summary.get("processed", 0),
        "resumed": summary.get("resumed", 0),
        "skipped_ext": summary.get("skipped_ext", 0),
        "holdout_excluded": summary.get("holdout_excluded", 0),
        "extract_timeout": summary.get("extract_timeout", 0),
        "status_counts": {s: summary.get(s, 0) for s in PROCESS_STATUSES},
        "sources_total": len(sources),
        "cards_total": len(cards),
        "duplicate_groups": dedupe["duplicate_group_count"],
        "files_in_duplicates": dedupe["files_in_duplicates"],
        "manifest_files": manifest["files"],
        "validate_ok": report["ok"],
        "validate_errors": report["errors"][:20],
        "out_dir_private": str(batch_dir),  # 仅本机回显供操作员续跑，不进公开报告
    }
    return public


__all__ = [
    "BATCH_VERSION",
    "CHECKPOINT_SAVE_EVERY",
    "DEFAULT_EXTRACT_TIMEOUT_SECONDS",
    "DEFAULT_ROOT_ID",
    "_extract_with_timeout",
    "_is_holdout_excluded",
    "default_private_out",
    "load_holdout_exclusions",
    "run_batch",
]
