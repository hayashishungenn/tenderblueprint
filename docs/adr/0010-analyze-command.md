# ADR-0010：新增 analyze 命令生成响应矩阵与覆盖诊断

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

任务书 §18 的命令清单没有 analyze，但 §5–§6、§19 要求输出招标响应矩阵、缺失资料、冲突、覆盖情况。语义抽取由宿主 Agent 完成；程序需要提供确定性汇总与诊断，避免把“目录有标题”当成已响应。

## 决策

1. 新增 `tenderblueprint analyze --project <目录> [--json] [--strict]`。
2. 输入：`data/requirements.json`、`criteria.json`、`content_blocks.json`、`conflicts.json`、`open_questions.json`、`missing_data.json`、`boq_items.json`。
3. 输出：
   - `analysis/response-matrix.json`
   - `analysis/response-matrix.csv`（UTF-8 BOM，便于 Excel）
   - `analysis/coverage.json`
4. 诊断项：强制要求是否被内容块响应且状态为 addressed/verified/waived；DISQ 是否开放；评分项是否缺证据；开放冲突/阻塞问题/缺资料；BoQ 数量缺失、负数量、重复编码。
5. `--strict` 在存在阻塞项（未覆盖强制、开放 DISQ、开放冲突、阻塞问题）时返回退出码 1；默认返回 0，便于草稿阶段使用。
6. 项目状态 `analysis` 阶段置为 `needs_review`（有阻塞）或 `in_progress`（无阻塞），不自动标记 completed；语义满足程度必须人工/Agent 复核。
7. 本命令不做评分、不修改招标文件、不把关键词命中当作实质响应。

## 后果

- analyze 只证明“登记与响应链路完整”，不证明技术方案正确。
- 评分项总分核对、跨页评分表抽取、补遗自动比对仍待后续实现。
- CSV 仅供内部使用，正式交付格式按招标要求另行生成。

## 备选方案

- 仅用 validate：无法给覆盖率与整改清单，不采用。
- 让模型直接打分：不可审计，不采用。
