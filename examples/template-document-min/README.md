# 文字型最小工程示例（template-document-min）

A4 纵向文字型技术标的独立可复制工程：不依赖 Python、Office、网络或本仓库其他目录，
字体与 Typst 就绪后，在本目录直接编译即可得到 `main.pdf`。

## 编译命令

在本目录执行（示例在仓库外临时目录的复制件上验证通过）：

```text
typst compile main.typ
```

- Typst 版本：0.15.1（`docs/compatibility.md` 已验证版本；其他版本未在本示例上验证）。
- 输出：同目录 `main.pdf`。

## 字体要求

正文与标题使用字体回退列表传入模板（`main.typ` 顶部可改）：

- 正文：SimSun、Noto Serif SC、Source Han Serif SC、DejaVu Serif（按序回退）。
- 标题：SimHei、Noto Sans SC、Source Han Sans、DejaVu Sans（按序回退）。

缺少 SimSun 的环境仍可编译：列表中第一个可用字体承担正文，版面观感仍为宋体类
五号连续排版。注意行距常数是按 SimSun 校准的（见下），回退字体下字距与行高会略有
差异、分页可能增减数行。正式排版以 SimSun 校准为准：须在最终 PDF 上用构建的
`typography_checks` 或同等手段核定基线距、首行缩进与字号，不得把回退字体的观感
冒充宋体校准结果。招标指定其他字体时，同样须先完成该字体校准再引用行距常数。

默认观感（traditional 样式）：A4 纵向、页边距 2.5cm、正文宋体类五号 10.5pt、
Word 等效 1.25 倍行距（Typst `par leading` 0.9383em，SimSun 下基线距实测约 17.03pt）、
首行缩进 2 字符。该组数值复制自 `templates/document/profiles/traditional.json`，
行距换算见 `src/tenderblueprint/typesetting/document.py` 的校准说明。

## 目录结构

```text
template-document-min/
├── main.typ            # 入口：封面/目录参数与字体、章节 include
├── base.typ            # 与 templates/document/base.typ 逐字一致的副本
├── components.typ      # 与 templates/document/components.typ 逐字一致的副本
├── chapters/
│   ├── 01-overview.typ # 多级标题、自然段、编号列表
│   └── 02-process.typ  # 工序表、参数表、检查表、长表跨页、插图与图题
├── assets/
│   └── process-flow.svg # 合成示意图（非施工图）
└── README.md
```

## 内容覆盖

- 封面：`tb-document` 的标题、副题、投标人、日期字段（`main.typ` 顶部字符串参数，
  不接受 content 块，应传纯文本字符串）。
- 自动目录：模板 `show-toc` 用 Typst 原生 `outline` 生成，两遍编译自动更新页码；
  增删章节后标题与页码自动跟随，无需手工改页码。
- 多级标题与编号列表：章节中的一级、二级、三级标题与 Typst 编号列表（`+`）。
- 自然段：普通段落套用首行缩进 2 字符与传统行距，跨页续行不重复缩进。
- 表格：工序表（`tb-steps-table`）、参数表（`tb-param-table`）、检查表
  （`tb-check-table`）用 `figure` 短表；检查记录长表（`tb-long-table`）不进 figure，
  跨页重复题行与列标题。
- 插图与图题：`tb-image-caption` 把合成 SVG 与题注、来源行同页输出。
- 页眉、页脚与页码：页眉文本来自 `header-text`，页码由模板页面编号输出。

## 可替换位置

| 替换对象 | 位置 | 说明 |
|---|---|---|
| 封面标题、副题、投标人、日期、页眉 | `main.typ` 顶部字符串参数 | 正式值按本次招标与投标确定资料填写 |
| 字体列表、字号、行距、页边距、纸张 | `main.typ` 中 `tb-document.with(...)` 参数 | 改字体后行距常数须重新校准，见“字体要求” |
| 正文 | `chapters/*.typ` | 新增章节：在此目录新建文件，并在 `main.typ` 末尾增加一行 `#include`；目录与页码自动更新 |
| 插图 | `assets/` 下文件与章节中的 `image(...)` 路径 | 保持本目录相对路径；图题中的手工图号（图 2-1）须与正文引用同步核对 |
| 模板组件 | `base.typ`、`components.typ` | 本示例内副本与仓库 `templates/document/` 逐字一致；仓库模板升级时须整文件重新复制并在 `tests/test_min_templates.py` 的一致性断言下复核，不得只改一侧 |

## 已知限制（与现有 build 一致，未在本示例另造逻辑）

- 封面页也显示页码数字，页码为含封面的物理页序；模板不单独抑制封面页码。
- 长表续页题行与首页同文（无“续”字），靠同一题行重现识别；图号为手工编号，
  自动序号与手工号并存，须全文检索核对连续性（`components.typ` 既有注释）。
- 标题孤行自动绑定、图表总目录未实现；分页后须逐页检查标题、表头与图题位置。
- 本示例参数为固定值，不读取 `document_config.json`。从本示例升级到带配置的
  `build --mode document` 工程时，参数对应关系见 `docs/templates/minimal-examples.md`。
