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
- 测试默认关闭真实 OCR、外部上传与付费调用；全量回归 `uv run pytest -m "not real_ocr"`、能力台账检查、wheel 仓外安装与双模式 Typst 草稿冒烟结果见下。

## 未验项

- 本机共享 CLI 同步（S61.4）：隔离验证同版 wheel 与 Skill 配套安装后，按已有授权同步 `~/.local/bin` 运行时，保留可选依赖、用户修改与回退依据；涉及未授权删除/覆盖用户修改时仅暂停该操作。仓库、隔离环境与实际 PATH 结果分别记录。
- 真实项目、专家签认、逐页视觉审核未做；人工项 pending 不冒充通过。
- S66–S72 三支合并：A（s66-history）、B（s68-books）跑批中，C（s70-fusion）已提交 `0b5d3df`；三支就绪后按 A/B/C 顺序合并到最新 main，处理冲突并核对最终提交均为 `origin/main` 祖先。
