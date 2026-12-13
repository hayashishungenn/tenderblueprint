# 书籍验收（S32，K01–K08）

- 日期：2026-12-13 · 基线：整合分支 `7f442a6`（已含 S28–S31）
- 代码：`scripts/e2e/run_book_acceptance.py`（不注册 CLI）
- 测试：`tests/test_book_acceptance.py`（17 例，全部合成；真实项只读冒烟）
- 报告：本文件为仓库内脱敏汇总；机器 JSON 与 Markdown 由运行器写到调用方指定的
  私有/仓库外目录（仓库内输出默认拒绝）。

隐私边界：真实路径、页图、OCR 原文、人工对照稿只在私有区读取；本报告与运行器
输出只含计数、状态、错误码、公开提交短哈希与脱敏样例。需人工的环节（人工对照、
盲验复核、视觉签认、main 复验）一律记 `pending_human`，不代签、不伪造通过。

## 1. 运行方式

```text
uv run python scripts/e2e/run_book_acceptance.py --all --out <私有或仓库外目录> \
    --expected-files 42 --expected-pages 18822 --rebuild-inventory
uv run python scripts/e2e/run_book_acceptance.py --items K01,K04,K07 --out <目录>
```

- 选择方式：`--all`、`--items K01,K04` 或重复 `--item`；未知编号退出码 2。
- 输入：书籍配置显式路径（缺省本机 TenderBlueprint 目录）、S28 清册/抽样文件、
  S29 OCR 缓存/状态、人工对照 JSON（K03，私有区）；缺输入显式 `blocked`。
- 退出码：0 = 无失败/无阻塞（可含 pending），1 = 存在 failed，2 = 存在 blocked
  或参数/输出目录错误。
- K01 复点默认经 S28 增量复用重建（未变文件不重扫）；`--full-inventory` 为强制
  全量重扫开关，本次真实运行未启用强制全扫（见 §5 未测项）。

### 复验所需输入（2026-12-13 审查修订）

- K02 与 K03 同时指定 `--ocr-state`、`--ocr-cache-dir` 和 `--sample`。按状态表中的页 ID 和缓存键读取本轮有效结果，同页旧缓存不补缺。更换书籍、模型、模板或旋转设置后须先重新生成对应状态和缓存。
- 在调参前冻结私有抽样文件，每根 12 页至少来自两册。每根选 4 页标 `split=holdout`，另 8 页用于调试。由复核人员确认留验样本未参与调参。旧抽样缺少分组时须重新划分，已看过的页留在调试集。
- K03 用 `--human-reference` 读取私有 JSON。顶层 `pages` 列表与 16 个留验页一一对应，每条含 `page_id`、`reference`、`key_checks` 布尔数组。可另附 `cache_key` 绑定校订版本，图注填写 `figures` 的 `figure_no` 和 `caption`，表格填写 `table_ref` 二维数组，合并格保留跨度。识别文本、图注及表格预测值均从实际缓存取得。自填预测和正确率不计入质量验收。
- 私有方法卡包缺少图号定位字段时，从保留完整证据的原卡重新构建。验收脚本每次新建独立运行目录，不复用旧工作区内容。以下执行矩阵保留修订前的历史观测。

## 2. 执行矩阵（2026-12-13 本机真实运行）

运行命令同上（`--all --rebuild-inventory --expected-files 42 --expected-pages 18822`），
原始 stdout 摘要：`passed=3, pending_human=5, failed=0, blocked=0, skipped=0`（exit 0）。

| 编号 | 状态 | 分子/分母（全项合计） | 主口径分子/分母 | 错误码/阻塞 |
|---|---|---|---|---|
| K01 清册 | passed | 37771/37771 | 42 件、18822 页对账 delta 0 | — |
| K02 试识别 | pending_human | 7/52 | 已识别抽样页 3/48 | pending_real_ocr |
| K03 OCR 质量 | pending_human | 4/5 | CER 分母 0/0（无人工对照稿） | pending_human_reference |
| K04 故障恢复 | passed | 8/8 | 合成场景 8/8 | — |
| K05 卡片盲验 | pending_human | 21/21（结构） | 四主题 12 例 + 注入 5 项 | 无真实复核人员 |
| K06 双模式与回退 | pending_human | 58/58（机器） | 4 份 PDF、块页码 12/12 | pending_human_visual |
| K07 公开边界 | passed | 5/5 | 扫描 4 文件泄漏 0 | — |
| K08 并行交付 | passed | 30/30 | 六分支提交均为 main 祖先（6/6），main 合并后全量 1181 passed, 13 skipped | — |

合计口径说明：全项分子/分母为该项全部子检查之和；主口径以各分项为准
（K03 全项 4/5 中 4 为“已有 OCR 页数”信息项，CER 本身分母为 0）。

## 3. 分项方法与结果

### K01 清册（passed）

- 方法：经私有配置调用 S28 清册逻辑复点；`validate_inventory_totals` 硬校验页状态
  合计与清册总页数、页 ID 不重；`reconcile_expected` 以 `--expected-*` 参数对账
  （不硬编码基线）；异常类、重复/换版与相对路径越界逐类计数；与上一份清册差分。
- 结果：42 件 / 18,822 页，`files_delta=0`、`pages_delta=0`、`reconciled=true`。
- 页状态合计 18,822：`native_ok` 5071、`ocr_pending` 13736、`image_plate` 14、
  `blank` 1，其余四态 0。异常分类：`readable` 42，placeholder/encrypted/corrupt/
  too_large/symlink_escape/empty 均为 0。精确重复组 0，版本候选组 1（5 件）。
- 差分（复点时与上一份清册）：added 0、removed 0、modified 0、renamed 0、
  unchanged 42。本次复点复用 42 件、重扫 0 件（S28 增量口径）。

### K02 试识别抽样与缓存覆盖（pending_human）

- 方法：抽样验收线固定为每根 12 页、至少两册（共 48 页）；用既有 S29 真实 OCR
  缓存/状态的 page_id 集合统计覆盖，未识别页一律 pending，不计算 CER。
- 结构：每根 12 页且覆盖册数 b01=5、b02=3、b03=3、b04=4（均 ≥2），结构通过。
  未填类别：b01 `caption`、b02 `caption`、b03 `formula,two_column`、b04 无。
- 覆盖：抽样页被既有真实 OCR 覆盖 3/48（b01 1、b02 0、b03 1、b04 1；待识别 45）。
  私有 OCR 缓存共 4 页已通过（S29 每根 1 页调试集），其中 1 页不在本抽样清单内，
  故清单内覆盖为 3 而非 4。其余 45 页未执行识别，不冒充通过。

### K03 OCR 质量（pending_human）

- 方法（已实现，待对照稿）：CER = 字符编辑距离总和 / 参考字符总数，仅统一空白与
  全半角（NFKC + 去空白）；图号配对正确率与表格单元格正确率（行列、跨度、内容
  同时匹配）阈值均为 ≥95%，正文 CER ≤2%；关键数值/单位/否定词/条件逐项人工核准，
  漏核（该项无记录）或错放即阻断；任一分母为 0 不得判通过。
- 结果：未提供人工逐字对照稿（records=0、CER 分母 0、CER 为空），记
  `pending_human_reference`。已有 OCR 页数仅作分母为零的信息项，不据此计算指标。

### K04 故障恢复（passed，合成）

- 方法：合成页图 + 注入式假传输驱动 S29 队列（断服务、超时、空响应、重复块与
  重复提交、损坏缓存、磁盘不足、取消后恢复），不调用真实模型。
- 结果：8/8 通过。关键证据：空响应/超时/断服务页均 3 次尝试后隔离且错误码可定位；
  损坏缓存零模型调用并报 `ocr_resume_state_invalid`；磁盘不足整批暂停、后续页零调用；
  取消后恢复时已通过页 `resumed` 且模型调用仅补未完成页，缓存文件哈希与合成原件
  哈希全程不变。

### K05 卡片盲验（pending_human，结构 21/21）

- 方法：合成四主题（屋面穿出构件防水、成品保护、质量通病、雨季施工）各 3 例
  （适用/排除/条件缺失，含预期输出与禁止内容）+ 五项注入（旧规范待核与旧称冒充、
  同源转引、错图、错单位、撤销来源），只跑确定性结构断言。
- 结果：结构断言 21/21 通过：同源转引聚为一组且数值冲突禁止合并；错图、错单位、
  旧规范/旧称均阻断晋级；撤销来源后卡片 retired。无真实复核人员，盲验判定单列
  `pending_human`（结构通过不冒充人工通过）。

### K06 双模式与回退（pending_human，机器 58/58）

- 方法：合成可复用卡 → S31 私有包 v1 → v2 改文 → 回退 v1（目录与引用恢复验证）
  → 仅从包加载规划（证据离线，不回看原书；本流程无网络/模型调用）→ 两份不同
  合成招标各写工程并复制到仓库外目录编译，共 4 份 PDF；检查选用清单、PDF 尺寸、
  关键文本/参数、块页码定位、图册预期页数（孤图）、字体与绝对路径泄漏。
- 选用：甲案 {屋面卡, 保护卡}，乙案 {保护卡}，两套清单不同。
- PDF 实测（页数 / 页面尺寸 pt / 定位块）：

| PDF | 页数 | 尺寸 | 块页码定位 |
|---|---:|---|---:|
| 甲-A4 | 3 | 595.3 × 841.9 | 5/5 |
| 甲-16:9 | 7 | 960.0 × 540.0 | 5/5 |
| 乙-A4 | 3 | 595.3 × 841.9 | 1/1 |
| 乙-16:9 | 6 | 960.0 × 540.0 | 1/1 |

- 人工视觉签认未做，记 `pending_human_visual`；`--human-visual-signed` 仅限真实
  签认后由操作者显式传入，本次未传入。

### K07 公开边界（passed）

- 方法：扫描 Git 差异（status/diff 文件集）加包清单与本批交付文件；模式含盘符
  绝对路径、私有工作区路径段与私有配置/四根的精确路径标记（仅内存比对，发现只报
  文件相对名、模式名与行号）；另以故意注入标记在私有工作区做反例自检。
- 结果：扫描 4 个公开面文件，命中 0；反例注入被检出、合成正例零命中。

### K08 并行开发与主分支交付（passed，2026-12-13 主复验）

- 分支与提交（公开短哈希）：S28 `codex/s28-book-routing` `d95d75f`、
  S29 `codex/s29-book-ocr` `bd6e7be`、S30 `codex/s30-book-cards` `3b83cb4`、
  S31 `codex/s31-book-skill` `dc45d17`、S32 `codex/s32-book-acceptance`
  `fc3a878`，整合 `codex/s28-s32-integration` `7f442a6`（S31）、`d599cb2`（S32）、
  `e3e516d`（同步 main 的最终整合提交）。
- 独立 worktree：`git worktree list` 登记含 S28–S32 与整合分支共 6 路
  （≥3 路并行记录满足；其余 worktree 为既有批次，不计入）。
- 祖先检查真实执行 `git merge-base --is-ancestor <提交> main`：
  S28/S29/S30/S31/S32 交付提交与整合分支 tip 共 6/6 返回 0；
  8 个交付+整合提交逐项检查均通过。
- main 合并后复验：`e3e516d` 上全量 `1181 passed, 13 skipped`
  （1 个 `real_ocr` 标记未注册 warning），K08 运行器以
  `--main-reverified` 复跑得到 `{"K08": "passed"}`。
- 结论：并行分支、独立工作树、主分支祖先与合并后复验均成立；k08 通过。


## 4. 测试原始结果

```text
$ uv run --all-extras pytest -o addopts="" tests/test_book_acceptance.py -q
17 passed in 8.57s

$ uv run --all-extras pytest -o addopts="" \
    tests/test_book_routing.py tests/test_book_ocr.py \
    tests/test_book_cards.py tests/test_book_skill.py -q
75 passed, 1 skipped, 1 warning in 8.25s

$ uv run --all-extras pytest -o addopts="" -q
1128 passed, 13 skipped, 1 warning in 395.49s (0:06:35)
```

- 新增 S32 测试 17 例：K01 合成计数/状态合计/差分/越界 4 例、K02 结构与覆盖 2 例、
  K03 CER 与零分母/关键项阻断/跨度 3 例（含无对照稿 pending）、K04 故障恢复 1 例、
  K05 结构 pending 1 例、K06 双模式编译与回退 1 例、K07 正反例 1 例、
  K08 合成临时仓库祖先逻辑 1 例、CLI 报告与仓库内输出拒绝 1 例、真实只读冒烟 2 例。
- 全量收集 1141 例（1128 passed + 13 skipped）；相对本批加入前整合基线，本批仅
  新增上述 17 例，未改既有断言。1 warning 为既有 `real_ocr` 标记未注册
  （S29 已知问题，不在本批范围）。
- 修正记录：首轮定向测试出现 1 例失败（K02 每根页数被抽样文件自带目标 11 误导
  而误判结构通过）；已修正为固定验收线 12 页并全绿（见上行最终结果），不保留
  误判口径。
- 真实只读冒烟（随定向单跑通过）：真实配置存在时 K01 只读核对 42/18,822 与状态
  合计；K02 抽样总数 48、状态为 pending；K03 无对照稿 pending 且 CER 为空。

验收运行原始摘要（同 §2 命令，私有输出目录）：

```text
{"items": {"K01": "passed", "K02": "pending_human", "K03": "pending_human",
"K04": "passed", "K05": "pending_human", "K06": "pending_human",
"K07": "passed", "K08": "passed"},
"summary": {"total": 8, "by_status": {"passed": 4, "failed": 0, "skipped": 0,
"pending_human": 4, "blocked": 0}}}
```

主复验后 K08 单独重跑：`{"items": {"K08": "passed"}, "summary": {"total": 1,
"by_status": {"passed": 1, "failed": 0, "skipped": 0, "pending_human": 0,
"blocked": 0}}}`，`--main-reverified` 已传入。

## 5. 未完成、阻塞与下一步

- K02：48 页抽样仅 3 页有既有真实 OCR（45 页待识别）。下一步在私有区按样本清单
  串行补跑 OCR（调试页与留验页分组、近重复同组），再重跑 K02；未覆盖类别
  （b01/b02 caption、b03 formula/two_column）需跨根补齐后才可宣称类型覆盖。
- K03：无人工逐字对照稿（含图号/表格真值与关键项清单），CER 与正确率均为未测。
  下一步由人工在私有区制作留验页对照稿，填入后重跑 K03。
- K05：无真实盲验复核人员。四主题逐条判定须由复核人只看任务输入与结果后核原页，
  结构断言不能替代。
- K06：人工视觉签认未做。下一步由人工看 4 份 PDF 的版式、图文引用与字体后显式
  传入签认开关重跑（或在主复验中单列记录）。
- K08：已通过。六分支提交均为 main 祖先，main 合并提交 `e3e516d` 上全量
  `1181 passed, 13 skipped`，K08 运行器以 `--main-reverified` 复跑 passed。
- K01 强制全量重扫（`--full-inventory`，忽略增量复用）未跑；本次为增量复点口径，
  若需“全量复点”强证据应在主复验时另跑并记录耗时（预计显著长于增量复点）。
- 退出码与机器报告以每次运行生成的私有 JSON 为准；本报告数字为 2026-12-13
  本机实跑结果，后续重跑若输入变化（新 OCR/新对照稿/新提交）应以新 JSON 为准。
