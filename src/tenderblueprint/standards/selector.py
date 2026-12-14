"""S44 标准选用判定与三处检查接口。

判定顺序（S44 任务书）：
1. 先按标段所在地候选（全国标准恒为候选，地方标准只对同地区标段开放；
   地点缺失时地方依据输出 pending 并保留原因）；
2. 再按工程性质、用途与专业筛选（含条文证据的结构化适用/排除条件）；
3. 按招标约定（tender_pinned_codes）、过渡规定（transition 事件）与核定的
   项目时点（decision_date，缺失不以本机日期代填）计算版本；
4. 先整本事件（replace/revision）再叠加局部事件（partial_repeal 精确到条）；
5. 强制约束与招标要求冲突时提交问题（mandatory_conflict），不取较大/较小值；
6. 无日期、编号冲突、过渡条件未知、仅有摘要时对应决定输出 pending，不猜。

项目画像（profile）字段（均为可选，缺失走待核而非猜测）：
project_id, lot_id, region（所在地，中文名或 CN/SH/JS/ZJ 代码）, decision_date,
disciplines（专业列表）, building_use（用途）, structure（结构形式）,
construction_type（新建/既有改造等工程性质）, floors（层数类别）,
tender_pinned_codes, mandatory_conflicts（[{code, description}]）,
transition_context（资格判断上下文）, cited_clauses（[{code, clause_no}]）,
source_access（available/unavailable）, last_checked_at,
affected_block_ids。

对外接口：select / select_for_segments / check / impact_of_update /
public_codes_for_recheck / save_last_check_time / load_last_check_time /
render_selection_tables。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tenderblueprint.contracts import (
    FORMAT_VERSIONS,
    REVIEW_STATUSES,
    STANDARD_CHECK_STAGES,
)

from .records import family_of_code, make_decision, parse_date
from .seed import load_seed_records

REGION_ALIASES = {
    "上海": "SH", "上海市": "SH", "sh": "SH", "shanghai": "SH",
    "江苏": "JS", "江苏省": "JS", "js": "JS", "jiangsu": "JS",
    "浙江": "ZJ", "浙江省": "ZJ", "zj": "ZJ", "zhejiang": "ZJ",
    "全国": "CN", "国家": "CN", "cn": "CN", "china": "CN",
}


def normalize_region(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    key = value.strip().lower()
    if key in REGION_ALIASES:
        return REGION_ALIASES[key]
    if value.strip() in REGION_ALIASES:
        return REGION_ALIASES[value.strip()]
    return value.strip().upper()


def _text_match(profile_value: str, candidates: list[str]) -> bool:
    """精确匹配或双向子串匹配（专业/用途标签多为词内包含关系）。"""
    pv = str(profile_value).strip()
    for c in candidates:
        cs = str(c).strip()
        if pv == cs or pv in cs or cs in pv:
            return True
    return False


def _profile_attr(profile: dict, key: str):
    return profile.get(key)


def eval_conditions(conditions: dict, profile: dict) -> tuple[str, list[str]]:
    """条文条件求值：matched / mismatched / unknown。

    值须与 profile 同名属性相等；期望值为列表时任一命中即满足。
    任一条件属性在 profile 中缺失 -> unknown（待核）；任一不满足 -> mismatched。
    """
    details: list[str] = []
    unknown = False
    for key, expected in (conditions or {}).items():
        actual = _profile_attr(profile, key)
        if actual is None or (isinstance(actual, str) and not actual.strip()):
            unknown = True
            details.append(f"{key} 缺失（期望 {expected!r}）")
            continue
        opts = expected if isinstance(expected, list) else [expected]
        if any(str(actual).strip() == str(o).strip() for o in opts):
            details.append(f"{key}={actual} 满足 {expected!r}")
        else:
            return "mismatched", details + [f"{key}={actual} 不满足期望 {expected!r}"]
    return ("unknown", details) if unknown else ("matched", details)


def _in_effect(version: dict, when) -> bool:
    if when is None:
        return False
    eff = parse_date(version.get("effective_date"))
    exp = parse_date(version.get("expiry_date"))
    if eff is None:
        # 允许仅有失效日的旧版在上界之前有效；无任何日期区间证据的不算生效。
        if exp is not None and when < exp:
            return True
        return False
    if when < eff:
        return False
    if version.get("expiry_date") and exp is None:
        return False
    if exp is not None and when >= exp:
        return False
    return True


def clause_status(code: str, clause_no: str, when, changes: list[dict]) -> dict:
    """局部废止叠加：返回该条文在 when 时点的状态。"""
    for ev in changes:
        if ev.get("event_type") != "partial_repeal":
            continue
        if ev.get("old_code") != code or clause_no not in (ev.get("affected_clauses") or []):
            continue
        eff = parse_date(ev.get("effective_date"))
        if when is None:
            return {"status": "repeal_date_unknown", "event_id": ev.get("event_id"), "new_code": ev.get("new_code")}
        if eff is not None and when < eff:
            return {"status": "not_yet_repealed", "event_id": ev.get("event_id"), "new_code": ev.get("new_code"), "effective_date": ev.get("effective_date")}
        return {"status": "repealed", "event_id": ev.get("event_id"), "new_code": ev.get("new_code"), "effective_date": ev.get("effective_date")}
    return {"status": "not_affected_by_partial_repeal"}


def _issue(kind: str, message: str, **extra) -> dict:
    # extra 中的 code 指涉标准编号，改名 standard_code 避免覆盖问题类型字段 code
    if "code" in extra:
        extra["standard_code"] = extra.pop("code")
    return {"code": kind, "message": message, **extra}


def select(
    profile: dict,
    *,
    versions: list[dict] | None = None,
    changes: list[dict] | None = None,
    clauses: list[dict] | None = None,
    check_stage: str = "selection",
) -> dict:
    if check_stage not in STANDARD_CHECK_STAGES:
        raise ValueError(f"check_stage 非法: {check_stage!r}（应取 STANDARD_CHECK_STAGES）")
    seed = load_seed_records()
    versions = list(versions if versions is not None else seed["versions"])
    changes = list(changes if changes is not None else seed["changes"])
    clauses = list(clauses if clauses is not None else seed["clauses"])
    by_id = {v.get("standard_id"): v for v in versions}
    clauses_by_std: dict[str, list[dict]] = {}
    for c in clauses:
        clauses_by_std.setdefault(c.get("standard_id"), []).append(c)

    project_id = str(profile.get("project_id") or "")
    lot_id = profile.get("lot_id")
    region_raw = profile.get("region", profile.get("province", profile.get("location")))
    region = normalize_region(region_raw)
    date_raw = profile.get("decision_date", profile.get("as_of"))
    decision_date = parse_date(date_raw) if isinstance(date_raw, str) else None
    disciplines = [str(d) for d in (profile.get("disciplines") or [])]
    building_use = profile.get("building_use")
    pinned = [str(c) for c in (profile.get("tender_pinned_codes") or [])]
    source_unavailable = str(profile.get("source_access") or "").lower() == "unavailable"

    issues: list[dict] = []
    available = {v.get("code") for v in versions if v.get("document_status") != "draft_consultation"}
    unresolved_families = set()
    for code in pinned:
        if code not in available:
            unresolved_families.add(family_of_code(code))
            issues.append(_issue("tender_pinned_unknown", f"招标约定版本 {code} 未登记或仅为草案", code=code))
    if region is None:
        issues.append(_issue("location_missing", "标段所在地缺失，地方标准依据输出 pending，不以本机或相邻地区资料代填"))
    elif region == "CN":
        issues.append(_issue("location_missing", "标段仅登记为全国范围、未落实到具体省市，地方标准依据输出 pending"))
    if date_raw is None:
        issues.append(_issue("missing_decision_date", "核定项目时点（decision_date）缺失，不以本机日期代填，版本输出 pending"))
    elif decision_date is None:
        issues.append(_issue("invalid_decision_date", f"decision_date 格式非法: {date_raw!r}（应为 YYYY-MM-DD）"))
    if source_unavailable:
        issues.append(_issue(
            "source_unavailable",
            "标准来源网页不可用：使用本地登记与上次查验时间离线判定，正式引用前须复核",
            last_checked_at=profile.get("last_checked_at"),
        ))

    decisions: list[dict] = []
    excluded_decisions: list[dict] = []
    clause_index: list[dict] = []

    def add_decision(status: str, version: dict | None, reason: str, unresolved=None, clause_refs=None, code=None, standard_id=None):
        dec = make_decision(
            project_id=project_id or "（项目编号待登记）",
            lot_id=lot_id,
            standard=version,
            standard_id=standard_id,
            code=code if code is not None else (version or {}).get("code"),
            status=status,
            decision_date=date_raw if isinstance(date_raw, str) else None,
            check_stage=check_stage,
            reason=reason,
            unresolved=list(unresolved or []),
            affected_block_ids=list(profile.get("affected_block_ids") or []),
            clause_refs=list(clause_refs or []),
        )
        if version is not None and standard_id is None:
            dec["standard_id"] = version.get("standard_id")
        (decisions if status != "excluded" else excluded_decisions).append(dec)
        return dec

    # 逐版本初筛（地域 -> 专业 -> 用途 -> 条文条件）
    prelim: dict[str, dict] = {}  # standard_id -> {version, outcome, reasons, clause_refs, clause_evals}
    for v in versions:
        vid = v.get("standard_id")
        entry: dict = {"version": v, "outcome": "candidate", "reasons": [], "clause_refs": [], "clause_evals": []}
        prelim[vid] = entry
        eff_raw = v.get("effective_date")
        exp_raw = v.get("expiry_date")
        if v.get("document_status") == "pending_code_conflict":
            entry["outcome"] = "pending"
            entry["reasons"].append(
                "code_conflict: 编号前缀冲突，两种写法待主管部门复核后引用"
            )
        elif v.get("document_status") != "draft_consultation":
            if eff_raw not in (None, "") and parse_date(eff_raw) is None:
                entry["outcome"] = "pending"
                entry["reasons"].append(
                    f"effective_date_invalid: {v.get('code')} 实施日非法 {eff_raw!r}，版本输出 pending"
                )
            elif exp_raw not in (None, "") and parse_date(exp_raw) is None:
                entry["outcome"] = "pending"
                entry["reasons"].append(
                    f"expiry_date_invalid: {v.get('code')} 失效日非法 {exp_raw!r}，版本输出 pending"
                )
            elif not eff_raw and not exp_raw:
                entry["outcome"] = "pending"
                entry["reasons"].append(
                    f"effective_date_unknown: {v.get('code')} 无实施日/失效日证据，版本输出 pending"
                )
        if v.get("document_status") == "draft_consultation":
            entry["outcome"] = "excluded"
            entry["reasons"].append("draft_consultation: 征求意见稿始终隔离，不作现行引用")
            continue
        # 地域
        vregion = normalize_region(v.get("region"))
        if vregion != "CN":
            if region is None or region == "CN":
                entry["outcome"] = "pending"
                entry["reasons"].append(f"location_missing: 标段所在地缺失，{v.get('code')} 属地依据待定")
            elif vregion != region:
                entry["outcome"] = "excluded"
                entry["reasons"].append(f"region_mismatch: {v.get('code')} 为 {vregion} 地方标准，标段所在地为 {region}")
                continue
        # 专业
        vdisc = v.get("disciplines") or []
        if vdisc:
            if not disciplines:
                if entry["outcome"] == "candidate":
                    entry["outcome"] = "pending"
                entry["reasons"].append("discipline_unknown: 项目专业未登记，无法筛选")
            elif not any(_text_match(d, vdisc) for d in disciplines):
                entry["outcome"] = "excluded"
                entry["reasons"].append(f"discipline_mismatch: 项目专业 {disciplines} 与 {v.get('code')} 专业 {vdisc} 不匹配")
        # 用途
        uses = v.get("applicable_uses") or []
        if uses and building_use:
            if not _text_match(str(building_use), uses):
                entry["outcome"] = "excluded"
                entry["reasons"].append(f"use_mismatch: 工程用途 {building_use} 不在 {v.get('code')} 适用范围 {uses}")
        elif uses and not building_use:
            if entry["outcome"] == "candidate":
                entry["outcome"] = "pending"
            entry["reasons"].append("use_unknown: 工程用途未登记，适用范围待核")
        # 条文结构化条件（门槛条文）
        std_clauses = clauses_by_std.get(vid, [])
        evals = []
        for c in std_clauses:
            st, detail = eval_conditions(c.get("include_conditions") or {}, profile)
            ex_st, ex_detail = ("none", []) if not (c.get("exclude_conditions")) else eval_conditions(c["exclude_conditions"], profile)
            final = "mismatched" if ex_st == "matched" else st
            if ex_st == "unknown" and st == "matched":
                final = "unknown"
            evals.append({"clause": c, "status": final, "detail": detail + ([f"排除条件命中: {ex_detail}"] if ex_st == "matched" else [])})
        entry["clause_evals"] = evals
        if evals and entry["outcome"] == "candidate":
            statuses = [e["status"] for e in evals]
            if all(s == "mismatched" for s in statuses):
                entry["outcome"] = "excluded"
                bad = "; ".join(f"{e['clause'].get('clause_no')}: {e['detail'][-1] if e['detail'] else ''}" for e in evals)
                entry["reasons"].append(f"clause_condition_mismatch: {v.get('code')} 条文适用条件不满足（{bad}）")
            elif any(s == "unknown" for s in statuses) and not any(s == "matched" for s in statuses):
                entry["outcome"] = "pending"
                entry["reasons"].append(f"clause_condition_unknown: {v.get('code')} 条文适用条件所需项目属性缺失")

    # 按系列（family）解版本：招标约定 -> 过渡 -> 日期生效区间
    families: dict[str, list[dict]] = {}
    for v in versions:
        families.setdefault(v.get("family") or family_of_code(v.get("code", "")), []).append(v)

    mandatory_conflicts = profile.get("mandatory_conflicts") or []
    transition_context = dict(profile.get("transition_context") or {})

    for fam, fam_versions in families.items():
        entries = [prelim[v.get("standard_id")] for v in fam_versions]
        # 征求意见稿直接排除（每条单独留痕）
        for e in entries:
            if e["outcome"] == "excluded" and e["version"].get("document_status") == "draft_consultation":
                add_decision("excluded", e["version"], e["reasons"][0])
        live = [e for e in entries if e["version"].get("document_status") != "draft_consultation"]
        candidates = [e for e in live if e["outcome"] == "candidate"]
        pendings = [e for e in live if e["outcome"] == "pending"]
        excluded_es = [e for e in live if e["outcome"] == "excluded"]

        def emit_clause_refs(e: dict, decision_status: str) -> list[dict]:
            refs = []
            for ev in e["clause_evals"]:
                c = ev["clause"]
                if ev["status"] == "mismatched":
                    cstatus = "excluded_condition_mismatch"
                elif ev["status"] == "unknown":
                    cstatus = "pending_condition_unknown"
                elif decision_status == "selected":
                    cstatus = "applicable_verified" if (c.get("page") is not None and c.get("review_status") == "verified") else "applicable_summary_only"
                else:
                    cstatus = "pending_verification"
                repeal = clause_status(
                    str(e["version"].get("code") or ""),
                    str(c.get("clause_no") or ""),
                    decision_date,
                    changes,
                )
                if repeal["status"] == "repealed":
                    cstatus = "repealed"
                elif repeal["status"] == "repeal_date_unknown":
                    cstatus = "pending_repeal_date"
                ref = {
                    "standard_code": e["version"].get("code"),
                    "standard_id": e["version"].get("standard_id"),
                    "clause_no": c.get("clause_no"),
                    "status": cstatus,
                    "page": c.get("page"),
                    "unit": c.get("unit"),
                    "value": c.get("value"),
                    "review_status": c.get("review_status"),
                    "summary": c.get("excerpt_summary"),
                    "detail": ev["detail"],
                    "repeal": repeal,
                }
                refs.append(ref)
                clause_index.append(ref)
            return refs

        chosen = None
        chosen_reason = ""
        chosen_unresolved: list[str] = []
        hard_pending: list[str] = []

        pinned_here = [e for e in live if e["version"].get("code") in pinned]
        if len(pinned_here) > 1 or any(family_of_code(v["code"]) in unresolved_families for v in fam_versions):
            reason = f"{fam} 招标指定版本缺失或冲突，待人工核定"
            if len(pinned_here) > 1:
                issues.append(_issue("tender_pinned_conflict", reason, family=fam))
            for e in live:
                add_decision("pending", e["version"], reason, unresolved=[reason])
            continue
        if pinned_here and not candidates and not pendings and excluded_es:
            issues.append(_issue("tender_pinned_conflict", f"{fam} 招标约定版本被项目条件排除", family=fam))
            # 招标约定版本被地域/专业排除：保留排除留痕，不改选其他版本冒充约定
            for e in excluded_es:
                add_decision("excluded", e["version"], "; ".join(e["reasons"]))
            continue
        if pinned_here:
            pe = pinned_here[0]
            pv = pe["version"]
            if decision_date is None:
                hard_pending.append(
                    "missing_decision_date: 无核定项目时点，约定版本有效性待核"
                )
                issues.append(
                    _issue(
                        "missing_decision_date",
                        f"招标约定版本 {pv.get('code')} 缺少核定项目时点，输出 pending",
                        code=pv.get("code"),
                    )
                )
            elif pe["outcome"] == "excluded":
                hard_pending.append(f"tender_pinned_excluded: 招标约定 {pv.get('code')} 与项目条件不匹配，提交问题不改选")
                issues.append(_issue("tender_pinned_conflict", f"招标约定版本 {pv.get('code')} 被排除，须人工裁决", code=pv.get("code")))
            elif not _in_effect(pv, decision_date):
                hard_pending.append(f"tender_pinned_not_effective: 招标约定 {pv.get('code')} 在 {date_raw} 不在有效区间，须按过渡/招标约定裁决，不静默切换")
                issues.append(_issue("tender_pinned_not_effective", f"招标约定 {pv.get('code')} 在核定项目时点无效", code=pv.get("code")))
            else:
                chosen = pe
                chosen_reason = f"tender_pinned: 按招标约定采用 {pv.get('code')}"

        if chosen is None and not hard_pending:
            # 过渡事件优先于纯日期逻辑
            trans = [ev for ev in changes if ev.get("event_type") == "transition"
                     and (ev.get("new_code") in {v.get("code") for v in fam_versions}
                          or ev.get("old_code") in {v.get("code") for v in fam_versions})]
            for ev in trans:
                cond = ev.get("condition") or {}
                key = ev.get("condition_key")
                merged = {**profile, **transition_context}
                if cond:
                    st, detail = eval_conditions(cond, merged)
                    if st == "unknown":
                        hard_pending.append(f"transition_unknown: 过渡条件 {detail}，须核定后计算版本")
                        issues.append(_issue("transition_unknown", f"{fam} 过渡条件未知，版本输出 pending", family=fam))
                        break
                    if st == "matched" and ev.get("new_code"):
                        target = next(
                            (
                                e
                                for e in live
                                if e["version"].get("code") == ev["new_code"]
                                and e["outcome"] != "excluded"
                            ),
                            None,
                        )
                        if target is not None:
                            chosen = target
                            chosen_reason = f"transition_applied: 过渡条件满足（{ev.get('note', '')}），采用 {ev['new_code']}"
                        else:
                            hard_pending.append(
                                f"transition_target_unavailable: 过渡目标 {ev['new_code']} 未通过地域/专业初筛"
                            )
                            issues.append(
                                _issue(
                                    "transition_target_unavailable",
                                    f"{fam} 过渡目标 {ev['new_code']} 不可用，版本输出 pending",
                                    family=fam,
                                )
                            )
                        break
                    # 不满足则继续日期逻辑
                elif key:
                    if merged.get(key) is None:
                        hard_pending.append(f"transition_unknown: 过渡条件字段 {key} 未知")
                        issues.append(_issue("transition_unknown", f"{fam} 过渡条件未知，版本输出 pending", family=fam))
                        break
                    if str(merged.get(key)) == str(ev.get("note", "")):
                        pass
                else:
                    hard_pending.append("transition_unknown: 过渡事件无结构化条件，适用性待核")
                    issues.append(_issue("transition_unknown", f"{fam} 过渡条件未知，版本输出 pending", family=fam))
                    break

        if chosen is None and not hard_pending:
            if pendings and not candidates:
                # 地点/用途/条文条件未知：以最新候选版本代表输出 pending（保留全部原因）
                rep = sorted(pendings, key=lambda e: e["version"].get("effective_date") or "")[-1]
                reasons = [r for e in pendings for r in e["reasons"]]
                hard_pending_refs = emit_clause_refs(rep, "pending")
                add_decision("pending", rep["version"], f"pending: {fam} 适用条件未核定", unresolved=reasons, clause_refs=hard_pending_refs)
                for e in pendings:
                    if e is not rep:
                        emit_clause_refs(e, "pending")
                for e in excluded_es:
                    add_decision("excluded", e["version"], "; ".join(e["reasons"]))
                continue
            if decision_date is None:
                rep_pool = candidates or pendings
                if rep_pool:
                    rep = sorted(rep_pool, key=lambda e: e["version"].get("effective_date") or "")[-1]
                    hard_pending.append("missing_decision_date: 无核定项目时点，版本输出 pending，不以本机日期代填")
                    emit_clause_refs(rep, "pending")
                    add_decision("pending", rep["version"], hard_pending[0], unresolved=hard_pending, clause_refs=[])
                    for e in rep_pool:
                        if e is not rep:
                            emit_clause_refs(e, "pending")
                    for e in excluded_es:
                        add_decision("excluded", e["version"], "; ".join(e["reasons"]))
                    continue
            else:
                in_eff = [e for e in candidates if _in_effect(e["version"], decision_date)]
                if in_eff:
                    chosen = sorted(in_eff, key=lambda e: e["version"].get("effective_date") or "")[-1]
                    chosen_reason = f"effective_at_decision_date: {chosen['version'].get('code')} 于 {date_raw} 有效"
                elif candidates:
                    future = [e for e in candidates if parse_date(e["version"].get("effective_date")) and decision_date < parse_date(e["version"].get("effective_date"))]
                    if future:
                        rep = sorted(future, key=lambda e: e["version"].get("effective_date"))[0]
                        reasons = [f"not_yet_effective: {rep['version'].get('code')} 实施日在 {rep['version'].get('effective_date')} 之后"]
                        emit_clause_refs(rep, "pending")
                        add_decision("pending", rep["version"], reasons[0], unresolved=reasons)
                        for e in candidates:
                            if e is not rep:
                                add_decision("excluded", e["version"], f"not_yet_effective: {e['version'].get('code')} 尚未实施")
                        for e in excluded_es:
                            add_decision("excluded", e["version"], "; ".join(e["reasons"]))
                        for e in pendings:
                            refs = emit_clause_refs(e, "pending")
                            add_decision(
                                "pending",
                                e["version"],
                                "pending: 日期或适用条件未核定",
                                unresolved=list(e["reasons"]),
                                clause_refs=refs,
                            )
                        continue
                    rep = sorted(candidates, key=lambda e: e["version"].get("effective_date") or "")[-1]
                    reasons = [f"version_expired: {fam} 各版本在 {date_raw} 均已失效且无登记的现行替代版本"]
                    add_decision("pending", rep["version"], reasons[0], unresolved=reasons)
                    for e in excluded_es:
                        add_decision("excluded", e["version"], "; ".join(e["reasons"]))
                    for e in pendings:
                        refs = emit_clause_refs(e, "pending")
                        add_decision(
                            "pending",
                            e["version"],
                            "pending: 日期或适用条件未核定",
                            unresolved=list(e["reasons"]),
                            clause_refs=refs,
                        )
                    continue

        if hard_pending and chosen is None:
            rep_pool = pinned_here or candidates or pendings or live
            rep = rep_pool[0] if rep_pool else None
            if rep is not None:
                refs = emit_clause_refs(rep, "pending")
                add_decision("pending", rep["version"], "; ".join(hard_pending), unresolved=list(hard_pending), clause_refs=refs)
                for e in live:
                    if e is not rep and e["outcome"] == "excluded":
                        add_decision("excluded", e["version"], "; ".join(e["reasons"]))
            continue

        # R3.7：pending 条目不得误置 selected——过渡命中（chosen 来自
        # transition）只说明条件满足，不代表地点/条文适用性已核定；
        # outcome==pending 且非日期逻辑确证（effective_at_decision_date
        # 或 tender_pinned）时降级为 pendingdecision，不写 selected。
        if chosen is not None and chosen.get("outcome") == "pending":
            _confirmed = bool(decision_date is not None and _in_effect(chosen["version"], decision_date))
            _pinned = bool(pinned_here and chosen in pinned_here)
            if not (_confirmed or _pinned):
                hard_pending.append("pending_not_confirmed: 适用条件未核定，不冒充已选用")
        if chosen is not None and not hard_pending:
            cv = chosen["version"]
            # 编号冲突标准永不 selected
            if cv.get("document_status") == "pending_code_conflict":
                refs = emit_clause_refs(chosen, "pending")
                add_decision("pending", cv, "code_conflict: 编号前缀冲突，两种写法待主管部门复核后引用",
                             unresolved=["编号前缀冲突（pending）"], clause_refs=refs)
                for e in live:
                    if e is not chosen and e["outcome"] == "excluded":
                        add_decision("excluded", e["version"], "; ".join(e["reasons"]))
                continue
            # 强制冲突：提交问题，不取较大/较小值
            conflict_hit = [m for m in mandatory_conflicts if str(m.get("code") or m.get("standard_code") or "") == cv.get("code")]
            if conflict_hit:
                msgs = [str(m.get("description") or m.get("message") or "强制约束与招标要求冲突") for m in conflict_hit]
                issues.append(_issue("mandatory_conflict", f"{cv.get('code')} 强制约束与招标要求冲突，提交问题待裁决（不取较大/较小值）", code=cv.get("code")))
                refs = emit_clause_refs(chosen, "pending")
                add_decision("pending", cv, "mandatory_conflict: " + "；".join(msgs), unresolved=msgs, clause_refs=refs)
                for e in live:
                    if e is not chosen and e["outcome"] == "excluded":
                        add_decision("excluded", e["version"], "; ".join(e["reasons"]))
                continue
            unresolved = list(cv.get("unresolved") or []) + list(chosen["reasons"])
            if cv.get("mandatory_kind") == "unknown":
                unresolved.append("强制属性待核实")
            # 仅有公告/摘要、无已验证条文页码时保留待核提示（不阻断版本选用，但技术数值不得引用）
            std_clauses = clauses_by_std.get(cv.get("standard_id"), [])
            has_verified = any(c.get("page") is not None and c.get("review_status") == "verified" for c in std_clauses)
            if not has_verified:
                unresolved.append("条文级原文页码待核：仅有公告/摘要登记，技术数值不得进入正文引用")
            if source_unavailable:
                unresolved.append("source_unavailable: 网页不可用，使用本地登记离线判定（上次查验时间见结果元数据）")
            refs = emit_clause_refs(chosen, "selected")
            add_decision("selected", cv, chosen_reason, unresolved=unresolved, clause_refs=refs)
            for e in live:
                if e is chosen:
                    continue
                ev = e["version"]
                if e["outcome"] == "excluded":
                    add_decision("excluded", ev, "; ".join(e["reasons"]))
                else:
                    exp = parse_date(ev.get("expiry_date"))
                    eff = parse_date(ev.get("effective_date"))
                    if exp is not None and decision_date is not None and decision_date >= exp:
                        add_decision("excluded", ev, f"replaced: {ev.get('code')} 已由替代事件失效（失效首日 {ev.get('expiry_date')}）")
                    elif eff is not None and decision_date is not None and decision_date < eff:
                        add_decision("excluded", ev, f"not_yet_effective: {ev.get('code')} 尚未实施（实施日 {ev.get('effective_date')}）")
                    else:
                        add_decision("excluded", ev, f"superseded_by_selected: 同系列选用 {cv.get('code')}")
            continue

        # 无候选且无其他分支：全部排除留痕
        for e in live:
            if e["outcome"] == "excluded":
                add_decision("excluded", e["version"], "; ".join(e["reasons"]))

    # 引用条文核查（局部废止叠加，精确到条）
    cited = profile.get("cited_clauses") or []
    for item in cited:
        code = str(item.get("code") or item.get("standard_code") or "")
        clause_no = str(item.get("clause_no") or item.get("clause") or "")
        st = clause_status(code, clause_no, decision_date, changes)
        clause_index.append({
            "standard_code": code,
            "standard_id": next((v.get("standard_id") for v in versions if v.get("code") == code), None),
            "clause_no": clause_no,
            "status": st["status"],
            "source": "cited",
            "value": item.get("value"),
            "unit": item.get("unit"),
            "effective_date": st.get("effective_date"),
            "repealing_standard_code": st.get("new_code"),
            "event_id": st.get("event_id"),
        })
        if st["status"] == "repealed":
            issues.append(_issue("repealed_clause_cited", f"引用已废止条文 {code} 第 {clause_no} 条（由 {st.get('new_code')} 公告废止）", code=code, clause_no=clause_no))

    # 变更影响清单（整本事件先行，局部事件随后）
    change_impact: list[dict] = []
    selected_codes = {d.get("code") for d in decisions if d.get("status") == "selected"}
    for ev in changes:
        if ev.get("event_type") in ("replace", "revision"):
            eff = parse_date(ev.get("effective_date"))
            state = "unknown_date"
            if decision_date is not None and eff is not None:
                state = "effective" if decision_date >= eff else "scheduled"
            _in_profile = bool(profile) and (
                (ev.get("new_code") and ev.get("new_code") in selected_codes)
                or (ev.get("old_code") and ev.get("old_code") in selected_codes)
            )
            _effective_scope = (
                decision_date is not None and eff is not None and decision_date >= eff
                and _in_profile
            )
            if _in_profile or _effective_scope:
                change_impact.append({
                    "event_id": ev.get("event_id"), "event_type": ev.get("event_type"),
                    "old_code": ev.get("old_code"), "new_code": ev.get("new_code"),
                    "effective_date": ev.get("effective_date"), "state": state,
                    "note": ev.get("note"),
                    "affected_block_ids": list(profile.get("affected_block_ids") or []),
                })
        elif ev.get("event_type") == "partial_repeal":
            hit = [c for c in clause_index if c.get("status") == "repealed" and c.get("repealing_standard_code") == ev.get("new_code")]
            if hit:
                change_impact.append({
                    "event_id": ev.get("event_id"), "event_type": "partial_repeal",
                    "old_code": ev.get("old_code"), "new_code": ev.get("new_code"),
                    "affected_clauses": ev.get("affected_clauses"),
                    "effective_date": ev.get("effective_date"), "state": "effective",
                    "note": ev.get("note"),
                    "affected_block_ids": list(profile.get("affected_block_ids") or []),
                })

    all_decisions = decisions + excluded_decisions
    return {
        "format": "tenderblueprint-standards-selection",
        "format_version": FORMAT_VERSIONS["standards_records"],
        "project_id": project_id,
        "lot_id": lot_id,
        "region": region,
        "decision_date": date_raw if isinstance(date_raw, str) else None,
        "check_stage": check_stage,
        "selected": [d for d in decisions if d.get("status") == "selected"],
        "excluded": excluded_decisions,
        "pending": [d for d in decisions if d.get("status") == "pending"],
        "decisions": all_decisions,
        "clause_index": clause_index,
        "change_impact": change_impact,
        "issues": issues,
        "last_checked_at": profile.get("last_checked_at"),
        "counts": {
            "selected": sum(1 for d in all_decisions if d.get("status") == "selected"),
            "excluded": sum(1 for d in all_decisions if d.get("status") == "excluded"),
            "pending": sum(1 for d in all_decisions if d.get("status") == "pending"),
        },
    }


def select_for_segments(profiles: list[dict], **kw) -> dict:
    """跨省/多标段：每个标段独立运行并汇总，地区不同才标记 cross_province。"""
    results = [select(p, **kw) for p in profiles]
    regions = sorted({r.get("region") for r in results if r.get("region")})
    return {
        "format": "tenderblueprint-standards-selection",
        "format_version": FORMAT_VERSIONS["standards_records"],
        "segments": results,
        "cross_province": len(regions) > 1,
        "regions": regions,
        "counts": {
            "segments": len(results),
            "selected": sum(r["counts"]["selected"] for r in results),
            "excluded": sum(r["counts"]["excluded"] for r in results),
            "pending": sum(r["counts"]["pending"] for r in results),
        },
    }


def public_codes_for_recheck(decisions_or_result) -> list[str]:
    """联网复核只发送公开标准编号，不传项目资料（无 project_id 等字段）。"""
    items = decisions_or_result.get("decisions", []) if isinstance(decisions_or_result, dict) else list(decisions_or_result or [])
    codes: list[str] = []
    for d in items:
        code = d.get("code")
        if code and code not in codes:
            codes.append(code)
    return codes


def _verified_value(ref: dict, index: list[dict], code: str, clause_no: str) -> bool:
    """数值和单位须同时命中已核定、可定位且适用的条文。"""
    if not clause_no or not str(ref.get("unit") or "").strip() or isinstance(ref["value"], bool):
        return False
    return any(
        entry.get("status") == "applicable_verified"
        and entry.get("review_status") == "verified"
        and entry.get("standard_code") == code
        and entry.get("clause_no") == clause_no
        and str(entry.get("page") or "").strip()
        and str(entry.get("summary") or "").strip()
        and entry.get("unit") == ref["unit"]
        and not isinstance(entry.get("value"), bool)
        and entry.get("value") == ref["value"]
        for entry in index
    )


def check(
    *,
    stage: str,
    profile: dict | None = None,
    result: dict | None = None,
    blocks: list[dict] | None = None,
    last_checked_at: str | None = None,
    checked_at: str | None = None,
    **select_kw,
) -> dict:
    """三处检查：selection（选材）/ content（成稿）/ formal_export（正式导出）。

    - selection：只校验选用判定本身可复算（日期/地点等缺失已转 pending 与 issues）。
    - content：追加已废止条文引用、仅有摘要却写入数值等成稿阻断项。
    - formal_export：pending 决定、废止引用、编号冲突、强制冲突、
      无查验时间等均为阻断项；passed 为真才可正式导出。
    """
    if stage not in STANDARD_CHECK_STAGES:
        raise ValueError(f"stage 非法: {stage!r}（应取 STANDARD_CHECK_STAGES）")
    if result is None:
        if profile is None:
            raise ValueError("check 需要 profile 或 result")
        result = select(profile, check_stage=stage, **select_kw)
    blockers: list[dict] = []
    blockers.extend(i for i in result.get("issues", []) if i.get("code") == "tender_pinned_unknown")
    warnings: list[dict] = []
    clause_index = result.get("clause_index", [])
    repealed = [c for c in clause_index if c.get("status") == "repealed"]
    for c in repealed:
        blockers.append(_issue("repealed_clause_cited", f"引用已废止条文 {c.get('standard_code')} 第 {c.get('clause_no')} 条", clause_no=c.get("clause_no"), code=c.get("standard_code")))
    refs = list(blocks or []) + [c for c in clause_index if c.get("source") == "cited"]
    if refs:
        changes = select_kw.get("changes")
        if changes is None:
            changes = load_seed_records()["changes"]
        when = parse_date(result.get("decision_date"))
        for b in refs:
            code = str(b.get("standard_code") or b.get("code") or "").strip()
            clause_no = str(b.get("clause_no") or b.get("clause") or "").strip()
            if not code:
                blockers.append(_issue("standard_code_missing", "条文引用缺少标准编号", block_id=b.get("block_id")))
            if b.get("value") is not None and not _verified_value(b, clause_index, code, clause_no):
                blockers.append(_issue("summary_only_numeric", f"{code} 第 {clause_no} 条缺少与数值及单位一致的已核原文依据",
                                       block_id=b.get("block_id"), code=code, clause_no=clause_no))
            status = clause_status(code, clause_no, when, changes)["status"]
            if status == "repealed" or any(r.get("standard_code") == code and str(r.get("clause_no")) == clause_no for r in repealed):
                blockers.append(_issue("block_cites_repealed_clause", f"正文块 {b.get('block_id')} 引用已废止条文 {code} 第 {clause_no} 条，审核失效须重算", block_id=b.get("block_id")))
    if stage in ("content", "formal_export"):
        for c in clause_index:
            if c.get("value") is not None and c.get("status") == "applicable_summary_only":
                blockers.append(_issue("summary_only_numeric", f"{c.get('standard_code')} 第 {c.get('clause_no')} 条仅有摘要登记却写入数值，须核原文页码后引用", clause_no=c.get("clause_no")))
    pending = [d for d in result.get("decisions", []) if d.get("status") == "pending"]
    for d in pending:
        warnings.append(_issue("pending_decision", f"{d.get('code')} 待核：{'; '.join(d.get('unresolved') or [])}", code=d.get("code")))
    if stage == "formal_export":
        for d in pending:
            blockers.append(_issue("pending_blocks_export", f"{d.get('code')} 仍为 pending，不得正式导出", code=d.get("code")))
        for i in result.get("issues", []):
            if i.get("code") in ("mandatory_conflict", "transition_unknown", "tender_pinned_not_effective", "tender_pinned_conflict"):
                # R3.7：标准编号写入 standard_code（旧写法 code= 覆盖
                # 问题类型字段，blockers 的 code 变成标准号而非问题类型）。
                blockers.append(_issue(i["code"], i.get("message", ""), standard_code=i.get("standard_code")))
        effective_checked = checked_at or last_checked_at or result.get("last_checked_at")
        if not effective_checked:
            blockers.append(_issue("missing_check_time", "正式导出缺少上次查验时间，离线状态不可追溯"))
    effective_checked = checked_at or last_checked_at or result.get("last_checked_at")
    return {
        "stage": stage,
        "passed": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "selected": result.get("selected", []),
        "excluded": result.get("excluded", []),
        "pending": pending,
        "clause_index": clause_index,
        "change_impact": result.get("change_impact", []),
        "issues": result.get("issues", []),
        "last_checked_at": effective_checked,
        "checked_at": checked_at,
        "counts": result.get("counts", {}),
    }


def check_project(*, stage: str, profile: dict | None, blocks: list[dict],
                  expected_digest: str | None = None) -> dict:
    """按当前标准库复算。成稿摘要覆盖画像、正文引用和版本事件，正式导出必须一致。"""
    if stage not in STANDARD_CHECK_STAGES:
        raise ValueError(f"无效标准核查阶段 {stage!r}")
    refs = list(blocks)
    if any(not str(b.get("standard_code") or b.get("code") or "").strip() for b in refs):
        return {"stage": stage, "passed": False, "digest": None, "skipped": False,
                "blockers": [_issue("standard_code_missing", "条文引用缺少标准编号")]}
    if profile is None and not refs and expected_digest is None:
        return {"stage": stage, "passed": True, "blockers": [], "digest": None, "skipped": True}
    seed = load_seed_records()
    records = {k: seed[k] for k in ("versions", "changes", "clauses")}
    digest = hashlib.sha256(json.dumps(
        [profile, refs, records], sort_keys=True, ensure_ascii=False, allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    report = check(stage=stage, profile=profile or {}, blocks=refs, **records)
    blockers = report["blockers"]
    if not profile:
        blockers.append(_issue("standards_profile_missing", "存在标准引用，缺少项目画像"))
    if stage == "formal_export":
        if expected_digest != digest:
            blockers.append(_issue("standards_binding_stale", "标准核查摘要缺失或变化，须重新成稿审核"))
        selected = {d["code"] for d in report["selected"]}
        for ref in refs + list((profile or {}).get("cited_clauses") or []):
            code = ref.get("standard_code") or ref.get("code")
            if code not in selected:
                blockers.append(_issue("standard_not_selected", f"引用版本 {code} 未通过选用核定", code=code))
    return {**report, "passed": not blockers, "digest": digest, "skipped": False}


def impact_of_update(previous_decisions: list[dict], current_result: dict, blocks: list[dict]) -> dict:
    """标准状态更新后反查使用块：版本变更或条文废止的块审核失效（expired）。"""
    current_by_family: dict[str, dict] = {}
    for d in current_result.get("decisions", []):
        if d.get("status") == "selected":
            current_by_family.setdefault(d.get("family") or family_of_code(d.get("code") or ""), d)
    repealed_keys = {(c.get("standard_code"), str(c.get("clause_no"))) for c in current_result.get("clause_index", []) if c.get("status") == "repealed"}
    version_diff: list[dict] = []
    prev_selected = {}
    for d in previous_decisions or []:
        if d.get("status") == "selected":
            fam = d.get("family") or family_of_code(d.get("code") or "")
            prev_selected[fam] = d
            cur = current_by_family.get(fam)
            if cur and cur.get("code") != d.get("code"):
                version_diff.append({"family": fam, "old_code": d.get("code"), "new_code": cur.get("code")})
    affected: list[dict] = []
    seen: set[str] = set()
    for b in blocks or []:
        bid = str(b.get("block_id") or "")
        if not bid or bid in seen:
            continue
        code = str(b.get("code") or b.get("standard_code") or "")
        clause_no = str(b.get("clause_no") or b.get("clause") or "")
        fam = family_of_code(code) if code else ""
        reasons: list[str] = []
        if code and clause_no and (code, clause_no) in repealed_keys:
            reasons.append(f"条文废止: {code} 第 {clause_no} 条")
        # 编号前缀变更时 family 与基号不一致（如 DGJ32/J 184 -> DB32/T 4301），双路匹配
        prev = next((d for d in prev_selected.values()
                     if fam in {d.get("family"), family_of_code(d.get("code") or "")} or code == d.get("code")), None)
        cur = next((d for d in current_by_family.values()
                    if prev is not None and (d.get("family") == prev.get("family")
                        or family_of_code(d.get("code") or "") == family_of_code(prev.get("code") or ""))), None)
        if prev and cur and prev.get("code") != cur.get("code") and (not code or family_of_code(code) == fam or code == prev.get("code")):
            reasons.append(f"版本变更: {prev.get('code')} -> {cur.get('code')}")
        if reasons:
            seen.add(bid)
            affected.append({
                "block_id": bid,
                "prior_review_status": b.get("review_status"),
                "review_status_after": "expired",
                "reasons": reasons,
            })
    return {
        "version_diff": version_diff,
        "affected_blocks": affected,
        "change_impact": current_result.get("change_impact", []),
    }


def save_last_check_time(path: Path, when: str) -> Path:
    """离线保存上次查验时间（UTF-8 JSON）。"""
    if parse_date(when) is None:
        raise ValueError(f"查验时间格式非法: {when!r}（应为 YYYY-MM-DD）")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"last_checked_at": when}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_last_check_time(path: Path) -> str | None:
    path = Path(path)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data.get("last_checked_at") if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def render_selection_tables(result: dict) -> str:
    """输出选用表、排除表、条文引用索引、变更影响清单（Markdown）。"""
    lines: list[str] = ["## 选用表", "", "| 标准编号 | 状态 | 理由 | 未解决 |", "|---|---|---|---|"]
    for d in result.get("selected", []):
        lines.append(f"| {_cell(d.get('code'))} | {_cell(d.get('status'))} | {_cell(d.get('reason'))} | {_cell('; '.join(d.get('unresolved') or []))} |")
    lines += ["", "## 待核表", "", "| 标准编号 | 状态 | 原因 |", "|---|---|---|"]
    for d in result.get("pending", []):
        lines.append(f"| {_cell(d.get('code'))} | {_cell(d.get('status'))} | {_cell('; '.join(d.get('unresolved') or []) or d.get('reason'))} |")
    lines += ["", "## 排除表", "", "| 标准编号 | 状态 | 理由 |", "|---|---|---|"]
    for d in result.get("excluded", []):
        lines.append(f"| {_cell(d.get('code'))} | {_cell(d.get('status'))} | {_cell(d.get('reason'))} |")
    lines += ["", "## 条文引用索引", "", "| 标准编号 | 条号 | 状态 | 页码 | 单位 | 复核状态 |", "|---|---|---|---|---|---|"]
    for c in result.get("clause_index", []):
        lines.append(f"| {_cell(c.get('standard_code'))} | {_cell(c.get('clause_no'))} | {_cell(c.get('status'))} | {_cell(c.get('page'))} | {_cell(c.get('unit'))} | {_cell(c.get('review_status'))} |")
    lines += ["", "## 变更影响清单", "", "| 事件 | 旧版本 | 新版本 | 实施日 | 状态 | 受影响块 |", "|---|---|---|---|---|---|"]
    for ev in result.get("change_impact", []):
        lines.append(f"| {_cell(ev.get('event_type'))} | {_cell(ev.get('old_code'))} | {_cell(ev.get('new_code'))} | {_cell(ev.get('effective_date'))} | {_cell(ev.get('state'))} | {_cell(', '.join(ev.get('affected_block_ids') or []))} |")
    return "\n".join(lines) + "\n"


__all__ = [
    "REGION_ALIASES",
    "check",
    "clause_status",
    "eval_conditions",
    "impact_of_update",
    "load_last_check_time",
    "normalize_region",
    "public_codes_for_recheck",
    "render_selection_tables",
    "save_last_check_time",
    "select",
    "select_for_segments",
]
