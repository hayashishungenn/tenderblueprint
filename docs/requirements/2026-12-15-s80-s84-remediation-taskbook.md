# S80–S84 整改及续蒸馏任务书

Claude Code 总负责人执行。遵守 `AGENTS.md` 与原 S73–S79 任务书（`docs/requirements/2026-12-15-s73-s79-cangjie-markdown-taskbook.md`）。仅 Windows、PowerShell 7、UTF-8、本地低负载；禁止 OCR、Linux/macOS 操作、触发 CI、外发私料、删除旧产物、改共享安装。仅本机中文原子提交，用 `git -c core.hooksPath=NUL commit` 避开自动推送。禁止另派或重复启动：S80、S81、S82 已由用户经 Orca 原会话派发，本会话只协调收口。分支只改指定模块与对应测试，主会话统一写文档并合并。用现有 MD 与仓颉 cangjie-skill 2.5；真实语义只用获授权本地离线方式；私有输出写各自原忽略根下独立版本，保留回退。各路修复自测后直接继续本路蒸馏：首批屋面防水、脚手架、暖通调试、进度资源，逐能力绑定来源 ID 与哈希与定位、V1 充分性、V2 新输入预期与实际、V3 增益对照和判定理由，缺证据降级；正例、近邻、缺前提、变参核实输出，试点通过再扩批。受阻给出真实缺口并继续可做部分。回报提交、测试、批次计数、阻塞，禁止虚报。

## S80 安全收尾后暂停（原历史批会话，仅 history_batch.py）

- 原会话立即调整：当前批保护进度，安全收尾后暂停开新批；不热改运行中数据、不强杀进程。
- 修 `src/tenderblueprint/distill/history_batch.py:191–221` 与 `:344–380` 附近发布链：先持久化卡和证据，再原子发布 manifest；按来源标识和摘要核对 done，禁止按总量裁剪。
- 注入中断、重复恢复、发布前后崩溃测试。只读复核既有六批与 007 后新增，按差集恢复漏项防重复；隔离验证再单实例续跑原历史批，分列检查点数与已发布量。
- 仅负责历史批处理，不写仓颉两路包。私有检查点根保持 `%LOCALAPPDATA%\TenderBlueprint\s66-s72\history` 等原忽略根。

## S81 施工参考续蒸馏（s73-cj-history，仅 cj_history* 与对应测试、施工私有版本）

- 修 `cj_history_extract.py:259–278`：行末恒真（`max(record.line_count, cand.line_end)` 自我放宽）必须改为直接以记录行数为上限，3 行引用 900–999 必须失败；来源错配（候选 source_id 与记录不一致）与必填/禁用重叠必须拦截。
- 修 `cj_history_bundle.py` 按主题取首条套模板的问题：9 张结构卡逐一重审，pending 不得当 verified，区分结构提示与真实工艺；模板套用不得冒充语义能力。
- 与主线约定 evidence 口径：以 `capability_id` 关联且 `review_status=verified` 才计入覆盖，另存逐项演练记录（新输入、预期、实际、判定理由）。
- 修后继续 1,787 份 MD 语义蒸馏并以仓颉 2.5 原生 compile 实编验证；首批四任务试点通过再扩批。样本独立性不满足时如实报阻塞，不冒充盲验。

## S82 工程书籍续蒸馏（s74-cj-books，仅 cj_books.py、scripts/cj_books_run.py、对应测试与书籍私有版本）

- 封堵真实批次 `walkthrough_ok` 总开关：逐候选绑定可核验演练（定位、原文匹配、新输入预期与实际），禁止只凭摘要过 V3。
- 修复跨册混淆：定位键改为册 ID 加物理页加块序加原文匹配；分列空白、图版、隔离、留验四类页面状态，各自计数且不进有效能力。
- 测试覆盖：同页异册、复用伪证、总开关封堵、缺证据降级。
- evidence 口径同 S81：以 `capability_id` 关联且 `review_status=verified` 才计入，另存逐项演练。
- 从 42 册既有 MD 与 214,675 条候选继续语义蒸馏，优先填脚手架缺口；禁止仅重跑扫描交差，禁止 OCR 与二次识别。

## S83 共享层收口（main 独占，仅 cangjie_common.py、cangjie_integrate.py 与相关测试文档）

- 修 `validate_handoff` 与整合 `ready` 对 pending、空包、无关联、证据错配的误放行：结构校验通过不等于实际通过，区分结构预览与实际通过两级结论。
- 按 `capability_id` 关联 verified 证据并逐项检查验证依据：无 verified 证据或证据 capability_id 不匹配的 active 能力不得计入通过；pending 仅作结构完整信号，不计覆盖。
- 修缺 PyYAML 时中文子进程 UTF-8：经 uv 临时环境加载 YAML 时显式 UTF-8 编码，默认环境与带依赖环境均回归。
- 保持 schema 本地注册与空 Bundle 单独标注口径；B 空包与 `capabilities: []` 的 minItems 专用项继续单独标注，不冒充已编译。

## S84 合并与最终验收（main 独占）

- 跟踪三个本地分支新增提交，通过后逐个合并 main；排除旧跨平台改动（以 `48ecdca` 任务书基线与本任务书行号为界核对变更面），不清理工作树、不删除分支。
- 对两路私有版本独立复核（脱敏计数与共享校验，不读私有正文进公开报告）：整合实编（仓颉原生 compile）、`validate_skill_pack.py`、触发与输出评测、仓外隔离安装调用、Windows 全量非 OCR 回归。
- 更新 `AGENTS.md` 进度行与 `docs/development-status.md` 阻塞项，交付 `docs/s73-s79-delivery.md` 增量（S80–S84 节）：分列提交、测试、批次计数、剩余缺口与人工待核。
- 明确实际跨 Harness 验证范围：只报本机实测的会话与命令（如 Claude Code 本会话、Codex 技能目录只读核验），未实测不宣称支持。
- 不停在任务书或等待提示：定期检查提交与交付，能合先合，未达标保持待验并记录阻塞。

## 共同验收口径

- 每能力至少含：来源 ID 与哈希与定位、V1 充分性结论、V2 新输入预期与实际输出、V3 与无能力对照的增益说明、判定理由；缺一即降级为 needs_review 或 reference。
- 评测每能力至少覆盖正例、近邻误触、缺前提、参数变化四类；缺输出计入分母。留验独立性不满足时报告阻塞，不以合成通过代替真实盲验。
- 公开报告仅脱敏统计、合成样例与代码；真实文件名、正文、片段、图表、评测与日志只留本机私有目录。
