# 正文与双模式内容链路（content-authoring）

## 1. 定位

本册描述 `examples/flow-*/content-brief.json` → 计算四件套 → A4 文字型 / 16:9 图册 → 页码与评分映射的可复验链路，是 S06 的合成草稿实现，不替代人工专业审核与正式交付门禁。

- 输入事实源：本次招标/补遗/图纸/清单与经核实规范；本链路只使用 `examples/flow-*` 的合成数据。
- 计算源：`src/tenderblueprint/planning/work_packages.py` 的 `write_work_package_plans` 输出 `analysis/work-packages.json`、`plans/flow.json`、`plans/handover.json`、`plans/labor.json`。
- 内容 brief：案例目录 `content-brief.json`，声明章节、页面、评分项、方法引用与变参操作；不得写死与计算不一致的数字。
- 生成器：`scripts/e2e/run_content_slice.py`；测试：`tests/test_content_slice.py`。

## 2. 数据注入规则

1. 工程量、单位、班组、人数、工日、工期、开始/完成日期、峰值、关键路径、交接条件、施工段/流水参数一律从四件套读取；正文/图册不得手抄固定值。
2. 评分项、权重、响应位置来自 brief；正文/图册的评分响应页必须与 brief 的 `scoring_items` 一一对应，权重合计 100。
3. 施工方法只引用专业手册的工作包编号与方法口径（如 `HV-01`～`HV-10`），不复制规范号/条号/经验数值；手册内“待核实”事项在正文保持待核。
4. 变参（`--variant b`）通过 brief 的 `variants.b.payload_ops` 修改工程量/班组/评分权重等，重新计算并重生成正文/图册；断言完成日、峰值、页数与评分响应随动，历史日期可作为个别活动日期出现，但完成日字段必须更新。

## 3. 输出与检查

- A4：12–20 页，连续章节；至少一个跨页长表（`table.header(..., repeat: true)`）、图题表题、标题后首段、混合图文。
- 16:9：10–14 页，页面标题可检索；KPI、施工段/流水、交接、进度、劳动力峰值、质量安全、验收页与 A4 同源。
- 每个项目输出 `summary.json`，标记 `synthetic=true`、`draft=true`、`formal_delivery=false`，并记录页数、尺寸、文本字符数、关键数字与页码索引。
- 构建失败不保留半套产物；正式导出仍须走 `review`/`anonymity`/`export` 门禁，合成草稿不得冒充正式交付。

## 4. 支持域与限制

- 当前只覆盖 `examples/flow-hvac` 与 `examples/flow-building-renovation` 两套合成案例；真实项目需提供等价的 BoQ/作业面/班组/生产率/日历输入。
- 生成器使用 SimSun/SimHei/Source Han Sans 的本地字体配置；缺字体时构建应显式失败或跳过几何断言，不得用替代字体冒充宋体校准。
- 未实现：自动从图纸/清单提取工作量、规范语义检索、正式人工逐页签认、跨 Harness 实测。

## 4.1 完整草稿包（`--pipeline`）

`scripts/e2e/run_content_slice.py --pipeline` 在双模式构建后继续执行：

1. 由 brief 的 `scoring_items` 生成 `data/criteria.json` 与 `data/scoring_rules.json`；评分项一律 `score_low=0`、`score_high=权重`、`status=unknown`，`score` 只报告保守下界 0、乐观上界 100、确定值 0，禁止把合成自评写成真实得分。
2. `analyze` → `score` → `review` → `export --draft`；`review` 的 blockers 因角色签审/逐页视觉审核未完成而为 true，`export --draft` 只出 DRAFT 包并保留该状态。
3. 校验 `review/machine-prescreen.json`、`review/scoring-report.json`、`deliverables/draft/manifest.json` 与两个 PDF 的哈希/页数；任何步骤失败不保留成功假象。
4. `data/content_blocks.json` 按章节 `#tb-block` 登记块 ID，并按 brief `responds_in` 的“第 N 章”关联评分项；`build` 生成 `block-page-index.json`，`analyze` 将块映射到实际页码。合成草稿没有真实证据时，矩阵必须报告 `criteria_without_evidence` 且 `criteria_covered=0`，不得假装已覆盖。

已实测：`flow-building-renovation` 生成 A4 14 页 + 16:9 12 页，评分 4 项/总分 100/确定值 0/区间 0–100，机器预筛 0 error、14 warning，draft manifest 两文件哈希一致。此包仍是合成草稿，不是正式交付。

## 5. 本机历史技术标章节骨架（聚合参考）

来源为本机授权参考库的完整技术标、可编辑分章与施组样本，聚合统计，不含项目事实。详见 `docs/research/reference-extraction-2026-12-11.md`。

- 完整技术标常见顺序：编制说明/依据/原则 → 工程概况与重难点 → 总体部署与施工段 → 进度计划与保证 → 主要施工方案/分部分项工艺 → 质量与检验试验 → 安全/文明/绿色/应急 → 劳动力、机械、材料投入 → 总包管理与专业配合 → 验收移交与售后 → 附表附图。
- 可编辑分章常见文件集：目录、总进度计划、进度保证措施、劳动力计划、施工机具进场计划、施工质量计划、质量检验计划、安全健康环保计划、现场安保计划、供应商管理、分专业施工方案（基础/主体/风管/管道/消防/电气）、与业主配合、日常管理、售后服务。
- 专项方案常见闭环：工程概况（含周边条件）→ 编制依据 → 设计/构造与计算 → 施工准备与布置 → 施工顺序 → 工艺与操作要点 → 质量验收 → 安全风险 → 环境文明 → 应急 → 计算书/附图。
- 章节篇幅按评分权重与专业复杂度分配，不按章均分；表格承担参数、检验批与交接条件，跨页续表必须重复表头。
- 按本次招标要求和工程条件选材，授权历史资料中适用的通用段落可在本机私有工程直接沿用，按工序融合互补内容。项目名称、企业、人员、业绩、参数、承诺和规范版本须用本项目依据核实，详见 reference-library.md。
