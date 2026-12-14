"""全行业标准与国标图集知识库（C19/C20）：结构化目录查询与联动推荐。

数据事实源为包内 data/standards_catalog.json（UTF-8，约 403 条）：
38 本 GB 55001–GB 55038 全文强制通用/项目规范、全专业设计施工验收国标与行标、
86 本高频国标图集（R/K/S/D/X/J/G/F/GL）、52 本工业与动力行标/特种设备规程（TSG）
与 12 本经典设计手册。每条含 code/name/kind/discipline/stage/is_mandatory/
scope/taxonomy_codes/calc_ids。查询 API 供 cli.py calc --standards 与
taxonomy/calc 双向联动使用；仅标准库。
"""
from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path

from .taxonomy import get_node

DATA_DIR = Path(__file__).resolve().parent / "data"
_CATALOG_FILE = "standards_catalog.json"


@lru_cache(maxsize=1)
def _load_catalog() -> tuple[dict, ...]:
    path = DATA_DIR / _CATALOG_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = doc.get("entries") or []
    return tuple(copy.deepcopy(e) for e in entries)


def _norm(code: str) -> str:
    return re.sub(r"\s+", " ", str(code)).strip()


def _base_code(code: str) -> str:
    # 大小写不敏感归一：先大写再提取 GB 550xx 基准号
    m = re.match(r"(GB 550\d\d)(-\d{4})?$", _norm(code).upper())
    return m.group(1) if m else _norm(code).upper()


def list_catalog_entries() -> list[dict]:
    return [copy.deepcopy(e) for e in _load_catalog()]


def get_catalog_entry(code: str) -> dict:
    """按规范号精确查询（GB 550xx 年份变体归一、大小写不敏感）；未找到抛 KeyError。"""
    if not isinstance(code, str) or not code.strip():
        raise KeyError(f"非法规范号: {code!r}")
    want = _base_code(code)
    for e in _load_catalog():
        if _base_code(e["code"]) == want:
            return copy.deepcopy(e)
    raise KeyError(f"未找到标准/图集条目: {code}")


def search_catalog(
    query: str | None = None,
    kind: str | None = None,
    discipline: str | None = None,
    mandatory_only: bool = False,
) -> list[dict]:
    """按关键词（规范号/名称/适用范围子串，大小写不敏感）与 kind/discipline/强制性过滤检索。"""
    q = (query or "").strip().lower()
    out = []
    for e in _load_catalog():
        if kind is not None and e.get("kind") != kind:
            continue
        if discipline is not None and e.get("discipline") != discipline:
            continue
        if mandatory_only and not e.get("is_mandatory"):
            continue
        if q:
            hay = f"{e.get('code','')} {e.get('name','')} {e.get('scope','')}".lower()
            if q not in hay:
                continue
        out.append(copy.deepcopy(e))
    return out


def recommend_standards_for_taxonomy(gb_code: str) -> list[dict]:
    """按 taxonomy 节点 code 反查关联标准/图集（taxonomy_codes 命中）。"""
    node = get_node(gb_code)  # 未知节点抛 KeyError，保持与 taxonomy 语义一致
    _ = node
    return [copy.deepcopy(e) for e in _load_catalog() if gb_code in (e.get("taxonomy_codes") or [])]


def recommend_standards_for_calc(calc_id: str) -> list[dict]:
    """按计算器 id 反查关联标准/图集（calc_ids 命中）。未知 calc_id 返回空列表。"""
    return [copy.deepcopy(e) for e in _load_catalog() if calc_id in (e.get("calc_ids") or [])]


__all__ = [
    "list_catalog_entries",
    "get_catalog_entry",
    "search_catalog",
    "recommend_standards_for_taxonomy",
    "recommend_standards_for_calc",
]
