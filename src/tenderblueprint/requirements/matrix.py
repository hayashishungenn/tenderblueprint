"""招标响应矩阵与覆盖诊断（v4.2 R0：区分登记状态与覆盖语义）。

矩阵字段分离：
- response_location：是否有内容块响应位置
- evidence_complete：证据 ID 是否齐全、已登记且全部 review_status == "verified"
- substantive_verified：要求状态是否为 verified
- scoreable：评分项有响应位置、证据完整（同上）且已评分/复核
- covered：要求/评分项的综合覆盖（仅用于汇总，不得单看）

证据审核状态语义（S14 R02）：仅 review_status == "verified" 的证据可支撑覆盖与计分；
rejected / unreviewed / needs_check 与缺 review_status（schema 非必填）均不计入
evidence_complete，按下分列计数：evidence_verified、evidence_unreviewed、
evidence_needs_check、evidence_missing_status、evidence_rejected（登记表全部证据按
evidence_id 去重分列，报告顶层同名键为对应证据 ID 清单）。criteria_without_evidence
保持原语义：evidence_complete 为假的评分项数（含无证据、未登记、未 verified）。

证据来源绑定语义（S22a）：证据须同时通过 review_status 审核且其 source_id 仍在
data/sources.json 登记、来源状态不为 missing/unparseable（与 S20 金标准追溯的
missing_or_unusable 口径一致；status 缺失或 registered/verified 均视为可用）才
计为合格。来源被删除或状态不可用时，引用证据记 evidence_complete=false，并新增
稳定 issue 码 evidence_source_missing（评分项为 criterion_evidence_source_missing），
证据 ID 分列 evidence_source_missing 清单；review_status 分列计数语义不变。
强制项因此不能覆盖，进入 unaddressed。sources.json 同时纳入 input_sha256 绑定，
来源登记变更后旧矩阵哈希失效。

登记文件区分 missing / empty / ok；坏 JSON、错误结构、schema 错误直接失败，
不再静默当作空数据。

页码定位（S14 R06）：行输出 pdf_pages 为关联内容块在 block-page-index 中
的全部页码（升序去重），pdf_page 为其最小页（兼容旧消费者），page_source
仅 blocks / unavailable。无块页索引或块无页码时 pdf_page=None、
pdf_pages=[]、page_source=unavailable；不再按章节起始页（chapter_index）
或评分项 chapter_id 猜测响应页。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path

from ..schema import RegistryError, load_registry_data
from ..workflow.state import ProjectLock, _replace_staged_file, load_state, save_state, utc_now

COVERED_STATUS = {"addressed", "verified"}
CONFLICT_OPEN = {"open", "blocked"}
QUESTION_OPEN = {"open", "asked", "blocked"}
SCOREABLE_STATUS = {"scored", "rechecked"}
# 来源状态不可用口径与 S20 金标准追溯一致：登记缺失、missing、unparseable 均不可用。
SOURCE_UNUSABLE_STATUS = {"missing", "unparseable"}


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class MatrixError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _reg(root: Path, filename: str, schema: str, required: bool = False) -> dict:
    try:
        return load_registry_data(root / "data" / filename, schema, required=required)
    except RegistryError as exc:
        raise MatrixError(exc.code, str(exc), exc.details) from exc


def _active_requirements(records: list[dict]) -> list[dict]:
    """核对替代链的双向引用。仅链尾参与响应与否决项检查。"""
    by_id = {r["req_id"]: r for r in records}
    complete: set[str] = set()
    for req in records:
        rid = req["req_id"]
        parent = req.get("supersedes")
        if parent and (not isinstance(parent, str) or by_id.get(parent, {}).get("superseded_by") != rid):
            raise MatrixError("requirement_chain_invalid", f"要求 {rid} 的前序版本登记不一致")
        path: set[str] = set()
        while rid not in complete:
            if rid in path:
                raise MatrixError("requirement_chain_invalid", f"要求 {rid} 的替代链存在循环")
            path.add(rid)
            child = by_id[rid].get("superseded_by")
            if not child:
                break
            if not isinstance(child, str) or by_id.get(child, {}).get("supersedes") != rid:
                raise MatrixError("requirement_chain_invalid", f"要求 {rid} 的后续版本登记不一致")
            rid = child
        complete.update(path)
    return [item for item in records if not item.get("superseded_by")]


def build_response_matrix(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="analyze"):
        state = load_state(root)
        # S22e P2-4：先完成全部加载/校验与计算，成功后再原子写三件产物；
        # 登记文件损坏时不得先删上一版 response-matrix/coverage。
        req_reg = _reg(root, "requirements.json", "requirement", required=True)
        crit_reg = _reg(root, "criteria.json", "criterion")
        block_reg = _reg(root, "content_blocks.json", "content_block")
        evidence_reg = _reg(root, "evidence.json", "evidence")
        source_reg = _reg(root, "sources.json", "source")
        conflict_reg = _reg(root, "conflicts.json", "conflict")
        question_reg = _reg(root, "open_questions.json", "open_question")
        missing_reg = _reg(root, "missing_data.json", "missing_data")
        boq_reg = _reg(root, "boq_items.json", "boq_item")
        unit_reg = _reg(root, "units.json", "unit")

        requirements = _active_requirements(req_reg["items"])
        criteria = crit_reg["items"]
        blocks = block_reg["items"]
        evidence = evidence_reg["items"]
        sources = source_reg["items"]
        conflicts = conflict_reg["items"]
        questions = question_reg["items"]
        missing = missing_reg["items"]
        boq_items = boq_reg["items"]
        units = unit_reg["items"]
        evidence_ids = {e.get("evidence_id") for e in evidence}
        # 证据审核状态分列（按 evidence_id 去重；同 id 多条取任一未 verified 即不算 verified——
        # 无法保证一致时按最严处理：任一非 verified 阻断整组）
        evidence_status_by_id: dict[str, set] = {}
        source_versions: dict[str, set[str]] = {}
        for source in sources:
            source_versions.setdefault(source["source_id"], set()).add(source["sha256"])
        for entry in evidence:
            eid = entry.get("evidence_id")
            if eid:
                status = entry.get("review_status")
                if status == "verified" and "source_sha256" in entry:
                    digests = source_versions.get(entry["source_id"])
                    if digests and (len(digests) != 1 or entry["source_sha256"] != next(iter(digests))):
                        status = "needs_check"
                evidence_status_by_id.setdefault(str(eid), set()).add(status)
        evidence_unreviewed: list[str] = []
        evidence_needs_check: list[str] = []
        evidence_missing_status: list[str] = []
        evidence_rejected: list[str] = []
        evidence_verified_ids: list[str] = []
        for eid in sorted(evidence_status_by_id):
            statuses = evidence_status_by_id[eid]
            if statuses == {"verified"}:
                evidence_verified_ids.append(eid)
            elif "rejected" in statuses:
                evidence_rejected.append(eid)
            elif "needs_check" in statuses:
                evidence_needs_check.append(eid)
            elif "unreviewed" in statuses:
                evidence_unreviewed.append(eid)
            else:
                evidence_missing_status.append(eid)
        evidence_not_verified = set(
            evidence_unreviewed
            + evidence_needs_check
            + evidence_missing_status
            + evidence_rejected
        )
        # 证据来源绑定（S22a）：source_id -> 登记状态集合（重复登记任一不可用即不可用）；
        # 证据 ID -> 其 source_id 集合（同一 evidence_id 多条时任一来源不可用即不合格）。
        source_status_by_id: dict[str, set] = {}
        for entry in sources:
            sid = entry.get("source_id")
            if sid:
                source_status_by_id.setdefault(str(sid), set()).add(entry.get("status"))

        def _source_usable(source_id: object) -> bool:
            if not source_id:
                return False
            statuses = source_status_by_id.get(str(source_id))
            if not statuses:
                return False
            return not (statuses & SOURCE_UNUSABLE_STATUS)

        evidence_source_by_id: dict[str, set[str]] = {}
        for entry in evidence:
            eid = entry.get("evidence_id")
            if eid:
                evidence_source_by_id.setdefault(str(eid), set()).add(
                    str(entry.get("source_id") or "")
                )
        evidence_source_missing_ids = [
            eid
            for eid in sorted(evidence_source_by_id)
            if any(not _source_usable(sid) for sid in evidence_source_by_id[eid])
        ]
        evidence_source_broken = set(evidence_source_missing_ids)
        # 登记文件缺失/不可读/越界仅提示（warning，不改变既有的登记状态覆盖
        # 语义）；逐条核对所有来源登记路径，同一 source_id 的重复登记不得提前
        # 跳过。已确认的实际文件哈希与登记哈希不一致为 error，再按 source_id
        # 汇总到该来源关联的全部证据并阻断覆盖与评分。
        source_file_missing: list[dict] = []
        source_file_hash_mismatch: list[dict] = []
        for entry in sources:
            sid = entry.get("source_id")
            if not sid:
                continue
            stored_path = str(entry.get("path") or "")
            candidate = Path(stored_path).expanduser() if stored_path else None
            if candidate is None:
                source_file_missing.append(
                    {"source_id": str(sid), "path": stored_path, "reason": "登记缺少 path"}
                )
                continue
            if not candidate.is_absolute():
                candidate = root / candidate
            try:
                resolved = candidate.resolve()
                resolved.relative_to(root)
            except (OSError, RuntimeError, ValueError):
                source_file_missing.append(
                    {
                        "source_id": str(sid),
                        "path": stored_path,
                        "reason": "登记路径解析后越出项目根，不核对文件",
                    }
                )
                continue
            if not resolved.is_file():
                source_file_missing.append(
                    {
                        "source_id": str(sid),
                        "path": stored_path,
                        "reason": "登记文件不存在",
                    }
                )
                continue
            expected_sha = entry.get("sha256")
            if isinstance(expected_sha, str) and expected_sha:
                try:
                    actual_sha = _file_sha256(resolved)
                except OSError:
                    source_file_missing.append(
                        {
                            "source_id": str(sid),
                            "path": stored_path,
                            "reason": "登记文件不可读，无法核对哈希",
                        }
                    )
                    continue
                if actual_sha is not None and actual_sha.lower() != expected_sha.lower():
                    source_file_hash_mismatch.append(
                        {
                            "source_id": str(sid),
                            "path": stored_path,
                            "reason": "登记 sha256 与实际文件不一致",
                            "expected_sha256": expected_sha,
                            "actual_sha256": actual_sha,
                        }
                    )
        mismatch_source_ids = {
            str(item.get("source_id"))
            for item in source_file_hash_mismatch
            if item.get("source_id") is not None
        }
        evidence_source_hash_mismatch_ids = sorted(
            eid
            for eid, sids in evidence_source_by_id.items()
            if sids & mismatch_source_ids
        )
        evidence_source_hash_mismatch = set(evidence_source_hash_mismatch_ids)
        page_sources: list[str] = []
        # 块 -> 全部页码：兼容 pages/pdf_pages 列表、page 单值/列表及同一
        # block_id 多条记录；章节 page-index 不再作为响应页来源（R06）。
        block_page_sets: dict[str, set[int]] = {}
        block_index_path = root / "build" / "document" / "block-page-index.json"
        if block_index_path.exists():
            try:
                block_data = json.loads(block_index_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                block_data = None
            if isinstance(block_data, list):
                page_sources.append("build/document/block-page-index.json")
                for item in block_data:
                    if not isinstance(item, dict) or not item.get("block_id"):
                        continue
                    found: list[int] = []
                    for key in ("pages", "pdf_pages", "page"):
                        value = item.get(key)
                        if isinstance(value, list):
                            found.extend(
                                page
                                for page in value
                                if isinstance(page, int) and not isinstance(page, bool)
                            )
                        elif isinstance(value, int) and not isinstance(value, bool):
                            found.append(value)
                    if found:
                        block_page_sets.setdefault(str(item["block_id"]), set()).update(
                            found
                        )
        block_page_map: dict[str, list[int]] = {
            block_id: sorted(pages) for block_id, pages in block_page_sets.items() if pages
        }

        def block_pages_for(block_ids: list[str]) -> list[int]:
            pages = sorted(
                {page for bid in block_ids for page in block_page_map.get(bid, [])}
            )
            return pages
        # 原要求仍登记在历史中，引用旧版的内容块不会自动覆盖新版。
        req_ids = {r.get("req_id") for r in req_reg["items"]}
        crit_ids = {c.get("criterion_id") for c in criteria}

        issues: list[dict] = []

        def add_issue(code: str, severity: str, message: str, **extra) -> None:
            issues.append({"code": code, "severity": severity, "message": message, **extra})

        if req_reg["status"] == "empty":
            add_issue("requirements_empty", "error", "要求登记为空，不能视为已覆盖")
        if crit_reg["status"] != "ok":
            add_issue(
                "criteria_not_available",
                "warning",
                "评分项登记缺失或为空；只能定性审查，不能输出模拟分",
            )
        if block_reg["status"] == "missing":
            add_issue("content_blocks_missing", "warning", "内容块登记缺失，响应位置全部为空")
        if evidence_reg["status"] != "ok" and (
            requirements or criteria
        ):
            add_issue(
                "evidence_registry_missing",
                "error",
                "证据登记缺失或为空，无法确认证据完整性",
            )
        # 来源文件缺失/不可核对为 warning 级报告提示；已确认的登记哈希与实际
        # 文件哈希不一致为 error，并按 source_id 使关联证据失效并纳入阻断。
        for item in source_file_missing:
            add_issue(
                "source_file_missing",
                "warning",
                f"来源 {item['source_id']} 的登记文件缺失或不可核对: {item['reason']}",
                source_id=item["source_id"],
            )
        for item in source_file_hash_mismatch:
            add_issue(
                "source_file_hash_mismatch",
                "error",
                f"来源 {item['source_id']} 的登记 sha256 与实际文件不一致",
                source_id=item["source_id"],
            )

        req_blocks: dict[str, list[str]] = {}
        crit_blocks: dict[str, list[str]] = {}
        for block in blocks:
            bid = block.get("block_id", "")
            for rid in block.get("requirement_ids") or []:
                req_blocks.setdefault(rid, []).append(bid)
                if rid not in req_ids:
                    add_issue(
                        "orphan_requirement_reference",
                        "error",
                        f"内容块 {bid} 引用了不存在的要求 {rid}",
                        object_id=bid,
                    )
            for cid in block.get("criterion_ids") or []:
                crit_blocks.setdefault(cid, []).append(bid)
                if cid not in crit_ids:
                    add_issue(
                        "orphan_criterion_reference",
                        "error",
                        f"内容块 {bid} 引用了不存在的评分项 {cid}",
                        object_id=bid,
                    )

        def evidence_check(
            ids: list[str],
        ) -> tuple[bool, list[str], list[str], list[str], list[str]]:
            """Return (合格与否, 未登记 ID, 已登记但未 verified 的 ID, 来源缺失/不可用 ID, 来源文件哈希不符 ID)。

            只有全部引用证据均已登记、review_status == "verified"、其 source_id
            仍登记为可用来源且登记来源文件哈希未被确认不符才合格；rejected /
            unreviewed / needs_check / 缺状态、来源删除/不可用与来源文件哈希不符
            均不合格（三者分列语义相互独立）。
            """
            if not ids:
                return False, [], [], [], []
            if evidence_reg["status"] != "ok":
                return False, list(ids), [], [], []
            missing_ids = [eid for eid in ids if str(eid) not in evidence_status_by_id]
            unverified_ids = [
                eid
                for eid in ids
                if str(eid) in evidence_status_by_id and str(eid) in evidence_not_verified
            ]
            source_broken_ids = [
                eid
                for eid in ids
                if str(eid) in evidence_source_by_id
                and str(eid) in evidence_source_broken
            ]
            source_hash_mismatch_ids = [
                eid
                for eid in ids
                if str(eid) in evidence_source_by_id
                and str(eid) in evidence_source_hash_mismatch
            ]
            ok = (
                not missing_ids
                and not unverified_ids
                and not source_broken_ids
                and not source_hash_mismatch_ids
            )
            return (
                ok,
                missing_ids,
                unverified_ids,
                source_broken_ids,
                source_hash_mismatch_ids,
            )

        rows: list[dict] = []
        unaddressed: list[dict] = []
        unknown_applicability: list[str] = []
        unauthorized_waivers: list[str] = []
        mandatory_total = 0
        mandatory_covered = 0
        seen_text: dict[str, str] = {}
        for req in requirements:
            rid = str(req.get("req_id") or "")
            text = str(req.get("text") or "")
            if text:
                if text in seen_text:
                    add_issue(
                        "duplicate_requirement_text",
                        "warning",
                        f"要求 {rid} 与 {seen_text[text]} 原文完全相同，需核对是否重复",
                        req_id=rid,
                    )
                else:
                    seen_text[text] = rid
            status = req.get("status")
            applicability = req.get("applicability")
            evidence_ids_req = req.get("evidence_ids") or []
            (
                evidence_ok,
                evidence_missing,
                evidence_unverified,
                evidence_source_broken_ids,
                evidence_hash_mismatch_ids,
            ) = evidence_check(evidence_ids_req)
            if evidence_missing:
                add_issue(
                    "evidence_reference_missing",
                    "error" if bool(req.get("mandatory")) else "warning",
                    f"要求 {rid} 的证据未登记: {', '.join(evidence_missing)}",
                    req_id=rid,
                )
            if evidence_unverified:
                add_issue(
                    "evidence_not_verified",
                    "error" if bool(req.get("mandatory")) else "warning",
                    f"要求 {rid} 的证据未通过审核（review_status 非 verified）: "
                    f"{', '.join(evidence_unverified)}",
                    req_id=rid,
                    evidence_ids=evidence_unverified,
                )
            if evidence_source_broken_ids:
                add_issue(
                    "evidence_source_missing",
                    "error" if bool(req.get("mandatory")) else "warning",
                    f"要求 {rid} 的证据来源已删除或不可用（data/sources.json）: "
                    f"{', '.join(evidence_source_broken_ids)}",
                    req_id=rid,
                    evidence_ids=evidence_source_broken_ids,
                )
            if evidence_hash_mismatch_ids:
                add_issue(
                    "evidence_source_hash_mismatch",
                    "error" if bool(req.get("mandatory")) else "warning",
                    f"要求 {rid} 的证据来源文件哈希与登记不一致（data/sources.json）: "
                    f"{', '.join(evidence_hash_mismatch_ids)}",
                    req_id=rid,
                    evidence_ids=evidence_hash_mismatch_ids,
                )
            response = bool(req_blocks.get(rid))
            substantive = status == "verified"
            covered = response and evidence_ok and status in COVERED_STATUS
            if applicability == "unknown":
                unknown_applicability.append(rid)
                add_issue(
                    "unknown_applicability", "error", f"要求 {rid} 的适用性未知", req_id=rid
                )
            if applicability == "not_applicable" and not req.get("applicability_basis"):
                add_issue(
                    "not_applicable_without_basis",
                    "error",
                    f"要求 {rid} 标为不适用但缺少适用性依据",
                    req_id=rid,
                )
            if status == "waived":
                if not req.get("waiver_basis") or not req.get("waiver_authorized_by"):
                    unauthorized_waivers.append(rid)
                    add_issue(
                        "waiver_unauthorized",
                        "error",
                        f"要求 {rid} 的豁免缺少依据或授权人",
                        req_id=rid,
                    )
            applicable = applicability != "not_applicable"
            mandatory = bool(req.get("mandatory")) and applicable
            if mandatory:
                mandatory_total += 1
                if covered:
                    mandatory_covered += 1
                else:
                    unaddressed.append(
                        {
                            "req_id": rid,
                            "category": req.get("category"),
                            "status": status,
                            "response_location": response,
                            "evidence_complete": evidence_ok,
                            "text": text[:160],
                        }
                    )
            block_ids = req_blocks.get(rid, [])
            pdf_pages = block_pages_for(block_ids)
            mapped_page = pdf_pages[0] if pdf_pages else None
            page_source = "blocks" if pdf_pages else "unavailable"
            rows.append(
                {
                    "kind": "requirement",
                    "id": rid,
                    "category": req.get("category"),
                    "max_score": None,
                    "mandatory": req.get("mandatory"),
                    "status": status,
                    "response_location": response,
                    "evidence_complete": evidence_ok,
                    "substantive_verified": substantive,
                    "scoreable": None,
                    "covered": covered,
                    "target": req.get("target_section") or "",
                    "content_blocks": req_blocks.get(rid, []),
                    "evidence_ids": evidence_ids_req,
                    "pdf_page": mapped_page,
                    "pdf_pages": pdf_pages,
                    "page_source": page_source,
                    "page_mapping": "content_block" if pdf_pages else "unavailable",
                    "notes": "",
                }
            )

        criteria_total = 0
        criteria_covered = 0
        criteria_without_evidence: list[str] = []
        for crit in criteria:
            cid = str(crit.get("criterion_id") or "")
            status = crit.get("status")
            evidence_ids_crit = crit.get("evidence_ids") or []
            (
                evidence_ok,
                evidence_missing,
                evidence_unverified,
                evidence_source_broken_ids,
                evidence_hash_mismatch_ids,
            ) = evidence_check(evidence_ids_crit)
            if evidence_missing:
                add_issue(
                    "criterion_evidence_missing",
                    "warning",
                    f"评分项 {cid} 的证据未登记: {', '.join(evidence_missing)}",
                    criterion_id=cid,
                )
            if evidence_unverified:
                add_issue(
                    "criterion_evidence_not_verified",
                    "warning",
                    f"评分项 {cid} 的证据未通过审核（review_status 非 verified）: "
                    f"{', '.join(evidence_unverified)}",
                    criterion_id=cid,
                    evidence_ids=evidence_unverified,
                )
            if evidence_source_broken_ids:
                # S22e P2-4：评分项引用了证据且来源已删除/不可用时，与要求侧
                # evidence_source_missing 同级阻断，不得只给 warning 放行。
                add_issue(
                    "criterion_evidence_source_missing",
                    "error",
                    f"评分项 {cid} 的证据来源已删除或不可用（data/sources.json）: "
                    f"{', '.join(evidence_source_broken_ids)}",
                    criterion_id=cid,
                    evidence_ids=evidence_source_broken_ids,
                )
            if evidence_hash_mismatch_ids:
                add_issue(
                    "criterion_evidence_source_hash_mismatch",
                    "error",
                    f"评分项 {cid} 的证据来源文件哈希与登记不一致（data/sources.json）: "
                    f"{', '.join(evidence_hash_mismatch_ids)}",
                    criterion_id=cid,
                    evidence_ids=evidence_hash_mismatch_ids,
                )
            response = bool(crit_blocks.get(cid))
            scoreable = response and evidence_ok and status in SCOREABLE_STATUS
            criteria_total += 1
            if scoreable:
                criteria_covered += 1
            if not evidence_ok:
                criteria_without_evidence.append(cid)
            # 只认内容块页码（R06）：criteria 自带 pdf_page / chapter_id
            # 不再作为响应页来源，避免手工或序号猜测冒充块定位。
            block_ids = crit_blocks.get(cid, [])
            pdf_pages = block_pages_for(block_ids)
            mapped_page = pdf_pages[0] if pdf_pages else None
            page_source = "blocks" if pdf_pages else "unavailable"
            rows.append(
                {
                    "kind": "criterion",
                    "id": cid,
                    "category": "SCORE",
                    "max_score": crit.get("max_score"),
                    "mandatory": None,
                    "status": status,
                    "response_location": response,
                    "evidence_complete": evidence_ok,
                    "substantive_verified": None,
                    "scoreable": scoreable,
                    "covered": scoreable,
                    "target": crit.get("chapter_id") or "",
                    "content_blocks": crit_blocks.get(cid, []),
                    "evidence_ids": evidence_ids_crit,
                    "pdf_page": mapped_page,
                    "pdf_pages": pdf_pages,
                    "page_source": page_source,
                    "page_mapping": "content_block" if pdf_pages else "unavailable",
                    "notes": (crit.get("rule_text") or "")[:160],
                }
            )

        open_disq = []
        for req in requirements:
            if req.get("category") != "DISQ":
                continue
            rid = req.get("req_id")
            status = req.get("status")
            applicable = req.get("applicability") != "not_applicable"
            waived_ok = status == "waived" and req.get("waiver_basis") and req.get(
                "waiver_authorized_by"
            )
            if applicable and status not in COVERED_STATUS and not waived_ok:
                open_disq.append(
                    {
                        "req_id": rid,
                        "status": status,
                        "text": (req.get("text") or "")[:160],
                    }
                )
        open_conflicts = [c for c in conflicts if c.get("status") in CONFLICT_OPEN]
        blocking_questions = [
            q for q in questions if q.get("blocking") and q.get("status") in QUESTION_OPEN
        ]
        missing_items = [m for m in missing if m.get("status") in ("missing", "requested")]

        quantity_missing = [
            b.get("item_id") for b in boq_items if b.get("quantity") is None
        ]
        quantity_invalid = [
            b.get("item_id")
            for b in boq_items
            if isinstance(b.get("quantity"), (int, float)) and b.get("quantity") < 0
        ]
        code_counts: dict[str, int] = {}
        for b in boq_items:
            code = b.get("code")
            if code:
                code_counts[code] = code_counts.get(code, 0) + 1
        duplicate_boq_codes = sorted(code for code, count in code_counts.items() if count > 1)
        unit_symbols = set()
        for unit in units:
            symbol = unit.get("symbol")
            if symbol:
                unit_symbols.add(symbol)
            for alias in unit.get("aliases") or []:
                unit_symbols.add(alias)
        if not unit_symbols and boq_items:
            add_issue("unit_dictionary_missing", "warning", "单位字典缺失，无法检查 BoQ 单位")
        boq_unknown_units = (
            sorted(
                {
                    b.get("unit")
                    for b in boq_items
                    if b.get("unit") and b.get("unit") not in unit_symbols
                }
            )
            if unit_symbols
            else []
        )

        blocker_codes = {
            "requirements_empty",
            "unknown_applicability",
            "not_applicable_without_basis",
            "waiver_unauthorized",
            "evidence_registry_missing",
            "orphan_requirement_reference",
            "orphan_criterion_reference",
            "evidence_reference_missing",
            "evidence_not_verified",
            "evidence_source_missing",
            "criterion_evidence_source_missing",
            "source_file_hash_mismatch",
            "evidence_source_hash_mismatch",
            "criterion_evidence_source_hash_mismatch",
        }
        blockers = bool(
            unaddressed
            or open_disq
            or open_conflicts
            or blocking_questions
            or any(i["code"] in blocker_codes and i["severity"] == "error" for i in issues)
        )
        report = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "input_sha256": {
                name: _file_sha256(root / "data" / name)
                for name in (
                    "requirements.json",
                    "criteria.json",
                    "evidence.json",
                    "sources.json",
                    "content_blocks.json",
                    "conflicts.json",
                    "open_questions.json",
                    "missing_data.json",
                    "boq_items.json",
                    "units.json",
                )
            },
            "registry_status": {
                "requirements": req_reg["status"],
                "criteria": crit_reg["status"],
                "content_blocks": block_reg["status"],
                "evidence": evidence_reg["status"],
                "sources": source_reg["status"],
                "conflicts": conflict_reg["status"],
                "open_questions": question_reg["status"],
                "missing_data": missing_reg["status"],
                "boq_items": boq_reg["status"],
                "units": unit_reg["status"],
            },
            "summary": {
                "requirements": len(requirements),
                "criteria": len(criteria),
                "content_blocks": len(blocks),
                "mandatory_total": mandatory_total,
                "mandatory_covered": mandatory_covered,
                "mandatory_coverage": round(
                    mandatory_covered / mandatory_total, 4
                ) if mandatory_total else None,
                "criteria_covered": criteria_covered,
                "criteria_coverage": round(criteria_covered / criteria_total, 4)
                if criteria_total
                else None,
                "scoring_available": crit_reg["status"] == "ok",
                "unaddressed_mandatory": len(unaddressed),
                "open_disq": len(open_disq),
                "criteria_without_evidence": len(criteria_without_evidence),
                "evidence_verified": len(evidence_verified_ids),
                "evidence_unreviewed": len(evidence_unreviewed),
                "evidence_needs_check": len(evidence_needs_check),
                "evidence_missing_status": len(evidence_missing_status),
                "evidence_rejected": len(evidence_rejected),
                "evidence_source_missing": len(evidence_source_missing_ids),
                "evidence_source_hash_mismatch": len(evidence_source_hash_mismatch_ids),
                "source_file_missing": len(source_file_missing),
                "source_file_hash_mismatch": len(source_file_hash_mismatch),
                "unknown_applicability": len(unknown_applicability),
                "unauthorized_waivers": len(unauthorized_waivers),
                "open_conflicts": len(open_conflicts),
                "blocking_questions": len(blocking_questions),
                "missing_items": len(missing_items),
                "boq_items": len(boq_items),
                "boq_quantity_missing": len(quantity_missing),
                "boq_quantity_invalid": len(quantity_invalid),
                "duplicate_boq_codes": len(duplicate_boq_codes),
                "unit_dictionary": len(units),
                "boq_unknown_units": len(boq_unknown_units),
                "page_index_available": bool(block_page_map),
                "blockers": blockers,
            },
            "issues": issues,
            "unaddressed_mandatory": unaddressed,
            "open_disq": open_disq,
            "criteria_without_evidence": criteria_without_evidence,
            "evidence_unreviewed": evidence_unreviewed,
            "evidence_needs_check": evidence_needs_check,
            "evidence_missing_status": evidence_missing_status,
            "evidence_rejected": evidence_rejected,
            "evidence_source_missing": evidence_source_missing_ids,
            "evidence_source_hash_mismatch": evidence_source_hash_mismatch_ids,
            "source_file_missing": source_file_missing,
            "source_file_hash_mismatch": source_file_hash_mismatch,
            "unknown_applicability": unknown_applicability,
            "unauthorized_waivers": unauthorized_waivers,
            "open_conflicts": [c.get("conflict_id") for c in open_conflicts],
            "blocking_questions": [q.get("question_id") for q in blocking_questions],
            "missing_items": [m.get("missing_id") for m in missing_items],
            "boq_quantity_missing": quantity_missing,
            "boq_quantity_invalid": quantity_invalid,
            "duplicate_boq_codes": duplicate_boq_codes,
            "boq_unknown_units": boq_unknown_units,
            "page_index_sources": page_sources,
            "rows": rows,
        }

        analysis_dir = root / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        # 计算已成功后才写产物；三件产物先全部落临时文件，再依次 replace，
        # 任一临时写入失败时旧产物保持不变、临时文件清理。
        staged: list[tuple[Path, Path]] = []
        try:
            staged.append(
                (
                    _stage_text(
                        analysis_dir / "response-matrix.json",
                        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    ),
                    analysis_dir / "response-matrix.json",
                )
            )
            staged.append(
                (
                    _stage_text(
                        analysis_dir / "coverage.json",
                        json.dumps(report["summary"], ensure_ascii=False, indent=2) + "\n",
                    ),
                    analysis_dir / "coverage.json",
                )
            )
            staged.append(
                (
                    _stage_text(
                        analysis_dir / "response-matrix.csv",
                        _render_csv(rows),
                    ),
                    analysis_dir / "response-matrix.csv",
                )
            )
            for tmp_path, dest_path in staged:
                _replace_staged_file(str(tmp_path), dest_path)
        except Exception:
            for tmp_path, _dest in staged:
                try:
                    tmp_path.unlink(missing_ok=True)  # type: ignore[call-arg]
                except TypeError:  # pragma: no cover - 旧版 Path 兼容
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                except OSError:
                    pass
            raise

        stage = state.setdefault("stages", {}).setdefault(
            "analysis",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["artifacts"] = [
            {"artifact_id": "response-matrix", "path": "analysis/response-matrix.json"},
            {"artifact_id": "response-matrix-csv", "path": "analysis/response-matrix.csv"},
            {"artifact_id": "coverage", "path": "analysis/coverage.json"},
        ]
        save_state(root, state)
        return report


def _stage_text(dest: Path, text: str) -> Path:
    """把文本写到目标同目录临时文件并 fsync，返回临时路径（调用方 replace）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return tmp_path


def _render_csv(rows: list[dict]) -> str:
    fields = [
        "kind",
        "id",
        "category",
        "max_score",
        "mandatory",
        "status",
        "response_location",
        "evidence_complete",
        "substantive_verified",
        "scoreable",
        "covered",
        "target",
        "content_blocks",
        "evidence_ids",
        "pdf_page",
        "pdf_pages",
        "page_source",
        "page_mapping",
        "notes",
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        record = dict(row)
        record["content_blocks"] = ";".join(row.get("content_blocks") or [])
        record["evidence_ids"] = ";".join(row.get("evidence_ids") or [])
        record["pdf_pages"] = ";".join(
            str(page) for page in (row.get("pdf_pages") or [])
        )
        writer.writerow({key: record.get(key) for key in fields})
    # 保留旧行为的 UTF-8 BOM（utf-8-sig 写出），便于 Excel 打开。
    return "\ufeff" + buffer.getvalue()


def _write_csv(path: Path, rows: list[dict]) -> None:
    """原子写 CSV（临时文件 + replace），保留公开行为兼容。"""
    tmp_path = _stage_text(path, _render_csv(rows))
    try:
        _replace_staged_file(str(tmp_path), path)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
