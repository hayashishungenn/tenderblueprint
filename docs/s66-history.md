# S66–S67 历史施组增量补提交付报告（A 组，全量遍历完成）

> 本报告为脱敏摘要：只含计数、状态分布与批次行数/校验结论，不含真实路径、文件名或正文片段。私有批次原件位置见任务书交换约定（`%LOCALAPPDATA%/TenderBlueprint/s66-s72/history/`），仅本机脚本接触私有内容，不发外部模型。

## 1. 代码与测试（已提交）

| 文件 | 说明 |
|---|---|
| `src/tenderblueprint/distill/history_extract.py` | 五态互斥（extracted / scanned_pending_b / needs_conversion / unparseable / not_construction）、九专题识别、PDF 无样式标题推断、正文兜底、项目变量待核参数、精确重复映射、原子发布与批次校验 |
| `src/tenderblueprint/distill/history_batch.py` | 只读扫描 A 根 `three-root-a`、增量补提、单写入者低负载、逐件检查点落盘与断点续跑；扫描页只登记交 B 组，不启动第二个 OCR；提炼前按 C 组冻结清单排除留验族（同 `sha256/source_id` 命中不生成卡片，只登记 `not_construction`）；发布顺序为先持久化卡与证据、原子发布 manifest 并校验，再按 `(source_id, sha256, locator 摘要)` 将本批行标记已发布（禁按总量裁剪）；`repair_checkpoint` 按已发布清单幂等修复；单件提取改 spawn 子进程隔离，超时 terminate/kill 并回收，无后台残留（旧守护线程方案已废弃） |
| `src/tenderblueprint/distill/history_extract.py` | 五态互斥、九专题识别、PDF 无样式标题推断、正文兜底、项目变量待核参数、精确重复映射、原子发布与批次校验；重复口径为 `(source_id, sha256, locator 摘要)`，旧登记行缺 `rel_sha` 碰撞单列类别 |
| `scripts/history_batch.py` | 本机批处理入口：`--limit` / `--max-seconds` 分段续跑、`--validate-only` 校验、`--repair-checkpoint` 修复；输出仅脱敏统计 |
| `tests/test_history_extract.py` / `tests/test_history_batch.py` | 合成夹具 23 例（状态分类、施组识别、留验匹配、子进程超时终止与无残留、发布前后崩溃注入、重复恢复、登记行碰撞口径） |

既有蒸馏回归（`test_distill_structure`、`test_distill_modules`）51 例通过；S66–S67 合成用例 23 例通过（隔离目录注入，不触真实私有根）。未改共用文件、主 Skill、`AGENTS.md`、`development-status`（由 main 统一整合）。首提交 `460e767` 已合入 main（合并 `5110368`，祖先核对与统一回归通过）；S80 检查点/超时提交待 main 复核合入。

## 2. 首批真实批次摘要（three-root-a）

私有输出根：`%LOCALAPPDATA%/TenderBlueprint/s66-s72/history/`（每批独立子目录，UTF-8 JSONL + 原子 `manifest.json`，旧批次可回退）。

| 批次段 | sources 行数 | cards 行数 | 说明 |
|---|---:|---:|---|
| history-probe + 001 + 003 + 004（首批四批） | 1680 | 323 | 早期口径（无留验字段）；C 组复核 loader 加载 1678（差 2 为空哈希登记行跳过留痕），cards 323 一致 |
| history-005r + 006 | 500 | 132 | 子进程前批次；留验排除 0 |
| history-007 | 400 | 324 | 留验排除 10；3 组旧登记行摘要碰撞单列（见下） |
| history-008 | 250 | 1591 | 子进程隔离后首批大卡量段 |
| history-009 ～ 030（022 批） | 5493 | 3450 | 含 030 尾批 143 件（遍历收尾）；逐批 `validate_ok`，`extract_timeout` 仅 027 批 2 件 |
| **已发布合计（全量遍历）** | **8223** | **5820** | extracted 1069、needs_conversion 2621、not_construction 2066、scanned_pending_b 1413、unparseable 1054；留验排除（新批口径）10 件 |

- 检查点（分列）：已发布 8223 件与检查点 8223 件完全对齐（repair：published_rows 8207 去重键、kept 8223、dropped 0；差 16 为 3 组旧登记行键碰撞合并计数，不丢行）。发布后核对按 `(source_id, sha256, locator 摘要)` 集合差集，不按总量截断；崩溃残留未发布行由 `repair_checkpoint` 移除待重处理。跨批键重复 3 组、额外 16 行均为旧登记行碰撞（`history-007` 缺 `rel_sha`），已单列；新批登记行必带匿名 `rel_sha`，不再产生同类碰撞。精确重复各件保留各自出处（同 `sha256` 不同 `locator` 摘要），未合并来源行；`unique_source_id` 7701（非空 8190）。
- 扫描页交 B：1413 件 `scanned_pending_b` 单列待 B 组统一排队（定位含匿名摘要/大小/扩展名），A 未启第二 OCR。旧格式 2621 件 `needs_conversion` 待转换后重提（复用既有 MD 映射仅 17 件 DOCX 转换件，与超时缺口无交集）。1054 件 `unparseable` 保留原因（加密/损坏/零字节/格式外/提取失败/单件超时登记行）。
- 留验排除：提炼前读取 C 组冻结清单（本机文件实查 1 个 holdout + 1577 条 exclusions；main 通报口径为 72/1/71 预筛子集，以权威清单文件为准对账），命中同 `sha256/source_id` 的件不生成卡片，只登记 `not_construction`；新批口径合计排除 10 件（`history-007` 本批 10 件，其余新批 0），`manifest.holdout_excluded` 已注明。不得用留验样本调参。
- 超时缺口（聚合登记，不重跑）：全量单件提取超时 11 件，均为大 PDF（约 13–38MB），已在子进程终止后登记 `unparseable` 并保留原因；其中同 `sha256` 已在已发布段以 `extracted` 成功处理 0 件（无 MD 可复用替代），既有转换 MD（17 件 DOCX）与之无交集。后续大文件专项单列处理，禁止重复转换/OCR/无界重试。
- 007 校验说明：3 组旧登记行摘要碰撞（格式外行缺 `rel_sha`）已单列类别，不整批拒收、不回改已发布文件；后续批次已消除。

## 3. 对账基线（与既有私有台账对照）

A 根任务书基线 8,276 件 = 可遍历 8,223 件（旧清册扫描口径，本轮已全量遍历至检查点 8223）+ 53 件 `.git` 剪枝域（遍历跳过，单列不计入处理分母）。真实剩余（可遍历口径）为 0。施组识别按内容与目录（章节目次 + 九专题覆盖），文件名含施组仅作抽查线索（559 件仅抽查，不作认定依据）。复用既有 Office 转换、PDF 文本层、表格/图纸索引能力；旧 DOC 等 `needs_conversion` 待转换件与扫描页交 B 均已单列，不重复转换、不启第二 OCR。禁止扩大至 B/Bextra 等其他根。

## 4. 续跑命令（分段、低负载，任一到限即发布当前批）

```powershell
$cfg = Join-Path $env:LOCALAPPDATA "TenderBlueprint\reference-library-three-roots.json"
# 单写入者：同一时刻只运行一个批进程，禁止同目录双写；先修复核对再续跑
uv run python scripts/history_batch.py --repair-checkpoint
uv run python scripts/history_batch.py --config $cfg --limit 250 --batch-id history-031
uv run python scripts/history_batch.py --config $cfg --validate-only --batch-dir <批次目录>
```

当前状态（分列）：遍历完成。已发布 8223 件 / 5820 卡，检查点 8223 件（repair：kept 8223、dropped 0，published_rows 8207 为去重键集合）；可遍历剩余 0，剪枝域 53 件不计入。`history-030` 后重跑同口径批应为 0 件增量（幂等，已由检查点跳过验证）。`history-007` 的 3 组旧登记行摘要碰撞已单列，不回改已发布文件，新批已补 `rel_sha` 不再产生同类碰撞。后续仅大文件超时专项与 `needs_conversion` 转换件按授权另批处理，本路不再自动扩批。

- 每批独立子目录原子发布，下游（C 组 fusion）仅读取已发布并校验通过的批次，分批增量接续；失效/撤销由下游按 manifest 增量处理，稳定 ID（`dst-` + sha 前缀）支持重复导入。
- 交换契约：`sources.jsonl` 字段 `root_id/source_id/sha256/locator/status/reason`；`cards.jsonl` 字段 `card_id/topic/discipline/applicability/exclusions/steps/checks/parameters/evidence/review_status`（evidence 为含 `root_id/source_id/sha256/locator` 的非空数组）。默认 `draft`，隔离项 `blocked`。
- 长批教训：`history-002`（limit 3000）在批末前未写检查点，已按收口停批；现改为逐件落盘 + 发布后按来源标识核对，后续分段续跑不丢进度、不重复发布。