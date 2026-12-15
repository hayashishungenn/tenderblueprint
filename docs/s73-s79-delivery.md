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

- 顺序：A 先行、B 随后；每路合入后跑受影响测试与合入树全量非 OCR 回归，核对 `origin/main` 祖先关系，再复核推送。
- 整合 Bundle 指向 `out/仓颉蒸馏/integrated`；同义能力按任务合并，保留多来源与稳定 `capability_id`，建立 `also_read`、术语别名、反例与冲突表，对照原 42 类逐类列缺口。旧 323 张候选仅作比较，不重复计数。每个 active 能力恰好一个去向。
- 首批四任务（屋面防水、脚手架、暖通调试、进度资源）按可得证据如实报告；留验独立性不满足时明确报告阻塞，不以合成通过代替真实盲验。
- 编译入口默认合计不超过 8；仅在私有隔离目录试装。主 Skill 只提交通用路由与无库降级说明，不写真实来源路径或正文。

## 断点

- main 共享层与合成验收：完成。`tests/test_cangjie_common.py` 6 例、整合层 `tests/test_cangjie_integrate.py` 2 例全过；主 Skill 已接入仓颉 Bundle 路由名称（`SKILL.md` 路由行与 `book-cards.md` §仓颉 Bundle），仓外 wheel 1,482,524 字节安装后 `doctor` 与共享 API 调用通过。已提交推送至 main（e819297、d5c6354、3cd8ce4）。
- A 路私有批次：工作树已落盘 `cj_history_inventory/extract/bundle`、`scripts/cj_history_run.py`、`tests/test_cj_history.py`、`docs/s73-cj-history.md`（未提交）。main 只读核对接口入口存在，未读私有正文、未代跑私有批次。待 A 路提交交接包（含 `sources.jsonl`、`coverage.jsonl`、`manifest.json`、Bundle 与 evidence）后合入。
- B 路私有批次：工作树已落盘 `cj_books`、`cj_books_bundle`、`scripts/cj_books_run.py`、`tests/test_cj_books.py`（未提交）。待 B 路交接后按 A、B 顺序合入，留验 16 页跳过、隔离 2,257 页不进有效能力在合入校验中复核。
- 整合编译与最终验收：`cangjie_integrate.integration_preview` 已备好（两路校验通过后生成 42 类对账、首批四任务状态、合并候选与冲突表）。A/B 合入后执行整合编译（`--purpose workflow --output auto --yes`，入口 ≤8）、`validate_skill_pack.py`、触发与输出评测，以及受影响测试与全量非 OCR 回归；失败退回改卡或降级，缺输出计入分母。
