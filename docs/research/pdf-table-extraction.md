# PDF 表格结构抽取 PoC 实测记录

- 日期：2026-12-10
- 结论：以可选后端 pdfplumber 实现 `ingest --tables` 最小生产切片，
  框线策略对 typst 合成框线表、跨页长表与合并单元格的抽取稳定；
  文本策略对无框线表可抽出结构但置信度低；
  加密 PDF 与后端缺失均显式报错。详见 ADR-0028。

## 环境与后端

| 项 | 实测值 |
|---|---|
| pdfplumber 版本 | 0.11.11（`uv sync --extra tables` / `--all-extras` 安装） |
| pdfplumber 许可 | MIT License（PyPI 分类器 `License :: OSI Approved :: MIT License`） |
| typst 版本 | 0.15.1（`typst --version` 输出 `typst 0.15.1 (9dfd3a08)`） |
| pypdf | 核心依赖，仅文本层抽取，无表格结构 API（见 ADR-0028 背景） |
| 合成样本生成 | typst CLI 现场编译（A4，边距 1.2cm，10pt，表格描边 0.5pt） |

## 合成样本与实测结果

### 1. 单页三列框线表（lines 策略）

- 样本：3 列（30mm/40mm/30mm），表头 + 2 行数据（编号/名称/单位）。
- 结果：`tables=1, logical_tables=1, merged=0, errors=0, status=ok`；
  物理表 `row_count=3, column_count=3`，`header_text=["编号","名称","单位"]`，
  行文本与单元格 bbox（x0/top/x1/bottom）均完整；置信度 `high`，
  `needs_review=False`。

### 2. 合并单元格（lines 策略）

- 样本：`table.cell(colspan: 2)` 一格 + `table.cell(rowspan: 2)` 一格，共 4 行。
- 结果：物理表 `row_count=4, column_count=3`；
  colspan 原点 `col_span=2`、rowspan 原点 `row_span=2`；
  对应占位格文本为空并记录 `covered_by` 指向原点（如 `[1,0]`、`[2,1]`）；
  全表文本计数核对：`合并名称`、`纵向名称` 各出现 1 次，无重复。

### 3. 跨页长表（lines 策略）

- 样本：表头 `table.header(..., repeat: true)` + 55 行数据，触发 2 页分页。
- 结果：物理表 2 段（页码 1、2），合并为 1 张逻辑表（`merged=1`）；
  逻辑段行区间为页 1 `[0,44]`、页 2 `[45,55]`；
  逻辑总行数 56（表头 1 + 数据 55），第二页重复表头被剔除并在
  `repeated_header_rows` 记录（page=2、rows=[0]）；
  逻辑首列为表头加连续的 `R00`–`R54`，无重复表头插入。

### 4. 评分表（lines 策略）

- 样本：表头含「评分项/分值/评分标准」，2 行数据。
- 结果：物理表与逻辑表均 `scoring_table=true`；
  `analysis/tables/scoring-candidates.json` 含 2 条候选，
  每条带 `texts`、数据序号、源页码 1 与正确的行 locator（页码 + bbox），
  候选置信度 `structure_only`，不含已解析的分值语义。

### 5. 无表格 PDF 与文本策略

- 无表格纯文本 PDF（lines 策略）：`tables=0, errors=0, status=ok`，报告照常写出。
- 无框线表（`stroke: none`）以 text 策略抽取：抽到 1 表（表头 + 2 行），
  首行文本正确识别为表头；`structure_confidence="low"`、`needs_review=True`。
  同一样本以 lines 策略抽取为 0 表，符合「框线策略要求可见框线」的预期差异。

### 6. 失败与确定性

- 后端缺失（monkeypatch `table_backend_available()` 返回不可用）：
  抛 `TableExtractionError(code="backend_missing")`，不写空报告；
  CLI `ingest --tables --json` 返回退出码 1 且 JSON `code="backend_missing"`。
- 加密 PDF（pypdf `encrypt` 写入，索引状态 `encrypted`）：
  报告记录 `code="encrypted"` 错误、整体 `status="partial"`，
  同项目其他 PDF 的表格仍正常抽出（`tables=1`）。
- 重复运行两次 `extract_tables`：物理表 ID、逻辑表 ID、评分候选 ID 前后一致。

## 自动化测试覆盖

`tests/test_tables.py` 共 14 项测试，覆盖：单页框线表、合并单元格、
跨页长表合并、评分候选、无表格 PDF、后端缺失（API 与 CLI 两路）、
非法策略、加密跳过、重复运行确定性、text 策略低置信、CLI JSON/文本输出、
不带 `--tables` 时行为不变、doctor 的 pdfplumber 可选检查登记。

## 限制

- 仅处理索引中已登记且有文本层的 PDF；OCR 表格未实现，
  扫描件无文本层页面直接跳过，不做 OCR 后表格识别。
- 评分候选仅限结构层：分值、评分标准、等级等语义须由 Agent 结合原文抽取，
  再经 `req-import` 校验；本模块不输出已校验的评分结论。
- 跨页合并判定较严格（相邻页、列数与表头完全相同、前表触页尾 82%、
  后表自页首 18% 内）；不满足阈值的续表输出为独立逻辑表。
- 表头固定为第一行（`header_rows=[0]`），多行表头未支持。
- 无框线表格依赖文本对齐推断，text 策略结果须人工或 Agent 复核
  （`needs_review=true`、置信度 `low`）。
- 全部证据来自 typst 合成样本；真实招标文件的扫描质量、复杂框线、
  跨页排版差异尚未验证，不宣称已通过真实样本兼容性验收。
