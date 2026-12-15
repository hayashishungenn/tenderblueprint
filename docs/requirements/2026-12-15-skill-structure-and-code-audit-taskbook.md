# 2026-12-15 技能文件结构整理与代码整改任务书（S56）

基线提交：`a39b969`（已完成 C1–C20：20 个 CLI 命令、133 个工程计算器、403 条全行业标准图集目录、94 节点国标分类树、74 种型钢材料库）。

## 一、目标与原则

基于只读代码审查结果，对 `skills/tenderblueprint/` 技能目录、内置脚本、安装同步器及资源定位代码做一次彻底的结构整理与代码加固，达到：
1. **清晰的 Progressive Disclosure 分层结构**：`SKILL.md` 精炼精准路由（<= 160 行），`references/` 按 4 大功能域分层（`core/`、`engineering/`、`authoring/`、`disciplines/`），**零孤儿文件、零仓外死链、零历史过渡文案**，全面纳入 `calc`（133 计算器 / 403 标准图集 / 94 节点国标分类 / 74 型钢库 / SVG 简图 / 22G101 钢筋算量）。
2. **修复全部审查发现的 P0/P1/P2 代码缺陷**：统一脚本运行时定位器消除 CWD 劫持与 `uv tool` 失败，修复 `install.py` 升级清理旧文件与深层空目录回收，补齐 Windows UTF-8 编码与异常捕获，重编并守护 wheel 完整包含 `standards/data/standards_catalog.json` 且无 `.pyc`。
3. **本机技能副本同步与自动化守卫闭环**：同步更新 `skill/intent.py` 引用路径、升级守卫测试（拦截孤儿手册、仓外死链、wheel 缺件、计算器/命令口径漂移），并清理源码树 `__pycache__`、将未跟踪的 2026-12-14 任务书归档提交。

---

## 二、分项实施清单

### S56.1 统一内置脚本运行时定位与安全加固（P0/P1）
1. 新增 `skills/tenderblueprint/scripts/_runtime.py`：
   - 统一提供 `configure_stdio_utf8()`（安全调用 `sys.stdout/stderr.reconfigure(encoding="utf-8", errors="replace")`）与 `resolve_runtime()` / `ensure_package_importable()`；
   - 运行时定位优先级：`TENDERBLUEPRINT_BIN` → PATH 上 `tenderblueprint` → 当前 Python 已安装包 → `uv/tools/tenderblueprint/.../site-packages` → `TENDERBLUEPRINT_SRC`；**严禁自动探测 `Path.cwd() / "src"`（彻底消除不可信投标目录 CWD 代码劫持）**；
   - 运行时缺失统一返回退出码 `2` 并输出结构化 JSON 错误（含安装指引，不再自相矛盾）。
2. 改造 3 个入口脚本：
   - `skills/tenderblueprint/scripts/run_tenderblueprint.py`：复用 `_runtime.py`，捕获 `subprocess.run` 的 `OSError` 并输出清晰错误与退出码 `2`；
   - `skills/tenderblueprint/scripts/s48_entry.py`：复用 `_runtime.py`（解决 `uv tool install` 下必败 P0 问题）；
   - `skills/tenderblueprint/scripts/reflib.py`：复用 `_runtime.py`，移除模块顶层 `_ensure_runtime()` 与 `SystemExit(3)`，延迟至 `main()` 且在 `configure_stdio_utf8()` 之后执行。
3. 更新 `skills/tenderblueprint/scripts/README.md`：补齐 `s48_entry.py` 与 `_runtime.py` 说明，改用 `<已安装Skill目录>/scripts/...` 写法，移除仓内相对路径假设；删除源码树内残留的 `skills/tenderblueprint/scripts/__pycache__/`。

### S56.2 `scripts/install.py`、`resources.py`、`skill/` 代码加固（P1/P2）
1. `scripts/install.py`：
   - 入口统一配置 Windows UTF-8 `stdout`/`stderr`；
   - `--force` 升级安装前读取旧 `.tenderblueprint-install.json`：对旧清单中存在、新清单中已移除（目录整理/重命名产生）的残留文件，若未被用户修改（哈希一致）则备份后安全删除，若被用户修改则保留并显式提示，防止整理目录后残留幽灵旧文件；
   - `uninstall` 清理空目录时向上递归遍历所有祖先目录直至 `target`（不含 `target`），确保删除分层子目录（如 `references/core/`）后不留空目录。
2. `src/tenderblueprint/resources.py`：
   - 限定 `_VERSION_RE` 仅解析 `SKILL.md` 开头的 YAML frontmatter（`--- ... ---` 区块内），避免误匹配正文代码块中的 `version:`。
3. `src/tenderblueprint/skill/capability.py` & `drills.py`：
   - `capability.py:47` 显式检查并暴露 Skill 版本与运行时版本一致性状态（不再静默忽略漂移）；
   - `drills.py:45` 不再盲目硬编码 `Path(__file__).resolve().parents[3]` 为源码仓，先校验 `pyproject.toml` 与 `skills/tenderblueprint/SKILL.md` 存在性，仓外 wheel 环境下返回明确 `blocked` 状态。

### S56.3 技能目录结构分层整理与手册全面同步（P1/P2）
将 `skills/tenderblueprint/references/` 整理为以下 4 个清晰子目录（零孤儿、仓外自足）：
- **`references/core/`**（6 份）：
  - `workflow.md`
  - `tool-usage.md`（修正 `## 1.1`/`## 1.2` 章节倒置；更正为 7 路由、20 命令；`calc` 更新为 17 专业 133 计算器 + 403 标准图集 `--standards` + 94 节点 `--taxonomy/--hazardous` + 74 型钢 `--sections` + `--out-svg` + `--batch`；补齐全部 optional extras：`bim`/`bim-coordination`/`cad`/`mpp`/`pointcloud`/`all`）
  - `s48-routing-and-state.md`（同步 7 路由及新路径）
  - `tender-analysis.md`
  - `evidence-model.md`
  - `scoring-review.md`
- **`references/engineering/`**（8 份，彻底消除 6 份孤儿并新增工程计算权威手册）：
  - **`engineering-calculations.md`（新增）**：系统说明 `tenderblueprint calc`（17 专业 133 计算器分组速查：品茗/广联达安全 36 项含危大判定器、结构 43 项含 YJK/PKPM/TSSD/核心筒/钢结构/组合/隔震/22G101 钢筋算量、暖通 9 项、给排水 8 项、电气 7 项、动力 5 项、建筑/自控/市政各 4 项、消防 3 项、幕墙/新能源/装配式各 2 项、人防/工业/检测/机电抗震各 1 项；74 型钢与 6 类材料库；JSON/Markdown/Typst/SVG 计算书导出与批量计算；筛查模型边界声明）
  - `standards-index.md`（整合 S44 核查规则 + 403 条全行业标准图集目录 `catalog_full`（含 38 本 `GB 55001–GB 55038` 全文强制通用规范）+ 94 节点国标分类树 `taxonomy` + `calc --standards/--taxonomy` 入口，清理过期合并前注释）
  - `construction-organization.md`
  - `flow-construction.md`
  - `work-package-planning.md`
  - `labor-resources.md`
  - `site-layout.md`
  - `engineering-graphics.md`
- **`references/authoring/`**（8 份）：
  - `reference-library.md`（说明既有 42 单元与国标分类树 `map_legacy_unit_to_gb` 映射，仓内路径标注「仅源码仓」）
  - `content-authoring.md`（内化按标组稿核心请求/输出契约，摆脱对仓外 `docs/composition-entry.md` 的硬依赖）
  - `book-cards.md`（内化核心调用边界，摆脱对仓外 `docs/book-skill.md` 的硬依赖）
  - `typst-document.md`（更新现状为实际 5 profile / 20 组件 / T04 校准 / 暗标检查）
  - `typst-visual.md`（更新现状为实际 31 版式 / 5 主题 / S24 图册编排）
  - `page-types.md`
  - `infographic.md`
  - `spatial-modeling.md`（更新为 Phase 13–15 可选 extra：`bim`/`bim-coordination`/`cad`/`pointcloud` 实际能力与边界）
- **`references/disciplines/`**（4 份）：
  - `index.md`（由原 `discipline-index.md` 迁移：对齐 21 个国标顶层大类与 17 专业 133 计算器，清晰标出「工艺分册已建 / 仅计算器已建 / 全待建」三态，修正「防排烟接口接口」笔误）
  - `building.md`
  - `hvac-mechanical.md`
  - `renovation.md`
- **`assets/README.md`**：移除仓外失效路径 `examples/poc/assets/site-plan.svg`。
- **`SKILL.md`**（保持 `<= 160` 行，`updated: "2026-12-15"`）：
  - 更新 `description` 覆盖工程计算（脚手架/模板/基坑/塔吊/临电/机电/结构/钢筋算量）与国标图集检索；
  - 任务路由表新增「工程计算与安全验算（`calc`）」「国家标准与图集查询（`calc --standards/--taxonomy`）」两行，修正平面/进度/劳动力/专项方案直接指向 `references/engineering/...` 与 `references/disciplines/index.md`，清除所有「落盘后读」过渡句与仓外 `docs/`/`examples/` 死链；
  - 参考文件表按 4 个子目录完整索引全部 26 份参考手册（零孤儿）。
- **同步代码内路径引用**：全面检索并更新 `src/tenderblueprint/skill/intent.py`（`_ROUTE_REFERENCES`）、`scripts/docs/check_capabilities.py`、以及所有测试和文档中引用旧扁平路径 `references/*.md` 的地方。

### S56.4 Wheel 打包核验、自动化守卫与本机安装同步（P0/P2）
1. 升级守卫测试：
   - `tests/test_skill.py`：使用 `rglob("*.md")` 覆盖全部分层子目录；新增**零孤儿文件断言**（`references/` 下每份 `.md` 必须被 `SKILL.md` 或 `disciplines/index.md` 索引）；新增**零仓外死链断言**（`SKILL.md` 不得引用相对路径 `docs/`、`examples/`、`src/`）；验证 `_runtime.py` 不含 `Path.cwd()` 且 `s48_entry.py`、`reflib.py`、`run_tenderblueprint.py` 在隔离目录可运行；
   - `tests/test_install.py`（或对应安装测试）：新增 `--force` 升级自动清理旧版已删除/迁移文件（未改删除、已改保留）与 `uninstall` 回收深层空子目录测试；
   - `tests/test_s48_wheel_install.py`：新增断言 wheel 包含 `tenderblueprint/engineering/data/steel_sections.json`、`construction_materials.json`、`tenderblueprint/standards/data/standards_catalog.json`，且不含任何 `__pycache__` 或 `.pyc` 文件；
   - `scripts/docs/check_capabilities.py`：同步检查新分层路径 `references/core/tool-usage.md` 以及计算器数量/20 命令一致性。
2. 重新构建 wheel（验证 `standards_catalog.json` 与新分层 `skills/` 均完整入包且无 `.pyc`），并在本机执行 `scripts/install.py` 将整理后的技能同步更新到 `~/.agents/skills/tenderblueprint`（如有冲突先报备或按 `--force` 备份更新）。
3. 将此前未跟踪的 5 份 `docs/requirements/2026-12-14-*-taskbook.md` 及本任务书一并纳入本次提交归档（确保 `git status` 干净）。

---

## 三、验收标准

1. 运行 `.\.venv\Scripts\python.exe -m pytest tests/test_skill.py tests/test_s48*.py tests/test_install*.py tests/test_resources.py tests/test_standards_catalog_full.py` 以及全部工程计算测试全部通过（0 failed）。
2. 运行 `.\.venv\Scripts\python.exe scripts/docs/check_capabilities.py` 全项 `[PASS]`。
3. 验证新构建的 wheel 内含 `standards_catalog.json`、`steel_sections.json`、`construction_materials.json` 与整理后的全部 `skills/` 文件，且无 `.pyc`。
4. 交付记录写入 `docs/audit/2026-12-15-skill-structure-cleanup-delivery.md`，提交代码并回报提交哈希、改动统计、测试计数与本机 `~/.agents/skills/tenderblueprint` 同步结果。
