"""写后校验与跨章承诺一致性（S103）。

本模块只读消费已发布的事实台账、组稿章节块与有效要求报告，做
确定性写后校验，不回写来源、不替代语义写作或人工签认。输出与
``evaluation/review.py`` 的问题清单结构同口径（``issue_id`` /
``priority`` / ``description`` / ``status=open``），另带 ``code``、
章节/块定位与锚点状态，供评审闸门直接消费。

承诺值口径（任务书「用已标注为承诺的值校验」）：
- 事实台账项须有 ``fact_id`` 与 ``value``；
- 仅当 ``status == "confirmed"`` 且其全部 ``evidence_ids`` 在证据
  登记中 ``review_status == "verified"``（无 ``effective`` 报告时
  以 ``evidences`` 登记为准；带 ``effective`` 时证据还须存在）时，
  才进入已确认承诺值集合。``inferred`` / ``assumed`` /
  ``conflicting`` / ``missing``、证据缺失或未核，块中作为承诺锚点
  引用时记 ``unconfirmed_commitment`` 并拦截。
- 块锚点取 ``commitment_fact_ids`` 为承诺锚点，无该字段时回退
  ``fact_ids``；锚点引用不存在事实记 ``anchor_missing``。
- 一般数字：无承诺语气（承诺/保证/确保/提前/按期/工期/节点等）
  的块内数字只列 ``general_number_unanchored``（P2 待核），不拦截；
  带承诺语气的数字无锚点或与已确认值不一致记
  ``unconfirmed_commitment``。
- 同一 ``subject`` 两处已确认承诺值在同量纲下不一致时逐块记
  ``commitment_conflict``（P0）；量纲不一致且不可换算记
  ``unit_conflict``（P1）；换算后数值不一致同判承诺冲突。
- 有效要求无章节块响应（仅标题命中或块 ``req_ids`` 为空）记
  ``coverage_missing``；响应块指向已删除/被替代旧要求同样记覆盖缺项。
- 补遗旧值残留：``effective`` 报告 ``history`` / ``frozen`` 中旧
  数值文本（带单位）仍出现在章节正文中记
  ``stale_addendum_value``（P1），逐块定位。
- 未在单位登记（``data/units.json``）或本模块内置量纲表中的
  单位记 ``unknown_unit``（P2 待核）；同对象两单位且基准值
  不一致按单位混用/承诺冲突拦截，不以别名冒充同值。
- 状态字典分域（schema 为准）：证据登记四态
  ``unreviewed/verified/rejected/needs_check``、有效要求契约五态
  ``unreviewed/pending_review/verified/rejected/expired``；
  ``expired`` 与 ``needs_check`` 均不算已确认，均逐条枚举挡下。
- 块字段归一：登记块用 ``requirement_ids``+``fact_ids``（必填
  ``block_id/chapter/status``），组稿块用 ``req_ids``；三者显式
  映射，承诺锚点回退到登记字段名 ``fact_ids``，不自创与登记
  打架的字段名（``commitment_fact_ids`` 仅读兼容，不写入登记）。
- 问题清单输出与 ``data/issues.json`` 登记同构（必填
  ``issue_id/priority/description/status``，``evidence`` 单字符串）；
  ``chapter_id/block_id/fact_id/req_id/related_ids/details`` 为
  约定扩展字段并在报告 ``limitations`` 声明，不另建状态机。
  冲突类可经 ``related_ids`` 回指 ``data/conflicts.json`` 登记。
- 三档数字口径（机检常量 ``_COMMITMENT_WORDS`` /
  ``_REFERENCE_MARKERS``）：已标注承诺强校验；引用性数字
  （按规范/招标文件/合同引入）只核引用不要求锚点、缺出处待核；
  定义/枚举/编号数字 info 不拦截。无把握一律待核，不静默放行。
- 项目入口报告带输入文件 SHA-256（``input_sha256``）绑定，
  输入变化后旧报告哈希失效，不得冒充现行结论；纯函数返回
  报告不含哈希，由调用方按文件字节计算。
- 承诺标注口径固定：块 ``commitment_fact_ids``（无则回退
  ``fact_ids``）为锚定承诺；块级承诺语气数字无锚点拦截；
  一般数字仅待核。缺标注默认不强校验一般数字，报告
  ``limitations`` 显式声明该限制，不假装已全覆盖。

纯函数 ``audit_writing`` 不写文件；``audit_writing_from_project``
可选读取只读登记（``data/engineering_facts.json``、
``data/evidence.json``、组稿 ``coverage.json`` 与
``analysis/effective-requirements.json``）并写入内部审计报告，
不修改任何来源登记。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from ..contracts import FORMAT_VERSIONS, REVIEW_STATUSES, is_known
from ..requirements.effective import EFFECTIVE_REL, load_effective_report
from ..schema import RegistryError, load_registry_data
from ..workflow.state import ProjectLock, atomic_write_json, load_state, utc_now

AUDIT_REL = "analysis/writing-audit.json"

# 块内数字「承诺语气」启发式：只用于区分一般数字与承诺数字，
# 不作语义通过判定（命中只表示须有锚点）。词表与三档口径为机检
# 常量（复核回执 §问题(2)），验收可复算；以下为定版词表。
_COMMITMENT_WORDS = (
    "承诺", "保证", "确保", "提前", "按期", "工期", "总工期", "合同工期",
    "节点", "完工", "竣工", "交付", "建筑面积", "申报", "不低于", "不高于",
)

# 引用性数字标记：按规范/招标文件/合同引入的数字只核引用，
# 不要求我方 fact 锚点；命中且有出处不拦截，缺出处入待核。
_REFERENCE_MARKERS = (
    "按招标文件", "按规范", "依据规范", "招标文件要求", "规范要求",
    "合同要求", "详见规范", "见规范", "附录", "招标文件", "合同约定",
)

# 历史提及标记：旧值出现在沿革/对比说明语境不判现行承诺残留。
_HISTORICAL_MARKERS = (
    "补遗前", "历史", "沿革", "原为", "曾为", "此前", "修改前",
    "对比说明", "现行工期以新版为准",
)

# 数值（含整数/小数）后跟单位短语；单位词取自工程计量常见量纲。
_NUMBER_UNIT_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>日历天|工作日|天|小时|h|m2|m²|平方米|公顷|亩|"
    r"m3|m³|立方米|m|kg|吨|千克|个|套|台|项|万元|元|kW|MPa|℃|页|节|人|班)"
)

_DIMENSION_OF = {
    "m": "length", "米": "length", "毫米": "length", "厘米": "length",
    "千米": "length", "km": "length", "mm": "length", "cm": "length",
    "m2": "area", "m²": "area", "平方米": "area", "公顷": "area", "亩": "area",
    "平方毫米": "area", "mm2": "area",
    "m3": "volume", "m³": "volume", "立方米": "volume",
    "日历天": "time", "工作日": "time", "天": "time", "小时": "time", "h": "time", "工日": "time",
    "kg": "mass", "千克": "mass", "吨": "mass", "t": "mass", "克": "mass", "g": "mass",
    "元": "currency", "万元": "currency", "人民币": "currency",
    "kW": "power", "千瓦": "power",
    "MPa": "pressure", "兆帕": "pressure",
    "℃": "temperature", "摄氏度": "temperature",
    "个": "count", "只": "count", "套": "count", "台": "count",
    "项": "count", "人": "count",
}

# 同量纲换算因子（到基准单位），未知量纲因子 1（同名直接比较）。
_FACTOR_TO_BASE = {
    "m": 1.0, "米": 1.0, "km": 1000.0, "千米": 1000.0,
    "mm": 0.001, "毫米": 0.001, "cm": 0.01, "厘米": 0.01,
    "m2": 1.0, "m²": 1.0, "平方米": 1.0, "平方毫米": 1e-6, "mm2": 1e-6,
    "公顷": 10000.0, "亩": 666.6666667,
    "m3": 1.0, "m³": 1.0, "立方米": 1.0,
    # 工作日须经日历换算（节假日/调休），不可与日历天直接等值比较：
    # 工作日与日历天分属不同比较域，同数值不判等（见 _comparable_domain）。
    "日历天": 1.0, "天": 1.0,
    "小时": 1.0 / 24.0, "h": 1.0 / 24.0,
    "kg": 1.0, "千克": 1.0, "公斤": 1.0, "吨": 1000.0, "t": 1000.0,
    "克": 0.001, "g": 0.001,
    "元": 1.0, "人民币": 1.0, "万元": 10000.0,
    "kW": 1.0, "千瓦": 1.0,
    "MPa": 1.0, "兆帕": 1.0,
    "℃": 1.0, "摄氏度": 1.0,
    "个": 1.0, "只": 1.0, "套": 1.0, "台": 1.0, "项": 1.0, "人": 1.0, "班": 1.0,
    "页": 1.0, "节": 1.0,
}

# 标题型残块判定：正文长度不足或仅为章节名回声，不算实质响应，
# 与 compose 的「只有标题不得记完整响应」同口径。
_MIN_SUBSTANTIVE_CHARS = 12

_BASE_UNIT = {
    "length": "m", "area": "m2", "volume": "m3", "time": "日历天",
    "mass": "kg", "currency": "元", "power": "kW",
    "pressure": "MPa", "temperature": "℃", "count": "个",
}


class WritingAuditError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _norm_text(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").replace("²", "2").replace("³", "3")


def _norm_unit(unit: str) -> str:
    return _norm_text(str(unit or "").strip())


def _dimension(unit: str) -> str:
    u = _norm_unit(unit)
    if u in _DIMENSION_OF:
        return _DIMENSION_OF[u]
    # 长尾别名（平方米/立方米已含于上表）；「天」兜底仅当整串为时间词。
    if u in ("日历天", "工作日", "天"):
        return "time"
    return ""


def _comparable_domain(unit: str) -> str:
    """比较域：同量纲内可直接换算的子域。

    工作日与日历天同为 time 量纲，但工作日须经日历（节假日/调休）
    换算，同一数值不代表同一时长，故分属不同比较域，不可判等。
    其余同量纲单位共享比较域（经 ``_to_base`` 换算到基准）。
    """
    u = _norm_unit(unit)
    dim = _dimension(u)
    if not dim:
        return ""
    if dim == "time":
        if u in ("工作日", "工日"):
            return "time:workday"
        if u in ("日历天", "天"):
            return "time:calendar"
        return "time:elapsed"
    return dim


def _to_base(value: float, unit: str) -> float | None:
    """换算到同量纲基准值；未知量纲或不可直接比较的工作日返回 None。"""
    u = _norm_unit(unit)
    if u in ("工作日", "工日"):
        return None
    if u not in _FACTOR_TO_BASE:
        return None
    return value * _FACTOR_TO_BASE[u]


def _num(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _as_str_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


def _issue(code: str, priority: str, description: str, *, chapter_id: str = "",
           block_id: str = "", related: tuple = (), details: str = "",
           fact_id: str = "", req_id: str = "") -> dict:
    item: dict = {
        "code": code,
        "priority": priority,
        "description": description,
        "evidence": details or description,
        "status": "open",
    }
    if chapter_id:
        item["chapter_id"] = chapter_id
    if block_id:
        item["block_id"] = block_id
    if fact_id:
        item["fact_id"] = fact_id
    if req_id:
        item["req_id"] = req_id
    if related:
        item["related_ids"] = list(dict.fromkeys(str(r) for r in related if str(r)))
    if details:
        item["details"] = details
    return item


def _extract_number_units(text: str) -> list[tuple[float, str, str]]:
    """返回 [(数值, 单位原文, 匹配文本)]。"""
    out: list[tuple[float, str, str]] = []
    for m in _NUMBER_UNIT_RE.finditer(text or ""):
        raw_num = m.group("num")
        try:
            value = float(raw_num)
        except ValueError:
            continue
        out.append((value, m.group("unit"), m.group(0)))
    return out


def _normalize_facts(facts: object) -> list[dict]:
    if facts is None:
        return []
    if isinstance(facts, dict):
        # 兼容 {items:[...]} 登记包装
        items = facts.get("items")
        if isinstance(items, list):
            return [dict(i) for i in items if isinstance(i, dict)]
        raise WritingAuditError("facts_invalid", "facts 须为数组或带 items 的对象")
    if not isinstance(facts, (list, tuple)):
        raise WritingAuditError("facts_invalid", "facts 须为数组")
    out: list[dict] = []
    for idx, item in enumerate(facts):
        if not isinstance(item, dict):
            raise WritingAuditError("facts_invalid", f"facts[{idx}] 须为对象")
        if not str(item.get("fact_id") or "").strip():
            raise WritingAuditError("facts_invalid", f"facts[{idx}] 缺少 fact_id")
        if "value" not in item:
            raise WritingAuditError("facts_invalid", f"facts[{idx}]（{item.get('fact_id')}）缺少 value")
        out.append(dict(item))
    return out


def _normalize_chapters(chapters: object) -> list[dict]:
    if chapters is None:
        return []
    if isinstance(chapters, dict):
        items = chapters.get("chapters") or chapters.get("items")
        if isinstance(items, list):
            return [dict(i) for i in items if isinstance(i, dict)]
        raise WritingAuditError("chapters_invalid", "chapters 须为数组")
    if not isinstance(chapters, (list, tuple)):
        raise WritingAuditError("chapters_invalid", "chapters 须为数组")
    out: list[dict] = []
    for idx, item in enumerate(chapters):
        if not isinstance(item, dict):
            raise WritingAuditError("chapters_invalid", f"chapters[{idx}] 须为对象")
        out.append(dict(item))
    return out


def _evidence_map(evidences: object) -> dict[str, dict]:
    rows: list[dict] = []
    if evidences is None:
        rows = []
    elif isinstance(evidences, dict):
        items = evidences.get("items")
        if isinstance(items, list):
            rows = [i for i in items if isinstance(i, dict)]
        else:
            rows = []
    elif isinstance(evidences, (list, tuple)):
        rows = [i for i in evidences if isinstance(i, dict)]
    else:
        raise WritingAuditError("evidences_invalid", "evidences 须为数组")
    result: dict[str, dict] = {}
    for row in rows:
        eid = str(row.get("evidence_id") or "")
        if not eid:
            continue
        if eid in result:
            # 同 id 多条取任一未 verified 即按最严（与 matrix 口径一致）
            if result[eid].get("review_status") != "verified":
                continue
            if row.get("review_status") != "verified":
                result[eid] = row
        else:
            result[eid] = row
    return result


def _block_anchor_ids(block: dict) -> tuple[list[str], list[str]]:
    """返回 (承诺锚点, 一般引用)。

    登记字段为 ``fact_ids``（content-block.schema），组稿侧可带
    ``commitment_fact_ids`` 显式承诺锚点（读兼容）：有显式字段时
    以其为准、无则回退 ``fact_ids``，落到登记字段名不自创并行名。
    """
    facts = _as_str_list(block.get("fact_ids"))
    if "commitment_fact_ids" in block:
        commits = _as_str_list(block.get("commitment_fact_ids"))
        if not commits:
            commits = list(facts)
    else:
        commits = list(facts)
    return list(dict.fromkeys(commits)), list(dict.fromkeys([f for f in facts if f not in commits]))


def _block_text(block: dict) -> str:
    for key in ("text", "body", "content", "snippet_text"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _block_chapter_id(block: dict) -> str:
    for key in ("chapter_id", "chapter"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _block_id(block: dict) -> str:
    for key in ("block_id", "qualified_id", "id"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _block_req_ids(block: dict) -> list[str]:
    """登记块 ``requirement_ids`` 与组稿块 ``req_ids`` 显式映射（回执字段事实 2）。"""
    ids: list[str] = []
    for key in ("requirement_ids", "req_ids"):
        ids.extend(_as_str_list(block.get(key)))
    return list(dict.fromkeys(ids))


def _has_commitment_tone(text: str) -> bool:
    return any(w in text for w in _COMMITMENT_WORDS)


def _is_reference_number(text: str) -> bool:
    """引用性数字：按规范/招标文件/合同引入，不要求我方 fact 锚点。"""
    return any(m in text for m in _REFERENCE_MARKERS)


def _is_historical_mention(text: str) -> bool:
    """历史提及：沿革/对比说明语境，旧值不算现行承诺残留。"""
    return any(m in text for m in _HISTORICAL_MARKERS)


_SCORE_CONTEXT_RE = re.compile(
    r"(?:满分|得分|分值|评分|得)\s*[-—:：]?\s*(?P<num>\d+(?:\.\d+)?)\s*分"
    r"|(?P<num2>\d+(?:\.\d+)?)\s*分(?=\b|[，。；、）)])"
)


def _score_context_hit(text: str, oval: float) -> bool:
    """无单位旧分值只在分值语境（满分/得分/…N分）命中时判残留。"""
    for m in _SCORE_CONTEXT_RE.finditer(text or ""):
        raw = m.group("num") or m.group("num2") or ""
        try:
            if round(float(raw), 6) == round(oval, 6):
                return True
        except ValueError:
            continue
    # 兜底：「10分」紧邻标点/句末亦算分值语境（已由上式第二支覆盖）
    return False


def _effective_groups(effective: dict | None) -> tuple[list[dict], list[dict], list[dict]]:
    if not isinstance(effective, dict):
        return [], [], []
    reqs = effective.get("requirements") if isinstance(effective.get("requirements"), list) else []
    frozen = effective.get("frozen") if isinstance(effective.get("frozen"), list) else []
    history = effective.get("history") if isinstance(effective.get("history"), list) else []
    return ([r for r in reqs if isinstance(r, dict)],
            [r for r in frozen if isinstance(r, dict)],
            [r for r in history if isinstance(r, dict)])


def _old_fact_values(effective: dict | None) -> list[tuple[str, float, str, str]]:
    """补遗旧值：history/frozen 中带数值与单位的文本/字段。返回 (req_id, 数值, 单位, 原文片段)。"""
    found: list[tuple[str, float, str, str]] = []
    if not isinstance(effective, dict):
        return found
    for group in ("history", "frozen"):
        rows = effective.get(group) or []
        if not isinstance(rows, list):
            continue
        for rec in rows:
            if not isinstance(rec, dict):
                continue
            rid = str(rec.get("req_id") or "")
            text = str(rec.get("text") or rec.get("excerpt") or "")
            # 结构化分值优先（旧满分），其次文本中的数值+单位
            candidates: list[tuple[float, str]] = []
            if isinstance(rec.get("score_value"), (int, float)) and not isinstance(rec.get("score_value"), bool):
                candidates.append((float(rec["score_value"]), ""))
            if isinstance(rec.get("max_score"), (int, float)) and not isinstance(rec.get("max_score"), bool):
                candidates.append((float(rec["max_score"]), ""))
            for value, unit, raw in _extract_number_units(text):
                candidates.append((value, unit))
            for value, unit in candidates:
                if math.isfinite(value):
                    found.append((rid, value, unit, text))
    return found


def _evidence_verified(eid: str, ev_map: dict[str, dict]) -> bool:
    row = ev_map.get(eid)
    if not row:
        return False
    status = str(row.get("review_status") or "")
    return is_known(status, REVIEW_STATUSES) and status == "verified"


def _registered_units(units: object) -> set[str]:
    """单位登记集合（归一化）：data/units.json 的 symbol/aliases + 内置量纲键。"""
    known: set[str] = set()
    for raw in _FACTOR_TO_BASE:
        known.add(_norm_unit(raw))
    rows: list[dict] = []
    if units is None:
        rows = []
    elif isinstance(units, dict):
        items = units.get("items")
        if isinstance(items, list):
            rows = [i for i in items if isinstance(i, dict)]
    elif isinstance(units, (list, tuple)):
        rows = [i for i in units if isinstance(i, dict)]
    else:
        raise WritingAuditError("units_invalid", "units 须为数组或带 items 的对象")
    for row in rows:
        for key in ("symbol", "unit"):
            value = _norm_unit(str(row.get(key) or ""))
            if value:
                known.add(value)
        for alias in _as_str_list(row.get("aliases")):
            known.add(_norm_unit(alias))
    return known


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def audit_writing(
    facts: object,
    chapters: object,
    *,
    effective: dict | None = None,
    evidences: object = None,
    units: object = None,
    fact_commitments: dict[str, bool] | None = None,
    rendered_blocks: dict[str, str] | None = None,
) -> dict:
    """写后校验（纯函数，不写文件）。

    ``effective`` 为 ``analysis/effective-requirements.json`` 报告 dict；
    ``evidences`` 为证据登记数组（或 ``{items: [...]}``）。带
    ``effective`` 时覆盖判定以其 ``requirements`` 有效组为准；不带
    时以章节块 ``req_ids`` 是否非空作弱覆盖（不查要求清单）。
    ``fact_commitments`` 可显式声明某 ``fact_id`` 是否为承诺锚点
    的白名单（未给出时按数值类型 + 块锚点判定）。
    """
    fact_rows = _normalize_facts(facts)
    chapter_rows = _normalize_chapters(chapters)
    ev_map = _evidence_map(evidences)
    known_units = _registered_units(units)

    # --- 已确认承诺值：confirmed + 全部证据 verified ---
    confirmed: dict[str, dict] = {}
    facts_by_id: dict[str, dict] = {}
    for row in fact_rows:
        fid = str(row.get("fact_id"))
        facts_by_id[fid] = row
    for row in fact_rows:
        fid = str(row.get("fact_id"))
        status = str(row.get("status") or "")
        eids = _as_str_list(row.get("evidence_ids"))
        if status != "confirmed":
            continue
        if not eids:
            continue
        if all(_evidence_verified(e, ev_map) for e in eids):
            confirmed[fid] = row

    issues: list[dict] = []
    needs_check: list[dict] = []

    # --- 每块定位与锚点 ---
    block_locations: list[dict] = []
    for block in chapter_rows:
        cid = _block_chapter_id(block)
        bid = _block_id(block)
        text = _block_text(block)
        commits, refs = _block_anchor_ids(block)
        if rendered_blocks is not None and commits:
            excerpt = "".join(_norm_text(text).split())
            rendered = "".join(_norm_text(rendered_blocks.get(bid, "")).split())
            if not excerpt or excerpt not in rendered:
                issues.append(_issue(
                    "commitment_text_mismatch", "P1", f"{bid} 登记承诺未在对应成稿页找到",
                    chapter_id=cid, block_id=bid, related=tuple(commits),
                ))
        block_locations.append({
            "block": block, "chapter_id": cid, "block_id": bid,
            "text": text, "commits": commits, "refs": refs,
            "req_ids": _block_req_ids(block),
        })

    # 已确认事实数值索引：fact_id -> (数值, 单位, 基准值, 量纲)
    confirmed_num: dict[str, tuple[float, str, float | None, str]] = {}
    for fid, row in confirmed.items():
        val = _num(row.get("value"))
        if val is None:
            continue
        unit = _norm_unit(str(row.get("unit") or ""))
        dim = _dimension(unit)
        base = _to_base(val, unit) if dim else None
        confirmed_num[fid] = (val, unit, base, dim)

    # --- 锚点存在性与确认状态 ---
    for loc in block_locations:
        block = loc["block"]
        for fid in loc["commits"]:
            if fid not in facts_by_id:
                issues.append(_issue(
                    "anchor_missing", "P0",
                    f"{loc['block_id']} 承诺锚点事实不存在: {fid}",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    fact_id=fid, related=(fid,),
                    details=f"锚点 {fid} 不在事实台账中",
                ))
                continue
            if fid not in confirmed:
                row = facts_by_id[fid]
                reason_status = str(row.get("status") or "无状态")
                eids = _as_str_list(row.get("evidence_ids"))
                if not eids:
                    why = "无证据登记"
                elif not all(e in ev_map for e in eids):
                    why = "证据未登记"
                elif not all(_evidence_verified(e, ev_map) for e in eids):
                    why = "证据未全部 verified"
                else:
                    why = "事实未 confirmed"
                issues.append(_issue(
                    "unconfirmed_commitment", "P0",
                    f"{loc['block_id']} 承诺锚点 {fid} 未确认（状态={reason_status}，{why}）",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    fact_id=fid, related=(fid,),
                    details=f"锚点 {fid} status={reason_status}，{why}",
                ))
        for fid in loc["refs"]:
            if fid not in facts_by_id:
                issues.append(_issue(
                    "anchor_missing", "P1",
                    f"{loc['block_id']} 引用事实不存在: {fid}",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    fact_id=fid, related=(fid,),
                    details=f"引用 {fid} 不在事实台账中",
                ))

    # --- 同 subject 已确认值跨章一致性（单位/工期冲突） ---
    # 按 subject 或 fact_id 归组；两处已确认锚点值在同量纲不一致即冲突。
    by_subject: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    seen_commit: dict[tuple[str, str], dict] = {}
    for loc in block_locations:
        for fid in loc["commits"]:
            if fid not in confirmed_num:
                continue
            row = facts_by_id.get(fid) or {}
            subject = str(row.get("subject") or fid).strip()
            key = (subject, fid)
            if key in seen_commit:
                continue
            seen_commit[key] = loc
            by_subject[subject].append((loc, fid))
    for subject, entries in by_subject.items():
        if len(entries) < 2:
            continue
        # 按比较域分组：工作日与日历天分属不同域，不可直接判等。
        domains: dict[str, list[tuple[float, str]]] = defaultdict(list)
        unit_of: dict[str, str] = {}
        for loc, fid in entries:
            val, unit, base, dim = confirmed_num[fid]
            unit_of[fid] = unit
            dom = _comparable_domain(unit)
            if dom:
                domains[dom].append((loc, fid))  # type: ignore[arg-type]
        dom_names = sorted(domains)
        # 工作域不一致（工作日 vs 日历天同 subject）本身即工期口径冲突。
        time_domains = [d for d in dom_names if d.startswith("time")]
        if len(time_domains) > 1:
            for loc, fid in entries:
                dom = _comparable_domain(unit_of.get(fid, ""))
                if not dom.startswith("time"):
                    continue
                issues.append(_issue(
                    "unit_conflict", "P0",
                    f"同一承诺对象「{subject}」工期口径混用（比较域 {dom_names}），工作日须经日历换算不可等值比较",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    fact_id=fid, related=tuple(f for _l, f in entries),
                    details=f"subject={subject} 比较域 {dom_names}，数值 {sorted({confirmed_num[f][0] for _l, f in entries})}",
                ))
        # 同比较域内基准值不一致 → 承诺冲突（同单位）或单位混用（多单位）。
        for dom, members in domains.items():
            if dom.startswith("time") and len(time_domains) > 1:
                continue  # 已按口径混用整体上报，不重复叠加
            base_vals: dict[float, list[tuple[dict, str]]] = defaultdict(list)
            for loc, fid in members:
                val, unit, base, dim = confirmed_num[fid]
                if base is not None:
                    base_vals[round(base, 6)].append((loc, fid))
            if len(base_vals) <= 1:
                continue
            vals = sorted(base_vals)
            units_here = {unit_of[f] for _l, f in members}
            if len(units_here) > 1:
                for loc, fid in members:
                    issues.append(_issue(
                        "unit_conflict", "P1",
                        f"同一承诺对象「{subject}」单位混用: 基准值 {vals}",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        fact_id=fid, related=tuple(f for _l, f in members),
                        details=f"同一 subject={subject} 比较域={dom} 单位集合 {sorted(units_here)} 基准值 {vals}",
                    ))
            else:
                for loc, fid in members:
                    issues.append(_issue(
                        "commitment_conflict", "P0",
                        f"同一承诺对象「{subject}」跨章取值不一致: {vals}",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        fact_id=fid, related=tuple(f for _l, f in members),
                        details=f"同一 subject={subject} 比较域={dom} 基准值集合 {vals}",
                    ))
        # 跨量纲同 subject（面积 vs 长度等）→ 单位冲突。
        dims = {_dimension(unit_of[f]) for _l, f in entries if _dimension(unit_of[f])}
        if len(dims) > 1:
            non_time = [d for d in dom_names if not d.startswith("time")]
            if non_time:
                for loc, fid in entries:
                    dom = _comparable_domain(unit_of.get(fid, ""))
                    if dom.startswith("time"):
                        continue
                    issues.append(_issue(
                        "unit_conflict", "P1",
                        f"同一承诺对象「{subject}」量纲不一致: {sorted(dims)}",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        fact_id=fid, related=tuple(f for _l, f in entries),
                        details=f"subject={subject} 量纲集合 {sorted(dims)}",
                    ))

    # --- 未登记单位待核（units 登记门，借鉴 data_link 口径） ---
    for row in fact_rows:
        unit = _norm_unit(str(row.get("unit") or ""))
        if unit and unit not in known_units:
            needs_check.append(_issue(
                "unknown_unit", "P2",
                f"事实 {row.get('fact_id')} 单位未登记: {unit}",
                fact_id=str(row.get("fact_id") or ""),
                details=f"fact {row.get('fact_id')} unit={unit} 不在 units 登记/内置量纲表",
            ))

    # --- 正文数值与锚点值核对（锚点别值 / 无锚点承诺数字） ---
    for loc in block_locations:
        text = loc["text"]
        if not text:
            continue
        nums = _extract_number_units(text)
        if not nums:
            continue
        has_tone = _has_commitment_tone(text)
        # 三档：引用性数字（按规范/招标文件/合同）不要求 fact 锚点，
        # 缺出处仅入待核，不升级承诺拦截（问题(2)第二档）。
        if not loc["commits"] and _is_reference_number(text):
            for value, unit, raw in nums[:1]:
                needs_check.append(_issue(
                    "general_number_unanchored", "P2",
                    f"{loc['block_id']} 引用数字 {raw} 有出处标记，仅核引用待核",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    details=f"引用数字 {raw}，出处标记命中",
                ))
            continue
        anchors = [f for f in loc["commits"] if f in confirmed_num]
        # 无已确认锚点（幽灵/未确认锚点已在锚点段定位）时不再对正文
        # 做跨域/别值升级，避免同一悬挂引用双报（H2）。
        if loc["commits"] and not anchors:
            continue
        if not loc["commits"] and has_tone:
            # 无承诺锚点的承诺数字：逐项仅报首个，避免重复刷屏
            for value, unit, raw in nums:
                issues.append(_issue(
                    "unconfirmed_commitment", "P0",
                    f"{loc['block_id']} 出现承诺数字「{raw}」但无事实锚点",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    related=tuple(loc["commits"]),
                    details=f"块内承诺数字 {raw}，锚点={loc['commits'] or '无'}",
                ))
                break
        elif loc["commits"] and has_tone:
            # 有承诺锚点：正文数值须与同比较域锚点值一致。工作日与
            # 日历天分属不同比较域，正文换口径（如锚点日历天、正文
            # 工作日）即口径冲突，不作等值放行；同域同值放行，
            # 同域异值拦截（工作日同域以原始数值直接比较，不换算）。
            anchor_domains = {
                f: _comparable_domain(confirmed_num[f][1])
                for f in anchors if f in confirmed_num
            }
            for value, unit, raw in nums:
                dom = _comparable_domain(unit)
                if not dom:
                    continue
                same_dom = [f for f, d in anchor_domains.items() if d == dom]
                if not same_dom:
                    # 正文口径与全部已确认锚点不在同一比较域（如锚点
                    # 日历天、正文工作日）：口径冲突，须经换算对齐。
                    fid0 = anchors[0] if anchors else (loc["commits"][0] if loc["commits"] else "")
                    issues.append(_issue(
                        "unit_conflict", "P0",
                        f"{loc['block_id']} 正文数字 {raw}（比较域 {dom}）与锚点 {fid0} 比较域 {sorted(set(anchor_domains.values()))} 不一致，须经日历换算对齐",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        fact_id=fid0, related=tuple(loc["commits"]),
                        details=f"正文 {raw} 比较域={dom}，锚点比较域 {sorted(set(anchor_domains.values()))}",
                    ))
                    break
                # 同域比较：工作日无基准换算，直接比较原始数值；
                # 其余量纲比较基准值（换算后）。
                if dom.startswith("time:workday"):
                    anchor_raw = {round(confirmed_num[f][0], 6): f for f in same_dom}
                    if round(value, 6) not in anchor_raw:
                        fid0 = anchor_raw[sorted(anchor_raw)[0]]
                        issues.append(_issue(
                            "commitment_conflict", "P0",
                            f"{loc['block_id']} 正文工作日数字 {raw} 与锚点 {fid0} 已确认工作日值不一致",
                            chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                            fact_id=fid0, related=tuple(loc["commits"]),
                            details=f"正文 {raw} 不在同域锚点工作日值集合 {sorted(anchor_raw)}",
                        ))
                        break
                    continue
                anchor_bases = {
                    round(confirmed_num[f][2], 6): f
                    for f in same_dom if confirmed_num[f][2] is not None
                }
                base_here = _to_base(value, unit)
                if base_here is not None and anchor_bases and round(base_here, 6) not in anchor_bases:
                    fid0 = anchor_bases[sorted(anchor_bases)[0]]
                    issues.append(_issue(
                        "commitment_conflict", "P0",
                        f"{loc['block_id']} 正文承诺数字 {raw} 与锚点 {fid0} 已确认值不一致",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        fact_id=fid0, related=tuple(loc["commits"]),
                        details=f"正文 {raw}（基准 {round(base_here, 6)}）不在锚点基准集合 {sorted(anchor_bases)}",
                    ))
                    break
        elif not loc["commits"] and not has_tone:
            # 一般数字：只列待核，不拦截（区分一般数字与冲突）
            for value, unit, raw in nums[:1]:
                needs_check.append(_issue(
                    "general_number_unanchored", "P2",
                    f"{loc['block_id']} 一般数字 {raw} 无锚点（非承诺语气，仅待核）",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    details=f"数字 {raw}，非承诺语气",
                ))

    # --- 覆盖缺项 ---
    active_reqs, _frozen_reqs, history_reqs = _effective_groups(effective)
    if isinstance(effective, dict) and effective:
        active_ids = {
            str(r.get("req_id")) for r in active_reqs
            if r.get("effective") is not False and not r.get("deleted") and not r.get("frozen")
        }
        # 同时取 history 中已删除/已替代 id 集，用于识别指向旧要求的响应块
        stale_ids = {
            str(r.get("req_id")) for r in history_reqs + _frozen_reqs
            if isinstance(r, dict) and r.get("req_id")
        }
        for rid in sorted(active_ids):
            if not rid:
                continue
            responded = any(
                rid in loc["req_ids"] and len(_norm_text(loc["text"]).strip()) >= _MIN_SUBSTANTIVE_CHARS
                and rid not in stale_ids
                for loc in block_locations
            )
            if not responded:
                issues.append(_issue(
                    "coverage_missing", "P1",
                    f"有效要求 {rid} 无实质章节块响应（标题命中不计）",
                    req_id=rid, related=(rid,),
                    details=f"要求 {rid} 在章节块中无实质响应",
                ))
        # 响应块指向已删除/被替代要求：记覆盖缺项（模板命中冒充）
        for loc in block_locations:
            for rid in loc["req_ids"]:
                if rid in stale_ids and rid not in active_ids:
                    issues.append(_issue(
                        "coverage_missing", "P1",
                        f"{loc['block_id']} 响应已失效要求 {rid}（删除/被替代），不计覆盖",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        req_id=rid, related=(rid,),
                        details=f"块引用失效要求 {rid}",
                    ))
    else:
        # 无 effective 时弱覆盖：块须带 req_ids 且正文非仅标题
        for loc in block_locations:
            if not loc["req_ids"] and loc["text"]:
                if len(_norm_text(loc["text"]).strip()) < _MIN_SUBSTANTIVE_CHARS:
                    needs_check.append(_issue(
                        "coverage_missing", "P2",
                        f"{loc['block_id']} 无要求关联且正文仅标题级长度，待核",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        details="无 req_ids 且正文过短",
                    ))

    # --- 补遗旧值残留 ---
    old_values = _old_fact_values(effective)
    if old_values:
        # 去重：同 (req, 值, 单位) 只保留一
        seen_old: set[tuple[str, float, str]] = set()
        uniq_old: list[tuple[str, float, str, str]] = []
        for rid, val, unit, text in old_values:
            key = (rid, round(val, 6), _norm_unit(unit))
            if key in seen_old:
                continue
            seen_old.add(key)
            uniq_old.append((rid, val, unit, text))
        for loc in block_locations:
            text = loc["text"]
            if not text:
                continue
            nums_here = _extract_number_units(text)
            # 数值集合（含基准换算）
            here_vals = {
                (round(v, 6), _norm_unit(u)) for v, u, _r in nums_here
            }
            here_bases = {
                (round(b, 6), _dimension(u))
                for v, u, _r in nums_here
                if (b := _to_base(v, u)) is not None and _dimension(u)
            }
            hit_old: tuple[str, float, str, str] | None = None
            hit_ununit: tuple[str, float, str, str] | None = None
            for rid, oval, ounit, otext in uniq_old:
                if ounit:
                    odim = _dimension(ounit)
                    obase = _to_base(oval, ounit)
                    if (round(oval, 6), _norm_unit(ounit)) in here_vals:
                        hit_old = (rid, oval, ounit, otext)
                        break
                    if odim and obase is not None and (round(obase, 6), odim) in here_bases:
                        hit_old = (rid, oval, ounit, otext)
                        break
                else:
                    # 无单位旧分值：仅当正文在分值语境命中同数值才判残留；
                    # 任意单位同数值（工期/面积等）不算分值残留，降待核。
                    if _score_context_hit(text, oval):
                        hit_old = (rid, oval, ounit, otext)
                        break
                    if hit_ununit is None and any(
                        round(v, 6) == round(oval, 6) for v, _u, _r in nums_here
                    ):
                        hit_ununit = (rid, oval, ounit, otext)
            if hit_old is not None:
                rid, oval, ounit, _otext = hit_old
                raw = f"{oval:g}{ounit}".strip() or f"{oval:g}"
                # H3：纯数值命中须结合现行承诺语境；历史提及降待核，
                # 同块现行承诺（承诺语气且非历史标记）才判 P1 残留。
                if _is_historical_mention(text) and not (
                    _has_commitment_tone(text) and "承诺" in text
                    and not any(m in text for m in ("补遗前", "历史", "沿革", "对比"))
                ):
                    needs_check.append(_issue(
                        "stale_addendum_value", "P2",
                        f"{loc['block_id']} 旧值 {raw} 仅历史提及（要求 {rid}），待核不拦截",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        req_id=rid, related=(rid,),
                        details=f"旧值 {raw} 出现在历史语境，非现行承诺",
                    ))
                else:
                    issues.append(_issue(
                        "stale_addendum_value", "P1",
                        f"{loc['block_id']} 残留补遗旧值 {raw}（要求 {rid}）",
                        chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                        req_id=rid, related=(rid,),
                        details=f"旧值 {raw} 仍以现行承诺语境出现在正文中（要求 {rid}）",
                    ))
            elif hit_ununit is not None:
                rid, oval, _u, _t = hit_ununit
                needs_check.append(_issue(
                    "stale_addendum_value", "P2",
                    f"{loc['block_id']} 数值 {oval:g} 与无单位旧分值同值但非分值语境，待核不拦截",
                    chapter_id=loc["chapter_id"], block_id=loc["block_id"],
                    req_id=rid, related=(rid,),
                    details=f"无单位旧值 {oval:g}（要求 {rid}）仅数值同值，非分值语境",
                ))

    # issue_id 稳定编号（按定位排序后顺序编号）
    issues.sort(key=lambda i: (i["priority"], i.get("chapter_id", ""), i.get("block_id", ""), i["code"]))
    for idx, item in enumerate(issues, 1):
        item["issue_id"] = f"WA-{idx:04d}"
    for idx, item in enumerate(needs_check, 1):
        item.setdefault("issue_id", f"WA-NC-{idx:04d}")

    blocking = any(i["priority"] in ("P0", "P1") for i in issues)
    summary = {
        "facts_total": len(fact_rows),
        "confirmed_facts": len(confirmed),
        "chapters_total": len(chapter_rows),
        "blocks_total": len(block_locations),
        "issues_total": len(issues),
        "needs_check_total": len(needs_check),
        "blocking": blocking,
        "by_priority": {
            p: sum(1 for i in issues if i["priority"] == p) for p in ("P0", "P1", "P2")
        },
        "by_code": {},
    }
    for item in issues:
        summary["by_code"][item["code"]] = summary["by_code"].get(item["code"], 0) + 1

    return {
        "format": "tenderblueprint-writing-audit",
        "format_version": FORMAT_VERSIONS.get("effective_requirements", "1.0"),
        "generated_at": utc_now(),
        "blocking": blocking,
        "needs_check": needs_check,
        "issues": issues,
        "summary": summary,
        "confirmed_values": {
            fid: {
                "value": row.get("value"), "unit": _norm_unit(str(row.get("unit") or "")),
                "status": str(row.get("status") or ""),
                "subject": str(row.get("subject") or ""),
            }
            for fid, row in sorted(confirmed.items())
        },
        "anchors": {
            loc["block_id"]: {
                "chapter_id": loc["chapter_id"],
                "commitment_fact_ids": loc["commits"],
                "fact_ids": loc["refs"],
                "req_ids": loc["req_ids"],
            }
            for loc in block_locations if loc["block_id"]
        },
        "limitations": [
            "承诺语气启发式仅区分一般数字与承诺数字，不替代语义审查",
            "本报告只读消费已发布批次，不回写来源登记",
            "issues[] 与 data/issues.json 登记同构（issue_id/priority/description/status，evidence 为单字符串）；chapter_id/block_id/fact_id/req_id/related_ids/details 为约定扩展定位字段，冲突类经 related_ids 回指 data/conflicts.json",
            "承诺标注口径：commitment_fact_ids 优先（读兼容），无则回退登记字段 fact_ids；引用性数字只核引用、定义性数字不拦截，无把握入待核",
            "数值归一：承诺值精确相等（6 位轮次）；约数/区间/舍入差异入待核，不直接放行或判冲突",
            "状态字典分域：证据四态与契约五态分开判定，expired/needs_check 均不算已确认",
        ],
    }


def build_writing_audit_report(project_dir: Path, *, _lock: ProjectLock | None = None,
                               verify_pdf: bool = False) -> dict:
    """由项目登记构建写后校验报告并写入 ``analysis/writing-audit.json``。

    读取 ``data/engineering_facts.json``、``data/evidence.json``、
    ``data/content_blocks.json``（若存在章节块登记）、
    ``data/units.json``（若存在）与
    ``analysis/effective-requirements.json``。组稿章节正文以登记块
    的 ``text``/``snippet`` 为准；无块登记时以空章节列表校验
    （覆盖缺项全部列出）。报告带 ``input_sha256`` 绑定四件输入
    文件字节，输入变化后旧报告哈希失效。不修改任何来源文件。
    """
    root = Path(project_dir).expanduser().resolve()
    from ..requirements.addendum import _replay_lock
    with _replay_lock(root, "writing-audit", _lock):
        state = load_state(root)
        try:
            fact_items = load_registry_data(root / "data" / "engineering_facts.json", "engineering_fact")["items"]
        except RegistryError as exc:
            raise WritingAuditError(exc.code, str(exc), exc.details) from exc
        try:
            ev_items = load_registry_data(root / "data" / "evidence.json", "evidence")["items"]
        except RegistryError as exc:
            raise WritingAuditError(exc.code, str(exc), exc.details) from exc
        block_items: list[dict] = []
        blocks_path = root / "data" / "content_blocks.json"
        if blocks_path.is_file():
            try:
                block_items = load_registry_data(blocks_path, "content_block")["items"]
            except RegistryError as exc:
                raise WritingAuditError(exc.code, str(exc), exc.details) from exc
        unit_items: list[dict] = []
        units_path = root / "data" / "units.json"
        if units_path.is_file():
            try:
                unit_items = load_registry_data(units_path, "unit")["items"]
            except RegistryError as exc:
                raise WritingAuditError(exc.code, str(exc), exc.details) from exc
        effective = load_effective_report(root)
        if (root / EFFECTIVE_REL).is_file() and (
            not isinstance(effective, dict) or not isinstance(effective.get("requirements"), list)
            or any(not isinstance(r, dict) or not r.get("req_id") for r in effective["requirements"])
        ):
            raise WritingAuditError("effective_invalid", "生效要求缺少有效条款列表")
        rendered = None
        if verify_pdf and any(_block_anchor_ids(b)[0] for b in block_items):
            from pypdf import PdfReader
            from pypdf.errors import PyPdfError

            rendered = {}
            build = root / "build/document"
            if (build / "main.pdf").is_file() and (build / "report.json").is_file():
                try:
                    binding = json.loads((build / "report.json").read_bytes())
                    pdf = PdfReader(str(build / "main.pdf"))
                    page_texts = [p.extract_text() or "" for p in pdf.pages]
                    for entry in binding["block_page_index"]:
                        rendered[entry["block_id"]] = "\n".join(
                            page_texts[n - 1] for n in entry["pages"] if type(n) is int and 1 <= n <= len(page_texts)
                        )
                except (KeyError, TypeError, ValueError, OSError, PyPdfError) as exc:
                    raise WritingAuditError("block_index_invalid", "请重新构建正文和块页码索引") from exc
        report = audit_writing(
            fact_items, block_items,
            effective=effective, evidences=ev_items, units=unit_items,
            rendered_blocks=rendered,
        )
        report["project_id"] = str(state.get("project_id") or "")
        report["input_files"] = [
            "data/engineering_facts.json", "data/evidence.json",
            "data/content_blocks.json", EFFECTIVE_REL,
            "data/units.json",
        ]
        report["input_sha256"] = {
            "data/engineering_facts.json": _file_sha256(root / "data" / "engineering_facts.json"),
            "data/evidence.json": _file_sha256(root / "data" / "evidence.json"),
            "data/content_blocks.json": _file_sha256(blocks_path),
            EFFECTIVE_REL: _file_sha256(root / EFFECTIVE_REL),
            "data/units.json": _file_sha256(units_path),
        }
        atomic_write_json(root / AUDIT_REL, report)
        return report


# 别名：与 report/review 的命名习惯对齐
audit_writing_from_project = build_writing_audit_report

__all__ = [
    "AUDIT_REL",
    "WritingAuditError",
    "audit_writing",
    "audit_writing_from_project",
    "build_writing_audit_report",
]
