# 图册型 Typst 组件手册（16:9 逐页排版）

> 适用代码基线：`templates/visual/base.typ`、`templates/visual/layouts.typ`、`templates/visual/themes/*.typ`、`src/tenderblueprint/typesetting/visual.py`（`build --mode visual`）、`src/tenderblueprint/typesetting/album.py` 与 `src/tenderblueprint/distill/album.py`（S24 编排）。以代码为准；不一致处列入第 7 节待修。示例均为合成数据。

## 0. 状态图例

| 标记 | 含义 |
|---|---|
| 原生可用 | 只依赖 Typst 0.15.1 与系统字体即可编译；有最小示例/合成测试编译证据 |
| 依赖可选工具 | 字体、外部成图（SVG/PNG/JPEG 由制图工具产出）等可选依赖；缺图/缺字体按第 5 节处理 |
| 计划实现 | 无此能力（如述标备注、自动裁切焦点封装），不得冒充 |

页型编号 PT-01～PT-12 见 `skills/tenderblueprint/references/authoring/page-types.md`；先定页型与评审问题再选版式，不按版式反向凑内容。

## 1. 两种入口的差异（build --mode visual vs 手工 album/main.typ）

| 维度 | build `--mode visual`（`visual.py`） | 手工入口（最小示例 / S24 `examples/distill-roof/album/main.typ`） |
|---|---|---|
| 配置来源 | `data/visual_config.json`（+ 项目 `data/visual_profiles/`），完整 config 写 `typesetting/visual/visual.json`，`theme` 选定后复制为 `theme.typ` | 常量直填：宽高 33.867×19.05cm、边距 1.2cm、字体数组、页码 `"1"` |
| main 形态 | `#let config = json("visual.json")` + `#set text(font: config.font_family 单字符串, size: config.font_size_pt)` + `par(leading: 1.2em)`，逐页 `#tb-visual-page(width: config.width_cm, ...)` | `#import "base.typ": tb-visual-page` + `#set text(font: ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"), size: 10pt)`，逐页 `#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")` |
| 字体缺失 | `_font_check` 单字体未装 → `font_missing` **error 阻断** | 字体数组回退自动跳过，编译照常（观感漂移，正式须核定） |
| 页面文件 | 项目页面 `.typ` 原样 / `.md` 受限转换复制到 `typesetting/visual/pages/NN-<id>.typ`；含 `#set page` 记 warning 并判 `page_override_detected` **error** | 页面文件自备于 `pages/`，无此拦截，调用方自律不得 `#set page` |
| 资产 | 项目 `assets/`、`plans/` 整树复制进生成目录，页面以 `../assets/...` 引用 | 资产随工程自带，同样相对引用（`../assets/...`） |
| 目录页码 | 无自动取数：调用方按 `build/visual/page-index.json` 物理页填 `(标题, 页码)` 二元组并复核 | 示例/S24：每页包装内 `#metadata("<id>") <pg-<slug>>` 锚点，目录页本地 `page-of` 以 `query` 取实际物理页自动更新（**非模板接口**，勿带入 build 生成目录） |
| 超限/缺图诊断 | 页数上限 `page_limit_exceeded`、页面尺寸 `page_size_mismatch`、标题未检索到 `page_title_not_found`（warning）等 issue | 无自动诊断；内容溢出当页会在 `page()` 内续流到下一物理页（页数被动增加、目录锚点页随之漂移），须人工查页数。S24 编排超限见 §5（仅编排生成路径，非手工/build 路径） |
| 产出 | `build/visual/main.pdf` + `report.json`、`page-index.json` | `typst compile main.typ` 得同目录 `main.pdf`（960×540pt） |

S24 第三条路径（编排生成，不新增 CLI）：`distill.album.write_album_project/write_album_from_workspace` 先内存渲染全部文件，校验通过才落盘，输出与手工入口同构的自包含工程（`main.typ` 用 `typesetting/album.py:render_main_typ` 生成，逐页调用 `render_page_typ`）；模板签名不变。

## 2. 画布、主题与全局约束

- 画布默认 33.867cm × 19.05cm（960×540pt，16:9），边距 1.2cm → 内容区约 31.47cm × 16.65cm。改宽高/边距是 `tb-visual-page` 参数级变更，同册须统一（build 尺寸不一致判 `page_size_mismatch` error）；混排多尺寸未实现。
- 常规版式结构：`kicker`（10pt accent 粗）+ `title`（22pt navy 粗）+ 正文区（10–11pt）。溢出处理总原则（PT 通用规则）：一页装不下时**拆页或换版式，不整体缩字**。
- 主题文件只含四色变量 `accent/navy/light/muted`，经 `base.typ` 导出为 `tb-accent/tb-navy/tb-light/tb-muted`。五套：`engineering`（默认，accent `#E8A33D`、navy `#12304A`、light `#F4F6F8`、muted `#6B7785`）、`blue`、`green`、`warm`、`anonymous`（黑白灰）。换主题不改页数，页码不受影响。
- 调用约定：版式参数以括号传参（内容块后不能再补一组括号，会报 missing argument）。数组参数用数组/元组形态；KPI 等字符串参数传字符串对数组（见 V04）。`tb-break-model`（与文字册 D00b 同实现，布局文件内自带一份）对字符串参数插零宽断点，content 参数原样返回。
- 图幅：整页大图为 `image(path, width: 100%)` 等比适配完整显示，禁止拉伸变形；照片裁切/焦点无封装（Typst 原生 `image` 参数可直传，须显式参数并在图注说明）；工程图默认保留全图，按最终印制尺寸检查可读性，缩至图例不可认即判失败。

## 3. 基础入口（`base.typ`）

### V00 `tb-visual-page(body, width: 33.867, height: 19.05, margin: 1.2, number: none)` — 原生可用

```typst
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("cover") <pg-cover>   // 手工/S24 入口的目录锚点（build 入口不放）
  #include "pages/01-cover.typ"
]
```

- 字段：`body` content；`width/height/margin` 单位 cm 的数值；`number` 传 `"1"` 开页码、传 `none` 关。
- 约束：一包装一物理页（内容不溢出时）；页码为包装顺序的物理页。build 逐页包装与手工同构。
- 示例：`examples/template-visual-min/main.typ` 7 页、`examples/distill-roof/album/main.typ` 10 页。

### V00a `tb-kicker(value)` / `tb-title(value)` / `tb-card(title, body, fill: tb-light)` — 原生可用

- `tb-kicker` 10pt accent 粗小题、`tb-title` 24pt navy 粗标题（块下距 0.6em），整页大图页用此二件自拼标题区。示例：两套整页大图页（`examples/distill-roof/album/pages/09-schedule-gantt.typ` 等，`#import "../base.typ": tb-kicker, tb-title`）。
- `tb-card` 12pt 标题 + 4pt 间距 + 10pt 正文的填充块，`fill` 可替换（缺省 `tb-light`）；高度随文本自适应。同名注意：`fill` 为块底色参数名，与文本颜色无关。

### V00b 颜色变量 `tb-accent` / `tb-navy` / `tb-light` / `tb-muted` — 原生可用

自 `themes/<theme>.typ` 经 `base.typ` 透传。页面文件需自定义颜色时用此四变量，勿写死色值（保证五主题一键切换）。暗标主题 `anonymous` 为黑白灰。

## 4. 版式逐项（`layouts.typ` 31 个，不含 `tb-break-model` helper）

调用通式：`#import "../layouts.typ": *` 后 `#tb-<版式>([kicker], [title], ...)`。除标注外 `kicker/title` 为必填 content，缺省无默认值（漏传直接编译错误）。状态均为原生可用，证据：`tests/test_visual_layouts.py`（30 版式合成编译 + `test_review_question_and_toc_page_numbers`）与最小示例/蒸馏图册页。

### 封面 / 章节 / 引言类

#### V01 `tb-cover(kicker, title, subtitle, meta)` — PT-01 封面

```typst
#tb-cover([合成试点图册], [合成招标甲屋面防水图册], [工序、节点检查（合成试点）], [合成示例 · 2026年12月])
```

- 深蓝满块（内容区内，非整页出血——`tb-visual-page` 边距 1.2cm 内成块，如需出血须逐页改 `margin` 并复查页码位置）、竖条 + 26pt 标题分列定位（grid，见 minimal-examples §6 修复）、13pt 副题、8pt meta 置底。
- 示例：`examples/template-visual-min/pages/01-cover.typ`（p1）、`examples/distill-roof/album/pages/01-cover.typ`（p1）。故障：标题含长 token 靠 `tb-break-model` 断行；meta 溢出底部同理。

#### V02 `tb-section-divider(kicker, title, subtitle)` — PT-01/05 章节页

```typst
#tb-section-divider([章节], [屋面防水施工方法], [按项目条件分支选材的说明行])
```

- 深蓝整块、inset 1.4cm、`v(5cm)` 后 30pt 大标题。示例：两套 `examples/template-visual-min/pages/03-section.typ` 与 `examples/distill-roof/album/pages/03-section.typ`（p3）。故障：标题多行时竖向位移，subtitle 长串需人工断行。

#### V03 `tb-quote(kicker, statement, source)` — 引言/结论句页

```typst
#tb-quote([编制原则], [结论句（须能复核）], [来源定位])
```

- `v(4cm)` 起、左 accent 竖线 24pt 大字 statement、`— source` 落款。用途：仅放可复核的结论/原则句，不得放无出处口号冒充依据。示例：仅测试合成调用（`test_visual_layouts.py` #14 页）。故障：statement 超长会在页内续流增页，宜拆短句或改 V31 结论条。

### 指标与数字类

#### V04 `tb-kpi(kicker, title, items)` — PT-04/07/08 指标页

```typst
#tb-kpi([关键指标], [进度与待核指标],
  (("8 工作日", "总工期（CPM 计算）"), ("6 项", "关键活动")))
```

- `items` 为 `(value, label)` **字符串对数组**（不是 content 块）；列数=`items.len()` 等分，值 24pt、标签 11pt，卡高随文本自适应。数值须来自计算/登记并在同页注来源口径。
- 示例：`examples/template-visual-min/pages/05-kpi.typ`（p5，4 项合成演示）、`examples/distill-roof/album/pages/08-kpi.typ`（p8，CPM 计算值 + 页注写来源/单位/无日历映射）。
- 故障：items 传 content 元组显示异常（须用字符串）；项数多时每列过窄、长标签溢出（S24 编排无此项上限则须人工拆页）；value 传纯数字数值类型未走断点分支，宜传字符串。

#### V05 `tb-big-number(kicker, title, value, label, body)` — PT-04 关键数字页

```typst
#tb-big-number([关键数字], [总工期], "420", [日历天（合成）], [说明正文……])
```

- 左卡放 value（字号按长度自适应：>48 字 9pt、>28 字 14pt、>18 字 22pt、其余 42pt）+ label，右列 `body`。**必须传字符串字面量**（S100 后非字符串 value 直接 `panic` 报错，R-V2 已闭合）。示例：测试合成调用已同步为字符串传法。故障：超长 value 缩到 9pt 仍溢出卡宽时拆页，不再缩字。

#### V06 `tb-metric-bar(kicker, title, rows)` — PT-08 指标条

```typst
#tb-metric-bar([完成比例], [分项完成率],
  (("预埋", 80, 100), ("主干管", 55, 100)))
```

- `rows` 为 `(label, value, max-value)` 数组；`max-value` 须为正且 `0<=value<=max-value`，越界直接 `panic` 报错（S100 后不再钳制，R-V5 同口径）。示例：测试合成调用（合法行）。故障：label 长 token 靠断点。

### 图文 / 图片类

#### V07 `tb-image-text(kicker, title, body, visual: none, image_left: true)` — PT-06/09 图文页

```typst
#tb-image-text([施工部署], [平面布置], [说明正文……], visual: image("../assets/site.svg", width: 100%))
```

- 双列等分 grid，图侧固定高 **12cm** 浅底块（visual 为 none 时留空块），`image_left: false` 时左右互换。图面须在 12cm 高槽内完整显示（宽高比不适配时上下留白或被槽裁切感，宜先按槽宽比准备图）。
- 示例：测试合成调用（visual 占位）。故障：视觉图自带题注与槽内文字叠加遮挡；竖图塞入横槽不可读须换 V31/V10。

#### V08 `tb-image-gallery(kicker, title, images)` — PT-06 图集行

```typst
#tb-image-gallery([工程图片], [节点图组], ([图一], [图二], [图三]))
```

- 列数=图片数等分，单图槽固定高 **11cm**。适合横向单排 2–4 图；图多列窄不可认时改 V10/V28。示例：测试合成调用。故障：槽内图未设宽时按原始尺寸可能溢出块边界（须给 `width: 100%`）。

#### V09 `tb-two-images(kicker, title, left, right, left_caption: "", right_caption: "")` — PT-06 双图对照

```typst
#tb-two-images([方案对比], [节点处理前后], image("a.svg", width: 100%), image("b.svg", width: 100%),
  left_caption: [图一（合成）], right_caption: [图二（合成）])
```

- 双槽各固定高 **10.5cm**，caption 为槽内 9pt muted 小字行（非图题系统，图号手工）。示例：测试合成调用。故障：caption 过长在槽底溢出；左右图分辨率/比例须同口径。

#### V10 `tb-contact-sheet(kicker, title, images)` — PT-06 图集墙（3 列多行）

```typst
#tb-contact-sheet([现场图片], [图集], ([图一], [图二], [图三], [图四]))
```

- 固定 3 列、槽高 4.8cm，images 超 3 的倍数自动多行（行数×4.8cm+间隙，易超内容区高 16.65cm → 续流增页，慎用 >6 图）。示例：测试合成调用（6 图）。故障：图内文字在 4.8cm 槽高下常不可读，只宜放示意/缩略对照，正式工程图用 V07/V31。

### 工序与流程类

#### V11 `tb-process(kicker, title, steps)` — PT-06 工序拆解横排

```typst
#tb-process([工序拆解], [卷材防水工序], ([基层检查], [防水层施工], [节点处理检查]))
```

- `steps` content 数组等分列、自动序号（1..n）+ 标签粗体（标签经断点）。步骤≤5 步为宜（S24 编排上限 5，见 §5；手工路径无硬拦，超 5 步列宽过窄、多行风险）。
- 示例：`examples/template-visual-min/pages/04-process.typ`（p4，4 步）、`examples/distill-roof/album/pages/04-roof-waterproof-process.typ`（p4，3 步 + 缺图诊断页注段）。
- 故障：完整正文只应放清单/表页，本页只放提取标签（同源只呈现一次）；步数与页宽不匹配先拆页。

#### V12 `tb-arrow-flow(kicker, title, steps)` — PT-05/11 箭头流程

列数随步骤数动态生成（`1fr/auto` 交替，箭头 `→` 分隔），单元格固定高 2.8cm。步骤多时单步过窄。示例：测试合成调用（4 步）。故障：arrow 字符在回退字体缺字形时空缺，须渲染核（字体数组含 DejaVu Sans 兜底）。

#### V13 `tb-cycle(kicker, title, steps)` — PT-10 循环步骤竖排

序号 + 步骤全文行 + 固定尾行「循环推进：计划→执行→检查→改进」。尾行写死文字，与步骤语义不一致时不得套用（待修提示 R-V3）。示例：测试合成调用。故障：无真循环图形，仅竖排清单冒充循环——内容须确为环路。

#### V14 `tb-pyramid(kicker, title, levels)` — PT-05 层级金字塔

每层宽 `100% - i*8%`、高 2.2cm 居中堆叠（首层 navy 白字、其余浅底 navy 字）。层数多时总高溢出（2.2cm×层数 + 标题区 > 内容区即续流）。示例：测试合成调用。故障：层级名错位（首层在顶还是底）须与图注写明口径，本组件不自动校验层级关系。

### 表格与清单类

#### V15 `tb-table-page(kicker, title, header, rows)` — PT-06/07 标准表页

```typst
#tb-table-page([参数与检查], [参数表（合成演示）],
  ([参数], [数值], [单位], [核定依据]),
  (([基层含水状态], [待核定], [—], [图纸节点]),))
```

- `header` 列数决定列数（每列等分），无跨页重复表头保证（单页表）；行数受内容区高约束，超 6 行（S24 上限）易续流。
- 示例：`examples/template-visual-min/pages/06-table.typ`（p6，4 列 4 行）。
- 故障：单元格长文本撑高行溢出页底；需跨页大表不得用本版式（文字型对应 D07，图册应拆页并加续题）。

#### V16 `tb-wide-table(kicker, title, header, rows)` — PT-08 宽表页

与 V15 同签名（等分列，间距略小 12pt），差异为续页能力（S100 后 R-V4 已闭合，复核 B1 修正后）：`table.header(repeat: true)` 重复表头；编排层传 `rows_per_page` 时显式分片，**每片独立物理页**（片间 `#pagebreak()`）、续片标题加「（续）」，编译后物理页数等于片数，不靠 Typst 被动续流。单包装长表（不分片）超单页时仍由 Typst 续流、靠 `repeat: true` 重复表头（见 `test_wide_table_single_wrapper_passive_overflow_repeats_header`）。列多时每列仍按列数自然等分、列宽以实际渲染为准。示例：测试合成调用（设备清单 4 列）+ `tests/test_s100_visual_layout.py` 分片页数断言用例。

#### V17 `tb-timeline(kicker, title, rows)` — PT-07/11 时间线表

固定三列 `(时间, 节点, 说明)`，`rows` 为三元组数组。示例：测试合成调用。故障：日期须与进度计算同源（手册不提供日期），两套日期并存属内容错误。

#### V18 `tb-gantt-strip(kicker, title, rows, total-days: 420)` — PT-07 横道条

```typst
#tb-gantt-strip([阶段进度], [阶段横道],
  (("准备", 0, 30), ("主干管", 60, 100), ("调试", 260, 130)), total-days: 420)
```

- `rows` 为 `(label, start, duration)` 数值元组；轨道宽 1fr（标签列固定 3.2cm）。合法口径 `total-days>0` 且每行 `start>=0`、`duration>=0`、`start+duration<=total-days`；越界/负值直接 `panic` 报错（S100 后 R-V5 已闭合，不再钳制）。`duration=0` 零长行合法（不画条，仍占标签行）。
- 示例：测试合成调用。注意与整页横道大图（V31 式 `image` 满宽）区分：本组件是粗略条带，不替代 CPM 横道图。

#### V19 `tb-definition-table(kicker, title, rows)` — 术语定义表

固定二列 `(术语, 定义)`，`(auto, 1fr)`。示例：测试合成调用。故障：定义长段撑高行，宜拆页。

#### V20 `tb-status-board(kicker, title, rows)` — PT-11 状态板

固定三列 `(事项, 状态, 责任)`，列宽 `(1fr, auto, auto)`。示例：测试合成调用。故障：状态词须与项目登记一致（办理中/待办等状态值不由模板校验）。

#### V21 `tb-party-list(kicker, title, rows)` — 参建单位/岗位表

固定三列 `(单位/岗位, 人数, 职责)`，列宽 `(1fr, auto, 1fr)`（与文字册 D05 同口径记忆法）。示例：测试合成调用。故障：人数为 content 逐行传入，不求和校验。

#### V22 `tb-checklist(kicker, title, items)` — PT-10 清单竖排（S24 主力清单页）

```typst
#tb-checklist([检查清单], [节点与过程检查清单],
  ([逐处检查基层平整度与含水状态……], [节点处理完成后逐处检查封边质量……]))
```

- 每项一浅底条（✓ + 全文），条高随文本涨，项多/句长时纵向溢出续流（S24 上限 6 项/1200 字、单块 240 字，见 §5；手工路径须自查）。
- 示例：`examples/distill-roof/album/pages/05-roof-waterproof-node-checklist.typ`、`06-roof-waterproof-record-checklist.typ`、`07-finish-protection-checklist.typ`（p5–p7，绑定正文全句）。
- 故障：把长段落整段塞清单会撑页——完整正文在此只呈现一次，拆句前先确认不丢限定词（不得/待核标记须保留）。

#### V23 `tb-checklist-grid(kicker, title, items)` — PT-10 清单网格（2 列）

双列网格条目（✓ + 文本），适合短条目；单条过长时行高参差。示例：测试合成调用（4 项）。故障：条目长短悬殊时阅读顺序为行序还是列序须图注写明。

#### V24 `tb-warning-box(kicker, title, body)` — 风险提示框

橙底左线大块（`#FDF1E7` + accent 左边 4pt）放 `body` 全文。用途：风险/限制提示，不得以此弱化强制要求。示例：测试合成调用。故障：body 超长续流跨页时橙框断裂观感差，宜拆短。

### 组织与对比类

#### V25 `tb-compare(kicker, title, left_title, left_body, right_title, right_body)` — 双栏对比卡

左右两浅底卡（标题 13pt 粗 + 正文 10pt），参数全为 content。示例：测试合成调用。故障：左右正文篇幅悬殊时底部空对齐差，需人工视觉核。

#### V26 `tb-columns(kicker, title, left_title, left_body, right_title, right_body)` — 双栏纯文本

与 V25 同参数骨架但无卡底色、字号略大（10.5pt），左栏为先。与 V25 区别仅视觉（待修 R-V6：两组件签名同构，选型按是否要卡片表达）。示例：测试合成调用。故障：同 V25。

#### V27 `tb-grid-2x2(kicker, title, items)` — PT-04 四宫格

```typst
#tb-grid-2x2([管理要点], [重难点对策], (([质量], [三检制……]), ([安全], [作业许可……])))
```

- 固定 2 列网格，`items` 为 `(head, body)` 字符串对（经断点）；items 不是 4 的倍数时末行留空。示例：测试合成调用（4 项）。
- 约束：PT-04 一页最多四个难点组；超 4 组拆页不得缩字。故障：body 长段撑格、格间不对齐，须逐页看图。

#### V28 `tb-org(kicker, title, root, children)` — PT-05 组织架构

```typst
#tb-org([项目组织], [组织机构], [项目经理], ([技术负责人], [生产经理], [质量安全]))
```

- `root` 深蓝居中块 + `children` 等分浅底块一行。子项多时单块过窄、长岗位名溢出块（无断点处理，须短名）。框内须真实岗位、不得无信息悬空框。示例：测试合成调用。故障：仅两层结构，深层组织不得硬塞本版式（改流程/表格）。

### 目录与总结类

#### V29 `tb-toc-page(kicker, title, items)` — PT-02 目录页

```typst
#tb-toc-page([目录], [内容目录],
  (([封面], [1]), ([章节页], [3])))            // 二元组：序号+标题+右对齐页码
#tb-toc-page([目录], [内容目录], ([工程概况], [进度计划]))  // 旧形态：无页码（不得冒充正式目录）
```

- `items` 每项两形态：纯标题（旧行为，只有序号）或 `(标题, 页码)` 二元组。页码来源：build 按 `page-index.json` 填物理页；手工/S24 用 V00 锚点 `page-of` query 自动取（物理页自动更新，增删页须两侧同步：包装+锚点、目录条目）。
- 约束：条目排序与实际页序一致；目录页自身页码以物理页为准。示例：`examples/template-visual-min/pages/02-toc.typ`（p2，锚点取数）、`examples/distill-roof/album/pages/02-toc.typ`（p2）、测试二元组断言。
- 故障：**目录页码是第一常见故障**——按页面文件序号猜填、锚点缺失时显示 `?`、增页后未同步锚点；条目多时纵向溢出续流（每条约 7pt 间距 + 行高，16.65cm 内容区约可容 ~20 条，须实测）。

#### V30 `tb-summary-page(kicker, title, points)` — PT-12 收尾结论页

序号（0.8cm 列）+ 要点句竖排，标题 24pt。适合收尾索引/结论复述，要点须回指正文页/图号，不得新增正文没有的断言。示例：测试合成调用（3 要点）。故障：要点过多纵向溢出续流。

### 评审问题页与整页大图模式（S19/S24）

#### V31 `tb-review-question(kicker, title, question, visual, basis, conclusion)` — PT-03 一页一评审问题（S19 新增）

```typst
#tb-review-question([01 / 评审], [进度可达性],
  [评审问题：高峰时段资源是否够用],
  image("../assets/peak.svg", width: 100%),
  [依据：合成活动与班组峰值，时间范围为合成周期（来源/单位写全）],
  [结论：峰值可控（合成示例）])
```

- 六参数全必填：问题条 → 左主图（槽高 8.2cm）/右数据依据（来源/单位/时间范围）双列 → 底部 navy 结论条，四段同页闭环。缺依据或缺结论不得以空内容绕过，应改用普通版式并登记缺口；模板只保证结构齐备与同页，不校验数据真实性（仍须程序/人工核数）。
- 示例：`tests/test_visual_layouts.py::test_review_question_and_toc_page_numbers`（四段同页断言）。故障：主图槽 8.2cm 高宽比不适配时图被压，须按槽比例备图；依据栏长句撑高溢出。

#### V32 整页大图模式（无独立组件，`tb-kicker` + `tb-title` + `image` 自拼）— PT-07/09，S24 `kind=bigimage`

```typst
#import "../base.typ": tb-kicker, tb-title
#tb-kicker[整页大图]
#tb-title[进度横道图（合成项目）]
#image("../assets/schedule-gantt.svg", width: 100%)
#v(8pt)
#align(center)[#text(size: 9pt)[图 7-1　进度横道图；数据来源……；横轴单位：工作日；无日历日期映射……]]
```

- 这是 S24 编排的 `bigimage` 页形态（`typesetting/album.py:render_page_typ` 生成，非 `layouts.typ` 组件）：满宽等比图 + 同页图注行（来源/单位/日期口径，平面示意须写无比例/待核）。同一图在文字册用 D15 `tb-image-caption` 文内引用（图号/来源一致，`render_document_figure_snippet` 生成）。
- 示例：`examples/template-visual-min/pages/07-bigimage.typ`（p7，图 7-1）、`examples/distill-roof/album/pages/09-schedule-gantt.typ`（p9 横道）、`examples/distill-roof/album/pages/10-site-schematic.typ`（p10 平面示意）。
- 图幅约束（S24 编排）：宽高比须在 [1.2, 4.5]，槽位宽高比约 2.33；超出报 `figure_aspect_mismatch`。手工路径无此诊断，选图时自查比例、图例与标注同页可读。
- 故障：图面文字缩至不可认即判失败（拆图/放大图例，不得缩图蒙混）；缺图时 Typst 直接报错（占位不得冒充已核实工程图；S24 缺图另有 `missing_figures` 诊断登记视图/图位/标注/影响页，见 §5）。

## 5. S24 编排超限与缺图（仅 `distill.album` 生成路径）

纯数据计划 → 页面渲染的两层：`distill.album`（选材/绑定/规划/诊断）+ `typesetting.album`（计划 → Typst 字符串，含转义）。上限常数（`src/tenderblueprint/distill/album.py`，按 16:9 内容区约 31.4×16.6cm 估算，build/手工路径不自动执行）：

| 项 | 上限 | 超限处理 |
|---|---|---|
| 标题 | 24 字 | `page_over_limit` 报错定位页/组件（默认） |
| 工序步数（V11） | 5 步 | 同上；显式拆页仅可分页项，加「（续）」 |
| 清单项数/总字数（V22） | 6 项 / 1200 字 | 同上 |
| 表行数/单元格（V15 类） | 6 行 / 180 字 | 同上 |
| 单块正文 | 240 字 | 同上 |
| 图幅宽高比（V32） | [1.2, 4.5]（槽位约 2.33） | `figure_aspect_mismatch` |

- 互斥：条件分支声明对的 `requires` 同时命中 → `condition_conflict` 拒绝生成，不得同页拼接两分支（正常二选一由条件 excludes 落空决定）。
- 缺图：无已核实工程图时页面只放缺图诊断页注（图位预留号、所需视图/标注），报告 `missing_figures` 逐项登记；不得以示意冒充工程图。
- 手工/build 路径替代核查：逐页渲染看页数是否仍等于包装数、标题可检索性（build `page-index.json`）、目录锚点/`?`、图注同页、槽内可读性。

## 6. 常见故障速查

| 现象 | 根因 | 处理 |
|---|---|---|
| 页面溢出多出一物理页 | 版心内纵向内容超 16.65cm（V22/V15/V10/V30 高发）续流 | 拆页/换版式/删冗余；禁止缩字、禁止裁图 |
| 文字遮挡/重叠 | 封面竖条串联旧式定位（已修）、图槽内自带文字与题注叠加、长 token 撑出卡宽 | 用现行 grid 封面；图面文字与版式文字分区；字符串参数走断点+连字符写法 |
| 图片裁切/拉伸 | 未设 `width: 100%` 按原尺寸溢出槽；强行指定双边尺寸拉伸 | 等比满宽/满槽适配；裁切须显式原生参数 + 图注说明 |
| 目录页码错/`?` | 按文件序号猜填、锚点缺失或增页未同步 | build 按 `page-index.json`；手工补 V00 锚点并同步条目，重编译以物理页核 |
| 字体静默回退 | 手工数组缺首选字体 / build 单字体未装 | build 看 `font_missing`；手工装齐首选字体（Source Han Sans 等）后复核分页 |
| 页面尺寸不一致 | 页面文件含 `#set page` | build 判 error；删除页面文件内 `#set page`，尺寸只由 V00 包装控制 |
| 编号/图注不连续 | 图号手工维护（V32 图注、V09 caption 非自动编号） | 全文检索图号、与文字册同图同号核对 |

## 7. 已知限制与待修（以代码为准）

| 编号 | 项 | 现状（S100 后） | 说明 |
|---|---|---|---|
| R-V1 | `typst-visual.md` §2/§7 版数口径 | 已闭合：§2/§7 均为 31 版式/5 主题，无 PoC 旧表述 | S100 核对 |
| R-V2 | V05 非字符串 value | 已闭合：`tb-big-number` 非字符串 value 直接 `panic` 报错（要求字符串字面量），不再取 `.text` 侥幸走通；`tests/test_visual_layouts.py` 调用已同步为字符串 | 模板层显式报错 |
| R-V3 | V13 尾行写死 | 已闭合：`tb-cycle` 必须传入 `cycle-note` 说明循环语义，缺失 `panic`；合法调用仍编译 | 模板层显式报错 |
| R-V4 | V16 宽表续页 | 已闭合：`tb-wide-table` 用 `table.header(repeat: true)` 重复表头；编排层 `render_page_typ(rows_per_page=...)` 显式分片、续片标题加「（续）」，不靠被动续流丢表头 | 编排+模板 |
| R-V5 | V18/V06 越界钳制 | 已闭合：`tb-gantt-strip` 与 `tb-metric-bar` 越界/非正上限直接 `panic` 报错，不再钳制画成合法图；`duration=0` 零长行合法 | 模板层显式报错 |
| R-V6 | V25/V26 同构 | 保留：`tb-compare`（卡片底色）与 `tb-columns`（无卡底色）签名同构仅视觉差，选型判据见 §4 V25/V26；不新增同构组件 | 文档判据 |
| R-V7 | 述标备注字段 | 未实现（`page-types.md` P2），不得与递交图册混同 | 功能立项 |
| R-V8 | 图像裁切/焦点与可读性 | 部分闭合：大图页 `image_fit=cover` + `image_focus` 显式裁切并在图注写明；`tb-image-gallery` 超 4 图、`tb-contact-sheet` 超 6 图、`tb-node-index-page` 超 3 图、`tb-site-plan-page` 缺 note 口径均 `panic` 报错；细线条平面图仍须整页大图人工核可读性，无自动判定 | 显式参数+报错 |

样式 profile v1（S100）：`typesetting/album.py:resolve_visual_profile` 为
契约入口，`render_main_typ/render_page_typ` 均有 `profile=None` 关键字。
合法 profile（`version=1`、pt 单位、六位色值、非空字体数组、正画布、
非负边距/留白、正列数）覆盖画布/四边距/主题色/正文字体且几何可验证
（复核 O2 修正后：四边距经 `tb-visual-page` 四元组生效；标题字体仅
大图页经 `tb-title font:` 真正透传生效，其余版式标题仍走全局正文字
体链，已删除 `tb-visual-page` 的 `title-font` 死参数，7bcd9fb 复核
退回后修正）；缺项显式降级并在入口注释与 `report.json` 的
`profile_degraded`/`profile_not_applied` 及 warning issue 中可见
（O1 修正后），不猜默认静默通过；非法值报错。`grid.columns/gutter`
当前仅校验未生效，报告与入口注释显式标注，几何以其余生效字段为
准。`profile=None` 保持 31 版式/5 主题既有默认路径不变。旧顶层
标量键（`width_cm` 等）与 v1 `canvas/margin/fonts` 并存时标量显式值优先。

## 8. 编译前后对照（S100，基线 d886994）

同一合成输入在改前基线与改后实现的编译行为差异（证据：`tests/test_s100_visual_layout.py`，仓外临时工程实编）：

| 项 | 基线 d886994 | S100 改后 | 证据 |
|---|---|---|---|
| profile 非法值 | 无校验，旧合并静默接受 | `resolve_visual_profile` 报错（版本/单位/色值/空字体/负边距/列数等） | `test_profile_illegal_values_rejected` |
| profile 缺 canvas | 静默回落默认画布 | `_degraded_fields` 标注 canvas，入口注释可见 | `test_profile_missing_canvas_not_silent_default` |
| profile 合法非默认画布 | 不生效（恒 960×540） | PDF 尺寸随 profile 变（如 1280×720 可验证）；主题色写入 `theme.typ` | `test_profile_nondefault_canvas_geometry` |
| big-number content | `[420]` 侥幸走通（`.text` 推导） | `panic` 命名 `tb-big-number`，须传字符串 | `test_template_out_of_range_explicit_panic[big_number_content]` |
| gantt/metric 越界 | 钳制画成合法图 | `panic` 命名组件并给出越界行值 | 同上 gantt/metric 用例 |
| cycle 无尾行说明 | 写死尾行冒充循环 | 缺 `cycle-note` 时 `panic` | 同上 cycle 用例 |
| 多图超限 | 纵向溢出续流增页 | 超上限（gallery>4、contact>6）`panic` 报错 | 同上 gallery/contact 用例 |
| 宽表续页 | 单页 table 被动续流丢表头 | 重复表头 + 编排分片每片独立物理页、续片加「（续）」，页数断言等于片数（B1 修正后） | `test_wide_table_*` 三用例 |
| 大图裁切焦点 | 无封装，含糊留白 | `cover`+焦点显式透传、图注写明；非法 fit/focus 报错 | `test_bigimage_cover_focus_*` |
| 大图图注来源 | 手工拼接可为空行 | 图号/题名/来源三段；缺来源显式标注「来源未登记」 | `test_bigimage_caption_*` |
| 最小示例 | 7 页 960×540 | 默认仍 7 页不变；第八页 profile 对照页可选启用为 8 页 | `test_minimal_example_*` |

兼容回归：`profile=None` 时 31 版式/5 主题、S24 图册再生（含已提交副本逐字一致）、最小示例七页均不变（`test_visual_layouts`/`test_s24_album`/`test_min_templates` 全绿）。

## 9. 验证状态

- 覆盖数：`layouts.typ` 31 个组件/版式函数（不含 `tb-break-model`）+ `base.typ` 4 个函数（V00/V00a 三件）+ 4 颜色变量；S19 新增 V31，S24 复用 V01/V02/V11/V15/V22/V29/V04 与 V32 大图模式（编排 kind：cover/toc/section/process/checklist/table/kpi/bigimage）。S100 新增 `tests/test_s100_visual_layout.py`（profile 反例/显式报错/续页/焦点/图注/示例对照）。
- 结构性渲染：`tests/test_visual_layouts.py` 30 版式合成编译（主题 green）+ V29/V31 专项、两套最小示例仓外编译（7 页 960×540pt）、蒸馏图册 10 页（见 `tests/test_s24_album.py`）、S100 显式报错与几何对照用例。验证状态：**结构性渲染通过（合成范围）**。
- 人工视觉签认：未完成，维持待签认；机器预筛/结构检查通过不等于人工逐页通过。细线条平面图可读性、照片裁切观感仍须人工逐页核。
