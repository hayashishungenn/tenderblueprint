// TenderBlueprint 文字型技术标模板
// 通过 build --mode document 生成的 main.typ 调用；不在模板内硬编码项目事实。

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
  line-spacing: 1.55,
  first-indent: 2,
  margin-x: 2.5,
  margin-y: 2.5,
  body,
) = {
  set document(title: title, author: if anonymous { "" } else { tenderer })
  set page(
    paper: paper,
    flipped: landscape,
    margin: (x: margin-x * 1cm, y: margin-y * 1cm),
    numbering: page-numbering,
    header: if anonymous or header-text == "" {
      none
    } else {
      align(right)[#text(size: 8.5pt, fill: rgb("#666666"))[#header-text]]
    },
  )
  set text(font: font-body, size: font-size * 1pt, lang: "zh", region: "cn")
  set par(
    justify: true,
    leading: line-spacing * 1em,
    spacing: 0.6em,
    first-line-indent: first-indent * 1em,
  )
  set heading(numbering: "1.1")
  show heading.where(level: 1): it => {
    set text(font: font-heading, size: 16pt, weight: "bold", fill: black)
    v(10pt)
    it
    v(4pt)
  }
  show heading.where(level: 2): it => {
    set text(font: font-heading, size: 13pt, weight: "bold", fill: black)
    v(8pt)
    it
    v(3pt)
  }
  show heading.where(level: 3): it => {
    set text(font: font-heading, size: 11pt, weight: "bold", fill: black)
    v(6pt)
    it
    v(2pt)
  }
  set figure.caption(separator: "  ")
  set table(
    stroke: (x, y) => (
      top: 0.8pt + black,
      bottom: if y == 0 { 0.8pt + black } else { 0.3pt + rgb("#999999") },
    ),
    inset: (x: 6pt, y: 4pt),
  )
  set list(indent: 1.2em)

  page(margin: (x: margin-x * 1cm, y: margin-y * 1cm))[
    #v(3.2cm)
    #align(center)[
      #text(font: font-heading, size: 24pt, weight: "bold", fill: black)[#title]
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
  outline(title: [目 录], indent: auto, depth: 2)
  pagebreak()
  body
}
