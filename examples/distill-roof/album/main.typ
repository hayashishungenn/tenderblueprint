// TenderBlueprint 图册型工程入口（S24，可复制到仓库外，只需 Typst 与系统字体）
// 编译：在本目录执行 `typst compile main.typ`。每页一个 tb-visual-page 包装，
// 包装处 metadata 锚点供目录页以 query 取实际物理页（增删页面后自动更新）。

#import "base.typ": tb-visual-page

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
  #metadata("toc") <pg-toc>
  #include "pages/02-toc.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("section") <pg-section>
  #include "pages/03-section.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("roof-waterproof-process") <pg-roof-waterproof-process>
  #include "pages/04-roof-waterproof-process.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("roof-waterproof-node-checklist") <pg-roof-waterproof-node-checklist>
  #include "pages/05-roof-waterproof-node-checklist.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("roof-waterproof-record-checklist") <pg-roof-waterproof-record-checklist>
  #include "pages/06-roof-waterproof-record-checklist.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("finish-protection-checklist") <pg-finish-protection-checklist>
  #include "pages/07-finish-protection-checklist.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("kpi") <pg-kpi>
  #include "pages/08-kpi.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("schedule-gantt") <pg-schedule-gantt>
  #include "pages/09-schedule-gantt.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("site-schematic") <pg-site-schematic>
  #include "pages/10-site-schematic.typ"
]
