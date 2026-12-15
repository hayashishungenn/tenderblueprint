# 2026-12-15 S57 技能标准收口、短板攻坚与授权真实项目端到端盲验任务书

基线提交：`10bb927`。

## 一、建设目标

针对前期全仓审查与标准核查暴露的剩余 3 处 Agent Skills 规范细节和 4 项实战准确度短板，分四步完成收口并通过本机授权真实项目做端到端盲验（全产物严格隔离在本机私有目录，绝不入仓）：

1. **S57.1 Agent Skills 规范收口**：补齐 `compatibility` frontmatter、去内部迭代编号命名、为 3 份大体积专业工艺分册增加顶部快速目录索引。
2. **S57.2 私有库人工审校与晋级工具（解决 `approved: 0` 短板）**：提供可复跑的本机私有库审校与显式人工晋级工具（严禁自动审批），产出高频模块待审清单。
3. **S57.3 授权真实项目端到端盲验试跑（全私有隔离）**：由操作者在运行期通过参数指定本机只读真实招采目录，在 `%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\` 独立工作区跑通「只读索引 → 表格/清单/图纸/进度解析 → 要求与评分抽取 → `calc` 专项验算与 SVG/Typst 计算书 → A4 + 16:9 双模式 DRAFT PDF → `validate`/`analyze`/`score`/`review`/`anonymity`/`defects`/`export --draft`」，量化统计真实脏数据下的解析准确度与暴露出的代码缺陷。
4. **S57.4 真实脏数据缺陷修复、脱敏合成回归与零泄露守卫**：把实测中发现的所有通用解析/编码/边界缺陷修复进 `src/tenderblueprint/`，补齐脱敏合成回归单测，执行全仓敏感词零泄露检查后提交。

---

## 二、严守隐私与安全红线（不可违背）

1. **原项目目录绝对只读**：严禁修改、重命名、删除或向真实项目目录写入任何文件。
2. **严禁真实信息入仓**：真实项目名称、企业名称、人员姓名、本地网盘路径、招标原文摘录、真实图纸/清单数据**一律禁止**进入 Git 仓库的任何文件（含代码、注释、测试、任务书、交付记录与 commit message）。
3. **私有产物集中隔离**：所有真实项目的解析索引、中间产物、计算书、DRAFT PDF、盲验报告均仅保存在 `%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\`。
4. **严禁自动审批与正式导出**：私有库晋级必须显式传 `--approve-ids` 与 `--reviewer`（禁止一键全自动晋级）；真实项目试跑只允许 `--draft` 隔离草稿，不得伪造专家签认或正式交付。

---

## 三、分项实施清单

### S57.1 Agent Skills 标准最后 3 处收口
1. `skills/tenderblueprint/SKILL.md`：
   - frontmatter 新增标准 `compatibility` 字段：`Requires Python >=3.11, tenderblueprint CLI, and Typst 0.15.1 (optional extras for BIM/CAD/solver/tables/MPP).`
   - 清除正文中「S31」「S44」「S48」等仓内内部迭代代号，改用清晰语义表述（如「一句话意图解析与路由」「书籍卡片调用」「标准索引」）。
2. 语义化去迭代号重命名（保持向后兼容）：
   - 新增 `skills/tenderblueprint/scripts/intent_entry.py` 作为主入口，保留 `s48_entry.py` 为薄转发兼容入口（调用 `intent_entry.main()`），避免破坏既有脚本/测试引用；
   - 将 `skills/tenderblueprint/references/core/s48-routing-and-state.md` 重命名为 `skills/tenderblueprint/references/core/routing-and-state.md`，同步更新 `SKILL.md`、`skill/intent.py`、`references/core/tool-usage.md`、`scripts/README.md` 与全部测试引用。
3. 大体积专业分册顶部快速索引：
   - 为 `references/disciplines/building.md`（72 KB）、`hvac-mechanical.md`（77 KB）、`renovation.md`（54 KB）顶部增加带工作包编号与章节标题的快速目录表（便于 Agent 按需局部 `StartLine/EndLine` 精准读取，减少上下文消耗）。
4. 同步重编 wheel 校验与本机 `~/.agents/skills/tenderblueprint` 更新（`scripts/install.py --force`）。

### S57.2 私有库高频模块审校与显式晋级工具
1. 新增 `scripts/distill_review_promote.py`（纯本机只读审校 + 显式人工晋级）：
   - `--list-pending`：读取本机私有蒸馏目录（默认 `%LOCALAPPDATA%\TenderBlueprint\distill-six` 或 `--workspace`），按专业/国标分类输出待审草稿清单（含模块名、来源数量、待核参数数、是否含风险提示），不改动原文件；
   - `--approve-ids <id1,id2,...> --reviewer <name> --note <reason>`：仅对人工显式指定的草稿 ID 写入审核记录与时间戳，输出独立审核台账（`approved-registry.json`），默认拒绝无 `--reviewer` 或通配符 `*` 全量自动审批；
   - 配套合成单元测试 `tests/test_distill_review_promote.py`（验证只读清单、拒绝通配符自动审批、显式单条人工晋级与撤销）。

### S57.3 授权真实项目端到端盲验试跑（全私有隔离）
由操作者传入本机只读招采目录（自动排除任何程序虚拟环境/`tools` 目录），在 `%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\` 执行完整端到端实战测试：
1. **多格式真实解析实测**：
   - 仅选取真实招采文件（招标文件、技术规范书、补遗/答疑、工程量清单 XLSX/XLS、施工图纸 DWG/PDF、进度计划 MPP 等，排除非招采工具目录）拷贝或只读登记至私有试跑工作区；
   - 实跑 `ingest`（含 `--tables`、`--drawings`）、`ingest/sheets.py`（XLSX 公式与表头）、`interchange/mpp_adapter.py`（如有 MPP 且环境支持则实测只读解析，否则记录真实阻塞原因）、`requirements/addendum_extract.py`（补遗候选识别）与 `requirements/scoring_table.py`（评分表列角色映射）；
   - 统计每类格式的成功数、扫描件/无文本层数、旧 `.doc`/`.xls`/`.rar`/`.7z` 不支持数、真实异常数与具体失败堆栈。
2. **基于真实项目专业特征实跑 `tenderblueprint calc` 专项计算**：
   - 从真实招采技术文件中提取脱敏后的关键工程规模/专业特征，针对该项目涉及的真实专业（例如工业研发车间/机电/电气/暖通/给排水/消防/脚手架/临电/临水/危大判定等）实跑至少 **10 个** `tenderblueprint calc` 计算器，导出 JSON + Markdown + Typst 计算书 + SVG 力学简图到私有工作区。
3. **双模式成稿与全门禁试跑**：
   - 将抽取的招标要求/评分结构与生成的计算书嵌入 A4 文字型与 16:9 图文型双模式草稿，跑通 `build`（双模式 PDF）、`validate`、`analyze`、`score`、`review`、`anonymity`、机器视觉预筛 `defects` 与 `export --draft`；
   - 在私有工作区生成 `%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\trial-accuracy-report.md`，客观量化记录：
     - 读标与表格/补遗/图纸/MPP 真实解析准确率与具体漏检/误检案例；
     - 10+ 项专项计算书与 SVG 简图编译效果；
     - 双模式 PDF 页数、字体/行距几何校准、暗标排查与机器预筛结果；
     - 真实脏数据暴露出的代码短板清单。

### S57.4 真实脏数据缺陷修复与零泄露守卫
1. 对 S57.3 真实项目实测中暴露出的任何通用代码缺陷（如 PDF/DOCX/XLSX/表格/补遗/排版/计算书嵌入中的真实崩溃、编码异常、误判或边界缺口），在 `src/tenderblueprint/` 中完成确定性修复，并编写**完全脱敏的合成回归单测**覆盖复现路径。
2. 全仓零泄露核查：提交前对 `git diff` 与所有新增/修改文件扫描敏感关键词，确认真实项目名、企业名、网盘路径、招标原文 **0 命中**。
3. 交付记录写入脱敏版 `docs/audit/2026-12-15-s57-polish-and-real-trial-delivery.md`（仅含脱敏统计指标、修复缺陷清单、测试计数与私有报告保存位置说明），跑通全部相关测试与 `scripts/docs/check_capabilities.py` 后提交。
