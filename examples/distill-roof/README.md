# 屋面防水蒸馏试点（distill-roof，S23a/S23b，合成）

一条可复现的全合成链路：合成历史语料 → S22b 结构提取 → S23a 模块
蒸馏 → sanitized 模块工作区＋差异表 → 文字型样稿 → 仓外 Typst 编译。
S23b 在屋面防水试点基础上补成品保护、质量通病与雨季施工扩写三个试点
及条件冲突样例（互斥处理分支、语义相反句、旧阈值待核）。
无真实项目名、人员、证书或私有路径；源 DOCX 二进制只生成在被
gitignore 的缓存目录，不提交。

## 目录结构

```text
distill-roof/
├── build_corpus.py          # 合成语料生成＋蒸馏＋样稿生成的唯一脚本入口
├── README.md                # 本文件
├── expected/                # 已提交的 sanitized 模块工作区（重跑脚本刷新）
│   ├── catalog.json         # 模块目录：条件、参数键、状态
│   ├── provenance.json      # 匿名来源 ID/哈希/段落数与取舍决策（无源路径）
│   ├── difference-table.md  # 逐块差异表（来源 ID/定位/处置/理由）
│   └── modules/
│       ├── roof.waterproof/           # 卷材主模块（7 块，reusable）
│       ├── roof.waterproof.coating/   # 涂料互斥条件分支（2 块）
│       ├── finish.protection/         # 成品保护模块（5 块，S23b）
│       ├── quality.defects/           # 质量通病主模块（4 块，S23b）
│       ├── quality.defects.local/     # 局部修补互斥分支（2 块，S23b）
│       ├── quality.defects.rework/    # 返工重做互斥分支（2 块，S23b）
│       └── seasonal.rainy/            # 雨季季节模块（扩写 6 块，S23b）
└── document/                # 文字型样稿（可整份复制到仓库外编译）
    ├── main.typ             # traditional 等价参数＋章节 include
    ├── base.typ             # templates/document/base.typ 逐字副本
    ├── components.typ       # templates/document/components.typ 逐字副本
    ├── chapters/01-roof-waterproof.typ
    ├── chapters/02-finish-protection.typ
    └── README.md
```

## 合成语料范围（`.research-cache/distill-roof/source/`，不入库）

运行脚本后在该目录生成（用 `python-docx`，无其他新依赖）：

| 文件 | 内容 |
|---|---|
| `synthetic-history-a.docx` | 基层检查、工序（含旧楼号/旧厚度/旧材料规格）、成品保护、记录提示（含 Typst 语法字符）、含旧工期的历史进度句 |
| `synthetic-history-b.docx` | 与 A 完全相同的基层段（重复）、独有节点检查、交接记录、归档句 |
| `synthetic-history-c.docx` | 另一种材料体系：涂料涂膜施工两句 |
| `synthetic-rainy-season-d.docx` | 雨季施工两句 |
| `synthetic-finish-protection-e.docx` | 成品保护：覆盖/封闭/限行、与 A 重复的禁止踩踏句、语义相反的允许踩踏句（D01 反例）、检查、损伤修复、含旧部位名的移交归档句 |
| `synthetic-quality-defects-f.docx` | 质量通病三类（部位/原因/预防/发现方法）与通用返修复验，及局部修补、返工重做两种互斥处理做法 |
| `synthetic-rainy-season-g.docx` | 雨季扩写：常态准备、含无依据旧降雨阈值的触发条件、原样重复 D 两句、雨后复查恢复、值守记录 |
| `tender-a.json` | 合成招标甲：屋面防水/节点处理/成品保护、指定章节标题「屋面防水施工方法」与页限 6、卷材体系；条件含「要求成品保护」；只给作业区域参数 |
| `tender-b.json` | 合成招标乙：更换部位与材料体系为涂料、增加雨季施工条件（仅选材互斥验证，不生成样稿） |

旧值字面量只存在于被 gitignore 的源 DOCX 与生成脚本/试点测试的
金标准常量中；`expected/` 与 `document/` 经扫描不含旧楼号、旧厚度、
旧工期、旧型号、旧降雨阈值、绝对路径或缓存路径。

## 模块蒸馏结果

- `roof.waterproof`：b01 基层检查（A/B 重复段经 `compare_paragraphs`
  证明完全相同后去重保留一次，来源合并登记两源）；b02 工序句参数化
  （作业区域/防水层厚度/材料规格）；b03 B 独有节点检查并入；
  b04 B 交接记录保留；b05 成品保护保留；b06 B 归档句参数化并入；
  b07 记录提示保留。含旧工期的历史进度句整体舍弃。
- `roof.waterproof.coating`：C 涂料体系另存互斥条件分支
  （声明与主模块互斥），不拼入卷材主工法。
- `finish.protection`（S23b，5 块）：b01 覆盖/封闭/限行与保护对象；
  b02 与 A 完全重复的禁止踩踏句经证明后去重保留一次（来源合并 A、E）；
  b03 检查；b04 损伤修复与复查；b05 移交归档句参数化（作业区域）。
  E 中与 b02 仅差否定语义的「允许踩踏」句经逐项比较禁止合并，整体
  舍弃并在差异表登记原因（D01）。
- `quality.defects`（S23b，4 块）：三类通病（搭接翘边渗漏、混凝土裂缝、
  抹灰空鼓开裂）按发生部位、可能原因、预防、发现方法分块，b04 为发现后
  标识、返修后同一方法复查与复验记录的通用要求。局部修补与返工重做
  另存互斥分支 `quality.defects.local` / `quality.defects.rework`
  （各 2 块，声明 `branch_of=quality.defects` 且互斥于彼此），不拼入
  主模块、互不混入；两种处理方式同时命中条件时两分支均被排除
  （fail-closed），须先明确处理条件再重选。
- `seasonal.rainy`（S23b 扩写，6 块）：b01 常态准备；b02 触发条件
  （无依据旧降雨阈值参数化为 `rainfall_threshold_mm` 待核参数，旧数值
  不入正文）与暴雨预警；b03 遮盖/排水响应、b04 雷雨大风停工与防潮
  （D/G 重复句去重保留一次并合并两源）；b05 雨后复查与恢复；b06 值守
  交接与按日记录。仍与屋面主模块分离。
- 七个模块均走 `candidate → pending → reusable`（仅作草稿素材）。
  选材规则：招标甲条件（屋面＋卷材＋交叉作业＋要求成品保护）选
  `roof.waterproof`＋`finish.protection`，不选雨季/涂料/质量通病模块；
  招标乙条件（涂料＋雨季）选涂料分支＋雨季模块、排除主工法与成品保护；
  雨季模块仅在「雨季施工条件」成立时选入；质量通病分支按
  「缺陷处理方式为局部修补/返工重做」二选一选入。
- `difference-table.md` 逐块列出匿名来源 ID、真实段落定位、
  origin、保留/合并/参数化/另存/舍弃处置与理由。

注意：python-docx 输出的压缩包时间戳会使重跑时 `dst-` 来源 ID
变化；`expected/` 中 ID 为该次生成快照，正文与定位不变，测试不
锁哈希值、只锁结构与正文。

## 文字型样稿

`document/` 用屋面主模块＋成品保护模块＋招标甲输入生成（两章）：
作业区域已绑定，防水层厚度与材料规格缺失，在正文以待核标记呈现并
汇总于「待核清单」章节；历史文本中的 Typst 语法字符按普通文本转义
（如记录提示句）。屋面模块的成品保护句（b05）已由成品保护章节完整
叙述，屋面章节不再重复写入（相同内容只完整叙述一次）；招标甲无雨季
条件，雨季模块不进入样稿。
整份复制到仓库外，只需 Typst 与系统字体即可编译：

```text
typst compile main.typ
```

本机（SimSun、Typst 0.15.1）实测：A4（595.28×841.89 pt）、4 页
（封面＋目录＋正文 2 页，页限 6；字体回退时页数可变），正文含
基层/工序原句、节点检查与交接记录（重复段仅一次）、成品保护章节
（覆盖/限行、禁止踩踏、检查修复与移交记录，重复保护句仅一次），
无旧值、无涂料/雨季/质量通病处理句。章节相对 import 形态与
`build --mode document` 物化布局兼容（试点测试以
`build_document(compile_pdf=False)` 结构验证），不另造排版逻辑。

## 生成与验收命令

在仓库根执行（重跑脚本会刷新 `expected/` 与 `document/`）：

```text
uv run --all-extras python examples/distill-roof/build_corpus.py
uv run --all-extras pytest -o addopts="" tests/test_distill_modules.py tests/test_s23_roof_pilot.py tests/test_s23_three_pilots.py -q
uv run --all-extras pytest -o addopts="" tests/test_document_build.py -q
uv run --all-extras pytest -o addopts="" -q
```

仓外编译验收（记录页数/尺寸/关键文本）：

```text
# 把 document/ 复制到仓库外临时目录后，在该目录执行：
typst compile main.typ
```

- 无 typst 或无可用中文字体时，试点测试的仓外编译用例显式 skip。
- 生成选项：`--source-dir/--expected-dir/--document-dir` 可改输出
  位置（测试使用临时目录，不覆盖本目录已提交产物）。

## 图册型样稿（S24，album/，与文字型同源）

`album/` 用同一 `expected/` 工作区（7 模块）＋合成招标甲条件生成
16:9 图册（10 页：封面、目录自动页码、章节页、卷材工序拆解、节点
检查清单、交接与记录清单、成品保护检查清单、进度与待核指标、
进度横道整页大图、平面示意整页大图）。选材、参数绑定与去重归属与
`document/` 同口径（同一 `block_id` 完整正文只呈现一次）；条件分支
互斥（卷材/涂料、局部修补/返工）同时命中时 fail-closed 拒绝生成；
节点大样等已核实工程图缺失逐项登记于 `album-report.json` 的
`missing_figures`，平面示意只作示意、尺寸待核。进度横道由合成活动
表经 CPM 计算生成（总工期 8 工作日），图注写数据来源、单位与日期
口径。生成与验收：

```text
uv run --all-extras python examples/distill-roof/build_album.py
uv run --all-extras pytest -o addopts="" tests/test_s24_album.py -q
# 把 album/ 复制到仓库外临时目录后，在该目录执行：
typst compile main.typ
```

本机（Typst 0.15.1）仓外编译实测 10 页、每页 960×540pt，目录页码与
实际物理页一致。决策与页型映射见 `docs/adr/0046-visual-album-composition.md`；
已知缺口见 `album/README.md`（节点大样未取得、平面尺寸待核、人工
逐页签认待补）。图册置于本目录而非独立 `distill-album/`，是为了与
`expected/`、`document/` 同居并直接对照同一工作区与项目条件。
