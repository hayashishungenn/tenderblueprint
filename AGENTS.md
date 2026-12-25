# AGENTS.md — TenderBlueprint 开发代理指南

本文件面向所有参与本项目的编码代理（ZCode、Codex、Claude Code 等），与任务书 `docs/requirements/tenderblueprint-taskbook.md` 配合使用。任务书是需求事实源；本文件只记录执行约定与当前进度。

> 下一步（v5 Skills 优先重构 S01–S08）以 `docs/requirements/2026-12-11-skill-first-rearchitecture-taskbook.md` 为统一执行任务书，在产品形态与开发次序上优先于旧任务书冲突规定；架构决策见 `docs/adr/0043-skills-first-architecture.md`，逐项迁移状态见 `docs/architecture/skills-first-migration.md`。

> 2026-12-12 起按 [S22–S27 Typst 双模式排版框架任务书](docs/requirements/2026-12-12-construction-plans-taskbook.md) 执行。优先交付文字型连续排版和图片图表型逐页排版的原生 Typst 模板、示例及组件手册。默认按本次招标要求组织内容，在本机私有工程直接融合已授权历史标书中的适用原文，保留可独立使用的纯模板入口，人员资格、企业资质与商务审查另行处理。

> S22–S27 实施顺序及验收以[历史标书蒸馏与 Typst 双模式编制任务书](docs/requirements/2026-12-12-private-content-distillation-taskbook.md)为准。先完成四模块试点，断开原始资料根后用新招标文件验证私有包，再批量扩库。

## 当前进度

| Phase | 状态 | 说明 |
|---|---|---|
| V6.0 资源复核 | 三模块分项与型钢 | [复核记录](docs/audit/safety-v6-resources.md)原 77 个差异字段修正 74 个，保留 3 个标准值。25 个字段仍与随包库不同。品茗未安装，同版实测待核。 |
| V6.0 静态核对 | 13 项有分项依据 | [资料对照记录](docs/audit/safety-v6-static.md)覆盖 287 个目录编号。安装包未运行，同版实测均待核。 |
| V6.0 第二批 | 合成试算与本地登记 | [任务书 1.2](docs/requirements/2026-12-25-品茗云安全逐项对标开发任务书.md)与[验收记录](docs/audit/safety-v6-expansion.md)。补充圆弧、平面、折线滑面，架体传力、分步土钉与分区试排。287 项含 275 项分项书图、12 项本地登记。专用工况和同版实测待核。 |
| V6.0 施工安全书图试算 | 本地试算 | [任务书](docs/requirements/2026-12-25-品茗云安全逐项对标开发任务书.md)与[验收记录](docs/audit/safety-v6-bundle.md)。脚手架、模板、基坑及降排水共 135 个合成入口。仅作分项试算，同版样本、整体安全和专业签认待核。 |
| 0 上游调研与 PoC | 完成（受控范围） | 102 个 GitHub 仓库 + 6 个外部条目登记；25 个项目深度核查；221 个工具候选与 103 种格式能力矩阵；9 份 ADR；选型矩阵；许可证；典型 PoC |
| 1 Skill、CLI、状态与 Schema | 完成核心 | 主 SKILL.md + 8 份 references；CLI 二十命令；33 个 Schema（含模型/协同/信息图资产）；核心测试 |
| 2 资料解析与招标要求 | 进行中 | 输入索引、PDF 文本层、DOCX/PPTX/XLSX/DXF/TXT 基础读取；`req-import` 校验 Agent 产出的要求候选（来源/页码/摘录/分值/冲突）；页码索引、配置与响应矩阵严格解析及哈希绑定已实现（`bid_mode` 强制校验，`unknowns` 仅 `image_unscanned` 豁免）；响应矩阵/覆盖诊断已实现；补遗校验与追溯已实现（T09，`requirements/addendum.py`，`replace`/`add`/`delete`，报告 `analysis/addendum-report.json`）；T14 PDF 表格结构抽取已实现（`ingest --tables`，可选 pdfplumber 后端，跨页续表、合并单元格、评分结构候选，ADR-0028）；T15 BoQ 跨单位换算对账已实现（`engineering/boq_reconcile.py`，ADR-0029）；T16 DXF 图纸几何索引已实现（`ingest --drawings`，图层/单位/块/实体几何，不做标定与计量，ADR-0030）；T17 XLSX 工作表结构抽取已实现（`ingest/sheets.py`，公式/缓存值/合并区域/表头候选，ADR-0031）；T19 补遗来源候选识别已实现（`requirements/addendum_extract.py`，报告 `analysis/addendum-sources.json`，仅候选不抽取语义，ADR-0033）；T20 多行表头与评分表列角色映射已实现（`ingest --table-header-rows`、`requirements/scoring_table.py`，ADR-0034）；当前 500 passed, 3 skipped；可选 Tesseract OCR | PDF 自动补遗抽取的语义条目、OCR 补遗抽取、OCR 表格、图纸标定与精确计量未完成；评分语义抽取与评分表语义仍由 Agent 产出候选并经 `req-import` 校验；真实招标文件表格/图纸/清单样本未验证 |
| 3 施工组织、平面、进度与资源 | 进行中 | `plan` 接入 CPM/关键路径/资源峰值/限额；`--start-date/--calendar` 单日历日期映射（节假日/调休）；`--level-resources` 总时差内局部资源平衡（不保证最优）；`draw` 输出横道图、单代号网络图、FS/零时距双代号网络图与施工平面 SVG（含几何检查）；MSPDI XML 最小切片已实现（T13，Python API 无新增 CLI，FS/SS/FF/SF、整数工作日，ADR-0027）；T21 活动级多日历排程已实现（ADR-0035）；T22 OR-Tools RCPSP 已实现（可选 extra `solver`，ADR-0036）；T23 赶工分析已实现（贪婪成本斜率，ADR-0037）；T24 XER 最小交换切片已实现（自往返，未以 P6 验证，ADR-0038）；T25 双代号 FS 正时距等待虚工作已实现（ADR-0039）；多日历班次/时区、RCPSP 与多日历联合、MPP/XER 真实 P6/MS Project 复验、资源日历未完成 |
| 4 人员、手续、工程绘图 | 进行中 | `personnel` 资格矩阵/证书有效期；`procedures` 手续检查；`personnel` 组织架构 SVG；`resume` 简历 PDF；`procedures` 时间轴/流程图；CeTZ 工程图与 AntV 12 类样例；长文本结构性回归已完成（T07），人工视觉签认未完成 |
| R0 缺陷修复 | 完成 | P0-01 矩阵错误/覆盖语义；P0-02 简历暗标公开投影；P0-03 平面标定/单位/洞；P0-04 评分封顶/互斥上限；P0-05 旧产物清理 |
| 审计整改 T01–T06/T11 | 完成 | T01–T03 正式导出默认 fail-closed、`review-plan`/视觉审核/评分/响应矩阵/页码索引/配置严格解析与哈希绑定、视觉审核 v2（document+visual、PDF SHA、逐页 PNG、`reviewer`、synthetic 拒绝）、`bid_mode` 强制（`unknowns` 仅 `image_unscanned` 豁免）、事务发布与 public/internal manifest 分离、`draft` 隔离；T04 文字型排版校准完成：`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符，Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt（容差 ±0.5pt，字号 ±0.1pt），PDF 几何检查写入 build report `typography_checks`，未校准字体使用 `word_multiple` 时显式报错；T05 Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义；T06 wheel force-include schemas/templates/skills、`resources.resource_root` 包内优先/源码回退、仓外 venv 双模式构建验证；T11 安装 manifest sha256、修改文件保留、路径/符号链接防护、`--force` 备份 |
| 审计整改 T07–T10/T12–T13 | 完成（配置与切片范围见说明） | T07 版式与长文本回归完成：20 组件/30 版式/5 主题结构性渲染检查，长 token 溢出已修复，未人工视觉签认；T08 合成机电暖通基准完成：A4 14 页、16:9 12 页，合成数据，未获真实项目授权；T09 补遗校验与追溯完成（校验切片）：`requirements/addendum.py` 支持 `replace`/`add`/`delete` 并写追溯报告，跨页/合并单元格结构抽取、PDF 自动抽取与 OCR 仍 `not_implemented`；T10 三平台 CI 与 pip-audit/许可/gitleaks 门禁配置完成（`.github/workflows/ci.yml`、`scripts/ci/check_licenses.py`），GitHub Actions 未实跑；T12 发布清单/`CHANGELOG.md`/能力台账/治理文件已建立，正式 Release/tag 未发布；T13 MSPDI XML 最小切片完成：FS/SS/FF/SF、整数工作日、无新增 CLI，MPP/XER/日历/实际日期未实现（ADR-0027）。当前全量测试 500 passed, 3 skipped |
| 审计整改 T14–T15 | 完成（切片） | T14 PDF 表格结构抽取：`ingest --tables` 可选 pdfplumber 后端（MIT），跨页续表合并、合并单元格跨度、评分表结构候选，报告 `analysis/tables/`，OCR 表格与评分语义未实现（ADR-0028）；T15 BoQ 跨单位换算对账：Decimal 换算、同量纲基准汇总、量纲冲突阻断、重复/拆分判定，Python API 无新增 CLI（ADR-0029）；证据均为合成样本，真实招标文件未验证 |
| 审计整改 T16–T17 | 完成（切片） | T16 DXF 图纸几何索引：`ingest --drawings`，ezdxf 解析图层/单位/块/布局与 15 类实体，`measurement_allowed=false`，DWG/标定/精确计量未实现（ADR-0030）；T17 XLSX 工作表结构抽取：双次加载分离公式与缓存值、合并区域锚点/覆盖关系、表头候选，Python API 无新增 CLI（ADR-0031）；证据均为合成样本 |
| 审计整改 T18 | 完成 | `init` 生成 `data/samples/` 合成登记样例（来源/证据/要求/评分项/BoQ/活动/日历 + README），模板置于 `templates/project-samples/`，样例经 schema 校验且不计入真实登记；缺模板显式报 `samples_missing`（ADR-0032） |
| 审计整改 T19–T20 | 完成（切片） | T19 补遗来源候选识别：扫描文件名/首段命中关键词，输出候选与页码文本引用，语义条目仍由 Agent 抽取并经 T09 校验（ADR-0033）；T20 多行表头（自动两行/显式 1–3 行）与评分表列角色映射（序号/评分项/分值/评分标准，Decimal 分值），仅结构不生成 criteria（ADR-0034） |
| 审计整改 T21–T25 | 完成（切片） | T21 活动级多日历日期排程（FS/SS/FF/SF+lag、节假日/调休、后推时差，ADR-0035）；T22 OR-Tools CP-SAT RCPSP（OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN、时间上限、seed，ADR-0036）；T23 贪婪赶工分析（非最优声明，ADR-0037）；T24 XER 最小导出/导入自往返（未以 P6 验证，ADR-0038）；T25 AOA 支持 FS 正时距等待虚工作，负 lag/SS/FF/SF 仍拒绝（ADR-0039） |
| 审计整改 T26 | 完成（切片） | PDF 自动视觉缺陷预筛：空白页、边缘墨迹、文本越界、极小字号、重复页；输出机器预筛报告，固定 `scope=machine_prescreen_only`，不写 visual-review、不替代人工逐页审核（ADR-0040） |
| S01 架构收口与基线（v5） | 进行中 | ADR-0043 与迁移清单已建立；基线 CI 修复完成（compile/wheel 迁 Windows 真实编译门禁、Noto Serif/Sans SC 与 Poppler 固定版本下载、doctor Noto 家族、`font_found=False` 直接 unverified、Noto Serif SC 校准 0.7290 仅 typst_leading、跨页表字体无关断言、长文用例缺 SimSun skip、能力台账补 derive）；全绿结论以分支 CI 当次运行为准；薄调用器/S02 参考库/S03 安装契约/S04 规范知识按迁移清单分批 |
| 5 文字型 Typst | 进行中 | `build --mode document` 配置化模板、5 套 profile、20 个组件、章节合并、PDF 校验；Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义已实现；`style-import` 映射历史 DOCX 基础样式；T04 已完成（`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符，Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt，容差 ±0.5pt、字号 ±0.1pt，PDF 几何检查写入 `typography_checks`）；未校准字体使用 `word_multiple` 时显式报错；T07 已完成 20 组件长文本结构性回归与长 token 溢出修复；复杂样式继承、图表资产、跨页续表未完成 |
| 6 图片型 Typst | 进行中 | `build --mode visual` 16:9 页面组装与校验；30 类版式组件、5 套主题；Markdown 支持域/结构对账/注入转义与 wheel 双模式构建已验证；T07 已完成 30 版式与 5 主题结构性渲染回归，人工视觉签认未完成；`style-import` 映射历史 PPTX 页面与字体样本；旧 PPTX 母版/主题色深复刻、多尺寸、图片资产未完成 |
| 7 评分与专家评审 | 进行中 | `score` 汇总评分（严格解析与哈希绑定）；`review` 分角色任务与 P0/P1 闸门，视觉审核 v2（`--reviewer/--synthetic/--mode`）；真实工程专家签认、专家意见/整改复评未完成 |
| 8 PDF 审核与交付 | 进行中 | `export` 默认 fail-closed 闸门、事务发布、public/internal manifest 分离、`draft` 隔离、哈希/内部记录；视觉审核 v2 人工逐页回填；`anonymity` 与导出前暗标排查（`bid_mode` 强制）；T07 结构性渲染检查已完成，人工视觉签认未完成；T26 PDF 自动视觉缺陷预筛已实现（空白页/边缘墨迹/文本越界/极小字/重复页，机器预筛不替代人工，ADR-0040）；重叠/叠印/字体替换/图片文字、PDF/A、真实工程签认未完成 |
| 9–10 | 进行中（合成/配置） | 双模式合成案例贯通；跨平台 CI 配置已建立，Actions 未实跑；真实项目与跨平台实测未完成 |
| 11–15 | 可选/条件性 | 多格式原生编辑、商业格式、三维与模型协同、AntV 信息图；未完成验证前不得宣称支持 |

### v5 Skills 优先重构进度（2026-12-11）

| 批次 | 状态 | 证据与限制 |
|---|---|---|
| S01 架构收口与基线 | 完成并合并 | ADR-0043、`docs/architecture/skills-first-migration.md`；CI 9/9 全绿（run 48621255828：六组矩阵 + Windows compile/wheel + security）；Windows compile 真实构建、Noto Serif/Sans SC 与 Poppler 固定版本、字体字族/Identity-H 匹配、`font_found=False` → unverified；当前全量 778 passed, 8 skipped（8 项为 Windows 符号链接权限） |
| S02 本地参考库 | 完成并合并 | `src/tenderblueprint/reflib/`、`scripts/reflib.py`、`references/reference-library.md`；本机两个授权根共 250 条索引（222 可读、26 旧 .doc 不支持、1 损坏、1 格式不允许）；真实路径/文件名/摘录只存 `%LOCALAPPDATA%\TenderBlueprint`，未入 Git |
| S03 主 Skill 与安装契约 | 完成并合并 | `SKILL.md` 123 行、任务路由与工具解析；`tool-usage.md`、`reference-library.md`、`run_tenderblueprint.py`；wheel 仓外安装、`resource_root`/`skill_root` 源与分发一致；安装/卸载保留用户修改 |
| S04a 规范与暖通知识 | 完成并合并 | `standards-index.md`、`discipline-index.md`、`construction-organization.md`、`flow-construction.md`、`engineering-graphics.md`、`disciplines/hvac-mechanical.md`（HV-01～HV-10，17 字段/包）；规范号/数值未核实一律标待核实 |
| S04b 房建/改造与资源平面 | 完成并合并 | `disciplines/building.md`、`disciplines/renovation.md`、`labor-resources.md`、`site-layout.md`；工作包深度与待核标记同 S04a |
| S05 工作包流水资源计划 | 完成并合并 | `planning/work_packages.py`、四件套输出、两套合成案例 `examples/flow-hvac`/`flow-building-renovation`、`tests/test_work_packages.py`；手算金标准与 blocked/infeasible/unknown 负例；多日历×RCPSP 显式拒绝 |
| S06 双模式正文与草稿 PDF | 完成并合并 | `scripts/e2e/run_content_slice.py`、`content-brief.json`、`references/content-authoring.md`、`tests/test_content_slice.py`；flow-hvac A4 13 页/16:9 12 页，变参 b A4 14 页、完成日 2027-01-05、峰值 14；flow-building-renovation A4 14 页/16:9 12 页，变参 b 完成日 2026-12-31、峰值 8；`--pipeline` 完成 analyze/score/review/export --draft（评分区间 0–100、确定值 0、机器预筛 0 error/14 warning）；全部 synthetic/draft，不冒充正式交付 |
| S07 评分评审与机器预筛 | 完成并合并 | `review/machine-prescreen.json` 绑定 PDF SHA、error/unavailable 阻断、warning/unknown 待核；正式导出仍要求逐页视觉审核；ADR-0042；`tests/test_prescreen.py` 19 例 |
| S08 跨 Harness 验收与文档 | 完成（本批，另有 S13 补充） | 共享 Skill `~/.agents/skills/tenderblueprint` + 共享运行时 `~/.local/bin/tenderblueprint.exe`；ZCode 4.0.0-50 完成合成双模式/评分/评审/草稿导出；Claude Code 2.1.341 自动发现并执行 doctor/derive；OpenCode dev-1370 自动发现并执行 doctor/derive/status/validate/reflib；Codex 0.177.0 Skill 可读但运行时受沙箱阻断；Antigravity 1.5.17 Skill 可见但 headless 命令权限未授权；Gemini CLI 未安装。证据见 `docs/harness-compatibility.md` | 原生一键起跑、跨 Harness 连续接续全链路、真实项目未完成；未完成前不宣称全平台支持 |
| S13 跨 Harness 兼容性验收范围调整 | 完成（部分阻塞） | 按 ZCode/Claude Code/OpenCode/Codex/Antigravity/Gemini CLI 逐一核对版本、官方文档、配置、发现目录、非交互命令与权限；ZCode 完整合成业务验收；OpenCode 完成 ZCode 项目接续构建；Antigravity 官方目录发现；Codex 沙箱运行时阻塞；Gemini CLI 未安装；`docs/harness-compatibility.md` 记录全部证据 | Codex/Antigravity 运行时、Claude 跨项目接续、Gemini CLI、真实项目未完成 |
| S14 影响验收的已有缺陷修复 | 完成并合并 | R01 递归清理守卫（归属标记、禁止主目录/祖先/输入根、junction/符号链接逃逸，12 例含 4 例真实 junction）；R02 证据须 `review_status=verified` 才计覆盖，未审/待查/缺状态分列；R03 证书日期缺失/非法/过期不计合格，长期有效须 `validity_basis`；R04 max/mutex 未知项按满分给上界（4–10）；R06 块页全页码、删除按章节/序号猜页；R05 两案例×a/b 正文/图册/评分输入/矩阵/报告逐项比对；doctor 增加 `pdftotext -bbox` 词框冒烟（Xpdf/Poppler 两路测试）；全量 752 passed, 8 skipped | 真实历史文件未入仓；R05 短数值子串匹配区分度有限；`resume.py` 长期有效展示未同步 |
| S15 三根私有样本台账 | 完成（第 1–5 步） | 独立三根配置与元数据台账 24,155 条（A 8,223、B 15,797、C 135）；A/B/C 哈希 5,504/11,774/108 件；精确重复 1,066 组/2,589 件、可回收约 10.8GB；版本候选 15,458 对、名称层项目族候选 3,043 个；12 项自检 PASS、样本号稳定、私有路径不入 Git | 标段字段全量待核；占位 3,199 件未哈希；A/B 仅名称层族，须封面级复核；ZIP 未解压、旧格式未转换 |
| S16 按标段复盘投标响应 | 完成（首批试点，分值条款阻塞） | B 根七组均无「可读评标办法 + 工期/资源分值项」；C01 合同侧 3 条工期条款拆 8 子项：0 完整、5 部分、2 无响应、1 无法判定（进度图无文本层）；合成双模式各 13/12 页、12/12 定位成功；伪造页码反例 exit 1 被阻断；A 根 12 份专项与 C 根 6 套整本已抽取复盘：A 提炼 15 个候选工作包、C 提炼 18 条与 32 类跨章一致性冲突 | 分值型条款试点因缺可读评分表阻塞；OCR 冻结；C 两条单例未进手册 |
| S17 将历史方法写入专业手册 | 完成（首批三专业） | 合并 A/C 提炼写入 14 条工作包（房建 B-13～B-17、改造 R-11～R-14、机电 HV-11～HV-15）；每条含 17 字段、适用前提/禁用条件/必填变量/失败表现/检查方法、变参例与条件缺失反例；9 条两族及以上支持、5 条单例待验证；`discipline-index.md` 更新 BLDG/DECO 已建状态与覆盖编号；全量 752 passed, 8 skipped | 5 条单例待第二个独立项目族验证；规范号/数值未核实；钢结构、幕墙、铝模、盘扣等未入选；同章一致性冲突尚未回写正文检查 |
| S18 同源数据链路与设备延期演练 | 完成并合并 | `planning/data_link.py` 与 `examples/flow-equipment-delay/`：分区/工作包/活动/资源/图表/评分项 ID 映射、设备到货延期重排、堆场占用、差异报告与旧日期/失效引用校验；A 区推迟 2 工作日、总工期 8 日不变（总时差 2 日吸收），B 区堆场 4→6 日、峰值 11 人日期迁移；缺尺寸只出示意与待核；`tests/test_data_link.py` 13 例含 5 类负例；全量 765 passed, 8 skipped | 合成单日历；正文摘录未接入 S06 双模式管线；精确几何仅合成矩形验证 |
| S19 双模式成稿与版式复用 | 完成（合成范围，人工签认待） | `references/page-types.md` 12 类页型（文字型 A4 / 图片型 16:9 / 述标演示稿）与 20 组件、31 版式映射；实现长表续页与重复表头、图题同页、图册目录页码、每页评审问题块 4 项缺口；合成双模式 Typst 编译与两轮渲染检查；机器预筛图册 0 问题、文字型 0 error/2 warning 且 `manual_review_required=true`；全量 767 passed, 8 skipped | 标题孤行绑定、评分索引自动生成、述标备注、图表总目录、A3 等未实现；续页题行无续字、图题手工编号；人工逐页视觉签认待签认；DOCX 样本未逐页渲染 |
| S20 独立样本验证与反例 | 完成（合成范围） | 新增总包案例 `examples/flow-building-general/`；三案例×基线/变体双模式 12 份草稿（A4 13–14 页、16:9 各 12 页）；`s20-golden.json` 强制/否决/评分逐项追溯、评分无证据显式列示；总包资格商务核对、机电补遗 replace/delete 真实校验、改造暗标 `bid_mode`；一致性注入定位、补遗/证据驳回/来源删除/PDF 改动哈希失效、暗标六位置植入、缺签认导出 fail-closed；`tests/test_s20_acceptance.py` 10 例；全量 778 passed, 8 skipped | 合成评分无真实证据；商务清单为合成占位；图片内文字待审；私有历史预留样本封面级比对未入仓，S21 单列 |
| S21 交接与验收 | 部分完成（机械验收与独立比对完成，冻结/人工项待办） | 全量 778 passed, 8 skipped（786 collected，422.93s；相对 S20 记录 +2 为 S19 合入后新增的 2 例）；能力清单 PASS（19 命令）；wheel 0.1.0（572057 bytes，sha256 `21759479…93cb`）离线构建、仓外 venv 安装、`doctor --json` exit 0（仅可选 extras warn）、`init`/`validate`/`derive --list` 与包内 schemas(35)/templates/skills 定位通过；三案例×基线/变体 12 份双模式草稿逐份复核页数/尺寸/draft manifest/sha256；私有预留 2 套独立比对 44 项（10 新方案遗漏、3 历史遗漏、21 合理差异、10 依据不足），5 项优先补证 | 分值型条款试点因缺可读评分表阻塞；OCR 冻结；人工逐页/专家签认待办；clean venv 未装可选 extras；Phase 1「33 个 JSON Schema」与实测 35 个文件不符待后续修正 |
| S22–S27 私有内容库与双模式编制 | S22a–S22e、S23a–S23b、S24、S25a–S25b、S26、S27 完成并合并 | S22a–e：守卫、结构提取、最小模板与发布/矩阵/提取器加固；S23a/b：四试点（7 模块）与文字型样稿；S24：16:9 图册编排、同源进度与图册、缺图/超限诊断（ADR-0046）；S25a：自足内容包构建/校验/导入导出/撤销/回退/离线重建（ADR-0047）；S25b：文字型 20 组件与图册型 31 版式手册；S26：通用按标组稿入口、文字/图册共享选材、42 类覆盖报告 4/42 可用与 38 缺口（ADR-0048）；S27：A 盲验 35/35、B 断源 23/23、C 修订冲突 13/13、D 撤销回退 9/9、E 私有隔离 70/70，D01–D12 覆盖，H 人工项 0/3 pending；main 全量 1194 passed, 13 skipped | 真实项目/专家签认/逐页视觉审核未做；S27 H 三项人工待办；compose 无三方合并入口（验收层演示）；段级语义选段与招标自动抽取 request 未实现；旧 Office/压缩包/OCR 仅登记缺口 |
| Phase 11–15 可选扩展 | 完成可落地切片并合并；商业原生/真实样本验收未完成 | Phase 11：DOCX/PPTX/DXF 原生输出与往返、MSPDI SS/SF 码修正（ADR-0049）；Phase 12：MPP 只读（MPXJ 可选 extra）与 DWG→DXF 子进程适配，写回/授权阻塞（ADR-0050）；Phase 13：IFC/STEP 源登记、层级、Pset/Qto、网格、SVG、二三维一致性（ADR-0051）；Phase 14：多专业碰撞/允许接触、净高、量算映射、版本差异、4D、轻量 SVG（ADR-0053）；Phase 15：LAS/LAZ/PLY/PCD 点云、配准、缺口、商业软件探针（ADR-0052）；第三方来源见 `docs/third-party.md` | 目标软件 Word/PowerPoint/AutoCAD/MS Project/P6/Revit/Navisworks 未验证；MPP/DWG 写回、ODA 商业分发、真实 IFC/DWG/点云样本、GB 清单编码、5D 计价、三维透视渲染未实现或阻塞；LGPL 仅 optional extra |
| S28–S32 建筑书籍 OCR 与蒸馏 | 完成并行分支交付并合入 main；真实 OCR/人工验收部分待办 | S28 四根清册 42 件/18,822 页、页路由与 48 页抽样；S29 Ollama PaddleOCR-VL 队列/断点/质量报告，4/4 真实调试页成功；S30 五类方法卡与证据分层（合成四主题）；S31 按招标调用卡片、A4/16:9 同源；S32 K01–K08 运行器，K01/K04/K07/K08 passed，K02/K03/K05/K06 pending；`docs/book-acceptance.md`、`docs/third-party.md` | 48 页抽样仅 3 页有真实 OCR；无人工 CER 对照稿、真实卡片盲验、逐页视觉签认；真实 18,822 页全量 OCR、真实书籍卡片入库、扩库与回退未完成；招标补遗/评分表 OCR 仍冻结 |
| [全仓审查整改](docs/audit/2026-12-13-repository-remediation.md) | R01–R49 已合入 main | db33684 全量 1357 通过、13 跳过、0 失败。K02/K03/K05/K06 仍待人工验收。 |
| [S33–S36 私有方案草稿](docs/private-drafts.md) | 试点完成 | 11 章、13 处来源，40 个项目字段待核。32 页 OCR 调试与 28 页短提示对照已筛查，独立留验、整库 OCR 与正式入库待办。 |
| [S37–S41](docs/full-ocr.md) | OCR 运行中，专业试编完成 | 四根 13,736 页队列。新增 31 张草稿卡，42 类均有候选。尚待全量结束、异常重识别、留验和人工复核。  重复生成上限单页隔离。|
| [S42–S48](docs/requirements/2026-12-13-s42-s48/README.md) | 完成并合并（合成与私有重放范围） | S42 裁决/草稿隔离/三层报告，私有五组重放 31 模块 124 待核全部不可交付；S43 有效要求与补遗 10→6→删除、状态绑定；S44 14 条标准版本与沪苏浙判定、4 个 schema；S45 版本化索引、92 查询评测命中率 1.0、禁用采纳 0；S46 四专业样板与 42 类统计（4 完整/10 候选/0 已复核）；S47 九页型、长表续页、按模式导出；S48 一句话路由、八步断点与六类交接演练。详见 `docs/development-status.md` 与 `docs/s42-s48-delivery.md` | 真实项目/专家签认/逐页视觉审核未做；S45 语义模型未内置；S47 300/150 页压力样本跳过；S48 未注册 CLI；OCR 继续暂停 |
| [S33–S48 复审修复](docs/audit/2026-12-13-s33-s48-fixes.md) | 本轮 R01–R15 已修复并复审 | 全量 1731 通过、16 跳过、0 失败，仓外安装补跑 2 通过。真实 OCR 暂停，真实项目与人工签认待办。 |
| [S49–S55 夜间 OCR 与实编](docs/requirements/2026-12-13-s49-s55-night-taskbook.md) | S49–S55 完成（首轮 OCR 完成，人工项待办） | 恢复被清空的 Ollama 模型库与 lib 运行时（同哈希 GGUF 重建、官方 0.40.17 CPU/Vulkan 按需提取），`OLLAMA_VULKAN=1` 后模型全入显存；队列摘要迁移留备份与记录；修正留验页校验允许原生文字页；S51 分区重识别 53 例、S52 留验评测 27 例、S53 四专业卡片 18 例、S54 实编反例 15 例（A4 4 页/16:9 13 页/检查图册 10 页）；首轮 13,736 页完成（review 11,479、isolated 2,257、failed 0，失败页重试成功）；全量 1861 通过、0 失败、15 跳过（排除 real_ocr）；独立复审 2 高 5 中已修复并复审判定可合入。详见 `docs/s49-s55-delivery.md` | 人工逐页审核、16 页留验转录/CER、真实分区试跑、真实招标样本、逐页视觉签认未做；模型库被清空原因未查明 |
| [S56 技能结构与代码加固](docs/requirements/2026-12-15-skill-structure-and-code-audit-taskbook.md) | 完成（S56.1–S56.4） | 统一 `_runtime.py` 消除 CWD 劫持与 uv tool 必败；`install.py` 升级清理旧清单残留（未改删除/已改保留）与深层空目录递归回收；`resources.py` frontmatter 版本限定、`capability.py` 版本一致性显式暴露、`drills.py` 源码仓校验；references 四域分层（core 6/engineering 8/authoring 8/disciplines 4，新增 `engineering-calculations.md`），26 手册零孤儿、SKILL.md ≤160 行；wheel 核验含 standards_catalog/steel_sections/construction_materials 且无 `.pyc`；本机 `~/.agents/skills/tenderblueprint` 已 --force 同步（19 旧扁平文件备份后删除）。详见 `docs/audit/2026-12-15-skill-structure-cleanup-delivery.md` | 历史快照文档（ADR/研究/requirements 旧批次记录）保留旧扁平路径原样；真实项目/专家签认/逐页视觉审核未做 |

Phase 11–15 与 S28–S32 已按用户 2026-12-13 授权推进：开放格式（DOCX/PPTX/DXF/IFC/STEP/点云）实现可选切片；MPP 读取、DWG→DXF 转换、商业软件探针已实现但原生写回/目标软件打开/真实样本验收仍阻塞。真实项目签认、人工逐页审核、PDF/A、招标补遗与评分表 OCR、班次/时区仍不在本轮；商业软件与 GPL 工具不打包，LGPL 仅 optional extra，代码保持显式 `not_implemented` 或限制说明，不得宣称未验证兼容。

每次阶段推进后更新本表，并在 `docs/development-status.md` 记录阻塞项。

## 硬性约束（摘自任务书，执行时不可绕过）

- 事实源优先：招标文件、补遗、图纸、清单、企业及人员真实资料；不得编造规范条文、业绩、证书、审批状态。
- 关键数据必须可追溯到 `Source`/`Evidence`；假设、冲突、未知显式标注，禁止把假设写成已确认事实。
- 确定性计算（CPM、资源、几何、评分汇总、PDF 检查）由 Python 脚本完成；模型负责语义理解与写作，不能覆盖程序校验失败。
- 两种技术标均直接以 Typst 编译 PDF；不引入 PPT Master、Office 转 PDF 主链路。
- 不做自动报价、自动报名、自动投标、自动代签、跨投标人相似度规避。
- 真实投标资料、人员隐私、证书、图纸不入公开仓库、日志、测试样本或外部服务。
- 未实现的能力必须显式报错或标记 `not_implemented`，不得假装成功；测试不得删除断言或吞异常。
- 输入目录只读；所有写入限定在项目输出目录内，做路径安全检查。

## 开发约定

- Python `>=3.11`，源码布局 `src/tenderblueprint/`，包管理用 `uv`。
- 运行测试：`uv run pytest`；CLI：`uv run tenderblueprint --help`。
- 任务书指定的统一 CLI 命令仅在真实实现并测试后才写进使用文档。
- Typst 版本固定记录于 `docs/compatibility.md`（当前 PoC 使用 0.15.1）。
- 每完成一个可验证的改动：更新测试/文档 → `git add` → 中文原子提交。本仓库按用户要求自动推送到 GitHub（`.git/hooks/post-commit`）。
- 仅用户主动提出时方可新建 Git 分支，此前自动开分支约定作废。默认在现有分支协作。
- 提交前检查 `git status`，确认无真实投标资料、密钥、大体积生成物进入仓库。
