// AntV Infographic 12 类工程语义样例（合成数据，经 foreignObject→text 后处理）
#set page(paper: "a4", margin: 1.1cm)
#set text(font: ("SimSun", "Source Han Sans"), size: 8.5pt, lang: "zh", region: "cn")
#set figure(numbering: none)
#set figure.caption(separator: "  ")

#let figures = (
  ("svg/timeline.svg", "施工阶段时间线", 92%),
  ("svg/acceptance.svg", "验收与移交节点", 92%),
  ("svg/comparison.svg", "方案对比", 92%),
  ("svg/swot.svg", "风险 SWOT", 92%),
  ("svg/hierarchy.svg", "施工管理 WBS", 92%),
  ("svg/mindmap.svg", "项目组织职责", 92%),
  ("svg/steps.svg", "机电安装主工序", 58%),
  ("svg/quality.svg", "质量控制要点", 92%),
  ("svg/safety.svg", "安全管理层级", 78%),
  ("svg/quadrant.svg", "重难点对策矩阵", 88%),
  ("svg/resources.svg", "月度劳动力投入", 90%),
  ("svg/machinery.svg", "主要机械投入计划", 90%),
)

#for (i, item) in figures.enumerate() {
  if i > 0 { pagebreak() }
  figure(
    image(item.at(0), width: item.at(2)),
    caption: [图 #(i + 1)　#item.at(1)（合成示例）],
  )
}
