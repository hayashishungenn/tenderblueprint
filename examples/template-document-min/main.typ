// TenderBlueprint 文字型最小工程（可复制到仓库外，只需 Typst 与系统字体）
// 编译：在本目录执行 `typst compile main.typ`，得到同目录 main.pdf（A4 纵向）。
// 本文件只固定 traditional 样式的等价参数（见 templates/document/profiles/traditional.json），
// 不读取 document_config.json；现有 build --mode document 的注入方式见 docs/templates/minimal-examples.md。
// 字体以回退列表传入现有 tb-document：列表中前面的字体优先，缺失字体自动跳过，
// 因此未安装 SimSun 的环境也能编译；行距常数 0.9383em 是 SimSun 五号的校准值，
// 回退字体下仅观感近似，正式排版须以 SimSun 重新校准核定（见 README.md）。

#import "base.typ": tb-document

#show: tb-document.with(
  // 封面与页眉字段：原文照填，正式工程替换为本次招标/投标确定值
  title: "合成示例技术标",
  subtitle: "施工组织设计（最小工程示例）",
  tenderer: "合成投标人",
  date: "2026年12月",
  header-text: "合成示例技术标（最小工程）",
  page-numbering: "1",
  // A4 纵向、页边距 2.5cm（traditional 默认）
  paper: "a4",
  landscape: false,
  margin-x: 2.5,
  margin-y: 2.5,
  // 字体回退列表：正文优先 SimSun，标题优先 SimHei
  font-body: ("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif"),
  font-heading: ("SimHei", "Noto Sans SC", "Source Han Sans", "DejaVu Sans"),
  // 宋体五号 10.5pt、Word 等效 1.25 倍行距的 Typst leading、首行缩进 2 字符
  font-size: 10.5,
  body-leading: 0.9383,
  first-indent: 2,
  show-cover: true,
  show-toc: true,
  heading-bold: true,
)

#include "chapters/01-overview.typ"
#include "chapters/02-process.typ"
