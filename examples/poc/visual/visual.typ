// 合成示例：图片型技术标 PoC（16:9 固定页面）
// 数据均为虚构，仅用于验证固定页面版式、矢量图与信息图排版。

#set document(title: "某医院机电安装工程图册（合成示例）")
#set page(
  width: 33.867cm,
  height: 19.05cm,
  margin: 0pt,
  fill: rgb("#FFFFFF"),
)
#set text(font: ("Source Han Sans", "Microsoft YaHei"), size: 12pt, lang: "zh", region: "cn")

#let navy = rgb("#12304A")
#let accent = rgb("#E8A33D")
#let light = rgb("#F4F6F8")
#let muted = rgb("#6B7785")

#let slide(body) = page(margin: 0pt, fill: white, body)

// ---------- 1 封面 ----------
#slide[
  #block(width: 100%, height: 100%, fill: navy, inset: 0pt)[
    #place(top + left, dx: 2.2cm, dy: 2.1cm)[
      #text(fill: accent, size: 12pt, weight: "bold")[TENDERBLUEPRINT · VISUAL POI]
    ]
    #place(left + horizon, dx: 2.2cm)[
      #block(width: 1.1cm, height: 3.6cm, fill: accent)
      #v(-3.6cm)
      #h(1.9cm)
      #box[
        #text(fill: white, size: 34pt, weight: "bold")[
          某医院综合楼
          #linebreak()
          机电安装工程
        ]
        #v(10pt)
        #text(fill: rgb("#C9D6E3"), size: 17pt)[施工技术图册（合成示例）]
      ]
    ]
    #place(bottom + left, dx: 2.2cm, dy: -1.8cm)[
      #text(fill: rgb("#8FA6BA"), size: 10pt)[
        投标人：某安装工程有限公司（合成示例） · 2026 年 12 月
      ]
    ]
  ]
]

// ---------- 2 项目概况 / KPI ----------
#slide[
  #block(width: 100%, height: 100%, fill: light, inset: 2cm)[
    #text(fill: navy, size: 12pt, weight: "bold")[01 / 项目概况]
    #v(6pt)
    #text(fill: navy, size: 26pt, weight: "bold")[工程关键指标]
    #v(26pt)
    #grid(
      columns: (1fr, 1fr, 1fr, 1fr),
      gutter: 14pt,
      ..(
        ("28,600", "m²", "总建筑面积"),
        ("52.4", "m", "建筑高度"),
        ("420", "日历天", "计划工期"),
        ("4", "个作业面", "分区组织"),
      ).map(((val, unit, label)) => block(
        fill: white,
        radius: 8pt,
        inset: 18pt,
        height: 7.6cm,
        [
          #text(fill: accent, size: 30pt, weight: "bold")[#val]
          #h(4pt)
          #text(fill: muted, size: 12pt)[#unit]
          #v(10pt)
          #text(fill: navy, size: 13pt)[#label]
        ],
      )).flatten(),
    )
    #v(1fr)
    #text(fill: muted, size: 9pt)[合成数据，仅用于版式验证]
  ]
]

// ---------- 3 左图右文 ----------
#slide[
  #grid(
    columns: (1.05fr, 1fr),
    gutter: 0pt,
    block(width: 100%, height: 100%, fill: navy)[
      #place(center + horizon)[
        #image("../assets/site-plan.svg", width: 86%)
      ]
    ],
    block(width: 100%, height: 100%, inset: 1.6cm)[
      #text(fill: accent, size: 11pt, weight: "bold")[02 / 施工总平面]
      #v(8pt)
      #text(fill: navy, size: 24pt, weight: "bold")[分区组织与运输路径]
      #v(14pt)
      #text(fill: rgb("#3D4B5A"), size: 12.5pt)[
        按地下车库、门诊区、住院区、屋面设备区划分四个作业面，
        材料由西侧施工大门进入，经环形临时道路转运至各分区。
      ]
      #v(12pt)
      #for item in (
        "既有院区不停诊，运输错峰组织",
        "设备就位路线与吊装站位单独策划",
        "阶段布置随结构、机电、装修动态调整",
      ) {
        block(inset: (left: 12pt), stroke: (left: 3pt + accent))[
          #text(fill: navy, size: 11.5pt)[#item]
        ]
        v(6pt)
      }
      #v(1fr)
      #text(fill: muted, size: 8.5pt)[示意图未标定比例，尺寸及站位以现场复核为准]
    ],
  )
]

// ---------- 4 工序步骤 ----------
#slide[
  #block(width: 100%, height: 100%, fill: white, inset: 1.5cm)[
    #text(fill: accent, size: 11pt, weight: "bold")[03 / 施工流程]
    #v(6pt)
    #text(fill: navy, size: 24pt, weight: "bold")[机电安装主工序]
    #v(28pt)
    #let step-data = (
      ("01", "预留预埋"),
      ("02", "支吊架"),
      ("03", "主干管"),
      ("04", "设备就位"),
      ("05", "调试移交"),
    )
    #let step-cells = ()
    #for (i, item) in step-data.enumerate() {
      step-cells.push([
        #block(fill: light, radius: 6pt, inset: 14pt, height: 4.2cm)[
          #text(fill: accent, size: 20pt, weight: "bold")[#item.at(0)]
          #v(8pt)
          #text(fill: navy, size: 13pt, weight: "bold")[#item.at(1)]
        ]
      ])
      if i < step-data.len() - 1 {
        step-cells.push([#text(fill: accent, size: 22pt)[→]])
      }
    }
    #grid(
      columns: (1fr, auto, 1fr, auto, 1fr, auto, 1fr, auto, 1fr),
      align: horizon,
      gutter: 6pt,
      ..step-cells,
    )
    #v(24pt)
    #block(fill: navy, inset: 16pt)[
      #text(fill: white, size: 11pt)[
        每道工序完成自检、互检、专检后进入下道工序；隐蔽工程同步形成影像与验收记录。
      ]
    ]
  ]
]

// ---------- 5 进度条 ----------
#slide[
  #block(width: 100%, height: 100%, fill: light, inset: 1.5cm)[
    #text(fill: accent, size: 11pt, weight: "bold")[04 / 进度计划]
    #v(6pt)
    #text(fill: navy, size: 24pt, weight: "bold")[阶段进度示意]
    #v(24pt)
    #grid(
      columns: (4.2cm, 1fr),
      row-gutter: 12pt,
      ..(
        ("施工准备", 30, 1),
        ("预留预埋", 60, 31),
        ("主干管安装", 100, 61),
        ("设备安装", 90, 130),
        ("末端安装", 100, 180),
        ("调试验收", 130, 260),
      ).map(((name, dur, start)) => (
        [
          #text(fill: navy, size: 11pt)[#name]
        ],
        [
          #block(width: 100%, height: 16pt, fill: rgb("#DCE3EA"))[
            #place(left + horizon, dx: (start / 420) * 100%, dy: 0pt)[
              #block(width: (dur / 420) * 100%, height: 16pt, fill: accent)
            ]
          ]
        ],
      )).flatten(),
    )
    #v(1fr)
    #text(fill: muted, size: 9pt)[仅为版式示意，非 CPM 计算结果]
  ]
]

// ---------- 6 组织架构 ----------
#slide[
  #block(width: 100%, height: 100%, fill: white, inset: 1.5cm)[
    #text(fill: accent, size: 11pt, weight: "bold")[05 / 项目组织]
    #v(6pt)
    #text(fill: navy, size: 24pt, weight: "bold")[项目管理架构]
    #v(30pt)
    #grid(
      columns: (1fr, 1fr, 1fr),
      gutter: 18pt,
      ..(
        ("项目经理", "全面履约、资源与对外协调"),
        ("技术负责人", "深化设计、方案与技术交底"),
        ("生产经理", "施工组织、进度与平面协调"),
        ("质量员", "工序验收、隐蔽与整改闭环"),
        ("安全员", "危险源管控、教育交底与巡查"),
        ("专业工程师", "暖通、给排水、电气、消防"),
      ).map(((role, duty)) => block(
        fill: light,
        radius: 6pt,
        inset: 14pt,
        height: 3.4cm,
        [
          #text(fill: navy, size: 14pt, weight: "bold")[#role]
          #v(6pt)
          #text(fill: muted, size: 10pt)[#duty]
        ],
      )).flatten(),
    )
    #v(20pt)
    #block(fill: navy, inset: 14pt)[
      #text(fill: white, size: 10.5pt)[
        管理人员均为合成示例；真实投标须以企业人员库、证书有效期及业绩证据为准。
      ]
    ]
  ]
]
