# AGENTS.md — TenderBlueprint 开发代理指南

本文件面向所有参与本项目的编码代理（ZCode、Codex、Claude Code 等），与任务书 `docs/requirements/tenderblueprint-taskbook.md` 配合使用。任务书是需求事实源；本文件只记录执行约定与当前进度。

## 当前进度

| Phase | 状态 | 说明 |
|---|---|---|
| 0 上游调研与 PoC | 完成（受控范围） | 102 个 GitHub 仓库 + 6 个外部条目登记；25 个项目深度核查；221 个工具候选与 103 种格式能力矩阵；9 份 ADR；选型矩阵；许可证；典型 PoC |
| 1 Skill、CLI、状态与 Schema | 完成核心 | 主 SKILL.md + 8 份 references；CLI 十八命令；33 个 Schema（含模型/协同/信息图资产）；核心测试 |
| 2 资料解析与招标要求 | 进行中 | 输入索引、PDF 文本层、DOCX/PPTX/XLSX/DXF/TXT 基础读取；`req-import` 校验 Agent 产出的要求候选（来源/页码/摘录/分值/冲突）；页码索引、配置与响应矩阵严格解析及哈希绑定已实现（`bid_mode` 强制校验，`unknowns` 仅 `image_unscanned` 豁免）；当前 273 passed, 3 skipped；可选 Tesseract OCR；响应矩阵/覆盖诊断已实现；跨页评分表、补遗自动比对、复杂表格结构未完成 |
| 3 施工组织、平面、进度与资源 | 进行中 | `plan` 接入 CPM/关键路径/资源峰值/限额；`--start-date/--calendar` 单日历日期映射（节假日/调休）；`--level-resources` 总时差内局部资源平衡（不保证最优）；`draw` 输出横道图、单代号网络图、FS/零时距双代号网络图与施工平面 SVG（含几何检查）；多日历、RCPSP 最优求解、双代号支持域扩展未完成 |
| 4 人员、手续、工程绘图 | 进行中 | `personnel` 资格矩阵/证书有效期；`procedures` 手续检查；`personnel` 组织架构 SVG；`resume` 简历 PDF；`procedures` 时间轴/流程图；CeTZ 工程图与 AntV 12 类样例；暗标/长文本未完成 |
| R0 缺陷修复 | 完成 | P0-01 矩阵错误/覆盖语义；P0-02 简历暗标公开投影；P0-03 平面标定/单位/洞；P0-04 评分封顶/互斥上限；P0-05 旧产物清理 |
| 审计整改 T01–T06/T11 | 完成 | T01–T03 正式导出默认 fail-closed、`review-plan`/视觉审核/评分/响应矩阵/页码索引/配置严格解析与哈希绑定、视觉审核 v2（document+visual、PDF SHA、逐页 PNG、`reviewer`、synthetic 拒绝）、`bid_mode` 强制（`unknowns` 仅 `image_unscanned` 豁免）、事务发布与 public/internal manifest 分离、`draft` 隔离；T04 文字型排版校准完成：`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符，Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt（容差 ±0.5pt，字号 ±0.1pt），PDF 几何检查写入 build report `typography_checks`，未校准字体使用 `word_multiple` 时显式报错；T05 Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义；T06 wheel force-include schemas/templates/skills、`resources.resource_root` 包内优先/源码回退、仓外 venv 双模式构建验证；T11 安装 manifest sha256、修改文件保留、路径/符号链接防护、`--force` 备份 |
| 5 文字型 Typst | 进行中 | `build --mode document` 配置化模板、5 套 profile、20 个组件、章节合并、PDF 校验；Markdown 支持域与显式拒绝、构建后结构对账、Typst 注入转义已实现；`style-import` 映射历史 DOCX 基础样式；T04 已完成（`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符，Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt，容差 ±0.5pt、字号 ±0.1pt，PDF 几何检查写入 `typography_checks`）；未校准字体使用 `word_multiple` 时显式报错；复杂样式继承、图表资产、跨页续表、性能未完成 |
| 6 图片型 Typst | 进行中 | `build --mode visual` 16:9 页面组装与校验；30 类版式组件、5 套主题；Markdown 支持域/结构对账/注入转义与 wheel 双模式构建已验证；`style-import` 映射历史 PPTX 页面与字体样本；旧 PPTX 母版/主题色深复刻、多尺寸、图片资产未完成 |
| 7 评分与专家评审 | 进行中 | `score` 汇总评分（严格解析与哈希绑定）；`review` 分角色任务与 P0/P1 闸门，视觉审核 v2（`--reviewer/--synthetic/--mode`）；真实工程专家签认、专家意见/整改复评未完成 |
| 8 PDF 审核与交付 | 进行中 | `export` 默认 fail-closed 闸门、事务发布、public/internal manifest 分离、`draft` 隔离、哈希/内部记录；视觉审核 v2 人工逐页回填；`anonymity` 与导出前暗标排查（`bid_mode` 强制）；自动视觉缺陷识别、PDF/A、真实工程签认未完成 |
| 9–10 | 未开始 | 按任务书顺序推进 |
| 11–15 | 可选/条件性 | 多格式原生编辑、商业格式、三维与模型协同、AntV 信息图；未完成验证前不得宣称支持 |

每次阶段推进后更新本表，并在 `docs/development-status.md` 记录阻塞项。

## 硬性约束（摘自任务书，执行时不可绕过）

- 事实源优先：招标文件、补遗、图纸、清单、企业及人员真实资料；不得编造规范条文、业绩、证书、审批状态。
- 关键数据必须可追溯到 `Source`/`Evidence`；假设、冲突、未知显式标注，禁止把假设写成已确认事实。
- 确定性计算（CPM、资源、几何、评分汇总、PDF 检查）由 Python 脚本完成；模型负责语义理解与写作，不能覆盖程序校验失败。
- 两种技术标均直接以 Typst 编译 PDF；不引入 PPT Master、Office 转 PDF 主链路。
- 不做自动报价、自动报名、自动投标、自动代签、跨投标人相似度规避。
- 真实投标资料、人员隐私、证书、图纸不入公开仓库、日志、测试样本或外部服务。
- 未实现的能力必须显式报错或标记 `not_implemented`，不得假装成功；测试不得删除断言或吞异常。
- 输入目录只读；所有写入限定在项目输出目录内，做路径安全检查。

## 开发约定

- Python `>=3.11`，源码布局 `src/tenderblueprint/`，包管理用 `uv`。
- 运行测试：`uv run pytest`；CLI：`uv run tenderblueprint --help`。
- 任务书指定的统一 CLI 命令仅在真实实现并测试后才写进使用文档。
- Typst 版本固定记录于 `docs/compatibility.md`（当前 PoC 使用 0.15.1）。
- 每完成一个可验证的改动：更新测试/文档 → `git add` → 中文原子提交。本仓库按用户要求自动推送到 GitHub（`.git/hooks/post-commit`）。
- 提交前检查 `git status`，确认无真实投标资料、密钥、大体积生成物进入仓库。
