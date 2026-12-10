# ADR-0038：Primavera XER 最小交换切片

- 状态：已采纳（最小切片，未以 Primavera P6 打开验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

Phase 3 进度计划当前只有内部整数工作日模型
（`data/activities.json`、`data/resource_assignments.json`），
MSPDI 最小切片（ADR-0027）已覆盖 Microsoft Project XML 一侧。
任务书 §9.2 与 §19.1 要求按需求实现经验证的 MSPDI XML/P6 XER
交换格式，并明确无法互换的属性。本切片只实现 XER 文本的最小子集：
导出内部计划为结构合法的 XER 文本、同构文件可往返导入，
不承诺与真实 Primavera P6 的互通，不声称支持 MPP。

## 决策

1. 范围：
   只实现 XER 子集的导出与导入 Python API
   （`tenderblueprint.interchange.xer`），不新增 CLI。
   导出读取项目 `data/activities.json` 与
   `data/resource_assignments.json`（含 Schema 校验），
   或直接接收活动/分配列表（模块级 `activities_to_xer`）；
   文件写入原子完成（同目录临时文件 + `os.replace`）。
   导入只解析本切片导出的子集，返回内部活动/分配/资源结构。
2. 支持的表与映射（1 工作日 = 8 小时）：

   | 表 | 字段 | 内部映射 |
   |---|---|---|
   | `PROJECT` | `proj_id`、`proj_short_name` | 固定 `1` + 项目名（默认 `TenderBlueprint 项目`） |
   | `CALENDAR` | `clndr_id`、`clndr_name`、`day_hr_cnt`、`week_hr_cnt` | 默认日历 5×8：`8`、`40` |
   | `TASK` | `task_id`、`task_code`、`task_name`、`target_drtn_hr_cnt` | `task_id` 为顺序编号，`task_code` 为内部 `id`，`task_name` 为 `name`（缺省取 `id`），`target_drtn_hr_cnt = duration_days * 8` |
   | `TASKPRED` | `task_id`、`pred_task_id`、`pred_type`、`lag_hr_cnt` | `pred_type` 映射 `PR_FS`/`PR_SS`/`PR_FF`/`PR_SF`，`lag_hr_cnt = lag_days * 8` |
   | `RSRC` | `rsrc_id`、`rsrc_name`、`rsrc_kind`、`unit_name` | 按 `(resource_kind, trade, unit)` 去重（首次出现顺序）；`rsrc_name` 为 `trade`（缺省取种类），`rsrc_kind` 原样保存内部四种枚举以便往返，`unit_name` 为 `unit` |
   | `TASKRSRC` | `task_id`、`rsrc_id`、`target_qty_per_hr` | `target_qty_per_hr` 直写内部 `quantity`，不做总量折算 |

3. 编码与转义策略：
   XER 为制表符分隔的纯文本，无引号转义机制。
   导出固定 UTF-8（无 BOM）、`\n` 换行；
   字段值（活动 ID/名称、工种、单位、项目名等）含 tab/CR/LF
   即拒绝导出，不做转义或替换。
   导入按 UTF-8（容忍 BOM）解码，逐行按 tab 拆分；
   记录字段数与 `%F` 字段数不符即显式拒绝。
4. 时间口径：
   只支持整数工作日。导入时 `target_drtn_hr_cnt` /
   `lag_hr_cnt` 不是 8 的整数倍、非整数或工期为负即拒绝，
   不静默取整或折算日历日期。时距允许负值（与内部模型一致）。
5. 明确不支持（出现非空值即拒绝）：
   - 活动字段：`calendar_id`、`work_package_id`、`constraints`、
     `source_assumptions` 及其他未知自定义字段；
   - 分配字段：`start_day`、`end_day`、`efficiency`、
     `efficiency_unit`、`source`、`assumption_note`；
   - 依赖类型：`PR_FS`/`PR_SS`/`PR_FF`/`PR_SF` 以外的任何值；
   - 资源种类：四种内部枚举以外的种类。
6. 不保留的字段（已知的往返损失，不隐藏）：
   - `assignment_id` 在 `TASKRSRC` 中没有字符串位置，
     导入时按行序重生成为 `xer-<n>`；
   - 活动 `milestone` 标记不在 `TASK` 最小字段内，
     里程碑以工期 0 的普通活动往返，标记丢失；
   - `trade` 为空时导出写种类名，导入后 `trade` 变为种类字符串。
7. 结构校验（导入）：
   未知表/字段、缺 `TASK`/`TASKPRED` 表、重复 `task_id`/
   `task_code`、悬空前置（`pred_task_id` 不存在）、自依赖、
   重复前置关系、非法时距等一律以稳定错误码 `invalid_xer`
   拒绝（`XERError` 继承 `RuntimeError`）；
   文件须以 `%E` 结束，`%E` 之后有内容即拒绝。

## 未实现与验证边界

- 未以 Primavera P6 打开导出文件验证：
  表/字段命名按公开 XER 字段资料与任务书约定写入最小子集，
  其中 `rsrc_kind`、`unit_name` 为保存内部四种资源枚举与单位的
  切片字段，并非经核实的 P6 标准字段；
  真实软件中的导入显示与排程结果未验证；
- 不支持完整 XER 表集、不支持日历例外与多日历（导出恒为默认 5×8）、
  WBS 层级、成本字段、基线/实际日期、约束字段；
- 不支持 .mpp 等任何二进制商业格式，二进制输入按非法文本拒绝；
- 不做排程：导入只还原网络结构，不调用 CPM 重算
  （需要时由调用方接 `planning.cpm.compute_cpm`）；
- 本切片不新增 CLI 命令，避免与主树命令面冲突；如需命令面另行决策。

## 后果

- 内部计划可生成结构合法的 XER 最小子集文本供外部查看，
  同构文件可往返导入且关键字段（活动 ID/名称/工期/
  依赖类型与时距、分配的活动/种类/工种/数量/单位）一致；
- 超出支持域的数据不会被静默丢弃、转义或近似吞入，
  调用方收到带稳定错误码的 `XERError`；
- 真实 P6 互通、完整表集与日历例外需后续切片另行验证后方可宣称支持。
