# S68–S69 书籍 OCR 与蒸馏交付记录（B 组）

任务书：`docs/requirements/2026-12-15-s66-s72-private-engineering-library-taskbook.md` B 组。基线分支 `s68-books`，由 main Claude 会话统一合并。真实路径、页图、OCR 原文只在本机私有区由脚本处理；仓内只含脱敏计数与结论。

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
| `scripts/library_retry_drive.py` | 真实分区重识别驱动：复用 s51 分区纯函数与 s38 识别口径，单写入者/低负载/断点续跑/两轮上限，只写 s51 独立库 |
| `scripts/library_publish.py` | 首批来源批次发布：清册 + s38 终态 -> `sources.jsonl`，留验标 blocked |
| `tests/test_library_exchange.py`（8 例）、`tests/test_library_retry_drive.py`（3 例） | 合成校验、留验排除、幂等、发布回读、防篡改、尺寸守卫、待核区跳过 |

## 真实批次执行记录

- 驱动依赖：`uv run --extra render --with pillow --with psutil`（pypdfium2/Pillow/psutil 缺失曾阻断，已补齐，不改脚本逻辑）。
- 40 页分层样本（s51 plan `trial_page_ids`，四根 b01 12/b02 12/b03 9/b04 7，问题 empty_text 11/truncated 10/repeat 10/garbled 9，与留验零重叠）：
  - 第 1 轮：repaired 25、new_errors 10、not_improved 5（合计 40）。
  - 第 2 轮（仅未修复页，上限两轮）：总体对照仍为 repaired 25、new_errors 10、not_improved 5；两版结果均保留在 s51 attempts 表。
- 驱动修正：覆盖全量计划顺序（第一轮优先、已修复跳过第二轮、单页异常隔离）。全量已尝试 249 页（repaired 147、new_errors 54、not_improved 48），attempts 580 条（中途多次内存守卫暂停后断点续跑）。
- 剩余 2,008 页规划页：可用内存约 2.1 GiB 低于 3 GiB 守卫暂停，进度保存在 s51 库，未写坏数据。暂停符合任务书“内存压力或应用异常时保存进度并暂停”。A 组扫描队列四批 1,137 件（probe 9、history-001 501、history-003 239、history-004 388）已确认交 B，history-005 续增待并入。

## 首批交换批次

私有目录 `s66-s72/books/b1-inventory`（`manifest.json` + `sources.jsonl` + `cards.jsonl`）：

- sources 18,822 行（ready 16,534 / blocked 2,288；留验 16 行 blocked=held_out），cards 0 行（逐册提炼未开始，不臆造）。
- manifest `status=published`，回读 `verify_batch=verified`。`gaps`：`cards_not_yet_extracted`、`cer_unavailable_no_human_reference`、`isolated_pages_pending_region_retry`、`blind_holdout_frozen_by_C_pending`。

## 阻塞与续跑

阻塞：本机可用内存低于守卫下限，剩余隔离页分区重识别暂停。内存恢复后由本分支单进程续跑（同一命令，断点跳过已登记区）：

```powershell
uv run --extra render --with pillow --with psutil python scripts/library_retry_drive.py --limit 40
```

每批完成后更新本节计数，并用 Orca `agent send` 通知 main 会话。C 的盲验样本族冻结清单到达前，书籍提炼保持暂停，只做清点与工具；A 扫描请求到达后按同一队列单列处理并交回 A。

## 人工待办

- 16 页留验人工转录与 CER/图注/表格单元格复核（缺稿时 CER unavailable）。
- 逐册方法卡提炼（逐章覆盖表、卡片数量、未提炼章节及原因）与人工复核；本批 cards 为 0，未提炼原因见 gaps。
- 逐页视觉签认、专家复核、真实项目盲验。
