// 页面 7：整页大图。图片按宽度等比适配、不拉伸，完整显示在本页内容区内；
// 图题紧跟图片下方同页输出（图号/题名/来源三段），页码由 main.typ 统一给出。
#import "../base.typ": tb-kicker, tb-title

#tb-kicker[合成示意]
#tb-title[施工分区示意（整页大图）]
#image("../assets/site-overview.svg", width: 100%)
#v(8pt)
#align(center)[
  #text(size: 9pt, fill: rgb("#5B6B7C"))[图 7-1　合成施工分区示意；来源：合成分区数据（非施工图，尺寸及站位待核实）]
]
