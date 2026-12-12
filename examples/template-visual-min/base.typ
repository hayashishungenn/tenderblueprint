// TenderBlueprint 图片型技术标模板（16:9 默认）
// 页面内容由 build --mode visual 组装；页面文件可 import 本文件的组件。

#import "theme.typ": accent, navy, light, muted

#let tb-accent = accent
#let tb-navy = navy
#let tb-light = light
#let tb-muted = muted

#let tb-visual-page(
  body,
  width: 33.867,
  height: 19.05,
  margin: 1.2,
  number: none,
) = page(
  width: width * 1cm,
  height: height * 1cm,
  margin: margin * 1cm,
  fill: white,
  numbering: number,
)[#body]

#let tb-kicker(value) = text(fill: tb-accent, size: 10pt, weight: "bold")[#value]

#let tb-title(value) = block(
  below: 0.6em,
  text(fill: tb-navy, size: 24pt, weight: "bold")[#value],
)

#let tb-card(title, body, fill: tb-light) = block(
  fill: fill,
  radius: 5pt,
  inset: 12pt,
  [
    #text(fill: tb-navy, size: 12pt, weight: "bold")[#title]
    #v(4pt)
    #text(fill: rgb("#3D4B5A"), size: 10pt)[#body]
  ],
)
