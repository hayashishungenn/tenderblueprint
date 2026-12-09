# AntV Infographic 候选验证报告（v4.1 Phase 0）

- 日期：2026-12-09
- 结论：**条件采用为可选信息图后端，不进入核心依赖**。原生 SSR SVG 不能直接嵌入 Typst；经 `foreignObject→<text>` 后处理与本地字体替换后，5 个抽样模板中 4 个可视与文本检索通过，1 个版式失败。12 类工程图解、长文本、窄版 A4、16:9 与黑白暗标尚未验证，Phase 4 继续。

## 1. 上游信息

| 项目 | 值 |
|---|---|
| 仓库 | https://github.com/antvis/Infographic |
| 默认分支 / commit | main / `5e456896e2c9731c5f031a9a6b50c36eb856f585` |
| Star / 最近推送 | 7,239 / 2026-12-02（查询日 2026-12-09） |
| 许可证 | MIT |
| npm 包 | `@antv/infographic` 0.2.20（`latest`，查询日） |
| 公开 API | `@antv/infographic/ssr` 的 `renderToString(options, init)` |
| 官方技能 | syntax-creator / creator / structure-creator / item-creator / template-updater |

README 声称约 200 种内置模板；本次未逐一计数，只验证 5 个模板。

## 2. 实测环境与方法

- Node 26.14.0；npm 安装使用 `--ignore-scripts`，不执行上游安装脚本。
- 安装目录 `.research-cache/antv-poc`（不入库），依赖锁 0.2.20。
- 输入为官方 SSR 示例改写的中文合成 DSL：timeline、comparison、SWOT、hierarchy、list。
- 原始 SSR SVG 直接嵌入 Typst 0.15.1 编译；随后用 `scripts/research/antv_foreignobject_to_text.py` 转换 `foreignObject` 为原生 `<text>`，移除远程字体 stylesheet，指定本地 `SimSun/Source Han Sans`，再次编译。
- 用 pypdf 提取文本，用 PyMuPDF 渲染页面做视觉抽检。

## 3. 结果

| 模板 | 原始 SVG | 原始嵌入 Typst | 后处理后 | 视觉抽检 |
|---|---|---|---|---|
| sequence-timeline-rounded-rect-node | 6.3 KB，7 个 foreignObject | PDF 仅 84 字符；中文标题/标签全部缺失，只剩 5 个 STEP 与 Typst 原生文字 | PDF 305 字符；中文完整 | 通过 |
| compare-binary-horizontal-simple-fold | 11.8 KB | 同 foreignObject 丢失 | 中文完整 | 通过（模板装饰箭头与 PROS/CONS 有轻微重叠） |
| compare-swot | 13.5 KB | 同上 | 中文完整 | 通过 |
| hierarchy-tree-lr-tech-style-capsule-item | 10.8 KB | 同上 | 中文完整 | 通过 |
| list-row-simple-horizontal-arrow | 4.9 KB | 同上 | 文字可提取，但节点/箭头/标签错位重叠 | **失败** |

后处理 SVG 检查：`foreignObject=0`，除 W3C 命名空间外无外部 URL，无 `<script>`、`onload/onclick`。原始 SVG 含 2 条指向 `assets.antv.antgroup.com` 的 Alibaba PuHuiTi XML stylesheet，且 `renderToString` 的字体嵌入依赖网络字体 CSS/woff2。

## 3.1 12 类工程语义扩展

在 5 个初始模板基础上，新增验收节点、工序、质量、安全、重难点象限、劳动力、机械、组织职责等 DSL，共 13 个 DSL、10 个模板、12 类语义样例：

| 语义类 | 模板 | 可视/文本 |
|---|---|---|
| 施工阶段 | sequence-timeline-rounded-rect-node | 通过 |
| 验收移交 | sequence-timeline-rounded-rect-node | 通过 |
| 方案对比 | compare-binary-horizontal-simple-fold | 通过 |
| 风险 SWOT | compare-swot | 通过 |
| WBS 层级 | hierarchy-tree-lr-tech-style-capsule-item | 通过 |
| 组织职责 | hierarchy-mindmap | 通过 |
| 施工工序 | list-column-simple-vertical-arrow | 通过 |
| 质量控制 | list-grid-simple | 通过（模板未绘制卡片，仅文字网格） |
| 安全管理 | list-pyramid-rounded-rect-node | 通过但仅 3 层，desc 不显示 |
| 重难点矩阵 | compare-quadrant-quarter-simple-card | 通过 |
| 劳动力投入 | chart-bar-plain-text | 通过 |
| 机械投入 | chart-bar-plain-text | 通过 |

仍然失败：`list-row-simple-horizontal-arrow` 视觉错位。所有图经 Typst 编译后文字可检索；图册 12 页见 `examples/poc/antv/gallery.typ`。

## 4. 关键兼容性问题

1. **foreignObject 文本**：AntV 的标题与数据标签以 HTML `<span>` 置于 `foreignObject`；Typst 明确警告“image contains foreign object”，只渲染原生 `<text>`（如 STEP 数字），中文内容丢失。这是直接采用 SSR 的硬阻塞。
2. **远程字体**：SSR 输出注入 AntV CDN 的字体样式表；不满足离线要求，并带来外部请求与字体许可问题。
3. **后处理是近似实现**：按字符宽度估算换行与对齐，复杂 flex 布局、富文本、图标字体会丢失；list 模板因此错位。
4. **文本可检索性**：后处理后标题、标签、WBS 节点均可从 PDF 提取；不能假定原始 SVG 文本可检索。
5. **安全**：SSR 源码存在 XML stylesheet 注入和资源嵌入逻辑；生产适配器必须白名单清洗、禁止脚本/事件/外部 URL、检查 viewBox/尺寸/文本/滤镜/裁切。

## 5. 决策

- 采用 **ADR-0009**：AntV 仅作为 `interchange/` 之外的可选信息图后端，通过受控 Node 子进程调用；不进入 Python 核心依赖，不默认安装。
- 强制链路：DSL → SSR → `foreignObject→text` 后处理 → 本地字体 → 外部资源/脚本扫描 → Typst 编译 → PDF 文本与逐页视觉审核。
- 模板必须登记 allowlist；只有通过渲染、文本检索、暗标与视觉检查的模板才能使用。
- 不满足时回退到现有 SVG/CeTZ 绘图，不把信息图标记为可用。

## 6. 未验证

- 长中文、窄版 A4、16:9、黑白暗标、缺字体/图标、非法 DSL、重复渲染与局部重建。
- 浏览器无头后端对比、性能/内存/Token/人工调整次数。
- 200 模板数量、模板语义与工程准确性。
- 与 Typst 五套主题、字体 token 的统一。
- 原始 SVG 离线运行（已确认远程字体依赖）。

## 7. 复现

```bash
cd examples/poc/antv
npm install --ignore-scripts
node render.cjs
cd ../../..
python scripts/research/antv_foreignobject_to_text.py examples/poc/antv/out/raw/timeline.svg examples/poc/antv/svg/timeline.svg
typst compile --root . examples/poc/antv/embed.typ examples/poc/antv/out/embed.pdf
uv run python -c "from pypdf import PdfReader; print(len(PdfReader('examples/poc/antv/out/embed.pdf').pages))"
```

`examples/poc/antv/out/` 为生成物，不入库。上游安装使用 `--ignore-scripts`；未执行其测试或构建脚本。
