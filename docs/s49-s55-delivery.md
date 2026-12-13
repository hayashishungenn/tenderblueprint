# S49–S55 夜间 OCR 续跑与技术标实编交付记录

任务书：`docs/requirements/2026-12-13-s49-s55-night-taskbook.md`
基线：`0aacfce`
执行日期：2026-12-13 夜至 2026-12-14 晨

## 范围

- S49 开跑前核对与 Ollama 模型/运行时恢复。
- S50 书籍 OCR 首轮断点续跑（唯一写入进程）。
- S51 隔离页分区重识别工具与试验清单。
- S52 16 页留验独立评测工具与人工转录模板。
- S53 四专业书籍方法卡内部草稿与撤销失效。
- S54 技术标实编、A4/16:9/检查图册三类内部草稿与八类反例。
- S55 全量回归、独立复审、交接表与人工待办。

真实 OCR 结果、页图、私有清单与三类试稿只存本机 `%LOCALAPPDATA%\TenderBlueprint`；本文件不含私有路径、原文或页内容。

## 代码交付

| 批次 | 文件 | 测试 | 要点 |
|---|---|---|---|
| S49/S50 | `scripts/book_batch.py`、`tests/test_book_batch.py` | 7 | 留验页校验按清册全集；允许原生文字页与 OCR 页并存 |
| S51 | `scripts/book_regions.py`、`tests/test_book_regions.py` | 53 | 只读 s38；rotation/双栏/通栏/跨栏重算分区；旧坐标仅对照；两轮上限；跨轮最近尝试汇总；独立结果库；同文件与仓内输出守卫 |
| S52 | `scripts/book_quality.py`、`tests/test_book_quality.py` | 27 | 冻结评测配置；CER/图注配对/表格单元格；0 分母 unavailable；人工模板 pending；禁止模型自评；报告脱敏 |
| S53 | `src/tenderblueprint/distill/book_pilot.py`、`tests/test_book_pilot.py` | 18 | 四专业各一内部草稿；25/17 字段；证据未复核恒 candidate；正式写入拒绝；留验白名单与 `held.json` jobs 形状；外部撤销同步失效 |
| S54 | `scripts/e2e/s54_trial.py`、`tests/test_s54_trial.py` | 15 | 合成 A4 4 页、16:9 13 页、检查图册 10 页；21/21 块命中；八类反例阻断；源码与页码同源 |

## OCR 恢复与运行

- 交接状态：42 册、18,822 页、OCR 队列 13,736 页、队列 6,854 条逐条 checksum 通过。
- 异常：Ollama 模型库与 `lib\ollama` 运行时同时为空，服务报 `llama-server binary not found`；模型库清空原因未查明。
- 恢复：按 `D:\LocalOCR` 的 `recognition.gguf` 与 `projection.gguf` 同哈希重建模型；官方 Ollama 0.40.17 运行时从发布 zip 按需提取 CPU/Vulkan 文件；`OLLAMA_VULKAN=1` 后模型 919 MB 全入显存，真实页约 0.6–3 秒/页。
- 队列：模型摘要 `d5c8b754…` → `b559c334…`；备份 `queue.sqlite.bak-20261214-004121`，迁移记录 `s50-model-migration.json`；权重层哈希未变。
- 留验：16 页中 9 页为 `native_ok`、7 页为 `ocr_pending`；`book_batch` 原要求全部属于 OCR 队列，已改为按清册全集核对，队列签名不变。
- 运行：单进程、Vulkan，约 20–30 页/分；内存低于 3 GiB 自动暂停一次，恢复后续跑。
- 首轮结果：13,736 页全部处理，review 11,479、isolated 2,257、failed 0；本晚新增 6,882 页；唯一 `URLError` 页经 `--limit 0 --retry-failed` 重试成功，attempts 保留。
- 进度与逐册互斥合计以私有 `s55/acceptance-tables.md` 为准。

## 验收证据

- 全量回归：`1861 passed, 0 failed, 15 skipped`（`uv run pytest -m "not real_ocr"`，JUnit，564 s）。跳过项为既有 Windows 符号链接、缺少真实 OCR/GPU/真实篇幅等条件。
- 聚焦：S51 53 例、S52 27 例、S53 18 例、S54 15 例、`test_book_batch.py` 7 例。
- 独立复审：首轮 2 高 5 中，S51/S52/S53 修复后定向复审结论“可合入”；残余为低优先项（空清册、库级未登记接管、指纹不含图名等），已在代码中处理主要项。
- 私有验收产物：四根逐册表与隔离原因表、S51 分区试验清单（2,257 条隔离记录、40 页分层、80 张预览）、S52 留验报告与人工模板（16 页 pending，三项指标 unavailable）、S53 卡片来源表（真实卡 0，42 类全部暂缓）、S54 三类合成试稿与八类反例报告。

## 人工待办与冻结

- 16 页留验人工转录与 CER/图注/表格单元格复核；7 页待 OCR 完成后复跑。
- 首轮结束后的真实分区试跑（最多 40 页，每页两轮），跨栏表格/图注位置需人工版面提示。
- 真实招标样本需先补“逐件授权 + 文字层”登记；本轮 S54 为合成案例。
- 逐页视觉签认、专家复核、真实项目盲验。
- 1 页 `URLError` 重试与失败页排查。
- 招标补遗、评分表、人员证书、商务资料 OCR 继续冻结；禁止外发真实资料、自动审批或正式投标。

## 恢复命令

```powershell
Set-Location D:\tenderblueprint
$w = "$env:LOCALAPPDATA\TenderBlueprint\book-workspace\s38"
if (Test-Path "$w\PAUSE") { Rename-Item -LiteralPath "$w\PAUSE" -NewName ("PAUSE-" + (Get-Date -Format yyyyMMdd-HHmmss-fff)) }
$env:PYTHONPATH = "$PWD\src"; $env:PYTHONUTF8 = "1"
& .\.venv\Scripts\python.exe -B scripts\book_batch.py --limit 0
```

失败页重试：`--limit 0 --retry-failed`（保留 attempts）。S51 规划：`uv run python scripts/book_regions.py --plan-only`。S52 评测：`uv run python scripts/book_quality.py evaluate`（缺人工对照时输出 unavailable 与模板）。
