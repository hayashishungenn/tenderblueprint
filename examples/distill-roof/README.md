# 屋面防水蒸馏试点（distill-roof，S23a，合成）

一条可复现的全合成链路：合成历史语料 → S22b 结构提取 → S23a 模块
蒸馏 → sanitized 模块工作区＋差异表 → 文字型样稿 → 仓外 Typst 编译。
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
│       └── seasonal.rainy/            # 雨季季节模块（2 块）
└── document/                # 文字型样稿（可整份复制到仓库外编译）
    ├── main.typ             # traditional 等价参数＋章节 include
    ├── base.typ             # templates/document/base.typ 逐字副本
    ├── components.typ       # templates/document/components.typ 逐字副本
    ├── chapters/01-roof-waterproof.typ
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
| `tender-a.json` | 合成招标甲：屋面防水/节点处理/成品保护、指定章节标题「屋面防水施工方法」与页限 6、卷材体系；只给作业区域参数 |
| `tender-b.json` | 合成招标乙：更换部位与材料体系为涂料、增加雨季施工条件（仅选材互斥验证，不生成样稿） |

旧值字面量只存在于被 gitignore 的源 DOCX 与生成脚本/试点测试的
金标准常量中；`expected/` 与 `document/` 经扫描不含旧楼号、旧厚度、
旧工期、旧型号、绝对路径或缓存路径。

## 模块蒸馏结果

- `roof.waterproof`：b01 基层检查（A/B 重复段经 `compare_paragraphs`
  证明完全相同后去重保留一次，来源合并登记两源）；b02 工序句参数化
  （作业区域/防水层厚度/材料规格）；b03 B 独有节点检查并入；
  b04 B 交接记录保留；b05 成品保护保留；b06 B 归档句参数化并入；
  b07 记录提示保留。含旧工期的历史进度句整体舍弃。
- `roof.waterproof.coating`：C 涂料体系另存互斥条件分支
  （声明与主模块互斥），不拼入卷材主工法。
- `seasonal.rainy`：D 雨季内容另存季节模块，不混入屋面模块。
- 三个模块均走 `candidate → pending → reusable`（仅作草稿素材）。
  招标甲条件只选主模块；招标乙条件选涂料分支＋季节模块、排除主模块。
- `difference-table.md` 逐块列出匿名来源 ID、真实段落定位、
  origin、保留/合并/参数化/另存/舍弃处置与理由。

注意：python-docx 输出的压缩包时间戳会使重跑时 `dst-` 来源 ID
变化；`expected/` 中 ID 为该次生成快照，正文与定位不变，测试不
锁哈希值、只锁结构与正文。

## 文字型样稿

`document/` 用主模块＋招标甲输入生成：作业区域已绑定，防水层厚度
与材料规格缺失，在正文以待核标记呈现并汇总于「待核清单」章节；
历史文本中的 Typst 语法字符按普通文本转义（如记录提示句）。
整份复制到仓库外，只需 Typst 与系统字体即可编译：

```text
typst compile main.typ
```

本机（SimSun、Typst 0.15.1）实测：A4（595.28×841.89 pt）、3 页
（封面＋目录＋正文 1 页，页限 6；字体回退时页数可变），正文含
基层/工序原句、节点检查与交接记录（重复段仅一次）、成品保护要求，
无旧值、无涂料/雨季句。章节相对 import 形态与
`build --mode document` 物化布局兼容（试点测试以
`build_document(compile_pdf=False)` 结构验证），不另造排版逻辑。

## 生成与验收命令

在仓库根执行（重跑脚本会刷新 `expected/` 与 `document/`）：

```text
uv run --all-extras python examples/distill-roof/build_corpus.py
uv run --all-extras pytest -o addopts="" tests/test_distill_modules.py tests/test_s23_roof_pilot.py -q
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
