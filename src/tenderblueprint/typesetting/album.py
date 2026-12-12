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


def render_page_typ(page: dict) -> str:
    """按页计划渲染单个页面文件文本（首行为生成说明注释）。

    ``page`` 形状见 ``distill.album.plan_album_pages``；未知 kind 显式
    抛错，不产出半成品页面。
    """
    kind = str(page.get("kind") or "")
    lines = [
        f"// 图册页「{page.get('title', '')}」（{page.get('component', '')}，"
        f"S24 由 distill.album 编排生成）",
    ]
    if kind == "bigimage":
        lines.append('#import "../base.typ": tb-kicker, tb-title')
        lines.append("")
        lines.append(f"#tb-kicker{_content(page.get('kicker', ''))}")
        lines.append(f"#tb-title{_content(page.get('title', ''))}")
        asset = str(page["asset"])
        # 页面文件位于 pages/，资产位于工程根 assets/：引用须回退一层（自包含相对路径）。
        asset_rel = f"../{asset}" if asset.startswith("assets/") else asset
        lines.append(f'#image("{asset_rel}", width: 100%)')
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
        rows_typ = "(" + ", ".join(_content_tuple(list(r)) for r in rows) + ")"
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
        items_typ = "(" + ", ".join(f"({_string(v)}, {_string(l)})" for v, l in items) + ")"
        lines.append(
            "#tb-kpi(\n"
            f"  {_content(page.get('kicker', '关键指标'))},\n"
            f"  {_content(page.get('title', ''))},\n"
            f"  {items_typ},\n"
            ")"
        )
        lines.extend(_note_typst(str(page.get("note") or "")))
    else:
        raise ValueError(f"未知图册页类型 kind={kind!r}（页 {page.get('page_id')!r}）")
    lines.append("")
    return "\n".join(lines)


def render_main_typ(pages: list[dict]) -> str:
    """渲染图册入口：固定 16:9 画布＋逐页包装＋目录锚点（与最小工程同构）。"""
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
        lines.append(
            f'#tb-visual-page(width: {PAGE_WIDTH_CM}, height: {PAGE_HEIGHT_CM}, '
            f'margin: {PAGE_MARGIN_CM}, number: "1")[ '
        )
        lines.append(f'  #metadata("{page.get("page_id", slug)}") <pg-{slug}>')
        lines.append(f'  #include "pages/{fname}"')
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
