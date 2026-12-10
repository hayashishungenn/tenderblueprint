# OR-Tools RCPSP PoC 记录（T22）

- 日期：2026-12-10
- 结论：最小切片可用。CP-SAT 的区间 + cumulative + 线性时距约束
  可在整数工作日、单日历口径下最小化工期，并诚实区分
  OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN/MODEL_INVALID。仅合成手算
  样本验证；真实项目数据未验证（见 ADR-0036）。

## 版本与许可

| 项 | 值 |
|---|---|
| Python | CPython 3.14.3（uv 管理，Windows） |
| ortools | **9.15.6755**（`uv lock` 在 `>=9.10` 约束下解析锁定） |
| 许可 | Apache-2.0（OR-Tools） |
| 参考 | 官方 RCPSP 示例 `examples/python/rcpsp_sat.py`（任务书 §0 登记条目） |

## 依赖重量

- `uv sync --all-extras` 下载 ortools wheel 23.5 MiB；
- `uv lock` 新增 ortools 及其传递依赖：absl-py 2.5.1、
  immutabledict 4.3.1、pandas 3.1.2、protobuf 6.33.6、
  python-dateutil 4.0.0、tzdata 2026.6 等（以 `uv.lock` 为准）；
- 因体积与传递依赖明显大于核心集（jsonschema、pypdf），只放在
  optional extra `solver`，并纳入 `dev`/`all`；核心依赖未变，
  不装 solver extra 时 `rcpsp_available()` 显式报告不可用。

## 手算样本 1：单资源串行最优

活动：A 工期 2 天；B 工期 3 天；C 工期 1 天，FS 依赖 A 与 B。
资源：A、B 各需 1 单位同种资源，容量 1（只能串行）；C 无资源。

手算：CPM（不限资源）工期 = max(2, 3) + 1 = 4；资源串行下界
= 2 + 3 + 1 = 6。任一串行顺序后接 C 均达到 6，故最优 makespan = 6。

本机实测（同一进程连跑 3 次）：

| 次 | status | makespan | starts | bound | wall_time_seconds |
|---|---|---|---|---|---|
| 1 | OPTIMAL | 6 | A=3, B=0, C=5 | 6.0 | 0.0375（含首次求解器初始化） |
| 2 | OPTIMAL | 6 | A=3, B=0, C=5 | 6.0 | 0.00094 |
| 3 | OPTIMAL | 6 | A=3, B=0, C=5 | 6.0 | 0.00070 |

- `resource_usage[labor:crew] = [1, 1, 1, 1, 1, 0]`，峰值 1 不超限；
- `baseline.project_duration = 4`，关键活动 {B, C}，未被改动；
- 求解器选了 B 先行的一种最优排程（A 先行同样最优），测试不断言
  唯一的开工次序，只断言不重叠、C 在第 5 天开工、工期 6。

## 手算样本 2：四种依赖与负时距

A 工期 4 天；B 工期 2 天（SS lag +1）；C 工期 2 天（FF lag -1）；
D 工期 1 天（SF lag +6）；单一资源容量 10（不绑定）。

- SF+6 给出 makespan 下界 6（A 从第 0 天开始时 D 须第 6 天完成）；
- 实测 OPTIMAL、makespan 6，CPM 基线同为 6，各项时距约束逐条成立；
- FF 的负时距按线性约束原样表达（`end_C >= end_A - 1`），无截断。

另有里程碑样本：A(2d) →[FS+2] M(里程碑) →[FS] B(1d)，实测
M 于第 4 天、B 于第 4 天开工、工期 5，与手算一致。

## 不可行与时间上限样本

- 容量改 0：`status=INFEASIBLE`，`makespan/starts/finishes=null`，
  `conflict_hint` 明示 A、B 单项需求 1 超过容量 0 并给出加资源
  等调整向；CPM 基线仍为 4，未被篡改。单项需求 2 超限额 1 同样
  INFEASIBLE。
- 时间上限 1e-6 秒连测 3 次均为 `UNKNOWN`（wall_time 约
  0.00008–0.00013 秒，输出为空），未把无解伪装为排程；
  时间上限 `0.001` 秒在该微型样本上已足够证明 OPTIMAL
  （求解本身约 0.001 秒级），故测试对“极短上限”用 1e-6 秒取
  UNKNOWN/FEASIBLE 的诚实状态集合，并逐状态校验 null 约定。

## 输入错误样本

以下均抛 `RCPSPError` 并带稳定 `code`，不断言成功：未知活动、
负 units、非整数 quantity（1.5）、资源无任何限额、未知前置、
空活动（`invalid_input`）；无分配或无限额
（`no_resource_constraints`）。

## 验证范围与未实现

- 已验证（合成）：最优证明（bound = objective）、四种依赖与
  正/负时距、里程碑零工期、资源不绑定时与 CPM 工期一致、
  容量不可行、极短时间上限状态、同 seed 复现、活动对象输入。
- 未验证/未实现：真实招标项目数据、多日历与资源日历、班次、
  资源可用量随时间变化、工期压缩、多目标、与 `plan` CLI 集成。
- 测试文件：`tests/test_rcpsp.py`（ortools 缺失时整文件 skip 并
  说明原因）；模型与边界口径以 ADR-0036 为准。
