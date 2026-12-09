// CeTZ 施工平面示意（合成数据，单位：米）
// 验证坐标、图层、道路宽度、吊装半径、尺寸标注与文字可检索性。
#import "@preview/cetz:0.4.2"

#set page(paper: "a4", margin: 1.6cm)
#set text(font: ("SimSun", "Source Han Sans"), size: 9pt, lang: "zh")

#align(center)[#text(size: 15pt, weight: "bold")[施工平面布置示意（CeTZ）]]
#align(center)[#text(size: 8.5pt, fill: rgb("#666666"))[合成示例；坐标单位 m；未标定底图不得用于精确施工放样]]

#cetz.canvas(length: 0.12cm, {
  import cetz.draw: *
  // 场地边界 120m × 90m
  line((0, 0), (120, 0), (120, 90), (0, 90), close: true, stroke: (paint: rgb("#12304A"), thickness: 0.6pt))
  // 主体建筑
  rect((10, 10), (55, 45), fill: rgb("#D7E1EA"), stroke: (paint: rgb("#12304A"), thickness: 0.5pt))
  content((32.5, 27.5), [综合楼], anchor: "center")
  // 办公区
  rect((68, 58), (96, 78), fill: rgb("#DDE7D5"), stroke: (paint: rgb("#3D6B35"), thickness: 0.5pt))
  content((82, 68), [办公区], anchor: "center")
  // 材料堆场
  rect((62, 12), (90, 32), fill: rgb("#E8E0C8"), stroke: (paint: rgb("#8A6D1F"), thickness: 0.5pt))
  content((76, 22), [材料堆场], anchor: "center")
  // 临时道路（宽 6m）
  line((4, 50), (116, 50), stroke: (paint: rgb("#E8A33D"), thickness: 6 * 0.12cm))
  content((100, 53), [临时道路 6m], anchor: "center")
  // 吊装半径（概念，需专项验算）
  circle((58, 50), radius: 30, stroke: (paint: rgb("#C0392B"), thickness: 0.5pt, dash: "dashed"))
  content((58, 82), [汽车吊 30m 半径（概念）], anchor: "center")
  // 出入口
  rect((0, 46), (4, 54), fill: rgb("#12304A"))
  content((6, 58), [施工大门], anchor: "west")
  // 指北针
  line((110, 82), (110, 88), mark: (end: ">"))
  content((110, 90), [N], anchor: "center")
  // 尺寸标注：场地宽度
  line((0, -5), (120, -5), mark: (start: "<", end: ">"))
  content((60, -8), [120 m], anchor: "center")
  // 图例
  content((0, -16), [图例：实线=场地边界；浅蓝=建筑；浅绿=办公；浅黄=堆场；橙色=临时道路；红虚线=吊装半径], anchor: "west")
})
