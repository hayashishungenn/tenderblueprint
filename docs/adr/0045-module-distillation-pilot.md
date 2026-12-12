# ADR-0045：屋面防水模块蒸馏试点（S23a）

- 状态：已采纳（合成语料全链路验证；真实历史样本未验证）
- 日期：2026-12-12
- 决策者：TenderBlueprint 开发

## 背景

S22b（ADR-0044）只完成结构提取与定位，任务书第 9 节要求首次施工先
做「一份可检查的屋面防水模块」：原稿选择、重复段删除、工法分支、
变量替换、正文保留与来源映射逐项展示在差异表中，再交给文字型模板
形成首份样稿。S23a 先行落地 `distill/modules.py` 单模块模型（提交
`aad1692`），本批补齐「合成语料 → 提取 → 蒸馏 → 工作区/差异表 →
文字型样稿 → 仓外编译」全链路试点（`examples/distill-roof/`、
`tests/test_s23_roof_pilot.py`），并修复独立复审对模块模型提出的
P1–P3 缺陷。图册型（S24）、自足内容包分发（S25）不在本批。

## 决策

### 1. 模块模型与状态（`distill/modules.py`，复用既有 API）

- 模块字段：`module_id/version/status/topics/requires/excludes/
  parameters/blocks/visual/review/status_history`，分支模块另加
  `branch_of/mutually_exclusive_with`。键集白名单与
  `schemas/distill-module.schema.json` 的 `additionalProperties:false`
  对齐（顶层与参数/块/来源/视觉/复核/状态履历对象）：未知键、
  `default/default_value/fallback`、覆盖核心字段的 `extra` 一律拒绝。
- 状态主链 `candidate → pending → reusable → retired`（`retired`
  终态）。新建模块最高到 `pending`：禁止直接构造 `reusable/retired`。
  进入 `reusable` 必须显式提供 `block_texts` 全集核对占位符↔参数
  登记与块集合一致性；`status=reusable` 的模块在 `validate_module` 与
  `write_module_workspace` 中自动附加全部阻断项（pending 块、未复核、
  条件冲突、附件缺失、无条件登记），直接改字典绕过流转不可行。
  `reusable` 只代表可作草稿素材（`draft_material_only`）。
- 内容块 `origin ∈ retained/parameterized/merged/edited/pending`，
  其中前四者必须有来源映射；`block_id` 须匹配
  `^[A-Za-z0-9][A-Za-z0-9_.\-]*$`。来源项白名单
  `{source_id, locator, family}`，`family` 透传到集成面，使
  `effective_vote_count` 对「同源多导出件只计一票」在真实块来源上生效。

### 2. 归并取舍与文本比较（`compare_paragraphs`）

- 全文规范化哈希相同才可去重合并；相似度只找候选。
- 否定词按同义分组多重集计数（不得/禁止/严禁/不可/不能/不应为一组），
  「不得…不得…」与「不得…可以…」计数不同即阻断，不再按在场集合判断。
- 数值与单位归一后逐位比较：中文数词（十五=15、三毫米=3mm）、
  全角数字、单位同义（毫米→mm、厘米→cm、日→天、㎡→m2）。
- 顺序按顺序词相对位置序列比较（先/后/首先/其次/然后/再/最后，
  长词优先）；工法词集合出现任一增删（对称差非空）即阻断，
  共享「卷材」的热熔/冷粘之分不放行。

### 3. 参数化与绑定

- `parameterize_text`：拒绝空/重复/占位符形态旧值；先核对全部旧值
  在原文中存在，再按长度倒序单次同时替换——互为子串的旧值不依赖
  顺序，已插入占位符不会被二次匹配。参数 `values` 须与声明类型匹配
  （数值型须数值、长度/工期非负、日期须 `YYYY-MM-DD`、enum 须非空
  字符串枚举），旧值不得藏在默认值或枚举首项中冒充合法取值。
- `bind_parameters`：占位符允许空格形态 `{{ key }}`，按正则逐个替换
  并核对替换次数；绑定值为 `None`/空白串按缺失处理（待核/排除/阻断），
  含占位符的值拒绝绑定；绑定后断言无残留 `{{...}}`。缺值且
  `missing=pending` 时写 `【待核：<label>】` 并登记待核项
  （key、受影响块、所需依据类型），绝不回填旧值。
- `scan_residuals`：空禁止词抛错；比较前全角→半角、大小写折叠、
  去空白归一（防大小写/全半角/空白绕过）；命中分级
  `severity=hard`（显式禁止词）与 `heuristic`（楼号/年份/审批/工期
  承诺/型号编号启发式）。规范号类代码（GB50010 等）过滤，
  不误报为型号残留。

### 4. 写出与正文标记

- `write_module_workspace`：重复 `module_id` 直接报错；白名单序列化
  （meta 只写 schema 字段）；写前成套预检——逐模块校验与 reusable
  阻断、body.md 渲染→解析 round-trip、全部块残留扫描、全体产物
  绝对路径形正则与硬禁止词扫描——任一失败整批拒绝；全部内容内存
  构建后写入同级临时目录成套构建，整体 rename 发布（旧目录暂存
  备份，失败自动恢复），不写半套目录。
- `body.md` 块标记：块文本含 `<!-- tb:block` 直接拒绝（防伪造标记）；
  解析时首个标记前的非空内容报错（防静默丢首段）。
- `escape_typst_literal`（D11）：历史文本一律按普通文本转义，含
  `# @ * _ \` [ ] < > { } ^ ~`、行内 `//`、行首列表/标题标记与数字
  枚举（`1.`/`1)`）；`$` 用 `\u{24}`。模块 `body.md` 原样保存，
  转义只发生在样稿生成时。

### 5. 屋面防水试点链路（合成证据）

- 合成历史稿 A–D 与招标甲/乙由 `examples/distill-roof/build_corpus.py`
  以 python-docx/JSON 生成到被 gitignore 的
  `.research-cache/distill-roof/source/`（二进制不提交）；A 含基层/
  工序/成品保护与旧楼号、旧厚度、旧材料规格、旧工期句，B 含与 A
  完全重复的基层段及独有节点检查/交接记录/归档句，C 为涂料另一
  材料体系，D 为雨季施工。全部合成，无真实项目名/人员/证书。
- 蒸馏结果（`examples/distill-roof/expected/`，状态均为 reusable）：
  - `roof.waterproof`（7 块）：b01 A/B 基层段去重保留一次（来源
    合并登记 A、B 两源并经 `compare_paragraphs` 证明完全重复）；
    b02 A 工序句参数化（作业区域/防水层厚度/材料规格）；
    b03 B 独有节点检查并入；b04 B 交接记录保留；b05 A 成品保护
    保留；b06 B 归档句参数化并入；b07 记录提示保留（D11，模块
    正文原样）。含旧工期的历史进度句整体舍弃。
  - `roof.waterproof.coating`：C 涂料体系 2 块另存为互斥条件分支
    （`branch_of/mutually_exclusive_with` 指向主模块），不拼入主工法。
  - `seasonal.rainy`：D 雨季 2 块另存季节模块，不混入屋面模块。
  - 选材互斥：招标甲条件（卷材）只选主模块；招标乙条件（涂料＋
    雨季）选涂料分支＋季节模块、排除主模块，无冲突对。
- 差异表 `expected/difference-table.md` 由 `render_diff_markdown`
  生成，逐块显示匿名来源 ID（`dst-` 内容哈希）与真实段落定位、
  origin、保留/合并/参数化/另存/舍弃处置、处理后内容与理由。
  工作区另含 `catalog.json`、`provenance.json`（只带匿名 ID、哈希、
  段落数与决策，不含源文件路径）及每模块 `meta.json`（白名单序列化）、
  `body.md`、`visual.json`。提交前扫描确认不含旧楼号/旧厚度/旧工期/
  旧型号、绝对路径与缓存路径。
- 文字型样稿 `examples/distill-roof/document/`：`main.typ` 固定
  traditional 等价参数（与 S22c 最小工程同一做法），
  `base.typ/components.typ` 为 `templates/document/` 逐字副本，
  章节文件用相对 `#import "../components.typ"`，与
  `build --mode document` 物化布局兼容（由试点测试以
  `build_document(compile_pdf=False)` 结构验证）。
  正文含 A 基层/工序原句、B 节点检查与交接记录（重复段只出现
  一次）、成品保护要求；作业区域由招标甲绑定，厚度/材料规格缺失
  进待核清单；D11 历史文本转义后以普通文本呈现。
  样稿复制到仓库外仅用 Typst 编译成功，A4、3 页（本机 SimSun，
  页限 6，字体回退时页数可变但不得变相删强制内容）。

### 6. S23b 三试点补充（2026-12-12，不改上文决策）

- 新增合成稿 E（成品保护）、F（质量通病）、G（雨季扩写）后，同一
  `distill.modules` API 生成 `finish.protection`（5 块）、
  `quality.defects`（4 块，三类通病按部位/原因/预防/发现方法分块＋
  返修复验通用要求）及扩写后的 `seasonal.rainy`（6 块：常态准备、
  触发条件、响应、停工防潮、雨后复查恢复、值守记录），均经状态流转
  进入 reusable，无模型/API 变更。
- 条件冲突样例：E 与 A 重复的禁止踩踏句经 `compare_paragraphs` 证明
  完全重复后在成品保护模块去重保留一次（来源合并 A、E）；E 的
  「允许踩踏」句仅差否定语义，逐项比较为禁止合并，整体舍弃并登记
  原因（D01），不进入任何模块。F 的局部修补与返工重做另存
  `quality.defects.local` / `.rework` 互斥分支（`branch_of` 指向主模块、
  互斥于彼此），处理条件二选一；两条件同时命中时两分支均被排除
  （fail-closed），不拼成同一做法。
- G 的旧降雨阈值数值参数化为 `rainfall_threshold_mm`（length/mm，
  `source=standard`，`missing=pending`，无 `default`/`values` 旧值）；
  缺本次依据时绑定结果为待核标记并登记影响块，旧值不入正文（D02）。
  D/G 重复的雨季两句同样去重保留一次并合并两源。
- 样稿组稿：招标甲条件登记「要求成品保护」后选入
  `finish.protection` 并新增成品保护章节；与屋面模块同句的保护句
  只在该章完整叙述一次（屋面章节不再重复），雨季模块仅在雨季条件
  成立时选入。S23a 既有金标准（去重、涂料互斥、参数待核、D11 原样
  文本）保持不变，仅目录集合与招标甲选材期望随新模块扩展。

## 隐私与分发边界

- 公开仓只保留生成脚本（内含合成旧值常量，与既有模块测试金标准
  同一性质）、sanitized 工作区快照、差异表与样稿文本；源 DOCX 与
  招标 JSON 只在被 gitignore 的缓存目录，二进制生成物不提交，
  样稿目录不提交 `main.pdf`。
- 发布文件只带匿名来源 ID 与页/段定位；源 ID 由内容哈希派生，
  与文件名无关。注意：python-docx 生成的 DOCX 压缩包时间戳会使
  同一脚本不同时刻重跑的 `dst-` ID 变化——已提交 `expected/` 中的
  ID 是该次生成快照；正文、定位与结构确定性不变，测试只锁结构与
  正文、不锁哈希值。
- 私有路径与真实内容不得写入代码、测试、示例或日志（任务书第 3 节）。

## 未实现与 S24/S25 接口

- 本批未做：图册型呈现（S24 从同一内容块出检查/交接流程页）、
  自足内容包分发与版本回退（S25 的 `manifest.json/current.json`
  契约）、四模块批量扩库（成品保护/质量通病/雨季施工其余模块）、
  按新招标自动组稿入口（S26）。`visual.json` 本批仅登记连续排版
  块序，为 S24 提供块级输入。
- S24 接口：`visual.blocks` 已按施工顺序登记块 ID；图册从同一块
  提取步骤/动作/结论时须保留参数绑定结果、待核标记与否定/例外句，
  互斥分支按 `branch_of/mutually_exclusive_with` 二选一，不得同页拼装。
- S25 接口：工作区契约（`catalog.json` 条目含条件与参数键、
  `provenance.json` 含来源哈希与决策）可直接被内容包打包校验；
  撤销/损坏时按来源 ID 反查受影响块并阻断 reusable 引用
  （`validate_module` 对 reusable 自动阻断已覆盖该情形）。
- 工具链边界：python-docx 为既有可选依赖（`--all-extras`），本批
  未新增第三方依赖；仓外编译依赖系统字体回退列表，正式排版仍须以
  SimSun 校准核定（见样稿 README）。

## 后果

- 合成试点全链路可复现：`build_corpus.py` 重跑即得同结构工作区与
  样稿；`tests/test_s23_roof_pilot.py` 独立金标准复核去重、分支
  互斥、雨季隔离、旧值清零、待核字段、D11 原样文本与仓外编译。
- `modules.py` 公开 API 保持兼容，仅收紧闸门：新建最高 pending、
  进入 reusable 须带正文、写出白名单与原子发布、比较/绑定/残留/
  参数化失败语义显式化。既有 16 例模块测试断言未放宽（仅两处
  reusable 调用补齐新必填入参）。
