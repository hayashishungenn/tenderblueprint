"""S42 要求裁决：把主题召回与做法采用分开。

要求原文先拆成条款，提取动作、对象、部位、材料、否定范围和例外前提；
主题只负责召回候选模块，候选是否可采用由本模块逐条裁决。无法识别的
双重否定、指代或禁止对象转人工，不静默放行。

状态字典来自 :mod:`tenderblueprint.contracts`：
``allowed``、``forbidden``、``conditional_unknown``、``conflict``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..contracts import ADJUDICATION_STATUSES, OBLIGATIONS

# 词表只用于召回与初筛，命中不代表适用性已核；未知词条转人工。
PART_TERMS = (
    "地下室", "地下层", "屋面", "外墙", "内墙", "卫生间", "厨房间", "楼地面",
    "地面", "顶棚", "幕墙", "采光顶", "金属屋面", "管道", "风管", "桥架",
    "设备基础", "基坑", "梁", "板", "柱", "楼梯", "阳台", "门窗", "女儿墙",
)
MATERIAL_TERMS = (
    "卷材", "涂膜", "涂料", "防水砂浆", "保温板", "挤塑板", "岩棉", "玻璃棉",
    "砌块", "砌体", "混凝土", "钢筋", "钢结构", "铝板", "石材", "瓷砖",
    "镀锌钢管", "不锈钢", "铜管", "PPR", "PVC", "电缆", "母线", "桥架",
)
ACTION_TERMS = (
    "采用", "使用", "铺贴", "涂刷", "安装", "设置", "施工", "验收", "检查",
    "浇筑", "砌筑", "焊接", "吊装", "敷设", "连接", "保温", "防水", "回填",
    "拆除", "改造", "检测", "试验",
)
PROHIBITION_MARKERS = ("禁止", "严禁", "不得", "不应", "不允许", "不能", "不可", "禁用")
MUST_MARKERS = ("必须", "应当", "须", "需")
MAY_MARKERS = ("可采用", "可以使用", "宜采用", "允许采用", "可", "宜", "允许")
ALTERNATIVE_MARKERS = ("涂膜", "涂料", "改性沥青", "高分子", "替代", "改用", "另行", "排除", "其他材料")
CHECK_MARKERS = ("检查", "核查", "复核", "验收", "记录", "试验", "检测")
DOUBLE_NEGATION = ("不得不", "不能不", "并非不得", "不是不得", "未禁止", "不得不再", "严禁不")
PRONOUNS = ("该部位", "上述部位", "该材料", "上述材料", "此部位", "其", "该做法")

_SENTENCE_SPLIT = re.compile(r"[。；;！？\n]")
_CLAUSE_TERMINAL = re.compile(r"[。；;！？\n]")


@dataclass
class ClauseProfile:
    """单条款的轻量语法画像；偏移相对要求全文。"""

    index: int
    text: str
    start: int
    end: int
    obligation: str = "may"
    part: str = ""
    material: str = ""
    materials: tuple[str, ...] = ()
    action: str = ""
    object: str = ""
    exception: str = ""
    negation_scope: tuple[int, int] | None = None
    manual_review_reasons: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)

    @property
    def manual_review(self) -> bool:
        return bool(self.manual_review_reasons)


def _first_term(text: str, terms: tuple[str, ...]) -> tuple[str, int]:
    found: list[tuple[int, int, str]] = []
    for term in terms:
        index = text.find(term)
        if index >= 0:
            found.append((index, -len(term), term))
    if not found:
        return "", -1
    found.sort()
    _index, _neg_len, term = found[0]
    return term, text.find(term)


def _obligation(text: str) -> tuple[str, int]:
    for marker in PROHIBITION_MARKERS:
        index = text.find(marker)
        if index >= 0:
            return "must_not", index
    for marker in MUST_MARKERS:
        index = text.find(marker)
        if index >= 0:
            return "must", index
    for marker in MAY_MARKERS:
        index = text.find(marker)
        if index >= 0:
            return "may", index
    return "may", -1


def _exceptions(text: str) -> str:
    match = re.search(r"除(.{1,24}?)(?:以外|外|除外)", text)
    if match:
        return match.group(0).strip()
    match = re.search(r"(?:但|例外)(.{1,24})", text)
    return match.group(0).strip() if match else ""


def _split_clause_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_SPLIT.finditer(text):
        if match.start() > start:
            spans.append((start, match.start()))
        start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    if not spans and text.strip():
        spans = [(0, len(text))]

    out: list[tuple[int, int]] = []
    for span_start, span_end in spans:
        segment = text[span_start:span_end]
        pieces = segment.split("，")
        # 只在逗号两侧都出现明确部位且各带义务词时拆分，避免把普通并列
        # 措施拆成互相冲突的条款。
        part_hits = [
            any(term in piece for term in PART_TERMS)
            and any(
                marker in piece
                for marker in PROHIBITION_MARKERS + MUST_MARKERS + MAY_MARKERS
            )
            for piece in pieces
        ]
        if "，" in segment and sum(part_hits) >= 2:
            cursor = span_start
            for piece in pieces:
                stripped = piece.strip()
                if stripped:
                    lead = len(piece) - len(piece.lstrip())
                    out.append((cursor + lead, cursor + lead + len(stripped)))
                cursor += len(piece) + 1
        else:
            out.append((span_start, span_end))
    return out


def _parse_clause(raw: str, index: int, start: int) -> ClauseProfile:
    text = raw.strip()
    profile = ClauseProfile(index=index, text=text, start=start, end=start + len(text))
    obligation, marker_index = _obligation(text)
    profile.obligation = obligation

    part, _ = _first_term(text, PART_TERMS)
    found: list[tuple[int, int, str]] = []
    for term in MATERIAL_TERMS:
        cursor = 0
        while True:
            index = text.find(term, cursor)
            if index < 0:
                break
            found.append((index, -len(term), term))
            cursor = index + 1
    found.sort()
    materials = tuple(dict.fromkeys(term for _index, _neg, term in found))
    material = materials[0] if materials else ""
    action, _ = _first_term(text, ACTION_TERMS)
    profile.part = part
    profile.material = material
    profile.materials = materials
    profile.action = action
    profile.object = material or action or text
    profile.exception = _exceptions(text)

    for phrase in DOUBLE_NEGATION:
        if phrase in text:
            profile.manual_review_reasons.append(f"双重否定或否定边界不清：{phrase}")
            break
    if obligation == "must_not" and marker_index >= 0:
        profile.negation_scope = (marker_index, len(text))
    if any(pronoun in text for pronoun in PRONOUNS) and not part and not material:
        profile.manual_review_reasons.append("指代对象缺少部位或材料，无法确认适用范围")
    if obligation == "must_not" and not material:
        profile.manual_review_reasons.append("未识别禁止采用的材料或做法")
    if profile.exception and any(
        token in profile.exception for token in ("设计", "规范", "另行", "有关", "其他")
    ):
        profile.unresolved.append(f"例外前提需项目核定：{profile.exception}")
    if obligation == "must" and material and not part:
        profile.unresolved.append("要求未明确施工部位，材料适用部位待核")
    if profile.obligation not in OBLIGATIONS:
        profile.manual_review_reasons.append("义务类型无法判定")
    return profile


def parse_requirement(text: str) -> dict:
    """把要求原文拆成条款画像；返回 ``{text, clauses, manual_review...}``。"""
    source = str(text or "")
    clauses = [
        _parse_clause(source[start:end], index, start)
        for index, (start, end) in enumerate(_split_clause_spans(source))
        if source[start:end].strip()
    ]
    reasons: list[str] = []
    for clause in clauses:
        for reason in clause.manual_review_reasons:
            if reason not in reasons:
                reasons.append(reason)
    return {
        "text": source,
        "clauses": clauses,
        "manual_review": bool(reasons),
        "manual_review_reasons": reasons,
    }


def _module_facts(module: dict, texts: dict[str, str]) -> dict:
    meta = "\n".join(
        [
            str(module.get("title") or ""),
            " ".join(str(t) for t in module.get("topics") or []),
            " ".join(str(t) for t in module.get("requires") or []),
            " ".join(str(t) for t in module.get("excludes") or []),
        ]
    )
    corpus = "\n".join([meta, *[str(text) for text in texts.values()]])
    parts = tuple(term for term in PART_TERMS if term in corpus)
    materials = tuple(term for term in MATERIAL_TERMS if term in corpus)
    return {
        "corpus": corpus,
        "parts": parts,
        "materials": materials,
        "meta_parts": tuple(term for term in PART_TERMS if term in meta),
        "meta_materials": tuple(term for term in MATERIAL_TERMS if term in meta),
    }


def _alternative_materials(profile: ClauseProfile) -> bool:
    """仅把相邻材料均以“或”连接的明确任选结构按择一处理。"""
    terms = profile.materials
    return len(terms) > 1 and all(
        re.search(re.escape(left) + r"\s*或(?:者)?\s*" + re.escape(right), profile.text)
        for left, right in zip(terms, terms[1:])
    )


def _relevance(profile: ClauseProfile, facts: dict) -> str:
    """ ``relevant`` / ``not_applicable`` / ``conditional``。"""
    if profile.manual_review:
        return "relevant"
    part = profile.part
    material = profile.material
    if part:
        if facts["parts"] and part not in facts["parts"]:
            return "not_applicable"
        if not facts["parts"]:
            return "conditional"
    if profile.obligation == "must" and material:
        if _alternative_materials(profile) and set(profile.materials).intersection(facts["materials"]):
            return "relevant"
        if facts["materials"] and material not in facts["materials"]:
            return "not_applicable"
        if not facts["materials"]:
            return "not_applicable"
    if profile.obligation not in ("must_not",) and material:
        # 正向要求只召回正文提到该材料的模块；纯主题命中由调用方另行保留。
        if material not in facts["materials"]:
            return "not_applicable"
    if profile.obligation == "must_not" and material:
        # 禁用要求：正文提到禁用材料的模块必须审查；部位相符但未提材料的
        # 模块可能是替代做法，保留审查；两者都没有则不召回。
        if material not in facts["materials"] and not (part and part in facts["parts"]):
            return "not_applicable"
    return "relevant"


def _has_alternative_or_check(text: str) -> bool:
    return any(marker in text for marker in ALTERNATIVE_MARKERS + CHECK_MARKERS)


def _is_negated(text: str, position: int, window: int = 18) -> bool:
    # 否定只在同一分句内生效；跨逗号/句号的否定不得覆盖下一部位的肯定采用。
    boundary = max(
        text.rfind(mark, 0, position) for mark in ("，", ",", "。", "；", ";", "\n")
    )
    before = text[max(boundary + 1, position - window):position]
    # “不采用涂膜改为采用卷材”中否定范围止于改用动作。
    before = re.split(r"改为|改用|转为|另行采用|换用|而采用|但采用", before)[-1]
    return any(marker in before for marker in PROHIBITION_MARKERS + ("不采用", "未采用", "不使用", "未使用"))


def _part_applies(profile: ClauseProfile, sentence: str) -> bool:
    """证据句是否属于条款部位；句中出现另一明确部位时排除。"""
    if not profile.part or profile.part in sentence:
        return True
    return not any(term in sentence for term in PART_TERMS)


def _sentence_at(text: str, position: int) -> str:
    start = 0
    for match in _SENTENCE_SPLIT.finditer(text):
        if match.start() <= position:
            start = match.end()
        else:
            return text[start:match.start()].strip()
    return text[start:].strip()


def _block_evidence(
    texts: dict[str, str], term: str
) -> tuple[list[dict], list[dict]]:
    positives: list[dict] = []
    negated: list[dict] = []
    for block_id, text in texts.items():
        for match in re.finditer(re.escape(term), text):
            item = {
                "block_id": block_id,
                "trigger": _sentence_at(text, match.start()),
                "term": term,
            }
            if _is_negated(text, match.start()):
                negated.append(item)
            else:
                positives.append(item)
    return positives, negated


def _clause_decision(
    profile: ClauseProfile, module: dict, texts: dict[str, str], facts: dict
) -> dict:
    relevance = _relevance(profile, facts)
    base = {
        "clause_index": profile.index,
        "clause": profile.text,
        "obligation": profile.obligation,
        "part": profile.part,
        "material": profile.material,
        "action": profile.action,
        "status": "allowed",
        "trigger": "",
        "block_ids": [],
        "unresolved": list(profile.unresolved),
        "compliance_note": "",
    }
    if profile.manual_review:
        return {
            **base,
            "status": "conditional_unknown",
            "unresolved": list(profile.manual_review_reasons) + base["unresolved"],
        }
    if relevance == "not_applicable":
        return {**base, "status": "not_applicable"}
    if relevance == "conditional":
        missing = "模块未标明部位" if profile.part else "模块未标明材料体系"
        return {
            **base,
            "status": "conditional_unknown",
            "unresolved": base["unresolved"] + [f"{missing}，无法判定是否适用"],
        }

    if profile.obligation == "must_not":
        terms = list(profile.materials) or ([profile.material] if profile.material else [])
        if not terms:
            return {
                **base,
                "status": "conditional_unknown",
                "unresolved": base["unresolved"] + ["禁止对象未识别"],
            }
        positive_hits: list[dict] = []
        compliant_terms: list[str] = []
        unresolved_terms: list[str] = []
        all_negated: list[dict] = []
        for term in terms:
            positives, negated = _block_evidence(texts, term)
            positives = [item for item in positives if _part_applies(profile, item["trigger"])]
            negated = [item for item in negated if _part_applies(profile, item["trigger"])]
            if positives:
                positive_hits.extend(positives)
            elif negated:
                all_negated.extend(negated)
                if any(
                    _has_alternative_or_check(item["trigger"])
                    for item in negated
                ):
                    compliant_terms.append(term)
                else:
                    unresolved_terms.append(term)
            else:
                # 通用检查记录或其他工序中的材料名无法证明本条禁用对象已排除。
                unresolved_terms.append(term)

        if positive_hits:
            has_compliant = bool(compliant_terms or all_negated)
            return {
                **base,
                "status": "conflict" if has_compliant else "forbidden",
                "trigger": positive_hits[0]["trigger"],
                "block_ids": sorted({item["block_id"] for item in positive_hits}),
                "unresolved": base["unresolved"]
                + (
                    ["模块同时出现禁用做法与排除/核查表述，需人工裁决"]
                    if has_compliant
                    else []
                ),
            }
        if unresolved_terms:
            return {
                **base,
                "status": "conditional_unknown",
                "trigger": (all_negated[0]["trigger"] if all_negated else ""),
                "block_ids": sorted({item["block_id"] for item in all_negated}),
                "unresolved": base["unresolved"]
                + [
                    f"未确认{term}的排除措施或核查记录"
                    for term in unresolved_terms
                ],
            }
        return {
            **base,
            "status": "allowed",
            "trigger": (all_negated[0]["trigger"] if all_negated else ""),
            "block_ids": sorted({item["block_id"] for item in all_negated}),
            "compliance_note": (
                f"招标要求禁止采用{'、'.join(terms)}；本方案未采用该做法，"
                "已列替代做法或核查记录。"
            ),
        }

    if profile.obligation == "must":
        terms = list(profile.materials) or ([profile.material] if profile.material else [])
        confirmed: list[dict] = []
        missing: list[str] = []
        alternative = _alternative_materials(profile)
        for term in terms:
            positives, negated = _block_evidence(texts, term)
            positives = [
                item for item in positives
                if _part_applies(profile, item["trigger"])
                and re.search(r"采用|使用|改用|铺贴|涂刷|安装|浇筑|砌筑|敷设|施工", item["trigger"])
                and not re.search(r"待定|待核|未定|待确认|库存|备选", item["trigger"])
            ]
            negated = [item for item in negated if _part_applies(profile, item["trigger"])]
            if negated and not (alternative and not positives):
                return {
                    **base,
                    "status": "conflict" if positives else "forbidden",
                    "trigger": negated[0]["trigger"],
                    "block_ids": sorted({item["block_id"] for item in negated}),
                    "unresolved": base["unresolved"]
                    + [f"模块明确不采用要求材料 {term}"],
                }
            if positives:
                confirmed.extend(positives)
            else:
                missing.append(f"未找到模块肯定采用 {term} 的正文证据")
        if confirmed:
            base["trigger"] = "；".join(dict.fromkeys(item["trigger"] for item in confirmed))
            base["block_ids"] = sorted({item["block_id"] for item in confirmed})
        if missing and not (alternative and confirmed):
            base["status"] = "conditional_unknown"
            base["unresolved"].extend(missing)
        return base
    return base


def _combine_statuses(statuses: list[str]) -> str:
    relevant = [status for status in statuses if status != "not_applicable"]
    if not relevant:
        return "not_applicable"
    if "conflict" in relevant:
        return "conflict"
    if "forbidden" in relevant and "allowed" in relevant:
        return "conflict"
    if "forbidden" in relevant:
        return "forbidden"
    if "conditional_unknown" in relevant:
        return "conditional_unknown"
    return "allowed"


def _module_decisions(
    req_id: str,
    clauses: list[ClauseProfile],
    module: dict,
    texts: dict[str, str],
    *,
    candidate: bool,
) -> dict | None:
    facts = _module_facts(module, texts)
    decisions = [
        _clause_decision(clause, module, texts, facts)
        for clause in clauses
        if candidate
        or (clause.obligation == "must_not" and any(t in facts["materials"] for t in clause.materials))
        or (clause.material and clause.material in facts["meta_materials"])
        or (clause.part and clause.part in facts["meta_parts"])
    ]
    decisions = [item for item in decisions if item["status"] != "not_applicable"]
    if not decisions:
        return None
    status = _combine_statuses([item["status"] for item in decisions])
    block_ids = sorted({bid for item in decisions for bid in item["block_ids"]})
    unresolved = [
        reason
        for item in decisions
        for reason in item["unresolved"]
        if reason
    ]
    triggers = [item["trigger"] for item in decisions if item["trigger"]]
    notes = [item["compliance_note"] for item in decisions if item["compliance_note"]]
    return {
        "req_id": req_id,
        "module_id": str(module.get("module_id")),
        "status": status,
        "clauses": decisions,
        "block_ids": block_ids,
        "trigger": triggers[0] if triggers else "",
        "unresolved": list(dict.fromkeys(unresolved)),
        "compliance_note": " ".join(dict.fromkeys(notes)),
    }


def adjudicate_requirement(
    req: dict,
    modules: list[dict],
    texts_by_module: dict[str, dict[str, str]],
    *,
    candidate_ids: set[str] | None = None,
) -> dict:
    """对一条要求裁决全部候选模块；只返回与条款有交集的模块。"""
    profile = parse_requirement(req.get("text") or "")
    candidates = set(candidate_ids or ())
    adjudications: list[dict] = []
    for module in modules:
        mid = str(module.get("module_id"))
        decision = _module_decisions(
            str(req.get("req_id") or ""),
            profile["clauses"],
            module,
            texts_by_module.get(mid) or {},
            candidate=mid in candidates,
        )
        if decision is not None:
            adjudications.append(decision)

    conflicts: list[dict] = []
    for item in adjudications:
        if item["status"] in ("forbidden", "conflict"):
            conflicts.append(
                {
                    "req_id": item["req_id"],
                    "module_id": item["module_id"],
                    "status": item["status"],
                    "trigger": item["trigger"],
                    "block_ids": item["block_ids"],
                    "unresolved": item["unresolved"],
                    "reason": (
                        "候选模块出现禁用做法"
                        if item["status"] == "forbidden"
                        else "候选模块同时出现禁用做法与排除表述，或条款间裁决冲突"
                    ),
                    "resolved": False,
                }
            )
    return {
        "profile": {
            "text": profile["text"],
            "clauses": [
                {
                    "index": clause.index,
                    "text": clause.text,
                    "obligation": clause.obligation,
                    "part": clause.part,
                    "material": clause.material,
                    "action": clause.action,
                    "exception": clause.exception,
                    "manual_review": clause.manual_review,
                }
                for clause in profile["clauses"]
            ],
            "manual_review": profile["manual_review"],
            "manual_review_reasons": profile["manual_review_reasons"],
        },
        "adjudications": adjudications,
        "conflicts": conflicts,
        "blocked_module_ids": [
            item["module_id"] for item in adjudications if item["status"] in ("forbidden", "conflict")
        ],
        "conditional_module_ids": [
            item["module_id"] for item in adjudications if item["status"] == "conditional_unknown"
        ],
        "allowed_module_ids": [
            item["module_id"] for item in adjudications if item["status"] == "allowed"
        ],
        "compliance_notes": [
            {"req_id": item["req_id"], "module_id": item["module_id"], "note": item["compliance_note"]}
            for item in adjudications
            if item["compliance_note"]
        ],
    }


__all__ = [
    "ADJUDICATION_STATUSES",
    "ClauseProfile",
    "adjudicate_requirement",
    "parse_requirement",
]
