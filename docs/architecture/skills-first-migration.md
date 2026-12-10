# Skills-first 迁移清单（S01）

- 日期：2026-12-11（S01 架构收口）
- 依据：`docs/requirements/2026-12-11-skill-first-rearchitecture-taskbook.md`（v5）§2 目标架构、§11 批次 S01–S08；决策见 `docs/adr/0043-skills-first-architecture.md`
- 基线：`main@f88531e` + S01 基线修复（commit `1ecd1d7`，分支 `ci/r3-02b-windows-compile`）

状态词：保留＝不重写、复验即可；改造＝在现有文件上增量修改；新增＝本批次新建；
冻结＝保留实现与限制声明，本轮不推进、不宣称支持。负责人按 v5 §11 批次。

## 1. Skill 本体（`skills/tenderblueprint/`）

| 路径 | 现状 | 迁移状态 | 批次 |
|---|---|---|---|
| `SKILL.md`（当前 132 行） | 能力清单 + 14 阶段 workflow + 19 命令表；`uv run` 假定仓库根目录 | 改造：缩为路由/契约/停机恢复手册（≤250 行实测为准），命令细节移 `tool-usage.md` | S03 |
| `references/workflow.md` | 14 阶段、每阶段用户确认 | 改造：一次授权连续执行，确需裁决才停；保留阶段门与恢复 | S03 |
| `references/tender-analysis.md` | 招标/评分/格式基础 | 改造：补事实台账、补遗追溯、评分响应组织 | S03/S06 |
| `references/evidence-model.md` | 证据模型 | 保留，S04/S07 按需增补规范来源字段 | S04/S07 |
| `references/scoring-review.md` | 评分与评审协议 | 保留，S07 接闭环验收 | S07 |
| `references/typst-document.md` | 文字型排版说明 | 保留，S06 按真实内页方法增补 | S06 |
| `references/typst-visual.md` | 图片型排版说明 | 保留，S06 按真实图册内页方法增补 | S06 |
| `references/infographic.md` | AntV 信息图说明 | 保留（可选后端），S05 图解路由时复核 | S05 |
| `references/spatial-modeling.md` | 三维/模型协同 | 冻结：可选能力，不阻塞核心 | — |
| `references/tool-usage.md` | 不存在 | 新增：工具定位、依赖、失败码与产物契约（调用工具前读 `doctor`/`derive --list`） | S03 |
| `references/reference-library.md` | 不存在 | 新增：本地参考根配置、只读清点、索引字段、隐私与授权边界（v5 §3） | S02/S03 |
| `references/content-authoring.md` | 不存在 | 新增：章节 brief、分章正文、工程表达结构 | S06 |
| `references/construction-organization.md` | 不存在 | 新增：总体部署、施工段、工作面划分 | S04/S05 |
| `references/flow-construction.md` | 不存在 | 新增：流水组织、节拍/步距、专业穿插与工序交接表 | S04/S05 |
| `references/schedule-planning.md` | 不存在 | 新增：WBS、工期估算来源、CPM/日历/关键路径使用域 | S05 |
| `references/labor-resources.md` | 不存在 | 新增：工种/班组/工日、机械材料与资源峰值口径 | S05 |
| `references/site-layout.md` | 不存在 | 新增：分阶段总平面、标定状态与计量限制 | S05 |
| `references/engineering-graphics.md` | 不存在 | 新增：CeTZ/SVG/DXF 与信息图后端选型、资产清单 | S05 |
| `references/personnel-procedures.md` | 不存在 | 新增：简历/组织/政府手续的证据与核实口径 | S04 |
| `references/standards-index.md` | 不存在 | 新增：规范索引入口（编号/版本/效力/适用性/核实日期） | S04 |
| `references/discipline-index.md`、`references/disciplines/` | 不存在 | 新增：专业知识路由与分册（暖通机电、房建、装修改造优先） | S04 |
| `scripts/README.md` | 仅说明 | 改造：随薄调用器落地更新调用约定 | S03 |
| `scripts/run_tenderblueprint.py`（薄调用器） | 不存在；SKILL.md 未引用任何 runner（S01 已核对） | 新增（S03）：定位已安装 `tenderblueprint` 可执行文件或显式运行时路径，独立工程目录可调用；不假定 cwd 为源码仓库 | S03 |
| `assets/README.md` | 仅说明 | 改造：模板入口、合法合成示例与资源清单约定；不复制第二套维护源 | S03 |

说明：S01 不新增薄调用器。理由见 ADR-0043 §2：定位策略（wheel 可执行文件 /
显式路径 / uv 工具）属 S03 契约设计，S01 只登记、不预支实现，避免与 S03
分支冲突；`scripts/install.py` 的 `collect()` 已自动收集 Skill 目录全部普通
文件，新增脚本将随安装分发，无需改安装器收集逻辑（如改收集规则再在 S03 处理）。

## 2. 确定性运行时（`src/tenderblueprint/`）

| 模块 | 现状 | 状态 | 批次 |
|---|---|---|---|
| `cli.py`（19 命令，含 `derive`） | 保留；doctor 字体清单 S01 增 Noto 家族 | 保留（后台工具契约） | — |
| `resources.py`、`schema.py` | 包内优先/源码回退资源定位 | 保留；仓外调用一致性测试归 S03 | S03 |
| `ingest/`（indexer/tables/sheets/drawings/ocr/docx_style/pptx_style） | 索引、文本层、表格结构、XLSX 结构、DXF 几何、OCR 可选 | 保留；参考库扫描复用索引器，不另建 | S02 |
| `requirements/`（导入校验、响应矩阵、补遗 T09/T19/T20） | 候选校验与追溯已实现，语义仍 Agent 产出 | 保留 | — |
| `planning/`（cpm/multi_calendar/leveling/resources/rcpsp/crashing/plan） | CPM、多日历、RCPSP、赶工已实现 | 保留；S05 补工作包策划衔接，不重做算法 | S05 |
| `engineering/`（boq_reconcile/geometry） | BoQ 对账、几何校验 | 保留 | — |
| `graphics/`（schedule/draw/site/aoa/org/procedures） | 横道图/网络图/平面 SVG 等 | 保留；S05 补流水与交接图路由 | S05 |
| `typesetting/`（document/visual/style_map） | 双模式 Typst 构建、Markdown 支持域、排版几何判定 | 保留；S01 修 `font_found=False` 直接 unverified、增 Noto Serif SC 校准；S06 增连续正文/跨页续表完善 | S06 |
| `evaluation/`（scoring/review/report） | 评分汇总、评审门禁、视觉审核 v2 | 保留，S07 闭环复验 | S07 |
| `quality/`（render/defects） | 逐页渲染、PDF 缺陷机器预筛 | 保留；不替代人工视觉审查 | S07 |
| `workflow/`（state/derive） | 项目状态、统一派生入口 | 保留；阶段门改造登记在 workflow 手册（S03），状态机不重写 | S03 |
| `interchange/`（mspdi/xer） | 最小交换切片自往返，未以真实软件复验 | 冻结（按需调用，不宣称兼容结论） | — |

明确不迁移/不删除：上述任何模块、算法与公开 CLI 契约。S02–S08 只在既有
入口上增加调用方与知识，不删除实现、不改既有 JSON 字段语义。

## 3. 模板、Schema 与 CLI

| 对象 | 现状 | 状态 | 批次 |
|---|---|---|---|
| `templates/document/`（base/components/profiles） | 文字型组件与 profile 为唯一维护源 | 保留；S06 按历史内页方法增补续表/题注/绑定等 | S06 |
| `templates/visual/`（base/layouts/themes） | 版式与 5 主题为唯一维护源 | 保留；S06 按历史图册方法增补页面规划 | S06 |
| `templates/project-samples/` | `init` 合成登记样例源 | 保留 | — |
| `schemas/`（35 个 schema 文件） | 数据契约 | 保留，最小扩展须过兼容测试 | S02–S07 按需 |
| CLI 19 命令（doctor…derive） | 全部有实现与测试；S01 补台账登记 | 保留为后台契约，不再以命令数增长为目标 | — |
| `docs/requirements/tenderblueprint-taskbook.md` | 旧需求事实源 | 保留原文，只加 v5 指针行（S01 已办） | S01 |

## 4. 安装、wheel 与分发

| 对象 | 现状 | 状态 | 批次 |
|---|---|---|---|
| `scripts/install.py` | manifest sha256、修改保留、备份、路径/链接防护 | 保留；薄调用器模式与升级保留用户配置的实测归 S03 | S03 |
| wheel（force-include schemas/templates/skills） | 包内资源定位已实现 | 保留；仓外工程目录调用实测归 S03，CI wheel 门禁已迁 Windows（S01） | S03 |
| `pyproject.toml` extras | solver/tables/ingest/geometry/render/dev 等可选组 | 保留；不强制用户安装全部 extras | — |
| 字体/Poppler 等外部工具 | 本地字体不分发；CI 在 job 内下载开源 Noto/Poppler（S01） | 保留此纪律：用户侧缺失显式报错，不静默下载不明软件 | S03/S08 |

## 5. 测试与 CI

| 对象 | 现状 | 状态 | 批次 |
|---|---|---|---|
| `tests/`（47 个测试文件） | 全量本地通过（S01：见当次运行记录）；字体相关用例含显式 skipif | 保留；跨页表用例 S01 改字体无关结构断言，长文用例缺 SimSun 时显式 skip | 持续 |
| `.github/workflows/ci.yml` | 六组矩阵三平台 + compile/wheel（windows-latest 真实编译）+ security | 保留；R3-02b 已完成（S01） | — |
| `docs/ci-skip-matrix.md` | skip 分类与原因台账 | 保留，环境变更时同步更新（S01 已同步 Noto/Windows 门禁口径） | 持续 |
| 合成案例（benchmark-hvac/phase5-demo/poc） | 双模式合成贯通证据 | 保留；S05/S06 新合成案例须参数可变、非预写章节复用 | S05/S06 |

## 6. 冻结与不迁移清单（显式）

以下实现保留在仓库中，本轮不删除、不迁移、不宣称支持完成：

- `interchange/mspdi.py`、`interchange/xer.py`：最小切片，未以 MS Project/
  Primavera P6 复验；MPP 原生格式按 `not_implemented`。
- `references/spatial-modeling.md` 及三维/BIM/点云相关研究结论：冻结可选。
- DWG 读取、图纸标定与精确计量；PDF/A 输出；真实专家签认与正式签审流程。
- OCR 补遗/OCR 表格语义、班次/时区日历、RCPSP 与多日历联合优化。
- 旧 DOC/PPT 深度解析、商业 SDK 与第三方 Skill 整包引入。

## 7. S01 收口项核对

- [x] 合并 `main@f88531e`（v5 任务书）入分支基线。
- [x] compile/wheel 迁 `windows-latest`；Windows 下载 Noto Serif SC
  （Serif2.003/`14_NotoSerifSC.zip`）与 Noto Sans SC（Sans2.004/
  `18_NotoSansSC.zip`），`TYPST_FONT_PATHS` 加载；矩阵 Windows/macOS 同步
  备 Noto 回退字体（Ubuntu 保持 apt Noto CJK）。
- [x] Poppler v26.09.0-0 下载并加入 PATH（compile/wheel）。
- [x] doctor `REQUIRED_FONTS` 增 Noto Serif/Sans SC 与对应 CJK SC 家族。
- [x] `_typography_verdict` 在 `font_found=False` 时直接 `unverified`。
- [x] `FONT_TYPOGRAPHY_CALIBRATION` 增 `noto serif sc`（0.7290，仅
  `typst_leading`，不冒充宋体）。
- [x] 跨页表用例改字体无关结构断言；长文用例缺 SimSun 时显式 skip；
  pypdfium2 版本改 `importlib.metadata`（CI 断言行）。
- [x] 能力台账补 `derive` 登记（19 命令口径一致，`check_capabilities.py` 通过）。
- [x] ADR-0043 与本清单；v5 入口指针加入 AGENTS/README/主任务书索引。
- [ ] 薄调用器/运行时定位：登记于 §1，归 S03（条件未触发：SKILL.md 无
  runner 引用，见 §1 说明）。
- [ ] 本地参考库真实路径核实、规范现行性核实、跨 Harness 实测：按 v5
  §3/§4/§9 分别归 S02/S04/S08，S01 不冒充完成。
