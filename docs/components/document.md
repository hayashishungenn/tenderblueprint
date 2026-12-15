# 文字型 Typst 组件手册（A4 连续排版）

> 适用代码基线：`templates/document/base.typ`、`templates/document/components.typ`、`src/tenderblueprint/typesetting/document.py`（main）。模板版本、字体校准常数与行为均以代码为准；本手册与代码不一致时以代码为准，并列入第 8 节待修清单。示例均为合成数据，不含真实项目事实。

## 0. 状态图例与阅读约定

| 标记 | 含义 |
|---|---|
| 原生可用 | 只依赖 Typst 0.15.1 与系统字体即可编译，`tests/test_document_components.py`、`tests/test_visual_regressions.py` 或最小示例有合成编译证据 |
| 依赖可选工具 | 本身可用，但字体、图片资产或 PDF 几何核验依赖本机可选工具（字体包、`pdftotext -bbox`、pypdf）；缺失时按第 5、6 节处理，不得假称通过 |
| 计划实现 | 模板/代码尚无此能力（见第 8 节），不得以占位组件冒充 |

- 「可替换内容」指调用方按本次招标/图纸替换的字段；模板内不硬编码任何项目事实。
- 行参数惯例：表格 `rows` 为 tuple 的 tuple，单元格用 content 块，如 `(([1], [工序], [要点]),)`；单行必须写尾逗号。章节文件位于子目录时 `#import "../components.typ": *`。
- 字符串字段（如 `title`）进 `set document(...)`，须传纯文本字符串，不得传 content 块；`caption` 等字段传 content 块。

## 1. 前置条件（可验证）

| 条件 | 核验方法 | 缺失表现 |
|---|---|---|
| Typst 0.15.1（与校准常数、首行缩进实测同一版本） | `typst --version` | 编译或行距/缩进行为漂移；手册数值不保证 |
| 正文/标题字体已安装 | `typst fonts` 列出目标字族；build 走 `_font_check` | build 记 `font_missing` error 阻断；手工入口靠字体数组回退编译（观感近似，见 §5） |
| `pdftotext -bbox`（可选） | `pdftotext -v` 可用 | build 的 `typography_checks` 为 `unverified`，非严格模式为 warning、严格模式为 error（`typography_unverified`） |

## 2. 两种入口：build 注入与手工直接调用的差异

### 2.1 build 入口（正式路径）

`build --mode document`（`document.py:build_document`）读取 `data/document_config.json`（可叠加 `templates/document/profiles/*.json` 或项目 `data/style_profiles/`），把完整 config 写为 `typesetting/document/document.json`，并生成 `main.typ`：`#show: tb-document.with(...)` 后逐章 `#metadata((chapter_id, title))` + `#include "chapters/NN-<id>.typ"`（`.typ` 原样复制；`.md` 经受限 Markdown 转换并转义注入字符，见 `document.py` 支持域注释）。构建后产出 `build/document/report.json`、`page-index.json`、`block-page-index.json` 与 `typography_checks`。

注入映射（config 字段 → `tb-document` 参数）：

| config 字段 | → 参数 | 说明 |
|---|---|---|
| `title` / `subtitle` / `tenderer` | 同名 | 字符串；`date` 缺省时取项目 state `created_at` 前 10 位 |
| `bid_mode == "anonymous"` | `anonymous:` | 明标/暗标公开投影在此判定 |
| `strict_format` | `strict-format:` | **模板函数体内未使用该参数**（仅声明）；严格性实际由 Python 侧旧行距字段拒绝、`typography_unverified` 升级为 error 等规则承担（待修 R-D1，§8） |
| `header_text` / `page_numbering` / `paper` / `landscape` | 同名对应 | `page_numbering` 默认 `"1"` |
| `font_body` / `font_heading` | `font-body:` / `font-heading:` | build 传**单个字符串**；未安装时 `_font_check` 汇总为 `font_missing` error |
| `font_size_pt` | `font-size:` | 默认 10.5 |
| **行距解析结果 `leading_em`** | `body-leading:` | **不在 JSON 中**：Python 按行距模式与字体校准算出后以 `json.dumps(float)` 直填（§5） |
| `first_line_indent_em` | `first-indent:` | 默认 2 |
| `margin_x_cm` / `margin_y_cm` | `margin-x:` / `margin-y:` | 默认 2.5 / 2.5（cm） |
| `allow_cover` / `allow_toc` / `allow_bold` | `show-cover:` / `show-toc:` / `heading-bold:` | `allow_bold=false` 时章节含粗体标记直接报错 `typography_bold_forbidden` |
| `chapters[].id/title/path` | 每章 metadata + include | 生成 `page-index.json`；`path` 指向 `.typ`/`.md` 章节源 |
| `max_pages`、`max_heading_level` | 不进模板 | Python 侧校验页数上限、Markdown 标题层级上限 |

旧字段兼容：`line_spacing` 仅在非严格模式且未给 `line_spacing_mode` 时按历史语义作 Typst leading(em) 读取并在 report 显式标记 `legacy_line_spacing_used`；新旧同时出现报 `typography_line_spacing_ambiguous`，严格模式用旧字段报 `typography_legacy_line_spacing_strict`。

### 2.2 手工直接调用入口（最小工程形态）

`examples/template-document-min/main.typ`、`examples/distill-roof/document/main.typ`：不读任何 JSON，`#show: tb-document.with(...)` 的值全部直填常量。差异：

1. **字体**：可传回退数组 `("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif")`（Typst `font` 参数接受数组按序回退），缺 SimSun 也能编译；但这只是观感近似——`body-leading: 0.9383` 是 SimSun 五号校准值，回退字体下基线距与分页漂移，正式排版必须回到 build 单字符串路径核定（§5）。build 路径字体数组不被接受：config 的 `font_body` 是单个字符串且要对校准表查字族名。
2. **行距**：直填 `body-leading: 0.9383`，只与 traditional/SimSun 10.5pt 对应；换字体或字号须重新校准，不得沿用。
3. **产出物**：无 `page-index.json`/`block-page-index.json`/`typography_checks`。目录靠模板原生 `outline` 自动生成；块页定位、排版几何核验须另行补。
4. 章节 import 形态相同（`../base.typ`、`../components.typ` 相对路径），章节源文件可直接迁入 build 工程。

## 3. 全局排版约束（tb-document 统一设置）

- 纸张 A4 纵向（`paper: "a4"`、`landscape: false`），边距默认 x/y 各 2.5cm → 正文宽约 16.0cm。schema 允许 `a3`（透传 Typst `paper`），但最小示例与既有回归**未覆盖 A3 渲染与分页**，不得宣称已验证。
- 正文 `par(justify: true, leading, spacing: 0.6em, first-line-indent: (amount, all: true))`：全部正文段（含文档首段、标题后首段、跨页续段首行）缩进，跨页续行不重复缩进；表格/列表/题注由 show 规则重置为 0em。禁止再手工插入逐行 `#h` 修补（会与原生形式叠加成双倍缩进 42pt）。
- 标题三级：1 级 16pt、2 级 13pt、3 级 11pt（`font-heading`，`heading: "bold"` 受 `heading-bold` 控制），编号 `1.1` 式，前距 10/8/6pt、后距 4/3/2pt。**标题孤行绑定未实现**：节标题可能留在页尾、正文在次页，须逐页渲染检查（第 7 节）。
- 表格默认线型：顶线 0.8pt、首行底线 0.8pt、其余行底 0.3pt 灰，单元格 inset x 6pt、y 4pt。
- 图题注分隔 `figure.caption(separator: "  ")`；封面与目录各占整页并 `pagebreak()`；**封面也显示页码数字**（页码为含封面的物理页序，模板不单独抑制）。
- 暗标（`anonymous: true`）：隐去封面投标人、页眉（`header-text` 一并失效）、文档 author 为空。仍须人工核查章节内容中的身份信息（模板不代审）。

## 4. 入口与辅助函数

### D00 `tb-document`（`base.typ` 入口）— 原生可用

```typst
#import "base.typ": tb-document
#show: tb-document.with(
  title: "合成示例技术标", subtitle: "", tenderer: "合成投标人", date: "2026年12月",
  paper: "a4", landscape: false, margin-x: 2.5, margin-y: 2.5,
  font-body: "SimSun", font-heading: "SimHei", font-size: 10.5,
  body-leading: 0.9383, first-indent: 2,
  show-cover: true, show-toc: true, heading-bold: true,
)
= 一级标题
正文段落……
```

- 字段：见 §2 表；未列参数默认：`anonymous: false`、`strict-format: false`、`header-text: ""`、`page-numbering: "1"`、`line-spacing: none`（已弃用兼容参数，与 `body-leading` 二选一，语义同为 leading(em)，新代码不要传）。
- 约束：`title/subtitle/tenderer/date/header-text/font-*` 传字符串；`paper` 透传 Typst 纸张名；`show-cover/show-toc` 决定是否生成封面页与自动目录（`outline` depth 2）。
- 可替换：封面四字段、页眉、页码格式、纸张/边距/字体/字号/行距/缩进——即整册样式集中点。
- 示例：`examples/template-document-min/main.typ`（6 页，SimSun 本机实测，见 `docs/templates/minimal-examples.md`）；`examples/distill-roof/document/main.typ`（合成试点，2 章）。
- 故障：`title` 传 content 块 → `set document` 类型错误；`body-leading` 直接填 1.25（Word 倍数当 leading）→ 行距过大（基线距=自然行高+leading，必须换算，§5）。

### D00a `tb-block(id)`（`base.typ`）— 原生可用

```typst
#tb-block("b02")   // 输出 metadata((block_id: "b02"))，供 build 回填块级页码索引
```

- 字段：`id` 字符串块标识。同一 block_id 可多次出现，build 的 `block-page-index.json` 保留全部出现页。示例：`tests/test_document_components.py`（build 路径回填）。手工入口下该 metadata 无消费者，仅占位定位。

### D00b `tb-break-model(value)`（`components.typ` 长 token 断行 helper，双册同名各一份）— 原生可用

```typst
#let v = tb-break-model("AHU型机组ABCDEFGH")  // 字符串：每 12 字簇插入一个零宽断点 U+200B
```

- 字段：`value`。字符串时逐字簇插断点；content 型原样返回。仅行宽不足才断行。
- 代价：PDF 文本层可能含 U+200B，结构性检查须先归一化再匹配原文；调用方仍应使用连字符分隔的型号写法。`tb-metric-grid` 内部已自动调用。示例：`tests/test_visual_regressions.py` 长 token 用例（`tb-metric-grid` 型号串）。

## 5. 字体回退与 T04 校准边界

T04 校准（Typst 0.15.1 / Word Office16，`document.py:FONT_TYPOGRAPHY_CALIBRATION`，公式：Word 等效倍数不是 leading 本身）：

基线距(pt) = (字体自然行高 em + leading em) × 字号；Word 倍数下 leading_em = multiple × word_single_em − typst_natural_em。

| 字体（字族匹配，大小写不敏感） | Typst 自然行高 em | Word 单倍 em | 可用模式 |
|---|---|---|---|
| SimSun / NSimSun | 0.6838 | 1.2977 | `word_multiple`（默认 1.25）、`exact`、`typst_leading` |
| FangSong | 0.6680 | 1.2974 | 同上 |
| Source Han Serif SC | 0.7419 | 未测（None） | `exact`、`typst_leading`；`word_multiple` 显式报错 `typography_not_calibrated` |
| Noto Serif CJK SC / Noto Serif SC | 0.7290 | 未测（None） | 同上 |

- 容差仅为测量误差：字号 ±0.1pt、行距 ±0.5pt、缩进 ±0.5pt。`traditional` 默认：A4 纵向、SimSun 10.5pt、Word 1.25 倍 → `leading ≈ 0.9383em`、基线距实测 17.03pt、缩进 21.0pt。`professional`（Source Han Serif SC、`typst_leading 1.5em`）、`strict-anonymous`（FangSong 12pt、`typst_leading 1.45em`、暗标）保留历史 leading 视觉，未静默换算为 Word 倍数。
- 几何核验只认**最终 PDF**：build 后 `typography_checks` 逐语义块量字号/行距/缩进；配置字体未出现在文字对象（`font_found=False`）或工具缺失 → `unverified`（严格模式 blocker），不得写「通过」。
- 手工数组回退下校准失效：以回退字体编译的页数与基线距与 SimSun 口径不一致，正式交付必须用 SimSun 单字符串 + build 核定。

## 6. 组件逐项（`components.typ` 20 个，不含 helper）

> 状态均为原生可用；证据为合成编译测试/示例。短表组件（D01–D06、D19、D20）用 `figure` 包裹表格，**不能跨页**（行多时 Typst 挤压甚至溢出）；跨页长表只用 D07。所有短表 `caption` 默认 `none`（不加题注），图题号写进 caption 文本手工维护（如 `[表 2-1　工序表]`），编号连续性须全文检索。

### D01 `tb-param-table(rows, caption: none)` — 四列表：参数/数值/单位/来源

```typst
#tb-param-table(
  (([基层含水状态], [待核定（演示）], [—], [核定依据]),),
  caption: [表 2-2　参数表（合成演示）],
)
```

- 字段：`rows` 每行 4 个 content（参数/数值/单位/来源）；列宽 `(auto, 1fr, auto, 1fr)`。
- 约束/可替换：数值与单位成对替换，来源栏必填依据定位，无依据标待核，不得填历史旧值。
- 示例：`examples/template-document-min/chapters/02-process.typ`「参数控制」节表 2-2；`tests/test_document_components.py` 章节 1 合成表。
- 故障：行列数不符 → Typst 列错位/编译错误；长 token 无连字符型号溢出参数列（字符串参数改用连字符写法，content 不经断点 helper）。

### D02 `tb-steps-table(rows, caption: none)` — 三列表：序号/工序/控制要点

```typst
#tb-steps-table(
  (([1], [基层检查], [查平整度与含水状态]), ([2], [节点处理], [按节点范围处理收口])),
  caption: [表 2-1　工序表],
)
```

- 列宽 `(auto, 1fr, 1fr)`。示例：同文件「工序组织」节表 2-1（5 步合成演示）。故障：步骤过多时短表不可跨页，应改 D07 长表或精简步骤；序号须与 D09 编号列表口径一致，避免两套编号。

### D03 `tb-check-table(rows, caption: none)` — 三列表：检查项/控制要求/验收方式

列头固定，列宽 `(auto, 1fr, 1fr)`。调用形态同 D02（`rows` 三元组数组）。可替换：检查项、要求（与图纸/规范核对后填）、验收方式（记录形式）。示例：`02-process.typ`「过程检查」节表 2-3。故障：只有口号无验收方式属内容缺口（模板不校验语义，见内容审查）；跨页改 D07。

### D04 `tb-risk-table(rows, caption: none)` — 三列表：风险/主要措施/验收要求

列宽 `(auto, 1fr, 1fr)`，调用同 D02。示例：仅 `tests/test_document_components.py`/`test_visual_regressions.py` 合成调用（最小示例未含），无独立示例页。对应页型 PT-04/PT-10（`skills/tenderblueprint/references/authoring/page-types.md`）。

### D05 `tb-people-table(rows, caption: none)` — 三列表：岗位/人数/资格要求

列宽 `(1fr, auto, 1fr)`。注意**人数列为 content 块**逐行传入（`[1]`），不做数值求和校验，峰值与明细一致性由内容方负责。示例：同 D04 测试合成调用。故障：人数写成字符串数组形态易与列宽错位；全章峰值结论须与本表逐项对账（人工）。

### D06 `tb-evidence-table(rows, caption: none)` — 四列表：证据 ID/来源/位置/说明

列宽 `(auto, 1fr, 1fr, 1fr)`。可替换：ID、来源定位、页/章位置、说明；证据等级语义由 `evidence-model` 口径决定，本组件只排版。示例：测试合成调用。故障：来源写文件名/项目名入正式版面属泄漏风险，正式文件只保留可公开定位信息。

### D07 `tb-long-table(header, rows, caption: none, number: none, columns: none)` — 跨页长表（裸 table，不进 figure）

```typst
#tb-long-table(
  ([序号], [检查部位], [结论说明]),
  (([1], [部位甲], [复核合格]),),
  caption: [检查记录长表], number: [2-1], columns: (auto, 1fr, 1fr),
)
```

- 字段：`header` 列标题数组（每项 content）；`rows` 行数组；`columns` 不传时为 `header.len()` 个 `auto` 列（旧行为）；`number` 供手工编号（题行显示「表 #number」，与 caption 同传时为「表 #number　#caption」）；`caption` 单传时题行只显示 caption 文本（**不自动加「表」字**）。
- 约束：题行与列标题行同置 `table.header(repeat: true)`，续页重复两者，题不与表分离；续页题行与首页**同文无「续」字**（Typst 无首/续页分支题注），靠同题重现识别续表。分页以行高自然断行，行不得在页脚截半（渲染检查）。
- 示例：`02-process.typ`「检查记录长表」节（30 行合成，表 2-4）；`tests/test_document_components.py::test_long_table_repeated_header_and_figure_caption_kept`（90 行 + 图题同页断言）。
- 故障：列数与 `columns` 不一致 → 错位；长表放进 `#figure` 或给 `rows` 传裸数组未 flatten 形态 → 编译错误；编号 `number` 与短表 caption 手工号重复/缺号须全文检索（自动编号不可用于本组件）。

### D08 `tb-note(body)` — 浅灰底提示块（左橙边）

```typst
#tb-note[本页为合成示例，数值待核定。]
```

- 字段：`body` content，固定 9pt 字。不可断块否（普通 block，可随正文流分页）。示例：测试合成调用。故障：把正式结论/强制内容放进提示块会弱化层级，正式要求用正文段落或表格承载。

### D09 `tb-metric-grid(items, cols: 4)` — 指标卡网格

```typst
#tb-metric-grid((("420 天", "计划工期"), ("28,600 m²", "建筑面积")), cols: 2)
```

- 字段：`items` 为 `(value, label)` 字符串对数组（字符串经 `tb-break-model` 插断点）；`cols` 默认 4，每行 `cols` 卡，gutter 10pt。value 16pt 粗、label 9pt。
- 约束：列数与 items 数不匹配时末行不满（自动留空位）；长 token 溢出靠断点（每 12 簇）缓解，content 型 value 不处理。
- 示例：测试合成调用（2 项）。故障：数值带多位数千分位逗号正常；无连字符长型号串字符串必断，建议连字符分隔后传入。

### D10 `tb-image-pair(left, right, caption: none)` / D16 `tb-image-triplet(left, middle, right, caption: none)` — 双图/三图组

```typst
#tb-image-pair(image("a.svg", width: 100%), image("b.svg", width: 100%), caption: [图 3-1　节点对比（合成）])
#tb-image-triplet([左图], [中图], [右图], caption: [三图测试])
```

- `left/right/middle` 传已构造的 image 内容（或占位块）；组宽等分，gutter 8pt/6pt，整组一个 `figure`。
- 约束：`figure` 使图组与 caption 同体，但**组内无不可断保证**——组高超过当页剩余高度时整组移次页，图题不分离于组；组内单图自身题注由调用方在图面内处理。
- 示例：triplet 见测试合成调用（占位块）；pair 无最小示例页（待修 R-D3：建议补示例）。故障：图片路径相对的是**调用文件所在目录**，章节在子目录时写 `../assets/...`；组内图高差大时 caption 位置随组底对齐，须逐页看图。

### D11 `tb-numbered-steps(items)` — 原生编号步骤列表

```typst
#tb-numbered-steps(([施工准备], [预留预埋], [主干管安装]))
```

- 字段：`items` content 数组，自动 `enum` 编号。示例：测试合成调用。故障：items 传字符串 → 编号后无层级文本样式异常；与 D02 步骤表混用时编号口径（`1.` 与 `1`）以本组件 enum 为准，须全文统一。

### D12 `tb-appendix(title, body)` — 附录分页标题

```typst
#tb-appendix([附录一　计算书], [附录正文……])
```

- 先 `pagebreak()` 再一级标题（走 tb-document 标题样式与 `1.1` 编号——注意附录标题仍被编号，附录命名口径须人工确认）。示例：`tests/test_visual_regressions.py` 合成调用（APPENDIXONE 标记）；最小示例未含。故障：文档首个 appendix 前已是目录页分页时多一面空白页，渲染检查须核。

### D13 `tb-signature-block(rows)` — 三列签字表（单位/岗位/签字日期）

列宽 `(1fr, 1fr, 1fr)`，裸 `table`（可跨页但无重复表头/题行）。示例：回归测试合成调用。故障：正式签字信息（人员/公章）只在正式工程按授权填入，手册示例不提供；跨页时表头不重复，长表改 D07。

### D14 `tb-landscape-page(body)` — 横向页容器

```typst
#tb-landscape-page[横向页内容（大表/平面图）]
```

- `page(flipped: true, margin: 2cm)`：**边距硬编码 2cm**，不随 tb-document 的 `margin-x/y`；无图例/放大封装（PT-09 整页可读性未实现，见第 8 节）。示例：测试合成调用（LANDSCAPEONE）。故障：横向页后正文页码/页眉续接须渲染核对；图面缩至不可读即判失败，应拆图或局部放大，不得静默缩放冒充。

### D15 `tb-image-caption(image, caption: none, width: 100%, source: none)` — 单图图题同页（核心组件）

```typst
#tb-image-caption(
  image("../assets/process-flow.svg", width: 62%),
  caption: [图 2-1　合成工序流程示意（非施工图）],
  source: [合成资产，尺寸及做法待核实],
)
```

- 字段：`image` 位置参数（已构造的 image 内容）；`caption` content 图题（含手工图号）；`width` 约束图块宽度（默认满行宽，图片自带宽度如 62% 时以图片为准，块内居中）；`source` 数据来源/状态小字行（8pt，随题注输出；仅 source 时题行为「来源：#source」）。
- 约束：整组 `block(breakable: false)` 包裹，放不下当页剩余高度时整组移次页，图与题注、来源**同页不分离**。残余限制：不可断块使后置 `<label>` 无法附加到内部 figure，**不提供 `@label` 自动交叉引用**；图号写进 caption 文本，编号一致性全文检索复核（与 D07 手工编号同口径）。
- 示例：`02-process.typ`「插图与图题」节图 2-1（`assets/process-flow.svg`，62% 宽）；回归测试图题同页断言；S24 文字型文内引用同一进度图用 `typesetting/album.py:render_document_figure_snippet` 生成本调用（见图册手册）。
- 故障：图题分离改用裸 `#figure(image(...))` 时可能发生（后置图题跨页）；缺图时 Typst 编译直接报错（无缺图诊断封装，引用存在性由仓外编译测试守住）；宽图满行宽时注意有效分辨率按最终尺寸检查。

### D17 `tb-formula-block(formula, caption: none)` — 公式居中块

```typst
#tb-formula-block($ Q = p times n $, caption: [公式 1　需水量（合成）])
```

- `formula` 为 Typst 数学模式内容，`figure` 包裹居中。示例：测试合成调用。故障：数学符号未在字体中时静默缺字形（须看渲染）；变量单位口径由调用方在 caption 写明。

### D18 `tb-toc(depth: 2)` — 手工目录（`outline`）

```typst
#tb-toc()          // 等价于 tb-document show-toc 的内置目录
#tb-toc(depth: 1)  // 只列一级
```

- 与 D00 `show-toc: true` 内置目录**二选一**：两者同用会出现两页目录（待修提示 R-D2）。`depth` 只控层级不控页码字段。示例：测试合成调用。故障：目录页码是编译多遍收敛结果（Typst 自动），单遍看文件数字无意义，须编译后 PDF/目录页核对。

### D19 `tb-attachment-index(rows, caption: [附件索引])` — 附件索引表

列头 `(序号, 附件名称, 页/位置)`，列宽 `(auto, 1fr, 1fr)`，`figure` 短表（行多时改 D07 并手工填实际页）。示例：测试合成调用（caption「附件索引测试」）。故障：页/位置栏必须填渲染后实测页，不得按章节序号猜填（PT-12）。

### D20 `tb-revision-table(rows, caption: [修订记录])` — 修订记录表

列头 `(版本, 日期, 修改说明, 编制人)`，列宽 `(auto, auto, 1fr, auto)`。示例：测试合成调用。故障：暗标时编制人/版本信息按招标要求脱敏，组件不自动判断。

## 7. 渲染检查清单（交付前逐项）

1. 页数与页面尺寸：build report `pages`/`page_size_pt`；手工入口以编译 PDF 实测。封面计入物理页序。
2. 目录页码与正文对应：`page-index.json` 章节起始页 vs 目录页打印页码（diff 改版后重核）。
3. 图表编号连续无重号缺号（含 caption 手工号与正文引用处全文检索）。
4. 续页题行/重复表头、图题来源同页、标题不孤行、表格图片无溢出截断（长 token、超宽列、图高超版心）。
5. `typography_checks`：状态 passed / unverified / failed 分列记录，`font_found=None/False` 不得写通过。

## 8. 已知限制与待修（以代码为准）

| 编号 | 项 | 现状 | 建议转交 |
|---|---|---|---|
| R-D1 | `tb-document(strict-format:)` 形参未使用 | 声明但函数体不读；严格性由 Python 规则承担 | 模板维护 |
| R-D2 | `tb-toc` 与内置 `show-toc` 可双开出两页目录 | 无互斥声明 | 模板维护（加注或互斥） |
| R-D3 | D10 pair、D04–D06、D13、D12 无最小示例页 | 仅测试合成调用 | 示例维护 |
| R-D4 | `skills/tenderblueprint/references/authoring/typst-document.md` §8 仍以 PoC `examples/poc/document` 为当前状态 | 与现行 `templates/document` 不符 | 文档维护 |
| R-D5 | 标题孤行绑定、A3 渲染、图表总目录、评分索引自动生成 | 未实现（`page-types.md` §7 P1/P2） | 模板/功能立项 |
| R-D6 | `tb-image-pair/triplet` 图组无图题同页强保证（仅整组 figure） | 组内长图需逐页核 | 模板维护 |
| R-D7 | `distill-roof/document/chapters/*.typ` 未使用任一 components 组件 | 不能作组件示例，仅作正文样稿引用 | 示例维护 |
