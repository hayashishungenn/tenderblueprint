# tenderblueprint

[历史标书蒸馏与 Typst 双模式编制任务书](docs/requirements/2026-12-12-private-content-distillation-taskbook.md) · 私有内容库、8 个上游项目及离线验收计划

面向施工技术文件的 Typst 双模式排版框架。文字型按章节连续排版，图册型以图片和图表为主，逐页布局。两种模式均由 Typst 直接编译 PDF。仓库另提供工程计算、编标与审核工具。[原生模板与示例交付计划](docs/requirements/2026-12-12-construction-plans-taskbook.md)

## v5 Skills 优先重构（2026-12-11）

- 产品形态：一个 `skills/tenderblueprint/` 主 Skill 入口 + 按需加载的业务手册 + 可选本地运行时；CLI/JSON 作为后台工具与可审查契约，不是用户主流程。
- 已合并：S01 基线与 Skills-first ADR；S02 本地历史参考库（真实资料只在本机，不入仓库）；S03 主 Skill/安装契约；S04 规范索引与暖通/房建/改造知识手册；S05 工作包—流水—资源—计划衔接与两套合成案例；S06 数据驱动双模式正文/草稿 PDF；S07 机器预筛与交付门禁。
- 证据：当前全量 `694 passed, 8 skipped`（8 项为 Windows 符号链接权限）；main CI run 48621255828 六组矩阵 + Windows compile/wheel + security 全绿。
- 未验证：真实项目与真实历史标书入仓、专家/人工逐页签认、Codex/Claude Code 等 Harness 原生发现、商业格式与三维扩展；未实测能力不宣称支持。

## 状态

- **Phase 0 完成（受控范围）**：102 个 GitHub 仓库登记、25 个项目深度核查、221 个工具/API 候选分类、103 种格式能力矩阵、9 份 ADR、AntV 信息图 5 模板兼容性实测、技术选型矩阵、许可证清单、Typst/CPM/几何/评分 PoC。
- **Phase 1 完成核心**：主 Skill、CLI（`doctor/init/ingest/status/validate`）、项目状态与任务锁、33 个 JSON Schema（含模型协同与信息图资产）、引用完整性校验；当前全量测试 500 passed, 3 skipped（Phase 1 收口时的历史快照为 273 passed, 3 skipped，已随 T07–T15 更新）。
- **Phase 2 进行中**：`input/` 索引、PDF 文本层逐页提取、DOCX/PPTX/XLSX/DXF/TXT 基础读取；DOCX/PPTX 页面与样式提取；可选 Tesseract OCR（`ingest --ocr`）；`ingest --tables` 通过可选 pdfplumber 后端抽取 PDF 表格结构，支持跨页续表、合并单元格与评分表结构候选（T14，ADR-0028）；`req-import` 接收 Agent 产出的 MAND/TPL/REQ/SCORE/DISQ 候选并校验来源、页码与原文摘录；页码索引、配置与响应矩阵严格解析及哈希绑定已实现，`bid_mode` 强制校验（`unknowns` 仅 `image_unscanned` 豁免）；`analyze` 输出响应矩阵与覆盖诊断；补遗校验与追溯已实现（T09，`requirements/addendum.py`，`replace`/`add`/`delete`，报告 `analysis/addendum-report.json`）；BoQ 跨单位换算对账已实现（T15，`engineering/boq_reconcile.py`，ADR-0029）；DXF 图纸几何索引已实现（T16，`ingest --drawings`，图层/单位/块/实体几何，不做标定计量，ADR-0030）；XLSX 工作表结构抽取已实现（T17，`ingest/sheets.py`，公式/缓存值/合并区域/表头候选，ADR-0031）；补遗来源候选识别已实现（T19，`requirements/addendum_extract.py`，ADR-0033）；多行表头与评分表列角色映射已实现（T20，`ingest --table-header-rows`、`requirements/scoring_table.py`，ADR-0034）；补遗语义条目自动抽取、OCR 补遗抽取、OCR 表格与图纸标定/精确计量仍标记 `not_implemented`；评分语义抽取仍由 Agent 产出候选并经 `req-import` 校验。
- **Phase 3 进行中**：`plan` 实现整数工作日 CPM、关键路径、资源峰值/限额，`--start-date/--calendar` 支持单日历日期，`--level-resources` 在总时差内做可解释的局部资源平衡（不保证最优）；`draw` 生成横道图、单代号网络图、FS/零时距双代号网络图与施工平面 SVG；MSPDI XML 最小交换切片已实现（T13，Python API，无新增 CLI，FS/SS/FF/SF、整数工作日，见 ADR-0027）；活动级多日历排程已实现（T21，ADR-0035）；OR-Tools RCPSP 已实现（T22，extra `solver`，ADR-0036）；贪婪赶工分析已实现（T23，ADR-0037）；XER 最小导出/导入自往返已实现（T24，未以 P6 验证，ADR-0038）；双代号 FS 正时距等待虚工作已实现（T25，ADR-0039）；班次/时区、RCPSP 与多日历联合、MPP 与真实 MS Project/P6 复验尚未实现。
- **Phase 4 进行中**：`personnel` 人员资格矩阵/证书有效期；`procedures` 手续适用性/时限检查；`personnel` 输出组织架构 SVG；`resume` 生成 JSON/Typst/PDF 简历；手续时间轴/流程图；AntV 12 类样例与 CeTZ 施工平面/系统原理图已完成；长文本结构性回归已完成（T07），人工视觉签认未完成。
- **v4.2 R0 收口完成**：P0-01 矩阵坏数据/覆盖语义、P0-02 简历暗标隔离、P0-03 平面标定、P0-04 评分规则上限、P0-05 旧产物清理；当前全量测试 500 passed, 3 skipped（R0 收口时的历史快照为 273 passed, 3 skipped）。
- **审计整改完成（T01–T06/T11）**：正式 `export` 默认 fail-closed、`draft` 隔离、事务发布与 public/internal manifest 分离；视觉审核 v2（document+visual、PDF SHA、逐页 PNG、`reviewer`、synthetic 拒绝）；Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义；wheel 包含 schemas/templates/skills 并经仓外 venv 双模式构建验证；安装 manifest sha256 校验、修改文件保留、路径/符号链接防护及 `--force` 备份。T04 已完成：`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符；Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt（容差 ±0.5pt，字号 ±0.1pt），PDF 几何检查写入 build report `typography_checks`。
- **审计整改补充（T07–T10/T12–T26）**：T07 版式与长文本回归覆盖 20 个正文组件、30 类版式与 5 套主题，长 token 溢出已修复，逐页结构性渲染检查通过，未做人工视觉签认；T08 合成机电暖通基准（`examples/benchmark-hvac/`，A4 14 页、16:9 12 页）仅为合成数据，未获真实项目授权；T09 补遗校验与追溯（`requirements/addendum.py`，`replace`/`add`/`delete`），PDF 自动抽取与 OCR 补遗仍为 `not_implemented`；T10 三平台 CI 配置与 pip-audit/许可/gitleaks 门禁已建立（`.github/workflows/ci.yml`），GitHub Actions 未实跑；T12 发布清单、`CHANGELOG.md`、能力台账与治理文件已建立；T13 MSPDI XML 最小切片（Python API，FS/SS/FF/SF、整数工作日）已实现，MPP/XER/日历/实际日期未实现；T14 PDF 表格结构抽取（`ingest --tables`，可选 pdfplumber 后端，跨页续表/合并单元格/评分结构候选）已实现，OCR 表格与评分语义未实现；T15 BoQ 跨单位换算对账（Decimal、量纲冲突阻断、重复/拆分判定）已实现；T16 DXF 图纸几何索引（`ingest --drawings`，图层/单位/块/实体几何，`measurement_allowed=false`）已实现，DWG/标定/精确计量未实现；T17 XLSX 工作表结构抽取（公式/缓存值/合并区域/表头候选）已实现；T18 `init` 生成 `data/samples/` 合成登记样例（来源/证据/要求/评分项/BoQ/活动/日历，schema 校验通过且不计入真实登记）；T19 补遗来源候选（文件名/首段关键词，语义仍由 Agent + T09）；T20 多行表头与评分表列角色映射；T21 活动级多日历排程；T22 OR-Tools RCPSP；T23 贪婪赶工分析；T24 XER 最小自往返；T25 AOA FS 正时距等待虚工作；T26 PDF 自动视觉缺陷预筛。当前全量测试 500 passed, 3 skipped。
- **Phase 5 进行中**：`build --mode document` 已实现配置化 A4 模板、5 套样式 profile、20 个正文组件、章节合并与 PDF 校验；Markdown 支持域内已实现显式拒绝、构建后结构对账与 Typst 注入转义，域外内容报错；`style-import` 可将历史 DOCX 样式映射为项目 profile；T04 已完成（`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符，Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt，容差 ±0.5pt、字号 ±0.1pt，PDF 几何检查写入 `typography_checks`）；未校准字体使用 `word_multiple` 时显式报错；T07 已完成 20 组件长文本与结构性回归（含长 token 溢出修复）；复杂样式继承、图表资产、跨页续表未完成。
- **Phase 6 进行中**：`build --mode visual` 已实现 16:9 页面组装与校验；新增 30 类版式组件与 5 套主题（工程橙/绿色/黑白匿名）；30 版式与 5 套主题已具备；T07 已完成 30 版式与 5 套主题的结构性渲染回归，人工视觉签认未完成；`style-import` 可映射历史 PPTX 页面尺寸与字体样本，母版/主题色深复刻未实现。
- **Phase 7 进行中**：`score` 接入评分规则与报告（严格解析及哈希绑定）；`review` 生成评审任务、P0/P1 闸门、逐页渲染/视觉审核回填（v2 支持 `--reviewer`、`--synthetic` 拒绝与 `--mode document|visual`）、整改问题状态回填；正式 `export` 默认强制逐页审核完成（fail-closed）。
- **Phase 8 进行中**：`export` 正式交付默认 fail-closed 闸门、事务发布与 public/internal manifest 分离、`draft` 隔离、PDF 机器检查（文本/字体/尺寸/元数据/注释）、哈希 manifest 与内部记录；视觉审核 v2 人工逐页回填（PDF SHA 绑定、逐页 PNG、`reviewer` 必填、synthetic 拒绝）；`anonymity` 与 `export --require-anonymity` 排查文本/元数据/注释/附件/书签/文件名中的身份信息，`bid_mode` 强制校验；T07 提供结构性渲染检查，T26 提供 PDF 自动视觉缺陷预筛（空白页/边缘墨迹/文本越界/极小字/重复页），人工视觉签认未完成；重叠/叠印/字体替换/图片内文字、PDF/A、真实工程专家签认未实现。
- **Phase 9 合成案例**：12 页 A4 + 10 页 16:9 全链路通过；T08 另有合成机电暖通基准（A4 14 页、16:9 12 页，合成数据，未获真实项目授权，不冒充真实工程验收）；真实项目、专家签认与整改差异未完成。
- Phase 10–15 未开始或为可选扩展。未实现的能力不会出现在使用说明中。

详细进度与限制见 [`docs/development-status.md`](docs/development-status.md)。

## 环境

- Python >= 3.11（开发机实测 3.14.3）
- [Typst](https://github.com/typst/typst) 0.15.1（固定版本，见 `docs/compatibility.md`）
- 中文字体（SimSun / Source Han Sans 等，按项目授权选择）
- [uv](https://github.com/astral-sh/uv)

## 快速开始

```bash
uv sync --extra dev
uv run pytest

uv run tenderblueprint doctor
uv run tenderblueprint init --project ./my-project --name "某项目技术标"
uv run tenderblueprint ingest --project ./my-project
# 扫描件可加 --ocr（需要 Tesseract 与 pdftoppm）；PDF 表格结构加 --tables（需要 uv sync --extra tables），DXF 几何加 --drawings；多行表头可加 --table-header-rows 2
uv run tenderblueprint ingest --project ./my-project --tables --drawings
uv run tenderblueprint req-import --project ./my-project --file candidates.json --commit
uv run tenderblueprint analyze --project ./my-project
uv run tenderblueprint plan --project ./my-project
uv run tenderblueprint draw --project ./my-project
uv run tenderblueprint personnel --project ./my-project --base-date 2026-12-31
uv run tenderblueprint resume --project ./my-project --base-date 2026-12-31
uv run tenderblueprint procedures --project ./my-project --base-date 2026-12-31
uv run tenderblueprint build --project ./my-project --mode document
uv run tenderblueprint status --project ./my-project
uv run tenderblueprint validate --project ./my-project
```

当前已实现 20 个命令；以上为常用流程，完整列表见 `uv run tenderblueprint --help`。

## 技能安装/卸载

```bash
python scripts/install.py install --target <Harness 技能目录> --dry-run
python scripts/install.py install --target <Harness 技能目录>
python scripts/install.py uninstall --target <Harness 技能目录> --dry-run
python scripts/install.py uninstall --target <Harness 技能目录>
```

默认 dry-run 只预览；安装清单记录文件 sha256，卸载时校验并保留已修改文件（修改文件保留），路径/符号链接有防护；已存在文件拒绝覆盖，需显式 `--force`（先备份）；卸载只删除安装清单内未修改文件。技能目录需按各 Harness 实际规范确认，未实测路径不得标记支持。wheel 安装包含 schemas/templates/skills 资源，`resources.resource_root` 包内优先、源码回退。

### 共享安装（推荐）

一套 Skill + 一套运行时，供所有 Harness 指向同一副本：

```bash
# 1. 共享 Skill 副本
python scripts/install.py install --target ~/.agents/skills/tenderblueprint --force

# 2. 共享运行时（wheel + uv tool）
uv build --wheel --out-dir dist
uv tool install --force dist/tenderblueprint-*.whl
tenderblueprint doctor --json
```

2026-12-11 本机实测的 Skill 发现目录：

| Harness | Skill 目录 | 非交互入口 |
|---|---|---|
| ZCode | `~/.zcode/skills/tenderblueprint` | 当前会话 `Skill` 工具 |
| Claude Code | `~/.claude/skills/tenderblueprint` | `claude -p` |
| OpenCode | `~/.config/opencode/skills/tenderblueprint` | `opencode run --model opencode-go/step-5 --auto` |
| Codex | `~/.codex/skills/tenderblueprint` | `codex exec`（当前沙箱限制运行时） |
| Antigravity | `~/.gemini/antigravity-cli/skills/tenderblueprint`（官方 CLI 目录） | `agy.exe -p`（headless 需 command 权限） |

以上目录可用符号链接指向共享副本，避免多套核心实现。完整证据与限制见 [`docs/harness-compatibility.md`](docs/harness-compatibility.md)。

## PoC

```bash
mkdir -p examples/poc/out
typst compile --root . examples/poc/document/document.typ examples/poc/out/document.pdf
typst compile --root . examples/poc/visual/visual.typ examples/poc/out/visual.pdf
```

结果与缺陷记录：`docs/research/poc-report.md`。

AntV 信息图 PoC（可选，需要 Node/npm）：

```bash
cd examples/poc/antv
npm install --ignore-scripts
node render.cjs
```

详见 `docs/research/antv-infographic.md`。

## 端到端

合成项目完整链路（ingest→…→export）实测见 `docs/research/e2e-phase9.md`。

## 性能

100/300/500 页合成正文实测：约 4.17/7.24/11.26 秒，详见 `docs/research/performance.md`。

## 双模式连续样板

`examples/phase5-demo/` 用同一套活动、资源、平面和信息图资产生成 A4 12 页与 16:9 10 页；构建命令见该目录 README。

## 目录

```text
skills/tenderblueprint/   主 Skill（SKILL.md + references）
src/tenderblueprint/      CLI、状态、Schema、CPM、几何、评分、可选格式适配入口
schemas/                  版本化 JSON Schema（含模型/协同实体）
examples/poc/             Typst 双模式 PoC 与 PDF 检查脚本
docs/research/            上游登记、工具清单、格式矩阵、选型、许可证、PoC 报告
docs/adr/                 架构决策记录
tests/                    单元、基准与回归测试
```

## 文档

- 开发任务书：`docs/requirements/tenderblueprint-taskbook.md`
- 下一阶段任务书（v5 Skills 优先重构 S01–S08）：`docs/requirements/2026-12-11-skill-first-rearchitecture-taskbook.md`；架构决策 `docs/adr/0043-skills-first-architecture.md`，迁移清单 `docs/architecture/skills-first-migration.md`
- 开发状态：`docs/development-status.md`
- 上游登记：`docs/research/upstream-inventory.md`
- AntV 信息图验证：`docs/research/antv-infographic.md`
- 全量工具候选：`docs/research/tool-inventory.md`
- 格式能力矩阵：`docs/research/format-capability-matrix.md`
- 兼容性：`docs/compatibility.md`
- 技术选型：`docs/research/selection-matrix.md`
- 许可证：`docs/research/third-party-licenses.md`

## 许可

MIT，见 `LICENSE`。第三方组件与字体许可见 `docs/research/third-party-licenses.md`。

PyMuPDF 未列入默认依赖（AGPL/PolyForm 许可限制）；`examples/poc/verify_pdf.py` 需要本机另行安装。

---

## English

An engineering tender authoring and review toolkit. It covers tender-document parsing, engineering calculations, drawing generation, Typst document/visual layout, simulated scoring and page-by-page PDF review for construction, MEP, HVAC, plumbing, electrical, fire protection, fit-out, municipal, industrial and EPC projects.

- Phases 0-9: repository survey, core skill + CLI, ingestion (PDF/DOCX/PPTX/XLSX/DXF/TXT, optional OCR), requirement import, strict page-index/config parsing with hash binding, response matrix, CPM scheduling, personnel/procedure checks, document and 16:9 visual builds (Markdown supported domain with explicit rejection, post-build structure reconciliation, Typst injection escaping), scoring and review gates (visual review v2 for document+visual with PDF SHA, per-page PNG, reviewer; synthetic rejected), fail-closed formal export with draft isolation and transactional publish (public/internal manifests split).
- CLI: `doctor`, `init`, `ingest`, `status`, `validate`, `req-import`, `analyze`, `plan`, `draw`, `personnel`, `resume`, `procedures`, `build`, `score`, `review`, `export`, `derive`, `calc` and more (20 commands).
- Environment: Python 3.11+, Typst 0.15.1, uv; `uv sync --extra dev` then `uv run pytest` (500 passed, 3 skipped). Wheel builds force-include schemas/templates/skills. T04 is complete: the `traditional` profile defaults to A4 portrait, SimSun 10.5pt (五号), Word-equivalent 1.25× line spacing and 2-character first-line indent; Typst `leading` 0.9383em corresponds to a measured 17.03pt baseline pitch and 21.0pt indent (tolerance ±0.5pt, font size ±0.1pt), with PDF geometry checks written to the build report `typography_checks`; uncalibrated fonts used with `word_multiple` fail explicitly. T07 adds structural rendering regression for all 20 document components, 30 visual layouts and 5 themes (long-token overflow fixed; no manual visual sign-off). T08 adds a synthetic MEP/HVAC benchmark (A4 14 pages, 16:9 12 pages; synthetic data, no real-project authorisation). T09 adds addendum validation/traceability (`replace`/`add`/`delete`); PDF auto-extraction and OCR addendum remain `not_implemented`. T10 adds a three-platform CI workflow with pip-audit/license/gitleaks gates (GitHub Actions not yet run). T13 adds a minimal MSPDI XML slice (FS/SS/FF/SF, integer workdays; MPP/XER/calendars/actual dates not implemented). T14 adds `ingest --tables` with an optional pdfplumber backend (MIT) for cross-page/merged-cell table structure and scoring-table structure candidates; OCR tables and semantic scoring extraction remain out of scope. T15 adds BoQ cross-unit reconciliation (`engineering/boq_reconcile.py`; Decimal arithmetic, dimension/base-unit conflicts block totals, duplicate vs multi-zone split semantics). T16 adds a DXF geometry index (`ingest --drawings`: layers, header units, blocks/xrefs, 15 entity types with stable IDs; calibration and measurement remain disallowed, DWG not supported). T17 adds XLSX worksheet structure extraction (`ingest/sheets.py`: formulas separated from cached values, merged-range anchors/covered cells, header candidates; no semantic column mapping or BoQ ingestion). T18 makes `init` write schema-valid synthetic registry samples to `data/samples/` (sources/evidence/requirements/criteria/BoQ/activities/calendars) that are excluded from real registries. T19 adds addendum-source candidate detection (`requirements/addendum_extract.py`; filename/first-page keywords, semantic entries still require the Agent and T09 validation). T20 adds multi-row table headers (`ingest --table-header-rows`) and deterministic scoring-column mapping (`requirements/scoring_table.py`; structure only, no criteria creation). T21 adds activity-level multi-calendar scheduling (per-activity calendars, FS/SS/FF/SF with lag, backward pass and float). T22 adds an optional OR-Tools CP-SAT RCPSP solver (`solver` extra; OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN, time limit and seed). T23 adds a greedy duration-crashing analysis (explicitly non-optimal). T24 adds a minimal XER export/import round-trip (not verified with Primavera P6; MPP not supported). T25 adds AOA support for positive FS lag via wait dummies (negative lag and SS/FF/SF remain rejected). T26 adds machine PDF visual-defect prescreening (blank pages, edge ink, text outside page, tiny text, duplicate pages; prescreen only, no overlap/overprint/font-substitution/PDF-A). Automatic overlap/overprint detection, image-text/logo checks, PDF/A and real-project expert sign-off are not implemented.
- Install as a harness skill: `python scripts/install.py install --target <skills-dir>`.

Current limits are documented in `docs/development-status.md`.
