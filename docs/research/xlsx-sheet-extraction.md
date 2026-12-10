# XLSX 工作表结构抽取实测记录

- 日期：2026-12-10
- 结论：以 openpyxl 双次加载（公式簿 + 缓存簿）实现 XLSX 工作表
  结构抽取 Python API 最小切片；多表、公式/缓存分离、合并单元格、
  表头候选、损坏源与截断均按预期显式处理。详见 ADR-0031。

## 环境与后端

| 项 | 实测值 |
|---|---|
| openpyxl 版本 | 3.1.5（`uv sync --all-extras` 安装） |
| openpyxl 许可 | MIT License（PyPI 分类器 `License :: OSI Approved :: MIT License`） |
| 引入方式 | 既有 optional extra `ingest`/`all`，核心依赖不变，本切片未新增依赖 |
| 合成样本生成 | openpyxl 现场写合成工作簿到项目 `input/`，再走既有 `index_inputs` 登记 |

## openpyxl 行为实测

以下均为本机对合成文件加载的实际结果，是实现取舍的依据：

1. **公式格无缓存**：`=SUM(C2:C3)` 在 `data_only=False` 下值为公式
   字符串、`data_type="f"`；在 `data_only=True` 下值为 `None`
   （openpyxl 只写 `<f>` 不写 `<v>`）。
   手工向 sheet XML 公式格注入 `<v>105.5</v>` 后，
   `data_only=True` 读出数值 `105.5` —— 与 Excel/WPS 保存格式一致。
2. **流式只读不可用**：`read_only=True` 的 worksheet 无
   `merged_cells` 属性、无 `dimensions` 属性
   （访问抛 `AttributeError`），故不能满足合并区域与维度抽取；
   实现改为普通模式加载两次（`data_only` 依次 False/True）。
3. **日期格**：`datetime.date` 写入后读回为 `datetime(2026,12,10,0,0)`，
   `data_type="d"`、数字格式 `yyyy-mm-dd`；转 ISO 字符串
   `2026-12-10T00:00:00`。
4. **错误格**：写入 `#DIV/0!` 并置 `data_type="e"` 后，
   两次加载均保留文本，类型为 `e` —— 输出标 `data_type="error"`。
5. **合并格**：合并后被覆盖格为 `MergedCell`、值 `None`、
   `data_type="n"`；`merged_cells.ranges` 给出
   `min_row/max_row/min_col/max_col/coord`。
6. **损坏文件**：非 zip 内容加载抛 `zipfile.BadZipFile`（“File is
   not a zip file”），实现据此记 `unparseable`。
7. **零表工作簿**：openpyxl 不能保存零表工作簿
   （保存抛 `IndexError: At least one sheet must be visible`）；
   手工清空 `xl/workbook.xml` 的 `<sheets>` 后得到的零表文件
   可被双次加载读出 `sheetnames=[]`，输出零表成功报告。

## 合成样本与实测结果

样本工作簿 `boq.xlsx` 两表：`清单`（A1:D9，含编码/名称/数量/单位
表头、整数 100、浮点 5.5 且数字格式 `0.00`、文本编码 `"001"`、
合计公式 `=SUM(C2:C3)`、日期、日期时间、布尔 TRUE、错误值
`#DIV/0!`、合并区域 `A8:B8`）与 `评分表`（2 行 2 列）。

- 汇总：`sources=1, sheets=2, cells=26, formulas=1,
  merged_ranges=1, truncated=0, errors=0`（`清单` 表 22 格，
  `评分表` 4 格）。
- 类型：`"001"` 保留字符串（`data_type="s"`，非数值 1）；
  `100`/`5.5` 数值正确，`C3` 数字格式保留 `0.00`；
  布尔格 `value=true, data_type="b"`；
  日期格 ISO 字符串且 `data_type="d"`；
  错误格文本 `#DIV/0!` 且 `data_type="error"`。
- 公式：`C4` 的 `formula="=SUM(C2:C3)"`，无缓存时
  `value=null, cached_value_null=true`（不记 0）；
  注入 `<v>105.5</v>` 后 `value=105.5, cached_value_null=false`。
- 合并：`merged_ranges` 含 `range="A8:B8"` 与锚点 `A8`；
  `B8` 记录 `covered_by="A8"`、`value=null`；
  全表 `合并项` 文本仅在锚点出现 1 次。
- 表头候选：前 5 个非空行（行 1–5），行 1 文本为
  `["编码","名称","数量","单位"]`；仅候选，不声明已识别表头。
- 空单元格省略：从未写入坐标（如 `D9`、`E1`）不输出记录。
- 损坏源：索引后将另一源文件替换为非 zip 字节，
  报告记 `unparseable` 且 `status="partial"`，
  未损坏源的 2 张表照常抽出。
- 零表工作簿：报告 `sheets=0, cells=0, status=ok`，
  与损坏文件明确区分。
- 确定性：重复运行两次，剔除 `generated_at` 后索引报告相等，
  每源明细文件字节一致；旧目录文件被清理。

## 自动化测试覆盖

`tests/test_sheets.py` 共 15 项测试，覆盖：多工作表与
字符串/数字/布尔/日期/错误值类型、空单元格省略、公式无缓存
（`cached_value_null=true` 且值为空）与带缓存两路、合并锚点与
被覆盖格、表头候选行号与文本对齐、损坏 xlsx 记录 `unparseable`
且其他源继续、后端缺失 `backend_missing`、索引缺失、未知过滤器、
按路径过滤、单元格上限截断可见（小上限验证机制并断言真实常量
200000）、重复运行确定性与旧文件清理、`write_report=False`、
零表工作簿与无 XLSX 源的零报告。

## 限制

- 只处理索引中已登记（`source_status="registered"`）的 XLSX 源；
  索引层判为不可解析的源记录错误后跳过，不在本切片重试解析。
- 普通加载两次，大文件先全量载入内存；单表 200000 条记录上限
  只约束输出规模，流式只读优化、超大文件内存未实现
  （openpyxl 的 `read_only` 模式缺合并/维度信息，见上）。
- 语义列映射、单位推断、BoQ 入库、图表与透视表不实现：
  结构候选须由 Agent 映射后经后续流程使用，
  换算对账见 ADR-0029。
- 全部证据来自 openpyxl 合成样本；真实招标清单文件的
  公式缓存习惯（Excel/WPS）、复杂合并布局、跨表引用等
  差异尚未验证，不宣称已通过真实样本兼容性验收。
