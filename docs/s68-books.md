# S68–S69 书籍 OCR 与蒸馏交付记录（B 组）

任务书：`docs/requirements/2026-12-15-s66-s72-private-engineering-library-taskbook.md` B 组。基线分支 `s68-books`，由 main Claude 会话统一合并。真实路径、页图、OCR 原文只在本机私有区由脚本处理；仓内只含脱敏计数与结论。

## 优先级调整（2026-12-15 最新指令，覆盖下方 OCR 续跑计划）

按最新指令，**所有 OCR 冻结**：不启动、不恢复任何识别进程，既有 254 页落库与 2,003 页待续检查点原样保留（复核：s38 review 11,479 / isolated 2,257、s51 attempts 590 / pages 2,257 未变）。S68–S69 当前交付改为**已有书籍文本校对层**：

- 只消费已有文字上下文（s28 原生文字层 blocks + s38 review 页已识别文本），不渲染页图、不调模型、不碰 OCR 队列与检查点。
- 逐册逐章核对五类问题：错漏字、重复、断句、公式/单位、表格错位；按页码 + 块 ID + 章节保留依据（locator 不含真实路径/文件名/原文整段）。
- 结果分两层：**明确错误入修订层**（`revision.jsonl`，可给出最小必要片段与建议）、**歧义入待核层**（`pending.jsonl`，原文不动、无建议）。两层独立发布，供既定蒸馏流程（book_cards / library_exchange）消费，不改动任何原文。
- 留验 16 页仍冻结零接触，L0 缺人工稿维持 `unavailable`。

已发布校对批次 `b2-proof`（私有目录 `s66-s72/books/b2-proof`，`s69-proof/2` 上下文口径）：42 册 2,784 章，修订层 5,959 条、待核层 20,717 条，manifest `status=published`、回读 `verified`。脱敏计数见下方"校对批次"节。v2 按逐册上下文复核覆盖与误报：断句改跨行续接判定，重复标点按字符与长度分层（含省略号豁免），表格交界补列宽与表头检查，待核层不再携带修订建议。已通知 C 与 main 对接（会话 ID 见历史记录，本轮向 main 统一负责人汇报增量）。

## 范围与守卫

- 四根 b01–b04 以本机 `reference-library-books.json` 配置为准（启动时逐根确认存在且 enabled），禁止扩大到其他根。
- 独占本机 OCR/GPU（Ollama 回环 PaddleOCR-VL），不调用外部 OCR。单写入者 + 进程锁，低负载（可用内存 < 3 GiB 或空闲盘 < 5 GiB 时保存进度暂停），可断点续跑，不抢锁不自动重启。
- 留验 16 页独立隔离：不渲染、不识别、不提炼；CER 缺人工对照稿标 `unavailable`。C 冻结盲验清单前不做书籍提炼，只做清点、工具与测试，提炼时排除留验族。
- A 的扫描请求单列队列交 B 排队，本批未收到 A 请求（A 未启动第二个 OCR）。

## 清册核对（S28 复点口径）

| 根 | 册数 | 总页数 | ocr_pending 原始 | s38 终态 review | s38 isolated |
|---|---|---|---|---|---|
| b01 | 11 | 2,942 | 2,928 | 2,819 | 109 |
| b02 | 8 | 3,699 | 2,757 | 1,470 | 1,287 |
| b03 | 6 | 7,899 | 5,933 | 5,358 | 575 |
| b04 | 17 | 4,282 | 2,118 | 1,832 | 286 |
| 合计 | 42 | 18,822 | 13,736 | 11,479 | 2,257 |

页状态合计 18,822（native_ok 5,071、ocr_pending 13,736、image_plate 14、blank 1）。逐页互斥计数与原件总页数一致。

## 代码交付（本分支写入范围）

| 文件 | 作用 |
|---|---|
| `src/tenderblueprint/distill/library_exchange.py` | sources/cards JSONL 契约、留验排除、幂等去重、原子发布 manifest、回读校验、逐页互斥计数 |
| `src/tenderblueprint/distill/library_proof.py` | 文本校对纯函数：五类校对（错漏字/重复/断句/公式单位/表格错位），修订层/待核层分层，片段上限与 locator 脱敏，契约校验 |
| `scripts/library_retry_drive.py` | 真实分区重识别驱动（**OCR 冻结，暂停使用**）：复用 s51 分区纯函数与 s38 识别口径，单写入者/低负载/断点续跑/两轮上限，只写 s51 独立库 |
| `scripts/library_publish.py` | 首批来源批次发布：清册 + s38 终态 -> `sources.jsonl`，留验标 blocked |
| `scripts/library_proof_publish.py` | 校对批次发布（当前主链路）：只读清册 blocks + s38 review 文本，逐册逐章校对，原子发布 revision/pending/chapters + manifest，回读校验 |
| `tests/test_library_exchange.py`（8 例）、`tests/test_library_retry_drive.py`（3 例）、`tests/test_library_proof.py`（11 例） | 合成校验、留验排除、幂等、发布回读、防篡改、尺寸守卫、待核区跳过；校对五类、分层、原文保护、locator 脱敏 |

## 真实批次执行记录

- 驱动依赖：`uv run --extra render --with pillow --with psutil`（pypdfium2/Pillow/psutil 缺失曾阻断，已补齐，不改脚本逻辑）。
- 40 页分层样本（s51 plan `trial_page_ids`，四根 b01 12/b02 12/b03 9/b04 7，问题 empty_text 11/truncated 10/repeat 10/garbled 9，与留验零重叠）：
  - 第 1 轮：repaired 25、new_errors 10、not_improved 5（合计 40）。
  - 第 2 轮（仅未修复页，上限两轮）：总体对照仍为 repaired 25、new_errors 10、not_improved 5；两版结果均保留在 s51 attempts 表。
- 驱动修正：覆盖全量计划顺序（第一轮优先、已修复跳过第二轮、单页异常隔离）。全量已尝试 254 页（repaired 150、new_errors 55、not_improved 49），attempts 590 条（中途多次内存守卫暂停后断点续跑）。
- 剩余 2,003 页规划页：可用内存约 2.8 GiB 低于 3 GiB 守卫暂停，进度保存在 s51 库，未写坏数据。暂停符合任务书“内存压力或应用异常时保存进度并暂停”。A 组扫描队列四批 1,137 件（probe 9、history-001 501、history-003 239、history-004 388）已确认交 B，history-005 续增待并入。

## 首批交换批次

私有目录 `s66-s72/books/b1-inventory`（`manifest.json` + `sources.jsonl` + `cards.jsonl`）：

- sources 18,822 行（ready 16,534 / blocked 2,288；留验 16 行 blocked=held_out），cards 0 行（逐册提炼未开始，不臆造）。
- manifest `status=published`，回读 `verify_batch=verified`。`gaps`：`cards_not_yet_extracted`、`cer_unavailable_no_human_reference`、`isolated_pages_pending_region_retry`、`blind_holdout_frozen_by_C_pending`。

## 校对批次（当前主交付）

私有目录 `s66-s72/books/b2-proof`（`manifest.json` + `revision.jsonl` + `pending.jsonl` + `chapters.jsonl`），只校对已有文本，原文与 OCR 检查点零改动：

| 层 | 行数 | 说明 |
|---|---|---|
| 修订层 `revision.jsonl` | 5,959 | 明确错误，含最小必要片段与建议；`status=pending` 待复核 |
| 待核层 `pending.jsonl` | 20,717 | 歧义项，无建议、原文不动 |
| 章节表 `chapters.jsonl` | 2,784 | 每章块数、修订/待核计数（42 册零块章节 0） |

按问题类（脱敏计数，`s69-proof/2`）：错漏字 14,533、断句 6,477、重复 5,293、公式/单位 11、表格错位 362。按码：句级重复 5,214、断句断裂 300、整块重复 79、重复标点（修订）49、表格缺分隔行 317；待核：重复标点版式形态 13,972、行末续接缺标点 6,100、缺字 512、超长无断句 77、表格列宽不一致 31、表头交界 14、单位形近 11。按根：b01 900、b02 2,166、b03 18,813、b04 4,797。

修订层/待核层判定码固定（`library_proof.REVISABLE_CODES` / `PENDING_CODES`）。v2 上下文口径：断句只在续行以小写/数字/标点续接时登记（块末尾行、普通汉字续行不登记）；重复标点仅句末类恰好重复 2 次入修订层，长重复与逗号/顿号链入待核，长省略号「……」豁免；单位拉丁变体须紧邻数字才登记；表格补首行数据行交界（待核）。OCR 噪声断句、缺字、单位形近、表格列宽不一致均归待核，待核层契约校验拒绝携带建议。每条发现带 `page_no`、`locator{page,block_id,ordinal,chapter}`、`root_id`、`source_id`，locator 无真实路径/文件名/整段原文，片段上限 24 字，契约校验拒绝含路径的 locator。

`manifest.gaps`：`ocr_frozen_checkpoint_preserved`、`held_out_16_pages_untouched`、`human_visual_signoff_pending`、`revision_layer_needs_review_before_distill`。回读校验通过（哈希/行数/逐行契约全过）。

复跑命令：`uv run python scripts/library_proof_publish.py --batch b2-proof`（先 `--dry-run` 只看脱敏计数）。

## 阻塞与续跑（OCR 已冻结，保留供解冻后参考）

历史状态（非当前指令）：此前因可用内存低于守卫下限，剩余隔离页分区重识别暂停。**按最新指令本段命令禁止执行，OCR 保持冻结**，仅记录原续跑方式备查：

```powershell
uv run --extra render --with pillow --with psutil python scripts/library_retry_drive.py --limit 40
```

每批完成后更新本节计数，并用 Orca `agent send` 通知 main 会话。C 的盲验样本族冻结清单到达前，书籍提炼保持暂停，只做清点与工具；A 扫描请求到达后按同一队列单列处理并交回 A。

## 人工待办

- 16 页留验人工转录与 CER/图注/表格单元格复核（缺稿时 CER unavailable）。
- 逐册方法卡提炼（逐章覆盖表、卡片数量、未提炼章节及原因）与人工复核；本批 cards 为 0，未提炼原因见 gaps。
- 逐页视觉签认、专家复核、真实项目盲验。
