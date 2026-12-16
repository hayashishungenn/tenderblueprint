// 16:9 页面版式组件；页面文件 import "../layouts.typ": * 使用。
#import "base.typ": tb-accent, tb-navy, tb-light, tb-muted

// 字符串型参数（如 KPI 数值、封面标题）中的不可断长 token（连续字母数字串，
// 无连字符/空格分隔）会被 Typst 整段溢出单元格甚至页外。为字符串插入
// 零宽断行点（U+200B，每 12 字簇一处）提供断行机会；仅在行宽不足时才断行。
// content 型参数原样返回，调用方仍应使用连字符分隔的型号写法。
// 代价：PDF 文本层可能含 U+200B，结构性检查须先归一化再匹配原文。
#let tb-break-model(value) = {
  if type(value) == str {
    let out = ""
    for (i, c) in value.clusters().enumerate() {
      out += c
      if calc.rem(i + 1, 12) == 0 { out += "\u{200b}" }
    }
    out
  } else { value }
}

#let tb-cover(kicker, title, subtitle, meta) = block(
  width: 100%, height: 100%, fill: tb-navy, inset: 0pt,
)[
  #place(top + left, dx: 1.2cm, dy: 1.2cm)[#text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]]
  // 竖条与标题须用 grid 分列定位：原 block + 负 v + h 的串联在 Typst 0.15.1 下
  // 标题块回到行首，与竖条重叠遮挡首字（S22c 最小图册渲染实测，改大 h 间距无效）。
  #place(left + horizon, dx: 1.2cm)[
    #grid(columns: (0.5cm, 1fr), gutter: 0.9cm)[
      #block(width: 0.5cm, height: 2.4cm, fill: tb-accent)
    ][
      #text(fill: white, size: 26pt, weight: "bold")[#tb-break-model(title)]
      #v(6pt)
      #text(fill: rgb("#C9D6E3"), size: 13pt)[#tb-break-model(subtitle)]
    ]
  ]
  #place(bottom + left, dx: 1.2cm, dy: -0.9cm)[#text(fill: rgb("#8FA6BA"), size: 8pt)[#tb-break-model(meta)]]
]

// 卡片高度自适应文本：固定高度 block 在长标签/长文时溢出块边界并与下行重叠（T07 实测）。
#let tb-kpi(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr,) * items.len(), gutter: 10pt,
    ..items.map(((value, label)) => block(fill: tb-light, radius: 6pt, inset: 12pt, [
      #text(fill: tb-accent, size: 24pt, weight: "bold")[#tb-break-model(value)]
      #v(6pt)
      #text(fill: tb-navy, size: 11pt)[#tb-break-model(label)]
    ])).flatten(),
  )
]

// S100 图像适配（R-V8）：图槽组件的 visual/images 参数传 image() 内容时
// 应显式给 width: 100%（contain 等比完整显示、不拉伸）；需要裁切时调用方
// 传 cover 图并在图注写明焦点与裁切口径（见 docs/components/visual.md V32）。
// 竖图入横槽、细长平面图入小槽等比例不适配不得静默缩至不可认：改用
// tb-image-text 整图槽、整页大图或在图注显式标注裁切。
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
    ..steps.enumerate().map(((i, item)) => block(fill: tb-light, radius: 6pt, inset: 12pt, [
      #text(fill: tb-accent, size: 18pt, weight: "bold")[#(i + 1)]
      #v(6pt)
      #text(fill: tb-navy, size: 11pt, weight: "bold")[#tb-break-model(item)]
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
    ..items.map(((head, body)) => block(fill: tb-light, radius: 6pt, inset: 14pt, [
      #text(fill: tb-navy, size: 13pt, weight: "bold")[#tb-break-model(head)]
      #v(6pt)
      #text(fill: rgb("#3D4B5A"), size: 10pt)[#tb-break-model(body)]
    ])).flatten(),
  )
]

#let tb-image-gallery(kicker, title, images) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  // 多图网格上限（S100）：单排最多 4 图；更多图每列过窄不可认时显式报错，
  // 改 tb-contact-sheet（缩略对照）或拆页，不得列宽过窄静默通过。
  #if images.len() > 4 {
    panic("tb-image-gallery: 单排图数 " + str(images.len()) + " 超过上限 4，列宽过窄不可认；请改 tb-contact-sheet 或拆页")
  }
  #grid(columns: (1fr,) * images.len(), gutter: 10pt,
    ..images.map(item => block(fill: tb-light, radius: 5pt, inset: 10pt, height: 11cm, item)).flatten(),
  )
]

#let tb-big-number(kicker, title, value, label, body) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(18pt)
  // R-V2：value 必须是字符串。非字符串（content 块）直接报错，不再取 .text
  // 推导字号后侥幸走通（旧行为字号误判且无诊断）。调用方传字符串字面量。
  #if type(value) != str { panic("tb-big-number: value 必须是字符串字面量（非 content 块），收到 " + repr(type(value))) }
  #let raw-value = value
  #let value-size = if raw-value.len() > 48 { 9pt } else if raw-value.len() > 28 { 14pt } else if raw-value.len() > 18 { 22pt } else { 42pt }
  #grid(columns: (1fr, 1.4fr), gutter: 18pt,
    block(fill: tb-light, radius: 8pt, inset: 18pt, [
      #text(fill: tb-accent, size: value-size, weight: "bold")[#tb-break-model(value)]
      #v(8pt)
      #text(fill: tb-navy, size: 12pt)[#tb-break-model(label)]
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
    #text(fill: tb-navy, size: 24pt, weight: "bold")[#tb-break-model(statement)]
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
  // R-V5：排程数据越界显式报错，不再钳制进轨道静默画成合法图。
  // 合法口径：total-days > 0 且每行 start >= 0、duration >= 0、
  // start+duration <= total-days。duration=0 的零长行合法（不画条）。
  #if total-days <= 0 { panic("tb-gantt-strip: total-days 必须为正数，收到 " + repr(total-days)) }
  #for (label, start, duration) in rows {
    if start < 0 or duration < 0 or start + duration > total-days {
      panic("tb-gantt-strip: 排程越界（" + str(label) + " start=" + repr(start) + " duration=" + repr(duration) + " total-days=" + repr(total-days) + "），不得钳制画图")
    }
  }
  #grid(columns: (3.2cm, 1fr), row-gutter: 8pt,
    ..rows.map(((label, start, duration)) => {
      let dx-pct = start / total-days * 100%
      let w-pct = duration / total-days * 100%
      (
        [#text(fill: tb-navy, size: 10pt)[#tb-break-model(label)]],
        [#block(width: 100%, height: 12pt, fill: tb-light)[
          #place(left + horizon, dx: dx-pct)[
            #block(width: w-pct, height: 12pt, fill: tb-accent)
          ]
        ]],
      )
    }).flatten(),
  )
]

// 目录页：items 每项可为纯标题（旧行为：序号+标题，无页码），
// 或 (标题, 页码) 二元组（序号+标题+右对齐页码）。16:9 图册无自动目录，
// 页码由调用方按 build 的 page-index.json 实际 PDF 页填入并复核，
// 不得按页面文件序号猜填（页面增删后须重核）。
#let tb-toc-page(kicker, title, items) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (i, item) in items.enumerate() {
    let entry-title = item
    let entry-page = none
    if type(item) == array and item.len() == 2 {
      entry-title = item.at(0)
      entry-page = item.at(1)
    }
    if entry-page == none {
      grid(columns: (1.2cm, 1fr), gutter: 8pt,
        [#text(fill: tb-accent, size: 12pt, weight: "bold")[#(i + 1)]],
        [#text(fill: tb-navy, size: 11pt)[#entry-title]],
      )
    } else {
      grid(columns: (1.2cm, 1fr, auto), gutter: 8pt,
        [#text(fill: tb-accent, size: 12pt, weight: "bold")[#(i + 1)]],
        [#text(fill: tb-navy, size: 11pt)[#entry-title]],
        [#align(right)[#text(fill: tb-navy, size: 11pt, weight: "bold")[#entry-page]]],
      )
    }
    v(7pt)
  }
]

#let tb-contact-sheet(kicker, title, images) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  // 多图网格上限（S100）：3 列 × 2 行 = 6 图封顶；超限纵向溢出续流，
  // 显式报错改拆页或改 tb-image-gallery，不得被动增页。
  #if images.len() > 6 {
    panic("tb-contact-sheet: 图数 " + str(images.len()) + " 超过上限 6（3列2行），纵向将溢出续页；请拆页或改 tb-image-gallery")
  }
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
    cells.push(block(fill: tb-light, radius: 5pt, inset: 10pt, height: 2.8cm, [#text(fill: tb-navy, size: 11pt)[#tb-break-model(item)]]))
    if i < steps.len() - 1 {
      cells.push([#text(fill: tb-accent, size: 18pt)[→]])
    }
  }
  // 列数须随步骤数动态生成：原硬编码 7 列仅适用于 4 步，其余步数会错行折行。
  #let cols-spec = ()
  #for i in range(steps.len()) {
    cols-spec.push(1fr)
    if i < steps.len() - 1 { cols-spec.push(auto) }
  }
  #if steps.len() > 0 {
    grid(columns: cols-spec, align: horizon, gutter: 6pt, ..cells)
  }
]

#let tb-metric-bar(kicker, title, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (label, value, max-value) in rows {
    // 越界显式报错（与 tb-gantt-strip 同口径）：max-value 须为正，
    // value 须在 [0, max-value] 内；不再钳制 0%–100% 静默通过。
    if max-value <= 0 or value < 0 or value > max-value {
      panic("tb-metric-bar: 指标越界（" + str(label) + " value=" + repr(value) + " max-value=" + repr(max-value) + "），max-value 须为正且 0<=value<=max-value")
    }
    let pct = value / max-value * 100%
    grid(columns: (3cm, 1fr), gutter: 10pt,
      [#text(fill: tb-navy, size: 10pt)[#tb-break-model(label)]],
      [#block(width: 100%, height: 14pt, fill: tb-light)[
        #place(left + horizon)[#block(width: pct, height: 14pt, fill: tb-accent)]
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

// R-V4 / S100 宽表续页：重复表头（repeat: true）保证长表跨页/分片续页时
// 每页/每片均有表头；编排层（render_page_typ）按 rows_per_page 显式分片
// 并给续片标题加「（续）」，表头与题行同步，不靠 Typst 被动续流丢表头。
#let tb-wide-table(kicker, title, header, rows) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #table(columns: header.len(), table.header(repeat: true, ..header), ..rows.flatten())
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

// R-V3：尾行不再写死「计划→执行→检查→改进」。调用方必须显式传入
// cycle-note（说明本页循环语义与闭环口径）；缺失时显式报错，
// 不以无绑定尾行冒充循环结构（步数本身须确为环路内容）。
#let tb-cycle(kicker, title, steps, cycle-note: none) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #if cycle-note == none { panic("tb-cycle: 必须传入 cycle-note 说明循环语义（如环节闭环口径），不得写死尾行冒充") }
  #for (i, step) in steps.enumerate() {
    block(fill: tb-light, radius: 5pt, inset: 10pt, width: 100%)[
      #text(fill: tb-accent, weight: "bold")[#(i + 1)] #h(6pt) #text(fill: tb-navy, size: 11pt)[#step]
    ]
    v(5pt)
  }
  #text(fill: tb-muted, size: 9pt)[#cycle-note]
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

// S47 九页型别名/专用页型：与既有组件同参同源，不另造视觉体系。
#let tb-compare-page(kicker, title, left_title, left_body, right_title, right_body) = tb-compare(
  kicker, title, left_title, left_body, right_title, right_body,
)

#let tb-material-page(kicker, title, header, rows) = tb-table-page(kicker, title, header, rows)

#let tb-steps-page(kicker, title, steps) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #for (i, item) in steps.enumerate() {
    block(fill: tb-light, radius: 4pt, inset: (x: 12pt, y: 8pt), width: 100%)[
      #text(fill: tb-accent, weight: "bold")[#(i + 1)] #h(6pt) #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#item]
    ]
    v(6pt)
  }
]

#let tb-defect-page(kicker, title, defect, cause, correction, prevention) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #grid(columns: (1fr, 1fr), gutter: 12pt,
    block(fill: rgb("#FDF1E7"), radius: 5pt, inset: 12pt, [
      #text(fill: rgb("#7A3E12"), size: 12pt, weight: "bold")[缺陷]
      #v(4pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#defect]
    ]),
    block(fill: tb-light, radius: 5pt, inset: 12pt, [
      #text(fill: tb-navy, size: 12pt, weight: "bold")[原因]
      #v(4pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#cause]
    ]),
    block(fill: tb-light, radius: 5pt, inset: 12pt, [
      #text(fill: tb-navy, size: 12pt, weight: "bold")[纠正]
      #v(4pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#correction]
    ]),
    block(fill: tb-light, radius: 5pt, inset: 12pt, [
      #text(fill: tb-navy, size: 12pt, weight: "bold")[预防]
      #v(4pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#prevention]
    ]),
  )
]

// 节点详图可读性（S100）：多图等分时单图过窄不可认须显式报错改单图放大页。
#let tb-node-index-page(kicker, title, images, missing: ()) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(14pt)
  #if images.len() > 3 {
    panic("tb-node-index-page: 节点图 " + str(images.len()) + " 张超过单排上限 3，单图过窄不可读；请改单图放大详图页或整页大图")
  }
  #if images.len() == 0 {
    block(fill: rgb("#FDF1E7"), radius: 5pt, inset: 14pt, width: 100%)[
      #text(fill: rgb("#7A3E12"), size: 11pt, weight: "bold")[缺图清单]
      #v(6pt)
      #for item in missing {
        text(fill: rgb("#3D4B5A"), size: 10.5pt)[- #item]
        linebreak()
      }
      #text(fill: rgb("#3D4B5A"), size: 10pt)[未取得授权原图前不以示意冒充；未核尺寸不推算。]
    ]
  } else {
    grid(columns: (1fr,) * images.len(), gutter: 10pt,
      ..images.map(item => block(fill: tb-light, radius: 5pt, inset: 10pt, height: 11cm, item)).flatten(),
    )
    if missing.len() > 0 {
      v(8pt)
      text(fill: rgb("#7A3E12"), size: 10pt)[缺图：#missing.join("、")]
    }
  }
]

// 平面大图可读性（S100）：有图时必须给出 note 口径（比例/待核/来源），
// 缺口径不以空行通过；细线条小字平面图须整页大图放大，本槽仅示意口径。
#let tb-site-plan-page(kicker, title, image: none, missing: (), legend: (), note: "") = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(12pt)
  #if image != none and note == "" {
    panic("tb-site-plan-page: 平面图页缺少 note 口径（比例/待核/来源须写明），不得空行通过；细线条小字平面图请改整页大图放大")
  }
  #if image != none {
    block(fill: tb-light, radius: 5pt, inset: 10pt, height: 11cm, width: 100%)[#image]
  } else {
    block(fill: rgb("#FDF1E7"), radius: 5pt, inset: 14pt, width: 100%)[
      #text(fill: rgb("#7A3E12"), size: 11pt, weight: "bold")[缺图清单]
      #v(6pt)
      #for item in missing {
        text(fill: rgb("#3D4B5A"), size: 10.5pt)[- #item]
        linebreak()
      }
    ]
  }
  #if legend.len() > 0 {
    v(8pt)
    text(fill: rgb("#3D4B5A"), size: 10pt)[图例：#legend.join("；")]
  }
  #if note != "" {
    v(6pt)
    text(fill: tb-muted, size: 9pt)[#note]
  }
]

#let tb-schedule-resource-page(kicker, title, rows, total-days: 1, resources: ()) = [
  #tb-gantt-strip(kicker, title, rows, total-days: total-days)
  #if resources.len() > 0 {
    v(10pt)
    text(fill: tb-navy, size: 11pt, weight: "bold")[资源峰值]
    v(6pt)
    for item in resources {
      text(fill: rgb("#3D4B5A"), size: 10.5pt)[- #item]
      linebreak()
    }
  }
]

#let tb-inspection-page(kicker, title, items) = tb-checklist(kicker, title, items)

// 每页评审问题块（S19，图片型）：一页只答一个评审问题，四段同页固定结构——
// 评审问题（顶部问题条）→ 主图（左）→ 数据依据（右，含来源/单位/时间范围）
// → 结论（底部结论条，主图、依据与结论不得拆页）。六参数均为必填，
// 缺依据或缺结论时调用方不得以空内容绕过，应改用普通版式并登记缺口。
#let tb-review-question(kicker, title, question, visual, basis, conclusion) = [
  #text(fill: tb-accent, size: 10pt, weight: "bold")[#kicker]
  #v(4pt)
  #text(fill: tb-navy, size: 22pt, weight: "bold")[#title]
  #v(10pt)
  #block(fill: tb-light, radius: 6pt, inset: 12pt, width: 100%)[
    #text(fill: tb-accent, size: 11pt, weight: "bold")[评审问题　]
    #text(fill: tb-navy, size: 12pt)[#question]
  ]
  #v(10pt)
  #grid(columns: (1.35fr, 1fr), gutter: 14pt,
    block(fill: tb-light, radius: 6pt, inset: 12pt, width: 100%, height: 8.2cm, [
      #text(fill: tb-navy, size: 11pt, weight: "bold")[主图]
      #v(6pt)
      #visual
    ]),
    block(fill: tb-light, radius: 6pt, inset: 12pt, width: 100%, height: 8.2cm, [
      #text(fill: tb-navy, size: 11pt, weight: "bold")[数据依据]
      #v(6pt)
      #text(fill: rgb("#3D4B5A"), size: 10.5pt)[#basis]
    ]),
  )
  #v(10pt)
  #block(fill: tb-navy, radius: 6pt, inset: 12pt, width: 100%)[
    #text(fill: tb-accent, size: 11pt, weight: "bold")[结论　]
    #text(fill: white, size: 12pt)[#conclusion]
  ]
]
