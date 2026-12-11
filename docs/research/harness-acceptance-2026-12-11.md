# 跨 Harness 读取验收记录（2026-12-11）

测试对象：仓库 `skills/tenderblueprint/SKILL.md` 与 `references/tool-usage.md`。测试问题：“使用 TenderBlueprint，只做某医院机电改造项目的进度计划”。只读模式，不修改文件，不调用外部真实数据。

| Harness | 版本/命令 | 实际结果 | 边界 |
|---|---|---|---|
| ZCode | 本会话（Windows） | 读取 SKILL/工具说明，按路由执行 S01–S08；CLI、测试、Typst 编译在本机运行 | 为开发会话，不是干净用户安装 |
| Codex | codex-cli 0.177.0；`codex exec -C <repo> --skip-git-repo-check -s read-only "<问题>"` | 正确给出：先读 `workflow.md`，调用前查 `tool-usage.md`；`doctor --json` → `derive --list --json` → `status`/`init` → `ingest` → `plan --strict` → `draw`；需要时再 `derive --module`；停机条件覆盖事实冲突、缺工期/工程量、规范待核、隐私外发、签认、外部安装、不可逆操作 | 文件+CLI 读取模式；原生 Skill 发现/安装目录未实测；未执行真实项目 |
| Claude Code | 2.1.341；`claude -p "<问题>" --add-dir <repo> --allowedTools Read,Glob,Grep` | 正确给出 references、CLI 顺序、七类停机条件，并说明跳过与进度计划无关的阶段 | 文件+CLI 读取模式；原生 Skill 发现/安装目录未实测；运行时提示未识别模型标识，但回答正常返回 |

结论：至少两个本机 Harness 能在只读模式下依据主 Skill 与工具说明完成“单项进度计划”的路由判断；安装目录发现、权限配置与自然语言一键起跑仍需在干净用户环境实测，未完成前不宣称全平台原生支持。
