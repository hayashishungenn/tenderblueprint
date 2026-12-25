# 最小可复制工程接口与缺口（S22c）

复制 `examples/template-document-min` 后，在副本目录运行 `typst compile main.typ`，核对目录、字体、跨页表头和图题。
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

## 2. build 注入的配置

### 2.1 文字稿构建（`build --mode document`）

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
