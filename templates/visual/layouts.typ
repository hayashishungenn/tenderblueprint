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

#let tb-timeline(kicker, title, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #table(columns: (auto, 1fr, 1fr), table.header([时间], [节点], [说明]), ..rows.flatten())
]

#let tb-grid-2x2(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr, 1fr), gutter: 12pt,
    ..items.map(((head, body)) => block(fill: tb-light, radius: 6pt, inset: 14pt, height: 5.6cm, [
      #text(fill: tb-navy, size: 13pt, weight: "bold")[#head]
      #v(6pt)
      #text(fill: rgb("#3D4B5A"), size: 10pt)[#body]
    ])).flatten(),
  )
]

#let tb-image-gallery(kicker, title, images) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr,) * images.len(), gutter: 10pt,
    ..images.map(item => block(fill: tb-light, radius: 5pt, inset: 10pt, height: 11cm, item)).flatten(),
  )
]

#let tb-big-number(kicker, title, value, label, body) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(18pt)
  #grid(columns: (1fr, 1.4fr), gutter: 18pt,
    block(fill: tb-light, radius: 8pt, inset: 18pt, height: 9cm, [
      #text(fill: tb-accent, size: 42pt, weight: "bold")[#value]
      #v(8pt)
      #text(fill: tb-navy, size: 12pt)[#label]
    ]),
    body,
  )
]

#let tb-checklist(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for item in items {
    block(fill: tb-light, radius: 4pt, inset: (x: 12pt, y: 8pt), width: 100%)[
      #text(fill: tb-accent, weight: "bold")[✓] #h(6pt) #text(fill: tb-navy, size: 11pt)[#item]
    ]
    v(6pt)
  }
]

#let tb-org(kicker, title, root, children) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(16pt)
  #align(center)[
    #block(fill: tb-navy, radius: 6pt, inset: 12pt, [#text(fill: white, size: 13pt, weight: "bold")[#root]])
  ]
  #v(10pt)
  #grid(columns: (1fr,) * children.len(), gutter: 12pt,
    ..children.map(item => block(fill: tb-light, radius: 6pt, inset: 12pt, [#text(fill: tb-navy, size: 11pt)[#item]])).flatten(),
  )
]

#let tb-section-divider(kicker, title, subtitle) = block(
  width: 100%, height: 100%, fill: tb-navy, inset: 1.4cm,
)[
  #v(5cm)
  #text(fill: tb-accent, size: 11pt, weight: "bold")[#kicker]
  #v(8pt)
  #text(fill: white, size: 30pt, weight: "bold")[#title]
  #v(8pt)
  #text(fill: rgb("#C9D6E3"), size: 13pt)[#subtitle]
]

#let tb-quote(kicker, statement, source) = [
  #v(4cm)
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(10pt)
  #block(stroke: (left: 4pt + tb-accent), inset: (left: 16pt), [
    #text(fill: tb-navy, size: 24pt, weight: "bold")[#statement]
  ])
  #v(10pt)
  #text(fill: tb-muted, size: 10pt)[— #source]
]

#let tb-columns(kicker, title, left_title, left_body, right_title, right_body) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr, 1fr), gutter: 18pt,
    [
      #text(fill: tb-navy, size: 14pt, weight: "bold")[#left_title]
      #v(8pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#left_body]
    ],
    [
      #text(fill: tb-navy, size: 14pt, weight: "bold")[#right_title]
      #v(8pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#right_body]
    ],
  )
]

#let tb-definition-table(kicker, title, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #table(columns: (auto, 1fr), table.header([术语], [定义]), ..rows.flatten())
]

#let tb-status-board(kicker, title, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #table(columns: (1fr, auto, auto), table.header([事项], [状态], [责任]), ..rows.flatten())
]

#let tb-gantt-strip(kicker, title, rows, total-days: 420) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (3.2cm, 1fr), row-gutter: 8pt,
    ..rows.map(((label, start, duration)) => (
      [#text(fill: tb-navy, size: 10pt)[#label]],
      [#block(width: 100%, height: 12pt, fill: tb-light)[
        #place(left + horizon, dx: (start / total-days) * 100%)[
          #block(width: (duration / total-days) * 100%, height: 12pt, fill: tb-accent)
        ]
      ]],
    )).flatten(),
  )
]

#let tb-toc-page(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (i, item) in items.enumerate() {
    grid(columns: (1.2cm, 1fr), gutter: 8pt,
      [#text(fill: tb-accent, size: 12pt, weight: "bold")[#(i + 1)]],
      [#text(fill: tb-navy, size: 11pt)[#item]],
    )
    v(7pt)
  }
]

#let tb-contact-sheet(kicker, title, images) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #grid(columns: (1fr, 1fr, 1fr), gutter: 8pt,
    ..images.map(item => block(fill: tb-light, radius: 4pt, inset: 8pt, height: 4.8cm, item)).flatten(),
  )
]

#let tb-arrow-flow(kicker, title, steps) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(16pt)
  #let cells = ()
  #for (i, item) in steps.enumerate() {
    cells.push(block(fill: tb-light, radius: 5pt, inset: 10pt, height: 2.8cm, [#text(fill: tb-navy, size: 11pt)[#item]]))
    if i < steps.len() - 1 {
      cells.push([#text(fill: tb-accent, size: 18pt)[→]])
    }
  }
  #grid(columns: (1fr, auto, 1fr, auto, 1fr, auto, 1fr), align: horizon, gutter: 6pt, ..cells)
]

#let tb-metric-bar(kicker, title, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (label, value, max-value) in rows {
    grid(columns: (3cm, 1fr), gutter: 10pt,
      [#text(fill: tb-navy, size: 10pt)[#label]],
      [#block(width: 100%, height: 14pt, fill: tb-light)[
        #place(left + horizon)[#block(width: (value / max-value) * 100%, height: 14pt, fill: tb-accent)]
      ]],
    )
    v(7pt)
  }
]

#let tb-party-list(kicker, title, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #table(columns: (1fr, auto, 1fr), table.header([单位/岗位], [人数], [职责]), ..rows.flatten())
]

#let tb-warning-box(kicker, title, body) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #block(fill: rgb("#FDF1E7"), stroke: (left: 4pt + tb-accent), inset: 16pt)[
    #text(fill: rgb("#7A3E12"), size: 11pt)[#body]
  ]
]

#let tb-two-images(kicker, title, left, right, left_caption: "", right_caption: "") = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #grid(columns: (1fr, 1fr), gutter: 14pt,
    block(fill: tb-light, radius: 5pt, inset: 10pt, height: 10.5cm, [
      #left
      #v(4pt)
      #text(fill: tb-muted, size: 9pt)[#left_caption]
    ]),
    block(fill: tb-light, radius: 5pt, inset: 10pt, height: 10.5cm, [
      #right
      #v(4pt)
      #text(fill: tb-muted, size: 9pt)[#right_caption]
    ]),
  )
]

#let tb-wide-table(kicker, title, header, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #table(columns: header.len(), table.header(..header), ..rows.flatten())
]

#let tb-checklist-grid(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #grid(columns: (1fr, 1fr), gutter: 10pt,
    ..items.map(item => block(fill: tb-light, radius: 4pt, inset: 10pt, [
      #text(fill: tb-accent, weight: "bold")[✓] #h(4pt) #text(fill: tb-navy, size: 10.5pt)[#item]
    ])).flatten(),
  )
]

#let tb-pyramid(kicker, title, levels) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (i, level) in levels.enumerate() {
    align(center)[
      #block(
        width: (100% - i * 8%), height: 2.2cm,
        fill: if i == 0 { tb-navy } else { tb-light },
        inset: 10pt,
        [#align(center + horizon)[#text(fill: if i == 0 { white } else { tb-navy }, size: 11pt)[#level]]],
      )
    ]
    v(4pt)
  }
]

#let tb-cycle(kicker, title, steps) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (i, step) in steps.enumerate() {
    block(fill: tb-light, radius: 5pt, inset: 10pt, width: 100%)[
      #text(fill: tb-accent, weight: "bold")[#(i + 1)] #h(6pt) #text(fill: tb-navy, size: 11pt)[#step]
    ]
    v(5pt)
  }
  #text(fill: tb-muted, size: 9pt)[循环推进：计划→执行→检查→改进]
]

#let tb-summary-page(kicker, title, points) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 24pt, weight: "bold")[#title]
  #v(18pt)
  #for (i, point) in points.enumerate() {
    grid(columns: (0.8cm, 1fr), gutter: 8pt,
      [#text(fill: tb-accent, size: 16pt, weight: "bold")[#(i + 1)]],
      [#text(fill: tb-navy, size: 12pt)[#point]],
    )
    v(10pt)
  }
]
