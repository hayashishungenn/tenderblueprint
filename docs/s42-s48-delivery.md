# S42–S48 交付与交接记录

任务书：`docs/requirements/2026-12-13-s42-s48/`。共享契约：`docs/architecture/s42-s48-contracts.md`、`src/tenderblueprint/contracts.py`。批次分支均从基线 `626696c` 分出，S46–S48 从首轮整合分支 `337fc84` 分出；子代理只写独立工作树，主代理统一提交、合并和验收。OCR 全程未启动。

## 合并记录

| 批次 | 分支 | 提交 | 合并方式 |
|---|---|---|---|
| 基线 | main | `626696c` | 共享契约、状态字典与写入范围 |
| S42 | codex/s42-compose | `6c3f5d4` | 并入 codex/s42-s48-integration `e4fc0b4` |
| S43 | codex/s43-requirements | `5c74791` | 并入 `e1088c7` |
| S44 | codex/s44-standards | `74efb02` | 并入 `572f007` |
| S45 | codex/s45-retrieval | `d198371` | 并入 `e8b1ac5` |
| 首轮审查修复 | codex/s42-s48-integration | `efe5a98` | P0 与关键 P1/P2 反例修复 |
| S46 | codex/s46-plans | `1610cde` | 并入 `25d1584` |
| S47 | codex/s47-layout | `339ed8d` | 并入 `e766f99` |
| S48 | codex/s48-skill | `47db98d` | 并入 `9c2f190` |
| 整合收口 | codex/s42-s48-integration | `1bc6325`、`af9ba96` | S47 检查图册接入、模板副本同步、排版回归、交付记录 |
| 合入 main | main | `af49eb9` | 整合分支合入；main 全量 1650 passed, 15 skipped, 0 failed |

## 分批交付

### S42 组稿裁决与草稿隔离

- `distill/adjudication.py`：要求拆条款，提取义务、部位、材料、动作、否定范围与例外；主题只召回，候选逐条裁决为 `allowed`/`forbidden`/`conditional_unknown`/`conflict`；无明确允许决策的模块不再交付。
- `distill/compose.py`：报告升 `1.1`，新增 `layers`、`adjudications`、`conflicts`、`project_blockers`、`draft`；`complete` 与 `content_ready` 要求全部要求响应、无必填待核、无未解决冲突；`release_ready` 组稿阶段恒否；旧报告读取标 `needs_migration`。
- 草稿模块只能进入显式 `draft_workspace`，生成 `internal/draft_manifest.json`，不与发布包或正式清单互认。
- 验收：`tests/test_s42_compose_adjudication.py`、`test_s42_five_groups.py`、`test_s42_review_regressions.py`；既有 `test_s26_compose.py`、`test_fix_compose.py`、`test_private_modules.py` 同步更新。私有五组重放 `scripts/s42_replay.py`：31 模块、124 待核逐项可回查，五组 `content_ready=false`、`release_ready=false`，旧报告均需迁移，`passed=true`。

### S43 读标、补遗与有效要求

- `requirements/snapshot.py`：项目快照，缺数据待核，基准日期不以本机日期代填；`field_value(verified_only=True)` 阻止未核值成为硬条件或权威页限。
- `requirements/effective.py`：来源登记、六分类要求、页码/表格定位、续表、多对多评分关系；补遗按显式顺序两阶段重放，冻结旧项、待审差异、核准更新、失败整套回滚、同批幂等；核准/驳回必须与落盘 pending 的 `diff_id` 和状态一致；已有待审差异时拒绝再次备妥；混合 `needs_check` 未授权时整批阻断。
- `requirements/scoring_effect.py`：10→6→删除序列、旧分值隔离、删除退出分母、未核分值留空、父项删除/冻结级联子项。
- `requirements/composition_request.py`：只从项目事实与有效要求生成请求，日历天与工作日分列，三类冲突各一条开放问题，`pending_fields` 显式回传。
- `evaluation/report.py`：`use_effective` 默认关闭，显式启用时才应用有效分值，保持既有评分报告行为。
- 验收：`tests/test_s43_effective.py`、`test_s43_scoring_effect.py`、`test_s43_composition_request.py`、`test_s43_review_regressions.py`；评分/补遗/导入/评分表关联回归通过。

### S44 国家与沪苏浙标准适用性

- 新增 `standards/`：标准版本、变更事件、条文证据、项目决定四类记录与校验；`selector.py` 按所在地、工程性质/用途/专业、招标约定、过渡和核定时点判定，三处检查（选材/成稿/正式导出），局部废止叠加到条文引用，版本更新反查使用块并使审核失效。
- 首批 14 条记录严格按 `standards.md`，未核实日期、页码、数值与强制属性保留待核；征求意见稿隔离；编号前缀冲突输出 `pending`。
- 固定版本、过渡目标与无日期版本均不得绕过地域/专业和日期门；`_in_effect` 仅在有效区间证据成立时返回真。
- 四个 schema 已注册到 `schema.py`。
- 验收：`tests/test_s44_records.py`、`test_s44_standards.py`、`test_s44_review_regressions.py`。

### S45 历史原文检索与私有复用

- `distill/retrieval.py`：版本化索引目录，输入摘要与计数写入 manifest，不覆盖旧版、不修改原件或已有 SQLite；中文二元/三元组、短语与别名；先按范围/材料/部位/工法/权限/审核/禁用过滤，再做关键词召回；语义开关默认关闭，无模型显式降级。
- 去重与冲突：完全重复合并，近似候选按数字、单位、否定、时序、材料、条件保留双方；同项目多版本按来源族计。
- 复用候选 `verbatim`/`variable`/`reference`；变量绑定事实 ID 与字符范围并输出差异；原文改动改标；分段审核拒绝/过期、冲突组、自身禁用词默认阻断候选。
- 公开预览对非合成段及其前后段一律省略；禁用过滤区分否定提及与肯定采用，缺元数据在硬过滤下不通过。
- 验收：`tests/test_s45_retrieval.py` 25 例、`test_s45_review_regressions.py` 4 例；92 条合成查询（88 有解、4 无解）前五命中率 1.0、禁用自动采纳 0、无解误采纳 0；切分族泄漏为空。未内置语义模型。

### S46 四专业方案样板

- `distill/plan_quality.py`：13 栏目与七要素检查、42 类五层统计、材料/工期/来源撤销三类失效传播、缺图与预填检测、危大工程路由。
- `examples/method-plans/`：江苏屋面防水、上海装修改造、浙江装配式钢结构住宅、机电风管与保温四个合成样板，各含正文、图表清单、两种条件变体、禁止案例与逐段来源。
- 42 类统计：有候选 10/42、完整样稿 4/42、已复核 0/42、自足包 4/42、可调用 0/42；其余只登记候选或缺口。
- 验收：`tests/test_s46_plan_quality.py` 25 例、`test_s46_pilots.py` 10 例，共 35 例通过。

### S47 双模式深化与交付一致性

- `typesetting/delivery.py`：同一绑定计划校验、九页型、目录续页、长文拆分、页限删改建议、交付清单与按模式校验、compose→build 绑定检查；检查图册只取计划 `render_blocks`。
- `templates/document/`：标题与首段 sticky 绑定、长表重复表头与行号、图/表目录、A3 门禁；关闭主目录时不再单独插入图目录空白页。
- `quality/export.py`：`delivery_mode=document/visual/both`，纯图册不要求文字 PDF/索引；旧模式残留、摘要/页数不符、页码越界、暗标信息阻断；有 `internal/coverage.json` 时强制绑定 build 报告，禁止复制文件冒充构建。
- `evaluation/review.py`：纯图册评审计划按图册产物检查，不再强制文字 PDF。
- 验收：`tests/test_s47_layout.py`、`test_s47_export.py`，与既有导出/组稿/评审回归共 95 通过、1 跳过；六组明暗标矩阵、42 章目录、跨页表、缺字体、极宽图、重复图号、图片内实名、换版旧图、缺图、页限超一页均覆盖。300 页/150 页压力样本按任务书条件跳过并写明原因。

### S48 Skill 一句话调用与交接

- `src/tenderblueprint/skill/`：意图解析与六路由、八步状态机与摘要断点、按类别失效、人工修改保留、三方冲突、包内资源定位、私有库只读探测、低负载默认、演示/真实入口隔离。
- `skills/tenderblueprint/SKILL.md` 更新手册状态与路由；薄脚本 `s48_entry.py` 只转参数。
- 验收：`tests/test_s48_intent.py`、`test_s48_state.py`、`test_s48_capability.py`、`test_s48_drills.py` 共 33 通过、1 跳过；`S48_RUN_FRESH_INSTALL=1` 仓外安装 2 例通过；`scripts/s48_handover_drill.py` 六类演练全部 `passed`（全新安装、地域切换、需求变化、历史复用、低负载、失败恢复）。
- 未注册 CLI 子命令；pyproject 未改，wheel 已包含 Skill 与资源。

## 验证命令

```powershell
# 分批
uv run --extra dev pytest tests/test_s42_review_regressions.py tests/test_s42_compose_adjudication.py tests/test_s42_five_groups.py -q
uv run --extra dev pytest tests/test_s43_effective.py tests/test_s43_scoring_effect.py tests/test_s43_composition_request.py tests/test_s43_review_regressions.py -q
uv run --extra dev pytest tests/test_s44_records.py tests/test_s44_standards.py tests/test_s44_review_regressions.py -q
uv run --extra dev pytest tests/test_s45_retrieval.py tests/test_s45_review_regressions.py -q
uv run --extra dev pytest tests/test_s46_plan_quality.py tests/test_s46_pilots.py -q
uv run --extra dev pytest tests/test_s47_layout.py tests/test_s47_export.py -q
uv run --extra dev pytest tests/test_s48_intent.py tests/test_s48_state.py tests/test_s48_capability.py tests/test_s48_drills.py -q

# 私有五组重放（只读本机私有工作区）
uv run --extra dev python scripts/s42_replay.py "$env:LOCALAPPDATA/TenderBlueprint/distill-six" --json-out "$env:LOCALAPPDATA/TenderBlueprint/s42-replay-final-2026-12-13.json"

# 仓外安装与六类演练
$env:S48_RUN_FRESH_INSTALL="1"; uv run --extra dev pytest tests/test_s48_wheel_install.py -q
uv run --extra dev python scripts/s48_handover_drill.py --work-dir "$env:TEMP/s48-integration-drill"
```

整合分支全量测试按文件序分三段执行，命令为 `uv run --extra dev --extra geometry --extra bim-coordination --extra pointcloud --extra mpp pytest <文件段> -q`；三段均无失败，跳过项为既有 Windows 符号链接、缺少真实 OCR/GPU/真实篇幅等条件。

## 未完成与限制

- 真实项目、专家签认、人工逐页视觉审核未做；所有验收结论限于合成数据、私有重放和本机环境。
- S43 项目级链式补遗仍要求逐轮 `prepare→approve`；一次多批只支持相互独立目标，接口文档已写明。
- S44 各标准发布日、强制属性、条文页码与全部技术数值仍待核，正文不得引用未核数值。
- S45 语义检索模型未内置；索引规模与增量更新未做；PDF/DOCX 正文抽取仍归上游。
- S46 只有四个完整样板，其余 38 类仅候选或缺口；人工复核与真实项目调用未做。
- S47 300/150 页压力样本未跑；图片内文字、字体替换、PDF/A 未验证。
- S48 未注册 CLI 子命令；Skill 入口为 Python API 与薄脚本；正式导出仍走既有 CLI 闸门与签认。
- OCR 全程暂停；招标补遗与评分表 OCR、扫描页补遗未进入本轮。

## 回退

- 功能回退：删除 `src/tenderblueprint/standards/`、`src/tenderblueprint/skill/`、`distill/adjudication.py`、`distill/retrieval.py`、`distill/plan_quality.py`、`typesetting/delivery.py` 及对应测试与示例；还原 `compose.py`、`evaluation/report.py`、`quality/export.py`、`schemas/`、`skills/tenderblueprint/`。
- 数据回退：S43 核准失败自动恢复登记、证据、冲突、criteria、scoring_rules、有效报告、pending 与项目状态；S42 组稿失败保留上一版输出；S47 导出失败保留上一版交付。
- 旧报告：组稿 `1.0` 报告由 `load_coverage_report` 标 `needs_migration`，不补默认值；重算写新批次。
