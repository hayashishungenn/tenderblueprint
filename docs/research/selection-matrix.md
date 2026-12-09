# 技术选型矩阵（Phase 0）

- 生成日期：2026-12-09
- 证据来源：`docs/research/upstream-inventory.json`（102 个 GitHub 仓库 + 6 个非 GitHub 条目）、`docs/research/assessments.json`（25 个仓库/项目深度核查）、`docs/research/tool-inventory.json`（221 个工具候选）、`docs/research/format-capability-matrix.json`（103 种格式）、`docs/research/poc-report.md`
- 验证等级：**PoC 实测** > **README/SKILL/源码树核查** > **仅元数据**。未实测的能力不得写成已支持。

## 1. 核心运行时

| 领域 | 选型 | 版本 | 许可证 | 验证等级 | 结论 |
|---|---|---|---|---|---|
| Agent Skill 规范 | agentskills/agentskills 规范 | 规范 + skills-ref 0.1.0 | Apache-2.0；文档 CC-BY-4.0 | README/规范核查 | 采用规范；不引入其校验器为运行时依赖 |
| 实现语言 | Python | 3.14.3（要求 >=3.11） | PSF | 本机 58 项测试通过 | 采用 |
| PDF 生成 | Typst CLI | 0.15.1 | Apache-2.0 | 两种模式编译验证 | 采用，版本固定 |
| 中文排版规则 | 自研模板；参考 typst-author-chinese 公开规则 | — | 参考仓库无 LICENSE | 8 页中文样例编译 | 采用自研实现，不复制无许可代码 |
| 数据校验 | jsonschema | 4.26.0 | MIT | 15 个 schema、9 项测试 | 采用 |
| 几何计算 | Shapely | 2.2.0 | BSD-3-Clause | 7 项测试 | 采用为 `geometry` 可选依赖 |
| PDF 结构检查 | pypdf | 7.3.1 | BSD-3-Clause | PoC 页数/尺寸/元数据检查 | 采用为 `pdf` 可选依赖 |
| PDF 渲染/字体检查 | PyMuPDF | 2.2（仅开发机） | AGPL-3.0；2.x 附带 pymupdf-layout（PolyForm Noncommercial） | PoC 验证脚本使用 | 不进入默认依赖；分发前必须重新评估许可 |
| 测试 | pytest | 9.2.0 | MIT | 58 项通过 | 采用 |

## 2. 排版与图形

| 领域 | 选型 | 许可证 | 验证等级 | 结论 |
|---|---|---|---|---|
| 文字型标书 | Typst 原生连续排版 | Apache-2.0 | 8 页 PoC，跨页表头、目录、中文、图片 | 采用 |
| 图片型标书 | Typst 固定页面（16:9） | Apache-2.0 | 6 页 PoC，KPI/图文/流程/进度/组织 | 采用；Phase 6 扩展到 30 种版式 |
| 演示框架 | Touying | MIT | README 核查 | 备选；原生布局足够时不引入动画依赖 |
| 页面规划流程 | SeaSlides | MIT | README/SKILL 核查 | 部分采用其 Typst 原生逐页规划与评审流程；排除 PPT Master、HTML/PPTX 导出、图像生成分支 |
| 工程矢量图 | CeTZ | LGPL-3.0 | PoC 实测（施工平面/系统原理） | 采用为工程精确图基础；保留许可声明 |
| 流程图/组织图 | Fletcher | MIT | 元数据 | 备选；Phase 4 评估 |
| 统计图 | Lilaq | 未确认（待核查 LICENSE 文件） | 元数据 | 备选；采用前补充许可核实 |
| 甘特图 | Timeliney | 未确认（Typst Universe） | 元数据 | 备选；不作为进度计算依据 |
| 图表渲染备选 | Mermaid / Graphviz | MIT / EPL 等（待逐项核实） | 元数据 | 仅在有明确需求时引入 |

## 3. 工程计算与评审

| 领域 | 选型 | 许可证 | 验证等级 | 结论 |
|---|---|---|---|---|
| CPM | 自研整数工作日内核 | 本项目 MIT | 15 项测试，FS/SS/FF/SF、循环检测、时差 | 采用；Phase 3 扩展日历/资源 |
| CPM 测试思路 | Open Planner Studio | LGPL-3.0-or-later | README/源码树核查（573 手算用例） | 仅参考测试方法，不复制代码 |
| 模拟评分 | 自研汇总引擎 | 本项目 MIT | 13 项测试，封顶/互斥/未知/总分不一致 | 采用 |
| 评分量表参考 | openrfp | MIT | README/源码树核查 | 部分采用字段设计；不复制代码 |
| 评审证据协议 | tender-evaluation-assistant | AGPL-3.0 | 深度核查 | 仅参考页码级引用与核验协议，不复制代码 |
| 资格硬门槛 | ark-ai-bid-agent / Wegenerate autobid-ai | 无 LICENSE / 待核查 | README 核查 | 仅参考三态与硬门槛思路 |
| 文档解析 | docling / pdfplumber / python-docx / openpyxl | MIT / MIT / MIT / MIT | 元数据 | Phase 2 按格式补齐并固定版本 |
| 扫描件 OCR | MinerU / PaddleOCR | 待核实 / Apache-2.0 | 元数据 | Phase 2 评估本地模式与许可 |
| 优化求解 | OR-Tools | Apache-2.0 | 元数据 | Phase 3 可选，不进入核心依赖 |

## 4. 明确不采用

| 项目/方案 | 原因 |
|---|---|
| PPT Master 及其 SVG→PPTX→PDF 链路 | 任务书明确排除 |
| 生成 DOCX/PPTX 作为必经环节 | 版式不可控，违背直接 Typst 出 PDF 的要求 |
| tender-evaluation-assistant 代码 | AGPL-3.0，且依赖 PyMuPDF AGPL / pymupdf-layout PolyForm |
| opentakeoff 代码 | AGPL-3.0-only，与 FastAPI 应用强耦合，英制单位 |
| Open Planner Studio 代码 | LGPL，TypeScript/私有应用，不适合作 Python 依赖 |
| Gakusyun/typst-author-chinese、apcamargo/typst-skills 代码或模板 | 无 LICENSE，默认版权保留 |
| Get00/BiaoShu-SKILL、haoyue-dangkong/bid-workflow-skill2 模板 | 许可证冲突/个人非商业限制，且内容生成质量与合规检查不足 |
| 自动报价、自动报名、自动投标、相似度规避 | 任务书范围外 |

## 5. 多格式工程文件（v4.0+，按需）

| 层级 | 格式/能力 | 决策 | 当前状态 |
|---|---|---|---|
| P0 核心 | PDF/Typst、SVG、CSV、XLSX 数据交换 | 采用/规划 | PDF/SVG PoC；CSV/XLSX 未实现 |
| P1 可选输出 | DOCX、PPTX、DXF、MSPDI XML、XER | Phase 11 按需实现 | 未实现，未验证 |
| P2 商业/平台 | MPP、DWG 及 Microsoft Project/AutoCAD/P6 集成 | 需授权与目标环境 | 未安装、未验证 |
| 扩展 | ODF、HTML、IFC、STEP | 按实际交换需求评估 | 未实现 |

- 每个格式按 read/create/edit/convert/render/validate 六类能力独立登记，详见 `docs/research/format-capability-matrix.md`。
- 仅转换得到的文件不得宣称原生读写；未实现能力不得写入用户文档。
- 决策依据：`docs/adr/0007-multi-format-adapters.md`。

## 6. 三维与模型协同（v4.0+，可选）

| 层级 | 能力 | 决策 | 当前状态 |
|---|---|---|---|
| P1 开放链路 | IFC 语义读取、坐标/属性、空间分析、可复现渲染 | Phase 13 可选 | 未实现；Schema 已定义 |
| P2 商业软件 | Revit/SketchUp/3ds Max/Navisworks/AutoCAD 等 | 仅授权环境验证 | 未安装、未验证 |
| 扩展 | 点云、工业格式、4D/5D、动画 | 按工程价值评估 | 未实现 |

- 二维主线不依赖三维软件；概念模型不得冒充深化设计；动画不得替代专业计算。
- 决策依据：`docs/adr/0008-3d-modeling-optional.md`；数据契约见 `skills/tenderblueprint/references/spatial-modeling.md`。
- 全量候选见 `docs/research/tool-inventory.md`（214 项）。


## 7. 声明式信息图（v4.1）

| 候选 | 许可证 | 验证状态 | 结论 |
|---|---|---|---|
| AntV Infographic 0.2.20 | MIT | 13 DSL/10 模板；后处理后 9/10 可视通过；12 类语义样例 | 条件采用为可选后端；原生 SVG 不兼容 Typst，必须后处理与本地字体 |
| AntV 官方 Skills / 文档 / 模板画廊 | MIT / 文档 | README/源码核查 | 参考 DSL、模板选择与结构设计；不整体载入 |
| lyw405/infographic-cli | 未核实 | 元数据 | 待评估 |
| langchat-slides / dsh-antv-infographic / slidev-addon | 未核实 | 元数据 | 仅参考组合方式，不作为依赖 |
| 手写 SVG / CeTZ | 许可明确 | 已有 PoC | 回退路径；精确几何与标注优先 |

证据：`docs/research/antv-infographic.md`；决策：`docs/adr/0009-antv-infographic.md`。
