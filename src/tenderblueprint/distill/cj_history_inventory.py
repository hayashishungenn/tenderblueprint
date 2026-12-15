"""S73 A 组仓颉蒸馏：施工参考 Markdown 来源对账与结构提取（阶段 0 支路）。

边界（2026-12-15 S73–S79 任务书）：
- 输入根为 ``D:\\tenderblueprint\\out\\私有资料库\\施工参考``（1787 份，
  1785 份转换件 + 2 份原有 MD），只读枚举本目录，排除目录页、工具、
  附件与生成物；不做 OCR、不重新解析 Office/PDF、不改原文、不下载外链。
- 源文件由本机脚本离线读取；写盘的清册只含匿名 ``source_id``、结构
  统计、行号范围与表图位置，不含真实文件名、正文或片段。真实相对
  路径仅保留在私有输出内，供同机复算对账，绝不进 Git。
- ``source_id`` 按相对路径稳定派生（``src-hist-<sha256[:12]>`` 形式的
  路径哈希前缀），内容 SHA-256 单独跟踪版本；完全重复文本按
  ``content_hash`` 只提炼一次、保留全部出处。

本模块是纯函数 + 本地文件读取集合；不联网、不调用模型、不写盘
（落盘由 ``cj_history_bundle`` 的原子发布负责）。
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .modules import normalize_text

# 与 sources.py 同步的不可信输入大小上限：先 stat 再读全文。
MAX_MD_BYTES = 64 * 1024 * 1024

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_LINK_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
# 目录/导航短块：与 library_proof 的结构性重复口径一致，标题/图注不计实质正文。
_NAV_HEADING_PREFIXES = ("目录", "附件", "工具")

STATUS_OK = "ok"
STATUS_EMPTY = "empty"
STATUS_IMAGE_ONLY = "image_only"
STATUS_TOO_LARGE = "too_large"
STATUS_READ_FAILED = "read_failed"
STATUS_EXCLUDED = "excluded"

EXCLUDE_DIRS = frozenset({"工具", "附件"})
EXCLUDE_FILES = frozenset({"目录.md"})


class CjHistoryError(RuntimeError):
    """A 组清册错误，``code`` 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def source_id_for_relpath(rel_path: str) -> str:
    """按相对路径派生稳定 source_id（同路径同 ID，与内容版本解耦）。"""
    digest = hashlib.sha256(rel_path.replace("\\", "/").encode("utf-8")).hexdigest()
    return f"src-hist-{digest[:12]}"


def content_hash_of(text: str) -> str:
    """规范化全文 SHA-256：完全重复文本只提炼一次的判据。"""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class TableSpan:
    start_line: int
    end_line: int
    rows: int

    def to_dict(self) -> dict:
        return {"start_line": self.start_line, "end_line": self.end_line, "rows": self.rows}


@dataclass
class SourceRecord:
    """单个已对账来源的结构记录（不含正文与真实文件名）。"""

    source_id: str
    rel_path: str  # 私有对账用，落盘限私有输出；对外统计禁止输出此字段
    sha256: str
    content_hash: str
    size_bytes: int
    status: str
    line_count: int
    heading_levels: dict[str, int] = field(default_factory=dict)
    headings: list[dict] = field(default_factory=list)  # {line, level, text(截断)}
    table_spans: list[TableSpan] = field(default_factory=list)
    image_lines: list[int] = field(default_factory=list)
    image_alt_count: int = 0
    text_chars: int = 0
    nonblank_lines: int = 0
    topic_hints: list[str] = field(default_factory=list)
    duplicate_of: str | None = None
    exclusion_reason: str = ""

    def to_private_dict(self) -> dict:
        """私有落盘版（含 rel_path，仅限本机私有输出）。"""
        return {
            "source_id": self.source_id,
            "rel_path": self.rel_path,
            "sha256": self.sha256,
            "content_hash": self.content_hash,
            "size_bytes": self.size_bytes,
            "status": self.status,
            "line_count": self.line_count,
            "heading_levels": dict(self.heading_levels),
            "headings": list(self.headings),
            "table_spans": [t.to_dict() for t in self.table_spans],
            "image_lines": list(self.image_lines),
            "image_alt_count": self.image_alt_count,
            "text_chars": self.text_chars,
            "nonblank_lines": self.nonblank_lines,
            "topic_hints": list(self.topic_hints),
            "duplicate_of": self.duplicate_of,
            "exclusion_reason": self.exclusion_reason,
        }

    def to_public_dict(self) -> dict:
        """脱敏版：去掉 rel_path 与标题原文，只保留结构统计。"""
        d = self.to_private_dict()
        d.pop("rel_path", None)
        d["headings"] = [
            {"line": h["line"], "level": h["level"]} for h in self.headings
        ]
        return d


# 工程任务专题提示词：仅作清册分类线索，不作能力通过依据。
_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "施工部署": ("施工部署", "施工组织", "总体部署"),
    "流水施工": ("流水", "施工段", "穿插"),
    "资源计划": ("劳动力", "机械设备", "材料计划", "资源计划"),
    "进度计划": ("进度计划", "网络图", "横道图", "工期"),
    "施工平面": ("施工平面", "平面布置", "临设", "临时设施"),
    "分部分项工艺": ("施工工艺", "操作要点", "施工方法"),
    "质量管理": ("质量保证", "质量管理", "质量控制"),
    "安全管理": ("安全保证", "安全措施", "安全管理"),
    "季节措施": ("雨季", "冬季施工", "夏季", "季节性"),
    "调试与验收": ("调试", "验收", "移交"),
    "屋面防水": ("屋面防水", "卷材防水", "防水层"),
    "脚手架": ("脚手架", "脚手板", "立杆"),
    "暖通调试": ("暖通", "空调系统调试", "风系统调试"),
}


def topic_hints_for(text: str) -> list[str]:
    """按标题与正文关键词给专题线索（计数型，不产生能力结论）。"""
    head = "\n".join(
        line for line in text.splitlines() if line.lstrip().startswith("#")
    )[:4000]
    full = head + "\n" + text[:20000]
    return [topic for topic, words in _TOPIC_KEYWORDS.items() if any(w in full for w in words)]


def _is_excluded_rel(rel_parts: tuple[str, ...], name: str) -> str | None:
    if name in EXCLUDE_FILES:
        return "目录页排除"
    if any(part in EXCLUDE_DIRS for part in rel_parts):
        return "工具/附件目录排除"
    if name.startswith("."):
        return "隐藏文件排除"
    return None


def enumerate_history_files(root: Path) -> list[tuple[Path, str]]:
    """枚举施工参考根内全部 .md（递归），返回 (绝对路径, 相对 posix 路径)。

    只枚举 ``施工参考`` 子树；目录页/工具/附件在本层不排除，由
    ``build_record`` 标 ``excluded`` 并逐项列原因（对账需要分母完整）。
    """
    root = Path(root)
    if not root.is_dir():
        raise CjHistoryError("input_root_missing", f"施工参考根不存在: {root}", {"root": str(root)})
    out: list[tuple[Path, str]] = []
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        out.append((path, rel))
    return out


def build_record(path: Path, rel_path: str, *, text: str | None = None) -> SourceRecord:
    """对单文件建结构记录。``text`` 注入时不读盘（合成测试用）。"""
    parts = tuple(Path(rel_path).parts)
    reason = _is_excluded_rel(parts[:-1], Path(rel_path).name)
    source_id = source_id_for_relpath(rel_path)
    if text is None:
        raw = Path(path).read_bytes()
        if len(raw) > MAX_MD_BYTES:
            return SourceRecord(
                source_id=source_id, rel_path=rel_path, sha256=file_sha256(raw),
                content_hash="", size_bytes=len(raw), status=STATUS_TOO_LARGE,
                line_count=0, exclusion_reason=f"超过 {MAX_MD_BYTES} 字节上限，未读全文",
            )
        text = raw.decode("utf-8", errors="replace")
        size = len(raw)
        sha = file_sha256(raw)
    else:
        raw = text.encode("utf-8")
        size = len(raw)
        sha = file_sha256(raw)

    lines = text.splitlines()
    headings: list[dict] = []
    levels: Counter = Counter()
    image_lines: list[int] = []
    alt_count = 0
    in_fence = False
    table_spans: list[TableSpan] = []
    cur_table: TableSpan | None = None
    text_chars = 0
    nonblank = 0
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            m = _HEADING_RE.match(line)
            if m:
                level = len(m.group(1))
                levels[str(level)] += 1
                headings.append({"line": idx, "level": level, "text": m.group(2)[:80]})
            for imatch in _IMAGE_RE.finditer(line):
                image_lines.append(idx)
                if imatch.group(1).strip():
                    alt_count += 1
            if _LINK_IMG_RE.search(line):
                image_lines.append(idx)
        if _TABLE_ROW_RE.match(line) and not in_fence:
            if cur_table is None:
                cur_table = TableSpan(idx, idx, 1)
            else:
                cur_table.end_line = idx
                cur_table.rows += 1
        else:
            if cur_table is not None:
                table_spans.append(cur_table)
                cur_table = None
        if stripped:
            nonblank += 1
            text_chars += len(stripped)
    if cur_table is not None:
        table_spans.append(cur_table)

    if reason:
        status = STATUS_EXCLUDED
    elif nonblank == 0 or text_chars == 0:
        status = STATUS_IMAGE_ONLY if image_lines else STATUS_EMPTY
    elif nonblank <= len(image_lines):
        status = STATUS_IMAGE_ONLY
    else:
        status = STATUS_OK

    return SourceRecord(
        source_id=source_id,
        rel_path=rel_path,
        sha256=sha,
        content_hash=content_hash_of(text),
        size_bytes=size,
        status=status,
        line_count=len(lines),
        heading_levels=dict(sorted(levels.items())),
        headings=headings,
        table_spans=table_spans,
        image_lines=image_lines,
        image_alt_count=alt_count,
        text_chars=text_chars,
        nonblank_lines=nonblank,
        topic_hints=topic_hints_for(text) if status == STATUS_OK else [],
        exclusion_reason=reason or "",
    )


def mark_duplicates(records: list[SourceRecord]) -> dict[str, int]:
    """完全重复文本只提炼一次：同 ``content_hash`` 的后续项标 ``duplicate_of``。

    返回 ``{content_hash: 总件数}`` 供覆盖统计；首件为规范件（按 rel_path 序）。
    """
    groups: dict[str, list[SourceRecord]] = {}
    for rec in sorted(records, key=lambda r: r.rel_path):
        if rec.content_hash and rec.status != STATUS_EXCLUDED:
            groups.setdefault(rec.content_hash, []).append(rec)
    counts: dict[str, int] = {}
    for chash, members in groups.items():
        counts[chash] = len(members)
        if len(members) > 1:
            canonical = members[0].source_id
            for dup in members[1:]:
                dup.duplicate_of = canonical
    return counts


def coverage_rows(records: list[SourceRecord]) -> list[dict]:
    """逐件覆盖行（私有落盘版）：状态、行号范围、表图位置齐全可回查。"""
    rows = []
    for rec in records:
        rows.append({
            "source_id": rec.source_id,
            "status": rec.status,
            "line_range": [1, rec.line_count],
            "heading_count": len(rec.headings),
            "table_count": len(rec.table_spans),
            "table_lines": [[t.start_line, t.end_line] for t in rec.table_spans],
            "image_count": len(rec.image_lines),
            "duplicate_of": rec.duplicate_of,
            "reason": rec.exclusion_reason or "",
        })
    return rows


def inventory_stats(records: list[SourceRecord]) -> dict:
    """脱敏聚合统计（可回传）：不含 rel_path、标题原文与正文。"""
    by_status = Counter(r.status for r in records)
    by_topic: Counter = Counter()
    for r in records:
        for t in r.topic_hints:
            by_topic[t] += 1
    dup_groups = sum(1 for r in records if r.duplicate_of)
    return {
        "total": len(records),
        "by_status": dict(by_status),
        "by_topic_hint": dict(by_topic),
        "duplicate_files": dup_groups,
        "unique_content": sum(1 for r in records if not r.duplicate_of and r.status != STATUS_EXCLUDED),
        "total_lines": sum(r.line_count for r in records),
        "total_bytes": sum(r.size_bytes for r in records),
        "tables": sum(len(r.table_spans) for r in records),
        "images": sum(len(r.image_lines) for r in records),
    }


__all__ = [
    "EXCLUDE_DIRS",
    "EXCLUDE_FILES",
    "MAX_MD_BYTES",
    "STATUS_EMPTY",
    "STATUS_EXCLUDED",
    "STATUS_IMAGE_ONLY",
    "STATUS_OK",
    "STATUS_READ_FAILED",
    "STATUS_TOO_LARGE",
    "CjHistoryError",
    "SourceRecord",
    "TableSpan",
    "build_record",
    "content_hash_of",
    "coverage_rows",
    "enumerate_history_files",
    "file_sha256",
    "inventory_stats",
    "mark_duplicates",
    "source_id_for_relpath",
    "topic_hints_for",
]
