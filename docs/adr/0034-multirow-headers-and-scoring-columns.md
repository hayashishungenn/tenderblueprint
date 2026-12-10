# ADR-0034：PDF 多行表头支持与评分表列角色映射

- 状态：已采纳（最小生产切片；真实招标文件样本未验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发
- 前置：ADR-0028（PDF 表格结构抽取与评分结构候选）

## 背景

ADR-0028 的表格抽取固定首行表头（`header_rows=[0]`）。真实招标文件评分表
常为两行表头：第一行为分组标题（跨列合并，如“评分项”下分“名称/标准”），
第二行为子项名；部分表格为三行。固定首行使 `header_text` 丢失子项名，
跨页续表的重复表头比较与后续列识别都建立在残缺表头上。

评分语义抽取仍按既有分工进行：Agent 结合原文产出要求候选，经
`req-import` 的确定性校验（来源/页码/摘录字面/分值结构）后才登记。
T14 候选每行只有 `texts/cells/locator`，没有表头信息，列与列的角色
关系只能在下游人工辨认。本切片补齐两件确定性工作：多行表头结构化，
以及按表头文本映射列角色并解析纯数字分值，输出结构行供 Agent 核验。

## 决策

### 1. 多行表头（`ingest/tables.py`）

1. `extract_tables(..., header_rows: int | None = None)`：
   - 显式值优先，须为 1-3 的整数（布尔拒绝）；超过某表行数报
     `invalid_header_rows` 并整单失败，不降级为单页错误吞没。
   - `None` 时默认首行（`header_detection="default_first_row"`），
     仅在一个受限条件下自动识别两行表头
     （`header_detection="auto_two_row"`）：首行存在跨列合并
     （`col_span>1`）、第二行非空、首两行均无纯数字单元格。
     自动识别不做三行，不推断其他形态。
   - CLI：`ingest --tables --table-header-rows N`。该参数必须与
     `--tables` 一起使用，未给 `--tables` 时报
     `header_rows_without_tables`（错误码稳定，退出码 1），不静默忽略。
2. 规范化表头：`header_rows` 为行号列表（如 `[0, 1]`）；
   `header_text` 按列拼接各表头行该列文本（如“评分项/子项”），
   同一列内相同文本只保留首次，合并占位格文本为空故不重复。
   原始逐行文本另存 `header_row_texts` 供追溯。
3. 跨页续表：合并判定与重复表头剔除改用规范化多行表头
   （`_can_merge` 比较规范化 `header_text`，`_repeated_header_count`
   按首表表头行数逐行比较）。逻辑表继承首段的 `header_rows`、
   `header_detection`、`header_row_texts`。
4. 评分候选行携带规范化 `header_text`、`header_rows`、
   `header_detection`、`column_count`，数据行从全部表头行之后开始。

### 2. 评分表列角色映射（`requirements/scoring_table.py`，仅 Python API）

1. 入口：`map_scoring_table(path | dict)` 纯映射（不写文件）；
   `map_scoring_rows(project_dir)` 读
   `analysis/tables/scoring-candidates.json`，在 ProjectLock 内先清
   理旧报告、再原子写入 `analysis/scoring-table-rows.json`。
   候选缺失报 `candidates_missing`，坏结构（非对象/缺数组/数据行
   缺 texts 与 cells）报 `candidates_invalid`。
   旧版候选行未带 `header_text` 时，项目版回退读取同目录
   `analysis/tables/index.json` 的逻辑表头；纯映射函数的 dict 输入
   可带 `logical_tables`/`tables` 提供表头。
2. 列角色按表头文本别名匹配（规范化后包含匹配，长别名与精确相等
   优先）：

   | 角色 | 别名 |
   |---|---|
   | `item_code` 序号 | 序号、编号、项号 |
   | `criterion` 评分项 | 评分项、评审因素、评审项目、项目、内容 |
   | `score` 分值 | 分值、分数、满分、权重 |
   | `rule` 评分标准 | 评分标准、评审标准、评分细则、评分办法、标准 |

   总分列（合计/小计/总分）在角色判定前单独识别，登记在表级
   `total_columns` 与行级 `total_values`，不参与行映射。
3. 行输出含 `source_id/page/table_id/row_index`、`criterion_text`、
   `item_code`、`score_raw`、`score_value`（Decimal 转 JSON 数字；
   非纯数字置 null 并警告 `score_unparsed`）、`rule_text`、`cells`、
   `locator`（页码+bbox）、`warnings`、`confidence="structure_mapped"`、
   `note`（语义/规则须 Agent 核验并经 `req-import`）。
4. 歧义与缺失的处置：
   - 同一角色命中多列：取首列，表级与行级记 `ambiguous_column`
     警告并记录全部候选列（`role_candidates`）。
   - 评分项列或分值列缺失：该表行 `mapping_status="incomplete"`，
     给出 `incomplete_reasons`（`missing_criterion_column` /
     `missing_score_column`），已确定的其他字段照常输出，不猜测补齐。
   - summary 按行计数：`rows/mapped/score_parsed/ambiguous/incomplete`，
     另含 `tables/ambiguous_tables/total_columns`。
5. 报告含 `not_implemented`：
   `semantic_rule_validation`、`criterion_creation`、
   `total_score_reconciliation`。本模块不生成 criteria，不判断评分
   语义，不对总分做对账。

### 3. 与 req-import 的分工

本切片只完成结构层两项：表头行划分与列角色/分值数字解析。
Agent 仍负责把结构行转写为要求候选（原文、分类、适用性、评分规则
语义），并经 `req-import` 的来源登记、页码范围与摘录字面校验后才
登记为 requirement/criterion。结构行的 `score_value` 是单元格文本的
数字解析结果，不代表已核验的最高分；结构行不得直接当作评分结论。

## 支持域与判定规则

- 自动两行识别的三个条件缺一不可；无跨列合并的双行表头只能显式指定。
- 纯数字判定：规范化后去除千分位逗号与空格，匹配
  `^[+-]?(\d+(\.\d*)?|\.\d+)$`。任一表头单元格为纯数字即不自动识别，
  避免把数据行误判为第二行表头。
- 分值解析只接受纯数字文本（同上判定）；“20分”“待定”等带后缀或
  文字保持 null 并警告，不抽取局部数字。
- 列角色包含匹配的误判风险由别名长度与精确相等双重加权控制；
  评分标准列优先长别名“评分标准”而非短别名“标准”。
- 显式表头行数等于表格行数时允许（表头-only 表），超过才报错；
  自动识别要求至少两行且第二行为表头行。

## 失败语义

- `invalid_header_rows`：参数非 1-3 整数，或显式行数超过某表行数；
  整单失败，CLI 退出码 1。
- `header_rows_without_tables`：CLI 单独给 `--table-header-rows`
  未给 `--tables`；整单失败，退出码 1。
- `candidates_missing` / `candidates_invalid`：评分映射输入缺失或
  坏结构；项目版失败时旧报告已清理，不保留陈旧结果。
- 无表格 PDF、空候选列表：报告照常产出，行数为 0，不报错。

## 未实现

- 三行表头的自动识别（显式指定三行已支持）。
- 评分语义与规则校验、criteria 生成、总分对账（显式登记于
  `not_implemented`）。
- 合计行/小计行的行级识别与剔除：总分列单独标记，数据行照常输出。
- OCR 表格、多行表头在无框线 text 策略下的可靠性验证。
- 真实招标文件样本验证：证据为 Typst 合成 PDF 与合成候选 JSON，
  真实表格的合并方式与表头写法仍需后续切片验证。

## 后果

- 多行表头的表格结构、跨页合并与评分候选表头不再丢失子项名，
  下游列映射可直接消费规范化表头。
- 评分表结构行可追溯到源文件、页码、行号与 bbox，并显式标注
  结构映射边界；Agent 核验与 `req-import` 校验仍是登记前必经关口。
- 自动识别范围严格收敛为单一形态，误判面局限于已登记条件内；
  其余形态必须显式指定或退回默认首行并在报告中可审计。
