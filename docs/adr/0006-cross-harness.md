# ADR-0006：跨 Harness 分发以“文件 + CLI”为基础模式

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

目标环境包括 ZCode、Codex、Claude Code、Cursor 等多个 Harness，原生 Skill 的发现路径、权限与安装方式各不相同。任务书要求核心不依赖某个模型 SDK，也不为支持某个 Harness 改写业务逻辑。

## 决策

1. 基础模式：宿主只需具备文件读取与命令执行能力，读取 `skills/tenderblueprint/SKILL.md` 并调用 `tenderblueprint` CLI。
2. 原生 Skill 模式：保持标准 `SKILL.md` 目录结构（name 与目录名匹配、description 可触发、references 渐进披露），由各 Harness 按自身规范加载。
3. 多代理模式：总控拆独立工作包，子代理只写指定文件；不支持子代理时顺序执行，并在评审中注明独立性限制。
4. 适配器只做安装/发现路径说明与包装，不分叉核心逻辑；安装脚本后续实现 dry-run、目标目录确认、不覆盖用户配置、可卸载。

## 后果

- 当前只验证了“文件 + CLI”模式；各 Harness 原生安装与调用矩阵尚待 Phase 10 实测，文档必须区分“已验证/仅文档/未验证”。
- 不承诺所有产品原生支持 Skills。
- 不引入 MCP 或模型 SDK 作为核心依赖。

## 备选方案

- 为每个 Harness 维护一套技能副本：维护成本与不一致风险高，不采用。
- 依赖 Web 服务统一接入：离线与隐私要求不满足，不采用。
