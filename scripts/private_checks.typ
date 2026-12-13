// 内部检查图册。正文由 JSON 传入，按纯文字排版。
#let ink = rgb("#133345")
#let teal = rgb("#076961")
#let paper = rgb("#f6f6ef")
#set page(width: 320mm, height: 180mm, margin: (x: 18mm,y: 14mm), fill: paper)
#set text(font: ("Microsoft YaHei","SimHei","Noto Sans SC","Source Han Sans"), size: 15pt, fill: ink, lang: "zh")
#set par(leading: .62em, spacing: 0pt)
#let cards = json("cards.json")
#for (i,c) in cards.enumerate() {
  if i > 0 { pagebreak() }
  let fields = c.fields.split("、")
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
