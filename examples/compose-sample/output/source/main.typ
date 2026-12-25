// TenderBlueprint 文字型组稿工程入口（S26 compose，可复制到仓库外，只需 Typst 与系统字体）
// 编译：在本目录执行 `typst compile main.typ`。参数来自 composition request 的 tender/layout。

#import "base.typ": tb-document

#show: tb-document.with(
  title: "合成组稿演示项目技术标",
  subtitle: "按本次招标要求组稿演示（合成）",
  tenderer: "",
  date: "2026年12月（合成）",
  anonymous: false,
  header-text: "合成组稿演示项目技术标",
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

#metadata((chapter_id: "chapter-01", title: "季节响应与记录"))
#include "chapters/01-chapter-01.typ"

#metadata((chapter_id: "chapter-02", title: "防水与成品保护"))
#include "chapters/02-chapter-02.typ"

#metadata((chapter_id: "chapter-03", title: "质量通病防治"))
#include "chapters/03-chapter-03.typ"
