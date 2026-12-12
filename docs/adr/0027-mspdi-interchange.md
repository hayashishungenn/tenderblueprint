# ADR-0027：MSPDI XML 最小交换切片

- 状态：已采纳（最小切片，未以真实 MS Project 打开复验）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

Phase 3 进度计划当前只有内部整数工作日模型
（`data/activities.json`、`data/resource_assignments.json`），
CPM 计算不依赖外部格式。
需要一个开放格式的最小交换面，把计划导出给外部工具查看，
并能把同构 MSPDI 文件导回内部结构，
同时不承诺任何商业格式能力。
MSPDI（Microsoft Project XML，纯文本 XML）是开放度最高的
Project 交换格式，可用标准库解析，无需引入外部依赖。

## 决策

1. 范围：
   只实现 MSPDI 子集的导出与导入 Python API
   （`tenderblueprint.interchange.mspdi`），不新增 CLI。
   导出读取项目 `data/activities.json` 与
   `data/resource_assignments.json`（含 Schema 校验），
   或直接接收内部活动/分配列表；
   导入返回内部活动/分配/资源结构。
2. 支持的映射：

   | 内部字段 | MSPDI 元素 | 约定 |
   |---|---|---|
   | `id` | `Task/UID`、`Task/ID`（顺序编号）+ `Notes` 编码原 ID | 导入优先读 Notes 中的原 ID，无编码时以 UID 字符串为 ID |
   | `name` | `Task/Name` | |
   | `duration_days` | `Task/Duration` | `PT#{工作日*8}H#M0S`，1 工作日 = 8 小时 |
   | `milestone` | `Task/Milestone` | 0/1 |
   | `predecessors[].type` | `PredecessorLink/Type` | 数值码 0=FF、1=FS、2=SS、3=SF |
   | `predecessors[].lag_days` | `PredecessorLink/LinkLag` + `LagFormat=7` | 十分之一分钟计，`lag_days * 4800`（1 工作日 = 480 分钟 = 4800 十分之一分钟；`LagFormat=7` 表示“天”） |
   | 资源种类/工种/单位 | `Resource/Name`（工种）+ `Resource/Type` + `Notes` 编码 | 无 Notes 时按 Type 近似（0=material，其余=labor） |
   | `activity_id`、`quantity` | `Assignment/TaskUID`、`Assignment/Units` | Units 直写数量，不做百分比换算 |

3. 时间口径：
   只支持整数工作日。
   导入时工期不是 480 分钟整数倍、时距不是 4800（十分之一分钟）整数倍
   即显式报错，不静默取整或折算日历日期。
   导出不写 `Start`/`Finish`（无项目开始日期与日历锚点）。
4. 明确不支持（出现非空值即拒绝，并列入模块常量）：
   - 活动字段：`calendar_id`、`work_package_id`、
     `constraints`、`source_assumptions` 及其他未知自定义字段；
   - 分配字段：`start_day`、`end_day`、`efficiency`、
     `efficiency_unit`、`source`、`assumption_note`；
   - 导入元素：`Calendars`/`Calendar`、`ActualStart`/`ActualFinish`、
     `BaselineStart`/`BaselineFinish`、`Constraint`、`Deadline`、
     `Start`、`Finish`；
   - 依赖类型：FS/SS/FF/SF 以外的任何 Type 码；
   - 资源种类：四种内部枚举以外的种类。
5. 不保留的字段：
   `assignment_id` 在 MSPDI 中没有字符串位置，
   导入时按 Assignment UID 重生成为 `mspdi-<UID>`，
   原始字符串 ID 不往返。此项是已知的往返损失，不是缺陷隐藏。
6. 结构校验（导入）：
   根元素须为 `Project`；Task/Resource/Assignment UID 缺失、
   重复、非整数或引用不存在的 UID（前置、任务、资源）均显式拒绝；
   命名空间按本地名匹配，兼容无命名空间的生成器输出。

## 未实现与验证边界

- 商业格式一律不承诺：`.mpp`（二进制）、P6 XER/DWG/IFC 等均不在本切片内，
  二进制输入按非法 XML 拒绝；
- 未以真实 MS Project 打开导出文件复验：
  Type 数值码、LinkLag 十分之一分钟口径、LagFormat 取值按 MSPDI 字段约定写入，
  真实软件中的显示与排程结果未验证；
- 不处理多日历、班次、时区、实际/基线日期、约束与截止日期、
  成本字段、资源工时细分、任务大纲层级（WBS/OutlineLevel）；
- 不做排程：导入只还原网络结构，不调用 CPM 重算
  （需要时由调用方接 `planning.cpm.compute_cpm`）；
- 本切片不新增 CLI 命令，避免与主树命令面冲突；如需命令面另行决策。

## 后果

- 内部计划可生成结构合法的 MSPDI 文本供外部查看，
  同构文件可往返导入且关键字段（活动 ID/名称/工期/里程碑/
  依赖类型与时距、分配的活动/种类/工种/数量/单位）一致；
- 超出支持域的数据不会被静默丢弃或近似吞入，
  调用方收到带稳定错误码的 `MspdiError`；
- 真实 MS Project 互通、多日历与实际日期需后续切片另行验证后方可宣称支持。

## 修订说明（R3-05，2026-12-10）

- 单位修正：原实现把 LinkLag 按分钟写入（1 工作日 = 480），与 MSPDI
  规范不符。Microsoft Learn LinkLag 元素页原文为
  “The amount of lag in tenths of a minute.”
  （https://learn.microsoft.com/en-us/office-project/xml-data-interchange/linklag-element?view=project-client-2016；
  官方源码仓 https://github.com/MicrosoftDocs/office-developer-msproject-xml-docs/blob/main/project-xml-data-interchange/linklag-element.md 同文），
  故 1 工作日 = 480 分钟 = 4800（十分之一分钟）。导出改为
  `LinkLag = lag_days * 4800`，导入改为 `lag_days = LinkLag / 4800`，
  非 4800 倍数继续显式拒绝（`non_integer_workday_lag`）；
  0/±1 工作日分别写 0/±4800。交叉验证：MPXJ（github.com/joniles/mpxj）
  MSPDIWriter 以 `10.0 *` 分钟数写入 LinkLag。
- LagFormat：Microsoft LagFormat 元素页只说明它是 LinkLag 的格式
  （“The format for the amount of lag specified in LinkLag.”），未给出
  数值枚举表。交叉验证 MPXJ DatatypeConverter 将 `TimeUnit.DAYS`
  映射为 7，故现有 `LagFormat=7` 表示“天”是正确的，保持不变，
  仅修正 LinkLag 数值本身。
- 兼容影响：以旧口径（`lag_days * 480`）导出的 MSPDI 文件，其非零时距
  在真实 MS Project 中会被读成十分之一时长（例如 1 工作日时距显示为
  48 分钟）；旧文件导入新实现时，480 不是 4800 的倍数，会被拒绝为
  `non_integer_workday_lag`，不按猜测倍率自动迁移。零时距文件不受影响。
- 验证方式：新增独立手写 XML 夹具测试（不经本模块导出），覆盖
  LinkLag = 4800/0/-4800/9600 的导入反算与 4801 等非整数工作日拒绝，
  并断言导出 XML 文本中的 LinkLag 数值；原自往返测试保留。
- 仍暂缓：外部 MS Project/P6 实机复验仍暂缓，本修订只保证按官方文档
  单位换算，不宣称目标软件互通验证通过；XER 交换保持实验性，不变。

## 修订说明（Phase 11 依赖码裁决，2026-12-13）

- 依赖码修正：原映射 SS=2、SF=3 写反，已修正为 FF=0、FS=1、SF=2、SS=3
  （决策、证据来源与兼容影响见 ADR-0049）。FS/FF 未变；按旧码导出的
  SS/SF 文件在真实软件中读反，须重新导出，不自动迁移。
- 本批以原始 XML 文本断言与独立手写夹具覆盖四类码及 LinkLag/LagFormat
  一致性；真实 MS Project 打开复验仍为 pending，不宣称验证通过。
