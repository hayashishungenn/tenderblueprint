# ADR-0048：按本次招标要求组稿入口（S26）

- 状态：已采纳（合成工作区与合成内容包全链路验证；真实私有包未在本机生成验证）
- 日期：2026-12-12
- 决策者：TenderBlueprint 开发

## 背景

S23–S25 已打通「模块工作区 → 文字型样稿 / 图册型工程」与自足内容包，
但入口仍是案例脚本（`build_corpus.py`/`build_album.py` 的合成招标甲
条件）。任务书第 5.1 节要求：新项目只给招标资料与模式，即可按指定
目录、评分细则与页限选材组稿，逐条列出响应页与缺项；第 4.4 节要求
42 个首批模块逐类报告可用/缺口。本批落通用组稿入口与覆盖报告，不扩
真实模块样本、不改既有选材/绑定/打包语义。

## 决策

### 1. Pure Python API 入口，不注册 CLI

- 新增 `src/tenderblueprint/distill/compose.py`：
  `normalize_request`、`plan_composition`、`compose`/`compose_modules`、
  `load_source_modules`、`compile_and_backfill`、`index_pdf_text`、
  `index_typst_metadata`、`backfill_coverage`，错误用
  `ComposeError(code, details)`。
- 不向 `tenderblueprint` 主 CLI 注册子命令，不改 `pyproject.toml`；
  示例脚本 `examples/compose-sample/build_example.py` 复用同一 API。
- 输入 composition request（dict 或 JSON，字段见
  `docs/composition-entry.md`）：招标基本信息、明暗标/版面/页限、
  指定章名与顺序、要求清单（`req_id`/原文/页码/强制/评分关联/所需
  图表/响应深度）、项目事实参数、适用条件、模式
  （`document`/`visual`/`both`）、工作区或内容包路径。常见别名
  （`facts`/`parameters`、`modules`/`module_ids` 等）归一为 canonical，
  `req_id` 重复或缺失直接拒绝。

### 2. 一次选材绑定，两模式共用

- 选材只用 `reusable` 且正文非空的模块（`candidate`/`pending` 与空
  模块登记排除原因，不凑数）；`select_modules` 冲突与互斥对
  `requires` 双命中均 fail-closed（与 `distill.album` 同口径）。
- `bind_parameters` 按模块登记绑定：缺失参数进 pending（受影响块、
  所需依据类型、受影响要求），`missing=block` 阻断；历史旧值不作
  默认。两模式共用同一 `bound_all`；图册 checklist 条目即绑定正文，
  不重写、不截断改写。
- 相同绑定正文只完整呈现一次（归属规则同 `distill.album`：来源数多
  者、次序靠后者归属），另一处以归属块页码交叉引用。
- 章节由请求指定章名/顺序组装，未指定要求按首次出现分组；章节序号
  只作文件命名与显示，不参与选材。不依赖案例名、固定八章或序号。

### 3. 缺口、强制阻断与完整响应口径

- 无匹配模块、显式模块未被条件选中、指定块无可用正文、仅标题深度
  四类记 gap（要求 ID、主题、缺什么资料、建议下一步），不生成正文
  或只有标题的空章节；缺指定图表记 `partial`。
- 强制要求 `mandatory_gap`/`mandatory_partial` 时
  `complete=false`、`blocked=true`；`complete` 仅当全部要求
  `responded` 且无页限超限。pending 参数本身不改变完整响应标记，
  但在正文【待核】与 `pending.json` 中显式列示，不得冒充已核实。
- 输出 `source/`（单模式工程直接置于 `source/`，both 为
  `source/document`+`source/visual`）与
  `internal/{coverage,pending,gaps}.json`；内部文件不含绝对路径。

### 4. 内容包来源与类型隔离

- 来源可为模块工作区或 S25 内容包（库根/发布目录/`current.json`）；
  内容包只取 `rebuild_catalog` 的 `available_module_ids`，已撤销
  模块隔离。请求声明 `expected_kind` 与包实际类型不符时报错
  （`package_kind_mismatch`），公共样例不得填充任何项目（D10）。

### 5. 页码回填

- 未编译时图册页码为预期页序、文字型为空，`page_basis` 明示；
  编译后以 Typst `query(metadata)`（文字型 `#tb-block` 与章节锚点，
  与 `typesetting.document` 同一机制）查实际物理页，缺失块用 PDF
  文本片段（归一化子串）兜底。调换章节顺序重编译后页码自动重定位
  （D06，测试以图册逐页页码验证）。页限超限在 summary 标模式并
  使 `complete=false`，不删强制条款、不暗改字号。

### 6. 42 模块覆盖报告

- `distill/catalog_coverage.py` 以任务书第 4.4 节 42 单元为固定
  清单逐单元判定 `available`/`pending`/`no_sample`：可用须
  `reusable` 且正文非空且主题匹配（屋面防水须「屋面」与「防水」
  双主题）。当前 7 模块仅覆盖屋面防水、成品保护、质量通病、
  雨季施工 4 单元（模块单元口径 4/42，类别任一可用 3/5、全部可用
  0/5），其余 38 单元如实标 `no_sample` 并列所需资料；分支模块
  只计支撑、不重复计单元，空模块标 `pending` 不计可用。

## 后果与限制

- 真实私有包组稿尚未在本机用授权资料验证（无真实路径/正文入仓）；
  合成证据为 7 模块工作区、合成内容包与 `examples/compose-sample`。
- 图册页型只落 `tb-checklist` 正文页 + 封面/目录/章节页；进度横道、
  平面大图等整页图型仍由 S24 `distill.album` 既有编排负责，组稿
  入口不重复实现，所需图表缺失时记缺口而非示意冒充。
- 要求到块的映射是模块级（匹配模块的可用块全量纳入、去重后呈现）；
  段级精确选段仍由 Skill 精读人工复核，入口只保证条件、绑定与
  追溯确定性，不做语义检索。
- 组稿结果是草稿素材：正式交付继续走 `build`/`analyze`/`review`/
  `export` 既有闸门，本入口不替代审核与签认。
