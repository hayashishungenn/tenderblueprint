# 上游项目登记表（Phase 0）

- 生成时间（UTC）：2026-12-09T10:24:11+00:00
- 方法：GitHub REST API v2022-11-28：仓库元数据、默认分支最新 commit、递归文件树、README 原文快照；仅只读查询，不执行上游代码。
- 说明：Star、维护时间等为查询时快照；能力结论以 README/文件树及最小实验为证据，未实测项明确标注。

## 汇总

- GitHub 仓库：102 个，其中可达 102 个
- 非 GitHub 条目：6 个
- 建议等级：A=重点复刻工作流/算法，B=候选依赖，C=仅参考，X=核查后不采用。

| 等级 | 数量 |
|---|---|
| A | 23 |
| A/C | 1 |
| B | 22 |
| C | 54 |
| C/B | 2 |

## 2.2 中国标书编制、Agent Skill 与评审项目

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [96syh/biaoshu](https://github.com/96syh/biaoshu) | C | ok |  | 2026-06-19 | MIT | Python | f3a0ac4 | 仅参考 | 原文事实源、响应矩阵、正文生成与合规工作流 |
| [anlaiye/ark-ai-bid-agent](https://github.com/anlaiye/ark-ai-bid-agent) | A | ok | 1 | 2026-08-04 | 无/未知 | TypeScript | 27f271f | 仅参考 | 无许可证是首要阻塞，不能作为代码或文档来源；README 自述为本地 MVP，OCR、Word/Excel 模板无损回填、RBAC、多租户、审计日志、任务队列均 |
| [chichihaixiaojian666/biaoshu-skill](https://github.com/chichihaixiaojian666/biaoshu-skill) | C | ok |  | 2026-08-11 | 无/未知 | Python | 887599c | 仅参考 | 商业标书 API 客户端输入输出契约；不依赖付费 API |
| [cyberdaddyleo/AItoubiao](https://github.com/cyberdaddyleo/AItoubiao) | C | ok | 37 | 2026-10-17 | 无/未知 | Python | 6404a89 | 仅参考 | 企业资质、人员和业绩真实引用、版本回退、交标前体检 |
| [dpaidev/tender-skills](https://github.com/dpaidev/tender-skills) | A | ok |  | 2026-07-10 | MIT |  | 40190e4 | 部分采用 | 只覆盖解析与检查，不包含写作、合稿、排版；无建筑施工专业内容，案例与模板偏政府采购货物/服务；DOCX 追溯只有 body/paragraph/table/bl |
| [FB208/OpenBidKit_Yibiao](https://github.com/FB208/OpenBidKit_Yibiao) | C | ok | 3465 | 2026-12-07 | AGPL-3.0 | JavaScript | 0623283 | 仅参考 | 投标工具箱、图文生成、知识库和检查；需进一步审查 |
| [gechengling/tender-bidding-assistant](https://github.com/gechengling/tender-bidding-assistant) | C | ok | 3 | 2026-05-27 | 无/未知 | Python | 201c366 | 仅参考 | 条款分类、模板、合规预审；政策内容需重查 |
| [Get00/BiaoShu-SKILL](https://github.com/Get00/BiaoShu-SKILL) | A | ok | 233 | 2026-09-24 | Apache-2.0 | Python | 23ec3ae | 仅参考 | 内容生成是模板字符串填充而非模型写作，通用章节还会留下 `{section_i_content}` 占位符，成品容易出现套话和空段；没有废标/资格/签章/格式合 |
| [haoyue-dangkong/bid-workflow-skill2](https://github.com/haoyue-dangkong/bid-workflow-skill2) | A | ok | 29 | 2026-11-13 | NOASSERTION | Python | b171b33 | 仅参考 | 许可证为个人非商业使用许可，明确禁止单位内部使用、经营活动、收费代编标、对外分发/转售/重新授权/打包出售，TenderBlueprint 作为单位/项目工具不 |
| [Hugin-Z/tender-writer](https://github.com/Hugin-Z/tender-writer) | C | ok | 2 | 2026-06-10 | MIT | Python | 487b80a | 仅参考 | 早期版本，核查与 v2 关系 |
| [Hugin-Z/tender-writer-v2](https://github.com/Hugin-Z/tender-writer-v2) | A | ok | 2 | 2026-06-10 | MIT | Python | f72ccff | 部分采用 | README 明确 v2 已停止维护，活跃版本为 tender-writer-v4，本次未核查 v4，README 未说明 v2 与 v4 的具体差异，不能把  |
| [joychin/LingYan-Bid-Agent](https://github.com/joychin/LingYan-Bid-Agent) | A | ok | 13 | 2026-11-25 | MIT | Python | 498caf0 | 部分采用 | 仓库是 Tauri 2 桌面应用加 Python sidecar（FastAPI、DeepAgents/LangGraph、SQLite FTS5），不是可嵌入 |
| [joychin/tender-writing-suite](https://github.com/joychin/tender-writing-suite) | A | ok | 2 | 2026-12-05 | MIT | Python | 4f70f8b | 部分采用 | 全链路以 DOCX/Word 为中心，依赖 python-docx、docxcompose、pypdfium2、Pillow，目录页码实测依赖 LibreOff |
| [niackWang/bid-ai-pro](https://github.com/niackWang/bid-ai-pro) | C | ok | 3 | 2026-07-30 | 无/未知 | Python | 6ff3c95 | 仅参考 | 模板匹配、并行写作与合稿；模板授权需核查 |
| [panviviplus/bid-engine](https://github.com/panviviplus/bid-engine) | C | ok | 9 | 2026-11-04 | NOASSERTION | Go | 766acdd | 仅参考 | 素材库与独立审核入口 |
| [podcctv/Tender-skills](https://github.com/podcctv/Tender-skills) | A | ok | 3 | 2026-09-20 | 无/未知 | Python | fa24dc4 | 部分采用 | 无 LICENSE 文件，GitHub license=null，默认保留全部权利，不能复制其 README/SKILL 文本、脚本或模板；README 未说明 |
| [railwise-cn/tender-master](https://github.com/railwise-cn/tender-master) | A | ok | 16 | 2026-07-24 | MIT | Python | d294415 | 部分采用 | 仓库无 tests/CI；两个样例是监测与测绘项目，README「覆盖范围」明确写“纯施工类的施工组织设计、工程量清单、施工进度需另配施工标流程”，建筑施工技术 |
| [shandianT/bid-dog](https://github.com/shandianT/bid-dog) | C | ok | 10 | 2026-09-24 | NOASSERTION | Python | c1cd44c | 仅参考 | 素材复用、评分点和废标审查、隐私边界 |
| [tiettuo/claude-bid-gen](https://github.com/tiettuo/claude-bid-gen) | A | ok | 14 | 2026-11-02 | MIT | Python | fb16a4f | 部分采用 | 输出链为 Markdown→pandoc→DOCX，页数权威口径依赖 Microsoft Word 导出 PDF（macOS + Word 全自动，其他环境降级 |
| [zeronezer/bidcraft](https://github.com/zeronezer/bidcraft) | A | ok | 101 | 2026-10-09 | Apache-2.0 | Python | fe9fc82 | 部分采用 | 仓库是可运行的 FastAPI、MySQL 8、Vue 3 应用，不是库；PDF 与扫描件解析默认依赖 MinerU 云端 API Token，模型默认阿里云百 |
| [zslzxy/aitoubiaoling-bid-review](https://github.com/zslzxy/aitoubiaoling-bid-review) | A | ok | 8 | 2026-08-23 | MIT | Python | 40e346d | 部分采用 | 文件树无 tests/、无 CI，验证记录为人工样例（macOS、DeepSeek Harness、WorkBuddy），Windows 明确待验证（docs/ |

## 2.3 重名项目与国际招投标项目

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [13653221196/tenderforge](https://github.com/13653221196/tenderforge) | C | ok | 2 | 2026-11-24 | MIT | Python | 77939fc | 仅参考 | 重名仓库，源码和功能待核实 |
| [CopelandBEC/openrfp](https://github.com/CopelandBEC/openrfp) | A | ok | 1 | 2026-11-16 | MIT | TypeScript | 06e8b14 | 部分采用 | 无 tests/、无测试文件，唯一 GitHub workflow 是 purge-stale-guests.yml，不是 CI 测试；权重合计 100 只靠  |
| [GiorgosPanagopoulos/bidpilot](https://github.com/GiorgosPanagopoulos/bidpilot) | C | ok | 11 | 2026-11-29 | MIT | Python | 66272f3 | 仅参考 | 资格规则、差距分析、引用式分节技术方案 |
| [heisenberg-alt/tender-engine](https://github.com/heisenberg-alt/tender-engine) | C | ok | 1 | 2025-08-22 | 无/未知 | Python | 9a67314 | 仅参考 | 重名候选，先核实功能 |
| [MeenalSinha/TenderForge](https://github.com/MeenalSinha/TenderForge) | C | ok |  | 2026-12-03 | 无/未知 | Python | 9b65d50 | 仅参考 | 企业招标情报与方案准备 |
| [shunshun0712/TenderFlow](https://github.com/shunshun0712/TenderFlow) | C | ok | 1 | 2026-07-22 | 无/未知 | HTML | d358bef | 仅参考 | 招投标信息聚合；只借鉴数据归一化 |
| [teja05-45/TenderAI](https://github.com/teja05-45/TenderAI) | C | ok |  | 2026-07-23 | MIT | Python | e82b096 | 仅参考 | 招标元数据、结构化问答、检查清单及时间线 |
| [tender-eval-ai/tender-evaluation-assistant](https://github.com/tender-eval-ai/tender-evaluation-assistant) | A | ok | 2 | 2026-11-01 | AGPL-3.0 | Python | 1ab357e | 仅参考 | AGPL-3.0 与 PyMuPDF/pymupdf-layout 许可限制是首要问题；只读 PDF，Word/DOCX 与其他格式在 decision 000 |
| [Wegenerate-art/autobid-ai](https://github.com/Wegenerate-art/autobid-ai) | C | ok |  | 2026-07-28 | 无/未知 | Python | 5283dd7 | 仅参考 | 确定性资格门槛、任务分层；排除自动提交 |
| [Yash-Annapure/TenderFlow](https://github.com/Yash-Annapure/TenderFlow) | C | ok | 5 | 2026-12-03 | 无/未知 | Python | 9039c66 | 仅参考 | RFP 结构化、知识检索、人工审核与草稿组织 |

## 2.4 Typst、中文排版、演示文稿与跨 Harness

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [agentskills/agentskills](https://github.com/agentskills/agentskills) | A | ok | 28019 | 2026-11-04 | Apache-2.0 | Python | 83021e2 | 采用 | 仓库本身是规范与文档站，不是可安装技能，inventory 的 has_skill_md=false。skills-ref 自述仅用于演示，不是生产级校验器；v |
| [apcamargo/typst-skills](https://github.com/apcamargo/typst-skills) | A | ok | 248 | 2026-09-08 | 无/未知 | Typst | 433372a | 仅参考 | 仓库根目录只有 README.md、typst-author/、touying-author/，无 LICENSE 文件，GitHub API license= |
| [bill-mca/doc-publisher](https://github.com/bill-mca/doc-publisher) | C | ok |  | 2026-07-02 | 无/未知 | Python | 342ce1d | 仅参考 | 内容与输出分离候选 |
| [ChanMeng666/typst-claude-skill](https://github.com/ChanMeng666/typst-claude-skill) | C | ok | 16 | 2026-11-06 | MIT | Python | 650962d | 仅参考 | 通用模板与技能组织 |
| [Gakusyun/typst-author-chinese](https://github.com/Gakusyun/typst-author-chinese) | A | ok | 10 | 2026-12-08 | 无/未知 | JavaScript | 9c4278f | 部分采用 | 仓库无 LICENSE 文件，GitHub API license=null；仅 .claude-plugin/plugin.json 写有 `"license |
| [jinhao-huang/SimplePaper](https://github.com/jinhao-huang/SimplePaper) | C | ok | 185 | 2025-04-16 | MIT | Typst | 2e72c65 | 仅参考 | 中文长篇排版候选 |
| [johannesbrandenburger/typst-mcp](https://github.com/johannesbrandenburger/typst-mcp) | C | ok | 188 | 2026-04-18 | MIT | Python | c9a1d89 | 仅参考 | 可选 MCP 适配参考 |
| [lucifer1004/claude-skill-typst](https://github.com/lucifer1004/claude-skill-typst) | C | ok | 146 | 2026-12-07 | MIT | Python | 59c0442 | 仅参考 | Typst 语言及包开发规则 |
| [Myriad-Dreamin/tinymist](https://github.com/Myriad-Dreamin/tinymist) | B | ok | 3706 | 2026-12-07 | Apache-2.0 | Rust | 3cc9f39 | 候选依赖，待最小实验 | 开发期 LSP、实时预览、诊断；非运行必需 |
| [Noi1r/typst-slide](https://github.com/Noi1r/typst-slide) | C | ok | 1 | 2026-04-02 | MIT |  | f732333 | 仅参考 | 信息密度、公式和多图版面设计 |
| [polylux-typ/polylux](https://github.com/polylux-typ/polylux) | C | ok | 1621 | 2026-02-28 | MIT | Typst | 9a56506 | 仅参考 | 演示页面布局替代方案 |
| [qjcg/awesome-typst](https://github.com/qjcg/awesome-typst) | C | ok | 3632 | 2026-08-07 | CC0-1.0 | Emacs Lisp | 05d3aba | 仅参考 | 资源发现 |
| [rendercv/rendercv](https://github.com/rendercv/rendercv) | A | ok | 18104 | 2026-12-08 | MIT | Python | 43d4299 | 部分采用 | 领域仅限简历，没有工程业绩、证书有效期、岗位资格、人员投入时间、暗标脱敏、企业资质等字段；README 未说明施工或投标场景，也没有评分/证据链。依赖 Pyth |
| [statzhero/typst-skill](https://github.com/statzhero/typst-skill) | A | ok | 17 | 2026-11-20 | CC-BY-4.0 |  | 6128ba2 | 部分采用 | 仓库仅 9 个文件、约 27 KB，无 tests、examples、assets、CI；没有模板文件。Step 3 依赖 Context7（外部 MCP 服务 |
| [statzhero/typst-touying-skill](https://github.com/statzhero/typst-touying-skill) | A | ok | 1 | 2026-04-30 | 无/未知 |  | 007ecf5 | 部分采用 | 仓库只有 README.md 与 SKILL.md 两个文件，约 6 KB；无 tests、examples、模板文件、CI。无 LICENSE 文件，只有 R |
| [TeXlyre/texlyre](https://github.com/TeXlyre/texlyre) | C | ok | 1039 | 2026-12-08 | AGPL-3.0 | TypeScript | 323467e | 仅参考 | 可选编辑体验参考 |
| [touying-typ/seaslides](https://github.com/touying-typ/seaslides) | A | ok | 58 | 2026-08-09 | MIT | Typst | dcde5bf | 部分采用 | README 明确 SeaSlides 基于 PPT Master 开发，Taskbook 要求排除 PPT Master 及其 SVG→PPTX→PDF 生产 |
| [touying-typ/touying](https://github.com/touying-typ/touying) | B | ok | 2486 | 2026-12-01 | MIT | Typst | 2d02e81 | 候选依赖，待最小实验 | 固定页面排版、图表及主题 |
| [typst-cn/awesome-typst-cn](https://github.com/typst-cn/awesome-typst-cn) | C | ok | 603 | 2023-10-07 | 无/未知 | Shell | 615a125 | 仅参考 | 中文资源发现 |
| [typst/packages](https://github.com/typst/packages) | C | ok | 1055 | 2026-12-09 | Apache-2.0 | Rust | 71e8d51 | 仅参考 | 包分发、版本固定、可复现构建 |
| [typst/templates](https://github.com/typst/templates) | C | ok | 437 | 2026-03-20 | MIT-0 | Typst | 71b01c6 | 仅参考 | 文档模板候选 |
| [typst/typst](https://github.com/typst/typst) | B | ok | 57873 | 2026-12-08 | Apache-2.0 | Rust | 6415fd7 | 候选依赖，待最小实验 | 核心编译、查询、字体、布局及 PDF 输出 |
| [YDX-2147483647/best-of-typst](https://github.com/YDX-2147483647/best-of-typst) | C | ok | 135 | 2026-12-08 | CC-BY-SA-4.0 | Typst | 855e764 | 仅参考 | 候选库发现 |
| [YeyouminTian/tongji-thesis-typst](https://github.com/YeyouminTian/tongji-thesis-typst) | C | ok | 5 | 2026-12-07 | 无/未知 | Typst | 94945d1 | 仅参考 | 长篇中文文档、图表编号候选 |

## 2.5 工程绘图、CAD、工期及资源计算

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [bardsoftware/ganttproject](https://github.com/bardsoftware/ganttproject) | C | ok | 1132 | 2026-12-08 | GPL-3.0 | Java | bc9be0c | 仅参考 | 工程计划交互、数据格式、关键路径参考 |
| [bbl-dres/plan-extract](https://github.com/bbl-dres/plan-extract) | C | ok | 3 | 2026-10-20 | MIT | Python | abe932c | 仅参考 | 图纸解析、CAD/PDF、几何技术路线 |
| [cetz-package/cetz](https://github.com/cetz-package/cetz) | B | ok | 1891 | 2026-11-28 | LGPL-3.0 | Typst | 83c0015 | 候选依赖，待最小实验 | 工程矢量图、坐标与标注 |
| [constructelligence-lab/open-source-construction-tools](https://github.com/constructelligence-lab/open-source-construction-tools) | C | ok | 20 | 2026-12-07 | CC-BY-4.0 | Python | 10cd9d0 | 仅参考 | 建筑开源软件目录 |
| [fletcher-package/fletcher](https://github.com/fletcher-package/fletcher) | B | ok | 1171 | 2026-11-17 | MIT | Typst | 3441fa2 | 候选依赖，待最小实验 | 组织架构、工序流程、网络图 |
| [google/or-tools](https://github.com/google/or-tools) | B | ok | 14530 | 2026-12-08 | Apache-2.0 | C++ | 6b4900e | 候选依赖，待最小实验 | 有限资源约束、可行性及优化 |
| [IfcOpenShell/IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) | B | ok | 3035 | 2026-12-09 | LGPL-3.0 | C++ | 91a8f8e | 候选依赖，待最小实验 | 可选 IFC/BIM 构件读取 |
| [Kentucky-ai/opentakeoff](https://github.com/Kentucky-ai/opentakeoff) | A/C | ok | 1084 | 2026-12-09 | NOASSERTION | Python | 308e592 | 仅参考 | AGPL-3.0-only 与第三方组件许可是首要限制；代码与 FastAPI 应用强耦合（calibration.py 直接抛 HTTPException，测 |
| [lhideki/project-scheduler](https://github.com/lhideki/project-scheduler) | C | ok | 4 | 2026-10-23 | MIT | JavaScript | db1b400 | 仅参考 | 本地 WBS、资源平衡、基线和计划比较 |
| [lilaq-project/lilaq](https://github.com/lilaq-project/lilaq) | B | ok | 893 | 2026-12-04 | MIT | Typst | f9eb34e | 候选依赖，待最小实验 | 劳动力直方图、曲线、统计图 |
| [mermaid-js/mermaid](https://github.com/mermaid-js/mermaid) | C/B | ok | 91396 | 2026-12-09 | MIT | TypeScript | 7ad5098 | 仅参考或备选 | 备选关系图渲染 |
| [MNSBaanu/OpenPlan](https://github.com/MNSBaanu/OpenPlan) | C | ok | 4 | 2026-12-08 | MIT | TypeScript | d3e7edc | 仅参考 | WBS、CPM、资源数据与 SVG 图表 |
| [mozman/ezdxf](https://github.com/mozman/ezdxf) | B | ok | 1572 | 2026-12-09 | MIT | Python | c5b7338 | 候选依赖，待最小实验 | DXF 几何及图层读取 |
| [OpenAEC-Foundation/open-planner-studio](https://github.com/OpenAEC-Foundation/open-planner-studio) | A | ok | 109 | 2026-12-09 | LGPL-3.0 | TypeScript | 662da06 | 仅参考 | LGPL-3.0-or-later 且仓库含 LICENSE.GPL；核心为 TypeScript 与 Tauri 应用，package.json privat |
| [opf/openproject](https://github.com/opf/openproject) | C | ok | 18112 | 2026-12-09 | GPL-3.0 | Ruby | 7ffc685 | 仅参考 | 工作包与计划管理（原 OpenProject/openproject 已迁移） |
| [shapely/shapely](https://github.com/shapely/shapely) | B | ok | 4569 | 2026-12-06 | BSD-3-Clause | Python | ba031f9 | 候选依赖，待最小实验 | 边界、交叠、缓冲区、空间关系计算 |
| [statzhero/typst-cetz-skill](https://github.com/statzhero/typst-cetz-skill) | A | ok | 2 | 2026-04-30 | 无/未知 |  | 17e5068 | 部分采用 | 仓库只有 README.md 与 SKILL.md 两个文件，约 6 KB；无 tests、examples、模板、CI。无 LICENSE 文件，只有 REA |
| [taskjuggler/TaskJuggler](https://github.com/taskjuggler/TaskJuggler) | C | ok | 827 | 2025-07-28 | GPL-2.0 | Ruby | 3b36c79 | 仅参考 | 文本驱动资源计划参考 |

## 2.5.1 

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [antvis/Infographic](https://github.com/antvis/Infographic) | B | ok | 7239 | 2026-12-02 | MIT | TypeScript | 5e45689 | 部分采用（带条件） | 原生 SSR SVG 依赖 foreignObject，Typst 直接嵌入丢失标题与数据标签；不后处理不可用; 原生 SVG 依赖 AntV CDN 字体样式 |
| [fxss5201/slidev-addon-infographic](https://github.com/fxss5201/slidev-addon-infographic) | C | ok | 11 | 2026-01-23 | 无/未知 | Vue | 27eb2c2 | 仅参考 | 信息图与页面布局集成参考 |
| [HellowVirgil/dsh-antv-infographic](https://github.com/HellowVirgil/dsh-antv-infographic) | C | ok | 2 | 2026-08-21 | MIT | TypeScript | 772040f | 仅参考 | DeepSeek Harness 信息图预览/导出参考 |
| [lyw405/infographic-cli](https://github.com/lyw405/infographic-cli) | C/B | ok | 21 | 2026-01-21 | MIT | TypeScript | d69b34d | 仅参考或备选 | 本地 CLI 到 SVG 参考 |
| [TyCoding/langchat-slides](https://github.com/TyCoding/langchat-slides) | C | ok | 219 | 2026-01-15 | Apache-2.0 | Vue | d0ea0bc | 仅参考 | 信息图在固定页面/幻灯片的组合参考 |

## 2.6 文档解析、结构化与质量检查

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [docling-project/docling](https://github.com/docling-project/docling) | B | ok | 71700 | 2026-12-09 | MIT | Python | 6967150 | 候选依赖，待最小实验 | 文档结构解析、表格与来源保留 |
| [jgm/pandoc](https://github.com/jgm/pandoc) | B | ok | 47303 | 2026-12-09 | GPL-2.0 | Haskell | b8189b2 | 候选依赖，待最小实验 | 历史文档读取、Markdown/Typst 内容迁移 |
| [jsvine/pdfplumber](https://github.com/jsvine/pdfplumber) | B | ok | 10958 | 2026-11-21 | MIT | Python | af4c1b1 | 候选依赖，待最小实验 | PDF 文本和表格提取备选 |
| [mozilla/pdf.js](https://github.com/mozilla/pdf.js) | C | ok | 54262 | 2026-12-08 | Apache-2.0 | JavaScript | c1e4e22 | 仅参考 | 补充核查：PDF 渲染与文本层参考 |
| [opendatalab/MinerU](https://github.com/opendatalab/MinerU) | B | ok | 84927 | 2026-12-09 | NOASSERTION | Python | 962c3eb | 候选依赖，待最小实验 | 扫描与复杂 PDF 解析候选 |
| [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | B | ok | 94070 | 2026-12-03 | Apache-2.0 | Python | 5cf9233 | 候选依赖，待最小实验 | 中文 OCR 与版面识别候选 |
| [py-pdf/pypdf](https://github.com/py-pdf/pypdf) | B | ok | 10334 | 2026-12-09 | NOASSERTION | Python | 327d953 | 候选依赖，待最小实验 | PDF 结构及元数据检查备选 |
| [pymupdf/PyMuPDF](https://github.com/pymupdf/PyMuPDF) | B | ok | 11275 | 2026-12-09 | AGPL-3.0 | Python | 275f9f7 | 候选依赖，待最小实验 | PDF 坐标级文本、图像、渲染、字体及元数据 |
| [python-openxml/python-docx](https://github.com/python-openxml/python-docx) | B | ok | 5785 | 2026-08-01 | MIT | Python | e454546 | 候选依赖，待最小实验 | 读取历史 Word 文档 |
| [qpdf/qpdf](https://github.com/qpdf/qpdf) | B | ok | 5648 | 2026-12-05 | Apache-2.0 | C++ | ef1d5e7 | 候选依赖，待最小实验 | PDF 结构校验与可选无损处理 |
| [scanny/python-pptx](https://github.com/scanny/python-pptx) | B | ok | 3605 | 2024-08-07 | MIT | Python | 278b47b | 候选依赖，待最小实验 | 读取历史 PPTX 页面和素材 |
| [tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) | C | ok | 77841 | 2026-12-09 | Apache-2.0 | C++ | e073444 | 仅参考 | 补充核查：OCR 备选 |
| [veraPDF/veraPDF-library](https://github.com/veraPDF/veraPDF-library) | B | ok | 354 | 2026-12-06 | GPL-3.0 | Java | 95be963 | 候选依赖，待最小实验 | PDF/A 验证候选 |

## 2.7 

| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| [46387278/BidFlow-OSS](https://github.com/46387278/BidFlow-OSS) | C | ok | 1 | 2026-11-30 | Apache-2.0 | Python | 93c3467 | 仅参考 | 补充检索：纯 Python 标准库的招投标工作台 |
| [guangshu100/BidMaster-Pro](https://github.com/guangshu100/BidMaster-Pro) | C | ok | 499 | 2026-09-03 | AGPL-3.0 | Python | cc89d90 | 仅参考 | 补充检索：全流程招投标 Agent，AGPL 仅参考架构 |
| [hanbon-labs/wenbiao](https://github.com/hanbon-labs/wenbiao) | C | ok | 5 | 2026-09-10 | MIT |  | c4c833e | 仅参考 | 补充检索：评分点拆解与分章草稿工作流 |
| [hjbjltnc/word-format-checker](https://github.com/hjbjltnc/word-format-checker) | C | ok | 12 | 2026-03-11 | 无/未知 | Python | dca0357 | 仅参考 | 补充检索：暗标/技术标 Word 格式检查规则 |
| [Jkcode8/toubiao-assistant](https://github.com/Jkcode8/toubiao-assistant) | C | ok |  | 2026-11-09 | MIT | Python | b8c826d | 仅参考 | 补充检索：技术标编制 Agent Skill |
| [Kitty04031994/bid-writing-skill](https://github.com/Kitty04031994/bid-writing-skill) | C | ok | 5 | 2026-07-11 | MIT |  | 9eb458c | 仅参考 | 补充检索：evidence-based technical bid writing skill |
| [longsky21/dsh-bidding](https://github.com/longsky21/dsh-bidding) | C | ok | 3 | 2026-09-18 | MIT | JavaScript | 79fdeb8 | 仅参考 | 补充检索：行业无关投标文件工作台 |
| [Maxbase91/procurement-skills](https://github.com/Maxbase91/procurement-skills) | C | ok | 6 | 2026-11-02 | MIT | Shell | 84685a6 | 仅参考 | 补充检索：采购合同红线等 Agent Skills |
| [NeoMei/SuperWriter](https://github.com/NeoMei/SuperWriter) | C | ok | 2 | 2026-09-19 | 无/未知 | Python | f279b87 | 仅参考 | 补充检索：multi-host technical bid writing skill |
| [pjagielski/tenderkit](https://github.com/pjagielski/tenderkit) | C | ok | 2 | 2026-11-25 | Apache-2.0 | Python | ab63d8d | 仅参考 | 重名核查：波兰公共采购公告与 MCP 工具 |
| [xinsuifan-web/Tender-Assistant-V2.5](https://github.com/xinsuifan-web/Tender-Assistant-V2.5) | C | ok | 86 | 2026-09-01 | 无/未知 | TypeScript | 32965eb | 仅参考 | 补充检索：招标与投标文档 Agent 原型 |

## 非 GitHub 条目

| 项目 | 平台 | 建议 | 采用结论 | 说明 |
|---|---|---|---|---|
| [Timeliney](https://typst.app/universe/package/timeliney/) | typst-universe | B | 候选依赖，待最小实验 | 甘特图渲染；不负责真实进度计算 |
| [Graphviz](https://gitlab.com/graphviz/graphviz) | gitlab | C/B | 仅参考或备选 | 复杂网络图布局备选 |
| [openpyxl](https://foss.heptapod.net/openpyxl/openpyxl) | heptapod | B | 候选依赖，待最小实验 | 工程量清单和人员计划表读取及内部 XLSX 报告 |
| [Typst Universe: biz-report](https://typst.app/universe/package/biz-report/) | typst-universe | C | 仅参考 | 候选模板 |
| [Typst Universe: basic-report](https://typst.app/universe/package/basic-report/) | typst-universe | C | 仅参考 | 候选模板 |
| [Typst Universe: gbt9704-gongwen](https://typst.app/universe/package/gbt9704-gongwen/) | typst-universe | C | 仅参考 | 中文公文格式候选 |

## 数据说明

- 原始 JSON：`docs/research/upstream-inventory.json`；README 快照位于 `.research-cache/`（不入库）。
- 人工核查结论：`docs/research/assessments.json`，按仓库名合并。
- 未访问或已删除仓库保留在登记表并标注状态，不静默移除。
- 公开 README 的能力描述不等于独立实测结果；依赖采用以 PoC 报告为准。
