"""S46 方案质量检查：13 栏目、七要素、42 类统计与变更失效传播。

本模块只做确定性结构检查，不生成正文、不判定规范数值是否正确。
栏目完成须同时满足：正文非空且非提示段、非同义重复、无无依据数值，
并有逐段来源。合成样板恒不计已复核/可调用，正式交付仍由导出审核
计算（contracts.COVERAGE_LAYERS）。
"""

from __future__ import annotations

import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from tenderblueprint.contracts import FORMAT_VERSIONS

from .catalog_coverage import CATEGORY_ORDER, UNIT_DEFS
from .modules import normalize_text

PLAN_QUALITY_FORMAT = "tenderblueprint-plan-quality"

# 13 栏目：key 为稳定标识，label 为任务书栏目名。
SECTION_DEFS: tuple[tuple[str, str], ...] = (
    ("scope", "工程概况"),
    ("basis", "编制依据"),
    ("preparation", "施工准备"),
    ("materials", "材料机具"),
    ("process", "工艺流程"),
    ("method", "具体方法"),
    ("details", "细部节点"),
    ("acceptance", "质量验收"),
    ("protection", "成品保护"),
    ("defects", "通病防治"),
    ("safety", "安全文明"),
    ("environment", "环境保护"),
    ("records", "过程记录"),
)
SECTION_KEYS: tuple[str, ...] = tuple(k for k, _ in SECTION_DEFS)
SECTION_LABELS: dict[str, str] = dict(SECTION_DEFS)

MANAGEMENT_ELEMENTS: tuple[tuple[str, str], ...] = (
    ("trigger", "触发条件"),
    ("responsible_role", "责任岗位"),
    ("inspection_objects", "排查对象"),
    ("info_transfer", "信息传递"),
    ("disposal_basis", "处置依据"),
    ("recovery_condition", "恢复条件"),
    ("record_list", "记录清单"),
)
MANAGEMENT_KEYS: tuple[str, ...] = tuple(k for k, _ in MANAGEMENT_ELEMENTS)

CHANGE_TYPES = ("material_system_change", "schedule_change", "source_revocation")

STAT_LEVELS = ("has_candidate", "complete_draft", "reviewed", "self_contained", "callable")

# 提示段标记：整段均为此类短句时不计完成。
_PROMPT_MARKERS = (
    "编制提示", "待补充", "后续补充", "实施时确定", "施工时确定",
    "根据现场情况确定", "另行补充", "本节略", "待完善后补充",
)
# 数值主张：数字后跟单位或百分比（含中文数字单位组合的常见形）。
_NUMERIC_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:mm|cm|MPa|kN|kg|㎡|m2|%|小时|分钟|天|日|人|层)\b"
    r"|\d+\s*%\s*"
)
# 预填记录：结论/签字/日期栏被写入确定内容。
_PREFILLED_RE = re.compile(
    r"(?:检查结论|验收结论|结论)\s*[：:]\s*(?:合格|通过|符合)"
    r"|(?:签字|签名)\s*[：:]\s*\S{2,}"
    r"|(?:日期)\s*[：:]\s*\d{4}年\d{1,2}月\d{1,2}日"
)

_MIN_SUBSTANTIVE_CHARS = 50
_DUPLICATE_SIMILARITY = 0.85

_MANAGEMENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "trigger": ("触发", "预警", "当出现", "达到.*条件", "气象", "温度.*时", "风力"),
    "responsible_role": ("责任岗位", "责任人", "值班", "负责人", "岗位"),
    "inspection_objects": ("排查对象", "巡查", "检查对象", "排查范围"),
    "info_transfer": ("信息传递", "通报", "发布预警", "上报", "传递至"),
    "disposal_basis": ("处置依据", "处置措施", "依据.*规范", "按.*指令"),
    "recovery_condition": ("恢复条件", "恢复施工", "复工条件", "确认.*后恢复"),
    "record_list": ("记录清单", "记录表", "台账", "记录.*包括"),
}

_MAJOR_HAZARD_KEYWORDS = (
    "深基坑", "高大模板", "模板支撑体系", "起重吊装", "大型起重机械",
    "脚手架", "拆除工程", "有限空间", "幕墙安装",
)

_RISK_MEASURES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("高处", "坠落"), ("临边洞口防护与作业面交接确认", "高处作业人员持证与身体状态核查")),
    (("用电", "配电"), ("临时用电专项检查与漏电保护核查", "电工持证与线路巡检记录")),
    (("起重", "吊装"), ("吊装区域警戒与信号指挥", "吊具索具进场验收")),
    (("动火", "焊接"), ("动火审批与消防器材配置", "焊接作业周边可燃物清理")),
    (("有限空间",), ("有限空间作业审批与通风检测", "专人监护与应急救援准备")),
    (("噪声", "扬尘"), ("噪声扬尘控制措施与监测记录", "出入口保洁与覆盖措施")),
    (("雨季", "台风", "汛"), ("雨季/台风季值班与临时排水检查", "大风天气停工条件核查")),
)


def _norm(text: str) -> str:
    return normalize_text(str(text or ""))


def _section_text(section: dict) -> str:
    paras = section.get("paragraphs") or section.get("body") or []
    if isinstance(paras, str):
        paras = [paras]
    return "\n".join(str(p) for p in paras)


def _paragraphs(section: dict) -> list[str]:
    paras = section.get("paragraphs") or section.get("body") or []
    if isinstance(paras, str):
        return [paras] if paras.strip() else []
    return [str(p) for p in paras if str(p).strip()]


def find_numeric_claims(text: str) -> list[str]:
    return [m.group(0).strip() for m in _NUMERIC_RE.finditer(text or "")]


def find_prefilled_records(text: str) -> list[str]:
    """返回过程记录中的预填命中（结论/签字/日期被写死）。"""
    return [m.group(0) for m in _PREFILLED_RE.finditer(text or "")]


def _is_prompt_only(paragraphs: list[str]) -> bool:
    if not paragraphs:
        return False
    for para in paragraphs:
        norm = _norm(para)
        if len(norm) >= 40:
            return False
        if not any(marker in norm for marker in _PROMPT_MARKERS):
            return False
    return True


def _has_verified_source(section: dict) -> bool:
    for src in section.get("sources") or []:
        if isinstance(src, dict) and src.get("review_status") == "verified":
            return True
    return False


def check_sections(plan: dict) -> list[dict]:
    """逐栏目判定完成状态，返回与 SECTION_DEFS 同序的检查结果。"""
    sections = {}
    for sec in plan.get("sections") or []:
        key = str(sec.get("section_key") or sec.get("key") or "")
        if key:
            sections[key] = sec
    required = set(plan.get("required_sections") or SECTION_KEYS)
    results: list[dict] = []
    seen_texts: list[tuple[str, str]] = []  # (key, normalized joined text)
    for key, label in SECTION_DEFS:
        sec = sections.get(key)
        base = {
            "section_key": key,
            "label": label,
            "required": key in required,
            "status": "incomplete",
            "complete": False,
            "addressed": False,
            "reasons": [],
            "paragraph_count": 0,
            "char_count": 0,
            "has_source": False,
            "numeric_claims": [],
            "unsupported_numeric": False,
        }
        if sec is None:
            base["reasons"] = ["missing_section"]
            results.append(base)
            continue
        base["paragraph_count"] = len(_paragraphs(sec))
        text = _section_text(sec)
        norm = _norm(text)
        base["char_count"] = len(norm)
        base["has_source"] = bool(sec.get("sources"))
        base["numeric_claims"] = find_numeric_claims(text)
        title_norm = _norm(str(sec.get("title") or label))
        # 招标目录允许的合并/排除，须记录理由。
        merged_into = str(sec.get("merged_into") or "").strip()
        excluded_reason = str(sec.get("excluded_reason") or "").strip()
        if excluded_reason:
            base.update(status="excluded", addressed=True)
            base["reasons"] = ["excluded_with_reason"]
            results.append(base)
            continue
        if merged_into:
            merge_reason = str(sec.get("merge_reason") or "").strip()
            if merged_into not in SECTION_KEYS or not merge_reason:
                base["reasons"] = ["missing_merge_reason"]
            elif merged_into == key:
                base["reasons"] = ["merge_target_self"]
            else:
                base.update(status="merged", addressed=True)
                base["reasons"] = ["merged_with_reason"]
            results.append(base)
            seen_texts.append((key, norm))
            continue
        if not norm or norm == title_norm:
            base["reasons"] = ["title_only"]
            results.append(base)
            seen_texts.append((key, norm))
            continue
        reasons: list[str] = []
        if _is_prompt_only(_paragraphs(sec)):
            reasons.append("prompt_only")
        # 段内精确重复。
        norms = [_norm(p) for p in _paragraphs(sec)]
        if len(norms) != len(set(norms)):
            reasons.append("duplicate_paragraph")
        # 跨栏目同义改写重复（与先前栏目高度相似）。
        for prev_key, prev_norm in seen_texts:
            if prev_norm and norm and SequenceMatcher(None, prev_norm, norm).ratio() >= _DUPLICATE_SIMILARITY:
                reasons.append(f"synonym_duplicate_of:{prev_key}")
                break
        if base["numeric_claims"] and not _has_verified_source(sec):
            reasons.append("unsupported_numeric")
            base["unsupported_numeric"] = True
        if not sec.get("sources"):
            reasons.append("missing_source")
        if len(norm) < _MIN_SUBSTANTIVE_CHARS:
            reasons.append("substantive_too_short")
        if reasons:
            base["reasons"] = reasons
        else:
            base.update(status="complete", complete=True, addressed=True)
            base["reasons"] = ["substantive_with_source"]
        results.append(base)
        seen_texts.append((key, norm))
    return results


def missing_drawings(plan: dict) -> list[dict]:
    """列出缺图清单；只报告缺失，不推算尺寸。"""
    out = []
    for d in plan.get("drawings") or []:
        status = str(d.get("status") or "missing")
        if status != "available":
            out.append({
                "drawing_id": d.get("drawing_id"),
                "title": d.get("title"),
                "status": status,
                "needed_for": d.get("needed_for"),
                "note": "缺图清单：须补齐图纸后重新核定，不推算尺寸、不预填层厚",
            })
    return out


def check_plan(plan: dict) -> dict:
    """13 栏目完整检查，产出 plan_quality 机器可读报告（单方案）。"""
    sections = check_sections(plan)
    required = [s for s in sections if s["required"]]
    incomplete = [s for s in required if s["status"] == "incomplete"]
    synthetic = bool(plan.get("synthetic", False))
    prefilled: list[str] = []
    records_sec = next((s for s in plan.get("sections") or [] if (s.get("section_key") or s.get("key")) == "records"), None)
    if records_sec:
        prefilled = find_prefilled_records(_section_text(records_sec))
    blockers: list[str] = []
    for s in incomplete:
        blockers.append(f"{s['label']}({s['section_key']}) 未完成: {', '.join(s['reasons'])}")
    if prefilled:
        blockers.append(f"过程记录预填结论/签字/日期: {'; '.join(prefilled)}")
    content_ready = not incomplete and not prefilled
    return {
        "format": PLAN_QUALITY_FORMAT,
        "format_version": FORMAT_VERSIONS["plan_quality"],
        "pilot_id": plan.get("pilot_id"),
        "title": plan.get("title"),
        "region": plan.get("region"),
        "synthetic": synthetic,
        "draft": True,
        "release_ready": False,
        "sections": sections,
        "summary": {
            "total": len(sections),
            "required": len(required),
            "complete": sum(1 for s in sections if s["complete"]),
            "incomplete": len(incomplete),
            "excluded": sum(1 for s in sections if s["status"] == "excluded"),
            "merged": sum(1 for s in sections if s["status"] == "merged"),
            "addressed_required": sum(1 for s in required if s["addressed"]),
            "content_ready": content_ready,
        },
        "complete_draft": content_ready,
        "blockers": blockers,
        "missing_drawings": missing_drawings(plan),
        "prefilled_records": prefilled,
    }


def check_management_plan(item: dict) -> dict:
    """管理和季节方案七要素检查（结构化字段或正文关键词均可）。"""
    text = str(item.get("text") or item.get("body") or "")
    elements: dict[str, dict] = {}
    for key, label in MANAGEMENT_ELEMENTS:
        value = item.get(key)
        present = isinstance(value, str) and bool(value.strip())
        if not present and text:
            for pat in _MANAGEMENT_KEYWORDS[key]:
                if re.search(pat, text):
                    present = True
                    break
        elements[key] = {
            "label": label,
            "present": present,
            "evidence": (value.strip() if present and isinstance(value, str) else ("正文关键词命中" if present else "")),
        }
    missing = [k for k, v in elements.items() if not v["present"]]
    return {
        "pilot_id": item.get("pilot_id"),
        "title": item.get("title"),
        "elements": elements,
        "missing": missing,
        "complete": not missing,
    }


def build_category_stats(plans: list[dict], candidate_registry: list[dict] | None = None) -> dict:
    """以原 42 类目录为口径统计五层数量与分母。

    plans 为方案 dict 列表（须含 pilot_id/category_units）。只有试点
    方案可计 complete_draft；synthetic 方案恒不计 reviewed/callable。
    candidate_registry 只登记候选，不冒充完成。
    """
    registry = list(candidate_registry or [])
    all_units = [name for _, name, _ in UNIT_DEFS]
    unit_set = set(all_units)
    errors: list[str] = []
    candidate_units: set[str] = set()
    for entry in registry:
        unit = str(entry.get("unit") or "")
        if unit not in unit_set:
            errors.append(f"候选登记出现 42 类目录外单元: {unit!r}")
            continue
        if entry.get("has_candidate", True):
            candidate_units.add(unit)
    pilot_by_unit: dict[str, dict] = {}
    quality_by_pilot: dict[str, dict] = {}
    for plan in plans:
        pid = str(plan.get("pilot_id") or "")
        units = [str(u) for u in (plan.get("category_units") or [])]
        for u in units:
            if u not in unit_set:
                errors.append(f"试点 {pid} 映射目录外单元: {u!r}")
        quality_by_pilot[pid] = check_plan(plan)
        for u in units:
            candidate_units.add(u)
            pilot_by_unit[u] = plan
    units_out: list[dict] = []
    for category, unit, _groups in UNIT_DEFS:
        plan = pilot_by_unit.get(unit)
        q = quality_by_pilot.get(str(plan.get("pilot_id") or "")) if plan else None
        complete_draft = bool(plan and q and q["complete_draft"])
        synthetic = bool(plan.get("synthetic", False)) if plan else False
        reviewed = bool(plan and not synthetic and plan.get("review_status") == "verified")
        structurally_self = _plan_structurally_self_contained(plan) if plan else False
        self_contained = bool(
            plan and structurally_self and plan.get("self_contained_package") is not False
            and (plan.get("package") or {}).get("rebuildable") is not False
        )
        callable_ = bool(complete_draft and reviewed and self_contained and not synthetic)
        has_candidate = unit in candidate_units
        if complete_draft:
            gap = ""
        elif has_candidate:
            gap = "仅登记候选，未达完整样稿"
        else:
            gap = "无候选，登记缺口"
        units_out.append({
            "category": category,
            "unit": unit,
            "unit_id": f"{category}/{unit}",
            "has_candidate": has_candidate,
            "complete_draft": complete_draft,
            "reviewed": reviewed,
            "self_contained": self_contained,
            "callable": callable_,
            "pilot_id": plan.get("pilot_id") if plan else None,
            "gap": gap,
        })
    def _level(name: str) -> dict:
        return {"count": sum(1 for u in units_out if u[name]), "total": len(units_out)}
    categories = []
    for category in CATEGORY_ORDER:
        cat_units = [u for u in units_out if u["category"] == category]
        categories.append({
            "category": category,
            "total": len(cat_units),
            **{level: sum(1 for u in cat_units if u[level]) for level in STAT_LEVELS},
        })
    return {
        "format": PLAN_QUALITY_FORMAT,
        "format_version": FORMAT_VERSIONS["plan_quality"],
        "denominator": len(units_out),
        "summary": {level: _level(level) for level in STAT_LEVELS},
        "categories": categories,
        "units": units_out,
        "registry_errors": errors,
        "note": (
            "四样板之外只登记候选/缺口；complete_draft 仅试点方案；"
            "synthetic 方案不计 reviewed/callable。"
        ),
        "release_ready": False,
    }


def _plan_structurally_self_contained(plan: dict | None) -> bool:
    if not plan:
        return False
    sections = {str(s.get("section_key") or s.get("key")): s for s in plan.get("sections") or []}
    if set(SECTION_KEYS) - set(sections):
        return False
    if not (plan.get("figures") or plan.get("figure_ids")):
        return False
    if not plan.get("variants"):
        # variants 可在独立文件中登记；结构自足检查只认 plan 内登记或文件存在标记
        if not plan.get("variants_file"):
            return False
    if not (plan.get("forbidden_case") or plan.get("forbidden_case_file")):
        return False
    return True


def apply_change(plan: dict, change: dict) -> dict:
    """变更失效传播：返回受影响工序、检查表、图册与进度引用。

    未重新核定的受影响块不得继续标完成；结果中的
    still_complete_sections 为未受影响且原检查通过的栏目。
    """
    ctype = str(change.get("type") or change.get("change_type") or "")
    if ctype not in CHANGE_TYPES:
        raise ValueError(f"未知变更类型: {ctype!r}（应取 {CHANGE_TYPES}）")
    rev_sources = {str(s) for s in (change.get("revoked_source_ids") or [])}
    affected_materials = {str(m) for m in (change.get("affected_materials") or [])}
    from_system = str(change.get("from_material_system") or "")
    affected_schedule = {str(s) for s in (change.get("affected_schedule_refs") or [])}
    blocks = list(plan.get("blocks") or [])
    by_id = {str(b.get("block_id")): b for b in blocks}
    direct: set[str] = set()
    for b in blocks:
        bid = str(b.get("block_id") or "")
        hit = False
        if ctype == "material_system_change":
            mats = {str(m) for m in (b.get("depends_materials") or [])}
            if mats & affected_materials:
                hit = True
            if from_system and str(b.get("material_system") or "") == from_system:
                hit = True
        elif ctype == "schedule_change":
            if {str(s) for s in (b.get("depends_schedule") or [])} & affected_schedule:
                hit = True
        elif ctype == "source_revocation":
            if {str(s) for s in (b.get("depends_sources") or [])} & rev_sources:
                hit = True
        if hit:
            direct.add(bid)
    # 来源撤销还须命中栏目级逐段来源。
    section_sources: dict[str, set[str]] = {}
    for sec in plan.get("sections") or []:
        key = str(sec.get("section_key") or sec.get("key") or "")
        section_sources[key] = {
            str(s.get("source_id")) for s in (sec.get("sources") or []) if isinstance(s, dict)
        }
    revoked_sections = {
        k for k, srcs in section_sources.items() if srcs & rev_sources
    } if ctype == "source_revocation" else set()
    for b in blocks:
        if str(b.get("section_key") or "") in revoked_sections:
            direct.add(str(b.get("block_id") or ""))
    # 下游传递：depends_on_blocks 指向受影响块的块一并失效。
    affected = set(direct)
    changed = True
    while changed:
        changed = False
        for b in blocks:
            bid = str(b.get("block_id") or "")
            if bid in affected:
                continue
            deps = {str(d) for d in (b.get("depends_on_blocks") or [])}
            if deps & affected:
                affected.add(bid)
                changed = True
    ordered = [b for b in blocks if str(b.get("block_id") or "") in affected]
    affected_figures: list[str] = []
    affected_checks: list[str] = []
    affected_schedule_refs: list[str] = []
    affected_sections: list[str] = []
    for b in ordered:
        for fid in b.get("figure_ids") or []:
            if str(fid) not in affected_figures:
                affected_figures.append(str(fid))
        for cid in b.get("checklist_ids") or []:
            if str(cid) not in affected_checks:
                affected_checks.append(str(cid))
        for ref in b.get("depends_schedule") or []:
            if str(ref) not in affected_schedule_refs:
                affected_schedule_refs.append(str(ref))
        sk = str(b.get("section_key") or "")
        if sk and sk not in affected_sections:
            affected_sections.append(sk)
    # 图册文件级引用：figures 条目依赖材料/来源/进度命中时一并列入。
    for fig in plan.get("figures") or []:
        fid = str(fig.get("figure_id") or "")
        fhit = False
        if ctype == "material_system_change":
            if {str(m) for m in (fig.get("depends_materials") or [])} & affected_materials:
                fhit = True
            if from_system and str(fig.get("material_system") or "") == from_system:
                fhit = True
        elif ctype == "schedule_change":
            if {str(s) for s in (fig.get("depends_schedule") or [])} & affected_schedule:
                fhit = True
        elif ctype == "source_revocation":
            if {str(s) for s in (fig.get("depends_sources") or [])} & rev_sources:
                fhit = True
        if fhit and fid and fid not in affected_figures:
            affected_figures.append(fid)
    quality = check_plan(plan)
    complete_sections = {s["section_key"] for s in quality["sections"] if s["complete"]}
    still_complete = [
        k for k in SECTION_KEYS
        if k in complete_sections and k not in affected_sections and k not in revoked_sections
    ]
    # 材料体系变更后原配套材料与节点图退出：显式列出退出项。
    exited: list[str] = []
    if ctype == "material_system_change":
        for fid in affected_figures:
            exited.append(f"节点图/图表退出待重编: {fid}")
        for mat in sorted(affected_materials):
            exited.append(f"原配套材料退出待重核: {mat}")
    return {
        "change_type": ctype,
        "description": change.get("description", ""),
        "affected_blocks": [str(b.get("block_id")) for b in ordered],
        "affected_processes": [str(b.get("block_id")) for b in ordered],
        "affected_checklists": affected_checks,
        "affected_figures": affected_figures,
        "affected_schedule_refs": affected_schedule_refs,
        "affected_sections": affected_sections,
        "revoked_sections": sorted(revoked_sections),
        "exited_items": exited,
        "still_complete_sections": still_complete,
        "invalidated_complete": sorted(set(affected_sections) & complete_sections),
        "plan_still_complete": not affected and not revoked_sections,
        "next_steps": [
            "受影响工序、检查表、图册和进度引用重新核定后才可恢复完成标记",
            "未受影响栏目可复用已核事实，整份方案仍须重新检查",
        ],
        "missing_drawings": missing_drawings(plan),
    }


def route_safety(plan_or_risks: dict | list, text: str = "") -> dict:
    """安全文明按实际风险选措施；危大工程单独路由。

    投标技术说明不自动升格为可实施专项方案：命中危大关键词时
    route=major_hazard_special_scheme 且明确标注须另行编审。
    """
    if isinstance(plan_or_risks, dict):
        risks = [str(r) for r in (plan_or_risks.get("risks") or [])]
        blob = text or _section_text(
            next((s for s in plan_or_risks.get("sections") or [] if (s.get("section_key") or s.get("key")) == "safety"), {})
        )
        all_text = " ".join(risks) + " " + blob
    else:
        risks = [str(r) for r in (plan_or_risks or [])]
        all_text = " ".join(risks) + " " + text
    measures: list[str] = []
    for keywords, items in _RISK_MEASURES:
        if any(k in all_text for k in keywords):
            for it in items:
                if it not in measures:
                    measures.append(it)
    hit_major = [k for k in _MAJOR_HAZARD_KEYWORDS if k in all_text]
    if hit_major:
        return {
            "route": "major_hazard_special_scheme",
            "matched_keywords": hit_major,
            "measures": measures,
            "bid_text_is_implemented_scheme": False,
            "note": "危大工程单独路由：投标技术说明不得自动升格为可实施方案，须按规定另行编制、审核、论证（如适用）并引用真实记录",
            "special_design_gaps": special_design_gaps(all_text),
        }
    return {
        "route": "routine_safety",
        "matched_keywords": [],
        "measures": measures,
        "bid_text_is_implemented_scheme": False,
        "note": "按实际风险选择专项措施，不预填审批/论证/签章状态",
        "special_design_gaps": [],
    }


def special_design_gaps(text_or_plan) -> list[dict]:
    """涉及专项设计/计算时列专业输入与审核缺口。"""
    if isinstance(text_or_plan, dict):
        sd = text_or_plan.get("special_design") or {}
        text = str(sd.get("description") or "") + " " + " ".join(
            str(i) for i in (sd.get("inputs") or [])
        )
        if not sd.get("required") and not any(
            k in text for k in ("专项设计", "计算", "深化设计")
        ):
            # 结构化登记优先：显式 required=False 时仍返回登记缺口
            gaps = []
            for g in sd.get("gaps") or []:
                gaps.append({
                    "item": g,
                    "status": "pending",
                    "note": "专业输入/审核缺口待补齐，不得以投标说明代替",
                })
            return gaps
    else:
        text = str(text_or_plan or "")
        sd = {}
    if not any(k in text for k in ("专项设计", "计算书", "节点计算", "深化设计", "抗风压")):
        return []
    gaps = [
        {"item": "专项设计图纸与计算书", "status": "pending", "note": "须由具备相应能力的专业单位/人员完成，本模块只登记缺口"},
        {"item": "计算参数与荷载依据（来源/年版待核）", "status": "pending", "note": "未核数值不得写入正文"},
        {"item": "专业审核记录", "status": "pending", "note": "只引用真实审核记录，不预填签章"},
    ]
    for extra in (sd.get("gaps") or []):
        gaps.append({"item": str(extra), "status": "pending", "note": "专业输入/审核缺口待补齐"})
    return gaps


def load_plan(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_plans_index(index_path: str | Path) -> tuple[list[dict], list[dict]]:
    """从 examples/method-plans/index.json 读取试点与候选登记。"""
    idx = load_plan(index_path)
    root = Path(index_path).parent
    plans: list[dict] = []
    for entry in idx.get("pilots") or []:
        pdir = root / str(entry.get("dir") or "")
        plan = load_plan(pdir / "plan.json")
        # 变体/禁止案例在独立文件中，合并进内存供结构检查。
        for fname, key in (("variants.json", "variants"), ("forbidden-case.json", "forbidden_case")):
            fpath = pdir / fname
            if fpath.exists():
                data = load_plan(fpath)
                plan[key] = data.get(key, data) if isinstance(data, dict) else data
                plan[f"{key}_file"] = fname
        plans.append(plan)
    return plans, list(idx.get("candidate_registry") or [])


def build_index_report(index_path: str | Path) -> dict:
    plans, registry = load_plans_index(index_path)
    stats = build_category_stats(plans, registry)
    per_plan = [check_plan(p) for p in plans]
    return {
        "format": PLAN_QUALITY_FORMAT,
        "format_version": FORMAT_VERSIONS["plan_quality"],
        "synthetic": True,
        "draft": True,
        "release_ready": False,
        "pilots": per_plan,
        "category_stats": stats,
        "pilot_count": len(plans),
    }


def render_report_markdown(report: dict) -> str:
    lines = [
        "# S46 方案质量报告（合成样板）",
        "",
        f"- format: `{report.get('format')}` v{report.get('format_version')}",
        f"- synthetic: {report.get('synthetic')}；release_ready: {report.get('release_ready')}",
        "",
        "## 四样板逐栏目",
        "",
    ]
    for pilot in report.get("pilots") or []:
        s = pilot.get("summary") or {}
        lines.append(
            f"### {pilot.get('pilot_id')} {pilot.get('title')}"
            f"（complete {s.get('complete')}/{s.get('total')}，"
            f"content_ready={s.get('content_ready')}）"
        )
        for sec in pilot.get("sections") or []:
            lines.append(
                f"- {sec['label']}：{sec['status']}（{', '.join(sec['reasons'])}）"
            )
        lines.append("")
    stats = report.get("category_stats") or {}
    summary = stats.get("summary") or {}
    lines += ["## 42 类统计", ""]
    for level in STAT_LEVELS:
        v = summary.get(level) or {}
        lines.append(f"- {level}: {v.get('count')}/{v.get('total')}")
    lines += ["", str(stats.get("note") or ""), ""]
    return "\n".join(lines)


__all__ = [
    "CHANGE_TYPES",
    "MANAGEMENT_ELEMENTS",
    "MANAGEMENT_KEYS",
    "PLAN_QUALITY_FORMAT",
    "SECTION_DEFS",
    "SECTION_KEYS",
    "SECTION_LABELS",
    "STAT_LEVELS",
    "apply_change",
    "build_category_stats",
    "build_index_report",
    "check_management_plan",
    "check_plan",
    "check_sections",
    "find_numeric_claims",
    "find_prefilled_records",
    "load_plan",
    "load_plans_index",
    "missing_drawings",
    "render_report_markdown",
    "route_safety",
    "special_design_gaps",
]
