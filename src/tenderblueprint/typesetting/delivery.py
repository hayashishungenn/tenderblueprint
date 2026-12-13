"""S47 双模式交付：同一绑定计划、九页型、目录分页与交付清单（纯逻辑）。

职责边界：只消费已绑定计划（dict），不做选材/参数绑定（归 compose），
不读历史卡片原件，不写文件。文字稿、图册与辅助检查表必须从同一计划
生成；图表记录块 ID、项目变量、依据版本与内容摘要，摘要或依据版本
对不上即视为换版旧图。正式签认与隐私扫描仍归 quality.export。
"""

from __future__ import annotations

import hashlib
import math
import re

MODE_EFFECTIVE = {
    "document": ("document",),
    "visual": ("visual",),
    "both": ("document", "visual"),
    "template": (),
}

NINE_PAGE_KINDS = (
    "flowchart",
    "node_index",
    "construction_steps",
    "multi_compare",
    "quality_defect",
    "equipment_material",
    "site_plan",
    "schedule_resource",
    "inspection_record",
)

PAPER_SIZES = {
    "16:9": (33.867, 19.05),
    "a4-landscape": (29.7, 21.0),
    "a3-landscape": (42.0, 29.7),
    "a4": (21.0, 29.7),
    "a3": (29.7, 42.0),
}

MIN_READABLE_FONT_PT = 8.0
HEADING_LONG_CHARS = 60
NEGATION_MARKERS = ("不得", "禁止", "不应", "严禁", "非", "未", "无")
CONDITION_MARKERS = ("若", "当", "仅", "除非", "方可", "必须", "须")
_SENTENCE_RE = re.compile(r"[^。！？；\n]+[。！？；\n]?")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def effective_modes(mode: str) -> tuple[str, ...]:
    if mode not in MODE_EFFECTIVE:
        raise ValueError(f"未知交付模式: {mode!r}（支持 document/visual/both/template）")
    return MODE_EFFECTIVE[mode]


def content_sha256(text: object) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def paper_size(paper: str) -> tuple[float, float]:
    key = str(paper or "16:9").strip().lower()
    for name, size in PAPER_SIZES.items():
        if name.lower() == key:
            return size
    raise ValueError(f"未知纸型/比例: {paper!r}（支持 {', '.join(PAPER_SIZES)}）")


def validate_fonts(required: list[str] | tuple[str, ...], available: set[str] | list[str]) -> list[str]:
    """缺字体清单（大小写不敏感精确匹配已知字族名）。"""
    have = {str(item).strip().lower() for item in available}
    return [font for font in required if str(font).strip().lower() not in have]


def _err(code: str, message: str, **extra: object) -> dict:
    return {"code": code, "severity": "error", "message": message, **extra}


def _blocks(plan: dict) -> list[dict]:
    out: list[dict] = []
    for chapter in plan.get("chapters") or []:
        for block in chapter.get("render_blocks") or chapter.get("blocks") or []:
            if isinstance(block, dict):
                out.append(block)
    return out


def _block_id(block: dict) -> str:
    return str(block.get("qualified_id") or block.get("block_id") or "")


def figure_record(fig: dict, plan: dict) -> dict:
    """归一图表记录：块 ID、项目变量、依据版本、内容摘要四项齐全才可交付。"""
    basis = str(fig.get("basis_version") or plan.get("basis_version") or "")
    content = fig.get("content")
    if content is None:
        content = "\n".join(
            str(fig.get(key) or "")
            for key in ("caption", "asset", "source", "embedded_text")
        )
    return {
        "figure_id": str(fig.get("figure_id") or fig.get("number") or ""),
        "number": str(fig.get("number") or fig.get("figure_id") or ""),
        "block_id": str(fig.get("block_id") or ""),
        "kind": str(fig.get("kind") or ""),
        "caption": str(fig.get("caption") or ""),
        "asset": str(fig.get("asset") or ""),
        "project_vars": dict(fig.get("project_vars") or plan.get("parameters") or {}),
        "basis_version": basis,
        "content_sha256": content_sha256(content),
    }


def validate_bound_plan(plan: dict) -> dict:
    """同一计划绑定校验：供 build 前与交付前共用，不抛错、汇总问题。"""
    errors: list[dict] = []
    warnings: list[dict] = []
    basis = str(plan.get("basis_version") or "")
    anonymous = str(plan.get("bid_mode") or "") == "anonymous"
    tenderer = str(plan.get("tenderer") or "")
    block_ids = {_block_id(b) for b in _blocks(plan) if _block_id(b)}
    seen_figures: set[str] = set()
    page_w, _page_h = (29.7, 21.0)
    try:
        page_w, _page_h = paper_size(str(plan.get("paper") or "16:9"))
    except ValueError:
        pass
    for fig in plan.get("figures") or []:
        if not isinstance(fig, dict):
            errors.append(_err("figure_record_invalid", "图表记录必须是对象"))
            continue
        record = figure_record(fig, plan)
        fid = record["figure_id"] or record["number"]
        if record["number"] in seen_figures and record["number"]:
            errors.append(_err("figure_number_duplicate", f"图号重复: {record['number']}", figure_id=fid))
        if record["number"]:
            seen_figures.add(record["number"])
        if not record["block_id"]:
            errors.append(_err("figure_block_missing", f"图表 {fid or '?'} 未记录块 ID", figure_id=fid))
        elif record["block_id"] not in block_ids:
            errors.append(_err("figure_block_unknown", f"图表 {fid or '?'} 的块 {record['block_id']} 不在已绑定计划中", figure_id=fid))
        if not record["basis_version"]:
            errors.append(_err("figure_basis_missing", f"图表 {fid or '?'} 未记录依据版本", figure_id=fid))
        elif basis and record["basis_version"] != basis:
            errors.append(_err("figure_stale_basis", f"图表 {fid or '?'} 依据版本 {record['basis_version']} 与计划 {basis} 不一致（换版旧图）", figure_id=fid))
        declared = fig.get("content_sha256")
        if isinstance(declared, str) and declared and declared != record["content_sha256"]:
            errors.append(_err("figure_sha_mismatch", f"图表 {fid or '?'} 内容摘要与记录不一致", figure_id=fid))
        width_pct = fig.get("width_pct")
        if isinstance(width_pct, (int, float)) and width_pct > 100:
            errors.append(_err("figure_too_wide", f"图表 {fid or '?'} 宽度 {width_pct}% 超出行宽", figure_id=fid))
        width_cm = fig.get("width_cm")
        if isinstance(width_cm, (int, float)) and width_cm > page_w:
            errors.append(_err("figure_too_wide", f"图表 {fid or '?'} 宽度 {width_cm}cm 超过页面宽度 {page_w}cm", figure_id=fid))
        if fig.get("required") and not (fig.get("asset") or fig.get("content")):
            errors.append(_err("figure_missing_asset", f"指定图表 {fid or '?'} 缺图（无授权原图资产）", figure_id=fid))
        if fig.get("derived_dimensions"):
            errors.append(_err("unverified_dimension_derived", f"图表 {fid or '?'} 以未核尺寸推算，禁止", figure_id=fid))
        elif (fig.get("dimensions")) and not fig.get("verified_dimensions"):
            errors.append(_err("unverified_dimension", f"图表 {fid or '?'} 含尺寸但未核实，不得推算使用", figure_id=fid))
        if anonymous:
            identity_text = " ".join(str(fig.get(k) or "") for k in ("embedded_text", "caption", "asset", "source"))
            if fig.get("contains_identity") or (tenderer and tenderer in identity_text):
                errors.append(_err("figure_identity_leak", f"图表 {fid or '?'} 含实名/身份信息，暗标阻断", figure_id=fid))
    total_days = plan.get("total_days")
    for row in plan.get("schedule") or []:
        if not isinstance(row, dict):
            continue
        start, duration = row.get("start"), row.get("duration")
        if isinstance(start, (int, float)) and isinstance(duration, (int, float)):
            if start < 0 or duration < 0 or (isinstance(total_days, (int, float)) and start + duration > total_days):
                errors.append(_err("schedule_out_of_range", f"排程行 {row.get('label', '?')} 起止越界（start={start}, duration={duration}, total={total_days}）"))
    step_ids = {str(s) for s in (plan.get("step_ids") or [])}
    relations = plan.get("relations") or []
    if relations and step_ids:
        for rel in relations:
            if not isinstance(rel, dict):
                continue
            for side in ("from", "to", "source", "target"):
                value = rel.get(side)
                if value is not None and str(value) not in step_ids:
                    errors.append(_err("flow_relation_unknown", f"工序关系引用未知步骤: {value}"))
    for chapter in plan.get("chapters") or []:
        title = str(chapter.get("title") or "")
        if len(title) > HEADING_LONG_CHARS:
            warnings.append({"code": "heading_too_long", "severity": "warning", "message": f"章节标题过长（{len(title)} 字）: {title[:30]}…", "chapter_id": chapter.get("chapter_id")})
    return {"errors": errors, "warnings": warnings, "ok": not errors}


def _ids_of(items: object) -> set[str]:
    out: set[str] = set()
    for item in items or []:  # type: ignore[union-attr]
        if isinstance(item, dict):
            value = item.get("qualified_id") or item.get("block_id") or item.get("block_ids") or ""
            if isinstance(value, list):
                out.update(str(v) for v in value)
            elif value:
                out.add(str(value))
        elif item:
            out.add(str(item))
    return out


def assert_same_binding(plan: dict, *, document_blocks=None, visual_pages=None, checklist_pages=None) -> dict:
    """文字/图册/检查表三方块集合必须与计划完全一致（同一已绑定计划）。"""
    expected = {_block_id(b) for b in _blocks(plan) if _block_id(b)}
    errors: list[dict] = []
    for label, items in (("document", document_blocks), ("visual", visual_pages), ("checklist", checklist_pages)):
        if items is None:
            continue
        actual = _ids_of(items)
        if actual != expected:
            errors.append(_err("binding_mismatch", f"{label} 块集合与计划不一致", side=label, missing=sorted(expected - actual), extra=sorted(actual - expected)))
    return {"errors": errors, "ok": not errors}


def build_check_album_pages(plan: dict) -> list[dict]:
    """辅助检查表页：只取计划 render_blocks，禁止重读原卡/原稿分支。

    每页携带 block_ids 与依据版本，供页码回填与签认定位；入参无卡片路径。
    """
    pages: list[dict] = []
    for chapter in plan.get("chapters") or []:
        blocks = [b for b in (chapter.get("render_blocks") or []) if isinstance(b, dict)]
        for index in range(0, len(blocks), 3):
            chunk = blocks[index : index + 3]
            pages.append({
                "page_id": f"{chapter.get('chapter_id', 'chapter')}-check-{index // 3 + 1:02d}",
                "kind": "inspection_record",
                "component": "tb-inspection-page",
                "title": str(chapter.get("title") or ""),
                "chapter_id": chapter.get("chapter_id"),
                "items": [str(b.get("text") or "") for b in chunk],
                "block_ids": [_block_id(b) for b in chunk],
                "basis_version": str(plan.get("basis_version") or ""),
            })
    return pages


def paginate_toc(entries: list[tuple[str, str]], per_page: int = 18) -> list[list[tuple[str, str]]]:
    if per_page <= 0:
        raise ValueError("目录每页条数须为正整数")
    return [entries[i : i + per_page] for i in range(0, len(entries), per_page)] or [[]]


def split_long_text(text: str, *, max_chars: int = 800) -> dict:
    """长文拆分：按句拆，含数值/条件/否定的句子整句保留；单句超限不截断。"""
    sentences = [s for s in _SENTENCE_RE.findall(str(text)) if s.strip()]
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(current) + len(sentence) > max_chars and current:
            chunks.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        chunks.append(current)
    blocked = [
        s for s in sentences
        if len(s) > max_chars
        and (any(mark in s for mark in NEGATION_MARKERS) or any(mark in s for mark in CONDITION_MARKERS) or any(ch.isdigit() for ch in s))
    ]
    return {
        "chunks": chunks,
        "blocked": bool(blocked),
        "blocked_sentences": blocked,
        "reason": "关键句超过单页上限，继续压缩将低于最小可读字号，停止压缩" if blocked else "",
    }


def prune_for_page_limit(blocks: list[dict], *, page_limit: int, chars_per_page: int = 1400) -> dict:
    """页限恰超限时先删重复与非必需，强制与评分证据永不删；产出删改建议。"""
    def chars(block: dict) -> int:
        return len(str(block.get("text") or block.get("content") or ""))
    def pages_of(items: list[dict]) -> int:
        return math.ceil(sum(chars(b) for b in items) / max(1, chars_per_page)) if items else 0
    kept = list(blocks)
    suggestions: list[dict] = []
    def droppable(block: dict) -> bool:
        return not block.get("mandatory") and not block.get("scoring_evidence")
    while pages_of(kept) > page_limit:
        candidates = [b for b in kept if droppable(b) and b.get("duplicate_of")]
        if not candidates:
            candidates = [b for b in kept if droppable(b) and b.get("essential") is False]
        if not candidates:
            candidates = [b for b in kept if droppable(b)]
        if not candidates:
            break
        victim = max(candidates, key=chars)
        kept.remove(victim)
        reason = "重复正文已在别处呈现" if victim.get("duplicate_of") else ("非必需说明" if victim.get("essential") is False else "篇幅删改")
        suggestions.append({"block_id": _block_id(victim) or victim.get("block_id"), "reason": reason, "chars": chars(victim)})
    within = pages_of(kept) <= page_limit
    if not within:
        suggestions.append({"block_id": None, "reason": "仍超页限：强制内容与评分证据已保留，需人工删改或续页审批", "chars": 0})
    return {"kept": kept, "removed": [s["block_id"] for s in suggestions if s["block_id"]], "suggestions": suggestions, "pages_before": pages_of(blocks), "pages_after": pages_of(kept), "within_limit": within}


def build_visual_pages(plan: dict, *, paper: str = "16:9", toc_per_page: int = 18) -> list[dict]:
    """同一计划 → 图册页(含九页型)；图纸只引用授权资产，缺图列清单。"""
    width_cm, height_cm = paper_size(paper)
    tender_title = str(plan.get("title") or "技术标")
    pages: list[dict] = [{
        "page_id": "cover", "kind": "cover", "component": "tb-cover", "title": tender_title,
        "kicker": "技术标", "subtitle": str(plan.get("subtitle") or ""), "meta": str(plan.get("basis_version") or ""),
        "paper": paper, "width_cm": width_cm, "height_cm": height_cm,
    }]
    content_pages: list[dict] = []
    steps = [str(s) for s in (plan.get("steps") or [])]
    if plan.get("relations") and not steps:
        ordered: list[str] = []
        for rel in plan["relations"]:
            if isinstance(rel, dict):
                for side in ("from", "to"):
                    value = rel.get(side)
                    if value is not None and str(value) not in ordered:
                        ordered.append(str(value))
        steps = ordered
    if steps:
        content_pages.append({"page_id": "flowchart", "kind": "flowchart", "component": "tb-arrow-flow", "kicker": "流程图", "title": "工序流程", "steps": steps, "block_ids": [], "basis_version": str(plan.get("basis_version") or "")})
    drawing_figs = [f for f in (plan.get("figures") or []) if isinstance(f, dict) and str(f.get("kind") or "") in ("drawing", "node", "node_index")]
    if drawing_figs:
        assets = [str(f.get("asset") or "") for f in drawing_figs if f.get("asset")]
        missing = [str(f.get("figure_id") or f.get("number") or "?") for f in drawing_figs if not f.get("asset")]
        content_pages.append({"page_id": "node-index", "kind": "node_index", "component": "tb-node-index-page", "kicker": "节点与索引图", "title": "节点与索引图", "assets": assets, "missing_assets": missing, "block_ids": [str(f.get("block_id") or "") for f in drawing_figs], "basis_version": str(plan.get("basis_version") or "")})
    for chapter in plan.get("chapters") or []:
        blocks = [b for b in (chapter.get("render_blocks") or []) if isinstance(b, dict)]
        if not blocks:
            continue
        content_pages.append({"page_id": f"{chapter.get('chapter_id', 'chapter')}-section", "kind": "section", "component": "tb-section-divider", "kicker": "章节", "title": str(chapter.get("title") or ""), "subtitle": "", "chapter_id": chapter.get("chapter_id"), "block_ids": []})
        chunk_pages = build_check_album_pages({"chapters": [chapter], "basis_version": plan.get("basis_version")})
        for page in chunk_pages:
            content_pages.append({"page_id": f"{chapter.get('chapter_id', 'chapter')}-steps-{page['page_id'].rsplit('-', 1)[-1]}", "kind": "construction_steps", "component": "tb-steps-page", "kicker": "施工分步", "title": str(chapter.get("title") or ""), "steps": page["items"], "block_ids": page["block_ids"], "basis_version": str(plan.get("basis_version") or "")})
    for index, comp in enumerate(plan.get("comparisons") or []):
        if isinstance(comp, dict):
            content_pages.append({"page_id": f"compare-{index + 1:02d}", "kind": "multi_compare", "component": "tb-compare-page", "kicker": "多图对照", "title": str(comp.get("title") or "多图对照"), "left_title": str(comp.get("left_title") or ""), "left_body": str(comp.get("left_body") or ""), "right_title": str(comp.get("right_title") or ""), "right_body": str(comp.get("right_body") or ""), "block_ids": comp.get("block_ids") or [], "basis_version": str(plan.get("basis_version") or "")})
    for index, defect in enumerate(plan.get("defects") or []):
        if isinstance(defect, dict):
            content_pages.append({"page_id": f"defect-{index + 1:02d}", "kind": "quality_defect", "component": "tb-defect-page", "kicker": "质量缺陷与纠正", "title": str(defect.get("title") or "质量缺陷与纠正"), "defect": str(defect.get("defect") or ""), "cause": str(defect.get("cause") or ""), "correction": str(defect.get("correction") or ""), "prevention": str(defect.get("prevention") or ""), "block_ids": defect.get("block_ids") or [], "basis_version": str(plan.get("basis_version") or "")})
    materials = plan.get("materials") or []
    if materials:
        content_pages.append({"page_id": "equipment-material", "kind": "equipment_material", "component": "tb-material-page", "kicker": "设备材料", "title": "设备材料", "header": ["设备/材料", "规格", "数量", "依据"], "rows": [[str(c) for c in row] for row in materials if isinstance(row, (list, tuple))], "block_ids": [], "basis_version": str(plan.get("basis_version") or "")})
    site_plan = plan.get("site_plan")
    if isinstance(site_plan, dict):
        content_pages.append({"page_id": "site-plan", "kind": "site_plan", "component": "tb-site-plan-page", "kicker": "现场平面", "title": str(site_plan.get("title") or "现场平面"), "asset": str(site_plan.get("asset") or ""), "missing_assets": list(site_plan.get("missing") or []), "legend": list(site_plan.get("legend") or []), "note": str(site_plan.get("note") or "未核尺寸不推算"), "block_ids": site_plan.get("block_ids") or [], "basis_version": str(plan.get("basis_version") or "")})
    schedule = [r for r in (plan.get("schedule") or []) if isinstance(r, dict)]
    if schedule:
        rows = [(str(r.get("label") or ""), float(r.get("start") or 0), float(r.get("duration") or 0)) for r in schedule]
        content_pages.append({"page_id": "schedule-resource", "kind": "schedule_resource", "component": "tb-schedule-resource-page", "kicker": "进度资源", "title": "进度资源", "rows": rows, "total_days": plan.get("total_days") or 1, "resources": plan.get("resources") or [], "block_ids": [], "basis_version": str(plan.get("basis_version") or "")})
    content_pages.extend(build_check_album_pages(plan))
    toc_chunks = paginate_toc([(str(p.get("title") or p.get("page_id")), str(p.get("page_id"))) for p in content_pages], toc_per_page)
    toc_pages: list[dict] = []
    for index, chunk in enumerate(toc_chunks):
        toc_pages.append({"page_id": "toc" if index == 0 else f"toc-{index + 1:02d}", "kind": "toc", "component": "tb-toc-page", "kicker": "目录" if index == 0 else "目录（续）", "title": "内容目录" if index == 0 else "内容目录（续）", "toc_entries": chunk})
    all_pages = pages + toc_pages + content_pages
    for index, page in enumerate(all_pages, 1):
        page.setdefault("paper", paper)
        page.setdefault("width_cm", width_cm)
        page.setdefault("height_cm", height_cm)
        if page["kind"] != "toc":
            page["expected_pdf_page"] = index
    return all_pages


def wrap_heading_first_paragraph(typst_text: str) -> str:
    """标题与首段绑定：首个标题及其首段以 sticky 块包裹（供组稿替换整章不可断）。"""
    lines = str(typst_text).splitlines()
    heading_idx = next((i for i, line in enumerate(lines) if line.lstrip().startswith("=")), None)
    if heading_idx is None:
        return str(typst_text)
    para_start = heading_idx + 1
    while para_start < len(lines) and not lines[para_start].strip():
        para_start += 1
    para_end = para_start
    while para_end < len(lines) and lines[para_end].strip():
        para_end += 1
    if para_start >= len(lines):
        return str(typst_text)
    wrapped = lines[:heading_idx] + ["#block(sticky: true)[", *lines[heading_idx:para_end], "]"] + lines[para_end:]
    return "\n".join(wrapped)


def build_delivery_manifest(*, mode: str, bid_mode: str, entries: list[dict], page_indexes: dict[str, list[int]] | None = None, review: dict | None = None) -> dict:
    effective = list(effective_modes(mode))
    normalized = []
    for entry in entries:
        item = dict(entry)
        item.setdefault("kind", "")
        normalized.append(item)
    return {
        "format": "tenderblueprint-delivery-manifest",
        "format_version": "1.0",
        "delivery_mode": mode,
        "effective_modes": effective,
        "bid_mode": bid_mode,
        "entries": normalized,
        "page_indexes": {k: list(v) for k, v in (page_indexes or {}).items()},
        "review": dict(review or {}),
    }


def validate_delivery_manifest(manifest: object, *, expected_mode: str, expected_entries: list[dict] | None = None, tenderer: str = "") -> dict:
    """按有效模式核对交付清单：残留旧模式、摘要/页数不符、缺页越界、暗标信息均阻断。"""
    errors: list[dict] = []
    if not isinstance(manifest, dict):
        return {"errors": [_err("delivery_manifest_invalid", "交付清单必须是对象")], "ok": False}
    effective = set(effective_modes(expected_mode))
    if manifest.get("delivery_mode") != expected_mode:
        errors.append(_err("delivery_mode_mismatch", f"交付清单模式 {manifest.get('delivery_mode')!r} 与期望 {expected_mode!r} 不一致"))
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        return {"errors": errors + [_err("delivery_entries_invalid", "交付清单 entries 必须是数组")], "ok": False}
    by_kind = {str(e.get("kind")): e for e in entries if isinstance(e, dict)}
    for kind in effective:
        if kind not in by_kind:
            errors.append(_err("delivery_entry_missing", f"有效模式 {kind} 缺交付条目", kind=kind))
    for kind in by_kind:
        if kind not in effective:
            errors.append(_err("delivery_residual_mode", f"旧模式残留条目: {kind}（当前有效模式 {sorted(effective)}）", kind=kind))
    expected_by_kind = {str(e.get("kind")): e for e in (expected_entries or []) if isinstance(e, dict)}
    for kind, expected in expected_by_kind.items():
        actual = by_kind.get(kind)
        if actual is None:
            continue
        for field, code in (("sha256", "delivery_sha_mismatch"), ("pages", "delivery_pages_mismatch"), ("output", "delivery_output_mismatch")):
            if expected.get(field) is not None and actual.get(field) != expected.get(field):
                errors.append(_err(code, f"{kind} 条目 {field} 与当前产物不一致", kind=kind))
        if isinstance(actual.get("sha256"), str) and not _SHA_RE.match(str(actual["sha256"])):
            errors.append(_err("delivery_sha_mismatch", f"{kind} 条目 sha256 格式无效", kind=kind))
    anonymous = str(manifest.get("bid_mode") or "") == "anonymous"
    for kind, entry in by_kind.items():
        pages = entry.get("pages")
        index_pages = (manifest.get("page_indexes") or {}).get(kind) if isinstance(manifest.get("page_indexes"), dict) else None
        if isinstance(pages, int) and isinstance(index_pages, list):
            if any(type(p) is not int or not 1 <= p <= pages for p in index_pages):
                errors.append(_err("delivery_page_index_out_of_range", f"{kind} 页码索引越界（页数 {pages}）", kind=kind))
        if anonymous:
            blob = " ".join(str(entry.get(k) or "") for k in ("output", "source_entry", "tenderer", "title"))
            if entry.get("tenderer") or (tenderer and tenderer in blob):
                errors.append(_err("delivery_identity_leak", f"{kind} 条目含暗标身份信息", kind=kind))
    return {"errors": errors, "ok": not errors}


def check_build_binding(*, report: object, mode: str, pdf_pages: int | None, pdf_sha256: str | None = None) -> dict:
    """compose 输出须经 build 正式验证：报告页数/模式须与当前 PDF 一致，禁止复制冒充。"""
    errors: list[dict] = []
    if not isinstance(report, dict):
        return {"errors": [_err("build_report_missing", f"{mode} 缺 build 报告，compose 输出未走正式构建验证")], "ok": False}
    if report.get("mode") != mode:
        errors.append(_err("build_mode_mismatch", f"build 报告模式 {report.get('mode')!r} 与期望 {mode!r} 不一致"))
    if pdf_pages is not None and report.get("pages") != pdf_pages:
        errors.append(_err("build_pages_mismatch", f"build 报告页数 {report.get('pages')} 与 PDF 页数 {pdf_pages} 不一致"))
    if pdf_sha256 is not None and report.get("pdf_sha256") != pdf_sha256:
        errors.append(_err("build_pdf_mismatch", "构建报告未绑定当前 PDF，请重新构建并评审"))
    if report.get("blockers") is not False:
        errors.append(_err("build_blockers", "build 报告存在阻断项"))
    return {"errors": errors, "ok": not errors}


__all__ = [
    "MODE_EFFECTIVE",
    "NINE_PAGE_KINDS",
    "PAPER_SIZES",
    "assert_same_binding",
    "build_check_album_pages",
    "build_delivery_manifest",
    "build_visual_pages",
    "check_build_binding",
    "content_sha256",
    "effective_modes",
    "figure_record",
    "paginate_toc",
    "paper_size",
    "prune_for_page_limit",
    "split_long_text",
    "validate_bound_plan",
    "validate_delivery_manifest",
    "validate_fonts",
    "wrap_heading_first_paragraph",
]
