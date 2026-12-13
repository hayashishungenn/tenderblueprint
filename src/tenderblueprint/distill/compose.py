"""按本次招标要求组稿（S26）：通用入口，文字型/图册型共用同一选材与绑定。

输入是 composition request（dict 或 JSON 文件，见 ``docs/composition-entry.md``）：
招标基本信息、技术卷范围/明暗标/版面/页限/指定章名与顺序、要求清单
（``req_id``/原文/页码/强制/评分关联/所需图表/响应深度）、项目事实与参数、
适用条件、模式（``document``/``visual``/``both``）与内容包或模块工作区路径。

流程（与 S24 图册、S23 文字型同一口径，不依赖案例名、固定八章或章节序号）：

1. ``select_modules`` 按适用条件选材（只用 ``reusable`` 且正文非空的模块；
   互斥冲突 fail-closed）；内容包来源只取 ``available_module_ids``，
   已撤销模块不进选材，期望包类型不符直接报错（公共样例不得填充真实项目，D10）。
2. 按 ``req_id``/评分关联/主题把要求映射到模块 blocks（模块级去重：相同
   绑定正文只完整呈现一次，归属规则与 ``distill.album`` 一致）。
3. ``bind_parameters`` 用本次项目事实绑定参数，缺失按模块登记进 pending
   （``missing=block`` 时阻断组稿），禁止沿用历史旧值。
4. 从同一批 bound blocks 生成文字型章节或图册页型（图册不重写正文，
   checklist 条目即绑定正文原文经 Typst 转义）。

无匹配模块、只给标题深度、指定块不存在时只写 gap（要求 ID、主题、缺什么
资料、建议下一步），不编造正文、不生成只有标题的空章节；缺指定图表时
记部分响应。强制要求未响应（或只部分响应）时 ``complete=false``、
``blocked=true``，内部报告显式标记，禁止标为完整响应。

输出布局（``out_dir`` 下）：

```text
source/                  Typst 工程（单模式时工程文件直接位于 source/；
                         both 时为 source/document/ 与 source/visual/）
  document（模式时）: main.typ base.typ components.typ chapters/*.typ README.md
  visual（模式时）:  main.typ base.typ layouts.typ theme.typ pages/*.typ README.md
internal/coverage.json   要求 → 模块/块/页码（编译后经 metadata/文本回填实际页码）
internal/pending.json    待核参数（受影响块与所需依据类型）
internal/gaps.json       缺口清单（含强制未响应的 req_id）
```

纯 Python API，不注册 CLI（脚本入口见 ``examples/compose-sample/build_example.py``）。
不改 ``modules.py``/``package.py``/``album.py`` 既有语义，只复用其函数；
读取内容包走 ``package.validate_release`` 的可用清单。不读真实资料根、不联网。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..contracts import FORMAT_VERSIONS, coverage_layers
from ..resources import resource_root
from ..typesetting.album import render_main_typ, render_page_typ, slugify
from ..typesetting.delivery import wrap_heading_first_paragraph
from .adjudication import adjudicate_requirement
from .album import AlbumError, load_module_workspace
from .modules import (
    ModuleDistillError,
    bind_parameters,
    escape_typst_literal,
    select_modules,
)
from .package import PackageError, validate_release

MODES = ("document", "visual", "both")
_BID_MODES = {
    "bright": "bright",
    "明标": "bright",
    "open": "bright",
    "anonymous": "anonymous",
    "dark": "anonymous",
    "暗标": "anonymous",
    "hidden": "anonymous",
}
_MODE_ALIASES = {
    "document": "document",
    "文字型": "document",
    "visual": "visual",
    "图册型": "visual",
    "图片型": "visual",
    "both": "both",
    "双模式": "both",
}
_TITLE_ONLY_DEPTHS = {"title_only", "heading_only", "title", "仅标题", "只有标题"}
_VISUAL_ITEMS_PER_PAGE = 3


class ComposeError(RuntimeError):
    """组稿错误，``code`` 为稳定机器码（如 ``condition_conflict``）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 请求归一化（接受 canonical 字段与常见别名；输出 canonical dict）
# ---------------------------------------------------------------------------


def _first(data: dict, *keys):
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "y", "是", "强制")
    return bool(value)


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


def _unwrap_param(value):
    """参数值可为纯值或 ``{"value": ...}`` 包装（带来源说明时取 value）。"""
    if isinstance(value, dict) and set(value) <= {"value", "source", "evidence_id", "unit", "note"} and "value" in value:
        return value["value"]
    return value


def _param_layer(raw: dict, *keys) -> dict:
    out: dict = {}
    for key in keys:
        layer = raw.get(key)
        if isinstance(layer, dict):
            inner = layer.get("parameters")
            source = inner if isinstance(inner, dict) else layer
            for k, v in source.items():
                if k in ("parameters",):
                    continue
                out[str(k)] = _unwrap_param(v)
    return out


def _normalize_requirement(item, index: int) -> dict:
    if not isinstance(item, dict):
        raise ComposeError("requirement_invalid", f"第 {index + 1} 条要求须为对象: {item!r}", {"index": index})
    module_match = item.get("module_match", "all")
    if module_match not in ("all", "any"):
        raise ComposeError("requirement_invalid", "module_match 仅支持 all 或 any", {"index": index})
    req_id = str(_first(item, "req_id", "id", "requirement_id", "code") or "").strip()
    if not req_id:
        raise ComposeError("requirement_invalid", f"第 {index + 1} 条要求缺少 req_id（须用稳定条款 ID）", {"index": index})
    text = str(_first(item, "text", "原文", "content", "description", "title", "name") or "").strip()
    if not text:
        raise ComposeError("requirement_invalid", f"要求 {req_id} 缺少原文（text）", {"req_id": req_id})
    title = str(_first(item, "title", "theme", "主题", "name") or "").strip()
    category = str(_first(item, "category", "类别") or "").strip()
    mandatory_raw = _first(item, "mandatory", "强制", "required", "is_mandatory")
    mandatory = _as_bool(mandatory_raw) if mandatory_raw is not None else category.upper() in ("MAND", "DISQ")
    criterion = _first(item, "criterion_id", "criterion", "criteria_id", "scoring_item", "score_id", "scoring_ref", "评分关联")
    criteria_refs = _as_str_list(_first(item, "criterion_ids", "criteria_refs", "scoring_refs"))
    if criterion and str(criterion) not in criteria_refs:
        criteria_refs = [str(criterion)] + criteria_refs
    page = _first(item, "page", "source_page", "pdf_page", "来源页", "页码")
    return {
        "req_id": req_id,
        "text": text,
        "title": title,
        "theme": title or "",
        "category": category,
        "mandatory": mandatory,
        "source_page": page,
        "criterion_id": str(criterion) if criterion else "",
        "criteria_refs": criteria_refs,
        "topics": _as_str_list(_first(item, "topics", "keywords", "主题词")),
        "module_match": module_match,
        "module_ids": _as_str_list(_first(item, "module_ids", "modules", "module_id")),
        "block_ids": _as_str_list(_first(item, "block_ids", "blocks", "block_id")),
        "required_figures": _as_str_list(_first(item, "required_figures", "figures", "required_charts", "所需图表")),
        "response_depth": str(_first(item, "response_depth", "depth", "响应深度") or "").strip(),
        "chapter_title": str(_first(item, "chapter_title", "target_section", "chapter", "章节") or "").strip(),
    }


def _normalize_chapters(raw_chapters) -> list[dict]:
    out: list[dict] = []
    if raw_chapters is None:
        return out
    if isinstance(raw_chapters, (str,)):
        raw_chapters = [raw_chapters]
    if not isinstance(raw_chapters, list):
        raise ComposeError("request_invalid", "chapters 须为列表（章名或章节对象）", {})
    for entry in raw_chapters:
        if isinstance(entry, str):
            title = entry.strip()
            if not title:
                raise ComposeError("request_invalid", "指定章名不得为空", {})
            out.append({"title": title, "req_ids": [], "module_ids": [], "topics": []})
        elif isinstance(entry, dict):
            title = str(_first(entry, "title", "name", "chapter_title", "章名") or "").strip()
            if not title:
                raise ComposeError("request_invalid", "章节对象缺少 title（指定章名）", {"chapter": entry})
            out.append(
                {
                    "title": title,
                    "req_ids": _as_str_list(_first(entry, "req_ids", "requirement_ids", "requirements")),
                    "module_ids": _as_str_list(_first(entry, "module_ids", "modules")),
                    "topics": _as_str_list(_first(entry, "topics", "keywords")),
                }
            )
        else:
            raise ComposeError("request_invalid", f"chapters 条目须为字符串或对象: {entry!r}", {})
    return out


def _normalize_source(raw: dict, base_dir: Path | None) -> dict | None:
    source = _first(raw, "source", "workspace", "package", "module_workspace", "content_package")
    if source is None:
        return None
    if isinstance(source, (str, Path)):
        source = {"path": str(source)}
    if not isinstance(source, dict):
        raise ComposeError("request_invalid", "source 须为路径字符串或对象（workspace/package/path）", {})
    path_value = _first(source, "workspace", "package", "path", "dir", "location")
    if path_value is None:
        raise ComposeError("source_missing", "source 未给出工作区/内容包路径（workspace 或 package）", {})
    expected_kind = _first(source, "expected_kind", "package_kind")
    if expected_kind is None and source.get("kind") in ("private", "public_synthetic"):
        expected_kind = source["kind"]
    if expected_kind is not None and expected_kind not in ("private", "public_synthetic"):
        raise ComposeError("package_kind_invalid", "来源包类型无效", {})
    source_kind = _first(source, "source_kind", "type", "kind")
    if "package" in source or (raw.get("source") is None and _first(raw, "package", "content_package") is not None):
        source_kind = "package"
    resolved = Path(str(path_value)).expanduser()
    if not resolved.is_absolute() and base_dir is not None:
        resolved = base_dir / resolved
    return {
        "path": str(resolved),
        "expected_kind": expected_kind,
        "source_kind": str(source_kind) if source_kind else "",
    }


def normalize_request(raw: dict | str | Path, *, base_dir: Path | str | None = None) -> dict:
    """把 composition request（dict 或 JSON 路径）归一为 canonical dict。

    未知顶层字段不拒绝（向前兼容），但 req_id 重复、缺少原文、模式/明暗标
    不合法等结构错误直接抛 ``ComposeError``，不产出半套请求。
    """
    if isinstance(raw, (str, Path)):
        path = Path(raw).expanduser()
        if not path.is_absolute() and base_dir is not None:
            path = Path(base_dir) / path
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ComposeError("request_missing", f"composition request 文件不可读: {path.name}", {"path": str(path)}) from exc
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ComposeError("request_invalid", f"composition request 不是合法 JSON: {exc}", {}) from exc
        if base_dir is None:
            base_dir = path.resolve().parent
    elif isinstance(raw, dict):
        data = raw
    else:
        raise ComposeError("request_invalid", f"composition request 须为 dict 或 JSON 路径: {type(raw)!r}", {})
    if not isinstance(data, dict):
        raise ComposeError("request_invalid", "composition request 顶层须为对象", {})

    base_path = Path(base_dir).expanduser().resolve() if base_dir is not None else None
    tender_raw = _first(data, "tender", "tender_info", "basic_info", "招标基本信息") or {}
    if not isinstance(tender_raw, dict):
        raise ComposeError("request_invalid", "tender 须为对象", {})
    layout_raw = _first(data, "layout", "版面") or {}
    if not isinstance(layout_raw, dict):
        layout_raw = {}

    def tender_field(*keys, default=""):
        value = _first(tender_raw, *keys)
        if value is None:
            value = _first(data, *keys)
        if value is None:
            value = _first(layout_raw, *keys)
        return default if value is None else value

    bid_mode_raw = str(tender_field("bid_mode", "明暗标", default="bright") or "bright").strip()
    bid_mode = _BID_MODES.get(bid_mode_raw) or _BID_MODES.get(bid_mode_raw.lower())
    if bid_mode is None:
        raise ComposeError(
            "bid_mode_invalid",
            f"未知明暗标 bid_mode: {bid_mode_raw!r}（支持 bright/anonymous 或明标/暗标）",
            {"bid_mode": bid_mode_raw},
        )

    mode_raw = str(_first(data, "mode", "modes", "output_mode", "模式") or "document").strip()
    mode = _MODE_ALIASES.get(mode_raw) or _MODE_ALIASES.get(mode_raw.lower())
    if mode is None:
        raise ComposeError("mode_invalid", f"未知模式 mode: {mode_raw!r}（支持 document/visual/both）", {"mode": mode_raw})

    page_limit = tender_field("page_limit", "max_pages", "页限", default=None)
    if page_limit is not None:
        try:
            page_limit = int(page_limit)
        except (TypeError, ValueError) as exc:
            raise ComposeError("request_invalid", f"页限 page_limit 须为整数: {page_limit!r}", {}) from exc
        if page_limit <= 0:
            raise ComposeError("request_invalid", f"页限 page_limit 须为正整数: {page_limit}", {})

    requirements_raw = _first(data, "requirements", "items", "要求清单")
    if requirements_raw is None:
        requirements_raw = []
    if not isinstance(requirements_raw, list):
        raise ComposeError("request_invalid", "requirements 须为列表", {})
    requirements = [_normalize_requirement(item, i) for i, item in enumerate(requirements_raw)]
    seen: set[str] = set()
    for req in requirements:
        if req["req_id"] in seen:
            raise ComposeError("request_invalid", f"req_id 重复: {req['req_id']}", {"req_id": req["req_id"]})
        seen.add(req["req_id"])

    chapters_raw = _first(data, "chapters", "outline", "chapter_titles", "指定章名")
    if chapters_raw is None:
        chapters_raw = _first(tender_raw, "chapters", "outline", "chapter_titles")
    chapters = _normalize_chapters(chapters_raw)

    parameters: dict = {}
    parameters.update(_param_layer(data, "parameters", "facts", "project_facts", "项目事实"))
    parameters.update(_param_layer(tender_raw, "parameters", "facts"))

    conditions = _as_str_list(_first(data, "conditions", "applicable_conditions", "适用条件"))
    if not conditions:
        conditions = _as_str_list(_first(tender_raw, "conditions", "applicable_conditions"))

    tender = {
        "title": str(tender_field("title", "标题", "name", default="") or ""),
        "subtitle": str(tender_field("subtitle", "副标题", default="") or ""),
        "tenderer": str(tender_field("tenderer", "bidder", "投标人", default="") or ""),
        "date": str(tender_field("date", "日期", default="") or ""),
        "bid_mode": bid_mode,
        "scope": str(tender_field("scope", "范围", "技术卷范围", default="") or ""),
        "paper": str(tender_field("paper", "纸张", default="a4") or "a4"),
        "landscape": _as_bool(tender_field("landscape", "横向", default=False)),
        "margin_x_cm": tender_field("margin_x_cm", "margin_x", default=None),
        "margin_y_cm": tender_field("margin_y_cm", "margin_y", default=None),
        "page_limit": page_limit,
    }
    for key in ("margin_x_cm", "margin_y_cm"):
        if tender[key] is None:
            tender[key] = 2.5
        else:
            tender[key] = float(tender[key])

    return {
        "request_id": str(_first(data, "request_id", "id") or ""),
        "standards_profile": copy.deepcopy(data.get("standards_profile")),
        "standard_blocks": copy.deepcopy(data.get("standard_blocks")),
        "synthetic": _as_bool(_first(data, "synthetic")),
        "draft_workspace": _as_bool(
            _first(data, "draft_workspace", "draft", "草稿工作区", "draft_only")
        ),
        "tender": tender,
        "chapters_spec": chapters,
        "requirements": requirements,
        "conditions": conditions,
        "parameters": parameters,
        "mode": mode,
        "source": _normalize_source(data, base_path),
        "layout": copy.deepcopy(layout_raw),
    }


# ---------------------------------------------------------------------------
# 来源加载（工作区或内容包，只取可用模块）
# ---------------------------------------------------------------------------


def load_source_modules(source: dict | str | Path, *, base_dir: Path | str | None = None) -> dict:
    """加载模块工作区或内容包，返回 ``{modules, texts_by_module, source_info}``。

    内容包只保留 ``validate_release`` 的 ``available_module_ids``（已撤销
    模块隔离）；``expected_kind`` 与包实际类型不符时 fail-closed 报错，
    不以公共样例填充（D10）。``source_info`` 不含绝对路径。
    """
    spec = _normalize_source({"source": source}, Path(base_dir) if base_dir else None)
    if not spec:
        raise ComposeError("source_missing", "未给出内容包或模块工作区路径", {})
    expected_kind = spec["expected_kind"]
    path = Path(spec["path"]).resolve()

    is_package = (
        (path / "manifest.json").is_file()
        or path.name == "current.json"
        or (path / "releases").is_dir()
        or (path / "current.json").is_file()
    )
    if not is_package and (expected_kind or spec["source_kind"] in ("package", "content_package")):
        raise ComposeError("package_required", "已指定内容包，拒绝回退到普通工作区", {})
    if is_package:
        try:
            # 仅解析一次 current 指针，校验与加载使用同一发布目录。
            checked = validate_release(path)
        except PackageError as exc:
            raise ComposeError(exc.code, str(exc), exc.details) from exc
        if not checked["ok"]:
            raise ComposeError("package_validation_failed", "内容包校验未通过，停止组稿",
                               {"errors": checked["errors"]})
        release_dir = Path(checked["release_dir"])
        actual_kind = checked.get("package_kind")
        if expected_kind and actual_kind != expected_kind:
            raise ComposeError(
                "package_kind_mismatch",
                f"期望包类型 {expected_kind}，实际 {actual_kind}；拒绝以其他类型包填充本项目（公共样例不得替代私有包）",
                {"expected_kind": expected_kind, "actual_kind": actual_kind},
            )
        try:
            # 工作区读取会重新打开文件，若期间发生修订或撤销，废弃本轮内存结果。
            manifest = release_dir / "manifest.json"
            before = manifest.read_bytes()
            loaded = load_module_workspace(release_dir)
            if validate_release(release_dir) != checked or manifest.read_bytes() != before:
                raise ComposeError("package_changed", "读取期间内容包发生变化，请重新组稿", {})
        except (AlbumError, PackageError) as exc:
            raise ComposeError(exc.code, str(exc), exc.details) from exc
        except OSError as exc:
            raise ComposeError("package_changed", "读取期间内容包文件不可用", {}) from exc
        available = set(checked.get("available_module_ids") or [])
        modules = [m for m in loaded["modules"] if str(m.get("module_id")) in available]
        texts = {
            mid: loaded["texts_by_module"][mid]
            for mid in available
            if mid in loaded["texts_by_module"]
        }
        info = {
            "kind": "package",
            "name": release_dir.name,
            "package_version": checked.get("package_version"),
            "package_kind": actual_kind,
            "available_module_ids": sorted(available),
            "revoked_module_ids": list(checked.get("revoked_module_ids") or []),
        }
        return {"modules": modules, "texts_by_module": texts, "source_info": info}

    try:
        loaded = load_module_workspace(path)
    except AlbumError as exc:
        raise ComposeError(exc.code, str(exc), exc.details) from exc
    return {
        "modules": list(loaded["modules"]),
        "texts_by_module": dict(loaded["texts_by_module"]),
        "source_info": {"kind": "workspace", "name": path.name},
    }


# ---------------------------------------------------------------------------
# 选材、绑定与要求映射（两模式共用）
# ---------------------------------------------------------------------------


def _dedupe_owned(modules: list[dict], selected_ids: list[str], bound_all: dict):
    """重复正文只完整呈现一次（归属规则同 distill.album）。"""
    by_id = {str(m.get("module_id")): m for m in modules}
    catalog_index = {str(m.get("module_id")): i for i, m in enumerate(modules)}
    owners: dict[str, tuple[str, str, int, int]] = {}
    suppressed: dict[tuple[str, str], dict] = {}
    for mid in selected_ids:
        module = by_id[mid]
        blocks = {str(b.get("id")): b for b in module.get("blocks") or []}
        for bid, text in (bound_all.get(mid) or {}).items():
            key = " ".join(str(text).split())
            if not key:
                continue
            source_count = len((blocks.get(bid) or {}).get("sources") or [])
            candidate = (source_count, catalog_index.get(mid, 0))
            existing = owners.get(key)
            if existing is None:
                owners[key] = (mid, bid, source_count, catalog_index.get(mid, 0))
            elif candidate >= (existing[2], existing[3]) and (mid, bid) != (existing[0], existing[1]):
                suppressed[(existing[0], existing[1])] = {
                    "module_id": existing[0],
                    "block_id": existing[1],
                    "owner_module_id": mid,
                    "owner_block_id": bid,
                }
                owners[key] = (mid, bid, source_count, catalog_index.get(mid, 0))
            elif (mid, bid) != (existing[0], existing[1]):
                suppressed[(mid, bid)] = {
                    "module_id": mid,
                    "block_id": bid,
                    "owner_module_id": existing[0],
                    "owner_block_id": existing[1],
                }
    owned = {(mid, bid) for mid, bid, _, _ in owners.values()}
    return owned, suppressed


def _module_block_order(module: dict, texts: dict[str, str]) -> list[str]:
    visual_blocks = [str(b) for b in (module.get("visual") or {}).get("blocks") or []]
    ordered = [b for b in visual_blocks if b in texts]
    ordered += [b for b in texts if b not in ordered]
    return ordered


def _theme_of(req: dict, matched_modules: list[dict]) -> str:
    if req.get("title"):
        return req["title"]
    if req.get("topics"):
        return req["topics"][0]
    first = re.split(r"[，。；！？\n]", req.get("text") or "", maxsplit=1)[0].strip()
    if first:
        return first[:24]
    if matched_modules and matched_modules[0].get("topics"):
        return str(matched_modules[0]["topics"][0])
    return req.get("req_id") or "未命名要求"


def _match_modules(req: dict, selected_modules: list[dict], bound_all: dict) -> list[str]:
    """按显式 module_ids 或主题/正文关键词给要求匹配已选模块（保序确定性）。"""
    by_id = {str(m.get("module_id")): m for m in selected_modules}
    if req.get("module_ids"):
        return [mid for mid in req["module_ids"] if mid in by_id]
    scored: list[tuple[int, int, str]] = []
    catalog_index = {str(m.get("module_id")): i for i, m in enumerate(selected_modules)}
    needles = [str(t) for t in req.get("topics") or []]
    if req.get("title"):
        needles.append(req["title"])
    for module in selected_modules:
        mid = str(module.get("module_id"))
        topics = [str(t) for t in module.get("topics") or []]
        score = 0
        for needle in needles:
            if needle and any(needle == t or needle in t or t in needle for t in topics):
                score += 3
        text = req.get("text") or ""
        for topic in topics:
            if topic and topic in text:
                score += 2
        # 不做正文关键词兜底：主题词出现在别的模块正文里（如通病句提到屋面防水）
        # 不构成该要求对该模块的匹配，避免误选；匹配只认 topics 与要求文本。
        if score > 0:
            scored.append((-score, catalog_index.get(mid, 0), mid))
    scored.sort()
    return [mid for _neg, _idx, mid in scored]


def _gap_entry(req: dict, theme: str, *, code: str, reason: str, needed: list[str], next_step: str) -> dict:
    return {
        "req_id": req["req_id"],
        "theme": theme,
        "text": req.get("text") or "",
        "mandatory": bool(req.get("mandatory")),
        "category": req.get("category") or "",
        "criterion_id": req.get("criterion_id") or "",
        "criteria_refs": list(req.get("criteria_refs") or []),
        "code": code,
        "reason": reason,
        "needed_materials": needed,
        "next_step": next_step,
    }


def _snippet(text: str, limit: int = 48) -> str:
    return " ".join(str(text).split())[:limit]


def plan_composition(
    request: dict | str | Path,
    modules: list[dict] | None = None,
    texts_by_module: dict[str, dict[str, str]] | None = None,
    *,
    source: dict | str | Path | None = None,
    base_dir: Path | str | None = None,
) -> dict:
    """组稿规划（纯计算，不写文件）：选材→绑定→要求映射→章节组装→缺口。

    ``modules/texts_by_module`` 可直接传入（与 ``distill.album`` 同口径的
    工作区加载结果）；缺省时按请求 ``source`` 加载工作区/内容包。规划中
    的章节按请求指定顺序或要求首次出现顺序组装，章节序号只是文件命名与
    显示序号，不作选材逻辑。
    """
    req_norm = normalize_request(request, base_dir=base_dir)
    declared = req_norm.get("source") or {}
    if source is not None:
        override = _normalize_source({"source": source}, Path(base_dir).resolve() if base_dir else None)
        if declared.get("expected_kind"):
            if override.get("expected_kind") not in (None, declared["expected_kind"]):
                raise ComposeError("package_kind_mismatch", "覆盖路径与请求的内容包类型冲突", {})
            override["expected_kind"] = declared["expected_kind"]
        if declared.get("source_kind") in ("package", "content_package"):
            override["source_kind"] = "package"
        req_norm["source"] = override
    spec = req_norm.get("source") or {}
    if modules is not None and (spec.get("expected_kind") or spec.get("source_kind") in ("package", "content_package")):
        raise ComposeError("package_required", "请求要求校验内容包，拒绝用内存模块替代", {})
    source_info: dict = {"kind": "provided_modules", "name": "in_memory"}
    if modules is None:
        if not req_norm.get("source"):
            raise ComposeError(
                "source_missing",
                "composition request 未给出 source（内容包或模块工作区路径），且未传入 modules/texts_by_module",
                {},
            )
        loaded = load_source_modules(req_norm["source"])
        modules = loaded["modules"]
        texts_by_module = loaded["texts_by_module"]
        source_info = loaded["source_info"]
    elif texts_by_module is None:
        texts_by_module = {}

    # 只用可复用且正文非空的模块选材；其余逐个登记排除原因（不凑数）。
    usable: list[dict] = []
    unusable: list[dict] = []
    for module in modules:
        mid = str(module.get("module_id") or "")
        count = len((texts_by_module or {}).get(mid) or module.get("blocks") or [])
        if module.get("status") != "reusable":
            unusable.append({"module_id": mid, "reason": f"状态 {module.get('status')} 非 reusable，不作组稿素材"})
        elif count == 0:
            unusable.append({"module_id": mid, "reason": "正文为空模块（无内容块），不计可用、不生成占位正文"})
        else:
            usable.append(module)

    from ..standards.integration import content_check, selection_check

    selection_check(req_norm)
    conditions = list(req_norm["conditions"])
    selection = select_modules(usable, conditions)
    if selection.get("conflicts"):
        raise ComposeError(
            "condition_conflict",
            f"选材互斥冲突 fail-closed，拒绝组稿: {selection['conflicts']}",
            {"conflicts": selection["conflicts"]},
        )
    selected_ids = list(selection.get("selected") or [])
    by_id = {str(m.get("module_id")): m for m in usable}
    selected_set = set(selected_ids)
    # 互斥声明双选时同样阻断（不得把两种做法拼成同一章）。
    mutex_conflicts = []
    for mid in selected_ids:
        for other in by_id[mid].get("mutually_exclusive_with") or []:
            if str(other) in selected_set and str(other) != mid:
                mutex_conflicts.append({"modules": sorted([mid, str(other)])})
    if mutex_conflicts:
        uniq = sorted({tuple(c["modules"]) for c in mutex_conflicts})
        raise ComposeError(
            "condition_conflict",
            f"互斥模块同时被选，fail-closed 拒绝组稿: {[list(u) for u in uniq]}",
            {"conflicts": [{"modules": list(u)} for u in uniq]},
        )
    # 与 distill.album 同口径：互斥对的 requires 同时被项目条件满足（即使
    # excludes 已把两者都排除）也属条件冲突，fail-closed，不静默选边。
    cond_set = {str(c) for c in conditions}
    mutex_pairs: set[tuple[str, str]] = set()
    for module in usable:
        mid = str(module.get("module_id"))
        for other in module.get("mutually_exclusive_with") or []:
            if str(other) != mid and str(other) in by_id:
                mutex_pairs.add(tuple(sorted((mid, str(other)))))  # type: ignore[arg-type]
    requires_conflicts = []
    for left_id, right_id in sorted(mutex_pairs):
        left, right = by_id[left_id], by_id[right_id]
        if all(str(r) in cond_set for r in left.get("requires") or []) and all(
            str(r) in cond_set for r in right.get("requires") or []
        ):
            requires_conflicts.append(
                {
                    "modules": [left_id, right_id],
                    "conflicting_conditions": sorted(
                        {str(c) for c in left.get("requires") or []}
                        | {str(c) for c in right.get("requires") or []}
                    ),
                }
            )
    if requires_conflicts:
        raise ComposeError(
            "condition_conflict",
            f"互斥条件同时命中，fail-closed 拒绝组稿: {requires_conflicts}",
            {"conflicts": requires_conflicts},
        )

    # 草稿资格独立判定：不得再借 reusable 状态伪装成正式素材。
    draft_ids: list[str] = []
    ineligible_drafts: list[str] = []
    for mid in selected_ids:
        module = by_id[mid]
        texts = (texts_by_module or {}).get(mid) or {}
        is_draft = bool(
            module.get("draft_only") is True
            or str(module.get("review_status") or "") in ("unreviewed", "pending_review")
            or str((module.get("review") or {}).get("status") or "")
            in ("unreviewed", "pending_review")
        )
        if not is_draft:
            continue
        draft_ids.append(mid)
        eligible = (
            module.get("draft_only") is True
            and module.get("allow_auto_insert") is False
            and module.get("review_status") in ("pending_review", "unreviewed")
            and "checks" in texts
        )
        if not eligible:
            ineligible_drafts.append(mid)
    draft_workspace = bool(req_norm.get("draft_workspace"))
    if draft_ids and not draft_workspace:
        raise ComposeError(
            "draft_source_rejected",
            "选中模块含未审核草稿，只能用于显式草稿工作区；不得作为正式组稿来源",
            {"module_ids": draft_ids},
        )
    if draft_workspace and ineligible_drafts:
        raise ComposeError(
            "draft_eligibility_failed",
            "草稿工作区含缺少待审/禁用自动入稿标记的模块，拒绝组稿",
            {"module_ids": ineligible_drafts},
        )

    # 同一参数绑定只算一次（两模式共用 bound_all）。
    bound_all: dict[str, dict[str, str]] = {}
    pending: list[dict] = []
    excluded_blocks: list[dict] = []
    for mid in selected_ids:
        try:
            bound = bind_parameters(by_id[mid], (texts_by_module or {}).get(mid, {}), req_norm["parameters"])
        except ModuleDistillError as exc:
            raise ComposeError(exc.code, str(exc), exc.details) from exc
        bound_all[mid] = dict(bound["texts"])
        for item in bound.get("pending") or []:
            entry = dict(item)
            entry["module_id"] = mid
            entry["blocks"] = [f"{mid}/{b}" for b in item.get("blocks") or []]
            params = {
                str(param.get("key")): param
                for param in by_id[mid].get("parameters") or []
            }
            entry["required"] = bool(
                params.get(str(entry.get("key")), {}).get("required", True)
            )
            pending.append(entry)
        for bid in bound.get("excluded_blocks") or []:
            excluded_blocks.append({"module_id": mid, "block_id": bid, "qualified_id": f"{mid}/{bid}"})

    selected_modules = [by_id[mid] for mid in selected_ids]

    gaps: list[dict] = []
    req_coverage: list[dict] = []
    req_by_id: dict[str, dict] = {}
    all_adjudications: list[dict] = []
    all_conflicts: list[dict] = []
    # 先汇总全项目禁用结论，再分配重复块归属，避免其他要求重新引入禁用模块。
    blocked_by_project: dict[str, dict] = {}
    recalls = {}
    for req in req_norm["requirements"]:
        req_by_id[req["req_id"]] = req
        explicit = list(req.get("module_ids") or [])
        topic_matched = _match_modules(req, selected_modules, bound_all)
        adjudication = adjudicate_requirement(
            req,
            selected_modules,
            bound_all,
            candidate_ids=set(topic_matched) | set(explicit),
        )
        for conflict in adjudication["conflicts"]:
            blocked_by_project.setdefault(conflict["module_id"], conflict)
        # 项目禁令检查整个模块，要求响应只采信实际指定的段落。
        if req.get("block_ids"):
            wanted = set(req["block_ids"])
            subset = {
                mid: {bid: text for bid, text in blocks.items()
                      if bid in wanted or f"{mid}/{bid}" in wanted}
                for mid, blocks in bound_all.items()
            }
            adjudication = adjudicate_requirement(
                req, selected_modules, subset, candidate_ids=set(topic_matched) | set(explicit)
            )
            for conflict in adjudication["conflicts"]:
                blocked_by_project.setdefault(conflict["module_id"], conflict)
        all_adjudications.append(adjudication)
        recalls[req["req_id"]] = topic_matched

    eligible_ids = [mid for mid in selected_ids if mid not in blocked_by_project]
    owned, suppressed = _dedupe_owned(usable, eligible_ids, bound_all)
    for req, adjudication in zip(req_norm["requirements"], all_adjudications, strict=True):
        explicit = list(req.get("module_ids") or [])
        topic_matched = recalls[req["req_id"]]
        recalled_ids = [item["module_id"] for item in adjudication["adjudications"]]
        if explicit:
            matched_ids = [mid for mid in dict.fromkeys(explicit) if mid in by_id]
        else:
            matched_ids = list(dict.fromkeys(topic_matched + recalled_ids))
        decisions = {item["module_id"]: item for item in adjudication["adjudications"]}
        blocked_decisions = {
            mid: blocked_by_project[mid]
            for mid in matched_ids
            if mid in blocked_by_project
        }
        conditional_decisions = {
            mid: decisions[mid]
            for mid in matched_ids
            if decisions.get(mid, {}).get("status") == "conditional_unknown"
        }
        effective_matched = [
            mid
            for mid in matched_ids
            if mid not in blocked_by_project and decisions.get(mid, {}).get("status") == "allowed"
        ]
        matched_modules = [by_id[mid] for mid in effective_matched]
        theme = _theme_of(req, matched_modules)
        depth = (req.get("response_depth") or "").strip().lower()
        title_only = depth in _TITLE_ONLY_DEPTHS or "title_only" in depth

        delivered: list[dict] = []
        seen_qualified: set[str] = set()
        contributing: set[str] = set()
        for mid in effective_matched:
            module = by_id[mid]
            for bid in _module_block_order(module, bound_all.get(mid) or {}):
                if req.get("block_ids"):
                    wanted = {str(x) for x in req["block_ids"]}
                    if bid not in wanted and f"{mid}/{bid}" not in wanted:
                        continue
                if (mid, bid) in owned:
                    owner_mid, owner_bid = mid, bid
                elif (mid, bid) in suppressed:
                    owner_mid = suppressed[(mid, bid)]["owner_module_id"]
                    owner_bid = suppressed[(mid, bid)]["owner_block_id"]
                else:
                    continue
                qualified = f"{owner_mid}/{owner_bid}"
                # 即使相同正文归入其他模块，也记住这一模块提供了可用块。
                contributing.add(mid)
                if qualified in seen_qualified:
                    continue
                seen_qualified.add(qualified)
                text = bound_all[owner_mid][owner_bid]
                delivered.append(
                    {
                        "module_id": owner_mid,
                        "block_id": owner_bid,
                        "qualified_id": qualified,
                        "source_module_id": mid,
                        "source_block_id": bid,
                        "text": text,
                        "snippet": _snippet(text),
                    }
                )

        missing_modules = [mid for mid in explicit if mid not in contributing]
        if req["module_match"] == "any" and contributing:
            missing_modules = []

        # 裁决缺口：禁用做法、条件未知或需人工裁决的要求不得计为响应。
        for mid, decision in blocked_decisions.items():
            gaps.append(
                _gap_entry(
                    req,
                    theme,
                    code="forbidden_practice_conflict",
                    reason=(
                        f"候选模块 {mid} 与要求 {decision['req_id']} 冲突"
                        + (f"：{decision['trigger']}" if decision.get("trigger") else "")
                    ),
                    needed=[
                        f"模块 {mid} 中禁用做法的排除措施或替代做法",
                        "项目适用部位与材料体系的核定依据",
                    ],
                    next_step="删除禁用做法或改用符合要求的模块；未解决前该要求不计响应",
                )
            )
        for mid, decision in conditional_decisions.items():
            gaps.append(
                _gap_entry(
                    req,
                    theme,
                    code="conditional_unknown",
                    reason=(
                        f"候选模块 {mid} 的适用条件无法判定"
                        + ("：" + "；".join(decision["unresolved"]) if decision.get("unresolved") else "")
                    ),
                    needed=list(decision.get("unresolved") or [f"模块 {mid} 的部位/材料/例外条件核定"]),
                    next_step="补齐部位、材料体系或例外前提后重跑裁决；本轮不编造适用性",
                )
            )
        manual_review = bool(adjudication["profile"]["manual_review"])
        if manual_review:
            gaps.append(
                _gap_entry(
                    req,
                    theme,
                    code="manual_review_required",
                    reason="要求原文存在双重否定、指代或禁止对象不明，自动裁决不可靠",
                    needed=list(adjudication["profile"]["manual_review_reasons"]),
                    next_step="人工拆分条款并确认对象后重跑；本轮不计响应",
                )
            )

        for conflict in adjudication["conflicts"]:
            item = dict(conflict)
            item["resolved"] = bool(delivered) and item["module_id"] not in explicit
            all_conflicts.append(item)

        adjudication_status = "allowed"
        if any(item["status"] == "conflict" for item in decisions.values()):
            adjudication_status = "conflict"
        elif blocked_decisions:
            adjudication_status = "forbidden"
        elif conditional_decisions or manual_review:
            adjudication_status = "conditional_unknown"

        if delivered and missing_modules:
            gaps.append(_gap_entry(
                req, theme, code="explicit_module_incomplete",
                reason=f"显式指定模块未提供可用正文：{'、'.join(missing_modules)}",
                needed=missing_modules,
                next_step="逐项核对模块、适用条件与正文块，补齐后重跑",
            ))

        figure_gap = None
        if req.get("required_figures"):
            figure_gap = _gap_entry(
                req,
                theme,
                code="missing_figure",
                reason=f"要求指定图表尚未取得：{'、'.join(req['required_figures'])}，不得以示意冒充已核实工程图",
                needed=[f"已核实图表：{'、'.join(req['required_figures'])}（含图位与标注依据）"],
                next_step="取得并核对标注后按预留图号补入；未补入前该要求只记部分响应",
            )
            gaps.append(figure_gap)

        if title_only and delivered:
            gaps.append(
                _gap_entry(
                    req,
                    theme,
                    code="title_only_depth",
                    reason="响应深度仅为标题/大纲，正文措施未视为已响应（只有标题不得记完整响应）",
                    needed=[f"「{theme}」实质正文块（做法、检查、记录，不只是标题）"],
                    next_step="补齐实质正文后重跑组稿；本轮该要求不计响应",
                )
            )
            status = "gap"
            delivered_for_status: list[dict] = []
        elif manual_review:
            status = "gap"
            delivered_for_status = []
        elif not matched_ids:
            if explicit:
                missing_ids = [m for m in explicit if m not in selected_set]
                reason = f"显式指定模块未被条件选中或不存在：{'、'.join(missing_ids)}"
                needed = [f"模块 { '、'.join(missing_ids) } 的适用条件核对结果（当前项目条件未满足 requires 或命中 excludes）"]
                next_step = "核对适用条件后重跑选材，或改用与本项目条件相符的模块；不编造正文"
                code = "explicit_module_not_selected"
            else:
                reason = "无条件适用且主题匹配的可复用模块"
                needed = [
                    f"「{theme}」的可复用模块正文（部位/准备条件、做法、检查、异常处置、交接）",
                    "该模块的适用条件（requires/excludes）与参数依据登记",
                ]
                next_step = "从授权历史资料蒸馏该主题模块并复核为 reusable 后重跑组稿；本轮只记缺口，不生成正文或空标题"
                code = "no_matching_module"
            gaps.append(_gap_entry(req, theme, code=code, reason=reason, needed=needed, next_step=next_step))
            status = "gap"
            delivered_for_status = []
        elif not effective_matched:
            if blocked_decisions:
                reason = "候选模块均因禁用做法被排除，未形成可用响应"
                code = "forbidden_practice_conflict"
            else:
                reason = "候选模块的适用条件无法判定，未形成可用响应"
                code = "conditional_unknown"
            gaps.append(
                _gap_entry(
                    req,
                    theme,
                    code=code,
                    reason=reason,
                    needed=[f"「{theme}」符合要求且适用条件明确的模块正文"],
                    next_step="按裁决未解决项整改后重跑；本轮不生成正文",
                )
            )
            status = "gap"
            delivered_for_status = []
        elif not delivered:
            gaps.append(
                _gap_entry(
                    req,
                    theme,
                    code="no_usable_blocks",
                    reason="匹配模块无可用内容块（指定块不存在或参数缺失被排除）",
                    needed=[f"「{theme}」模块中可用的内容块及缺失参数依据（见 pending）"],
                    next_step="核对块 ID 与参数依据后重跑；参数缺失不得沿用历史旧值",
                )
            )
            status = "gap"
            delivered_for_status = []
        else:
            delivered_for_status = delivered
            status = "partial" if (
                figure_gap
                or missing_modules
                or blocked_decisions
                or conditional_decisions
            ) else "responded"

        if req.get("mandatory") and status == "gap":
            status = "mandatory_gap"
        elif req.get("mandatory") and status == "partial":
            status = "mandatory_partial"

        entry = {
            "req_id": req["req_id"],
            "text": req["text"],
            "title": req.get("title") or "",
            "theme": theme,
            "source_page": req.get("source_page"),
            "mandatory": bool(req.get("mandatory")),
            "category": req.get("category") or "",
            "criterion_id": req.get("criterion_id") or "",
            "criteria_refs": list(req.get("criteria_refs") or []),
            "response_depth": req.get("response_depth") or "",
            "required_figures": list(req.get("required_figures") or []),
            "matched_modules": matched_ids,
            "explicit_module_ids": explicit,
            "adjudication": {
                "status": adjudication_status,
                "manual_review": manual_review,
                "manual_review_reasons": list(adjudication["profile"]["manual_review_reasons"]),
                "blocked_module_ids": sorted(blocked_decisions),
                "conditional_module_ids": sorted(conditional_decisions),
                "compliance_notes": [
                    item["note"] for item in adjudication["compliance_notes"]
                ],
                "clauses": list(adjudication["profile"]["clauses"]),
            },
            "blocks": [
                {
                    "module_id": b["module_id"],
                    "block_id": b["block_id"],
                    "qualified_id": b["qualified_id"],
                    "source_module_id": b["source_module_id"],
                    "source_block_id": b["source_block_id"],
                    "snippet": b["snippet"],
                }
                for b in delivered_for_status
            ],
            "status": status,
            "chapter_id": "",
            "chapter_title": req.get("chapter_title") or "",
            "pages": {},
        }
        if req["module_match"] == "any":
            entry["module_match"] = "any"
        req_coverage.append(entry)
        # 内部字段（渲染用，不直接写入 coverage.json 的 blocks 文本全文之外另存）
        entry["_delivered"] = delivered_for_status
        entry["_theme"] = theme
        entry["_compliance_notes"] = [
            item["note"] for item in adjudication["compliance_notes"]
        ]

    # 待核参数补受影响要求（按来源模块/块反查）；一个变量影响多章时全部标记。
    for item in pending:
        affected: list[str] = []
        qualified_blocks = set(item.get("blocks") or [])
        for cov in req_coverage:
            block_match = any(
                f"{block['source_module_id']}/{block['source_block_id']}" in qualified_blocks
                or block["qualified_id"] in qualified_blocks
                for block in cov.get("_delivered") or []
            )
            module_match = item.get("module_id") in (cov.get("matched_modules") or [])
            if (block_match or module_match) and cov["req_id"] not in affected:
                affected.append(cov["req_id"])
        item["affected_req_ids"] = affected

    # 无法映射到任何要求的必填缺失记项目级阻断，不塞进某一条要求。
    project_blockers: list[dict] = []
    for item in pending:
        if item.get("required") and not item.get("affected_req_ids"):
            project_blockers.append(
                {
                    "key": item.get("key"),
                    "label": item.get("label"),
                    "module_id": item.get("module_id"),
                    "blocks": list(item.get("blocks") or []),
                    "needed_from": item.get("needed_from") or item.get("source"),
                    "reason": "必填参数缺失且无法映射到具体要求，按项目级阻断处理",
                }
            )

    # 章节组装：指定章名/顺序优先；未指定要求按首次出现分组追加，序号不作逻辑。
    cov_by_req = {c["req_id"]: c for c in req_coverage}
    chapters: list[dict] = []
    used_reqs: set[str] = set()

    def _new_chapter(title: str, req_ids: list[str]) -> dict:
        chapter = {
            "chapter_id": f"chapter-{len(chapters) + 1:02d}",
            "title": title,
            "req_ids": list(req_ids),
            "status": "gap",
            "render_blocks": [],
            "pages": {},
        }
        chapters.append(chapter)
        return chapter

    def _fill_chapter(chapter: dict, req_ids: list[str]) -> None:
        for rid in req_ids:
            cov = cov_by_req.get(rid)
            if cov is not None:
                cov["chapter_id"] = chapter["chapter_id"]
                cov["chapter_title"] = chapter["title"]
                used_reqs.add(rid)

    for spec in req_norm["chapters_spec"]:
        if spec.get("req_ids"):
            unknown = [r for r in spec["req_ids"] if r not in cov_by_req]
            if unknown:
                raise ComposeError(
                    "request_invalid",
                    f"指定章节引用了未知 req_id: {'、'.join(unknown)}",
                    {"req_ids": unknown},
                )
            req_ids = [r for r in spec["req_ids"] if r not in used_reqs]
        else:
            req_ids = []
            for cov in req_coverage:
                if cov["req_id"] in used_reqs:
                    continue
                req = req_by_id[cov["req_id"]]
                if req.get("chapter_title") == spec["title"]:
                    req_ids.append(cov["req_id"])
                elif spec.get("module_ids") and set(cov["matched_modules"]) & set(spec["module_ids"]):
                    req_ids.append(cov["req_id"])
                elif spec.get("topics") and set(req.get("topics") or []) & set(spec["topics"]):
                    req_ids.append(cov["req_id"])
        chapter = _new_chapter(spec["title"], req_ids)
        _fill_chapter(chapter, req_ids)

    leftover_groups: list[tuple[str, str, list[str]]] = []
    group_index: dict[str, int] = {}
    for cov in req_coverage:
        if cov["req_id"] in used_reqs:
            continue
        req = req_by_id[cov["req_id"]]
        if req.get("chapter_title"):
            key, title = f"title:{req['chapter_title']}", req["chapter_title"]
        elif cov["matched_modules"]:
            primary = cov["matched_modules"][0]
            key = f"module:{primary}"
            title = cov["_theme"] or primary
        else:
            key, title = f"gap:{cov['req_id']}", cov["_theme"]
        if key not in group_index:
            group_index[key] = len(leftover_groups)
            leftover_groups.append((key, title, []))
        leftover_groups[group_index[key]][2].append(cov["req_id"])
    for _key, title, req_ids in leftover_groups:
        chapter = _new_chapter(title, req_ids)
        _fill_chapter(chapter, req_ids)

    # 渲染块首次呈现归属：同一 qualified 块只在第一个章节完整渲染一次。
    rendered_qualified: set[str] = set()
    for chapter in chapters:
        render_blocks: list[dict] = []
        for rid in chapter["req_ids"]:
            cov = cov_by_req[rid]
            for block in cov.get("_delivered") or []:
                if block["qualified_id"] in rendered_qualified:
                    continue
                rendered_qualified.add(block["qualified_id"])
                render_blocks.append({**block, "req_id": rid})
        chapter["render_blocks"] = render_blocks
        if render_blocks:
            chapter["status"] = "rendered"
        elif any(cov_by_req[r]["status"] in ("responded", "partial", "mandatory_partial") for r in chapter["req_ids"] if r in cov_by_req):
            chapter["status"] = "duplicate_only"
        else:
            chapter["status"] = "gap"

    mandatory_total = sum(1 for c in req_coverage if c["mandatory"])
    mandatory_responded = sum(
        1 for c in req_coverage if c["mandatory"] and c["status"] == "responded"
    )
    responded = sum(1 for c in req_coverage if c["status"] == "responded")
    partial = sum(1 for c in req_coverage if c["status"] in ("partial", "mandatory_partial"))
    required_pending = [item for item in pending if item.get("required")]
    mandatory_ids = {c["req_id"] for c in req_coverage if c["mandatory"]}
    unresolved_conflicts = [item for item in all_conflicts if not item.get("resolved")]
    unresolved_mandatory_conflicts = [
        item for item in unresolved_conflicts if item["req_id"] in mandatory_ids
    ]
    mandatory_required_pending = [
        item
        for item in required_pending
        if set(item.get("affected_req_ids") or []) & mandatory_ids
    ]
    structural = bool(req_coverage) and all(c.get("chapter_id") for c in req_coverage)
    standards = content_check(req_norm, modules, chapters)
    content_ready = bool(
        req_coverage
        and standards["passed"]
        and responded == len(req_coverage)
        and not required_pending
        and not unresolved_conflicts
        and not project_blockers
    )
    mandatory_complete = bool(
        mandatory_total > 0
        and mandatory_responded == mandatory_total
        and not mandatory_required_pending
        and not unresolved_mandatory_conflicts
    )
    summary = {
        "requirements": len(req_coverage),
        "responded": responded,
        "partial": partial,
        "gap": sum(1 for c in req_coverage if c["status"] in ("gap", "mandatory_gap")),
        "mandatory_total": mandatory_total,
        "mandatory_responded": mandatory_responded,
        "mandatory_gap_req_ids": [c["req_id"] for c in req_coverage if c["status"] == "mandatory_gap"],
        "mandatory_partial_req_ids": [c["req_id"] for c in req_coverage if c["status"] == "mandatory_partial"],
        "pending_parameters": len(pending),
        "required_pending_parameters": len(required_pending),
        "project_blockers": len(project_blockers),
        "unresolved_conflicts": len(unresolved_conflicts),
        "gaps": len(gaps),
        "selected_modules": selected_ids,
        "structural_coverage": structural,
        "content_ready": content_ready,
    }
    blocked = bool(
        not standards["passed"]
        or summary["mandatory_gap_req_ids"]
        or summary["mandatory_partial_req_ids"]
        or mandatory_required_pending
        or unresolved_mandatory_conflicts
    )
    # 空要求、未绑定必填与未解决矛盾均不得判完整；release_ready 只由正式导出计算。
    complete = content_ready
    layers = coverage_layers(structural=structural, content=content_ready, release=False)
    draft = {
        "draft_only": bool(draft_ids),
        "workspace": draft_workspace,
        "module_ids": draft_ids,
        "approved": False,
        "formal_manifest": False,
        "release_ready": False,
    }

    bound_blocks = {
        f"{mid}/{bid}": text
        for mid, texts in bound_all.items()
        for bid, text in texts.items()
    }
    flat_adjudications = [
        item
        for group in all_adjudications
        for item in group["adjudications"]
    ]
    return {
        "request": req_norm,
        "standards": standards,
        "private_draft": bool(draft_ids),
        "draft": draft,
        "source_info": source_info,
        "selection": selection,
        "selected": selected_ids,
        "unusable_modules": unusable,
        "excluded_blocks": excluded_blocks,
        "bound": bound_all,
        "bound_blocks": bound_blocks,
        "pending": pending,
        "project_blockers": project_blockers,
        "gaps": gaps,
        "adjudications": flat_adjudications,
        "conflicts": all_conflicts,
        "requirements": req_coverage,
        "chapters": chapters,
        "summary": summary,
        "layers": layers,
        "complete": complete,
        "mandatory_complete": mandatory_complete,
        "blocked": blocked,
        "conditions": conditions,
    }


# ---------------------------------------------------------------------------
# Typst 工程渲染（两模式共用 plan 的 bound blocks）
# ---------------------------------------------------------------------------


def _tender(plan: dict) -> dict:
    return plan["request"]["tender"]


def _render_document_project(plan: dict) -> dict[str, str | bytes]:
    tender = _tender(plan)
    anonymous = tender["bid_mode"] == "anonymous"
    rendered_chapters = [c for c in plan["chapters"] if c.get("render_blocks")]
    esc = escape_typst_literal
    files: dict[str, str | bytes] = {}
    # 先给各渲染章节定文件名，main.typ 才能引用（序号只命名、不作逻辑）。
    for index, chapter in enumerate(rendered_chapters, 1):
        slug = slugify(chapter["title"]) if slugify(chapter["title"]) != "page" else f"chapter-{index:02d}"
        chapter["file"] = f"{index:02d}-{slug}.typ"

    main_lines = [
        "// TenderBlueprint 文字型组稿工程入口（S26 compose，可复制到仓库外，只需 Typst 与系统字体）",
        "// 编译：在本目录执行 `typst compile main.typ`。参数来自 composition request 的 tender/layout。",
        "",
        '#import "base.typ": tb-document',
        "",
        "#show: tb-document.with(",
        f"  title: {json.dumps(tender['title'] or '技术标', ensure_ascii=False)},",
        f"  subtitle: {json.dumps(tender['subtitle'] or tender['scope'] or '', ensure_ascii=False)},",
        f"  tenderer: {json.dumps('' if anonymous else tender['tenderer'], ensure_ascii=False)},",
        f"  date: {json.dumps(tender['date'], ensure_ascii=False)},",
        f"  anonymous: {'true' if anonymous else 'false'},",
        f"  header-text: {json.dumps('' if anonymous else (tender['title'] or ''), ensure_ascii=False)},",
        '  page-numbering: "1",',
        f"  paper: {json.dumps(tender['paper'] or 'a4', ensure_ascii=False)},",
        f"  landscape: {'true' if tender['landscape'] else 'false'},",
        f"  margin-x: {float(tender['margin_x_cm'])},",
        f"  margin-y: {float(tender['margin_y_cm'])},",
        '  font-body: ("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif"),',
        '  font-heading: ("SimHei", "Noto Sans SC", "Source Han Sans", "DejaVu Sans"),',
        "  font-size: 10.5,",
        "  body-leading: 0.9383,",
        "  first-indent: 2,",
        "  show-cover: true,",
        "  show-toc: true,",
        "  heading-bold: true,",
        ")",
        "",
    ]
    for chapter in rendered_chapters:
        main_lines.append(
            '#metadata((chapter_id: '
            + json.dumps(chapter["chapter_id"], ensure_ascii=False)
            + ", title: "
            + json.dumps(chapter["title"], ensure_ascii=False)
            + "))"
        )
        main_lines.append(f'#include "chapters/{chapter["file"]}"')
        main_lines.append("")
    files["main.typ"] = "\n".join(main_lines)

    pending_by_qualified: dict[str, list[dict]] = {}
    for item in plan["pending"]:
        for qualified in item.get("blocks") or []:
            pending_by_qualified.setdefault(str(qualified), []).append(item)

    for index, chapter in enumerate(rendered_chapters, 1):
        fname = chapter["file"]
        lines = [
            "// S26 compose 文字型章节：由 distill.compose 按要求与绑定正文生成（历史文本经转义）。",
            '#import "../components.typ": *',
            '#import "../base.typ": tb-block',
            "",
            f"= {esc(chapter['title'])}",
            "",
        ]
        current_req = None
        chapter_pending: list[dict] = []
        seen_pending_keys: set[str] = set()
        for block in chapter["render_blocks"]:
            if block["req_id"] != current_req:
                current_req = block["req_id"]
                cov = next(c for c in plan["requirements"] if c["req_id"] == current_req)
                sub = cov.get("title") or cov.get("theme") or ""
                if sub and sub != chapter["title"]:
                    lines.append(f"== {esc(sub)}")
                    lines.append("")
            lines.append(f'#tb-block("{block["qualified_id"]}")')
            lines.append(esc(block["text"]))
            lines.append("")
            for item in pending_by_qualified.get(block["qualified_id"], []):
                key = f"{item.get('module_id')}/{item.get('key')}"
                if key not in seen_pending_keys:
                    seen_pending_keys.add(key)
                    chapter_pending.append(item)
            # 来源模块块（被去重归属时）对应的待核也列在归属块处
            source_q = f"{block['source_module_id']}/{block['source_block_id']}"
            for item in pending_by_qualified.get(source_q, []):
                key = f"{item.get('module_id')}/{item.get('key')}"
                if key not in seen_pending_keys:
                    seen_pending_keys.add(key)
                    chapter_pending.append(item)
        # 缺指定图表在本章显式提示（不生成示意冒充、不留空标题）
        cov_by_req = {c["req_id"]: c for c in plan["requirements"]}
        missing_figs: list[str] = []
        for rid in chapter["req_ids"]:
            cov = cov_by_req.get(rid)
            if cov and cov.get("required_figures"):
                missing_figs.extend(cov["required_figures"])
        if missing_figs:
            lines.append(f"== {esc('指定图表待补')}")
            lines.append("")
            fig_text = "以下指定图表尚未取得已核实版本，不以示意冒充，取得后补入对应位置：" + "、".join(missing_figs) + "（见内部缺口清单）。"
            lines.append(esc(fig_text))
            lines.append("")
        compliance_notes: list[str] = []
        for rid in chapter["req_ids"]:
            cov = cov_by_req.get(rid)
            for note in (cov or {}).get("_compliance_notes") or []:
                if note not in compliance_notes:
                    compliance_notes.append(note)
        if compliance_notes:
            lines.append(f"== {esc('禁令响应说明')}")
            lines.append("")
            for note in compliance_notes:
                lines.append(esc(note))
                lines.append("")
        # 私有草稿的项目核对块已逐项列出中文待核标签，内部键仅留在 pending.json。
        if chapter_pending and not plan.get("private_draft"):
            lines.append(f"== {esc('待核参数')}")
            lines.append("")
            lines.append(esc("以下参数在本次输入中缺失，不填历史旧值，取得对应依据后回填："))
            lines.append("")
            for item in chapter_pending:
                label = (
                    f"{item.get('label')}（{item.get('key')}）：影响块 {'、'.join(item.get('blocks') or [])}，"
                    f"所需依据类型为{item.get('needed_from')}。"
                )
                lines.append("+ " + esc(_pending_label_text(label)))
            lines.append("")
        chapter_text = "\n".join(lines)
        if plan.get("private_draft") and len(chapter["render_blocks"]) <= 3:
            # 短章只绑定标题与首段，长章与末尾适用条件仍可自然分页。
            chapter_text = wrap_heading_first_paragraph(chapter_text)
        files[f"chapters/{fname}"] = chapter_text

    files["README.md"] = _project_readme(plan, "document")
    templates_dir = resource_root("templates") / "document"
    for name in ("base.typ", "components.typ"):
        path = templates_dir / name
        if not path.is_file():
            raise ComposeError("template_missing", f"缺少文字型模板文件: {name}", {"file": name})
        files[name] = path.read_bytes()
    return files


def _pending_label_text(label: str) -> str:
    # 参数 key 中的下划线须按普通文本转义（escape_typst_literal 已处理 _），
    # 此处仅保留原样供转义函数处理。
    return label


def _visual_pages(plan: dict) -> list[dict]:
    tender = _tender(plan)
    title = tender["title"] or "技术标"
    subtitle = tender["subtitle"] or tender["scope"] or ""
    meta_parts = []
    if plan["request"].get("synthetic"):
        meta_parts.append("合成示例")
    if tender["date"]:
        meta_parts.append(tender["date"])
    pages: list[dict] = [
        {
            "page_id": "cover",
            "kind": "cover",
            "component": "tb-cover",
            "title": title,
            "kicker": "技术标",
            "subtitle": subtitle,
            "meta": " · ".join(meta_parts),
        },
        {"page_id": "toc", "kind": "toc", "component": "tb-toc-page", "title": "内容目录", "kicker": "目录"},
    ]
    counter = 2
    for chapter in plan["chapters"]:
        if not chapter.get("render_blocks"):
            continue
        counter += 1
        section_id = f"section-{counter:02d}"
        pages.append(
            {
                "page_id": section_id,
                "kind": "section",
                "component": "tb-section-divider",
                "title": chapter["title"],
                "kicker": "章节",
                "subtitle": f"对应要求：{'、'.join(chapter['req_ids']) or '—'}",
                "chapter_id": chapter["chapter_id"],
                "block_ids": [],
            }
        )
        blocks = chapter["render_blocks"]
        chunks = [blocks[i : i + _VISUAL_ITEMS_PER_PAGE] for i in range(0, len(blocks), _VISUAL_ITEMS_PER_PAGE)]
        for chunk_index, chunk in enumerate(chunks):
            counter += 1
            page_title = chapter["title"] if chunk_index == 0 else f"{chapter['title']}（续）"
            page_id = f"{slugify(chapter['chapter_id'])}-checklist-{chunk_index + 1:02d}" if chunk_index else f"{slugify(chapter['chapter_id'])}-checklist"
            note = ""
            cov_by_req = {c["req_id"]: c for c in plan["requirements"]}
            missing_figs: list[str] = []
            compliance_notes: list[str] = []
            for block in chunk:
                cov = cov_by_req.get(block["req_id"])
                if cov:
                    missing_figs.extend(cov.get("required_figures") or [])
                    compliance_notes.extend(cov.get("_compliance_notes") or [])
            if missing_figs:
                note = f"缺指定图表：{'、'.join(dict.fromkeys(missing_figs))}，不得以示意冒充已核实工程图（见缺口清单）。"
            if compliance_notes:
                note = (
                    (note + " " if note else "")
                    + "禁令响应："
                    + " ".join(dict.fromkeys(compliance_notes))
                )
            pages.append(
                {
                    "page_id": page_id,
                    "kind": "checklist",
                    "component": "tb-checklist",
                    "title": page_title,
                    "kicker": "检查清单",
                    "items": [b["text"] for b in chunk],
                    "block_ids": [b["qualified_id"] for b in chunk],
                    "module_id": chunk[0]["module_id"] if chunk else "",
                    "chapter_id": chapter["chapter_id"],
                    "note": note,
                }
            )
    for index, page in enumerate(pages, 1):
        page["file"] = f"{index:02d}-{slugify(page['page_id'])}.typ"
        page["expected_pdf_page"] = index
    toc = next(p for p in pages if p["kind"] == "toc")
    entries = [p for p in pages if p["kind"] != "toc"]
    if plan.get("private_draft"):
        entries = [p for p in entries if p["kind"] == "section"]
    toc["toc_entries"] = [(str(p["title"]), str(p["page_id"])) for p in entries]
    return pages


def _render_visual_project(plan: dict) -> dict[str, str | bytes]:
    pages = _visual_pages(plan)
    plan["_visual_pages"] = pages
    files: dict[str, str | bytes] = {
        "main.typ": render_main_typ(pages),
        "README.md": _project_readme(plan, "visual"),
    }
    for page in pages:
        page_text = render_page_typ(page)
        if page.get("block_ids"):
            # 页首注释标注内容块 qualified_id（仅注释，不改版式渲染），供追溯与页码回填核对。
            first_nl = page_text.find("\n")
            marker = f"// 内容块：{'、'.join(page['block_ids'])}\n"
            page_text = page_text[: first_nl + 1] + marker + page_text[first_nl + 1 :] if first_nl >= 0 else marker + page_text
        files[f"pages/{page['file']}"] = page_text
    templates_dir = resource_root("templates") / "visual"
    template_files = {
        "base.typ": templates_dir / "base.typ",
        "layouts.typ": templates_dir / "layouts.typ",
        "theme.typ": templates_dir / "themes" / "engineering.typ",
    }
    for name, path in template_files.items():
        if not path.is_file():
            raise ComposeError("template_missing", f"缺少图册模板文件: {name}", {"file": name})
        files[name] = path.read_bytes()
    return files


def _project_readme(plan: dict, mode: str) -> str:
    tender = _tender(plan)
    summary = plan["summary"]
    lines = [
        f"# {'文字型' if mode == 'document' else '图册型'}组稿工程（{tender['title'] or '技术标'}，S26 compose）",
        "",
        "由 `distill.compose` 按 composition request 与同一批绑定正文生成；"
        "把本目录整份复制到仓库外，只需 Typst 与系统字体编译：`typst compile main.typ`。",
        "",
        "## 覆盖摘要",
        "",
        f"- 要求 {summary['requirements']} 条：已响应 {summary['responded']}，部分响应 {summary['partial']}，"
        f"缺口 {summary['gap']}；强制未响应 {'、'.join(summary['mandatory_gap_req_ids']) or '无'}。",
        f"- 待核参数 {summary['pending_parameters']} 项（见内部 pending.json）；缺口 {summary['gaps']} 项（见内部 gaps.json）。",
        "- 正文中【待核：…】为缺失参数的显式标记，不填历史旧值；只有标题的章节不生成。",
        "",
    ]
    if plan["gaps"]:
        lines += ["## 缺口（不编造正文）", ""]
        for gap in plan["gaps"]:
            lines.append(f"- `{gap['req_id']}`（{gap['theme']}，{gap['code']}）：{gap['reason']} 建议：{gap['next_step']}。")
        lines.append("")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 页码回填（编译后实际页码：Typst metadata 优先，PDF 文本片段兜底）
# ---------------------------------------------------------------------------


def _normalize_for_search(text: str) -> str:
    text = (
        str(text)
        .replace("\u200b", "")
        .replace("“", '"')
        .replace("”", '"')
        .replace("‘", "'")
        .replace("’", "'")
    )
    return re.sub(r"\s+", "", text)


def index_pdf_text(pdf_path: Path | str, snippets: dict[str, str]) -> dict[str, list[int]]:
    """在已编译 PDF 中按片段定位块页码（归一化空白/零宽/引号后子串匹配）。"""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    page_texts = [_normalize_for_search(page.extract_text() or "") for page in reader.pages]
    found: dict[str, list[int]] = {}
    for qualified, snippet in snippets.items():
        needle = _normalize_for_search(snippet)
        if len(needle) < 8:
            continue
        pages = [i + 1 for i, text in enumerate(page_texts) if needle in text]
        if pages:
            found[qualified] = pages
    return found


def index_typst_metadata(project_dir: Path | str) -> dict:
    """复用 document 构建的 metadata 页索引机制（``typst eval query(metadata)``）。

    返回 ``{"blocks": {qualified: [pages]}, "pages": {page_id: [pages]}}``；
    无 typst 或 eval 失败返回空 dict（调用方再用文本片段回填）。
    """
    project = Path(project_dir)
    main_typ = project / "main.typ"
    if not main_typ.is_file():
        return {}
    typst = shutil.which("typst")
    if not typst:
        return {}
    expression = "query(metadata).map(it => (value: it.value, page: it.location().page()))"
    try:
        proc = subprocess.run(
            [typst, "eval", expression, "--format", "json", "--in", str(main_typ)],
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except Exception:
        return {}
    if proc.returncode != 0:
        return {}
    try:
        raw = json.loads(proc.stdout or "null")
    except json.JSONDecodeError:
        return {}
    blocks: dict[str, list[int]] = {}
    pages: dict[str, list[int]] = {}
    for record in raw or []:
        if not isinstance(record, dict) or not isinstance(record.get("page"), int):
            continue
        value = record.get("value")
        page = int(record["page"])
        if isinstance(value, dict) and value.get("block_id"):
            blocks.setdefault(str(value["block_id"]), []).append(page)
        elif isinstance(value, str):
            pages.setdefault(value, []).append(page)
    for mapping in (blocks, pages):
        for key in mapping:
            mapping[key] = sorted(set(mapping[key]))
    return {"blocks": blocks, "pages": pages}


def backfill_coverage(coverage: dict, pages_by_mode: dict[str, dict[str, list[int]]]) -> dict:
    """把 ``{mode: {qualified_block: [pages]}}`` 回填进 coverage 副本。

    要求与章节的页码取其块实际出现页的并集（排序去重）；回填后
    ``page_basis`` 标为 compiled，并按页限在 summary 中标超限模式。
    """
    result = copy.deepcopy(coverage)
    modes = list(result.get("modes") or [])
    page_counts = result.get("summary", {}).get("page_counts") or {}
    for mode, block_pages in pages_by_mode.items():
        if mode not in modes:
            modes.append(mode)
        for req in result.get("requirements") or []:
            pages: set[int] = set()
            for block in req.get("blocks") or []:
                pages.update(block_pages.get(block.get("qualified_id") or "", []))
            req.setdefault("pages", {})[mode] = sorted(pages)
        for chapter in result.get("chapters") or []:
            pages = set()
            for block in chapter.get("blocks") or []:
                pages.update(block_pages.get(block.get("qualified_id") or "", []))
            chapter.setdefault("pages", {})[mode] = sorted(pages)
        if mode in page_counts:
            # page_counts 由编译方传入真实总页数时保留，否则用最大定位页下界不冒充总页数。
            pass
    result["modes"] = modes
    result["page_basis"] = "compiled_pdf_backfill"
    limit = (result.get("page_limit") or {}).get("limit")
    exceeded = []
    for mode, total in (page_counts or {}).items():
        if limit and isinstance(total, int) and total > int(limit):
            exceeded.append(mode)
    if exceeded or "page_limit_exceeded_modes" not in result.get("summary", {}):
        result.setdefault("summary", {})["page_limit_exceeded_modes"] = exceeded
        if exceeded:
            result["complete"] = False
            result.setdefault("layers", {})["content_ready"] = False
            result["layers"]["release_ready"] = False
            result.setdefault("summary", {})["content_ready"] = False
    return result


def _collect_snippets(coverage: dict) -> dict[str, str]:
    snippets: dict[str, str] = {}
    for req in coverage.get("requirements") or []:
        for block in req.get("blocks") or []:
            qualified = block.get("qualified_id")
            snippet = block.get("snippet") or ""
            if qualified and snippet and qualified not in snippets:
                snippets[qualified] = snippet
    return snippets


def compile_project(project_dir: Path | str) -> Path:
    """仓内/仓外编译单个 Typst 工程（``typst compile main.typ``），返回 PDF 路径。"""
    project = Path(project_dir)
    main_typ = project / "main.typ"
    if not main_typ.is_file():
        raise ComposeError("compile_failed", f"工程缺少 main.typ: {project.name}", {"project": str(project)})
    typst = shutil.which("typst")
    if not typst:
        raise ComposeError("typst_missing", "未找到 typst，无法编译回填页码（请先安装 Typst 或改用仓外编译）", {})
    pdf_path = project / "main.pdf"
    proc = subprocess.run(
        [typst, "compile", "main.typ"],
        cwd=str(project),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if proc.returncode != 0:
        raise ComposeError(
            "compile_failed",
            f"Typst 编译失败（{project.name}）: {(proc.stderr or proc.stdout or '')[:1000]}",
            {"project": str(project)},
        )
    return pdf_path


def compile_and_backfill(out_dir: Path | str) -> dict:
    """编译已写出的组稿工程并把实际页码回填到 ``internal/coverage.json``。

    文字型优先 metadata 索引（与 ``typesetting.document`` 同一机制），
    缺失块用 PDF 文本片段补齐；图册以文本片段定位块页（每页一个物理页，
    metadata 页锚同时可查）。无 typst 时显式报错，不伪造页码。
    """
    root = Path(out_dir).expanduser().resolve()
    coverage_path = root / "internal" / "coverage.json"
    if not coverage_path.is_file():
        raise ComposeError("coverage_missing", "缺少 internal/coverage.json，无法回填页码", {"path": str(coverage_path)})
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    modes = list(coverage.get("modes") or [])
    snippets = _collect_snippets(coverage)
    pages_by_mode: dict[str, dict[str, list[int]]] = {}
    page_counts: dict[str, int] = {}
    for mode in modes:
        if mode not in ("document", "visual"):
            raise ComposeError("mode_invalid", "覆盖报告中的编译模式无效", {})
        project_dir = root / "source" if len(modes) == 1 else root / "source" / mode
        pdf_path = compile_project(project_dir)
        try:
            from pypdf import PdfReader

            page_counts[mode] = len(PdfReader(str(pdf_path)).pages)
        except Exception:
            page_counts[mode] = 0
        found = index_pdf_text(pdf_path, snippets)
        if mode == "document":
            meta = index_typst_metadata(project_dir)
            for qualified, pages in (meta.get("blocks") or {}).items():
                found[qualified] = sorted(set(found.get(qualified, [])) | set(pages))
        pages_by_mode[mode] = found
    updated = backfill_coverage(coverage, pages_by_mode)
    updated.setdefault("summary", {})["page_counts"] = page_counts
    limit = (updated.get("page_limit") or {}).get("limit")
    exceeded = [m for m, total in page_counts.items() if limit and total > int(limit)]
    updated["summary"]["page_limit_exceeded_modes"] = exceeded
    updated["page_limit"] = {
        "limit": limit,
        "pages_by_mode": page_counts,
        "exceeded_modes": exceeded,
    }
    if exceeded:
        updated["complete"] = False
        updated.setdefault("layers", {})["content_ready"] = False
        updated["layers"]["release_ready"] = False
        updated.setdefault("summary", {})["content_ready"] = False
    coverage_path.write_text(
        json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return updated


# ---------------------------------------------------------------------------
# 写出（source/ + internal/）
# ---------------------------------------------------------------------------


def _public_coverage(plan: dict) -> dict:
    tender = _tender(plan)
    mode = plan["request"]["mode"]
    modes = ["document", "visual"] if mode == "both" else [mode]
    visual_pages_by_block: dict[str, list[int]] = {}
    for page in plan.get("_visual_pages") or []:
        for qualified in page.get("block_ids") or []:
            visual_pages_by_block.setdefault(str(qualified), []).append(int(page["expected_pdf_page"]))

    requirements = []
    for cov in plan["requirements"]:
        entry = {k: copy.deepcopy(v) for k, v in cov.items() if not k.startswith("_")}
        pages: dict[str, list[int]] = {}
        if "visual" in modes:
            found: set[int] = set()
            for block in entry.get("blocks") or []:
                found.update(visual_pages_by_block.get(block.get("qualified_id") or "", []))
            pages["visual"] = sorted(found)
        entry["pages"] = pages
        entry["status"] = cov["status"]
        entry["complete_response"] = cov["status"] == "responded"
        requirements.append(entry)

    chapters = []
    for chapter in plan["chapters"]:
        blocks = [
            {
                "module_id": b["module_id"],
                "block_id": b["block_id"],
                "qualified_id": b["qualified_id"],
                "snippet": b["snippet"],
            }
            for b in (chapter.get("render_blocks") or [])
        ]
        pages = {}
        if "visual" in modes:
            found = set()
            for b in blocks:
                found.update(visual_pages_by_block.get(b["qualified_id"], []))
            pages["visual"] = sorted(found)
        chapters.append(
            {
                "chapter_id": chapter["chapter_id"],
                "title": chapter["title"],
                "req_ids": list(chapter["req_ids"]),
                "status": chapter["status"],
                "blocks": blocks,
                "pages": pages,
            }
        )

    summary = copy.deepcopy(plan["summary"])
    summary["page_counts"] = {}
    summary["page_limit_exceeded_modes"] = []
    expected = {}
    if "visual" in modes and plan.get("_visual_pages"):
        expected["visual"] = len(plan["_visual_pages"])
    return {
        "format": "tenderblueprint-composition-coverage",
        "format_version": FORMAT_VERSIONS["composition_coverage"],
        "needs_migration": False,
        "migration_missing": [],
        "request_id": plan["request"].get("request_id") or "",
        "synthetic": bool(plan["request"].get("synthetic")),
        "mode": mode,
        "modes": modes,
        "title": tender["title"] or "",
        "bid_mode": tender["bid_mode"],
        "conditions": list(plan["conditions"]),
        "complete": bool(plan["complete"]),
        "mandatory_complete": bool(plan["mandatory_complete"]),
        "blocked": bool(plan["blocked"]),
        "layers": copy.deepcopy(plan.get("layers") or coverage_layers(
            structural=bool(plan.get("complete")),
            content=bool(plan.get("complete")),
            release=False,
        )),
        "draft": copy.deepcopy(plan.get("draft") or {
            "draft_only": False,
            "workspace": False,
            "module_ids": [],
            "approved": False,
            "formal_manifest": False,
            "release_ready": False,
        }),
        "adjudications": copy.deepcopy(plan.get("adjudications") or []),
        "conflicts": copy.deepcopy(plan.get("conflicts") or []),
        "project_blockers": copy.deepcopy(plan.get("project_blockers") or []),
        "page_basis": "expected_visual_page_order_not_compiled" if "visual" in modes else "not_compiled",
        "page_limit": {
            "limit": tender.get("page_limit"),
            "pages_by_mode": {},
            "expected_pages_by_mode": expected,
            "exceeded_modes": [],
        },
        "summary": summary,
        "selection": {
            "selected": list(plan["selected"]),
            "excluded": (plan["selection"] or {}).get("excluded") or [],
            "unusable_modules": list(plan.get("unusable_modules") or []),
            "conflicts": (plan["selection"] or {}).get("conflicts") or [],
        },
        "source": copy.deepcopy(plan["source_info"]),
        "standards": copy.deepcopy(plan["standards"]),
        "requirements": requirements,
        "chapters": chapters,
    }


_COVERAGE_REQUIRED_11 = (
    "layers",
    "adjudications",
    "conflicts",
    "project_blockers",
    "draft",
)


def load_coverage_report(path: Path | str) -> dict:
    """读取组稿覆盖报告；旧版缺字段时标 needs_migration，不补默认值。"""
    report_path = Path(path).expanduser()
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ComposeError("coverage_unreadable", f"覆盖报告不可读: {report_path.name}", {}) from exc
    except json.JSONDecodeError as exc:
        raise ComposeError("coverage_invalid", f"覆盖报告不是合法 JSON: {exc}", {}) from exc
    if not isinstance(data, dict) or data.get("format") != "tenderblueprint-composition-coverage":
        raise ComposeError("coverage_invalid", "不是组稿覆盖报告", {})
    missing = [
        key for key in _COVERAGE_REQUIRED_11 if key not in data
    ]
    if data.get("format_version") != FORMAT_VERSIONS["composition_coverage"]:
        missing.append("format_version")
    data["needs_migration"] = bool(missing)
    data["migration_missing"] = sorted(set(missing))
    return data


def _write_files(root: Path, files: dict[str, str | bytes]) -> None:
    for relative, content in sorted(files.items()):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="\n")


def compose_modules(
    request: dict | str | Path,
    modules: list[dict],
    texts_by_module: dict[str, dict[str, str]],
    out_dir: Path | str,
    *,
    compile_pdf: bool = False,
    base_dir: Path | str | None = None,
) -> dict:
    """用已加载的模块列表组稿并写出工程（``plan_composition`` 的写出入口）。"""
    plan = plan_composition(request, modules, texts_by_module, base_dir=base_dir)
    return _write_plan(plan, out_dir, compile_pdf=compile_pdf)


def compose(
    request: dict | str | Path,
    out_dir: Path | str,
    *,
    source: dict | str | Path | None = None,
    compile_pdf: bool = False,
    base_dir: Path | str | None = None,
) -> dict:
    """按 composition request 组稿：加载来源→选材绑定→写 source/internal。

    ``compile_pdf=True`` 时写出后仓内编译并回填实际页码（无 typst 显式
    报错）；缺省不编译，coverage 页码为图册预期页序/文字型未编译状态，
    编译后用 ``compile_and_backfill`` 或仓外编译 + ``index_pdf_text`` 回填。
    返回报告含 bound_blocks（仅内存，不落盘全文映射表以外的正文）。
    """
    plan = plan_composition(request, source=source, base_dir=base_dir)
    return _write_plan(plan, out_dir, compile_pdf=compile_pdf)


# 别名：与 album 的 write_* 命名习惯对齐。
write_composition = compose
compose_from_workspace = compose


def _write_plan(plan: dict, out_dir: Path | str, *, compile_pdf: bool = False) -> dict:
    """独立构建并交换整套输出，失败保留上次成果；旧版备份与新稿隔离。"""
    target = Path(out_dir).expanduser()
    if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
        raise ComposeError("output_unowned", "输出目录不能是链接", {})
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not target.is_dir():
        raise ComposeError("output_unowned", "组稿输出必须是独立目录", {})
    if target.exists() and any(target.iterdir()):
        try:
            marker = json.loads((target / "internal" / "coverage.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            marker = None
        if not isinstance(marker, dict) or marker.get("format") != "tenderblueprint-composition-coverage":
            raise ComposeError("output_unowned", "非空目录缺少组稿标记，请使用独立输出目录", {})

    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".compose-") as temp:
        staged = Path(temp) / "result"
        report = _stage_plan(plan, staged, compile_pdf=compile_pdf)
        previous = None
        if target.exists():
            previous = Path(tempfile.mkdtemp(dir=target.parent, prefix=".compose-backup-")) / target.name
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if previous is not None:
                previous.rename(target)
            raise
    report.update(out_dir=str(target), source_dir=str(target / "source"),
                  backup_dir=str(previous) if previous is not None else None)
    return report


def _stage_plan(plan: dict, root: Path, *, compile_pdf: bool) -> dict:
    mode = plan["request"]["mode"]
    modes = ["document", "visual"] if mode == "both" else [mode]
    source_root = root / "source"

    if "document" in modes:
        doc_files = _render_document_project(plan)
        doc_root = source_root / "document" if mode == "both" else source_root
        _write_files(doc_root, doc_files)
    if "visual" in modes:
        vis_files = _render_visual_project(plan)
        vis_root = source_root / "visual" if mode == "both" else source_root
        _write_files(vis_root, vis_files)

    coverage = _public_coverage(plan)
    internal = root / "internal"
    internal.mkdir(parents=True, exist_ok=True)
    pending_doc = {
        "format": "tenderblueprint-composition-pending",
        "format_version": FORMAT_VERSIONS["composition_pending"],
        "count": len(plan["pending"]),
        "parameters": [
            {
                "key": item.get("key"),
                "label": item.get("label"),
                "type": item.get("type"),
                "unit": item.get("unit") or "",
                "source": item.get("source"),
                "needed_from": item.get("needed_from") or item.get("source"),
                "missing": item.get("missing"),
                "required": bool(item.get("required", True)),
                "module_id": item.get("module_id"),
                "blocks": list(item.get("blocks") or []),
                "affected_req_ids": list(item.get("affected_req_ids") or []),
            }
            for item in plan["pending"]
        ],
    }
    gaps_doc = {
        "format": "tenderblueprint-composition-gaps",
        "format_version": FORMAT_VERSIONS["composition_gaps"],
        "count": len(plan["gaps"]),
        "mandatory_gap_req_ids": list(plan["summary"]["mandatory_gap_req_ids"]),
        "mandatory_partial_req_ids": list(plan["summary"]["mandatory_partial_req_ids"]),
        "project_blockers": copy.deepcopy(plan.get("project_blockers") or []),
        "unresolved_conflicts": [
            item for item in (plan.get("conflicts") or []) if not item.get("resolved")
        ],
        "gaps": copy.deepcopy(plan["gaps"]),
    }
    conflicts_doc = {
        "format": "tenderblueprint-composition-conflicts",
        "format_version": FORMAT_VERSIONS["composition_conflicts"],
        "count": len(plan.get("conflicts") or []),
        "unresolved": len(
            [item for item in (plan.get("conflicts") or []) if not item.get("resolved")]
        ),
        "conflicts": copy.deepcopy(plan.get("conflicts") or []),
    }

    if compile_pdf:
        # 先写临时 internal 供 compile_and_backfill 读取，再整体回填落盘。
        coverage_path = internal / "coverage.json"
        coverage_path.write_text(
            json.dumps(coverage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        coverage = compile_and_backfill(root)

    (internal / "coverage.json").write_text(
        json.dumps(coverage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (internal / "pending.json").write_text(
        json.dumps(pending_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (internal / "gaps.json").write_text(
        json.dumps(gaps_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (internal / "conflicts.json").write_text(
        json.dumps(conflicts_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    draft_manifest = None
    if plan.get("draft", {}).get("draft_only"):
        draft_manifest = {
            "format": "tenderblueprint-composition-draft-manifest",
            "format_version": FORMAT_VERSIONS["composition_coverage"],
            "draft_only": True,
            "approved": False,
            "formal_manifest": False,
            "module_ids": list(plan["draft"].get("module_ids") or []),
            "coverage_sha256": hashlib.sha256(
                (internal / "coverage.json").read_bytes()
            ).hexdigest(),
            "notice": "本清单仅用于本机草稿预览，不得与发布包或正式交付清单互认。",
        }
        (internal / "draft_manifest.json").write_text(
            json.dumps(draft_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return {
        "ok": True,
        "out_dir": str(root),
        "source_dir": str(source_root),
        "mode": mode,
        "modes": modes,
        "complete": bool(coverage.get("complete")),
        "mandatory_complete": bool(coverage.get("mandatory_complete")),
        "blocked": bool(coverage.get("blocked")),
        "layers": copy.deepcopy(coverage.get("layers") or {}),
        "draft": copy.deepcopy(coverage.get("draft") or {}),
        "summary": copy.deepcopy(plan["summary"]),
        "coverage": coverage,
        "pending": pending_doc,
        "gaps": gaps_doc,
        "conflicts": conflicts_doc,
        "draft_manifest": draft_manifest,
        "bound_blocks": dict(plan["bound_blocks"]),
        "selected": list(plan["selected"]),
        "chapters": copy.deepcopy(plan["chapters"]),
    }


__all__ = [
    "MODES",
    "ComposeError",
    "backfill_coverage",
    "compile_and_backfill",
    "compile_project",
    "compose",
    "compose_from_workspace",
    "compose_modules",
    "index_pdf_text",
    "index_typst_metadata",
    "load_source_modules",
    "load_coverage_report",
    "normalize_request",
    "plan_composition",
    "write_composition",
]
