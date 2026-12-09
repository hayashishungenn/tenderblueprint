# ADR-0011：新增 personnel 与 procedures 命令

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

任务书 §11、§12 要求人员资格矩阵与政府手续计划，但 §18 命令清单未列出对应命令。任务书允许新增命令，前提是 ADR 确定名称、先实现并测试后再发布文档。

## 决策

1. 新增 `tenderblueprint personnel --project <目录> --base-date YYYY-MM-DD [--anonymize] [--strict]`。
   - 读取 `data/personnel_requirements.json`、`data/persons.json`、`data/evidence.json`。
   - 检查岗位人数、必需证书、证书在招标基准日的有效期、证书/人员证据登记。
   - 输出 `plans/personnel-matrix.json`、`.csv`；`--anonymize` 额外输出脱敏版。
   - `--strict` 在存在资格缺口、过期证书、缺证据时返回 1。
2. 新增 `tenderblueprint procedures --project <目录> [--base-date YYYY-MM-DD] [--strict]`。
   - 读取 `data/procedures.json`。
   - 检查适用事项的办理主体、官方来源、核查日期、依赖事项、计划逾期。
   - 输出 `plans/procedure-plan.json`、`.csv`。
   - `--strict` 在存在缺字段、依赖缺失、逾期时返回 1。
3. 基准日必须由用户提供，不默认使用系统当天；证书有效期和逾期判断以此为准。
4. 程序只做确定性与字段级检查；经历真实性、业绩匹配、地方政策适用性、材料完整性由人工/Agent 复核。
5. 不登录政府网站、不提交、不签章、不声称已获批。

## 后果

- Phase 4 的组织架构图、简历模板、历史证书 OCR 接入仍待实现。
- personnel 的脱敏输出仅覆盖矩阵 JSON；正式 PDF 暗标仍由排版与 PDF 审核阶段处理。
- procedures 的官方来源链接只登记，不自动抓取或验证内容。

## 备选方案

- 并入 analyze：会让 analyze 职责过宽，且基准日与人员/手续输入不同，不采用。
- 让模型直接判断证书有效性/政策适用性：不可审计，不采用。
