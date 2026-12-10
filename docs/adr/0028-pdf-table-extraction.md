# ADR-0028：PDF 表格结构抽取（可选 pdfplumber 后端）

- 状态：已采纳（最小生产切片；真实招标文件样本未验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

Phase 2 输入索引当前只能抽取 PDF 文本层（`ingest/indexer.py` 用 pypdf），
丢失表格的行列结构、单元格边界与跨页关系。
招标文件中的评分表、清单表、参数表需要结构化抽取，
供后续 Agent 语义抽取（评分项、分值、规则）与 `req-import` 校验使用。
本切片只做结构抽取，不做评分语义抽取：
结构候选仍须经 Agent 结合原文转写为要求候选并通过 `req-import` 校验。

后端选型上，核心依赖 pypdf 没有表格结构 API：
pypdf 只有页面文本抽取（`extract_text`）与页面对象模型，
没有框线识别、单元格边界或表格对象分布接口，
无法还原行列、合并单元格与跨页续表。
可选后端 pdfplumber（MIT 许可，见下）提供 `find_tables` 与
`Table.extract()` / `Table.rows[].cells`，可直接得到单元格 bbox 与合并占位格，
满足结构抽取需要，且以 optional extra 形式引入，不进入核心依赖。

## 决策

1. 范围：
   新增 `tenderblueprint.ingest.tables.extract_tables(project_dir, sources=None, strategy="lines", write_report=True)`，
   仅处理索引中已登记（`source_status == "registered"`）且有文本层的 PDF 源；
   通过 `ingest --tables [--table-strategy {lines,text}]` 暴露为 CLI 可选动作，
   不带 `--tables` 时 ingest 行为完全不变。
2. 后端：
   pdfplumber 作为 optional extra `tables` 发布（同时纳入 `dev` 与 `all`），
   核心依赖不变。未安装时显式抛 `TableExtractionError(code="backend_missing")`，
   CLI 以退出码 1 与 JSON 错误返回，不返回空结果冒充成功。
3. 策略：
   - `lines`（默认）：框线策略（vertical/horizontal 均 `"lines"`），
     要求表格有可见框线；结构置信度 `high`，`needs_review=False`。
   - `text`（可选）：文本策略（vertical/horizontal 均 `"text"`），
     对无框线、以对齐文本成列的表格做推断切分；
     结构置信度 `low`，`needs_review=True`，并剔除全空行后重排行号。
4. 产物：
   `analysis/tables/index.json`（全量报告）与
   `analysis/tables/scoring-candidates.json`（评分结构候选）。
   报告含物理表（`tables`）、逻辑表（`logical_tables`）与评分候选
   （`scoring_candidates`），summary 字段为
   `sources/tables/logical_tables/merged/scoring_candidates/errors`。
5. 评分候选边界：
   表头文本命中评分关键词（评分、分值、得分、评标、评审因素、评分标准、扣分）
   的逻辑表标记 `scoring_table=true`，其数据行产出结构候选，
   每条含 `texts`、源页码、源行号与行 bbox locator。
   候选置信度固定为 `structure_only`，note 明示：
   分值、规则、等级等评分语义不在本模块完成，
   须由 Agent 结合原文抽取并经 `req-import` 校验。

## 支持域与判定规则

### 合并单元格

- 由单元格 bbox 与表格网格坐标聚类计算跨度：
  网格坐标来自全部非空单元格边界与表边界（容忍 1pt 聚类），
  原点单元格的 `row_span` / `col_span` 为其覆盖的网格区间数。
- pdfplumber 以 `None` 表示被合并覆盖的占位格：
  本模块为占位格生成子格 bbox（按网格坐标切分）、空文本，
  并记录 `covered_by=[源行, 源列]` 指向原点，避免文本重复计数。
- 跨页合并后的逻辑表对 `covered_by` 按物理行到逻辑行映射重排；
  原点位于被剔除的重复表头中时保留原值以便追溯。

### 跨页逻辑表

同一源内按页序、纵坐标排序后，相邻物理表满足以下全部条件才合并：

1. 页码连续（next == prev + 1）且列数相同；
2. 表头文本规范化后完全相同（含首行各单元格文本）；
3. 前表触及页尾区域（bbox bottom ≥ 0.82 × 页高）；
4. 后表起始于页首区域（bbox top ≤ 0.18 × 页高）。

合并时第二段起与首段表头相同的重复表头行被剔除，
并在逻辑表的 `repeated_header_rows` 记录页码、物理表 ID 与被剔行号；
逻辑行保留 `source_page`、`source_table_id`、`source_row` 追溯字段，
物理段以 `segments`（页码、逻辑行起止、bbox）登记。
第一行恒为表头行（`header_rows=[0]`），多行表头未支持。

## 失败语义

- 后端缺失：`backend_missing`，整单失败退出码 1。
- 索引缺失/损坏、未知 `sources` 过滤器、非法策略：对应稳定错误码整单失败。
- 加密 PDF（索引状态 `encrypted`）：记录 `encrypted` 错误并跳过，其他源继续；
  报告 `status="partial"`。同理 `unparseable`/`parser_missing` 记录 `unparseable` 错误。
- 单页抽取/构建异常：记录 `page_extract_failed`（含页码），该页跳过、其余页继续。
- 策略找不到表格（文本策略在无文本层页面、无表格 PDF 等）：不是错误，
  `tables=0` 且 `status=ok`，报告照常写出。
- 表格 ID 由源、页码、bbox 与表头文本的 SHA-256 派生，重复运行结果确定一致。

## 许可

- **pdfplumber**：MIT License（PyPI 分类器
  `License :: OSI Approved :: MIT License`；本仓库实测安装版本 0.11.11）。
  可随本项目分发，须在第三方声明中保留其许可与版权信息（见研究文档）。
- 不引入 AGPL 后端：PyMuPDF（fitz）仅作本机可选渲染/检查，
  不进入表格抽取主链路。

## 未实现与验证边界

- OCR 表格未实现：扫描页（无文本层）在索引层之外的 OCR 文本不在本切片范围，
  无文本层页面直接跳过（`analysis/tables` 不含该页表格）。
- 语义评分抽取未实现：不解析分值、评分规则、等级与封顶/互斥关系，
  仍由 Agent 抽取并经 `req-import` 校验（与 Phase 2 既有分工一致）。
- 多行表头、跨页时表头不在页首/页尾阈值内的续表、非相邻页续表：
  按上述判定规则不合并，输出为独立逻辑表，不做提示性猜测合并。
- 无框线表格只能靠 `text` 策略低置信推断；`lines` 策略对无框线表格返回 0 表。
- 尚未用真实招标文件样本验证：本切片证据为 typst 合成样本与自动化测试，
  真实样本的框线质量、跨页表头重复方式仍需后续切片验证后方可宣称生产可用。

## 后果

- `ingest --tables` 后生成结构可追溯的物理表/逻辑表与评分结构候选，
  供 Agent 与后续校验消费；确定性计算（网格、跨度、合并判定）由本模块完成，
  不由模型自由改写。
- 可选后端缺失、加密与单页失败均为显式错误，不静默吞没；
  核心 ingest 不带 `--tables` 时不受 pdfplumber 影响。
- OCR 表格与语义评分抽取需另行切片，不得由本 ADR 的存在推断已支持。
