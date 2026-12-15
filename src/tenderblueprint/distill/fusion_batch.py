"""S70 双路批次导入与适配（A 历史 / B 书籍 → 融合交换契约）。

私有输出根由任务书固定为本机 LOCALAPPDATA 下 TenderBlueprint/s66-s72，
A/B/C 分别独占 history/books/fusion 子目录；每批原子发布 manifest.json，
下游仅读取已发布且哈希/行数校验通过的批次。本模块只消费已发布批次的
sources.jsonl / cards.jsonl（字段见任务书交换约定），书籍旧卡
（capability_id 契约）在此适配为统一卡片契约；原文、文件名、真实路径
只在本机脚本内流转，本模块不联网、不写固定私有路径。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

FUSION_FORMAT = "tenderblueprint-fusion/1"
LANES = ("history", "books", "fusion")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CARD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")

# B 组书籍校对产出的两类辅助层（OCR 冻结后由既有文本逐册逐章校对生成）。
# 文件名按约定识别，供扩展点发现；未发布时为空，不改动现有 frozen 摘要行为。
AUX_LAYER_FILES: dict[str, tuple[str, ...]] = {
    "revision": (
        "revisions.jsonl", "revision.jsonl", "revision-layer.jsonl",
        "book-revisions.jsonl", "修订层.jsonl",
    ),
    "pending": (
        "pending.jsonl", "pending-layer.jsonl", "ambiguity.jsonl",
        "book-pending.jsonl", "待核层.jsonl",
    ),
}

# 闸门单一事实源：修订层仅供既定蒸馏流程（据以重生成卡片），两类都不得进正文。
LAYER_GATES: dict[str, dict] = {
    "revision": {
        "kind": "revision",
        "distillation_only": True,
        "body_text_allowed": False,
        "rule": "修订层仅供既定蒸馏流程使用（据以重生成卡片），不得直接作为可引用正文",
    },
    "pending": {
        "kind": "pending",
        "distillation_only": False,
        "body_text_allowed": False,
        "rule": "歧义/待核层不得进正文，仅登记待核问题，不臆造结论",
    },
}


class FusionError(RuntimeError):
    """融合错误，``code`` 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    if isinstance(value, (str,)):
        return [value] if value.strip() else []
    return [value]


def _first(d: dict, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return default


def load_jsonl(path: Path | str) -> list[dict]:
    """读取 UTF-8 JSONL；行号错误显式上报（不跳坏行冒充完整批次）。"""
    p = Path(path)
    if not p.is_file():
        raise FusionError("batch_file_missing", f"批次文件不存在: {p.name}", {"file": p.name})
    rows: list[dict] = []
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FusionError("batch_file_unreadable", f"批次文件不可读: {p.name}: {exc}", {"file": p.name}) from exc
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise FusionError(
                "batch_line_invalid", f"JSONL 第 {lineno} 行解析失败: {exc}", {"line": lineno}
            ) from exc
        if not isinstance(row, dict):
            raise FusionError("batch_line_invalid", f"JSONL 第 {lineno} 行不是对象", {"line": lineno})
        rows.append(row)
    return rows


def validate_manifest(manifest: dict, base_dir: Path | str) -> dict:
    """校验批次 manifest：文件行数与 SHA-256 逐项核对（缺字段即未发布）。

    兼容两种形态：``files`` 为列表（条目 path/sha256/lines）或字典
    （path → {sha256, lines, ...}，A/B 首批已发布批次的实际形态）；
    ``status`` 缺失时以 ``complete`` 为真兜底。返回 {ok, errors, files}。
    """
    base = Path(base_dir)
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return {"ok": False, "errors": ["manifest 不是对象"], "files": []}
    if not str(manifest.get("batch_id") or ""):
        errors.append("manifest 缺少 batch_id，未发布")
    status = str(manifest.get("status") or "")
    if status not in ("published", "complete", "completed", ""):
        errors.append(f"manifest 状态未发布: {status!r}")
    elif status == "" and not manifest.get("complete"):
        errors.append("manifest 缺少 status 且 complete 未置真，未发布")
    files_in = manifest.get("files")
    entries: list[tuple[str, dict]] = []
    if isinstance(files_in, list) and files_in:
        for entry in files_in:
            if isinstance(entry, dict):
                rel0 = str(_first(entry, "path", "relative_path", "name", default="") or "")
                entries.append((rel0, entry))
            else:
                errors.append(f"manifest files 条目不是对象: {entry!r}")
    elif isinstance(files_in, dict) and files_in:
        for rel0, entry in sorted(files_in.items()):
            if isinstance(entry, dict):
                entries.append((str(rel0), entry))
            else:
                errors.append(f"manifest files[{rel0!r}] 不是对象: {entry!r}")
    else:
        return {"ok": False, "errors": errors + ["manifest 缺少 files 清单"], "files": []}
    checked: list[dict] = []
    for rel_key, entry in entries:
        rel = str(_first(entry, "path", "relative_path", "name", default="") or rel_key)
        expected_sha = str(_first(entry, "sha256", "hash", default="") or "").strip().lower()
        expected_lines = _first(entry, "lines", "line_count", "rows")
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            errors.append(f"manifest 文件路径不合法: {rel!r}")
            continue
        target = base / rel
        # 行数键兼容 lines/rows（B 校对批次 manifest 用 rows）
        if expected_lines is None:
            expected_lines = _first(entry, "rows", "row_count")
        rec = {"path": rel, "expected_sha256": expected_sha, "expected_lines": expected_lines}
        if not target.is_file():
            errors.append(f"批次文件缺失: {rel}")
            rec["ok"] = False
            checked.append(rec)
            continue
        actual_sha = _sha256_file(target)
        rec["actual_sha256"] = actual_sha
        if expected_sha:
            if not _SHA256_RE.match(expected_sha):
                errors.append(f"{rel} manifest 哈希不合法")
            elif actual_sha != expected_sha:
                errors.append(f"{rel} SHA-256 与 manifest 不一致")
                rec["ok"] = False
        if expected_lines is not None:
            try:
                actual_lines = sum(1 for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip())
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"{rel} 不可读: {exc}")
                actual_lines = None
            rec["actual_lines"] = actual_lines
            if actual_lines != int(expected_lines):
                errors.append(f"{rel} 行数 {actual_lines} 与 manifest {expected_lines} 不一致")
                rec["ok"] = False
        rec.setdefault("ok", True)
        checked.append(rec)
    return {"ok": not errors, "errors": errors, "files": checked}


def normalize_source(raw: dict, lane: str) -> dict:
    """归一来源记录：root_id/source_id/sha256/locator/status/reason 齐全。"""
    if not isinstance(raw, dict):
        raise FusionError("source_invalid", f"来源记录须为对象: {raw!r}")
    source_id = str(_first(raw, "source_id", default="") or "").strip()
    sha256 = str(_first(raw, "sha256", default="") or "").strip().lower()
    locator = _first(raw, "locator")
    if not source_id:
        raise FusionError("source_invalid", "来源缺少 source_id")
    if sha256 and not _SHA256_RE.match(sha256):
        raise FusionError("source_invalid", f"来源 {source_id} sha256 不合法", {"source_id": source_id})
    if locator is None or locator == "" or locator == [] or locator == {}:
        raise FusionError("source_invalid", f"来源 {source_id} 缺少 locator", {"source_id": source_id})
    status = str(_first(raw, "status", default="draft") or "draft")
    reason = raw.get("reason")
    out = {
        "root_id": str(_first(raw, "root_id", default="") or ""),
        "source_id": source_id,
        "sha256": sha256,
        "locator": locator,
        "status": status,
        "reason": reason if isinstance(reason, str) or reason is None else str(reason),
        "lane": lane,
    }
    for extra in ("family", "discipline", "discipline_class", "title_key", "version"):
        if raw.get(extra) is not None:
            out[extra] = raw[extra]
    return out


def _normalize_parameters(raw) -> list[dict]:
    params: list[dict] = []
    if isinstance(raw, dict):
        iterable = [{"key": k, "value": v} for k, v in raw.items()]
    else:
        iterable = [x for x in _as_list(raw) if isinstance(x, dict)]
    for item in iterable:
        key = str(item.get("key") or item.get("name") or "").strip()
        if not key:
            continue
        params.append({
            "key": key,
            "value": item.get("value"),
            "unit": str(item.get("unit") or ""),
            "condition": str(item.get("condition") or ""),
            "status": str(item.get("status") or "pending"),
        })
    return params


def _normalize_steps(raw_card: dict) -> list[str]:
    steps: list[str] = []
    for item in _as_list(raw_card.get("steps")):
        if isinstance(item, dict):
            steps.append(str(item.get("text") or item.get("title") or ""))
        else:
            steps.append(str(item))
    for block in _as_list(raw_card.get("body_blocks")):
        if isinstance(block, dict) and block.get("text"):
            steps.append(str(block["text"]))
    return [s for s in steps if s.strip()]


def _map_review_status(raw: dict) -> str:
    """审核状态映射：verified 仅当有可核查人工记录（reviewer+时间），其余 draft/blocked。"""
    status = str(raw.get("review_status") or raw.get("status") or "").strip().lower()
    if raw.get("lane") == "books" or "capability_id" in raw:
        review = raw.get("review") or {}
        if status == "retired" or review.get("status") == "retired":
            return "blocked"
        if review.get("status") in ("draft_checked", "reviewed") and str(review.get("reviewer") or "").strip() \
                and str(review.get("reviewed_at") or "").strip():
            return "verified"
        return "draft"
    if status in ("verified", "draft", "blocked"):
        return status
    if status in ("candidate", "pending", "reusable", "unreviewed"):
        return "draft"
    if status == "retired":
        return "blocked"
    return "draft"


def normalize_card(raw: dict, *, lane: str, sources_by_id: dict[str, dict]) -> tuple[dict, list[str]]:
    """把新契约卡或书籍旧卡归一为融合卡；证据哈希对不齐记缺口不臆造。

    返回 (card, gaps)。card 含 card_id/topic/discipline/applicability/
    exclusions/steps/checks/parameters/evidence/review_status/lane。
    """
    if not isinstance(raw, dict):
        raise FusionError("card_invalid", f"卡片记录须为对象: {raw!r}")
    gaps: list[str] = []
    legacy = "capability_id" in raw and "card_id" not in raw
    card_id = str(_first(raw, "card_id", "capability_id", default="") or "").strip()
    if not card_id or not _CARD_ID_RE.match(card_id):
        raise FusionError("card_invalid", f"卡片 ID 不合法: {card_id!r}")
    version = str(_first(raw, "version", default="1.0.0") or "1.0.0")
    topic = str(_first(raw, "topic", "process", default="") or "")
    if not topic and raw.get("terms"):
        topic = str((raw.get("terms") or {}).get("canonical") or "")
    discipline = str(_first(raw, "discipline", default="") or "")
    applicability = [str(x) for x in _as_list(_first(raw, "applicability", "requires"))]
    exclusions = [str(x) for x in _as_list(_first(raw, "exclusions", "excludes"))]
    steps = _normalize_steps(raw)
    checks = [str(x.get("text") if isinstance(x, dict) else x) for x in _as_list(raw.get("checks"))]
    parameters = _normalize_parameters(_first(raw, "parameters", "variables"))
    evidence: list[dict] = []
    for ev in _as_list(raw.get("evidence")):
        if not isinstance(ev, dict):
            gaps.append(f"{card_id}: evidence 条目不是对象，已跳过")
            continue
        sid = str(ev.get("source_id") or "").strip()
        if not sid:
            gaps.append(f"{card_id}: evidence 缺少 source_id，已跳过")
            continue
        src = sources_by_id.get(sid)
        locator = ev.get("locator")
        if locator is None:
            locator = {}
            if ev.get("block_id"):
                locator["block_id"] = ev["block_id"]
            if ev.get("page_no") is not None:
                locator["page"] = ev["page_no"]
            if ev.get("chapter"):
                locator["chapter"] = ev["chapter"]
        sha = str(ev.get("sha256") or (src or {}).get("sha256") or "").strip().lower()
        if src is not None and sha and src.get("sha256") and sha != src["sha256"]:
            gaps.append(f"{card_id}: evidence {sid} sha256 与来源不一致")
        if src is None:
            gaps.append(f"{card_id}: evidence 来源 {sid} 不在同批 sources 中")
        evidence.append({
            "root_id": str(ev.get("root_id") or (src or {}).get("root_id") or ""),
            "source_id": sid,
            "sha256": sha,
            "locator": locator,
        })
    if not evidence:
        gaps.append(f"{card_id}: 无证据，保持 draft 且不可 verified")
    card = {
        "card_id": card_id,
        "version": version,
        "topic": topic,
        "discipline": discipline,
        "applicability": applicability,
        "exclusions": exclusions,
        "steps": steps,
        "checks": [c for c in checks if c.strip()],
        "parameters": parameters,
        "evidence": evidence,
        "review_status": _map_review_status({**raw, "lane": lane}) if legacy else _map_review_status(raw),
        "lane": lane,
        "status": str(raw.get("status") or ""),
        "synthetic": bool(raw.get("synthetic", False)),
        "superseded": bool(raw.get("superseded", False)),
    }
    if card["review_status"] == "verified" and not evidence:
        card["review_status"] = "draft"
        gaps.append(f"{card_id}: verified 无证据已降级 draft")
    return card, gaps


def _find_batch_files(batch_dir: Path) -> tuple[Path | None, Path | None]:
    """在批次目录（至多两层）定位 sources.jsonl / cards.jsonl。"""
    for rel_s, rel_c in (("sources.jsonl", "cards.jsonl"),):
        s = batch_dir / rel_s
        c = batch_dir / rel_c
        if s.is_file() or c.is_file():
            return (s if s.is_file() else None, c if c.is_file() else None)
    for depth in (1, 2):
        found_s = found_c = None
        for path in sorted(batch_dir.rglob("sources.jsonl")):
            if len(path.relative_to(batch_dir).parts) <= depth + 1:
                found_s = path
                break
        for path in sorted(batch_dir.rglob("cards.jsonl")):
            if len(path.relative_to(batch_dir).parts) <= depth + 1:
                found_c = path
                break
        if found_s or found_c:
            return found_s, found_c
    return None, None


def detect_aux_layers(batch_dir: Path | str, *, manifest: dict | None = None) -> dict:
    """发现已发布批次中 B 组书籍校对的两类辅助层（只读文件名，不读正文）。

    返回 ``{kind: [相对文件名, ...]}``（kind 取 ``revision``/``pending``），
    无则两类均为空列表。给定 manifest 时只认清单内声明的文件，避免把未发布
    文件误当交换层；不改动 sources/cards 的现有导入行为。
    """
    base = Path(batch_dir)
    declared: set[str] | None = None
    explicit: dict[str, list[str]] = {}
    if manifest is not None:
        if isinstance(manifest.get("files"), (list, dict)):
            files_in = manifest["files"]
            if isinstance(files_in, dict):
                declared = {str(k) for k in files_in}
            else:
                declared = {
                    str(_first(e, "path", "relative_path", "name", default=""))
                    for e in files_in if isinstance(e, dict)
                }
        # B 可在 manifest 用 aux_layers 显式声明层归属，文件名不受约定限制。
        # 形态一：{"revision": "path.jsonl", "pending": [...]}；
        # 形态二：[{"kind": "revision", "path": "..."}, ...]。
        layers_in = manifest.get("aux_layers") or manifest.get("layers")
        if isinstance(layers_in, dict):
            for kind_raw, val in layers_in.items():
                kind = str(kind_raw).strip().lower()
                if kind in AUX_LAYER_FILES:
                    for item in _as_list(val):
                        name = _first(item, "path", "file", "name", default="") if isinstance(item, dict) else item
                        if name:
                            explicit.setdefault(kind, []).append(Path(str(name)).name)
        elif isinstance(layers_in, list):
            for entry in layers_in:
                if not isinstance(entry, dict):
                    continue
                kind = str(_first(entry, "kind", "type", "layer", default="")).strip().lower()
                name = _first(entry, "path", "file", "name", default="")
                if kind in AUX_LAYER_FILES and name:
                    explicit.setdefault(kind, []).append(Path(str(name)).name)
    found: dict[str, list[str]] = {kind: [] for kind in AUX_LAYER_FILES}
    for kind, names in explicit.items():
        for name in names:
            if (base / name).is_file() and name not in found[kind]:
                found[kind].append(name)
    candidates: list[str] = []
    if declared is not None:
        candidates = sorted(declared)
    elif base.is_dir():
        candidates = sorted(p.name for p in base.iterdir() if p.is_file())
    for name in candidates:
        base_name = Path(name).name
        for kind, aliases in AUX_LAYER_FILES.items():
            if base_name in aliases and (base / base_name).is_file() and base_name not in found[kind]:
                found[kind].append(base_name)
    return found


def aux_layer_gate(kind: str) -> dict:
    """返回辅助层的闸门声明（单一事实源）；未知层显式报错。"""
    gate = LAYER_GATES.get(str(kind))
    if gate is None:
        raise FusionError("aux_layer_unknown", f"未知辅助层: {kind!r}", {"kind": kind})
    return dict(gate)


def normalize_aux_row(raw: dict, *, kind: str, lane: str = "books") -> dict:
    """归一一行辅助层记录并附带闸门元数据（不改原文、不臆造结论）。

    修订层的更正文本只保留在 ``distillation_payload``（仅供蒸馏流程），
    不进入正文；待核层的任何文本字段一律转入 ``withheld_fields``，
    ``body_text_allowed`` 恒为 False。
    """
    gate = aux_layer_gate(kind)
    if not isinstance(raw, dict):
        raise FusionError("aux_row_invalid", f"辅助层记录须为对象: {raw!r}")
    out: dict = {
        "kind": kind,
        "lane": lane,
        "source_id": str(raw.get("source_id") or ""),
        "sha256": str(raw.get("sha256") or "").strip().lower(),
        "locator": raw.get("locator") if raw.get("locator") not in (None, "", [], {}) else None,
        "status": str(raw.get("status") or "pending"),
        "reason": str(raw.get("reason") or ""),
        "body_text_allowed": False,
        "distillation_only": gate["distillation_only"],
        "gate_rule": gate["rule"],
    }
    payload: dict = {}
    withheld: dict = {}
    text_keys = ("text", "body", "body_text", "content", "original", "corrected",
                 "corrected_text", "before", "after", "suggestion",
                 "original_fragment", "suggested_fragment", "detail")
    for key in text_keys:
        value = raw.get(key)
        if value in (None, ""):
            continue
        if gate["distillation_only"] and key in (
            "original", "corrected", "corrected_text", "before", "after", "suggestion",
            "original_fragment", "suggested_fragment"
        ):
            payload[key] = value
        else:
            withheld[key] = value
    if payload:
        out["distillation_payload"] = payload
    if withheld:
        out["withheld_fields"] = withheld
        out.setdefault("reason", "")
        out["reason"] = (out["reason"] + "；歧义/待核字段不进正文").strip("；")
    return out


def load_aux_layers(batch_dir: Path | str, *, lane: str = "books",
                    manifest: dict | None = None) -> dict:
    """载入已发布批次的两类辅助层（默认书 lane），返回归一行与闸门声明。

    这是供 B 发布修订层/待核层后启用的扩展点；当前 b1-inventory 无这些
    文件，返回空行，不影响现有 frozen 摘要。行级错误记缺口不整批拒收。
    """
    base = Path(batch_dir)
    found = detect_aux_layers(base, manifest=manifest)
    layers: dict[str, list[dict]] = {"revision": [], "pending": []}
    gaps: list[str] = []
    for kind, names in found.items():
        for name in names:
            for raw in load_jsonl(base / name):
                try:
                    layers[kind].append(normalize_aux_row(raw, kind=kind, lane=lane))
                except FusionError as exc:
                    gaps.append(f"{name} 跳过无效行 [{exc.code}]: {exc}")
    return {
        "format": "tenderblueprint-fusion-aux/1",
        "layers": layers,
        "gates": {kind: aux_layer_gate(kind) for kind in LAYER_GATES},
        "gaps": gaps,
    }


def load_batch(batch_dir: Path | str, *, lane: str, include_aux: bool = False) -> dict:
    """读取一个已发布批次并归一；manifest 校验失败显式报错不静默导入。

    lane 取 history/books。返回 {lane, manifest, validation, sources,
    cards, gaps}；sources/cards 已归一，证据引用在 cards 内保留。
    include_aux=True 时附带 ``aux``（B 校对修订层/待核层，默认不加载，
    不改动现有 frozen 摘要行为）。
    """
    if lane not in LANES:
        raise FusionError("lane_invalid", f"未知 lane: {lane!r}", {"lane": lane})
    base = Path(batch_dir)
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        raise FusionError("batch_not_published", f"批次未发布（缺 manifest.json）: {base.name}", {"dir": str(base)})
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FusionError("batch_not_published", f"manifest 不可读: {exc}") from exc
    validation = validate_manifest(manifest, base)
    if not validation["ok"]:
        raise FusionError(
            "batch_validation_failed",
            f"批次校验失败，拒绝导入（{'; '.join(validation['errors'][:5])}）",
            {"errors": validation["errors"]},
        )
    sources_path, cards_path = _find_batch_files(base)
    aux_files = detect_aux_layers(base, manifest=manifest) if include_aux else {"revision": [], "pending": []}
    if sources_path is None and cards_path is None and not (aux_files["revision"] or aux_files["pending"]):
        raise FusionError("batch_file_missing", "批次缺少 sources.jsonl/cards.jsonl（亦无已声明修订层/待核层）")
    gaps: list[str] = []
    sources: list[dict] = []
    by_id: dict[str, dict] = {}
    if sources_path is not None:
        for raw in load_jsonl(sources_path):
            try:
                src = normalize_source(raw, lane)
            except FusionError as exc:
                # 汇总行等非来源行单列留痕，不整批拒收（任务书：逐件状态单列）。
                gaps.append(f"sources 跳过无效行 [{exc.code}]: {exc}")
                continue
            if src["source_id"] in by_id and by_id[src["source_id"]].get("sha256") != src.get("sha256"):
                raise FusionError(
                    "source_duplicate_conflict",
                    f"来源 {src['source_id']} 同 ID 不同 sha256，拒绝导入",
                    {"source_id": src["source_id"]},
                )
            by_id.setdefault(src["source_id"], src)
            sources.append(src)
    cards: list[dict] = []
    if cards_path is not None:
        for raw in load_jsonl(cards_path):
            try:
                card, card_gaps = normalize_card(raw, lane=lane, sources_by_id=by_id)
            except FusionError as exc:
                gaps.append(f"cards 跳过无效行 [{exc.code}]: {exc}")
                continue
            gaps.extend(card_gaps)
            cards.append(card)
    result = {
        "lane": lane,
        "manifest": manifest,
        "validation": validation,
        "sources": sources,
        "cards": cards,
        "gaps": gaps,
    }
    if include_aux:
        aux = load_aux_layers(base, lane=lane, manifest=manifest)
        result["aux"] = aux
        gaps.extend(aux["gaps"])
    return result


def freeze_holdout(candidates: list[dict], frozen_at: str) -> dict:
    """冻结盲验样本族：每类选 sha 最小者，近重复（同 sha/同族/同标题键）排除。

    candidates: [{source_id, sha256, family, discipline_class, title_key}]。
    discipline_class 取 building_general/renovation/hvac（其他类原样保留）。
    选定与排除清单匿名（仅 source_id/sha256），供 A/B 提炼时排除。
    """
    if not str(frozen_at or "").strip():
        raise FusionError("freeze_invalid", "冻结须给出 frozen_at 时间")
    norm: list[dict] = []
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        sid = str(cand.get("source_id") or "").strip()
        sha = str(cand.get("sha256") or "").strip().lower()
        if not sid or not _SHA256_RE.match(sha):
            continue
        norm.append({
            "source_id": sid,
            "sha256": sha,
            "family": str(cand.get("family") or ""),
            "discipline_class": str(cand.get("discipline_class") or ""),
            "title_key": str(cand.get("title_key") or ""),
        })
    by_class: dict[str, list[dict]] = {}
    for cand in norm:
        by_class.setdefault(cand["discipline_class"] or "(unknown)", []).append(cand)
    holdout: list[dict] = []
    excluded: list[dict] = []
    for cls in sorted(by_class):
        group = sorted(by_class[cls], key=lambda c: c["sha256"])
        chosen = group[0]
        holdout.append({**chosen, "discipline_class": cls})
        for other in group[1:]:
            if other["sha256"] == chosen["sha256"] or (
                chosen["family"] and other["family"] == chosen["family"]
            ) or (chosen["title_key"] and other["title_key"] == chosen["title_key"]):
                excluded.append({**other, "reason": "near_duplicate_of_holdout", "holdout_source_id": chosen["source_id"]})
            else:
                excluded.append({**other, "reason": "not_selected_same_class", "holdout_source_id": chosen["source_id"]})
    return {
        "format": FUSION_FORMAT,
        "kind": "holdout_freeze",
        "frozen_at": str(frozen_at),
        "holdout": sorted(holdout, key=lambda c: c["discipline_class"]),
        "exclusions": sorted(excluded, key=lambda c: c["source_id"]),
        "counts": {"candidates": len(norm), "holdout": len(holdout), "excluded": len(excluded)},
    }


__all__ = [
    "AUX_LAYER_FILES",
    "FUSION_FORMAT",
    "LANES",
    "LAYER_GATES",
    "FusionError",
    "aux_layer_gate",
    "detect_aux_layers",
    "freeze_holdout",
    "load_aux_layers",
    "load_batch",
    "load_jsonl",
    "normalize_aux_row",
    "normalize_card",
    "normalize_source",
    "validate_manifest",
]
