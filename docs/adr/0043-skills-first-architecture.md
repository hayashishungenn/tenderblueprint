# ADR-0043：Skills 优先架构（一个 Skill 入口、业务手册、可选运行时）

- 状态：已采纳（S01 架构收口；任务书 `docs/requirements/2026-12-11-skill-first-rearchitecture-taskbook.md` §0、§1、§2、§11 S01、§12）
- 日期：2026-12-11
- 决策者：TenderBlueprint 开发（用户 2026-12-11 明确产品本意）

## 背景

现有实现以 Python CLI + Schema + Typst 模板为主体，Skill（`skills/tenderblueprint/`）
主要是能力清单与命令表。用户实际使用方式是：在本地 AI Harness（ZCode、Codex、
Claude Code、OpenCode、Antigravity 等）中以自然语言调用 Skill，由 Harness
读取招标资料、策划施工、写作、排版与检查。要求用户手工执行几十条 CLI、
手填几十份 JSON、打开源码仓库，与产品本意不符（v5 任务书 §0）。

同时，`src/tenderblueprint/` 的确定性计算库（CPM、多日历、资源平衡、RCPSP、
赶工、平面几何校验、评分汇总、PDF 几何检查等）已经过三轮审计整改与全量测试，
是可信资产。v5 任务书 §12 明确：本轮重整对象是产品入口、专业知识、历史参考、
业务编制方法与工具集成，不推倒稳定计算库与模板。

基线事实（S01 核对）：`main@f88531e` 的 CI（run 48587121339）为 failure——
wheel 仓外 doctor 因字体清单缺 Noto 家族退出码 1、compile job 在前置断言
（`pypdfium2.__version__` 不存在）失败、Ubuntu 两组各 4 项失败（doctor 字体、
跨页表分页边界钉死、缺字体时排版判定误判 failed、长文用例回退字体重叠）、
Windows 两组各 3 项失败（标题字体缺失致文本抽取缺字、长文用例）、macOS 两组
被取消。另有能力台账与 parser 不一致（`derive` 命令未登记）。本 ADR 的前置
工作是先修复这些真实基线失败（commit `1ecd1d7`），再谈架构迁移。

## 决策

### 1. 产品形态：一个 Skill 入口 + 业务手册 + 可选运行时

- 用户可发现的入口只有一个：`skills/tenderblueprint/`（主 `SKILL.md`）。
  专业子能力默认是 `references/` 中的独立业务手册，由主 Skill 路由、按需
  加载（渐进式加载）；只有独立触发或重复验证确有收益时才拆独立 Skill。
- `SKILL.md` 只保留必需规则、任务识别与路由、工具解析、输出契约、停机/
  恢复与审查门（目标 ≤250 行，以实测可执行性为准），不堆开发历史与命令全表。
- `src/tenderblueprint/`、Schema 与 Typst 模板作为**可选运行时**保留：
  需要确定性计算、精确绘图与 PDF 编译时调用；Skill 本身可读即可用于规划
  与写作指导。CLI 从「用户主流程」降为「后台工具与可审查契约」
  （`doctor`/`derive` 能力目录供调用前读取，不凭记忆虚构命令）。
- 不开发新 AI 应用、GUI、服务器、模型网关、账号体系或常驻服务；不内置
  模型供应商绑定（v5 任务书 §0、§9）。

### 2. 保留 / 迁移 / 冻结范围

保留（不重写，仅复验或增量扩展）：

- `src/tenderblueprint/` 全部确定性模块：ingest、requirements、planning、
  engineering、graphics、typesetting、evaluation、quality、workflow、
  interchange；含 CPM/多日历/资源/RCPSP/赶工/平面校验/评分/派生入口。
- `schemas/` 现有数据契约（最小扩展方可新增，不改既有字段语义）。
- `templates/document`、`templates/visual` 唯一维护源（正文组件、版式、
  主题与双模式 build），不向 Skill 复制第二套维护源。
- `scripts/install.py` 安装契约（manifest sha256、修改保护、备份、路径
  安全），`resources.py` 包内优先/源码回退定位，wheel force-include。
- 现有测试与 CI 门禁（含本轮迁移到 windows-latest 的 compile/wheel 真实
  编译门禁）；合同只增不减。

迁移/改造（S02–S08，见 `docs/architecture/skills-first-migration.md` 逐项清单）：

- SKILL.md 与 references 重组为业务手册（workflow、tool-usage、
  reference-library、tender-analysis、content-authoring、
  construction-organization、flow-construction、schedule-planning、
  labor-resources、site-layout、engineering-graphics、
  personnel-procedures、standards-index、discipline-index 及
  `disciplines/` 专业分册、typst-document、typst-visual、evidence-model、
  scoring-review、infographic、spatial-modeling）。
- `skills/tenderblueprint/scripts/` 增加薄调用器，解决安装后独立工程目录的
  运行时定位（当前 SKILL.md 的 `uv run tenderblueprint …` 假定仓库根目录，
  归 S03；S01 核对确认 SKILL.md 未引用任何 runner 脚本，本批次不新增，
  避免与 S03 契约设计冲突，清单中登记为 S03 新增项）。
- 本地参考库（S02）、规范与专业工艺知识（S04）、流水/资源/工程图衔接
  （S05）、双模式正文生产（S06）、评分评审闭环（S07）、跨 Harness 真实验收
  （S08）按 v5 任务书 §11 批次推进。

冻结（保留实现、按需调用，不宣称支持、不占用本轮工时）：

- 商业 SDK、原生 MPP/DWG、BIM/三维、PDF/A、真实目标软件（MS Project/
  Primavera P6）复验、真实专家签认。MSPDI/XER 仅最小切片自往返。
- 旧 DOC/PPT 后端、OCR 精细链路、图片资产等可选能力维持现状与限制声明。

### 3. 与旧 CLI / 审计的关系

- 旧主任务书（`docs/requirements/tenderblueprint-taskbook.md`）与三轮审计
  报告保留为历史需求、工具研究与缺陷证据。v5 任务书在产品形态、实现方式、
  开发次序上优先于旧任务书冲突规定；旧合同中的专业能力、双 PDF 质量、
  数据安全与合规要求继续有效。
- 已实现的整改（T01–T26、R3 系列）通过新基线复验即可，不重复开发；
  未关闭项（正式签审、图像身份、逐段格式、MSPDI 单位等）按原登记继续
  适用，不因架构重整而关闭或降级。
- 公开 CLI 契约不变：19 个命令（含 `derive`）保留，Skill 只是其调用协议
  的上层；`check_capabilities.py` 继续校验 README/AGENTS/SKILL/台账与
  parser 一致（S01 已补齐 `derive` 登记）。

### 4. 拒绝重写稳定计算库的理由

1. 已验证资产：CPM、多日历、RCPSP、排版几何判定等核心算法已由三轮审计
   整改（T01–T26、R0、R3）与 600+ 测试覆盖；重写等于重新引入同类缺陷，
   与「确定性计算由程序完成、模型不能覆盖校验失败」的硬约束冲突。
2. 缺陷定位在入口不在算法：基线 CI 失败全部来自环境/字体/文档台账层
   （doctor 字体清单、回退字体判定、分页边界断言、能力台账漏登记），
   算法结论无一被推翻。S01 的修复即按此定位最小修改。
3. 成本与风险：重写运行时需重建 Schema 契约、测试金标准与三平台 CI
   证据，工时远超 S01–S08 总估算（42–83h），且不产生用户可感知的价值；
   用户价值在 Skill 知识、参考库与编制方法（S02–S07）。
4. 可回滚：增量迁移保留每个原子提交的历史与旧公开契约，任一批次可独立
   验证与回退；大迁移目录只会放大合并与回归风险。

## 后果

- 正面：用户在任意具备本地文件/工具能力的 Harness 中以一句话调用一个
  Skill 完成投标编制；确定性计算与审计门禁原样保留；基线 CI 转绿后后续
  批次有可靠回归保护。
- 限制：运行时定位（安装后独立目录调用）与跨 Harness 实测未完成前，
  不宣称全平台支持（S03/S08）；本地参考库真实路径与规范现行性未核实项
  按 v5 §3/§4 显式登记，不冒充已读/已生效。
- 后续：`docs/architecture/skills-first-migration.md` 逐项登记保留/改造/
  新增/冻结状态与批次负责人；每批完成后更新该清单与能力台账。
