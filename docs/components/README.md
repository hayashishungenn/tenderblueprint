# 双模式 Typst 组件手册索引（S25b）

本目录为 TenderBlueprint 文字型（A4）与图册型（16:9）两套 Typst 模板的组件手册。模板与代码仍是事实源：手册与 `templates/`、`src/tenderblueprint/typesetting/` 不一致时**以代码为准**，差异列入各册待修清单。

## 分册

| 手册 | 覆盖 | 代码基线 |
|---|---|---|
| [文字型手册](document.md) | `tb-document` 入口 + `components.typ` 20 组件 + 断行/块标记 helper；build 注入与手工调用差异、T04 字体校准边界 | `templates/document/base.typ`、`components.typ`、`profiles/`、`src/tenderblueprint/typesetting/document.py` |
| [图册型手册](visual.md) | `base.typ` 基础入口 + `layouts.typ` 31 版式（含 S19 `tb-review-question`、S24 整页大图模式）；build 与手工/S24 入口差异、S24 超限/缺图诊断 | `templates/visual/base.typ`、`templates/visual/layouts.typ`、`templates/visual/themes/`、`src/tenderblueprint/typesetting/visual.py`、`src/tenderblueprint/typesetting/album.py`、`src/tenderblueprint/distill/album.py` |

每册逐组件记录：调用代码、输入字段/类型/默认值、尺寸与分页约束、可替换内容、示例文件与定位、常见故障。页型选型（PT-01～PT-12）见下链接。

## 状态图例

### 能力状态

| 标记 | 含义 |
|---|---|
| 原生可用 | 只依赖 Typst 0.15.1 与系统字体即可编译（合成证据见各册） |
| 依赖可选工具 | 依赖本机可选字体包、`pdftotext -bbox` 几何核验或外部制图工具产出的图片资产 |
| 计划实现 | 尚无实现（标题孤行绑定、A3 验收、述标备注、图表总目录、照片裁切封装等，见各册待修） |

### 验证状态

| 标记 | 含义 |
|---|---|
| 结构性渲染 | 合成样例经 Typst 编译、页数/尺寸/文本/目录等机器检查通过。当前两册均为此级（证据：测试文件见各册末节） |
| 人工视觉签认 | 逐页看图签认完成——当前**未完成**，不得以结构性渲染冒充 |
| 未验证 | 尚未编译/核对的路径（如 A3 渲染、回退字体下分页、真实项目版面） |

## 关联文档

- [最小可复制工程接口与缺口](../templates/minimal-examples.md)：两套最小示例与 build 注入的对应关系、字体数组与目录锚点做法（S22c）。
- [页型规范](../../skills/tenderblueprint/references/authoring/page-types.md)：12 类页型（PT-01～PT-12）、双模式选型与组件映射（S19，含 S24 追加节）。
- [文字型排版参考](../../skills/tenderblueprint/references/authoring/typst-document.md) / [图册型排版参考](../../skills/tenderblueprint/references/authoring/typst-visual.md)：排版硬规则与历史样本观察（部分状态段滞后，见各册待修 R-D4/R-V1）。
- [ADR-0045 模块蒸馏试点](../../docs/adr/0045-module-distillation-pilot.md)：S23 文字型样稿与模块模型决策。
- [ADR-0046 图册编排](../../docs/adr/0046-visual-album-composition.md)：S24 同一数据双模式编排、超限/缺图/互斥决策。

## 使用提示

1. 先查页型（page-types.md）定「答什么」，再在本手册查版式/组件的调用与约束。
2. 正式工程走 build 入口核定字体与几何（手册 §字体校准）；手工入口（最小示例形态）只作快速预览与仓外编译验证。
3. 改动模板后：同步示例副本字节一致、重跑图中测试、复核目录页码与图表编号（见 `docs/templates/minimal-examples.md` §7）。
