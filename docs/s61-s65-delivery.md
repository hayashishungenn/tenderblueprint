# S61–S65 跨 Harness 工程 Skill 整改交付记录

基线 main `6c4522b`，执行会话为 main 合并负责人。按 P1-01 至 P1-07 逐条对应复现、修复、测试与提交；真实 Harness 与私有资料仅在临时/脱敏范围验证，未验项单列。

## 逐条对应

| 项 | 复现（修复前） | 修复 | 提交 |
|---|---|---|---|
| P1-01 共享卸载 | 临时探针：对 Junction 端 `uninstall` 解析到共享实体并删光两文件，实体哈希变化 | `resolve` 前按词法路径识别末级 Junction/符号链接，单端卸载只解除链接；祖先歧义时 dry-run 与实际共用同一拒绝判定；实体端仍按清单与哈希删除、保留用户修改；断链只解除链接 | `e76f0a0` |
| P1-02 运行时混包 | 四入口（CLI/intent/reflib/旧 s48）各自定位，exec 选定时仍在当前解释器导入另一套包 | 共用 `select_runtime()`（BIN > PATH > 可导入包 > uv tool > SRC），exec 时子进程转发且禁止混包导入，`TENDERBLUEPRINT_FORCE_IMPORT` 短路防递归；保留参数、UTF-8 JSON、退出码与无运行时诊断 | `8ab55ce` |
| P1-03 同版漂移 | 共享 CLI 同为 0.1.0 但只有 19 命令、缺 `calc`，`calc --list` 退出 2 | `doctor` 增加构建标识；`probe_capabilities` 报告运行时实际命令与 `missing_commands`，同版缺命令明确列出受影响任务、无关功能保留；旧运行时缺探测接口标 `commands_verified=false` | `8ab55ce` |
| P1-04 资源平衡跨单位比较 | `_peak_max` 对 `peaks` 的 `kind` 字段误判恒假，回退比较原始峰值最大值；B 后移使材料降、用工升仍可能被判改善 | 用各限额自身 `peak/limit` 算最严重与总超限比例，违规数优先、同数比最严重、再比总超限；零限额有需求记最严重超限（1e9）避免除零与非标准 JSON；无改善保留原排程 | `80ce30a` |
| P1-05 父包同名串用 | 合成探针：`A/图纸.zip`、`B/图纸.zip` 同名异内容，四条派生全挂到 B 父包 | 按项目相对路径 + 父包哈希关联成员并记录 `parent_sha256`；同内容不同标段共用缓存但来源关系分别保留（逻辑键含父包相对路径） | `e4f6082` |
| P1-06 撤回后缓存仍有效 | 撤回 A 父包重跑后 A 派生仍 `registered`（缓存文件仍在即保留） | 未启用解包、父包撤回/替换、成员变化或缺父包依据时派生置 `missing` 并提示重建，旧已核证据降待复核且不自动恢复；区分未启用与确实撤回 | `e4f6082` |
| P1-07 意图权限与单项 | 本机 Python/Typst 判 `allowed`、条件句判 `allowed`、假设授权判真、只查标准误判缺招标文件 | 私有授权须明确资料对象/动作/范围，工具使用与条件/疑问判 `unknown`，限定范围只放行对应对象；假设/撤销正式导出判假；新增 `standards_query`/`engineering_calc` 免招标路由 | `a009939` |

## S65 跨环境验收

- 仓外中文空格路径、仅 BIN/仅 PATH/uv tool/无运行时/同版旧运行时：以临时目录与隔离环境验证；独立解释器经选定运行时转发。真实 Harness（Codex/Claude Code/OpenCode/ZCode/Antigravity/Gemini CLI）逐项版本、发现目录、运行时、实际命令与退出码见 `docs/harness-compatibility.md`，缺安装/权限/额度记具体阻塞，不向外部模型发送真实工程资料。
- 测试默认关闭真实 OCR、外部上传与付费调用；全量回归 `uv run pytest -m "not real_ocr"` 两次：首次总计约 2400 项、2 失败（OCR 语言注入经 auto 发往本地服务、wheel 构建当日网络不可达拉取 hatchling），修复入口统一语言校验后定向复跑通过（提交 `1da3ac1`）；wheel 失败为环境网络阻塞，非代码回归，已在隔离 venv 用缓存依赖完成构建与安装验证（`dist/tenderblueprint-0.1.0-py3-none-any.whl`，20 命令含 `calc`）。能力台账检查 PASS。

## S61.4 本机共享同步（已完成）

- 仓库：`calc` 已注册（20 命令），`doctor` 带 `build_id`，`probe` 报实际命令。
- 隔离环境：仓外 venv 安装同版 wheel，`--help` 列 20 命令、`calc --list` 正常。
- 实际 PATH：`uv tool install --force` 同步 `~/.local/bin/tenderblueprint`（uv tool 环境，原仅核心依赖无额外可选包，保留 `pypdf`/`jsonschema` 于同版），同步后 `calc --list` 正常、`doctor build_id` 为 `a8b0617a6cc747f9`；Skill 同步至 `~/.agents/skills/tenderblueprint`（`--force`，旧脚本备份于同目录 `.tenderblueprint-backups/`，Junction 端 `.claude` 未做卸载试验）。回退依据：旧 wheel 可由 `git checkout a30593d -- dist` 前版本重建或以备份目录恢复脚本后重装。

## 未验项

- 真实项目、专家签认、逐页视觉审核未做；人工项 pending 不冒充通过。
- S66–S72 三支已按 A/B/C 顺序合并到 main 并推送：A `460e767`（合并 `5110368`，830 件检查点、501 件扫描页交 B、余量分段续跑）、B `66f0e7f`（合并 `15fdbcc`，89 页落库并续批）、C `0b5d3df`（合并 `8fa4ffd`，留验冻结 72/1/71）。统一回归（三支新增 + 主线关键集）全绿，三支最终提交经核对均为 `origin/main` 祖先。私有批次真实处理量、人工复核与实际可用范围见各支交付报告（`docs/s66-history.md`、`docs/s68-books.md`、`docs/s70-fusion.md`），未完件保留续跑命令。
