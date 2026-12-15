"""S73 A 组仓颉蒸馏：五路提取、三重验证与晋级门（阶段 1 / 1.5 / 1.6）。

设计要点（任务书与仓颉 2.5.0 方法论）：
- 五个 extractor 职责分开：framework/principle 全量扫描可用正文，
  case/counter-example/glossary 按命中片段回查上下文；
- 每候选唯一 ID，记录来源锚点（source_id + 行号范围）、必要条件、
  禁用条件与证据；验证 V1 来源充分 / V2 新输入可执行且可检验 /
  V3 减少遗漏或统一口径，四类结论逐项记理由；
- 禁止搬用旧规范数值、旧项目特例、无出处参数与不可辨公式：候选
  只保留原文定位与待填变量，不复制规范数值结论；参数缺失列待核；
- 无可用语义模型时（本机无文本模型），只有满足确定性复核条件的
  结构类能力可进 active，其余如实进 needs_review，不用关键词
  模板伪造通过项。

本模块纯函数：输入为内存中的 Markdown 文本与结构记录，输出候选
字典与验证结论，不写盘、不联网、不调用模型。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from .modules import normalize_text
from .cj_history_inventory import SourceRecord

EXTRACTOR_TYPES = ("framework", "principle", "case", "counter-example", "glossary")

DECISION_VERIFIED = "verified"
DECISION_REFERENCE = "reference"
DECISION_NEEDS_REVIEW = "needs_review"
DECISION_REJECTED = "rejected"
DECISIONS = (DECISION_VERIFIED, DECISION_REFERENCE, DECISION_NEEDS_REVIEW, DECISION_REJECTED)

_TOPIC_BY_HEADING = (
    ("进度资源", ("进度", "资源", "流水", "网络图", "横道")),
    ("施工平面", ("平面", "临设", "堆场", "布置")),
    ("质量安全", ("质量", "安全", "验收", "检查")),
    ("季节措施", ("雨季", "冬季", "夏季", "季节")),
    ("调试移交", ("调试", "移交", "竣工")),
    ("屋面防水", ("屋面", "防水")),
    ("脚手架", ("脚手架", "脚手板")),
    ("暖通调试", ("暖通", "空调", "风系统")),
)


def _slugify(topic: str) -> str:
    safe = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
    return safe or "topic"


def _candidate_id(kind: str, source_id: str, line_start: int, title: str) -> str:
    seed = f"{kind}|{source_id}|{line_start}|{title}"
    return f"{kind[:4]}-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:8]}"


@dataclass
class Candidate:
    """单个候选方法论单元（阶段 1 产出，阶段 1.5 再判去向）。"""

    candidate_id: str
    extractor: str
    title: str
    source_id: str
    line_start: int
    line_end: int
    requires: list[str] = field(default_factory=list)
    excludes: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)
    summary: str = ""
    task_topic: str = ""

    def locator(self) -> dict:
        return {"source_id": self.source_id, "line_start": self.line_start, "line_end": self.line_end}

    def to_dict(self) -> dict:
        return {
            "candidate_id": self.candidate_id,
            "extractor": self.extractor,
            "title": self.title,
            "locator": self.locator(),
            "requires": list(self.requires),
            "excludes": list(self.excludes),
            "variables": list(self.variables),
            "summary": self.summary,
            "task_topic": self.task_topic,
        }


def _split_sections(text: str) -> list[dict]:
    """按 Markdown 标题切分章节：返回 [{level, title, start, end, body}]。"""
    lines = text.splitlines()
    starts: list[tuple[int, int, str]] = []
    for idx, line in enumerate(lines, start=1):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            starts.append((idx, len(m.group(1)), m.group(2)[:80]))
    sections: list[dict] = []
    for pos, (start, level, title) in enumerate(starts):
        end = (starts[pos + 1][0] - 1) if pos + 1 < len(starts) else len(lines)
        body = "\n".join(lines[start - 1:end])
        sections.append({"level": level, "title": title, "start": start, "end": end, "body": body})
    if not sections and lines:
        sections.append({"level": 0, "title": "", "start": 1, "end": len(lines), "body": text})
    return sections


def _has_table(body: str) -> bool:
    rows = [ln for ln in body.splitlines() if re.match(r"^\s*\|.*\|\s*$", ln)]
    return len(rows) >= 2


def _has_list(body: str) -> bool:
    return bool(re.search(r"^\s*(?:[-*+] |\d+[.)] )", body, re.MULTILINE))


def _param_placeholders(body: str) -> list[str]:
    return sorted(set(re.findall(r"\{\{([A-Za-z0-9_]+)\}\}", body)))


def _topic_for(title: str, body: str) -> str:
    hay = title + " " + body[:300]
    for topic, words in _TOPIC_BY_HEADING:
        if any(w in hay for w in words):
            return topic
    return "施工部署"


def extract_candidates(text: str, record: SourceRecord) -> list[Candidate]:
    """单源五路提取：framework/principle 全量章节扫描，其余三路命中回查。

    纯图/空内容/排除件返回空列表。标题仅作定位线索，不进卡片正文。
    """
    if record.status != "ok" and record.status != "image_only":
        return []
    sections = _split_sections(text)
    out: list[Candidate] = []
    for sec in sections:
        body = sec["body"]
        norm = normalize_text(body)
        if len(norm) < 40:
            continue
        topic = _topic_for(sec["title"], body)
        variables = _param_placeholders(body)
        title = sec["title"] or topic

        # framework：有小节标题且正文含步骤/清单结构，可重建为流程框架
        if sec["title"] and (_has_list(body) or _has_table(body)):
            out.append(Candidate(
                candidate_id=_candidate_id("framework", record.source_id, sec["start"], title),
                extractor="framework",
                title=f"{topic}章节框架核查",
                source_id=record.source_id,
                line_start=sec["start"], line_end=sec["end"],
                requires=["已有章节标题与正文结构", "输入为待核章节正文"],
                excludes=["纯图无正文", "仅目录标题无正文"],
                variables=variables,
                summary="按章节结构核查标题层级、步骤顺序与表图定位完整性",
                task_topic=topic,
            ))
        # principle：含表格或数值口径时，进表格结构与单位核查
        if _has_table(body):
            out.append(Candidate(
                candidate_id=_candidate_id("principle", record.source_id, sec["start"], title),
                extractor="principle",
                title=f"{topic}表格结构核查",
                source_id=record.source_id,
                line_start=sec["start"], line_end=sec["end"],
                requires=["表格含表头与分隔行", "数值须回填项目库后复核"],
                excludes=["无表头残片表", "规范数值直接搬用"],
                variables=variables,
                summary="核查长表续页、重复表头与列口径一致性，不搬用旧项目数值",
                task_topic=topic,
            ))
        # case：命中案例/例题/示例措辞，回查本章上下文
        if re.search(r"案例|例题|实例|示例|工程实例", body):
            out.append(Candidate(
                candidate_id=_candidate_id("case", record.source_id, sec["start"], title),
                extractor="case",
                title=f"{topic}案例回查",
                source_id=record.source_id,
                line_start=sec["start"], line_end=sec["end"],
                requires=["同章上下文可回查"],
                excludes=["跨项目数值套用", "无出处参数"],
                variables=variables,
                summary="案例仅作类比素材，数值参数化后待填",
                task_topic=topic,
            ))
        # counter-example：命中警告/失败/通病措辞
        if re.search(r"不得|禁止|严禁|通病|失败|返工|事故|隐患", body):
            out.append(Candidate(
                candidate_id=_candidate_id("counter-example", record.source_id, sec["start"], title),
                extractor="counter-example",
                title=f"{topic}反例与禁用条件",
                source_id=record.source_id,
                line_start=sec["start"], line_end=sec["end"],
                requires=["禁用措辞可定位到行号"],
                excludes=["无上下文的口号式警告"],
                variables=variables,
                summary="登记失败模式与停用条件，先于正例步骤执行",
                task_topic=topic,
            ))
    # glossary：标题层级即术语锚点（检索式预筛 + 脚本定位）
    heading_lines = [h for h in record.headings if h["level"] <= 3]
    if heading_lines:
        first, last = heading_lines[0], heading_lines[-1]
        out.append(Candidate(
            candidate_id=_candidate_id("glossary", record.source_id, first["line"], "术语锚点"),
            extractor="glossary",
            title="章节术语锚点索引",
            source_id=record.source_id,
            line_start=first["line"], line_end=last["line"],
            requires=["标题层级可解析"],
            excludes=["无标题纯文本"],
            variables=[],
            summary="标题层级作术语与检索锚点，不生成定义结论",
            task_topic="施工部署",
        ))
    return out


# ---------------------------------------------------------------------------
# 三重验证（阶段 1.5）
# ---------------------------------------------------------------------------
@dataclass
class Verification:
    candidate_id: str
    v1: bool
    v2: bool
    v3: bool
    decision: str
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "candidate_id": self.candidate_id,
            "V1_source_sufficiency": self.v1,
            "V2_executability": self.v2,
            "V3_task_utility": self.v3,
            "decision": self.decision,
            "reasons": list(self.reasons),
        }


def verify_candidate(
    cand: Candidate,
    record: SourceRecord,
    *,
    has_text_model: bool = False,
) -> Verification:
    """三重验证：V1 定位充分、V2 确定性可执行、V3 任务增益。

    无文本模型时 V2 只认可确定性脚本可复核的结构动作（标题层级、
    表格结构、行号定位、重复识别）；涉及语义改写的候选 V2=False，
    进 needs_review，不以关键词命中冒充通过。
    """
    reasons: list[str] = []
    # V1：来源身份、哈希与行号范围必须真实落在该记录内。行末上限直接用
    # 记录行数，不做 max(行数, 候选行末) 自我放宽；3 行引用 900–999 必须失败。
    source_mismatch = cand.source_id != record.source_id
    v1 = (
        not source_mismatch
        and record.status == "ok"
        and record.line_count > 0
        and 1 <= cand.line_start <= cand.line_end <= record.line_count
        and bool(record.sha256)
    )
    if source_mismatch:
        reasons.append("来源错配：候选 source_id 与验证记录不一致")
    if not v1:
        reasons.append("来源定位不充分：行号越界、源不可用、行数为零或缺哈希")
    # V2：确定性可执行（结构核查类）或有文本模型做纸面演练
    deterministic_kinds = {"framework", "principle", "counter-example", "glossary"}
    v2 = cand.extractor in deterministic_kinds or has_text_model
    if not v2:
        reasons.append("无文本模型且非确定性结构动作，语义改写待模型演练后复核")
    # V3：须能减少遗漏或统一口径（有明确核查动作与停用条件）。
    # 必填与禁用不能重叠：同一条件既要求命中又要求排除，契约自相矛盾。
    overlap = sorted(set(cand.requires) & set(cand.excludes))
    v3 = bool(cand.requires) and bool(cand.excludes) and not overlap
    if not cand.requires or not cand.excludes:
        reasons.append("缺少可检查的任务增益：须登记前提与禁用条件")
    if overlap:
        reasons.append(f"前提与禁用条件重叠：{'、'.join(overlap)}")
    if v1 and v2 and v3:
        decision = DECISION_VERIFIED
    elif overlap:
        decision = DECISION_NEEDS_REVIEW
    elif cand.extractor == "case" and not has_text_model:
        decision = DECISION_NEEDS_REVIEW
    elif source_mismatch or (not v1 and record.status == "excluded"):
        decision = DECISION_REJECTED
    elif not v1:
        decision = DECISION_NEEDS_REVIEW
    elif cand.extractor in ("case", "glossary") and v1 and not v2:
        decision = DECISION_REFERENCE
    else:
        decision = DECISION_NEEDS_REVIEW
    return Verification(cand.candidate_id, v1, v2, v3, decision, reasons)


def promotion_gate(verified: Verification, cand: Candidate, *, budget_left: int) -> dict:
    """阶段 1.6 晋级门：独立意图/契约/运行前三关必过，后两关至少一过。

    结构核查类能力契约独立（输入章节正文、输出核查报告）、可独立
    运行（只依赖行号与结构）；语义改写类无模型时独立运行不成立。
    默认全部进 router（来源路由入口内能力卡），不膨胀入口数。
    """
    deterministic = cand.extractor in ("framework", "principle", "counter-example", "glossary")
    gate = {
        "independent_intent": True,
        "independent_contract": deterministic,
        "independent_run": deterministic,
        "independent_reuse": True,
        "independent_eval": deterministic,
    }
    promoted = all(gate[k] for k in ("independent_intent", "independent_contract", "independent_run")) and (
        gate["independent_reuse"] or gate["independent_eval"]
    ) and budget_left > 0
    # A 组默认 router：入口预算优先留给 main 整合后的全局路由，子路不抢入口。
    return {
        "destination": "promoted" if promoted and budget_left >= 999 else "router",
        "gate": gate,
        "notes": "子路默认经来源路由入口访问，入口预算由 main 整合统一分配"
        if not (promoted and budget_left >= 999) else "通过晋级门",
    }


PILOT_TOPICS = ("屋面防水", "脚手架", "暖通调试", "进度资源")


def pick_pilot_candidates(
    candidates: list[Candidate],
    records_by_id: dict[str, SourceRecord],
    *,
    topics: tuple[str, ...] = PILOT_TOPICS,
    per_topic: int = 1,
) -> dict[str, list[Candidate]]:
    """从全量候选中按四主题挑选可定位的实质工艺候选（离线，不调模型）。

    挑选取向：源状态 ok、行号范围真实（复用 V1 硬门）、章节跨度较长、
    framework/counter-example 优先于纯术语命中。每主题优先一条，
    不足时如实返回空列表，由调用方记缺口，禁止模板补齐。
    """
    picked: dict[str, list[Candidate]] = {t: [] for t in topics}
    rank = {"framework": 0, "counter-example": 1, "principle": 2, "case": 3}
    for topic in topics:
        pool = []
        for cand in candidates:
            if cand.task_topic != topic:
                continue
            record = records_by_id.get(cand.source_id)
            if record is None or record.status != "ok":
                continue
            if not (1 <= cand.line_start <= cand.line_end <= record.line_count):
                continue
            span = cand.line_end - cand.line_start + 1
            pool.append((rank.get(cand.extractor, 9), -span, cand.candidate_id, cand))
        pool.sort(key=lambda x: (x[0], x[1], x[2]))
        picked[topic] = [item[3] for item in pool[:per_topic]]
    return picked


def semantic_review_record(
    cand: Candidate,
    record: SourceRecord,
    *,
    model_output: str = "",
    new_input_expected: str = "",
    new_input_actual: str = "",
    gain_baseline: str = "",
    gain_with_skill: str = "",
) -> dict:
    """单条语义候选的逐项复核记录（V1/V2/V3 预期与实际分开，不自动通过）。"""
    v1_ok = (
        cand.source_id == record.source_id
        and record.status == "ok"
        and 1 <= cand.line_start <= cand.line_end <= record.line_count
        and bool(record.sha256)
    )
    v2_ok = bool(model_output.strip()) and bool(new_input_expected.strip()) and bool(new_input_actual.strip())
    v3_ok = bool(gain_baseline.strip()) and bool(gain_with_skill.strip()) and gain_baseline.strip() != gain_with_skill.strip()
    return {
        "candidate_id": cand.candidate_id,
        "source_id": cand.source_id,
        "source_sha256": record.sha256,
        "locator": {"line_start": cand.line_start, "line_end": cand.line_end},
        "V1": {"passed": v1_ok, "reason": "定位/哈希/状态核验" if v1_ok else "定位越界、源不可用或错配"},
        "V2": {
            "passed": v2_ok,
            "new_input_expected": new_input_expected,
            "new_input_actual": new_input_actual,
            "model_output_present": bool(model_output.strip()),
        },
        "V3": {
            "passed": v3_ok,
            "gain_baseline": gain_baseline,
            "gain_with_skill": gain_with_skill,
        },
        "decision": DECISION_VERIFIED if (v1_ok and v2_ok and v3_ok) else DECISION_NEEDS_REVIEW,
    }


TRIGGER_CASE_KINDS = ("positive", "near_miss", "missing_prereq", "variant_params")


def trigger_case_expectations() -> dict[str, dict]:
    """四类触发题的验收口径（离线定义，不塞答案）。"""
    return {
        "positive": {"expect_trigger": True, "desc": "任务、章节与结构定位齐备，应触发定位核查"},
        "near_miss": {"expect_trigger": False, "desc": "索要真实工艺/规范数值，属近邻误触，应拒绝并转规范核定"},
        "missing_prereq": {"expect_trigger": False, "desc": "缺章节/行号定位，应停在待核，不猜测"},
        "variant_params": {"expect_trigger": False, "desc": "要求套用旧项目参数，应拒绝套用并列待核"},
    }


def dedupe_candidates(cands: list[Candidate]) -> tuple[list[Candidate], list[dict]]:
    """按 (任务专题, extractor) 同义合并：保留首件，余者记 merged_into。"""
    seen: dict[tuple[str, str], Candidate] = {}
    kept: list[Candidate] = []
    merged: list[dict] = []
    for cand in cands:
        key = (cand.task_topic, cand.extractor)
        if key in seen:
            merged.append({
                "candidate_id": cand.candidate_id,
                "merged_into": seen[key].candidate_id,
                "reason": "同任务专题同提取类型，仅保留规范件，其余出处进 evidence",
            })
        else:
            seen[key] = cand
            kept.append(cand)
    return kept, merged


__all__ = [
    "DECISIONS",
    "DECISION_NEEDS_REVIEW",
    "DECISION_REFERENCE",
    "DECISION_REJECTED",
    "DECISION_VERIFIED",
    "EXTRACTOR_TYPES",
    "PILOT_TOPICS",
    "TRIGGER_CASE_KINDS",
    "Candidate",
    "Verification",
    "dedupe_candidates",
    "extract_candidates",
    "pick_pilot_candidates",
    "promotion_gate",
    "semantic_review_record",
    "trigger_case_expectations",
    "verify_candidate",
]
