# ADR-0036：可选 OR-Tools CP-SAT RCPSP 求解

- 状态：已采纳（最小切片，仅合成手算样本验证，真实项目未验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

任务书 §9.1 要求资源受限调度先有确定性局部平衡（ADR-0021）；复杂
场景可选 OR-Tools CP-SAT，但必须显式建立目标、约束、可行性、求解
状态、时间限制与可复现种子。不可行时报告冲突，不偷偷缩短工期或
降低限额。现有 `planning/leveling.py` 只在 CPM 总时差内局部移动、
不改变工期；本切片新增独立的 RCPSP 最优求解 API，允许工期晚于
CPM 基线，并把晚多少、为什么晚算清楚。

## 决策

1. 依赖形态：核心依赖不变。`pyproject.toml` 新增 optional extra
   `solver = ["ortools>=9.10"]`，并纳入 `dev`、`all`；`uv lock` 已
   锁定实际解析版本（见 `docs/research/rcpsp-ortools-poc.md`）。
   未安装 solver extra 时 `rcpsp_available()` 返回
   `(False, "ortools_not_available: ...")`，求解调用抛
   `RCPSPError(code="ortools_not_available")`，不静默降级。

2. 接口范围：只提供 Python API
   `tenderblueprint.planning.rcpsp.solve_rcpsp`，不新增 CLI，不写
   `plans/` 文件，不修改 `plans/schedule.json` 与 CPM 基线。
   活动接受 `planning.cpm.Activity` 对象或字典
   （`id`、`duration_days`/`duration`、`milestone`、`predecessors`）；
   分配接受项目既有形态（`activity_id`、`resource_kind`、`trade`、
   `quantity`）与简化形态（`resource_id`、`units`）；限额对应接受
   `max_quantity` 与 `limit`/`capacity`。资源键优先 `resource_id`，
   其次 `resource_kind:trade`，其次 `resource_kind`；分配只有工种
   而限额只有种类时，按同种类唯一限额归组聚合（对应既有项目
   数据的种类限额口径）；对应多个限额又无法消歧时显式报错。

3. 模型（整数工作日、单日历、相对项目开始计时）：
   - 每活动变量 start/end 与区间变量，end = start + duration；
     里程碑 duration = 0 仍建区间变量（不占资源）；
   - horizon 缺省为“工期总和 + 时距绝对值之和”，也可显式传入
     `horizon_days` 正整数；
   - makespan 取所有 end 的最大值并最小化；
   - 依赖全部用线性约束表达，负 lag 不截断、原样成立：
     FS `start_succ >= end_pred + lag`，SS `start_succ >= start_pred + lag`，
     FF `end_succ >= end_pred + lag`，SF `end_succ >= start_pred + lag`；
   - 同一资源同一活动的多次分配需求先求和，再与该资源的其余
     需求一起进入一个 cumulative 约束（容量 = 限额）；零需求、
     零工期活动不进入 cumulative，因为它们不占用任何工作日。

4. 输入校验与错误码（`RCPSPError.code`，均为 `RuntimeError` 子类）：
   - `invalid_input`：空活动、未知/重复活动、未知或自依赖前置、
     非整数工期/时距/需求/限额、负需求或负限额、分配引用未知
     活动、资源未登记限额、限额重复、限额无对应分配、参数
     （时间上限/horizon/seed）不合法。数量接受整数值与 integral
     float，非整数（如 1.5）拒绝；
   - `no_resource_constraints`：未提供资源分配或未提供任何限额，
     不假装求解；
   - `ortools_not_available`：未安装 solver extra。
   容量为 0、单项需求超过限额不是输入错误，而是模型不可行，
   返回 `INFEASIBLE`（见下）。

5. 求解状态与结果（`status`）：CP-SAT 的
   OPTIMAL / FEASIBLE / INFEASIBLE / UNKNOWN / MODEL_INVALID
   原样映射（NOT_SOLVED 映射为 UNKNOWN）。有解（OPTIMAL/FEASIBLE）
   时输出 `makespan`、`starts`/`finishes`（相对项目开始的整数工作日）、
   `objective_value` 与 `objective_bound`；无解时三者为 null，
   UNKNOWN 不读取求解器在无可行解时的变量值，不把猜测冒充排程。
   INFEASIBLE 输出 `conflict_hint`，含超限的资源/活动/需求与容量、
   以及“加资源、拆需求、调依赖或时距、延 horizon”的可解释调整向；
   UNKNOWN/MODEL_INVALID 也给出相应提示。`resource_usage` 为
   每资源按日索引（第 0 日 = 项目开始工作日）排列的日需求量列表，
   长度等于 makespan；无解时各资源为空列表。

6. 时间上限、可复现与基线：
   - `time_limit_seconds`（默认 30）经 `max_time_in_seconds` 生效，
     `wall_time_seconds` 仅计求解调用耗时；
   - `seed` 经 `random_seed` 生效，并固定单工作线程（
     `num_search_workers=1`），同 seed 重复运行的 status、目标与
     排程确定一致；
   - `baseline` 为调用前独立计算的 CPM 结果（工期、关键活动、
     逐活动时间参数、issues），只读对照：资源不绑定时 RCPSP
     makespan 等于 CPM 工期（允许并列最优）。图中成环但为
     SS/FF 等关系时 CPM 基线记为不可计算（`baseline_error`），
     仍继续建模并由求解器判定可行/不可行，不伪造基线数字。

7. 依赖重量与许可：OR-Tools 为 Apache-2.0 许可；wheel 与其传递
   依赖（protobuf、absl-py、pandas 等）体积明显大于核心依赖，
   故只放在 optional extra，核心安装不引入。许可原文与版本以
   `docs/research/rcpsp-ortools-poc.md` 记录的锁定版本为准。

## 未实现与验证边界

- 多日历、班次日历、资源日历与资源可用量随时间变化；
- 工期压缩/赶工、成本目标与多目标优化（本切片目标只有最小工期）；
- 超出 horizon 与时间上限之外的最优性证明：OPTIMAL 只证明当前
  模型、horizon 与整数步长下的最优；UNKNOWN 表示时间上限内
  既未找到可行解也未证明不可行；
- 分钟/小时级粒度、非整数需求与容量（当前整数工作日口径）；
- 与 `plan` 命令、`plans/schedule.json` 的集成（本切片无 CLI、
  不覆盖任何既有产物；接入与否另行决策）；
- 真实项目样本验证：目前只有合成手算样本（3 活动单资源最优、
  四种依赖与负时距、里程碑、容量不可行、极短时间上限、同 seed
  复现），未用真实招标项目数据验证。

## 后果

- 调用方得到可解释的最小工期排程或明确的不可行/未知状态，
  且能看到相对 CPM 基线晚了多少、资源峰值如何；
- 资源容量不再靠“调限额或压工期”蒙混过关：超限只会得到
  INFEASIBLE 与冲突说明；
- 核心用户无 solver 需求时零额外体积；需要 RCPSP 时显式安装
  `solver` extra。
