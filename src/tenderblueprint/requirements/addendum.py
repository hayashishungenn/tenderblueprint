"""补遗/答疑条目确定性校验（T09/A11）。

语义判断由 Agent 完成，本模块只接收结构化补遗条目并做程序可验证的检查：
- 来源登记、页码范围、原文摘录字面存在
- 目标要求存在、动作合法（replace/add/delete）
- replace 必须提供 new_text，旧要求标记 superseded_by
- delete 不静默删除：保留记录并标 missing_source，同时登记开放冲突与审计

明确边界（`not_implemented`，不伪造抽取结果）：
- 不从 PDF 自动生成补遗条目，不绑定任何模型 API，不用正则扫描招标文件
- 不抽取跨页表格结构与合并单元格；跨页/合并单元格条目只能由 Agent 提供
  合成 JSON，摘录按页码范围拼接文本层做字面校验，并标 needs_check 待人工核对
- 不做 OCR；来源无文本层时摘录只能标 needs_check

默认只校验并写 `analysis/addendum-report.json`；`commit=True` 才写入 data/ 登记。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from contextlib import nullcontext
from pathlib import Path

from ..schema import RegistryError, load_registry_data
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)
from .candidates import (
    APPLICABILITY,
    CATEGORIES,
    MIN_EXCERPT_CHARS,
    RequirementImportError,
    _digest,
    _excerpt_in,
    _issue,
    _load_index,
    _merge_evidence,
    _normalize,
    _read_page_texts,
)

ACTIONS = {"replace", "add", "delete"}
PENDING_REL = "analysis/effective-diff-pending.json"
NOT_IMPLEMENTED = [
    "pdf_auto_addendum_extraction",
    "cross_page_table_structure_extraction",
    "merged_cell_structure_extraction",
    "ocr_addendum_extraction",
]


class AddendumError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _reg(root: Path, filename: str, schema: str, required: bool = False) -> dict:
    try:
        return load_registry_data(root / "data" / filename, schema, required=required)
    except RegistryError as exc:
        raise AddendumError(exc.code, str(exc), exc.details) from exc


def _coerce_page(value: object) -> tuple[int | None, bool]:
    """返回 (页码, 是否非法)。数字字符串按整数接受，布尔值拒绝。"""
    if value is None:
        return None, False
    if isinstance(value, str) and value.strip().isdecimal() and len(value.strip()) <= 12:
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None, True
    return value, False


def _parse_locator(raw: dict) -> dict:
    """统一顶层和嵌套页码；单页、区间起点及连续页列表的首项必须相同。"""
    loc_raw = raw.get("locator")
    locator: dict = dict(loc_raw) if isinstance(loc_raw, dict) else {}
    for key in ("clause", "printed_page"):
        if key not in locator and raw.get(key) is not None:
            locator[key] = raw[key]
    starts: set[int] = set()
    ends: set[int] = set()

    def parse(value: object) -> int:
        page, invalid = _coerce_page(value)
        if invalid or page is None:
            raise ValueError("page_invalid")
        return page

    for group in (raw, locator):
        for field in ("page", "page_start", "start_page"):
            if group.get(field) is not None:
                starts.add(parse(group[field]))
        for field in ("page_end", "end_page"):
            if group.get(field) is not None:
                ends.add(parse(group[field]))
        pages = group.get("pages")
        if pages is not None:
            if not isinstance(pages, list) or not pages:
                raise ValueError("page_invalid")
            values = [parse(p) for p in pages]
            if any(p != values[0] + i for i, p in enumerate(values)):
                raise ValueError("page_range_invalid")
            starts.add(values[0])
            ends.add(values[-1])
    for key in ("page", "page_start", "start_page", "page_end", "end_page", "pages"):
        locator.pop(key, None)
    if len(starts) > 1 or len(ends) > 1:
        raise ValueError("page_conflict")
    if ends and (not starts or min(ends) < min(starts)):
        raise ValueError("page_range_invalid")
    if starts:
        locator["page"] = min(starts)
    if ends:
        locator.update(page_start=min(starts), page_end=min(ends))
    return locator


def _cross_page(locator: dict, raw: dict) -> bool:
    flags = [
        raw.get("cross_page"),
        raw.get("table_cross_page"),
        raw.get("crosses_pages"),
        locator.get("cross_page"),
        locator.get("table_cross_page"),
    ]
    if any(flag is True for flag in flags):
        return True
    pages = locator.get("pages")
    if isinstance(pages, list) and len(pages) > 1:
        return True
    start, _ = _coerce_page(locator.get("page_start") or locator.get("start_page"))
    end, _ = _coerce_page(locator.get("page_end") or locator.get("end_page"))
    return bool(start and end and end > start)


def _merged_cells(locator: dict, raw: dict) -> bool:
    return bool(
        raw.get("merged_cells") is True or locator.get("merged_cells") is True
    )


def _bump_version(version: object) -> str:
    text = str(version or "1")
    if text.isdigit():
        return str(int(text) + 1)
    match = re.search(r"(\d+)$", text)
    if match:
        return text[: match.start()] + str(int(match.group(1)) + 1)
    return f"{text}.1"


def _addendum_id(source_id: str, action: str, target: str, excerpt: str, new_text: str) -> str:
    return "add-" + _digest(
        f"{source_id}|{action}|{target}|{_normalize(excerpt)}|{_normalize(new_text)}"
    )


def _new_req_id(source_id: str, action: str, target: str, new_text: str, excerpt: str) -> str:
    return "req-add-" + _digest(
        f"{source_id}|{action}|{target}|{_normalize(new_text)}|{_normalize(excerpt)}"
    )


def _evidence_id(source_id: str, page: int | None, clause: str, excerpt: str,
                 page_end: int | None = None) -> str:
    location = f"{page}-{page_end}" if page_end and page_end != page else str(page)
    return "ev-add-" + _digest(f"{source_id}|{location}|{clause}|{_normalize(excerpt)}")


def _validate_entry(
    root: Path,
    raw: object,
    position: int,
    default_source: str,
    source_map: dict[str, dict],
    index_sources: dict[str, dict],
    known_reqs: dict[str, dict],
) -> dict:
    issues: list[dict] = []
    warnings: list[dict] = []

    def error(code: str, message: str) -> None:
        issues.append(_issue(code, "error", message))

    def warn(code: str, message: str) -> None:
        warnings.append(_issue(code, "warning", message))

    if not isinstance(raw, dict):
        return {
            "addendum_id": f"add-invalid-{position}",
            "index": position,
            "action": "",
            "status": "rejected",
            "source_id": "",
            "target_req_id": "",
            "supersedes": "",
            "new_req_id": "",
            "new_text": "",
            "locator": {},
            "excerpt": "",
            "evidence_id": "",
            "category": "",
            "mandatory": None,
            "applicability": "",
            "target_section": "",
            "version": "",
            "excerpt_verified": False,
            "cross_page": False,
            "merged_cells": False,
            "table_boundary": "not_applicable",
            "issues": [_issue("addendum_not_object", "error", "补遗条目必须是 JSON 对象")],
            "warnings": [],
        }

    action = str(raw.get("action") or "").strip().lower()
    if action not in ACTIONS:
        error("action_invalid", f"动作无效: {action or '(空)'}，仅支持 replace/add/delete")

    source_id = str(raw.get("source_id") or default_source or "").strip()
    if not source_id:
        error("source_missing", "补遗条目缺少 source_id")
    elif source_id not in source_map:
        error("source_unknown", f"来源 {source_id} 未在 data/sources.json 登记")

    source = source_map.get(source_id)
    if source and source.get("status") in ("missing", "unparseable"):
        error(
            "source_unusable",
            f"来源 {source_id} 的登记状态为 {source.get('status')}，不能作为证据",
        )

    target_candidates = {
        str(raw.get(key) or "").strip()
        for key in ("base_requirement_id", "supersedes", "target_requirement_id")
        if str(raw.get(key) or "").strip()
    }
    if len(target_candidates) > 1:
        error("target_conflict", "base_requirement_id 与 supersedes 指向不一致的目标要求")
    target_id = sorted(target_candidates)[0] if target_candidates else ""
    target = known_reqs.get(target_id) if target_id else None
    if action in ("replace", "delete"):
        if not target_id:
            error("target_missing", f"{action} 动作必须提供 base_requirement_id 或 supersedes")
        elif target is None:
            error("target_unknown", f"目标要求 {target_id} 不存在（data/requirements.json 未登记）")
    elif action == "add" and target_id:
        error("target_unexpected_for_add", "add 动作不应指定目标要求；替换已有要求请用 replace")

    new_text_raw = raw.get("new_text")
    if new_text_raw is None and action == "add":
        new_text_raw = raw.get("text")
    if new_text_raw is not None and not isinstance(new_text_raw, str):
        error("new_text_invalid", "new_text 必须是字符串")
        new_text = ""
    else:
        new_text = str(new_text_raw or "").strip()
    if action in ("replace", "add") and not new_text:
        error("new_text_missing", f"{action} 动作必须提供 new_text")
    if action == "delete" and new_text:
        error("delete_with_new_text", "delete 动作不应提供 new_text，新文本请用 replace")
    if (
        action == "replace"
        and target is not None
        and new_text
        and _normalize(new_text) == _normalize(str(target.get("text") or ""))
    ):
        error("replace_unchanged", "replace 的 new_text 与原要求文本相同，不构成替换")

    try:
        locator = _parse_locator(raw)
    except ValueError as exc:
        error(str(exc), "页码必须为正整数，单页、范围与页码列表须一致且连续")
        locator = {}
    page = locator.get("page")
    page_start = locator.get("page_start")
    page_end = locator.get("page_end")
    clause = str(locator.get("clause") or "").strip()
    if page is None and not clause:
        error("locator_missing", "至少需要 locator.page、页码范围或 locator.clause 之一")

    page_count = None
    if source and isinstance(source.get("page_count"), int):
        page_count = source["page_count"]
    index_source = index_sources.get(source_id)
    if source and index_source and index_source.get("sha256") not in (None, source["sha256"]):
        error("source_index_mismatch", "来源登记与文本索引版本不一致，请重新索引")
    if index_source and isinstance(index_source.get("page_count"), int):
        page_count = page_count or index_source["page_count"]
    for candidate_page in (page, page_start, page_end):
        if candidate_page is not None and page_count is not None and candidate_page > page_count:
            error("page_out_of_range", f"页码 {candidate_page} 超出来源页数 {page_count}")
            break

    excerpt_raw = raw.get("excerpt")
    if excerpt_raw is not None and not isinstance(excerpt_raw, str):
        error("excerpt_invalid", "excerpt 必须是字符串")
        excerpt = ""
    else:
        excerpt = str(excerpt_raw or "").strip()
    if not excerpt:
        error("excerpt_missing", "补遗条目必须提供原文摘录 excerpt 以便追溯")
    elif len(_normalize(excerpt)) < MIN_EXCERPT_CHARS:
        error(
            "excerpt_too_short",
            f"原文摘录少于 {MIN_EXCERPT_CHARS} 个有效字符，不能作为证据",
        )

    category = str(raw.get("category") or "").strip().upper()
    if category and category not in CATEGORIES:
        error("category_invalid", f"分类无效: {category}")
    mandatory = raw.get("mandatory")
    if mandatory is not None and not isinstance(mandatory, bool):
        error("mandatory_invalid", "mandatory 必须是布尔值")
        mandatory = None
    applicability = str(raw.get("applicability") or "").strip()
    if applicability and applicability not in APPLICABILITY:
        error("applicability_invalid", f"适用性无效: {applicability}")
    max_score = raw.get("max_score")
    if max_score is not None and (
        isinstance(max_score, bool)
        or not isinstance(max_score, (int, float))
        or not math.isfinite(float(max_score))
        or float(max_score) <= 0
    ):
        error("max_score_invalid", "max_score 必须是大于 0 的有限数")

    cross_page = _cross_page(locator, raw)
    merged = _merged_cells(locator, raw)
    if cross_page:
        warn(
            "cross_page_table_manual_check",
            "跨页表格结构抽取未实现（not_implemented）；仅按页码范围拼接文本层校验摘录，需人工核对表格结构",
        )
    if merged:
        warn(
            "merged_cells_manual_check",
            "合并单元格结构抽取未实现（not_implemented）；需人工核对单元格归属",
        )

    excerpt_verified = False
    if source_id and source and excerpt and not any(
        i["severity"] == "error" for i in issues
    ):
        texts = _read_page_texts(root, index_source)
        if texts:
            if page_start is not None and page_end is not None:
                haystack = "\n".join(
                    texts[p] for p in sorted(texts) if page_start <= p <= page_end
                )
            elif page is not None:
                haystack = texts.get(page, "")
            else:
                haystack = "\n".join(texts[key] for key in sorted(texts))
            if not haystack.strip():
                warn("excerpt_unverifiable", "对应页没有可读文本层，摘录未做字面校验")
            elif _excerpt_in(haystack, excerpt):
                excerpt_verified = True
            else:
                error(
                    "excerpt_not_found",
                    "摘录未在对应页原文中找到"
                    if page is None
                    else f"摘录未在第 {page} 页原文中找到",
                )
        else:
            warn("excerpt_unverifiable", "来源没有可读文本层或缺少分析索引，摘录未做字面校验")

    if action == "delete" and target is not None and target.get("superseded_by"):
        warn(
            "delete_superseded_target",
            f"目标要求 {target_id} 已被 {target.get('superseded_by')} 替代，删除时请确认目标版本",
        )

    addendum_id = (
        str(raw.get("addendum_id") or "").strip()
        or _addendum_id(source_id, action, target_id, excerpt, new_text)
    )
    new_req_id = (
        _new_req_id(source_id, action, target_id, new_text, excerpt)
        if action in ("replace", "add") and new_text
        else ""
    )
    has_error = any(i["severity"] == "error" for i in issues)
    evidence_id = (
        ""
        if has_error
        else _evidence_id(source_id, page, clause, excerpt, page_end)
    )
    needs_check = any(
        w["code"]
        in (
            "excerpt_unverifiable",
            "cross_page_table_manual_check",
            "merged_cells_manual_check",
        )
        for w in warnings
    )
    if clause:
        locator["clause"] = clause

    return {
        "addendum_id": addendum_id,
        "index": position,
        "action": action,
        "status": "rejected" if has_error else ("needs_check" if needs_check else "verified"),
        "source_id": source_id,
        "target_req_id": target_id,
        "base_requirement_id": target_id,
        "supersedes": target_id if action == "replace" else "",
        "new_req_id": new_req_id,
        "new_text": new_text,
        "locator": locator,
        "excerpt": excerpt,
        "evidence_id": evidence_id,
        "category": category,
        "mandatory": mandatory,
        "applicability": applicability,
        "target_section": str(raw.get("target_section") or ""),
        "max_score": max_score,
        "scoring_method": str(raw.get("scoring_method") or ""),
        "version": str(raw.get("version") or ""),
        "excerpt_verified": excerpt_verified,
        "cross_page": cross_page,
        "merged_cells": merged,
        "table_boundary": "not_implemented" if (cross_page or merged) else "not_applicable",
        "issues": issues,
        "warnings": warnings,
    }


def _check_replay(result: dict, known: dict[str, dict]) -> None:
    """仅允许原操作幂等重放，禁止从已替代或已删除的版本分叉。"""
    if result["status"] == "rejected":
        return
    target = known.get(result["target_req_id"], {})
    prior = known.get(result["new_req_id"])
    if prior is not None:
        same = (
            prior.get("addendum_id") == result["addendum_id"]
            and result["evidence_id"] in prior.get("evidence_ids", [])
            and prior.get("text") == result["new_text"]
            and prior.get("supersedes", "") == result["target_req_id"]
            and (not target or target.get("superseded_by") == result["new_req_id"])
            and all(
                result[k] in (None, "") or result[k] == prior.get(k)
                for k in ("mandatory", "category", "applicability", "target_section",
                          "max_score", "scoring_method")
            )
        )
    elif result["action"] == "delete" and target.get("deleted_by_addendum"):
        same = (target["deleted_by_addendum"] == result["addendum_id"]
                and result["evidence_id"] in target.get("evidence_ids", []))
    elif target.get("superseded_by") or target.get("deleted_by_addendum"):
        same = False
    else:
        return
    if same:
        result["already_applied"] = True
    else:
        result["status"] = "rejected"
        result["issues"].append(_issue(
            "addendum_version_conflict", "error", "目标已失效或与已登记补遗冲突，请核对当前版本"
        ))


def _merge_conflicts(items: list[dict], new_items: list[dict]) -> list[dict]:
    merged = {str(item.get("conflict_id")): dict(item) for item in items}
    for item in new_items:
        cid = str(item.get("conflict_id"))
        previous = merged.get(cid)
        if previous and previous.get("status") in ("resolved", "accepted"):
            for key in ("status", "resolution", "resolved_by", "resolved_at"):
                if key in previous:
                    item[key] = previous[key]
        merged[cid] = item
    return [merged[k] for k in sorted(merged)]


def _replay_lock(root: Path, purpose: str, held: ProjectLock | None):
    """独立调用时获取锁，批次重放时共享外层已持有的同一项目锁。"""
    if held is None:
        return ProjectLock(root, purpose=purpose)
    if held.root != root or not held._acquired:
        raise AddendumError("invalid_replay_lock", "补遗操作须持有当前项目锁")
    return nullcontext(held)


def apply_addendums(
    project_dir: Path,
    addendum_path: Path,
    *,
    commit: bool = False,
    allow_needs_check: bool = False,
) -> dict:
    """校验 Agent 提供的补遗条目 JSON；commit 时才写入登记。

    输入格式：数组，或含 `addendums`/`entries`/`items` 数组的对象
    （可带批次级 `source_id` 默认来源与 `batch` 名称）。
    """
    return _apply_addendums(
        project_dir, addendum_path, commit=commit, allow_needs_check=allow_needs_check,
        expected_sha256=None, _lock=None,
    )


def _apply_addendums(
    project_dir: Path,
    addendum_path: Path,
    *,
    commit: bool,
    allow_needs_check: bool,
    expected_sha256: str | None,
    _lock: ProjectLock | None,
) -> dict:
    root = project_dir.expanduser().resolve()
    batch_path = addendum_path.expanduser().resolve()
    try:
        # 核对和解析共用同一份字节，防止两次读取之间批次被替换。
        raw = batch_path.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise AddendumError("addendum_changed", "补遗批次文件已变更，请驳回并重新备审")
        doc = json.loads(raw.decode("utf-8"))
    except OSError as exc:
        raise AddendumError("addendum_unreadable", "补遗文件缺失或无法读取") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AddendumError("addendum_unreadable", f"补遗文件解析失败: {exc}") from exc

    if isinstance(doc, list):
        raw_entries = doc
        default_source = ""
        batch_name = batch_path.stem
    elif isinstance(doc, dict):
        raw_entries = None
        for key in ("addendums", "entries", "items"):
            if isinstance(doc.get(key), list):
                raw_entries = doc[key]
                break
        default_source = str(doc.get("source_id") or "")
        batch_name = str(doc.get("batch") or batch_path.stem)
    else:
        raw_entries = None
        default_source = ""
        batch_name = batch_path.stem
    if raw_entries is None:
        raise AddendumError(
            "addendums_invalid", "补遗文件必须是数组或包含 addendums/entries 数组的对象"
        )
    if not raw_entries:
        raise AddendumError("addendums_empty", "补遗文件没有条目")

    with _replay_lock(root, "addendum-check", _lock):
        pending = root / PENDING_REL
        if commit and (pending.exists() or pending.is_symlink()) and (
            _lock is None or expected_sha256 is None
        ):
            raise AddendumError("addendum_pending", "已有待审补遗，请通过核准或驳回处理")
        load_state(root)
        sources = _reg(root, "sources.json", "source", required=True)
        requirements = _reg(root, "requirements.json", "requirement")
        evidence = _reg(root, "evidence.json", "evidence")
        conflicts = _reg(root, "conflicts.json", "conflict")
        try:
            index = _load_index(root)
        except RequirementImportError as exc:
            raise AddendumError(exc.code, str(exc), exc.details) from exc

        source_map = {str(item.get("source_id")): item for item in sources["items"]}
        index_sources = {
            str(item.get("source_id")): item
            for item in (index or {}).get("sources", [])
            if item.get("source_id")
        }
        known_reqs: dict[str, dict] = {
            str(item.get("req_id")): item
            for item in requirements["items"]
            if item.get("req_id")
        }

        seen_addendum_ids: set[str] = set()
        seen_targets: set[str] = set()
        results: list[dict] = []
        for position, raw in enumerate(raw_entries, 1):
            result = _validate_entry(
                root,
                raw,
                position,
                default_source,
                source_map,
                index_sources,
                known_reqs,
            )
            duplicate = False
            if result["addendum_id"] in seen_addendum_ids:
                duplicate = True
            if (
                result["action"] in ("replace", "delete")
                and result["target_req_id"]
                and result["target_req_id"] in seen_targets
            ):
                duplicate = True
            if duplicate:
                result["issues"].append(
                    _issue(
                        "duplicate_addendum",
                        "error",
                        f"批次内重复补遗条目或同一目标重复操作: {result['addendum_id']}",
                    )
                )
                result["status"] = "rejected"
            seen_addendum_ids.add(result["addendum_id"])
            if result["action"] in ("replace", "delete") and result["target_req_id"]:
                seen_targets.add(result["target_req_id"])
            _check_replay(result, known_reqs)
            results.append(result)

            # 批次内版本链：已校验通过的新要求登记为可引用目标，供后续条目替代。
            if (result["new_req_id"] and not result.get("already_applied")
                    and (result["status"] == "verified"
                         or (allow_needs_check and result["status"] == "needs_check"))):
                planned = {
                    "req_id": result["new_req_id"],
                    "text": result["new_text"],
                    "category": result["category"] or "OTHER",
                    "version": result["version"] or "1",
                    "status": "open",
                }
                known_reqs[result["new_req_id"]] = planned

        counts = {
            "total": len(results),
            "verified": sum(1 for r in results if r["status"] == "verified"),
            "needs_check": sum(1 for r in results if r["status"] == "needs_check"),
            "rejected": sum(1 for r in results if r["status"] == "rejected"),
            "replace": sum(1 for r in results if r["action"] == "replace"),
            "add": sum(1 for r in results if r["action"] == "add"),
            "delete": sum(1 for r in results if r["action"] == "delete"),
        }
        promotable = [
            r
            for r in results
            if r["status"] == "verified"
            or (allow_needs_check and r["status"] == "needs_check")
        ]
        errors = [
            {"addendum_id": r["addendum_id"], **issue}
            for r in results
            for issue in r["issues"]
            if issue["severity"] == "error"
        ]
        audit_trail = [
            {
                "addendum_id": r["addendum_id"],
                "action": r["action"],
                "source_id": r["source_id"],
                "target_req_id": r["target_req_id"],
                "new_req_id": r["new_req_id"],
                "status": r["status"],
                "excerpt_verified": r["excerpt_verified"],
                "table_boundary": r["table_boundary"],
            }
            for r in results
        ]
        report = {
            "generated_at": utc_now(),
            "batch": batch_name,
            "file": str(batch_path).replace("\\", "/"),
            "commit_requested": commit,
            "committed": False,
            "allow_needs_check": allow_needs_check,
            "counts": counts,
            "imported": 0,
            "skipped": len(results) - len(promotable),
            "entries": results,
            "issues": errors,
            "audit_trail": audit_trail,
            "not_implemented": NOT_IMPLEMENTED,
            "artifacts": ["analysis/addendum-report.json"],
        }
        report_path = root / "analysis" / "addendum-report.json"
        atomic_write_json(report_path, report)
        if not commit:
            return report
        if errors:
            raise AddendumError(
                "addendums_rejected",
                f"{len(errors)} 项补遗校验失败，未写入登记",
                {"report": str(report_path).replace("\\", "/"), "issues": errors},
            )
        if not promotable:
            raise AddendumError(
                "no_verified_addendums",
                "没有通过校验的补遗条目；跨页/无文本层条目请人工核对后使用 --allow-needs-check 或 allow_needs_check=True",
                {"report": str(report_path).replace("\\", "/")},
            )

        promotable = [r for r in promotable if not r.get("already_applied")]
        if not promotable:
            report.update(committed=True, skipped=len(results))
            atomic_write_json(report_path, report)
            return report

        now = utc_now()
        working: dict[str, dict] = {
            str(item.get("req_id")): dict(item)
            for item in requirements["items"]
            if item.get("req_id")
        }
        new_evidence: list[dict] = []
        new_conflicts: list[dict] = []
        for result in promotable:
            locator = result["locator"] or {}
            evidence_locator: dict = {}
            page_value = locator.get("page") or locator.get("page_start")
            if page_value is not None:
                evidence_locator["page"] = page_value
            if "page_end" in locator:
                evidence_locator.update(page_start=locator["page_start"], page_end=locator["page_end"])
            if locator.get("clause"):
                evidence_locator["clause"] = locator["clause"]
            if locator.get("printed_page") is not None:
                evidence_locator["printed_page"] = locator["printed_page"]
            evidence_id = result["evidence_id"]
            new_evidence.append(
                {
                    "evidence_id": evidence_id,
                    "source_id": result["source_id"],
                    "source_sha256": source_map[result["source_id"]]["sha256"],
                    "locator": evidence_locator,
                    "excerpt": result["excerpt"],
                    "confidence": 1.0 if result["status"] == "verified" else 0.5,
                    "review_status": (
                        "verified" if result["status"] == "verified" else "needs_check"
                    ),
                    "notes": "补遗校验生成；摘录已做字面校验"
                    if result["status"] == "verified"
                    else "补遗校验生成；摘录未做字面校验或跨页表格需人工核对",
                }
            )

            if result["action"] == "delete":
                target = working.get(result["target_req_id"])
                if target is not None:
                    target["status"] = "missing_source"
                    target["deleted_by_addendum"] = result["addendum_id"]
                    target["deleted_at"] = now
                    audit_note = (
                        f"补遗删除（保留审计，未静默删除）: {result['addendum_id']} "
                        f"来源 {result['source_id']} 摘录已登记，待人工确认删除依据"
                    )
                    notes = str(target.get("notes") or "").strip()
                    target["notes"] = f"{notes}\n{audit_note}" if notes else audit_note
                    evidence_ids = set(target.get("evidence_ids") or []) | {evidence_id}
                    target["evidence_ids"] = sorted(evidence_ids)
                    working[result["target_req_id"]] = target
                conflict_id = "cf-add-" + _digest(
                    f"{result['source_id']}|{result['target_req_id']}|"
                    f"{_normalize(result['excerpt'])}|{result['addendum_id']}"
                )
                new_conflicts.append(
                    {
                        "conflict_id": conflict_id,
                        "topic": f"补遗删除要求 {result['target_req_id']}，保留记录待人工确认",
                        "kind": "other",
                        "description": (
                            "补遗 delete 已登记：原要求不静默删除，状态标 missing_source，"
                            "需核对删除依据后另行处置。"
                        ),
                        "source_ids": [result["source_id"]],
                        "evidence_ids": [evidence_id],
                        "requirement_ids": [result["target_req_id"]],
                        "severity": "P1",
                        "status": "open",
                        "created_at": now,
                    }
                )
                continue

            base = working[result["target_req_id"]] if result["action"] == "replace" else {}
            record = dict(base)
            record.update(
                {
                    "req_id": result["new_req_id"],
                    "text": result["new_text"],
                    "category": result["category"] or str(base.get("category") or "OTHER"),
                    "mandatory": (
                        result["mandatory"]
                        if result["mandatory"] is not None
                        else bool(base.get("mandatory", False))
                    ),
                    "applicability": (
                        result["applicability"]
                        or str(base.get("applicability") or "applicable")
                    ),
                    "evidence_ids": sorted(
                        set(record.get("evidence_ids") or []) | {evidence_id}
                    ),
                    "target_section": result["target_section"]
                    or str(base.get("target_section") or ""),
                    "source_id": result["source_id"],
                    "locator": locator,
                    "status": "open",
                    "import_batch": batch_name,
                    "addendum_id": result["addendum_id"],
                    "added_at": now,
                }
            )
            if result["action"] == "replace":
                record["version"] = _bump_version(base.get("version"))
                record["supersedes"] = result["target_req_id"]
            else:
                record["version"] = result["version"] or "1"
                record.pop("supersedes", None)
                record.pop("superseded_by", None)
                record.pop("superseded_at", None)
            if result["max_score"] is not None:
                record["max_score"] = result["max_score"]
                record["scoring_method"] = result["scoring_method"]
            working[result["new_req_id"]] = record

            if result["action"] == "replace":
                old = working.get(result["target_req_id"])
                if old is not None:
                    old["superseded_by"] = result["new_req_id"]
                    old["superseded_at"] = now
                    working[result["target_req_id"]] = old

        all_requirements = [working[key] for key in sorted(working)]
        all_evidence = _merge_evidence(evidence["items"], new_evidence)
        all_conflicts = _merge_conflicts(conflicts["items"], new_conflicts)

        atomic_write_json(root / "data" / "requirements.json", all_requirements)
        atomic_write_json(root / "data" / "evidence.json", all_evidence)
        atomic_write_json(root / "data" / "conflicts.json", all_conflicts)

        report["committed"] = True
        report["imported"] = len(promotable)
        report["skipped"] = len(results) - len(promotable)
        report["entries"] = results
        report["generated_at"] = now
        report["artifacts"] = [
            "analysis/addendum-report.json",
            "data/requirements.json",
            "data/evidence.json",
            "data/conflicts.json",
        ]
        atomic_write_json(report_path, report)

        state = load_state(root)
        stage = state.setdefault("stages", {}).setdefault(
            "analysis",
            {
                "status": "not_started",
                "started_at": None,
                "finished_at": None,
                "artifacts": [],
                "errors": [],
            },
        )
        stage["status"] = "completed"
        stage["started_at"] = stage.get("started_at") or now
        stage["finished_at"] = now
        existing_artifacts = {a.get("artifact_id"): a for a in stage.get("artifacts", [])}
        existing_artifacts["addendum-report"] = {
            "artifact_id": "addendum-report",
            "path": "analysis/addendum-report.json",
        }
        stage["artifacts"] = [existing_artifacts[k] for k in sorted(existing_artifacts)]
        if state.get("status") == "draft":
            state["status"] = "in_progress"
        save_state(root, state)
        return report
