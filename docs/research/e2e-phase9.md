# Phase 9 合成端到端记录

- 日期：2026-12-10
- 项目：`examples/phase5-demo` 的临时副本（`.research-cache/e2e/project`，不入库）
- 脚本：`scripts/e2e/run_phase9_demo.py`
- 数据全部为合成示例，不含真实企业/人员/项目资料

## 链路

init → ingest → analyze → plan → draw → build document → build visual → score → review → 逐页视觉回填 → export

## 结果

| 产物 | 页数 | 尺寸 | SHA-256 前 8 位 |
|---|---|---|---|
| 文字型 | 12 | 595.28×841.89 pt | `b2c76d09` |
| 图片型 | 10 | 960.01×540.00 pt | `3d57d953` |

- 正式导出（非 DRAFT），`--include-visual --require-visual-review` 通过
- 12 页文字型全部视觉状态回填 `reviewed`
- PDF 机器检查：
  - 文字型：10,152 字符，SimSun/SimHei 嵌入；38 个注释（目录/链接），警告级
  - 图片型：1,448 字符，Source Han Sans/SimSun 嵌入；无注释
- 输出清单：`deliverables/public/manifest.json`，内部记录：`deliverables/internal/export-record.json`

## 覆盖

- 输入索引与 SHA-256、OCR 未启用（文本输入）
- 响应矩阵、CPM、资源峰值、施工平面、横道图/网络图
- A4 12 页与 16:9 10 页同源数据
- 评分报告、评审任务、逐页视觉回填、正式导出门禁
- 输入/输出与内部/公开目录隔离

## 未覆盖

- 真实招标文件、补遗、扫描页、跨页评分表
- 专家意见与专业签认、整改前后差异
- 自动视觉缺陷判断
- 历史 DOCX/PPTX 样式、跨 Harness 安装
