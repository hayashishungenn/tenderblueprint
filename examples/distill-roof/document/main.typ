// TenderBlueprint 文字型样稿入口（合成试点，可复制到仓库外，只需 Typst 与系统字体）
// 编译：在本目录执行 `typst compile main.typ`。参数组与 templates/document 的 traditional 样式等价，
// 章节文件保持 build --mode document 可用的相对 import 形态（见 README.md）。

#import "base.typ": tb-document

#show: tb-document.with(
  title: "合成招标甲屋面防水技术标",
  subtitle: "屋面防水施工方法（合成试点样稿）",
  tenderer: "合成投标人",
  date: "2026年12月",
  header-text: "合成招标甲屋面防水技术标",
  page-numbering: "1",
  paper: "a4",
  landscape: false,
  margin-x: 2.5,
  margin-y: 2.5,
  font-body: ("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif"),
  font-heading: ("SimHei", "Noto Sans SC", "Source Han Sans", "DejaVu Sans"),
  font-size: 10.5,
  body-leading: 0.9383,
  first-indent: 2,
  show-cover: true,
  show-toc: true,
  heading-bold: true,
)

#include "chapters/01-roof-waterproof.typ"

#include "chapters/02-finish-protection.typ"
