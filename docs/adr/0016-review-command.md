# ADR-0016：review 命令生成独立评审计划与交付闸门

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 决策

1. `tenderblueprint review --project <目录> [--strict] [--json]`。
2. 生成 8 类评审任务：招投标合规、工程技术、图纸清单、施工组织与计划、质量安全、人员手续、视觉排版、综合评标。
3. 读取 `data/issues.json`；P0/P1 未解决、缺少正式 `build/document/main.pdf` 时 `--strict` 返回 1。
4. 检查评分报告、响应矩阵、页码索引等前置件；缺失列表写入 `review/review-plan.json`。
5. 本命令只生成任务与闸门，不替代评审模型/专家；不自动修改评分或放宽门槛。

## 后果

- 视觉逐页审核、评审意见、整改复评仍由 Agent/专家完成并写入 issues/review 产物。
- 正式交付前必须 P0/P1 清零且 PDF/评分/矩阵/页码索引对应同一版本。
