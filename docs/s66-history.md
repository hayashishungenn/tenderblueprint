# S66–S67 历史施组增量补提交付报告（A 组，首批可验收增量）

> 本报告为脱敏摘要：只含计数、状态分布与批次行数/校验结论，不含真实路径、文件名或正文片段。私有批次原件位置见任务书交换约定（`%LOCALAPPDATA%/TenderBlueprint/s66-s72/history/`），仅本机脚本接触私有内容，不发外部模型。

## 1. 代码与测试（已提交）

| 文件 | 说明 |
|---|---|
| `src/tenderblueprint/distill/history_extract.py` | 五态互斥（extracted / scanned_pending_b / needs_conversion / unparseable / not_construction）、九专题识别、PDF 无样式标题推断、正文兜底、项目变量待核参数、精确重复映射、原子发布与批次校验 |
| `src/tenderblueprint/distill/history_batch.py` | 只读扫描 A 根 `three-root-a`、增量补提、单写入者低负载、检查点增量落盘（每 50 件）与断点续跑；扫描页只登记交 B 组，不启动第二个 OCR |
| `scripts/history_batch.py` | 本机批处理入口：`--limit` / `--max-seconds` 分段续跑、`--validate-only` 校验；输出仅脱敏统计 |
| `tests/test_history_extract.py` | 合成夹具 11 例（状态分类、施组识别、卡片证据/待核参数、PDF 标题推断、去重映射、发布校验、空哈希登记行） |

既有蒸馏回归（`test_distill_structure`、`test_distill_modules`）51 例通过；新增 11 例通过。未改共用文件、主 Skill、`AGENTS.md`、`development-status`（由 main 统一整合）。

## 2. 首批真实批次摘要（three-root-a）

私有输出根：`%LOCALAPPDATA%/TenderBlueprint/s66-s72/history/`（每批独立子目录，UTF-8 JSONL + 原子 `manifest.json`，旧批次可回退）。

| 批次 | sources 行数 | cards 行数 | 状态分布 | 校验 |
|---|---:|---:|---|---|
| history-probe | 30 | 0 | not_construction 20、scanned_pending_b 9、unparseable 1 | 通过 |
| history-001 | 800 | 0 | scanned_pending_b 501、not_construction 282、unparseable 12、needs_conversion 5 | 通过 |
| **合计检查点** | **830** | **0** | extracted 0（前 830 件未命中已识别施组卡片） | — |

- 检查点：`checkpoint.json` 已落盘 830 件（`done` 键为私有相对路径，仅存本机），续跑自动跳过，不重复提取。
- 精确重复（history-001 本批内）：41 组、85 件参与重复，各件保留各自出处（同 `sha256` 不同 `locator`），未合并来源行。
- 扫描页交 B：501 件 `scanned_pending_b` 单列待 B 组统一排队；旧 DOC 等 5 件 `needs_conversion` 待转换后重提；12 件 `unparseable` 保留原因（含加密/损坏/零字节/格式外等未读内容登记行）。
- extracted 0 的原因：前 830 件以图片/图纸类与非施组为主，尚无可提取文本层施组命中标题证据；后续分段将覆盖 DOCX/PDF 主体（见 §4 续跑）。

## 3. 对账基线（与既有私有台账对照）

A 根任务书基线 8,276 件（旧清册扫描 8,223 + 53 件 `.git` 剪枝域）；本批已处理检查点 830 件，余量待续跑逐件对账。本批不扩大至 B/Bextra 等其他根。施组识别按内容与目录（章节目次 + 九专题覆盖），文件名含施组仅作抽查线索。

## 4. 续跑命令（分段、低负载，任一到限即发布当前批）

```powershell
$cfg = Join-Path $env:LOCALAPPDATA "TenderBlueprint\reference-library-three-roots.json"
uv run python scripts/history_batch.py --config $cfg --limit 500 --batch-id history-003
uv run python scripts/history_batch.py --config $cfg --limit 500 --batch-id history-004
uv run python scripts/history_batch.py --config $cfg --validate-only --batch-dir <批次目录>
```

- 每批独立子目录原子发布，下游（C 组 fusion）仅读取已发布并校验通过的批次，分批增量接续。
- 交换契约：`sources.jsonl` 字段 `root_id/source_id/sha256/locator/status/reason`；`cards.jsonl` 字段 `card_id/topic/discipline/applicability/exclusions/steps/checks/parameters/evidence/review_status`（evidence 为含 `root_id/source_id/sha256/locator` 的非空数组）。默认 `draft`，隔离项 `blocked`。
- 长批教训：`history-002`（limit 3000）在批末前未写检查点，已按收口停批；现改为每 50 件增量落盘，后续分段续跑不丢进度。