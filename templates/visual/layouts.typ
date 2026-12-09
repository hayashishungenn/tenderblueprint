// 16:9 页面版式组件；页面文件 import "../layouts.typ": * 使用。
#import "base.typ": tb-accent, tb-navy, tb-light, tb-muted

#let tb-cover(kicker, title, subtitle, meta) = block(
  width: 100%, height: 100%, fill: tb-navy, inset: 0pt,
)[
  #place(top + left, dx: 1.2cm, dy: 1.2cm)[#text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]]
  #place(left + horizon, dx: 1.2cm)[
    #block(width: 0.5cm, height: 2.4cm, fill: tb-accent)
    #v(-2.4cm)
    #h(0.9cm)
    #block[
      #text(fill: white, size: 26pt, weight: "bold")[#title]
      #v(6pt)
      #text(fill: rgb("#C9D6E3"), size: 13pt)[#subtitle]
    ]
  ]
  #place(bottom + left, dx: 1.2cm, dy: -0.9cm)[#text(fill: rgb("#8FA6BA"), size: 8pt)[#meta]]
]

#let tb-kpi(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr,) * items.len(), gutter: 10pt,
    ..items.map(((value, label)) => block(fill: tb-light, radius: 6pt, inset: 12pt, height: 6.2cm, [
      #text(fill: tb-accent, size: 24pt, weight: "bold")[#value]
      #v(6pt)
      #text(fill: tb-navy, size: 11pt)[#label]
    ])).flatten(),
  )
]

#let tb-image-text(kicker, title, body, visual: none, image_left: true) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #if image_left {
    grid(columns: (1fr, 1fr), gutter: 14pt,
      block(fill: tb-light, radius: 6pt, inset: 12pt, height: 12cm, visual), body)
  } else {
    grid(columns: (1fr, 1fr), gutter: 14pt,
      body, block(fill: tb-light, radius: 6pt, inset: 12pt, height: 12cm, visual))
  }
]

#let tb-process(kicker, title, steps) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(18pt)
  #grid(columns: (1fr,) * steps.len(), gutter: 10pt,
    ..steps.enumerate().map(((i, item)) => block(fill: tb-light, radius: 6pt, inset: 12pt, height: 4.6cm, [
      #text(fill: tb-accent, size: 18pt, weight: "bold")[#(i + 1)]
      #v(6pt)
      #text(fill: tb-navy, size: 11pt, weight: "bold")[#item]
    ])).flatten(),
  )
]

#let tb-compare(kicker, title, left_title, left_body, right_title, right_body) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr, 1fr), gutter: 14pt,
    block(fill: tb-light, radius: 6pt, inset: 14pt, [
      #text(fill: tb-navy, size: 13pt, weight: "bold")[#left_title]
      #v(8pt)
      #text(fill: rgb("#3D4B5A"), size: 10pt)[#left_body]
    ]),
    block(fill: tb-light, radius: 6pt, inset: 14pt, [
      #text(fill: tb-navy, size: 13pt, weight: "bold")[#right_title]
      #v(8pt)
      #text(fill: rgb("#3D4B5A"), size: 10pt)[#right_body]
    ]),
  )
]

#let tb-table-page(kicker, title, header, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #table(columns: header.len(), table.header(..header), ..rows.flatten())
]
