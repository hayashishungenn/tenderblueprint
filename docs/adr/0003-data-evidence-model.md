# ADR-0003：版本化 JSON 数据模型与证据链

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

技术标需要把招标条款、证据、工程事实、清单、工作包、进度、资源、人员、手续、内容块、评分和问题串联起来。松散 Markdown 无法支撑确定性计算、局部失效重算与审计。

## 决策

1. 使用 JSON Schema Draft 2020-12，`schemas/` 下按实体分文件：Source、Evidence、Requirement、Criterion、EngineeringFact、BoQItem、WorkPackage、Activity、ResourceAssignment、LayoutFeature、Person、Procedure、ContentBlock、Issue、ProjectState。
2. 所有实体使用稳定 ID；引用字段为 ID 列表或单值 ID；校验器检查悬空引用与重复 ID。
3. 状态枚举显式区分 `confirmed / inferred / assumed / conflicting / missing / not_applicable` 等，推断与假设不得冒充确认事实。
4. 项目状态 `project-state.json` 采用原子写入与任务锁；输入文件登记 SHA-256，校验时复核。
5. 一份权威工程数据同时供 Document 与 Visual 使用；图纸/清单/补遗版本不得在一次输出中混用。

## 后果

- 编写侧需要维护结构化登记文件，初期有额外工作量。
- 校验只覆盖结构与引用完整性，业务语义仍需人工/Agent 复核。
- Schema 版本变更需迁移脚本与 ADR；当前 schema_version 为 1.0.0。

## 备选方案

- 纯 Markdown + frontmatter：无法可靠计算与对账，不采用。
- 关系数据库：本地单项目场景过重，不采用。
