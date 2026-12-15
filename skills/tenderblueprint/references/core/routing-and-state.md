# 一句话调用、入口路由与分步状态

核心实现位于可安装包 `tenderblueprint.skill`（`intent.py`、`state.py`、`capability.py`、`region.py`、`drills.py`）。Skill 内脚本（`scripts/intent_entry.py` 主入口、`scripts/s48_entry.py` 兼容转发、`scripts/run_tenderblueprint.py`）只处理参数；仓库验收脚本 `scripts/s48_handover_drill.py` 同样只转发参数。当前没有同名 CLI 子命令，能力以 Python API 为准（`tenderblueprint derive --list --json` 查不到意图入口时不要虚构命令）。

## 1. 一句话调用解析

入口：`tenderblueprint.skill.parse_intent(text, hard_constraints=None)`；路由：`route_intent(intent)`。

解析字段：项目建筑类型、所在地（江苏/上海/浙江/其他）、输入件（招标文件/补遗答疑/清单/图纸/合同）、编制类型（路由）、输出模式（A4 文字型 `document`、图册 `visual`）、重点、篇幅（页限或目标页数）、私有资料权限（`allowed/denied/unknown` 及范围）。

- 招标硬约束以 `hard_constraints` 传入（如 `forbidden_materials`、`max_pages`、`required_modes`、`private_allowed`）。用户偏好与硬约束冲突时输出 `conflicts` 差异列表，裁决恒为硬约束优先，用户原文保留在 `raw_text`。
- 未提供招标文件时：有纯模板意图时路由为 `pure_template`，其余为 `missing_inputs_draft`；`pseudo_requirements_generated` 恒为 false，`tender_requirements` 恒为空，不补造要求，缺项进入 `missing_inputs` / `must_confirm`。
- 默认关闭外部上传、本地模型加载与 OCR（`external_upload/load_local_model/use_ocr` 均为 false）；默认本机草稿，正式导出需明确授权与签认。

## 2. 入口路由

| 路由 | 触发示例 | 必读手册（按需） | 说明 |
|---|---|---|---|
| `pure_template` | 纯模板、只要模板 | `authoring/typst-document.md`、`authoring/typst-visual.md`、`authoring/page-types.md` | 无招标依据，只生成模板占位结构 |
| `single_plan` | 只做某一方案/单章/进度/平面 | `core/tender-analysis.md`、`disciplines/index.md`、对应分册 | 单项成果仍走完整分步状态 |
| `whole_bid` | 技术标、施工组织设计、整本 | `core/workflow.md`、`authoring/content-authoring.md`、`authoring/reference-library.md` | 双模式时两套输出同源 |
| `modify_continue` | 修改已有、续编、接着做 | `core/workflow.md`、`core/evidence-model.md` | 先断点比较再局部失效 |
| `review` | 审核、评审、模拟评分 | `core/scoring-review.md` | 只评审已有成果，不重写正文 |
| `export` | 正式导出、交付发布 | `core/scoring-review.md`、`core/workflow.md` | 无授权/签认时只出草稿并列必须确认项 |
| `missing_inputs_draft` | 无招标文件的整本/单方案意图 | `core/workflow.md`、`core/tender-analysis.md` | 缺项草稿，禁止伪招标要求 |
| `standards_query` | 只查国家标准与图集 | `engineering/standards-index.md` | 免招标文件，仅提示查询条件 |
| `engineering_calc` | 只做脚手架安全验算、计算钢筋用量 | `engineering/engineering-calculations.md` | 免招标文件，仅提示计算参数 |

私有资料权限须明确资料对象、动作与范围：本机工具（Python/Typst）不算授权，
条件句（如果可以）与疑问句为 `unknown`，限定范围只放行对应对象；授权、签认、
正式导出分别校验，缺签认仍阻断正式交付。

主文保持短小：只读路由行指向的手册与对应分册，标准适用细则读 `engineering/standards-index.md`。

## 3. 包内资源与私有库探测

- 资源定位走 `tenderblueprint.resources`：`templates/schemas/skills` 包内优先、源码回退，与工作目录无关；`probe_capabilities()` 汇报每类资源的 `origin`（`packaged/source/missing`）。
- 私有库只读探测：`probe_private_library(path)` 只读 `current.json`/`manifest.json` 并调用包校验，不写入、不联网。状态 `available/degraded/missing/not_configured/unreadable`；缺库时 `template_usable_without_private=true`，纯模板与缺项草稿仍可生成。
- 低负载：探测恒报 `ocr_enabled=false`、`gpu_required=false`、`local_model_loaded=false`、`external_upload=false`、`silent_download=false`；缺失资源只列入 `missing_resources`，无静默下载或重启。
- 入口守卫：`guard_entry(request)`——演示入口必须 `explicit_demo=true`（`mark_demo_entry`）；真实入口拒绝演示/合成数据，拒绝 `origin` 为候选模块标题等反向构造的招标要求（`forbidden_reverse_construction`）。`assert_module_usable(probe, module_id)` 对已撤销模块抛 `module_revoked`。

## 4. 分步状态、恢复与冲突

步骤（固定顺序）：输入登记 → 有效要求 → 标准核查 → 素材选择 → 目录与篇幅 → 正文与图表 → 编译复核 → 交付记录。

接口：`new_state`、`mark_completed`、`resume_compare(state, current_digests)`、`invalidate_affected(state, changed)`、`three_way_diff/resolve_three_way`、`build_status_message`、`save_state/load_state/load_last_good`。

- 摘要类别：`inputs/templates/rules/standards/requirements/scoring/material_policy/page_limit`。类别变化只失效对应最早步骤及下游：如 `templates` 变化保留前五步中的前四步、`page_limit` 变化保留至素材选择；证据与签认按绑定类别过期，旧页码进入 `stale_pages`。
- 人工修改登记在 `manual_edits`，失效不清除；上游新版与本地修改同时变化时 `three_way_diff` 返回 `conflict`，必须用 `resolve_three_way(diff, "local"|"incoming")` 裁决，禁止默认覆盖。
- `save_state` 原子保存并留 `.bak` 上一版；当前文件损坏时 `load_last_good` 回退上版；写盘失败不触碰旧文件。失败步骤用 `record_failure` 记录，状态消息中 `formal_ready` 保持 false。
- 状态消息优先级（`build_status_message`）：已生成文件 → 未满足技术要求 → 缺图 → 必须确认事实；正式就绪还需交付步骤完成、正式授权与交付签认三项同时满足。

## 5. 交接演练

仓库脚本（合成数据，不用真实私有资料）：

```bash
uv run python scripts/s48_handover_drill.py --work-dir <仓外临时目录> [--skip-fresh-install]
```

六类演练（`tenderblueprint.skill.drills`）：全新安装（`uv build` + 仓外 venv 安装 wheel + 安装后 import 路径核验 + 纯模板/单章/双模式编译）、地域切换（江苏→上海→浙江，住宅/厂房档案比较）、需求变化（改分/禁用材料/取消评分项/变页限的局部失效）、历史复用（断开原件从私有包重建、撤销拒用、公开文本隔离扫描）、低负载（无 OCR/GPU/模型缺省）、失败恢复（编译失败/写盘失败/记录损坏/编辑冲突/不可读）。退出码 0 通过、2 环境阻塞、1 失败；报告写 `<work-dir>/s48-drill-report.json`，不得以生成 PDF 代替招标符合性核验。
