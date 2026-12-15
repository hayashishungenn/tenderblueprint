# 跨 Harness 兼容性验收（2026-12-11）

验收范围：用户本机实际安装的 ZCode、Claude Code、OpenCode、Codex/ChatGPT、Gemini CLI/Antigravity。所有 Harness 共用同一套 Skill 副本 `~/.agents/skills/tenderblueprint`、同一共享运行时 `~/.local/bin/tenderblueprint.exe`（uv tool 安装 `0.1.0`）、同一 `%LOCALAPPDATA%\TenderBlueprint` 参考库配置与索引，未维护多套核心实现。

## 1. 实测版本与入口

| Harness | 实测版本 | 发现/配置位置 | 非交互入口 | Skill 发现结果 |
|---|---|---|---|---|
| ZCode（主力） | 4.0.0-50 | `~/.zcode/skills/tenderblueprint`（指向共享副本） | 当前会话 `Skill` 工具；无独立 CLI | 已加载 `tenderblueprint`，读取 19 个 references 入口；当前会话执行完整流水线 |
| Claude Code | 2.1.341 | `~/.claude/skills/tenderblueprint`（指向共享副本） | `claude -p ... --allowedTools ...` | 自动发现并加载；`tenderblueprint doctor/derive` 实际执行成功 |
| OpenCode | v0.0.0-dev-1370 | `~/.config/opencode/skills/tenderblueprint`（指向共享副本） | `opencode run --model opencode-go/step-5 --auto --format json` | 自动发现并加载；doctor/derive/status/validate/reflib 实际执行成功 |
| Codex | codex-cli 0.177.0 | 官方文档用户级 `$HOME/.agents/skills`；本机另有 `~/.codex/skills/tenderblueprint` 符号链接 | `codex exec -C <dir> --skip-git-repo-check -s read-only|workspace-write` | 官方路径的共同副本存在；本会话未进入技能清单；运行时启动被沙箱阻断 |
| Antigravity CLI | 1.5.17（`~/.gemini/bin/agy.exe`） | 官方 CLI 目录 `~/.gemini/antigravity-cli/skills/tenderblueprint`（已安装）；另有 `~/.agents/skills` 共享副本 | `agy.exe -p "..." --add-dir <dir>` | 官方目录下可见，读到 `version: "0.1.0"` 与 `references/core/workflow.md`；headless 命令权限未授权，未执行 |
| Gemini CLI | 未安装（`gemini` 不在 PATH，`~/.gemini/bin` 仅有 `agy.exe`） | 官方用户级 `~/.gemini/skills`（空） | — | 未验收 |

## 2. 共享安装与运行时

- 共享 Skill：`~/.agents/skills/tenderblueprint`，28 个文件，安装清单 `.tenderblueprint-install.json`；ZCode/Claude/Codex/OpenCode 的 skills 目录均指向该副本。Antigravity CLI 使用其官方目录 `~/.gemini/antigravity-cli/skills/tenderblueprint` 的独立安装（内容同源）。安装/更新使用 `python scripts/install.py install --target <skills-dir>`，`--force` 先备份；本次更新产生 `20261211T152705Z` 备份。
- 共享运行时：`uv build --wheel` 后 `uv tool install --force dist/*.whl`，可执行文件 `~/.local/bin/tenderblueprint.exe`，版本 `0.1.0`；核心依赖 `jsonschema`、`pypdf`。Python、Typst、字体与可选依赖由各项目环境/`doctor` 检查。
- 参考库：`%LOCALAPPDATA%\TenderBlueprint\reference-library.json` 与 `index\index.json`，3 个本机授权根、8,473 条索引；`reflib.py` 已支持从 uv tool 运行时定位包。真实路径/文件名/摘录只在本地，仓库无真实资料。

## 3. 十项验收结果

| 检查项 | 结果 | 证据/限制 |
|---|---|---|
| 1 Skill 安装、发现、显式调用 | 部分通过 | ZCode、Claude Code、OpenCode、Antigravity 可见并加载；Codex 仅文件可读、未进入技能清单；Gemini CLI 未安装 |
| 2 references 按需读取 | 通过（已测 Harness） | ZCode/Claude/OpenCode/Antigravity 均只读 `workflow.md`、`tool-usage.md`，未加载无关手册；Codex 同样读取二者 |
| 3 源码仓库外执行完整任务 | 部分通过 | OpenCode 在 `/d/tmp` 对同一项目执行 status/validate；ZCode 用共享运行时在 `/d/tmp` 完成 A4 构建；Claude 在 `/d/tmp` 执行 doctor/derive；完整双模式流水线在 ZCode 会话完成 |
| 4 访问本地参考库 | 通过（OpenCode 实测） | `reflib.py list --json` 返回 8,473 条，无真实文件名/绝对路径；Claude/Codex/Antigravity 未逐一复测 |
| 5 Python、Typst、工程绘图 | 部分通过 | Claude/OpenCode `doctor` 均显示 Python 3.14.3、Typst 0.15.1、中文字体可用；ZCode 完成 Typst A4/16:9 构建；`plan`/`draw` 尚未由每个 Harness 单独执行 |
| 6 A4 与 16:9 PDF | 通过（ZCode） | flow-hvac A4 13 页 + 16:9 12 页；flow-building-renovation A4 14 页 + 16:9 12 页，均为 DRAFT |
| 7 工程计算、评分、整改审核 | 通过（ZCode 合成） | `--pipeline` 完成 analyze/score/review/export --draft；评分 4 项/总分 100/确定值 0/区间 0–100；机器预筛 0 error；review blockers=true |
| 8 跨 Harness 接续同一项目 | 通过（ZCode→OpenCode） | OpenCode 读取 ZCode 创建的项目并 `status`/`validate` 通过，随后继续 `build --mode document`：3 页、blockers=false、PDF 32,353 字节；Claude 同项目命令因外部模型 403 未完成；Codex/Antigravity 运行时受沙箱/权限阻断 |
| 9 更新、卸载、用户配置保护 | 通过（测试+安装实测） | 安装 `--force` 前备份旧文件，卸载保留修改文件与用户配置（`test_install.py`）；共享 Skill 更新产生备份，参考库配置未被覆盖 |
| 10 各 Harness 功能与限制 | 已登记 | 见上表与本文件第 4 节 |

## 4. 已知限制与阻塞

- **Codex**：Skill 文件可读，但沙箱内 `~/.local/bin/tenderblueprint.exe` 报 `uv trampoline failed to canonicalize script path`；改用源码 venv 时 `permission denied (os error 5)`。未完成运行时调用与 PDF 构建。
- **Antigravity**：`--print` headless 模式下命令工具需要 `command` 权限；默认模式无法交互授权，未执行 doctor/构建。可行路径：在 `settings.json` 增加最小 allow-rule，或使用 `--dangerously-skip-permissions`（本次未采用）。官方 CLI 目录复测后额度耗尽（429 RESOURCE_EXHAUSTED，约 29 小时后恢复），未完成运行时调用。
- **Claude Code**：发现、加载、doctor/derive 成功；随后同一环境出现 `403 This model is not available in your country`，跨项目 status 命令未完成。属外部模型可用性阻塞，不是 Skill 错误。
- **OpenCode**：默认配置模型 `hungerg-free` 已弃用，必须显式 `--model opencode-go/step-5`；否则在调用前即失败。
- **Gemini CLI**：未安装，未验收；不得宣称支持。
- **通用**：远程 Harness 可能把本地文件发往云端模型；真实资料外发需用户授权。本次测试只使用公开仓库与合成项目，参考库只读取脱敏列表。

## 5. 复现命令

```bash
# 共享 Skill 安装/更新
python scripts/install.py install --target ~/.agents/skills/tenderblueprint --force

# 共享运行时
uv build --wheel --out-dir dist
uv tool install --force dist/tenderblueprint-*.whl
tenderblueprint doctor --json

# Claude Code
claude -p "使用 tenderblueprint skill，只做某合成项目的进度计划" --allowedTools Read,Glob,Grep,Bash

# OpenCode（默认模型已弃用时显式指定）
opencode run --model opencode-go/step-5 --auto --format json "使用 tenderblueprint skill..."

# Codex（受沙箱限制，当前仅能读取 Skill）
codex exec -C <project> --skip-git-repo-check -s read-only "使用 tenderblueprint skill..."

# Antigravity（headless 需先配置 command 权限）
~/.gemini/bin/agy.exe -p "使用 tenderblueprint skill..." --add-dir <project>
```

## 6. 官方文档核对（2026-12-11）

- Claude Code Skills：<https://code.claude.com/docs/en/skills>（用户级 `~/.claude/skills/<name>/SKILL.md`，项目级 `.claude/skills/<name>/SKILL.md`）。
- OpenCode Skills：<https://opencode.ai/docs/skills/>（全局 `~/.config/opencode/skills`）。
- Codex Skills：<https://learn.chatgpt.com/docs/build-skills>（用户级 `$HOME/.agents/skills`；本机共享副本位于该路径）。
- Antigravity Agent Skills：<https://antigravity.google/docs/ide-skills>（CLI 全局 `~/.gemini/antigravity-cli/skills/<skill-name>/`）。
- ZCode：无独立公开 CLI 文档；本机配置目录 `~/.zcode/skills` 为实测发现路径。
- Gemini CLI：未安装，未核对其当前 Skill 目录；`~/.gemini/skills` 为空。

结论：共享 Skill 与运行时方案在 ZCode、Claude Code、OpenCode 已实际可用；Antigravity 完成官方目录发现与路由验证；Codex 完成 Skill 读取但运行时被沙箱阻断；Gemini CLI 未安装。跨 Harness 验收尚未全部完成，发布说明不得宣称全平台原生支持。
