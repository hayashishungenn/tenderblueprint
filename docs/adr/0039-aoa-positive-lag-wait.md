# ADR-0039：双代号网络 FS 正时距等待虚工作

- 状态：已采纳（最小生产切片）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发
- 关系：扩展 ADR-0022《双代号网络图的支持范围》

## 背景

任务书 §9.2 要求双代号网络正确处理事件节点、虚工作及工序依赖。ADR-0022
的既有实现只支持 FS、零时距；FS 正时距此前按
`aoa_unsupported_dependency` 拒绝。CPM 侧（`plan`）已支持 FS 正时距的
整数工作日时距计算，单代号网络图也同样可渲染这类依赖，双代号图由此
成为支持域内的缺口。

本决策只扩展语义可等价表示的一类：FS 且 `lag > 0`。其余依赖继续
显式拒绝，不画近似图。

## 决策

### 1. 图变换语义

保留 ADR-0022 的既有结构：项目开始/结束事件、每个活动的一对
开始/结束事件（`s:<id>` / `f:<id>`）、拓扑排序事件编号、最长路径
事件最早时间，以及与 CPM 工期的 `aoa_duration_mismatch` 对账。

每条依赖按时距分流：

- **FS、lag = 0**：与既有行为完全一致。
  `f:<pred> --虚工作(0)--> s:<succ>`，不新增事件，
  事件编号、虚工作计数、关键活动标记均不变。
- **FS、lag > 0**：为该条依赖插入一个显式等待虚工作的结束事件，
  并保留一条零时距连接虚工作：

  ```text
  f:<pred> --等待虚工作(duration=lag, kind=wait)--> wait-node:<pred>-><succ>
                                                    --虚工作(0)--> s:<succ>
  ```

  等待中间事件自己的持续时间即 lag，计入事件最早时间的最长路径；
  后继活动的开始事件时间因此满足
  `t(s:<succ>) >= t(f:<pred>) + lag`，并对全部前置依赖取最大值。
  插入中间事件而不是把两端事件合并，是为了让等待虚工作有独立的
  起讫事件、独立编号和独立标记，渲染与报告可逐条核对。

### 2. 多依赖不合并

每条正时距依赖有独立的等待虚工作、独立中间事件和独立等待弧，
不合并、不共享：

- 同一后继活动有多个正时距前置时，各前置各一条等待弧汇入后继
  开始事件，开始时间取最大值；
- 同一前置活动指向多个后继且时距不同时，每条后继各一条等待弧；
- 同一依赖重复出现时，以 `#2`、`#3` 后缀生成不同的等待编号。

等待编号确定性生成：`wait:<pred>-><succ>`，事件节点为
`wait-node:<pred>-><succ>`；顺序只取决于输入活动顺序与依赖顺序，
不使用随机数或时间戳，相同输入重复构建结果一致。

### 3. 报告字段

`build_aoa` 报告新增：

- `format`：`AOA/FS+positive-lag-wait`；
- `wait_count` / `virtual_activity_count`：等待虚工作条数；
- `virtual_activities[]`：每条含 `id`、`type="wait"`、`duration`、
  `lag`、`label`（如 `等待2天`）、`from_event` / `to_event`
  （事件编号）、`from_node` / `to_node`、`predecessor_id` /
  `successor_id`、`reason`、`virtual=true`；
- `events[]`：等待中间事件 `kind="wait"`、`virtual=true`，
  并带 `virtual_activity_id`、`lag`、前置/后继活动编号；
  其余事件 `virtual=false`；
- `edges[]`：实活动边 `virtual=false`；等待边 `kind="wait"`、
  `virtual=true`，带 `lag`、`label`、`virtual_activity_id`、
  前置/后继编号；零时距虚工作边 `kind="dummy"`、`virtual=true`。

虚工作（零时距连接与等待）始终 `critical=false`。等待弧可能位于
时间上最长的链上，但它不是实际活动，不计入关键活动数、渲染也不
标红；关键活动仍以 CPM 的 `critical` 标记为准。

`draw_schedule` 的 AOA 结果同步新增 `waits` 与
`virtual_activities` 计数。

### 4. 渲染区分

`aoa_svg` 中等待虚工作与实活动样式明确区分：

- 等待弧：浅金色（`#C19A2E`）点划线（`stroke-dasharray="3 3"`）、
  独立箭头标记，弧旁标注 `等待<lag>天`；
- 等待事件：浅黄填充、虚线描边圆圈（`class="aoa-wait-event"`）；
- 实活动：实线（关键活动红色、非关键活动深蓝灰），样式不变；
- 零时距虚工作：灰色虚线（`6 4`），与等待弧的点划线可区分。

含等待虚工作时，标题、副标题与图例同步切换为正时距表述
（“浅金色点划线为等待虚工作（FS 正时距，持续标注天数）”）；
零时距网络保持 ADR-0022 的标题与图例不变。

### 5. 不支持依赖的拒绝语义

依赖类型先归一为大写，再判定。以下依赖一律拒绝，错误码不变：

- 非 FS 依赖（SS / FF / SF，任意时距）；
- FS 负时距（提前量无法用正持续的等待虚工作表示）。

拒绝时抛 `aoa_unsupported_dependency`，`details.dependencies`
列出**全部**不支持的依赖（不是只报第一条），每条含
`activity_id`、`predecessor_id`、`type`、`lag` 和具体 `reason`。
`draw` 默认把 AOA 标为 `unsupported` 并清理对应产物；
`draw --aoa`（`require_aoa=True`）返回该错误。不静默跳过依赖，
不生成近似图。

## 支持域

| 依赖 | 时距 | 双代号结果 |
|---|---|---|
| FS | = 0 | 既有零时距虚工作边，不新增事件 |
| FS | > 0 | 插入持续 lag 天的等待虚工作及其中间事件 |
| FS | < 0 | 拒绝（`aoa_unsupported_dependency`，带 reason） |
| SS / FF / SF | 任意 | 拒绝（`aoa_unsupported_dependency`，带 reason） |

时距为整数工作日（与 CPM 计划口径一致，解析器以 `int` 读取）；
多日历下的日期换算在上游 `plan` 完成，AOA 只消费工作日偏移。

## 未实现

- FS 负时距（提前量）不能用正持续等待虚工作等价表示，未实现；
- SS / FF / SF 任意时距的等价转换未实现，继续显式拒绝；
- 多日历、班次、时区换算未实现；fractional lag 不支持（整数口径）；
- 等待事件合并、事件编号优化、自动布局优化未实现：保守地每条正时距
  依赖一个等待事件，事件数即虚工作表示的直接结果；
- 关键路径在 AOA 内部不重新计算，沿用 CPM 结果交叉对账；
- 不新增 CLI 命令，不改变 `draw` 既有参数与默认失败语义。

## 后果

- FS 正时距网络在双代号图上有可核对的事件时间与普通虚工作边
  并存，`virtual_activities` 可供后续组件逐条引用；
- 事件数随正时距依赖条数增加；图面用点划线和浅色事件圈区分等待，
  不与实活动混淆；
- 负时距和非 FS 依赖仍只有单代号图（及横道图）可用，AOA 明确
  拒绝并给出逐条原因；
- 证据为合成手算样本与自动化测试（`tests/test_aoa_lag.py`），
  未以真实工程计划样本验证，真实样本接入后仍需复核事件编号可读性。
