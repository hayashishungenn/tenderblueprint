# Phase 5 双模式连续样板（合成）

同一套工程数据（活动、资源、施工平面、信息图资产）生成：

- A4 文字型：`build/document/main.pdf`
- 16:9 图片型：`build/visual/main.pdf`

全部为合成示例，不是真实投标文件，不得作为真实项目承诺或业绩。

## 构建

```bash
uv run tenderblueprint init --project examples/phase5-demo --name "Phase 5 双模式样板"
uv run tenderblueprint plan --project examples/phase5-demo
uv run tenderblueprint draw --project examples/phase5-demo
uv run tenderblueprint build --project examples/phase5-demo --mode document
uv run tenderblueprint build --project examples/phase5-demo --mode visual
```

`project-state.json`、构建产物、`plans/`、`typesetting/` 已由本目录 `.gitignore` 排除。

## 内容

- A4：工程概况、总体施工部署、进度计划、主要施工方法、质量安全与调试验收；含参数表、阶段表、长依据表、质量控制与安全风险表。
- 16:9：封面、关键指标、施工总平面、阶段时间线、重难点矩阵、WBS、横道图、单代号网络、质量控制、调试验收。
- 图册中的施工平面、横道图、网络图由 `plan`/`draw` 从同一数据生成；AntV 信息图来自 `examples/poc/antv/svg`。

## 当前实测

| 模式 | 页数 | 尺寸 | 可检索文本 |
|---|---|---|---|
| document | 12 | 595.28×841.89 pt | 10,163 字符 |
| visual | 10 | 960×540 pt | 1,457 字符 |

## 限制

- A4 12 页、图册 10 页，落在 v4.3 建议的测试样例范围内；内容仍为合成短篇。
- A4 使用 `traditional` 样式 profile；`templates/document/components.typ` 提供参数表、工序表、检查表、风险表、人员表、证据表、长表、提示框、指标卡等组件。
- A4 构建输出 `block-page-index.json`；`analyze` 将内容块 block-1 映射到正文实际页码，并把评分项 `crit-1` 关联到该页。
- 未做逐页视觉金标准、暗标投影、图表证据 ID、评分页码映射。
- A4 与图册的工程事实需人工复核；图册信息图为示意，不替代精确工程图。
