# 开发状态

2026-12-25 · [V6.0 资源复核](audit/safety-v6-resources.md)补充地区挠度、地基折减、单排架风压、竖向荷载限值及滑面试算。原 77 个型钢差异字段中 52 个修正后同值，剩余 25 个保留来源差异。18 项有局部依据，同版逐式核验待办。

2026-12-25 · [V6.0 静态核对](audit/safety-v6-static.md)从随包资料核对脚手架、模板、边坡和冬施的 13 项局部规则。198 条参数对照仅覆盖 27 项，型钢 77 条数值差异待核。287 项仍缺同版实测。

2026-12-25 · [V6.0 第二批验收](audit/safety-v6-expansion.md)新增 140 个试算或出图入口、12 个本地登记入口。三类滑面使用显式方法，旧输入保留阻断。空间稳定、支护整体作用、专用节点、材料设计和同版实测待核。

2026-12-25 · [施工安全 V6.0 书图试算](audit/safety-v6-bundle.md)已接入 `calc --catalog-id`。保留 135 项合成试算与 152 项未接入整包的区别。缺少同版工程实测，地区配置、完整传力、坑底稳定、井间干扰和工程签认仍待核。

2026-12-16 · S107 四仓融合主路径接入与联测合成基线完成（s107-fusion-acceptance 支，待双审）。新增 `scripts/e2e/s107_fusion_acceptance.py`、`tests/test_s107_fusion_acceptance.py`（5 例）、`examples/s107-fusion-baseline/`：经正常入口生成 A4 与 16:9 同源草稿，补遗两阶段（prepare 冻结→approve 更新→矩阵哈希失效→块重链）、章序页码对齐、承诺新值（150 日历天）双模式同源且旧值不残留、材料过期/串企业/缺件判定、身份泄漏注入定位且原件不变、检索误召回显式计数逐项留痕。临时整合树合入 S103–S106 后四支真实调用通过（S105 目录 4 节点无悬空、S104 组装交叉判定、S103 写后校验拦截覆盖缺失、S106 扩展评测阈值显式失败）；本支基线环境四支未合入时显式跟踪不可用，不冒充通过。真实项目/专家签认/逐页视觉审核未做（见任务书 `docs/requirements/2026-12-16-s103-s107-tender-integration.md` S107 节）。

2026-12-15 · [S86–S95 基坑专项任务书](requirements/2026-12-15-s86-s95-excavation-taskbook.md) 集成完成（s86-pit-integration 提交 4215294）。S86 契约、S87–S88 support 九项、S89–S90 ground 十二项、S91–S92 water 十一项、S93 筛选、S94 索引全部双复核合入并登记（168 计算器、safety 71、taxonomy 双向对称、危大 excavation 路由扩展至 pit 全项）；仓外 wheel 安装验证 168 注册通过。弹性地基梁内力求解、三维渗流与耦合沉降仍阻断，规范条文逐条核原文、浅弧专项与真实样本待核（见任务书第 9 节）。

2026-12-15 · [S56 技能文件结构分层与代码加固](audit/2026-12-15-skill-structure-cleanup-delivery.md) 完成。统一 `_runtime.py` 消除 CWD 劫持与 uv tool 必败（退出码 2 + 结构化 JSON）；`install.py` 升级清理旧清单残留与深层空目录递归回收；`resources.py`/`capability.py`/`drills.py` 加固；references 四域分层（core 6/engineering 8/authoring 8/disciplines 4），新增工程计算权威手册，26 手册零孤儿；wheel 核验三数据文件入包且无 `.pyc`；本机技能副本 --force 同步。

2026-12-13 · [S33–S48 复审修复](audit/2026-12-13-s33-s48-fixes.md) 本轮 R01–R15 完成。1747 项分组回归，1731 通过、16 跳过、0 失败。仓外安装另跑 2 项均通过。其余跳过涉及符号链接权限、真实 OCR、商业格式环境与样本、长篇压力条件。旧待审补遗须驳回重备，旧组稿须重建并签认。OCR 维持暂停。

2026-12-13 · [S37–S41](full-ocr.md) 四根各 5 页试跑，19 页待审、1 页隔离，已续跑全量。新增五组 15 份 PDF 共 119 页。全量结果、留验、分区重识别和审核入库待办。 第 73 页触发 Ollama 重复生成上限，改为单页隔离，其他服务异常仍停机。

2026-12-13 · [S33–S36 私有方案草稿](private-drafts.md) 完成屋面单章和 11 专项合集试编。11 张卡共 13 处来源，六份 PDF 均查得相应标题和正文。40 个项目字段待核。模拟要求仅用于试编。OCR 长提示 17/32 页、短提示 4/28 页有标记，留验稿和人工审核待补。

2026-12-13 · [全仓审查整改](audit/2026-12-13-repository-remediation.md) 已合入 main。13 个模块分支和整合分支完成 49 项修复。db33684 本机回归 1357 项通过、13 项跳过、0 失败。旧方法卡包缺图号定位字段时需从原卡重建。

2026-12-13 · [S28–S32 建筑书籍 OCR 与私有施工知识蒸馏](requirements/2026-12-12-book-ocr-distillation-taskbook.md) 已执行：S28 四根清册 42 件/18,822 页与页路由完成，S29 本地 Ollama OCR 4/4 调试页成功，S30 合成方法卡与 S31 双模式调用完成，S32 K01–K08 运行器与报告完成；K01/K04/K07/K08 passed，K02/K03/K05/K06 待真实 OCR/人工对照/盲验/视觉签认。仅书籍范围开放识别，招标补遗和评分表 OCR 继续冻结。

2026-12-13 · [Phase 11–15](requirements/tenderblueprint-taskbook.md) 开放格式与商业格式适配已执行：DOCX/PPTX/DXF 原生输出、MPP 只读、DWG→DXF、IFC/STEP、BIM 协同、点云与商业探针均已实现可选切片；目标软件打开、MPP/DWG 写回、真实 IFC/DWG/点云样本仍未验证。第三方复用见 `docs/third-party.md`。

2026-12-12 · [历史标书蒸馏执行细则](requirements/2026-12-12-private-content-distillation-taskbook.md) 已编制，列出 8 个 GitHub 固定版本、4 个试点和 42 个首批目标。S22a–S27 已合并：守卫与结构提取、四试点与文字型样稿、16:9 图册、自足内容包与组件手册、通用按标组稿入口、断源盲验与修订冲突验收。S27 H 三项人工签认仍待办。第三方项目仅静态核查。

2026-12-12 · [S22–S27 Typst 双模式框架](requirements/2026-12-12-construction-plans-taskbook.md) 已调整任务范围。默认编制流程加入按招标要求融合历史原文。当前已具备结构定位、模块蒸馏、四试点、双模式样稿、图册编排、自足内容包与按标组稿；断源盲验仍待 S27。927 份 DOCX 初筛用于选题，PPTX 与图表型 PDF 版式仍需实测。

- 更新时间：2026-12-13
- 当前版本：0.1.0
- 正式任务书：`docs/requirements/tenderblueprint-taskbook.md`（v4.1）；v2.0/v3.0/v4.0 存档于 `docs/requirements/archive/`
- 测试：`uv run --all-extras pytest -o addopts="" -q` → 1194 passed, 13 skipped（S27 合并后实测，pytest 336.07s；13 项为 Windows 符号链接权限与真实 OCR 标记；下文 Phase 表内 500/3、778/8、812/8、891/8、909/8、939/9、957/9、1181/13 等为各阶段历史快照）

## 阶段进度

| Phase | 状态 | 已完成 | 未完成/限制 |
|---|---|---|---|
| 0 上游与全量工具调研、PoC | 完成（受控范围） | 102 个 GitHub 仓库 + 6 个外部条目登记；25 个项目深度核查；221 个工具/API 候选与 103 种格式能力矩阵；9 份 ADR；AntV 信息图 5 模板 PoC；选型矩阵；许可证；Typst/CPM/几何/评分 PoC | 商业软件/封闭格式未安装、未实测；B 级依赖未逐个做最小实验；未执行上游代码 |
| 1 Skill、CLI、状态与 Schema | 完成核心 | 主 SKILL.md + 8 份 references；CLI `doctor/init/ingest/analyze/status/validate`；项目状态、原子写入、任务锁；`init` 生成 `data/samples/` 合成登记样例（T18，ADR-0032）；33 个 JSON Schema（含模型/协同/信息图资产）；引用完整性校验；核心测试 | 通用安装/卸载脚本已实现；原生 Harness 路径与完整项目模板未实测 |
| 2 资料解析与招标要求 | 进行中 | 输入索引与 SHA-256；PDF 文本层逐页提取（扫描/混合/加密登记）；DOCX/PPTX/XLSX/DXF/TXT 基础读取；可选 Tesseract OCR（`--ocr`）；`req-import` 校验 Agent 候选并生成证据/冲突；页码索引、配置与响应矩阵严格解析及哈希绑定，`bid_mode` 强制（`unknowns` 仅 `image_unscanned` 豁免）；T09 补遗校验与追溯已实现（`requirements/addendum.py`，`replace`/`add`/`delete`，报告 `analysis/addendum-report.json`）；T14 PDF 表格结构抽取已实现（`ingest --tables`，可选 pdfplumber 0.11.11，跨页续表、合并单元格、评分结构候选，ADR-0028）；T15 BoQ 跨单位换算对账已实现（`engineering/boq_reconcile.py`，ADR-0029）；T16 DXF 图纸几何索引已实现（`ingest --drawings`，图层/单位/块/实体几何，不做标定计量，ADR-0030）；T17 XLSX 工作表结构抽取已实现（`ingest/sheets.py`，公式/缓存值/合并区域/表头候选，ADR-0031）；T19 补遗来源候选识别已实现（`requirements/addendum_extract.py`，候选与页码引用，语义仍由 Agent + T09，ADR-0033）；T20 多行表头与评分表列角色映射已实现（`ingest --table-header-rows`、`requirements/scoring_table.py`，ADR-0034）；500 passed, 3 skipped | 补遗语义条目自动抽取、OCR 补遗抽取、OCR 表格、图纸标定与精确计量；评分语义抽取与评分表语义仍须 Agent + `req-import`；真实招标文件表格/图纸/清单样本未验证 |
| 3 施工组织、平面、进度资源 | 进行中 | `plan`：整数工作日 CPM、关键路径、资源日投入/峰值/限额校验、CSV；`--start-date/--calendar` 单日历日期映射（周末/节假日/调休）；`--level-resources` 总时差内局部搜索资源平衡（不保证最优）；`draw`：横道图/单代号网络图、FS/零时距双代号网络图、施工平面 SVG 与几何检查；T13 MSPDI XML 最小切片已实现（Python API、无新增 CLI、FS/SS/FF/SF、整数工作日，ADR-0027，未以真实 MS Project 复验）；T21 活动级多日历日期排程已实现（ADR-0035）；T22 OR-Tools RCPSP 已实现（extra `solver`，ADR-0036）；T23 贪婪赶工分析已实现（ADR-0037）；T24 XER 最小导出/导入自往返已实现（未以 P6 验证，ADR-0038）；T25 AOA 支持 FS 正时距等待虚工作（ADR-0039）；500 passed, 3 skipped | 班次、时区、RCPSP 与多日历联合、MPP、真实 MS Project/P6 复验、资源日历、净距规则与三维联动；XER 仅自往返 |
| 4 人员、手续、工程绘图 | 进行中 | `personnel` 岗位人数/证书有效期/证据/脱敏矩阵；`procedures` 适用性/官方来源/依赖/逾期检查；组织架构 SVG；`resume` JSON/Typst/PDF；`procedures` 时间轴/流程图；AntV 12 类（10 模板）；CeTZ 施工平面/系统原理；T07 长文本结构性回归已完成（20 组件/30 版式范围）；500 passed, 3 skipped | 暗标长文本人工视觉签认、16:9 AntV 长文本验证、更多 CeTZ 图元 |
| 5 文字型 Typst | 进行中 | `build --mode document`：配置化模板、5 套 profile、20 个组件、章节合并、PDF 校验；Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义已实现；`style-import` 基础样式映射；`examples/phase5-demo` 12 页连续样板；T04 已完成：`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符，Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt（容差 ±0.5pt，字号 ±0.1pt），PDF 几何检查写入 build report `typography_checks`，未校准字体使用 `word_multiple` 时显式报错；T07 已完成 20 组件长文本结构性回归与长 token 溢出修复（未人工视觉签认）；T08 合成暖通基准 A4 14 页 | 图表资产、跨页续表、目录页码映射、历史 DOCX 复杂样式继承 |
| 6 图片型 Typst | 进行中 | `build --mode visual`：16:9 页面配置、组装与校验；30 类版式组件（封面/指标/图文/工序/对比/表格）、5 套主题；Markdown 支持域/结构对账/注入转义已实现，wheel 仓外 venv 双模式构建已验证；`style-import` 页面/字体映射；`examples/phase5-demo` 10 页图册；T07 已完成 30 版式与 5 主题结构性渲染回归（未人工视觉签认）；T08 合成暖通基准图册 16:9 共 12 页 | 旧 PPTX 母版/主题色深复刻、多尺寸、图片资产 |
| 7 评分与专家评审 | 进行中 | `score`：评分规则、封顶/互斥/取最高、未知区间、`review/scoring-report.json`（严格解析与哈希绑定）；`review` 视觉审核 v2（document+visual、PDF SHA、逐页 PNG、`reviewer`、`--synthetic` 拒绝、`--mode`）；500 passed, 3 skipped | 评分规则抽取、独立评审、整改复评、正式签认、真实工程签认 |
| 8 PDF 审核与交付 | 进行中 | `export` 默认 fail-closed 正式闸门、事务发布、public/internal manifest 分离、`draft` 隔离、PDF 机器检查（页数/尺寸/文本/字体嵌入/元数据/注释/附件）、哈希 manifest；视觉审核 v2 人工逐页回填；`anonymity` 文本/元数据/注释/附件/书签/文件名排查与 `export --require-anonymity` 闸门（`bid_mode` 强制）；T07 结构性渲染检查已完成（页数/尺寸/文本/bbox/空白页/边缘墨迹），人工视觉签认未完成；T26 PDF 自动视觉缺陷预筛已实现（空白页/边缘墨迹/文本越界/极小字/重复页，机器预筛不替代人工，ADR-0040）；重叠/叠印/字体替换/图片内文字、PDF/A、真实工程专家签认未完成 |
| 9 双模式端到端案例 | 进行中（合成） | `scripts/e2e/run_phase9_demo.py` 全链路通过：12 页 A4 + 10 页 16:9、评分/评审/视觉回填/正式导出；T08 合成机电暖通基准（`examples/benchmark-hvac/`）A4 14 页、16:9 12 页，合成数据未获真实项目授权 | 真实项目、真实授权章节、专家签认、整改差异未完成 |
| 10 跨平台核心发布 | 进行中（配置已建立，未实跑） | wheel 资源打包与安装哈希（T06/T11）已实现；T10 三平台 CI workflow 已建立（`.github/workflows/ci.yml`，ubuntu/windows/macos × Python 3.11/3.14，含 pip-audit/许可/gitleaks 门禁），GitHub Actions 未实跑 | 跨 Harness/跨平台兼容矩阵实测、正式发布包、Release/tag（未发布） |
| 11 可选工程文件适配 | 进行中（最小切片） | MSPDI XML 最小切片（T13，`interchange/mspdi.py`）；XER 最小导出/导入自往返（T24，`interchange/xer.py`，未以 P6 验证，ADR-0038） | DOCX/PPTX/DXF 原生可编辑输出与目标软件验证；MPP/DWG、真实 MS Project/P6 互通复验未实现 |
| 12 商业封闭格式 | 未开始 | — | MPP/DWG 独立授权、平台、版本验证 |
| 13 开放模型与空间建模 | 未开始 | 模型/协同 Schema 已定义 | IFC/STEP、场地/建筑模型、坐标/属性、渲染 |
| 14 BIM 协同与模拟 | 未开始 | — | 多专业聚合、碰撞/净高、量算、4D/5D |
| 15 商业软件与点云 | 未开始 | — | Revit/SketchUp/3ds Max/Navisworks 等，按需验证 |

## v4.2 R0 缺陷修复

| 编号 | 状态 | 内容 |
|---|---|---|
| P0-01 | 完成 | analyze 受控读取、坏 JSON/结构/schema 失败、覆盖拆分为响应位置/证据完整/实质核验/可计分、DISQ 豁免依据 |
| P0-02 | 完成 | resume 公开投影 allowlist、独立 `deliverables/public/personnel`、哈希文件名、无证据/项目名/工具署名 |
| P0-03 | 完成 | 平面默认概念图、标定需坐标系/单位、mm 换算、比例尺、拒绝洞/多边界/非有限坐标 |
| P0-04 | 完成 | 最高分按封顶/取最高/互斥计算；父子环、非有限数、无效分组成员拒绝 |
| P0-05 | 完成（基础） | plan/draw/site/analyze/personnel/procedures/resume 开始前清理旧产物；失败不保留旧 index/PDF |

## 审计整改 T01–T13

| 编号 | 状态 | 内容 |
|---|---|---|
| T01–T03 | 完成 | 正式导出默认 fail-closed；`review-plan`/视觉审核/评分/响应矩阵/页码索引/配置严格解析与哈希绑定；视觉审核 v2（document+visual、PDF SHA、逐页 PNG、`reviewer`、synthetic 拒绝）；暗标 `bid_mode` 强制、`unknowns` 仅 `image_unscanned` 豁免；事务发布与 public/internal manifest 分离；`draft` 隔离 |
| T04 | 完成 | 文字型排版校准：`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距（Typst `leading` 0.9383em 对应实测基线距 17.03pt）、首行缩进 2 字符（21.0pt）；容差基线距/缩进 ±0.5pt、字号 ±0.1pt；PDF 几何检查写入 build report `typography_checks`；未校准字体使用 `word_multiple` 时显式报错 |
| T05 | 完成 | Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义 |
| T06 | 完成 | wheel force-include schemas/templates/skills；`resources.resource_root` 包内优先/源码回退；仓外 venv 双模式构建验证 |
| T11 | 完成 | 安装 manifest sha256 校验、修改文件保留、路径/符号链接防护、`--force` 备份 |
| T07 | 完成（结构性回归） | 版式与长文本回归：文字型 20 组件、图片型 30 版式、5 套主题逐项结构性渲染检查（页数/尺寸/文本/bbox/空白页/边缘墨迹），长 token 溢出已修复；未人工视觉签认，不建立人工视觉金标准 |
| T08 | 完成（合成范围） | 合成机电暖通基准 `examples/benchmark-hvac/`：同一套合成事实生成 A4 14 页与 16:9 12 页并校验页码索引一致；合成数据，未获真实项目授权，真实授权章节与真实项目签认未完成 |
| T09 | 完成（校验切片） | 补遗校验与追溯：`requirements/addendum.py` 支持 `replace`/`add`/`delete`、来源/页码/摘录字面校验、报告 `analysis/addendum-report.json`；补遗来源候选由 T19 识别，语义条目仍由 Agent 提供后校验；OCR 补遗抽取未实现 |
| T10 | 配置完成（未实跑） | 三平台 CI（ubuntu/windows/macos × Python 3.11/3.14）与 pip-audit、依赖许可检查（`scripts/ci/check_licenses.py`）、gitleaks 秘密扫描门已建立（`.github/workflows/ci.yml`）；GitHub Actions 未实跑，跨平台实测未完成 |
| T12 | 完成（文档建立） | 发布清单（`docs/release-checklist.md`）、`CHANGELOG.md`、能力台账（`docs/capability-registry.md`）、治理文件（`CONTRIBUTING.md`、`SECURITY.md`）与能力一致性校验脚本已建立；正式 Release/tag/签名未发布 |
| T13 | 完成（最小切片） | MSPDI XML 导入导出最小切片（`interchange/mspdi.py`、ADR-0027，Python API 无新增 CLI）：FS/SS/FF/SF、整数工作日（1 工作日 = 8 小时）、时距按 480 分钟整数倍校验；MPP/XER、日历、实际/基线日期、真实 MS Project 复验未实现 |
| T14 | 完成（切片） | PDF 表格结构抽取（`ingest --tables`/`--table-strategy`、ADR-0028）：可选 pdfplumber 后端，跨页续表合并（相邻页、同列数、同表头、页尾 82%/页首 18% 阈值）、合并单元格跨度与被覆盖格、评分表结构候选 `analysis/tables/scoring-candidates.json`；语义评分仍由 Agent + `req-import`；OCR 表格、真实招标样本未验证 |
| T15 | 完成（切片） | BoQ 跨单位换算对账（`engineering/boq_reconcile.py`、ADR-0029，Python API 无新增 CLI）：Decimal 精度、同量纲基准换算汇总、量纲/基准冲突阻断、未知单位/缺因子/数量无效、重复与多区域拆分判定；报告 `analysis/boq-reconciliation.json`；清单表结构解析与图纸对账未实现 |
| T16 | 完成（切片） | DXF 图纸几何索引（`ingest --drawings`、ADR-0030）：图层、`$INSUNITS`/`$MEASUREMENT`、extents、块定义与 xref 登记、布局、15 类实体几何与稳定 ID、unsupported 计数；`measurement_allowed=false`；DWG、标定、精确计量、三维实体解释、嵌套块展开未实现 |
| T17 | 完成（切片） | XLSX 工作表结构抽取（`ingest/sheets.py`、ADR-0031，Python API 无新增 CLI）：双次加载分离公式与缓存值、合并区域锚点/covered_by、表头候选、日期 ISO、错误值标记；单表 200000 单元格上限显式截断；语义列映射、单位推断、BoQ 入库未实现 |
| T18 | 完成 | `init` 登记样例（ADR-0032）：`templates/project-samples/` 提供来源/证据/要求/评分项/BoQ/活动/日历 7 个合成样例与 README，复制到 `data/samples/`（已存在不覆盖），经 schema 校验且不计入真实登记；缺模板报 `samples_missing` |
| T19 | 完成（切片） | 补遗来源候选识别（`requirements/addendum_extract.py`、ADR-0033）：扫描文件名/路径/首段关键词，输出 `analysis/addendum-sources.json`（候选、页码文本引用、matched_terms、扫描件 text_unavailable/needs_ocr）；status 恒 candidate，不生成 requirements，语义条目仍由 Agent + T09 |
| T20 | 完成（切片） | 多行表头与评分表列角色映射（`ingest --table-header-rows`、`requirements/scoring_table.py`、ADR-0034）：自动两行/显式 1–3 行表头、跨页重复表头比较；评分列角色（序号/评分项/分值/评分标准）确定性映射、Decimal 分值、歧义/缺列显式标记；不生成 criteria |
| T21 | 完成（切片） | 活动级多日历排程（`planning/multi_calendar.py`、ADR-0035）：各活动按自身日历计工作日，FS/SS/FF/SF+正负 lag、节假日/调休、后推时差与关键路径；单日历路径回归；班次/时区/小时级日历未实现 |
| T22 | 完成（切片） | OR-Tools CP-SAT RCPSP（`planning/rcpsp.py`、ADR-0036，extra `solver`）：区间模型、FS/SS/FF/SF+lag、资源 cumulative、makespan 最小化、OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN、时间上限与 seed；不写 plans/、无 CLI；多日历/资源日历未实现 |
| T23 | 完成（切片） | 工期压缩赶工分析（`planning/crashing.py`、ADR-0037）：按关键路径成本斜率贪婪压缩、逐步记录、target_met/cannot_meet/cost_limit_reached；非最优启发式；资源联合优化/多日历未实现 |
| T24 | 完成（切片） | XER 最小交换（`interchange/xer.py`、ADR-0038）：六表 PROJECT/CALENDAR/TASK/TASKPRED/RSRC/TASKRSRC 导出与自导入往返、FS/SS/FF/SF 映射、1 工作日=8 小时；未以 Primavera P6 验证，完整 XER/MPP 未实现 |
| T25 | 完成（切片） | 双代号 FS 正时距（`graphics/aoa.py`、ADR-0039）：正 lag 以等待虚工作表示并计入事件时间，SVG 点划线标注；负 lag、SS/FF/SF 仍显式拒绝；多日历 AOA 未实现 |
| T26 | 完成（切片） | PDF 自动视觉缺陷预筛（`quality/defects.py`、ADR-0040）：空白页、边缘墨迹、文本越界、极小字号、重复页；固定 `scope=machine_prescreen_only`，不写 visual-review、不替代人工逐页审核；重叠/叠印/字体替换/图片文字/PDF-A 未实现 |

全量测试：500 passed, 3 skipped（此前 T04 收口历史快照为 273 passed, 3 skipped）。

## 关键产物

- `docs/research/upstream-inventory.json` / `.md`：102 个 GitHub 仓库登记。
- `docs/research/assessments.json`：25 个仓库/项目核查结论。
- `docs/research/tool-inventory.json` / `.md`：221 个工具/API/标准/算法候选分类。
- `docs/research/format-capability-matrix.json` / `.md`：103 种格式的六类能力登记。
- `docs/research/poc-report.md`：PoC 实测数据与缺陷记录。
- `docs/adr/0001–0027`：架构、Typst、数据、许可、CPM、跨 Harness、多格式、三维、信息图、双模式构建、评审、导出、样式导入、要求候选导入、单日历日期映射、资源平衡、双代号支持域、暗标身份排查、正式导出 fail-closed 与事务发布（0024）、Markdown 支持域与显式拒绝（0025）、wheel 资源打包与安装完整性（0026）、MSPDI XML 最小交换切片（0027）。
- `docs/research/antv-infographic.md`：AntV SSR/Typst 兼容性实测与限制。
- `examples/poc/document/document.typ`、`examples/poc/visual/visual.typ`：可复现样例。
- `src/tenderblueprint/`：CLI、状态、Schema、CPM、几何、评分、可选格式适配入口。
- `skills/tenderblueprint/SKILL.md`：主技能入口。

## 阻塞与待决策

- 无硬阻塞。
- 用户决定（2026-12-10）：下列外部依赖/需人工签认项暂不推进，代码保持显式 `not_implemented` 或限制说明，不宣称支持：
  1. 真实项目、真实招标文件/图纸/清单样本验证、真实工程专家签认、整改差异与终验；
  2. 人工逐页视觉签认与逐页人工审核（T07/T26 机器预筛之外）；
  3. MPP/DWG 原生读写、真实 MS Project/Primavera P6 打开复验；
  4. PDF/A（veraPDF 未安装）；
  5. OCR 补遗抽取与 OCR 表格；
  6. 班次、时区、小时级日历、资源日历、RCPSP 与多日历联合；
  7. T26 未覆盖的重叠/叠印/字体替换/图片文字/Logo 识别；
  8. 商业软件、三维、点云等 Phase 12–15 扩展。
- PyMuPDF 2.x 的 AGPL/PolyForm 许可不适合默认分发；正式 PDF 视觉审核方案暂不引入。
- 公开 PDF 的字体策略需按项目授权确定；Source Han 优先，SimSun 仅本机。
- B 级依赖：pdfplumber 0.11.11（MIT）与 OR-Tools 9.15（Apache-2.0）已作为可选后端完成合成样本；docling、MinerU、CeTZ 等尚未安装；均未用真实资料验证。

## 下一步

1. Phase 5/6：图表资产、跨页续表、目录页码映射、复杂 DOCX/PPTX 样式继承、图片型多尺寸等非外部依赖项。
2. Phase 7/8：继续完善机器可验证的评分、审核与导出链路；人工/专家签认按用户决定暂不推进。
3. 用户提供真实项目数据时，再扩充 `init` 样例与真实样本验证。
4. T10 CI workflow 已建立但 GitHub Actions 未实跑；首次触发结果须留档。
5. 新需求按用户指定优先级推进。

## v5 Skills 优先重构（2026-12-11）

执行任务书：`docs/requirements/2026-12-11-skill-first-rearchitecture-taskbook.md`；架构决策：`docs/adr/0043-skills-first-architecture.md`；迁移清单：`docs/architecture/skills-first-migration.md`。

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| S01 基线与 ADR | 完成并合并 | main CI run 48621255828 全绿（六组矩阵 + Windows compile/wheel + security）；当前全量 778 passed, 8 skipped | 8 skip 为 Windows 符号链接权限；macOS/Linux 只跑单元与矩阵测试，不做核心编译结论 |
| S02 本地参考库 | 完成并合并 | 本机两个授权根 250 条索引（222 可读、26 旧 .doc 不支持、1 损坏、1 格式不允许）；4 份代表样本精读，提炼通用结构/版式规则 | 真实路径/文件名/摘录/索引只在 `%LOCALAPPDATA%\TenderBlueprint`；ZIP 未解压、旧 .doc 未转换；真实云占位/加密样本待核 |
| S03 主 Skill 与安装契约 | 完成并合并 | `SKILL.md` 123 行；`run_tenderblueprint.py` 仓外定位；wheel 仓外 venv 安装、doctor 与资源定位通过；源/分发一致性测试 | Codex/Claude Code 原生发现未实测；Harness 目录规范按各产品实际为准 |
| S04 规范与专业知识 | 完成并合并 | `standards-index.md`、`disciplines/index.md`、通用施工组织/流水/工程图手册；暖通 HV-01～HV-10、房建/改造工作包、劳动力与平面手册 | 规范号/条号/数值未核实一律“待核实”；未复制规范全文；专业复核与真实项目适用性未验证 |
| S05 工作包流水资源计划 | 完成并合并 | `planning/work_packages.py` 四件套；两套合成案例（暖通拆改、房建改造）；手算金标准、循环/不可行/资源超限/未知生产率负例；`test_work_packages.py` 20 例 | 多日历×RCPSP 联合、班次/时区、自动生产率估算、图纸计量未实现 |
| S06 双模式正文与草稿 PDF | 完成并合并 | flow-hvac A4 13 页/16:9 12 页；变参 b A4 14 页、完成日 2027-01-05、峰值 14；flow-building-renovation A4 14 页/16:9 12 页，变参 b 完成日 2026-12-31、峰值 8；`--pipeline` 完成 analyze/score/review/export --draft，评分区间 0–100、确定值 0、机器预筛 0 error/14 warning；`test_content_slice.py` 6 例 | 两套合成案例；SimSun/SimHei/Source Han Sans 本地字体；正式签认与逐页人工审核未做；真实项目内容未验证 |
| S07 评分评审与机器预筛 | 完成并合并 | `review/machine-prescreen.json` PDF SHA 绑定；error/unavailable 阻断、warning/unknown 待核；正式导出仍要求逐页视觉审核；`test_prescreen.py` 19 例 | 预筛无签名，只防过期/误用；重叠/叠印/字体替换/图片文字/PDF-A 仍靠人工 |
| S08 跨 Harness 验收 | 完成（本批，S13 补充） | 共享 Skill `~/.agents/skills/tenderblueprint` + 共享运行时 `~/.local/bin/tenderblueprint.exe`；ZCode 4.0.0-50 完成合成双模式/评分/评审/草稿导出；Claude Code 2.1.341 自动发现并执行 doctor/derive；OpenCode dev-1370 自动发现并执行 doctor/derive/status/validate/reflib（8,473 条索引，无路径/文件名）；Codex 0.177.0 Skill 可读但运行时被沙箱阻断；Antigravity 1.5.17 Skill 可见、headless 命令权限未授权；Gemini CLI 未安装。证据见 `docs/harness-compatibility.md` | 原生一键起跑、跨 Harness 连续接续全链路、真实项目未完成；未完成前不宣称全平台支持 |
| S13 跨 Harness 验收范围调整 | 完成（部分阻塞） | 按 ZCode/Claude Code/OpenCode/Codex/Antigravity/Gemini CLI 逐一核对版本、官方文档、配置、发现目录、非交互命令与权限；ZCode 完整合成业务验收；OpenCode 完成 ZCode 项目接续构建（3 页、blockers=false）；Antigravity 官方目录发现；Codex 沙箱运行时阻塞；Gemini CLI 未安装 | Codex/Antigravity 运行时、Claude 跨项目接续、Gemini CLI、真实项目未完成；Antigravity 复测遇配额 429 |

冻结项与 2026-12-10 决定一致：真实项目与真实历史标书入仓、专家/人工逐页签认、MPP/DWG、真实 MS Project/P6、PDF/A、OCR 补遗/表格、班次/时区、商业软件与三维扩展暂不推进；代码保持显式限制。

## 历史标书深化（2026-12-12，S14–S21）

执行任务书：`docs/requirements/2026-12-12-historical-bid-deepening-taskbook.md`。

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| S14 R01–R06 与 doctor | 完成并合并 | R01 清理守卫（归属标记、禁止主目录/祖先/输入根、junction/符号链接逃逸；12 例含 4 例真实 junction）；R02 证据须 `review_status=verified` 才计覆盖，未审/待查/缺状态分列；R03 证书日期缺失/非法/过期不计合格，长期有效须 `validity_basis`；R04 max/mutex 未知项按满分给上界（4–10）；R06 块页全页码、删除按章节/序号猜页；R05 两案例×a/b 正文/图册/评分输入/矩阵/报告逐项比对；doctor `pdftotext -bbox` 词框冒烟；全量 752 passed, 8 skipped | R05 短数值子串匹配区分度有限；`resume.py` 长期有效展示未同步；真实历史文件未入仓 |
| S15 三根私有样本台账 | 完成第 1–5 步 | 独立三根配置；元数据 24,155 条（A 8,223、B 15,797、C 135）；哈希 5,504/11,774/108 件；精确重复 1,066 组/2,589 件、可回收约 10.8GB；版本候选 15,458 对；名称层项目族候选 3,043 个；12 项自检 PASS、样本号稳定、私有路径未入 Git | 标段全量待核；占位 3,199 件未哈希；A/B 仅名称层族，须封面级复核；ZIP 未解压、旧格式未转换 |
| S16 按标段复盘投标响应 | 完成（首批试点，分值条款阻塞） | B 根七组均无「可读评标办法 + 工期/资源分值项」；C01 合同侧 3 条工期条款拆 8 子项：0 完整、5 部分、2 无响应、1 无法判定；合成双模式各 13/12 页、12/12 定位成功；伪造页码反例 exit 1 被阻断；A 根 12 份专项提炼 15 个候选工作包；C 根 6 套整本提炼 18 条候选与 32 类一致性冲突 | 分值型条款试点因缺可读评分表阻塞；OCR 冻结；C 两条单例未进手册 |
| S17 将历史方法写入专业手册 | 完成（首批三专业） | 写入 14 条工作包（房建 B-13～B-17、改造 R-11～R-14、机电 HV-11～HV-15）；每条 17 字段 + 适用前提/禁用条件/必填变量/失败表现/检查方法 + 变参例/条件缺失反例；9 条两族支持、5 条单例；`disciplines/index.md` 更新 BLDG/DECO 已建；全量 752 passed, 8 skipped | 5 条单例待第二项目族；规范/数值待核实；钢结构、幕墙等未入选；一致性冲突未回写正文检查 |
| S18 同源数据链路与延期演练 | 完成（本批） | `planning/data_link.py` + `examples/flow-equipment-delay/`（基线/变体/ID 映射/平面示意/预期手算）；A 区到货推迟 2 工作日，总工期 8 日与完成日 2026-12-23 不变（运输链总时差 2 日消耗，`PIP-ZB` 未顺延驱动），B 区堆场占用 4→6 工作日，峰值 11 人日期迁移；缺尺寸只示意待核，精确几何须显式回填已标定坐标；`tests/test_data_link.py` 13 例（含 plan/draw 同源复跑与 5 负例拦截）；全量 765 passed, 8 skipped | 合成单日历案例；正文摘录为数据同源草稿（未接入 S06 双模式管线）；精确几何仅合成矩形验证，真实场地复核待回填 |
| S19 双模式成稿与版式复用 | 完成（合成范围，人工签认待） | 12 类页型规范写入 `skills/tenderblueprint/references/authoring/page-types.md`（区分文字型 A4、图片型 16:9 与述标演示稿，含 20 组件与 31 版式映射及缺口清单）；已实现 4 项高价值缺口：长表续页题行与重复表头（`tb-long-table` 增强）、图题同页与来源行（`tb-image-caption` 增强）、图册目录页码（`tb-toc-page` 二元组）、每页评审问题块（新增 `tb-review-question`）；合成双模式 Typst 编译与两轮渲染检查通过（文字型 6 页、图册 2 页，目录页码与正文一致、续页题头同页、评审块四段同页）；机器预筛图册 0 问题、文字型 0 error/2 warning 且 `manual_review_required=true`；全量 767 passed, 8 skipped | 标题孤行自动绑定、评分索引自动生成、述标备注结构、图表总目录与 A3 等未实现规格单列需求（禁止静默缩放）；续页题行无续字、图题手工编号、图册页码须按 page-index 复核（残余限制已登记）；DOCX 样本仅结构计数未渲染逐页，私有样本未入仓；人工逐页视觉签认待签认 |
| S20 独立样本验证与反例 | 完成（本批，合成范围） | 新增总包案例 `examples/flow-building-general/`；三案例×基线/变体双模式 12 份草稿（A4 13–14 页、16:9 各 12 页）；`s20-golden.json` 金标准强制/否决/评分逐项追溯且评分无证据显式列示；总包资格商务核对（人员真实路径+合成缺件）、机电补遗 replace/delete 真实校验、改造暗标 bid_mode 强制；一致性三类注入定位、补遗/证据驳回/来源删除/PDF 改动哈希失效、暗标六位置植入、交付缺签认 fail-closed 且原目录完整；`tests/test_s20_acceptance.py` 10 例 + 既有切片参数化扩展至三案例；全量 776 passed, 8 skipped | 合成评分无真实证据（不声称覆盖/得分）；商务清单为合成占位结构，QC-C04 合成缺件演示；图片内文字列待审；私有历史独立样本比对由 S21 完成（2 套、44 项，报告仅本机私有）；S19 页型属并行分支未触碰 |
| S21 交接与验收 | 部分完成（机械验收与独立比对完成，冻结/人工项待办） | `docs/s21-acceptance.md`：全量 778 passed, 8 skipped（786 collected，pytest 422.93s；8 跳过经 `-rs` 子集复核为 Windows 符号链接权限）；`scripts/docs/check_capabilities.py` PASS（19 命令）；wheel `tenderblueprint-0.1.0-py3-none-any.whl` 572057 bytes、sha256 `21759479db6b9b7d73de74762157e6315aec9d8e88cddcaa12871c31ce7939cb` 离线构建（CI 既有 `uv build --wheel --python 3.14` 命令），仓外全新 venv 离线安装（uv 缓存 7 包）后 `--help`/`doctor --json`(exit 0)/`init`/`validate`/`derive --list` 通过、包内 schemas(35)/templates/skills 可定位；S20 命令重生成三案例×基线/变体 12 份草稿，逐份 pdfinfo 页数/尺寸、draft manifest 存在与 sha256 绑定复核通过（页数与 S20 一致，PDF 未入仓）；一致性复核补 AGENTS 的 S20 行 | 分值型条款试点因缺可读评分表阻塞；OCR 冻结；人工逐页/专家签认待办；私有预留 2 套独立比对 44 项（10 新方案遗漏、3 历史遗漏、21 合理差异、10 依据不足，报告仅存本机私有目录）；clean venv 可选 extras 未装（doctor warn）；S20 记录 776 与实测 778 的 +2 为 S19 合入后新增的 2 例；「33 个 JSON Schema」与实测 35 文件不符待后续修正 |

## S22 私有内容库基础（2026-12-12，S22a–S22c）

执行任务书：`docs/requirements/2026-12-12-private-content-distillation-taskbook.md`。

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| S22a 保护与基线 | 完成并合并 | `workflow/state.py` 缓存根模型（显式允许根可位于禁止根内、旧缓存以 `project-state.json` 迁移、无证明目录仍拒绝）；`requirements/matrix.py` 证据来源删除/不可用 → `evidence_complete=false`、强制覆盖 0、稳定码 `evidence_source_missing`；两个 E2E 脚本改暂存构建成功后发布；默认缓存两次运行与 Phase9 默认输出 exit 0；`examples/flow-hvac`、`examples/phase5-demo` 运行前后树哈希一致；`tests/test_s22a_baseline.py` 9 例；分支全量 787 passed, 8 skipped | `planning/data_link.py` 未改（图表 `source` 为自由文本，无 source_id 追溯结构）；成功发布会整体替换旧目标（失败保留上一成功版本与手工文件）；来源可用口径为 `registered`/`verified`/缺状态 |
| S22b 结构提取 | 完成并合并 | 新增 `src/tenderblueprint/distill/`：来源表（SHA-256 稳定 ID、路径逃逸拒绝、旧格式/压缩包/图片缺口单列）、统一结构块、DOCX/PDF/PPTX/XLSX 提取器与 `extract_structure` 分发；DOCX 标题树/目录分离/表格跨度/图题/图片关系，PDF 页与文本块/无文本页/图表候选/多栏存疑，PPTX 形状坐标/图注/整页位图待核，XLSX 复用 T17 公式与缓存值；`tests/test_distill_structure.py` 20 例；ADR-0044；分支全量 798 passed, 8 skipped | 只做结构，不做语义蒸馏/归并/参数化（S23）；旧 Office 转换、压缩包解压、扫描件/图片 OCR 未实现；DOCX 页眉页脚、PPTX SmartArt/备注未解析；真实历史样本准确率未验证 |
| S22c 最小模板工程 | 完成并合并 | `examples/template-document-min/`（A4，本机 6 页）与 `examples/template-visual-min/`（16:9，本机 7 页）复制到仓库外仅执行 `typst compile main.typ` 即可出 PDF；`tests/test_min_templates.py` 5 例（仓外复制编译、路径自包含、模板副本一致）；`docs/templates/minimal-examples.md` 登记接口、build 注入与缺口；修复 `tb-cover` 竖条遮挡标题；分支全量 783 passed, 8 skipped | 文字型页数断言为下限；无 SimSun 环境未实测，字体回退仅验证数组传参；A3、自动评分索引、述标备注、图表自动编号等未实现；示例模板副本需随仓库模板整文件同步 |

| S22d 守卫与发布加固 | 完成并合并 | 三个 E2E 改同父目录备份交换发布，失败恢复旧版并保留暂存；`cache_roots` 只认固定缓存根，`dest.parent` 不再参与禁止根豁免；旧缓存须通过 `project-state.json` schema 校验；`reset_project_output_directory` 词法归一拒绝 `./input`/`INPUT`/`x/../input`/空路径；链接在原始词法路径逐组件检查；`tests/test_cleanup_guard.py` 29 例、`tests/test_s22a_baseline.py` 17 例；分支全量 838 passed, 8 skipped | 恢复步骤自身持续失败时旧版备份留在 `<dest>.bak-<uuid>` 待人工恢复；发布成功后备份删除失败可能留下 `.bak-` 目录；`--pipeline` 未单独以 CLI 运行（全量测试内已执行） |
| S22e 矩阵与提取器加固 | 完成并合并 | 矩阵三件产物成功后临时文件 + `os.replace`，坏输入保留上一版；`criterion_evidence_source_missing` 改 error 并入 blockers；来源文件存在/哈希核对作为 warning 报告字段；`register_source` 256 MiB 上限、合并区面积限幅、XLSX 只读流式读取、PDF 单页 `extract_failed`/图片失败 flag；`source=` 直调须 path/sha256/source_id 全匹配；`tests/test_s22e_regressions.py` 8 例；分支全量 820 passed, 8 skipped | 三件产物逐个 replace 无法跨文件回滚；XLSX 依赖 openpyxl 私有 `WorkSheetParser`，大版本升级需适配；真实历史样本未验证 |
| S23a 屋面防水试点 | 完成并合并 | 模块模型（reusable 闸门、比较/绑定/残留加固、白名单写出）+ `distill-module` schema；合成 A–D 语料经结构提取生成 `roof.waterproof` 7 块、涂料互斥分支 2 块、雨季 2 块；差异表 13 行；文字型样稿仓外编译 A4 3 页；`tests/test_distill_modules.py` 31 例、`tests/test_s23_roof_pilot.py` 7 例；分支全量 850 passed, 8 skipped | 全部合成样本；真实厚度/材料参数待项目依据；`dst-` 来源 ID 随 DOCX 时间戳漂移（测试只锁结构/正文）；样稿页数随字体回退 3–6 页 |
| S23b 其余三试点 | 完成并合并 | 新增 `finish.protection` 5 块、`quality.defects` 4 块与局修补/返工互斥分支各 2 块、`seasonal.rainy` 扩写 6 块；工作区共 7 模块，招标甲选屋面+成品保护、招标乙选涂料分支+雨季；E 相反句不合并（D01）、雨季阈值待核（D02）、Typst 语法当文本（D11）；样稿仓外编译 A4 4 页；`tests/test_s23_three_pilots.py` 7 例、三试点聚焦 45 例；分支全量 857 passed, 8 skipped | 雨季阈值、质量通病处理方式须按当前项目依据确认，条件缺失时 fail-closed 不选入；真实历史样本与人工技术复核未做；第三笔提交曾因 TLS 失败，已补推 |

| S24 条件分支与图册型 | 完成并合并 | 新增 `distill/album.py` 与 `typesetting/album.py`（Python API，无新增 CLI，ADR-0046）：`select_modules` 选材、`bind_parameters` 绑定、按 `visual.blocks` 规划 16:9 页型；合成进度 CPM 横道与平面示意由同一数据生成，图册整页展示、文字型共用；卷材/涂料、局修补/返工互斥与双条件冲突 fail-closed；缺图诊断含视图/图位/标注/影响页；超限拆页或显式报错；`examples/distill-roof/album/` 招标甲 10 页、乙 9 页；`tests/test_s24_album.py` 18 例；全量 909 passed, 8 skipped | 节点大样与雨季排水图未取得，仅文字页并登记图位；平面示意无比例/尺寸，待项目资料；网络图同源数据可生成但 16:9 可读性未单独验收；人工逐页视觉签认与专家复核未做；字体为回退列表，正式工程须逐页复核 |

| S25a 自足内容包 | 完成并合并 | 新增 `distill/package.py` 与 `scripts/distill_package.py`（不注册 CLI，ADR-0047）：`releases/<版本>/` 契约、manifest 模块/资产哈希、`current.json`、库级撤销清单；构建先临时目录自校验后原子 rename；公开合成包拒绝私有来源/路径/批注/资产；导出/导入目录或 zip/tar（成员数/体积/链接/穿越限制）；撤销退出可用目录并报告依赖；回退应用累计撤销清单；隐藏工作区后仅凭包重建 catalog/检索；`tests/test_s25_package.py` 30 passed, 1 skipped；全量 939 passed, 9 skipped | 真实私有资料建库未做；公开合成包暂不接受随包资产（fail-closed）；检索仅登记拉丁词元，中文分词未承诺；撤销/回退会重写历史发布版 catalog 可用清单，恢复被撤销模块只能新发版本 |
| S25b 组件手册 | 完成并合并 | `docs/components/document.md` 20 组件、`visual.md` 31 版式、`README.md` 索引；逐项调用/字段/默认值/尺寸约束/示例/故障；62 个 `tb-*` 符号核对无缺失，手册相对链接 0 缺失；相关渲染测试 12 passed | 仅文档；人工逐页视觉签认未完成；A3 与回退字体分页未验证；`typst-document.md`/`typst-visual.md` 部分旧状态待后续维护 |

| S26 按标组稿 | 完成并合并 | 新增 `distill/compose.py` 与 `catalog_coverage.py`（Python API，无新增 CLI，ADR-0048）：任意项目 request（标题/章序/要求/条件/参数/模式/工作区或内容包）→ 选材 → 绑定 → 文字型章节与图册清单页；要求→模块/块/页 coverage、pending、gaps；强制未响应阻断完整响应；42 类覆盖 4/42 可用、38 缺口；`examples/compose-sample/` 文字 4 页、图册 13 页仓外编译；`tests/test_s26_compose.py` 18 例；全量 957 passed, 9 skipped | 真实私有包未验证；要求到块为模块级映射，段级语义选段与招标自动抽取 request 未实现；图册整页工程图仍归 S24；无 Typst 时页码停留未编译状态 |

| S27 断源盲验与综合验收 | 完成并合并 | `scripts/e2e/run_s27_acceptance.py` + `tests/test_s27_acceptance.py`：A 盲验 35/35（A4 3 页、16:9 8 页，原句/去重/旧值/页码/待核）、B 断源 23/23（隐藏原库，审计 open 0 次，双模式编译）、C 修订冲突 13/13（补遗换材料/删要求，人工段保留，差异表）、D 撤销回退 9/9（撤销后失效，回退不能重启）、E 私有隔离 70/70（五类注入拒绝）；13 例测试；全量 1194 passed, 13 skipped；wheel 928722 bytes 仓外安装 doctor exit 0 | H 三项人工（逐页视觉签认、专家复核、真实项目盲验）pending；compose 无三方合并入口（验收层演示）；D07/D08 图片视觉侧未覆盖；段级语义选段与自动抽取 request 未实现 |

## Phase 11–15 可选扩展（2026-12-13）

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| Phase 11 原生可编辑格式 | 完成并合并 | `interchange/docx_native.py`、`pptx_native.py`、`dxf_native.py`（python-docx 1.2.0 / python-pptx 1.0.2 / ezdxf 1.4.5，均 MIT）；DOCX/PPTX/DXF 生成与读回结构对账；MSPDI 依赖码裁决修正为 FF=0/FS=1/SF=2/SS=3，四类码 XML 断言；`tests/test_native_formats.py` 14 例 | Word/PowerPoint/AutoCAD 打开验证 pending；MS Project/P6 未安装；动画/转场、宏/修订、DXF 块/XREF 未实现 |
| Phase 12 MPP/DWG | 完成并合并 | `interchange/mpp_adapter.py`（MPXJ 16.12.0 + JPype1 1.8.1 可选 extra，归一化 IR）、`dwg_adapter.py`（LibreDWG/ODA 子进程，DXF 审计，`measurement_allowed=false`）；`tests/test_commercial_formats.py` 29 passed, 3 skipped | MPP/DWG 写回恒 `not_implemented`；真实样本与工具未验证；ODA 商业授权/禁再分发；MS Project/AutoCAD 打开 pending |
| Phase 13 IFC/STEP | 完成并合并 | `models/`：IFC 源登记、空间层级、Pset/Qto、单位/坐标、mesh、`ifcopenshell.draw` SVG、二三维一致性；STEP 可选 OCP；`bim`/`cad` optional extra；`tests/test_ifc_model.py` 24 + `test_step_model.py` 5 例 | 真实导出器/IFC2X3/IFC4X3/IFCZIP/地理参照未验证；自定义剖切高度、draw cells 合并未实现；OCCT 门洞三角化缺陷已记录 |
| Phase 14 BIM 协同 | 完成并合并 | `models/coordination.py`：两专业对齐、ifcclash 碰撞/允许接触、竖直射线净高、Qto/COUNT/mesh 量算、ifcdiff 版本差异、4D CPM 时间窗、BCF/三视图 SVG；`bim-coordination` extra；`tests/test_bim_coordination.py` 24 例 | BCF 最小子集无快照；组内自检、真实导出器、GB 清单编码、5D 计价、真隐藏面剔除未实现 |
| Phase 15 点云/商业 | 完成并合并 | `pointcloud/`：LAS/LAZ 流式、scale/offset、PLY/PCD、体素密度、降采样、FPFH+ICP、缺口 SVG；`interchange/commercial_adapters.py` 探针；`pointcloud` extra；`tests/test_pointcloud.py` + `test_commercial_adapters.py` 33 例 | 商业宿主未安装/未授权，探针只读；IFC/GLB 开放导出与 Navisworks 插件未实现；真实扫描规模/CRS 完整性未验证 |

第三方来源、版本与许可证统一记录在 `docs/third-party.md`；`scripts/ci/check_licenses.py` 已覆盖新增传递依赖并 exit 0。

## S28–S32 建筑书籍 OCR 与蒸馏（2026-12-13）

执行任务书：`docs/requirements/2026-12-12-book-ocr-distillation-taskbook.md`。共享契约基线 `91c5aec`；S28–S32 五路独立分支/工作树并行，按 S28 → S29 → S30 → S31 → S32 合入 `codex/s28-s32-integration`，最终同步 main。

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| S28 来源与页路由 | 完成并合并 | `distill/books.py`：四根清册 42 件/18,822 页；页状态合计 18,822（native_ok 5,071、ocr_pending 13,736、image_plate 14、blank 1）；路由 18,093 页、未路由 729；48 页抽样；`tests/test_book_routing.py` 20 例（19 passed, 1 skipped） | 多栏几何序保留但重排待 S29；乱码/印刷页启发式未校准；真实图版/空白真伪待抽查 |
| S29 本地 OCR | 完成并合并 | `distill/book_ocr.py` + `scripts/book_ocr_ingest.py`：Ollama 回环、`AuditAid/PaddleOCR-VL-1.8-GGUF:latest`、200/300 dpi、分块、缓存、断点、重试、质量报告；4/4 真实调试页 `ocr_ok`，中位 19.8s、P95 48.0s；`tests/test_book_ocr.py` 20 例 | K02 48 页仅 3/48 有真实 OCR；表格/公式真实输出未验证；峰值内存无读数；真实双栏/竖排/折页未跑 |
| S30 方法卡蒸馏 | 完成并合并 | `distill/book_cards.py`：五类内容、卡片字段、证据分层、适用/排除/缺条件、冲突/规范待核、状态晋级、卡转模块；四主题合成卡 candidate；`tests/test_book_cards.py` 21 例 | 真实书籍页块/模型候选/复核晋级未接；合成卡不视为可用卡；图注无原图即阻断 |
| S31 按招标调用 | 完成并合并 | `distill/book_skill.py`：按招标定位/筛选/绑定、A4/16:9 同源、证据/缺口/冲突、私有包资产白名单/回退；首例 A4 3 页、16:9 9 页；`tests/test_book_skill.py` 15 例 | 真实书籍卡片命中未验证；包后重构有损；仓内编译回填页码未单独测；人工视觉签认未做 |
| S32 验收与扩库 | 完成并合并 | `scripts/e2e/run_book_acceptance.py` + `tests/test_book_acceptance.py`：K01 42/18,822 passed；K04 8/8；K07 泄漏 0；K08 六分支提交均入 main 且 main 复验后 passed；K02/K03/K05/K06 pending；`docs/book-acceptance.md` | 45/48 页待真实 OCR；无人工 CER 对照稿；无真实盲验复核人；人工逐页视觉签认未做；`--full-inventory` 未跑 |

合并后 main 全量 1181 passed, 13 skipped（333.73s）；K08 运行器以 `--main-reverified` 复跑 passed。真实 OCR 结果、页图与原文仅存本机私有区，未入仓。



## S42–S48 技术标编制（2026-12-13）

任务书 `docs/requirements/2026-12-13-s42-s48/`，交付记录 `docs/s42-s48-delivery.md`。基线 `626696c`；S42–S45 首轮并行，S46–S48 第二轮并行，整合分支 `codex/s42-s48-integration`。共享契约 `contracts.py`；批次分支不提交，主代理统一提交与合并。

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| S42 裁决与草稿隔离 | 完成并合并 | 禁用做法不进正文/图册；无明确允许决策不交付；多材料、肯定证据、否定作用域反例；必填待核阻断 `content_ready`；私有五组重放 31 模块/124 待核全部不可交付；旧报告 `needs_migration`；`test_s42_*` 与 S26/私有回归通过 | 真实项目与人工复核未做；裁决词表为有限启发式，未知对象转人工 |
| S43 有效要求与补遗 | 完成并合并 | 快照待核不代填；补遗两阶段冻结/核准/驳回/回滚/幂等；核准/驳回绑定落盘 `diff_id`；10→6→删除；父项级联；三类冲突；`use_effective` 默认关闭；`test_s43_*` 与评分/补遗回归通过 | 项目级链式补遗仍逐轮执行；跨页表格结构抽取沿用既有 `not_implemented` |
| S44 标准适用性 | 完成并合并 | 14 条标准版本、四类记录与四个 schema；上海/江苏/浙江日期切换、地域移除、装配式换版、桥梁反例、保障房核查、监理前缀冲突 pending；固定/过渡/无日期版本日期门；局部废止条文引用；`test_s44_*` 通过 | 发布日、强制属性、页码与技术数值待核；真实项目未验证 |
| S45 历史检索与复用 | 完成并合并 | 版本化索引不覆盖旧版；92 条合成查询前五命中率 1.0、禁用采纳 0、无解误采纳 0；公开预览不泄漏相邻私有段；候选审核/冲突/禁用守卫；`test_s45_*` 通过 | 语义模型未内置；规模/增量/PDF 抽取未做 |
| S46 四专业样板 | 完成并合并 | 四个合成样板、13 栏目与七要素、42 类五层统计（4 完整/10 候选/0 已复核）；材料/工期/撤销失效；35 例通过 | 其余 38 类仅候选/缺口；人工复核与真实调用未做 |
| S47 双模式与交付 | 完成并合并 | 九页型、标题首段绑定、长表续页、图表目录、A3 门禁；按模式导出与交付清单；纯图册评审；95 通过/1 跳过；模板副本同步 | 300/150 页压力样本跳过；图片内文字、字体替换、PDF/A 未验证 |
| S48 Skill 与交接 | 完成并合并 | 一句话路由、八步断点、私有库探测、演示/真实入口隔离；33 通过/1 跳过；仓外 wheel 安装 2 例通过；六类交接演练 passed | 未注册 CLI 子命令；正式导出仍走既有闸门与签认 |

OCR 未启动；本轮不处理招标补遗/评分表 OCR、扫描页补遗、班次/时区。整合分支与 main 全量按三段执行：`639 passed, 4 skipped`、`551 passed, 9 skipped`、`460 passed, 2 skipped`，合计 1650 passed、15 skipped、0 failed；跳过项为既有 Windows 符号链接、缺少真实 OCR/GPU/真实篇幅等条件。

## S49–S55 夜间 OCR 续跑与技术标实编（2026-12-14）

任务书 `docs/requirements/2026-12-13-s49-s55-night-taskbook.md`，基线 `0aacfce`。真实 OCR 结果、页图与私有清单只存本机 `%LOCALAPPDATA%\TenderBlueprint`，仓内只保留代码、合成测试与脱敏统计。

| 批次 | 状态 | 实测证据 | 未完成/限制 |
|---|---|---|---|
| S49 开跑前核对与运行时恢复 | 完成 | 交接 42 册/18,822 页、OCR 队列 13,736 页、队列 6,854 条逐条 checksum 通过、清册签名与 meta 一致；Ollama 模型库与 `lib\ollama` 运行时缺失，按 `D:\LocalOCR` 的 `recognition.gguf`（sha256 `01583c92…`）与 `projection.gguf`（`7562bdda…`）重建，官方 0.40.17 CPU/Vulkan 运行时按需提取；`OLLAMA_VULKAN=1` 后 919 MB 模型全入显存，合成 OCR 与真实页抽测一致；队列模型摘要 `d5c8b754…` → `b559c334…` 迁移，备份 `queue.sqlite.bak-20261214-004121` 与 `s50-model-migration.json`；修正 `book_batch.validate_inventory` 允许留验页来自原生文字页（16 页中 9 页为 `native_ok`），补 2 例回归 | 模型库被清空原因未查明；摘要变化属清单重建、权重层哈希未变；未下载替代模型 |
| S50 首轮断点续跑 | 完成首轮（人工审核未开始） | 13,736 页全部处理：review 11,479、isolated 2,257、failed 0；本晚新增 6,882 页；Vulkan 下约 30 页/分；首轮结束后 `--limit 0 --retry-failed` 重试唯一 `URLError` 页成功，attempts 保留；内存低于 3 GiB 自动暂停一次，恢复后续跑 | 11,479 页待人工审核；2,257 页隔离待 S51 分区试跑；真实页人工抽查与逐页视觉签认未做 |
| S51 隔离页重识别 | 完成工具与合成测试，真实试跑待人工版面 | `scripts/book_regions.py` + 53 例：只读 s38、同文件/硬链接/大小写别名拒绝、按 rotation/双栏/通栏/跨栏重算分区、旧坐标只作对照、两轮上限、分区齐全门控与跨轮最近尝试汇总、独立 `regions.sqlite`、仓外输出守卫；首轮后刷新私有计划 2,257 条隔离记录、40 页分层清单、80 张分区预览，对照全部 `pending_review` | 真实模型分区试跑需人工确认跨栏/图注位置；无独立对照前不扩批 |
| S52 留验与质量 | 完成工具与合成测试，真实评测阻塞 | `scripts/book_quality.py` + 27 例：冻结模型/提示/渲染/评测版本、16 页留验分层、CER 与图注/单元格指标、0 分母 `unavailable`、人工转录模板 pending、非字典记录/重复页拒绝、报告不留全文；私有报告 16 页 pending，三项指标 unavailable | 无人工对照稿；7 页留验 OCR 已完成并进入 review，仍需人工转录；模型自评被禁止 |
| S53 书籍方法卡与私有方案 | 完成内部草稿工具，真实卡 0 | `distill/book_pilot.py` + 18 例：四专业各一张内部草稿、25/17 字段、证据未复核恒 candidate、正式写入拒绝、留验白名单与显式清册 fail-closed、兼容 `held.json` 的 `jobs` 形状、重复块拒绝、外部撤销后正文与图表同步失效、42 类新增/修订/暂缓 | 真实已复核页为 0，不生成真实卡；规范号/图名/复核人待人工 |
| S54 技术标实编与反例 | 完成合成范围，真实样本阻塞 | `scripts/e2e/s54_trial.py` + 15 例：合成 A4 4 页、16:9 13 页、检查图册 10 页（逐章 2/6/2，28 条引用、21 个唯一块）、21/21 块正文与图册命中、页码回填、8 类反例全部阻断（任选、禁止工法、补遗篡改、标准失效、撤销图源、摘要变化、草稿误导出、编译恢复）；私有报告脱敏 | 清册无“逐件授权+文字层”标记，真实样本不可用；真实参数与专家复核未做 |
| S55 次晨验收 | 完成（机械验收） | 全量 `1861 passed, 0 failed, 15 skipped`（排除 `real_ocr`，564 s，JUnit 口径）；独立复审 2 高 5 中已修复并定向复审判定“可合入”；首轮 13,736 页完成、失败页重试 0 失败；四根逐册表、隔离原因表、留验表、卡片来源表、S54 三类试稿均在私有区 | 人工逐页审核、16 页留验转录/CER、真实分区试跑、真实招标样本、逐页视觉签认待办 |

本晚异常与处置：
- Ollama 模型目录与 `lib\ollama` 同时为空，服务报 `llama-server binary not found`；由同哈希 GGUF 重建模型并从官方 0.40.17 zip 按需提取 CPU/Vulkan 运行时，未整包下载。
- `book_batch` 原要求 16 页留验全部属于 OCR 队列，与 `held.json` 中 9 页 `native_ok` 冲突；改为按清册全集核对，队列签名不变，已补测试。
- 全量回归期间内存低于 3 GiB，S50 自动暂停；回归结束后恢复。首轮结束后执行一次 `--limit 0 --retry-failed`，保留 attempts。

下次恢复命令（PowerShell 7，仓库根目录）：
```powershell
$w = "$env:LOCALAPPDATA\TenderBlueprint\book-workspace\s38"
if (Test-Path "$w\PAUSE") { Rename-Item -LiteralPath "$w\PAUSE" -NewName ("PAUSE-" + (Get-Date -Format yyyyMMdd-HHmmss-fff)) }
$env:PYTHONPATH = "D:\tenderblueprint\src"; $env:PYTHONUTF8 = "1"
& .\.venv\Scripts\python.exe -B scripts\book_batch.py --limit 0
```
