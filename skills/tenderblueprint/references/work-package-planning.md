# 工作包—流水—资源—计划衔接（work-package-planning，S05）

## 1. 定位

把招标/清单条件、施工段与作业面、班组与生产率、合同节点与日历编译为同源四件套。确定性计算在 `src/tenderblueprint/planning/work_packages.py`：

| 输出 | 内容 |
|---|---|
| `analysis/work-packages.json` | WBS/活动、工程量与单位、位置、班组构成、人数、机械、工日、工期取整、前置/后续、输入哈希、假设/未知、关键活动、里程碑 |
| `plans/flow.json` | 流水类型与节拍矩阵、步距、工作面释放与段间隙、特殊（脱离流水）活动、日期/关键路径/里程碑、`draw_data`（与 `plans/schedule.json` 同形的 schedule + 网络边 + 日劳动力） |
| `plans/handover.json` | 工序交接边（前置/后续、完成条件、检查点、双方班组、技术间歇与原因、排程交接日期、签认栏位）与施工段移交 |
| `plans/labor.json` | 日/周/月人数与工日（日序列为母本）、分工种与分工作包工日、机械台班、材料到货、峰值与限额核对 |

正文、图表与计划引用同一编译结果；改工程量/班组/节点后重新编译，不手工改单个数字。

## 2. 输入契约（单 JSON payload）

顶层字段：`case_id`、`title`、`contract`、`calendars`、`default_calendar_id`、`units`（可选）、`segments`、`flow_processes`（可选）、`boq_items`、`work_packages`、`resource_limits`（可选）、`assumptions`、`unknowns`、`options`（可选）、`auto_flow_links`（可选，默认关）。

- `contract`：`start_date`、`deadline_date`、`max_duration_workdays`（均可选）。无 `start_date` 时只输出工作日索引、无日期；多日历无开始日时告警 `calendar_not_applied`（warning，不阻断）。
- `calendars`：沿用 `calendar.schema.json`（`calendar_id`、`workweek`、`holidays`、`extra_workdays`）。活动引用多个日历且给出 `start_date` 时走多日历排程；`project_duration_workdays` 为默认日历口径最大 EF 索引，完成日以 `project_finish_date` 为准（与现有 plan 多日历报告一致）。
- `segments`：`segment_id`、`name`、`location`，顺序即流水段序。
- `boq_items`：沿用 `boq-item.schema.json`（`item_id`、`code`、`description`、`quantity`、`unit`）。
- `units`：沿用 `unit.schema.json`。给出时按量纲+基准单位核对生产率/机械产量与工程量单位；未给出时按单位字符串相等核对。
- `work_packages[]`（每个工作包即一个活动，`work_package_id` 同时作为 `wbs_id` 与活动 `id`）：
  - 身份与位置：`work_package_id`、`name`、`discipline`、`segment_id`、`location`、`process_id`、`calendar_id`（缺省为默认日历）、`milestone`（true 时工期 0，无需工程量/生产率/班组，可带 `deadline_date`）。
  - 量：`boq_item_id` 引用清单项，或直接给 `quantity`+`unit`（两者皆有且单位不一致为错误）。非零里程碑工程量必须为正数。
  - `crew`：`crew_id`（同班组跨段顺序/双重占用检查用）+ `members[]`（`trade`、`headcount_per_shift`、`shifts_per_day` 缺省 1）；单工种简写 `trade`+`headcount` 亦可。持证/法定资格岗位在 `trade` 中单列，不被产量摊薄（见 `labor-resources.md` §6）。
  - `productivity`：`value`、`unit`（形如 `m/人·工日` 或 `台/工日`）、`basis`（`person_day`|`crew_day`，须与后缀一致）、`source_type`（`enterprise_actual`|`quota`|`vendor`|`assumption`）、`source_ref`；假设类须再给 `assumption_id`（指向顶层 `assumptions[].assumption_id`）或 `source_ref` 说明，可选 `optimistic_value`/`conservative_value` 形成工期区间。无生产率即 `unknown`，不猜值。
  - `machinery[]`：`name`、`quantity`、`unit`，可选 `output_per_shift`+`output_unit`（形如 `m/台班`）；产量不足以在工期内完成工程量时报机械瓶颈。
  - `materials[]`：`name`、`quantity`、`unit`、`arrival_date`（可选）、`needed_work_package_id`（缺省本包）、`source_ref`。未登记到货日进入 `unknowns`，不编造日期。
  - `predecessors[]`：`work_package_id`、`type`（FS/SS/FF/SF）、`lag_days`、`technical_gap_days`（须 ≤ lag_days）、`gap_reason`、`handover_condition`、`check_point`、`overlap_policy`（`forbidden` 时须 FS 且 lag≥0）。`parallel_with[]` 可声明禁止搭接的并行对，排程重叠即阻断。`auto_flow_links=true` 时自动补同过程相邻段、同段相邻过程的 FS0 边（已有显式边不重复，边上标 `auto=true`）。
  - `flow_excluded=true`：该过程（如唯一设备运输）脱离节拍矩阵单排，进 `flow.special_activities`，不参与流水类型/步距。
- `resource_limits[]`：沿用 `resource-limit.schema.json`。

## 3. 算法与边界

- 工日：`person_day` 口径 `man_days = Q/p`；`crew_day` 口径先 `crew_days = Q/p`，再 `man_days = crew_days × 每工作日人次`。工期 `duration = ceil(man_days / 每工作日人次)`（整数工作日；`crew_day` 口径即 `ceil(crew_days)`）。排程人日 `= 人次 × duration`，与名义工日的差额记 `rounding_slack_person_days` 并汇总进 `labor.totals.scheduled_minus_nominal`，不摊薄人数凑数。班次>1 时人日含班次乘积，`headcount_per_shift` 单列。
- 网络/日期：复用 CPM（`cpm.compute_cpm`）、单日历映射（`WorkCalendar`）、多日历排程（`multi_calendar.compute_multi_calendar`）；跨历时距在后继历计工作日（ADR-0035 口径由原模块负责）。里程碑日期映射沿用 plan 的边界处理。
- 资源：复用 `resources.build_resource_plan` / `build_multi_resource_plan`（多日历按自然日期、仅本历工作日计入）。峰值超限时问题清单指出峰值日与重叠活动。
- 流水类型：节拍矩阵（矩阵内过程 × 全部施工段）全相等 → `equal_beat`；各过程段内恒定且互成整倍 → `multiple_beat`；其余 → `irregular_beat`（滚动对齐）。步距 = 首段后过程排程开始 − 前过程排程开始（`basis` 字段注明）。段间隙 = 段内过程链相邻两包 `gap = 后.es − 前.ef`（负数为搭接，正者区分技术间歇/闲置，`kind` 字段标注）。
- RCPSP：仅 `options.solve_rcpsp=true` 且单日历、已给分配与限额时调用 OR-Tools；多日历组合显式 `blocked`（`unsupported_combination`）；求解器 UNKNOWN/不可用如实转 `unknown`/`infeasible`，不把结果冒充 CPM 基线。资源平衡（leveling）与赶工不在本编译器内，需要时在同源 activities 上另行调用现有 plan `--level-resources` / derive crashing，并回写差异。
- 生成物逐项过 schema：工作包（`work-package`）、活动（`activity`）、分配（`resource-assignment`）在构建文档时校验（含 S05 新增的 `segment_id`/`location`/`process_id`/`quantity`/`unit`/`duration_days`/`milestone`/`calendar_id`/`work_package_id` 字段），不过即整批阻断。
- 未实现（`NOT_IMPLEMENTED` 随每份输出 `limitations` 给出）：班次/时区与小时级日历、多日历×RCPSP 联合、编译器内资源平衡/赶工、生产率自动估算、图纸工程量计量。

## 4. 假设、未知与失败状态

状态只取 `ok`/`blocked`/`infeasible`/`unknown`，非 `ok` 时四份文档均为 `None`，问题清单定位到工作包/活动：

| 状态 | 典型触发（问题 code） |
|---|---|
| `blocked` | 循环依赖（`cycle_detected`，带剩余活动）、零/负/缺工程量（`invalid_quantity`）、单位/量纲不一致（`unit_mismatch`/`unknown_unit`）、禁止搭接却 SS/负时距或排程重叠（`forbidden_overlap`）、同班组双重占用（`crew_overlap`）、引用不存在的清单/施工段/前置/日历、重复 ID、schema 不过 |
| `infeasible` | 完成日/工期超合同或里程碑截止（`deadline_exceeded`/`milestone_deadline_exceeded`，带关键活动与终点活动）、资源峰值超限（`resource_limit_exceeded`，带峰值日与重叠活动）、机械台班瓶颈（`machine_bottleneck`）、材料到货晚于开工（`material_arrival_late`）、RCPSP 无可行解 |
| `unknown` | 缺生产率（`unknown_productivity`）、假设类生产率未登记（`productivity_assumption_unregistered`）、RCPSP 不可用/未知状态 |

多类错误同时出现时优先级 `blocked > infeasible > unknown`。顶层 `unknowns[]` 与未登记到货日的材料只登记为待核项，不改变状态；正文引用时须同步标注，不把假设档当承诺。安全岗位、法定资格岗位、质量间歇（技术间歇以 `technical_gap_days`+`gap_reason` 显式登记）不作为压缩对象。

写文件入口 `write_work_package_plans(project_dir, payload, input_path=...)` 先加载项目状态并持项目锁：非 `ok` 删除四件套旧产物并抛 `WorkPackageError`（`details` 含完整问题清单），不写半套；`ok` 时四份逐个原子写入并登记 `planning` 阶段产物。输入哈希：payload 规范 JSON 的 sha256（文件模式另记输入文件 sha256，仅文件名，不记绝对路径）。

## 5. 与现有 plan/draw 的同源复跑

`work-packages.json` 含可直接登记的 `activities`、`resource_assignments`、`resource_limits`（与 `data/*.json` 登记 schema 一致）。写入项目 `data/` 后用现有 `build_plan`/`draw_schedule` 复跑，应得到相同日期、关键路径与峰值；`flow.draw_data.schedule` 可直接喂 `graphics.schedule.gantt_svg/network_svg`（tests 已覆盖两案例的复跑同源断言）。RCPSP/赶工如需调整，调整后仍须以同一编译结果为准，不得另编一套日期。

## 6. 合成案例入口

- `examples/flow-hvac/`：暖通拆改（双区停诊窗口多日历、设备运输单排、试压→保温→调试链）。手算锚点：名义工日 59、排程人日 74、峰值 13、完成日 2026-12-31。
- `examples/flow-building-renovation/`：房建改造（三楼层五过程成倍节拍、1 工作日技术间歇×2、分段恢复验收）。手算锚点：步距 [1,3,3,1]、总工期 13 工作日、排程人日 66、峰值 7。
- 两套均为合成数据（数量/生产率/窗口均为合成假设或合成样例口径），不得写入真实项目正文冒充依据；方法与字段口径见 `construction-organization.md`、`flow-construction.md`、`labor-resources.md` 与暖通/房建/改造分册。
