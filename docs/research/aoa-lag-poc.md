# 双代号 FS 正时距等待虚工作 PoC 记录

- 日期：2026-12-10
- 结论：FS 正时距以持续 lag 天的等待虚工作表示（等待弧计入事件
  最早时间），多条正时距依赖各自独立等待弧；负 lag、SS/FF/SF
  仍以 `aoa_unsupported_dependency` 显式拒绝并列明原因。
  详见 ADR-0039（扩展 ADR-0022）。

## 环境

| 项 | 实测值 |
|---|---|
| Python | 3.14.3（`uv` 在工作树创建虚拟环境时选用） |
| pytest | 9.2.0（`uv run pytest --version`） |
| 实现 | `src/tenderblueprint/graphics/aoa.py` 的 `build_aoa` / `aoa_svg`；`draw.py` 仅传递等待计数 |
| 测试 | `tests/test_aoa_lag.py`（15 个测试，含参数化拒绝用例 6 个） |

命令口径：新鲜工作树需先以 `uv sync --extra dev --extra all`
装好开发与可选依赖，之后 `uv run pytest` 直接可用。

## 手算样本 1：单链 A(3) -FS lag 2-> B(2)

输入：A 持续 3 天；B 持续 2 天，前置 A、FS、lag=2；A、B 均为关键活动。

事件编号（拓扑序）与最早时间手算：

| 编号 | 事件 | 最早时间 | 推导 |
|---|---|---|---|
| 1 | 项目开始 | 0 | — |
| 2 | s:A（A 开始） | 0 | 开始事件引入 |
| 3 | f:A（A 完成） | 3 | 0 + A(3) |
| 4 | wait-node:A->B（等待结束） | 5 | 3 + 等待(2) |
| 5 | s:B（B 开始） | 5 | max(等待结束 5) |
| 6 | f:B（B 完成） | 7 | 5 + B(2) |
| 7 | 项目结束 | 7 | — |

图（边：实活动 / 等待虚工作 / 零时距虚工作）：

```text
1 ──虚──> 2 ──A(3)──> 3 ──等待2天──> 4 ──虚──> 5 ──B(2)──> 6 ──虚──> 7
```

断言要点（`test_fs_positive_lag_chain_inserts_wait_virtual_activity`）：

- 事件数 7，`s:B` 最早时间 = 5 = A 完成 3 + lag 2；项目工期 7，
  与 CPM 工期对账一致；
- 等待边：`kind="wait"`、`duration=lag=2`、`label="等待2天"`、
  `virtual=true`、`critical=false`；
- `virtual_activities` 1 条：`id="wait:A->B"`、`type="wait"`、
  `from_event=3`（f:A）、`to_event=4`（等待结束事件），
  `reason` 写明 FS 时距与等待天数；
- 关键活动边恰为 A、B 两条实活动；等待中间事件
  `kind="wait"`、`virtual=true`，其余事件 `virtual=false`；
- SVG 中等待弧带 `class="aoa-wait-edge"`、点划线
  `stroke-dasharray="3 3"`、浅金色 `#C19A2E`，不使用关键活动
  红色；两条关键实活动仍为红色实线。

## 手算样本 2：多前驱，等待时间取最大值

输入（均无更早前置，持续时间天）：

| 活动 | 持续 | 前置 |
|---|---|---|
| A | 3 | — |
| C | 4 | — |
| D | 1 | — |
| B | 2 | A:FS:2、C:FS:1、D:FS:0 |

手算：f:A=3、f:C=4、f:D=1；
B 开始 = max(3+2, 4+1, 1+0) = 5；f:B = 7，工期 7。

实现结果：事件数 12（开始/结束 2 + 活动起讫 8 + 等待事件 2），
两条等待弧 `wait:A->B`、`wait:C->B` 各自独立、起点分别为
f:A、f:C，终点为两个不同等待事件，不合并共享；第三条
D:FS:0 仍是零时距虚工作边。关键活动为 A、C、B
（A、C 两条链同为最长链）。

## 手算样本 3：同一前置、不同时距的后继

输入：A(3)；B(2) 前置 A:FS:2；C(1) 前置 A:FS:5。

手算：B 开始 = 3+2 = 5、完成 7；C 开始 = 3+5 = 8、完成 9，
工期 9。同一前置各出一条独立等待弧（`wait:A->B`、
`wait:A->C`），等待事件互不共享；关键活动为 A、C。

## 零时距回归

同一样本 1 改为 lag=0：事件数 6（无等待事件），`s:B` 最早时间 3，
工期 5，`virtual_activities=[]`，SVG 标题仍为
“双代号网络计划（FS、零时距）”且不含等待字样。与
`tests/test_draw.py` 既有 FS 零时距用例结果一致。

## 拒绝语义（不画近似图）

参数化用例覆盖 SS、FF、SF（lag=0 与 SS lag=2）、FS lag=-1/-2：
均抛 `aoa_unsupported_dependency`，`details.dependencies` 含
`activity_id`、`predecessor_id`、`type`、`lag` 与具体 `reason`
（非 FS 写明类型不支持，负时距写明提前量不可表示）。
多条不支持依赖同时出现时逐条列出（SS 与 FS 负时距各一条）。
端到端用例中，`draw_schedule` 把 AOA 标为 `unsupported`、
不写出 `network-aoa.svg`，`require_aoa=True` 时以同一错误码抛出。

## 确定性

同一报告深拷贝后重复构建两次，模型字典、模型 JSON
（`sort_keys`）与 SVG 文本完全一致；等待编号按活动与依赖
的输入顺序生成，无随机与时间因素。

## 自动化测试覆盖

- `tests/test_aoa_lag.py`：单链等待虚工作与事件时间、多前驱
  取最大值、同一前置多后继独立等待、零时距回归、负 lag 与
  SS/FF/SF 参数化拒绝、多条拒绝逐条列明、SVG 虚线浅色样式
  与实活动样式区分、确定性、`plan` → `draw` 端到端正/负时距；
- `tests/test_draw.py`：既有横道图/单代号图/AOA 生成与
  非 FS 拒绝用例保持通过。

## 未实现与边界

- FS 负时距、SS/FF/SF、多日历换算、分数时距未实现，见 ADR-0039；
- 等待事件不合并，事件数随正时距依赖条数增加；
- 证据为手算样本与合成测试，未以真实工程计划样本验证。
