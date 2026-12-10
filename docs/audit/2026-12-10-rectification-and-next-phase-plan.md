# TenderBlueprint 仓库审计、整改方案与下一阶段任务书

- 审计日期：2026-12-10（UTC+8）
- 仓库：[hayashishungenn/tenderblueprint](https://github.com/hayashishungenn/tenderblueprint)；默认分支 main；MIT；0.1.0 Alpha
- 固定审计快照：[3952029aed5d492ea5b7b667e76094997ea9537e](https://github.com/hayashishungenn/tenderblueprint/commit/3952029aed5d492ea5b7b667e76094997ea9537e)
- 主需求：[正式任务书及 v4.2/v4.3 增补](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/docs/requirements/tenderblueprint-taskbook.md)。本文规定下一阶段执行次序与新增验收门，不废止此前需求。
- **最新用户确认：文字型标书默认 A4 纵向、正文宋体五号（10.5 pt）、1.25 倍行距、首行缩进两个汉字；最终验收以 PDF 的实际呈现为准。** 这属于用户偏好的常规格式，并非全部招标项目的法定统一格式；项目招标、补遗及明确授权格式优先。图片型仍默认 16:9，单独设置视觉字号。

## 1. 执行摘要

当前结论：核心链路已有合成项目贯通，尚不能宣称可无人复核地正式投标。下一阶段应集中于正文、版式与交付安全，而非增加新 CAD/BIM 接口。

1. 已具备配置化双模式 build、A4 组件、30 类视觉版式、5 套视觉主题、评分、评审、导出、基础历史样式提取、要求候选导入、单日历及有限资源平衡。不重复实现已存在的模块。
2. 正式导出允许关闭逐页审核、暗标扫描；坏 JSON 可能被当作无阻塞；仅渲染文字 PDF，且审核未绑定完整双模式 PDF 哈希。先修交付安全缺口。
3. 正文仍有 Markdown 结构损失、行距误映射、首段缩进、硬编码标题和封面等风险。立即落实宋体五号、Word 等效 1.25 倍行距、首行缩进两个汉字的 PDF 实测验收。招标格式必须可覆盖预设。
4. 12/10 页合成案例、30 种版式编译测试以及 100/300/500 页性能记录有价值，但尚缺真实工程正文、历史内页视觉基准、双模式逐页实审与独立评分验证。
5. CI、wheel 资源打包、三平台/Harness 实测、依赖与隐私审计及版本发布仍需补齐。

审计性质：通过授权 GitHub API 对 main 可达历史、完整文件树、关键源码、模板、测试、文档进行静态审查。当前容器不在 Git 工作树内，git ls-remote 因 github.com DNS 无法解析失败，不能 clone、pull --rebase、运行项目、扫描全部 Git 对象或渲染页面。以下问题均标注静态证据和复现方法；不将仓库历史 207 passed 写成本轮测试结果。未读取本地未提交内容，不声称完整 push 事件历史、全量漏洞或所有文件均已审计。

## 2. 仓库档案、贡献规范与历史

| 项目 | 事实及限制 |
|---|---|
| 身份与权限 | 已认证账号 hayashishungenn，仓库返回 push/admin 等权限；不记录凭据。 |
| 默认分支 | main；分支列表 protected=false，rulesets 可见列表为空；详细 protection API 返回 403，无法核实所有继承规则。以 GitHub 实际写入权限和保护判定为准。 |
| 创建及时间跨度 | 创建 2026-12-09 04:36:47 UTC；可达提交从 12-09 04:36:36 至 12-10 01:12:31 UTC，约20小时36分。 |
| 提交分页 | main commits 第1页100条、第2页6条，总计106。此为可达提交，不等同106次 push 或实际人时；未取得强推/删除历史或所有事件记录。近6个月覆盖全部可见历史；无12个月以上历史。 |
| 分支/PR/Issue/Release | 1条可见分支；all PR、all issue、release 集合均为空。tags 接口被限制、refs/tags 返回404，tag 总数待确认。 |
| CI | Actions runs total_count=0；快照完整树未见 .github/workflows；workflow 列表 API 受限。不能推断此前所有本地测试情况。 |
| 贡献与安全规范 | [AGENTS.md](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/AGENTS.md)、[README.md](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/README.md)、LICENSE、ADR；树中未见 CONTRIBUTING、CODEOWNERS、SECURITY 文件。AGENTS 规定 uv、原子提交、本地 post-commit 推送（钩子本身未验证）。 |
| 技术栈 | Python >=3.11、uv.lock、hatchling、jsonschema、pypdf；选装 python-docx/python-pptx/openpyxl/ezdxf/Shapely/pypdfium2；Typst 0.15.1（项目记录）；可选 Node/AntV、Tesseract/pdftoppm。见 [pyproject](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/pyproject.toml)。 |
| 目录 | src/tenderblueprint/{ingest,requirements,planning,engineering,graphics,typesetting,evaluation,quality,workflow,interchange}；schemas、templates/document、templates/visual、skills、scripts/{e2e,perf,research}、examples、tests。 |
| 命令 | doctor/init/ingest/req-import/analyze/plan/draw/personnel/resume/procedures/build/style-import/score/review/anonymity/export/status/validate；README 声明18个。运行时以实际 CLI help 为准。 |
| 历史验证 | [状态记录](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/docs/development-status.md#L1-L25)：207 passed；12页A4+10页图册；[README](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/README.md#L84-L90)：100/300/500页合成正文约4.17/7.24/11.26秒。非本轮复跑、真实工程性能或视觉签认。 |

### 2.1 提交演进（UTC）

| 时间 | 关键提交 | 结果 |
|---|---|---|
| 12-09 04:36 | [4cbce95a6f56](https://github.com/hayashishungenn/tenderblueprint/commit/4cbce95a6f56) | 初始化 |
| 05:53–06:01 | [d3daae38cc3c](https://github.com/hayashishungenn/tenderblueprint/commit/d3daae38cc3c)、[611b4b6b4678](https://github.com/hayashishungenn/tenderblueprint/commit/611b4b6b4678) | CLI、Schema、输入解析 |
| 11:33–12:53 | [0eaf1d0658b0](https://github.com/hayashishungenn/tenderblueprint/commit/0eaf1d0658b0)、[4e0cc3da99ac](https://github.com/hayashishungenn/tenderblueprint/commit/4e0cc3da99ac) | 计划、人员、手续、AntV/CeTZ |
| 13:24–13:39 | [9cd9e7105e0e](https://github.com/hayashishungenn/tenderblueprint/commit/9cd9e7105e0e)、[a2c08e62214e](https://github.com/hayashishungenn/tenderblueprint/commit/a2c08e62214e) | R0 五类整改基础实现 |
| 13:49–16:58 | [6ca2a37bc401](https://github.com/hayashishungenn/tenderblueprint/commit/6ca2a37bc401)、[83bc333b9e58](https://github.com/hayashishungenn/tenderblueprint/commit/83bc333b9e58)、[a93e1a291ecc](https://github.com/hayashishungenn/tenderblueprint/commit/a93e1a291ecc) | 双模式 build、页码映射、A4组件 |
| 17:08–18:22 | [903e6fde1139](https://github.com/hayashishungenn/tenderblueprint/commit/903e6fde1139)、[6710968a2367](https://github.com/hayashishungenn/tenderblueprint/commit/6710968a2367)、[8a299068eed7](https://github.com/hayashishungenn/tenderblueprint/commit/8a299068eed7) | score/review/export、30版式 |
| 22:51–23:01 | [d9d1daeb534d](https://github.com/hayashishungenn/tenderblueprint/commit/d9d1daeb534d)、[fb57bdbe5c99](https://github.com/hayashishungenn/tenderblueprint/commit/fb57bdbe5c99) | 规模性能、合成E2E |
| 12-10 00:04–01:12 | [b8569743a50e](https://github.com/hayashishungenn/tenderblueprint/commit/b8569743a50e)、[9e4c0f4139a2](https://github.com/hayashishungenn/tenderblueprint/commit/9e4c0f4139a2)、[541c03fcfe5f](https://github.com/hayashishungenn/tenderblueprint/commit/541c03fcfe5f)、[6dfc7e06579b](https://github.com/hayashishungenn/tenderblueprint/commit/6dfc7e06579b) | 安装、样式、要求导入、日历及资源、暗标检查 |

全部106条提交按标题浏览。高频变更区为 CLI、排版、评审导出、计划和随后的状态文档（定性；未逐个统计 diff、代码 churn、返工率）。大量短时间提交提升可审查性，亦会产生重复状态文档漂移。R0 和后续审核缺口说明测试数量不是生产验收。AGENTS 尚称 Phase9–10 未开始，而状态文档记录 Phase9 合成贯通；性能已记录但状态仍列未完成；版本仍写 v4.1。后续以单一能力清单生成或校验文档状态。暂无长期未解 issue 或失败 CI 可供分析；勿虚构。

## 3. 问题与差距矩阵

P0：正式交付/发布前必须消除；P1：beta 生产质量与研发效能；P2：可延期或条件性扩展。静态缺陷用负例复现后修根因；风险项不得被误报为已证实漏洞。

| ID | 优先级 | 现状与固定证据 | 标杆、差距及影响 |
|---|---|---|---|
| A01 | P0 | [quality/export.py 63–124](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/quality/export.py#L63-L124)：require_visual_review 默认 false；坏 review JSON 置 {}；正式只检验报告存在和 blockers 字段 | fail-closed 门禁不足；损坏/未完成/过期审核可能放行。 |
| A02 | P0 | [evaluation/review.py 109–152](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/evaluation/review.py#L109-L152) 仅 document 渲染；[visual_review.py 40–57](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/quality/visual_review.py#L40-L57) 按页号更新；[render.py 37–48](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/quality/render.py#L37-L48) 仅图像哈希；[E2E 56–80](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/scripts/e2e/run_phase9_demo.py#L56-L80) 自动标 reviewed | 双模式页号/文件/版本未充分绑定；合成 E2E 证明状态通路，不证明视觉审查。 |
| A03 | P0 | [export.py 126–177](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/quality/export.py#L126-L177)：坏配置 anonymous=false，扫描可选，机器匿名仅 document；[anonymity.py 219–262](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/quality/anonymity.py#L219-L262)：异常后空文本/跳过；附件只检查名称 | 扫描范围不全及失败不显式；暗标身份漏查风险。 |
| A04 | P0 | [export.py 153–222](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/quality/export.py#L153-L222)：逐个复制到 public，再写 manifest；public 与 internal 使用同份 manifest（含 name/project_id/source/内部诊断字段） | 第二个PDF失败可留下先写文件；旧正式文件、内部信息及项目名可能混入发布目录；需事务发布、公开字段最小化。 |
| A05 | P0 | [document.py 108–145](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/typesetting/document.py#L108-L145)：Markdown 表格图片原样保留，四级以上标题压为三级；[387–395](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/typesetting/document.py#L387-L395)：conversion_warnings 为 warning | 正文语义、图片、层次可能损失仍进入正式文件；不得以编译成功代替内容完整。 |
| A06 | P0 | [traditional.json](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/templates/document/profiles/traditional.json) 宋体10.5、line_spacing 1.55、2em；[base.typ 38–63](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/templates/document/base.typ#L38-L63) 将 line-spacing 直接乘 1em 当 leading，标题字号和粗体固定；[74–90](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/templates/document/base.typ#L74-L90) 固定封面；[style_map.py 9–29](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/typesetting/style_map.py#L9-L29) 忽略 Word 原行距 | 与用户新指定默认 1.25 倍、Word 等效行距、招标禁加粗/禁封面等规则可能不符；必须在PDF实测，严格配置不满足则阻断。 |
| A07 | P1 | [tests/test_document_components.py 58–90](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/tests/test_document_components.py#L58-L90) 主要检查文字、页数/profile；[test_visual_layouts.py 21–82](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/tests/test_visual_layouts.py#L21-L82) 30页编译和部分文本 | 缺逐页视觉基准、长内容与主题组合、实际正文密度、字号/基线/缩进几何检查。 |
| A08 | P0（发布） | [pyproject](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/pyproject.toml) wheel 只配置 src/tenderblueprint；[schema.py 19](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/schema.py#L19)、[document.py 57–78](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/typesetting/document.py#L57-L78)、[visual.py 49–50](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/src/tenderblueprint/typesetting/visual.py#L49-L50) 依赖源码仓库外部目录 | 从源码可用不等于 wheel 安装可用。独立安装缺 schemas/templates 风险需实证。 |
| A09 | P1 | [scripts/install.py 77–103](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/scripts/install.py#L77-L103) 卸载按清单路径删除，未对文件实际哈希复验 | 用户安装后改过的 Skill 文件可能被删除；安全路径、修改保护、原生 Harness 测试需补齐。 |
| A10 | P1 | 无 workflow、Actions runs=0；[pyproject](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/pyproject.toml) 锁、extras、依赖版本；[README 22–34](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/README.md#L22-L34) 单机环境 | 无跨系统独立构建验证、覆盖率、漏洞/许可扫描、版本发布记录；不等同存在已知 CVE。 |
| A11 | P1 | [development-status](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/docs/development-status.md) Phase2/3/4 限制；已有 req-import、单日历、有限资源平衡、FS/零时距AOA | 复杂评分表、补遗、图纸/清单单位、工序证据及长文本资产未贯通；不能宣称完整自动策划。 |
| A12 | P1 | README、AGENTS、状态与实际 commit 有漂移；无PR/Issue/Release；[README](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/README.md) 性能历史记录 | 缺统一状态、基准环境及回归门、治理说明。 |
| A13 | P2 | [development-status](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/docs/development-status.md) Phase11–15 未开始 | 商业格式、BIM/点云、复杂优化延期；实际授权和环境为必要前提。 |

### 3.1 其他审计维度及待确认项

架构：Schema、CLI、确定性计算、排版、评审的分离方向正确；不换框架。需要统一 build/score/review/export 的依赖哈希和公共产物边界。代码质量：本轮抽读重点，不给全仓覆盖率、复杂度或安全分数。测试：存在 Typst 不可用即 skip（上述 tests）；CI 需分别报告 skip 与 pass。安全：检查不可信 Markdown/Typst、SVG、PDF、ZIP/Office、OCR、路径穿越、符号链接、执行权限、资源限制、网络外发、日志敏感信息；本轮未执行漏洞、秘密扫描或恶意输入。依赖/许可：MIT 主项目，第三方素材、字体、图标、AGPL/商业 SDK 独立评估；不得传播宋体字体文件、未授权标书、个人资料。性能：既有规模实测仅合成正文；另测图多、长表、真实数据及图册峰值内存，记录环境、失败和耗时。可观测性：记录 stage、error code、构建哈希、耗时、工具/字体版本、非敏感诊断；不上传工程文本。发布：需 clean-wheel 验收、兼容性矩阵、版本说明、回滚版本和责任人。

## 4. 外部标杆（访问/复核日期 2026-12-10）

可信度分级：A=官方规范/项目源代码与官方文档；B=可核查社区讨论，仅作故障线索；C=本项目推断或未实测候选。记录具体采用方式，禁止把参考仓库功能当成本项目能力。星数非质量证据，不编造排名。原任务书及 research 的102个仓库索引仍有效。

| 来源 | 证据等级 | 借鉴与限制 |
|---|---|---|
| [Typst 段落 API](https://typst.app/docs/reference/model/par/)、[排版教程](https://typst.app/docs/tutorial/formatting/) | A | leading 是额外行间距；Word 倍数不是等值 em；真实行盒、首行缩进和段落规则需验证。 |
| [Typst 测试规范](https://github.com/typst/typst/blob/main/tests/README.md)、[tytanic](https://github.com/typst-community/tytanic) | A | 页渲染参考图与语义测试结合，先用当前 pytest + PDF渲染即可，不强制新工具链。 |
| [Touying](https://github.com/touying-typ/touying)、[主题回归](https://github.com/touying-typ/touying/blob/main/.github/copilot-instructions.md)、[Releases](https://github.com/touying-typ/touying/releases) | A | 主题组件、主题回归和变更日志；复用机制，不强制引入演示动画。 |
| [SeaSlides](https://github.com/touying-typ/seaslides)、[主题路由](https://github.com/touying-typ/seaslides/blob/main/skills/seaslides-typst-slides-skill/templates/themes/README.md) | A | 页面计划、主题、编辑源码、质量检查；PPT Master继续排除，仅取直接 Typst PDF 路线。 |
| [现代中科院论文续表](https://github.com/Vncntvx/modern-ucas-thesis/blob/main/utils/continued-table.typ)、[同济排版参数](https://github.com/YeyouminTian/tongji-thesis-typst/blob/main/utils/typography.typ) | A（此前文件级核查） | 中文字号、基线距、续表题注、跨页表头；不同字体需实测，不套用论文样式；采用前确认许可与版本。 |
| [Tender-master 案例](https://github.com/railwise-cn/tender-master/tree/master/examples)、[ArchSight 工程标书写作](https://github.com/ArchSightLabs/archsight-aios/blob/main/skills/aios-tender-write/SKILL.md)、[工程项目认识 Skill](https://github.com/PengYuyan888/construction-technical-bid-project-understanding) | A（此前文件级核查） | 评分导向章节、事实台账、历史素材分级、专业工程认识；并非完整房建/机电施工成品库。 |
| [Tender-skills 正文规则](https://github.com/podcctv/Tender-skills/blob/main/skills/tender-bid-writer/references/human-bid-prose.md)、[YuduBid](https://github.com/liwg1995/YuduBid) | A（此前文件级核查） | 重点章节差异化深度、可执行段落、全文配图；无明确许可或 AGPL 的内容仅研究，不复制。 |
| [Reddit：倍数行距](https://www.reddit.com/r/typst/comments/1so3smx/onehalft_spacing/)、[表格跨页分组](https://www.reddit.com/r/typst/comments/1gfiibh) | B | Word 行距观感与 Typst 不同、表格分组分页问题；个人经验不能替代官方 API 或样本测量。 |
| [uv GitHub Actions](https://docs.astral.sh/uv/guides/integration/github/)、[uv 锁定](https://docs.astral.sh/uv/concepts/projects/sync/)、[PyPA wheel 规范](https://packaging.python.org/en/latest/specifications/binary-distribution-format/) | A | 锁定环境、矩阵、wheel/RECORD、clean install；避免源码相对路径假设。 |
| [Linux/XDG](https://specifications.freedesktop.org/basedir/latest/) | A | 配置、缓存、数据目录隔离；尊重各 Harness 实际目录、非 root 安装、卸载不删用户修改。 |
| [GitHub Actions 安全](https://docs.github.com/en/actions/reference/security/secure-use)、[pip-audit](https://github.com/pypa/pip-audit) | A | action 固定 commit SHA、最小权限、无秘密的 PR 测试、依赖漏洞审核；扫描结果待执行。 |
| [Cisco Duo admin roles](https://duo.com/docs/admin-roles)、[Duo policy](https://duo.com/docs/policy) | A | 本地 Skill 没有已知 Duo 平台依赖；语境未指定具体 Duo，暂按 Cisco Duo 安全治理参考角色最小权限、操作审计，非集成要求；若指 Linux Duo 等平台须另确认，不虚构兼容。 |
| [Kaggle datasets](https://www.kaggle.com/docs/datasets)、[Kaggle notebooks](https://www.kaggle.com/docs/notebooks)、[HF repository cards](https://huggingface.co/docs/huggingface_hub/en/package_reference/cards)、[HF model cards](https://huggingface.co/docs/hub/main/model-cards) | A | 本项目不训练模型；借鉴样本版本、数据来源/许可/限制、实验参数和评测报告。真实投标数据不上传；合成样本可本地发布，外部模型/数据非核心依赖。 |

## 5. 正文最终格式专项（用户新增要求，P0 验收）

### 5.1 默认 profile 与优先级

将 traditional 预设修成实际常规 Word 技术标观感。依据当前招标及补遗 > 用户已明确授权的项目样式 > 默认 profile；历史样本只参考，不可覆盖强制要求。发生冲突时暂停正式输出并列明条款。设置实际字段、来源和解释，不以模糊 line_spacing 数字同时表达固定值、倍数与 Typst leading。

| 属性 | 常规文字型默认 | 实际 PDF 验证 |
|---|---|---|
| 正文纸幅 | A4 纵向 | MediaBox/CropBox 及方向；招标指定优先 |
| 正文中文字体 | 宋体（SimSun，使用合法安装版本；不随包分发字体） | 检查实际 glyph 对应字体、字体嵌入/许可、无缺字及错误回退；缺字体明确阻塞严格正式交付 |
| 正文字号 | 五号 10.5 pt | 从 PDF 文本对象测实际字号；建议容差±0.1pt（仅测试测量误差，不放宽招标） |
| 正文行距 | 1.25 倍 Word 等效行距 | 同字体、同字号的 Word 1.25 倍行距对照 PDF；测同段连续基线间距和跨段段距，建议±0.5pt测量容差；不将 1.25em leading 或 13.125pt 硬编码当 Word 倍数 |
| 首行缩进 | 两个汉字，2em，五号时名义约21pt | 首行相对同段第二行横向差；段后首段、标题后首段、跨页续段分别检查；避免空格凑缩进；列表、标题、表格、题注等按独立规则 |
| 对齐 | 正文两端对齐（建议默认） | 实际段落对齐、中文标点和英文数字混排；招标规则优先 |
| 页边距/段前段后/标题/图表 | 暂沿用现有项目预设或招标配置，不把用户未指定数值当强制要求 | 单独配置/测量；按项目确定是否允许封面、目录、页码、页眉、加粗、颜色、插图 |
| 16:9 图册正文 | 维持独立视觉 profile | 不强制宋体五号或1.25倍；由工程图册可读性和招标要求决定 |

实现重点：修改现有 schemas/document-config.schema.json、templates/document/base.typ、profiles/traditional.json、typesetting/document.py 与 style_map.py；先读实际 schema/default/merge 顺序，必要时做小型向后兼容迁移。行距需区分 multiplier、exact、at-least 或实证支持域；读取 DOCX 时分辨 Word 行距规则与样式继承，不拿缺值 1.55 假装导入成功。以已授权 Word 制作的代表页/已有 PDF 作校准，正文段落样本包含汉字、英文型号、数字、单位、中文标点、表格前后段落、标题后的第一段、多段连续正文。Typst 官方 API 的 leading 为行盒额外间隙；按实际字体度量和 PDF 基线测量确定参数。首行缩进确保标题后首段也按用户需求执行（使用锁定版本实际支持的 API，经测试）；不可假定 first-line-indent 的所有场景行为相同。

验收在最终 PDF，而不是 profile 字段、Typst 源码、截图或生成过程的宣称。程序记录正文样式、font/size/baseline/indent 测量、来源、PDF哈希及人工确认；标题、图表、页眉等非正文文本单独分类，避免误判。传统默认、严格暗标、招标另有固定25/28磅等三类测试至少各一套；颜色、目录、封面、标题粗体按项目验证。缺少合法宋体或 Word 参考时不假称已达到等效效果，记录待核；开源 CJK 字体替代仅经用户和招标许可并明确披露。最终正式成果为直接 Typst PDF，不要求中间 DOCX/PPTX。

### 5.2 真实正文与页面参考库

执行 v4.3 五专业样本目标（房建、市政、机电暖通、消防电气、装修改造各至少两份合法参考，分章或整本均登记），先做暖通/机电。用户历史 Word/PPTX/PDF 内页仅本地使用，去除旧项目事实、承诺、身份；公开案例多为指南或监测/测绘项目，不是足量施工标书。建立 sample_id、专业、来源、许可、版本、页数、格式、内容深度、可复用结构、禁止复用事实及图表清单。没有获授权完整案例时明确缺口，不将合成样例冒充真实优质标书。原图纸、清单、评分项、事实、正文、图表与最终页码关联；重点章节写清施工对象、部位、工序、技术控制、责任、记录、验收与风险；禁止靠空话、重复段落或机械填页数达标。

## 6. 整改方案及可直接转 Issue 的 WBS

以下为下一阶段工程任务，不在本次文档提交中修改代码。工时为估计有效 Agent+工程复核工作量，非承诺日历时长。角色为责任分工而非虚构已分配人员。所有任务：先读 AGENTS、git status/branch/diff、相关测试和版本，复现红灯，最小修复，回归后原子提交；已有用户修改不得覆盖。公共契约调整须 ADR、迁移和向后兼容说明。每项 Issue 正文包含证据、范围、验收、依赖、回滚；建议标签仅建议，不自动创建 Issue/标签。

| 任务/Issue 建议标题 | P级/角色/工时 | 具体动作与验收 | 依赖/回滚 |
|---|---|---|---|
| T01 `fix: formal export fail-closed and bind artifact hashes` | P0；后端+QA；6–10h；bug,delivery | A01。修改 quality/export.py、review.py、report.py、相关 schemas/tests；正式默认强制审核，严格解析所有记录，验证 blockers、未知/缺证据、实际文件哈希与当前输入/配置/页码索引，不能靠文件存在放行。坏JSON、空对象、无评分、旧PDF、修改输入、未知状态全部非零退出；草稿显式隔离。 | 无；独立 commit；回滚后禁止正式发布，非降级放行。 |
| T02 `fix: review every document and visual page` | P0；排版+QA；5–8h；bug,review | A02。review.py/render.py/visual_review.py、CLI、tests；每个模式及 PDF 哈希+页号+渲染哈希唯一键，全部页覆盖、重复/越界/未知/拒绝阻断；记录审查人/方式/时间/问题及复核，修改PDF使旧结论失效。E2E 自动回填只能标 synthetic mock，不冒充人工视觉终审。 | T01契约；撤销失效记录，不伪造 reviewed。 |
| T03 `fix: enforce anonymity policy and transactional public export` | P0；安全+QA；6–10h；security,delivery | A03/A04。export.py/anonymity.py/pdf.py/测试；从招标明暗标 policy 同时约束两模式，坏/缺规则不默认为明标。异常/图片文字/嵌入对象/隐藏内容未审报告 unknown，阻断严格正式交付；检查最终文件名、meta、书签、对象、附件及真实可见图像。先暂存全套验收再发布；公开 manifest 最小字段，内部单独保留；旧正式成果标记失效而不误发。测试第二PDF失败、同名、恶意输入、扫描异常、身份样本、输出路径/符号链接，public 无部分提交或私密字段。 | T01/T02；暂存失败清理，旧已审核版仅内部保留。 |
| T04 `feat: calibrate actual PDF Song 10.5pt 1.25 spacing and indent` | P0；Typst+排版审核；5–9h；typography,document | A06、§5。改传统profile、schema、base.typ、style_map.py、document.py；建立 Word 参考页和 PDF 自动几何检查，宋体五号、1.25倍实测、首行2汉字（含标题后首段）；字体缺失阻断，招标规则覆盖，固定行距与倍数分离；禁封面/目录/粗体等严格格式负例。 | 合法本地宋体与参考PDF；不能获得则如实阻塞；保留旧profile用于已明确选定的历史项目，不默认沿用错误映射。 |
| T05 `fix: preserve Markdown content and asset semantics` | P0；内容+排版；6–10h；bug,document | A05。document.py/visual.py/组件/测试；选最小可验证转换方案或结构化正文组件，支持嵌套列表、标题1–6（招标允许时）、表格、合并/续表、图片/题注、特殊字符与代码；不支持语法显式阻断/待审，绝不静默保留成错误正式文本。构建后验证预期文本、表格数/图数、ID和页码，输入内容与输出对应；防不可信 Typst/Markdown 指令及路径逃逸。 | T04样式；新旧输入兼容测试，拒绝不支持而不是吞异常。 |
| T06 `test: install clean wheel with all runtime resources` | P0（发布）；发布工程；4–7h；packaging | A08。pyproject、schema资源、templates、install脚本；构建 wheel/sdist，在仓库之外独立 venv 装 wheel（不带 editable/PYTHONPATH），运行 doctor/init/validate/build 双模式；检查资源文件与许可，修包内资源定位，生成产物校验哈希；不把项目绝对路径写入安装包。 | T04/T05；发布失败不发 tag，旧版保留。 |
| T07 `test: add per-layout visual goldens and real-body typography fixtures` | P1；视觉设计+QA；8–14h；typography,test | A07。现有20组件/30版式/5主题逐项实测，普通、长文、极值数据、缺图、缺字体、窄幅、暗标和连续章节；固定渲染器/DPI/字体，金标准人工核准，变更显式审查。PDF 无溢出/重叠/截断/孤题/异常空白、续表题注正确，全部预期节点/参数可检索；不得以新增空框增加模板计数。 | T02/T04/T05；基准有版本，禁止自动覆写失败图。 |
| T08 `feat: benchmark authorized construction tender chapters` | P1；工程总工+内容Agent+QA；10–18h；content,benchmark | §5.2。优先机电暖通真实结构案例，至少两类工程（建议暖通改造、房建）+严格暗标。原始招标/补遗/图纸/清单→brief→正文→A4/图册→逐页审查；首个实用章节建议12–20页A4、10–15页图册，仅测试范围；一套整本项目后再扩专业。评分要点100%登记或显式阻塞，重要数值和来源100%可定位；人工确认专业正确。 | T01–T05/T07；缺真实资料用合成并标识，不假称真实验收。 |
| T09 `feat: strengthen source table and addendum traceability` | P1；解析+工程；6–12h；ingest | A11。沿用 req-import 和 evidence/criteria，不绑模型API；验证跨页合并评分表、OCR不确定性、补遗差异、清单单位/区域重复编码；来源页、单元格、原文、版本冲突均可审计；以人工金标准覆盖全部强制和否决要求。 | T08提供样例；替换解析器只经PoC，原文件只读。 |
| T10 `test: add supported platform CI and vulnerability/license gates` | P1；CI+安全；5–9h；ci,security | A10。新增 workflow（开发阶段），Ubuntu/Windows/macOS Python 3.11 与实际支持的高版本，uv locked，明确安装 Typst 固定版和授权字体；核心测试+专项+E2E+wheel，skip单独报告，coverage先建立基线再设不回退门。pip-audit/许可证/秘密扫描（含可达历史；输出不显示密钥）、依赖变更审查、最小权限、Action固定SHA。漏洞未实测前不报零；高危未解决不得发布，例外有说明/到期/签认。 | T06；CI失败阻断release，不删断言。 |
| T11 `fix: preserve modified skills and verify harness install` | P1；跨平台+QA；4–8h；install | A09。install.py 清单哈希验收，修改过的文件保留并报告；路径逃逸、软链接、冲突、dry-run、升级/卸载/回滚测试；ZCode、Codex、Claude Code、OpenCode 至少实测用户常用两个 Harness，其余记录待验；Linux遵守XDG/各工具目录、macOS/Windows不硬编码。 | T06/T10；不覆盖用户技能。 |
| T12 `docs: establish release checklist and capability registry` | P1；维护者；3–5h；docs,release | A12。统一能力/状态来源或校验README/AGENTS/SKILL/compatibility/status与 CLI；建立 CHANGELOG、贡献、安全报告渠道、issue模板和版本边界；记录性能/失败/支持版本，beta release 需人工签认、校验和、回退上一已验证版本。 | T01–T11；文档可单独回滚，不伪造 release/保护。 |
| T13 `feat: extend supported planning and optional format adapters` | P2；工程/集成；后续单独估算；enhancement | A11/A13。保留现有日历和FS/零时距AOA支持域，新增多日历、资源优化、DXF/MSPDI/XER、三维等需原任务书验收；商业接口须授权/真实软件，不能承诺所有格式读写。 | 核心 beta 后，独立 ADR/PoC。 |

Issue 正文通用格式：**问题/证据**（以上固定链接）→**范围与非目标**→**复现步骤**→**具体文件与改动**→**验收清单**→**依赖与责任人角色**→**风险与回滚**。标题和标签按各任务建议；本次不创建真实 Issues，以免影响现有开发安排。

## 7. 下一阶段里程碑、KPI 与验收门

目标：发布可由 Harness 调用、在真实工程项目上经审核生成文字型及图片型 PDF 的 beta。非目标：全自动无人专业签审、所有商业原生格式、BIM全栈、任意投标文件100%自动理解、训练专有模型；不做自动投标/报价/代签，不采用 PPT Master。当前重点正文格式和质量。

| 里程碑 | 任务 | 工时/交付 |
|---|---|---|
| M0 安全门与格式 | T01–T05 | 28–47h；所有P0正式交付负例通过；用户默认宋体五号1.25倍缩进2汉字PDF样板 |
| M1 安装及工程化 | T06、T10、T11 | 13–24h；clean wheel、三平台矩阵、至少两个真实Harness |
| M2 正文质量与参考 | T07–T09 | 24–44h；实用连续章节、两类工程+暗标样板、视觉和证据基准 |
| M3 beta 候选 | T12及整体验收 | 3–5h外加人工审查与缺陷修复；release checklist与可回滚版本 |
| M4 扩展 | T13 | 另行评估；不阻塞beta |

合计估计68–120小时有效工作量（不含外部授权等待、实审及未知返工；可分工并行，不能按提交数量换算实际时长）。建议先做M0，M1与M2在无契约冲突时并行。以下指标为下一阶段目标，并非已达成：

- 交付安全：P0 负例100%阻断；正式 PDF 的 build/score/response/review/视觉/匿名/最终文件哈希全链可核验；0 个未解决P0/P1；每种输出的实际页数与已审核页数完全一致。
- 正文格式：常规A4实际宋体五号（10.5pt）、Word等效1.25倍、首行两个汉字；按§5验收实际PDF字体/字号/基线/缩进。招标规定的格式项100%核验或明确阻塞；未检测到字体不能冒充通过。
- 内容与排版：20类组件、30版式、5主题都有可复核回归；0个未经授权的内容遗漏、溢出/截断、错页、图文数据冲突；全部必需评分项登记或显式阻塞。人工签认至少2类工程+暗标；未获真实资料时不得冒充达标。
- 可复现：锁定编译器、字体、数据版本、依赖、模板与资产哈希；固定样本重复构建语义与视觉一致；若PDF二进制受时间戳等影响说明可复现等级，禁止声称字节一致。
- 测试/发布：先复跑207项历史测试及新增负例；不能仅追数量；核心CI无失败，skip明确；初次测coverage后设置不回退门；目标平台 clean-wheel 双模式通过，至少两个用户常用Harness原生验证。高危漏洞处置和字体/素材许可清单完成。
- 效能：记录100/300/500页混合正文和图多长表/图册的耗时、峰值内存、PDF大小、失败比例、模型调用次数/Token（如果实际可计量）；既有历史4.17/7.24/11.26秒不能当本轮SLA。建立基线后再设回归阈值（建议同环境时间或峰值内存退化超过20%需说明）。

### 7.1 执行及验证命令

当前已有仓库约定：在真实 checkout 检查 AGENTS、README、分支及 git status，核对锁定版本。最少执行：

```bash
git status --short
git branch --show-current
uv sync --locked --extra dev
uv run --locked pytest -ra
uv run tenderblueprint doctor
uv run tenderblueprint --help
uv run python scripts/e2e/run_phase9_demo.py
```

涉及 wheel 时在验证实际 uv 版本、构建命令及资源打包后运行 `uv build`，检查 wheel 清单、仓外安装及 CLI；覆盖率使用现有 pytest-cov（如 `uv run pytest --cov=tenderblueprint --cov-report=term-missing`）；漏洞扫描采用核实版本后的 pip-audit/等价工具，不添加非必要生产依赖。E2E 当前自动标记 reviewed 只作为合成流程，T02后按新契约分离模拟和真正审核；真实PDF必须逐页人工/获授权视觉模型审查。商业软件、OCR、可选插件测试环境不足明确记录。

### 7.2 风险、资源与沟通

| 风险/资源 | 应对与负责人 |
|---|---|
| 没有合法宋体/Word 校准页 | 用户提供本地授权环境或已导出PDF；排版负责人记录缺口；不分发字体，不静默替换。 |
| 无获授权历史工程标书 | 工程负责人提供脱敏本地样本及评分规则；仅合成数据进入公开仓库，明确真实验证待完成。 |
| 视觉模型不可用或工程资料外发 | 本地渲染+人工审查；外部服务须明确授权，默认离线，不假标 reviewed。 |
| 分页、模板与字体差异 | 以固定环境可重现基准+跨平台容差检验；严格招标规则优先，不盲目改字体。 |
| 复杂格式或依赖许可 | 维护者做最小 PoC/许可证复核，独立可选适配器；不因可选失败牵连核心。 |
| 状态/评分失效与多Agent冲突 | 统一 project-state/资产哈希，单一发布负责人，按模块分工、写入锁、审查 diff；不多人同时改成品。 |
| 缺 CI、下载失败或未授权分支 | 记录失败和原因，禁止绕过门禁；保留旧已验证版本；使用受保护分支的PR流程。 |

每一任务独立可验收并原子提交；记录基线、负责人角色、实际工时、测试/skip/失败、产物哈希及待确认项。每日开发记录更新一次，阶段完成复盘内容质量、排版、工时/Token、缺陷和未交付项。明确专业工程师和投标负责人最终签认职责；模型模拟评分不能替代真实评委或专业审核。对于实际施工方案的安全和专业计算仍按项目规范由相应责任人核验。

## 8. 审计证据与交付纪律

仓库元数据入口：[commits](https://github.com/hayashishungenn/tenderblueprint/commits/main/)、[branches](https://github.com/hayashishungenn/tenderblueprint/branches)、[issues](https://github.com/hayashishungenn/tenderblueprint/issues)、[pull requests](https://github.com/hayashishungenn/tenderblueprint/pulls)、[actions](https://github.com/hayashishungenn/tenderblueprint/actions)、[releases](https://github.com/hayashishungenn/tenderblueprint/releases)。源码链接固定审计 SHA，外部链接来自官方文档、GitHub文件及Reddit讨论；本次核查来源可访问性限于实际检索/连接器读取的文本和元数据，不宣称全部下游资产、二进制或链接逐一实测。研究和历史实测记录可从 [docs/research](https://github.com/hayashishungenn/tenderblueprint/tree/3952029aed5d492ea5b7b667e76094997ea9537e/docs/research)、[兼容性](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/docs/compatibility.md)、[主 Skill](https://github.com/hayashishungenn/tenderblueprint/blob/3952029aed5d492ea5b7b667e76094997ea9537e/skills/tenderblueprint/SKILL.md)复核。

本次只新增规划 Markdown，未修改代码、配置、数据、测试或 GitHub 仓库设置；未运行依赖审计、秘密扫描、项目测试、Typst 编译、实际PDF测量、全量历史 diff 分析。远端写入前重新确认 main HEAD；采用 GitHub Contents API 的文档原子提交（当前环境没有本地 checkout，不能执行 git pull --rebase；不声称执行），以父提交、远端 diff、文件内容及 HEAD 复核。若保护拒绝，按用户明确授权从最新基线建文档分支和PR，绝不绕过保护或强推。未来实际执行任务按 AGENTS 及用户约定，不擅自改业务接口、降低校验、删除测试、重写历史或扩展无关需求。
