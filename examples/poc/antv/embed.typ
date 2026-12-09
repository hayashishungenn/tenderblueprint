// AntV Infographic 后处理 SVG 的 Typst 嵌入验证（公开合成数据）
#set page(paper: "a4", margin: 1.4cm)
#set text(font: ("SimSun", "Source Han Sans"), size: 10pt, lang: "zh", region: "cn")

= AntV 信息图嵌入测试

#figure(image("svg/timeline.svg", width: 88%), caption: [施工阶段时间线（合成）])
#figure(image("svg/comparison.svg", width: 96%), caption: [方案对比（合成）])
#figure(image("svg/swot.svg", width: 96%), caption: [项目风险 SWOT（合成）])
#figure(image("svg/hierarchy.svg", width: 96%), caption: [施工管理 WBS（合成）])

#v(4pt)
#text(size: 9pt)[说明：上述 SVG 由 AntV SSR 输出后经 foreignObject→text 后处理；文字可检索，版式仍需逐图复核。]
