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
import shutil
import tempfile
import uuid
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from ..workflow.state import is_link_or_junction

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
    ("duration_promise", re.compile(r"工期\d+天|\d+天内完成")),
    ("model_code", re.compile(r"[A-Za-z]{1,4}\d{3,}")),
)
# 规范号类代码（GB50010 等）不是型号残留，model_code 启发式单独过滤。
_STANDARD_CODE_PREFIXES = ("gb", "jgj", "cjjs", "cjj", "dl", "sh", "hg", "jtg", "jt", "tb", "cecs", "jts")

# 白名单键集（与 schemas/distill-module.schema.json 的 additionalProperties:false 对齐）。
_MODULE_KEYS = {
    "module_id", "version", "status", "topics", "requires", "excludes",
    "parameters", "blocks", "visual", "review", "status_history",
    "branch_of", "mutually_exclusive_with",
}
_MODULE_CORE_KEYS = _MODULE_KEYS - {"branch_of", "mutually_exclusive_with"}
_MODULE_EXTRA_KEYS = {"branch_of", "mutually_exclusive_with"}
_PARAM_KEYS = {"key", "label", "type", "source", "missing", "unit", "required", "values", "description"}
_BLOCK_KEYS = {"id", "origin", "sources", "locator", "reason"}
_SOURCE_KEYS = {"source_id", "locator", "family"}
_VISUAL_KEYS = {"layout", "blocks"}
_REVIEW_KEYS = {"status", "checks", "conflicts", "missing_attachments", "draft_material_only", "note"}
_STATUS_HISTORY_KEYS = {"from", "to", "reason"}
_SOURCE_REQUIRED_ORIGINS = ("retained", "parameterized", "merged", "edited")
_BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
_PARAM_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ABS_PATH_RE = re.compile(r"[A-Za-z]:[\\/]|\\\\[^\s\"']+|/(?:Users|home|private|var/folders)/")

# 否定词同义分组：组内互为同义（计数按组合并），组间区分；比较按组多重集计数，
# 不再按「在场集合」判断（不得…不得… vs 不得…可以… 必须判差异）。
_NEGATION_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("prohibit", ("不得", "禁止", "严禁", "不可", "不能", "不应")),
    ("not_needed", ("无需",)),
    ("not_yet", ("未",)),
)
# compare 数字/单位归一：中文数词、毫米/厘米、日↔天等同义单位统一后逐位比较。
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
_UNIT_CANONICAL: tuple[tuple[str, str], ...] = (
    ("平方米", "m2"), ("毫米", "mm"), ("厘米", "cm"), ("千米", "km"),
    ("小时", "小时"), ("分钟", "分钟"), ("MPa", "MPa"), ("kN", "kN"), ("kg", "kg"),
    ("m2", "m2"), ("㎡", "m2"), ("mm", "mm"), ("cm", "cm"),
    ("天", "天"), ("日", "天"),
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


def _parse_chinese_number(run: str) -> int | None:
    """解析中文数词串（十五=15、二十五=25、一百二十=120）；无法解析返回 None。"""
    if not run or any(ch not in _CN_DIGITS and ch not in _CN_UNITS for ch in run):
        return None
    total = 0
    pending: int | None = None
    for ch in run:
        if ch in _CN_DIGITS:
            pending = _CN_DIGITS[ch]
        else:
            unit = _CN_UNITS[ch]
            total += (pending if pending is not None else 1) * unit
            pending = None
    if pending is not None:
        total += pending
    return total


def _canonical_numbers_units(text: str) -> tuple[list[str], set[str]]:
    """把文本中的数字与单位归一为可比对形式（仅用于 compare，不改写正文）。

    全角数字转半角；中文数词与阿拉伯数字统一为数值字符串；单位按
    ``毫米→mm、厘米→cm、日→天、㎡→m2`` 等同义归一。返回
    (数值序列, 单位集合），「三毫米」与「3mm」归一后相同。
    """
    translated = text.translate(
        {0xFF10 + i: chr(ord("0") + i) for i in range(10)} | {0xFF0E: "."}
    )
    units_sorted = sorted(_UNIT_CANONICAL, key=lambda kv: -len(kv[0]))

    def _unit_at(pos: int) -> tuple[str, int] | None:
        for raw, canon in units_sorted:
            if translated.startswith(raw, pos):
                return canon, len(raw)
        return None

    def _format_number(raw: str) -> str:
        if "." in raw:
            value = float(raw)
            return str(int(value)) if value == int(value) else repr(value)
        return str(int(raw))

    numbers: list[str] = []
    units: set[str] = set()
    idx = 0
    while idx < len(translated):
        ch = translated[idx]
        if ch.isdigit():
            match = _NUMBER_RE.match(translated, idx)
            if match is None:
                # 上标/下标等非 ASCII 数字字形（如 r²、m²）：无数值语义，跳过
                idx += 1
                continue
            numbers.append(_format_number(match.group(0)))
            idx = match.end()
            hit = _unit_at(idx)
            if hit:
                units.add(hit[0])
                idx += hit[1]
            continue
        if ch in _CN_DIGITS or ch in _CN_UNITS:
            end = idx
            while end < len(translated) and (translated[end] in _CN_DIGITS or translated[end] in _CN_UNITS):
                end += 1
            value = _parse_chinese_number(translated[idx:end])
            if value is not None:
                numbers.append(str(value))
            idx = end
            hit = _unit_at(idx)
            if hit:
                units.add(hit[0])
                idx += hit[1]
            continue
        hit = _unit_at(idx)
        if hit:
            units.add(hit[0])
            idx += hit[1]
            continue
        idx += 1
    return numbers, units


def _order_sequence(text: str) -> list[str]:
    """顺序词在文本中出现的相对位置序列（长词优先，避免「首先」被拆成先+行）。"""
    tokens = sorted(ORDER_TOKENS, key=lambda t: -len(t))
    sequence: list[str] = []
    idx = 0
    while idx < len(text):
        for token in tokens:
            if text.startswith(token, idx):
                sequence.append(token)
                idx += len(token)
                break
        else:
            idx += 1
    return sequence


def _negation_counts(text: str) -> Counter:
    """否定词同义分组计数（多重集）：「不得…不得…」与「不得…可以…」计数不同。"""
    counts: Counter = Counter()
    for group, tokens in _NEGATION_GROUPS:
        total = sum(text.count(token) for token in tokens)
        if total:
            counts[group] += total
    return counts


def compare_paragraphs(left: str, right: str, *, similarity_threshold: float = 0.8) -> dict:
    """逐项比较两段文本，输出是否允许合并（任务书 4.2 第 2 条）。

    - 全文规范化哈希相同 → exact_equal，可直接去重合并；
    - 相似度只用于找候选；否定词按同义分组的多重集计数、数值与单位按
      中文数词/同义单位归一后逐位比较、顺序按顺序词相对位置序列、工法
      词集合出现任一增删（对称差非空）——任一类有差异时
      ``merge_allowed=False``，禁止仅凭相似度合并；
    - 无上述风险差异且相似度达阈值 → merge_allowed=True（仍须在差异表
      中记录选用理由，由调用方决定底稿与互补段）。
    """
    a, b = normalize_text(left), normalize_text(right)
    exact = text_hash(a) == text_hash(b)
    similarity = round(SequenceMatcher(None, a, b).ratio(), 4) if a or b else 1.0

    def _present(tokens: tuple[str, ...], text: str) -> list[str]:
        return [t for t in tokens if t in text]

    neg_diff = _negation_counts(a) != _negation_counts(b)
    numbers_a, units_a = _canonical_numbers_units(a)
    numbers_b, units_b = _canonical_numbers_units(b)
    num_diff = numbers_a != numbers_b
    unit_diff = units_a != units_b
    method_a = set(_present(METHOD_TERMS, a))
    method_b = set(_present(METHOD_TERMS, b))
    method_diff = method_a != method_b  # 对称差非空：共享部分词不放行，增删任一工法词即阻断
    order_diff = _order_sequence(a) != _order_sequence(b)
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


def _validate_param_values(key: str, param_type: str, values) -> list[str]:
    """校验参数 values 与声明类型匹配，返回错误列表（空表示通过）。"""
    if values is None:
        if param_type == "enum":
            return [f"参数 {key} type=enum 必须登记 values 枚举"]
        return []
    if not isinstance(values, list) or not values:
        return [f"参数 {key} values 须为非空列表"]
    errors: list[str] = []
    for value in values:
        if param_type in ("number", "length", "duration"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                errors.append(f"参数 {key} values 应为数值（type={param_type}）: {value!r}")
            elif param_type in ("length", "duration") and float(value) < 0:
                errors.append(f"参数 {key} values 不得为负数（type={param_type}）: {value!r}")
        elif param_type == "date":
            parsed_ok = False
            if isinstance(value, str):
                try:
                    datetime.strptime(value, "%Y-%m-%d")
                    parsed_ok = True
                except ValueError:
                    parsed_ok = False
            if not parsed_ok:
                errors.append(f"参数 {key} values 应为 YYYY-MM-DD 日期字符串: {value!r}")
        else:  # text / enum
            if not isinstance(value, str) or not value.strip():
                errors.append(f"参数 {key} values 应为非空字符串（type={param_type}）: {value!r}")
    return errors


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
    **extra: object,
) -> dict:
    """构造有类型参数登记。白名单键：``default/default_value/fallback`` 等
    任何额外键一律拒绝，旧值不得藏在默认值或 values 首项中冒充枚举。"""
    if extra:
        raise ModuleDistillError(
            "param_key_invalid",
            f"参数 {key} 出现不允许字段: {', '.join(sorted(extra))}（旧值不得作默认值）",
            {"key": key, "fields": sorted(extra)},
        )
    if not _PARAM_KEY_RE.match(key or ""):
        raise ModuleDistillError("param_key_invalid", f"参数 key 不合法: {key!r}")
    if type not in PARAM_TYPES:
        raise ModuleDistillError("param_type_invalid", f"未知参数类型: {type}", {"key": key})
    if source not in PARAM_SOURCES:
        raise ModuleDistillError("param_source_invalid", f"未知参数来源类型: {source}", {"key": key})
    if missing not in MISSING_ACTIONS:
        raise ModuleDistillError("param_missing_invalid", f"未知缺失处理: {missing}", {"key": key})
    value_errors = _validate_param_values(key, type, values)
    if value_errors:
        raise ModuleDistillError("param_values_invalid", "; ".join(value_errors), {"key": key})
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
        # family（同源项目族）必须透传：同一来源多导出件在 effective_vote_count
        # 中只计一票（任务书 4.2 第 3 条），丢弃 family 会导致集成面多计票。
        normalized: dict = {"source_id": str(item["source_id"]), "locator": dict(item.get("locator") or {})}
        unknown = set(item) - _SOURCE_KEYS
        if unknown:
            raise ModuleDistillError(
                "block_source_invalid",
                f"来源项出现不允许字段: {', '.join(sorted(unknown))}",
                {"fields": sorted(unknown)},
            )
        if item.get("family"):
            normalized["family"] = str(item["family"])
        return normalized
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
    if not _BLOCK_ID_RE.match(block_id or ""):
        raise ModuleDistillError("block_id_invalid", f"块 id 不合法: {block_id!r}", {"block_id": block_id})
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
    """构造模块模型并做结构校验（结构错误直接抛错，不产出半成品）。

    新建模块最高只能到 ``pending``：禁止直接以 ``reusable/retired`` 构造
    （``reusable`` 必须经 ``transition_module`` 带正文校验进入）；
    ``extra`` 只允许分支声明键（``branch_of/mutually_exclusive_with``），
    任何覆盖核心字段（status/review/module_id/version 等）或未知键均拒绝。
    """
    if status not in MODULE_STATUSES:
        raise ModuleDistillError("module_status_invalid", f"未知模块状态: {status}", {"module_id": module_id})
    if status not in ("candidate", "pending"):
        raise ModuleDistillError(
            "module_create_status_invalid",
            f"新建模块最高只能到 pending，不得直接构造为 {status}（reusable 须经状态流转闸门）",
            {"module_id": module_id, "status": status},
        )
    core_override = set(extra) & _MODULE_CORE_KEYS
    if core_override:
        raise ModuleDistillError(
            "module_core_override",
            f"extra 不得覆盖核心字段: {', '.join(sorted(core_override))}",
            {"module_id": module_id, "fields": sorted(core_override)},
        )
    unknown_extra = set(extra) - _MODULE_EXTRA_KEYS
    if unknown_extra:
        raise ModuleDistillError(
            "module_extra_invalid",
            f"模块出现不允许字段: {', '.join(sorted(unknown_extra))}",
            {"module_id": module_id, "fields": sorted(unknown_extra)},
        )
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


def _validate_module_core(module: dict, block_texts: dict[str, str] | None = None) -> list[str]:
    """模块结构校验本体（白名单键集＋占位符一致性），不含 reusable 阻断项。

    ``default`` 等不允许字段在参数上出现即报错（旧值不得作默认）；给出
    ``block_texts`` 时额外核对占位符与参数登记一一对应、块 ID 集合一致。
    ``validate_module`` 在本体之上对 ``reusable`` 模块自动附加阻断项。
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
    for unknown_key in sorted(set(module) - _MODULE_KEYS):
        errors.append(f"模块出现不允许字段: {unknown_key}")

    param_keys: list[str] = []
    for param in module.get("parameters") or []:
        key = str(param.get("key") or "")
        if not key:
            errors.append("参数缺少 key")
            continue
        if key in param_keys:
            errors.append(f"参数 key 重复: {key}")
        param_keys.append(key)
        if not _PARAM_KEY_RE.match(key):
            errors.append(f"参数 key 不合法: {key!r}")
        for unknown_key in sorted(set(param) - _PARAM_KEYS):
            if unknown_key == "default":
                errors.append(f"参数 {key} 出现 default 字段：旧值不得作默认值，缺失时按 missing={param.get('missing')} 处理")
            else:
                errors.append(f"参数 {key} 出现不允许字段: {unknown_key}")
        if param.get("type") not in PARAM_TYPES:
            errors.append(f"参数 {key} type 不合法: {param.get('type')!r}")
        elif "values" in param:
            errors.extend(_validate_param_values(key, str(param.get("type")), param.get("values")))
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
        if not _BLOCK_ID_RE.match(bid):
            errors.append(f"块 id 不合法: {bid!r}")
        for unknown_key in sorted(set(block) - _BLOCK_KEYS):
            errors.append(f"块 {bid} 出现不允许字段: {unknown_key}")
        if block.get("origin") not in BLOCK_ORIGINS:
            errors.append(f"块 {bid} origin 不合法: {block.get('origin')!r}")
        if block.get("origin") in _SOURCE_REQUIRED_ORIGINS and not block.get("sources"):
            errors.append(f"块 {bid} origin={block.get('origin')} 必须有来源映射")
        for src in block.get("sources") or []:
            if not isinstance(src, dict) or not src.get("source_id"):
                errors.append(f"块 {bid} 来源项缺少匿名 source_id: {src!r}")
            elif set(src) - _SOURCE_KEYS:
                errors.append(f"块 {bid} 来源项出现不允许字段: {', '.join(sorted(set(src) - _SOURCE_KEYS))}")
        if not str(block.get("reason") or "").strip():
            errors.append(f"块 {bid} 缺少选用/舍弃理由（reason）")
        if not isinstance(block.get("locator"), dict):
            errors.append(f"块 {bid} locator 须为字典（页/段定位）")

    visual = module.get("visual") or {}
    for unknown_key in sorted(set(visual) - _VISUAL_KEYS):
        errors.append(f"visual 出现不允许字段: {unknown_key}")
    for ref in visual.get("blocks") or []:
        if ref not in block_ids:
            errors.append(f"visual.blocks 引用不存在的块: {ref}")
    review = module.get("review") or {}
    for unknown_key in sorted(set(review) - _REVIEW_KEYS):
        errors.append(f"review 出现不允许字段: {unknown_key}")
    if review.get("status") not in REVIEW_STATUSES:
        errors.append(f"review.status 不合法: {review.get('status')!r}")
    for entry in module.get("status_history") or []:
        if isinstance(entry, dict):
            for unknown_key in sorted(set(entry) - _STATUS_HISTORY_KEYS):
                errors.append(f"status_history 项出现不允许字段: {unknown_key}")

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


def _reusable_blocker_checks(module: dict) -> list[str]:
    """reusable 专属阻断项本体（不调用 validate，避免递归）。"""
    blockers: list[str] = []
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


def validate_module(module: dict, block_texts: dict[str, str] | None = None) -> list[str]:
    """模块结构校验，返回错误列表（空列表表示通过）。

    在结构本体之上：``status=reusable`` 时自动附加 reusable 阻断项
    （pending 块、未复核、冲突、附件缺失、无条件登记；给出
    ``block_texts`` 时还含占位符一致性），使任何直接构造的 reusable
    模块在校验/写出阶段都无法绕过闸门。
    """
    errors = _validate_module_core(module, block_texts)
    if module.get("status") == "reusable":
        errors.extend(_reusable_blocker_checks(module))
    return errors


def reusable_blockers(module: dict, block_texts: dict[str, str] | None = None) -> list[str]:
    """进入 reusable 的阻断项：结构校验失败、pending 块、条件冲突、附件缺失、未复核。"""
    return _validate_module_core(module, block_texts) + _reusable_blocker_checks(module)


def transition_module(
    module: dict,
    target: str,
    *,
    review_updates: dict | None = None,
    reason: str = "",
    block_texts: dict[str, str] | None = None,
) -> dict:
    """状态流转并返回新模块（不修改入参）。非法流转或 reusable 阻断抛错。

    进入 ``reusable`` 必须显式提供 ``block_texts``（正文全集），否则抛
    ``block_texts_required``；阻断检查把 ``block_texts`` 传入校验，
    占位符↔参数登记、块集合一致性不再可绕过。状态合法性先于该检查，
    故 candidate→reusable 仍报 ``transition_invalid``。
    """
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
        if block_texts is None:
            raise ModuleDistillError(
                "block_texts_required",
                f"模块 {updated.get('module_id')} 进入 reusable 必须提供 block_texts 以核对占位符与参数登记",
                {"module_id": updated.get("module_id")},
            )
        blockers = reusable_blockers(updated, block_texts)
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


def _residual_normalize(value: str) -> str:
    """残留扫描归一化：全角 ASCII 转半角、标点/空白归一、大小写折叠、去空白。

    大小写/全半角/空白差异不构成绕过；返回串同时用于启发式与硬词匹配，
    命中 ``index`` 为归一化串中的位置。
    """
    translated = value.translate(
        {0xFF01 + i: chr(0x21 + i) for i in range(0x5E)} | {0x3000: " "}
    )
    return re.sub(r"\s+", "", normalize_text(translated).casefold())


def _is_standard_code(term: str) -> bool:
    folded = term.casefold()
    return bool(re.match(r"^(?:gb|jgj|cjj|dl|sh|hg)\d", folded)) or folded.startswith(
        ("gb/", "gbt", "cecs", "jts", "jtg")
    )


def scan_residuals(text: str, forbidden_terms: list[str] | None = None) -> list[dict]:
    """扫描历史残留线索：楼号/年份/审批签章/工期承诺/型号编号 + 显式旧值词。

    返回 ``[{term, category, severity, index}]``：启发式类别
    （``severity="heuristic"``）只是线索，显式旧值词（``forbidden_term``，
    ``severity="hard"``）逐项命中。比较前统一全角→半角、大小写折叠并
    去除空白，空/空白禁止词直接抛错（防死循环与静默绕过）；规范号类
    代码（GB50010 等）不作 ``model_code`` 启发式命中。
    """
    terms = list(forbidden_terms or [])
    for term in terms:
        if not isinstance(term, str) or not term.strip():
            raise ModuleDistillError(
                "forbidden_term_invalid",
                f"禁止词不得为空: {term!r}",
                {"term": term},
            )
    haystack = _residual_normalize(text)
    hits: list[dict] = []
    for category, pattern in _RESIDUAL_PATTERNS:
        for match in pattern.finditer(haystack):
            term = match.group(0)
            if category == "model_code":
                context = haystack[max(0, match.start() - 5):match.start()]
                if _is_standard_code(term) or context.endswith(("gb/", "gbt/")):
                    continue
            hits.append(
                {"term": term, "category": category, "severity": "heuristic", "index": match.start()}
            )
    seen_needles: set[str] = set()
    for term in terms:
        needle = _residual_normalize(term)
        if not needle or needle in seen_needles:
            continue
        seen_needles.add(needle)
        start = 0
        while True:
            idx = haystack.find(needle, start)
            if idx < 0:
                break
            hits.append({"term": term, "category": "forbidden_term", "severity": "hard", "index": idx})
            start = idx + len(needle)
    hits.sort(key=lambda h: h["index"])
    return hits


def parameterize_text(text: str, replacements) -> tuple[str, list[dict]]:
    """把旧专有值替换为 ``{{param}}`` 占位，返回 (新文本, 替换记录)。

    ``replacements`` 为 ``旧值→参数key`` 映射或 ``(旧值, key)`` 序列。
    空旧值、重复旧值、占位符形态旧值一律拒绝；全部旧值先在原文中核对
    存在（未命中即报错，防静默漏清残留），再按长度倒序做单次同时替换，
    互为子串的旧值不依赖替换顺序、已插入占位符不会被二次匹配。
    """
    raw_items = replacements.items() if isinstance(replacements, dict) else list(replacements)
    items: list[tuple[str, str]] = []
    seen_old: set[str] = set()
    for old, key in raw_items:
        if not isinstance(old, str) or not old.strip() or "{{" in old or "}}" in old:
            raise ModuleDistillError(
                "parameterize_invalid",
                f"待参数化的旧值不合法: {old!r}",
                {"old": old, "param": key},
            )
        if not isinstance(key, str) or not _PARAM_KEY_RE.match(key or ""):
            raise ModuleDistillError(
                "parameterize_invalid",
                f"参数 key 不合法: {key!r}",
                {"old": old, "param": key},
            )
        if old in seen_old:
            raise ModuleDistillError(
                "parameterize_invalid",
                f"待参数化的旧值重复: {old!r}",
                {"old": old, "param": key},
            )
        seen_old.add(old)
        items.append((old, key))
    for old, key in items:
        if old not in text:
            raise ModuleDistillError(
                "parameterize_miss",
                f"待参数化的旧值未在原文中找到: {old!r}",
                {"old": old, "param": key},
            )
    if not items:
        return text, []
    by_old = dict(items)
    pattern = re.compile("|".join(re.escape(old) for old, _ in sorted(items, key=lambda kv: -len(kv[0]))))
    result = pattern.sub(lambda m: "{{" + by_old[m.group(0)] + "}}", text)
    used = [{"old": old, "param": key} for old, key in items]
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

    def _is_missing(key: str) -> bool:
        # None / 空白串不算已绑定：按缺失处理走待核/排除/阻断，禁止静默绑定。
        if key not in values:
            return True
        value = values[key]
        return value is None or (isinstance(value, str) and not value.strip())

    texts: dict[str, str] = {}
    pending: list[dict] = []
    excluded: list[str] = []
    pending_by_key: dict[str, dict] = {}
    for block_id, text in block_texts.items():
        keys = find_parameters(text)
        exclude_block = any(
            k in params and _is_missing(k) and params[k].get("missing") == "exclude" and params[k].get("required", True)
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
            # 占位符允许空格形态 {{ key }}：按正则替换并核对替换次数。
            pattern = re.compile(r"\{\{\s*" + re.escape(key) + r"\s*\}\}")
            expected_count = len(pattern.findall(out))
            if not _is_missing(key):
                raw_value = values[key]
                if isinstance(raw_value, str) and _PARAM_RE.search(raw_value):
                    raise ModuleDistillError(
                        "param_value_invalid",
                        f"参数 {key} 的绑定值含占位符，拒绝绑定（块 {block_id}）",
                        {"param": key, "block_id": block_id},
                    )
                out, replaced = pattern.subn(str(raw_value), out)
                if replaced != expected_count:
                    raise ModuleDistillError(
                        "param_replace_failed",
                        f"参数 {key} 替换次数不一致（块 {block_id}）: 期望 {expected_count}，实际 {replaced}",
                        {"param": key, "block_id": block_id},
                    )
                bound[key] = raw_value
            elif param.get("missing") == "block":
                raise ModuleDistillError(
                    "param_missing_block",
                    f"必填参数 {key} 缺失且 missing=block，阻断组稿（块 {block_id}）",
                    {"param": key, "block_id": block_id},
                )
            else:
                label = str(param.get("label") or key)
                out, replaced = pattern.subn(f"【待核：{label}】", out)
                if replaced != expected_count:
                    raise ModuleDistillError(
                        "param_replace_failed",
                        f"参数 {key} 待核替换次数不一致（块 {block_id}）: 期望 {expected_count}，实际 {replaced}",
                        {"param": key, "block_id": block_id},
                    )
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
        if _PARAM_RE.search(out):
            raise ModuleDistillError(
                "param_residual",
                f"绑定后仍有残留占位符（块 {block_id}）: {find_parameters(out)}",
                {"block_id": block_id, "params": find_parameters(out)},
            )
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
    ``# @ * _ ` [ ] < > { } ^ ~`` 逐字反斜杠转义；行内 ``//`` 整段转义
    避免被解析为注释；行首（允许前导空白）``- + = /`` 与数字枚举
    ``1.``/``1)`` 转义以避免被解析为列表/标题标记。
    换行折为段内空格由调用方控制。
    """
    enum_re = re.compile(r"^(\s*\d+)([.)])(?=\s|$)")
    out_lines: list[str] = []
    for line in text.splitlines() or [""]:
        escaped = line.replace("\\", "\\\\")
        for ch in "#@*_`[]<>{}^~":
            escaped = escaped.replace(ch, "\\" + ch)
        # $ 的 \\u{24} 须最后写入，否则其花括号会被上一步转义破坏
        escaped = escaped.replace("$", "\\u{24}")
        # 行内 // 一律转义为字面斜杠（Typst markup 中 // 起注释）。
        escaped = escaped.replace("//", "\\/\\/")
        stripped = escaped.lstrip()
        indent = escaped[:len(escaped) - len(stripped)]
        if stripped[:1] in ("-", "+", "=", "/"):
            escaped = indent + "\\" + stripped
        else:
            escaped = enum_re.sub(r"\1\\\2", escaped, count=1)
        out_lines.append(escaped)
    return "\n".join(out_lines)


def render_body_markdown(module: dict, block_texts: dict[str, str]) -> str:
    """渲染工作区 body.md：稳定块标记 + 纯文本块（不做 Typst 转义写入）。

    块文本若含 ``<!-- tb:block`` 字样即拒绝写入（会伪造块标记、破坏
    round-trip）；写出方另做渲染→解析一致性校验（见 write_module_workspace）。
    """
    parts: list[str] = []
    for block in module.get("blocks") or []:
        bid = block["id"]
        if bid not in block_texts:
            raise ModuleDistillError("block_text_missing", f"块 {bid} 缺少正文文本", {"block_id": bid})
        if "<!-- tb:block" in block_texts[bid]:
            raise ModuleDistillError(
                "body_marker_forgery",
                f"块 {bid} 正文含 tb:block 块标记字样，拒绝写入以防伪造标记",
                {"block_id": bid},
            )
        parts.append(f"<!-- tb:block {bid} -->\n{block_texts[bid].strip()}")
    return "\n\n".join(parts) + ("\n" if parts else "")


def parse_body_markdown(text: str) -> dict[str, str]:
    """解析 body.md 块标记，返回保序 ``{block_id: text}``；重复 ID 报错。

    首个标记之前的非空内容视为未登记首段，直接报错（禁止静默丢弃）。
    """
    matches = list(_BLOCK_MARKER_RE.finditer(text))
    if not matches and text.strip():
        raise ModuleDistillError("body_marker_missing", "body.md 未找到任何 tb:block 块标记")
    if matches and text[:matches[0].start()].strip():
        raise ModuleDistillError(
            "body_prefix_content",
            "body.md 首个块标记之前存在未登记内容，拒绝静默丢弃",
            {"prefix": text[:matches[0].start()].strip()[:80]},
        )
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


def _ordered_subset(data: dict, keys: tuple[str, ...]) -> dict:
    return {key: copy.deepcopy(data[key]) for key in keys if key in data}


def _serialize_module(module: dict) -> dict:
    """白名单序列化：meta.json 只写 schema 字段，任意 extra 字段不落盘。"""
    visual_raw = module.get("visual") or {}
    visual = {
        "layout": visual_raw.get("layout", "continuous"),
        "blocks": list(visual_raw.get("blocks") or []),
    }
    doc: dict = {
        "module_id": module.get("module_id"),
        "version": module.get("version"),
        "status": module.get("status"),
        "topics": list(module.get("topics") or []),
        "requires": list(module.get("requires") or []),
        "excludes": list(module.get("excludes") or []),
        "parameters": [
            _ordered_subset(p, ("key", "label", "type", "source", "missing", "required", "unit", "values", "description"))
            if isinstance(p, dict) else copy.deepcopy(p)
            for p in module.get("parameters") or []
        ],
        "blocks": [
            {
                **_ordered_subset(
                    b, ("id", "origin")
                ),
                "sources": [
                    _ordered_subset(s, ("source_id", "locator", "family")) if isinstance(s, dict) else copy.deepcopy(s)
                    for s in b.get("sources") or []
                ],
                "locator": copy.deepcopy(b.get("locator") or {}),
                "reason": b.get("reason", ""),
            } if isinstance(b, dict) else copy.deepcopy(b)
            for b in module.get("blocks") or []
        ],
        "visual": visual,
        "review": _ordered_subset(
            module.get("review") or {},
            ("status", "checks", "conflicts", "missing_attachments", "draft_material_only", "note"),
        ),
        "status_history": [
            _ordered_subset(e, ("from", "to", "reason")) if isinstance(e, dict) else copy.deepcopy(e)
            for e in module.get("status_history") or []
        ],
    }
    for optional in ("branch_of", "mutually_exclusive_with"):
        if module.get(optional) is not None:
            doc[optional] = copy.deepcopy(module[optional])
    return doc


def write_module_workspace(
    modules: list[dict],
    block_texts_by_module: dict[str, dict[str, str]],
    out_root: Path | str,
    *,
    provenance: dict | None = None,
    catalog_version: str = "1.0.0",
    forbidden_terms: list[str] | None = None,
) -> dict:
    """写发布目录契约：modules/<id>/{meta,body,visual} + provenance.json + catalog.json。

    只写匿名来源与定位。写出前成套预检：重复 module_id 直接报错；
    逐模块校验（含 reusable 阻断与正文占位符一致性）、body.md
    round-trip、全部块的残留扫描（硬禁止词＋启发式）、全体产物文本的
    绝对路径形正则与硬禁止词扫描——任一失败整批拒绝且不触碰目标目录。
    全部内容先在内存构建，再写入同级临时目录成套构建后整体 rename
    发布（旧目录暂存备份，发布失败自动恢复）。
    """
    # R1.12：拒绝链接/junction 目标（须在未 resolve 的词法路径上检查，
    # 否则链接组件已被解析掉）；非空目标目录必须含合法工作区归属标记
    # （catalog.json + modules/），否则拒绝覆盖（含无关文件的目录）。
    lexical_root = Path(out_root).expanduser()
    if not lexical_root.is_absolute():
        lexical_root = Path.cwd() / lexical_root
    if is_link_or_junction(lexical_root):
        raise ModuleDistillError("workspace_symlink_forbidden", f"工作区输出路径是符号链接/junction: {out_root!r}")
    root = lexical_root.resolve()
    if not root.name:
        raise ModuleDistillError("workspace_invalid", f"工作区输出路径不合法: {out_root!r}")
    if root.exists():
        if not root.is_dir():
            raise ModuleDistillError(
                "workspace_invalid",
                f"工作区输出路径已存在且不是目录: {root.name}",
                {"module_id": None},
            )
        if any(root.iterdir()):
            has_catalog = (root / "catalog.json").is_file()
            has_modules = (root / "modules").is_dir()
            if not (has_catalog and has_modules):
                raise ModuleDistillError(
                    "workspace_unowned",
                    f"工作区输出目录非空且无归属标记（catalog.json+modules/），拒绝覆盖: {root}",
                    {"path": str(root)},
                )
    seen_ids: set[str] = set()
    for module in modules:
        mid = str(module.get("module_id") or "")
        if mid in seen_ids:
            raise ModuleDistillError(
                "duplicate_module_id",
                f"模块 id 重复，拒绝写出工作区: {mid}",
                {"module_id": mid},
            )
        seen_ids.add(mid)

    contents: dict[str, str] = {}
    catalog_modules = []
    for module in modules:
        mid = str(module["module_id"])
        texts = block_texts_by_module.get(mid, {})
        errors = validate_module(module, texts)
        for blocker in reusable_blockers(module, texts):
            if blocker not in errors:
                errors.append(blocker)
        if errors:
            raise ModuleDistillError(
                "workspace_invalid",
                f"模块 {mid} 校验失败，拒绝写入工作区: {'; '.join(errors)}",
                {"module_id": mid, "errors": errors},
            )
        for block_id, block_text in texts.items():
            hits = scan_residuals(block_text, forbidden_terms=forbidden_terms)
            if hits:
                raise ModuleDistillError(
                    "workspace_residual",
                    f"模块 {mid} 块 {block_id} 含历史残留，拒绝写入工作区: {hits}",
                    {"module_id": mid, "block_id": block_id, "hits": hits},
                )
        rendered_body = render_body_markdown(module, texts)
        parsed_body = parse_body_markdown(rendered_body)
        expected_body = {
            str(b.get("id")): texts[str(b.get("id"))].strip()
            for b in module.get("blocks") or []
        }
        if parsed_body != expected_body:
            raise ModuleDistillError(
                "workspace_invalid",
                f"模块 {mid} body.md round-trip 不一致，拒绝写入工作区",
                {"module_id": mid},
            )
        serialized = _serialize_module(module)
        contents[f"modules/{mid}/meta.json"] = json.dumps(serialized, ensure_ascii=False, indent=2) + "\n"
        contents[f"modules/{mid}/body.md"] = rendered_body
        visual_doc = {"module_id": mid, **serialized["visual"]}
        contents[f"modules/{mid}/visual.json"] = json.dumps(visual_doc, ensure_ascii=False, indent=2) + "\n"
        catalog_modules.append(_catalog_entry(module))

    provenance_doc = dict(provenance or {})
    provenance_doc.setdefault("catalog_version", catalog_version)
    contents["provenance.json"] = json.dumps(provenance_doc, ensure_ascii=False, indent=2) + "\n"
    catalog = {"catalog_version": catalog_version, "modules": catalog_modules}
    contents["catalog.json"] = json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"

    for relative, content in contents.items():
        if _ABS_PATH_RE.search(content):
            raise ModuleDistillError(
                "workspace_abs_path",
                f"工作区产物含绝对路径形文本，拒绝写入: {relative}",
                {"file": relative},
            )
        if forbidden_terms:
            hard_hits = [
                h for h in scan_residuals(content, forbidden_terms=forbidden_terms)
                if h.get("severity") == "hard"
            ]
            if hard_hits:
                raise ModuleDistillError(
                    "workspace_residual",
                    f"工作区产物含硬禁止词，拒绝写入: {relative} ({hard_hits})",
                    {"file": relative, "hits": hard_hits},
                )

    parent = root.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{root.name}.tmp-", dir=str(parent)))
    try:
        for relative, content in contents.items():
            target = tmp_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    backup: Path | None = None
    try:
        if root.exists():
            if not root.is_dir():
                raise ModuleDistillError(
                    "workspace_invalid",
                    f"工作区输出路径已存在且不是目录: {root.name}",
                    {"module_id": None},
                )
            backup = parent / f".{root.name}.old-{uuid.uuid4().hex[:12]}"
            root.rename(backup)
        tmp_dir.rename(root)
    except BaseException:
        if backup is not None and backup.exists() and not root.exists():
            backup.rename(root)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)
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
