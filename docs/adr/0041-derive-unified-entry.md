# ADR-0041：derive 统一项目级入口（已实现切片接入 Agent 工作流）

- 状态：已采纳（新增 `derive` CLI；`doctor` 增加 capabilities。不扩大任何算法）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

T15 BoQ 对账、T17 XLSX 工作表抽取、T22 OR-Tools RCPSP、T23 赶工分析
已实现并有函数级测试，但只有 Python API，Agent 工作流无法经稳定
项目入口调用（审计 G08/R3-07）。已有 CLI 入口的切片
（`ingest --tables`/`--drawings`、`plan`、`draw` 等）不重复包装。

## 决策

1. 新增单一子命令
   `tenderblueprint derive --project P --module {boq,sheets,rcpsp,crashing} [--json] [--strict]`，
   另支持不带项目/模块的 `--list` 输出模块目录（interface、所需输入、
   依赖、available、missing_dependency、支持域与限制）。`--list` 目录
   与 `doctor --json` 的 `capabilities.derive` 共用同一数据源
   （`workflow/derive.py: derive_catalog()`）。
2. 统一结果信封 `schemas/derive-result.schema.json`
   （注册名 `derive_result`），固定字段 `module`、`status`、
   `inputs[{path, sha256}]`、`result`、`error`、`limitations`、
   `generated_at`、`tool_versions`。每次运行先对信封做 schema 校验，
   校验不通过拒绝输出；输入 sha256 记录的是本次实际读取文件，
   输入或工具版本变化后旧文件的记录自然失效，须重跑。
3. 状态只取六值，写入规则确定：
   - `ok`：模块对全部输入完成计算，`result` 为模块原始完整结果；
   - `infeasible` / `unknown`：仅 RCPSP 求解器结论，`result` 保留
     求解器原始结果（starts/finishes/makespan 为 null），不生成
     任何可执行排程承诺；
   - `blocked`：输入缺失、前置条件不满足或组合不支持，不写文件；
   - `failed`：输入结构/JSON 错误或计算不完整
     （sheets 部分失败、crashing `invalid_input`、RCPSP
     `MODEL_INVALID`），不写文件；
   - `not_available`：可选依赖缺失（openpyxl/ortools），不写文件。
   仅 `ok`/`infeasible`/`unknown` 原子写入
   `analysis/derive/<module>.json`；其余状态删除同模块旧结果文件，
   并在 stdout 信封的 `error` 中给出稳定 code 与原因。
   退出码：非 `ok` 一律为 1；`--strict` 时 `ok` 但含数据错误
   （boq errors>0）或赶工目标未达成（crashing 非 `target_met`）也为 1。
4. 各模块输入与映射：
   - `boq`：`data/boq_items.json` + `data/units.json` →
     `reconcile_boq(project, write_report=False)`；缺文件 `blocked`
     （`boq_missing`/`units_missing`），结构错误 `failed`。报告内
     数据错误是计算结论，信封仍为 `ok`，`--strict` 时退出码为 1。
   - `sheets`：从 `data/sources.json` 取 type=xlsx 或路径后缀
     `.xlsx/.xlsm` 的登记源，调用 `extract_sheets`（以
     `analysis/index.json` 为输入，故须先运行 `ingest`）。
     结果嵌入内层写入 `analysis/sheets/<source_id>.json` 的逐格
     明细（`result.sources[].sheets[].rows`）；无登记源/无索引
     为 `blocked`，openpyxl 缺失为 `not_available`，部分失败为
     `failed` 且不写统一结果（诊断明细仍留在 `analysis/sheets/`）。
   - `rcpsp`：`data/activities.json` +
     `data/resource_assignments.json` + `data/resource_limits.json`
     → `solve_rcpsp`（默认 30s、seed 0）。`OPTIMAL`/`FEASIBLE` →
     `ok`，`INFEASIBLE` → `infeasible`，`UNKNOWN` → `unknown`，
     `MODEL_INVALID` → `failed`；ortools 缺失 → `not_available`。
   - `crashing`：`data/activities.json` + 新增约定文件
     `data/crashing.json`（`options`、`target_project_duration` /
     `target_reduction_days` 二选一、可选 `max_cost`；未知字段显式
     `failed`）→ `analyze_crashing`。`target_met`/
     `cannot_meet`/`cost_limit_reached` 均为计算完成结论，信封 `ok`
     且在 `result.status` 如实传递（`cannot_meet`/`cost_limit_reached`
     在 `--strict` 时退出码为 1）；`invalid_input` → `failed`。
     该约定文件不在标准登记文件（DATA_FILES）内，由 derive 按
     上述结构直接读取，不自选压缩目标。
5. 不支持的组合显式拒绝：多日历与 RCPSP 联合不支持——活动引用
   多个日历，或登记多个日历且活动已标注日历时以 `blocked` +
   `error.code=unsupported` 拒绝（在求解器可用性检查之前判定）；
   RCPSP 与 crashing 只在整数工作日索引上运算，不做日历日期映射。
   单一日历标注且仅登记一个日历不拒绝，但结果仍无日期映射。
6. 锁与只读：输入只读，写入只限定 `analysis/` 内并以
   `atomic_write_json` 原子写入。boq/sheets 的内层函数自带
   `ProjectLock`，derive 不嵌套持锁：内层持锁完成计算后，derive
   重新获锁写入/清理统一结果；rcpsp/crashing 由 derive 全程持锁。
   `project_locked` 与项目状态错误向上抛出，不降级为派生结果。

## 未实现

- 多日历 × RCPSP 联合优化、资源日历/班次/时区（ADR-0036 边界不变）；
- sheets 语义列映射、单位推断、BoQ 入库（ADR-0031 边界不变）；
- boq 清单表结构解析、图纸对账、汇总行对账（ADR-0029 边界不变）；
- crashing 资源联合优化与最优性证明（ADR-0037 贪婪启发式不变）；
- `derive` 只覆盖上述四个无项目级入口的切片，不包装已有 CLI 入口。

## 后果

- Agent 可经一个命令、一个结果文件契约调用四个切片，成功、不可行、
  未知、缺输入、缺依赖、结构错误可由 `status`+`error.code` 直接区分；
- `analysis/derive/<module>.json` 的 inputs 哈希可复核结果对应的
  输入版本；失败不残留会被误认的旧结果；
- boq/sheets 两段式持锁（内层计算锁 + 写结果锁）之间存在窗口，
  并发修改输入时以重新获锁后的写入为准，信封哈希为计算前读取
  输入的哈希；顺序执行的工作流不受影响。

证据见 `tests/test_derive.py`（小型手算样本、故障注入、输入变更、
路径锁），使用说明见 `skills/tenderblueprint/references/workflow.md` §6。
