"""S48 一句话调用解析与入口路由（纯函数，无网络、无模型加载）。

解析字段：项目/建筑类型、所在地、输入件、编制类型（路由）、输出模式、
重点、篇幅、私有资料权限。用户偏好与招标硬约束冲突时只输出差异并以
硬约束为准（``resolution=hard_constraint_wins``）。未提供招标文件时按
用户意图给出 ``pure_template`` 或 ``missing_inputs_draft``，且
``pseudo_requirements_generated`` 恒为 False——本模块不生成任何
招标要求条目，真实入口拒绝反向构造（见 capability.py）。
"""
from __future__ import annotations

import re

FORMAT_NAME = "tenderblueprint-s48-intent"
FORMAT_VERSION = "1.0"

ROUTES = (
    "pure_template",
    "single_plan",
    "whole_bid",
    "modify_continue",
    "review",
    "export",
    "missing_inputs_draft",
    "standards_query",
)

_LOCATION_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("上海", ("上海", "沪上", "沪项目")),
    ("江苏", ("江苏", "苏州", "南京", "无锡", "常州", "徐州", "南通", "扬州", "盐城", "泰州")),
    ("浙江", ("浙江", "杭州", "宁波", "温州", "嘉兴", "绍兴", "金华", "台州")),
]
_OTHER_PROVINCES = ("北京", "广东", "四川", "湖北", "湖南", "安徽", "福建", "山东", "河南", "天津", "重庆", "陕西", "河北", "山西", "江西", "辽宁", "吉林", "黑龙江", "云南", "贵州", "广西", "海南", "甘肃", "青海", "新疆", "西藏", "宁夏", "内蒙古")

_FOCUS_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("屋面防水", ("屋面防水", "防水做法", "屋面工程")),
    ("进度计划", ("进度计划", "施工进度", "工期计划")),
    ("施工平面", ("施工平面", "平面布置")),
    ("劳动力资源", ("劳动力", "资源计划")),
    ("质量", ("质量控制", "质量管理", "质量")),
    ("安全", ("安全文明", "安全生产", "安全")),
    ("机电暖通", ("机电", "暖通", "给排水", "消防", "电气")),
    ("土建主体", ("土建", "主体结构", "混凝土")),
    ("装修装饰", ("装修", "装饰")),
    ("季节措施", ("雨季", "冬季施工", "季节措施", "夏季施工")),
    ("防水", ("防水",)),
]

# 常见材料词：仅用于与硬约束 forbidden_materials 做差异提示，不做选材裁决。
_MATERIAL_WORDS = (
    "防水卷材", "改性沥青卷材", "SBS卷材", "卷材", "聚氨酯涂料", "涂料",
    "铝模", "盘扣", "扣件式", "碗扣", "预拌砂浆", "现场搅拌",
)

_ROUTE_REFERENCES = {
    "pure_template": ["references/authoring/typst-document.md", "references/authoring/page-types.md"],
    "single_plan": ["references/core/tender-analysis.md", "references/disciplines/index.md", "references/authoring/content-authoring.md"],
    "whole_bid": ["references/core/workflow.md", "references/authoring/content-authoring.md", "references/authoring/reference-library.md"],
    "modify_continue": ["references/core/workflow.md", "references/core/evidence-model.md"],
    "review": ["references/core/scoring-review.md", "references/authoring/typst-document.md"],
    "export": ["references/core/scoring-review.md", "references/core/workflow.md"],
    "missing_inputs_draft": ["references/core/workflow.md", "references/core/tender-analysis.md"],
    "standards_query": ["references/engineering/standards-index.md"],
}


def _contains(text: str, *words: str) -> bool:
    return any(w in text for w in words)


def _detect_location(text: str) -> str | None:
    for name, words in _LOCATION_PATTERNS:
        if _contains(text, *words):
            return name
    for name in _OTHER_PROVINCES:
        if f"{name}项目" in text or f"{name}的" in text or f"{name}工程" in text:
            return name
    return None


def _detect_building_type(text: str) -> str | None:
    for word in ("住宅", "厂房", "医院", "学校", "办公楼", "综合楼", "市政", "桥梁", "管廊"):
        if word in text:
            return word
    return None


def _clauses(text: str) -> list[str]:
    return re.split(r"[，,。；;！？!?\n]", re.sub(r"[ \t]+", "", text))


def _detect_inputs(text: str) -> list[str]:
    found: list[str] = []
    checks = [
        ("招标文件", ("招标文件",)),
        ("补遗答疑", ("补遗", "答疑", "澄清")),
        ("工程量清单", ("工程量清单", "清单")),
        ("图纸", ("图纸", "施工图")),
        ("合同", ("合同文件", "合同条款")),
    ]
    clauses = _clauses(text)
    missing = r"(?:没有|未(?:提供|上传|收到|给出|附|拿到|取得|提交)|缺(?:少|失)?|无|不存在|没给|没收到|没提供)"
    for label, words in checks:
        target = "(?:" + "|".join(map(re.escape, words)) + ")"
        negated = rf"{missing}.{{0,8}}{target}|{target}(?:目前|尚|暂|还)?{missing}(?:$|并|请|先)"
        if _contains(text, *words) and not any(re.search(negated, c) for c in clauses):
            found.append(label)
    # 仅出现“技术标”不算提供了招标文件。
    return found


def _detect_focus(text: str) -> list[str]:
    hits: list[tuple[int, str]] = []
    seen: set[str] = set()
    for label, words in _FOCUS_KEYWORDS:
        for w in words:
            idx = text.find(w)
            if idx >= 0 and label not in seen:
                # “屋面防水”已命中时不再单列“防水”。
                if label == "防水" and "屋面防水" in seen:
                    continue
                seen.add(label)
                hits.append((idx, label))
                break
    hits.sort()
    return [label for _, label in hits]


def _detect_modes(text: str) -> list[str]:
    modes: list[str] = []
    if _contains(text, "A4", "文字型", "文字稿", "文字版"):
        modes.append("document")
    requested = re.sub(r"(?:不做|不要|不出|不需要|不用|取消|去掉)[^，。；,;\n]*", "", text)
    if _contains(requested, "图册", "图文型", "图文版", "16:9", "16：9"):
        modes.append("visual")
    return modes


def _detect_requested_route(text: str) -> str | None:
    if _contains(text, "只查国家标准", "只查标准", "查询国家标准", "查一下国家标准", "标准与图集", "国家标准与图集"):
        return "standards_query"
    if _contains(text, "纯模板", "只要模板", "空模板", "先给模板", "模板就行", "要个模板"):
        return "pure_template"
    if _contains(text, "正式导出", "导出交付", "正式交付", "交付发布", "正式发布"):
        return "export"
    if _contains(text, "导出") and _contains(text, "草稿"):
        return "export"
    if _contains(text, "审核", "评审一下", "审查这份", "帮我评审", "模拟评标", "模拟评分"):
        # “审核后导出”以主要动词顺序判定：审核在前且无正式授权词时先审核。
        return "review"
    if _contains(text, "修改已有", "在原稿上改", "续编", "接着做", "继续上一份", "断点继续", "接着上一"):
        return "modify_continue"
    if _contains(
        text,
        "单方案", "单个方案", "只做", "这一章", "单章", "专项方案",
        "只编制", "只写一章",
    ):
        return "single_plan"
    if _contains(text, "技术标", "施工组织设计", "整本", "完整标书", "全套标书"):
        return "whole_bid"
    return None


def _detect_page_limit(text: str) -> tuple[int | None, int | None]:
    # R3.8：页限正则收紧——上限词须紧邻数字（原 \D{0,4}? 会把
    # “限售房 3栋共120页”类无关数字误配为页限）。
    limit_match = re.search(r"(?:不超过|总页数不超过|不得超过|页数上限|页限)\s*[：:]?\s*(\d{1,4})\s*页", text)
    if limit_match:
        return int(limit_match.group(1)), None
    plain = re.search(r"(\d{1,4})\s*页(?:以内|之内)", text)
    if plain:
        return int(plain.group(1)), None
    approx_match = re.search(r"(?:约|大约|左右)\s*(\d{1,4})\s*页", text)
    if approx_match:
        return None, int(approx_match.group(1))
    return None, None


def _detect_private_permission(text: str, focus: list[str]) -> tuple[str, list[str]]:
    # S64：私有授权须明确资料对象（历史标书/私有库/本地库），保留否定与
    # 条件上下文；“本机 Python/Typst”等工具使用不算私有资料授权。
    # 混合句（允许屋面 + 禁止其他专业）按允许范围 + 否定并存处理：
    # 允许子句命中且否定子句限定其他对象时，仅允许对应范围。
    clauses = [c for c in _clauses(text) if _contains(c, "本机", "历史", "私有", "本地库")]
    # 先排除纯工具子句：本机 + 工具名（Python/Typst/字体等）且无资料对象。
    tool_only = r"(?:Python|Typst|python|typst|字体|渲染|编译|计算器|解释器)"
    material_obj = r"(?:历史标书|历史|私有库|本地库|私有资料|参考库|标书|做法)"
    def _has_material(c: str) -> bool:
        return bool(re.search(material_obj, c))
    def _is_tool_only(c: str) -> bool:
        return bool(re.search(tool_only, c)) and not _has_material(c)
    # 含任一资料对象的子句才进入权限判定；纯工具子句忽略。
    mat_clauses = [c for c in clauses if _has_material(c) and not _is_tool_only(c)]
    if not mat_clauses:
        return "unknown", []
    denied = r"勿|别|禁止|不得|不许|不准|不再|不要|不用|不使用|不允许|不授权|不沿用|不复用|不参考|不读取|不调用|未授权|未获授权|没有授权|无授权|无权|撤销|取消|禁用|拒绝"
    # 条件/疑问上下文：整句含条件词或问号且无“明确允许”强授权词时不判 allowed。
    has_question = bool(re.search(r"[?？]", text))
    has_condition = bool(re.search(r"如果|若|假设|假如|能否|是否|可否|吗|需要授权", text))
    strong_grant = r"明确允许|明确授权|已授权|允许使用"
    # 逐子句判定：允许子句（明确对象+用途）与否定子句分别收集。
    allowed_clauses: list[str] = []
    denied_clauses: list[str] = []
    for c in mat_clauses:
        is_denied = bool(re.search(denied, c))
        if is_denied:
            # “不要使用其他专业”类限定否定：只否其他对象，不否本对象允许。
            denied_clauses.append(c)
            continue
        use = r"(?:沿用|复用|使用|调用|参考|读取|用|按)(?:本次|已有|之前的)?(?:本机|历史|私有|本地库)"
        granted = r"(?:本机|历史|私有|本地库).{0,8}(?:允许使用|已授权)"
        uncertain = r"能否|是否|可否|吗|未经|暂缓|无需|避免|尚未|如果|若|假设|需要授权"
        if re.search(r"[?？]|如果|若[^，。；]*$|假设", c):
            continue
        if re.search(use, c) or re.search(granted, c):
            if re.search(uncertain, c) and not re.search(strong_grant, c):
                continue
            allowed_clauses.append(c)
    if has_question and not re.search(strong_grant, text):
        # 疑问句（是否授权？/使用…？）一律 unknown，除非同句已有明确授权词。
        return "unknown", []
    if allowed_clauses:
        if has_condition and not re.search(strong_grant, text):
            return "unknown", []
        # 允许 + 限定否定并存：仍 allowed，范围限允许子句的 focus。
        return "allowed", list(focus)
    if denied_clauses:
        return "denied", []
    return "unknown", []


def _formal_authorized(text: str) -> bool:
    """仅明确授权正式交付才置位，签认及询问不构成授权。

    S64：假设（假设我授权）、疑问、撤销、未授权一律 False；
    “明确授权正式导出”且无否定/条件/撤销子句才为 True。
    """
    if re.search(r"[?？]|是否|能否|可否|吗|未授权|未获授权|没有授权|未经授权|撤销授权|取消授权|已撤销", text):
        return False
    clauses = [c for c in _clauses(text) if _contains(c, "导出", "交付", "发布")]
    if any(re.search(r"假设|假如|如果|若[^，。；]*$|未|无授权|无权|没有|禁止|勿|别|不|撤销|取消|暂缓|拒绝|待.*授权", c) for c in clauses):
        return False
    return any(re.search(r"明确授权正式(?:导出|交付|发布)|授权正式(?:导出|交付|发布)|正式授权(?:导出|交付|发布)|已授权正式", c) for c in clauses)


def diff_against_hard_constraints(intent: dict, hard: dict | None) -> list[dict]:
    """用户偏好与招标硬约束的差异列表；硬约束优先（不改写用户原文）。"""
    if not hard:
        return []
    text = str(intent.get("raw_text") or "")
    diffs: list[dict] = []
    for material in hard.get("forbidden_materials") or []:
        token = str(material)
        if token and token in text:
            diffs.append({
                "kind": "forbidden_material",
                "field": "materials",
                "user_preference": token,
                "hard_constraint": f"禁止采用:{token}",
                "resolution": "hard_constraint_wins",
                "action": f"移除{token}候选，不生成对应做法正文",
            })
    max_pages = hard.get("max_pages")
    # R3.8：排除 bool（True==1 会被当作页限 1 误判超限），并校验
    # target_pages 与 max_pages 的整型关系。
    if (
        isinstance(max_pages, int) and not isinstance(max_pages, bool)
        and isinstance(intent.get("page_limit"), int)
        and not isinstance(intent.get("page_limit"), bool)
        and intent["page_limit"] > max_pages
    ):
        diffs.append({
            "kind": "page_limit_exceeded",
            "field": "page_limit",
            "user_preference": intent["page_limit"],
            "hard_constraint": max_pages,
            "resolution": "hard_constraint_wins",
            "action": "按硬性页限调整目录与篇幅预算",
        })
    required_modes = [str(m) for m in (hard.get("required_modes") or [])]
    user_modes = list(intent.get("output_modes") or [])
    # R3.8：required_modes 子集校验——用户模式须包含全部招标要求模式
    # （旧交集判定下 both 只给了 document 也判通过）。
    if required_modes and user_modes and not set(required_modes).issubset(set(user_modes)):
        diffs.append({
            "kind": "required_mode_missing",
            "field": "output_modes",
            "user_preference": user_modes,
            "hard_constraint": required_modes,
            "resolution": "hard_constraint_wins",
            "action": "补齐招标要求的输出模式",
        })
    if hard.get("private_allowed") is False and intent.get("private_permission") == "allowed":
        diffs.append({
            "kind": "private_permission_denied_by_tender",
            "field": "private_permission",
            "user_preference": "allowed",
            "hard_constraint": "denied",
            "resolution": "hard_constraint_wins",
            "action": "不读取本机私有库，仅使用本次招标资料与纯模板",
        })
    return diffs


def parse_intent(text: str, hard_constraints: dict | None = None) -> dict:
    """一句话解析。未提供招标文件时不生成伪招标要求。"""
    raw = str(text or "").strip()
    inputs = _detect_inputs(raw)
    tender_provided = "招标文件" in inputs
    requested = _detect_requested_route(raw)
    focus = _detect_focus(raw)
    modes = _detect_modes(raw)
    page_limit, target_pages = _detect_page_limit(raw)
    private_permission, private_scope = _detect_private_permission(raw, focus)

    if requested is None:
        effective = "whole_bid" if tender_provided else "missing_inputs_draft"
        requested_label = effective
    elif requested == "pure_template":
        effective = "pure_template"
        requested_label = requested
    elif requested == "standards_query":
        # S64：单项任务免招标文件，直接生效，仅提示所需查询/参数。
        effective = requested
        requested_label = requested
    elif tender_provided or requested in ("review", "export", "modify_continue"):
        effective = requested
        requested_label = requested
    else:
        # 无招标文件：有模板意图走纯模板，否则缺项草稿，不补造要求。
        effective = "missing_inputs_draft"
        requested_label = requested

    missing_inputs: list[str] = []
    if effective in ("whole_bid", "single_plan", "missing_inputs_draft") and not tender_provided:
        missing_inputs.append("招标文件")
    if effective == "modify_continue" and not _contains(raw, "原稿", "已有底稿", "上一份", "项目目录"):
        missing_inputs.append("已有底稿/项目目录")

    intent: dict = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "raw_text": raw,
        "project": {
            "building_type": _detect_building_type(raw),
            "name_hint": None,
        },
        "location": _detect_location(raw),
        "inputs": inputs,
        "tender_provided": tender_provided,
        "requested_route": requested_label,
        "route": effective,
        "output_modes": modes,
        "focus": focus,
        "materials_mentioned": [w for w in _MATERIAL_WORDS if w in raw],
        "page_limit": page_limit,
        "target_pages": target_pages,
        "private_permission": private_permission,
        "private_scope": private_scope,
        "formal_authorization": _formal_authorized(raw),
        "demo": _contains(raw, "演示入口", "demo", "样例项目"),
        "external_upload": False,
        "load_local_model": False,
        "use_ocr": False,
        "missing_inputs": missing_inputs,
        "pseudo_requirements_generated": False,
        "tender_requirements": [],
    }
    intent["conflicts"] = diff_against_hard_constraints(intent, hard_constraints)
    required = (hard_constraints or {}).get("required_modes") or []
    if "visual" in required or "both" in required:
        intent["conflicts"].append({
            "kind": "unsupported_delivery_mode",
            "field": "output_modes",
            "hard_constraint": list(required),
            "resolution": "manual_review",
            "action": "图册交付要求未满足，须另行处理",
        })
    if (hard_constraints or {}).get("private_allowed") is False:
        intent.update(private_permission="denied", private_scope=[])
    must_confirm: list[str] = []
    if intent["location"] is None and effective != "pure_template":
        must_confirm.append("项目所在地未提供，标准适用性待确认")
    if missing_inputs:
        must_confirm.append(f"缺失输入：{'、'.join(missing_inputs)}")
    if effective == "export" and not intent["formal_authorization"]:
        must_confirm.append("正式导出需明确授权与签认，当前仅出本机草稿")
    if "visual" in modes or "visual" in required or "both" in required:
        must_confirm.append("仅编制 Typst A4 文字版，图册要求需另行处理")
    intent["must_confirm"] = must_confirm
    return intent


def route_intent(intent: dict) -> dict:
    """由解析结果给出入口路由、缺省模式与按需手册（不执行编译）。"""
    route = str(intent.get("route") or "missing_inputs_draft")
    requested_modes = list(intent.get("output_modes") or [])
    modes = [m for m in requested_modes if m == "document"]
    unsupported = [m for m in requested_modes if m != "document"]
    assumed_modes: list[str] = []
    if not requested_modes:
        if route in ("pure_template", "single_plan", "whole_bid", "missing_inputs_draft"):
            modes = ["document"]
            assumed_modes = ["document"]
        elif route == "review":
            modes = ["document"]
            assumed_modes = ["document"]
    step_map = {
        "pure_template": ["input_registration", "outline_and_length", "content_and_figures", "compile_review", "delivery_record"],
        "single_plan": ["input_registration", "effective_requirements", "standard_check", "material_selection", "outline_and_length", "content_and_figures", "compile_review", "delivery_record"],
        "whole_bid": ["input_registration", "effective_requirements", "standard_check", "material_selection", "outline_and_length", "content_and_figures", "compile_review", "delivery_record"],
        "modify_continue": ["input_registration", "effective_requirements", "standard_check", "material_selection", "outline_and_length", "content_and_figures", "compile_review", "delivery_record"],
        "review": ["compile_review", "delivery_record"],
        "export": ["compile_review", "delivery_record"],
        "missing_inputs_draft": ["input_registration", "outline_and_length", "content_and_figures", "compile_review", "delivery_record"],
        "standards_query": ["standard_check"],
    }
    return {
        "route": route,
        "requested_route": intent.get("requested_route"),
        "output_modes": modes,
        "unsupported_modes": unsupported,
        "assumed_output_modes": assumed_modes,
        "references": list(_ROUTE_REFERENCES.get(route, _ROUTE_REFERENCES["missing_inputs_draft"])),
        "steps": [] if unsupported and not modes else list(step_map.get(route, step_map["missing_inputs_draft"])),
        "requires_tender": route in ("whole_bid", "single_plan", "modify_continue"),
        "tender_provided": bool(intent.get("tender_provided")),
        "missing_inputs": list(intent.get("missing_inputs") or []),
        "template_usable_without_tender": route in ("pure_template", "missing_inputs_draft"),
        "formal_ready": False,
        "default_draft": True,
        "conflicts": list(intent.get("conflicts") or []),
        "must_confirm": list(intent.get("must_confirm") or []),
    }
