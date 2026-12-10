# ADR-0019：招标要求候选导入与确定性校验

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

任务书要求招标语义抽取由 Harness/Agent 完成，Python 核心不绑定模型 API，也不能用正则替代完整语义分析。需要一条可审计的通道，把 Agent 按批产出的 MAND/TPL/REQ/SCORE/DISQ 候选转为 `data/requirements.json`，同时用程序检查证据与结构。

## 决策

1. 新增 `tenderblueprint req-import --project <dir> --file <candidates.json> [--commit] [--allow-needs-check]`。
2. 候选文件为数组，或 `{source_id, batch, candidates: [...]}`；每条至少包含分类、原文、强制标记、适用性、页码或条款定位。
3. 程序检查：source_id 已登记、页码不越界、分类/适用性枚举合法、MAND/DISQ 强制标记、SCORE 有正分值、摘录达到最小长度并能在对应页文本中按顺序匹配。
4. 通过校验的候选提升为 `Requirement`，同时生成确定性 `Evidence`（`review_status=verified`）；扫描件等无法字面校验的候选标 `needs_check`，默认不入库，需显式 `--allow-needs-check`。
5. 默认只写 `analysis/requirement-import.json` 报告；`--commit` 才写 requirements/evidence/conflicts 与候选审计登记。
6. 同来源同条款出现不同文本时登记 `source_precedence` 开放冲突；`supersedes` 只标记替代关系，不自动判定哪版有效。
7. 语义抽取质量、条款拆分粒度和评分口径仍由专业人员复核；本命令不生成规范条文、不推断未写明的分值。

## 后果

- 候选导入可重复执行，按稳定 ID 合并，不重复追加证据。
- `analyze` 继续只做确定性覆盖诊断；要求状态仍需人工/Agent 响应后转为 verified。
- 未提供候选文件时，项目不会被自动填充要求。
