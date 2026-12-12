# S27 综合验收报告（S22–S27，合成范围）

2026-12-13 · 本机实际运行 · 全合成数据，未读真实资料根、未联网、未写真实项目名/人员/证书/私有路径。

执行载体：`scripts/e2e/run_s27_acceptance.py`（不注册 CLI）+ `tests/test_s27_acceptance.py`（13 例）。
盲验项目为开发期未使用过的合成项目：地下室底板防渗（水泥基渗透结晶主工法 + 聚氨酯涂膜互斥分支）、
后浇带处理、交接归档；新标题、新章序（丙篇在前、甲篇在后）、新材料值与保留句，
与 S23 屋面试点、S26 组稿示例无共用。机器报告（JSON+Markdown）输出到仓库外私有目录，
本文件只登记脱敏结果计数、页数/尺寸与状态机。

## 验收矩阵（S22–S27）

状态口径：`passed` = 本批合成证据实际运行通过；`pending_human` = 需人工签认/专家复核/真实项目，
不生成假记录；既有批次结论引用 `docs/development-status.md` 已合并证据，本批只补 S27 列。

| 批次 | 状态 | 证据（文件/运行） | 未完成/限制 |
|---|---|---|---|
| S22a–e 守卫/提取/加固 | passed（既有） | `test_s22a_baseline.py`、`test_s22e_regressions.py`、`test_cleanup_guard.py`、`test_distill_structure.py` | 真实历史样本准确率未验证 |
| S23a/b 四试点与文字型 | passed（既有） | `examples/distill-roof/`、`test_s23_roof_pilot.py`、`test_s23_three_pilots.py` | 全合成；真实阈值须按项目依据 |
| S24 图册型与条件分支 | passed（既有） | `distill/album.py`、`test_s24_album.py` | 节点大样/雨季图未取得；人工逐页签认待 |
| S25a 自足内容包 | passed（既有）+ S27 复用 | `distill/package.py`、`test_s25_package.py`；S27 案例 A/B/D/E 实际调用构建/重建/撤销/回退 | 公开包不接受随包资产（fail-closed） |
| S25b 组件手册 | passed（既有） | `docs/components/` | 人工逐页视觉签认未完成 |
| S26 按标组稿 | passed（既有）+ S27 复用 | `distill/compose.py`、`test_s26_compose.py`；S27 案例 A–D 实际调用组稿/回填 | 段级语义选段、招标自动抽取 request 未实现 |
| S27 断源盲验 A–E | passed（合成） | 运行器五案例全过（下节）+ `test_s27_acceptance.py` 13 例 | 见「未完成/风险」，人工项 pending_human |
| 人工签认/专家复核/真实盲验 | pending_human | 运行器 H 项 0/3（不代签） | 逐页视觉、专家复核、真实项目盲验均未做 |

运行器汇总（`--all` 实际输出）：A passed 35/35、B passed 23/23、C passed 13/13、
D passed 9/9、E passed 70/70、H pending_human 0/3；
汇总计数 `{"passed": 5, "failed": 0, "skipped": 0, "pending_human": 1, "blocked": 0}`。
E 的分母 70 含公开示例扫描文件数 61（逐文件计入分子/分母），其余检查为 1/1 口径。

## 案例 A–E 结果（实际运行）

环境：Python 3.14.3、win32、Typst 0.15.1 (9dfd3a08)；字体为模板系统回退列表。

### A 盲验（passed 35/35）

模块工作区（4 模块 reusable）构建 `private` 私有包（18 个包文件，校验通过）后隐藏原工作区，
仅用内容包双模式组稿，源工程复制到仓库外仅 `typst compile main.typ` 编译，再编译回填页码：

- 文字型：3 页，595.28×841.89pt（A4）；图册型：8 页，960.01×540.0pt（16:9，容差内）。
- 选材仅水泥基主工法/后浇带/交接（聚氨酯互斥分支未选）；
  重复段（水泥基 b01 与交接 b01）只完整呈现一次；保留原句两模式一致。
- 参数故意只给作业区域：渗透深度、后浇带缝宽进待核，正文显式内联
  【待核：…】标记并登记受影响块与所需依据类型，不填历史旧值；旧哨兵值在
  正文/图册/PDF/内部报告均为零（D02）。
- 缺项（幕墙安装无模块）进缺口表 `no_matching_module` 且不生成空标题章节；
  指定图表缺失记 `mandatory_partial` 并在正文显式提示（D07 缺图侧）。
- 页码回填 `compiled_pdf_backfill`：REQ-SEEP 文字型第 3 页、图册第 4/7/8 页；
  缺项页码为空列表（inline 页码检查）。
- D01 否定反例对（仅「禁止/允许」之差，相似度 0.9444）判 `merge_allowed=false`；
  D11 历史 Typst 语法原样存入模块正文并转义为字面文本，PDF 中为普通文字，
  未引用任何外部 `.typ` 文件。
- D06：两段式调换章节顺序后图册页码互换先后
  （SEEP 在前时其页 4/5 在 JOINT 页 7 之前；JOINT 在前时其页 4 在 SEEP 页 6/7 之前），
  全部响应位置完整。
- 组稿前后包文件哈希不变；生成输出与包扫描私有路径/秘密哨兵零命中。

### B 断源（passed 23/23）

包复制到干净目录，原工作区、来源根哨兵目录与原库全部改名隐藏后：

- `rebuild_catalog` 仅凭干净副本重建目录与检索索引（可用模块 4）；
- 组稿来源为内容包（kind=package），选材与盲验期望一致；
- Python `open` 审计钩子记录的隐藏路径访问数为 0（访问检查非声明性）；
- 断源前后干净副本与隐藏工作区逐文件哈希不变；
- 仓外编译双模式通过：文字型 3 页、图册型 8 页（尺寸同 A）。

D03 补充（测试）：整库改名复制后重建正常；包内正文单字节同长替换后
`validate_release` 以 `hash_mismatch` 明确报错。

### C 修订冲突（passed 13/13）

补遗：材料体系由水泥基替换为聚氨酯涂膜、删除后浇带整条要求；同时两处人工修改：

- 无关段（交接检查块）仅人工修改：重跑后原样保留，两模式回写各 1 处；
- 受影响段（水泥基涂刷块）双方均变化：旧段退出交付正文，
  人工冲突句只出现在内部差异表（`internal/s27-difference.json/.md`），正文/图册为零；
- 旧水泥基做法在正文、图册与 coverage 中清零，删除的后浇带要求同步退出，
  新涂膜工法两模式呈现；差异表含 `both_changed_deleted` /
  `manual_only_preserved` / `deleted_by_addendum` / `added_by_addendum` /
  `unchanged` 分类（v1 绑定块 10 → v2 5）。
- 未受补遗影响的交接块（人工块除外）绑定文本不变。
- 仓外编译：文字型 3 页、图册型 6 页；PDF 中新工法在、旧工法与已删要求不在。

限制（如实登记）：`distill.compose` 本体无三方合并入口；本案例按任务书 5.3
规则在验收层完成「仅手改保留 / 双方变化进差异表」分类与回写，产品侧合并入口仍待实现。

### D 撤销/回退（passed 9/9）

- 构建 1.0.0 与 1.1.0 两版后，撤销水泥基模块并传入合成项目锁定清单：
  撤销报告列明受影响项目（合成ID），该模块退出 1.1.0 可用目录，包校验仍通过；
  撤销后组稿中该模块不再被选用，强制要求记缺口；
- 旧稿文件保留不变（不删原件），失效状态由撤销报告标记；
- 回退指针至 1.0.0：库级撤销清单仍生效（`applied_revocations` 含被撤销模块），
  可用目录不含它，回退版本组稿仍排除它——回退不能重新启用被撤销材料（D04）。

### E 私有隔离（passed 70/70）

公开合成包五类注入全部拒绝（`build_validation_failed`，明细码）：

| 注入 | 拒绝码 |
|---|---|
| 私有来源 ID | `public_private_source_id` |
| 绝对路径形文本 | `abs_path_forbidden` |
| 私有批注标记 | `public_private_marker` |
| 二进制资产 | `public_asset_forbidden` |
| provenance 非 synthetic | `public_provenance_not_synthetic` |

干净公开合成包基线构建与校验通过（拒绝是特定的，非全拒）；
期望 `private` 却指向公开包时组稿以 `package_kind_mismatch` fail-closed（D10）。
Git 跟踪差异（含状态清单）扫描秘密哨兵 0 命中；公开示例目录扫描 61 个文件 0 命中；
生成输出扫描 0 命中。注入副本只存在于运行器工作区，未进入报告与仓库。

### H 人工项（pending_human 0/3）

逐页视觉签认、专家技术复核、真实项目盲验三项如实单列 `pending_human`，
运行器不生成任何签认记录；上文全部 passed 均指合成/机器可判定范围。

## D01–D12 覆盖

| 编号 | 状态 | 证据 |
|---|---|---|
| D01 重复/否定 | passed（S27+A/测试） | 案例 A 重复段一次、否定对不合并；既有 `test_distill_modules.py`/`test_s23_three_pilots.py` |
| D02 旧值不入正文 | passed（S27） | 案例 A 待核内联 + 旧哨兵清零；`test_d02_*` |
| D03 改名/离线/内容变更 | passed（S27+B/测试） | 案例 B 改名隐藏重建+审计；同长改文 `hash_mismatch`；既有 `test_s25_package.py` |
| D04 撤销/回退隔离 | passed（S27+D） | 案例 D；既有 `test_s25_package.py` |
| D05 来源删除强制失效 | passed（既有引用） | `test_s20_acceptance.py`/`test_s22a_baseline.py`，S27 不重复实现 |
| D06 章节调换页码 | passed（S27+A/测试） | 案例 A `d06_*` 实测页码互换；既有 `test_s26_compose.py` |
| D07 缺图/字体/超长定位 | passed（缺图侧 S27） | 案例 A 缺图 `mandatory_partial`；整页工程图可读性归人工视觉项（pending） |
| D08 残留清零 | passed（文本侧）/ pending（图片文字） | 案例 A/E 文本、元数据与报告扫描为零；图片文字/水印核实未覆盖（盲验语料无随包图片） |
| D09 失败保留手工文件 | passed（S27 测试） | `test_d09_*`：组稿冲突失败与构包失败均保留手工文件、上次 coverage 与旧发布版 |
| D10 公开样例不填充 | passed（S27+E） | `kind_mismatch_fail_closed`；既有 `test_s26_compose.py` |
| D11 语法当文本 | passed（S27） | 案例 A 转义与 PDF 字面文本；`test_d11_*` |
| D12 同段修订/补遗删除 | passed（S27+C） | 案例 C 差异表三类并存、冲突旧段退出正文 |

## 实际运行记录（原始结果）

```text
uv run --all-extras pytest -o addopts="" tests/test_s27_acceptance.py -q
→ 13 passed

uv run python scripts/e2e/run_s27_acceptance.py --all --out <仓库外私有目录>
→ A passed 35/35 / B passed 23/23 / C passed 13/13 / D passed 9/9 / E passed 70/70
→ H pending_human 0/3；汇总 passed 5、failed 0、skipped 0、pending_human 1、blocked 0

uv run --all-extras pytest -o addopts="" -q
→ 1194 passed, 13 skipped in 335.47s（exit 0；基线 1181 passed, 13 skipped，本批 +13）

uv run python scripts/docs/check_capabilities.py
→ PASS（19 命令，exit 0）

uv run python scripts/ci/check_licenses.py
→ OK: 全部包均在已知许可白名单中（110 包，exit 0）
```

可选 wheel 仓外冒烟（已做）：离线构建 wheel（928722 bytes，
sha256 `c4036490…14a4c5`），全新仓外 venv 离线安装（7 包，exit 0），
`doctor --json` exit 0（status=warn，仅可选 extras 未装），
包内 schemas/templates 可定位。未做可选 extras 全量安装与双模式仓外构建复跑，
记为限制而非通过项。

## 真实/合成边界

- 全部证据为合成盲验语料与合成注入反例；无真实历史标书、真实招标文件、
  真实图纸/清单参与。合成通过只证明管线与门禁行为，不证明真实语料蒸馏质量。
- 真实私有包建库、真实阈值/规范依据、人工技术复核、逐页视觉签认均未做，
  分别归 S27 之后的真实资料批次与 H 项 pending。

## 未完成/风险

1. H 项三件人工工作（逐页视觉签认、工程专家工法复核、真实项目盲验）未做，
   不得以本报告替代。
2. compose 产品侧无三方合并入口：案例 C 的保留/冲突分类为验收层演示，
   后续若在产品内实现须另补合并 API 与回归测试。
3. D08 图片文字/水印、D07 图册整页工程图遮挡与裁切需人工视觉复核；
   盲验语料不含随包图片，公开包 v1 亦拒绝二进制资产。
4. 字体为系统回退列表，页数随字体环境变化（本次文字型 3 页）；
   正式工程仍须逐页复核分页与标题孤行。
5. 段级语义选段、招标文件自动抽取 request、多章共用同一要求的页码并集
   等 S26 已登记缺口不在本批关闭范围。
6. 本批未改任何既有实现与既有断言；未发现需要最小修复的缺陷
   （运行器与测试三处自伤断言在验收层修正，未触碰 `src/`）。

## 交付文件

- `scripts/e2e/run_s27_acceptance.py` — A–E 运行器（不注册 CLI）
- `tests/test_s27_acceptance.py` — 13 例合成自动断言（D01/D02/D03/D06/D09/D11/D12 + A–E）
- `docs/s27-acceptance.md` — 本报告
