# ADR-0029：BoQ 跨单位换算对账最小切片

- 状态：已采纳（最小切片，仅 Python API，无新增 CLI）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

任务书 §6.2（清单）要求保留编码、名称、单位、数量、区域，
处理重复编码、空白数量及单位转换，并禁止默默将空值当零、
将不同单位直接相加。v4.2 §D 第 4 条要求数量及单位转换有
来源，不能把编码重复一概当错误（同一编码可有不同楼层/标段拆分）。

此前 `requirements/matrix.py` 只统计 BoQ 数量缺失/负数、
重复编码清单与未知单位集合，未做任何换算汇总；
`requirements/units.py` 已登记每种单位的 `dimension`、
`base_unit`、`factor_to_base`，但没有模块使用这些因子对
BoQ 数量求和。同一编码用 mm 与 m 混写、kg 与 m 混写、自定义
单位缺因子、未知单位均无确定性对账结果。

## 决策

### 1. 范围与入口

- 只实现 Python API
  `tenderblueprint.engineering.boq_reconcile.reconcile_boq`，
  不新增 CLI，不改 `cli.py`。
- 输入只读：项目 `data/boq_items.json` 与 `data/units.json`，
  经既有 `load_registry_data` 按 `boq_item`/`unit` schema 校验。
- 文件缺失抛 `BoQReconcileError`：BoQ 用 `boq_missing`、
  单位用 `units_missing`；坏 JSON、结构错误、schema 错误
  沿用 RegistryError 语义码（`invalid_json`/
  `invalid_structure`/`registry_schema`）。合法空数组是
  “零条目成功报告”，与文件缺失明确区分，不返回空成功掩盖缺失。
- `ProjectLock` 保护全程；生成前先清理旧报告
  `analysis/boq-reconciliation.json`，成功时原子写入，
  失败时旧报告不存在，不会把旧产物误认为本次结果。

### 2. 数量与因子（Decimal 精度）

- 数量与因子一律经 `Decimal(str(value))` 解析，
  乘法与求和全程在 Decimal 内完成，不使用浮点运算。
  例如 `0.1 m + 100 mm` 在 Decimal 路径精确得到 `0.2`，
  而浮点直接相加可出现 `0.30000000000000004` 类误差。
- 拒绝：布尔、字符串数量（schema 先行拦截为
  `registry_schema`，本模块亦防御性拒绝）、NaN/Infinity、
  负数 —— `invalid_quantity`（error 级）。数量缺失或为空
  为 `quantity_missing`，不按零计算。
- 单位按 `symbol` 或 `aliases` 在 units.json 中匹配；
  未匹配为 `unknown_unit`（error 级）。
- `factor_to_base` 缺失、为 null、布尔/字符串、非有限或
  非正数均为 `missing_factor`（error 级）。不得默认因子 1；
  基准单位自身也必须显式给出因子（例如明确写 1）才可换算。
  `base_unit` 缺失同样无法确定换算基准，按 `missing_factor`
  报告。

### 3. 编码分组与换算汇总

- 编码规范化：NFKC + 去首尾空白（NFKC 同时完成保守的全角
  转半角折叠），仅用于分组，报告 `groups[].code` 保留原始
  编码（取组内按 item_id 排序的首条原始值），
  `normalized_code` 另行给出规范化值。名称（`description`）
  同理规范化，仅用于重复判断，不改写原名。
- 按规范化编码分组。组可汇总的充要条件：组内每条数量有效、
  单位已登记且因子有效、`dimension` 一致且 `base_unit` 一致。
  满足时逐项记录
  `{item_id, original_unit, original_quantity, factor,`
  `base_unit, converted_quantity}` 并以 Decimal 求和为
  `total_in_base`，组状态 `converted`。
- 同组多种量纲、或同量纲但基准单位不同（如同为 count 的
  个/套、或时间量纲的工作日/日历天/小时互不可换）：
  报告 `dimension_conflict`（error 级），`total_in_base`
  为 null（不求和），`conversions` 为空，`reason` 写明
  冲突的量纲或基准单位。
- 组内任一条目不可换算（数量/单位/因子问题）而量纲未冲突：
  组状态 `blocked`，`total_in_base` 为 null，不做部分汇总，
  避免把不完整总量当成组总计。

### 4. 重复与拆分判定

编码重复不一概当错误：

| 情形 | 问题码 | 级别 | 汇总影响 |
|---|---|---|---|
| 同码、区域不同 | `multi_zone_split` | info | 允许拆分，正常换算汇总 |
| 同码+区域+单位+规范化名称+数量完全一致 | `duplicate_exact` | warning | 仍计入总计，提示怀疑重复录入待人工核对 |
| 同码+区域+单位但数量不同 | `quantity_conflict` | error | 仍计入总计，提示该区该单位工程量不一致 |

- 单位一致性按解析后的单位（symbol）判断，别名写法与
  标准符号写法视为同一单位（例如 米 与 m）。
- 数量一致性按 Decimal 值判断（1 与 1.0 相同）。
- 区域取 BoQ 的 `area` 字段规范化值；区域为空的条目不参与
  多区域判定。无编码条目各自成组，不相互做重复比较。

### 5. 报告

写 `analysis/boq-reconciliation.json`（`write_report=False`
时只返回不写文件），结构：`generated_at`、`summary`
（items/groups/converted_groups/dimension_conflicts/
missing_factors/unknown_units/duplicate_exact/
multi_zone_splits/quantity_conflicts/errors/warnings）、
`issues`（severity→code→编码→区域→item_ids 确定性排序，
含 severity、code、boq_code、item_ids、zone、message）、
`groups`（code、normalized_code、units、dimension、
base_unit、total_in_base 或 null、conversions、status、
reason、item_ids）、`sources`（boq_items.json 与 units.json
的 SHA-256）、`not_implemented`。

分组、换算记录、issues 均确定性排序，重复运行结果一致
（`generated_at` 除外）。报告边界将 Decimal 结果转为
JSON 数字：整数写为 int、非整数写为 float（不参与后续
计算）；原始输入文件保持不变，以 `sources` 哈希追溯。

## 支持域与未实现项

本切片只对已登记的 `data/boq_items.json` 条目做单位对账，
以下明确不在本切片内（报告 `not_implemented`）：

- 清单表结构解析：不解析 PDF/XLSX 清单表，不处理合并单元格、
  跨页表、公式单元格与汇总行/小计行。汇总行对账不在本切片；
  若汇总行被登记为普通条目参与对账，须由登记方另行标注，
  本模块不识别。
- 图纸对账：不比较图纸工程量与清单数量，不做量差对账。
- 工作包/内容块/页码关联：不建立 BoQ→工作包→方案内容块→
  最终页码的连接（v4.2 §D 后续工作）。
- 金额与综合单价、税率、取费换算不在本切片；
  仅 dimension/base_unit/factor 明确登记的同量纲单位可换算，
  未登记换算关系的单位组合一律不汇总。

## 后果

- mm/m 等同量纲同编码条目可确定性换算到基准单位并汇总，
  含全角编码、别名写法等登记差异；计算无浮点误差。
- 不同量纲、缺因子、未知单位、数量无效/缺失均显式报告，
  不强行相加、不默认因子 1、不把空数量当零。
- 同编码跨楼层/标段拆分作为 info 正常汇总，不再被误报为错误；
  真正可疑的重复录入（warning）与同区数量冲突（error）
  分开呈现，由人工据此核对原始清单后修正登记。
- 真实清单表解析、图纸量差与汇总行核对需要新的数据通道，
  须另行切片验证后方可宣称支持。
