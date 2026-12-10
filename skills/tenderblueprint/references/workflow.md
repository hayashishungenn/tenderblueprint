# 工作流：一次授权、连续执行、必要时停机

## 1. 授权模型

用户一次授权一个完整任务（或一个单项工作包）后，Harness 自动连续处理低风险工作包，不在阶段之间逐项请示。每完成一个工作包立即写回 `project-state.json`（状态、时间、产物、错误），保证随时可中断、可恢复、可跨 Harness 接续。

授权须记录四项范围，后续按范围执行：任务范围（完整标书或单项）、交付模式（文字型 / 图文型 / 双模式）、参考资料授权范围（本项目输入与已配置的历史参考根）、外部处理授权（是否允许把脱敏摘录发往外部模型或服务；未授权时仅用本地工具）。

停机只发生在以下情形（停机报告格式见第 3 节）：

- 事实冲突：招标、补遗、图纸、清单相互矛盾且优先级无法由文件自身判定。
- 缺关键资料：评分规则、合同工期、工程量、关键图纸版本等支撑结论的资料缺失或不可读。
- 规范疑问：标准版本、效力状态、强制属性或适用范围未核实。
- 隐私外发：需把真实投标资料、个人信息或未公开图纸发往外部，或超出已授权参考范围读取资料。
- 专业签认：正式交付、专家审核结论、审批状态需有权人员确认。
- 外部安装：需下载软件、字体、依赖包或第三方 Skill。
- 不可逆操作：覆盖或删除既有文件、正式导出发布。

其余事项（阶段衔接、计算重跑、图表生成、草稿编译、一般性整改）直接执行，假设与处理写入状态和报告，不另行请示。程序校验失败属于执行结果而非停机理由：按错误定位修复或如实报告，禁止用模型意见覆盖校验结论。

## 2. 阶段表

| # | 阶段 | 主要输入 | 必须产物 | 完成条件 |
|---|---|---|---|---|
| 0 | 环境检查 | 宿主环境 | doctor 结果 | 运行时、Typst、字体、依赖状态明确（见 tool-usage） |
| 1 | 资料索引 | 招标文件、补遗、图纸、清单、企业资料 | `sources.json` + SHA-256 | 每个文件有 source_id、类型、哈希、版本；不可读项显式列出 |
| 2 | 招标解析 | 招标文件、答疑补遗、评分办法 | `requirements.json`、`criteria.json` | MAND/TPL/REQ/SCORE/DISQ 登记；总分核对 |
| 3 | 图纸/清单 | 施工图、清单 | `boq_items.json`、图纸索引、冲突表 | 数量、单位、图号可追溯；量差与版本冲突报告 |
| 4 | 事实与冲突 | 以上分析 | `engineering_facts.json` | confirmed/inferred/assumed/conflicting 明确 |
| 5 | 评分矩阵 | 评分办法、目录 | `criteria.json` + 章节映射 | 封顶/互斥/父子关系明确 |
| 6 | 目录策划 | 强制目录、评分项、历史参考 | 章节计划、章节 brief | 强制目录优先；评分点有对应章节 |
| 7 | 方案与计算 | 事实、清单、规范 | 施工组织、进度、资源、平面 | 计算可复现；假设有来源 |
| 8 | 图表素材 | 计划、几何、数据 | 矢量图、表格、图片 | 每图有编号、数据源、许可状态 |
| 9 | 分章编制 | 章节计划、事实、证据 | `content_blocks.json` + 底稿 | 每块关联 req/criterion/fact |
| 10 | Typst 编译 | 模板、内容、资产 | PDF + 构建日志 | 编译通过；页数与版式检查 |
| 11 | 评审 | 最终 PDF、评分规则 | `issues.json` | P0–P3 分级；证据与页码定位 |
| 12 | 模拟评分 | 评分规则、成品、证据 | 评分报告 | 原始分制；客观项可复算 |
| 13 | 整改复评 | 问题清单 | 修订内容 + 新 PDF + 复评记录 | 受影响页与后续变化页重审 |
| 14 | 交付 | 全部记录 | 正式 PDF 或 DRAFT 草稿、内部归档 | 正式交付无未解决 P0/P1；哈希对应 |

## 3. 停机报告与续行

触发停机时输出一份停机报告（写入项目 `review/` 并在回复中摘要）：

1. 已完成：工作包、产物路径、校验结果。
2. 阻塞点：属于第 1 节哪一类，证据定位到文件、页码或登记条目。
3. 待裁决选项：每个选项的影响与建议处理。
4. 续行条件：用户给出哪项信息或确认后可继续，恢复时重跑哪些工作包。

用户只说“继续”时，先检查当前工作包是否满足完成条件：满足则从下一包续行，不满足则补做缺口，不重复请示已裁决事项。

## 4. 单项工作包

只做进度、只做平面、只做劳动力、只做某一专项、只做评分、只评审已有 PDF、只排版已有底稿，都是一次授权的完整任务：声明范围、跳过的阶段与影响，仍写回项目状态。单项任务缺少上游产物时，先登记缺口；缺口影响结论可信度时按停机规则上报，其余按显式假设继续并在产物中标注。

## 5. 输入更新与局部失效

1. 源文件变化 → 更新 `Source` 哈希 → 找出关联的 `Evidence` → `Requirement` / `Fact` / `Criterion` / `ContentBlock` / 图表 / 页面。
2. 只使受影响对象失效并重跑对应工作包；不要整本重写。
3. 输出失效范围与需要人工复核的项，写入状态记录。
4. 补遗、图纸、清单、评分规则版本不得在同一次输出中混用；无法判定优先级时保留冲突，按停机规则交用户裁决。

## 6. 协作与文件所有权

- 总控分配独立工作包与文件路径；子代理只写指定文件，不跨范围修改。
- 评审使用独立上下文；编写方自评只作为过程记录，有效性证据来自独立评审或程序校验。
- Harness 无子代理能力时顺序执行，评审记录中写明独立性限制。
- 冲突意见登记理由、原文依据与最终处理人，不机械平均。

## 7. 恢复与中断

- 长任务按章/按工作包拆分；每完成一个包就更新状态与产物。
- 中断后先读 `project-state.json` 与任务锁；锁存在时确认是否残留归属，不强行覆盖。
- 构建记录包含命令、输入哈希、Typst 版本、字体、输出哈希与错误日志。
- 跨 Harness 接续时先 `status` + `validate` 对齐，再声明本次范围续作。

## 8. derive 统一派生入口

对已实现但只有 Python 接口的确定性切片，用单个项目级命令运行，结果统一写入 `analysis/derive/<module>.json`（契约见 ADR-0041 与 `schemas/derive-result.schema.json`）：

```bash
tenderblueprint derive --list [--json]
tenderblueprint derive --project <目录> --module boq|sheets|rcpsp|crashing [--json] [--strict]
```

- `--list` 输出每模块的 interface、所需输入、依赖、是否可用、缺失依赖、支持域与限制；`doctor --json` 的 `capabilities.derive` 与之同源。先查这里再决定能否运行。
- 结果信封字段：`module`、`status`、`inputs[{path, sha256}]`、`result`（模块原始完整结果）、`error`、`limitations`、`generated_at`、`tool_versions`。输入或工具版本变化后，旧文件的 `inputs` 哈希即失效，须重跑生成新结果。
- 状态只有六种：`ok`（计算完成）、`infeasible` / `unknown`（仅 RCPSP 求解结论，`result.starts/finishes/makespan` 为 null，不含可执行排程）、`blocked`（缺输入、前置条件不满足或组合不支持）、`failed`（结构错误或计算不完整）、`not_available`（缺 openpyxl / ortools）。
- 只有 `ok` / `infeasible` / `unknown` 写结果文件；其余状态不写文件，旧结果被清理，原因在信封 `error.code` / `error.message`。退出码：非 `ok` 为 1；`--strict` 时 `ok` 但 boq 有数据错误或赶工目标未达成也为 1。项目被锁定（`project_locked`）直接报错退出。

| 模块 | 输入（项目相对路径） | 关键支持域与限制 |
|---|---|---|
| `boq` | `data/boq_items.json`、`data/units.json` | 跨单位换算汇总、量纲冲突阻断；不解析清单表结构 |
| `sheets` | `data/sources.json`、`analysis/index.json`、登记的 `.xlsx/.xlsm` 源文件 | 须先 `ingest`；逐格明细在 `result.sources[].sheets[].rows`（内层同时写 `analysis/sheets/`）；不做语义列映射与 BoQ 入库 |
| `rcpsp` | `data/activities.json`、`data/resource_assignments.json`、`data/resource_limits.json` | CP-SAT 最小化 makespan，整数工作日索引、无日期映射；多日历联合不支持，多日历活动返回 `blocked` + `error.code=unsupported` |
| `crashing` | `data/activities.json`、`data/crashing.json` | `data/crashing.json` 约定：`{"options": {"活动ID": {"min_duration_days": N, "cost_per_day": C}}, "target_project_duration": T 或 "target_reduction_days": R, "max_cost": 可选}`，目标二选一必填，未知字段 `failed`；贪婪启发式，结论如实区分 `target_met` / `cannot_meet` / `cost_limit_reached` |

已有 CLI 入口的切片（`ingest --tables/--drawings`、`plan`、`draw` 等）不经 `derive`，仍按原命令调用。全部命令参数以 `--help` 为准，清单见 tool-usage。
