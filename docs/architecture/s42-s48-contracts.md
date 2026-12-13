# S42–S48 共享契约与文件归属

2026-12-13，基线 `bbeff58` 之后冻结。任务书见 `docs/requirements/2026-12-13-s42-s48/`。本文件只固定跨批接口、状态字典和写入范围；字段实现由各批在自有模块内完成。

## 稳定身份

以下 ID 在报告、包和索引间连接对象。章节序号、页码、文件路径不作身份。

| ID | 组成 | 说明 |
|---|---|---|
| `project_id` | 项目与标段 | 同一项目多标段分开 |
| `req_id` | 来源版本、条款号/定位、摘录摘要 | 补遗改号时保留旧 ID 与新 ID 的关联 |
| `criterion_id` | 评分表版本、行列/条款、评分项 | 一章多分、一分多章均保留多对多 |
| `module_id` | 内容包内稳定编号 | 已撤销模块不复用其 ID 给新内容 |
| `block_id` | 模块内稳定编号 | 正文块最小复用单位 |
| `qualified_id` | `module_id/block_id` | 去重后的实际呈现归属 |
| `source_id` | 文件摘要与登记项 | 原件变化时摘要先变 |
| `evidence_id` | 来源、定位、摘录摘要 | 改写后原文摘录仍指向原句 |
| `standard_id` | 标准编号与版本 | 条号、局部修订另建事件 |
| `decision_id` | 项目、标段、标准、核查时点 | 同一标准在不同标段可有不同决定 |
| `index_version` | 索引构建时间与输入摘要 | 私有索引版本化，不覆盖旧版 |

`tenderblueprint.contracts.stable_id(prefix, *parts)` 提供统一摘要规则；各批需要不同前缀时自行传入，不另写哈希实现。

## 状态字典

| 域 | 取值 | 来源 |
|---|---|---|
| 要求分类 | `technical_mandatory`、`disqualifying`、`scoring`、`format`、`general`、`separate` | `REQUIREMENT_CLASSES` |
| 义务 | `must`、`must_not`、`may` | `OBLIGATIONS` |
| 要求裁决 | `allowed`、`forbidden`、`conditional_unknown`、`conflict` | `ADJUDICATION_STATUSES` |
| 覆盖分层 | `structural_coverage`、`content_ready`、`release_ready` | `COVERAGE_LAYERS` |
| 标准事件 | `publish`、`revision`、`partial_repeal`、`replace`、`transition` | `STANDARD_EVENT_TYPES` |
| 标准决定 | `selected`、`excluded`、`pending` | `STANDARD_DECISION_STATUSES` |
| 标准核查时点 | `selection`、`content`、`formal_export` | `STANDARD_CHECK_STAGES` |
| 复用候选 | `verbatim`、`variable`、`reference` | `REUSE_CANDIDATE_KINDS` |
| 审核状态 | `unreviewed`、`pending_review`、`verified`、`rejected`、`expired` | `REVIEW_STATUSES` |

`release_ready` 只由正式导出审核计算。草稿、合成、未审、未签认结果恒为否；`complete`、`mandatory_complete` 只表达对应范围内的实质完整性，不再作为可交付的同义词。

## 跨批记录

### 有效要求（S43 产出，S42/S46/S47 消费）

必填：`req_id`、`source_id`、`source_version`、`locator`、`excerpt`、`class`、`obligation`、`object`、`scope`、`exceptions`、`criterion_refs`、`review_status`。
`locator` 至少含 `page` 或 `table/sheet/row/col` 之一；跨页续表另存 `continued_from`。
`class=scoring` 时 `criterion_refs` 非空；分值未核时 `score_value` 留空并保留 `score_range`。
补遗重放输出 `frozen`、`effective`、`diff`、`rollback` 四组字段；旧分值不得与新分值同时计入。

### 组稿报告（S42 产出，S47/S48 消费）

沿用现有 `format=tenderblueprint-composition-coverage`，`format_version` 升为 `1.1`。新增必填：

- `layers`：三层覆盖对象；
- `adjudications`：要求、候选模块、裁决状态、触发原句、未解决条件、受影响块；
- `affected_req_ids`：待核字段反查到的全部要求，去重保序；
- `project_blockers`：无法映射到单条要求的必填缺失；
- `draft`：草稿资格与隔离依据；`release_ready` 恒为否。

旧报告缺这些字段时标 `needs_migration`，读取方不得用默认值补齐后当作完整。

### 标准记录（S44 产出，S47/S48 消费）

四类记录：标准版本、变更事件、条文证据、项目决定。必填字段见任务书 S44 数据分层。项目决定必须含 `project_id`、`decision_date`、`standard_id`、`status`、`reason`、`unresolved`、`affected_block_ids`。只有公告或目录证据时，技术数值不得进入正文引用。

### 检索索引（S45 产出，S46/S48 消费）

索引版本目录含 `manifest.json`（输入摘要、构建时间、版本、计数）、分段表与别名表。候选输出三种 `kind`，变量复用必须带本批事实 ID 和改前改后差异。默认只用 CPU 与既有文字，语义检索开关默认关闭。

### 计划质量（S46 产出，S47/S48 消费）

`plan_quality` 报告按 13 栏目与类别统计：`有候选`、`完整样稿`、`已复核`、`自足包`、`可调用`。只有标题、编制提示、同义改写或无依据数值的栏目不计完成。

### 交付清单（S47 产出，S48 消费）

`delivery_manifest` 按有效模式记录源入口、成品、页数、摘要、页码索引与审核记录。纯图册不要求文字 PDF；旧模式残留、摘要不符、缺页、越界、暗标信息阻断正式发布。

## 写入范围

主代理统一维护 `contracts.py`、`distill/compose.py`、`distill/private_modules.py`、`distill/draft_coverage.py`、`cli.py`、`pyproject.toml`、`AGENTS.md`、`docs/development-status.md`、`docs/compatibility.md` 与合并冲突。

| 批次 | 独占写入 |
|---|---|
| S42 | `distill/adjudication.py`、`tests/test_s42_*.py`；`compose.py` 由主代理 |
| S43 | `requirements/effective.py`、`requirements/snapshot.py`、`requirements/scoring_effect.py`、`evaluation/report.py`、`tests/test_s43_*.py` |
| S44 | `standards/`、`schemas/standard-*.json`、`skills/tenderblueprint/references/standards-index.md`、`tests/test_s44_*.py` |
| S45 | `distill/retrieval.py`、`scripts/retrieval_eval.py`、`tests/test_s45_*.py` |
| S46 | `distill/plan_quality.py`、`examples/method-plans/`、`tests/test_s46_*.py` |
| S47 | `templates/document/`、`templates/visual/`、`typesetting/`、`quality/export.py`、`tests/test_s47_*.py` |
| S48 | `skills/tenderblueprint/`（除 S44 的 standards-index）、`tests/test_s48_*.py`、`scripts/s48_*.py`、安装夹具 |

各批只写本册指定模块和本组测试；共享 schema、CLI 注册和状态文档由主代理合并。子代理不提交、不推送，改动留在各自工作树。
