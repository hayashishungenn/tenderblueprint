"""真实 composition request 生成（S43）。

请求只从项目事实（快照字段 + 工程事实/显式 facts）与有效要求
（effective.py 产物）生成：条件（conditions）只能来自项目事实的
显式取值，禁止从候选模块反推「本项目必然具备某施工条件」——
本模块不读任何模块/内容包，``validate_composition_request`` 对
无事实出处条件显式报错。工期日历天与工作日分列保存，缺换算依据
不合并、不换算；招标页限（快照）优先于用户偏好，二者分列登记。

输出请求可直接被 distill.compose.normalize_request 接受
（document/visual/both 三种模式共用同一要求与事实，仅 mode 不同）。
冲突各产出一条可追溯开放问题：工期口径、屋面材料、图册页限偏好。
状态字符串取 contracts（审核状态）与既有 open-question 口径
（status=open），不另造同义值。
"""

from __future__ import annotations

import copy
from pathlib import Path

from ..contracts import REVIEW_STATUSES, stable_id
from .snapshot import build_snapshot_from_project, field_value, load_snapshot

_MODES = ("document", "visual", "both")
_CLASS_TO_CATEGORY = {
    "technical_mandatory": "MAND",
    "disqualifying": "DISQ",
    "scoring": "SCORE",
    "format": "FORMAT",
    "general": "REQ",
    "separate": "OTHER",
}
_FACT_KEYS = (
    "region", "engineering_type", "construction_nature", "purpose",
    "bid_mode", "title", "subtitle", "tenderer", "scope", "paper",
    "landscape", "duration_calendar_days", "duration_working_days",
    "duration_days", "roof_material", "page_limit_preference",
    "user_preference_page_limit",
)


class CompositionRequestError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _unwrap(value: object) -> object:
    if isinstance(value, dict) and "value" in value:
        return value.get("value")
    return value


def _fact_provenance(facts: dict) -> dict[str, dict]:
    prov: dict[str, dict] = {}
    for key, raw in (facts or {}).items():
        if isinstance(raw, dict) and "value" in raw:
            prov[key] = {
                "value": raw.get("value"),
                "source_id": str(raw.get("source_id") or raw.get("source") or ""),
                "evidence_id": str(raw.get("evidence_id") or ""),
            }
    return prov


def _is_active_requirement(rec: dict) -> bool:
    return bool(rec.get("effective") is not False and not rec.get("frozen") and not rec.get("deleted"))


def _duration_reqs(records: list[dict]) -> list[dict]:
    return [
        r for r in records
        if "工期" in str(r.get("object") or "") + str(r.get("text") or "") + str(r.get("excerpt") or "")
    ]


def detect_open_questions(
    *,
    snapshot: dict | None = None,
    effective_reqs: list[dict] | None = None,
    facts: dict | None = None,
    preferences: dict | None = None,
) -> list[dict]:
    """三类冲突各一条可追溯问题（工期口径 / 屋面材料 / 页限偏好）。

    每条含稳定 question_id、双边取值、来源/证据/要求引用；无冲突
    不产出问题。屋面材料比对：facts.assertions 同主题多值、事实
    屋面材料命中禁止性要求（must_not 且摘录/范围含该材料）两路
    任一命中只产出一条（按主题去重）。
    """
    facts = dict(facts or {})
    preferences = dict(preferences or {})
    records = [r for r in (effective_reqs or []) if _is_active_requirement(r)]
    prov = _fact_provenance(facts)
    questions: list[dict] = []
    project_scope = str(
        (snapshot or {}).get("project_id")
        or facts.get("project_id")
        or "project"
    )

    def refs(reqs: list[dict]) -> tuple[list[str], list[str], list[str]]:
        req_ids = [str(r.get("req_id")) for r in reqs if r.get("req_id")]
        ev_ids = [
            str(e) for r in reqs for e in (r.get("evidence_ids") or []) if e
        ]
        src_ids = sorted({str(r.get("source_id")) for r in reqs if r.get("source_id")})
        return req_ids, ev_ids, src_ids

    # 1) 工期：日历天与工作日两边都在登记时必须有换算依据才可合并；
    #    无依据（含同为 90 但口径不同）各产一条问题且不合并。
    cal = _unwrap(facts.get("duration_calendar_days"))
    work = _unwrap(facts.get("duration_working_days"))
    generic = _unwrap(facts.get("duration_days"))
    basis = facts.get("duration_conversion_basis") or facts.get("conversion_basis")
    duration_reqs = _duration_reqs(records)
    req_ids, ev_ids, src_ids = refs(duration_reqs)
    for key in ("duration_calendar_days", "duration_working_days", "duration_days"):
        entry = prov.get(key) or {}
        if entry.get("evidence_id") and entry["evidence_id"] not in ev_ids:
            ev_ids.append(entry["evidence_id"])
        if entry.get("source_id") and entry["source_id"] not in src_ids:
            src_ids.append(entry["source_id"])
    if cal is not None and work is not None and not basis:
        questions.append({
            "question_id": stable_id(
                "Q", project_scope, "duration_unit_conflict", str(cal), str(work)
            ),
            "kind": "duration_unit_conflict",
            "topic": "施工工期日历天与工作日口径不一致",
            "question": (
                f"招标工期 {cal} 日历天与计划工期 {work} 工作日口径不同且未登记换算依据，"
                "请确认以哪一口径为准及换算依据（节假日/工作日历），本请求不予合并。"
            ),
            "status": "open",
            "blocking": True,
            "requirement_ids": req_ids,
            "evidence_ids": ev_ids,
            "source_ids": src_ids,
            "fact_refs": {
                "duration_calendar_days": cal,
                "duration_working_days": work,
                "conversion_basis": None,
            },
        })
    elif generic is not None and cal is None and work is None:
        questions.append({
            "question_id": stable_id(
                "Q", project_scope, "duration_unit_missing", str(generic)
            ),
            "kind": "duration_unit_missing",
            "topic": "施工工期未注明日历天或工作日",
            "question": (
                f"工期仅登记 {generic}（天）未注明日历天/工作日口径，请确认口径及换算依据。"
            ),
            "status": "open",
            "blocking": True,
            "requirement_ids": req_ids,
            "evidence_ids": ev_ids,
            "source_ids": src_ids,
            "fact_refs": {"duration_days": generic},
        })

    # 2) 屋面材料：断言多值冲突，或采用值命中禁止性要求。
    roof_values: dict[str, dict] = {}
    assertions = facts.get("assertions") if isinstance(facts.get("assertions"), list) else []
    for item in assertions or []:
        if not isinstance(item, dict):
            continue
        subject = str(item.get("subject") or item.get("topic") or "")
        if "屋面" not in subject and "roof" not in subject.lower():
            continue
        value = str(item.get("value") or "")
        if value:
            roof_values[f"{subject}={value}"] = {
                "value": value,
                "source_id": str(item.get("source_id") or ""),
                "evidence_id": str(item.get("evidence_id") or ""),
                "req_id": str(item.get("req_id") or item.get("requirement_id") or ""),
            }
    roof_fact = _unwrap(facts.get("roof_material"))
    forbidden_hits: list[dict] = []
    roof_reqs = [
        r for r in records
        if "屋面" in str(r.get("object") or "") + str(r.get("text") or "") + str(r.get("excerpt") or "")
    ]
    if roof_fact:
        for rec in roof_reqs:
            if rec.get("obligation") != "must_not":
                continue
            haystack = " ".join(
                str(rec.get(k) or "") for k in ("object", "scope", "excerpt", "text")
            )
            if str(roof_fact) in haystack:
                forbidden_hits.append(rec)
    distinct_roof = {v["value"] for v in roof_values.values()}
    if len(distinct_roof) > 1 or forbidden_hits:
        req_ids_r, ev_ids_r, src_ids_r = refs(roof_reqs)
        for v in roof_values.values():
            if v["evidence_id"] and v["evidence_id"] not in ev_ids_r:
                ev_ids_r.append(v["evidence_id"])
            if v["source_id"] and v["source_id"] not in src_ids_r:
                src_ids_r.append(v["source_id"])
        questions.append({
            "question_id": stable_id(
                "Q", project_scope, "roof_material_conflict",
                "|".join(sorted(distinct_roof)),
                str(roof_fact or ""),
                "|".join(sorted({str(r.get("req_id")) for r in forbidden_hits})),
            ),
            "kind": "roof_material_conflict",
            "topic": "屋面防水材料采用值与禁止/图纸表述冲突",
            "question": (
                "屋面防水材料取值不一致或与禁止性要求冲突"
                f"（采用值={roof_fact!r}，各方取值={sorted(distinct_roof)!r}），"
                "请以招标/答疑为准确认材料体系；冲突清除前不得按采用值组稿。"
            ),
            "status": "open",
            "blocking": True,
            "requirement_ids": req_ids_r,
            "evidence_ids": ev_ids_r,
            "source_ids": src_ids_r,
            "fact_refs": {
                "roof_material": roof_fact,
                "assertions": sorted(roof_values.values(), key=lambda v: v["value"]),
                "forbidden_req_ids": [str(r.get("req_id")) for r in forbidden_hits],
            },
        })

    # 3) 页限：招标（快照）限页与用户偏好不一致，招标优先、分列登记。
    # R3.11：对齐 verified_only=True 口径（未核实快照值不作硬约束比对）。
    tender_limit = field_value(snapshot or {}, "page_limit", verified_only=True) if snapshot else None
    if tender_limit is None:
        tender_limit = _unwrap(facts.get("page_limit"))
    pref_limit = _unwrap(
        preferences.get("page_limit", preferences.get("user_page_limit"))
    )
    if pref_limit is None:
        pref_limit = _unwrap(facts.get("page_limit_preference", facts.get("user_preference_page_limit")))
    if tender_limit is not None and pref_limit is not None and tender_limit != pref_limit:
        page_reqs = [r for r in records if r.get("class") == "format" or "页" in str(r.get("object") or "")]
        req_ids_p, ev_ids_p, src_ids_p = refs(page_reqs)
        limit_entry = ((snapshot or {}).get("fields") or {}).get("page_limit") or {}
        if limit_entry.get("evidence_id") and limit_entry["evidence_id"] not in ev_ids_p:
            ev_ids_p.append(str(limit_entry["evidence_id"]))
        if limit_entry.get("source_id") and limit_entry["source_id"] not in src_ids_p:
            src_ids_p.append(str(limit_entry["source_id"]))
        questions.append({
            "question_id": stable_id(
                "Q", project_scope, "page_limit_conflict",
                str(tender_limit), str(pref_limit),
            ),
            "kind": "page_limit_conflict",
            "topic": "图册限页与用户偏好冲突",
            "question": (
                f"招标图册限页为 {tender_limit} 页，用户偏好为 {pref_limit} 页；"
                "请求按招标限页组稿（不得超限），请确认是否按偏好另行处理超限页。"
            ),
            "status": "open",
            "blocking": True,
            "requirement_ids": req_ids_p,
            "evidence_ids": ev_ids_p,
            "source_ids": src_ids_p,
            "fact_refs": {
                "tender_page_limit": tender_limit,
                "user_preference_page_limit": pref_limit,
            },
        })
    return questions


def _conditions_from_facts(snapshot: dict | None, facts: dict, preferences: dict) -> list[str]:
    """适用条件只取项目事实显式值（快照四字段 + facts.conditions 同源登记）。"""
    conditions: list[str] = []
    for name in ("region", "engineering_type", "construction_nature", "purpose"):
        value = field_value(snapshot or {}, name, verified_only=True) if snapshot else None
        if value is None:
            value = _unwrap(facts.get(name))
        if value is not None and str(value).strip():
            conditions.append(str(value))
    for item in facts.get("conditions") or []:
        if isinstance(item, str) and item.strip() and item not in conditions:
            conditions.append(item.strip())
    return conditions


def build_composition_request(
    *,
    snapshot: dict | None = None,
    effective_reqs: list[dict] | None = None,
    facts: dict | None = None,
    preferences: dict | None = None,
    mode: str = "document",
    source: dict | str | None = None,
    synthetic: bool | None = None,
    request_id: str = "",
) -> dict:
    """生成单模式 composition request（compose.normalize_request 可接受）。

    参数/事实按 _FACT_KEYS 与 facts.parameters 原样分列透传：日历天
    与工作日键不合并，页限取快照招标值、偏好单独登记
    user_preference_page_limit。separate 类要求（人员/商务分流）
    不进入组稿要求清单，只在 s43 分流计数中登记。
    """
    if mode not in _MODES:
        raise CompositionRequestError(
            "mode_invalid", f"模式无效: {mode!r}（支持 document/visual/both）"
        )
    facts = dict(facts or {})
    preferences = dict(preferences or {})
    records = [r for r in (effective_reqs or []) if _is_active_requirement(r)]
    separate = [r for r in records if r.get("class") == "separate"]
    compose_reqs = [r for r in records if r.get("class") != "separate"]
    prov = _fact_provenance(facts)

    parameters: dict = {}
    for key in _FACT_KEYS:
        if key in facts and facts.get(key) is not None:
            parameters[key] = _unwrap(facts[key])
    extra_params = facts.get("parameters") if isinstance(facts.get("parameters"), dict) else {}
    for key, value in extra_params.items():
        parameters[str(key)] = _unwrap(value)
    # 工期双键分列：一旦两键同存，绝不合成 duration_days（合并键仅单键登记时保留原样）
    if "duration_calendar_days" in parameters and "duration_working_days" in parameters:
        parameters.pop("duration_days", None)
    pref_limit = _unwrap(
        preferences.get("page_limit", preferences.get("user_page_limit"))
    )
    if pref_limit is None:
        pref_limit = _unwrap(facts.get("page_limit_preference", facts.get("user_preference_page_limit")))
    if pref_limit is not None:
        parameters["user_preference_page_limit"] = pref_limit

    tender_limit = field_value(snapshot or {}, "page_limit", verified_only=True) if snapshot else None
    if tender_limit is None:
        tender_limit = _unwrap(facts.get("page_limit"))
    baseline = field_value(snapshot or {}, "baseline_date", verified_only=True) if snapshot else None
    if baseline is None:
        baseline = _unwrap(facts.get("baseline_date")) or ""

    bid_mode = _unwrap(facts.get("bid_mode")) or "bright"
    title = str(_unwrap(facts.get("title")) or (snapshot or {}).get("project_name") or "")
    req_dicts: list[dict] = []
    chapter_map: dict[str, list[str]] = {}
    for rec in compose_reqs:
        refs = [str(c) for c in (rec.get("criterion_refs") or [])]
        locator = rec.get("locator") if isinstance(rec.get("locator"), dict) else {}
        page = locator.get("page")
        chapter = str(rec.get("target_section") or (rec.get("chapters") or [""])[0] or "")
        item = {
            "req_id": str(rec.get("req_id") or ""),
            "text": str(rec.get("text") or rec.get("excerpt") or ""),
            "title": str(rec.get("object") or ""),
            "category": _CLASS_TO_CATEGORY.get(str(rec.get("class") or ""), str(rec.get("legacy_category") or "REQ")),
            "mandatory": bool(rec.get("mandatory")) or str(rec.get("class")) in ("technical_mandatory", "disqualifying"),
            "source_page": page,
            "criterion_ids": refs,
            "criterion_id": refs[0] if refs else "",
            "chapter_title": chapter,
            "topics": [str(rec.get("object"))] if rec.get("object") else [],
            "required_figures": [
                str(f) for f in (rec.get("required_figures") or []) if str(f).strip()
            ],
            "response_depth": str(rec.get("response_depth") or ""),
        }
        req_dicts.append(item)
        if chapter:
            chapter_map.setdefault(chapter, [])
            if item["req_id"] not in chapter_map[chapter]:
                chapter_map[chapter].append(item["req_id"])
    chapters = [
        {"title": title_text, "req_ids": req_ids}
        for title_text, req_ids in chapter_map.items()
    ]
    project_scope = str((snapshot or {}).get("project_id") or facts.get("project_id") or title or "project")
    resolved_request_id = request_id or stable_id(
        "comp", project_scope,
        str(field_value(snapshot or {}, "tender_version") or facts.get("tender_version") or ""),
        mode,
    )
    questions = detect_open_questions(
        snapshot=snapshot, effective_reqs=effective_reqs,
        facts=facts, preferences=preferences,
    )
    request: dict = {
        "request_id": resolved_request_id,
        "synthetic": bool(synthetic) if synthetic is not None else bool(facts.get("synthetic", False)),
        "mode": mode,
        "tender": {
            "title": title,
            "subtitle": str(_unwrap(facts.get("subtitle")) or ""),
            "tenderer": str(_unwrap(facts.get("tenderer")) or ""),
            "date": str(baseline or ""),
            "bid_mode": str(bid_mode),
            "scope": str(_unwrap(facts.get("scope")) or _unwrap(facts.get("purpose")) or ""),
            "paper": str(_unwrap(facts.get("paper")) or "a4"),
            "landscape": bool(_unwrap(facts.get("landscape")) or False),
            "page_limit": tender_limit,
        },
        "chapters": chapters,
        "requirements": req_dicts,
        "conditions": _conditions_from_facts(snapshot, facts, preferences),
        "parameters": parameters,
        "layout": copy.deepcopy(facts.get("layout") or {}),
        "s43": {
            "project_snapshot_format_version": (snapshot or {}).get("format_version"),
            "open_questions": questions,
            "pending_fields": [
                name
                for name, entry in ((snapshot or {}).get("fields") or {}).items()
                if isinstance(entry, dict)
                and entry.get("review_status") != "verified"
            ],
            "separate_count": len(separate),
            "separate_req_ids": [str(r.get("req_id")) for r in separate],
            "fact_provenance": prov,
            "review_statuses": list(REVIEW_STATUSES),
        },
    }
    if source is not None:
        request["source"] = copy.deepcopy(source)
    return request


def build_dual_mode_requests(**kwargs) -> dict[str, dict]:
    """双模式样例：document/visual/both 共用事实与要求，仅 mode 与 id 不同。"""
    out: dict[str, dict] = {}
    base_id = str(kwargs.get("request_id") or "")
    for mode in _MODES:
        call_kwargs = dict(kwargs)
        call_kwargs["mode"] = mode
        call_kwargs["request_id"] = f"{base_id}-{mode}" if base_id else stable_id(
            "comp",
            str((kwargs.get("snapshot") or {}).get("project_id") or (kwargs.get("facts") or {}).get("project_id") or "project"),
            mode,
        )
        out[mode] = build_composition_request(**call_kwargs)
    return out


def validate_composition_request(
    request: dict,
    *,
    snapshot: dict | None = None,
    effective_reqs: list[dict] | None = None,
    facts: dict | None = None,
) -> list[dict]:
    """请求自检：条件出处、工期不合并、页限取招标值、要求集与有效集一致。"""
    issues: list[dict] = []

    def err(code: str, message: str) -> None:
        issues.append({"code": code, "severity": "error", "message": message})

    if not isinstance(request, dict):
        return [{"code": "request_not_object", "severity": "error",
                 "message": "composition request 必须是对象"}]
    allowed_conditions = set(_conditions_from_facts(snapshot, dict(facts or {}), {}))
    # facts 未显式给出 conditions 时允许 snapshot 四字段；其余一律无出处
    for cond in request.get("conditions") or []:
        if str(cond) not in allowed_conditions:
            err("condition_not_from_facts",
                f"适用条件 {cond!r} 无项目事实出处（禁止从候选模块反推施工条件）")
    params = request.get("parameters") or {}
    if "duration_calendar_days" in params and "duration_working_days" in params:
        if params.get("duration_days") is not None and params.get("duration_days") not in (
            params.get("duration_calendar_days"), params.get("duration_working_days"),
        ):
            err("duration_merged", "日历天与工作日被合并登记，缺换算依据时不得合并")
        elif "duration_days" in params:
            err("duration_merged", "日历天与工作日分列时不得另设合并 duration_days")
    tender_limit = field_value(snapshot or {}, "page_limit", verified_only=True) if snapshot else None
    if tender_limit is not None:
        actual = (request.get("tender") or {}).get("page_limit")
        if actual != tender_limit:
            err("page_limit_mismatch",
                f"请求页限 {actual!r} 与招标快照限页 {tender_limit!r} 不一致")
    if effective_reqs is not None:
        expected = {
            str(r.get("req_id")) for r in effective_reqs
            if _is_active_requirement(r) and r.get("class") != "separate"
        }
        actual_ids = [str(r.get("req_id")) for r in (request.get("requirements") or [])]
        if set(actual_ids) != expected or len(actual_ids) != len(set(actual_ids)):
            err("requirements_mismatch",
                f"请求要求集与有效要求不一致: 请求={sorted(actual_ids)!r} 有效={sorted(expected)!r}")
        for item in request.get("requirements") or []:
            rec = next((r for r in effective_reqs if str(r.get("req_id")) == str(item.get("req_id"))), None)
            if rec and rec.get("class") == "scoring":
                if list(item.get("criterion_ids") or []) != [str(c) for c in (rec.get("criterion_refs") or [])]:
                    err("criterion_refs_mismatch",
                        f"{item.get('req_id')} 评分关联与有效要求不一致")
    return issues


def _facts_from_project(project_dir: Path) -> dict:
    root = Path(project_dir).expanduser().resolve()
    path = root / "data" / "engineering_facts.json"
    facts: dict = {"assertions": []}
    if not path.is_file():
        return facts
    try:
        import json as _json
        data = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return facts
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return facts
    for item in items:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("fact_id") or "")
        value = item.get("value")
        entry = {
            "value": value,
            "source_id": (item.get("source_ids") or [""])[0] if item.get("source_ids") else "",
            "evidence_id": (item.get("evidence_ids") or [""])[0] if item.get("evidence_ids") else "",
        }
        if fid:
            facts[fid] = entry
        subject = str(item.get("subject") or "")
        if subject and value is not None:
            facts["assertions"].append({
                "subject": subject, "value": value,
                "source_id": entry["source_id"], "evidence_id": entry["evidence_id"],
            })
    return facts


def build_composition_requests_from_project(
    project_dir: Path,
    *,
    facts: dict | None = None,
    preferences: dict | None = None,
    source: dict | str | None = None,
) -> dict[str, dict]:
    """由项目快照文件（或现构建）与有效要求报告生成双模式请求。

    快照缺失时以登记事实现构建但不写文件；facts 显式入参覆盖
    engineering_facts 登记派生值（同名键）。返回
    {document, visual, both}，每份含 s43.open_questions；
    三份开放问题一致（模式无关）。
    """
    from .effective import build_effective_report_from_project, load_effective_report
    root = Path(project_dir).expanduser().resolve()
    snapshot = load_snapshot(root) or build_snapshot_from_project(root)
    report = load_effective_report(root) or build_effective_report_from_project(root, write=True)
    all_reqs: list[dict] = []
    for key in ("requirements", "frozen", "history"):
        all_reqs.extend(report.get(key) or [])
    merged_facts = _facts_from_project(root)
    merged_facts.update(dict(facts or {}))
    if "assertions" not in (facts or {}) and merged_facts.get("assertions"):
        pass  # 登记派生断言保留
    return build_dual_mode_requests(
        snapshot=snapshot,
        effective_reqs=all_reqs,
        facts=merged_facts,
        preferences=preferences or {},
        source=source,
        synthetic=bool((facts or {}).get("synthetic", merged_facts.get("synthetic", False))),
    )


__all__ = [
    "CompositionRequestError",
    "build_composition_request",
    "build_composition_requests_from_project",
    "build_dual_mode_requests",
    "detect_open_questions",
    "validate_composition_request",
]
