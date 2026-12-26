# 变更记录

## 0.4.0

新增 `books index/list/search/show`。本地 Markdown 参考书可按专业和书号检索，按行号回读并核验来源哈希。

本文件记录 TenderBlueprint 的版本变更。格式参考 [Keep a Changelog](https://keepachangelog.com/)，版本号遵循 [语义化版本](https://semver.org/)。

发布日期、签名与校验和须由维护者在正式发布时填入；本文件不预填未发布的日期、签名或哈希。

## [Unreleased]

### 0.3.0 开发版

- Windows x64 可启用卖鱼佬 CAD 独立版本管理。每次 CLI 启动检查官方稳定版，校验程序和源码包后切换。离线时沿用本机版本。
- 图纸导入使用 `inspect --full` 读取完整文字和尺寸，保留降级待核标记。

### 0.2.0 开发版 · S114–S119

- `ingest --cad` 联动本机买鱼佬 CAD 读取 DWG/DXF。`build --prepare-only` 核对资料并组稿，`build --prepare --strict` 继续编译并检查阻塞项。

从 0.1.0 顺延。增加可追溯的 A4 组稿入口、实页响应索引、日历与人员资料复核、分节计页、续表和逐页退回记录。旧工程继续按全册计页。使用新版重新构建并审核后再正式导出。操作及样例见技能手册 content-authoring.md。

- S22a 保护与基线：`workflow/state.py` 支持显式缓存根位于禁止根内并迁移旧缓存（`project-state.json` 证明），禁止根/输入根/主目录/链接逃逸仍拒绝；`requirements/matrix.py` 在证据来源删除或不可用时判 `evidence_complete=false`、强制覆盖 0 并新增 `evidence_source_missing`；两个 E2E 脚本改为暂存构建成功后发布，失败保留上一成功版本；默认缓存可生成且幂等，输入目录树哈希不变。
- S22b 历史资料结构提取：新增 `src/tenderblueprint/distill/`（Python API，无新增 CLI，ADR-0044）与 `schemas/distilled-source.schema.json`；来源表按 SHA-256 稳定 ID 登记并把旧格式/压缩包/图片缺口单列；DOCX 标题树/目录分离/表格跨度/图题/图片关系、PDF 页与文本块/无文本页/图表候选/多栏存疑、PPTX 形状坐标/图注/整页位图待核、XLSX 复用 T17 公式与缓存值；只做结构不做语义蒸馏，20 例合成夹具。
- S22c 最小可复制 Typst 工程：新增 `examples/template-document-min/` 与 `examples/template-visual-min/`，复制到仓库外仅执行 `typst compile main.typ` 即出 PDF（本机文字型 6 页、图册型 7 页）；新增 `docs/templates/minimal-examples.md` 接口与缺口清单及 `tests/test_min_templates.py` 5 例；修复 `tb-cover` 竖条遮挡标题；合并后全量 812 passed, 8 skipped。
- S22d 发布与守卫加固：三个 E2E 改同父目录备份交换发布，失败恢复旧版并保留暂存；`cache_roots` 只认固定缓存根，`dest.parent` 不再参与禁止根豁免；旧缓存须通过 project-state schema 校验；`reset_project_output_directory` 拒绝 `./input`/`INPUT`/`x/../input`/空路径；原始词法路径逐组件检查符号链接/junction；`tests/test_cleanup_guard.py` 29 例、`tests/test_s22a_baseline.py` 17 例。
- S22e 矩阵与提取器加固：响应矩阵成功后临时文件 + `os.replace`，坏输入保留上一版；`criterion_evidence_source_missing` 改 error 并入 blockers；来源文件存在/哈希核对作为 warning；`register_source` 256 MiB 上限、合并区面积限幅、XLSX 只读流式读取、PDF `extract_failed`/图片失败 flag；`source=` 直调须 path/sha256/source_id 全匹配；`tests/test_s22e_regressions.py` 8 例。
- S23a 模块蒸馏与屋面防水试点：新增 `distill/modules.py` 与 `schemas/distill-module.schema.json`（ADR-0045），reusable 闸门、语义比较、参数绑定、残留扫描与 workspace 原子发布加固；合成 A–D 生成 `roof.waterproof` 7 块、涂料互斥分支与雨季模块，差异表 13 行，文字型样稿仓外编译 A4 3 页；`tests/test_distill_modules.py` 31 例、`tests/test_s23_roof_pilot.py` 7 例。
- S23b 四试点扩展：新增成品保护 5 块、质量通病 4 块与局修补/返工互斥分支、雨季扩写 6 块；工作区 7 模块，招标甲选屋面+成品保护、招标乙选涂料+雨季；D01/D02/D11 反例与 A4 4 页样稿；`tests/test_s23_three_pilots.py` 7 例；合并后全量 891 passed, 8 skipped。
- S24 条件分支与图册型：新增 `distill/album.py`、`typesetting/album.py`（ADR-0046）；按模块条件选材与互斥 fail-closed，规划封面/目录/章节/工序/清单/表格/指标/整页大图 16:9 页型；同一项目数据生成 CPM 横道与平面示意并供文字型共用；缺图诊断含视图/图位/影响页，超限拆页或显式报错；`examples/distill-roof/album/` 招标甲 10 页、乙 9 页仓外编译；`tests/test_s24_album.py` 18 例；合并后全量 909 passed, 8 skipped。
- S25a 自足内容包：新增 `distill/package.py`、`scripts/distill_package.py`（不注册 CLI，ADR-0047）；`releases/<版本>/` 与 `current.json`、manifest 模块/资产哈希、原子构建发布；公开合成包拒绝私有来源/路径/批注/资产；目录与 zip/tar 导入导出含路径穿越/链接/成员/体积限制；撤销退出可用目录并报告依赖，回退应用累计撤销；隐藏工作区后仅凭包重建 catalog/检索；`tests/test_s25_package.py` 30 passed, 1 skipped。
- S25b 双模式组件手册：新增 `docs/components/document.md`（20 组件）、`visual.md`（31 版式）与索引；逐项记录调用、字段、默认值、尺寸约束、示例与常见故障；62 个 `tb-*` 符号与相对链接核对无缺失；合并后全量 939 passed, 9 skipped。
- S26 按标组稿：新增 `distill/compose.py`、`catalog_coverage.py`（Python API，无新增 CLI，ADR-0048）；任意项目 request 生成文字型章节与图册清单页，文字/图册共享选材与绑定；requirement→module/block/page coverage、pending、gaps，强制未响应阻断；42 类覆盖 4/42 可用、38 缺口；`examples/compose-sample/` 文字 4 页、图册 13 页仓外编译；`tests/test_s26_compose.py` 18 例；合并后全量 957 passed, 9 skipped。
- Phase 11 原生可编辑格式：新增 DOCX/PPTX/DXF 原生输出与读回对账（python-docx 1.2.0、python-pptx 1.0.2、ezdxf 1.4.5），修正 MSPDI 依赖码为 FF=0/FS=1/SF=2/SS=3；`tests/test_native_formats.py` 14 例；目标软件打开 pending。
- Phase 12 MPP/DWG 适配：新增 `mpp_adapter.py`（MPXJ 16.12.0 + JPype1 1.8.1，`mpp` extra）与 `dwg_adapter.py`（LibreDWG/ODA 子进程，DXF 审计）；MPP/DWG 写回恒 `not_implemented`，授权/真实样本阻塞；29 passed, 3 skipped。
- Phase 13 IFC/STEP 与 Phase 14 BIM 协同：新增 `models/` IFC 源登记、层级、Pset/Qto、mesh、SVG、一致性、碰撞/净高/量算/版本差异/4D（ifcopenshell 0.9.0.post1 族、trimesh、python-fcl），`bim`/`cad`/`bim-coordination` optional extras；53 例测试。
- Phase 15 点云与商业探针：新增 `pointcloud/` LAS/LAZ/PLY/PCD、scale/offset、密度、降采样、FPFH+ICP、缺口 SVG 与 `commercial_adapters.py` 只读探针；`pointcloud` extra；33 例测试；商业宿主未安装/未授权。
- S28–S32 书籍 OCR 与蒸馏：S28 四根 42 件/18,822 页清册与路由、S29 Ollama PaddleOCR-VL 4/4 调试页、S30 合成方法卡、S31 按招标调用与双模式、S32 K01–K08 运行器；K01/K04/K07/K08 passed，K02/K03/K05/K06 pending；并行分支独立工作树并合入 main，main 全量 1181 passed, 13 skipped。
- S27 断源盲验与综合验收：新增 `scripts/e2e/run_s27_acceptance.py`、`tests/test_s27_acceptance.py`、`docs/s27-acceptance.md`；A 盲验 35/35、B 断源 23/23、C 修订冲突 13/13、D 撤销回退 9/9、E 私有隔离 70/70，D01–D12 覆盖，H 人工项 0/3 pending；13 例测试；main 全量 1194 passed, 13 skipped；wheel 仓外安装 doctor exit 0。
- T12 发布与治理文档：新增本文件、`docs/release-checklist.md`、`docs/capability-registry.md`、`CONTRIBUTING.md`、`SECURITY.md`，以及 `scripts/docs/check_capabilities.py` 能力一致性校验脚本。尚未创建 GitHub Release/tag。
- T14 PDF 表格结构抽取：新增可选 extra `tables`（pdfplumber 0.11.11，MIT）与 `ingest --tables [--table-strategy lines|text]`；支持跨页续表合并、合并单元格跨度与被覆盖格、评分表结构候选（`analysis/tables/`）；OCR 表格、多行表头与评分语义抽取未实现（ADR-0028）。
- T15 BoQ 跨单位换算对账：新增 `engineering/boq_reconcile.py`（Python API，无新增 CLI）；Decimal 换算、同量纲基准汇总、量纲/基准冲突阻断、未知单位/缺因子/数量无效、重复与多区域拆分判定，报告 `analysis/boq-reconciliation.json`（ADR-0029）。
- T16 DXF 图纸几何索引：新增 `ingest --drawings` 与 `ingest/drawings.py`；图层、`$INSUNITS`/`$MEASUREMENT`、extents、块/xref 登记、15 类实体几何与稳定 ID，`measurement_allowed=false`；DWG、标定、精确计量未实现（ADR-0030）。
- T17 XLSX 工作表结构抽取：新增 `ingest/sheets.py`（Python API，无新增 CLI）；公式与缓存值分离、合并区域锚点/covered_by、表头候选、日期 ISO、错误值标记，单表 200000 单元格上限显式截断；语义列映射与 BoQ 入库未实现（ADR-0031）。
- T18 init 登记样例：`init` 生成 `data/samples/` 合成样例（来源/证据/要求/评分项/BoQ/活动/日历 + README），模板位于 `templates/project-samples/`，样例经 schema 校验且不计入真实登记；缺模板报 `samples_missing`（ADR-0032）。
- T19 补遗来源候选：新增 `requirements/addendum_extract.py`（Python API，无新增 CLI）；文件名/首段关键词识别，报告 `analysis/addendum-sources.json`，仅候选不抽取语义（ADR-0033）。
- T20 多行表头与评分列映射：`ingest --table-header-rows` 支持自动两行/显式 1–3 行表头；新增 `requirements/scoring_table.py` 映射序号/评分项/分值/评分标准列，Decimal 分值，不生成 criteria（ADR-0034）。
- T21 多日历排程：新增 `planning/multi_calendar.py`；活动级日历、FS/SS/FF/SF+正负 lag、节假日/调休、后推时差与关键路径；单日历路径回归（ADR-0035）。
- T22 OR-Tools RCPSP：新增 optional extra `solver`（ortools）与 `planning/rcpsp.py`；CP-SAT 资源约束、依赖+lag、makespan 最小化、OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN、时间上限与 seed；无 CLI（ADR-0036）。
- T23 赶工分析：新增 `planning/crashing.py`；关键路径成本斜率贪婪压缩、逐步记录、目标/成本上限/不可达状态，明确非最优（ADR-0037）。
- T24 XER 最小交换：新增 `interchange/xer.py`（Python API，无新增 CLI）；六表导出与自导入往返、FS/SS/FF/SF、1 工作日=8 小时；未以 Primavera P6 验证（ADR-0038）。
- T25 双代号正时距：`graphics/aoa.py` 支持 FS 正 lag 的等待虚工作并计入事件时间；负 lag/SS/FF/SF 仍显式拒绝（ADR-0039）。
- T26 PDF 视觉缺陷预筛：新增 `quality/defects.py`（Python API，无新增 CLI）；空白页、边缘墨迹、文本越界、极小字号、重复页；固定机器预筛范围，不替代人工逐页审核（ADR-0040）。
- v5 Skills 优先重构（2026-12-11）：
  - S01 架构与基线：ADR-0043、`docs/architecture/skills-first-migration.md`；CI 迁移到 Windows 真实编译门禁（Typst 0.15.1 + Noto Serif/Sans SC + Poppler 固定版本），六组矩阵 + compile + wheel + security 全绿；字体字族/Identity-H 匹配与 `font_found=False` → unverified；当前全量 694 passed, 8 skipped。
  - S02 本地参考库：新增 `reflib`（多根私有配置、只读增量索引、脱敏检索）与 `skills/tenderblueprint/scripts/reflib.py`；真实路径/文件名/摘录只存本机，不入 Git。
  - S03 主 Skill 与安装契约：`SKILL.md` 缩减为 123 行路由式入口，新增 `tool-usage.md`、`reference-library.md`、`run_tenderblueprint.py`；wheel/安装资源定位与源分发一致性验证。
  - S04 规范与专业知识：新增 `standards-index.md`、`discipline-index.md`、施工组织/流水/工程图/劳动力/平面手册与 `disciplines/hvac-mechanical.md`（HV-01～HV-10）、`building.md`、`renovation.md`；未核实规范号/数值一律待核实。
  - S05 工作包流水资源：新增 `planning/work_packages.py` 与两套合成案例 `examples/flow-hvac`、`examples/flow-building-renovation`；WBS/流水/交接/劳动力四件套，手算与 blocked/infeasible/unknown 负例。
  - S06 双模式正文：新增 `scripts/e2e/run_content_slice.py`、`content-brief.json`、`content-authoring.md`；flow-hvac A4 13 页/16:9 12 页，变参 b A4 14 页、完成日与峰值随动；全部 synthetic/draft。
  - S07 机器预筛与门禁：`review/machine-prescreen.json` 绑定 PDF SHA；error/unavailable 阻断、warning/unknown 待核；正式导出仍要求逐页视觉审核与角色签审（ADR-0042）。
  - S08 验收与文档：更新能力台账、状态、发布清单与兼容性；ZCode 本会话为开发证据，Codex/Claude Code 等原生发现未实测。

## [0.1.0] - Alpha（未正式发布）

状态说明：`pyproject.toml` 版本为 `0.1.0`，分类为 `Development Status :: 3 - Alpha`。本节记录当前代码已具备的能力与已知限制，未正式发布，无签名、无正式发布日期。

### 已实现能力

- 项目初始化、状态与任务锁、原子写入：`init`、`status`，33 个 JSON Schema 与引用完整性校验（`validate`），环境检查（`doctor`）。
- 资料索引与文本层提取：`ingest` 索引 `input/` 并登记 SHA-256；PDF 文本层逐页提取，DOCX/PPTX/XLSX/DXF/TXT 基础读取；可选 Tesseract OCR（`--ocr`，需本机 Tesseract 与 pdftoppm，结果需人工复核）。
- 招标要求管理：`req-import` 接收 Agent 产出的 MAND/TPL/REQ/SCORE/DISQ 候选并校验来源、页码、原文摘录、分值与冲突；`analyze` 生成响应矩阵与覆盖诊断。页码索引、配置与响应矩阵严格解析及哈希绑定，`bid_mode` 强制校验（`unknowns` 仅 `image_unscanned` 豁免）。
- 进度与资源：`plan` 实现整数工作日 CPM、关键路径、资源峰值与限额；`--start-date/--calendar` 单日历日期映射（周末、节假日、调休）；`--level-resources` 在总时差内做局部资源平衡（不保证最优）。
- 图形输出：`draw` 输出横道图、单代号网络图、FS/零时距双代号网络图与施工平面 SVG（含几何检查）。
- 人员与手续：`personnel` 资格矩阵、证书有效期与组织架构 SVG；`procedures` 手续适用性、时限、时间轴与流程图；`resume` 输出 JSON/Typst/PDF 简历，公开版与内部版分离。
- 样式导入：`style-import` 将历史 DOCX/PPTX 基础样式映射为 Typst profile。
- Typst 双模式构建：`build --mode document` 配置化 A4 模板、5 套 profile、20 个正文组件；`build --mode visual` 16:9 页面组装、30 类版式组件、5 套主题。Markdown 仅支持域内结构，域外内容显式拒绝；构建后结构对账与 Typst 注入转义。
- 排版校准（T04）：`traditional` 默认 A4 纵向、宋体五号 10.5 pt、Word 等效 1.25 倍行距、首行缩进 2 字符；Typst `leading` 0.9383 em 对应实测基线距 17.03 pt、缩进 21.0 pt（容差 ±0.5 pt，字号 ±0.1 pt），PDF 几何检查写入 build report `typography_checks`；未校准字体使用 `word_multiple` 时显式报错。
- 评分与评审：`score` 汇总评分（封顶、互斥、取最高、未知区间，严格解析与哈希绑定）；`review` 分角色任务、P0/P1 闸门与视觉审核 v2（`--reviewer` 必填、`--synthetic` 被正式导出拒绝、`--mode document|visual`）。
- 正式导出（fail-closed）：`export` 默认强制逐页视觉审核通过后才发布，`--draft` 隔离到 `deliverables/draft/` 并标记 DRAFT；事务发布、public/internal manifest 分离；`anonymity` 与 `export --require-anonymity` 排查文本、元数据、注释、附件、书签与文件名中的身份信息。
- wheel 打包：force-include schemas/templates/skills，`resources.resource_root` 包内优先、源码回退；仓外 venv 双模式构建已验证。
- 安装完整性（T11）：安装 manifest 记录 sha256，卸载校验并保留已修改文件，路径与符号链接防护，已存在文件需 `--force` 且先备份。
- 审计整改已完成：T01–T03（正式导出 fail-closed、严格解析与哈希绑定、视觉审核 v2、事务发布与 manifest 分离）、T04（排版校准）、T05（Markdown 支持域与显式拒绝、结构对账、注入转义）、T06（wheel 资源打包）、T11（安装完整性）。

### 已知限制

- Alpha 阶段，未经真实工程项目验证，不宣称生产可用；真实工程专家签认、独立评审与整改复评未完成，模拟分不等于评委得分。
- 招标语义抽取由 Agent 承担，`req-import` 只做结构化校验：跨页评分表结构化抽取、补遗自动比对、复杂表格结构还原、图纸几何提取未实现。
- 进度资源：多日历、班次、时区、OR-Tools RCPSP 最优求解、赶工与工期压缩、双代号支持域扩展未实现。
- 排版：复杂样式继承、图表资产、跨页续表、目录页码映射未完成；图片型多尺寸与旧 PPTX 母版、主题色深复刻未实现。
- 视觉审核与暗标：自动视觉缺陷识别、Logo/照片/扫描图内文字排查、PDF/A 验证未实现；`anonymity` 未命中不证明暗标合规。
- 格式与平台：DOCX/PPTX/XLSX/DXF/MSPDI/XER 可编辑输出、MPP/DWG 原生读写、IFC/BIM/STEP/点云与 4D/5D 未实现（Phase 11–15 可选扩展）；跨平台与多 Harness 矩阵未实测（Windows 11 + Python 3.14.3 为主要验证环境，Python 3.11–3.13、macOS、Linux 未验证）。
- 性能数据为合成正文实测（100/300/500 页约 4.17/7.24/11.26 秒，见 `docs/research/performance.md`），非本轮复跑结果，不作为 SLA。

### 测试基线

- 文档记录基线：273 passed, 3 skipped（3 项 skip 为 `tests/test_install.py` 符号链接用例，当前环境无法创建符号链接，Windows 需开发者模式或提权）。发布前须按 `docs/release-checklist.md` 复跑确认。

## 版本说明

- 后续版本变更按版本分节记录，含新增、变更、弃用、移除、修复与安全修复。
- 正式发布时由维护者补充发布日期、校验和与签名信息，并按 `docs/release-checklist.md` 完成人工签认。
