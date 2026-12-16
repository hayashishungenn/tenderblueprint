"""S45 历史原文检索：版本化私有索引、中文召回、去重冲突与三种复用候选。

垂直切片（标准库 only，不联网、不启动 Ollama）：

- ``build_index`` 从只读文本语料（目录 / txt·md·json 文件 / 内联分段 /
  旧式 ``ref/material`` SQLite 只读库）构建独立版本目录
  ``<index_root>/vNNNN-<摘要>/``，内含 ``manifest.json`` 与新建
  ``index.sqlite3``；每次构建写新目录、从不覆盖旧版，也不改原件或已有库。
- 分段登记原件摘要、版本族、章标题路径、前后段、页/段号、图表关系、
  适用工法、权限与审核状态；缺上下文的段落只在预览中给检索线索。
- 检索为中文分词（二元组+三元组+短语）与专业别名扩展，先按工程范围/
  材料体系/部位/禁用条件（及撤销、权限、审核状态）过滤，再关键词召回；
  本机语义检索开关默认关闭，显式开启但无模型时返回
  ``degraded_no_model`` 并降级为关键词结果（排名融合理由落到命中记录）。
- 去重复用 ``distill/modules.py`` 的 ``compare_paragraphs`` /
  ``effective_vote_count``：完全重复合并；近似候选逐项比较数字单位、否定、
  时序、材料与条件；同一项目多版本按一个来源族计票；冲突保留双方，
  不拼第三种做法；资料新旧（``freshness``）与技术适用（``applicability``）
  分开记录，代表选取不按新旧优先。
- 复用候选严格使用 ``contracts.REUSE_CANDIDATE_KINDS``
  （``verbatim``/``variable``/``reference``）：变量绑定本次事实号与具体
  文本范围（出现次序或字符区间），不得全局替换同值数字；原文保留模式下
  任何字句改动一律改标为改写/参考。
- 预览按章组织；公开模式只保留合成内容；原件断开后可按
  摘要核验与撤销清单从已存分段重建新版本（``rebuild_index``）。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import math
import re
import sqlite3
import unicodedata
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..contracts import FORMAT_VERSIONS, REUSE_CANDIDATE_KINDS, REVIEW_STATUSES, stable_id
from .catalog_coverage import UNIT_DEFS
from .modules import compare_paragraphs, effective_vote_count, scan_residuals, text_hash

TOKENIZER_VERSION = "cjk-bigram-trigram-phrase+alias-v1"
INDEX_DB_NAME = "index.sqlite3"
MANIFEST_NAME = "manifest.json"
PERMISSIONS = ("private", "internal", "public")
# 代表选取的审核秩：不按新旧，只按审核状态与分数（新旧与适用分开）。
_REVIEW_RANK = {"verified": 0, "pending_review": 1, "unreviewed": 2, "rejected": 3, "expired": 3}

# 专业别名组：组内任一词在文本中出现时，索引与查询两侧都补齐全组分词。
ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("混凝土", "商混", "砼"),
    ("冬期施工", "冬季施工", "冬施"),
    ("雨季施工", "雨期施工", "雨施"),
    ("防汛", "防洪", "汛期"),
    ("给排水", "给水排水"),
    ("暖通", "暖通空调", "hvac"),
    ("电气", "建筑电气"),
    ("弱电", "智能化"),
    ("钢结构", "钢构"),
    ("土方", "土方工程", "土石方"),
    ("砌体", "砌筑", "砖砌体"),
    ("屋面防水", "屋面", "防水"),
    ("防水卷材", "卷材防水"),
    ("涂膜防水", "涂料防水"),
    ("成品保护", "成品保护措施"),
    ("扬尘治理", "扬尘", "防尘降尘", "降尘"),
    ("绿色施工", "绿色工地", "绿色环保"),
    ("安全文明", "文明施工"),
    ("质量通病", "通病防治"),
    ("样板管理", "样板引路"),
    ("应急组织", "应急预案", "应急处置"),
    ("防台风", "抗台风"),
    ("防寒防冻", "防寒", "防冻"),
    ("防暑降温", "防暑", "降温"),
    ("防疫", "疫情防控"),
    ("幕墙", "建筑幕墙"),
    ("吊顶", "天花吊顶"),
    ("地坪", "地面工程"),
    ("装修改造", "装修改造", "装饰改造"),
    ("进度保障", "进度计划", "进度控制"),
    ("资源计划", "资源配置"),
    ("阶段平面", "施工平面", "平面布置"),
    ("专业交接", "工序交接"),
    ("移交保修", "竣工移交"),
    ("区段流水", "流水施工", "流水段"),
    ("总体部署", "施工部署"),
    ("施工准备", "开工准备"),
    ("作业风险", "风险识别", "危险源"),
    ("质量计划", "质量管理计划"),
    ("环境保护", "环保措施"),
    ("消防", "消防工程"),
    ("钢筋", "钢筋工程"),
    ("模板", "模板工程"),
    ("隔墙", "隔墙工程"),
    ("幕墙工程", "玻璃幕墙"),
    ("劳动力", "劳务人员"),
    ("机械设备", "施工机械"),
    ("临时用水", "施工用水"),
    ("临时用电", "施工用电"),
    ("深基坑", "基坑工程"),
    ("高支模", "高大模板"),
    ("脚手架", "外脚手架"),
    ("塔吊", "塔式起重机"),
    ("施工升降机", "人货梯"),
    ("防水", "防水工程"),
    ("保温", "保温工程"),
    ("门窗", "门窗工程"),
    ("管道", "管道工程"),
    ("通风", "通风工程"),
    ("电缆", "电缆敷设"),
)

_SEGMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
_CJK_RE = re.compile(r"[一-鿿]+")
_ALNUM_RE = re.compile(r"[a-z0-9]+")
_NEGATED_USE_RE = re.compile(r"(?:禁用|禁止采用|禁止使用|不得使用|不得采用|严禁使用)([^\s，。；、,.;:：]+)")
_HEADING_NUM_RE = re.compile(r"^第[一二三四五六七八九十百千\d]+章\s*(.*)$")
_SECTION_NUM_RE = re.compile(r"^第[一二三四五六七八九十百千\d]+节\s*(.*)$")

CATEGORIES42: tuple[str, ...] = tuple(name for _cat, name, _groups in UNIT_DEFS)


class RetrievalError(RuntimeError):
    """检索错误，``code`` 为稳定机器码。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()]


def _first(d: dict, *keys: str, default=None):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return default


# ---------------- 分词与别名 ----------------

def _normalize_words(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)).lower()


_MATERIAL_HINTS = (
    "卷材", "涂膜", "涂料", "保温板", "砌体", "混凝土", "钢结构", "幕墙",
    "电缆", "风管", "管道", "桥架", "钢筋", "石材", "瓷砖",
)


def _term_negated(text: str, term: str) -> bool:
    """同一分句内、词前出现禁用词才算否定提及，避免合规段被整段过滤。"""
    position = text.find(term)
    if position < 0:
        return False
    boundary = max(
        text.rfind(mark, 0, position) for mark in ("，", ",", "。", "；", ";", "\n")
    )
    before = text[boundary + 1:position]
    return any(marker in before for marker in ("禁止", "严禁", "不得", "不应", "不允许", "不能", "不可", "禁用"))


def _base_tokens(text: str) -> set[str]:
    """CJK 二元组+三元组+短语与字母数字整词（标准库实现）。"""
    norm = _normalize_words(text)
    tokens: set[str] = set()
    for chunk in _CJK_RE.findall(norm):
        if len(chunk) == 1:
            tokens.add(chunk)
            continue
        if len(chunk) <= 16:
            tokens.add(chunk)
        for i in range(len(chunk) - 1):
            tokens.add(chunk[i : i + 2])
        if len(chunk) >= 3:
            for i in range(len(chunk) - 2):
                tokens.add(chunk[i : i + 3])
    for chunk in _ALNUM_RE.findall(norm):
        if len(chunk) >= 2:
            tokens.add(chunk)
        elif chunk:
            tokens.add(chunk)
    return tokens


def find_alias_hits(text: str) -> list[dict]:
    """文本命中的专业别名组（alias 为文本实际出现词，canonical 为组首词）。"""
    norm = _normalize_words(text)
    hits: list[dict] = []
    for group in ALIAS_GROUPS:
        for alias in group:
            if alias.lower() in norm and len(alias) >= 2:
                hits.append({"alias": alias, "canonical": group[0]})
    return hits


def tokenize(text: str, *, expand_aliases: bool = True) -> list[str]:
    """索引/查询共用分词；别名扩展两侧对称，保证简称与全称互召回。"""
    tokens = _base_tokens(text or "")
    if expand_aliases:
        for hit in find_alias_hits(text or ""):
            group = next(g for g in ALIAS_GROUPS if g[0] == hit["canonical"])
            for term in group:
                tokens.update(_base_tokens(term))
                tokens.add(term.lower())
    return sorted(tokens)


def _token_weight(token: str) -> int:
    if re.fullmatch(r"[a-z0-9]+", token):
        return 3 if len(token) >= 3 else 1
    if len(token) >= 3:
        return 3
    if len(token) == 2:
        return 2
    return 1


# ---------------- 分段登记 ----------------

def _normalize_segment(raw: dict, *, default_source_id: str, default_family: str,
                       default_digest: str, default_synthetic: bool,
                       default_chapter: list[str] | None = None,
                       fallback_no: int = 0) -> dict:
    if not isinstance(raw, dict):
        raise RetrievalError("segment_invalid", f"分段必须是对象: {raw!r}")
    text = str(_first(raw, "text", "body", "content", "paragraph", default="") or "").strip()
    if not text:
        raise RetrievalError("segment_text_missing", "分段缺少非空 text")
    review = str(_first(raw, "review_status", "review", default="unreviewed") or "unreviewed")
    if isinstance(raw.get("review"), dict):
        review = str(raw["review"].get("status") or "unreviewed")
    if review not in REVIEW_STATUSES:
        review = "unreviewed"
    permission = str(_first(raw, "permission", "sensitivity", "visibility", default="private") or "private")
    if permission not in PERMISSIONS:
        raise RetrievalError("segment_permission_invalid", f"未知权限: {permission!r}", {"permission": permission})
    source_id = str(_first(raw, "source_id", "source", default=default_source_id) or default_source_id)
    family = str(_first(raw, "family", "source_family", default=default_family) or default_family)
    chapter = _as_str_list(_first(raw, "chapter_path", "chapter_titles", "chapters", default=None))
    if not chapter and default_chapter:
        chapter = list(default_chapter)
    if not chapter:
        title0 = str(_first(raw, "title", "heading", default="") or "").strip()
        if title0:
            chapter = [title0]
    page = _first(raw, "page", "page_no")
    para = _first(raw, "paragraph_no", "para_no", "paragraph", "segment_no", default=fallback_no)
    try:
        page_i = int(page) if page is not None else None
    except (TypeError, ValueError):
        page_i = None
    try:
        para_i = int(para) if para is not None else fallback_no
    except (TypeError, ValueError):
        para_i = fallback_no
    scope = _first(raw, "scope", "engineering_scope", default="")
    material = _first(raw, "material_system", "material", default="")
    part = _first(raw, "part", "location", default="")
    published = _first(raw, "published_at", "published_year", "year")
    seg: dict = {
        "segment_id": "",
        "source_id": source_id,
        "family": family,
        "project_id": str(_first(raw, "project_id", default="") or ""),
        "title": str(_first(raw, "title", "heading", default="") or ""),
        "chapter_path": chapter,
        "text": text,
        "text_hash": text_hash(text),
        "source_digest": str(_first(raw, "source_digest", "digest", default=default_digest) or default_digest),
        "source_version": str(_first(raw, "source_version", "version", default="") or ""),
        "published_at": str(published) if published is not None else "",
        "page": page_i,
        "paragraph_no": para_i,
        "prev_segment_id": "",
        "next_segment_id": "",
        "figure_refs": _as_str_list(_first(raw, "figure_refs", "figures", "chart_refs", "figure_relations")),
        "applicable_methods": _as_str_list(_first(raw, "applicable_methods", "methods", default=default_raw_methods(raw))),
        "scope": "、".join(_as_str_list(scope)),
        "material_system": "、".join(_as_str_list(material)),
        "part": "、".join(_as_str_list(part)),
        "forbidden": _as_str_list(_first(raw, "forbidden", "forbidden_terms", "disabled_materials")),
        "permission": permission,
        "review_status": review,
        "synthetic": bool(raw.get("synthetic", default_synthetic)),
    }
    explicit = str(raw.get("segment_id") or "").strip()
    if explicit:
        if not _SEGMENT_ID_RE.match(explicit):
            raise RetrievalError("segment_id_invalid", f"segment_id 不合法: {explicit!r}")
        seg["segment_id"] = explicit
    else:
        seg["segment_id"] = stable_id("seg", source_id, str(page_i if page_i is not None else ""), str(para_i), seg["text_hash"][:16])
    return seg


def default_raw_methods(raw: dict) -> list[str]:
    return _as_str_list(raw.get("工法"))


def has_context(segment: dict) -> tuple[bool, list[str]]:
    missing: list[str] = []
    chapter = segment.get("chapter_path")
    if not isinstance(chapter, (list, tuple)) or not any(isinstance(s, str) and s.strip() for s in chapter):
        missing.append("chapter_path")
    if not any(type(n) is int and n > 0 for n in (segment.get("page"), segment.get("paragraph_no"))):
        missing.append("page_or_paragraph_no")
    for field in ("source_id", "source_digest"):
        if not str(segment.get(field) or "").strip():
            missing.append(field)
    return (not missing), missing


def _expand_documents(items: list, *, default_source_id: str, default_family: str,
                      default_digest: str, default_synthetic: bool) -> list[dict]:
    segments: list[dict] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise RetrievalError("corpus_invalid", f"语料条目必须是对象: {item!r}")
        doc_meta_synthetic = bool(item.get("synthetic", default_synthetic))
        paragraphs = item.get("paragraphs")
        if isinstance(paragraphs, list) and paragraphs and not str(item.get("text") or "").strip():
            doc_chapter = _as_str_list(_first(item, "chapter_path", "chapters"))
            for pno, para in enumerate(paragraphs, 1):
                if isinstance(para, dict):
                    merged = {k: v for k, v in item.items() if k not in ("paragraphs", "text")}
                    merged.update(para)
                    merged.setdefault("paragraph_no", pno)
                    segments.append(_normalize_segment(
                        merged, default_source_id=default_source_id, default_family=default_family,
                        default_digest=default_digest, default_synthetic=doc_meta_synthetic, fallback_no=pno))
                else:
                    merged = {k: v for k, v in item.items() if k not in ("paragraphs",)}
                    merged["text"] = str(para)
                    merged["paragraph_no"] = pno
                    segments.append(_normalize_segment(
                        merged, default_source_id=default_source_id, default_family=default_family,
                        default_digest=default_digest, default_synthetic=doc_meta_synthetic,
                        default_chapter=doc_chapter or None, fallback_no=pno))
            continue
        text = str(_first(item, "text", "body", "content", default="") or "")
        if "\n\n" in text and isinstance(item.get("paragraphs"), list):
            continue
        segments.append(_normalize_segment(
            item, default_source_id=default_source_id, default_family=default_family,
            default_digest=default_digest, default_synthetic=doc_meta_synthetic, fallback_no=idx + 1))
    return segments


def _parse_text_bytes(data: bytes, *, label: str, stem: str) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    digest = _sha256_bytes(data)
    synthetic = ("synthetic" in label.lower()) or ("合成" in label)
    family = stem
    segments: list[dict] = []
    chapter: list[str] = []
    buf: list[str] = []
    para_no = 0

    def flush() -> None:
        nonlocal buf, para_no
        joined = " ".join(s.strip() for s in buf if s.strip()).strip()
        buf = []
        if not joined:
            return
        para_no += 1
        segments.append(_normalize_segment(
            {"text": joined, "paragraph_no": para_no, "chapter_path": list(chapter)},
            default_source_id=stable_id("src", label), default_family=family,
            default_digest=digest, default_synthetic=synthetic, fallback_no=para_no))

    for line in text.splitlines():
        stripped = line.strip()
        heading: tuple[int, str] | None = None
        m_hash = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        m_ch = _HEADING_NUM_RE.match(stripped)
        m_sec = _SECTION_NUM_RE.match(stripped)
        if m_hash:
            heading = (len(m_hash.group(1)), m_hash.group(2).strip())
        elif m_ch and len(stripped) <= 60:
            heading = (1, stripped)
        elif m_sec and len(stripped) <= 60:
            heading = (2, stripped)
        if heading:
            flush()
            level, title = heading
            chapter = chapter[: level - 1] + [title]
            continue
        if not stripped:
            flush()
            continue
        buf.append(stripped)
    flush()
    return segments


def _parse_json_bytes(data: bytes, *, label: str, stem: str) -> list[dict]:
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RetrievalError("corpus_invalid", f"语料 JSON 不可读: {label}: {exc}") from exc
    digest = _sha256_bytes(data)
    synthetic = ("synthetic" in label.lower()) or ("合成" in label)
    items: list | None = None
    if isinstance(doc, list):
        items = doc
    elif isinstance(doc, dict) and isinstance(doc.get("segments"), list):
        items = doc["segments"]
    elif isinstance(doc, dict) and isinstance(doc.get("documents"), list):
        items = doc["documents"]
    elif isinstance(doc, dict):
        items = [doc]
    if items is None:
        raise RetrievalError("corpus_invalid", f"语料 JSON 结构不支持: {label}")
    # 文档条目（带 paragraphs）按条目展开；分段条目直接登记。
    result: list[dict] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("paragraphs"), list):
            src = str(_first(item, "source_id", "source", default=stable_id("src", label, stem)) or stable_id("src", label, stem))
            fam = str(_first(item, "family", "source_family", default=stem) or stem)
            result.extend(_expand_documents([item], default_source_id=src, default_family=fam,
                                            default_digest=digest, default_synthetic=synthetic))
        elif isinstance(item, dict):
            result.append(_normalize_segment(
                item, default_source_id=stable_id("src", label, stem), default_family=stem,
                default_digest=str(_first(item, "source_digest", default=digest) or digest),
                default_synthetic=synthetic))
        else:
            raise RetrievalError("corpus_invalid", f"语料条目必须是对象: {item!r}")
    return result


def _parse_legacy_sqlite(path: Path) -> list[dict]:
    """旧 ``ref/material`` 库只读（mode=ro）；条目出处按 private_modules 规则定位。"""
    digest = _sha256_bytes(path.read_bytes())
    uri = path.resolve().as_uri() + "?mode=ro"
    segments: list[dict] = []
    try:
        con = sqlite3.connect(uri, uri=True)
        try:
            con.execute("PRAGMA trusted_schema=OFF")
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"ref", "material"} <= tables:
                raise RetrievalError("corpus_unsupported", f"旧 SQLite 缺 ref/material 表: {path.name}")
            rows = con.execute(
                "SELECT r.origin, r.refid, r.source, r.loc, r.k, m.body FROM ref AS r "
                "LEFT JOIN material AS m ON m.k = r.k ORDER BY r.refid"
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise RetrievalError("corpus_unsupported", f"旧 SQLite 不可读: {exc}") from exc
    for idx, (_origin, refid, source, loc, _k, body) in enumerate(rows, 1):
        if not isinstance(body, str) or not body.strip():
            continue
        segments.append(_normalize_segment(
            {"text": body.strip(), "source_id": str(refid), "family": str(source or "legacy"),
             "chapter_path": [str(_origin or ""), str(source or "")], "paragraph_no": idx,
             "title": str(loc or "")},
            default_source_id=str(refid), default_family=str(source or "legacy"),
            default_digest=digest, default_synthetic=False, fallback_no=idx))
    return segments


def _collect_file_segments(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md", ".markdown"):
        return _parse_text_bytes(path.read_bytes(), label=path.name, stem=path.stem)
    if suffix == ".json":
        return _parse_json_bytes(path.read_bytes(), label=path.name, stem=path.stem)
    if suffix in (".sqlite3", ".db", ".sqlite"):
        return _parse_legacy_sqlite(path)
    raise RetrievalError("corpus_unsupported", f"不支持的语料格式: {path.name}")


def _segments_from_sources(sources) -> list[dict]:
    segments: list[dict] = []
    if isinstance(sources, (str, Path)):
        root = Path(sources).expanduser()
        if root.is_dir():
            files = sorted(
                p for p in root.rglob("*")
                if p.is_file() and not p.name.startswith(".")
                and p.suffix.lower() in (".txt", ".md", ".markdown", ".json", ".sqlite3", ".db", ".sqlite")
                and ".git" not in p.parts
            )
            if not files:
                raise RetrievalError("corpus_empty", f"语料目录无可读文本文件: {root}")
            for f in files:
                segments.extend(_collect_file_segments(f))
        elif root.is_file():
            segments.extend(_collect_file_segments(root))
        else:
            raise RetrievalError("corpus_missing", f"语料路径不存在: {root}")
    elif isinstance(sources, list):
        # 内联：逐项深拷贝规范化，绝不回写调用方字典。
        for item in sources:
            if not isinstance(item, dict):
                raise RetrievalError("corpus_invalid", f"内联语料必须是对象: {item!r}")
            segments.extend(_expand_documents(
                [dict(item)], default_source_id=str(_first(item, "source_id", default="inline") or "inline"),
                default_family=str(_first(item, "family", "source_family", default="inline") or "inline"),
                default_digest=_sha256_text(str(_first(item, "text", default="") or "")),
                default_synthetic=bool(item.get("synthetic", False))))
    elif isinstance(sources, dict):
        segments.extend(_segments_from_sources([sources]))
    else:
        raise RetrievalError("corpus_invalid", f"不支持的语料输入类型: {type(sources).__name__}")
    if not segments:
        raise RetrievalError("corpus_empty", "语料中没有可用分段")
    # 唯一性与前后段链接（按来源出现序）。
    seen: set[str] = set()
    for seg in segments:
        if seg["segment_id"] in seen:
            raise RetrievalError("segment_duplicate", f"分段 id 重复: {seg['segment_id']}", {"segment_id": seg["segment_id"]})
        seen.add(seg["segment_id"])
    by_source: dict[str, list[dict]] = {}
    for seg in segments:
        by_source.setdefault(seg["source_id"], []).append(seg)
    for group in by_source.values():
        for i, seg in enumerate(group):
            seg["prev_segment_id"] = group[i - 1]["segment_id"] if i > 0 else ""
            seg["next_segment_id"] = group[i + 1]["segment_id"] if i + 1 < len(group) else ""
    return segments


# ---------------- 版本化构建 ----------------

def _next_version_name(index_root: Path, input_digest: str) -> str:
    nums = []
    if index_root.is_dir():
        for child in index_root.iterdir():
            m = re.match(r"^v(\d+)-", child.name)
            if m and (child / "manifest.json").is_file():
                nums.append(int(m.group(1)))
    n = (max(nums) + 1) if nums else 1
    while (index_root / f"v{n:04d}-{input_digest[:8]}").exists():
        n += 1
    return f"v{n:04d}-{input_digest[:8]}"


def _write_sqlite(db_path: Path, segments: list[dict], token_rows: list[tuple[str, str]]) -> None:
    con = sqlite3.connect(str(db_path))
    try:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("CREATE TABLE segments (segment_id TEXT PRIMARY KEY, source_id TEXT, family TEXT, "
                    "project_id TEXT, title TEXT, chapter_path TEXT, text TEXT, text_hash TEXT, "
                    "source_digest TEXT, source_version TEXT, published_at TEXT, page INTEGER, "
                    "paragraph_no INTEGER, prev_segment_id TEXT, next_segment_id TEXT, figure_refs TEXT, "
                    "applicable_methods TEXT, scope TEXT, material_system TEXT, part TEXT, forbidden TEXT, "
                    "permission TEXT, review_status TEXT, synthetic INTEGER)")
        con.execute("CREATE TABLE tokens (segment_id TEXT, token TEXT, PRIMARY KEY (segment_id, token))")
        con.execute("CREATE INDEX idx_tokens_token ON tokens(token)")
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        for seg in segments:
            con.execute(
                "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (seg["segment_id"], seg["source_id"], seg["family"], seg["project_id"], seg["title"],
                 json.dumps(seg["chapter_path"], ensure_ascii=False), seg["text"], seg["text_hash"],
                 seg["source_digest"], seg["source_version"], seg["published_at"], seg["page"],
                 seg["paragraph_no"], seg["prev_segment_id"], seg["next_segment_id"],
                 json.dumps(seg["figure_refs"], ensure_ascii=False),
                 json.dumps(seg["applicable_methods"], ensure_ascii=False), seg["scope"],
                 seg["material_system"], seg["part"], json.dumps(seg["forbidden"], ensure_ascii=False),
                 seg["permission"], seg["review_status"], 1 if seg["synthetic"] else 0))
        con.executemany("INSERT OR IGNORE INTO tokens VALUES (?,?)", token_rows)
        con.commit()
    finally:
        con.close()


def _build_from_segments(segments: list[dict], index_root: Path | str, *,
                         parent_index_version: str = "", revoked_applied=(),
                         extra_meta: dict | None = None) -> dict:
    root = Path(index_root).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    for seg in segments:
        if seg["segment_id"] in seen:
            raise RetrievalError("segment_duplicate", f"分段 id 重复: {seg['segment_id']}")
        seen.add(seg["segment_id"])
    payload = "\x1f".join(
        f"{s['segment_id']}\x1e{s['text_hash']}\x1e{s['source_digest']}" for s in
        sorted(segments, key=lambda s: s["segment_id"]))
    input_digest = _sha256_text(payload + f"\x1fparent={parent_index_version}")
    token_rows: list[tuple[str, str]] = []
    for seg in segments:
        for tok in tokenize(seg["text"]):
            token_rows.append((seg["segment_id"], tok))
        if seg.get("title"):
            for tok in tokenize(seg["title"]):
                token_rows.append((seg["segment_id"], tok))
    sources_map: dict[str, dict] = {}
    for seg in segments:
        entry = sources_map.setdefault(seg["source_id"], {
            "source_id": seg["source_id"], "source_digest": seg["source_digest"],
            "family": seg["family"], "label": seg["source_id"],
            "segment_count": 0, "synthetic": bool(seg["synthetic"]),
        })
        entry["segment_count"] += 1
        entry["synthetic"] = bool(entry["synthetic"] or seg["synthetic"])
    manifest = {
        "format": "tenderblueprint-retrieval-index",
        "format_version": FORMAT_VERSIONS["retrieval_index"],
        "tokenizer": TOKENIZER_VERSION,
        "built_at": _utc_now(),
        "input_digest": input_digest,
        "parent_index_version": parent_index_version,
        "revoked_applied": sorted(revoked_applied),
        "source_count": len(sources_map),
        "segment_count": len(segments),
        "token_count": len(set(token_rows)),
        "family_count": len({s["family"] for s in segments}),
        "sources": sorted(sources_map.values(), key=lambda s: s["source_id"]),
        "counts": {
            "by_review_status": dict(Counter(s["review_status"] for s in segments)),
            "by_permission": dict(Counter(s["permission"] for s in segments)),
            "by_family": dict(Counter(s["family"] for s in segments)),
        },
        "semantic_default": "off",
    }
    if extra_meta:
        manifest.update(extra_meta)
    for _attempt in range(20):
        version_name = _next_version_name(root, input_digest)
        manifest["index_version"] = version_name
        tmp_dir = root / f".tmp-{uuid.uuid4().hex[:16]}"
        tmp_dir.mkdir(parents=True)
        try:
            _write_sqlite(tmp_dir / INDEX_DB_NAME, segments, token_rows)
            (tmp_dir / MANIFEST_NAME).write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            target = root / version_name
            if target.exists():
                continue
            tmp_dir.rename(target)
            result = dict(manifest)
            result["index_dir"] = str(target)
            return result
        finally:
            if tmp_dir.exists():
                import shutil
                shutil.rmtree(tmp_dir, ignore_errors=True)
    raise RetrievalError("index_version_conflict", "无法分配新的索引版本目录（旧版本从不覆盖）")


def build_index(sources, index_root: Path | str) -> dict:
    """从只读语料构建新版本索引并返回 manifest（副本含 ``index_dir``）。

    ``sources`` 为目录、单个文本/JSON/旧 SQLite 文件、内联分段列表或字典。
    原件只读打开；新 SQLite 只写在全新版本目录中，已有版本永不覆盖。
    """
    segments = _segments_from_sources(sources)
    return _build_from_segments(segments, Path(index_root).expanduser())


def list_versions(index_root: Path | str) -> list[dict]:
    root = Path(index_root).expanduser()
    if not root.is_dir():
        return []
    out: list[dict] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        manifest_path = child / MANIFEST_NAME
        if child.is_dir() and re.match(r"^v\d+-", child.name) and manifest_path.is_file():
            try:
                doc = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if isinstance(doc, dict):
                out.append({**doc, "index_dir": str(child)})
    return out


def load_manifest(version_dir: Path | str) -> dict:
    path = Path(version_dir).expanduser() / MANIFEST_NAME
    if not path.is_file():
        raise RetrievalError("index_missing", f"索引 manifest 不存在: {path}")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RetrievalError("index_invalid", f"索引 manifest 不可读: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("format") != "tenderblueprint-retrieval-index":
        raise RetrievalError("index_invalid", "索引 manifest 格式不符")
    if doc.get("format_version") != FORMAT_VERSIONS["retrieval_index"]:
        raise RetrievalError("index_version_unsupported", f"索引版本不受支持: {doc.get('format_version')!r}")
    return doc


def normalize_revoked(revocations) -> set[str]:
    """撤销输入归一：id 集合 / 列表 / 撤销清单路径或字典（兼容 package 格式）。"""
    if revocations is None:
        return set()
    if isinstance(revocations, (str, Path)):
        p = Path(revocations).expanduser()
        if p.is_file():
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                raise RetrievalError("revocation_invalid", f"撤销清单不可读: {exc}") from exc
            return normalize_revoked(doc)
        return {str(revocations)} if str(revocations).strip() else set()
    if isinstance(revocations, dict):
        out: set[str] = set()
        for key in ("revocations", "revoked_sources", "revoked"):
            raw = revocations.get(key)
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict):
                        for idkey in ("source_id", "module_id", "family", "segment_id", "id"):
                            if item.get(idkey):
                                out.add(str(item[idkey]))
                                break
                    elif str(item).strip():
                        out.add(str(item).strip())
        return out
    if isinstance(revocations, (list, tuple, set)):
        return {str(v).strip() for v in revocations if str(v).strip()}
    return set()


def _is_revoked(segment: dict, revoked: set[str]) -> bool:
    return bool(revoked & {segment.get("source_id", ""), segment.get("family", ""), segment.get("segment_id", "")})


def _decode_segment_row(row) -> dict:
    keys = ["segment_id", "source_id", "family", "project_id", "title", "chapter_path", "text",
            "text_hash", "source_digest", "source_version", "published_at", "page", "paragraph_no",
            "prev_segment_id", "next_segment_id", "figure_refs", "applicable_methods", "scope",
            "material_system", "part", "forbidden", "permission", "review_status", "synthetic"]
    seg = dict(zip(keys, row))
    for k in ("chapter_path", "figure_refs", "applicable_methods", "forbidden"):
        try:
            seg[k] = json.loads(seg[k] or "[]")
        except json.JSONDecodeError:
            seg[k] = []
    seg["synthetic"] = bool(seg["synthetic"])
    return seg


# ---------------- 去重与冲突 ----------------

def _hit_sort_key(seg: dict, score: float) -> tuple:
    return (_REVIEW_RANK.get(seg.get("review_status", "unreviewed"), 2), -score, seg.get("segment_id", ""))


def _extended_differences(left: dict, right: dict) -> tuple[dict, list[str]]:
    cmp_result = compare_paragraphs(left.get("text", ""), right.get("text", ""))
    diffs: dict = dict(cmp_result["differences"])
    reasons: list[str] = list(cmp_result["reasons"])
    if left.get("material_system") and right.get("material_system") and left["material_system"] != right["material_system"]:
        diffs["material"] = True
        reasons.append("材料体系不同，禁止合并，须逐项比较后定夺")
    else:
        diffs.setdefault("material", False)
    cond_diff = (
        (left.get("scope") and right.get("scope") and left["scope"] != right["scope"])
        or (left.get("part") and right.get("part") and left["part"] != right["part"])
        or set(left.get("applicable_methods") or []) != set(right.get("applicable_methods") or [])
        or set(left.get("forbidden") or []) != set(right.get("forbidden") or [])
    )
    diffs["conditions"] = bool(cond_diff)
    if cond_diff:
        reasons.append("适用条件不同，禁止合并，须逐项比较后定夺")
    version_diff = bool(
        (left.get("source_version") and right.get("source_version")
         and left["source_version"] != right["source_version"])
        or (left.get("published_at") and right.get("published_at")
            and left["published_at"] != right["published_at"]))
    diffs["version"] = version_diff
    return diffs, reasons


def dedupe_hits(hits: list[dict]) -> dict:
    """完全重复合并、近似冲突保留双方；同项目多版本按一个来源族计票。

    返回 ``{hits, conflicts, family_count, raw_count}``。合并只选代表，
    被合并项的 id/族保留在代表的 ``merged_segment_ids`` /
    ``provenance_families`` 中；冲突无第三种拼接正文。
    """
    if not hits:
        return {"hits": [], "conflicts": [], "family_count": 0, "raw_count": 0}
    # 1) 完全重复（规范化哈希相同）：整组只留审核秩最高、分数最高者。
    by_hash: dict[str, list[dict]] = {}
    for hit in hits:
        by_hash.setdefault(hit.get("text_hash") or text_hash(hit.get("text", "")), []).append(hit)
    representatives: list[dict] = []
    for group in by_hash.values():
        ordered = sorted(group, key=lambda h: _hit_sort_key(h, float(h.get("score") or 0)))
        rep = dict(ordered[0])
        if len(ordered) > 1:
            rep["merged_segment_ids"] = [h["segment_id"] for h in ordered]
            rep["provenance_families"] = sorted({h.get("family", "") for h in ordered if h.get("family")})
            rep["provenance_segment_ids"] = [h["segment_id"] for h in ordered]
            rep["duplicate_kind"] = "exact"
            rep["representative_reason"] = "规范化全文哈希相同，完全重复只保留一代表（按审核状态与分数，非新旧）"
        else:
            rep.setdefault("merged_segment_ids", [rep["segment_id"]])
            rep.setdefault("provenance_families", [rep.get("family", "")] if rep.get("family") else [])
            rep.setdefault("duplicate_kind", "single")
        representatives.append(rep)
    # 2) 代表间近似候选：compare 任一差异 → 冲突保留双方；无差异且达阈值 → 合并。
    parent = list(range(len(representatives)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    conflicts: list[dict] = []
    merged_away: set[int] = set()
    pair_info: dict[tuple[int, int], dict] = {}
    for i in range(len(representatives)):
        for j in range(i + 1, len(representatives)):
            # R2.2.8：传递合并时跳过已被淘汰下标，不得再与其比对/合并
            # （旧实现会把已淘汰代表的 id 再迁移进胜者造成重复归属）。
            if i in merged_away or j in merged_away:
                continue
            left, right = representatives[i], representatives[j]
            cmp_result = compare_paragraphs(left.get("text", ""), right.get("text", ""))
            if cmp_result["exact_equal"]:
                continue
            diffs, reasons = _extended_differences(left, right)  # type: ignore[arg-type]
            risky = any(diffs.values())
            pair_info[(i, j)] = {
                "similarity": cmp_result["similarity"], "differences": diffs, "reasons": reasons,
                "merge_allowed": False,
            }
            if cmp_result["similarity"] < 0.8 and not risky:
                continue
            if not risky and cmp_result["merge_allowed"]:
                # 无风险达成阈：并入分数较低的一方（保留双方 id）。
                loser, winner = (j, i) if _hit_sort_key(left, float(left.get("score") or 0)) <= _hit_sort_key(right, float(right.get("score") or 0)) else (i, j)
                rep, other = (representatives[winner], representatives[loser])
                rep["merged_segment_ids"] = sorted(set(rep.get("merged_segment_ids", [])) | set(other.get("merged_segment_ids", [])))
                rep["provenance_families"] = sorted(set(rep.get("provenance_families", [])) | set(other.get("provenance_families", [])))
                rep["provenance_segment_ids"] = sorted(set(rep.get("provenance_segment_ids", rep.get("merged_segment_ids", []))) | set(other.get("provenance_segment_ids", other.get("merged_segment_ids", []))))
                rep["duplicate_kind"] = "near_mergeable"
                merged_away.add(loser)
                union(i, j)
            elif risky and cmp_result["similarity"] >= 0.8:
                union(i, j)
    kept = [rep for idx, rep in enumerate(representatives) if idx not in merged_away]
    index_of = {rep["segment_id"]: rep for rep in kept}
    groups: dict[int, list[str]] = {}
    for (i, j), info in pair_info.items():
        ri, rj = representatives[i], representatives[j]
        if ri["segment_id"] not in index_of or rj["segment_id"] not in index_of:
            continue
        if info["similarity"] >= 0.8 and any(info["differences"].values()):
            root_i = find(i)
            groups.setdefault(root_i, [])
            for sid in (ri["segment_id"], rj["segment_id"]):
                if sid not in groups[root_i]:
                    groups[root_i].append(sid)
    group_counter = 0
    for sids in groups.values():
        group_counter += 1
        gid = f"conflict-{group_counter:02d}"
        pairs = []
        for a in range(len(sids)):
            for b in range(a + 1, len(sids)):
                left, right = index_of[sids[a]], index_of[sids[b]]
                diffs, reasons = _extended_differences(left, right)  # type: ignore[arg-type]
                pairs.append({"segment_ids": [sids[a], sids[b]], "differences": diffs, "reasons": reasons})
        conflicts.append({"group_id": gid, "segment_ids": sids, "pairs": pairs,
                          "disposition": "retain_both_no_splice"})
        for sid in sids:
            index_of[sid]["conflict_group_id"] = gid
    # 同一来源族多版本只计一票；完全重复跨多族时按 provenance 族并集计数
    # （effective_vote_count 语义作用于全部出处，而非仅代表段）。
    provenance_items: list[dict] = []
    for h in kept:
        fams = h.get("provenance_families") or ([h.get("family", "")] if h.get("family") else [])
        for fam in fams:
            provenance_items.append({"family": fam, "source_id": h.get("source_id", "")})
    effective = effective_vote_count(provenance_items)
    families = {str(i["family"]) for i in provenance_items if i.get("family")}
    return {"hits": kept, "conflicts": conflicts, "family_count": effective,
            "family_ids": sorted(families), "raw_count": len(hits)}


# ---------------- 索引与检索 ----------------

def _rrf_fuse(keyword_ids: list[str], semantic_ids: list[str], k: int = 60) -> dict[str, float]:
    scores: Counter = Counter()
    for rank, sid in enumerate(keyword_ids, 1):
        scores[sid] += 1.0 / (k + rank)
    for rank, sid in enumerate(semantic_ids, 1):
        scores[sid] += 1.0 / (k + rank)
    return dict(scores)


class RetrievalIndex:
    """只读打开一个版本目录（SQLite mode=ro），供检索/核验/重建。"""

    def __init__(self, version_dir: Path | str):
        self.version_dir = Path(version_dir).expanduser()
        self.manifest = load_manifest(self.version_dir)
        self.index_version = str(self.manifest.get("index_version") or self.version_dir.name)
        self._segments: list[dict] | None = None
        self._tokens: dict[str, set[str]] | None = None

    def _connect_ro(self) -> sqlite3.Connection:
        db_path = self.version_dir / INDEX_DB_NAME
        if not db_path.is_file():
            raise RetrievalError("index_missing", f"索引数据库不存在: {db_path}")
        con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        con.execute("PRAGMA trusted_schema=OFF")
        return con

    def segments(self) -> list[dict]:
        if self._segments is None:
            con = self._connect_ro()
            try:
                rows = con.execute("SELECT * FROM segments ORDER BY rowid").fetchall()
                self._segments = [_decode_segment_row(r) for r in rows]
            finally:
                con.close()
        return [dict(s) for s in self._segments]

    def _token_index(self) -> dict[str, set[str]]:
        if self._tokens is None:
            con = self._connect_ro()
            try:
                self._tokens = {}
                for sid, tok in con.execute("SELECT segment_id, token FROM tokens"):
                    self._tokens.setdefault(sid, set()).add(tok)
            finally:
                con.close()
        return self._tokens

    def segment_by_id(self) -> dict[str, dict]:
        return {s["segment_id"]: s for s in self.segments()}

    def verify_sources(self, resolver=None, *, revocations=None) -> list[dict]:
        """按原件摘要核验来源现状：ok / changed / missing / revoked / unverified。

        ``resolver(source_id, label)`` 返回当前字节或文本；返回 None 视为
        原件断开（missing）。撤销命中的来源直接标 revoked，不再回读原件。
        """
        revoked = normalize_revoked(revocations)
        out: list[dict] = []
        for src in self.manifest.get("sources") or []:
            sid = str(src.get("source_id") or "")
            fam = str(src.get("family") or "")
            if sid in revoked or fam in revoked:
                status = "revoked"
            elif resolver is None:
                status = "unverified"
            else:
                data = resolver(sid, str(src.get("label") or sid))
                if data is None:
                    status = "missing"
                else:
                    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
                    status = "ok" if _sha256_bytes(raw) == src.get("source_digest") else "changed"
            out.append({"source_id": sid, "family": fam, "label": src.get("label"),
                        "expected_digest": src.get("source_digest"), "status": status,
                        "segment_count": src.get("segment_count")})
        return out

    def search(self, query: str, *, scope=None, material_system=None, part=None,
               forbidden_terms=None, methods=None, permission=None, review_status=None,
               limit: int = 10, semantic: bool = False, semantic_model=None,
               revoked_sources=None, include_revoked: bool = False,
               dedupe: bool = True) -> dict:
        """先过滤后召回；语义开关默认关闭，无模型显式降级。"""
        revoked = set() if include_revoked else normalize_revoked(revoked_sources)
        auto_forbidden = [m.group(1) for m in _NEGATED_USE_RE.finditer(_normalize_words(query or ""))]
        expanded_forbidden: list[str] = []
        for term in auto_forbidden:
            cleaned = term.strip()
            if not cleaned:
                continue
            expanded_forbidden.append(cleaned)
            for hint in _MATERIAL_HINTS:
                if hint in cleaned:
                    expanded_forbidden.append(hint)
        forbidden = list(dict.fromkeys(
            _as_str_list(forbidden_terms) + expanded_forbidden
        ))
        norm_query = _normalize_words(query or "")
        q_tokens = set(tokenize(query or ""))
        q_alias = find_alias_hits(query or "")
        total_weight = sum(_token_weight(t) for t in q_tokens) or 1
        segments = self.segments()
        tokens_by_seg = self._token_index()
        df: Counter = Counter()
        for toks in tokens_by_seg.values():
            if toks & q_tokens:
                for tok in toks & q_tokens:
                    df[tok] += 1
        n = max(len(segments), 1)

        def _filter_fail(seg: dict) -> str | None:
            if _is_revoked(seg, revoked):
                return "revoked"
            norm_text = _normalize_words(seg.get("text") or "")
            norm_material = _normalize_words(seg.get("material_system") or "")
            listed = {_normalize_words(item) for item in (seg.get("forbidden") or [])}
            for term in forbidden:
                norm_term = _normalize_words(term)
                if not norm_term:
                    continue
                if norm_term in norm_text and not _term_negated(norm_text, norm_term):
                    return f"forbidden:{term}"
                if norm_term in norm_material or norm_term in listed:
                    return f"forbidden:{term}"
            if scope:
                if not seg.get("scope"):
                    return "scope_missing"
                if str(scope) not in str(seg["scope"]) and str(seg["scope"]) not in str(scope):
                    return "scope_mismatch"
            if material_system:
                if not seg.get("material_system"):
                    return "material_system_missing"
                if str(material_system) not in str(seg["material_system"]) \
                        and str(seg["material_system"]) not in str(material_system):
                    return "material_system_mismatch"
            if part:
                if not seg.get("part"):
                    return "part_missing"
                if str(part) not in str(seg["part"]) and str(seg["part"]) not in str(part):
                    return "part_mismatch"
            if methods:
                wanted = set(_as_str_list(methods))
                if wanted and not seg.get("applicable_methods"):
                    return "method_missing"
                if wanted and seg.get("applicable_methods") and not (wanted & set(seg["applicable_methods"])):
                    return "method_mismatch"
            if permission and seg.get("permission") != permission:
                return "permission_mismatch"
            if review_status and seg.get("review_status") != review_status:
                return "review_status_mismatch"
            return None

        raw_hits: list[dict] = []
        excluded: list[dict] = []
        if q_tokens:
            for seg in segments:
                matched = sorted(tokens_by_seg.get(seg["segment_id"], set()) & q_tokens)
                if not matched:
                    continue
                fail = _filter_fail(seg)
                if fail:
                    excluded.append({"segment_id": seg["segment_id"], "reason": fail,
                                     "matched_tokens": matched[:12]})
                    continue
                score = 0.0
                for tok in matched:
                    idf = 1.0 + math.log((n + 1) / (df.get(tok, 0) + 1))
                    score += _token_weight(tok) * idf
                coverage = sum(_token_weight(t) for t in matched) / total_weight
                ok_ctx, missing_ctx = has_context(seg)
                reasons = [f"token:{t}" for t in matched[:12]]
                reasons += [f"alias:{h['alias']}→{h['canonical']}" for h in q_alias]
                if seg.get("scope") and scope:
                    reasons.append("filter:scope")
                if seg.get("material_system") and material_system:
                    reasons.append("filter:material_system")
                if seg.get("part") and part:
                    reasons.append("filter:part")
                raw_hits.append({
                    **seg,
                    "score": round(score, 4),
                    "coverage": round(coverage, 4),
                    "matched_tokens": matched,
                    "reasons": reasons,
                    "has_context": ok_ctx,
                    "missing_context": missing_ctx,
                    # 新旧与适用分开：freshness 只报版本信息，applicability 报过滤/召回事实。
                    "freshness": {"source_version": seg.get("source_version", ""),
                                  "published_at": seg.get("published_at", ""),
                                  "source_digest": seg.get("source_digest", "")},
                    "applicability": {"scope": seg.get("scope", ""), "material_system": seg.get("material_system", ""),
                                      "part": seg.get("part", ""), "methods": list(seg.get("applicable_methods") or []),
                                      "coverage": round(coverage, 4)},
                    "merged_segment_ids": [seg["segment_id"]],
                    "conflict_group_id": None,
                })
        raw_hits.sort(key=lambda h: (-h["score"], -h["coverage"], h["segment_id"]))
        semantic_status = {"enabled": bool(semantic), "status": "disabled", "reason": "语义检索开关默认关闭，仅关键词召回"}
        fused_scores: dict[str, float] = {}
        if semantic:
            if semantic_model is None:
                semantic_status = {"enabled": True, "status": "degraded_no_model",
                                   "reason": "已开启语义检索但未提供本机模型，显式降级为关键词结果"}
            else:
                try:
                    texts = [h["text"] for h in raw_hits]
                    if callable(semantic_model):
                        scores = list(semantic_model(query, texts))
                    else:
                        scores = list(semantic_model.search(query, texts))  # type: ignore[attr-defined]
                    if len(scores) != len(texts):
                        raise ValueError("语义模型返回分数数量与候选不一致")
                    sem_order = [raw_hits[i]["segment_id"] for i in sorted(range(len(scores)), key=lambda i: -float(scores[i]))]
                    fused_scores = _rrf_fuse([h["segment_id"] for h in raw_hits], sem_order)
                    semantic_status = {"enabled": True, "status": "ok", "reason": "关键词与语义排名 RRF 融合"}
                    for hit in raw_hits:
                        idx = sem_order.index(hit["segment_id"]) if hit["segment_id"] in sem_order else None
                        hit["semantic_score"] = round(float(scores[[h["segment_id"] for h in raw_hits].index(hit["segment_id"])]), 4) if idx is not None else None
                        hit["fused_score"] = round(fused_scores.get(hit["segment_id"], 0.0), 6)
                        hit["reasons"] = list(hit["reasons"]) + ["fusion:rrf_keyword_semantic"]
                    raw_hits.sort(key=lambda h: (-h.get("fused_score", 0.0), -h["score"], h["segment_id"]))
                except Exception as exc:  # noqa: BLE001 - 语义不可用必须显式降级，不静默冒充
                    semantic_status = {"enabled": True, "status": "degraded_semantic_error",
                                       "reason": f"语义模型不可用（{type(exc).__name__}），降级为关键词结果"}
        deduped = dedupe_hits(raw_hits) if dedupe else {
            "hits": raw_hits, "conflicts": [], "family_count": len({h.get('family') for h in raw_hits}),
            "raw_count": len(raw_hits)}
        hits = deduped["hits"][: max(int(limit), 0)]
        return {
            "format": "tenderblueprint-retrieval-result",
            "index_version": self.index_version,
            "query": query,
            "filters": {"scope": scope, "material_system": material_system, "part": part,
                        "forbidden_terms": forbidden, "auto_forbidden_terms": auto_forbidden,
                        "methods": _as_str_list(methods), "permission": permission,
                        "review_status": review_status},
            "semantic": semantic_status,
            "hits": hits,
            "conflicts": deduped.get("conflicts", []),
            "excluded": excluded,
            "raw_hit_count": len(raw_hits),
            "family_count": deduped.get("family_count", 0),
        }

    def rebuild(self, index_root: Path | str, *, revocations=None, resolver=None) -> dict:
        """原件断开后按已存分段与摘要规则重建新版本（排除撤销来源）。"""
        revoked = normalize_revoked(revocations)
        kept = [s for s in self.segments() if not _is_revoked(s, revoked)]
        verify = self.verify_sources(resolver, revocations=revoked) if resolver is not None else []
        rebuilt_sources = {}
        for row in verify:
            rebuilt_sources[row["source_id"]] = row["status"]
        applied = sorted(i for i in revoked if any(
            i in (s.get("source_id"), s.get("family"), s.get("segment_id")) for s in self.segments()))
        return _build_from_segments(
            kept, Path(index_root).expanduser(), parent_index_version=self.index_version,
            revoked_applied=applied,
            extra_meta={"rebuilt_from": self.index_version,
                        "source_verification": rebuilt_sources} if rebuilt_sources else
            {"rebuilt_from": self.index_version})


def search_index(version_dir: Path | str, query: str, **kwargs) -> dict:
    return RetrievalIndex(version_dir).search(query, **kwargs)


# ---------------- 复用候选 ----------------

def apply_variable_bindings(text: str, bindings: list[dict]) -> tuple[str, list[dict]]:
    """按事实号+次序/区间替换具体范围；不做全局同值替换。返回 (新文本, 记录)。"""
    if not isinstance(bindings, list) or not bindings:
        raise RetrievalError("variable_bindings_required", "variable 复用必须绑定至少一条本次事实")
    resolved: list[dict] = []
    for binding in bindings:
        if not isinstance(binding, dict):
            raise RetrievalError("binding_invalid", f"绑定必须是对象: {binding!r}")
        fact_id = str(binding.get("fact_id") or "").strip()
        if not fact_id:
            raise RetrievalError("binding_fact_missing", "变量替换必须绑定本次事实号 fact_id")
        old = binding.get("old_text", binding.get("old"))
        new = binding.get("new_text", binding.get("new", binding.get("value")))
        if not isinstance(old, str) or not old:
            raise RetrievalError("binding_old_missing", f"绑定 {fact_id} 缺少 old_text")
        if not isinstance(new, str):
            raise RetrievalError("binding_new_missing", f"绑定 {fact_id} 缺少 new_text（字符串）")
        start = binding.get("start")
        end = binding.get("end")
        if start is not None or end is not None:
            if not isinstance(start, int) or not isinstance(end, int) or not (0 <= start < end <= len(text)):
                raise RetrievalError("binding_range_invalid", f"绑定 {fact_id} 字符区间不合法: start={start!r} end={end!r}",
                                     {"fact_id": fact_id})
            if text[start:end] != old:
                raise RetrievalError("binding_range_mismatch", f"绑定 {fact_id} 区间文本与 old_text 不一致",
                                     {"fact_id": fact_id, "actual": text[start:end]})
        else:
            occurrence = binding.get("occurrence", 0)
            if not isinstance(occurrence, int) or occurrence < 0:
                raise RetrievalError("binding_occurrence_invalid", f"绑定 {fact_id} occurrence 不合法")
            pos = -1
            cursor = 0
            for _ in range(occurrence + 1):
                pos = text.find(old, cursor)
                if pos < 0:
                    raise RetrievalError("binding_miss", f"绑定 {fact_id} 第{occurrence}次出现未找到: {old!r}",
                                         {"fact_id": fact_id, "old_text": old})
                cursor = pos + len(old)
            start, end = pos, pos + len(old)
        resolved.append({"fact_id": fact_id, "old_text": old, "new_text": new, "start": start, "end": end})
    ordered = sorted(resolved, key=lambda r: r["start"])
    for prev, cur in zip(ordered, ordered[1:]):
        if cur["start"] < prev["end"]:
            raise RetrievalError("binding_overlap", f"绑定区间重叠: {prev['fact_id']} 与 {cur['fact_id']}")
    result = text
    for rec in sorted(resolved, key=lambda r: -r["start"]):
        result = result[: rec["start"]] + rec["new_text"] + result[rec["end"] :]
    return result, resolved


def make_reuse_candidate(segment: dict, kind: str = "verbatim", *, bindings=None,
                         edited_text: str | None = None, forbidden_terms=None,
                         allow_conflicted: bool = False) -> dict:
    """生成三种复用候选之一；原文改动绝不冒充 verbatim。"""
    if kind not in REUSE_CANDIDATE_KINDS:
        raise RetrievalError("reuse_kind_invalid", f"未知复用类型: {kind!r}（允许: {list(REUSE_CANDIDATE_KINDS)}）",
                             {"kind": kind})
    review_status = str(segment.get("review_status") or "")
    if review_status in ("rejected", "expired"):
        raise RetrievalError(
            "candidate_review_blocked",
            f"分段审核状态为 {review_status}，不得生成复用候选",
            {"segment_id": segment.get("segment_id"), "review_status": review_status},
        )
    if segment.get("conflict_group_id") and not allow_conflicted:
        raise RetrievalError(
            "candidate_conflict_blocked",
            "分段处于冲突组，须先人工裁决再生成复用候选",
            {"segment_id": segment.get("segment_id"), "conflict_group_id": segment.get("conflict_group_id")},
        )
    original = str(segment.get("text") or "")
    if not original.strip():
        raise RetrievalError("segment_text_missing", "候选来源分段缺少正文")
    segment_forbidden = [str(t) for t in (segment.get("forbidden") or []) if str(t).strip()]
    hit_forbidden = [t for t in segment_forbidden if t in original]
    if hit_forbidden:
        raise RetrievalError(
            "candidate_forbidden_blocked",
            f"分段自身登记禁用词命中，拒绝生成候选: {hit_forbidden}",
            {"segment_id": segment.get("segment_id"), "terms": hit_forbidden},
        )
    ok, missing = has_context(segment)
    if not ok:
        raise RetrievalError(
            "candidate_context_missing", "分段缺少定位或来源信息，仅供检索",
            {"segment_id": segment.get("segment_id"), "missing_context": missing},
        )
    requested = kind
    warnings: list[str] = []
    binding_records: list[dict] = []
    effective = kind
    candidate_text = original
    if kind == "verbatim":
        if bindings:
            candidate_text, binding_records = apply_variable_bindings(original, list(bindings))
            effective = "variable"
            warnings.append("已应用事实绑定，不再是原文保留，effective_kind=variable")
        elif edited_text is not None and edited_text != original:
            candidate_text = edited_text
            effective = "reference"
            warnings.append("原文保留模式下字句已改动，已由 verbatim 改标为改写/参考，不得冒充原文")
    elif kind == "variable":
        if edited_text is not None and not bindings:
            raise RetrievalError("variable_bindings_required", "variable 复用必须走事实绑定，不得直接给编辑后全文")
        candidate_text, binding_records = apply_variable_bindings(original, list(bindings or []))
        effective = "variable"
    elif kind == "reference":
        base = edited_text if edited_text is not None else original
        candidate_text = base[:120] + ("……" if len(base) > 120 else "")
        warnings.append("仅作参考：摘录不作为可直接入稿正文")
    hits = scan_residuals(candidate_text, forbidden_terms=_as_str_list(forbidden_terms))
    hard = [h for h in hits if h.get("severity") == "hard"]
    if hard:
        raise RetrievalError("residual_blocked", f"候选正文含禁用残留词，拒绝生成: {hard}", {"hits": hard})
    for h in hits:
        warnings.append(f"残留线索({h.get('category')}): {h.get('term')}")
    unified = "\n".join(difflib.unified_diff(
        original.splitlines(), candidate_text.splitlines(), fromfile="original", tofile="candidate", lineterm=""))
    return {
        "kind": effective,
        "requested_kind": requested,
        "effective_kind": effective,
        "is_verbatim": effective == "verbatim" and candidate_text == original,
        "rewritten": candidate_text != original,
        "segment_id": segment.get("segment_id", ""),
        "original_text": original,
        "candidate_text": candidate_text,
        "bindings": binding_records,
        "fact_ids": [r["fact_id"] for r in binding_records],
        "diff": {"before": original, "after": candidate_text, "unified_diff": unified},
        "warnings": warnings,
        "residual_hits": hits,
        "provenance": {
            "source_id": segment.get("source_id", ""), "family": segment.get("family", ""),
            "source_digest": segment.get("source_digest", ""), "text_hash": segment.get("text_hash", ""),
            "chapter_path": list(segment.get("chapter_path") or []),
            "page": segment.get("page"), "paragraph_no": segment.get("paragraph_no"),
            "review_status": segment.get("review_status", ""), "permission": segment.get("permission", ""),
            "source_version": segment.get("source_version", ""), "published_at": segment.get("published_at", ""),
        },
    }


# ---------------- 预览 ----------------

def _excerpt(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def build_preview(items: list[dict], *, segments_by_id: dict[str, dict] | None = None,
                  mode: str = "private", project_values=None) -> dict:
    """按章预览：原文/上下文/项目值/证据/命中原因；公开模式只留合成内容。"""
    if mode not in ("private", "public"):
        raise RetrievalError("preview_mode_invalid", f"未知预览模式: {mode!r}")
    by_id = segments_by_id or {}
    facts = list(project_values or [])
    chapters: dict[str, dict] = {}
    for item in items:
        seg = by_id.get(item.get("segment_id", ""), item)
        chapter_path = list(seg.get("chapter_path") or [])
        key = " / ".join(chapter_path) or "(缺章标题路径)"
        ok_ctx, missing_ctx = has_context(seg)
        synthetic = bool(seg.get("synthetic"))
        public_redacted = mode == "public" and not synthetic
        hint_only = not ok_ctx
        if public_redacted:
            shown = None
            note = "公开模板仅保留合成内容，私有原文已省略"
        elif hint_only:
            shown = _excerpt(str(seg.get("text") or ""), limit=24)
            note = "缺上下文（" + "、".join(missing_ctx) + "），仅给检索线索"
        else:
            shown = seg.get("text")
            note = ""
        prev_seg = by_id.get(seg.get("prev_segment_id", ""), {})
        next_seg = by_id.get(seg.get("next_segment_id", ""), {})

        def _context_text(other: dict) -> str:
            if not other:
                return ""
            if mode == "public" and not other.get("synthetic"):
                return ""
            return _excerpt(str(other.get("text") or ""))

        item_facts = [
            f
            for f in facts
            if isinstance(f, dict)
            and (
                not f.get("segment_id")
                or f.get("segment_id") == seg.get("segment_id")
            )
        ]
        entry = {
            "segment_id": seg.get("segment_id", ""),
            "original_text": shown,
            "redacted_public": public_redacted,
            "retrieval_hint_only": bool(hint_only and not public_redacted),
            "note": note,
            "context": {
                "chapter_path": chapter_path,
                "prev_text": _context_text(prev_seg),
                "next_text": _context_text(next_seg),
                "page": seg.get("page"), "paragraph_no": seg.get("paragraph_no"),
                "missing_context": missing_ctx,
            },
            "project_values": item_facts,
            "evidence": {
                "source_id": seg.get("source_id", ""), "family": seg.get("family", ""),
                "source_digest": seg.get("source_digest", ""), "text_hash": seg.get("text_hash", ""),
                "locator": {"page": seg.get("page"), "paragraph_no": seg.get("paragraph_no")},
                "figure_refs": list(seg.get("figure_refs") or []),
            },
            "hit_reasons": list(item.get("reasons") or []),
            "reasons": list(item.get("reasons") or []),
            "kind": item.get("kind") or item.get("effective_kind"),
            "synthetic": synthetic,
        }
        chapters.setdefault(key, {"chapter_path": chapter_path, "title": key, "items": []})["items"].append(entry)
    return {"mode": mode, "chapter_count": len(chapters),
            "chapters": list(chapters.values()),
            "item_count": sum(len(c["items"]) for c in chapters.values())}


# ---------------- 评测 ----------------

def _query_filters(query: dict) -> dict:
    raw = query.get("filters") if isinstance(query.get("filters"), dict) else {}
    forbidden = query.get("forbidden_terms", raw.get("forbidden_terms", raw.get("forbidden")))
    return {
        "scope": raw.get("scope", query.get("scope")),
        "material_system": raw.get("material_system", query.get("material_system")),
        "part": raw.get("part", query.get("part")),
        "forbidden_terms": forbidden,
        "methods": raw.get("methods", query.get("methods")),
        "permission": raw.get("permission", query.get("permission")),
        "review_status": raw.get("review_status", query.get("review_status")),
    }


def evaluate_index(index: RetrievalIndex, queries: list[dict], *, limit: int = 5,
                   adoption_coverage: float = 0.5, hit_threshold: float = 0.9,
                   recall_threshold: float = 0.9, mrr_threshold: float = 0.9) -> dict:
    """离线检索评测（兼容既有输出，S106 扩展）。

    既有键（``hit_at_k``/``target_hit_at_k``/``target_met`` 等）语义不变；
    新增 ``recall_at_k``（可解标注查询的召回均值，相关集含去重后
    ``merged_segment_ids``）、``mrr``（首相关 reciprocal rank 均值，
    ``limit`` 外未命中计 0）、``annotated_count``/``unannotated_count``、
    ``thresholds``/``threshold_met``/``passed``/``failures``。未标注查询
    不计入任何指标且使 ``passed=false``；无可解标注时指标为 ``None`` 且
    ``passed=false``，不静默放行；禁用材料被采纳或无解查询被误采纳同样
    使 ``passed=false``（与 ``scripts/retrieval_eval.py --strict`` 同一
    verdict，S107 接线须保留三阈值而非仅读 ``target_hit_at_k``）。每条查询的
    ``evidence`` 保留命中段的来源引用（source_id/摘要/章路径/页码段号）。
    逐条 ``hit_at_k`` 与汇总
    同口径：首相关名次超出 ``limit`` 记未命中（真实索引结果已按 limit
    截断，此改动只影响替身/未截断输入）。
    """
    for _name, _value in (("hit_at_k", hit_threshold), ("recall_at_k", recall_threshold),
                          ("mrr", mrr_threshold)):
        if isinstance(_value, bool) or not isinstance(_value, (int, float)) \
                or not (0.0 <= float(_value) <= 1.0):
            raise RetrievalError("threshold_invalid",
                                 f"阈值 {_name} 必须在 [0,1]: {_value!r}",
                                 {"threshold": _name, "value": _value})
    hit_threshold = float(hit_threshold)
    recall_threshold = float(recall_threshold)
    mrr_threshold = float(mrr_threshold)
    per_query: list[dict] = []
    annotated_solvable = 0
    hit5 = 0
    first_ranks: list[int] = []
    forbidden_adopted = 0
    forbidden_hits_total = 0
    misrecall_total = 0
    misrecall_slots = 0
    total_slots = 0
    nosolution_count = 0
    nosolution_misadopted = 0
    runtime_hits = 0
    annotated_count = 0
    unannotated_count = 0
    reciprocal_ranks: list[float] = []
    recalls: list[float] = []
    families_by_split: dict[str, set[str]] = {}
    categories: dict[str, dict] = {}
    for query in queries:
        if not isinstance(query, dict):
            continue
        qid = str(query.get("id") or "")
        category = str(query.get("category") or query.get("unit") or "")
        qtype = str(query.get("kind") or query.get("type") or "term")
        split = str(query.get("split") or query.get("family_split") or "")
        family = str(query.get("project_family") or query.get("family") or "")
        if split and family:
            families_by_split.setdefault(split, set()).add(family)
        cat = categories.setdefault(category or "(未分类)", {
            "count": 0, "types": set()})
        cat["count"] += 1
        if qtype:
            cat["types"].add(qtype)
        result = index.search(str(query.get("text") or query.get("query") or ""), limit=limit,
                              **{k: v for k, v in _query_filters(query).items() if v is not None})
        hits = result["hits"]
        runtime_hits += len(hits)
        hit_ids: list[str] = []
        for h in hits:
            hit_ids.append(h["segment_id"])
            hit_ids.extend([s for s in h.get("merged_segment_ids", []) if s != h["segment_id"]])
        annotated = "relevant" in query or "relevant_segment_ids" in query
        relevant = [str(x) for x in query.get("relevant", query.get("relevant_segment_ids", []) or [])]
        forbidden_ids = {str(x) for x in (query.get("forbidden", query.get("forbidden_segment_ids", []) or []))}
        rank = None
        for pos, h in enumerate(hits, 1):
            pool = {h["segment_id"]} | set(h.get("merged_segment_ids") or [])
            if pool & set(relevant):
                rank = pos
                break
        relevant_set = set(relevant)
        topk = hits[:limit]
        forbidden_by_rank = [
            bool(({h["segment_id"]} | set(h.get("merged_segment_ids") or [])) & forbidden_ids)
            for h in topk
        ]
        forb_hits = sum(forbidden_by_rank)
        misrecall = sum(
            1
            for h in topk
            if not (({h["segment_id"]} | set(h.get("merged_segment_ids") or [])) & relevant_set)
        )
        adopted = bool(topk) and topk[0].get("has_context", True) and float(topk[0].get("coverage") or 0) >= adoption_coverage
        # S106：Recall@k 与 MRR 口径。相关集按 segment_id 集合比对，命中池含
        # 去重 merged_segment_ids；rank 超出 limit 视为未命中（与 hit_at_k 一致）。
        hit_pool: set[str] = set()
        for h in topk:
            hit_pool.add(str(h["segment_id"]))
            hit_pool.update(str(s) for s in (h.get("merged_segment_ids") or []))
        relevant_hit_count = len(hit_pool & relevant_set)
        reciprocal_rank = (1.0 / rank) if (rank is not None and rank <= limit) else 0.0
        recall_at_k = (relevant_hit_count / len(relevant_set)) if annotated and relevant else None
        evidence = [
            {
                "segment_id": h.get("segment_id", ""),
                "source_id": h.get("source_id", ""),
                "source_digest": h.get("source_digest", ""),
                "chapter_path": list(h.get("chapter_path") or []),
                "page": h.get("page"),
                "paragraph_no": h.get("paragraph_no"),
            }
            for h in topk
        ]
        entry = {
            "id": qid, "category": category, "type": qtype, "split": split,
            "annotated": annotated, "hit_count": len(hits),
            "top_segment_ids": [h["segment_id"] for h in hits],
            "first_relevant_rank": rank,
            "hit_at_k": ((rank is not None and rank <= limit)
                         if annotated and relevant else None),
            "recall_at_k": (round(recall_at_k, 4) if recall_at_k is not None else None),
            "relevant_hit_count": relevant_hit_count if annotated and relevant else None,
            "relevant_count": len(relevant_set) if annotated and relevant else None,
            "reciprocal_rank": (round(reciprocal_rank, 4) if annotated and relevant else None),
            "evidence": evidence,
            "forbidden_hits": forb_hits,
            "misrecall_hits": misrecall if annotated else None,
            "adopted_top": adopted,
        }
        if annotated:
            annotated_count += 1
            if relevant:
                reciprocal_ranks.append(reciprocal_rank)
                recalls.append(recall_at_k if recall_at_k is not None else 0.0)
        else:
            unannotated_count += 1
        if annotated:
            misrecall_total += misrecall
            misrecall_slots += len(topk)
            entry["forbidden_adopted"] = adopted and forbidden_by_rank[0]
            forbidden_adopted += int(entry["forbidden_adopted"])
            forbidden_hits_total += forb_hits
        if annotated and relevant:
            annotated_solvable += 1
            total_slots += min(limit, len(hits)) if hits else 0
            misrecall_slots += 0
            if rank is not None and rank <= limit:
                hit5 += 1
                first_ranks.append(rank)
        elif annotated and not relevant:
            nosolution_count += 1
            entry["nosolution"] = True
            entry["misadopted"] = bool(adopted)
            if adopted:
                nosolution_misadopted += 1
        per_query.append(entry)
    any_annotated = any(q.get("annotated") for q in per_query)
    hit_rate = (round(hit5 / annotated_solvable, 4) if annotated_solvable else None)
    thresholds = {"hit_at_k": hit_threshold, "recall_at_k": recall_threshold,
                  "mrr": mrr_threshold}
    recall_rate = (round(sum(recalls) / len(recalls), 4) if recalls else None)
    mrr_rate = (round(sum(reciprocal_ranks) / len(reciprocal_ranks), 4)
                if reciprocal_ranks else None)
    failures: list[str] = []
    if unannotated_count:
        failures.append(f"unannotated_present:{unannotated_count}")
    if not annotated_solvable:
        failures.append("no_solvable_annotations")
    if hit_rate is None or hit_rate < hit_threshold:
        failures.append(f"hit_at_k_below_threshold:{hit_rate}<{hit_threshold}")
    if recall_rate is None or recall_rate < recall_threshold:
        failures.append(f"recall_at_k_below_threshold:{recall_rate}<{recall_threshold}")
    if mrr_rate is None or mrr_rate < mrr_threshold:
        failures.append(f"mrr_below_threshold:{mrr_rate}<{mrr_threshold}")
    # 门禁与 scripts/retrieval_eval.py --strict 统一 verdict：禁用材料被采纳
    # 或无解查询被误采纳时同样判失败，不再出现 passed=true 而 --strict 退出 1。
    # 无标注查询不计 forbidden/nosolution（既有口径），此处仅在有标注时纳入。
    if any_annotated and forbidden_adopted > 0:
        failures.append(f"forbidden_adopted_present:{forbidden_adopted}")
    if any_annotated and nosolution_misadopted > 0:
        failures.append(f"nosolution_misadopted_present:{nosolution_misadopted}")
    passed = not failures
    cat_report = {
        name: {"count": info["count"], "types": sorted(info["types"])}
        for name, info in sorted(categories.items())
    }
    gaps = [c for c in CATEGORIES42 if categories.get(c, {}).get("count", 0) < 2]
    leakage: list[str] = []
    splits = list(families_by_split)
    for i in range(len(splits)):
        for j in range(i + 1, len(splits)):
            leakage.extend(sorted(families_by_split[splits[i]] & families_by_split[splits[j]]))
    return {
        "format": "tenderblueprint-retrieval-eval",
        "query_count": len(per_query),
        "runtime_hit_count": runtime_hits,
        "annotated": bool(any_annotated),
        "annotated_count": annotated_count,
        "unannotated_count": unannotated_count,
        "solvable_count": annotated_solvable,
        "hit_at_k": hit_rate,
        "recall_at_k": recall_rate,
        "mrr": mrr_rate,
        "thresholds": thresholds,
        "threshold_met": (passed if any_annotated else None),
        "passed": passed,
        "failures": failures,
        "limit": limit,
        "k": limit,
        "target_hit_at_k": hit_threshold,
        "target_met": (hit_rate >= hit_threshold) if hit_rate is not None else None,
        "first_relevant_rank_mean": (round(sum(first_ranks) / len(first_ranks), 4) if first_ranks else None),
        "first_relevant_rank_hits": len(first_ranks),
        "forbidden_adopted_count": forbidden_adopted if any_annotated else None,
        "forbidden_hits_in_topk": forbidden_hits_total if any_annotated else None,
        "target_forbidden_adopted": 0,
        "nosolution_count": nosolution_count,
        "nosolution_misadopted_count": nosolution_misadopted if any_annotated else None,
        "misrecall_topk_hits": misrecall_total if any_annotated else None,
        "misrecall_topk_slots": misrecall_slots if any_annotated else None,
        "per_category": cat_report,
        "coverage_gaps_below_two": gaps,
        "split_families": {k: sorted(v) for k, v in families_by_split.items()},
        "split_leakage_families": sorted(set(leakage)),
        "per_query": per_query,
        "note": ("按合成标注计算" if any_annotated else
                 "无标注：仅报运行结果，命中率/误采纳指标未测，不伪造指标"),
    }


__all__ = [
    "ALIAS_GROUPS",
    "CATEGORIES42",
    "PERMISSIONS",
    "TOKENIZER_VERSION",
    "RetrievalError",
    "RetrievalIndex",
    "apply_variable_bindings",
    "build_index",
    "build_preview",
    "dedupe_hits",
    "evaluate_index",
    "find_alias_hits",
    "has_context",
    "list_versions",
    "load_manifest",
    "make_reuse_candidate",
    "normalize_revoked",
    "search_index",
    "tokenize",
]
