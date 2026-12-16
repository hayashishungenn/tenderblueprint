// TenderBlueprint 图册型最小工程（可复制到仓库外，只需 Typst 与系统字体）
// 编译：在本目录执行 `typst compile main.typ`，得到同目录 main.pdf（16:9，960x540pt）。
// S100 样式 profile v1（可选）：由 typesetting.album.render_main_typ(profile=...)
// 注入画布/边距/字体/主题色；本手工入口保持既有七页默认口径不变，profile
// 对照页见 pages/08-profile.typ（单独包装在文件末尾，编译后共八页）。
// 本文件按现有 build --mode visual 生成的 main.typ 同构组织（逐页 tb-visual-page 包装
// 页面文件），但把 visual_config.json 注入的固定值直接写为常量，不读取 JSON；
// 两者参数对应关系见 docs/templates/minimal-examples.md。
// 目录页码：每页的 metadata 锚点在包装处给出 label，目录页以 query 取实际物理页，
// 因此增删页面并重新编译后目录页码自动更新，无需手工改数字（见 pages/02-toc.typ）。

#import "base.typ": tb-visual-page

// 与 visual_config.json 默认值一致的固定值：16:9 画布、边距、页码与字体回退列表。
// 字体列表第一个可用者承担正文；build 默认单字体为 Source Han Sans（见 visual.py DEFAULTS）。
#set text(
  font: ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"),
  size: 10pt,
  lang: "zh",
  region: "cn",
)
#set par(leading: 1.2em)

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("cover") <pg-cover>
  #include "pages/01-cover.typ"
]
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #include "pages/02-toc.typ"
]
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("section") <pg-section>
  #include "pages/03-section.typ"
]
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("process") <pg-process>
  #include "pages/04-process.typ"
]
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("kpi") <pg-kpi>
  #include "pages/05-kpi.typ"
]
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("table") <pg-table>
  #include "pages/06-table.typ"
]
#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
  #metadata("bigimage") <pg-bigimage>
  #include "pages/07-bigimage.typ"
]
// S100 profile 对照页（可选第八页，默认注释不编译，保持原七页入口不变）：
// 取消下两行注释即启用对照页，须同步 pages/02-toc.typ 目录条目后重编译。
// #tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[
//   #metadata("profile") <pg-profile>
//   #include "pages/08-profile.typ"
// ]
