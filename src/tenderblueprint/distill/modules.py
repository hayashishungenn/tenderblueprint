"""单模块语义蒸馏（S23a）：模块模型、归并取舍、参数化与状态管理。

职责边界（ADR-0045）：在 S22b 结构提取（``extract_structure``）之上做
**结构归并与取舍**——全文哈希去重、段落相似度仅作候选、否定词/数值/
单位/顺序/工法差异逐项比较、历史专有值参数化、残留清除、来源匿名映射
与 candidate→pending→reusable→retired 状态流转。不做四模块批量（S23
其余模块）、不做图册型（S24）、不做自足包分发（S25）。

三类信息分别管理（任务书第 3 节）：通用施工表述整段沿用、条件化做法
按 requires/excludes 筛选、当前项目事实只从本次项目输入绑定，禁止继承
旧值。模块正文存 ``body.md``（稳定块标记纯文本），Typst 转义只发生在
生成项目样稿时（``escape_typst_literal``），模块文件本身不做 Typst 转义。

隐私边界：发布到工作区/发布目录的 ``meta.json``、``catalog.json``、
``provenance.json`` 只带匿名来源 ID（S22b 的 ``dst-`` 内容哈希 ID）与
页/段定位，不带源文件绝对路径；旧项目专有值不得进入模块正文（含图题、
表头语义的文本块），残留由 ``scan_residuals`` 显式检查。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

MODULE_STATUSES = ("candidate", "pending", "reusable", "retired")
BLOCK_ORIGINS = ("retained", "parameterized", "merged", "edited", "pending")
PARAM_TYPES = ("text", "number", "length", "duration", "date", "enum")
PARAM_SOURCES = (
    "drawing",
    "tender",
    "boq",
    "schedule",
    "standard",
    "site",
    "manual",
    "pending",
)
MISSING_ACTIONS = ("pending", "exclude", "block")
# 状态流转：candidate→pending→reusable→retired 为主链，允许回退重核与
# 任意非终态停用；retired 为终态。校验失败/冲突/附件缺失不得进入 reusable
# （见 reusable_blockers），reusable 只代表可作草稿素材。
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "candidate": ("pending", "retired"),
    "pending": ("candidate", "reusable", "retired"),
    "reusable": ("pending", "retired"),
    "retired": (),
}
REVIEW_STATUSES = ("unreviewed", "draft_checked", "reviewed")

NEGATION_TOKENS = ("不得", "禁止", "严禁", "不可", "不能", "无需", "不应", "未")
ORDER_TOKENS = ("首先", "其次", "然后", "最后", "先", "后", "再")
METHOD_TERMS = (
    "卷材",
    "涂料",
    "涂膜",
    "热熔",
    "冷粘",
    "湿铺",
    "预铺",
    "胎体",
    "一布两涂",
)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_UNIT_RE = re.compile(r"mm|cm|㎡|m2|MPa|kN|kg|小时|分钟|天")
_PARAM_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_BLOCK_MARKER_RE = re.compile(r"<!--\s*tb:block\s+(\S+)\s*-->")
_MODULE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

# 历史残留启发式扫描（只是线索，不是语义保证）：楼号、年代、旧审批/签章、
# 工期承诺、型号式编号。显式 forbidden_terms（旧楼号、旧厚度等金标准值）
# 由调用方逐项传入并计为硬残留。
_RESIDUAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("building_no", re.compile(r"第?\d+号楼")),
    ("year", re.compile(r"(?:19|20)\d{2}年")),
    ("approval_or_seal", re.compile(r"审批|签章|盖章")),
    ("duration_promise", re.compile(r"工期\s*\d+\s*天|\d+\s*天内完成")),
    ("model_code", re.compile(r"[A-Za-z]{1,4}\d{3,}")),
)


class ModuleDistillError(RuntimeError):
    """模块蒸馏错误，``code`` 为稳定机器码（如 ``not_reusable``）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def normalize_text(text: str) -> str:
    """规范化副本：折叠空白（含换行）、统一中英文标点并去除零宽字符。

    只用于哈希与相似度比较，不改写模块正文（正文保留原句标点）。
    """
    cleaned = text.replace("​", "").replace("　", " ")
    cleaned = (
        cleaned.replace("，", ",").replace("。", ".")
        .replace("；", ";").replace("：", ":")
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return re.sub(r"\s*([,.;:!?])\s*", r"\1", cleaned)


def text_hash(text: str) -> str:
    """规范化全文 SHA-256；相同文本必同哈希（去重判据之一）。"""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def find_parameters(text: str) -> list[str]:
    """按出现顺序返回 ``{{param}}`` 占位键（去重）。"""
    seen: list[str] = []
    for key in _PARAM_RE.findall(text):
        if key not in seen:
            seen.append(key)
    return seen


def compare_paragraphs(left: str, right: str, *, similarity_threshold: float = 0.8) -> dict:
    """逐项比较两段文本，输出是否允许合并（任务书 4.2 第 2 条）。

    - 全文规范化哈希相同 → exact_equal，可直接去重合并；
    - 相似度只用于找候选；出现否定词、数值、单位、先后顺序或工法（材料
      体系）差异时 ``merge_allowed=False``，禁止仅凭相似度合并；
    - 无上述风险差异且相似度达阈值 → merge_allowed=True（仍须在差异表
      中记录选用理由，由调用方决定底稿与互补段）。
    """
    a, b = normalize_text(left), normalize_text(right)
    exact = text_hash(a) == text_hash(b)
    similarity = round(SequenceMatcher(None, a, b).ratio(), 4) if a or b else 1.0

    def _present(tokens: tuple[str, ...], text: str) -> list[str]:
        return [t for t in tokens if t in text]

    neg_diff = _present(NEGATION_TOKENS, a) != _present(NEGATION_TOKENS, b)
    num_diff = _NUMBER_RE.findall(a) != _NUMBER_RE.findall(b)
    unit_diff = sorted(set(_UNIT_RE.findall(a))) != sorted(set(_UNIT_RE.findall(b)))
    method_a = set(_present(METHOD_TERMS, a))
    method_b = set(_present(METHOD_TERMS, b))
    method_diff = bool(method_a and method_b and method_a.isdisjoint(method_b))
    order_diff = _present(ORDER_TOKENS, a) != _present(ORDER_TOKENS, b) and (
        "先" in a or "后" in a or "先" in b or "后" in b
    )
    differences = {
        "negation": neg_diff,
        "numbers": num_diff,
        "units": unit_diff,
        "method": method_diff,
        "order": order_diff,
    }
    reasons: list[str] = []
    if exact:
        reasons.append("规范化全文哈希相同，属完全重复，可去重保留一次")
    else:
        for name, hit in differences.items():
            if hit:
                reasons.append(f"存在{name}差异，禁止仅凭相似度合并，须逐项比较后定夺")
        if not reasons and similarity >= similarity_threshold:
            reasons.append("无否定词/数值/单位/顺序/工法差异且相似度达标，可合并候选")
        elif not reasons:
            reasons.append("相似度未达阈值，不作合并候选")
    return {
        "exact_equal": exact,
        "similarity": similarity,
        "merge_allowed": exact or (not any(differences.values()) and similarity >= similarity_threshold),
        "differences": differences,
        "reasons": reasons,
        "left_hash": text_hash(a),
        "right_hash": text_hash(b),
    }


def effective_vote_count(sources: list) -> int:
    """有效票数：同一来源的多个导出版本合计一票（任务书 4.2 第 3 条）。

    来源项可为匿名 ID 字符串或 ``{source_id, family}`` 字典；同一
    ``source_id``（或同一显式 family）只计一票。
    """
    keys: set[str] = set()
    for item in sources:
        if isinstance(item, dict):
            keys.add(str(item.get("family") or item.get("source_id") or ""))
        else:
            keys.add(str(item))
    keys.discard("")
    return len(keys)


def make_parameter(
    key: str,
    *,
    type: str = "text",
    source: str = "pending",
    missing: str = "pending",
    label: str = "",
    unit: str = "",
    required: bool = True,
    values: list | None = None,
    description: str = "",
) -> dict:
    """构造有类型参数登记。旧值不得作默认值：显式拒绝 ``default``。"""
    if type not in PARAM_TYPES:
        raise ModuleDistillError("param_type_invalid", f"未知参数类型: {type}", {"key": key})
    if source not in PARAM_SOURCES:
        raise ModuleDistillError("param_source_invalid", f"未知参数来源类型: {source}", {"key": key})
    if missing not in MISSING_ACTIONS:
        raise ModuleDistillError("param_missing_invalid", f"未知缺失处理: {missing}", {"key": key})
    param: dict = {
        "key": key,
        "label": label or key,
        "type": type,
        "source": source,
        "missing": missing,
        "required": bool(required),
    }
    if unit:
        param["unit"] = unit
    if values:
        param["values"] = list(values)
    if description:
        param["description"] = description
    return param


def _normalize_source(item) -> dict:
    if isinstance(item, str):
        return {"source_id": item, "locator": {}}
    if isinstance(item, dict) and item.get("source_id"):
        return {"source_id": str(item["source_id"]), "locator": dict(item.get("locator") or {})}
    raise ModuleDistillError("block_source_invalid", f"来源项须为匿名 ID 字符串或含 source_id 的字典: {item!r}")


def make_block_record(
    block_id: str,
    origin: str,
    sources: list,
    *,
    reason: str = "",
    locator: dict | None = None,
) -> dict:
    """构造模块内容块登记（不含正文，正文在 body.md 同 ID 块中）。"""
    if origin not in BLOCK_ORIGINS:
        raise ModuleDistillError("block_origin_invalid", f"未知块 origin: {origin}", {"block_id": block_id})
    normalized = [_normalize_source(s) for s in sources]
    primary = dict(locator) if locator is not None else dict(normalized[0]["locator"]) if normalized else {}
    return {
        "id": block_id,
        "origin": origin,
        "sources": normalized,
        "locator": primary,
        "reason": reason,
    }


def make_module(
    module_id: str,
    *,
    version: str = "1.0.0",
    status: str = "candidate",
    topics: list[str] | None = None,
    requires: list[str] | None = None,
    excludes: list[str] | None = None,
    parameters: list[dict] | None = None,
    blocks: list[dict] | None = None,
    visual: dict | None = None,
    review: dict | None = None,
    **extra: object,
) -> dict:
    """构造模块模型并做结构校验（结构错误直接抛错，不产出半成品）。"""
    if status not in MODULE_STATUSES:
        raise ModuleDistillError("module_status_invalid", f"未知模块状态: {status}", {"module_id": module_id})
    review_doc = {
        "status": "unreviewed",
        "checks": {},
        "conflicts": [],
        "missing_attachments": [],
        "draft_material_only": True,
        "note": "",
    }
    if review:
        review_doc.update(review)
    module: dict = {
        "module_id": module_id,
        "version": version,
        "status": status,
        "topics": list(topics or []),
        "requires": list(requires or []),
        "excludes": list(excludes or []),
        "parameters": list(parameters or []),
        "blocks": list(blocks or []),
        "visual": dict(visual or {"layout": "continuous", "blocks": []}),
        "review": review_doc,
        "status_history": [],
    }
    module.update(extra)
    errors = validate_module(module)
    if errors:
        raise ModuleDistillError(
            "module_invalid",
            f"模块 {module_id} 结构校验失败: {'; '.join(errors)}",
            {"module_id": module_id, "errors": errors},
        )
    return module


def validate_module(module: dict, block_texts: dict[str, str] | None = None) -> list[str]:
    """模块结构校验，返回错误列表（空列表表示通过）。

    ``default`` 字段在参数上出现即报错（旧值不得作默认）；给出
    ``block_texts`` 时额外核对占位符与参数登记一一对应、块 ID 集合一致。
    """
    errors: list[str] = []
    module_id = str(module.get("module_id") or "")
    if not _MODULE_ID_RE.match(module_id):
        errors.append(f"module_id 不合法: {module_id!r}")
    if not _VERSION_RE.match(str(module.get("version") or "")):
        errors.append(f"version 须为 X.Y.Z 形式: {module.get('version')!r}")
    if module.get("status") not in MODULE_STATUSES:
        errors.append(f"status 不合法: {module.get('status')!r}")
    if not module.get("topics"):
        errors.append("topics 不能为空（目录登记须有专业/工序主题）")

    param_keys: list[str] = []
    for param in module.get("parameters") or []:
        key = str(param.get("key") or "")
        if not key:
            errors.append("参数缺少 key")
            continue
        if key in param_keys:
            errors.append(f"参数 key 重复: {key}")
        param_keys.append(key)
        if "default" in param:
            errors.append(f"参数 {key} 出现 default 字段：旧值不得作默认值，缺失时按 missing={param.get('missing')} 处理")
        if param.get("type") not in PARAM_TYPES:
            errors.append(f"参数 {key} type 不合法: {param.get('type')!r}")
        if param.get("source") not in PARAM_SOURCES:
            errors.append(f"参数 {key} source 不合法: {param.get('source')!r}")
        if param.get("missing") not in MISSING_ACTIONS:
            errors.append(f"参数 {key} missing 不合法: {param.get('missing')!r}")

    block_ids: list[str] = []
    for block in module.get("blocks") or []:
        bid = str(block.get("id") or "")
        if not bid:
            errors.append("内容块缺少 id")
            continue
        if bid in block_ids:
            errors.append(f"块 id 重复: {bid}")
        block_ids.append(bid)
        if block.get("origin") not in BLOCK_ORIGINS:
            errors.append(f"块 {bid} origin 不合法: {block.get('origin')!r}")
        if block.get("origin") in ("retained", "parameterized", "merged") and not block.get("sources"):
            errors.append(f"块 {bid} origin={block.get('origin')} 必须有来源映射")
        for src in block.get("sources") or []:
            if not isinstance(src, dict) or not src.get("source_id"):
                errors.append(f"块 {bid} 来源项缺少匿名 source_id: {src!r}")
        if not str(block.get("reason") or "").strip():
            errors.append(f"块 {bid} 缺少选用/舍弃理由（reason）")
        if not isinstance(block.get("locator"), dict):
            errors.append(f"块 {bid} locator 须为字典（页/段定位）")

    visual = module.get("visual") or {}
    for ref in visual.get("blocks") or []:
        if ref not in block_ids:
            errors.append(f"visual.blocks 引用不存在的块: {ref}")
    review = module.get("review") or {}
    if review.get("status") not in REVIEW_STATUSES:
        errors.append(f"review.status 不合法: {review.get('status')!r}")

    if block_texts is not None:
        if set(block_texts) != set(block_ids):
            errors.append(
                f"body.md 块集合与 meta.blocks 不一致: body={sorted(block_texts)} meta={sorted(block_ids)}"
            )
        used: set[str] = set()
        for text in block_texts.values():
            used.update(find_parameters(text))
        for key in sorted(used - set(param_keys)):
            errors.append(f"正文占位符 {{{{{key}}}}} 无参数登记")
        for key in param_keys:
            if key not in used:
                errors.append(f"参数 {key} 已登记但正文未引用（悬空参数）")
    return errors


def reusable_blockers(module: dict, block_texts: dict[str, str] | None = None) -> list[str]:
    """进入 reusable 的阻断项：校验失败、pending 块、条件冲突、附件缺失、未复核。"""
    blockers = list(validate_module(module, block_texts))
    for block in module.get("blocks") or []:
        if block.get("origin") == "pending":
            blockers.append(f"块 {block.get('id')} origin=pending（内容待核）不得进入 reusable")
    review = module.get("review") or {}
    if review.get("status") not in ("draft_checked", "reviewed"):
        blockers.append("review.status 未达 draft_checked/reviewed，不得进入 reusable")
    for conflict in review.get("conflicts") or []:
        blockers.append(f"条件/内容冲突未解决: {conflict}")
    for missing in review.get("missing_attachments") or []:
        blockers.append(f"必要附件缺失: {missing}")
    if not module.get("requires") and not module.get("excludes"):
        blockers.append("未登记任何 requires/excludes 条件，无法判定适用范围")
    return blockers


def transition_module(module: dict, target: str, *, review_updates: dict | None = None, reason: str = "") -> dict:
    """状态流转并返回新模块（不修改入参）。非法流转或 reusable 阻断抛错。"""
    current = str(module.get("status") or "")
    if target not in MODULE_STATUSES:
        raise ModuleDistillError("module_status_invalid", f"未知模块状态: {target}")
    if target not in TRANSITIONS.get(current, ()):
        raise ModuleDistillError(
            "transition_invalid",
            f"状态流转不允许: {current} → {target}（允许: {list(TRANSITIONS.get(current, ()))})",
            {"from": current, "to": target},
        )
    updated = copy.deepcopy(module)
    if review_updates:
        updated.setdefault("review", {}).update(review_updates)
    if target == "reusable":
        blockers = reusable_blockers(updated)
        if blockers:
            raise ModuleDistillError(
                "not_reusable",
                f"模块 {updated.get('module_id')} 不得进入 reusable: {'; '.join(blockers)}",
                {"blockers": blockers},
            )
    updated["status"] = target
    updated.setdefault("status_history", []).append(
        {"from": current, "to": target, "reason": reason}
    )
    return updated


def scan_residuals(text: str, forbidden_terms: list[str] | None = None) -> list[dict]:
    """扫描历史残留线索：楼号/年份/审批签章/工期承诺/型号编号 + 显式旧值词。

    返回 ``[{term, category, index}]``；启发式类别只是线索，显式旧值词
    （金标准禁止出现的旧楼号、旧厚度、旧工期、品牌型号等）逐项命中。
    """
    hits: list[dict] = []
    for category, pattern in _RESIDUAL_PATTERNS:
        for match in pattern.finditer(text):
            hits.append({"term": match.group(0), "category": category, "index": match.start()})
    for term in forbidden_terms or []:
        start = 0
        while True:
            idx = text.find(term, start)
            if idx < 0:
                break
            hits.append({"term": term, "category": "forbidden_term", "index": idx})
            start = idx + len(term)
    hits.sort(key=lambda h: h["index"])
    return hits


def parameterize_text(text: str, replacements) -> tuple[str, list[dict]]:
    """把旧专有值替换为 ``{{param}}`` 占位，返回 (新文本, 替换记录)。

    ``replacements`` 为 ``旧值→参数key`` 映射或 ``(旧值, key)`` 序列；
    旧值须实际出现在原文中，未命中即报错（防止静默漏清残留）。
    """
    items = replacements.items() if isinstance(replacements, dict) else list(replacements)
    result = text
    used: list[dict] = []
    for old, key in items:
        if old not in result:
            raise ModuleDistillError(
                "parameterize_miss",
                f"待参数化的旧值未在原文中找到: {old!r}",
                {"old": old, "param": key},
            )
        result = result.replace(old, "{{" + key + "}}")
        used.append({"old": old, "param": key})
    return result, used


def bind_parameters(module: dict, block_texts: dict[str, str], values: dict) -> dict:
    """把当前项目输入值绑定到模块参数，产出项目版正文与待核清单。

    - 有值：替换 ``{{key}}``；
    - 缺值且 missing=pending：替换为 ``【待核：<label>】`` 并登记待核项
      （含受影响块、key、label、所需依据来源类型），不填旧值；
    - 缺值且 missing=exclude：整块剔除并登记；
    - 缺值且 missing=block：抛错阻断组稿。
    """
    params = {p["key"]: p for p in module.get("parameters") or []}
    bound: dict[str, object] = {}
    unknown = sorted(set(values) - set(params))
    texts: dict[str, str] = {}
    pending: list[dict] = []
    excluded: list[str] = []
    pending_by_key: dict[str, dict] = {}
    for block_id, text in block_texts.items():
        keys = find_parameters(text)
        exclude_block = any(
            k in params and k not in values and params[k].get("missing") == "exclude" and params[k].get("required", True)
            for k in keys
        )
        if exclude_block:
            excluded.append(block_id)
            continue
        out = text
        for key in keys:
            param = params.get(key)
            if param is None:
                raise ModuleDistillError(
                    "param_unregistered",
                    f"正文占位符 {{{{{key}}}}} 无参数登记（块 {block_id}）",
                    {"param": key, "block_id": block_id},
                )
            if key in values:
                out = out.replace("{{" + key + "}}", str(values[key]))
                bound[key] = values[key]
            elif param.get("missing") == "block":
                raise ModuleDistillError(
                    "param_missing_block",
                    f"必填参数 {key} 缺失且 missing=block，阻断组稿（块 {block_id}）",
                    {"param": key, "block_id": block_id},
                )
            else:
                label = str(param.get("label") or key)
                out = out.replace("{{" + key + "}}", f"【待核：{label}】")
                entry = pending_by_key.get(key)
                if entry is None:
                    entry = {
                        "key": key,
                        "label": label,
                        "type": param.get("type"),
                        "unit": param.get("unit", ""),
                        "source": param.get("source"),
                        "missing": param.get("missing"),
                        "needed_from": param.get("source"),
                        "blocks": [],
                    }
                    pending_by_key[key] = entry
                    pending.append(entry)
                entry["blocks"].append(block_id)
        texts[block_id] = out
    return {
        "texts": texts,
        "bound": bound,
        "pending": pending,
        "excluded_blocks": excluded,
        "unknown_values": unknown,
    }


def module_applies(module: dict, conditions) -> dict:
    """判定模块条件：requires 须全满足、excludes 命中即排除。"""
    present = {str(c) for c in conditions}
    missing = [r for r in module.get("requires") or [] if r not in present]
    hit = [e for e in module.get("excludes") or [] if e in present]
    return {
        "module_id": module.get("module_id"),
        "applies": not missing and not hit,
        "missing_requires": missing,
        "hit_excludes": hit,
    }


def select_modules(modules: list[dict], conditions) -> dict:
    """按条件从目录中选模块，并检出互斥冲突（两模块互为 requires/excludes）。"""
    verdicts = [module_applies(m, conditions) for m in modules]
    by_id = {m.get("module_id"): m for m in modules}
    selected = [v["module_id"] for v in verdicts if v["applies"]]
    conflicts: list[dict] = []
    for i, left_id in enumerate(selected):
        for right_id in selected[i + 1:]:
            left, right = by_id[left_id], by_id[right_id]
            cross = (
                set(left.get("requires") or []) & set(right.get("excludes") or [])
                or set(right.get("requires") or []) & set(left.get("excludes") or [])
            )
            if cross:
                conflicts.append(
                    {"modules": [left_id, right_id], "conflicting_conditions": sorted(cross)}
                )
    excluded = [
        {
            "module_id": v["module_id"],
            "missing_requires": v["missing_requires"],
            "hit_excludes": v["hit_excludes"],
        }
        for v in verdicts
        if not v["applies"]
    ]
    return {"selected": selected, "excluded": excluded, "conflicts": conflicts}


def escape_typst_literal(text: str) -> str:
    """把普通（历史）文本转义为 Typst markup 字面文本（D11）。

    反斜杠先行；``$`` 用 ``\\u{24}`` 输出字面美元符（实测
    ``\\$x`` 会被 Typst 误读为数学定界，见 ADR-0045）；
    ``# @ * _ ` [ ] < > { }`` 逐字反斜杠转义；行首 ``- + = /``
    转义以避免被解析为列表/标题标记。换行折为段内空格由调用方控制。
    """
    out_lines: list[str] = []
    for line in text.splitlines() or [""]:
        escaped = line.replace("\\", "\\\\")
        for ch in "#@*_`[]<>{}":
            escaped = escaped.replace(ch, "\\" + ch)
        # $ 的 \\u{24} 须最后写入，否则其花括号会被上一步转义破坏
        escaped = escaped.replace("$", "\\u{24}")
        if escaped[:1] in ("-", "+", "=", "/"):
            escaped = "\\" + escaped
        out_lines.append(escaped)
    return "\n".join(out_lines)


def render_body_markdown(module: dict, block_texts: dict[str, str]) -> str:
    """渲染工作区 body.md：稳定块标记 + 纯文本块（不做 Typst 转义写入）。"""
    parts: list[str] = []
    for block in module.get("blocks") or []:
        bid = block["id"]
        if bid not in block_texts:
            raise ModuleDistillError("block_text_missing", f"块 {bid} 缺少正文文本", {"block_id": bid})
        parts.append(f"<!-- tb:block {bid} -->\n{block_texts[bid].strip()}")
    return "\n\n".join(parts) + ("\n" if parts else "")


def parse_body_markdown(text: str) -> dict[str, str]:
    """解析 body.md 块标记，返回保序 ``{block_id: text}``；重复 ID 报错。"""
    matches = list(_BLOCK_MARKER_RE.finditer(text))
    if not matches and text.strip():
        raise ModuleDistillError("body_marker_missing", "body.md 未找到任何 tb:block 块标记")
    result: dict[str, str] = {}
    for idx, match in enumerate(matches):
        bid = match.group(1)
        if bid in result:
            raise ModuleDistillError("body_block_duplicate", f"body.md 块标记重复: {bid}", {"block_id": bid})
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        result[bid] = text[start:end].strip("\n").strip()
    return result


def _catalog_entry(module: dict) -> dict:
    entry = {
        "module_id": module.get("module_id"),
        "version": module.get("version"),
        "status": module.get("status"),
        "topics": list(module.get("topics") or []),
        "requires": list(module.get("requires") or []),
        "excludes": list(module.get("excludes") or []),
        "parameter_keys": [p.get("key") for p in module.get("parameters") or []],
        "block_count": len(module.get("blocks") or []),
    }
    for optional in ("branch_of", "mutually_exclusive_with"):
        if module.get(optional):
            entry[optional] = module[optional]
    return entry


def write_module_workspace(
    modules: list[dict],
    block_texts_by_module: dict[str, dict[str, str]],
    out_root: Path | str,
    *,
    provenance: dict | None = None,
    catalog_version: str = "1.0.0",
) -> dict:
    """写发布目录契约：modules/<id>/{meta,body,visual} + provenance.json + catalog.json。

    只写匿名来源与定位；写入前逐模块校验（含正文占位符一致性），任一
    模块校验失败整批拒绝，不写半套目录。
    """
    root = Path(out_root)
    for module in modules:
        texts = block_texts_by_module.get(str(module.get("module_id")), {})
        errors = validate_module(module, texts)
        if errors:
            raise ModuleDistillError(
                "workspace_invalid",
                f"模块 {module.get('module_id')} 校验失败，拒绝写入工作区: {'; '.join(errors)}",
                {"module_id": module.get("module_id"), "errors": errors},
            )
    modules_dir = root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)
    catalog_modules = []
    for module in modules:
        mid = str(module["module_id"])
        module_dir = modules_dir / mid
        module_dir.mkdir(parents=True, exist_ok=True)
        texts = block_texts_by_module.get(mid, {})
        (module_dir / "meta.json").write_text(
            json.dumps(module, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (module_dir / "body.md").write_text(
            render_body_markdown(module, texts), encoding="utf-8", newline="\n"
        )
        visual_doc = {"module_id": mid, **dict(module.get("visual") or {})}
        (module_dir / "visual.json").write_text(
            json.dumps(visual_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        catalog_modules.append(_catalog_entry(module))
    provenance_doc = dict(provenance or {})
    provenance_doc.setdefault("catalog_version", catalog_version)
    (root / "provenance.json").write_text(
        json.dumps(provenance_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    catalog = {"catalog_version": catalog_version, "modules": catalog_modules}
    (root / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return catalog


def render_diff_markdown(entries: list[dict]) -> str:
    """渲染可检查差异表（Markdown）：逐块来源/origin/处理后内容/理由。"""
    lines = [
        "# 合成试点差异表（来源匿名 ID）",
        "",
        "| 块 | 目标模块 | 处置 | 来源（匿名ID / 定位） | 处理后内容 | 理由 |",
        "|---|---|---|---|---|---|",
    ]
    for entry in entries:
        sources = "；".join(
            f"{s.get('source_id')} / {_locator_text(s.get('locator'))}"
            for s in entry.get("sources") or []
        ) or "—"
        body = str(entry.get("module_text") or entry.get("decision") or "").replace("|", "\\|").replace("\n", " ")
        reason = str(entry.get("reason") or "").replace("|", "\\|")
        lines.append(
            f"| {entry.get('block_id')} | {entry.get('module_id')} | {entry.get('origin')}/{entry.get('decision')} "
            f"| {sources} | {body} | {reason} |"
        )
    return "\n".join(lines) + "\n"


def _locator_text(locator: dict | None) -> str:
    if not locator:
        return "段落定位见来源块"
    if "paragraph" in locator:
        return f"段落{locator['paragraph']}"
    if "page" in locator:
        return f"页{locator['page']}"
    return "/".join(f"{k}={v}" for k, v in locator.items())


__all__ = [
    "BLOCK_ORIGINS",
    "MISSING_ACTIONS",
    "MODULE_STATUSES",
    "PARAM_SOURCES",
    "PARAM_TYPES",
    "REVIEW_STATUSES",
    "TRANSITIONS",
    "ModuleDistillError",
    "bind_parameters",
    "compare_paragraphs",
    "effective_vote_count",
    "escape_typst_literal",
    "find_parameters",
    "make_block_record",
    "make_module",
    "make_parameter",
    "module_applies",
    "normalize_text",
    "parse_body_markdown",
    "parameterize_text",
    "render_body_markdown",
    "render_diff_markdown",
    "reusable_blockers",
    "scan_residuals",
    "select_modules",
    "text_hash",
    "transition_module",
    "validate_module",
    "write_module_workspace",
]
