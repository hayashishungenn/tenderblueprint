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
  #metadata("section-03") <pg-section-03>
  #include "pages/03-section-03.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-01-checklist") <pg-chapter-01-checklist>
  #include "pages/04-chapter-01-checklist.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-01-checklist-02") <pg-chapter-01-checklist-02>
  #include "pages/05-chapter-01-checklist-02.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("section-06") <pg-section-06>
  #include "pages/06-section-06.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-02-checklist") <pg-chapter-02-checklist>
  #include "pages/07-chapter-02-checklist.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-02-checklist-02") <pg-chapter-02-checklist-02>
  #include "pages/08-chapter-02-checklist-02.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-02-checklist-03") <pg-chapter-02-checklist-03>
  #include "pages/09-chapter-02-checklist-03.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-02-checklist-04") <pg-chapter-02-checklist-04>
  #include "pages/10-chapter-02-checklist-04.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("section-11") <pg-section-11>
  #include "pages/11-section-11.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-03-checklist") <pg-chapter-03-checklist>
  #include "pages/12-chapter-03-checklist.typ"
]

#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2, number: "1")[ 
  #metadata("chapter-03-checklist-02") <pg-chapter-03-checklist-02>
  #include "pages/13-chapter-03-checklist-02.typ"
]
