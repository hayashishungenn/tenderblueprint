"""图册型 Typst 页面渲染（S24）：把编排计划（纯数据）渲染为页面片段。

职责边界（ADR-0046）：只做「计划 dict → Typst 字符串」，不做选材、
参数绑定、缺图/超限诊断与文件写入（归 ``distill.album``）。复用
``templates/visual`` 的既有组件（``base.typ``/``layouts.typ``）与签名，
不改模板；目录页码沿用最小工程的锚点 ``query`` 自动取数做法
（``main.typ`` 每页放 ``#metadata`` 锚点，目录页以实际物理页回填）。

全部历史文本进入内容块前经 ``escape_typst_literal`` 转义（D11）；
KPI 等字符串参数用 JSON 字符串字面量输出。
"""

from __future__ import annotations

import json
import re

from ..distill.modules import escape_typst_literal

# 与 templates/visual 最小工程一致的页面常量（16:9、边距、字体回退）。
PAGE_WIDTH_CM = 33.867
PAGE_HEIGHT_CM = 19.05
PAGE_MARGIN_CM = 1.2
FONT_FALLBACK = ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")

_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def slugify(value: str) -> str:
    """把页 id 归一为 label 安全的 slug（小写字母/数字/连字符）。"""
    slug = _SLUG_RE.sub("-", str(value).lower()).strip("-")
    return slug or "page"


def _content(text: object) -> str:
    """普通文本 → Typst 内容块（先转义，禁止历史文本当指令，D11）。"""
    return f"[{escape_typst_literal(str(text))}]"


def _string(text: object) -> str:
    """普通文本 → Typst 字符串字面量（KPI 数值/标签等字符串参数）。"""
    return json.dumps(str(text), ensure_ascii=False)


def _tuple(items: list[str]) -> str:
    """字符串列表 → Typst 数组字面量（含尾逗号的单元素形态）。"""
    if len(items) == 1:
        return f"({_string(items[0])},)"
    return "(" + ", ".join(_string(i) for i in items) + ")"


def _content_tuple(items: list) -> str:
    """内容块列表 → Typst 数组字面量。"""
    parts = [_content(i) for i in items]
    if len(parts) == 1:
        return f"({parts[0]},)"
    return "(" + ", ".join(parts) + ")"


def _note_typst(note: str) -> list[str]:
    if not note:
        return []
    return [
        "#v(12pt)",
        f'#text(fill: rgb("#3D4B5A"), size: 10pt)[{escape_typst_literal(note)}]',
    ]


def _validate_asset_ref(asset: str) -> str:
    """资产引用路径遍历校验（R2.5.25）：拒绝绝对路径与 ``..`` 穿越。"""
    text = str(asset or "")
    if not text:
        raise ValueError("资产引用不能为空")
    if "\\" in text:
        raise ValueError(f"资产引用不得含反斜杠: {text!r}")
    if text.startswith("/") or text.startswith("//"):
        raise ValueError(f"资产引用不得为绝对路径: {text!r}")
    if re.match(r"^[A-Za-z]:", text):
        raise ValueError(f"资产引用不得为盘符路径: {text!r}")
    parts = text.split("/")
    if any(p == ".." for p in parts):
        raise ValueError(f"资产引用不得含 .. 穿越: {text!r}")
    if any(p == "" for p in parts):
        raise ValueError(f"资产引用不得含空路径段: {text!r}")
    return text


def _comment_safe(value: object) -> str:
    """注释文本换行剥离（R2.5.25）：标题含换行会提前终止 ``//`` 注释行。"""
    return str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _asset_image(asset: str) -> str:
    safe = _validate_asset_ref(str(asset))
    rel = f"../{safe}" if safe.startswith("assets/") else safe
    return f'image({_string(rel)}, width: 100%)'


def _require(page: dict, *fields: str) -> None:
    missing = [f for f in fields if page.get(f) in (None, "", [])]
    if missing:
        raise ValueError(f"图册页 {page.get('page_id')!r} 缺少必填字段: {', '.join(missing)}")


def render_page_typ(page: dict) -> str:
    """按页计划渲染单个页面文件文本（首行为生成说明注释）。

    ``page`` 形状见 ``distill.album.plan_album_pages``；未知 kind 显式
    抛错，不产出半成品页面。
    """
    kind = str(page.get("kind") or "")
    lines = [
        f"// 图册页「{_comment_safe(page.get('title', ''))}」（{_comment_safe(page.get('component', ''))}，"
        f"S24 由 distill.album 编排生成）",
    ]
    if kind == "bigimage":
        lines.append('#import "../base.typ": tb-kicker, tb-title')
        lines.append("")
        lines.append(f"#tb-kicker{_content(page.get('kicker', ''))}")
        lines.append(f"#tb-title{_content(page.get('title', ''))}")
        asset = _validate_asset_ref(str(page["asset"]))
        # 页面文件位于 pages/，资产位于工程根 assets/：引用须回退一层（自包含相对路径）。
        asset_rel = f"../{asset}" if asset.startswith("assets/") else asset
        lines.append(f'#image({_string(asset_rel)}, width: 100%)')
        lines.append("#v(8pt)")
        lines.append(
            '#align(center)[#text(size: 9pt, fill: rgb("#5B6B7C"))'
            f'{_content(page.get("caption", ""))}]'
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
        lines.append("")
        return "\n".join(lines)

    lines.append('#import "../layouts.typ": *')
    lines.append("")
    if kind == "cover":
        lines.append(
            "#tb-cover(\n"
            f"  {_content(page.get('kicker', ''))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content(page.get('subtitle', ''))},\n"
            f"  {_content(page.get('meta', ''))},\n"
            ")"
        )
    elif kind == "toc":
        lines.append(
            "#let page-of(label) = context {\n"
            "  let hits = query(label)\n"
            '  if hits.len() == 0 { "?" } else { str(hits.first().location().page()) }\n'
            "}"
        )
        lines.append("")
        entries = page.get("toc_entries") or []
        entry_lines = [
            f"    ({_content(title)}, page-of(<pg-{slugify(anchor)}>))"
            for title, anchor in entries
        ]
        lines.append(
            "#tb-toc-page(\n"
            f"  {_content(page.get('kicker', '目录'))},\n"
            f"  {_content(page.get('title', '内容目录'))},\n"
            "  (\n" + ",\n".join(entry_lines) + ("," if entry_lines else "") + "\n  ),\n"
            ")"
        )
    elif kind == "section":
        lines.append(
            "#tb-section-divider(\n"
            f"  {_content(page.get('kicker', '章节'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content(page.get('subtitle', ''))},\n"
            ")"
        )
    elif kind == "process":
        lines.append(
            "#tb-process(\n"
            f"  {_content(page.get('kicker', '工序拆解'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content_tuple(list(page.get('steps') or []))},\n"
            ")"
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
    elif kind == "checklist":
        lines.append(
            "#tb-checklist(\n"
            f"  {_content(page.get('kicker', '检查清单'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content_tuple(list(page.get('items') or []))},\n"
            ")"
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
    elif kind == "table":
        header = _content_tuple(list(page.get("header") or []))
        rows = list(page.get("rows") or [])
        # R2.5.25：单元素数组补尾逗号（Typst 单元素须 (x,) 才是 array）。
        rows_typ = "(" + ", ".join(_content_tuple(list(r)) for r in rows) + ("," if len(rows) == 1 else "") + ")"
        lines.append(
            "#tb-table-page(\n"
            f"  {_content(page.get('kicker', '参数与检查'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {header},\n"
            f"  {rows_typ},\n"
            ")"
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
    elif kind == "kpi":
        items = [(str(v), str(l)) for v, l in (page.get("items") or [])]
        items_typ = "(" + ", ".join(f"({_string(v)}, {_string(l)})" for v, l in items) + ("," if len(items) == 1 else "") + ")"
        lines.append(
            "#tb-kpi(\n"
            f"  {_content(page.get('kicker', '关键指标'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {items_typ},\n"
            ")"
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
    elif kind == "flowchart":
        _require(page, "steps")
        lines.append(
            "#tb-arrow-flow(\n"
            f"  {_content(page.get('kicker', '流程图'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content_tuple(list(page.get('steps') or []))},\n"
            ")"
        )
    elif kind == "node_index":
        assets = list(page.get("assets") or [])
        missing = list(page.get("missing_assets") or [])
        if not assets and not missing:
            raise ValueError(f"节点与索引图页 {page.get('page_id')!r} 缺图须给出缺图清单")
        images_typ = "(" + ", ".join(_asset_image(str(a)) for a in assets) + ("," if len(assets) == 1 else "") + ")"
        missing_typ = _tuple([str(m) for m in missing]) if missing else "()"
        lines.append(
            "#tb-node-index-page(\n"
            f"  {_content(page.get('kicker', '节点与索引图'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {images_typ},\n"
            f"  missing: {missing_typ},\n"
            ")"
        )
    elif kind == "construction_steps":
        _require(page, "steps")
        lines.append(
            "#tb-steps-page(\n"
            f"  {_content(page.get('kicker', '施工分步'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content_tuple(list(page.get('steps') or []))},\n"
            ")"
        )
    elif kind == "multi_compare":
        _require(page, "left_title", "left_body", "right_title", "right_body")
        lines.append(
            "#tb-compare-page(\n"
            f"  {_content(page.get('kicker', '多图对照'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content(page.get('left_title', ''))},\n"
            f"  {_content(page.get('left_body', ''))},\n"
            f"  {_content(page.get('right_title', ''))},\n"
            f"  {_content(page.get('right_body', ''))},\n"
            ")"
        )
    elif kind == "quality_defect":
        _require(page, "defect", "correction")
        lines.append(
            "#tb-defect-page(\n"
            f"  {_content(page.get('kicker', '质量缺陷与纠正'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content(page.get('defect', ''))},\n"
            f"  {_content(page.get('cause', ''))},\n"
            f"  {_content(page.get('correction', ''))},\n"
            f"  {_content(page.get('prevention', ''))},\n"
            ")"
        )
    elif kind == "equipment_material":
        _require(page, "header", "rows")
        header = _content_tuple(list(page.get("header") or []))
        _em_rows = list(page.get("rows") or [])
        rows_typ = "(" + ", ".join(_content_tuple(list(r)) for r in _em_rows) + ("," if len(_em_rows) == 1 else "") + ")"
        lines.append(
            "#tb-material-page(\n"
            f"  {_content(page.get('kicker', '设备材料'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {header},\n"
            f"  {rows_typ},\n"
            ")"
        )
    elif kind == "site_plan":
        asset = str(page.get("asset") or "")
        missing = [str(m) for m in (page.get("missing_assets") or page.get("missing") or [])]
        if not asset and not missing:
            raise ValueError(f"现场平面页 {page.get('page_id')!r} 缺图须给出缺图清单")
        image_arg = _asset_image(asset) if asset else "none"
        legend = [str(x) for x in (page.get("legend") or [])]
        missing_typ = _tuple(missing) if missing else "()"
        legend_typ = _tuple(legend) if legend else "()"
        lines.append(
            "#tb-site-plan-page(\n"
            f"  {_content(page.get('kicker', '现场平面'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  image: {image_arg},\n"
            f"  missing: {missing_typ},\n"
            f"  legend: {legend_typ},\n"
            f"  note: {_content(page.get('note') or '未核尺寸不推算')},\n"
            ")"
        )
    elif kind == "schedule_resource":
        _require(page, "rows")
        total = page.get("total_days") or page.get("total-days") or 1
        rows: list[tuple[str, float, float]] = []
        for row in page.get("rows") or []:
            label, start, duration = str(row[0]), float(row[1]), float(row[2])
            if start < 0 or duration < 0 or start + duration > float(total):
                raise ValueError(f"进度资源页 {page.get('page_id')!r} 排程越界: {label} start={start} duration={duration} total={total}")
            rows.append((label, start, duration))
        rows_typ = "(" + ", ".join(f"({_string(l)}, {s:g}, {d:g})" for l, s, d in rows) + ("," if len(rows) == 1 else "") + ")"
        resources = [str(r) for r in (page.get("resources") or [])]
        resources_typ = _tuple(resources) if resources else "()"
        lines.append(
            "#tb-schedule-resource-page(\n"
            f"  {_content(page.get('kicker', '进度资源'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {rows_typ},\n"
            f"  total-days: {float(total):g},\n"
            f"  resources: {resources_typ},\n"
            ")"
        )
    elif kind == "inspection_record":
        _require(page, "items")
        lines.append(
            "#tb-inspection-page(\n"
            f"  {_content(page.get('kicker', '检查记录'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {_content_tuple(list(page.get('items') or []))},\n"
            ")"
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
    else:
        raise ValueError(f"未知图册页类型 kind={kind!r}（页 {page.get('page_id')!r}）")
    lines.append("")
    return "\n".join(lines)


def render_main_typ(pages: list[dict], *, paper: str = "16:9", width_cm: float | None = None, height_cm: float | None = None, margin_cm: float | None = None) -> str:
    """渲染图册入口：指定纸型/比例画布（16:9 为缺省选项）＋逐页包装＋目录锚点。"""
    from .delivery import paper_size

    default_w, default_h = paper_size(paper)
    page_w = float(width_cm) if width_cm is not None else default_w
    page_h = float(height_cm) if height_cm is not None else default_h
    page_m = float(margin_cm) if margin_cm is not None else PAGE_MARGIN_CM
    fonts = "(" + ", ".join(_string(f) for f in FONT_FALLBACK) + ")"
    lines = [
        "// TenderBlueprint 图册型工程入口（S24，可复制到仓库外，只需 Typst 与系统字体）",
        "// 编译：在本目录执行 `typst compile main.typ`。每页一个 tb-visual-page 包装，",
        "// 包装处 metadata 锚点供目录页以 query 取实际物理页（增删页面后自动更新）。",
        "",
        '#import "base.typ": tb-visual-page',
        "",
        "#set text(",
        f"  font: {fonts},",
        "  size: 10pt,",
        '  lang: "zh",',
        '  region: "cn",',
        ")",
        "#set par(leading: 1.2em)",
        "",
    ]
    for page in pages:
        slug = slugify(str(page.get("page_id") or "page"))
        fname = str(page.get("file") or f"{slug}.typ")
        # R2.5.25：fname 禁止路径遍历（相对 pages/ 的单文件名）。
        if "/" in fname or "\\" in fname or fname in (".", "..") or ".." in fname.split("/"):
            raise ValueError(f"页面文件名不得含路径穿越: {fname!r}")
        lines.append(
            f'#tb-visual-page(width: {page_w}, height: {page_h}, '
            f'margin: {page_m}, number: "1")[ '
        )
        lines.append(f'  #metadata({_string(str(page.get("page_id", slug)))}) <pg-{slug}>')
        lines.append(f'  #include {_string("pages/" + fname)}')
        lines.append("]")
        lines.append("")
    return "\n".join(lines)


def render_document_figure_snippet(
    *,
    image_path: str,
    caption: str,
    source: str,
    width: str = "100%",
) -> str:
    """文字型共用同一图的文内引用片段（``tb-image-caption``，图题同页）。

    与图册整页大图引用同一资产文件、图号与来源说明，仅排版位置不同，
    证明两模式共用同一份图表数据（S24/A4）。调用方章节文件须先
    ``#import "../components.typ": *``，图片路径按章节相对位置传入。
    """
    return (
        "#tb-image-caption(\n"
        f'  image({_string(image_path)}, width: {_string(width)}),\n'
        f"  caption: {_content(caption)},\n"
        f"  source: {_content(source)},\n"
        ")"
    )


__all__ = [
    "FONT_FALLBACK",
    "PAGE_HEIGHT_CM",
    "PAGE_MARGIN_CM",
    "PAGE_WIDTH_CM",
    "render_document_figure_snippet",
    "render_main_typ",
    "render_page_typ",
    "slugify",
]
