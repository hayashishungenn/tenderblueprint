# 声明式信息图（AntV Infographic，条件可用）

## 1. 定位

- 适用于施工阶段/里程碑、技术路线、重难点对策、方案对比、组织职责、质量安全、WBS 概览等**视觉概括**。
- 不替代 Typst 页级排版、精确制图、CPM/资源计算、统计分析或工程安全验算。
- 当前仅完成 5 个模板 PoC，**不得对外宣称信息图功能已集成**；Phase 4 完成 12 类验证后才进入发布清单。

## 2. 场景路由

| 场景 | 首选 | 边界 |
|---|---|---|
| 工序、手续、验收、质量安全、技术路线 | AntV / Fletcher | 严格有向关系、分支、回路用关系图引擎 |
| 重难点对策、方案对比、组织职责、阶段概览 | AntV | 对比维度一致，职责/步骤/结论有证据 |
| 项目概况、关键指标、资源概览、WBS 层级 | AntV | 不替代完整履历、资源计划或 WBS 数据 |
| 关键路径、网络图、横道图、劳动力曲线 | 计划引擎 + Timeliney/Lilaq | 数值、时差、坐标轴由权威数据生成 |
| 平面、吊装、管线、节点详图 | CeTZ / SVG / DXF / BIM | 比例、坐标、几何与安全约束必须可核验 |
| 三维场景、剖切 | Blender / IFC 适配器 | 信息图可组合渲染成果，不生成真实几何 |

## 3. 强制链路

```text
工程数据 + 证据 → 图解 brief → 模板 allowlist → DSL → 严格校验
→ SSR（Node 子进程）→ foreignObject→<text> 后处理 → 本地字体/资源
→ 外部 URL/脚本/事件扫描 → Typst 嵌入 → PDF 文本提取 + 逐页视觉审核
```

## 4. 已知硬约束（实测）

1. 原生 SSR SVG 的标题与数据标签位于 `foreignObject`，Typst 不渲染；**必须后处理**，否则中文内容丢失。
2. 原生输出注入 AntV CDN 字体样式表；必须移除并改用本地字体，离线与隐私要求才算满足。
3. 后处理按字符宽度近似换行/对齐；`list-row-simple-horizontal-arrow` 已实测版式失败。模板必须逐个 allowlist 验证。
4. 后处理 SVG 需检查：`foreignObject=0`、无外部 URL、无 `<script>`/事件属性、viewBox/尺寸/文本/滤镜/裁切在 Typst 支持范围内。
5. 主标题、评分关键文字、工程参数尽量由 Typst 原生文字承载；SVG 中的文字必须在最终 PDF 中实测可检索。
6. 不得因模板容纳不下而删减评分点、伪造图标含义或整页栅格化。

## 5. 资产登记

使用 `schemas/infographic-asset.schema.json` 与 `data/infographic_assets.json`，记录：

- infographic_id / figure_id、语义结构、模板 ID、主题、尺寸、语言
- 数据与 evidence_ids
- DSL 路径、渲染器及版本、后处理器、资源依赖
- SVG 路径与 SHA-256、检查结果、输出页码、状态

相关事实或模板变化时，使对应信息图与页面失效并局部重建。

## 6. 质量检查

- [ ] 模板在 allowlist 内，且已通过同类工程语义样例。
- [ ] DSL 含完整数据，标签、数值、顺序、分组、单位与结构化来源对账。
- [ ] 后处理 SVG 无 foreignObject/外部 URL/脚本。
- [ ] 本地字体渲染，中文无乱码、无缺字；暗标主题无禁用元素。
- [ ] Typst 编译后 PDF 文本可检索，关键文字与图注一致。
- [ ] 按最终显示尺寸检查字号、行长、留白、重叠、对比度、图例与连线。
- [ ] 逐页视觉审核记录页码与结果；失败时回退 SVG/CeTZ，不缩字硬塞。

## 7. 当前状态

- 已验证：5 个模板 SSR；timeline/comparison/SWOT/hierarchy 后处理后视觉与文本检索通过；list 失败。
- 未验证：12 类工程语义、长文本、窄版 A4、16:9、黑白暗标、缺字体/图标、非法 DSL、性能与浏览器后端。
- 决策：`docs/adr/0009-antv-infographic.md`；报告：`docs/research/antv-infographic.md`。
