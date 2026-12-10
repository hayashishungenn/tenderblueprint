# 评分表列角色映射实测记录（T20）

- 日期：2026-12-10
- 范围：`ingest/tables.py` 多行表头（合成 PDF）与
  `requirements/scoring_table.py` 列角色映射（合成候选 JSON）
- 结论依据：自动化测试实测结果；样本均为合成数据，未使用真实招标文件

## 样本与实测

### 多行表头（Typst 合成 PDF，pdfplumber 后端）

样本由 `tests/test_tables.py` 中标注 T20 的用例生成，Typst 0.15.1
编译，pdfplumber 0.11.11 抽取。

| 场景 | 样本构造 | 实测结果 |
|---|---|---|
| 两行表头自动识别 | 首行“基本信息”跨两列合并、两列 rowspan，第二行“名称/代码” | `header_detection="auto_two_row"`，`header_rows=[0,1]`，`header_text=["编号","基本信息/名称","代码","单位"]`，合并文本不重复 |
| 自动识别不触发 | 首行无跨列合并的双行表头 | `header_detection="default_first_row"`，仅首行为表头 |
| 显式两行 | 无跨列双行表头，`header_rows=2` | `header_detection="explicit"`，`header_text` 按列拼接两行（如“名称/品名”），数据行从第三行开始 |
| 显式三行 | 三行表头 + 一行数据，`header_rows=3` | `header_rows=[0,1,2]`，每列三段文本以 `/` 拼接 |
| 显式超出 | 两行表（表头+一行数据）指定 `header_rows=3` | 抛 `invalid_header_rows`，整单失败 |
| 非法参数 | 0、4、-1、2.0、"2"、True | 均抛 `invalid_header_rows` |
| 评分两行表头 | 序号 rowspan、评分跨两列、分值 rowspan，第二行为名称/标准 | 候选行跳过两行表头，`data_index` 从 0 开始，候选携带规范化 `header_text` 与 `header_detection="auto_two_row"` |
| 跨页两行表头 | 55 行数据、重复表头开关，表格跨两页 | 合并为 1 个逻辑表（两段），`repeated_header_rows` 记录续页 `[0,1]` 两行，逻辑总行数 57（两行表头+55） |
| CLI | `--tables --table-header-rows 2` | 报告 `header_rows_requested=2`，物理表 `header_detection="explicit"` |
| CLI 误用 | 仅给 `--table-header-rows 2` 不带 `--tables` | 退出码 1，错误码 `header_rows_without_tables`，不生成索引 |
| CLI 越界 | `--tables --table-header-rows 9` | 退出码 1，错误码 `invalid_header_rows` |

既有单行表头用例在新逻辑下结果不变：`header_detection` 为
`default_first_row`，`table_id` 未变化（表头文本未变）。

### 评分表列角色映射（合成候选 JSON）

样本由 `tests/test_scoring_table.py` 构造，模拟 T14
`scoring-candidates.json` 的候选行形态（含 `texts/cells/locator`，
新增 `header_text`）。

| 场景 | 样本构造 | 实测结果 |
|---|---|---|
| 基本映射 | 序号/评分项/分值/评分标准四列，三行数据 | 四角色列号正确；`20 -> 20`、`15.5 -> 15.5`（Decimal 转 JSON 数字）；`待定 -> null` 并记 `score_unparsed` |
| 别名与多行表头 | 编号/评审因素子项/满分/评审标准 | 别名命中序号、评分项、分值、评分标准；`10.50 -> 10.5` |
| 缺分值列 | 序号/评分项/评分标准 | 行 `mapping_status="incomplete"`，理由 `missing_score_column`，`score_value=null`，评分项文本照常输出，报告 `status="partial"` |
| 缺评分项列 | 序号/分值/评分标准 | 理由 `missing_criterion_column`，分值照常解析 |
| 同角色多列 | 分值与分数两列（值 20/99） | 取首列 20，表级与行级记 `ambiguous_column`（含全部候选列与 chosen），`summary.ambiguous` 按受影响行计为 2 |
| 总分列 | 增设合计列（值 100） | 计入表级 `total_columns` 与行级 `total_values`，不参与行映射、不影响分值列判定 |
| 表头兜底 | 候选行无 `header_text`、报告带 `logical_tables` | 按 `logical_table_id` 取逻辑表头完成映射 |
| 严格解析 | “20分”、空字符串、`0` | “20分”->null 并警告（不抽局部数字）；空->null 无警告；`0 -> 0` |
| 坏候选 | 缺数组、非对象行、缺 texts/cells、坏 JSON、文件缺失 | 分别报 `candidates_invalid` / `candidates_missing`；项目版失败后旧报告已清理 |
| 确定性 | 同一输入连续映射两次（项目版与纯函数各一次） | 除 `generated_at` 外报告完全一致 |

## 边界确认

- 结构行 `confidence="structure_mapped"`，每行 `note` 明示须经
  Agent 核验与 `req-import`；模块不生成 criteria、不做总分对账
  （报告 `not_implemented` 已登记三项）。
- 全部样本为合成数据。真实招标文件评分表的合并方式、表头写法与
  分值文本形态未验证；在真实样本上运行前，自动识别与别名匹配的
  命中结果仍须人工核对结构行后才可进入 req-import。
