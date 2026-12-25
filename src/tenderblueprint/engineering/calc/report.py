"""计算书渲染（C4-2 + P1 统一输出真值门禁）：Markdown 与 Typst 双格式。

- 输出状态由 base.canonical_status 唯一判定，禁止伪绿灯/矛盾状态；
- 非有限数不再使报告崩溃，也不掩盖为有限值：显式输出“非有限/失效”文本；
- 阻断/待核/无效分别单列，不把筛查通过写成安全合格；
- 标题、规范、路径、单元格统一转义；结果表中的内部元数据不重复混排。
"""
from __future__ import annotations

import json
import math
from decimal import Decimal

from ...distill.modules import escape_typst_literal
from .base import (
    STATUS_BLOCKED, STATUS_FAIL, STATUS_INVALID, STATUS_PENDING, STATUS_SCREENING_PASS,
    VALID_STATUS_SET, _base_status_dict, canonical_status,
)
from .safety_standard import REVIEW_NOTICE

_INTERNAL_RESULTS = {
    "pending_items", "blocked_reasons", "review_notes", "output_status", "status_reasons",
    "review_status", "delivery_status",
}

_STATUS_TEXT = {
    STATUS_SCREENING_PASS: "仅筛查：已列校核项满足筛查阈值（仅试算，非正式设计，须专业复核）",
    STATUS_FAIL: "存在超限/失效项（须整改后复算，不得引用为合格结论）",
    STATUS_BLOCKED: "未验证/阻断（模型依据或输入来源待专业复核，禁止对外输出通过）",
    STATUS_PENDING: "待核/未通过（存在待核事项，禁止对外输出通过，须专业复核）",
    STATUS_INVALID: "结果结构/状态非法（失效阻断，不得作为计算书或通过依据）",
}

_INVALID_TEXT = {
    "result_not_object": "结果不是对象",
    "missing_field": "缺少必需字段",
    "invalid_calc_id": "calc_id 非法",
    "invalid_discipline": "discipline 非法",
    "invalid_title": "title 非法",
    "invalid_standard_refs": "standard_refs 须为非空字符串列表",
    "invalid_assumptions": "assumptions 须为字符串列表",
    "invalid_params": "params 须为对象",
    "invalid_results": "results 须为对象",
    "invalid_top_passed_type": "顶层 passed 必须为严格 bool，不得为字符串/数字等真值",
    "invalid_blocked_reasons": "blocked_reasons 须为非空字符串列表（空/非列表记录非法）",
    "invalid_pending_items": "pending_items 须为非空字符串列表",
    "invalid_review_notes": "review_notes 须为非空字符串列表",
    "invalid_review_status": "review_status 非法",
    "invalid_delivery_status": "delivery_status 非法",
    "blocked_status_without_reasons": "delivery_status=blocked 但未提供阻断原因（记录非法）",
    "blocked_review_without_reasons": "review_status=blocked 但未提供阻断原因（记录非法）",
    "invalid_construction_use_allowed": "construction_use_allowed 必须为 bool",
    "invalid_professional_review_required": "professional_review_required 必须为 bool",
    "invalid_final_conclusion_allowed": "final_conclusion_allowed 必须为 bool",
    "construction_use_allowed_must_be_false": "construction_use_allowed 不得为 true",
    "invalid_or_empty_checks": "checks 须为数组",
    "empty_checks_with_passed_true": "无子检查却声称 passed=true",
    "no_checks": "无有效校核项，不能给出通过",
    "top_passed_true_while_check_failed": "顶层 passed=true 与子检查失败矛盾",
    "top_passed_true_without_checks": "无有效子检查却声称 passed=true",
    "status_undetermined": "输出状态无法判定",
    "output_status_mismatch": "output_status 与实际状态不一致",
    "invalid_output_status": "output_status 非法",
    "cyclic_structure": "结果存在循环引用（非法）",
    "non_finite": "非有限数",
    "invalid_utilization": "利用率非法",
    "null_utilization_without_note": "利用率缺失但未提供 note 说明",
}


def _sanitize(v, _seen: set[int] | None = None):
    """递归把非有限数转成显式失效文本，保证 JSON 不输出非标准 NaN/Infinity；含循环保护。"""
    if _seen is None:
        _seen = set()
    if isinstance(v, bool) or v is None or isinstance(v, (int, str)):
        return v
    if isinstance(v, int):
        try:
            float(v)
        except OverflowError:
            return "超大整数（非有限/失效，待核）"
        return v
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN（非有限/失效，待核）"
        if math.isinf(v):
            return "-∞（非有限/失效，待核）" if v < 0 else "∞（非有限/失效，待核）"
        return v
    if isinstance(v, complex):
        if not (math.isfinite(v.real) and math.isfinite(v.imag)):
            return f"{v}（非有限/失效，待核）"
        return str(v)
    if isinstance(v, Decimal):
        if not v.is_finite():
            return f"{v}（非有限/失效，待核）"
        return str(v)
    if isinstance(v, dict):
        if id(v) in _seen:
            return "循环引用（非法）"
        _seen.add(id(v))
        try:
            return {str(k): _sanitize(x, _seen) for k, x in v.items()}
        finally:
            _seen.discard(id(v))
    if isinstance(v, (list, tuple)):
        if id(v) in _seen:
            return "循环引用（非法）"
        _seen.add(id(v))
        try:
            return [_sanitize(x, _seen) for x in v]
        finally:
            _seen.discard(id(v))
    return str(v)


def _fmt(v):
    if v is None:
        return "未计算/无"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        try:
            float(v)
        except OverflowError:
            return "超大整数（非有限/失效，待核）"
        return str(v)
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN（非有限/失效，待核）"
        if math.isinf(v):
            return ("-∞（非有限/失效，待核）" if v < 0 else "∞（非有限/失效，待核）")
        if v == int(v) and abs(v) < 1e6:
            return f"{v:.1f}"
        return f"{v:.6g}"
    if isinstance(v, complex):
        if not (math.isfinite(v.real) and math.isfinite(v.imag)):
            return f"{v}（非有限/失效，待核）"
        return str(v)
    if isinstance(v, Decimal):
        if not v.is_finite():
            return f"{v}（非有限/失效，待核）"
        return str(v)
    if isinstance(v, (dict, list, tuple)):
        try:
            return json.dumps(_sanitize(v), ensure_ascii=False, sort_keys=True, allow_nan=False, default=str)
        except (TypeError, ValueError):
            return str(_sanitize(v))
    return str(v)

def _one_line(text) -> str:
    return str(text).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _md_escape(text) -> str:
    s = _one_line(text).replace("\\", "\\\\").replace("|", "\\|").replace("`", "'")
    return s


def _md_cell(v) -> str:
    return _md_escape(_fmt(v))


def _md_code_path(text) -> str:
    return _one_line(text).replace("`", "'").replace("|", "\\|")


def _safe_status(payload) -> dict:
    try:
        st = canonical_status(payload)
    except Exception as exc:  # noqa: BLE001 - 语义检查自身失败必须 fail-closed
        return _base_status_dict(status=STATUS_INVALID, invalid=[f"canonical_status_failed:{type(exc).__name__}"])
    if not isinstance(st, dict):
        return _base_status_dict(status=STATUS_INVALID, invalid=["canonical_status_not_dict"])
    status = st.get("status")
    if status not in _STATUS_TEXT:
        return _base_status_dict(status=STATUS_INVALID, invalid=["unknown_status"])
    out_valid: list[str] = []
    for key in ("blocked_reasons", "pending_reasons", "invalid_reasons", "reasons"):
        val = st.get(key)
        if not isinstance(val, list):
            out_valid.append(f"missing_{key}")
        elif any(not isinstance(x, str) for x in val):
            out_valid.append(f"invalid_{key}")
    if out_valid:
        return _base_status_dict(status=STATUS_INVALID, invalid=out_valid)
    return {
        "status": status,
        "passed": status == STATUS_SCREENING_PASS,
        "reasons": list(st.get("reasons") or []),
        "blocked_reasons": list(st.get("blocked_reasons") or []),
        "pending_reasons": list(st.get("pending_reasons") or []),
        "invalid_reasons": list(st.get("invalid_reasons") or []),
        "blocked": bool(st.get("blocked")),
        "pending": bool(st.get("pending")),
    }


def _prepare_result(result) -> tuple[dict, dict]:
    """返回 (可用于表格的 dict, 基于原始输入计算的状态)；非对象输入保留 result_not_object。"""
    raw = result
    if not isinstance(raw, dict):
        to_dict = getattr(raw, "to_dict", None)
        if callable(to_dict):
            try:
                raw = to_dict()
            except Exception:  # noqa: BLE001 - 保持原始对象进入 invalid 状态
                raw = result
    if isinstance(raw, dict):
        return raw, _safe_status(raw)
    return {}, _safe_status(raw if not isinstance(result, dict) else {})


def _verdict(d: dict) -> tuple[str, str]:
    st = _safe_status(d)
    return st["status"], _STATUS_TEXT[st["status"]]


def _invalid_display(code: str) -> str:
    if code.startswith("missing_field:"):
        return "缺少必需字段 " + code.split(":", 1)[1]
    if code.startswith("non_finite:"):
        return "非有限数 " + code.split(":", 1)[1]
    if code.startswith("unsupported_type:"):
        return "不支持的值类型 " + code.split(":", 1)[1]
    if code.startswith("non_string_key:"):
        return "对象键非字符串 " + code.split(":", 1)[1]
    if code.startswith("checks["):
        return "子检查字段非法 " + code
    if code.startswith("canonical_status_failed:"):
        return "状态判定异常 " + code.split(":", 1)[1]
    if code.startswith("missing_"):
        return "状态字段缺失 " + code.split("_", 1)[1]
    if code.startswith("invalid_"):
        return _INVALID_TEXT.get(code, code)
    return _INVALID_TEXT.get(code, code)


def _list_text(v) -> str:
    if isinstance(v, list):
        return "、".join(str(x) for x in v)
    if v is None:
        return ""
    return str(v)


def _iter_list(v):
    return v if isinstance(v, list) else []


def _render_sections_md(d: dict, st: dict) -> list[str]:
    lines: list[str] = []
    res = d.get("results") if isinstance(d.get("results"), dict) else {}
    if st["blocked_reasons"]:
        lines += ["", "## 阻断/未验证事项（fail-closed）", ""] + [f"- {_md_escape(x)}" for x in st["blocked_reasons"]]
    if st["pending_reasons"]:
        lines += ["", "## 待核/专业复核事项（不得显示为通过）", ""] + [f"- {_md_escape(x)}" for x in st["pending_reasons"]]
    if st["invalid_reasons"]:
        lines += ["", "## 输出无效/格式错误（fail-closed）", ""] + [f"- {_md_escape(_invalid_display(x))}" for x in st["invalid_reasons"]]
    notes = res.get("review_notes")
    if isinstance(notes, list) and notes:
        lines += ["", "## 模型/口径复核注记", ""] + [f"- {_md_escape(str(p))}" for p in notes]
    return lines


_CONCLUSIONS = {
    STATUS_BLOCKED: "结论：未验证/阻断（模型公式、输入来源或规范依据待专业复核）；禁止对外输出为通过或施工依据。",
    STATUS_PENDING: "结论：存在待核/专业复核事项（未通过）；不得对外输出为通过或施工依据，须由注册专业人员复核。",
    STATUS_INVALID: "结论：结果结构/状态非法（失效阻断）；不得作为计算书、通过或施工依据。",
    STATUS_SCREENING_PASS: "结论：已列校核项满足筛查阈值；仅试算，不构成正式设计、专项施工方案或签章依据，须由注册专业人员复核。",
    STATUS_FAIL: "结论：存在超限/失效项，须调整参数后复算，不得直接引用为合格结论。",
}


def render_calc_markdown(result, figures=None) -> str:
    d, st = _prepare_result(result)
    status = st["status"]
    title = _md_escape(d.get("title") or d.get("calc_id") or "")
    cid = _md_escape(d.get("calc_id") or "")
    refs = _list_text(d.get("standard_refs"))
    lines = [
        f"# 计算书：{title}（{cid}）",
        "",
        f"- 专业：{_md_escape(d.get('discipline', ''))}；筛查判定：{_md_escape(_STATUS_TEXT[status])}",
        f"- 输出状态：`{_md_escape(status)}`（机器判定，唯一真值）",
        f"- 引用规范：{_md_escape(refs)}",
        f"- 复核声明：{_md_escape(REVIEW_NOTICE)}",
        "",
        "## 计算假设与适用边界",
        "",
    ]
    for a in _iter_list(d.get("assumptions")):
        lines.append(f"- {_md_escape(a)}")
    lines += ["", "## 输入参数", "", "| 参数 | 值 |", "|---|---|"]
    params = d.get("params") if isinstance(d.get("params"), dict) else {}
    for k, v in params.items():
        lines.append(f"| {_md_escape(k)} | {_md_cell(v)} |")
    lines += ["", "## 主要结果", "", "| 指标 | 值 |", "|---|---|"]
    results = d.get("results") if isinstance(d.get("results"), dict) else {}
    for k, v in results.items():
        if k in _INTERNAL_RESULTS:
            continue
        lines.append(f"| {_md_escape(k)} | {_md_cell(v)} |")
    lines += ["", "## 验算结果表", "", "| 校核项 | 实际值 | 限值 | 单位 | 利用率 | 判定 |", "|---|---:|---:|---|---:|---|"]
    for c in _iter_list(d.get("checks")):
        if not isinstance(c, dict):
            lines.append(f"| （非法检查项） | 未计算/无 | 未计算/无 | - | 未计算/无 | 非法 |")
            continue
        note = c.get("note") if isinstance(c.get("note"), str) else (str(c.get("note")) if c.get("note") else "")
        util_val = c.get("utilization")
        util_text = "不可计算" if util_val is None else _md_cell(util_val)
        verdict = ("通过" if c.get("passed") is True else ("超限" if c.get("passed") is False else "非法/未判定"))
        if note.strip():
            verdict = "不通过（" + _md_escape(note) + "）"
        lines.append(
            f"| {_md_escape(c.get('name',''))} | {_md_cell(c.get('actual'))} | {_md_cell(c.get('limit'))} "
            f"| {_md_escape(c.get('unit',''))} | {util_text} | {verdict} |"
        )
    lines += _render_sections_md(d, st)
    fs = figures if isinstance(figures, (list, tuple)) else []
    if fs:
        lines += ["", "## 附图（示意，非施工图）", ""]
        for fg in fs:
            if not isinstance(fg, dict):
                continue
            svg_p = _md_code_path(fg.get("svg") or "未输出")
            png_p = _md_code_path(fg.get("png") or "未输出")
            lines.append(f"- {_md_escape(fg.get('drawing_no',''))} v{_md_escape(fg.get('drawing_version','A'))} {_md_escape(fg.get('title',''))}"
                         f"（{_md_escape(fg.get('drawing_type',''))}；图数哈希 {_md_escape(str(fg.get('calc_result_hash',''))[:16])}；"
                         f"SVG: `{svg_p}`；PNG: `{png_p}`）")
    lines += ["", _md_escape(_CONCLUSIONS[status]), ""]
    return "\n".join(lines)


def _esc(text) -> str:
    """Typst 转义：先折叠换行为空格再 escape（标题/单元格/列表项统一口径）。"""
    return escape_typst_literal(_one_line(text))


def _render_sections_typst(d: dict, st: dict) -> list[str]:
    parts: list[str] = []
    res = d.get("results") if isinstance(d.get("results"), dict) else {}
    if st["blocked_reasons"]:
        parts += ["", "=== 阻断/未验证事项（fail-closed）", ""] + [f"- {_esc(x)}" for x in st["blocked_reasons"]]
    if st["pending_reasons"]:
        parts += ["", "=== 待核/专业复核事项（不得显示为通过）", ""] + [f"- {_esc(x)}" for x in st["pending_reasons"]]
    if st["invalid_reasons"]:
        parts += ["", "=== 输出无效/格式错误（fail-closed）", ""] + [f"- {_esc(_invalid_display(x))}" for x in st["invalid_reasons"]]
    notes = res.get("review_notes")
    if isinstance(notes, list) and notes:
        parts += ["", "=== 模型/口径复核注记", ""] + [f"- {_esc(str(p))}" for p in notes]
    return parts


def render_calc_typst(result, figures=None) -> str:
    """生成原生 Typst 计算书块；所有写入 [...] 的内容（含数值单元格）经 _esc 转义。"""
    d, st = _prepare_result(result)
    status = st["status"]
    esc = _esc
    fallback_title = d.get("title") or d.get("calc_id") or ""
    title = esc(f"{fallback_title}（{d.get('calc_id') or ''}）")
    refs = _list_text(d.get("standard_refs"))
    parts = [
        f"== {title}",
        "",
        esc(f"专业：{d.get('discipline','')}；筛查判定：{_STATUS_TEXT[status]}；输出状态：{status}（机器判定）；引用规范：{refs}"),
        esc(f"复核声明：{REVIEW_NOTICE}"),
        "",
        "=== 计算假设与适用边界",
        "",
    ]
    for a in _iter_list(d.get("assumptions")):
        parts.append(f"- {esc(str(a))}")
    parts += ["", "=== 输入参数", ""]
    params = d.get("params") if isinstance(d.get("params"), dict) else {}
    results = d.get("results") if isinstance(d.get("results"), dict) else {}
    prows = [(k, _fmt(v)) for k, v in params.items()]
    parts.append("#table(columns: (1fr, 1fr), [参数], [值], " + ", ".join(f"[{esc(str(k))}], [{esc(str(v))}]" for k, v in prows) + ")")
    parts += ["", "=== 主要结果", ""]
    rrows = [(k, _fmt(v)) for k, v in results.items() if k not in _INTERNAL_RESULTS]
    parts.append("#table(columns: (1fr, 1fr), [指标], [值], " + ", ".join(f"[{esc(str(k))}], [{esc(str(v))}]" for k, v in rrows) + ")")
    parts += ["", "=== 验算结果表", ""]
    cells = []
    for c in _iter_list(d.get("checks")):
        if not isinstance(c, dict):
            cells.append("[（非法检查项）], [未计算/无], [未计算/无], [-], [未计算/无], [非法]")
            continue
        note = c.get("note") if isinstance(c.get("note"), str) else (str(c.get("note")) if c.get("note") else "")
        util_val = c.get("utilization")
        util = "不可计算" if util_val is None else _fmt(util_val)
        verdict = ("通过" if c.get("passed") is True else ("超限" if c.get("passed") is False else "非法/未判定"))
        if note.strip():
            verdict = "不通过（" + note + "）"
        cells.append(f"[{esc(c.get('name',''))}], [{esc(_fmt(c.get('actual')))}], [{esc(_fmt(c.get('limit')))}], [{esc(c.get('unit',''))}], [{esc(util)}], [{esc(verdict)}]")
    parts.append("#table(columns: (2fr, 1fr, 1fr, 1fr, 1fr, 1fr), [校核项], [实际值], [限值], [单位], [利用率], [判定], " + ", ".join(cells) + ")")
    parts += _render_sections_typst(d, st)
    fs = figures if isinstance(figures, (list, tuple)) else []
    if fs:
        parts += ["", "=== 附图（示意，非施工图）", ""]
        for fg in fs:
            if not isinstance(fg, dict):
                continue
            cap = (f"{fg.get('drawing_no','')} v{fg.get('drawing_version','A')} {fg.get('title','')}"
                   f"（{fg.get('drawing_type','')}；图数哈希 {str(fg.get('calc_result_hash',''))[:16]}；"
                   f"SVG: {fg.get('svg') or '未输出'}；PNG: {fg.get('png') or '未输出'}）")
            parts.append(f"- {esc(cap)}")
    parts += ["", esc(_CONCLUSIONS[status]), ""]
    return "\n".join(parts)


__all__ = ["render_calc_markdown", "render_calc_typst"]
