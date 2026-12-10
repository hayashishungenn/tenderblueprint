# 参与贡献

感谢参与 TenderBlueprint。本文件规定分支、提交、测试与资料保密约定，与 `AGENTS.md` 及任务书 `docs/requirements/tenderblueprint-taskbook.md` 配合使用：任务书是需求事实源，`AGENTS.md` 是执行约定，其他文档冲突时以任务书和代码现状为准。

## 开发环境

- Python >= 3.11（`requires-python`，开发机实测 3.14.3）
- [uv](https://github.com/astral-sh/uv)：`uv sync --extra dev`（测试与格式读取）；几何相关需 `uv sync --extra dev --extra all`
- Typst 0.15.1（固定版本，见 `docs/compatibility.md`）
- 运行测试：`uv run pytest`；CLI：`uv run tenderblueprint --help`
- 源码布局 `src/tenderblueprint/`，源码、配置与文档默认 UTF-8 without BOM；兼容 Windows PowerShell 5.1 的脚本使用 UTF-8 with BOM；文件读写显式指定编码。

## 分支

- 默认分支为 `main`，不直接在其上开发新功能。
- 按主题建分支：`feat/<主题>`、`fix/<主题>`，例如 `feat/t12`。审计整改任务使用 T 编号命名。
- 一个分支只做一件事；改动范围外的内容不要顺手修改。
- 推送前确认 `git status`，与远端冲突时 `git pull --rebase` 后重试，不 force push，不擅自改仓库设置。

## 提交

- 每完成一个可验证的改动提交一次，提交信息用中文一句话说明改了什么；一个提交只做一件事，不混杂无关修改。
- 提交前检查 `git status` / `git diff`，确认无真实投标资料、密钥、大体积生成物进入仓库。
- 提交即交付：测试失败、文档与代码不一致时先修复再提交，不得删除断言或吞异常让测试通过。
- 重大取舍须记录 ADR（`docs/adr/`）；公共契约（Schema、CLI、状态文件）调整须在 ADR 与迁移说明中写明向后兼容策略。
- 提交后如实报告结果（成功、冲突、被拒）。

## 测试

- 提交前复跑受影响的测试，至少 `uv run pytest`（完整基线见 `docs/development-status.md`）。
- 新增能力须有对应测试；未实现的能力必须显式报错或标记 `not_implemented`，不得假装成功，不得为通过而删减断言。
- skip 须说明原因（环境缺失、平台限制等），不得把 skip 算作通过；发布前按 `docs/release-checklist.md` 单独报告 skip 与 pass。
- 确定性计算（CPM、资源、几何、评分汇总、PDF 检查）由 Python 代码实现并测试；模型产出的数据须经程序校验后才可入库。

## 隐私与真实资料禁令（硬约束）

- 真实投标资料、企业与人员真实资料、证书编号、未公开图纸、清单与补遗原文不得进入公开仓库、日志、测试样本、截图或外部服务。测试样本只用合成数据，并显式标注 synthetic。
- 不编造规范条文、业绩、证书、审批状态；关键数据须可追溯到 `Source`/`Evidence`；假设、冲突与未知须显式标注，禁止把假设写成已确认事实。
- 不做自动报价、自动报名、自动投标、自动代签，不做跨投标人相似度规避。
- 输入目录只读；所有写入限定在项目输出目录内并做路径安全检查。
- 误提交敏感资料时立即停止、通知维护者，不得自行改写历史掩盖。

## 文档

- 能力状态以代码与 CLI 为准，记录在 `docs/capability-registry.md`；`README.md`、`AGENTS.md`、主 SKILL 中的命令数量与清单由 `scripts/docs/check_capabilities.py` 校验。
- 阶段推进后更新 `AGENTS.md` 进度表与 `docs/development-status.md`；版本变更写入 `CHANGELOG.md`。
- 需求事实以任务书为准；新能力进入使用文档前须先真实实现并通过测试。
- `README.md`、`AGENTS.md`、`docs/development-status.md`、`docs/compatibility.md` 与主 SKILL 由维护者统一维护，子任务分支不要顺手改动这些文件。

## 问题与安全报告

- 功能缺陷与改进请按模板提 Issue（待维护者启用模板）；安全问题按 `SECURITY.md` 报告，不在公开 Issue 中贴敏感资料。
- 提 Issue 时附复现步骤、环境（Python、Typst、操作系统）与最小脱敏样例，不得附真实投标文件。
