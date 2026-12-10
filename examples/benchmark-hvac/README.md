# 暖通改造合成基准章节（T08）

> 合成数据，未获真实项目授权。本样例不冒充真实工程验收，不对应任何真实项目、
> 真实企业或真实人员，仅用于验证 A4 文字型与 16:9 图册双模式构建、页数范围、
> 关键文本与页码索引流程。

## 内容

同一套合成暖通改造事实生成两种技术标形态：

- A4 文字型：`build/document/main.pdf`，`data/document_config.json` +
  `chapters/01.typ`（工程概况与改造范围、现场调查与拆除保护、总体施工部署、
  施工进度计划、主要施工方法、系统调试与验收、质量验收计划、安全文明、
  应急预案与附表）
- 16:9 图册：`build/visual/main.pdf`，`data/visual_config.json` +
  `pages/01.typ`–`12.typ`（概况、关键指标、改造范围、拆除保护、阶段、
  重难点、WBS、横道图、网络图、质量、风险、调试验收）

合成关键事实（全部为虚构参数）：改造建筑面积 21,600 m²，地下 1 层、
地上 10 层，建筑高度 42.6 m；冷水机组 2 台 × 1,400 kW，冷冻水 7/12 ℃，
总流量约 482 m³/h（2,800 kW、温差 5 K 平衡校核），循环泵 3 台（2 用 1 备），
风机盘管 186 台。进度网络八项活动按先后关系计算，CPM 工作日工期 195 天；
计划日历工期 280 天（含节假日、停诊窗口与到货缓冲，该换算关系写入正文）。
章节中的阶段天数表为窗口安排示意值，非 CPM 计算结果，明确标注于图注。

## 数据复用

本目录不复制 `examples/phase5-demo` 的大段数据。物化时由脚本/测试从
phase5-demo 复制以下共享文件到临时项目（本目录 `.gitignore` 已排除）：

- `data/units.json`、`data/requirements.json`、`data/criteria.json`、
  `data/resource_assignments.json`、`data/resource_limits.json`
- `assets/*.svg`（timeline、quadrant、hierarchy、quality、swot、steps）

本目录自有文件仅为 `data/document_config.json`、`data/visual_config.json`、
`data/activities.json`（活动 ID A–H 与 phase5 资源分配 ID 对齐，名称与工期
按暖通改造改写）、`data/content_blocks.json`、`chapters/01.typ` 与
`pages/*.typ`。文字型/图册模板（`templates/document|visual/base.typ` 等）
由 build 命令自动注入，不在本目录复制。`layout_features.json` 不复制：
施工平面仅以文字分区说明表达，未做标定几何校验，避免 geometry 依赖
阻塞进度图生成。

## 构建与验证

```bash
uv sync --extra dev
uv run python scripts/e2e/run_benchmark_hvac.py
uv run pytest tests/test_benchmark_hvac.py -q
```

脚本将本样例物化到 `.research-cache/benchmark-hvac/project`，依次执行
`init → plan → draw → build document → build visual`，并校验：A4 页数
12–20、图册页数 10–15、页面尺寸、关键文本/数字、图表文件、以及 document
的 `page-index.json` 与 `block-page-index.json` 一致性（block-1 页码等于
ch1 起始页）。校验摘要写入 `.research-cache/benchmark-hvac/summary.json`。

## 边界（未验证项）

- 正式 `export` 不在本基准范围内：无人工逐页视觉审核，不冒充通过正式交付闸门；
  需要交付时走 `--draft` 草稿隔离路线。
- 无真实招标文件、补遗、图纸、清单或企业/人员资料；不编造规范条文编号，
  附表标准清单为合成占位名称，正式投标须按现行有效版本重新核实。
- 未开展逐页人工视觉审查、专业签认、暗标样板与整本项目扩充；
  图册信息图为复用的合成示意资产，不替代精确工程图。
- 实测页数以脚本/测试输出为据，不在本文档预填结论数字。
