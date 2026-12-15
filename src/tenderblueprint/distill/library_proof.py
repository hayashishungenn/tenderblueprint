"""S69 书籍文本校对层（B 组）：已有文字上下文的错漏/重复/断句/公式单位/表格错位校对。

边界（与 2026-12-15 最新指令一致）：
- 只消费本机已有书籍文本上下文：s28 清册 blocks（原生文字层）与 s38
  队列 review 页 response（已识别文本）。不读取或渲染页图，不调用 OCR，
  不启动/恢复任何识别进程，既有 OCR 检查点原样保留。
- 单页单块逐项校对，按页码+块 ID 保留依据（locator 只含页号/块号/序号，
  不含真实路径、文件名、正文原文）。
- 结果分两层：``revision`` 明确错误（确定性可判、可给出修订文本），
  ``pending`` 歧义（无法唯一定夺，保留原文不动），均写入独立的校对产物，
  不改动原文，供既定蒸馏流程（book_cards / library_exchange）作为输入。
- 五个校对类：typo(错漏字)、duplicate(重复)、sentence(断句)、
  formula_unit(公式/单位)、table(表格错位)。
- 原文保护：校对产物只含 block_id、locator、类别、原因码、偏移与
  （仅 revision 层）'原文片段/建议片段' 的最小必要片段；片段长度截断，
  不含整段文本。此模块是纯函数集合，不写盘、不联网、不接触 OCR。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .modules import normalize_text

PROOF_VERSION = "s69-proof/1"

ISSUE_TYPO = "typo"                 # 错漏字
ISSUE_DUPLICATE = "duplicate"       # 重复
ISSUE_SENTENCE = "sentence"         # 断句
ISSUE_FORMULA_UNIT = "formula_unit"  # 公式/单位
ISSUE_TABLE = "table"               # 表格错位
ISSUE_TYPES = (
    ISSUE_TYPO, ISSUE_DUPLICATE, ISSUE_SENTENCE, ISSUE_FORMULA_UNIT, ISSUE_TABLE,
)

# 分类：明确错误（revision） vs 歧义（pending）
REVISABLE_CODES = {
    "dup_block_exact",
    "dup_sentence_exact",
    "typo_repeated_punct",
    "sentence_broken_join",
    "formula_unit_fullwidth",
    "table_header_row_separator",
}
PENDING_CODES = {
    "typo_unknown_char",
    "typo_suspect_char",
    "dup_near",
    "sentence_missing_terminal",
    "sentence_long_no_break",
    "formula_unit_missing",
    "formula_unit_mismatch",
    "table_col_misalign",
    "table_row_width_mismatch",
}
ALL_CODES = REVISABLE_CODES | PENDING_CODES

# 全角->半角（公式单位归一，只用于检测，不改写原文）
_FULLWIDTH_DIGITS = {0xFF10 + i: str(i) for i in range(10)}
_FULLWIDTH_PUNCT = str.maketrans({
    "（": "(", "）": ")", "：": ":", "，": ",",
    "＋": "+", "－": "-", "＝": "=", "／": "/", "＊": "*",
    "．": ".", "％": "%",
})

_SENTENCE_END = "。！？；.!?;"
_CHINESE_PUNCT = "，。、；：！？（）《》“”‘’【】"
_SUSPECT_CHARS = set("�□")  # 替换符、方框缺字

# 单位归一（与 book_quality._UNITS 对齐的常用子集，仅用于比对）
_UNIT_CANON = {
    "毫米": "mm", "厘米": "cm", "米": "m", "千米": "km",
    "平方米": "m2", "㎡": "m2", "平方厘米": "cm2",
    "兆帕": "MPa", "千帕": "kPa", "牛": "N", "千牛": "kN",
    "公斤": "kg", "千克": "kg", "吨": "t",
    "小时": "h", "分钟": "min", "秒": "s",
}
# 明确的单位形近误写（OCR 常见），只在这些候选上单位校对，避免"年版/图示/混凝土"等误报
_UNIT_CONFUSIONS = {
    "毫未": "毫米", "亳米": "毫米", "毫米米": "毫米",
    "匣米": "厘米", "厘来": "厘米",
    "Mpa": "MPa", "mpa": "MPa", "MPα": "MPa",
    "KN": "kN", "kn": "kN",
    "KG": "kg",
}


@dataclass(frozen=True)
class BlockContext:
    """单块校对输入：文本与定位（不含真实路径/文件名）。"""
    block_id: str
    text: str
    page_no: int
    kind: str = "paragraph"
    ordinal: int = 0
    chapter: str = ""

    def locator(self) -> dict:
        loc = {"page": self.page_no, "block_id": self.block_id}
        if self.ordinal:
            loc["ordinal"] = self.ordinal
        if self.chapter:
            loc["chapter"] = self.chapter
        return loc


@dataclass
class Finding:
    """单条校对发现。"""
    issue_type: str
    code: str
    layer: str                     # revision | pending
    block_id: str
    page_no: int
    locator: dict
    detail: str                    # 脱敏原因码说明，不含整段原文
    start: int = 0
    end: int = 0
    original_fragment: str = ""
    suggested_fragment: str = ""
    status: str = "pending"        # 待核/复核状态，默认 pending

    def to_dict(self) -> dict:
        return {
            "issue_type": self.issue_type,
            "code": self.code,
            "layer": self.layer,
            "block_id": self.block_id,
            "page_no": self.page_no,
            "locator": self.locator,
            "detail": self.detail,
            "start": self.start,
            "end": self.end,
            "original_fragment": self.original_fragment,
            "suggested_fragment": self.suggested_fragment,
            "status": self.status,
        }


def _fragment(text: str, start: int, end: int, limit: int = 24) -> str:
    """最小必要片段（截断），仅用于修订层定位，不返回整段原文。"""
    if start < 0 or end <= start or start >= len(text):
        return ""
    return text[max(0, start):min(len(text), end)][:limit]


def _mk(block: BlockContext, issue_type: str, code: str, detail: str,
        *, start: int = 0, end: int = 0, original: str = "", suggested: str = "") -> Finding:
    layer = "revision" if code in REVISABLE_CODES else "pending"
    return Finding(
        issue_type=issue_type, code=code, layer=layer,
        block_id=block.block_id, page_no=block.page_no,
        locator=block.locator(), detail=detail,
        start=start, end=end,
        original_fragment=_fragment(block.text, start, end) if not original else original[:24],
        suggested_fragment=suggested[:24],
    )


# ---------------------------------------------------------------------------
# 1. 错漏字（typo）
# ---------------------------------------------------------------------------
def check_typo(block: BlockContext) -> list[Finding]:
    findings: list[Finding] = []
    text = block.text
    for idx, ch in enumerate(text):
        if ch in _SUSPECT_CHARS:
            findings.append(_mk(
                block, ISSUE_TYPO, "typo_unknown_char",
                "发现替换符/方框缺字，无法唯一确定原字，保留原文待人工对照",
                start=idx, end=idx + 1,
            ))
    # 连续重复标点（如 "。。" "，，"）属明确错误，可给出修订建议
    for m in re.finditer(r"([。，、；：])\1+", text):
        findings.append(_mk(
            block, ISSUE_TYPO, "typo_repeated_punct",
            "连续重复标点，建议合并为单个标点",
            start=m.start(), end=m.end(), suggested=m.group(1),
        ))
    return findings


# ---------------------------------------------------------------------------
# 2. 重复（duplicate）
# ---------------------------------------------------------------------------
def _sentences(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    start = 0
    for idx, ch in enumerate(text):
        if ch in _SENTENCE_END:
            seg = text[start:idx + 1].strip()
            if seg:
                spans.append((start, idx + 1, seg))
            start = idx + 1
    tail = text[start:].strip()
    if tail:
        spans.append((start, len(text), tail))
    return spans


def check_duplicate(block: BlockContext, *, seen: dict[str, tuple[str, int]] | None = None) -> list[Finding]:
    """检测整块完全重复与句级重复；near 重复仅记 pending。"""
    findings: list[Finding] = []
    text = block.text
    norm = normalize_text(text)
    # 标题/图注/导航类短块不做块级去重（大量结构性重复，非实质重复）
    substantive = block.kind not in ("heading", "caption", "figure", "image") and len(norm) >= 8
    if seen is not None and norm and substantive:
        if norm in seen:
            findings.append(_mk(
                block, ISSUE_DUPLICATE, "dup_block_exact",
                "规范化全文与先前实质块完全相同，建议去重保留一次",
                end=len(text),
            ))
        else:
            seen[norm] = (block.block_id, block.page_no)
    spans = _sentences(text)
    norm_seen: dict[str, tuple[int, int]] = {}
    for start, end, seg in spans:
        key = normalize_text(seg)
        if not key or len(key) < 8:
            continue
        if key in norm_seen:
            findings.append(_mk(
                block, ISSUE_DUPLICATE, "dup_sentence_exact",
                "本页存在完全重复的句子，建议合并",
                start=start, end=end,
            ))
        else:
            norm_seen[key] = (start, end)
    return findings


# ---------------------------------------------------------------------------
# 3. 断句（sentence）
# ---------------------------------------------------------------------------
def check_sentence(block: BlockContext) -> list[Finding]:
    findings: list[Finding] = []
    text = block.text
    # 表格类块不做断句检查（行由单元格构成，非自然句）
    if block.kind == "table_row" or "|" in text:
        return findings
    # 行末缺终止标点（较长自然语言行）：仅对足够长的正文行报，避免标题/图注/短块误报
    if block.kind in ("heading", "caption", "figure", "image"):
        return findings
    for line in text.splitlines():
        stripped = line.rstrip()
        # 至少 20 字且含逗号/顿号，才视为完整陈述句候选
        if (len(stripped) >= 20 and ("，" in stripped or "," in stripped or "、" in stripped)
                and stripped and stripped[-1] not in _SENTENCE_END and stripped[-1] not in _CHINESE_PUNCT):
            idx = text.rfind(stripped)
            pos = idx + len(stripped) - 1 if idx >= 0 else len(text) - 1
            findings.append(_mk(
                block, ISSUE_SENTENCE, "sentence_missing_terminal",
                "较长正文行末缺终止标点；无法排除 OCR 噪声，断句待人工确认",
                start=pos, end=pos + 1,
            ))
    # 断句：标点紧跟换行后接小写/数字/汉字但前段未结束；典型断裂 "。\nXXX" 视为正常，
    # 这里只标"逗号或顿号后直接换行且下一行以句末标点开头"这类明显错位 -> revision
    m = re.search(r"[,，、]\s*\n\s*[。！？；]", text)
    if m:
        findings.append(_mk(
            block, ISSUE_SENTENCE, "sentence_broken_join",
            "逗号/顿号后换行即出现句末标点，断句错位，建议合并相邻标点",
            start=m.start(), end=m.end(),
        ))
    # 超长无断句（>120 字且无任何终止标点）：歧义，pending
    if len(text) > 120 and not any(ch in text for ch in _SENTENCE_END):
        findings.append(_mk(
            block, ISSUE_SENTENCE, "sentence_long_no_break",
            "长文本缺少句末标点，断句位置无法唯一确定，保留原文待核",
            end=min(len(text), 24),
        ))
    return findings


# ---------------------------------------------------------------------------
# 4. 公式/单位（formula_unit）
# ---------------------------------------------------------------------------
def _fullwidth_translate(text: str) -> str:
    return text.translate(_FULLWIDTH_DIGITS).translate(_FULLWIDTH_PUNCT)


def check_formula_unit(block: BlockContext) -> list[Finding]:
    findings: list[Finding] = []
    text = block.text
    # 全角数字/括号/运算符出现在数字或公式上下文：明确可归一 -> revision
    if re.search(r"[０-９]", text):
        for m in re.finditer(r"[０-９]", text):
            findings.append(_mk(
                block, ISSUE_FORMULA_UNIT, "formula_unit_fullwidth",
                "公式/数值中出现全角数字，建议归一为半角",
                start=m.start(), end=m.end(), suggested=m.group(0).translate(_FULLWIDTH_DIGITS),
            ))
    # 单位形近误写：仅在明确的易混候选上登记待核，避免"年版/图示/混凝土"等误报
    for wrong, right in _UNIT_CONFUSIONS.items():
        start = 0
        while True:
            idx = text.find(wrong, start)
            if idx < 0:
                break
            findings.append(_mk(
                block, ISSUE_FORMULA_UNIT, "formula_unit_mismatch",
                f"单位形近误写候选，疑似应为 {right}，保留原文待人工确认",
                start=idx, end=idx + len(wrong), suggested=right,
            ))
            start = idx + len(wrong)
    return findings


# ---------------------------------------------------------------------------
# 5. 表格错位（table）
# ---------------------------------------------------------------------------
def _table_rows(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", c or "-") for c in cells):
            continue
        rows.append(cells)
    return rows


def check_table(block: BlockContext) -> list[Finding]:
    if block.kind != "table_row" and "|" not in block.text:
        return []
    findings: list[Finding] = []
    rows = _table_rows(block.text)
    if len(rows) < 1:
        return findings
    widths = [len(r) for r in rows]
    # 存在 Markdown 分隔行：明确表格，缺失分隔行时建议补（revision）
    has_sep = any(re.fullmatch(r":?-{3,}:?", c or "-") for line in block.text.splitlines()
                  for c in line.strip().strip("|").split("|") if line.strip().startswith("|"))
    if len(rows) >= 2 and not has_sep:
        findings.append(_mk(
            block, ISSUE_TABLE, "table_header_row_separator",
            "表格缺表头分隔行，建议补夺回 Markdown 分隔行",
            end=min(len(block.text), 24), suggested="|---|",
        ))
    # 列数不一致：歧义（无法判断应以哪行为准）-> pending
    if len(set(widths)) > 1:
        findings.append(_mk(
            block, ISSUE_TABLE, "table_row_width_mismatch",
            f"表格各行单元格数不一致（{sorted(set(widths))}），错位归属待核",
            end=min(len(block.text), 24),
        ))
    return findings


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
def proof_block(block: BlockContext, *, seen: dict[str, tuple[str, int]] | None = None) -> list[Finding]:
    """对单块跑全部五类校对，返回发现列表（无则返回空）。"""
    out: list[Finding] = []
    out += check_typo(block)
    out += check_duplicate(block, seen=seen)
    out += check_sentence(block)
    out += check_formula_unit(block)
    out += check_table(block)
    # 排序：页码->起点->类型，便于稳定复现
    out.sort(key=lambda f: (f.page_no, f.start, f.issue_type, f.code))
    return out


def proof_blocks(blocks: list[BlockContext], *, cross_block_duplicate: bool = True) -> dict:
    """批量校对（单册/单章）。返回修订层与待核层，以及脱敏统计。"""
    seen: dict[str, tuple[str, int]] | None = {} if cross_block_duplicate else None
    revisions: list[dict] = []
    pendings: list[dict] = []
    by_type: Counter = Counter()
    by_code: Counter = Counter()
    for block in blocks:
        for finding in proof_block(block, seen=seen):
            by_type[finding.issue_type] += 1
            by_code[finding.code] += 1
            (revisions if finding.layer == "revision" else pendings).append(finding.to_dict())
    return {
        "proof_version": PROOF_VERSION,
        "revision": revisions,
        "pending": pendings,
        "stats": {
            "block_count": len(blocks),
            "revision_count": len(revisions),
            "pending_count": len(pendings),
            "by_type": dict(by_type),
            "by_code": dict(by_code),
        },
    }


def validate_finding(finding: dict) -> tuple[bool, str]:
    """校验单条发现符合契约（层/类型/码/定位/状态），不含正文路径。"""
    if finding.get("issue_type") not in ISSUE_TYPES:
        return False, "issue_type 非法"
    if finding.get("code") not in ALL_CODES:
        return False, "code 非法"
    layer = "revision" if finding.get("code") in REVISABLE_CODES else "pending"
    if finding.get("layer") != layer:
        return False, "layer 与 code 不一致"
    loc = finding.get("locator")
    if not isinstance(loc, dict) or not loc.get("page") or not loc.get("block_id"):
        return False, "locator 缺页码或块 ID"
    if finding.get("status") not in ("pending", "reviewed", "rejected"):
        return False, "status 非法"
    if len(str(finding.get("original_fragment", ""))) > 24 or len(str(finding.get("suggested_fragment", ""))) > 24:
        return False, "片段超过 24 字上限（原文保护）"
    return True, ""


__all__ = [
    "PROOF_VERSION",
    "ISSUE_TYPES",
    "REVISABLE_CODES",
    "PENDING_CODES",
    "ALL_CODES",
    "BlockContext",
    "Finding",
    "check_typo",
    "check_duplicate",
    "check_sentence",
    "check_formula_unit",
    "check_table",
    "proof_block",
    "proof_blocks",
    "validate_finding",
]
