# S56 交付记录：技能文件结构分层与代码加固

基线提交 `a39b969`。任务书 `docs/requirements/2026-12-15-skill-structure-and-code-audit-taskbook.md`。

## S56.1 统一内置脚本运行时（P0/P1）

- 新增 `skills/tenderblueprint/scripts/_runtime.py`：统一 `configure_stdio_utf8()`（`encoding="utf-8", errors="replace"`）、`resolve_runtime()`、`ensure_package_importable()`、`emit_runtime_error()`。定位顺序为 `TENDERBLUEPRINT_BIN` → PATH `tenderblueprint` → 当前已安装包 → uv tool `site-packages` → `TENDERBLUEPRINT_SRC`；彻底移除 `Path.cwd() / "src"` 探测，消除不可信投标目录的 CWD 代码劫持。运行时缺失统一输出结构化 JSON（`runtime_not_found`，含安装指引）并以退出码 2 结束。
- `run_tenderblueprint.py` 复用 `_runtime.py`，捕获 `subprocess.run` 的 `OSError` 后输出清晰错误与退出码 2；`s48_entry.py` 复用 `_runtime.py`，修复 `uv tool install` 下必败；`reflib.py` 移除模块顶层 `_ensure_runtime()` 与 `SystemExit(3)`，延迟至 `main()` 且在 UTF-8 配置之后执行，运行时缺失返回 2。
- `scripts/README.md` 补齐 `_runtime.py`/`s48_entry.py` 说明，改用 `<已安装Skill目录>/scripts/...` 写法；源码树内残留 `__pycache__` 已删除（`.gitignore` 已忽略 `__pycache__/`，本地运行再生成不入库，提交前已清理）。

## S56.2 安装器与资源定位加固（P1/P2）

- `scripts/install.py`：入口统一配置 UTF-8 `stdout`/`stderr`；`--force` 升级前读取旧 `.tenderblueprint-install.json`，旧清单有、新清单已移除的残留文件哈希一致者备份后删除、被改者保留并在 stderr 与报告 `prune_keep` 中提示（reason=`modified`），符号链接/非普通文件/路径逃逸一律保留并报告原因，清理计划同时出现在 dry-run 与正式报告（`prune_delete`/`prune_keep`），失败回滚时用备份恢复已删残留；`uninstall` 与升级清理共用向上递归空目录回收（深度从深到浅逐层尝试至 `target` 不含自身），分层子目录删空后不留空壳。
- `src/tenderblueprint/resources.py`：新增 `_frontmatter_version()`，仅在 `SKILL.md` 开头 `--- ... ---` frontmatter 区块内解析 `version:`，正文代码块同名字段不再误匹配；无 frontmatter 时按缺少版本字段显式报错。
- `src/tenderblueprint/skill/capability.py`：`locate_resources()` 经 `_skill_version_status()` 显式暴露 Skill 版本、运行时版本与 `consistent` 状态，版本漂移时 `probe_capabilities()` 将 `skill_version_mismatch` 列入 `missing_resources`，不再静默忽略。
- `src/tenderblueprint/skill/drills.py`：新增 `_detect_repo_root()`，先校验 `pyproject.toml` 与 `skills/tenderblueprint/SKILL.md` 存在性才认定源码仓；仓外 wheel 环境 `REPO_ROOT=None`，全新安装与历史复用演练返回明确 `blocked`（`source_repo_not_found`），不再盲目用 `parents[3]` 硬编码。

## S56.3 技能目录四域分层与手册同步（P1/P2）

`references/` 整理为 4 个子目录共 26 份手册，零孤儿、仓外自足：

- `core/`（6 份）：`workflow.md`、`tool-usage.md`（修正 1.1/1.2 倒置；更正为 7 路由、20 命令；`calc` 更新为 17 专业 133 计算器及 `--standards/--taxonomy/--hazardous/--sections/--out-svg/--batch`；补齐 `bim`/`bim-coordination`/`cad`/`mpp`/`pointcloud`/`all` extras 说明）、`s48-routing-and-state.md`（同步 7 路由与新路径）、`tender-analysis.md`、`evidence-model.md`、`scoring-review.md`。
- `engineering/`（8 份）：新增 `engineering-calculations.md`（133 计算器分组速查：安全 36 含危大判定器、结构 43 含 YJK/PKPM/TSSD/核心筒/钢结构/组合/隔震/22G101 钢筋算量、暖通 9、给排水 8、电气 7、动力 5、建筑/自控/市政各 4、消防 3、幕墙/新能源/装配式各 2、人防/工业/检测/机电抗震各 1；74 型钢与 6 类材料库；JSON/Markdown/Typst/SVG 导出与批量计算；筛查模型边界声明），另含 `standards-index.md`（新增第 14 节：403 条 `catalog_full` 含 38 本 GB 55001–GB 55038、`calc --standards/--taxonomy` 入口）、`construction-organization.md`、`flow-construction.md`、`work-package-planning.md`、`labor-resources.md`、`site-layout.md`、`engineering-graphics.md`。
- `authoring/`（8 份）：`reference-library.md`（42 单元与 `map_legacy_unit_to_gb` 映射，仓内路径标注「仅源码仓」）、`content-authoring.md`（内化 S26 请求/输出契约，摆脱 `docs/composition-entry.md` 硬依赖）、`book-cards.md`（内化调用边界，摆脱 `docs/book-skill.md` 硬依赖）、`typst-document.md`（现状更新为 5 profile/20 组件/T04 校准/暗标检查）、`typst-visual.md`（更新为 31 版式/5 主题/S24 图册编排）、`page-types.md`、`infographic.md`（同步 12 类样例现状）、`spatial-modeling.md`（更新为 Phase 13–15 extras 实际能力与边界）。
- `disciplines/`（4 份）：`index.md`（由 `discipline-index.md` 迁移：对齐 21 国标顶层大类与 17 专业 133 计算器，标出「工艺分册已建/仅计算器已建/全待建」三态，修正「防排烟接口接口」笔误）、`building.md`、`hvac-mechanical.md`、`renovation.md`（互引路径同步为分层相对路径）。
- `assets/README.md`：移除仓外失效路径 `examples/poc/assets/site-plan.svg`。
- `SKILL.md`（保持 ≤160 行，实测 `splitlines` 137 行）：`updated: "2026-12-15"`；description 覆盖工程计算与国标图集检索；任务路由新增「工程计算与安全验算（calc）」「国家标准与图集查询」两行，平面/进度/劳动力/专项方案直指 `references/engineering/...` 与 `references/disciplines/index.md`，清除「落盘后读」过渡句与仓外 `docs/`/`examples/` 死链；参考文件表按 4 子目录完整索引全部 26 份手册（零孤儿），专业分册经 `disciplines/index.md` 索引。
- 代码内路径同步：`src/tenderblueprint/skill/intent.py` 的 `_ROUTE_REFERENCES`、`scripts/docs/check_capabilities.py`（检查 `references/core/tool-usage.md` 路径，并新增 133 计算器口径断言）、`src/tenderblueprint/reflib/__init__.py` 文档引用，以及 `docs/capability-registry.md`、`docs/compatibility.md`、`docs/components/*`、`docs/harness-compatibility.md`、`docs/book-skill.md` 等活跃文档中的旧扁平路径。历史快照文档（既往 ADR、requirements 旧批次任务书、research 盘点记录）保留原文旧路径不改，避免改写历史证据；其路径仅作历史记录，不再被 SKILL 路由引用。

## S56.4 守卫、wheel 与本机同步（P0/P2）

- `tests/test_skill.py`：改用 `rglob("*.md")` 覆盖全部分层子目录；新增零孤儿断言（每份 `.md` 须被 `SKILL.md` 或 `disciplines/index.md` 索引）、零仓外死链断言（`SKILL.md` 不得含 `` `docs/ ``、`` `examples/ ``、`` `src/ ``）、`SKILL.md` ≤160 行断言、`_runtime.py` 不含 `Path.cwd()` 断言、三入口脚本存在且 `reflib.py --help` 在隔离目录可运行断言。
- `tests/test_install.py`：新增 `--force` 升级清理测试（未改残留删除且有备份、已改保留报 `modified`）与 `uninstall` 深层空目录回收测试；既有路径断言同步新分层。
- `tests/test_s48_wheel_install.py`：新增断言 wheel 包含 `engineering/data/steel_sections.json`、`construction_materials.json`、`standards/data/standards_catalog.json` 与新分层技能文件，且不含任何 `__pycache__`/`.pyc`。
- `tests/test_resources.py`、`tests/test_s48_capability.py`：路径断言同步新分层；wrapper 缺运行时测试改 patch 共用 `_runtime` 模块（不再依赖 wrapper 自带 `shutil` 属性）。
- 重新构建 wheel（`uv build --wheel`）：269 条目，含上述三数据文件与新分层 `skills/`，无 `.pyc`，大小 1,385,590 字节，sha256 `9fbac232f7ecc4857bf582744b4160bbb4530197b727fbde8f28a109524fba21`（`dist/` 已被 `.gitignore` 忽略，不入库）。
- 本机同步：`scripts/install.py install --target ~/.agents/skills/tenderblueprint --force` 成功，33 文件；19 个旧扁平手册备份至 `.tenderblueprint-backups/20261215T002346Z/` 后删除，8 个同路径文件覆盖更新，25 个新分层文件新增，无修改保留项（`prune_keep` 为空）。
- 归档任务书：5 份 2026-12-14 任务书与本 S56 任务书一并纳入本次提交，`git status` 提交后干净（`dist/` 与 `__pycache__` 为忽略项）。

## 验证

- `.\.venv\Scripts\python.exe -m pytest tests/test_skill.py tests/test_s48_capability.py tests/test_s48_intent.py tests/test_s48_state.py tests/test_s48_drills.py tests/test_s48_wheel_install.py tests/test_s42_s48_contracts.py tests/test_install.py tests/test_resources.py tests/test_standards_catalog_full.py tests/test_s44_standards.py tests/test_gb_taxonomy.py tests/test_engineering_materials.py tests/test_calc_safety_structural.py tests/test_calc_report_cli.py tests/test_calc_rebar_takeoff.py -q`：全部通过（0 failed，含符号链接/真实 OCR 等预期 skip）。
- 全部工程计算测试（19 个 `test_calc_*.py`/`test_gb_taxonomy.py`/`test_engineering_materials.py`/`test_s44_standards.py`）：全部通过。
- `.\.venv\Scripts\python.exe scripts/docs/check_capabilities.py`：全部 `[PASS]`（README 20 命令、AGENTS 20 命令、SKILL/tool-usage 20 命令清单、capability-registry 覆盖、计算器 133 口径）。
- 未运行 `real_ocr` 测试（冻结）；未引入新强制依赖；改动文件均为 UTF-8 without BOM；未写入任何本机私有路径或真实标书内容。

## 未完成与限制

- 历史快照文档中的旧扁平路径保留原样（见 S56.3 说明），如需全仓机械替换须另行授权改写历史记录。
- 真实项目、专家签认、逐页视觉审核未做；本机技能副本同步仅覆盖 `~/.agents/skills/tenderblueprint` 一处，其他 Harness 目录（ZCode/Claude Code/OpenCode/Codex/Antigravity）未逐一同步。
- `reflib.py` 在隔离目录无运行时时输出结构化错误并退出 2；已安装环境下 `--help` 正常，子命令行为不变。
