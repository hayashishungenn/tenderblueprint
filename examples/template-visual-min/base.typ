// TenderBlueprint 图片型技术标模板（16:9 默认）
// 页面内容由 build --mode visual 组装；页面文件可 import 本文件的组件。

#import "theme.typ": accent, navy, light, muted

#let tb-accent = accent
#let tb-navy = navy
#let tb-light = light
#let tb-muted = muted

// S100 O2：margin 可为单数值（四边等距，旧口径）或 (top,right,bottom,left)
// 四元组（单位 cm）。标题字体经 tb-title 的 font 参数透传（大图页），
// 不再保留未被函数体引用的 title-font 死参数（复核 7bcd9fb 退回修正）。
// 旧调用（单数值 margin）行为不变，31 版式兼容。
#let tb-visual-page(
  body,
  width: 33.867,
  height: 19.05,
  margin: 1.2,
  number: none,
) = {
  let page-margin = if type(margin) == array {
    (top: margin.at(0) * 1cm, right: margin.at(1) * 1cm, bottom: margin.at(2) * 1cm, left: margin.at(3) * 1cm)
  } else {
    margin * 1cm
  }
  page(
    width: width * 1cm,
    height: height * 1cm,
    margin: page-margin,
    fill: white,
    numbering: number,
  )[#body]
}

#let tb-kicker(value) = text(fill: tb-accent, size: 10pt, weight: "bold")[#value]

// S100 O2：font 参数为标题字体链（数组）；缺省 none 时走全局正文字体回退。
#let tb-title(value, font: none) = block(
  below: 0.6em,
  if font == none {
    text(fill: tb-navy, size: 24pt, weight: "bold")[#value]
  } else {
    text(font: font, fill: tb-navy, size: 24pt, weight: "bold")[#value]
  },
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
