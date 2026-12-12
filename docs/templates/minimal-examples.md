# 最小可复制工程接口与缺口（S22c）

本文件记录两套最小 Typst 工程（`examples/template-document-min/`、`examples/template-visual-min/`）
与现有模板、build 注入配置的对应关系。结论基于本机实测：Typst 0.15.1，
文字型在仓库外复制件上编译为 6 页 A4，图册型编译为 7 页 960×540pt；
两套均只执行 `typst compile main.typ`，不依赖 Python、Office、网络或仓库外路径。

本批未修改现有 build 行为（`document_config.json`/`visual_config.json` 语义、
生成目录与校验逻辑不变）。唯一模板改动是 `tb-cover` 布局小缺陷修复（见第 6 节），
签名与参数语义不变。示例内的 `base.typ`、`components.typ`、`layouts.typ`、`theme.typ`
均为仓库对应模板的逐字副本，`tests/test_min_templates.py` 用字节相等断言防漂移。

## 1. 文字型模板现成接口（templates/document）

### 1.1 `base.typ`：`tb-document` 与 `tb-block`

`tb-block(id)` 输出 `(block_id:)` metadata，供 build 回填块级页码索引。

`tb-document(...)` 为整册入口（`#show: tb-document.with(...)`）。全部参数：

| 参数 | 默认值 | build 注入来源（document.json） | 最小示例固定值 |
|---|---|---|---|
| `title`/`subtitle`/`tenderer`/`date` | `""` | `config.title` 等（字符串） | 顶部字符串常量，正式替换 |
| `anonymous` | `false` | `config.bid_mode == "anonymous"` | 未传（默认） |
| `strict-format` | `false` | `config.strict_format` | 未传（模板本身不读该值做分支，仅透传语义） |
| `header-text` | `""` | `config.header_text` | 页眉合成文本 |
| `page-numbering` | `"1"` | `config.page_numbering` | `"1"` |
| `paper`/`landscape` | `"a4"`/`false` | `config.paper`/`config.landscape` | `"a4"`/`false` |
| `font-body`/`font-heading` | `"SimSun"`/`"SimHei"` | `config.font_body`/`config.font_heading`（单个字符串） | 回退数组（见第 5 节） |
| `font-size` | `10.5` | `config.font_size_pt` | `10.5` |
| `body-leading` | `0.9383` | **不来自 JSON**：Python 按行距模式与字体校准算出的 `leading_em` | `0.9383`（SimSun 校准值直填） |
| `line-spacing` | `none` | 不再注入（旧字段兼容，模板内与 `body-leading` 二选一） | 未传 |
| `first-indent` | `2` | `config.first_line_indent_em` | `2` |
| `margin-x`/`margin-y` | `2.5`/`2.5` | `config.margin_x_cm`/`config.margin_y_cm` | `2.5`/`2.5` |
| `show-cover`/`show-toc` | `true`/`true` | `config.allow_cover`/`config.allow_toc` | `true`/`true` |
| `heading-bold` | `true` | `config.allow_bold` | `true` |

模板内置能力：封面页与自动目录（`outline` depth 2）、三级标题编号 `1.1`、
正文首行缩进 `(amount, all: true)`、表格/列表/题注首行缩进重置、页眉与页码。
调用约定：`title` 等字段进入 `set document(...)`，须传纯文本字符串，不能传 content 块；
build 从 JSON 注入字符串天然满足，最小示例同样传字符串。

### 1.2 `components.typ` 组件（21 个，含断行 helper）

- 表格：`tb-param-table`、`tb-steps-table`、`tb-check-table`、`tb-risk-table`、
  `tb-people-table`、`tb-evidence-table`（均为 `figure` 短表，参数 `caption`），
  `tb-long-table`（裸表跨页，`table.header(repeat: true)` 同置题行与列标题，
  参数 `header/rows/caption/number/columns`），`tb-signature-block`、
  `tb-attachment-index`、`tb-revision-table`。
- 图文：`tb-image-caption`（不可断块，图与题注、来源同页；无 `@label` 自动引用）、
  `tb-image-pair`、`tb-image-triplet`、`tb-formula-block`。
- 结构：`tb-note`、`tb-metric-grid`、`tb-numbered-steps`、`tb-appendix`、
  `tb-landscape-page`、`tb-toc`、`tb-break-model`（长 token 零宽断点 helper）。

行参数惯例：`rows` 为 tuple 的 tuple，单元格用 content 块，如 `(([1], [工序], [要点]),)`；
单行时注意写全尾逗号。章节文件位于子目录时写 `#import "../components.typ": *`。

### 1.3 样式 profile（profiles/*.json）

`traditional`（SimSun、10.5pt、Word 1.25 倍、缩进 2em、边距 2.5cm）、
`professional`（Source Han Serif SC、`typst_leading` 1.5em）、
`strict-anonymous`（FangSong、12pt、`typst_leading` 1.45em、暗标）。
最小示例等价于 traditional 的参数子集，不读取 profile 文件。

## 2. 图册型模板现成接口（templates/visual）

### 2.1 `base.typ` 与主题文件

`base.typ` 先 `#import "theme.typ": accent, navy, light, muted`，再导出
`tb-accent/tb-navy/tb-light/tb-muted` 四个颜色变量及：

- `tb-visual-page(body, width: 33.867, height: 19.05, margin: 1.2, number: none)`：
  单页包装（cm），build 与最小示例均逐页调用，`number: "1"` 开页码；
- `tb-kicker(value)`、`tb-title(value)`、`tb-card(title, body, fill:)`。

主题文件只含上述四个颜色变量，五套现成主题：

| 文件 | accent | navy | light | muted |
|---|---|---|---|---|
| `engineering.typ`（默认） | `#E8A33D` | `#12304A` | `#F4F6F8` | `#6B7785` |
| `blue.typ` | `#2F6FB0` | `#102A43` | `#EEF4FA` | `#5B6B7C` |
| `green.typ` | `#3D8B55` | `#1F3D2E` | `#F1F6F2` | `#5E6B63` |
| `warm.typ` | `#C25B3A` | `#3A241E` | `#FAF3EE` | `#7A675E` |
| `anonymous.typ` | `#333333` | `#000000` | `#F5F5F5` | `#666666` |

### 2.2 `layouts.typ` 版式（31 个 + `tb-break-model` helper）

封面/章节：`tb-cover`、`tb-section-divider`、`tb-quote`；
指标与数字：`tb-kpi`、`tb-big-number`、`tb-metric-bar`；
图文：`tb-image-text`、`tb-image-gallery`、`tb-two-images`、`tb-contact-sheet`；
工序与流程：`tb-process`、`tb-arrow-flow`、`tb-cycle`、`tb-pyramid`；
表格与清单：`tb-table-page`、`tb-wide-table`、`tb-definition-table`、
`tb-status-board`、`tb-party-list`、`tb-timeline`、`tb-gantt-strip`、
`tb-checklist`、`tb-checklist-grid`、`tb-warning-box`；
组织与对比：`tb-compare`、`tb-columns`、`tb-grid-2x2`、`tb-org`；
目录与总结：`tb-toc-page`、`tb-summary-page`；每页评审问题：`tb-review-question`。

调用约定：混合「内容参数 + 数组参数」的版式必须用括号传参，如
`#tb-toc-page([目录], [图册目录], (([标题], [1]),))`；内容块后不能再补一组括号参数
（实测报错 missing argument）。已有测试页（`tests/test_visual_layouts.py`）均为此惯例。

`tb-toc-page` 的 `items` 支持两种形态：纯标题（只有序号无页码，旧行为），或
`(标题, 页码)` 二元组（右对齐页码）。build 路径下页码由调用方按 `page-index.json`
实际 PDF 页填入并复核，模板不自动回填；最小示例用页锚点自动取数（见第 5 节）。

## 3. build 注入了什么（既有行为，最小示例不复制这套程序逻辑）

### 3.1 document build（`build --mode document`）

`document.py` 读取 `data/document_config.json`（可叠加 `profiles/*.json`），
把完整 config 写为生成目录的 `document.json`，并生成 `main.typ`：

```typst
#let config = json("document.json")
#import "base.typ": tb-document
#show: tb-document.with(..., body-leading: <Python 按行距模式算出的 leading_em>, ...)
#metadata((chapter_id: ..., title: ...))
#include "chapters/NN-<id>.typ"
```

- `body-leading` 不在 JSON 中：`word_multiple`（默认 1.25）须字体已校准
  （SimSun/FangSong 等），`exact`、`typst_leading` 各按其字段换算，未校准字体
  用 `word_multiple` 时显式报错，不静默套用其他字体常数。
- 章节源文件（`.typ` 原样、`.md` 受限转换并转义）生成到
  `typesetting/document/chapters/`，章节以 `../base.typ`/`../components.typ` 相对导入。
- `_font_check` 汇总缺失字体为 warning/blocker；构建后产出
  `page-index.json`、`block-page-index.json` 与 `typography_checks` 几何核验。

### 3.2 visual build（`build --mode visual`）

`visual.py` 读取 `data/visual_config.json`，把选定主题复制为生成目录 `theme.typ`，
模板与 `layouts.typ` 复制到 `typesetting/visual/`，完整 config 写为 `visual.json`：

```typst
#let config = json("visual.json")
#import "base.typ": tb-visual-page
#set text(font: config.font_family, size: config.font_size_pt * 1pt, lang: "zh", region: "cn")
#set par(leading: 1.2em)
#tb-visual-page(width: config.width_cm, height: config.height_cm, ...)[ #include "pages/NN-<id>.typ" ]
```

- 每页一个包装，与最小示例同构；页面文件含 `#set page` 会被判为阻断问题。
- 项目 `assets/`、`plans/` 整树复制进生成目录，页面以 `../assets/...` 相对引用。
- 按配置页序核对每页标题可检索性，产出 `page-index.json`（目录页码的权威来源为此文件）。

## 4. 最小示例的固定值与覆盖

| 项 | 文字型示例 | 图册型示例 |
|---|---|---|
| 画布 | A4 纵向、边距 2.5cm（`paper: "a4"`） | 33.867cm×19.05cm（960×540pt）、边距 1.2cm |
| 字体 | 正文回退数组（SimSun、Noto Serif SC、Source Han Serif SC、DejaVu Serif），标题回退数组（SimHei、Noto Sans SC、Source Han Sans、DejaVu Sans） | 回退数组（Source Han Sans、Noto Sans SC、SimHei、DejaVu Sans） |
| 字号/行距 | 10.5pt、`body-leading: 0.9383`、缩进 2em | 10pt、`par leading: 1.2em` |
| 生成物 | 6 页（本机 SimSun 实测） | 7 页（包装数恒定，溢出会增页且被测试拦截） |
| 目录 | 模板原生自动目录（depth 2） | `tb-toc-page` + 示例本地 `page-of` query 取数（非模板接口） |
| 章节/页面 | `chapters/*.typ` + `main.typ` 的 include 行 | `pages/*.typ` + `main.typ` 的逐页包装与 metadata 锚点 |
| 插图 | `assets/process-flow.svg`（`tb-image-caption`） | `assets/site-overview.svg`（整页大图 + 手工图注行） |

字体数组差异说明：现有 `base.typ` 只把 `font-body` 原样传给 `set text(font: ...)`，
而 Typst 的 `font` 参数本身接受「字符串数组」按序回退，因此最小示例传数组即可在
缺 SimSun 时回退编译，模板文件无需修改、build 的单字符串路径保持不变。代价是
`0.9383em` 这条 SimSun 校准行距在回退字体下只是观感近似（基线距与分页会漂移），
正式排版仍须以 SimSun 按第 3.1 节校准核定。图册字体同理，字号类参数不依赖字体校准。

图册目录自动页码（示例本地做法）：`main.typ` 在每页包装内放
`#metadata("...") <pg-...>` 锚点，`pages/02-toc.typ` 用 `query` 取锚点的物理页。
增删页面时须两侧同步（包装+锚点、目录条目），重新编译自动更新；主题替换不改页数，
页码不受影响。该做法不改变 `tb-toc-page` 接口：它仍只接收 `(标题, 页码)` 或纯标题。

## 5. 接口缺口与未实现能力（及兼容方式）

| 缺口 | 现状（实测/代码依据） | 最小示例的兼容方式 |
|---|---|---|
| A3 / 非 A4 纸张 | schema 允许 `a4`/`a3`，`base` 透传 Typst `paper`，但最小示例与既有回归未覆盖 A3 渲染与分页 | 示例固定 A4；需要 A3 时改 `paper` 并逐页复查，不在本批宣称已验证 |
| 自动评分索引 | 无此能力：评分由 `score`/`review` 独立流程汇总，模板不生成索引页 | 示例不含评分页，不以占位冒充 |
| 述标备注 | 图册无备注/讲稿字段或组件；`tb-review-question` 是每页评审问题块，不是述标备注 | 示例不放备注页；述标备注须另行设计后接入 |
| 图册目录在 build 内自动回填 | build 使用手工二元组页码并以 `page-index.json` 复核 | 示例改用锚点 query 自动取数；回迁 build 时须改回二元组并复核页码 |
| 图表自动编号与交叉引用 | 短图 `figure` 有自动序号，与图题中的手工图号（如图 2-1）并存；`tb-image-caption` 不可断块导致无法挂 `@label`；长表手工编号 | 图题手工编号 + 全文检索复核（组件文件既有注释口径） |
| 长表续页 | 续页题行与首页同文、无“续”字，靠同一题行重现识别 | 示例长表即按此形态演示，README 注明 |
| 标题孤行绑定 | 未实现 | 分页后须逐页渲染检查（本批已逐页看图复查两套示例） |
| 封面页码 | 文字型封面也显示页码数字，页码为含封面的物理页序 | 与 build 一致，示例 README 明示；不单独抑制 |
| 图册封面满出血 | `tb-cover` 在 1.2cm 边距内容区内成块，非整页出血 | 与 build 同构保持一致，如需出血须逐页改 `margin` 并复查页码位置 |
| 图片缺失与裁剪诊断 | 最小示例无资源扫描：缺图时 Typst 编译直接报错退出；照片焦点/裁剪无封装（Typst 原生 `image` 参数可直传但示例未用） | 用仓外编译测试守住「引用文件存在」；裁剪须显式参数并在图注说明 |
| 字体缺失的正式拦截 | build 有 `_font_check`（缺字体 warning/blocker）；最小示例靠回退数组编译通过，校准失效不拦截 | 正式交付回到 build 路径核定字体与 `typography_checks` |
| 块/页索引回填 | build 产出 `page-index.json`、`block-page-index.json`；最小示例不产出 | 示例自带自动目录，页码无需回填程序；接入正式工程走 build |
| 同册混排尺寸/多画布 | build 统一页面尺寸，尺寸不一致判阻断；最小示例恒定单尺寸 | 不混排；A3 或异尺寸另行逐页设计并复查 |

## 6. 本批发现并修复的小缺陷

`tb-cover` 竖条与标题首字重叠：原实现把竖条 block、负距 `v(-2.4cm)` 与 `h(0.9cm)`
串联，Typst 0.15.1 下标题块回到行首、忽略该横向间距（实测把 `0.9cm` 改大仍重叠），
遮挡标题首字。已改为 `grid(0.5cm, 1fr)` 分列定位竖条与标题（commit `5cf776f`），
参数签名与其它语义不变；既有 `test_visual_layouts.py`/`test_visual_regressions.py`
回归通过，修改后同步至示例副本并由字节相等断言守住。其余探索到的调用坑
（字符串字段、括号传参、数组字体回退）均为既有接口约定，已记入第 1、2、4 节，未改模板。

## 7. 从最小示例升级到 build 工程的路径

1. 文字型：把 `main.typ` 顶部参数迁入 `data/document_config.json`
   （`style_profile: traditional` 已包含同一组值）；字体改单字符串并确认已校准；
   章节文件转入项目 `chapters/` 并登记到 config 的 `chapters` 数组后运行 build。
2. 图册型：把 `main.typ` 固定值迁入 `data/visual_config.json`
   （宽高、边距、字体、主题名、页码开关）；页面文件保留 `pages/` 形态并登记到
   `pages` 数组；目录页页码改为按该工程 `page-index.json` 填入二元组并复核，
   不把示例的 query 锚点做法带入 build 生成目录。
2. 每次升级模板后，整文件重新复制 `base/components/layouts/theme` 到示例副本
   并重跑 `tests/test_min_templates.py` 与两套仓外手工编译，记录页数与尺寸。
