# S57 交付记录：技能标准收口、私有库审校晋级与授权真实项目盲验修复

基线提交 `10bb927`。任务书 `docs/requirements/2026-12-15-s57-standards-polish-and-real-trial-taskbook.md`。本记录仅含脱敏统计与缺陷类别；真实项目原文、企业名、人员名与网盘路径不入仓，完整私有产物仅存本机私有试跑目录（`%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\`，含 `trial-accuracy-report.md`）。

## S57.1 Agent Skills 标准收口

- `skills/tenderblueprint/SKILL.md`：frontmatter 新增标准 `compatibility` 字段（`Requires Python >=3.11, tenderblueprint CLI, and Typst 0.15.1 (optional extras for BIM/CAD/solver/tables/MPP).`）；清除正文中内部迭代代号（书籍卡片调用、一句话调用、标准索引改为语义表述）。
- 语义化去迭代号：新增 `scripts/intent_entry.py` 为主入口，`s48_entry.py` 改为薄转发兼容入口（仅转发 `intent_entry.main()`）；`references/core/s48-routing-and-state.md` 重命名为 `references/core/routing-and-state.md`，同步更新 `SKILL.md`、`references/core/tool-usage.md`、脚本 `README.md`、`run_tenderblueprint.py` 说明与测试引用（`test_s48_capability.py`、`test_s48_wheel_install.py` 路径断言）。
- 大体积专业分册顶部快速索引：`building.md`（§0～§13 + B-13～B-17）、`hvac-mechanical.md`（通用 + HV-01～HV-15）、`renovation.md`（§0～§11 + R-11～R-14）均新增编号目录表，便于 Agent 按需局部读取。
- 同步：重编 wheel 并校验 `test_wheel_contains_skill_core_and_resources` 通过；`scripts/install.py --force` 同步本机 `~/.agents/skills/tenderblueprint`（新入口与新路径在位，旧路径已按清单清理）。

## S57.2 私有库审校与显式晋级工具

- 新增 `scripts/distill_review_promote.py`：`--list-pending` 只读列出本机私有蒸馏待审卡（默认 `distill-six` 或 `--workspace`），含模块名、来源数、待核参数数、风险提示，不改原文件；`--approve-ids/--reviewer/--note` 仅对显式逐条指定的 id 写独立台账 `approved-registry.json`，拒绝通配符 `*`/`all`/全部与无审人/无理由晋级；`--revoke-ids` 撤销保留痕迹。
- 合成测试 `tests/test_distill_review_promote.py` 6 例全绿：只读清单、风险提示、通配符/缺审人拒绝、单条晋级只写台账不改原卡、重复晋级不重复计数、撤销保留痕迹、CLI 通配拒绝。测试中曾暴露一处参数帮助转义缺陷（`badly formed help string`），已修复。
- 本机只读清单已生成到私有试跑目录：待审 53 张（专项编制卡 11、专项方案改写 11、s40 五组 31），待核参数 204 个、来源引用 74 条、风险提示 0；通配符审批负例被拒绝且未写台账。晋级仍为 `approved: 0`，未自动审批任何条目。

## S57.3 授权真实项目端到端盲验（全私有隔离）

只读登记招采与电气图纸两组输入（排除程序工具目录与压缩包本体、CAD 临时文件跳过计数），在私有项目工作区实跑：

- 解析覆盖：登记 341 件（PDF 189、DWG 113、XLS 12、DXF 子集在图纸索引内、XLSX 7、DOCX 5、DOC 5、JPG 8、LOG 2）；状态分布为文本层 197、不支持 132、二进制仅登记 8、混合 1、扫描无文本 3。`ingest --tables --drawings` 产出表格 1562 张（189 源）、图纸索引与 7 份 XLSX 的 44 张工作表结构；补遗候选 0、评分表映射 0（结构候选未命中评分表头，如实记录）。
- `calc` 专项：跨安全/电气/暖通/给排水/消防/结构共 14 项试跑，修正参数口径后 13 项产出 JSON+Markdown+Typst+SVG 计算书（模板体系为不通过判读：挠度超限，非崩溃）；危大判定 `category=scaffold` 通过。
- 双模式与门禁：文字型 3 页、图文型 2 页编译成功；`validate` 通过，`analyze`/`score` 以脱敏合成最小集跑通（评分区间 0–100、确定值 0），`review` 计划生成（blockers，未伪造签认），`export --draft` 双模式隔离导出成功，机器预筛双模式均 `ok`（0 error / 0 warning，`machine_prescreen_only`，不替代人工审核）。文字型排版几何因本机缺 `pdftotext -bbox` 标为 `typography_unverified`，不冒充已校准。
- MPP 探针：后端可用，首文件 716 任务/17 资源可读，但 536 条 assignment 缺 resource 致原归一化整表失败（见 S57.4 修复）；旧 `.xls`/`.doc`、`.zip/.rar/.7z` 按不支持如实登记，未解压未转换。

量化摘要已写入私有 `trial-accuracy-report.md`（仅脱敏计数与缺陷类别）。真实项目未做正式导出、逐页视觉签认与专家签认；OCR 冻结未跑，`real_ocr` 测试未运行。

## S57.4 真实脏数据缺陷修复与零泄露守卫

- 缺陷 1（型钢写法）：`engineering/materials.py:get_section` 增加常见写法归一（`phi48x3.6`/`Φ48×3.6` 等直径记号与全角乘号映射到库内 `P48.3x3.6` 系列），归一后仍精确匹配；未收录壁厚（如 3.5）显式抛错，不插值冒充标准值。回归测试 `test_section_alias_phi_notations`。
- 缺陷 2（MPP 脏行）：`interchange/mpp_adapter.py:normalize_mpp_payload` 对缺 `task_id`/`resource_id` 的 assignment 改为显式跳过并写入 `skipped_assignments`（保留 index 与原因），其余结构错误仍严格报错；真实探针重跑为 716 任务/14 正常指派/536 跳过。回归测试更新 `test_normalize_rejects_assignment_without_resource` 与新增 `test_normalize_skips_bad_assignments_keeps_good`。
- 配置契约口径（非代码缺陷，已在私有最小集按 schema 跑通）：双模式章节/页面须 `path` 字段、登记文件须裸数组或 `items`、图文 `theme` 与项目样式档分开；交付与盲验报告均已列明，后续组稿须按此口径备料。
- 零泄露：提交前脚本扫描全部 staged/unstaged diff 与新增文件（20 个改动文件、4925 行），真实公司名/项目名/网盘路径/图号关键词 0 命中。
- 测试：本批新增/相关回归全绿（`test_distill_review_promote.py`、`test_engineering_materials.py`、`test_commercial_formats.py`、`test_skill.py`、`test_s48_capability.py`、wheel 内容校验）+ `scripts/docs/check_capabilities.py` 通过后提交。真实 OCR 与 `real_ocr` 未运行；真实项目/专家签认/逐页视觉审核仍待办。
