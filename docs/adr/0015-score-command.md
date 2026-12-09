# ADR-0015：score 命令汇总招标模拟评分

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

评分引擎已有封顶/互斥/取最高/未知区间算法，但缺少项目级命令把 `criteria.json` 与评分规则汇总成评审报告。

## 决策

1. `tenderblueprint score --project <目录> [--strict] [--json]`。
2. 读取 `data/criteria.json`（必需）与 `data/scoring_rules.json`（可选：声明总分、分组、精度）。
3. 调用 `score_criteria`，输出 `review/scoring-report.json`，包含总分、确定值、保守下界、乐观上界、覆盖率、未知项、问题与逐项明细。
4. `--strict` 在存在 blocker/error（总分不一致、封顶规则冲突等）时返回 1。
5. 不自动抽取评分规则；不把模拟分当正式评委得分；不在本命令内验证证据质量（由 analyze/评审完成）。
6. evaluation 阶段置 `needs_review`（有阻塞）或 `in_progress`。

## 后果

- 评分报告只覆盖已登记评分项；缺失评分表明确报错。
- 主观分需独立评审；客观项复算仍待后续规则适配器。
- 与 analyze 的分工：analyze 管响应/证据/页码，score 管规则汇总。
