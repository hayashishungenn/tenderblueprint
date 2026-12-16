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

# 既有默认样式（profile=None 时的兼容口径，与 templates/visual 最小工程一致）。
# profile 注入只覆盖传入字段；单个常量不直接冒充完整 profile，缺项经
# resolve_visual_profile 显式标注降级（见下方契约说明）。
PAGE_WIDTH_CM = 33.867
PAGE_HEIGHT_CM = 19.05
PAGE_MARGIN_CM = 1.2
FONT_FALLBACK = ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")
DEFAULT_PROFILE = {
    "version": 1,
    "canvas": {"unit": "pt", "width": 960, "height": 540},
    "margin": {"top": 34.0157, "right": 34.0157, "bottom": 34.0157, "left": 34.0157},
    "colors": {"primary": "#E8A33D", "text": "#12304A", "background": "#FFFFFF"},
    "fonts": {
        "title": list(FONT_FALLBACK),
        "body": list(FONT_FALLBACK),
    },
    "grid": {"columns": 12, "gutter": 14},
}
# 渲染时 profile 实际生效字段的标注键；缺项降级在生成注释与返回值中可见。
PROFILE_FIELDS = ("canvas", "margin", "colors", "fonts", "grid")

_SLUG_RE = re.compile(r"[^a-z0-9-]+")
_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_CM_PER_PT = 2.54 / 72.0
_PT_PER_CM = 72.0 / 2.54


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


def _profile_number(value: object, *, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"样式 profile 字段 {field} 须为数值（pt）: {value!r}")
    return float(value)


def _profile_color(value: object, *, field: str) -> str:
    text = str(value or "")
    if not _COLOR_RE.match(text):
        raise ValueError(f"样式 profile 字段 {field} 须为 #RRGGBB 色值: {value!r}")
    return text


def _profile_fonts(value: object, *, field: str) -> list[str]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError(f"样式 profile 字段 {field} 须为非空字体名数组: {value!r}")
    names = [str(v).strip() for v in value]
    if any(not n for n in names):
        raise ValueError(f"样式 profile 字段 {field} 含空字体名: {value!r}")
    return names


def resolve_visual_profile(profile: dict | None) -> dict:
    """样式 profile v1 解析：合法值覆盖默认，缺项显式降级，非法值报错。

    契约（S99–S102 共享）：``version=1``、``canvas={unit:pt,width,height}``、
    ``margin={top,right,bottom,left}``、``colors={primary,text,background}``
    （``#RRGGBB``）、``fonts={title,body}``（字体名数组）、
    ``grid={columns,gutter}``；所有长度单位为 pt。字段缺失时回落默认并在
    结果 ``_degraded_fields`` 列出，不猜值静默通过；字段存在但非法（版本、
    单位、类型、色值、空字体、非正尺寸、负边距、列数非正）直接报错。
    ``profile=None`` 返回默认口径且 ``_degraded_fields`` 为空（兼容既有路径）。
    """
    if profile is None:
        resolved = json.loads(json.dumps(DEFAULT_PROFILE))
        resolved["_degraded_fields"] = []
        resolved["_source"] = "default"
        return resolved
    if not isinstance(profile, dict):
        raise ValueError(f"样式 profile 必须是对象: {type(profile).__name__}")
    version = profile.get("version")
    if version != 1 or isinstance(version, bool):
        raise ValueError(f"样式 profile 版本不支持（须 version=1）: {version!r}")
    resolved: dict = {"version": 1}
    degraded: list[str] = []

    canvas = profile.get("canvas")
    if canvas is None:
        degraded.append("canvas")
        resolved["canvas"] = dict(DEFAULT_PROFILE["canvas"])
    elif not isinstance(canvas, dict):
        raise ValueError(f"样式 profile 字段 canvas 必须是对象: {canvas!r}")
    else:
        unit = str(canvas.get("unit") or "")
        if unit != "pt":
            raise ValueError(f"样式 profile 字段 canvas.unit 须为 pt: {unit!r}")
        width = _profile_number(canvas.get("width"), field="canvas.width")
        height = _profile_number(canvas.get("height"), field="canvas.height")
        if width <= 0 or height <= 0:
            raise ValueError(f"样式 profile 字段 canvas 宽高须为正数（pt）: {width}x{height}")
        resolved["canvas"] = {"unit": "pt", "width": width, "height": height}

    margin = profile.get("margin")
    if margin is None:
        degraded.append("margin")
        resolved["margin"] = dict(DEFAULT_PROFILE["margin"])
    elif not isinstance(margin, dict):
        raise ValueError(f"样式 profile 字段 margin 必须是对象: {margin!r}")
    else:
        sides = {}
        for side in ("top", "right", "bottom", "left"):
            value = _profile_number(margin.get(side), field=f"margin.{side}")
            if value < 0:
                raise ValueError(f"样式 profile 字段 margin.{side} 不得为负数（pt）: {value}")
            sides[side] = value
        resolved["margin"] = sides

    colors = profile.get("colors")
    if colors is None:
        degraded.append("colors")
        resolved["colors"] = dict(DEFAULT_PROFILE["colors"])
    elif not isinstance(colors, dict):
        raise ValueError(f"样式 profile 字段 colors 必须是对象: {colors!r}")
    else:
        resolved["colors"] = {
            key: _profile_color(colors.get(key), field=f"colors.{key}")
            for key in ("primary", "text", "background")
        }

    fonts = profile.get("fonts")
    if fonts is None:
        degraded.append("fonts")
        resolved["fonts"] = {
            "title": list(DEFAULT_PROFILE["fonts"]["title"]),
            "body": list(DEFAULT_PROFILE["fonts"]["body"]),
        }
    elif not isinstance(fonts, dict):
        raise ValueError(f"样式 profile 字段 fonts 必须是对象: {fonts!r}")
    else:
        resolved["fonts"] = {
            key: _profile_fonts(fonts.get(key), field=f"fonts.{key}")
            for key in ("title", "body")
        }

    grid = profile.get("grid")
    if grid is None:
        degraded.append("grid")
        resolved["grid"] = dict(DEFAULT_PROFILE["grid"])
    elif not isinstance(grid, dict):
        raise ValueError(f"样式 profile 字段 grid 必须是对象: {grid!r}")
    else:
        columns_obj = grid.get("columns")
        if isinstance(columns_obj, bool) or not isinstance(columns_obj, (int, float)):
            raise ValueError(f"样式 profile 字段 grid.columns 须为正整数: {columns_obj!r}")
        columns = int(columns_obj)
        if columns != columns_obj or columns <= 0:
            raise ValueError(f"样式 profile 字段 grid.columns 须为正整数: {columns_obj!r}")
        gutter = _profile_number(grid.get("gutter"), field="grid.gutter")
        if gutter < 0:
            raise ValueError(f"样式 profile 字段 grid.gutter 不得为负数（pt）: {gutter}")
        resolved["grid"] = {"columns": columns, "gutter": gutter}

    resolved["_degraded_fields"] = degraded
    resolved["_source"] = "profile" if not degraded else "profile_degraded"
    # O2 未生效标注：grid 列数/留白当前仅校验未进入布局；其余字段（画布/
    # 四边距/主题色/标题与正文字体）自 S100 修正后真正生效。四边距经
    # tb-visual-page 四元组、title 字体经 tb-title font 参数生效。
    not_applied: list[str] = []
    if "grid" not in degraded and "grid" in profile:
        not_applied.append("grid（仅校验未生效，列数/留白不改变网格布局）")
    resolved["_not_applied_fields"] = not_applied
    return resolved


def _profile_geometry(resolved: dict, *, width_cm=None, height_cm=None, margin_cm=None) -> tuple[float, float, float]:
    canvas_w_pt = float(resolved["canvas"]["width"])
    canvas_h_pt = float(resolved["canvas"]["height"])
    page_w = float(width_cm) if width_cm is not None else canvas_w_pt * _CM_PER_PT
    page_h = float(height_cm) if height_cm is not None else canvas_h_pt * _CM_PER_PT
    cm = float(resolved["margin"]["left"]) if margin_cm is None else float(margin_cm)
    if margin_cm is None:
        page_m = cm * _CM_PER_PT
    else:
        page_m = cm
    return page_w, page_h, page_m


def _profile_theme_typ(resolved: dict) -> str:
    """profile 色值 → theme.typ 四变量（primary/text/background 对应主题口径）。"""
    colors = resolved["colors"]
    return "\n".join(
        [
            f'#let accent = rgb({_string(colors["primary"])})',
            f'#let navy = rgb({_string(colors["text"])})',
            f'#let light = rgb({_string(colors["background"])})',
            f'#let muted = rgb({_string(colors["text"])})',
            "",
        ]
    )


def _figure_caption_parts(page: dict) -> tuple[str, str, str]:
    """大图页图注结构：图号（figure_id/number）、题名（caption）、来源（source）。

    既有 S24 图册页的 caption 已内嵌「图 X-Y」图号与「数据来源：…」口径，
    不再重复拼接 FIG 号或追加缺失标记（保持再生一致）；caption 未含来源
    且无独立 source 字段时显式标注「来源未登记」，不以空行冒充。
    """
    number = str(page.get("figure_id") or page.get("number") or "").strip()
    caption = str(page.get("caption") or "").strip()
    source = str(page.get("source") or page.get("source_note") or "").strip()
    if not number and not caption:
        raise ValueError(f"图册页 {page.get('page_id')!r} 大图页缺少图号与图题（figure_id/caption）")
    if not caption:
        caption = number
    has_embedded_number = bool(re.search(r"图\s*\S+-\d+", caption))
    has_embedded_source = "来源" in caption
    if number and number not in caption and not has_embedded_number:
        caption = f"{number}　{caption}"
    if not source and not has_embedded_source:
        source = "来源未登记（图注缺失项显式标注，不以空行通过）"
    return number, caption, source


def _focus_image_typ(asset: str, *, fit: str = "contain", focus: str = "center") -> str:
    """图像适配：contain 等比完整显示；cover 按焦点裁切并在图注说明（显式参数）。"""
    if fit not in ("contain", "cover"):
        raise ValueError(f"图像适配方式不支持（须 contain/cover）: {fit!r}")
    if focus not in ("center", "top-left", "top", "top-right", "left", "right", "bottom-left", "bottom", "bottom-right"):
        raise ValueError(f"图像裁切焦点不支持: {focus!r}")
    safe = _validate_asset_ref(str(asset))
    rel = f"../{safe}" if safe.startswith("assets/") else safe
    if fit == "contain":
        return f'#image({_string(rel)}, width: 100%)'
    # cover：图槽固定高时满槽裁切，焦点经 place 对齐控制（非静默裁切）。
    return (
        f'place({focus})[image({_string(rel)}, width: 100%, height: 100%, fit: "cover")]'
    )


def render_page_typ(page: dict, *, profile: dict | None = None) -> str:
    """按页计划渲染单个页面文件文本（首行为生成说明注释）。

    ``page`` 形状见 ``distill.album.plan_album_pages``；未知 kind 显式
    抛错，不产出半成品页面。``profile`` 为 v1 样式参数（缺项显式降级、
    非法值报错，见 ``resolve_visual_profile``）；``None`` 走既有默认口径。
    """
    resolved = resolve_visual_profile(profile)
    kind = str(page.get("kind") or "")
    lines = [
        f"// 图册页「{_comment_safe(page.get('title', ''))}」（{_comment_safe(page.get('component', ''))}，"
        f"S24 由 distill.album 编排生成）",
    ]
    if kind == "bigimage":
        lines.append('#import "../base.typ": tb-kicker, tb-title')
        lines.append("")
        lines.append(f"#tb-kicker{_content(page.get('kicker', ''))}")
        # O2 残余修正：大图标题真正透传 profile 标题字体链（tb-title font:）；
        # 无 profile 时 font=None 走全局正文字体回退（既有口径不变）。
        if profile is not None:
            _title_fonts = "(" + ", ".join(_string(f) for f in resolved["fonts"]["title"]) + ")"
            lines.append(
                f"#tb-title({_content(page.get('title', ''))}, font: {_title_fonts})"
            )
        else:
            lines.append(f"#tb-title{_content(page.get('title', ''))}")
        fit = str(page.get("image_fit") or page.get("fit") or "contain")
        focus = str(page.get("image_focus") or page.get("focus") or "center")
        lines.append(_focus_image_typ(str(page["asset"]), fit=fit, focus=focus))
        lines.append("#v(8pt)")
        number, caption, source = _figure_caption_parts(page)
        caption_text = caption
        if fit == "cover":
            caption_text = f"{caption_text}；图像适配：cover 裁切（焦点 {focus}）"
        caption_full = caption_text if not source else f"{caption_text}；{source}"
        lines.append(
            '#align(center)[#text(size: 9pt, fill: rgb("#5B6B7C"))'
            f'{_content(caption_full)}]'
        )
        _ = resolved  # 几何/字体已由 render_main_typ 的包装与字体回退承担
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
        # 宽表续页（B1 修正）：长表在编排层按行显式分片，每片独立物理页
        # （片间 #pagebreak()）、续片标题带「（续）」、每片重复表头
        # （模板 table.header(repeat: true)）。物理页数等于片数，不靠
        # Typst 被动续流丢标题/表头；一页一包装口径下目录页码不漂移。
        per_page = page.get("rows_per_page")
        if per_page is not None:
            if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page <= 0:
                raise ValueError(f"图册页 {page.get('page_id')!r} rows_per_page 须为正整数: {per_page!r}")
            if len(rows) > per_page:
                chunks = [rows[i : i + per_page] for i in range(0, len(rows), per_page)]
                for part_index, chunk in enumerate(chunks):
                    if part_index > 0:
                        lines.append("#pagebreak()")
                    chunk_typ = "(" + ", ".join(_content_tuple(list(r)) for r in chunk) + ("," if len(chunk) == 1 else "") + ")"
                    title_text = str(page.get('title', ''))
                    if part_index > 0:
                        title_text = f"{title_text}（续）"
                    lines.append(
                        "#tb-wide-table(\n"
                        f"  {_content(page.get('kicker', '参数与检查'))},\n"
                        f"  {_content(title_text)},\n"
                        f"  {header},\n"
                        f"  {chunk_typ},\n"
                        ")"
                    )
                lines.extend(_note_typst(str(page.get("note") or "")))
            else:
                lines.append(
                    "#tb-wide-table(\n"
                    f"  {_content(page.get('kicker', '参数与检查'))},\n"
                    f"  {_content(page.get('title', ''))},\n"
                    f"  {header},\n"
                    f"  {rows_typ},\n"
                    ")"
                )
                lines.extend(_note_typst(str(page.get("note") or "")))
        else:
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


def render_main_typ(pages: list[dict], *, paper: str = "16:9", width_cm: float | None = None, height_cm: float | None = None, margin_cm: float | None = None, profile: dict | None = None) -> str:
    """渲染图册入口：指定纸型/比例画布（16:9 为缺省选项）＋逐页包装＋目录锚点。

    ``profile`` 为 v1 样式参数：画布/边距/字体以 profile 为准（显式
    ``width_cm`` 等参数优先）；缺项降级在首行注释标注，不猜值静默通过；
    非法值报错。``profile=None`` 保持既有 16:9 默认口径不变。
    """
    from .delivery import paper_size

    resolved = resolve_visual_profile(profile)
    default_w, default_h = paper_size(paper)
    if profile is not None and width_cm is None and height_cm is None:
        page_w, page_h, page_m = _profile_geometry(
            resolved, margin_cm=margin_cm
        )
    else:
        page_w = float(width_cm) if width_cm is not None else default_w
        page_h = float(height_cm) if height_cm is not None else default_h
        page_m = float(margin_cm) if margin_cm is not None else PAGE_MARGIN_CM
    body_fonts = resolved["fonts"]["body"] if profile is not None else list(FONT_FALLBACK)
    fonts = "(" + ", ".join(_string(f) for f in body_fonts) + ")"
    degraded = resolved.get("_degraded_fields") or []
    lines = [
        "// TenderBlueprint 图册型工程入口（S24，可复制到仓库外，只需 Typst 与系统字体）",
        "// 编译：在本目录执行 `typst compile main.typ`。每页一个 tb-visual-page 包装，",
        "// 包装处 metadata 锚点供目录页以 query 取实际物理页（增删页面后自动更新）。",
    ]
    if profile is not None:
        lines.append(
            f"// 样式 profile v1 已接入（来源 {resolved.get('_source')}；"
            f"降级字段：{', '.join(degraded) if degraded else '无'}）。"
        )
        lines.append(
            f"// 画布 {resolved['canvas']['width']}x{resolved['canvas']['height']}pt；"
            f"正文字体回退：{'、'.join(body_fonts)}；"
            f"标题字体回退：{'、'.join(resolved['fonts']['title'])}。"
        )
        _not_applied = resolved.get("_not_applied_fields") or []
        if _not_applied:
            lines.append(
                f"// 未生效字段（仅校验，几何以其余生效字段为准）：{'；'.join(_not_applied)}。"
            )
    lines.extend(
        [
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
    )
    # O2：profile 四边距经四元组真正生效（tb-visual-page 支持数组 margin）；
    # 显式 margin_cm 参数优先时保持单数值口径。
    if profile is not None and margin_cm is None:
        _m = resolved["margin"]
        margin_typ = (
            f"({_m['top'] * _CM_PER_PT:.4f}, {_m['right'] * _CM_PER_PT:.4f}, "
            f"{_m['bottom'] * _CM_PER_PT:.4f}, {_m['left'] * _CM_PER_PT:.4f})"
        )
    else:
        margin_typ = str(page_m)
    for page in pages:
        slug = slugify(str(page.get("page_id") or "page"))
        fname = str(page.get("file") or f"{slug}.typ")
        # R2.5.25：fname 禁止路径遍历（相对 pages/ 的单文件名）。
        if "/" in fname or "\\" in fname or fname in (".", "..") or ".." in fname.split("/"):
            raise ValueError(f"页面文件名不得含路径穿越: {fname!r}")
        # 标题字体经 tb-title font: 透传（大图页），包装层不设 title-font
        # （已删除死参数，复核 7bcd9fb 退回修正）；其余版式标题走正文链。
        lines.append(
            f'#tb-visual-page(width: {page_w}, height: {page_h}, '
            f'margin: {margin_typ}, number: "1")[ '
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
    "DEFAULT_PROFILE",
    "FONT_FALLBACK",
    "PAGE_HEIGHT_CM",
    "PAGE_MARGIN_CM",
    "PAGE_WIDTH_CM",
    "PROFILE_FIELDS",
    "render_document_figure_snippet",
    "render_main_typ",
    "render_page_typ",
    "resolve_visual_profile",
    "slugify",
]
