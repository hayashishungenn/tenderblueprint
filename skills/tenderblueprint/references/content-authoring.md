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
