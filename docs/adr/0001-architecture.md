# ADR-0001：总体架构——主技能 + Python 确定性内核 + Typst 双管线

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

项目需要在多个 Agent Harness（ZCode、Codex、Claude Code 等）中运行，不绑定模型 SDK；同时要处理依赖精确计算、可追溯证据和两种 PDF 排版。纯提示词技能无法保证 CPM、几何、评分汇总等结果的确定性。

## 决策

1. 一个公开主技能 `skills/tenderblueprint/SKILL.md`，按 Agent Skills 规范组织，负责路由、约束、执行顺序与验收。
2. 确定性能力放在 Python 包 `src/tenderblueprint/`，通过统一 CLI 暴露；核心不调用任何模型 API。
3. 招标要求、证据、工程事实、评分、内容块等以版本化 JSON 为权威数据源；Markdown/章节稿是内容载体，不得作为工期或评分计算的唯一数据源。
4. Typst 模板位于 `templates/`，Document 与 Visual 共用同一工程数据与图表资产。
5. 宿主 Agent 负责语义理解、写作与视觉判断；程序负责验证、计算、编译与汇总。

## 后果

- 运行环境需要 Python >= 3.11 与 Typst CLI；缺失时显式报错。
- 技能文档只描述已实现能力；命令实现并通过测试后才写入使用说明。
- 不引入 Web 服务、数据库、专用 Agent SDK 或重复渲染引擎。

## 备选方案

- 纯提示词 Skill：无法保证计算可复现，不采用。
- Node/TypeScript 全栈：PDF 与几何生态不如 Python，且增加运行门槛，不采用。
- Web 应用：超出本期范围，不采用。
