// CeTZ 冷冻水系统原理示意（合成数据）
#import "@preview/cetz:0.4.2"

#set page(paper: "a4", margin: 1.6cm)
#set text(font: ("SimSun", "Source Han Sans"), size: 9pt, lang: "zh")

#align(center)[#text(size: 15pt, weight: "bold")[冷冻水系统原理示意（CeTZ）]]
#align(center)[#text(size: 8.5pt, fill: rgb("#666666"))[合成示例；设备参数、管径与阀门配置需按设计图纸核实]]

#cetz.canvas(length: 1cm, {
  import cetz.draw: *
  // 设备框
  rect((0, 3), (3.2, 5), fill: rgb("#D7E1EA"), stroke: rgb("#12304A"))
  content((1.6, 4), [冷水机组], anchor: "center")
  rect((5.2, 3), (8.2, 5), fill: rgb("#DDE7D5"), stroke: rgb("#3D6B35"))
  content((6.7, 4), [冷冻水泵], anchor: "center")
  rect((10.2, 3), (13.4, 5), fill: rgb("#E8E0C8"), stroke: rgb("#8A6D1F"))
  content((11.8, 4), [空调机组], anchor: "center")
  rect((5.2, 7), (8.2, 9), fill: rgb("#F0D9D9"), stroke: rgb("#8A2F2F"))
  content((6.7, 8), [冷却塔], anchor: "center")
  // 供水/回水管线
  line((3.2, 4.4), (5.2, 4.4), mark: (end: ">"))
  line((8.2, 4.4), (10.2, 4.4), mark: (end: ">"))
  line((11.8, 5), (11.8, 6.5), (6.7, 6.5), (6.7, 7), mark: (end: ">"))
  line((6.7, 9), (6.7, 9.8), (1.6, 9.8), (1.6, 5), mark: (end: ">"))
  // 标注
  content((4.2, 4.7), [供水], anchor: "center")
  content((9.2, 4.7), [供水], anchor: "center")
  content((9.6, 6.8), [回水], anchor: "center")
  content((3.2, 9.8), [回水], anchor: "center")
  content((1.6, 2.5), [7/12 ℃], anchor: "center")
  // 阀门与过滤器示意
  line((4.2, 4.1), (4.2, 4.7), stroke: rgb("#C0392B"))
  content((4.2, 3.5), [阀], anchor: "center")
  line((9.2, 4.1), (9.2, 4.7), stroke: rgb("#C0392B"))
  content((9.2, 3.5), [阀], anchor: "center")
})
