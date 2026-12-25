// TenderBlueprint A4 正文组件；按需 import，不强制每本使用。

// 字符串型参数（如指标数值）中的不可断长 token（连续字母数字串，无连字符/
// 空格分隔）会被 Typst 整段溢出单元格甚至页外。为字符串插入零宽断行点
// （U+200B，每 12 字簇一处）提供断行机会；仅在行宽不足时才断行。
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

#let tb-param-table(rows, caption: none) = figure(
  table(columns: (auto, 1fr, auto, 1fr), table.header([参数], [数值], [单位], [来源]), ..rows.flatten()),
  caption: caption,
)

#let tb-steps-table(rows, caption: none) = figure(
  table(columns: (auto, 1fr, 1fr), table.header([序号], [工序], [控制要点]), ..rows.flatten()),
  caption: caption,
)

#let tb-check-table(rows, caption: none) = figure(
  table(columns: (auto, 1fr, 1fr), table.header([检查项], [控制要求], [验收方式]), ..rows.flatten()),
  caption: caption,
)

#let tb-risk-table(rows, caption: none) = figure(
  table(columns: (auto, 1fr, 1fr), table.header([风险], [主要措施], [验收要求]), ..rows.flatten()),
  caption: caption,
)

#let tb-people-table(rows, caption: none) = figure(
  table(columns: (1fr, auto, 1fr), table.header([岗位], [人数], [资格要求]), ..rows.flatten()),
  caption: caption,
)

#let tb-evidence-table(rows, caption: none) = figure(
  table(columns: (auto, 1fr, 1fr, 1fr), table.header([证据 ID], [来源], [位置], [说明]), ..rows.flatten()),
  caption: caption,
)

// 跨页长表（S19）：裸 table 不进 figure；表题行与列标题行同置于
// table.header(repeat: true)，续页重复题行与列标题，表题不与表格分离。
// 续页题行文字与首页相同（无「续」字，Typst 无首/续页分支题注），
// 「续表」识别靠同一题行重现；number 供手工编号（如 [3-1]），编号一致性须全文检索。
// columns 不传时保持旧行为（header 列数个 auto 列）；caption 旧调用只传题注文本亦可。
#let tb-long-table(header, rows, caption: none, number: none, columns: none, row-numbers: false) = context {
  let first-page = here().page()
  let display-header = if row-numbers { ([序号], ..header) } else { header }
  let display-rows = if row-numbers {
    rows.enumerate().map(((i, row)) => ([#(i + 1)], ..row))
  } else { rows }
  let cols = if columns == none { display-header.len() } else { columns }
  let title-text = if number == none and caption == none {
    none
  } else if number == none {
    caption
  } else if caption == none {
    [表 #number]
  } else {
    [表 #number　#caption]
  }
  if title-text == none {
    table(columns: cols, table.header(repeat: true, ..display-header), ..display-rows.flatten())
  } else {
    table(
      columns: cols,
      table.header(
        repeat: true,
        table.cell(colspan: display-header.len(), align(center)[#text(weight: "bold")[#context if here().page() > first-page [续表　]#title-text]]),
        ..display-header,
      ),
      ..display-rows.flatten(),
    )
  }
}

// 标题与首段绑定（S47）：sticky 块使标题不被分页与首段拆开，续页题行由
// tb-long-table 的重复表头承担跨页续表标识；图题与图形绑定见 tb-image-caption。
#let tb-bind-heading-first(heading-content, first-content) = block(sticky: true)[
  #heading-content
  #first-content
]

#let tb-note(body) = block(
  fill: rgb("#F4F6F8"),
  stroke: (left: 3pt + rgb("#E8A33D")),
  inset: (x: 10pt, y: 6pt),
)[#text(size: 9pt)[#body]]

#let tb-metric-grid(items, cols: 4) = grid(
  columns: (1fr,) * cols,
  gutter: 10pt,
  ..items.map(((value, label)) => block(
    fill: rgb("#F4F6F8"), radius: 4pt, inset: 10pt,
    [
      #text(size: 16pt, weight: "bold", fill: rgb("#12304A"))[#tb-break-model(value)]
      #linebreak()
      #text(size: 9pt, fill: rgb("#6B7785"))[#tb-break-model(label)]
    ],
  )).flatten(),
)

#let tb-image-pair(left, right, caption: none) = figure(
  grid(columns: (1fr, 1fr), gutter: 8pt, left, right),
  caption: caption,
)

#let tb-numbered-steps(items) = enum(..items.enumerate().map(((i, item)) => [#item]))

#let tb-appendix(title, body) = {
  pagebreak()
  heading(level: 1)[#title]
  body
}

#let tb-signature-block(rows) = table(
  columns: (1fr, 1fr, 1fr),
  table.header([单位], [岗位], [签字/日期]),
  ..rows.flatten(),
)

#let tb-landscape-page(body) = page(flipped: true, margin: 2cm)[#body]

#let tb-numbered(body, caption, key, kind: image) = [
  #figure(body, caption: caption, kind: kind, supplement: if kind == table [表] else [图])#label(key)
]
#let tb-reference(key) = ref(label(key))

// 单图与题注同处一个 figure 并以不可断块包裹：图放不下当页剩余高度时整组
// 移至次页，题注不留在前页（图题分离修复）；source 为数据来源/状态小字行，
// 随题注一并输出。width 约束图块宽度（默认满行宽）；图片本身已设宽
// （如 55%）时块宽不覆盖其自身宽度，在块内按图片默认对齐显示。
// 残余限制：不可断块会使调用处后置 <label> 无法附加到内部 figure，
// 故本组件不提供 @label 自动引用；图号写进 caption 文本（如 [图 3-1 …]），
// 编号一致性由全文检索复核（与长表手工编号同一口径）。
#let tb-image-caption(image, caption: none, width: 100%, source: none) = {
  let cap = if source == none {
    caption
  } else if caption == none {
    [来源：#source]
  } else {
    [#caption#linebreak()#text(size: 8pt)[来源：#source]]
  }
  let body = align(center)[#block(width: width)[#image]]
  block(breakable: false)[
    #figure(body, caption: cap, supplement: [图])
  ]
}

#let tb-image-triplet(left, middle, right, caption: none) = figure(
  grid(columns: (1fr, 1fr, 1fr), gutter: 6pt, left, middle, right),
  caption: caption,
)

#let tb-formula-block(formula, caption: none) = figure(
  block(align(center, formula)),
  caption: caption,
)

#let tb-toc(depth: 2) = outline(title: [目 录], indent: auto, depth: depth)

#let tb-attachment-index(rows, caption: [附件索引]) = figure(
  table(columns: (auto, 1fr, 1fr), table.header([序号], [附件名称], [页/位置]), ..rows.flatten()),
  caption: caption,
)

#let tb-revision-table(rows, caption: [修订记录]) = figure(
  table(columns: (auto, auto, 1fr, auto), table.header([版本], [日期], [修改说明], [编制人]), ..rows.flatten()),
  caption: caption,
)
