# Primavera XER 最小交换切片 PoC 实测记录

- 日期：2026-12-10
- 结论：以 Python 标准库实现 XER 最小子集的导出/导入
  （`tenderblueprint.interchange.xer`，Python API，无新增 CLI），
  自导出文件往返一致，非法输入显式拒绝。
  未以 Primavera P6 打开验证，不声称 P6 互通或 MPP 支持。
  详见 ADR-0038。

## 环境

| 项 | 实测值 |
|---|---|
| Python | `uv run` 环境（项目锁定版本，见 `pyproject.toml`） |
| 外部依赖 | 无（纯标准库：`json`/`os`/`tempfile`/`pathlib`） |
| 参考资料 | 公开 MPXJ XER 写入器与 P6 XER 字段资料（仅核对字段命名，未复制任何源码） |

## 合成样本与实测结果

样本为测试夹具中的合成活动/分配（A 施工准备 3 天、B 主干管安装、
C 调试验收、D 里程碑交工；管道工/调试设备/管材三类资源分配），
与 `tests/test_xer.py` 中断言一致。

### 1. 导出结构

- 输出含 `PROJECT`、`CALENDAR`、`TASK`、`TASKPRED`、`RSRC`、`TASKRSRC`
  六表，每表含 `%T`/`%F`/`%R`，文件以 `%E` 结束；
- 工期换算：A 的 `target_drtn_hr_cnt=24`（3 工作日 × 8 小时）；
- 时距换算：FF 时距 1 工作日写 `PR_FF` + `lag_hr_cnt=8`，
  SS 时距 −1 工作日写 `PR_SS` + `lag_hr_cnt=-8`；
- 默认日历行：`clndr_name` 为 TenderBlueprint Default Calendar (5x8)，
  `day_hr_cnt=8`、`week_hr_cnt=40`；
- 资源按 `(resource_kind, trade, unit)` 去重，4 条分配对应 3 行 `RSRC`。

### 2. 往返导入

- `export_xer` 写入文件（原子写）后 `import_xer` 读回：
  活动 `id`/`name`/`duration_days`、依赖类型与 `lag_days`、
  分配的 `activity_id`/`resource_kind`/`trade`/`quantity`/`unit` 全部一致；
- 已知损失：`assignment_id` 重生成为 `xer-<n>`，
  里程碑标记不往返（工期 0 保留）；
- 从项目目录 `data/activities.json` + `data/resource_assignments.json`
  （经 Schema 校验）导出同样成立。

### 3. 显式拒绝（均抛 `XERError`，导入侧错误码 `invalid_xer`）

- 缺 `TASK` 表或缺 `TASKPRED` 表；
- 未知表（如 `FOO`）、未知字段列；
- 重复 `task_id`、重复 `task_code`；
- 悬空前置（`pred_task_id` 不存在）、自依赖、重复前置关系；
- 记录字段数与 `%F` 不符；
- 非法时距：时距非数字、时距 4 小时（非 8 的整数倍）、
  `pred_type` 为 `PR_XX`；
- 导出侧：名称/ID/工种/单位含 tab 或换行即拒绝（不转义）、
  含 `calendar_id` 等不支持字段拒绝、引用不存在的前置/活动拒绝。

### 4. 确定性与输入不变性

- 同一输入重复导出文本逐字节一致；
- 导出不修改传入的活动/分配列表（测试以深拷贝比对）。

## 限制

- 未以 Primavera P6 打开、导入或排程验证，真实软件兼容性未知；
- 只支持本切片导出的六表子集，完整 XER 表集（成本、WBS、
  日历例外、基线/实际日期等）一律拒绝，不做静默丢弃；
- `rsrc_kind`、`unit_name` 为保存内部枚举/单位的切片字段，
  不宣称是 P6 标准字段；
- 不支持 .mpp 及任何二进制格式，不新增 CLI。
