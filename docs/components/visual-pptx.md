# 可编辑 PPTX（S101）：`interchange/visual_pptx.py`

把图册页计划（`typesetting.delivery.build_visual_pages` 的 `list[dict]`，稳定页序）渲染为 16:9 可编辑 PPTX。标题、正文、表格为真文本/表格对象，图片为独立 Picture，图注为独立可编辑文本；不做整页截图冒充。旧 API `pptx_native.write_pptx`/`inspect_pptx` 保持不变（含模板保留旧页的既有行为），本模块独立实现模板隔离与暗标分离。

## 公开入口（签名稳定，S102/S99 调用）

```python
from tenderblueprint.interchange.visual_pptx import write_visual_pptx, inspect_visual_pptx

report = write_visual_pptx(
    pages,                      # list[dict]，顺序即输出页序
    output_path,
    *,
    profile=None,               # None / dict / JSON 路径（见下）
    asset_root=None,            # 相对资产根；None 时拒绝带图页面
    mode="bid",                 # "bid" 投标版 | "presentation" 述标版
    template_path=None,         # 可选，仅取版式/母版（旧页被隔离）
    slide_numbers=True,
)
report2 = inspect_visual_pptx(path, expected_page_ids=[...])  # 回读对账
```

返回报告关键键：`slide_width_pt/height_pt`、`is_16x9`、`page_ids`（按 `cSld/@name` 回读的页序）、`page_order_ok`、`toc_checks[]`（目录页码与实际 PPTX 页序的逐项对账）、`zip_scan{external_rels, absolute_targets, notes_parts, identity_hits}`、`profile.degraded`、`isolation`、`slides[]`（texts/tables/images/notes_text/shapes_in_bounds）、`errors[]`、`ok`。回读对账失败时 `write_visual_pptx` 抛 `verify_failed`，不返回半成品报告冒充成功。

## 支持页型

与 `typesetting.album.render_page_typ` 同口径的全部 kind：cover、toc、section、flowchart、construction_steps、process、checklist、inspection_record、table、equipment_material、kpi、node_index、site_plan、schedule_resource、multi_compare、quality_defect、bigimage。未知 kind 显式报错并指出页，不丢页、不空白页凑数。每页必须含可编辑文本形状，否则 `page_without_text` 报错（禁止整页截图）。

## 样式 profile v1（Q3 固定口径）

`profile` 接受 `None`、dict 或 JSON 文件路径三种入参。文件不存在的错误码固定为 `profile_file_missing`，JSON 解析失败固定为 `profile_invalid_json`，非 dict/路径固定为 `profile_invalid`。长度单位 pt。

字段：`version=1`、`canvas{unit:pt,width,height}`、`margin{top,right,bottom,left}`、`colors{primary,text,background}`（`#RRGGBB`）、`fonts{title,body}`（字体名数组回退链）、`grid{columns,gutter}`。`None` 或缺失字段按默认（960×540pt、margin 34pt、engineering 主题色、Source Han Sans 回退链、12 列/12pt gutter）降级，并在报告 `profile.degraded` 显式列出字段路径，不猜值。非法值（色值非法、负 margin、margin 和 ≥ 画布、columns<1、gutter<0、unit 非 pt、version 非 1、非数值）显式报错 `profile_invalid`，且不产出文件。

默认回退链取自 `templates/visual/theme.typ` 的 engineering 主题与 `typesetting.album.FONT_FALLBACK` 同源（title/body 均为 Source Han Sans→Noto Sans SC→SimHei→DejaVu Sans）。中文写入 `a:ea` typeface（latin 同步写入）。

`typesetting.album.render_main_typ/render_page_typ` 的 `profile=None` 参数由 S100 支独占补齐（任务书分工 album.py 属 S100）；S101 适配器只依赖缺省兼容（无 profile 走既有 31 版式默认），该跨支依赖待 main 联测收口。生成 profile 的 S99 提取环节完成后，S101 以脱敏 profile 复验同一入口，不直读 S99 私有原件。

## 模板隔离

选用模板版式时（`template_path`）：先清除模板全部旧页（仅解除 presentation 关系，保存时不写出未引用的 slide part，孤儿媒体随之消失），再清核心文档属性（author/lastModifiedBy/title 等全部清空、创建时间改写为当前时刻、revision 归零）、扩展属性（app.xml 的 Company/Manager/HyperlinkBase 清空、Application 改写为 TenderBlueprint、PresentationFormat 改写为 Widescreen (16:9)）、自定义文档属性部件、包级缩略图关系、presentation 级 notesMaster 关系与全部外部关系（hyperlinks 等，含 slideMaster/slideLayout 继承残留），画布强制 profile 的 16:9 尺寸（4:3 模板纠正为 16:9，不静默保留）。与旧 `write_pptx(template_path=...)` 的保留行为不同，两条路径共存、签名与报告键不变。

## 暗标、备注与身份（Q2/Q4/Q5 固定口径）

- 备注入口键固定为 **`notes`**：页 dict 的 `notes` 字段是述标备注唯一入口。`mode="presentation"` 时写入该页 notesSlide；`mode="bid"` 时一律不写（slide 不打开 notesSlide，zip 内无 notesSlides/slide 部件，述标备注哨兵串在全文扫不到）。其余键名（speaker_notes/remark 等）不作为入口，bid/presentation 均不落盘。
- 身份字段：页 dict 含 `tenderer`/`bidder`/`author`/`company` 等身份键（`_IDENTITY_KEYS`）时，`mode="bid"` 直接拒绝渲染（`identity_leak`）；`mode="presentation"` 允许述标口径文本，但模板核心属性仍与 bid 一样清空（两种模式的文档核心属性口径一致，见 zip 级 identity 扫描无非空命中）。
- `asset_root=None` 语义：相对资产引用（`assets/...`）无根可依，直接拒绝带图页面（`asset_root_missing`），不静默读 CWD。带根时先以 album 口径校验引用（禁绝对路径/盘符/`..` 穿越/空段），再 `asset_root` 解析并核存在与根内边界；失败均显式报错且不写文件、不把绝对私有路径写进形状名/描述/公开报告字段。

## 图片与越界

图片等比放入内容区（只限宽高不拉伸），不超出画布（回读逐形状坐标在页内校验，越界 `shape_out_of_bounds`）。超宽表（单列宽 <24pt）显式报错 `table_too_wide`，不静默溢出。`bigimage` 页图为独立 Picture、图注为独立可编辑文本（分离）。缺图声明（`missing_assets`）页面渲染为缺图清单文本，不静默跳过。`schedule_resource` 的 `(label,start,duration)` 任一行 `start+duration>total_days` 报错 `schedule_out_of_range`（与 album 口径一致）。

## SVG 资产（安全子集）

S102 同源计划的资产引用为 `.svg`（`node_index`/`site_plan`/`bigimage`）：本地相对路径的 SVG 经 `interchange/visual_svg.svg_to_png_bytes` 受限光栅化为内存 PNG，再以独立 Picture 嵌入（无外部链接、不写回源文件）。只支持 `rect`（fill/x/y/width/height）与 `text`（x/y/fill/font-size）子集，其余元素忽略并计数，不猜测渲染；根尺寸非法、XML 非法、超限（2MiB/4096px）显式报错。含外部引用（`http:`/`file:`/`href`/`xlink:href`/`@import`/`<image`/`<use`/`<foreignObject`/`<script`/`url(`，标准 `xmlns` 声明除外）时拒绝 `svg_external_ref` 且不产出文件。旧 `write_pptx` 的 `image_path`/`image_bytes` 为 SVG 时走同一转换。S102 仍可按 PNG 口径供图，两条路径互不影响。

## 目录页码口径（CE14）

以 PPTX 实际页序为准（封面为第 1 页），每条目录项在报告 `toc_checks[]` 给出期望页号（按 anchor 在实际页序中的位置）与写入页码并逐项判定 `ok`；不沿用 Typst 的 `expected_pdf_page`（`build_visual_pages` 对 toc 页不设该字段）。目录项与锚点顺序对应 `paginate_toc` 的输入顺序（去掉 cover/toc 后的内容页序）。

## 限制

不写动画/转场（python-pptx 不支持，显式限制，不做 XML 伪造）；页码为静态可编辑文本而非字段域，增删页后需手动更新；图表以真表格/可编辑文本/独立图片呈现，SmartArt/原生图表对象不在本切片内。PowerPoint 实际打开验证为 pending（见 ADR-0049），不得据此宣称与 PowerPoint/WPS 互通已验证。

私有资料严禁进入本模块的入参/日志/报告：报告只含页型、计数与几何，页名落 `cSld/@name` 为 `page_id`（合成计划 ID），不写入原文文件名与绝对路径。
