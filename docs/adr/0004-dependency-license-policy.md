# ADR-0004：依赖最小化与许可证策略

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

任务书要求默认选用最少的一组成熟组件，明确审查 AGPL/GPL、字体与外部模型条款；不得因进程隔离自动豁免许可证义务。研究登记发现多个相关项目为 AGPL/LGPL 或无许可证。

## 决策

1. 核心运行依赖：`jsonschema`（MIT）。CLI 使用标准库 `argparse`，不引入 CLI 框架。
2. 可选依赖按能力分组：`geometry`（Shapely，BSD-3-Clause）、`pdf`（pypdf BSD-3-Clause、PyMuPDF AGPL-3.0）、`docx`（python-docx MIT）、`xlsx`（openpyxl MIT）。
3. PyMuPDF 仅作为本地可选 PDF 渲染/检查工具，不进入默认分发链路；对外分发含 PyMuPDF 的产品前必须重新评估 AGPL 义务或改用商业许可/替代工具。
4. CeTZ 为 LGPL-3.0，仅作为可选 Typst 包；使用时要保留其许可信息，不修改后闭源分发。
5. AGPL 项目（tender-evaluation-assistant 等）只做流程与测试思路参考，不复制代码。
6. 无 LICENSE 的仓库（如 Gakusyun/typst-author-chinese、apcamargo/typst-skills）不复制代码、模板或文本，仅参考公开思路。
7. 字体：优先使用 SIL OFL 的 Source Han 系列；SimSun 等微软/商业字体仅在本机排版时使用，公开分发前核查嵌入许可。缺少招标规定字体时显式报告，不静默替换。

## 后果

- PDF 深度视觉检查在默认安装下可能不可用，需要用户显式安装 `pdf` extra。
- 第三方许可证清单需随依赖变化更新：`docs/research/third-party-licenses.md`。
- 不承诺“完全本地”：宿主模型服务的数据流由用户选择与控制。

## 备选方案

- 全量安装 OCR、PDF、计划引擎：体积与许可风险过高，不采用。
- 直接复用上游 AGPL 代码：与分发目标冲突，不采用。
