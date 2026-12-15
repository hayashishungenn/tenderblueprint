# S73 A 组交付（仓颉施工参考蒸馏）

分支：`s73-cj-history`；私有输出：`D:\tenderblueprint\out\仓颉蒸馏\history`（未入 Git）。
本路只交脱敏统计、代码与合成测试；真实文件名、正文、片段、卡片与编译包只存本机私有目录。

## 处理量（全量实跑）

| 项 | 计数 |
|---|---|
| 输入 Markdown | 1,787 份（1,785 转换件 + 2 原有） |
| 可用正文（ok） | 1,739 份 |
| 纯图无正文（image_only） | 46 份，仅登记行号定位 |
| 排除（目录页/工具/附件） | 2 份，逐项列原因 |
| 完全重复件 | 65 份，只提炼规范件，出处保留在 evidence |
| 总行数 / 总字节 | 1,870,433 行 / 149,108,945 字节 |
| 表格跨度 / 图片定位 | 33,814 处 / 219,268 处 |

## 提取与验证

- 五路提取（framework/principle 全量章节扫描，case/counter-example/glossary 命中回查）生成 39,530 个候选；每候选带 `source_id` + 行号范围、前提/禁用条件与变量。
- 三重验证（V1 来源充分、V2 新输入可执行、V3 任务增益）：本机无可用文本模型（Ollama 仅 OCR 视觉模型且未运行），V2 只认可确定性脚本可复核的结构动作，语义改写候选如实进 `needs-review.md`（8 条），未用关键词模板伪造通过项。
- 晋级门：子路默认全部进来源路由入口（`router`），入口预算由 main 统一分配；每个 active 能力在 `destinations.json` 恰好一去向。

## 能力卡（9 个专题，同一任务一张）

schedule-resources、site-layout、quality-safety、seasonal-measures、commissioning-handover、roof-waterproofing、scaffold、hvac-commissioning、construction-deployment。每卡 R/I/A1/A2/E/B 六段，卡正文无 frontmatter；`evidence.jsonl` 每行含 capability_id、source_id、source_sha256、locator（行号范围）、review_status=pending。

## 编译与压力测试

- 用仓颉 2.5.0 原生 `compile --bundle --purpose workflow --output auto --yes` 编译成功，产物在私有目录 `compiled-history\`（1 来源路由入口 + 9 卡 + 索引/词表）。validator 硬门通过。
- 压力门（合成）：正例可达、近邻误触须写明停用、缺前提停核、参数变化须待填；`tests/test_cj_history.py` 7 例全过（含全链路 compile 与断点增量）。
- 剩余人工项：语义改写类候选待文本模型演练与人工逐页签认；留验独立性未满足独立盲验条件，已在 needs-review 列明。

## 复跑命令

```powershell
$env:PYTHONUTF8='1'
uv run --no-project --with pyyaml --with jsonschema python -B scripts/cj_history_run.py --input-root D:\tenderblueprint\out\私有资料库\施工参考 --out D:\tenderblueprint\out\仓颉蒸馏\history --compile
uv run --no-project --with pyyaml --with jsonschema python -m pytest tests/test_cj_history.py -q
```

断点：`PIPELINE_STATE.md` 记录每批计数与 source_id→sha256；重复运行跳过未变更件，只重算变更/新增记录。
