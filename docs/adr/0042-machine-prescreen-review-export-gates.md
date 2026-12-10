# ADR-0042：机器预筛接入评审与交付门禁

- 状态：已采纳（review 生成报告、export 正式校验；修订 ADR-0040 第 5/6 点“不接入正式闸门”）
- 日期：2026-12-11
- 决策者：TenderBlueprint 开发

## 背景

ADR-0040 已实现确定性 PDF 机器预筛 `quality/defects.py:detect_pdf_defects`
（空白页、页边墨量、字符框越界、极小字号、重复页），但仅 Python API，
`review` 不生成报告、`export` 不校验预筛结果，机器缺陷要靠人工逐页
偶然发现。旧任务书 §17.3 与 v5 任务书 §8/S07 要求：程序校验与机器
预筛不得被模型覆盖，P0/P1 未解决不能正式交付，机器通过不得冒充
人工逐页审核。

## 决策

### 1. review 每次重算并写报告

`build_review_plan` 对当前存在的 document/visual PDF 调用
`detect_pdf_defects`，经 `run_machine_prescreen` 生成
`review/machine-prescreen.json` 并覆盖旧报告；PDF 变化后旧报告
pdf_sha256 与当前 PDF 不一致，由 export 判过期。报告结构：
`{version, generated_at, scope, manual_review_required, reviewed,
tool_versions, pdf_sha256, parameters, documents, summary}`；每模式
条目含 detect 原始结果外加 `status` 与分类清单
`error/warning/unknown/not_implemented`。`tool_versions` 经
`importlib.metadata.version` 读取 tenderblueprint/python/pypdfium2/
Pillow 版本，缺失标 `missing`。

分类口径（`classify_issues`）：severity=error → error；
warning/info → warning；`text_box_unavailable`（该页字符框未取得、
越界与字号未检查）→ unknown。`not_implemented` 沿用 ADR-0040
五项常量（overlap_detection、overprint_detection、font_substitution、
image_text_logo、pdfa_validation），单独列示。

### 2. review-plan 摘要与待核清单

评审计划新增 `machine_prescreen`（报告路径/报告哈希、scope、
整体 status、pdf_sha256、summary、逐模式计数）与
`todo.{blocking,warning,unknown,not_implemented}`：error 项生成
priority=P1、blocking=true 的待核项；warning 项 blocking=false；
unknown 项注明“机器未检查，须逐页补查”。计划 `blockers` 在原有
P0/P1、缺件、渲染错误、角色任务未 approved 之外，并入
预筛 summary.blocking（任一 error 或任一模式 unavailable/failed）；
`update_role_signoff` 重算 blockers 时读取计划内预筛与排版摘要，
手工回填签审不能绕过。预筛全程不写 `visual-review.json`，
不把任何页 status 改为 reviewed。

### 3. export 正式门禁（draft 跳过）

`export_project` 在逐页视觉审核校验之后加载
`review/machine-prescreen.json` 并以当前 PDF 哈希 + review-plan
摘要交叉校验（`validate_machine_prescreen`）。错误码稳定：

| code | 触发 |
|---|---|
| `machine_prescreen_missing` | 报告文件缺失，或缺当前导出模式条目 |
| `machine_prescreen_scope_invalid` | scope 不是 `machine_prescreen_only` |
| `machine_prescreen_invalid` | 结构/类型错误、reviewed 不是 false、tool_versions/parameters/分类清单缺失、plan 摘要不一致 |
| `machine_prescreen_stale` | 条目或顶层 pdf_sha256 与当前 PDF 不一致 |
| `machine_prescreen_unavailable` | 条目 status=unavailable（缺 pypdfium2/Pillow）或未知状态 |
| `machine_prescreen_failed` | 条目 status=failed（加密/不可读/渲染失败） |
| `machine_prescreen_error` | 存在 severity=error 预筛问题（含 text_outside_page、pdf_empty） |

warning、unknown（text_box_unavailable）、not_implemented 不阻断
正式导出：它们只是机器未检查或提示项，逐页人工/视觉审核必须
独立通过才能导出，机器通过不解除该要求。公开 manifest 新增
`machine_prescreen` 计数摘要与报告哈希，内部 manifest 新增
`machine_prescreen_summary` 与报告文件哈希。

### 4. 缺依赖语义

缺 pypdfium2/Pillow 时 detect 抛 `dependency_missing`；review 将该
模式记 `status=unavailable`，unknown 清单含 dependency_missing
及安装提示（`uv sync --extra render`），计划与报告均显式呈现，
不静默跳过。export 对 unavailable 报 `machine_prescreen_unavailable`
阻断（与既有渲染依赖缺失时 review 已阻断一致）。加密/不可读/
渲染失败记 `status=failed`，同理阻断。

### 5. R3-04 逐块排版门禁补强（export 侧）

此前 `build/document/report.json:typography_checks` 只在 build 报告
中判读，export 未引用。本次补强：review-plan 新增
`typography_checks` 摘要并把 build 报告纳入 artifacts 哈希；
export 在报告存在时校验——status=failed 报 `typography_failed`，
status=unverified 且报告 issues 中 typography_unverified 为 error
级（strict_format）报 `typography_unverified`，unverified warning
与 passed/skipped 放行，结构无效报 `typography_checks_invalid`/
报告不可解析报 `typography_report_invalid`。review 时已绑定
document_report 哈希的，删改报告由 artifact 哈希核对阻断
（`artifact_hash_mismatch`）；从未走 build 的历史/合成项目无报告
时跳过，不因此新增阻断。

## 未实现与边界

- not_implemented 五项（重叠、叠印、字体替换、图片文字/Logo、
  PDF/A）仍未实现，恒列待核，须逐页人工/视觉模型处理；
- 预筛是定位工具：warning 可能是出血/底纹误报，unknown 页的
  越界与字号结论留空，不臆测；
- 预筛报告无签名，pdf_sha256 绑定防过期与误用旧报告，不防
  持有项目写权限者整体伪造（与既有 plan/report 同一信任模型）；
- R3-03 角色签审与严格暗标 image_unscanned 同版证据门禁复验沿用
  既有实现，本次仅补 update_role_signoff 的 blockers 重算口径。

## 后果

- 正式导出新增一组可定位错误码，越界文本等 error 级机器缺陷在
  评审阶段即成 P1 待核，篡改 blockers=false 不能绕过；
- review 每次多一次确定性预筛（150dpi 渲染），与既有逐页渲染
  叠加耗时，但报告可审计、可复跑（同 PDF 与参数下除 generated_at
  外内容确定）；
- ADR-0040 的检测口径与阈值不变，仅接入点与门禁语义由本 ADR 修订。

证据：`tests/test_prescreen.py`（typst 合成真实小 PDF：越界/
重复/极小字/空白、缺依赖、过期/缺失/结构错误、排版门禁）。
