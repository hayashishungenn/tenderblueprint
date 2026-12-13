# 按标组稿入口（S26 compose）

通用「新项目按招标要求组稿」入口：接受任意项目资料整理出的
composition request 与模块工作区/内容包，选材与绑定只算一次，生成
文字型章节和/或图册页型共用同一批正文块。纯 Python API
（`tenderblueprint.distill.compose`），**不注册 CLI 命令**；既有
`build` 与 `analyze` 保持不变（见文末关系）。决策见
[ADR-0048](adr/0048-bid-driven-composition.md)，演示见
[`examples/compose-sample/`](../examples/compose-sample/README.md)，
回归见 `tests/test_s26_compose.py`。

```python
from tenderblueprint.distill.compose import compose, compile_and_backfill

report = compose("request.json", "out-dir")          # 不编译
report = compose(request_dict, "out-dir", compile_pdf=True)  # 编译并回填页码
coverage = compile_and_backfill("out-dir")           # 已写出后补编译回填
```

## 输出目录与换版

每次在独立暂存目录构建，只编译本次模式的入口。目标目录应为空或含本工具的有效组稿标识。替换后的旧项目保存在同级 `.compose-backup-*` 目录，返回值 `backup_dir` 提供位置。备份可能含旧明标信息，留在内部，禁止将父目录整体交付。内容包校验失败时先恢复有效版本，再重新组稿。

## 输入契约（composition request）

顶层字段（括号内为等价别名）：

| 字段 | 必填 | 说明 |
|---|---|---|
| `tender.title/subtitle/date/scope` | 标题建议填 | 招标基本信息；缺标题默认「技术标」 |
| `tender.bid_mode`（`明暗标`） | 否（默认 bright） | `bright`/`anonymous`（或明标/暗标）；暗标隐藏投标人与页眉 |
| `tender.paper/landscape/margin_x_cm/margin_y_cm`、`page_limit`（`max_pages`） | 否 | 版面与页限；页限须为正整数，超限标 `complete=false` |
| `chapters`（`outline`/`chapter_titles`） | 否 | 指定章名与顺序：字符串列表，或 `{title, req_ids?, module_ids?, topics?}`；引用未知 `req_id` 直接拒绝 |
| `requirements`（`items`） | 是（可为空表） | 要求清单，见下 |
| `conditions`（`applicable_conditions`） | 是（与模块 requires 对齐） | 适用条件字符串列表，如「涉及屋面防水」「雨季施工条件」 |
| `parameters`（`facts`/`project_facts`） | 否 | 本次项目事实参数 `{{key}}: 值`；缺失参数按模块登记进 pending，禁止填旧值 |
| `mode`（`模式`） | 否（默认 document） | `document`/`visual`/`both` |
| `source.workspace` 或 `source.package` | 二选一（或直接传 modules） | 模块工作区路径，或 S25 内容包路径（库根/发布目录/`current.json`）；相对路径以 request 文件目录为基准；`expected_kind` 声明期望包类型，不符拒绝 |
| `synthetic` | 否 | 合成演示标记（图册页眉来源说明用） |
| `draft_workspace`（`draft`/`草稿工作区`） | 否 | 显式声明本机草稿工作区；含未审核草稿模块而未声明时拒绝组稿；草稿清单不得与发布包或正式清单互认 |

每条 requirement：

| 字段 | 说明 |
|---|---|
| `req_id`（`id`/`requirement_id`） | 必填、全局唯一；`internal/coverage.json` 以它追溯 |
| `text`（`原文`） | 必填，该条原文摘录文本 |
| `source_page`（`page`/`页码`） | 招标文件页码（原样回显，不校验真实存在） |
| `mandatory`（`强制`/`required`） | 缺省由 `category` 的 `MAND`/`DISQ` 推导 |
| `category` | 如 `MAND`/`SCORE`/`FORMAT`（对应 `schemas/requirement.schema.json` 口径） |
| `criterion_id`/`criteria_refs`（`评分关联`） | 评分项关联（对应 `schemas/criterion.schema.json` 的 `criterion_id` 口径） |
| `topics`（`keywords`） | 主题词，缺省用正文与模块 topics 匹配 |
| `module_ids`（`modules`） | 显式指定模块，缺失或未被选中时列缺口 |
| `module_match` | 默认 `all`，全部显式模块均须贡献内容。仅条款允许任选时指定 `any` |
| `block_ids` | 限定到具体块（块 id 或 `模块id/块id`） |
| `required_figures`（`所需图表`） | 指定图表未取得时记部分响应并列缺口 |
| `response_depth` | `full` 等；`title_only`/`仅标题` 不计响应 |
| `chapter_title`（`target_section`） | 归属章节（未给 `chapters` 时据此与首次出现顺序分组） |

## 流程与输出

1. 只用 `reusable` 且正文非空的模块按 `conditions` 选材
   （`select_modules`）；内容包只取其 `available_module_ids`
   （已撤销模块隔离）；互斥冲突 fail-closed。
2. `bind_parameters` 用 `parameters` 绑定每个选中模块一次：
   缺参 → `pending`（`missing=block` 时阻断）；两模式共用绑定结果。
3. 要求按 `req_id`/评分关联/主题映射到模块 blocks（相同正文只
   完整呈现一次）；按 `chapters` 指定顺序排章（序号不作逻辑）。
4. 写出：

```text
out-dir/
  source/                       单模式：工程直接在此；both：document/ + visual/
    document（模式）            main.typ base.typ components.typ chapters/*.typ README.md
    visual（模式）              main.typ base.typ layouts.typ theme.typ pages/*.typ README.md
  internal/coverage.json        要求→模块/块/页码、三层覆盖、裁决与选材记录（无绝对路径）
  internal/pending.json         待核参数：key/依据类型/受影响块与要求、是否必填
  internal/gaps.json            缺口：req_id/主题/缺什么资料/建议下一步/强制未响应与项目级阻断
  internal/conflicts.json       禁用做法/裁决冲突：要求、模块、触发原句、未解决条件、是否已排除
  internal/draft_manifest.json  仅草稿工作区生成；不得与发布包或正式清单互认
```

状态口径：`responded`（完整响应）/ `partial`（已响应但缺指定图表或仍有
未解决裁决）/ `gap`、`mandatory_gap`、`mandatory_partial`。
`complete` 与 `layers.content_ready` 仅当全部要求 `responded`、无未绑定
必填参数、无未解决冲突与项目级阻断；`mandatory_complete` 只表达强制范围。
`layers.release_ready` 由正式导出审核计算，组稿阶段恒为否。强制未响应
（gap 或 partial）时 `blocked=true`，不得标完整。无匹配时不生成空标题
章节、也不编造正文——该章只在 `coverage.json` 的章节表以
`status=gap` 出现。旧版报告缺 `layers/adjudications/conflicts/
project_blockers/draft` 时由 `load_coverage_report` 标
`needs_migration=true`，不得补默认值后当作 1.1 完整。

## 页码回填

未编译时：图册为预期页序（每页一个物理页）、文字型为空，
`page_basis` 如实标注。编译后两种方式回填实际页码：

- `compose(..., compile_pdf=True)` 或事后 `compile_and_backfill(out_dir)`
  （需本机 typst；文字型用 `query(metadata)` 的 `#tb-block` 锚点，
  与 `typesetting.document` 的页索引同一机制，PDF 文本片段兜底）；
- 仓外编译后用 `index_pdf_text(pdf, snippets)` 自行回填
  （`backfill_coverage`）。

调换章节顺序重编译后页码自动重定位（D06）。回填会在工程目录留
`main.pdf`，提交示例时应删除 PDF（示例只含源工程与报告）。

## 42 类覆盖报告

`distill.catalog_coverage.coverage_from_workspace(path)` 对任务书
第 4.4 节固定 42 单元逐个判定 `available`/`pending`/`no_sample`
（可用须 reusable 且正文非空）。模块单元口径（available/42）与
类别口径（任一可用类别/5、全部可用类别/5）分开报告；无样本单元
列所需资料类型，不生成空模块。当前 7 模块仅覆盖 4 单元
（屋面防水、成品保护、质量通病、雨季施工）。

## 与 build / analyze 的关系

- `build --mode document/visual`：配置化正式构建入口，仍负责构建后
  对账、排版几何检查与审核闸门；组稿入口不替代它。组稿的文字型
  章节用相对 import（`../components.typ`、`../base.typ` 的
  `#tb-block`），与 `build` 物化布局同构，可衔接。
- `analyze`：要求/证据/评分覆盖诊断仍走既有矩阵；
  `coverage.json` 的 `complete/blocked` 是组稿层面的响应标记，
  不是正式交付结论，正式导出继续 fail-closed 至签认完成。
- S24 `distill.album`：整页大图（进度横道、平面示意等）编排仍归
  其既有计划；组稿入口的图册页型只落检查清单正文页，所需图表
  缺失时如实记缺口。

## 限制（未实现/未验证）

- 未以真实私有包在本机验证（只用合成工作区与合成内容包验证）；
  未实现项：段级语义检索选段、自动从招标文件抽取 request（仍由
  Skill 读标后整理为 request）、图册整页工程图自动编排。
- 要求到块的映射为模块级：匹配模块的可用块全量纳入（去重后呈现
  一次）；段级取舍由精读复核。
- 无 typst 时组稿仍可写出源工程，但页码停留在未编译状态；
  `compile_and_backfill` 在无 typst 时显式报错，不伪造页码。
