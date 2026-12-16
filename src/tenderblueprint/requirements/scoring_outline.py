"""评分镜像目录（S105）：有效评分与响应矩阵 → 带评分 ID、依据与章序的目录。

本模块只消费已校验产物（``requirements/effective.py`` 的有效要求报告、
``data/criteria.json`` 登记与可选的响应矩阵报告），不重写摘录/页码语义
校验，不另建状态机。节点状态口径与 ``scoring_effect.py`` 一致：

目录正文（``nodes``）只含有效评分节点；冻结/删除/已替代/悬空节点单列
于 ``void_nodes`` 作废区，不进正文、不计覆盖分母：

- ``effective``：至少一条有效要求（``class=scoring``、`criterion_refs``
  非空、`review_status=verified`）链到该评分项（补遗核准后新版在此）；
- ``frozen``：仅冻结记录链到（补遗待审未核准，旧值隔离不进分母）；
- ``deleted``：仅删除记录链到（补遗删除后退出正文，留作废区历史）；
- ``superseded``：仅已被替代的历史版本链到（链尾以 _active_requirements
  为准，断链由上游 requirement_chain_invalid 阻断，本层不自行宽容）；
- ``missing_requirement``：无任何要求链到（评分项悬空）；
- ``unverified``：链到要求 review_status 非 verified（pending_review 等），
  不得冒充已核正文，与作废区单列并记 ``criterion_unverified``。

重复/失效 ID、无依据、全无评分项等以稳定问题码进入 ``issues`` 并标
``outline_ready=false``，不静默放行。章标签以有效要求为准（真源）：
``target_section`` 优先，其次该要求 ``chapters[0]``，再其次 criteria
登记的 ``chapter_id/chapter_ids[0]`` 作补缺与对账，最后响应矩阵行
``target`` 回退（矩阵 target 对评分行本身取自 criteria chapter_id，
不能覆盖有效要求）；登记章与有效要求章同时存在且不一致时记
``chapter_conflict``（warning，消息保留两侧取值，目录取有效要求章）。
``chapter_seq`` 按有效评分要求首次出现顺序编号（1 起），criteria 登记
顺序仅作回退排序，与章标签来源贯穿一致，不按 pdf_page 或节点枚举
外推章序；作废区节点 ``chapter_seq`` 保留原排序位但不占正文序号。
criteria 的 ``chapter_id`` 与 ``chapter_ids`` 并存时只允许一个主序位
（主序章取有效要求章或登记 chapter_id），其余列入节点 ``secondary_chapter_refs``
作次级引用，不重复计分、不冒充主序；分值 0 单列 ``score_zero`` 待核。

流程形态借鉴 railwise-cn/tender-master（MIT，固定 SHA
``d294415de623e858182d60a1df50e36548e772d9``）评分镜像目录与九步步序，
本实现自研，未复制其样例正文、模板或脚本。九步确认/驳回状态见
``authoring_progress.py``。
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from ..contracts import REVIEW_STATUSES, is_known
from .candidates import MIN_EXCERPT_CHARS, _normalize
from ..schema import RegistryError, load_registry_data
from ..workflow.state import ProjectLock, atomic_write_json, utc_now
from .addendum import _replay_lock
from .effective import load_effective_report

OUTLINE_REL = "analysis/scoring-outline.json"
MATRIX_REL = "analysis/response-matrix.json"

_NODE_STATES = (
    "effective", "frozen", "deleted", "superseded", "missing_requirement", "unverified",
)


class ScoringOutlineError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _issue(code: str, severity: str, message: str,
           criterion_id: str = "", req_id: str = "") -> dict:
    item = {"code": code, "severity": severity, "message": message}
    if criterion_id:
        item["criterion_id"] = criterion_id
    if req_id:
        item["req_id"] = req_id
    return item


def _json_digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _as_str_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


def _is_scoring_req(rec: dict) -> bool:
    if str(rec.get("class") or "") == "scoring":
        return True
    category = str(rec.get("legacy_category") or rec.get("category") or "").strip().upper()
    return category == "SCORE" and not rec.get("class")


def _req_state(rec: dict, group: str) -> str:
    """单条要求在目录中的归类（与 scoring_effect 的冻结/删除优先级一致）。

    有效组内 review_status 非 verified 的评分要求归 ``unverified``，
    不得冒充已核正文；冻结/删除优先于审核状态判定。
    """
    if rec.get("deleted") or rec.get("deleted_by_addendum"):
        return "deleted"
    if rec.get("frozen") or group == "frozen":
        return "frozen"
    if group == "history" or rec.get("effective") is False:
        return "superseded"
    if _is_scoring_req(rec) and str(rec.get("review_status") or "") != "verified":
        return "unverified"
    return "effective"


def _basis_of(rec: dict) -> dict:
    locator = rec.get("locator") if isinstance(rec.get("locator"), dict) else {}
    return {
        "source_id": str(rec.get("source_id") or ""),
        "source_version": str(rec.get("source_version") or ""),
        "locator": copy.deepcopy(locator),
        "excerpt": str(rec.get("excerpt") or rec.get("text") or ""),
        "object": str(rec.get("object") or ""),
        "req_id": str(rec.get("req_id") or ""),
    }


def _basis_complete(basis: dict) -> bool:
    # 四锚点：source_id/source_version/locator/excerpt 任一空或摘录过短均不完整
    if not basis.get("source_id") or not str(basis.get("source_version") or "").strip():
        return False
    excerpt = str(basis.get("excerpt") or "")
    if len(_normalize(excerpt)) < MIN_EXCERPT_CHARS:
        return False
    locator = basis.get("locator") or {}
    page = locator.get("page")
    if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
        return True
    if isinstance(page, str) and page.strip().isdecimal() and int(page.strip()) >= 1:
        return True
    return bool((locator.get("table") or locator.get("sheet")) and locator.get("row") is not None)


def _pick_baseline_req(linked: list[dict]) -> dict | None:
    """依据来源优先级：有效评分要求 > 有效要求 > 冻结 > 删除 > 历史。"""
    if not linked:
        return None
    def rank(rec: dict) -> tuple[int, int]:
        state_rank = {"effective": 0, "frozen": 1, "deleted": 2, "superseded": 3}.get(
            str(rec.get("_outline_state") or "superseded"), 3
        )
        return (state_rank, 0 if _is_scoring_req(rec) else 1)
    return min(linked, key=rank)


def _registered_chapter(crit: dict | None) -> str:
    crit = crit or {}
    if str(crit.get("chapter_id") or "").strip():
        return str(crit["chapter_id"]).strip()
    chapters = _as_str_list(crit.get("chapter_ids"))
    return chapters[0] if chapters else ""


def _effective_chapter(linked: list[dict]) -> str:
    """有效要求章标签（按链到顺序取首个非空 target_section/chapters[0]）。"""
    for rec in linked:
        title = str(rec.get("target_section") or "").strip()
        if title:
            return title
        rec_chapters = _as_str_list(rec.get("chapters") or rec.get("chapter_ids"))
        if rec_chapters:
            return rec_chapters[0]
    return ""


def _effective_chapter_list(linked: list[dict]) -> list[str]:
    """该评分项关联有效要求的 chapters 去重保序枚举（主序真源序列）。"""
    seen: list[str] = []
    for rec in linked:
        for key in ("target_section",):
            value = str(rec.get(key) or "").strip()
            if value and value not in seen:
                seen.append(value)
        for value in _as_str_list(rec.get("chapters") or rec.get("chapter_ids")):
            label = str(value or "").strip()
            if label and label not in seen:
                seen.append(label)
    return seen


def _chapter_label(crit: dict | None, linked: list[dict], matrix_row: dict | None) -> tuple[str, str]:
    """章标签真源：有效要求 > criteria 登记（补缺）> 矩阵 target（回退）。

    返回 (标签, chapter_source)；来源逐节点留痕供章序反例定位。
    """
    effective_label = _effective_chapter(linked)
    if effective_label:
        return effective_label, "effective"
    registered = _registered_chapter(crit)
    if registered:
        return registered, "registry"
    if matrix_row and str(matrix_row.get("target") or "").strip():
        return str(matrix_row["target"]).strip(), "matrix"
    return "", "missing"


def _input_digest(
    *,
    req_rows: list[dict],
    criteria_items: list[dict] | None,
    matrix_report: dict | None,
    pending_diff: object = None,
) -> str:
    materials = {
        "requirements": [
            {
                "req_id": row["req_id"],
                "state": row["state"],
                "class": row["rec"].get("class") or row["rec"].get("legacy_category") or "",
                "criterion_refs": sorted(_as_str_list(row["rec"].get("criterion_refs"))),
                "score_value": row["rec"].get("score_value"),
                "score_range": row["rec"].get("score_range"),
                "target_section": str(row["rec"].get("target_section") or ""),
                "chapters": _as_str_list(row["rec"].get("chapters") or row["rec"].get("chapter_ids")),
                "superseded_by": str(row["rec"].get("superseded_by") or ""),
                "deleted_by_addendum": str(row["rec"].get("deleted_by_addendum") or ""),
            }
            for row in req_rows
        ],
        "criteria": None if criteria_items is None else [
            {
                "criterion_id": str(c.get("criterion_id") or ""),
                "max_score": c.get("max_score"),
                "status": str(c.get("status") or ""),
                "chapter_id": str(c.get("chapter_id") or ""),
                "chapter_ids": _as_str_list(c.get("chapter_ids")),
            }
            for c in criteria_items
        ],
        "matrix_input_sha256": (matrix_report or {}).get("input_sha256"),
        # pending 状态进摘要：驳回/核准后摘要必变，触发下游失效（不复用忽略标记的 _snapshot_digest）
        "pending_diff": copy.deepcopy(pending_diff) if isinstance(pending_diff, dict) else pending_diff,
    }
    return _json_digest(materials)


def _split_digests(
    *,
    req_rows: list[dict],
    criteria_items: list[dict] | None,
    matrix_report: dict | None,
    pending_diff: object = None,
    combined: str = "",
) -> dict:
    """双摘要分列（requirements 类 / scoring 类），与 skill DIGEST_CATEGORIES 同粒度。

    requirements 摘要只绑有效组要求状态与章序；scoring 摘要只绑评分登记、
    分值与矩阵清单。combined 保持现行单摘要消费面（fail-closed 全失效），
    双摘要供类别级局部失效对账（requirements 变不误失效 scoring 专属步之外的确认）。
    """
    req_materials = [
        {
            "req_id": row["req_id"],
            "state": row["state"],
            "class": row["rec"].get("class") or row["rec"].get("legacy_category") or "",
            "criterion_refs": sorted(_as_str_list(row["rec"].get("criterion_refs"))),
            "target_section": str(row["rec"].get("target_section") or ""),
            "chapters": _as_str_list(row["rec"].get("chapters") or row["rec"].get("chapter_ids")),
            "superseded_by": str(row["rec"].get("superseded_by") or ""),
            "deleted_by_addendum": str(row["rec"].get("deleted_by_addendum") or ""),
            "pending_diff": copy.deepcopy(pending_diff) if isinstance(pending_diff, dict) else pending_diff,
        }
        for row in req_rows
    ]
    scoring_materials = {
        "criteria": None if criteria_items is None else [
            {
                "criterion_id": str(c.get("criterion_id") or ""),
                "max_score": c.get("max_score"),
                "status": str(c.get("status") or ""),
                "chapter_id": str(c.get("chapter_id") or ""),
                "chapter_ids": _as_str_list(c.get("chapter_ids")),
                "location_status": str(c.get("location_status") or ""),
            }
            for c in criteria_items
        ],
        "matrix_input_sha256": (matrix_report or {}).get("input_sha256"),
        "score_values": [
            {
                "req_id": row["req_id"],
                "score_value": row["rec"].get("score_value"),
                "score_range": row["rec"].get("score_range"),
            }
            for row in req_rows
        ],
    }
    return {
        "requirements": _json_digest(req_materials),
        "scoring": _json_digest(scoring_materials),
        "combined": combined,
    }


def build_scoring_outline(
    effective_report: dict | None,
    *,
    criteria_items: list[dict] | None = None,
    matrix_report: dict | None = None,
) -> dict:
    """由有效报告（+ criteria 登记 + 可选响应矩阵）生成评分镜像目录（纯函数）。

    ``effective_report`` 形如 effective 报告：``requirements`` 为有效组，
    ``frozen``/``history`` 为冻结/历史组；``build_effective_requirements``
    的输出（仅 requirements 组）同样可直接消费。``criteria_items`` 为
    None 时由链到要求与矩阵行推导评分项全集（顺序为首次出现顺序）；
    给出（含空列表）时以登记为准，链到不存在评分项记
    ``stale_criterion_ref``。内容问题（含重复/失效 ID、无评分项）以
    ``issues`` 与 ``summary.outline_ready`` 显式表达，不抛异常；
    结构非法（非 dict/非列表）抛 ``ScoringOutlineError``。
    """
    report = effective_report or {}
    if not isinstance(report, dict):
        raise ScoringOutlineError("invalid_structure", "有效要求报告必须是对象")
    for key in ("requirements", "frozen", "history"):
        if key in report and report[key] is not None and not isinstance(report[key], list):
            raise ScoringOutlineError("invalid_structure", f"有效要求报告 {key} 必须是数组")
    criteria_list: list[dict] = []
    if criteria_items is not None:
        if not isinstance(criteria_items, list):
            raise ScoringOutlineError("invalid_structure", "criteria 登记必须是数组")
        criteria_list = [dict(c) for c in criteria_items if isinstance(c, dict)]

    issues: list[dict] = []

    # --- 要求归类：按组顺序扫描，重复 req_id 显式报错并保留首条归类 ---
    req_rows: list[dict] = []
    seen_req: dict[str, str] = {}
    all_reqs: list[dict] = []
    for group in ("requirements", "frozen", "history"):
        for raw in report.get(group) or []:
            if not isinstance(raw, dict):
                continue
            rec = copy.deepcopy(raw)
            rid = str(rec.get("req_id") or "")
            state = _req_state(rec, group)
            rec["_outline_state"] = state
            if rid and rid in seen_req:
                issues.append(_issue(
                    "duplicate_req_id", "error",
                    f"要求 {rid} 在有效报告中重复出现（{seen_req[rid]} 与 {group}），目录归类保留首条",
                    req_id=rid,
                ))
                continue
            if rid:
                seen_req[rid] = group
            row = {"rec": rec, "state": state, "group": group, "req_id": rid}
            req_rows.append(row)
            all_reqs.append(rec)

    by_criterion: dict[str, list[dict]] = {}
    for rec in all_reqs:
        for cid in _as_str_list(rec.get("criterion_refs")):
            by_criterion.setdefault(cid, []).append(rec)

    # --- 评分项全集与顺序 ---
    crit_by_id: dict[str, dict] = {}
    universe: list[str] = []
    if criteria_items is not None:
        for item in criteria_list:
            cid = str(item.get("criterion_id") or "").strip()
            if not cid:
                issues.append(_issue(
                    "criterion_id_missing", "error",
                    "criteria 登记存在缺少 criterion_id 的条目，无法建目录节点",
                ))
                continue
            if cid in crit_by_id:
                issues.append(_issue(
                    "duplicate_criterion_id", "error",
                    f"评分项 {cid} 在 criteria 登记中重复，目录仅保留首条",
                    criterion_id=cid,
                ))
                continue
            crit_by_id[cid] = item
            universe.append(cid)
    else:
        for rec in all_reqs:
            for cid in _as_str_list(rec.get("criterion_refs")):
                if cid not in crit_by_id:
                    crit_by_id[cid] = {}
                    universe.append(cid)

    # 冻结/删除链评分项补入全集（登记已同步移除时仍保留节点留痕）
    if criteria_items is not None:
        for rec in all_reqs:
            if rec.get("_outline_state") not in ("deleted", "frozen"):
                continue
            for cid in _as_str_list(rec.get("criterion_refs")):
                if cid not in universe:
                    universe.append(cid)
                    crit_by_id.setdefault(cid, {})

    matrix_rows: dict[str, dict] = {}
    matrix_order: list[str] = []
    if matrix_report is not None:
        if not isinstance(matrix_report, dict):
            raise ScoringOutlineError("invalid_structure", "响应矩阵报告必须是对象")
        for row in matrix_report.get("rows") or []:
            if not isinstance(row, dict) or row.get("kind") != "criterion":
                continue
            cid = str(row.get("id") or "")
            if cid and cid not in matrix_rows:
                matrix_rows[cid] = row
                matrix_order.append(cid)
        if criteria_items is None:
            for cid in matrix_order:
                if cid not in crit_by_id:
                    crit_by_id[cid] = {}
                    universe.append(cid)

    # chapter_seq 排序键：有效评分要求首次出现顺序优先，登记/矩阵序回退。
    # 与章标签真源贯穿一致，不外推 pdf_page 或节点枚举。
    effective_order: list[str] = []
    for rec in all_reqs:
        if rec.get("_outline_state") != "effective":
            continue
        for cid in _as_str_list(rec.get("criterion_refs")):
            if cid not in effective_order:
                effective_order.append(cid)
    ordered_universe = [c for c in effective_order if c in universe]
    ordered_universe += [c for c in universe if c not in ordered_universe]
    universe = ordered_universe

    # 失效判定基准为评分项全集（含冻结/删除节点）：有效链指向不存在的
    # 评分项才记 stale；冻结/删除链已补入全集留痕，不算失效引用。
    universe_set = set(universe)
    for rec in all_reqs:
        if rec.get("_outline_state") != "effective" or not _is_scoring_req(rec):
            continue
        rid = str(rec.get("req_id") or "")
        refs = _as_str_list(rec.get("criterion_refs"))
        if not refs:
            issues.append(_issue(
                "requirement_without_criterion", "error",
                f"有效评分要求 {rid} 未关联任何评分项，无法映射到目录节点",
                req_id=rid,
            ))
        for cid in refs:
            if cid not in universe_set:
                issues.append(_issue(
                    "stale_criterion_ref", "error",
                    f"有效评分要求 {rid} 引用不存在的评分项 {cid}（失效 ID）",
                    criterion_id=cid, req_id=rid,
                ))
    if matrix_report is not None and criteria_items is not None:
        for cid in matrix_order:
            if cid not in universe_set:
                issues.append(_issue(
                    "stale_criterion_ref", "error",
                    f"响应矩阵评分行 {cid} 在 criteria 登记中不存在（失效 ID）",
                    criterion_id=cid,
                ))

    # --- 节点生成：正文只含 effective 节点，作废区单列 void_nodes ---
    nodes: list[dict] = []
    void_nodes: list[dict] = []
    counts = {name: 0 for name in _NODE_STATES}
    body_seq = 0
    for seq, cid in enumerate(universe, start=1):
        crit = crit_by_id.get(cid) or {}
        linked = by_criterion.get(cid) or []
        eff = [r for r in linked if r.get("_outline_state") == "effective"]
        fro = [r for r in linked if r.get("_outline_state") == "frozen"]
        dele = [r for r in linked if r.get("_outline_state") == "deleted"]
        sup = [r for r in linked if r.get("_outline_state") == "superseded"]
        unver = [r for r in linked if r.get("_outline_state") == "unverified"]
        if eff:
            state = "effective"
        elif fro:
            state = "frozen"
        elif dele:
            state = "deleted"
        elif sup:
            state = "superseded"
        elif unver:
            state = "unverified"
        else:
            state = "missing_requirement"
        counts[state] += 1
        # 作废区不占正文 chapter_seq：void 节点 seq=None，仅正文连续编号
        if state == "effective":
            body_seq += 1
            node_seq = body_seq
        else:
            node_seq = None

        baseline_rec = _pick_baseline_req(linked)
        basis = _basis_of(baseline_rec) if baseline_rec else None
        chapter_id, chapter_source = _chapter_label(crit, linked, matrix_rows.get(cid))
        location_status = str(crit.get("location_status") or "")
        # 未定位节点不编造序号：location_status=unlocated 时 seq 置空
        if location_status == "unlocated" and state == "effective":
            node_seq = None
            issues.append(_issue(
                "criterion_without_basis", "error",
                f"评分项 {cid} location_status=unlocated，位置待核不编造 chapter_seq",
                criterion_id=cid,
            ))
        registered_chapter = _registered_chapter(crit)
        effective_chapter = _effective_chapter(linked)
        if registered_chapter and effective_chapter and registered_chapter != effective_chapter:
            issues.append(_issue(
                "chapter_conflict", "warning",
                f"评分项 {cid} 章标签冲突：登记章为 {registered_chapter}，"
                f"有效要求章为 {effective_chapter}，目录取有效要求章 {effective_chapter}",
                criterion_id=cid,
            ))

        score_value = None
        score_range = None
        for rec in eff:
            if score_value is None and rec.get("score_value") is not None:
                score_value = rec.get("score_value")
            if score_range is None and isinstance(rec.get("score_range"), dict):
                score_range = copy.deepcopy(rec["score_range"])
            if score_value is not None and score_range is not None:
                break
        if score_value is None and baseline_rec is not None:
            score_value = baseline_rec.get("score_value")
        if score_range is None and baseline_rec is not None and isinstance(baseline_rec.get("score_range"), dict):
            score_range = copy.deepcopy(baseline_rec["score_range"])

        title = str(crit.get("rule_text") or "").strip()
        if not title and baseline_rec is not None:
            title = str(baseline_rec.get("object") or "").strip()
        if not title:
            title = cid

        # 多章处置：主序位只允许一个，其余章入次级引用不重复计分。
        # 有效要求 chapters 去重序列为真源（第一项占主 seq，其余次级），
        # 登记 chapter_id/chapter_ids 仅补缺与对账，不反向覆盖。
        eff_chapters = _effective_chapter_list(eff)
        secondary_refs: list[str] = []
        for label in eff_chapters[1:]:
            if label and label != chapter_id and label not in secondary_refs:
                secondary_refs.append(label)
        for label in _as_str_list(crit.get("chapter_ids")):
            if label and label != chapter_id and label not in secondary_refs:
                secondary_refs.append(label)
        if isinstance(crit.get("chapter_id"), list):
            for label in _as_str_list(crit.get("chapter_id")):
                if label and label != chapter_id and label not in secondary_refs:
                    secondary_refs.append(label)
        if not eff_chapters and state == "effective":
            issues.append(_issue(
                "chapter_order_missing", "warning",
                f"评分项 {cid} 的有效要求 chapters 为空，章序回退登记顺序待核",
                criterion_id=cid,
            ))

        node = {
            "criterion_id": cid,
            "title": title,
            "chapter_id": chapter_id,
            "chapter_seq": node_seq,
            "chapter_source": chapter_source,
            "location_status": location_status,
            "excluded_from_denominator": state != "effective",
            "secondary_chapter_refs": secondary_refs,
            "state": state,
            "criterion_status": str(crit.get("status") or ""),
            "max_score": crit.get("max_score"),
            "score_value": score_value,
            "score_range": score_range,
            "req_ids": [str(r.get("req_id") or "") for r in eff],
            "frozen_req_ids": [str(r.get("req_id") or "") for r in fro],
            "deleted_req_ids": [str(r.get("req_id") or "") for r in dele],
            "superseded_req_ids": [str(r.get("req_id") or "") for r in sup],
            "unverified_req_ids": [str(r.get("req_id") or "") for r in unver],
            "basis": basis,
        }
        (nodes if state == "effective" else void_nodes).append(node)

        if state == "missing_requirement":
            issues.append(_issue(
                "criterion_without_requirement", "error",
                f"评分项 {cid} 无任何要求链到，目录节点悬空待核",
                criterion_id=cid,
            ))
        elif basis is None or not _basis_complete(basis):
            issues.append(_issue(
                "criterion_without_basis", "error",
                f"评分项 {cid} 的链到要求缺少完整依据（source_id/摘录/定位），不得放行",
                criterion_id=cid,
            ))
        if state == "frozen":
            issues.append(_issue(
                "criterion_frozen", "warning",
                f"评分项 {cid} 处于补遗待审冻结状态，目录节点标 frozen 不进有效分母",
                criterion_id=cid,
            ))
        elif state == "deleted":
            issues.append(_issue(
                "criterion_deleted", "warning",
                f"评分项 {cid} 已被补遗删除，目录节点标 deleted 退出有效分母",
                criterion_id=cid,
            ))
        elif state == "superseded":
            issues.append(_issue(
                "criterion_superseded_only", "error",
                f"评分项 {cid} 仅剩已被替代的历史要求链到，无有效链尾待核",
                criterion_id=cid,
            ))
        elif state == "unverified":
            issues.append(_issue(
                "criterion_unverified", "error",
                f"评分项 {cid} 的链到要求 review_status 非 verified，不得冒充已核正文，单列作废区",
                criterion_id=cid,
            ))
        _max = crit.get("max_score")
        if (isinstance(_max, (int, float)) and not isinstance(_max, bool) and float(_max) == 0) or (
            isinstance(score_value, (int, float)) and not isinstance(score_value, bool) and float(score_value) == 0
        ):
            issues.append(_issue(
                "score_zero", "warning",
                f"评分项 {cid} 分值为 0（登记满分与有效分值），单列待核不默认吞并",
                criterion_id=cid,
            ))
        if secondary_refs:
            issues.append(_issue(
                "chapter_secondary_refs", "warning",
                f"评分项 {cid} 多章登记：主序章为 {chapter_id or '(无)'}，次级引用 {secondary_refs} 不计主序",
                criterion_id=cid,
            ))
        if not chapter_id:
            issues.append(_issue(
                "chapter_missing", "warning",
                f"评分项 {cid} 无章标签（chapter_id/章节目标/矩阵 target 均缺），章序悬空待核",
                criterion_id=cid,
            ))
        # 分值冲突：同评分项多条有效要求分值不一致或超出区间
        _eff_vals = sorted({
            float(r["score_value"]) for r in eff
            if isinstance(r.get("score_value"), (int, float))
            and not isinstance(r.get("score_value"), bool)
        })
        if len(_eff_vals) > 1:
            issues.append(_issue(
                "conflicting_effective_score", "error",
                f"评分项 {cid} 多条有效要求给出不同满分 {_eff_vals}，需人工裁决",
                criterion_id=cid,
            ))
        _sv = score_value
        _sr = score_range
        if isinstance(_sv, (int, float)) and not isinstance(_sv, bool) and isinstance(_sr, dict):
            _low, _high = _sr.get("low"), _sr.get("high")
            if (isinstance(_low, (int, float)) and float(_sv) < float(_low)) or (
                isinstance(_high, (int, float)) and float(_sv) > float(_high)
            ):
                issues.append(_issue(
                    "score_out_of_range", "error",
                    f"评分项 {cid} 有效分值 {_sv} 不在区间 {_sr} 内",
                    criterion_id=cid,
                ))
        if state == "effective" and score_value is None:
            issues.append(_issue(
                "score_unverified", "warning",
                f"评分项 {cid} 分值未核（保留 score_range 待核区间）",
                criterion_id=cid,
            ))

    if not nodes:
        issues.append(_issue(
            "no_scoring_items", "error",
            "无任何有效评分节点：有效评分集为空或 criteria 登记缺失，目录正文为空停在 outline 步不放行",
        ))

    # 清除内部标记，避免落盘污染下游契约
    for rec in all_reqs:
        rec.pop("_outline_state", None)

    errors = sum(1 for i in issues if i["severity"] == "error")
    located = sum(1 for n in nodes if n.get("location_status") == "located")
    unlocated = sum(1 for n in nodes if n.get("location_status") == "unlocated")
    summary = {
        "total": len(nodes) + len(void_nodes),
        "body": len(nodes),
        "void": len(void_nodes),
        "effective": counts["effective"],
        "frozen": counts["frozen"],
        "deleted": counts["deleted"],
        "superseded": counts["superseded"],
        "missing_requirement": counts["missing_requirement"],
        "unverified": counts["unverified"],
        "located": located,
        "unlocated": unlocated,
        "errors": errors,
        "warnings": len(issues) - errors,
        # 就绪须含定位：任一正文节点 unlocated 不得 outline_ready
        "outline_ready": errors == 0 and counts["effective"] > 0 and unlocated == 0,
    }
    pending_diff = report.get("pending_diff")
    downstream_stale = bool(pending_diff) or errors > 0
    combined = _input_digest(
        req_rows=req_rows, criteria_items=criteria_items,
        matrix_report=matrix_report, pending_diff=pending_diff,
    )
    return {
        "format": "tenderblueprint-scoring-outline",
        "generated_at": utc_now(),
        "project_id": str(report.get("project_id") or ""),
        "input_digest": combined,
        "digests": _split_digests(
            req_rows=req_rows, criteria_items=criteria_items,
            matrix_report=matrix_report, pending_diff=pending_diff,
            combined=combined,
        ),
        "nodes": nodes,
        "void_nodes": void_nodes,
        "downstream_stale": downstream_stale,
        "pending_diff_status": str((pending_diff or {}).get("status") or "") if isinstance(pending_diff, dict) else "",
        "issues": issues,
        "summary": summary,
    }


def _load_criteria(root: Path) -> list[dict]:
    try:
        return load_registry_data(root / "data" / "criteria.json", "criterion")["items"]
    except RegistryError as exc:
        raise ScoringOutlineError(exc.code, str(exc), exc.details) from exc


def _load_matrix(root: Path) -> dict | None:
    path = root / MATRIX_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScoringOutlineError("matrix_invalid_json", f"响应矩阵报告解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ScoringOutlineError("matrix_invalid_json", "响应矩阵报告结构无效")
    return data


def build_scoring_outline_from_project(
    project_dir: Path, *, write: bool = True, _lock: ProjectLock | None = None,
) -> dict:
    """由项目登记 + 有效要求报告生成评分镜像目录（可选写盘，内容问题不抛异常）。"""
    root = Path(project_dir).expanduser().resolve()
    with _replay_lock(root, "scoring-outline", _lock) as lock:
        return _outline_locked(lock, write)


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_input_hashes(root: Path) -> dict[str, str | None]:
    """文件级输入 SHA 清单（登记/effective/pending 任一变更均使摘要变化）。"""
    return {
        rel: _file_sha256(root / rel)
        for rel in (
            "data/requirements.json",
            "data/criteria.json",
            "data/scoring_rules.json",
            "data/sources.json",
            "data/evidence.json",
            "analysis/effective-requirements.json",
            "analysis/effective-diff-pending.json",
            "analysis/response-matrix.json",
        )
    }


def _outline_locked(lock: ProjectLock, write: bool) -> dict:
    root = lock.root
    effective_report = load_effective_report(root)
    if effective_report is None:
        from .effective import build_effective_report_from_project
        effective_report = build_effective_report_from_project(root, write=True, _lock=lock)
    # pending 状态并入目录构建：待审存在时节点冻结且摘要含 pending
    pending_path = root / "analysis" / "effective-diff-pending.json"
    if pending_path.is_file() and effective_report.get("pending_diff") is None:
        try:
            pending_doc = json.loads(pending_path.read_text(encoding="utf-8"))
            if isinstance(pending_doc, dict):
                effective_report = {**effective_report, "pending_diff": pending_doc.get("diff")}
        except json.JSONDecodeError as exc:
            raise ScoringOutlineError("pending_invalid_json", f"待审差异解析失败: {exc}") from exc
    outline = build_scoring_outline(
        effective_report,
        criteria_items=_load_criteria(root),
        matrix_report=_load_matrix(root),
    )
    # 文件级绑定：登记/effective/pending 任一变更后重算摘要必变（勿只绑目录自身）
    outline["input_hashes"] = project_input_hashes(root)
    outline["input_digest"] = _json_digest({
        "outline": outline["input_digest"],
        "files": outline["input_hashes"],
    })
    if write:
        atomic_write_json(root / OUTLINE_REL, copy.deepcopy(outline))
    return outline


def load_scoring_outline(project_dir: Path) -> dict | None:
    root = Path(project_dir).expanduser().resolve()
    path = root / OUTLINE_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScoringOutlineError("outline_invalid_json", f"评分目录解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ScoringOutlineError("outline_invalid_json", "评分目录结构无效")
    return data


__all__ = [
    "MATRIX_REL",
    "OUTLINE_REL",
    "ScoringOutlineError",
    "build_scoring_outline",
    "build_scoring_outline_from_project",
    "load_scoring_outline",
]
