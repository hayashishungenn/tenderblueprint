# 能力台账

以当前代码与 CLI 为准登记已实现、部分实现与未实现能力。判定标准：命令在 `src/tenderblueprint/cli.py` 的 parser 中注册，且有对应实现与测试。

当前结论：0.1.0 Alpha，核心链路可用（合成案例贯通），未做真实工程项目验证，不宣称生产可用。未经真实工程签认前，不得宣称可无人复核地正式投标。当前全量测试 1194 passed, 13 skipped（S27 合并后实测，336.07s；13 项为 Windows 符号链接权限与真实 OCR 标记；历史快照 1181/13、957/9、939/9、909/8、891/8、812/8、778/8、500/3 等为旧基线，不再作为当前数字）。

## CLI 命令（共 20 个）

`doctor`、`init`、`ingest`、`req-import`、`style-import`、`analyze`、`plan`、`draw`、`personnel`、`resume`、`procedures`、`build`、`score`、`review`、`anonymity`、`export`、`status`、`validate`、`derive`、`calc`。

数量与清单由 `scripts/docs/check_capabilities.py` 校验（parser 对照 README、AGENTS、主 SKILL）。完整用法以 `uv run tenderblueprint --help` 为准。

## 已实现

| 能力 | 入口 | 说明与限制 |
|---|---|---|
| 环境检查 | `doctor` | Python、jsonschema、Typst（固定 0.15.1）、字体与可选依赖检查 |
| 项目初始化与状态 | `init`、`status` | 项目目录、状态文件、任务锁、原子写入；`init` 生成空登记文件与 `data/samples/` 合成样例 |
| Schema 与引用校验 | `validate` | 35 个已注册 JSON Schema，引用完整性、输入哈希校验；`schemas/distilled-source.schema.json` 与 `schemas/distill-module.schema.json` 已随包分发但未接入 `validate` 注册表（S22b/S23a） |
| 资料索引与文本层 | `ingest` | `input/` 索引与 SHA-256；PDF 文本层逐页提取；DOCX/PPTX/XLSX/DXF/TXT 基础读取；可选 OCR（`--ocr`，默认 `auto`：优先本地回环 Ollama PaddleOCR-VL，未运行则回退 Tesseract；`--ocr-backend paddle_ollama|tesseract`、`--ocr-model`、`--ocr-base-url`、`--ocr-dpi`；PDF 渲染优先 `pypdfium2`，回退 `pdftoppm`；回环强制校验与禁用重定向，OCR 产物标记需人工复核）；`--tables`（extra: tables 的 pdfplumber）抽取表格结构、跨页续表与评分结构候选；`--drawings`（ezdxf）抽取 DXF 图层/单位/块/实体几何索引；`--convert-legacy` 经本机 LibreOffice Headless（`soffice`）将 `.doc`/`.ppt`/`.xls` 隔离转换为 `.docx`/`.pptx`/`.xlsx` 至 `analysis/converted/` 并复用现代提取器（记录 `converted_from`/`converted_path`/`converter`，缺 soffice 时降级 `unsupported`） |
| 要求候选导入 | `req-import` | 接收 Agent 产出的 MAND/TPL/REQ/SCORE/DISQ 候选，校验来源、页码、原文摘录、分值与冲突，生成证据；不内置语义抽取 |
| 响应矩阵与覆盖诊断 | `analyze` | 强制与评分覆盖、冲突、待澄清、缺资料、清单单位与编码检查；页码索引、配置与响应矩阵严格解析及哈希绑定，`bid_mode` 强制（`unknowns` 仅 `image_unscanned` 豁免） |
| 进度计划 | `plan` | 整数工作日 CPM、关键路径、资源峰值与限额；`--start-date/--calendar` 单日历日期映射；`--level-resources` 总时差内局部资源平衡 |
| 图形生成 | `draw` | 横道图、单代号网络图、FS/零时距双代号网络图、施工平面 SVG，含几何检查 |
| 人员与手续 | `personnel`、`procedures` | 资格矩阵、证书有效期、脱敏矩阵、组织架构 SVG；手续适用性、官方来源、依赖与逾期、时间轴与流程图 |
| 人员简历 | `resume` | JSON/Typst/PDF 简历；公开版（`deliverables/public/personnel`）与内部版分离 |
| 样式导入 | `style-import` | 历史 DOCX/PPTX 基础样式与页面、字体样本映射为 Typst profile |
| 文字型构建 | `build --mode document` | 配置化 A4 模板、5 套 profile、20 个正文组件、章节合并与 PDF 校验；Markdown 支持域显式拒绝、结构对账与注入转义；T04 排版校准（宋体五号、1.25 倍行距、首行缩进 2 字符，PDF 几何检查 `typography_checks`） |
| 图片型构建 | `build --mode visual` | 16:9 页面组装与校验、31 类版式组件（既有 30 类加 S19 评审问题版式）、5 套主题 |
| 模拟评分 | `score` | 规则汇总（封顶、互斥、取最高、未知区间），严格解析与哈希绑定 |
| 独立评审 | `review` | 分角色任务、P0/P1 闸门；视觉审核 v2（`--reviewer` 必填、`--synthetic` 正式导出拒绝、`--mode document|visual`） |
| 暗标排查 | `anonymity` | 文本、元数据、注释、附件、书签与文件名身份信息排查 |
| 正式导出 | `export` | 默认 fail-closed（强制逐页视觉审核通过），`--draft` 隔离，事务发布，public/internal manifest 分离，哈希记录 |
| 统一派生入口 | `derive` | 已登记输入的统一派生模块入口（boq/sheets/rcpsp/crashing），`--list` 列能力目录，统一结果信封与输入哈希绑定（ADR-0041，R3-07） |
| 工程计算与国标分类（C1–C20） | `calc`（`--list/--sections/--taxonomy/--standards/--id --input/--batch`）+ `standards/taxonomy.py`、`standards/catalog_full.py`、`engineering/materials.py`、`engineering/calc/` | 168 计算器（安全71含基坑集成/围护支撑/地层边坡/降排水35项与危大判定器/结构43/暖通9/电气7/给排水8/动力5/自动化4/建筑4/消防3/机电1/幕墙2/装配式2/市政4/新能源2/人防1/工业1/检测1）统一 `EngineeringCalcError` 有限数校验与 `standard_refs/assumptions/checks/passed`；74 型钢规格几何一致性（`weight=0.785A` 等）+ 钢材/混凝土/木方胶合板/对拉螺栓/钢丝绳/电缆库；GB 50300 十大分部+GB/T 50502+危大+工业补充分类树，42 旧单元 100% 映射；Markdown/Typst 计算书（Typst 经 `escape_typst_literal` 转义）；`gb-taxonomy` 与 `engineering-calc-result` 两 Schema。公式为规范筛查模型（假设逐项声明），正式设计须按规范条文复核；无真实工程签认。新增 C19/C20 标准全集库（403 条：38 本 GB 55001–55038 全文强制规范、86 本图集、52 本行标/特种设备规程、12 本设计手册）与 22 个专项计算器见 `docs/audit/2026-12-14-c19-c20-full-standards-and-ext-delivery.md` |
| 安装完整性 | `scripts/install.py` | manifest sha256 校验、修改文件保留、路径与符号链接防护、`--force` 备份；wheel 打包 schemas/templates/skills，仓外 venv 双模式构建已验证 |
| 版式与长文本回归（T07） | `tests/test_visual_regressions.py` | 文字型 20 组件、图片型 30 版式、5 套主题结构性渲染检查（页数/尺寸/文本/bbox/空白页/边缘墨迹）；长 token 溢出已修复；未人工视觉签认 |
| 合成机电暖通基准（T08） | `examples/benchmark-hvac/`、`scripts/e2e/run_benchmark_hvac.py` | 同一套合成事实生成 A4 14 页与 16:9 12 页，校验关键文本与页码索引一致；合成数据，未获真实项目授权，真实案例未完成 |
| 补遗校验与追溯（T09） | `requirements/addendum.py`（Python API，无新增 CLI） | 结构化补遗条目 `replace`/`add`/`delete` 校验（来源/页码/摘录字面存在/目标要求），报告 `analysis/addendum-report.json`；PDF 自动补遗抽取与 OCR 补遗仍 `not_implemented`；表格结构抽取由 T14 承担 |
| PDF 表格结构抽取（T14） | `ingest --tables [--table-strategy lines|text]`（ADR-0028） | 可选 pdfplumber 0.11.11 后端（MIT）；跨页续表合并、合并单元格 row_span/col_span/covered_by、评分表结构候选 `analysis/tables/`；多行表头见 T20；OCR 表格、评分语义未实现，真实招标样本未验证 |
| BoQ 跨单位换算对账（T15） | `engineering/boq_reconcile.py`（Python API，无新增 CLI，ADR-0029） | Decimal 换算、同量纲基准汇总、量纲/基准冲突阻断、未知单位/缺因子/数量无效、重复与多区域拆分判定；报告 `analysis/boq-reconciliation.json`；清单表结构解析与图纸对账未实现 |
| DXF 图纸几何索引（T16） | `ingest --drawings`（ADR-0030） | ezdxf 解析图层、`$INSUNITS`/`$MEASUREMENT`、extents、块定义与 xref 登记、15 类实体几何、稳定 ID、unsupported 计数；`measurement_allowed=false`；标定、精确计量、嵌套块展开未实现 |
| DWG→DXF 转换与安全 ZIP 解包（S60.3） | `ingest --drawings --convert-dwg [--dwg-converter <路径>]`、`ingest --unpack-zip`（`ingest/archive.py`） | DWG 经本机 LibreDWG/ODA 转 DXF 至 `analysis/converted/dwg/` 后几何索引（SHA 缓存、无转换器显式 `dwg_conversion_unavailable`、`measurement_allowed=false`）；ZIP 安全解包至 `analysis/unpacked/`（Zip-Slip/Symlink 拒绝、100MB/500MB/1000 件/100:1 上限、GBK 名还原、嵌套只登记、派生 `origin=unpacked_zip` 追溯）；排版词框 `pdftotext -bbox` 缺失走 `pdfplumber` 兜底（doctor `fallback=pdfplumber`，双缺仍 unverified） |
| XLSX 工作表结构抽取（T17） | `ingest/sheets.py`（Python API，无新增 CLI，ADR-0031） | 公式与缓存值分离、合并区域锚点/covered_by、表头候选、日期 ISO、错误值标记；单表 200000 单元格上限显式截断；语义列映射、单位推断、BoQ 入库未实现 |
| init 登记样例（T18） | `templates/project-samples/`、`init`（ADR-0032） | 来源/证据/要求/评分项/BoQ/活动/日历 7 个合成样例与 README，复制到 `data/samples/` 且不计入真实登记；缺模板报 `samples_missing`；不含真实企业/人员资料 |
| 补遗来源候选（T19） | `requirements/addendum_extract.py`（Python API，无新增 CLI，ADR-0033） | 文件名/首段关键词识别补遗候选，输出 `analysis/addendum-sources.json`；仅候选，语义条目仍由 Agent + T09；扫描件标记 `text_unavailable`/`needs_ocr` |
| 多行表头与评分列映射（T20） | `ingest --table-header-rows`、`requirements/scoring_table.py`（ADR-0034） | 自动两行/显式 1–3 行表头；序号/评分项/分值/评分标准列角色映射与 Decimal 分值；不生成 criteria，语义规则仍由 Agent + `req-import` |
| 多日历排程（T21） | `planning/multi_calendar.py`（ADR-0035） | 活动级日历、FS/SS/FF/SF+正负 lag、节假日/调休、后推时差；单日历回归；班次/时区/小时级日历未实现 |
| RCPSP（T22） | `planning/rcpsp.py`（extra `solver`，ADR-0036） | OR-Tools CP-SAT：资源 cumulative、依赖+lag、makespan 最小化、OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN、时间上限与 seed；不写 plans/、无 CLI；多日历/资源日历未实现 |
| 赶工分析（T23） | `planning/crashing.py`（ADR-0037） | 关键路径成本斜率贪婪压缩、逐步记录、目标/成本上限/不可达状态；非最优启发式；资源联合优化/多日历未实现 |
| XER 最小交换（T24） | `interchange/xer.py`（Python API，无新增 CLI，ADR-0038） | 六表导出与自导入往返、FS/SS/FF/SF、1 工作日=8 小时；未以 Primavera P6 验证，完整 XER/MPP 未实现 |
| AOA FS 正时距（T25） | `graphics/aoa.py`（ADR-0039） | 正 lag 以等待虚工作表示并计入事件时间；负 lag/SS/FF/SF 显式拒绝；多日历 AOA 未实现 |
| PDF 视觉缺陷预筛（T26） | `quality/defects.py`（Python API，无新增 CLI，ADR-0040） | 空白页、边缘墨迹、文本越界、极小字号、重复页；`scope=machine_prescreen_only`，不写 visual-review；重叠/叠印/字体替换/图片文字/PDF-A 未实现 |
| MSPDI XML 最小切片（T13） | `interchange/mspdi.py`（Python API，无新增 CLI，ADR-0027） | FS/SS/FF/SF、整数工作日导入导出；MPP/XER、日历、实际/基线日期未实现，未以真实 MS Project 复验 |
| CI 与安全门（T10） | `.github/workflows/ci.yml`、`scripts/ci/check_licenses.py` | 三平台矩阵（ubuntu/windows/macos × Python 3.11/3.14）；main run 48621255828 六组矩阵 + Windows compile/wheel + security 9/9 通过，真实编译证据在 Windows + Noto |
| 本地历史参考库（S02） | `src/tenderblueprint/reflib/`、`skills/tenderblueprint/scripts/reflib.py`、`references/authoring/reference-library.md` | 多根私有配置、只读增量索引、脱敏 list/select、真实路径仅本机 show；真实索引/文件名/摘录不入 Git；旧 .doc/ZIP/云占位按状态登记 |
| 主 Skill 与安装契约（S03） | `skills/tenderblueprint/SKILL.md`、`references/core/tool-usage.md`、`scripts/run_tenderblueprint.py`、`resources.resource_root`/`skill_root` | 123 行路由式主 Skill；安装后仓外定位运行时；wheel 资源一致；升级/卸载保留用户修改 |
| 规范与专业知识手册（S04） | `references/engineering/standards-index.md`、`disciplines/index.md`、`construction-organization.md`、`flow-construction.md`、`engineering-graphics.md`、`labor-resources.md`、`site-layout.md`、`disciplines/*.md` | 规范来源索引与专业路由；暖通 HV-01～HV-10、房建/改造工作包、劳动力/平面；规范号/数值未核实标待核实，不复制全文 |
| 工作包流水资源计划（S05） | `planning/work_packages.py`、`examples/flow-hvac/`、`examples/flow-building-renovation/` | BoQ/作业面/班组/生产率/日历→WBS、流水、交接、劳动力四件套；手算与 blocked/infeasible/unknown 负例；多日历×RCPSP 显式拒绝 |
| 数据驱动双模式正文（S06） | `scripts/e2e/run_content_slice.py`、`examples/flow-*/content-brief.json`、`references/authoring/content-authoring.md` | flow-hvac A4 13 页/16:9 12 页；变参 b A4 14 页、完成日/峰值随动；synthetic/draft，不冒充正式交付 |
| 同源数据链路与延期演练（S18） | `planning/data_link.py`（Python API）、`examples/flow-equipment-delay/` | 分区/工作包/活动/资源/图表/评分项统一映射（`data/ids.json`），正文/表格/进度/平面同源；设备到货推迟 2 工作日由总时差吸收（总工期 8 日不变）并逐项更新堆场占用、峰值与交接；缺尺寸平面只示意待核，旧日期/失效引用/未映射评分/未声明假设 fail-closed（`tests/test_data_link.py`） |
| 独立样本验证与反例（S20） | `examples/flow-building-general/`、`examples/*/s20-golden.json`、`tests/test_s20_acceptance.py`、`docs/s20-acceptance.md` | 总包/改造/机电三套合成案例基线+变体双模式 12 份草稿；金标准强制/否决/评分逐项追溯（评分无证据显式列示）；总包资格商务核对表走人员真实路径、机电补遗 replace/delete 真实校验、改造暗标 bid_mode 强制；一致性注入定位字段与页、补遗/证据驳回/来源删除/PDF 改动后旧结论哈希失效、暗标多位置植入排查、正式导出 fail-closed 且原目录完整 |
| 交接验收记录（S21） | `docs/s21-acceptance.md`、`scripts/docs/check_capabilities.py` | 机械验收记录（非新增代码能力）：全量 778 passed, 8 skipped；能力清单检查 PASS（19 命令）；wheel（`tenderblueprint-0.1.0-py3-none-any.whl`，sha256 `21759479…93cb`）离线构建 + 仓外全新 venv 离线安装冒烟通过（`--help`/`doctor`/`init`/`validate`/`derive --list`，包内 schemas/templates/skills 可定位）；三案例×基线/变体 12 份草稿重新生成并逐份复核页数/manifest/sha256；分值型条款试点、OCR、人工签认、私有历史独立样本比对仍为待办（见 `docs/s21-acceptance.md`） |
| 机器预筛与交付门禁（S07） | `review/machine-prescreen.json`、`quality/defects.py`、`evaluation/review.py`、`quality/export.py`（ADR-0042） | 预筛绑定 PDF SHA；error/unavailable 阻断、warning/unknown 待核；机器通过不设 reviewed；正式导出仍要求逐页视觉审核与角色签审 |
| 双模式页型规范（S19） | `skills/tenderblueprint/references/authoring/page-types.md`、`templates/document/components.typ`、`templates/visual/layouts.typ` | 12 类页型与三模式区分、20 组件与 31 版式映射、缺口清单；已实现长表续页、图题同页、图册目录页码、评审问题版式（合成编译验证）；标题孤行自动绑定、评分索引自动生成、A3 未实现，人工视觉签认待签认 |
| 缓存清理与来源失效基线（S22a） | `workflow/state.py`、`requirements/matrix.py`、两个 E2E 物化脚本（Python API，无新增 CLI） | 缓存根模型、证据来源删除/不可用 → `evidence_complete=false`、强制覆盖 0、稳定码 `evidence_source_missing`；S22d/S22e 已进一步收紧豁免与发布原子性并补反例；`data_link.py` 无 source_id 追溯结构，未改 |
| 发布与守卫加固（S22d） | `workflow/state.py`、三个 E2E 脚本 | 同父目录备份交换发布，失败恢复旧版并保留暂存；`cache_roots` 只认固定缓存根；旧缓存须通过 project-state schema 校验；`./input`/`INPUT`/`x/../input`/空路径拒绝；原始词法路径逐组件链接检查；`tests/test_cleanup_guard.py` 29 例、`tests/test_s22a_baseline.py` 17 例 |
| 矩阵与提取器加固（S22e） | `requirements/matrix.py`、`distill/` 提取器、`ingest/sheets.py` | 矩阵成功后临时文件 + `os.replace`，坏输入保留上一版；评分项来源失效进 blockers；来源文件哈希核对 warning；256 MiB 上限、合并区限幅、XLSX 只读流式、PDF `extract_failed`/图片失败 flag、`source=` 直调全匹配校验；`tests/test_s22e_regressions.py` 8 例 |
| 模块蒸馏与屋面防水试点（S23a） | `src/tenderblueprint/distill/modules.py`、`schemas/distill-module.schema.json`、`examples/distill-roof/`（ADR-0045） | 模块模型与状态流转、reusable 闸门、比较/绑定/残留/参数化加固；合成 A–D 生成 7 块屋面模块、涂料互斥分支与雨季模块；差异表与 A4 3 页文字型样稿仓外可编译；`tests/test_distill_modules.py` 31 例、`tests/test_s23_roof_pilot.py` 7 例 |
| 四试点模块扩展（S23b） | `examples/distill-roof/` | 新增成品保护 5 块、质量通病 4 块与局修补/返工互斥分支、雨季扩写 6 块；工作区 7 模块；招标甲选屋面+成品保护、招标乙选涂料+雨季；D01/D02/D11 反例；A4 4 页样稿；`tests/test_s23_three_pilots.py` 7 例 |
| 条件分支与图册编排（S24） | `src/tenderblueprint/distill/album.py`、`typesetting/album.py`、`examples/distill-roof/album/`（ADR-0046） | 16:9 页型规划（封面/目录/章节/工序/清单/表格/指标/整页大图）、`select_modules` 条件互斥、同一数据生成 CPM 横道与平面示意、文字型共用图；缺图视图/图位/影响页诊断，超限拆页或显式报错；招标甲 10 页、乙 9 页仓外编译；`tests/test_s24_album.py` 18 例 |
| 自足内容包（S25a） | `src/tenderblueprint/distill/package.py`、`scripts/distill_package.py`（不注册 CLI，ADR-0047） | `releases/<版本>/` + `current.json`；构建原子发布、manifest 模块/资产哈希、公开包私有内容拒绝；目录/zip/tar 导入导出（路径穿越/链接/成员/体积限制）；撤销退出可用目录与依赖报告；回退应用累计撤销；隐藏工作区后仅凭包重建 catalog/检索；`tests/test_s25_package.py` 30 passed, 1 skipped |
| 双模式组件手册（S25b） | `docs/components/document.md`、`visual.md`、`README.md` | 文字型 20 组件、图册型 31 版式逐项调用/字段/默认值/尺寸约束/示例/故障；62 个 `tb-*` 符号核对无缺失；仅文档，人工视觉签认未完成 |
| 按标组稿入口（S26） | `src/tenderblueprint/distill/compose.py`、`catalog_coverage.py`（Python API，无新增 CLI，ADR-0048） | 任意 request（标题/章序/要求/条件/参数/模式/工作区或内容包）→ 选材/绑定/文字型章节与图册清单页；requirement→module/block/page coverage、pending、gaps；强制未响应阻断；42 类覆盖 4/42 可用、38 缺口；`examples/compose-sample/` 文字 4 页/图册 13 页；`tests/test_s26_compose.py` 18 例 |
| 断源盲验与综合验收（S27） | `scripts/e2e/run_s27_acceptance.py`、`tests/test_s27_acceptance.py`、`docs/s27-acceptance.md` | A 盲验 35/35、B 断源 23/23（隐藏原库）、C 修订冲突 13/13、D 撤销回退 9/9、E 私有隔离 70/70；D01–D12 覆盖；H 人工项 0/3 pending；13 例测试；wheel 仓外安装 doctor exit 0 |
| 原生可编辑格式（Phase 11） | `interchange/docx_native.py`、`pptx_native.py`、`dxf_native.py`（ADR-0049） | python-docx 1.2.0/python-pptx 1.0.2/ezdxf 1.4.5（MIT）；A4 DOCX、16:9 PPTX、mm DXF 生成与读回对账；MSPDI 依赖码修正为 FF=0/FS=1/SF=2/SS=3；`tests/test_native_formats.py` 14 例；目标软件打开 pending || MPP/DWG 适配（Phase 12） | `interchange/mpp_adapter.py`、`dwg_adapter.py`（ADR-0050） | MPP 只读（MPXJ 16.12.0 + JPype1 1.8.1，`mpp` extra）；DWG→DXF 子进程（LibreDWG/ODA），DXF 审计，`measurement_allowed=false`；写回恒 `not_implemented`；`tests/test_commercial_formats.py` 29 passed, 3 skipped |
| IFC/STEP 模型（Phase 13） | `src/tenderblueprint/models/`（ADR-0051） | IFC 源登记、空间层级、Pset/Qto、单位/世界坐标、mesh、draw SVG、二三维一致性；STEP 可选 OCP；`bim`/`cad` extra；`tests/test_ifc_model.py` 24 + `test_step_model.py` 5 例 |
| BIM 协同与 4D（Phase 14） | `models/coordination.py`（ADR-0053） | 两专业对齐、ifcclash 碰撞/允许接触、净高射线、Qto/COUNT/mesh 量算、ifcdiff 差异、4D CPM 时间窗、BCF/SVG；`bim-coordination` extra；`tests/test_bim_coordination.py` 24 例 |
| 点云与商业探针（Phase 15） | `pointcloud/`、`interchange/commercial_adapters.py`（ADR-0052） | LAS/LAZ 流式、scale/offset、PLY/PCD、密度、降采样、FPFH+ICP、缺口 SVG；Revit/SketchUp/3ds Max/Navisworks 只读探针；`pointcloud` extra；33 例测试 |
| 书籍清册与页路由（S28） | `distill/books.py`、`scripts/book_ingest.py` | 四根清册 42 件/18,822 页、页状态合计、路由 18,093 页、48 页抽样；`tests/test_book_routing.py` 20 例（19 passed, 1 skipped） |
| 本地书籍 OCR（S29） | `distill/book_ocr.py`、`scripts/book_ocr_ingest.py` | Ollama 回环、PaddleOCR-VL、200/300 dpi、分块、缓存、断点、重试、质量报告；4/4 真实调试页成功；`tests/test_book_ocr.py` 20 例；48 页 K02 仅 3/48 覆盖 |
| 书籍方法卡（S30） | `distill/book_cards.py` | 五类内容、证据分层、适用/排除/缺条件、冲突/规范待核、晋级、卡转模块；四主题合成卡 candidate；`tests/test_book_cards.py` 21 例 |
| 书籍卡片按招标调用（S31） | `distill/book_skill.py`、`references/authoring/book-cards.md` | 按招标定位/筛选/绑定、A4/16:9 同源、证据/缺口/冲突、私有包资产白名单/回退；首例 A4 3 页/16:9 9 页；`tests/test_book_skill.py` 15 例 |
| 书籍验收运行器（S32） | `scripts/e2e/run_book_acceptance.py`、`tests/test_book_acceptance.py`、`docs/book-acceptance.md` | K01/K04/K07/K08 passed；K02/K03/K05/K06 pending；真实 42/18,822 清册与 main 复验记录 |
| 历史资料结构提取（S22b） | `src/tenderblueprint/distill/`（Python API，无新增 CLI，ADR-0044） | 来源表（SHA-256 稳定 ID、路径逃逸拒绝、旧格式/压缩包/图片缺口单列）；DOCX 标题树/目录分离/表格跨度/图题/图片关系，PDF 页与文本块/无文本页/图表候选/多栏存疑，PPTX 形状坐标/图注/整页位图待核，XLSX 复用 T17 公式/缓存值；仅结构不做语义蒸馏，`tests/test_distill_structure.py` 20 例；真实历史样本未验证 |
| 最小可复制 Typst 工程（S22c） | `examples/template-document-min/`、`examples/template-visual-min/`、`docs/templates/minimal-examples.md` | 复制到仓库外仅执行 `typst compile main.typ` 即出 PDF：文字型 A4 本机 6 页、图册型 16:9 本机 7 页；字体回退数组；`tests/test_min_templates.py` 5 例（仓外编译、路径自包含、模板副本一致）；修复 `tb-cover` 竖条遮挡标题；未人工视觉签认 |
| 旧版 Office 转换（S59） | `src/tenderblueprint/ingest/legacy_office.py`、`ingest --convert-legacy` | 本机 LibreOffice Headless 将 `.doc`/`.ppt`/`.xls` 隔离转换为 `.docx`/`.pptx`/`.xlsx` 至 `analysis/converted/<sha256[:16]>/`（独立 `UserInstallation`、显式超时、路径 resolve 防注入、源文件 SHA-256 缓存复用、临时目录 finally 清理）；转换成功复用现代提取器并记录 `converted_from`/`converted_path`/`converter`，`.xls` 转换产物可经 `extract_sheets` 抽取；缺 soffice/超时/失败降级 `unsupported`；`doctor` 以 `optional:legacy_office:soffice` 报告（缺失 warn）；零新增强制依赖，`input/` 只读；`tests/test_legacy_office.py` 14 例（含本机真实 soffice 往返冒烟，本机无 soffice 时自动跳过真实冒烟），真实旧版标书样本未验证 |

## 部分实现

| 能力 | 现状与缺口 |
|---|---|
| 文档解析深度 | PDF 文本层、Office 基础读取可用；S59 旧版 `.doc`/`.ppt`/`.xls` 可选经 LibreOffice 隔离转换后复用现代提取器（`--convert-legacy`）；T09 补遗校验、T14 表格结构、T15 BoQ 对账、T16 DXF 几何、T17 XLSX 结构、T19 补遗候选、T20 多行表头/评分列映射已实现；评分语义抽取仍由 Agent + `req-import`；OCR 表格、图纸标定/精确计量、真实招标样本验证未完成 |
| OCR | 可选双后端：本地回环 Ollama PaddleOCR-VL（`--ocr-backend paddle_ollama/auto`）与 Tesseract（`--ocr-backend tesseract`），结果标记需人工复核；字符准确率、旋转页与低清扫描未在真实项目验证；OCR 补遗抽取未实现（`not_implemented`）；doctor 对回环 Ollama 未运行报 `warn` 不阻断 |
| 进度优化 | 单日历与局部资源平衡可用；T13 MSPDI、T21 多日历、T22 RCPSP、T23 赶工、T24 XER 自往返、T25 AOA 正时距可用；班次/时区、RCPSP 与多日历联合、MPP、真实 MS Project/P6 复验、资源日历未实现 |
| 排版深度 | 20 组件与 31 版式、5 主题可构建；T07 结构性渲染回归已完成，未人工视觉签认、未建立人工视觉金标准；S19 已实现长表续页题行与重复表头、图题同页、图册目录页码（按 page-index 复核）与评审问题版式（见 `references/authoring/page-types.md`）；图表资产、标题孤行自动绑定、A3 等多尺寸未实现 |
| 视觉审核 | v2 支持人工逐页回填（reviewed/rejected，PDF SHA 绑定、逐页 PNG、reviewer 必填、synthetic 拒绝）；T07 结构性检查、T26 机器预筛（空白页/边缘墨迹/文本越界/极小字/重复页）；重叠/叠印/字体替换、图片内文字与 Logo 排查、PDF/A 未实现 |
| 工程绘图 | CeTZ 基础图元与 AntV 12 类样例（PoC）；暗标、窄版与 16:9 的 AntV 长文本验证未完成，不宣称生产适配器 |
| 真实案例 | 合成案例双模式贯通（12 页 A4 + 10 页图册）；T08 合成机电暖通基准 A4 14 页、16:9 12 页（合成数据，未获真实授权）；真实授权工程章节与真实项目签认未完成 |
| 平台兼容 | Windows 11 + Python 3.14.3 已验证；T10 三平台 CI workflow 已建立但 GitHub Actions 未实跑；Python 3.11–3.13、macOS、Linux 与多 Harness 原生路径未实测 |

## 未实现

以下带“暂不推进”的项为外部依赖/需人工签认项，用户已决定暂不推进（2026-12-10）；代码保持显式限制，不得宣称支持。

| 能力 | 状态 |
|---|---|
| DOCX/PPTX/XLSX/DXF/XER 可编辑输出 | 未实现（Phase 11 可选）；MSPDI（T13）与 XER（T24）仅最小交换切片；MPP/DWG 与真实软件验证暂不推进 |
| OCR 补遗抽取、OCR 表格 | 未实现，标记 `not_implemented`，暂不推进；补遗来源候选由 T19 识别，语义条目须由 Agent 提供结构化 JSON 后经 T09 校验；表格结构抽取由 T14/T20 实现，不含语义评分抽取 |
| MPP/DWG 原生读写、商业 CAD | 未实现；暂不推进（需商业授权与目标软件） |
| IFC/STEP/BIM、点云、碰撞与净高、4D/5D、模型渲染 | 未实现；暂不推进（Phase 13–15 可选） |
| 真实工程专家签认、独立评审意见与整改复评定案 | 未完成；暂不推进（需真实项目与专业人员） |
| 自动视觉缺陷识别、PDF/A 验证 | T26 已实现机器预筛（空白页/边缘墨迹/文本越界/极小字/重复页）；重叠/叠印/字体替换/图片文字与 PDF/A 未实现，暂不推进 |
| 正式发布（Release、tag、签名与支持版本划分） | 未发布，0.1.0 Alpha（见 `CHANGELOG.md` 与 `docs/release-checklist.md`） |
| GitHub Issue/PR 模板与分支保护 | 仓库设置未在本任务内操作，未伪造已启用状态 |

## 审计任务状态（T01–T13）

来源：`docs/audit/2026-12-10-rectification-and-next-phase-plan.md`。本台账按该计划登记，代码现状进一步核对后与 `docs/development-status.md` 一致。

| 编号 | 状态 | 说明 |
|---|---|---|
| T01 正式导出 fail-closed 与哈希绑定 | 完成 | 默认强制视觉审核 v2，严格解析与哈希绑定，draft 隔离 |
| T02 双模式逐页审核 | 完成 | document+visual、PDF SHA 绑定、逐页 PNG、`reviewer` 必填、synthetic 拒绝 |
| T03 暗标强制与事务发布 | 完成 | `bid_mode` 强制，`unknowns` 仅 `image_unscanned` 豁免；事务发布，public/internal manifest 分离 |
| T04 文字型排版校准 | 完成 | 宋体五号 10.5 pt、Word 等效 1.25 倍行距、首行缩进 2 字符；`leading` 0.9383 em 实测基线距 17.03 pt、缩进 21.0 pt，PDF 几何检查 `typography_checks` |
| T05 Markdown 保真 | 完成 | 支持域显式拒绝、构建后结构对账、Typst 注入转义 |
| T06 clean wheel | 完成 | force-include schemas/templates/skills，`resource_root` 包内优先，仓外 venv 双模式验证 |
| T07 版式与长文本回归 | 已实现（结构性回归） | 20 组件 / 30 版式 / 5 主题结构性渲染检查与长 token 溢出修复已完成（`tests/test_visual_regressions.py`）；未人工视觉签认，未建立人工视觉金标准 |
| T08 合成机电暖通基准 | 已实现（合成范围） | `examples/benchmark-hvac/` A4 14 页、16:9 12 页双模式构建与页码索引校验通过；合成数据，未获真实项目授权，真实案例未完成 |
| T09 补遗校验与追溯 | 已实现（校验切片） | `requirements/addendum.py` 支持 `replace`/`add`/`delete` 与追溯报告；PDF 自动抽取、OCR 补遗未实现（`not_implemented`）；表格结构由 T14 另行承担 |
| T10 三平台 CI 与安全门 | workflow 已建立（Actions 未实跑） | `.github/workflows/ci.yml` 三平台矩阵与 pip-audit/许可/gitleaks 门禁已建立；GitHub Actions 未实跑，跨平台实测未完成 |
| T11 安装保留修改与 Harness 验收 | 完成（基础） | manifest 哈希、修改保留、路径防护、`--force` 备份已有；多 Harness 原生实测仍待补 |
| T12 发布清单与能力台账 | 已建立 | `docs/release-checklist.md`、`CHANGELOG.md`、本文件、`CONTRIBUTING.md`、`SECURITY.md` 与校验脚本已建立；正式 Release/tag/签名未发布 |
| T13 MSPDI XML 最小切片 | 已实现（最小切片） | `interchange/mspdi.py`（ADR-0027）：FS/SS/FF/SF、整数工作日；MPP/XER/日历/实际日期未实现，未以真实 MS Project 复验 |
| T14 PDF 表格结构抽取 | 已实现（切片） | `ingest --tables` + 可选 pdfplumber 后端（ADR-0028）：跨页续表、合并单元格、评分结构候选；OCR 表格、多行表头、评分语义与真实样本未实现 |
| T15 BoQ 跨单位换算对账 | 已实现（切片） | `engineering/boq_reconcile.py`（ADR-0029）：Decimal 换算、量纲冲突阻断、重复/拆分判定；清单表结构解析与图纸对账未实现 |
| T16 DXF 图纸几何索引 | 已实现（切片） | `ingest --drawings`（ADR-0030）：图层、单位头、块/xref 登记、15 类实体几何、稳定 ID；`measurement_allowed=false`，DWG/标定/精确计量未实现 |
| T17 XLSX 工作表结构抽取 | 已实现（切片） | `ingest/sheets.py`（ADR-0031）：公式/缓存值分离、合并区域、表头候选；语义列映射与 BoQ 入库未实现 |
| T18 init 登记样例 | 完成 | `templates/project-samples/` + `data/samples/` 合成样例（ADR-0032）；schema 校验通过，不计入真实登记 |
| T19 补遗来源候选 | 已实现（切片） | `requirements/addendum_extract.py`（ADR-0033）：文件名/首段关键词候选；不抽取语义、不生成 requirements |
| T20 多行表头与评分列映射 | 已实现（切片） | `ingest --table-header-rows`、`requirements/scoring_table.py`（ADR-0034）：结构映射，不生成 criteria |
| T21 多日历排程 | 已实现（切片） | `planning/multi_calendar.py`（ADR-0035）：活动级日历与日期口径；班次/时区未实现 |
| T22 RCPSP | 已实现（切片） | `planning/rcpsp.py`（ADR-0036，extra `solver`）：CP-SAT 状态与时间上限；多日历/资源日历未实现 |
| T23 赶工分析 | 已实现（切片） | `planning/crashing.py`（ADR-0037）：贪婪成本斜率，非最优 |
| T24 XER 最小交换 | 已实现（切片） | `interchange/xer.py`（ADR-0038）：六表自往返；未以 P6 验证 |
| T25 AOA 正时距 | 已实现（切片） | `graphics/aoa.py`（ADR-0039）：FS 正 lag 等待虚工作；负 lag/SS/FF/SF 拒绝 |
| T26 视觉缺陷预筛 | 已实现（切片） | `quality/defects.py`（ADR-0040）：机器预筛，不替代人工逐页审核 |

## 阶段状态摘要

| Phase | 状态 |
|---|---|
| 0 上游调研与 PoC | 完成（受控范围） |
| 1 Skill、CLI、状态与 Schema | 完成核心 |
| 2 资料解析与招标要求 | 进行中 |
| 3 施工组织、平面、进度与资源 | 进行中 |
| 4 人员、手续、工程绘图 | 进行中 |
| 5 文字型 Typst | 进行中 |
| 6 图片型 Typst | 进行中 |
| 7 评分与专家评审 | 进行中 |
| 8 PDF 审核与交付 | 进行中 |
| 9 双模式端到端案例 | 进行中（合成案例通过） |
| 10 跨平台核心发布 | 进行中（wheel 与安装哈希、T10 CI workflow 已建立，Actions 未实跑） |
| 11–15 可选扩展 | 未开始（仅 T13 MSPDI 最小切片已实现），不得宣称其余支持 |

详细进度见 `docs/development-status.md`（由维护者统一维护）；版本变更见 `CHANGELOG.md`；发布前核查见 `docs/release-checklist.md`。
