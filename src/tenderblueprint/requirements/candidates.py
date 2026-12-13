"""招标要求候选导入与确定性校验（Phase 2）。

语义抽取由 Agent 完成，本模块只接收结构化候选并做程序可验证的检查：
- 来源、页码、条款位置是否存在
- 候选原文摘录是否出现在已提取的页面文本中
- 分类、适用性、评分分值等结构是否完整
- 重复、版本替代与同条款冲突是否显式登记

默认只校验并写报告；`commit=True` 才写入 data/ 登记。
不会用正则从招标文件直接生成要求。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path

from ..schema import RegistryError, load_registry_data
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    safe_project_path,
    save_state,
    utc_now,
)
from .matrix import MatrixError, _active_requirements

CATEGORIES = {
    "MAND",
    "TPL",
    "REQ",
    "SCORE",
    "DISQ",
    "CONTRACT",
    "FORMAT",
    "MILESTONE",
    "EVIDENCE",
    "OTHER",
}
APPLICABILITY = {"applicable", "not_applicable", "unknown", "conditional"}
EXCERPT_SPLIT = re.compile(r"(?:…|\.\.\.)+")
MIN_EXCERPT_CHARS = 6


class RequirementImportError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _digest(value: str, length: int = 12) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def _normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _candidate_id(source_id: str, category: str, text: str, clause: str) -> str:
    return "cand-" + _digest(f"{source_id}|{category}|{_normalize(text)}|{clause}")


def _req_id(candidate_id: str) -> str:
    # 仅裁掉系统前缀，外部短标识也须保留完整身份。
    return "req-" + (candidate_id.removeprefix("cand-") or candidate_id)


def _evidence_id(source_id: str, locator: dict, excerpt: str) -> str:
    clause = str(locator.get("clause") or "")
    page = str(locator.get("page") or "")
    return "ev-" + _digest(f"{source_id}|{page}|{clause}|{_normalize(excerpt)}")


def _read_json(path: Path, code: str, label: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RequirementImportError(code, f"{label}不存在: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RequirementImportError(code, f"{label}解析失败: {exc}") from exc


def _registry(root: Path, filename: str, schema: str, required: bool = False) -> dict:
    try:
        return load_registry_data(root / "data" / filename, schema, required=required)
    except RegistryError as exc:
        raise RequirementImportError(exc.code, str(exc), exc.details) from exc


def _load_index(root: Path) -> dict | None:
    path = root / "analysis" / "index.json"
    if not path.is_file():
        return None
    data = _read_json(path, "index_invalid", "资料索引 analysis/index.json")
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise RequirementImportError(
            "index_invalid", "资料索引结构无效：缺少 sources 数组"
        )
    return data


def _index_source(index: dict | None, source_id: str) -> dict | None:
    if not index:
        return None
    return next(
        (s for s in index.get("sources", []) if s.get("source_id") == source_id), None
    )


def _read_page_texts(root: Path, source: dict | None) -> dict[int, str]:
    texts: dict[int, str] = {}
    if not source:
        return texts
    for entry in source.get("pages") or []:
        text_path = entry.get("text_path")
        page = entry.get("page")
        if not text_path or not isinstance(page, int):
            continue
        try:
            path = safe_project_path(root, str(text_path))
        except Exception:
            continue
        if not path.is_file():
            continue
        texts[page] = path.read_text(encoding="utf-8", errors="replace")
    return texts


def _excerpt_in(text: str, excerpt: str) -> bool:
    haystack = _normalize(text)
    fragments = [
        part for part in (_normalize(p) for p in EXCERPT_SPLIT.split(excerpt)) if part
    ]
    if not fragments:
        return False
    position = 0
    for fragment in fragments:
        found = haystack.find(fragment, position)
        if found < 0:
            return False
        position = found + len(fragment)
    return True


def _issue(code: str, severity: str, message: str) -> dict:
    return {"code": code, "severity": severity, "message": message}


def _validate_candidate(
    root: Path,
    raw: object,
    index: int,
    default_source: str,
    source_map: dict[str, dict],
    index_sources: dict[str, dict],
    existing_req_ids: set[str],
    existing_by_clause: dict[tuple[str, str], list[dict]],
    allowed_needs_check: bool,
) -> dict:
    issues: list[dict] = []
    warnings: list[dict] = []
    if not isinstance(raw, dict):
        return {
            "candidate_id": f"cand-invalid-{index}",
            "req_id": "",
            "status": "rejected",
            "issues": [_issue("candidate_not_object", "error", "候选必须是 JSON 对象")],
            "warnings": [],
        }

    source_id = str(raw.get("source_id") or default_source or "").strip()
    category = str(raw.get("category") or "").strip().upper()
    text = str(raw.get("text") or "").strip()
    locator_raw = raw.get("locator")
    locator = locator_raw if isinstance(locator_raw, dict) else {}
    clause = str(locator.get("clause") or "").strip()
    excerpt = raw.get("excerpt")
    if excerpt is not None and not isinstance(excerpt, str):
        issues.append(_issue("excerpt_invalid", "error", "excerpt 必须是字符串"))
        excerpt = ""
    else:
        excerpt = excerpt.strip() if isinstance(excerpt, str) else ""
    candidate_id = str(raw.get("candidate_id") or "").strip() or _candidate_id(
        source_id, category, text, clause
    )
    req_id = _req_id(candidate_id)

    def error(code: str, message: str) -> None:
        issues.append(_issue(code, "error", message))

    def warn(code: str, message: str) -> None:
        warnings.append(_issue(code, "warning", message))

    if not source_id:
        error("source_missing", "候选缺少 source_id，且批次没有默认来源")
    elif source_id not in source_map:
        error("source_unknown", f"来源 {source_id} 未在 data/sources.json 登记")
    if category not in CATEGORIES:
        error("category_invalid", f"分类无效: {category or '(空)'}")
    if not text:
        error("text_missing", "候选原文为空")

    mandatory = raw.get("mandatory")
    if not isinstance(mandatory, bool):
        error("mandatory_invalid", "mandatory 必须是布尔值")
    elif category in ("MAND", "DISQ") and not mandatory:
        error("mandatory_conflict", f"{category} 类要求必须标记为强制")

    applicability = str(raw.get("applicability") or "").strip()
    if applicability not in APPLICABILITY:
        error(
            "applicability_invalid",
            f"适用性无效: {applicability or '(空)'}",
        )
    if applicability == "not_applicable" and not str(
        raw.get("applicability_basis") or ""
    ).strip():
        error("not_applicable_without_basis", "标为不适用但缺少 applicability_basis")
    if applicability == "unknown":
        warn("unknown_applicability", "适用性未知，后续 analyze 会作为阻塞项")

    page = locator.get("page")
    if isinstance(page, str) and page.strip().isdigit():
        page = int(page.strip())
    if page is not None:
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            error("page_invalid", "locator.page 必须是正整数")
            page = None

    if page is None and not clause:
        error("locator_missing", "至少需要 locator.page 或 locator.clause")

    source = source_map.get(source_id)
    page_count = None
    if source and isinstance(source.get("page_count"), int):
        page_count = source["page_count"]
    index_source = index_sources.get(source_id)
    if source and index_source and index_source.get("sha256") not in (None, source["sha256"]):
        error("source_index_mismatch", "来源登记与文本索引版本不一致，请重新索引")
    if index_source and isinstance(index_source.get("page_count"), int):
        page_count = page_count or index_source["page_count"]
    if page is not None and page_count is not None and page > page_count:
        error("page_out_of_range", f"页码 {page} 超出来源页数 {page_count}")

    if source and source.get("status") in ("missing", "unparseable"):
        error(
            "source_unusable",
            f"来源 {source_id} 的登记状态为 {source.get('status')}，不能作为证据",
        )

    if isinstance(excerpt, str) and excerpt:
        if len(_normalize(excerpt)) < MIN_EXCERPT_CHARS:
            error(
                "excerpt_too_short",
                f"原文摘录少于 {MIN_EXCERPT_CHARS} 个有效字符，不能作为证据",
            )
    elif not excerpt:
        warn("excerpt_missing", "未提供原文摘录，证据只能标记为待核验")

    max_score = raw.get("max_score")
    if category == "SCORE":
        if isinstance(max_score, bool) or not isinstance(max_score, (int, float)):
            error("max_score_missing", "SCORE 类要求必须提供数值 max_score")
        elif not math.isfinite(float(max_score)) or float(max_score) <= 0:
            error("max_score_invalid", "max_score 必须是大于 0 的有限数")

    evidence_id = ""
    if source_id and source and not any(i["severity"] == "error" for i in issues):
        evidence_id = _evidence_id(
            source_id,
            {"page": page, "clause": clause},
            excerpt,
        )
        texts = _read_page_texts(root, index_source)
        if excerpt:
            if not texts:
                warn(
                    "excerpt_unverifiable",
                    "来源没有可读文本层或缺少分析索引，摘录未做字面校验",
                )
            else:
                haystack = texts.get(page, "") if page is not None else "\n".join(
                    texts[key] for key in sorted(texts)
                )
                if not haystack.strip():
                    warn(
                        "excerpt_unverifiable",
                        f"第 {page} 页没有可读文本，摘录未做字面校验",
                    )
                elif not _excerpt_in(haystack, excerpt):
                    error(
                        "excerpt_not_found",
                        f"摘录未在第 {page} 页原文中找到" if page is not None else "摘录未在来源原文中找到",
                    )
        if req_id in existing_req_ids:
            warn("duplicate_existing", f"要求 {req_id} 已存在，核对原始候选后保留审核记录")

    supersedes = str(raw.get("supersedes") or "").strip()
    if supersedes == req_id:
        error("supersedes_self", "要求禁止替代自身")
    elif supersedes and supersedes not in existing_req_ids:
        error("supersedes_unknown", f"supersedes 指向不存在的要求 {supersedes}")

    if clause and source_id:
        previous = existing_by_clause.get((source_id, clause)) or []
        conflict = [
            item
            for item in previous
            if item.get("req_id") != req_id
            and _normalize(str(item.get("text") or "")) != _normalize(text)
        ]
        if conflict:
            warn(
                "clause_text_conflict",
                f"同来源条款 {clause} 已有不同文本，提交时将登记开放冲突",
            )

    status = "rejected" if any(i["severity"] == "error" for i in issues) else (
        "needs_check" if warnings and any(
            w["code"] in ("excerpt_missing", "excerpt_unverifiable") for w in warnings
        ) else "verified"
    )
    return {
        "candidate_id": candidate_id,
        "req_id": req_id,
        "source_id": source_id,
        "category": category,
        "text": text,
        "mandatory": mandatory,
        "applicability": applicability,
        "applicability_basis": str(raw.get("applicability_basis") or ""),
        "priority_basis": str(raw.get("priority_basis") or ""),
        "locator": {
            **locator,
            **({"page": page} if page is not None else {}),
        },
        "excerpt": excerpt,
        "evidence_id": evidence_id,
        "target_section": str(raw.get("target_section") or ""),
        "max_score": max_score if category == "SCORE" else raw.get("max_score"),
        "scoring_method": str(raw.get("scoring_method") or ""),
        "version": str(raw.get("version") or "1"),
        "supersedes": supersedes,
        "notes": str(raw.get("notes") or ""),
        "status": status,
        "issues": issues,
        "warnings": warnings,
        "allowed_needs_check": allowed_needs_check,
    }


def _merge_by_id(items: list[dict], new_items: list[dict], key: str) -> list[dict]:
    merged = {str(item.get(key)): item for item in items}
    for item in new_items:
        merged[str(item.get(key))] = item
    return [merged[k] for k in sorted(merged)]


def _check_candidate_versions(
    results: list[dict], requirements: list[dict], registered: list[dict]
) -> None:
    """提交前检查身份和版本。只有全新要求可追加到有效版本的链尾。"""
    prior = {c.get("candidate_id"): c for c in registered}
    existing = {r["req_id"]: r for r in requirements}
    if len(existing) != len(requirements) or len(prior) != len(registered):
        raise RequirementImportError("duplicate_registry_id", "已有候选或要求登记包含重复 ID")
    try:
        _active_requirements(requirements)
    except MatrixError as exc:
        raise RequirementImportError(exc.code, str(exc)) from exc
    # 排除每次校验生成的字段，其他候选输入（包括原始摘录与定位）均参与比对。
    generated = {"status", "warnings", "issues", "allowed_needs_check", "evidence_id"}
    claimed: set[str] = set()
    for result in results:
        if result["status"] == "rejected":
            continue
        cid, rid = result["candidate_id"], result["req_id"]
        previous = prior.get(cid)
        target = result["supersedes"]
        if previous is not None and any(
            value != previous.get(key) for key, value in result.items() if key not in generated
        ):
            issue = _issue("candidate_identity_conflict", "error", f"候选 {cid} 与已登记内容不一致")
        elif rid in existing:
            if previous is not None and existing[rid].get("supersedes", "") == target:
                result["already_applied"] = True
                continue
            issue = _issue("requirement_identity_conflict", "error", f"要求 {rid} 已被其他记录占用")
        elif target and (
            target in claimed or existing[target].get("superseded_by")
            or existing[target].get("deleted_by_addendum")
        ):
            issue = _issue("supersedes_inactive", "error", f"要求 {target} 已失效或被重复替代")
        else:
            if target:
                claimed.add(target)
            continue
        result["issues"].append(issue)
        result["status"] = "rejected"


def _merge_evidence(items: list[dict], new_items: list[dict]) -> list[dict]:
    """已有证据属于审核记录。相同 ID 重导只补缺项，保留原审核状态、备注和版本。"""
    known = {e["evidence_id"] for e in items}
    additions = {e["evidence_id"]: e for e in new_items if e["evidence_id"] not in known}
    return sorted([*items, *additions.values()], key=lambda item: item["evidence_id"])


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


def _conflict_for(
    candidate: dict, previous: list[dict], now: str
) -> dict | None:
    source_id = candidate["source_id"]
    clause = str(candidate["locator"].get("clause") or "")
    if not clause:
        return None
    different = [
        item
        for item in previous
        if item.get("req_id") != candidate["req_id"]
        and _normalize(str(item.get("text") or ""))
        != _normalize(candidate["text"])
    ]
    if not different:
        return None
    ids = sorted([candidate["req_id"], *[str(i.get("req_id")) for i in different]])
    conflict_id = "cf-" + _digest(f"{source_id}|{clause}|{'|'.join(ids)}")
    return {
        "conflict_id": conflict_id,
        "topic": f"{source_id} 条款 {clause} 文本不一致",
        "kind": "source_precedence",
        "description": "候选导入时发现同来源同条款存在不同原文，需核对以哪一版为准。",
        "source_ids": [source_id],
        "evidence_ids": [candidate.get("evidence_id")],
        "requirement_ids": ids,
        "severity": "P1",
        "status": "open",
        "created_at": now,
    }


def import_requirements(
    project_dir: Path,
    candidates_path: Path,
    *,
    commit: bool = False,
    allow_needs_check: bool = False,
) -> dict:
    root = project_dir.expanduser().resolve()
    batch_path = candidates_path.expanduser().resolve()
    batch_doc = _read_json(batch_path, "candidates_unreadable", "候选文件")
    if isinstance(batch_doc, list):
        raw_candidates = batch_doc
        default_source = ""
        batch_name = batch_path.stem
    elif isinstance(batch_doc, dict):
        raw_candidates = batch_doc.get("candidates")
        default_source = str(batch_doc.get("source_id") or "")
        batch_name = str(batch_doc.get("batch") or batch_path.stem)
    else:
        raise RequirementImportError(
            "candidates_invalid", "候选文件必须是数组或包含 candidates 数组的对象"
        )
    if not isinstance(raw_candidates, list) or not raw_candidates:
        raise RequirementImportError("candidates_empty", "候选文件没有候选条目")

    with ProjectLock(root, purpose="req-import"):
        state = load_state(root)
        sources = _registry(root, "sources.json", "source", required=True)
        requirements = _registry(root, "requirements.json", "requirement")
        evidence = _registry(root, "evidence.json", "evidence")
        conflicts = _registry(root, "conflicts.json", "conflict")
        index = _load_index(root)
        source_map = {
            str(item.get("source_id")): item for item in sources["items"]
        }
        index_sources = {
            str(item.get("source_id")): item
            for item in (index or {}).get("sources", [])
            if item.get("source_id")
        }
        existing_reqs = requirements["items"]
        existing_req_ids = {str(r.get("req_id")) for r in existing_reqs}
        existing_by_clause: dict[tuple[str, str], list[dict]] = {}
        for item in existing_reqs:
            sid = str(item.get("source_id") or "")
            loc = item.get("locator") or {}
            clause = str(loc.get("clause") or "") if isinstance(loc, dict) else ""
            if sid and clause:
                existing_by_clause.setdefault((sid, clause), []).append(item)

        seen_candidate_ids: set[str] = set()
        seen_req_ids: set[str] = set()
        results: list[dict] = []
        for position, raw in enumerate(raw_candidates, 1):
            result = _validate_candidate(
                root,
                raw,
                position,
                default_source,
                source_map,
                index_sources,
                existing_req_ids,
                existing_by_clause,
                allow_needs_check,
            )
            cid = result["candidate_id"]
            rid = result["req_id"]
            if cid in seen_candidate_ids or rid in seen_req_ids:
                result["issues"].append(
                    _issue(
                        "duplicate_candidate",
                        "error",
                        f"批次内重复候选: {cid} / {rid}",
                    )
                )
                result["status"] = "rejected"
            seen_candidate_ids.add(cid)
            seen_req_ids.add(rid)
            results.append(result)

        registered = _load_existing_candidates(root)
        _check_candidate_versions(results, existing_reqs, registered)
        counts = {
            "total": len(results),
            "verified": sum(1 for r in results if r["status"] == "verified"),
            "needs_check": sum(1 for r in results if r["status"] == "needs_check"),
            "rejected": sum(1 for r in results if r["status"] == "rejected"),
        }
        promotable = [
            r
            for r in results
            if r["status"] == "verified"
            or (allow_needs_check and r["status"] == "needs_check")
        ]
        errors = [
            {"candidate_id": r["candidate_id"], **issue}
            for r in results
            for issue in r["issues"]
            if issue["severity"] == "error"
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
            "candidates": results,
            "issues": errors,
            "artifacts": [],
        }
        report_path = root / "analysis" / "requirement-import.json"
        atomic_write_json(report_path, report)
        if not commit:
            report["artifacts"] = ["analysis/requirement-import.json"]
            return report
        if errors:
            raise RequirementImportError(
                "candidates_rejected",
                f"{len(errors)} 项候选校验失败，未写入登记",
                {"report": str(report_path).replace("\\", "/"), "issues": errors},
            )
        if not promotable:
            raise RequirementImportError(
                "no_verified_candidates",
                "没有通过校验的候选；扫描件请人工核对后使用 --allow-needs-check",
                {"report": str(report_path).replace("\\", "/")},
            )

        # 原有 imported 口径包含已接受的幂等重放；重放只更新审计报告。
        report["imported"] = len(promotable)
        promotable = [r for r in promotable if not r.get("already_applied")]
        if not promotable:
            report.update(committed=True, artifacts=["analysis/requirement-import.json"])
            atomic_write_json(report_path, report)
            return report
        now = utc_now()
        new_evidence: list[dict] = []
        new_requirements: list[dict] = []
        new_conflicts: list[dict] = []
        for result in promotable:
            locator = result["locator"] or {}
            if result["evidence_id"]:
                new_evidence.append(
                    {
                        "evidence_id": result["evidence_id"],
                        "source_id": result["source_id"],
                        "source_sha256": source_map[result["source_id"]]["sha256"],
                        "locator": locator,
                        "excerpt": result["excerpt"],
                        "confidence": 1.0 if result["status"] == "verified" else 0.5,
                        "review_status": (
                            "verified"
                            if result["status"] == "verified"
                            else "needs_check"
                        ),
                        "notes": "req-import 生成；摘录已做字面校验"
                        if result["status"] == "verified"
                        else "req-import 生成；摘录未做字面校验",
                    }
                )
            record = {
                "req_id": result["req_id"],
                "text": result["text"],
                "category": result["category"],
                "mandatory": bool(result["mandatory"]),
                "applicability": result["applicability"],
                "evidence_ids": [result["evidence_id"]] if result["evidence_id"] else [],
                "target_section": result["target_section"],
                "applicability_basis": result["applicability_basis"],
                "priority_basis": result["priority_basis"],
                "source_id": result["source_id"],
                "locator": locator,
                "version": result["version"],
                "import_batch": batch_name,
                "imported_at": now,
                "status": "open",
            }
            if result["supersedes"]:
                record["supersedes"] = result["supersedes"]
            if result["max_score"] is not None:
                record["max_score"] = result["max_score"]
                record["scoring_method"] = result["scoring_method"]
            if result["notes"]:
                record["notes"] = result["notes"]
            new_requirements.append(record)

        by_req_id = {str(r.get("req_id")): r for r in new_requirements}
        for result in promotable:
            target_id = result["supersedes"]
            if not target_id:
                continue
            target = by_req_id.get(target_id) or next(
                (r for r in existing_reqs if r.get("req_id") == target_id), None
            )
            if target is not None:
                target["superseded_by"] = result["req_id"]
                target["superseded_at"] = now
                if target not in new_requirements:
                    new_requirements.append(target)

        for position, result in enumerate(promotable):
            clause = str(result["locator"].get("clause") or "")
            peers = [
                other
                for index, other in enumerate(promotable)
                if index != position
                and other["source_id"] == result["source_id"]
                and str(other["locator"].get("clause") or "") == clause
                and _normalize(other["text"]) != _normalize(result["text"])
            ]
            if clause and peers:
                conflict = _conflict_for(result, peers, now)
                if conflict:
                    new_conflicts.append(conflict)

        for result in promotable:
            conflict = _conflict_for(
                result,
                existing_by_clause.get(
                    (result["source_id"], str(result["locator"].get("clause") or "")),
                    [],
                ),
                now,
            )
            if conflict:
                new_conflicts.append(conflict)

        all_requirements = _merge_by_id(
            existing_reqs, new_requirements, "req_id"
        )
        all_evidence = _merge_evidence(evidence["items"], new_evidence)
        all_conflicts = _merge_conflicts(conflicts["items"], new_conflicts)
        registry = _merge_by_id(
            registered, [r for r in results if not r.get("already_applied")], "candidate_id"
        )

        atomic_write_json(root / "data" / "requirements.json", all_requirements)
        atomic_write_json(root / "data" / "evidence.json", all_evidence)
        atomic_write_json(root / "data" / "conflicts.json", all_conflicts)
        atomic_write_json(root / "data" / "requirement_candidates.json", registry)

        report["committed"] = True
        report["artifacts"] = [
            "analysis/requirement-import.json",
            "data/requirement_candidates.json",
            "data/requirements.json",
            "data/evidence.json",
            "data/conflicts.json",
        ]
        atomic_write_json(report_path, report)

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
        existing_artifacts = {
            a.get("artifact_id"): a for a in stage.get("artifacts", [])
        }
        existing_artifacts["requirement-import"] = {
            "artifact_id": "requirement-import",
            "path": "analysis/requirement-import.json",
        }
        existing_artifacts["requirement-candidates"] = {
            "artifact_id": "requirement-candidates",
            "path": "data/requirement_candidates.json",
        }
        stage["artifacts"] = [existing_artifacts[k] for k in sorted(existing_artifacts)]
        if state.get("status") == "draft":
            state["status"] = "in_progress"
        save_state(root, state)
        return report


def _load_existing_candidates(root: Path) -> list[dict]:
    path = root / "data" / "requirement_candidates.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RequirementImportError(
            "candidate_registry_invalid",
            f"候选登记解析失败: {exc}",
        ) from exc
    if not isinstance(data, list):
        raise RequirementImportError(
            "candidate_registry_invalid", "候选登记必须是数组"
        )
    if any(not isinstance(item, dict) or not isinstance(item.get("candidate_id"), str) for item in data):
        raise RequirementImportError("candidate_registry_invalid", "候选登记缺少有效标识")
    return data
