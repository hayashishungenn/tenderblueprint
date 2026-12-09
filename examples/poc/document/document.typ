// 合成示例：文字型技术标 PoC
// 数据均为虚构，仅用于验证中文连续排版、目录、跨页表格与图片嵌入。

#set document(
  title: "某医院综合楼机电安装工程技术标（合成示例）",
  author: "TenderBlueprint PoC",
)

#set page(
  paper: "a4",
  margin: (x: 2.6cm, y: 2.5cm),
  numbering: "1",
  header: align(right)[
    #text(size: 8.5pt, fill: rgb("#666666"))[某医院综合楼机电安装工程技术标（合成示例）]
  ],
)

#set text(
  font: ("SimSun", "Source Han Serif SC"),
  size: 10.5pt,
  lang: "zh",
  region: "cn",
)
#set par(
  justify: true,
  leading: 1.55em,
  spacing: 0.6em,
  first-line-indent: 2em,
)
#set heading(numbering: "1.1")
#show heading.where(level: 1): it => [
  #set text(font: ("Source Han Sans", "SimHei"), size: 16pt, weight: "bold")
  #v(12pt)
  #it
  #v(6pt)
]
#show heading.where(level: 2): it => [
  #set text(font: ("Source Han Sans", "SimHei"), size: 13pt, weight: "bold")
  #v(8pt)
  #it
  #v(4pt)
]
#set list(indent: 1.2em)
#set figure.caption(separator: "  ")
#set table(
  stroke: (x, y) => (
    top: 0.8pt + rgb("#333333"),
    bottom: if y == 0 { 0.8pt + rgb("#333333") } else { 0.3pt + rgb("#999999") },
  ),
  inset: (x: 6pt, y: 4pt),
)
#show table.cell.where(y: 0): set text(font: ("Source Han Sans", "SimHei"), weight: "bold")

// ---------- 封面 ----------
#page(margin: (x: 2.6cm, y: 3.2cm))[
  #v(3.2cm)
  #align(center)[
    #text(font: ("Source Han Sans", "SimHei"), size: 24pt, weight: "bold")[
      某医院综合楼机电安装工程
    ]
    #v(10pt)
    #text(font: ("Source Han Sans", "SimHei"), size: 18pt)[施工组织设计]
  ]
  #v(1.4cm)
  #align(center)[
    #text(size: 11pt, fill: rgb("#555555"))[
      投标人：某安装工程有限公司（合成示例）\\
      编制日期：2026 年 12 月
    ]
  ]
  #v(1.2cm)
  #align(center)[
    #text(size: 9pt, fill: rgb("#777777"))[
      本文件为 TenderBlueprint 排版 PoC 合成样例，不构成真实投标文件
    ]
  ]
  #v(1fr)
  #align(center)[
    #text(size: 9pt, fill: rgb("#999999"))[TenderBlueprint / Typst 0.15.1]
  ]
]

// ---------- 目录 ----------
#page[
  #outline(title: [目 录], indent: auto, depth: 2)
]

// ---------- 正文 ----------
= 工程概况

== 项目基本情况

本项目为某医院综合楼机电安装工程（合成示例），建筑面积约 28,600 m²，地下 2 层、地上 12 层，主要施工内容包括暖通空调、给排水、电气、消防、智能化及设备安装。项目位于既有院区内，施工期间院区需保持正常运营，材料运输、噪声控制、扬尘控制和成品保护要求高。

本方案围绕"不停诊施工、分区移交、机电先行、调试穿插"的总体思路组织，按地下车库、门诊区、住院区、屋面设备区四个作业面划分施工段，各专业按管线综合深化顺序穿插施工。

== 主要工程参数

#figure(
  table(
    columns: (auto, 1fr, auto, 1fr),
    [参数], [数值], [单位], [来源],
    [总建筑面积], [28,600], [m²], [合成招标文件第 2 章],
    [建筑高度], [52.4], [m], [合成建施图 A-01],
    [冷冻水供回水温度], [7 / 12], [℃], [合成设计说明 H-03],
    [设计使用年限], [50], [年], [合成设计说明 A-01],
    [计划工期], [420], [日历天], [合成招标文件投标人须知],
  ),
  caption: [主要工程参数表（合成数据）],
)

== 编制依据

#table(
  columns: (auto, 1fr, auto),
  table.header([序号], [依据名称], [适用说明]),
  ..range(1, 141).map(i => (
    [#i],
    [合成依据文件第 #i 项：施工及验收相关标准摘录],
    [用于工序质量控制与验收],
  )).flatten(),
)
#v(4pt)
#align(center)[#text(size: 9pt)[表 2　编制依据清单（合成数据，用于验证跨页表头重复）]]

= 施工部署

== 总体施工顺序

施工准备 → 预留预埋 → 支吊架安装 → 主干管安装 → 设备就位 → 末端安装 → 系统试压冲洗 → 单机调试 → 联动调试 → 分区验收移交。

#figure(
  image("../assets/site-plan.svg", width: 88%),
  caption: [施工总平面示意（合成矢量图，尺寸未标定，仅作概念示意）],
)

== 施工准备

#figure(
  table(
    columns: (auto, 1fr, 1fr),
    table.header([工作项], [完成标准], [责任人]),
    [图纸会审], [各专业会审记录闭合], [项目技术负责人],
    [材料报审], [主要材料品牌及参数获监理确认], [专业工程师],
    [临水临电], [满足施工及消防要求], [项目生产经理],
    [样板引路], [首段支吊架及管线样板验收通过], [质量员],
  ),
  caption: [施工准备工作（合成数据）],
)

= 施工进度计划

总工期 420 日历天。施工准备 30 天，预留预埋与主干管 110 天，设备安装 90 天，末端及系统安装 100 天，调试与验收 90 天（含穿插）。关键线路为：施工准备 → 冷冻机房设备基础 → 冷水机组就位 → 冷冻水主干管 → 系统试压冲洗 → 联动调试 → 竣工验收。

#figure(
  table(
    columns: (auto, 1fr, auto, auto),
    table.header([阶段], [主要工作], [开始（第 N 天）], [完成（第 N 天）]),
    [准备], [深化设计、材料报审、临设], [1], [30],
    [预埋], [套管、预留洞、防雷接地], [31], [90],
    [主干], [支吊架、主管、竖井立管], [61], [160],
    [设备], [机房设备运输就位、减振], [130], [220],
    [末端], [风机盘管、风口、喷头、灯具], [180], [280],
    [调试], [试压、冲洗、单机、联动], [260], [390],
    [验收], [专项验收、资料移交], [380], [420],
  ),
  caption: [施工进度阶段表（合成数据；非 CPM 计算结果）],
)

= 质量与安全措施

== 质量控制要点

管道安装坡向、坡度、支吊架间距、套管封堵、保温厚度与连续性、设备减振、电气接地与绝缘、消防联动逻辑为质量控制重点。每道工序执行"三检制"，隐蔽工程留存影像与验收记录。

== 安全风险控制

#figure(
  table(
    columns: (auto, 1fr, 1fr),
    table.header([风险], [主要控制措施], [验收要求]),
    [高处作业], [临边防护、安全带、作业平台], [班前检查记录],
    [临时用电], [三级配电、两级保护、漏保测试], [绝缘与接地测试记录],
    [受限空间], [通风、检测、监护、应急], [作业许可与检测记录],
    [设备吊装], [吊装方案、荷载核算、警戒区], [专业审核与旁站],
  ),
  caption: [主要安全风险与控制措施（合成数据）],
)

= 附表

#figure(
  table(
    columns: (auto, 1fr, auto),
    table.header([序号], [承诺事项], [状态]),
    ..range(1, 21).map(i => (
      [#i],
      [合成承诺事项 #i：按招标文件及经批准方案执行],
      [待内部确认],
    )).flatten(),
  ),
  caption: [承诺事项登记（合成数据，未经确认为企业承诺）],
)
