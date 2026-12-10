# 工作流与阶段门

## 1. 总体顺序

| # | 阶段 | 主要输入 | 必须产物 | 完成条件 |
|---|---|---|---|---|
| 0 | 环境检查 | 宿主环境 | doctor 结果 | Python/Typst/字体/依赖状态明确 |
| 1 | 资料索引 | 招标文件、补遗、图纸、清单、企业资料 | `sources.json` + SHA-256 | 每个文件有 source_id、类型、哈希、版本 |
| 2 | 招标解析 | 招标文件、答疑补遗、评分办法 | `requirements.json`、`criteria.json` | MAND/TPL/REQ/SCORE/DISQ 等登记；无法读取项显式列出 |
| 3 | 图纸/清单 | 施工图、清单 | `boq_items.json`、图纸索引、冲突表 | 数量、单位、图号可追溯；量差与版本冲突报告 |
| 4 | 事实与冲突 | 以上分析 | `engineering_facts.json` | confirmed/inferred/assumed/conflicting 明确 |
| 5 | 评分矩阵 | 评分办法、目录 | `criteria.json` + 章节映射 | 总分核对；封顶/互斥/父子关系明确 |
| 6 | 目录策划 | 强制目录、评分项 | 章节计划 | 强制目录优先；评分点有对应章节 |
| 7 | 方案与计算 | 事实、清单、规范 | 施工方案、CPM、资源、平面 | 计算可复现；假设有来源 |
| 8 | 图表素材 | 计划、几何、数据 | 矢量图、表格、图片 | 每图有编号、数据源、许可状态 |
| 9 | 分章编制 | 章节计划、事实、证据 | `content_blocks.json` + 底稿 | 每块关联 req/criterion/fact |
| 10 | Typst 编译 | 模板、内容、资产 | PDF + 构建日志 | 编译通过；页数与版式检查 |
| 11 | 多专家评审 | 最终 PDF、评分规则 | `issues.json` | P0–P3 分级；证据与页码定位 |
| 12 | 模拟评分 | 评分规则、成品、证据 | 评分报告 | 使用原始分制；客观项可复算 |
| 13 | 整改复评 | 问题清单 | 修订内容 + 新 PDF + 复评记录 | 受影响页与后续变化页重审 |
| 14 | 终审与交付 | 全部记录 | 正式 PDF、内部归档 | 无未解决 P0/P1；哈希对应 |

## 2. 阶段门规则

- 当前阶段产物未通过校验或用户未确认，不得进入下一阶段。
- 每个阶段完成后写回 `project-state.json`（状态、时间、产物、错误）。
- 用户只说“继续”时，先检查当前阶段是否满足完成条件；不满足则补做，不跳步。
- 允许单项工作包：只做进度、只做平面、只做人员简历、只评审已有 PDF。此时声明跳过的阶段与影响。

## 3. 输入更新与局部失效

1. 源文件变化 → 更新 `Source` 哈希 → 找出关联的 `Evidence` → `Requirement` / `Fact` / `Criterion` / `ContentBlock` / 图表 / 页面。
2. 只使受影响对象失效；不要整本重写。
3. 输出失效范围与需要人工复核的项。
4. 补遗、图纸、清单、评分规则版本不得在同一次输出中混用；无法判定优先级时保留冲突，不自行消解。

## 4. 协作与文件所有权（多代理模式）

- 总控分配独立工作包与文件路径；子代理只写指定文件，不跨范围修改。
- 评审代理使用独立上下文，不修改评分基准；编写代理不能给自己打分作为有效性证据。
- 不支持子代理时顺序执行，并在评审记录中写“非独立评审”限制。
- 冲突意见登记理由、原文依据与最终处理人，不机械平均。

## 5. 恢复与中断

- 长任务按章/按工作包拆分；每完成一个包就更新状态与产物。
- 中断后先读 `project-state.json` 与任务锁；锁存在时确认是否残留，不强行覆盖。
- 构建记录包含命令、输入哈希、Typst 版本、字体、输出哈希与错误日志。

## 6. derive 统一派生入口（R3-07）

对已实现但只有 Python API 的确定性切片，用单个项目级命令运行，
结果统一写入 `analysis/derive/<module>.json`（契约见 ADR-0041 与
`schemas/derive-result.schema.json`）：

```bash
uv run tenderblueprint derive --list [--json]
uv run tenderblueprint derive --project <目录> --module boq|sheets|rcpsp|crashing [--json] [--strict]
```

- `--list` 输出每模块的 interface（cli）、所需输入、依赖、是否可用、
  缺失依赖、支持域与限制；`doctor --json` 的 `capabilities.derive`
  与之同源。先查这里再决定能否运行，不要猜测入口。
- 结果信封字段：`module`、`status`、`inputs[{path, sha256}]`、
  `result`（模块原始完整结果）、`error`、`limitations`、
  `generated_at`、`tool_versions`。输入或工具版本变化后，旧文件的
  `inputs` 哈希即失效，须重跑生成新结果。
- 状态只有六种：`ok`（计算完成）、`infeasible`/`unknown`（仅 RCPSP
  求解结论，`result.starts/finishes/makespan` 为 null，不含可执行
  排程）、`blocked`（缺输入/前置条件不满足/组合不支持）、`failed`
  （结构错误或计算不完整）、`not_available`（缺 openpyxl/ortools）。
  只有 `ok`/`infeasible`/`unknown` 写结果文件；其余状态不写文件，
  旧结果被清理，原因在信封 `error.code`/`error.message`。
  退出码：非 `ok` 为 1；`--strict` 时 `ok` 但 boq 有数据错误或
  赶工目标未达成也为 1。项目被锁定（`project_locked`）直接报错退出。

| 模块 | 输入（项目相对路径） | 关键支持域与限制 |
|---|---|---|
| `boq` | `data/boq_items.json`、`data/units.json` | 跨单位换算汇总、量纲冲突阻断；不解析清单表结构。缺文件 `blocked`、结构错误 `failed` |
| `sheets` | `data/sources.json`、`analysis/index.json`、登记的 `.xlsx/.xlsm` 源文件 | 须先 `ingest`；逐格明细在 `result.sources[].sheets[].rows`（内层同时写 `analysis/sheets/`）；不做语义列映射与 BoQ 入库。无源/无索引 `blocked`，缺 openpyxl 为 `not_available`，部分失败 `failed` 且不写统一结果 |
| `rcpsp` | `data/activities.json`、`data/resource_assignments.json`、`data/resource_limits.json` | CP-SAT 最小化 makespan，整数工作日索引、无日期映射；缺 ortools 为 `not_available`。**多日历联合不支持**：活动引用多个日历（或登记多个日历且活动已标注日历）时 `blocked` + `error.code=unsupported` |
| `crashing` | `data/activities.json`、`data/crashing.json` | `data/crashing.json` 约定：`{"options": {"活动ID": {"min_duration_days": N, "cost_per_day": C}}, "target_project_duration": T 或 "target_reduction_days": R, "max_cost": 可选}`，目标二选一必填，未知字段 `failed`。贪婪启发式非最优；`result.status` 如实区分 `target_met`/`cannot_meet`/`cost_limit_reached` |

已有 CLI 入口的切片（`ingest --tables/--drawings`、`plan`、`draw` 等）
不经 `derive`，仍按原命令调用。
