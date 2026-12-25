// TenderBlueprint 文字型技术标模板
// 通过 build --mode document 生成的 main.typ 调用；不在模板内硬编码项目事实。
//
// 行距语义（Typst 0.15.1 实测）：par(leading) 为行盒额外间隙，
// 基线距 = 字体自然行高(em) + leading(em)，再乘字号。
// Word 等效倍数不是 leading(em) 本身，必须由 document.py 按校准常数
// 换算成 body-leading 后传入；不得把 1.25 直接当 leading 或 1.25em。

#let tb-block(id) = metadata((block_id: id))

#let tb-document(
  title: "",
  subtitle: "",
  tenderer: "",
  date: "",
  anonymous: false,
  strict-format: false,
  header-text: "",
  page-numbering: "1",
  paper: "a4",
  landscape: false,
  font-body: "SimSun",
  font-heading: "SimHei",
  font-size: 10.5,
  // Typst par leading（em）。默认值仅为 SimSun 10.5pt 的 Word 1.25 倍等效校准值；
  // document.py 正常构建时一律按配置计算后显式传入。
  body-leading: 0.9383,
  // 已弃用兼容参数：旧 main.typ 的 line-spacing 曾直接乘 1em 当 leading。
  // 新构建不再传入；保留仅为兼容直接调用本模板的旧代码（语义同上：leading em）。
  line-spacing: none,
  first-indent: 2,
  margin-x: 2.5,
  margin-y: 2.5,
  margins: none,
  restart-body: false,
  front-numbering: none,
  hide-cover-number: false,
  show-cover: true,
  show-toc: true,
  // S47：自动图表目录（图/表 outline）；缺省关闭，build 按配置显式开启。
  show-figure-index: false,
  heading-bold: true,
  body,
) = {
  let effective-leading = if body-leading != none { body-leading } else if line-spacing != none { line-spacing } else { 0.9383 }
  set document(title: title, author: if anonymous { "" } else { tenderer })
  set page(
    paper: paper,
    flipped: landscape,
    margin: if margins == none { (x: margin-x * 1cm, y: margin-y * 1cm) } else { margins },
    numbering: if front-numbering == none { page-numbering } else { front-numbering },
    header: if anonymous or header-text == "" {
      none
    } else {
      align(right)[#text(size: 8.5pt, fill: rgb("#666666"))[#header-text]]
    },
  )
  set text(font: font-body, size: font-size * 1pt, lang: "zh", region: "cn")
  // 原生全段首行缩进（Typst 0.15.1 实测，R3-04）：amount 形式不应用于文档首段与标题后首段；
  // all: true 后文档首段、标题后首段、普通段、跨页段首行均为 2em（21pt@10.5pt），
  // 跨页续行不重复缩进；与旧逐行 #h 修补叠加会双倍缩进（42pt），故只用原生形式，下方
  // show 规则仍把表格/列表/题注重置为 0em，标题本身不缩进。
  set par(
    justify: true,
    leading: effective-leading * 1em,
    spacing: 0.6em,
    first-line-indent: (amount: first-indent * 1em, all: true),
  )
  // 标题、表格、题注、列表不套正文首行缩进（正文段落规则仅作用于普通段落）。
  show table: set par(first-line-indent: 0em)
  show list.item: set par(first-line-indent: 0em)
  show enum.item: set par(first-line-indent: 0em)
  show figure.caption: set par(first-line-indent: 0em)
  set heading(numbering: "1.1")
  // S47：标题 sticky 与紧随其后的首段绑定（替代短章整块不可断）：
  // block(sticky: true) 使标题不与下一块内容被分页拆开；标题本身仍可整体移动。
  show heading.where(level: 1): it => block(sticky: true)[
    #set text(font: font-heading, size: 16pt, weight: if heading-bold { "bold" } else { "regular" }, fill: black)
    #v(10pt)
    #it
    #v(4pt)
  ]
  show heading.where(level: 2): it => block(sticky: true)[
    #set text(font: font-heading, size: 13pt, weight: if heading-bold { "bold" } else { "regular" }, fill: black)
    #v(8pt)
    #it
    #v(3pt)
  ]
  show heading.where(level: 3): it => block(sticky: true)[
    #set text(font: font-heading, size: 11pt, weight: if heading-bold { "bold" } else { "regular" }, fill: black)
    #v(6pt)
    #it
    #v(2pt)
  ]
  set figure.caption(separator: "  ")
  set table(
    stroke: (x, y) => (
      top: 0.8pt + black,
      bottom: if y == 0 { 0.8pt + black } else { 0.3pt + rgb("#999999") },
    ),
    inset: (x: 6pt, y: 4pt),
  )
  set list(indent: 1.2em)

  if show-cover {
    page(numbering: if hide-cover-number { none } else { page-numbering })[
      #v(3.2cm)
      #align(center)[
        #text(font: font-heading, size: 24pt, weight: if heading-bold { "bold" } else { "regular" }, fill: black)[#title]
        #v(10pt)
        #text(font: font-heading, size: 17pt, fill: black)[#subtitle]
      ]
      #v(1.4cm)
      #if not anonymous [#align(center)[
          #text(size: 11pt, fill: rgb("#444444"))[投标人：#tenderer]
        ]]
      #v(10pt)
      #align(center)[
        #text(size: 11pt, fill: rgb("#444444"))[#date]
      ]
      #v(1fr)
    ]
    pagebreak()
  }
  if show-toc {
    outline(title: [目 录], indent: auto, depth: 2)
    if show-figure-index {
      outline(title: [图 目录], target: figure.where(kind: image))
      outline(title: [表 目录], target: figure.where(kind: table))
    }
    pagebreak()
  }
  set page(numbering: page-numbering) if front-numbering != none
  if restart-body { counter(page).update(1) }
  body
}
