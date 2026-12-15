# S73–S79 仓颉工程 Markdown 蒸馏交付（main 整合）

任务书：`docs/requirements/2026-12-15-s73-s79-cangjie-markdown-taskbook.md`。仓颉版本固定 2.5.0。语料根与私有输出根均以主工作树 `D:\tenderblueprint` 为准，两根均被 Git 忽略（`.gitignore: out/`），子工作树经绝对路径只读访问，不复制语料。真实文件名、正文、片段、图表、含真实数据的评测与日志只在本机私有目录，不进 Git、不向模型或外部回传；本文件只记脱敏统计、结构与合成样例结论。

## 共享层（main 独占，已实跑）

- 模块：`src/tenderblueprint/distill/cangjie_common.py`。提供两根忽略核验与脱敏计数、稳定 `source_id`、Bundle schema 校验（仓颉 2.5.0 原版 schema，本地注册 `$id` 不联网）、六段卡与晋级门附加校验、evidence 逐行校验（`capability_id`、`source_id`、`source_sha256`、`locator` 行号范围，书籍另含物理页）、确定性任务路由、四类触发与输出评测 suite 生成，以及 `cangjie.py compile`、`validate_skill_pack.py`、`run_trigger_evals.py prepare`、`run_output_evals.py prepare` 的原版脚本包装。
- 测试：`tests/test_cangjie_common.py` 6 例全过。覆盖稳定 ID 路径敏感、evidence 行校验、晋级门与三重验证口径、脱敏计数扫描、合成 Bundle 交接校验与路由、原版 compile（`--purpose workflow --output auto --yes`）与触发/输出评测 `prepare`。合成 Bundle 含两张六段卡、`destinations.json` 恰好一个去向与 `book/overview.md`、`book/glossary.md`，编译后路由入口 `SKILL.md` 无断链。
- 约束：项目核心依赖未新增 PyYAML。`verified.yaml` 加载优先本机 PyYAML，缺失时经 `uv run --no-project --with pyyaml --with jsonschema` 临时环境读取，与任务书既定命令一致。原生 `cangjie.py doctor` 在本机为 PASS（Python 3.14.3，`tiktoken` 为可选缺失项）。

## A 路：施工参考（s73-cj-history）

状态：首批实跑完成，待本支提交后由 main 合入。A 组脱敏统计为施工参考 1,787 份处理完毕，可用正文 1,739 份、纯图 46 份、排除 2 份；完全重复 65 份只提炼规范件并保留出处。五路候选 39,530 条，其中结构类能力卡 9 个验证通过，已用仓颉 2.5.0 原生 compile 编译成功；其余按同专题合并与待核分流，无文本模型语义支持的候选进 needs-review，未冒充通过。私有输出位于主工作树 `out/仓颉蒸馏/history`，断点 `PIPELINE_STATE.md` 已落盘，压力测试与交接文档补齐后提交本支。main 合入时以共享校验复核清册数字、Bundle 与 evidence，并跑本路合成测试，数字不一致退回改卡或降级，不直接采信自报数。独占交付为 `distill/cj_history*`、`scripts/cj_history*`、`tests/test_cj_history*` 与 `docs/s73-cj-history.md`。

## B 路：工程书籍（s74-cj-books）

状态：已提交 a2d37ee 并推送至 origin/s74-cj-books，等待按 A→B 顺序合入（A 支尚未提交，主树先验收后合并）。B 组脱敏结论为 42 册与 18,822 页对账差值 0、每册 pdf-page 连续 42/42；留验 16 页与隔离 2,257 页按册 stem 与物理页重映射后排除。五路候选 214,675 条（framework 97,180、principle 68,755、case 28,138、counter 13,552、glossary 7,050）；三重验证 verified 0 条、reference 48,740 条、needs_review 165,935 条，Bundle 以空结果交付，不编造可用卡。b2-proof 修订 5,959 条与待核 20,717 条命中 835/897 且全待核不采信。合成 Bundle 经仓颉 2.5.0 原生编译验证通过；`cj_books` 8 例与 `cj_books_run` 2 例及受影响回归通过（main 在 B 工作树只读复跑 10 例全过）。私有批次 b-books-001 已落 `out/仓颉蒸馏/books`，含 manifest、sources、coverage、candidates、verified、evidence、needs-review、overview、PIPELINE_STATE、GLOSSARY 与 .cangjie Bundle。四任务语义验证需本地授权核验，信号层不冒充通过；逐页视觉与专家签认待办。main 独立扫描对账为施工参考 1,787 份、书籍 42 册、pdf-page 标记 18,822，与两路自报一致。

## 整合与验收

- 顺序：A 先行、B 随后（8e14881、a2d37ee 加空 Bundle 增量 824cafe），每路合入后跑受影响测试；main 独立复核清册数字与交接结构后生成整合预览，未跳序、未代写任一支文件。
- 整合预览结果（脱敏）：ready 为真；history 为 validated，books 为 validated_empty。42 类对账为 history_only 5 类、joint_support 0 类、book_only 0 类、gap 37 类。首批四任务中屋面防水、暖通调试、进度资源有 active 能力支持，脚手架 missing，已列缺口，不以关键词模板伪造覆盖。语义合并候选分组 0 组（无同义重叠达阈值），冲突表 5 条为单来源并列待核，保留双方适用范围，项目要求与有效补遗优先。
- 整合私有输出指向 `out/仓颉蒸馏/integrated`；预览写入 `preview.json`（仅结构与脱敏统计，不含私有正文）。每个 active 能力恰好一个去向由 Bundle 校验保证。旧 323 张候选仅作比较，不重复计数。
- 编译入口默认合计不超过 8；仅在私有隔离目录试装。主 Skill 只提交通用路由与无库降级说明，不写真实来源路径或正文。A 路 9 卡已由本路原生 compile 验证通过（0 错误 0 警告）；B 路空数组按仓颉 schema minItems 拒绝原生 compile，整合层以空结果口径交付，待有 verified 能力后再实编。DIGEST 与回退步骤见 `out/仓颉蒸馏/integrated`（私有目录，不入 Git）。

## S80–S84 整改增量（2026-12-15）

- 任务书：`docs/requirements/2026-12-15-s80-s84-remediation-taskbook.md`，本地提交（0eacd0d，未推送），全程 Windows、pwsh7、UTF-8、低负载，不触发 CI。
- S83 共享层（main 独占）已完成（c142277）：`validate_handoff` 分级为结构通过与实际通过，实际通过要求每个 active 能力都有 `review_status=verified` 证据按 capability_id 关联；pending 不计覆盖；未知 capability_id 记错配；空包实际通过指结构合法且声明为空结果。整合预览在结构通过时仍生成 42 类对账，`ready` 只认实际通过。缺 PyYAML 时子进程显式 UTF-8（`-X utf8` 与环境变量），默认与带依赖环境回归均通过。当前私有复核结果为结构预览保留数字（42 类对账不变、脚手架仍 missing），实际通过因 history 9 卡 evidence 全为 pending 被正确拦截（`evidence_unlinked_active`），books 空包 validated_empty。
- S81 已合入（a0a3138，合并 21fef27）：V1 行末恒真已修（以记录行数为上限，900–999 越界拦截）、来源错配与前提/禁用重叠拦截、9 卡改结构提示并分开 pending 计数。测试在 A 工作树 8 过 1 跳过，合入树复跑共享与整合测试全过。
- S82 已合入（a927f6f，合并 a0dd6d0）：walkthrough 总开关封堵、逐候选演练绑定、册 ID 加物理页加块序加原文匹配定位。B 工作树复跑 11 例全过，合入树复跑共享与整合测试全过。
- S80 已增量摘录合入（源 79b2909，摘录提交 40f282f）：检查点按 (source_id, sha256, locator 摘要) 核对、先持久化卡与证据再原子发布 manifest、校验后才标已发布、删除总量裁剪；登记行补 rel_sha，旧行碰撞单列。s66-history 全分支与 main 基线分叉（fa6bb03），全量合入会带进 40 个无关文件，故仅摘录任务书指定四文件（history_batch、history_extract、scripts/history_batch、test_history_batch），冲突仅 history_batch 三块，手工合并后导入与 21 例测试全过。原分支与工作树保留不清理。
- 离线模型缺口（S81 续蒸馏阻塞）：本机 Ollama 服务不可达（11434 未监听），逐项语义演练无法执行。结构断点与私有版本保留，待离线文本模型就绪后从同一断点按屋面防水、脚手架、暖通调试、进度资源四类续跑，每能力绑定来源 ID 与哈希与定位及 V1/V2/V3 逐项记录，缺证据降级。S82 同理，书籍语义验证仍待本地授权核验。
- 未完成项：S81 续蒸馏语义验证与实编、S82 语义蒸馏填脚手架缺口、两路私有版本独立复核、整合实编与触发/输出评测、仓外调用、全量非 OCR 回归、AGENTS 与开发进度更新、逐页视觉与专家签认。结构预览数字不冒充实际通过。
- 续蒸馏断点复核（2026-12-15 本机）：两路断点完整：history 为 sources 1787、candidates 39530、evidence 9 条（全 pending）、9 卡、无 drills；books 为 sources 42、coverage 18822、candidates 与 verified 214675、evidence 48740（全 pending）、drills 659 条（脚手架 345、屋面防水 215、进度资源 57、暖通调试 42）。口径纠正：此前「659 条演练全部关联 verified 候选、待逐条复核」表述混淆演练记录与有效证据。659 条 drills 仅为一种模板生成的预期/实际字段记录（新输入、预期、实际、增益、基线），字段齐全不等于已逐条核验通过，更不等于 verified 证据；verified.jsonl 的 214675 行是三重验证分流记录而非全部通过。有效证据仅认 evidence.jsonl 中 `review_status=verified` 且按 capability_id 关联 active 能力的行，现两路均为 0 条 verified（全 pending），故整合实际通过仍为假。撤销「演练齐全待复核即可升 verified」的旧结论，须逐条核验原文定位、执行结果与增益对照后方可置 verified。
- 运行时解阻（2026-12-15 本机）：Qwen3.5-9B-Q4_K_M.gguf 实际 SHA-256 与 fetch.py 预期一致（`03b74727…e8`，未执行下载脚本）；Ollama 桌面应用本体不可定位，改用其 lib 内置 llama-server 并经 `GGML_BACKEND_PATH` 指向 cuda_v12 后端与 PATH 前置，`--list-devices` 确认 RTX 5070 Ti Laptop GPU 可见，`-ngl 99 -np 1 -c 4096 -t 2` 隔离实例在 `127.0.0.1:11439` 隐藏启动，显存空闲由 7289 MiB 降至 2156 MiB 确认 GPU 实际加载，CPU 回落实例已释放。探针以 `enable_thinking=false`、`max_tokens=256`、JSON 格式返回 `{"status":"ready","answer":42}`，状态已写 `out/仓颉蒸馏/runtime-status.json`（时间、ready、base_url、model、api、gpu、并发 1）。仅 A 先试，B 等 A 释放，不下载、不 OCR、不外传。
- junction 与 S66 收尾：`test_shared_uninstall_dangling_junction_only_unlinks` 真因为测试假设错误（悬空 junction 的 `exists()` 为假），产品代码无缺陷；已改用 `lexists` 保留全部断言，junction 两例由跳过转为通过。S66 子进程超时隔离（8e2a342）已合入并补 `run_batch(extract_timeout_seconds=120.0)` 形参、顶层慢替身（已删除生产环境变量开关）与签名断言；另补隔离合成正例真实执行 `run_batch`（最小 DOCX 施组章节），断言 `extracted>=1`、有卡、`validate_ok` 且无全批误判（5f01d03）。
- A/B 增量合入（2026-12-15）：A 7203f70 与 bab0b3a 已合入（四主题离线挑选、逐项复核降级、四类口径分离，A 组 10 过 1 跳过）；B abac79d、b6b9e70 与 8d152ea 已合入（模板指纹降级、端点拼接、四段分离评审与自填自评拦截）。B 新报四段分离三主题均为 needs_review（屋面与进度 judge match=no，暖通 match=yes 但预期与实际文本不一致仍降级），与代码口径一致。
- 脚手架 12 条独立抽查（未通过）：`live-scaffold.jsonl` 12 行仅含 capability_id、topic、verdict、reasons 汇总键，无 expected、observed、reviewer、reviewed_at、source_support 逐项字段，关联 drills 命中 0 条。故「12/12 confirmed」仅为前轮单调用汇总结论，未证明预期与实际分离产出、基线可复演与原文定位齐备，不得计入 verified 证据或正式包。须按四段分离口径（plan/exec/base/judge 分调用）对 12 条补逐项记录并复核后判定；在此之前脚手架维持缺口待验。GPU 按最新调度保留至 A 复测与 V3 基线补齐、两路本次续测均完成后再释放。
- A 组 GPU 试点（2026-12-15，本地提交 7203f70 与 bab0b3a 已合入）：四条离线挑选候选在 11439/CUDA 实例上串行复核，`a-pilot-reviews.json` 四主题各一条均含 source_id、locator、V1、V2_model、V3 与基线对照字段，decision 为 verified_baseline_pass，与模型决策一致。释放标识 `a-pilot-20261215-gpu-done` 已落 history 私有目录。触发评测以落盘文件为准：`a-trigger-retest.json` 四主题×四类共 16 格 pass=true（would_trigger 真 4、假 12，符合正例触发、其余不触发的预期），release 记录 16/16，与 A 组口头首轮「按安全分类未做路由判据」为修正前后两轮结果，不以口头表述覆盖落盘记录。剩余缺口：16 项通过限路由口径，V3 独立基线未补前仍待验，扩批前须保持四类触发与逐项证据；GPU 在 B 续测完成前保留。
- A 组离线复演降级说明对账（与落盘冲突，登记待验）：A 组新报称前四条因首轮提示预置计数、无同章逐项对照、无独立基线，且屋面条首行实为地下防水、进度条实为整本技术标首页，已全部降级 needs_review，原始输出保留在 `a-pilot-model-raw.json` 与 `a-pilot-reviews.json`。但 main 复读落盘 `a-pilot-reviews.json`（18:56）四条 decision 仍为 verified_baseline_pass、gaps 为 0，trigger 16 格 pass=true，与降级口径不一致。此为真实冲突：离线说明的降级尚未写入落盘 reviews，或 reviews 对应 GPU 串行轮而非离线复演轮的另一批记录。main 不以口头降级覆盖落盘，也不以落盘通过覆盖口头质疑；四条暂按「证据不足、待验」处理，待 A 组将降级结论落盘（更新 reviews 的 decision 与 downgrade_reason 并保留原始输出）后再判。路由口径分离（正例触发、近邻索要真实数值不触发、缺前提停待核、套用旧参数不触发）已写入代码验收标准，未放宽。GPU 继续保留至 B 续测与本冲突落盘对齐后再释放。
- A/B 续测对齐与 GPU 释放（2026-12-15）：A 基线三段分离（无卡基线、带卡实际、匿名盲判）四主题均判带卡胜出，本地机械核验行号定位齐备、数值编造 0、缺口列示齐备（脚手架带卡缺口词未显式命中已单列，行号与零编造硬门满足），四条由正式证据待审更新为 verified_baseline_pass，16 项路由仅作路由状态未自动升级，结果落盘 `a-baseline-final.json`、`a-baseline-blind.json` 与更新后的 reviews，释放状态为 baseline-blind-done。B 四段分离三主题（屋面、暖通、进度）均为 needs_review，脚手架前轮 12 条维持汇总结论降级，释放标识 `b-pilot-release.json` 实际落于蒸馏根目录（18:55:19，released=true、scaffold 12 项口径以该文件为准）。两路均已完成本轮续测，main 已释放自启 llama-server 实例（PID 56088 停止，显存空闲恢复至 9086 MiB），结果以各路落盘为准；扩批仍逐条保留 V1 定位与基线证据，缺证降级。

## 断点

- main 共享层与合成验收：完成。`tests/test_cangjie_common.py` 6 例、整合层 `tests/test_cangjie_integrate.py` 2 例全过；主 Skill 已接入仓颉 Bundle 路由名称（`SKILL.md` 路由行与 `book-cards.md` §仓颉 Bundle），仓外 wheel 1,482,524 字节安装后 `doctor` 与共享 API 调用通过。已提交推送至 main。
- A 路（8e14881）：已合入。1,787 份全量实跑（ok 1,739、纯图 46、排除 2，重复 65 只提规范件）；候选 39,530 条，结构类 9 卡验证通过并经原生 compile（0 错误 0 警告），语义改写类 8 条进 needs-review 未冒充通过（本机无文本模型）。回归 6 过 1 跳过（隔离环境 7 过）；geometry 5 例缺 shapely 与 install 1 例 junction 为存量环境失败。人工待核为语义候选文本模型演练与逐页签认，留验独立性不满足独立盲验。
- B 路（a2d37ee 加 824cafe）：已合入。42 册与 18,822 页对账差值 0、每册 pdf-page 连续 42/42；留验 16 与隔离 2,257 已排除。候选 214,675 条，三重验证 verified 0、reference 48,740、needs_review 165,935，空 Bundle 交付不编造。b2-proof 修订 5,959 与待核 20,717 命中 835/897 且全待核不采信。四任务语义验证需本地授权核验，信号层不冒充；逐页视觉与专家签认待办。
- 书籍为何零能力（核查结论，2026-12-15）：根因在判定口径而非语料缺失。`cj_books.verify_candidate` 规定 V2（可执行性）为真须同时有结构完整定位与调用方显式传入的 `walkthrough_ok` 纸面演练标记；真实批次驱动 `scripts/cj_books_run.py` 默认不传该标记（仅 `--walkthrough-ok` 合成开关），本机亦无已授权文本模型做语义演练，故 framework/principle 候选结构完整时也只落 needs_review，case/term/counter 因「仅作支持材料」落 reference，verified 恒为 0。合成测试以 `walkthrough_ok=True` 可得 verified，证明流水线本身可通，无 verified 是未做语义演练的如实结果。对照 A 路：其 V2 认可确定性结构动作（标题层级、表格结构、行号定位、重复识别）为可执行，故得 9 张结构类 verified；语义改写类 8 条同样进 needs_review。两路口径差异在于 B 路未给确定性结构动作开 V2 口，本质仍是缺文本模型语义核验，信号命中不得冒充通过。未完成项：本地离线授权文本模型或人工逐条核验四任务（屋面防水、脚手架、暖通调试、进度资源）原文并做纸面走查后，方可对候选逐条置 walkthrough 并重跑三重验证与 Bundle 构建；在此之前书籍路保持空 Bundle，脚手架任务缺口与 37 类 gap 不变；逐页视觉审核、专家签认、独立盲验均未做。
- 整合验收：预览 ready（A validated、B validated_empty）。42 类中 history_only 5、gap 37；首批四任务脚手架 missing。受影响测试（cj_history、cj_books、cj_books_run、共享、整合共 25 例含 1 跳过）全过。整合编译以 A 路 9 卡原生 compile 为准（复合 Bundle 含 B 空数组时按 minItems 拒绝，以空结果口径交付）。全量非 OCR 回归待合入树后执行；失败退回改卡或降级，缺输出计入分母。
