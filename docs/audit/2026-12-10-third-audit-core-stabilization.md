# TenderBlueprint 第三轮审计与核心能力收口任务书

日期：2026-12-10 晚间（UTC+8）。仓库：[hayashishungenn/tenderblueprint](https://github.com/hayashishungenn/tenderblueprint)，main，MIT，0.1.0 Alpha。固定基线：[81f2ce8a0e380766ad8314bf33052535df540bec](https://github.com/hayashishungenn/tenderblueprint/commit/81f2ce8a0e380766ad8314bf33052535df540bec)。前次审计：[N01–N10](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/docs/audit/2026-12-10-followup-rectification-and-beta-plan.md)、[T01–T13](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/docs/audit/2026-12-10-rectification-and-next-phase-plan.md)；主需求仍为 [正式任务书](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/docs/requirements/tenderblueprint-taskbook.md)。

## 1. 执行摘要与范围决定

**停止继续扩展孤立切片，先恢复 CI、修复反复出现的 P0、完成已实现模块的业务接入和正文生产。** 目前已经不是缺少工程算法或模板数量的阶段。新增 T14–T26 有明显实现进展，但上一轮 N01–N06 没有相应关闭证据，不能因增加测试数量或功能而跳过。

1. 最新 main 167 个可达提交；GitHub compare 相对前次审计提交 ahead=44、behind=0、102个变更文件。新增 PDF/XLSX/DXF 结构、BoQ、补遗识别、评分表列映射、多日历、RCPSP、赶工、XER、AOA 正时距、机器视觉预筛。
2. 仓库记录本地500 passed, 3 skipped；远端31次CI中29失败、2取消、0成功。最新六组测试均失败，96项跳过。优先修复相同三个路径测试及缺少真实编译验证的问题。
3. 上一轮正式导出签审、暗标图像未知、逐段正文测量、MSPDI LinkLag单位问题仍有原源码证据；不能因状态文档称 T01–T26 完成就视为 N01–N06 关闭。
4. 已有14页A4/12页图册合成暖通基准，仍复用旧项目注册数据、预制章节/页面；不证明 Agent 能根据新的招标资料稳定制作整本技术标。优先完善结构化 brief、正文组件、资产和审核协议，使用合成资料完成可自动验证链路。
5. **尊重最新范围冻结**：[81f2ce8](https://github.com/hayashishungenn/tenderblueprint/commit/81f2ce8a0e380766ad8314bf33052535df540bec) 与 AGENTS 明确将真实项目样本、实际专家签认、人工逐页审核、真实 MS Project/P6、MPP/DWG、PDF/A、OCR 补遗/表格、班次/时区、商业软件及三维扩展暂缓。本任务不要求立即获得这些外部资源；只实现可测试的程序契约与诚实的未审核状态。不得用合成回填冒充正式签认，不因暂缓而解除正式交付门禁。可形成内部草稿预览版或开发候选，正式 Beta/tag/Release 仍遵守现有 release-checklist。

最终正文默认 A4 纵向、宋体五号10.5pt、Word 等效1.25倍行距、首行缩进两个汉字，已记录校准基线17.03pt、缩进21pt。以最终 PDF 实际呈现为准，招标及补遗优先。16:9 图册独立样式，Typst 直接 PDF；PPT Master 排除。非目标：重做现有 T01–T26、扩充模板数量凑指标、训练模型、绑定特定模型 API、自动报价/投标/代签、商业SDK扩展。

## 2. 仓库档案、审计边界与历史

| 项目 | 核查结果 |
|---|---|
| 权限 | 已认证 login hayashishungenn；repo permissions.push=true；main protected=false、可见 rulesets 空。详细 protection API 上轮403，本轮未再次核实继承规则。实际写入须遵守服务端限制。 |
| 本地 | 实际执行 pwd 为 /，无 Git 工作树；git ls-remote 失败（github.com DNS 无法解析）。故使用授权 GitHub API 固定 SHA 读取及提交单文件，不能执行本地 git pull --rebase、git status/diff 工作树、clone 或本地测试；用户本地修改未知。 |
| 历史 | 固定 SHA 分页100+67=167，起点2026-12-09 04:36:36 UTC，终点12-10 13:18:05 UTC，约32小时41分。过去6个月覆盖全部可见main历史，无12个月以上季度记录。compare 相对 870a742b074c8c17c5aecf5388bbd3e93da79b37 为44个ahead、102文件；提交列表非严格拓扑顺序，不以列表位置替代compare计数。不是完整push事件或实际开发人时。 |
| 分支及社区 | 可见23个分支，含main和委派/feat分支；all PR、all issue、releases均为空，tags接口受限；未穷尽各分支专有历史、删除/强推事件。无长期issue可供归因。 |
| CI | 31个可见运行（29 failure、2 cancelled）；最新6测试job失败，安全任务成功；已读全部6个失败job日志。 |
| 技术栈 | Python>=3.11、uv、hatchling、jsonschema/pypdf；extras dev/geometry/ingest/tables/render/solver/all，新增pdfplumber、OR-Tools；Typst 0.15.1、Poppler/Tesseract、可选Node/AntV。详见 [pyproject](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/pyproject.toml)。 |
| 结构 | src/tenderblueprint/{ingest,requirements,engineering,planning,graphics,interchange,typesetting,evaluation,quality,workflow}；schemas、templates、skills、examples、scripts、tests、docs；完整tree未截断。 |
| 贡献/治理 | [AGENTS](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/AGENTS.md)、[CONTRIBUTING](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/CONTRIBUTING.md)、SECURITY.md、CHANGELOG.md、[capability-registry](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/docs/capability-registry.md)、[release-checklist](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/docs/release-checklist.md)、ADR。CONTRIBUTING要求新功能用主题分支；本次仅按用户明确授权提交审计文档至main，不改新功能或设置。 |
| 测试/性能 | [development-status](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/docs/development-status.md)历史500 passed,3 skipped；100/300/500页合成性能仍引用早期报告。非本轮执行。未测覆盖率、内存、实际PDF或本地安全扫描。 |

关键历史（本轮主要新增）：[T07长文本](https://github.com/hayashishungenn/tenderblueprint/commit/2160b87d4292)、[T08基准](https://github.com/hayashishungenn/tenderblueprint/commit/5d5fc5e80829)、[T12治理](https://github.com/hayashishungenn/tenderblueprint/commit/3f1d59133f88)、[T14表格](https://github.com/hayashishungenn/tenderblueprint/commit/a8f9cad39bfa)、[T15 BoQ](https://github.com/hayashishungenn/tenderblueprint/commit/b0713ca74d0e)、[T16 DXF](https://github.com/hayashishungenn/tenderblueprint/commit/2da7be2f2fce)、[T17 XLSX](https://github.com/hayashishungenn/tenderblueprint/commit/07a19dde8fd9)、[T18 init样本](https://github.com/hayashishungenn/tenderblueprint/commit/923de0166de4)、[T19补遗](https://github.com/hayashishungenn/tenderblueprint/commit/e1aede17cb1e)、[T20评分表](https://github.com/hayashishungenn/tenderblueprint/commit/267bd1597433)、[T21多日历](https://github.com/hayashishungenn/tenderblueprint/commit/95bfd6ea4a75)、[T22 RCPSP](https://github.com/hayashishungenn/tenderblueprint/commit/2f5df65b7f84)、[T23赶工](https://github.com/hayashishungenn/tenderblueprint/commit/3e7620bc7901)、[T24 XER](https://github.com/hayashishungenn/tenderblueprint/commit/406921c8aa6a)、[T25 AOA](https://github.com/hayashishungenn/tenderblueprint/commit/96237e392c4c)、[T26预筛](https://github.com/hayashishungenn/tenderblueprint/commit/27858247b6d4)；最后[范围冻结](https://github.com/hayashishungenn/tenderblueprint/commit/81f2ce8a0e380766ad8314bf33052535df540bec)。全部167条主线提交按分页获取；没有逐个分析所有diff或其他分支所有提交。

对比前次提交的净变更热点：[compare](https://github.com/hayashishungenn/tenderblueprint/compare/870a742b074c8c17c5aecf5388bbd3e93da79b37...81f2ce8a0e380766ad8314bf33052535df540bec)：ingest/tables.py 903行、ingest/drawings.py 899、interchange/xer.py 794、tests/test_tables.py 763、planning/multi_calendar.py 716、rcpsp.py 691、crashing.py 669、tests/test_visual_regressions.py 616、tests/test_drawings.py 614、uv.lock 576。此为API报告的changes，不是逐提交churn或复杂度。高频新增与合并不等同质量改善；同一CI缺陷重复出现是已证实的返工/治理风险。当前架构可继续使用，不为减少文件行数无关重构。

## 3. 远端 CI 实证（当前第一优先级）

[最新 main CI 48554765475](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475)，固定SHA 81f2ce8。全部6个测试job的日志已核查：

| 组合 | passed | failed | skipped | 日志 |
|---|---:|---:|---:|---|
| Ubuntu Python3.11 | 404 | 3 | 96 | [job](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901924) |
| Ubuntu Python3.14 | 404 | 3 | 96 | [job](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901843) |
| macOS Python3.11 | 404 | 3 | 96 | [job](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901910) |
| macOS Python3.14 | 404 | 3 | 96 | [job](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901648) |
| Windows Python3.11 | 405 | 2 | 96 | [job](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901807) |
| Windows Python3.14 | 405 | 2 | 96 | [job](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901946) |

安全job [149180901328](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48554765475/job/149180901328) conclusion=success；未下载安全扫描完整报告，不宣称全历史、所有依赖、字体/素材绝对安全。不要累计跨平台重复的测试通过数。

两项安装失败在全部6组出现：
- tests/test_install.py::test_uninstall_symlink_entry_kept_and_outside_untouched，KeyError 'SKILL.md'。
- tests/test_install.py::test_install_symlink_destination_replaced_only_with_force，assert 2 == 0。
- Linux/macOS 另有 tests/test_project_state.py::test_safe_project_path 未抛 ProjectError。

根因与上轮相同：[install.py 181–191](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/scripts/install.py#L181-L191)、[433–444](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/scripts/install.py#L433-L444) 在处理末端链接前 resolve containment，外部目标链接先被拒绝/归类invalid，无法按契约保留或仅替换链接；父目录逃逸与末端链接应分开。 [workflow/state.py 178–189](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/workflow/state.py#L178-L189) 使用宿主 Path，POSIX 不识别 Windows 盘符。测试合同见 [test_install.py 284–335](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/tests/test_install.py#L284-L335)、[test_project_state](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/tests/test_project_state.py)。未发现外部文件实际遭破坏的证据；属真实回归与边界风险，不宣称泄漏。

[CI 49–64](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/.github/workflows/ci.yml#L49-L64) 仍未安装固定 Typst；仅 dev+geometry 同步、随后普通 uv run。需依据 -ra/-rs 分类全部96项skip（不能直接归因全是Typst），并检查固定环境、extras、可用依赖及授权字体。uv run默认非精确同步，不直接断言它已删除extras；建议一致locked/no-sync。修复前冻结新增feature，不用重试同一失败job代替修根因。

## 4. 差距与优先级矩阵

沿用前两轮证据，本轮只增加或收口尚未关闭的事项。P0按能力范围分别阻断发布/严格正式交付/MSPDI；P1提升可用性；P2暂缓。静态风险须先写失败用例，不能称已实际利用。

| ID | 现状和证据 | 差距/影响/处理 |
|---|---|---|
| G01 P0 | §3失败日志及路径源码 | N01未关闭；三平台路径语法、末端链接与父目录边界契约。 |
| G02 P0发布 | 31次CI无绿、96skip；workflow源码 | N02未关闭；真实编译、wheel/E2E、覆盖率及安全报告证据不足。 |
| G03 P0正式 | [review.py 177–219](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/evaluation/review.py#L177-L219) 角色任务pending不计入blockers；[export.py 85–163](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/quality/export.py#L85-L163) 仅校验部分门禁和unknown_ids类型 | N03仍需复现待审专家、强制未知是否放行；真正人工签认已暂缓，先完善签审契约/拒绝负例，不虚构完成。 |
| G04 P0暗标 | [export.py 506–517](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/quality/export.py#L506-L517) 排除image_unscanned；T26不覆盖图内身份 | N04未关闭；严格暗标图像未知应保留阻断或经绑定真实检查解决，暂缓实际人工/OCR不等于默认豁免。 |
| G05 P0严格排版 | [document.py 1205–1268](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/typesetting/document.py#L1205-L1268) 先选择接近目标行距的样本再取中位数、词框高推字号；[901–970](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/typesetting/document.py#L901-L970) 源码逐行插入h修补段首；[base.typ 57–63](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/templates/document/base.typ#L57-L63) | N05未关闭；错误局部可能被平均值或过滤隐藏。Typst 0.13已提供全段缩进API，锁定版先PoC，避免不必要逐行改写；字号/字体/行距/缩进按实际正文块审查。 |
| G06 P0交换能力 | [mspdi.py 349–353](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/interchange/mspdi.py#L349-L353)、[619–635](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/interchange/mspdi.py#L619-L635)；Microsoft官方LinkLag十分之一分钟 | 1工作日(480分钟)应4800，源码480；内部往返无法发现10倍外部误差。无需商业软件即可先修独立单位夹具，外部目标软件验证暂缓并标实验性。 |
| G07 P1 | [benchmark-hvac README](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/examples/benchmark-hvac/README.md)、[run_benchmark_hvac.py 28–53](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/scripts/e2e/run_benchmark_hvac.py#L28-L53)、[test_benchmark_hvac.py 30–87](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/tests/test_benchmark_hvac.py#L30-L87) 预编译章节与12页、共享phase5注册与资产；脚本仅init/plan/draw/build | 现有基准有价值，但独立项目事实、评分和实际页码的端到端未闭合。用第二套不同参数的合成工程验证，避免模板记忆；不能把预写.typ当Agent语义能力。 |
| G08 P1 | [cli.py](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/cli.py) 主要18命令；[plan.py 404–423](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/planning/plan.py#L404-L423) 多日历资源排程且拒绝多日历leveling；[rcpsp.py 468–692](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/planning/rcpsp.py#L468-L692)、[crashing.py 461–670](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/planning/crashing.py#L461-L670) Python切片 | T14–T26不能仅看函数单测。明确哪些CLI已可调用、哪些Python API；为实际需要的已实现切片提供项目级受控入口、输出契约和状态/哈希，保持支持域。不要强行组合多日历与RCPSP或扩大新算法。 |
| G09 P1 | [defects.py 345–389](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/quality/defects.py#L345-L389) 文本框不可用warning，tiny_text按字符框高度；[124–148](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/src/tenderblueprint/quality/defects.py#L124-L148) 仅machine_prescreen_only | T26是预筛非人工审查。将报告与实际PDF绑定、接入review的待核问题，不用字符框高度冒充真实字号；缺工具/未检查明确unknown。 |
| G10 P1 | [SKILL](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/skills/tenderblueprint/SKILL.md) 同时说多日历/RCPSP未实现及已实现；MSPDI/XER未实现与API切片并存；[README](https://github.com/hayashishungenn/tenderblueprint/blob/81f2ce8a0e380766ad8314bf33052535df540bec/README.md)、AGENTS/status仍写Actions未实跑 | T12治理文件已建立但状态漂移；能力台账需同时标记接口/证据/支持域/限制，CI实际状态与历史本地结果分别维护；避免Harness跳过已有功能或调用虚构命令。 |
| G11 P2 | AGENTS范围冻结与 release-checklist | 真实项目、人工签认、商业格式、真实P6/MSProject、PDF/A、OCR补遗/表格等暂停；只有用户授权与环境可用后恢复，不设当前强制研发工时。 |

架构：Agent处理语义、程序处理计算与确定性校验、Typst渲染、独立审核合理。代码质量：本次抽查关键实现，不给全仓质量分数。安全：审查路径、输入只读、外部文档prompt injection、图像/日志、PDF/ZIP/XML/SVG资源边界、第三方许可；已知具体路径和暗标风险见G01/G04，未做全量漏洞或密钥扫描。性能与可观测性：已有早期合成数据；新表格、DXF、求解器、PDF预筛需记录独立时间/峰值内存/失败状态/版本，避免无限解析资源与输出隐私。依赖：MIT核心，OR-Tools、pdfplumber许可与lock新增项需要复核安全job实际报告；宋体仅合法本地使用，不分发。发布：已有CHANGELOG/SECURITY/CONTRIBUTING/清单，不重复建治理文件，落实真实CI与版本验证。社区：没有已见PR/Issue/Release，不编造反馈或社区规模。

## 5. 外部对标（2026-12-10）

以下以本轮实际公共检索为新证据；前轮文件级研究和102仓库索引继续有效，不再机械搜一批新项目。A官方/上游源码，B社区个人经验，C本项目推断。参考不等同测试或直接采用。

| 来源 | 等级与应用 |
|---|---|
| [Python 3.14 pathlib](https://docs.python.org/3.14/library/pathlib.html)、[CPython 文档源](https://github.com/python/cpython/blob/main/Doc/library/pathlib.rst) | A。PureWindowsPath/PurePosixPath独立宿主，resolve跟随链接；G01采用词法与父目录安全检查。 |
| [uv 锁定同步](https://docs.astral.sh/uv/concepts/projects/sync/)、[GitHub Actions指南](https://docs.astral.sh/uv/guides/integration/github/) | A。核实extras、locked、no-sync与CI缓存，实际运行各支持平台。 |
| [Typst段落](https://typst.app/docs/reference/model/par/)、[0.13发布说明](https://typst.app/blog/2025/typst-0.13)、[Typst PR 5768](https://github.com/typst/typst/pull/5768) | A。原生全段缩进自0.13可用；在项目锁定0.15.1实测后再决定替换h补正；leading不等Word倍数。 |
| [Microsoft LinkLag](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/linklag-element?view=project-client-2016)、[官方源码规范](https://github.com/MicrosoftDocs/office-developer-msproject-xml-docs/blob/main/project-xml-data-interchange/linklag-element.md)、[PredecessorLink](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/predecessorlink-element?view=project-client-2016) | A。0.1分钟单位及LagFormat；用外部独立夹具，而非仅自产自读。 |
| [Reddit Typst 倍数行距](https://www.reddit.com/r/typst/comments/1so3smx/onehalft_spacing/) | B。用户讨论Word行距与Typst的差异，只用于构造真实观感和测量负例。 |
| [Hugging Face dataset cards](https://huggingface.co/docs/hub/main/datasets-cards) | A。借鉴合成工程数据卡、数据来源、限制和复现实验；无训练模型，不上传真实客户资料。 |

前轮已登记的 [Typst测试](https://github.com/typst/typst/blob/main/tests/README.md)、[Touying](https://github.com/touying-typ/touying)、[SeaSlides](https://github.com/touying-typ/seaslides)、[Tender-master](https://github.com/railwise-cn/tender-master)、[ArchSight](https://github.com/ArchSightLabs/archsight-aios)、[modern-ucas-thesis续表](https://github.com/Vncntvx/modern-ucas-thesis/blob/main/utils/continued-table.typ)、[AntV](https://github.com/antvis/Infographic) 作为正文、主题、工程图和视觉回归参考。Linux XDG/打包、Kaggle数据集与Notebook可复现实践、Cisco Duo角色最小权限沿用前两轮链接及记录；本轮未重新逐个访问，不冒充新核验。Duo无实际代码依赖，继续按Cisco Duo安全治理参考而非集成任务；若指Linux Duo等其他平台待确认。未运行上游代码，不声称最新Star排序或全量链接逐一验证。采用任何第三方代码、字体或模板前检查锁定版本和许可。

## 6. 整改方案与下一阶段 WBS（R3-01–10）

本轮只新增规划文档。执行者先读AGENTS/CONTRIBUTING、检查最新HEAD、git status/diff、现有测试及锁定版本。上一轮N01–N06不是新项目，直接在已有实现上修复；若HEAD已修，仅重跑负例并关闭。以下工时为有效工程/Agent与复验估计，不是日历承诺。Issue标题/标签为建议，不实际建Issue。

| ID、建议Issue标题 | 优先/角色/估计/标签 | 执行动作及验收 | 依赖及回滚 |
|---|---|---|---|
| R3-01 fix: close recurring path and symlink failures | P0；后端+QA；2–4h；bug,security | G01/N01。修 scripts/install.py、workflow/state.py，先复跑三条CI失败；先校验父目录再处理末端链接本身，force不跟随外部目标、uninstall保留链接；Windows/POSIX统一安全相对路径，测试UNC、盘符、反斜杠、混合路径、悬空链接、父链接/junction、用户修改及备份回滚。保持原测试断言，六组全部绿，外部sentinel哈希不变。 | 无；失败禁止安装发布，不降低路径校验。 |
| R3-02 ci: establish first green matrix and real compilation gate | P0发布；CI+QA；3–6h；ci,release | G02/N02。修现有ci.yml，固定uv/Typst版本及明确extras；将96个skip逐项分类。核心矩阵6/6成功，增加至少一个真实PDF编译job（合法开源字体、明确与宋体测试区别、Poppler/pypdfium2），仓外wheel、两个合成benchmark、能力台账及覆盖率记录，核心编译不能因环境缺失跳过。保留安全任务；详细扫描输出脱敏。 | R3-01；下载或授权限制明确失败/待核，不用continue-on-error伪绿。 |
| R3-03 fix: enforce review completion and image identity state | P0正式；评审后端+安全；3–6h；delivery,anonymity | G03/G04。沿用review/export/visual_review/anonymity现有协议，增加待审角色、未知强制项、过期复核、无图像审查记录等负例；真实签审暂缓，先实现可回填且绑定哈希的记录结构及机器拒绝测试。严格暗标image_unscanned必须有同版证据或阻断；synthetic只允许draft，不能假装签认。旧版产物或输入变更后重新审核。 | R3-01；旧记录不足只能草稿，禁止放宽门。 |
| R3-04 fix: verify final PDF typography per semantic block | P0严格格式；Typst+QA；4–8h；typography,document | G05/N05。固定传统默认10.5pt宋体、Word等效1.25倍（现记录17.03pt）、缩进21pt；实测原生first-line-indent:(amount:2em,all:true)并与现有修补比较，只有通过标题/表格/列表/题注/首段/跨页等用例才最小替换。以正文块、实际文字对象字体字号及基线/坐标判断；混合局部字号/行距错误必须被发现，不按目标过滤再判全篇通过。缺实际宋体时保持unverified而非假称等效；用授权本地环境或已校准开源字体测试。严格格式禁封面、加粗、目录等规则按招标覆盖。 | R3-02环境；保留校准及可回滚旧模板，不引入字体分发。 |
| R3-05 fix: correct MSPDI lag unit with independent fixtures | P0仅交换；工程后端；1–3h；interchange,bug | G06/N06。修改mspdi.py与test_mspdi.py，0/±1工作日分别0/±4800（8h工作日），从独立XML导入反算，核实LagFormat与单位、整数支持域，旧试验文件不猜倍率，明确迁移。外部MSProject/P6实际复验暂缓，不将自往返宣称兼容；XER同样保持实验标签。 | 无；独立原子提交，可回滚，修复前禁宣称正确交换。 |
| R3-06 feat: complete synthetic tender authoring vertical slice | P1；正文/排版Agent+QA；5–10h；content,benchmark | G07。扩展现有benchmark而非另建框架。独立合成招标、补遗、图纸/清单登记、评分条款、事实与证据，不复用不相干旧项目评分注册。由结构化brief及稳定内容块生成连续章节与16:9页面；第二套改动设备数量、工期、评分权重后重新生成，断言正文/图表/响应/评分/实际页码一致。A4解决跨页续表、图题表题、标题孤行及混合图文；图册解决长标题/图例/工程图标注、文字可检索。保留T07已有20组件、30版式、5主题，重点覆盖未测试的组合，不堆模板。全部输出draft且清楚synthetic；真实历史标书/人工签认留待授权。 | R3-03/04；样本仅合成，独立目录，不污染真实登记。 |
| R3-07 feat: connect existing calculation and extraction slices to agent workflow | P1；CLI/工程后端；4–8h；integration | G08。核对实际parser与Python API，优先让Agent经有文档的稳定项目入口调用现有表格/评分候选、补遗、BoQ、XLSX、DXF以及可选RCPSP/赶工。可优先采用结构化命令或明确Python API，而不是每个函数新增CLI；统一结果文件、Schema、source/hash、失败状态、路径锁、输入只读、doctor能力检查。求解状态不可行/未知不得生成满足承诺的计划；保留多日历联合优化不支持。用小型独立可手算样例、同一项目数据变更、故障注入验证。 | R3-01/02，避免扩大新算法和依赖。 |
| R3-08 feat: integrate machine PDF prescreen without false approval | P1；QA/排版；2–4h；review | G09。调用defects.py对双模式当前PDF生成machine_prescreen_only报告，绑定PDF及渲染参数/版本，分类error/warning/unknown及未覆盖项，传入review待核清单；修改PDF使记录失效。空白/越界/重复/极小字、文本框缺失等负例；机器通过不设置reviewed，不强迫真实人工签认当前完成。 | R3-02/03；旧报告不可用于正式，缺依赖明确不可用。 |
| R3-09 docs: reconcile capability ledger and publish honest development candidate | P1；维护者+QA；2–4h；docs,release | G10。更新现有README、AGENTS、SKILL、status、capability-registry、CHANGELOG，区分CLI/API/PoC/合成/真实验证/暂缓；实际CI红绿与500/3历史分列。同步T19–26、MSPDI/XER实验边界、真实签审与E2E草稿，不再写Actions未运行。运行scripts/docs/check_capabilities.py；仓外wheel/安装清单hash与修改保留回归；如可用，在用户常用两个Harness实测，缺环境记录待验。内部开发候选不等于正式Beta；不违反现有release checklist发tag。 | R3-01–08；仅记录真实证据，保留回滚版本。 |
| R3-10 defer: external validation and optional formats | P2；维护者；待用户另授权；deferred | G11。将真实样本、专家/人工签认、MSProject/P6、MPP/DWG、PDF/A、OCR补遗/表格、班次/时区、商业软件、三维保持冻结；各项记录恢复条件，不作为当前开发任务。不把外部阻塞当成合成通过，不降低现有正式门。 | 单独授权、环境和许可后再恢复。 |

每个Issue正文包含上述固定证据、复现、具体文件、范围/非目标、验收、负责人角色、依赖、回滚。每项独立原子提交；维护者集中同步共享文档，避免多个Agent同时改导出和主状态。测试失败先修，不删断言或隐藏skip。执行时使用仓库真实的版本和命令，不凭本文新增名字假定接口已经存在。

## 7. 里程碑、KPI、资源与复盘

| 里程碑 | 范围 | 预估有效工时及门槛 |
|---|---|---|
| S0 主线止血 | R3-01/02 | 5–10h；六组CI绿且有真实PDF编译验证，至少独立wheel与合成E2E可运行。 |
| S1 安全/排版/交换收口 | R3-03/04/05 | 8–17h；全部适用P0负例通过，严格正文检测、暗标与真实签审契约不可绕过，XML单位正确。 |
| S2 已实现能力实际可调用 | R3-06/07/08 | 11–22h；独立合成项目双模式、变参一致性、资产及机器审核可追溯；不冒充真实标书。 |
| S3 开发候选和文档 | R3-09 | 2–4h；能力状态、测试记录及安装包真实一致，冻结外部未验事项。 |

合计26–53小时（有效工作量粗估，实际依赖复现、环境、返工及并发安排，不是日历工期）。R3-10无工时承诺，暂缓项不计入。仅独立契约明确的任务可并行；先收口S0，禁止继续新增feature导致红CI基线持续。正式生产验收与内部开发候选分开：当前不要求人工完成已暂停的项目，然而发布清单未满足不得称正式可交付。

验收指标：
- 6/6核心矩阵成功，首个真实PDF编译job成功；所有原失败负例保留，96skip逐项解释，核心测试不能静默跳过。安全job实际结果、覆盖率基线、wheel资源、跨平台安装记录可核查。
- 0个已知适用的未解决P0进入正式产物；真实审核/暗标未知/哈希变更的阻断负例覆盖，synthetic只能草稿。P1未关闭按现有正式门处理。
- 宋体五号、1.25倍、两字缩进按最终PDF逐块核对，目标容差沿用±0.1pt字号、±0.5pt行距/缩进；机器不能测的字段标unknown，人工核验暂缓时不标正式通过。至少正确/混合错误/缺字体/招标固定行距/首段等回归。
- 合成暖通基准与第二套变参项目从独立源数据生成A4、16:9、图表、评分与页码；所有必需评分项登记或明确阻塞，不用重复段落凑页数；同一工程量、工期、设备、质量验收一致。现有14/12页基准与T07不重做。
- 现有切片每项标明 CLI/API、输入输出、实际依赖、支持域、失败/未知、测试证据。新增计算与解析规模测试记录耗时、峰值内存、版本、资源限制、失败比例；沿用历史性能报告但不得冒充本轮测量。
- 文档/实际CLI一致；MSPDI独立单位测试通过，XER/商业交换仍不宣称目标软件验证；未经实际Harness测试不标支持；未满足release-checklist不打正式tag。

建议在真实工作树执行（本轮未执行）：

```bash
git status --short
git branch --show-current
uv sync --locked --extra dev --extra geometry
uv run --no-sync pytest tests/test_install.py tests/test_project_state.py -ra
uv run --no-sync pytest tests/test_export.py tests/test_visual_review.py tests/test_typography.py tests/test_mspdi.py -ra
uv run --no-sync pytest -ra
uv run --no-sync pytest --cov=tenderblueprint --cov-report=term-missing
uv run --no-sync tenderblueprint doctor
uv run --no-sync python scripts/e2e/run_phase9_demo.py
uv run --no-sync python scripts/e2e/run_benchmark_hvac.py
uv run --no-sync python scripts/docs/check_capabilities.py
uv build
```

依赖根据实际pyproject/版本核实；公共CI使用有许可字体，不上传SimSun字体文件。所有测试仅合成数据，真实工程不入日志或公网。外部审查暂停，保留待签认状态，不能用Agent名字虚构专家。每天记录一次实际提交、失败、通过/skip、产物及哈希、时间和未核验项；每个里程碑维护者复核，缺陷未关闭不得新建不相关Phase。对不可靠PDF或安装包保留上个已验证版本，禁止重写历史。专业安全计算与最终投标仍须真实责任人签认。

## 8. 附录及提交复核

证据：[main commits](https://github.com/hayashishungenn/tenderblueprint/commits/main/)、[branches](https://github.com/hayashishungenn/tenderblueprint/branches)、[issues](https://github.com/hayashishungenn/tenderblueprint/issues)、[pulls](https://github.com/hayashishungenn/tenderblueprint/pulls)、[actions](https://github.com/hayashishungenn/tenderblueprint/actions)、[releases](https://github.com/hayashishungenn/tenderblueprint/releases)；固定源码/实际日志见各节。前两轮审计保留，本轮为补充不覆盖。外部研究来源及日期见§5，无法访问或未重新复验的明确列出。

本次仅新增规划Markdown，不改业务代码、配置、测试、真实数据、分支保护，不创建实际Issue或发布。因无本地checkout且DNS失败，不能执行git pull --rebase；远端HEAD重新检查后使用授权Contents API提交，随后验证父提交、diff、文件与远端HEAD。若服务端拒绝则遵守用户授权的文档分支/PR，不绕过保护、force push或假称完成。未复跑代码、实际PDF渲染、全量秘密/依赖扫描、逐一外部链接与全部分支专有历史；本次静态结论、CI实证、历史项目记录及估算严格区分。
