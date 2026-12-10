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

#let tb-long-table(header, rows, caption: none) = {
  table(columns: header.len(), table.header(..header), ..rows.flatten())
  v(4pt)
  if caption != none { align(center)[#text(size: 9pt)[#caption]] }
}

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

#let tb-image-caption(image, caption: none) = figure(image, caption: caption)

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
