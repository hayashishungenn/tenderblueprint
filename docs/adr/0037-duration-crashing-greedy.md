# ADR-0037：工期压缩贪婪成本斜率最小切片

- 状态：已采纳（最小切片，仅 Python API，无新增 CLI）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

任务书 §9.1 要求在拓扑排序、前推/后推与关键路径计算之上支持
工期压缩、赶工与资源优化后的重新计算，并对无可行解给出解释。
§16.3 的整改排序要求权衡影响与成本；本切片只处理工期—成本的
确定性逐日权衡，不涉及评分区间与整改评分。

此前 `planning/cpm.py` 只计算整数工作日 CPM：关键路径、总时差与
自由时差，明确不自动压缩工期（ADR-0005）。`planning/plan.py` 的
计划报告亦声明“无资源平衡、赶工与工期压缩”的基础口径，
本切片不改变该报告，只新增一个纯计算 API。

## 决策

### 1. 范围与入口

- 新增 `tenderblueprint.planning.crashing.analyze_crashing`，
  不新增 CLI、不写 `plans/` 或任何文件、不修改 `plan.py`。
- 输入为 `Activity` 或 dict 列表。dict 键兼容既有登记口径：
  `id`（或 `activity_id`）、`duration_days`（或 `duration`）、
  `name`、`milestone`、`predecessors`；前置项可为 `Dependency`、
  字符串或含 `id`/`predecessor_id`、`type`、`lag`/`lag_days` 的 dict。
- `options` 形如
  `{activity_id: {"min_duration_days": int, "cost_per_day": number}}`；
  活动缺 options 条目即视为不可压缩，不报错。
- 解析阶段复制全部活动、前置关系与 options，计算只在副本上进行；
  调用方的 `Activity`、dict 列表与 options 均不被修改。

### 2. 贪婪成本斜率启发式

- 以既有整数工作日 `compute_cpm` 为唯一时间计算口径，
  每次压缩后全量重算 CPM，不做近似递推。
- 每轮只考虑当前关键路径（`critical_activities`）上
  当前工期大于 `min_duration_days` 且有 options 的活动；
  按 `cost_per_day` 升序选 1 个，并列按 `activity_id` 排序，
  压缩恰好 1 天。成本不随压缩天数变化（线性成本斜率假设）。
- 并行多关键路径时，只压一条支路的单个活动不会缩短总工期：
  该步的 `project_duration_after` 与 `before` 相等，成本照常累计，
  重算后被压活动退出关键路径，下一轮自然转压另一支路。
  这是逐日贪婪的既定行为，如实记录在 `steps`，不做回退或合并步。
- 输出固定声明 `heuristic="greedy_cost_slope"` 与
  `not_optimal=true`：结果是确定性可复现的启发式路径，
  不宣称是最小成本最优解。

### 3. 目标、成本上限与终止状态

目标二选一必填：`target_project_duration`（目标工期）或
`target_reduction_days`（相对原始工期的削减天数）。

| status | 条件 |
|---|---|
| `target_met` | 重算工期达到目标（初始已达标时零步返回） |
| `cannot_meet` | 当前关键路径上无可再压缩活动（含步数上界耗尽） |
| `cost_limit_reached` | 最便宜候选的 `cost_per_day` 会使累计成本超过 `max_cost`；该步不执行 |
| `invalid_input` | 参数或网络不合法（见第 4 节），`steps` 为空或仅含此前已执行步 |

- `max_cost` 为累计成本上限：恰好等于上限的一步允许执行；
  超限判断在执行前完成，终止时已累计成本不超过上限。
- `remaining_gap` 为距有效目标工期尚差的工作日（≥0）；
  仅用削减天数给目标时，有效目标为 `原始工期 - target_reduction_days`，
  该值可为负（表示目标本身不可达），缺口仍按差值给出。

### 4. 输入校验（返回 `invalid_input`，不抛异常）

全部校验通过后才开始压缩，错误以稳定代码写入 `errors`
（结构 `{code, message, activity_id?}`）；模块另行导出
`CrashingError(RuntimeError)` 作为同类异常类型供调用方捕获，
主函数内部以该语义收集错误并转为结果返回。

- 目标：双目标或无目标 → `conflicting_targets`/`missing_target`；
  目标工期或削减天数为负、非整数（含布尔）→
  `invalid_target_project_duration`/`invalid_target_reduction_days`。
- `max_cost` 为负或非有限数 → `invalid_max_cost`。
- `options` 含未知活动 → `unknown_activity_id`；
  条目缺字段或非 dict → `invalid_option`。
- `min_duration_days` 为负、非整数或大于该活动工期 →
  `invalid_min_duration`/`min_duration_exceeds_duration`。
- `cost_per_day` 为负、布尔、字符串或非有限数（NaN/Inf）→
  `invalid_cost_per_day`。
- 活动为空、ID 重复/缺失、工期非整数、前置关系损坏沿用 CPM
  错误码（如循环依赖、`unknown_predecessor`）→ `invalid_input`；
  此时 `original_duration` 等原始工期字段为网络可计算时的值，
  否则为 `null`。

### 5. 输出

返回 dict 含 `status`、`original_duration`、`achieved_duration`、
`reduction_days`、`total_cost`、`steps`、`remaining_gap`、
`critical_path_before`、`critical_path_after`、`heuristic`、
`not_optimal`，以及目标回显、`effective_target_duration`、
`max_cost` 与 `errors`。

每步严格记录 `{activity_id, from_duration, to_duration,
project_duration_before, project_duration_after, incremental_cost,
cumulative_cost}`。相同输入重复运行结果完全一致
（含 `steps` 顺序）；纯函数无时间戳、无文件输出。

## 支持域与未实现项

- 资源联合优化未实现：不考虑人力/机械上限、资源平衡与
  RCPSP，压缩不改变资源分配。
- 多日历未实现：全程整数工作日，不映射日历日期、不处理
  多日历、班次与节假日（沿用 ADR-0005、ADR-0020 口径）。
- 概率工期未实现：无 PERT 的三点估计、期望与方差，不输出
  按期概率；工期与成本斜率均为调用方给定的确定值。
- 最优求解未实现：无线性规划/最小费用流/OR-Tools 求解器，
  不保证最小总成本；并行关键路径下逐日贪婪可能先把成本花在
  单条支路上（见研究记录手算样本）。
- 非线性成本未实现：不处理分段成本斜率、固定动员成本、
  多班次跳变与非整数（半日）工期。
- 不写计划文件、不接 `plan` 命令：压缩结果由调用方自行决定
  是否落盘，本切片不生成横道图或更新进度基线。

## 后果

- 给定目标工期与逐日成本斜率，可确定性得到一条可审计的
  压缩路径（每步成本、累计成本、工期变化与关键路径前后对照）；
  达不到目标时明确区分“已无可压缩关键活动”与“成本上限拦截”。
- 贪婪路径仅供方案比较与人工决策，不能当作最优赶工方案、
  亦不能替代资源可得性核查；真实项目使用前须由进度专业人员
  复核压缩活动的可实施性。
