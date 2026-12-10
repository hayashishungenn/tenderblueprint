# ADR-0031：XLSX 工作表结构抽取（openpyxl 后端，Python API 最小切片）

- 状态：已采纳（最小生产切片；真实清单文件样本未验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

任务书 §6.2（清单）要求保留编码、名称、项目特征、单位、数量、区域，
处理合并单元格、跨页表、重复编码、公式单元格、空白数量及单位转换，
并明确“原始公式及可用计算结果分别保存。禁止默默将空值当零或将不同
单位直接相加”。v4.2 §D 第 1 条要求在 ingest/indexer 上扩展来源定位，
登记 XLSX 工作表/行列；第 4 条要求数量及单位转换有来源。

此前 `ingest/indexer.py::_extract_xlsx` 只用 openpyxl 的
`read_only=True, data_only=True` 统计每表行数、非空单元格数并写
`workbook.json`，丢失单元格坐标、公式、缓存值区分、合并区域与值类型，
无法供 Agent 做清单/评分表语义映射，也无法支撑后续 BoQ 对账
（ADR-0029 已注明“清单表结构解析”不在其切片内）。

本切片只做工作表结构抽取，不做语义列映射、不推断单位、
不办 BoQ 入库，一律留待 Agent 结合原文与后续校验完成。

## 决策

### 1. 范围与入口

- 只实现 Python API
  `tenderblueprint.ingest.sheets.extract_sheets(project_dir, sources=None, write_report=True)`，
  不新增 CLI，不改 `cli.py`。
- 读取 `analysis/index.json`（缺失抛 `index_missing`；损坏/缺
  `sources` 数组抛 `index_invalid`），只处理 `type == "xlsx"` 且
  `source_status == "registered"` 的源；`sources` 过滤器按
  `source_id` 或相对路径匹配，未知项抛 `unknown_source`。
- 后端为既有可选依赖 openpyxl（extra `ingest`/`all`），核心依赖不变。
  缺失时抛 `backend_missing`（提示 `uv sync --extra ingest`），
  不返回空结果冒充成功。
- 产物：`analysis/sheets/index.json`（汇总 + 每源摘要/表清单/合并/
  表头候选/错误，不含逐格明细）与
  `analysis/sheets/<source_id>.json`（逐表单元格明细，含 `rows`）。
  summary 字段为
  `sources/sheets/cells/formulas/merged_ranges/truncated/errors`。
  写入前清理旧 `analysis/sheets` 目录，全程 `ProjectLock` 保护，
  原子写入，输出确定性排序，重复运行结果一致（除 `generated_at`）。

### 2. 两次加载与配对

每个工作簿加载两次并按工作表名配对：

- `data_only=False` 取公式：单元格值为公式字符串时 `data_type="f"`，
  原式保留在 `formula` 字段；
- `data_only=True` 取缓存值：Excel/WPS 保存时写入的 `<v>` 计算结果。

不使用 openpyxl 的 `read_only=True` 流式模式：实测 3.1.5 该模式的
worksheet 无 `merged_cells` 属性且无 `dimensions` 属性
（`AttributeError`），无法满足合并区域与维度抽取要求，
故以普通加载模式只读打开两次（不修改源文件）。

### 3. 公式/缓存值语义

单元格记录字段：`row`、`column`、`coordinate`、`value`、`formula`、
`cached_value_null`、`number_format`、`data_type`，被覆盖格另带
`covered_by`。

- 有公式且有缓存值：`formula` 保留原式，`value` 为缓存值，
  `cached_value_null=false`，`data_type` 取缓存格类型
  （错误缓存值标 `"error"`）。
- 有公式无缓存值：`formula` 保留原式，`value=None`，
  `cached_value_null=true`，`data_type="f"`。**禁止记 0**，
  也不把公式当计算结果。本切片的测试用 openpyxl 生成的合成文件
  正属于无缓存情形（openpyxl 只写 `<f>` 不写 `<v>`），
  另有测试手工注入 `<v>105.5</v>` 验证带缓存情形。
- 无公式：`value` 为单元格值，`cached_value_null=false`，
  `formula=None`。
- 值类型 JSON 安全化：字符串/整数/浮点/布尔原样保留
  （貌似数字的文本编码如 `"001"` 保留为字符串 `data_type="s"`）；
  日期/时间转 ISO 字符串（`date`/`datetime`/`time` 的
  `isoformat()`）；错误值保留文本（如 `#DIV/0!`）且
  `data_type` 标 `"error"`；非有限浮点转字符串，
  不写出非法 JSON。

### 4. 合并单元格语义

- 每表输出 `merged_ranges`：`range`（如 `A8:B8`）、
  `min_row/max_row/min_col/max_col` 与 `anchor`（左上角锚点坐标）。
- 值只出现在锚点格；区域内其余格输出记录，
  `value=None` 且 `covered_by` 指向锚点坐标，不重复内容。
- 汇总计数按区域数计（`summary.merged_ranges`），
  不按被覆盖格数重复计入。

### 5. 空单元格、表头候选与单元格上限

- 空单元格默认省略，只输出非空/公式/被覆盖格记录，
  避免稀疏大表膨胀。
- 每表输出 `max_row`、`max_column`、`dimensions` 与
  `header_candidates`：前 5 个非空行（行号 + 按列对齐的文本列表，
  被覆盖/空列为空串）。仅候选，**不声明已识别表头**，
  语义映射由 Agent 完成。
- 安全上限：单表最多输出 200000 个单元格记录（`CELL_LIMIT`）。
  超限时写入 `truncated=true`、`truncated_at`（首个未输出格坐标），
  summary 以 `truncated` 计数截断表数量，不悄悄截断。
  此上限约束输出记录数；普通加载仍会把工作簿载入内存，
  超大文件内存占用不在本切片范围（见未实现项）。

## 支持域与判定规则

- 工作簿须可被 openpyxl 加载（标准 OOXML `.xlsx`）；
  加密/损坏文件走失败语义，不尝试解密或修复。
- 公式识别以 openpyxl 的 `data_type == "f"` 且值以 `=` 开头为准；
  普通文本格即使以 `=` 开头（`data_type="s"`）也按文本处理。
- 表头候选“非空行”指行内存在值或公式的已输出记录；
  纯被覆盖行不计入。
- 零工作表工作簿（openpyxl 读出 `sheetnames=[]`）输出零表成功
  报告，与文件损坏明确区分。注意 openpyxl 本身不能保存
  零表工作簿（报 `IndexError: At least one sheet must be visible`），
  测试中以手工改写 `workbook.xml` 的方式构造。

## 失败语义

- 后端缺失：`backend_missing`，整单失败，不写报告。
- 索引缺失/损坏、未知 `sources` 过滤器：对应错误码整单失败。
- 索引中非 `registered` 的 XLSX 源（解析失败登记等）：
  记录 `unparseable`（或状态异常时的 `source_unparseable`）
  错误并跳过，其他源继续；报告 `status="partial"`。
- 源文件不存在：`source_missing`；路径越出项目目录：`unsafe_path`；
  均记录并继续其他源。
- 工作簿打开失败（损坏文件）：记录 `unparseable` 并继续其他源。
- 单表抽取失败：记录 `sheet_failed`（含表名），该表跳过、
  同源其他表与该源其他工作簿继续。
- 全部无 XLSX 源或零表工作簿：不是错误，报告照常写出
  （`sources=0` 或 `sheets=0`，`status=ok`）。

## 许可

- **openpyxl**：MIT License（PyPI 分类器
  `License :: OSI Approved :: MIT License`；本仓库实测安装版本 3.1.5，
  由既有 extra `ingest`/`all` 引入，本切片不新增依赖）。
  可随本项目分发，须在第三方声明中保留其许可与版权信息（见研究文档）。

## 未实现与验证边界

明确不在本切片内（报告 `not_implemented`）：

- 语义列映射未实现：不判断哪列是编码/名称/单位/数量，
  不声明已识别表头；清单/评分语义由 Agent 映射。
- 单位推断未实现：数值与单位字符串原样输出，不做换算、
  不直接相加（换算对账仍是 ADR-0029 的职责）。
- BoQ 入库未实现：不把抽取结果登记为 `data/boq_items.json`，
  不处理汇总行/小计行识别。
- 图表与透视表未实现：图表对象、透视表缓存、图片附件不抽取；
  只读单元格结构与合并区域。
- 流式只读加载（`read_only=True`）不支持：大文件内存优化、
  非相邻/未保存区域的稀疏读取不在本切片；输出上限只约束记录数。
- 尚未用真实清单文件样本验证：本切片证据为 openpyxl 合成样本
  与自动化测试，真实招标清单的公式缓存、合并布局、打印区域等
  差异仍需后续切片用真实样本验证后方可宣称生产可用。

## 后果

- 已索引 XLSX 的工作表结构可确定性抽取为可追溯 JSON：
  每个单元格有坐标、类型、数字格式与公式/缓存值区分，
  合并覆盖关系显式标记，空值不涂零。
- Agent 可在该结构上做清单/评分表语义映射，并与 ADR-0029
  的 BoQ 对账衔接；语义与换算结论不在本模块产生。
- 损坏文件、单表失败、截断均为显式记录，不静默吞没；
  后端缺失整单失败，不冒充成功。
