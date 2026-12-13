// 内部检查图册。正文由 JSON 传入，按纯文字排版。
#let ink = rgb("#133345")
#let teal = rgb("#076961")
#let paper = rgb("#f6f6ef")
#set page(width: 320mm, height: 180mm, margin: (x: 18mm,y: 14mm), fill: paper)
#set text(font: ("Microsoft YaHei","SimHei","Noto Sans SC","Source Han Sans"), size: 15pt, fill: ink, lang: "zh")
#set par(leading: .62em, spacing: 0pt)
#let cards = json("cards.json")
// 已有五字段卡沿用原版。工序和图名只作为文字，禁止从卡片读入外部文件。
#let detail(c, key) = c.at(key, default: "").trim()
#let panel(title, value, color: teal) = block(width: 100%, inset: (left: 4mm), stroke: (left: 1.6pt + color))[
  #text(size: 12pt, weight: "bold", fill: color, title)
  #v(1.8mm)
  #text(size: 13pt, value)
]

#let method-card(c, i, fields) = {
  let steps = detail(c, "steps")
  let checks = detail(c, "checks")
  let exceptions = detail(c, "exceptions")
  let figure = detail(c, "figure")
  set par(leading: .52em)
  text(size: 11pt, weight: "bold", fill: teal)[施工组织设计　/　专项检查手册]
  h(1fr)
  text(size: 11pt)[内部草稿　·　模拟要求　　#(i + 1) / #cards.len()]
  v(3mm)
  line(length: 100%, stroke: 1pt + teal)
  v(4mm)
  text(size: if c.title.len() > 30 { 20pt } else { 24pt }, weight: "bold", c.title)
  v(3mm)
  text(size: 13pt, fill: teal)[适用条件　#(c.when)]
  v(5mm)
  if steps != "" {
    block(width: 100%, fill: rgb("#dfeee8"), inset: 3.5mm)[
      #text(size: 13pt, weight: "bold", fill: teal)[施工顺序]　
      #text(size: 14pt, steps.replace("->", "→").replace("→", " → "))
    ]
    v(5mm)
  }
  grid(columns: (1.45fr, 1fr), gutter: 7mm,
    block(width: 100%, fill: ink, inset: 6mm)[
      #text(size: 12pt, fill: rgb("#99e3ce"))[施工要点]
      #v(3mm)
      #text(size: 16pt, fill: white, c.body)
    ],
    block(width: 100%)[
      #text(size: 12pt, fill: teal, weight: "bold")[项目核对表]
      #v(2mm)
      #for (j, f) in fields.enumerate() {
        block(width: 100%, inset: (y: 2.6mm), stroke: (bottom: .6pt + rgb("#bdcec9")))[
          #grid(columns: (9mm, 1fr, 11mm),
            text(size: 11pt, fill: teal)[0#(j + 1)],
            text(size: 13pt, f),
            text(size: 11pt, fill: teal)[待核])
        ]
      }
    ])
  v(6mm)
  grid(columns: (1fr, 1fr), gutter: 7mm,
    panel("检查要点", if checks == "" { "待补充检查依据" } else { checks }),
    panel("异常处理", if exceptions == "" { "待核处置要求" } else { exceptions }, color: rgb("#955119")))
  v(5mm)
  block(width: 100%, inset: 3mm, fill: rgb("#ebe6d6"))[
    #text(size: 12pt, weight: "bold")[复核提醒]　#text(size: 12pt, c.avoid)
  ]
  v(3mm)
  text(size: 11pt, fill: teal)[待补图　#if figure == "" { "尚未指定配图" } else { figure }]
}

#for (i,c) in cards.enumerate() {
  if i > 0 { pagebreak() }
  let fields = c.fields.split("、")
  if ("steps", "checks", "exceptions", "figure").any(key => detail(c, key) != "") {
    context {
      let card = block(width: 284mm, breakable: false, method-card(c, i, fields))
      let height = measure(card).height
      let factor = calc.min(1.0, 151mm / height)
      assert(factor >= .80, message: "检查页内容过长，请精简或拆分后再编译")
      scale(x: factor * 100%, y: factor * 100%, origin: top + left, reflow: true, card)
    }
    continue
  }
  text(size: 11pt, weight: "bold", fill: teal)[施工组织设计　/　专项检查手册]
  h(1fr)
  text(size: 11pt)[内部草稿　·　模拟要求　　#(i + 1) / #cards.len()]
  v(4mm)
  line(length:100%, stroke:1pt+teal)
  v(7mm)
  text(size:28pt, weight:"bold", c.title)
  v(4mm)
  text(size:13pt, fill:teal)[适用条件　#(c.when)]
  v(9mm)
  grid(columns:(1.24fr,1fr),gutter:9mm,
    block(width:100%,height:73mm,fill:ink,inset:8mm)[
      #set text(fill:white)
      #text(size:12pt,fill:rgb("#99e3ce"))[编制要点]
      #v(4mm)
      #text(size:17pt,c.body)
    ],
    block(width:100%)[
      #text(size:12pt,fill:teal)[项目核对表]
      #v(4mm)
      #for (j,f) in fields.enumerate() {
        block(width:100%,inset:(y:3.4mm),stroke:(bottom:0.6pt+rgb("#bdcec9")))[
          #text(size:12pt,fill:teal)[0#(j + 1)]　#text(size:14pt,f)#h(1fr)#text(size:11pt,fill:teal)[待核]
        ]
      }
    ])
  v(9mm)
  block(width:100%,inset:4mm,fill:rgb("#ebe6d6"))[
    #text(size:13pt,weight:"bold")[复核提醒]　#text(size:13pt,c.avoid)
  ]
}
