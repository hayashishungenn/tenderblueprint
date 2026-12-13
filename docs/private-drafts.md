# S33–S36 私有方案草稿使用说明

[任务书](requirements/2026-12-13-private-modules-taskbook.md) · [S26 按标组稿](composition-entry.md)

## 在本机复跑

在仓库根目录使用 PowerShell 7，准备项目 Python 环境、Typst 和中文字体。私有目录需已有同批次的 施工素材.sqlite、专项编制卡.json。可选的 专项方案改写.json 沿用原卡的标题、来源与待审标记，替换做法正文。按实际需要调整目录变量和标题。

~~~powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = "$PWD/src"
$root = Join-Path $env:LOCALAPPDATA 'TenderBlueprint/distill-six'
uv run --no-sync python scripts/private_drafts.py $root 样稿01 --chapter '屋面防水·分层交接' --edited
uv run --no-sync python scripts/private_drafts.py $root 样稿02 --edited
~~~

省略 --edited 使用编制卡原稿。重复 --chapter 可指定章节顺序，省略时按输入顺序全选。批次目录必须新建，失败时保留现场。脚本只生成模拟要求，启用的施工条件来自所选卡片，实际项目需依据招标文件、补遗与图纸另行判定。

- 双模式/source/document 和双模式/source/visual 是独立的可编辑工程。修改章节或页面后在对应目录执行 typst compile main.typ。重新编译后需重新核对页码与覆盖记录。
- 检查图册按每章一页编排。编辑 cards.json 后在该目录编译。要同步变更三份成果，应修改输入卡并以新批次重跑。
- 内部来源.json 记录来源定位和摘要，双模式/internal 保留待核项和要求页码。整批目录仅限本机。核对来源时按分组、片段号、原件号、原件位置四项匹配，并重新计算正文摘要。处理后的正文属于改写，含编制补充，仍需逐项确认。
- 选材器在内存中使用 reusable 投影。草稿保留未审标记与 pending 块，禁止作为正式内容包发布。每章的项目核对行列出待填字段，技术键留在内部记录。

## 实测记录

2026-12-13，四书籍根调试页每组 8 页。长提示 32 页有 17 页标记，其中 13 页疑似重复、4 页空白候选、1 页状态异常，标签有重叠。原初筛 14 页疑似重复中有一页只重复表格分隔符。短提示 28 页有 4 页触及长度上限，含 2 页疑似重复。两组对照的任务和渲染条件有差异，不据此比较准确率。16 页独立留验未用于调试。调用 tenderblueprint.distill.ocr_screen.screen_debug 时传入私有 ocr 目录，返回独立报告，不改缓存。

屋面单章核对 2 处来源，文字 3 页、图册 4 页、检查图册 1 页。专项合集 11 章核对 13 处来源，文字 4 页、图册 24 页、检查图册 11 页，40 个项目字段待核。六份 PDF 均查得对应标题和改写正文。尚无真实项目符合性审核、逐页签认或正式交付。
