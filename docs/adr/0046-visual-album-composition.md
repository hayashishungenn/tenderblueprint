# ADR-0046：图册型编排（S24，同一数据双模式呈现）

- 状态：已采纳（合成项目全链路验证；真实项目、已核实工程图与人工逐页签认未验证）
- 日期：2026-12-12
- 决策者：TenderBlueprint 开发

## 背景

S23（ADR-0045）已把屋面防水等 7 个模块蒸馏为工作区（`meta.json` 条件/
参数、`body.md` 稳定块、`visual.json` 块序），并生成 A4 文字型样稿。
任务书 5.2 要求同一内容两种呈现：文字型连续叙述，图册型每页围绕一项
技术问题、以图表和短说明为主并保留数值、单位、前提和例外；第 7 节
S24 要求「同一工法不同条件分支互斥；一份项目数据驱动进度和图册；
缺图与超限能定位」，8.2 的 D07 要求缺件/超长/裁图明确定位、未验证项
不记通过。本批在不改 S23 模块语义与既有模板签名的前提下补齐图册编排：
`distill.album`（选材/绑定/规划/诊断/写出）＋ `typesetting.album`
（计划 → Typst 渲染），纯 Python API、无新增 CLI，示例落在
`examples/distill-roof/album/`（与 `expected/`、`document/` 同居一处，
直接证明三者共用同一工作区与同一项目条件；独立建 `distill-album/`
将重复合成项目定义且割裂同源对照，故不采用）。

## 决策

### 1. 接口与落点

- ``plan_album_pages(modules, texts_by_module, project, *, on_overflow)``
  纯规划：返回页计划、选材结果、绑定正文、待核清单、去重记录、
  缺图诊断、共用图表与块页映射，不写文件；冲突（`condition_conflict`）
  与超限（error 模式，`page_over_limit`）在此 fail-closed 抛错。
- ``write_album_project(...)`` / ``write_album_from_workspace(dir, ...)``
  先在内存渲染全部文件，校验通过才落盘（半套工程不写入）；输出
  ``main.typ``、``base.typ``/``layouts.typ``/``theme.typ``（``templates/visual``
  逐字副本）、``pages/*.typ``、``assets/*.svg``、``album-report.json``、
  ``README.md``。模板组件签名与既有 `build --mode visual` 路径不变。
- 输入项目为纯 dict：``conditions``（选材条件）、``parameters``
  （本次项目参数值）、``title/subtitle/chapter_title/date_label``。
  合成甲/乙由 ``synthetic_project("a"|"b")`` 提供，与 S23 试点同口径。

### 2. 模块到页型映射（用 visual.blocks 与条件选块，不按八章硬编码）

页序按 ``visual.blocks`` 的块顺序与模块主题/块角色规划，每页只答一个
技术问题（页型编号见 `skills/.../page-types.md` PT-01～PT-12）：

| 来源（选中模块/块角色） | 页型 | 组件 | 呈现 |
|---|---|---|---|
| 项目事实 | PT-01 封面 | `tb-cover` | 标题/副标题/合成标识 |
| 项目事实 | PT-02 目录 | `tb-toc-page` | 锚点 `query` 自动页码（见第 6 节） |
| 项目事实 | 章节页 | `tb-section-divider` | `chapter_title` 与选材说明 |
| 主工法（防水主题，含未选主模块时的涂料分支） | PT-06 工序拆解 | `tb-process` | 块正文提取的短步骤标签 |
| 主工法过程/检查块 | PT-06 节点检查 | `tb-checklist` | 绑定正文全句（含待核标记） |
| 主工法记录块 | 交接与记录 | `tb-checklist` | 交接/归档/记录提示全句 |
| 补充条件分支（`branch_of` 已选） | 条件分支拆解＋复验 | `tb-process`＋`tb-checklist` | 分支标签＋全句，页注声明互斥 |
| 成品保护 / 雨季主题模块 | PT-10 清单 | `tb-checklist` | 整模块归属块全句 |
| 质量通病主模块 | PT-10 通病表 | `tb-table-page` | 解析为通病/部位/原因/预防/发现五列 |
| 选材＋CPM＋待核计算值 | PT-07/08 指标 | `tb-kpi` | 总工期/关键活动/选用模块/待核数 |
| 进度数据（CPM） | PT-07 整页大图 | `tb-bigimage` 式图页 | 横道 SVG 满宽＋图注（来源/单位/日期） |
| 分区数据 | PT-09 整页大图 | `tb-bigimage` 式图页 | 平面示意 SVG＋图注（非施工图/待核） |

块角色由正文关键词判定（检查/复查→检查，交接记录/归档→记录，
通病主题→通病行，雨季主题→季节清单）；步骤标签是块正文的提取物，
完整正文只在检查/清单/表页呈现一次。合成招标甲实测 10 页（封面、
目录、章节、卷材工序、节点清单、记录清单、成品保护清单、指标、
横道、平面）；乙（涂料＋雨季）9 页；质量分支条件 13 页（计划级，
页面数由锚点目录自动跟随）。

### 3. 条件选材、互斥与去重（与文字型同一口径）

- 选材同调 ``select_modules``/``bind_parameters``：甲选
  ``roof.waterproof``＋``finish.protection``，乙选
  ``roof.waterproof.coating``＋``seasonal.rainy``；厚度/材料规格、
  雨季阈值缺值进待核清单并在清单页以待核标记呈现，不填旧值。
- 互斥 fail-closed 三重检查：① ``select_modules`` 冲突对非空；
  ② ``mutually_exclusive_with`` 声明对的双方 ``requires`` 同时被满足
  （如卷材与涂料条件并存、局部修补与返工条件并存）；
  ③ 两分支同时被选中。任一命中抛 ``condition_conflict`` 并报告
  冲突模块与条件，不写任何文件、不拼同一页。卷材/涂料与
  局修补/返工的正常二选一由条件本身决定（excludes 落空即排除）。
- 重复正文只完整呈现一次：归属按来源数多者（同数取目录序后者）——
  成品保护句在屋面（1 源）与成品保护（合并 2 源）重复时归后者，
  与文字型样稿的章节归属一致；报告 ``deduped`` 登记被抑制块与归属块。

### 4. 缺图语义（D07）

- ``missing_figures`` 逐项登记 ``figure_id``、视图、图位、标注、
  影响页、归属模块/块与状态（``missing_verified_drawing``）：
  主工法登记节点大样（管道根部/变形缝/阴阳角，标注搭接宽度/封边/
  附加层/收口，涂料为一布两涂剖面），雨季登记排水路线图。
  影响页为工序页与检查页的 ``page_id``，页面以缺图诊断页注呈现。
- 只有两张生成图落盘且均明示性质：进度横道（CPM 计算图，红色关键
  活动）与平面示意（``schematic_pending_dimensions``，另列
  ``schematic_figures`` 待核项：边界尺寸/分区尺寸/路线宽度）。
  节点大样、排水图没有占位图冒充已核实工程图，取得并核实后按预留
  图号（``FIG-NODE-*``）补入。

### 5. 超限语义（长标题/超量文字/高表/图幅）

写入前按 16:9 内容区估算校验（`TITLE_MAX_CHARS=24`、
`PROCESS_MAX_STEPS=5`、`CHECKLIST_MAX_ITEMS=6`、
`CHECKLIST_MAX_CHARS=1200`、`TABLE_MAX_ROWS=6`、
`TABLE_CELL_MAX_CHARS=180`、`BLOCK_MAX_CHARS=240`、图幅宽高比
`[1.2, 4.5]`）；诊断给 ``page_id``、组件、代码与原因。

- ``on_overflow="error"``（默认）：任一超限抛 ``page_over_limit``
  并拒绝写出（不留半套工程），调用方改标题、删重复或改版后重试。
- ``on_overflow="split"``：仅对可分页项（工序步、清单项、表行）按
  上限显式分块并加「（续）」标题，拆分记录入报告 ``splits``；
  单块超长、单元格超长、标题超长、图幅不适配仍报错。
- 禁止静默裁掉工程图、整体缩字或意外增页：页数以计划
  ``expected_pdf_page`` 为准，仓外编译后逐页核对（溢出增页即失败）。

### 6. 与文字型共用数据与页码

- 共用边界：工作区、``select_modules`` 条件、``bind_parameters`` 绑定、
  去重归属、进度活动表与分区分表同源；只呈现层不同（文字型连续段落，
  图册短标签＋清单/表＋整页图）。同句主题用语（数值、单位、否定与
  例外）在提取时保留，待核标记原样带入。
- 共用图表以 ``shared_figures`` 登记（图号、资产、来源、单位、日期
  口径）；横道由 ``planning.cpm.compute_cpm`` 计算（链式手算金标准
  总工期 8 工作日、6 项关键活动）后经 ``graphics.schedule.gantt_svg``
  成图，文字型可用 ``typesetting.album.render_document_figure_snippet``
  以 ``tb-image-caption`` 引用同一资产与图号。两图图注均写数据来源、
  单位与日期口径（横道：整数工作日索引、无日历映射；平面：无比例、
  无测量日期）。
- 页码：``main.typ`` 每页包装放 ``#metadata`` 锚点，目录页以 Typst
  ``query`` 取实际物理页（与最小图册同做法），增删页后自动更新；
  ``album-report.json`` 的 ``pages[].expected_pdf_page`` 与
  ``block_pages``（归属块 → 物理页）供编译后逐页核对，两模式页码
  分别登记、不得互借。

### 7. 合成验证（本机实测）

- 生成：``uv run --all-extras python examples/distill-roof/build_album.py``
  得甲图册 10 页；仓外副本 ``typst compile main.typ`` 成功，每页
  960×540pt，目录页码与实际物理页逐条一致，关键正文、待核标记、
  D11 转义文本、图 7-1/9-1 图注均可检索；乙图册 9 页同口径通过。
- 测试：``tests/test_s24_album.py`` 18 例覆盖同源选材/绑定、卷材与
  涂料及局修补与返工互斥、双冲突 fail-closed、缺图定位、CPM 手算
  复核、标题/长表/清单超限报错与拆页、单块超长硬错误、引用自包含、
  模板副本与重生成一致、无旧值/绝对路径、甲乙仓外编译。无 typst
  或无回退字体时编译用例 skip，不冒充通过。

## 隐私与分发边界

- 公开仓只保留编排/渲染代码、合成项目常量、生成脚本、图册工程文本
  （含合成 SVG）与报告；报告不带工作区绝对路径与源文件路径，
  生成物经旧专有值与绝对路径形扫描。
- 合成活动名、分区名与参数值均为合成占位；真实项目接入时须替换
  活动表、分区表、参数值与图注来源，不得沿用本批合成数值。

## 未实现与风险

- 节点大样、排水路线等已核实工程图未取得（见缺图诊断）；平面示意
  无尺寸/坐标，只作相对关系示意，不作面积与净距结论。
- 进度只出横道整页图；同一 CPM 报告可喂 ``network_svg``，但网络图
  高度在 16:9 槽位内可读性未单独验收，本批不分页呈现。
- A3/非 16:9 画布、自动图片替换与图号回填、正式 `build --mode visual`
  的报告接入不在本批；字体回退列表观感须以指定字体逐页复核。
- 机器编译与结构检查通过不等于人工逐页视觉签认，签认与专家复核
  仍按既有门禁单独登记。

## 后果

- 同一 7 模块工作区可双模式成稿：文字型样稿不重写（`document/`
  未改动），图册从相同 `block_id` 提取标签/清单/结论，选材分歧、
  冲突、缺图与超限均有结构化定位。
- 既有 S23 测试与模板签名保持兼容；新增代码不引入依赖，
  `load_module_workspace` 对块集合不一致显式报错。
