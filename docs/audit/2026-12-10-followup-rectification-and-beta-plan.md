# TenderBlueprint 第二轮代码审计、整改与 Beta 任务书

- 日期：2026-12-10，下午复审（UTC+8）
- 仓库：[hayashishungenn/tenderblueprint](https://github.com/hayashishungenn/tenderblueprint)；main；MIT；0.1.0 Alpha。
- 固定基线：[29298da28ca695947b54590d12b5d32cd9e9cbfc](https://github.com/hayashishungenn/tenderblueprint/commit/29298da28ca695947b54590d12b5d32cd9e9cbfc)
- 前次审计：[T01–T13 原报告](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/docs/audit/2026-12-10-rectification-and-next-phase-plan.md)，基线 3952029；前次文档提交 1ec07e3。
- 需求事实源：[主任务书 v4.1 + v4.2/v4.3 增补](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/docs/requirements/tenderblueprint-taskbook.md)。本次只规定未完成任务与新增回归门槛，不要求重做已完成模块。
- 文字型正式 PDF 继续使用默认 A4 纵向、宋体五号（10.5pt）、Word 等效 1.25 倍行距、首行缩进两个汉字；招标和补遗另有规定时覆盖默认。图片型默认独立 16:9。Typst 直接输出 PDF；PPT Master 继续排除。

## 1. 执行摘要

**下一阶段从功能扩展转入可交付质量收口。** 相比前次，主分支增加15个可达提交，主要整改已实现，CI 已创建，但两次工作流均失败。本轮不能把上一轮 T01–T06/T11 的实现重新列为从零开发，也不能依据本地通过数认定跨平台发布完成。

- T01–T03 已加入默认 fail-closed、双模式视觉审核/哈希、匿名政策、草稿隔离和事务发布；尚需针对未签审专家、图像身份和评审后变更做新的负例。
- T04 已实现宋体五号 Word 等效 1.25 倍排版，项目记录基线距17.03pt、缩进21.0pt。当前统计抽样不能证明每个正文段落字体/字号/行距均合规，仍需真实正文及反例验证。
- T05/T06/T11 已实现 Markdown 受控转换、包内资源、安全安装卸载；安装卸载与项目路径在 CI 实际回归。
- T09 已实现补遗候选校验及追溯，T13 已新增 MSPDI XML 最小切片，但 Microsoft 官方 LinkLag 单位与源码不符；严禁把自身往返正确当目标软件互操作正确。
- 先修复 CI、路径、正式交付及交换格式正确性，再完成真实工程正文、30版式/5主题的视觉验收和原生 Harness 发布。不新增 CAD/BIM SDK，直到核心 Beta 达标。

## 2. 审计范围、仓库档案及历史

### 2.1 环境、权限和证据边界

本轮实际检查容器当前目录为 /，不是 Git 工作树；git remote、status、branch 无本地 checkout 可用。实际执行 git ls-remote 时 github.com DNS 解析失败，故改用已授权 GitHub API 只读审计和单文件原子提交。未执行 git pull --rebase、项目测试、PDF 编译、字体测量或本地安全扫描；不声称已运行。远端账户身份 hayashishungenn，仓库 API 返回 push=true；main protected=false、可见 rulesets 空，详细 protection API 403，无法完整核实继承规则；遵从平台实际写入判定。

| 档案 | 结果 |
|---|---|
| main 历史 | 固定 SHA 分页100+22，122个可达提交；前次报告之后15个，compare ahead=15、behind=0、51个变更文件；不是122次推送或实际工作时长。 |
| 历史跨度 | 2026-12-09 04:36:36 UTC 至 2026-12-10 05:02:59 UTC，约24小时26分；最近6个月涵盖全部可见 main 历史，无12个月以上季度记录。 |
| 分支 | 7个可见分支：main、cc-delegate/cc-t05-markdown、cc-delegate/cc-t11-install、feat/t04-typography-v2、feat/t09、feat/t10、feat/t13。未逐个穷尽分支专有提交或已删除/强推历史。 |
| PR/Issue/Release | 查询 all PR/all issue/release 均为空；refs/tags 404，不能确定 tag 总数。无长期 issue 证据。 |
| CI | 2次可见 CI 均失败；最新 main 及 feat/t10 的各6个测试任务全部失败；安全任务均成功。见 §3。 |
| 技术栈/依赖 | Python>=3.11、uv.lock、hatchling、jsonschema/pypdf；可选 docx/pptx/xlsx/dxf、Shapely、pypdfium2；Typst 0.15.1（项目记录）、Node/AntV、Poppler/Tesseract。见 [pyproject](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/pyproject.toml)。 |
| 目录 | src/tenderblueprint/{ingest,requirements,planning,engineering,graphics,typesetting,evaluation,quality,workflow,interchange}；schemas、templates、skills、examples、scripts、tests、docs、.github/workflows/ci.yml。完整树未截断。 |
| 贡献规范 | [AGENTS](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/AGENTS.md)、[README](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/README.md)、MIT LICENSE、ADR；未见独立 CONTRIBUTING、CODEOWNERS、SECURITY、CHANGELOG。AGENTS 记录原子提交、uv及本地自动推送约定，钩子未验证。 |
| 测试历史 | [development-status](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/docs/development-status.md) 记录273 passed, 3 skipped；新 T09/T13 之后最新 CI 实测见下。不得将历史结果或跳过算作当前通过。 |

主分支历史链接：[commits](https://github.com/hayashishungenn/tenderblueprint/commits/main/)、[对比前次审计提交与本轮](https://github.com/hayashishungenn/tenderblueprint/compare/1ec07e3a2be4febfc3ec3764f838fefe4bc62ae0...29298da28ca695947b54590d12b5d32cd9e9cbfc)。可见完整主线历史已分页，不等同平台完整 push 事件。安全审计限制：未取得全部 Git 对象、全部源文件或所有二进制样本；以下是针对新增变更、关键代码和实际 CI 的增量审计。保留前一报告未关闭项，勿凭静态审查声称全仓无漏洞。

### 2.2 关键里程碑与变更热点

| 提交（UTC 2026-12-10） | 结果 |
|---|---|
| [d9393036d4ce](https://github.com/hayashishungenn/tenderblueprint/commit/d9393036d4ce)、[10052f8b146a](https://github.com/hayashishungenn/tenderblueprint/commit/10052f8b146a) | 安装清单哈希、安全卸载；Markdown 保真 |
| [b61a90993d6e](https://github.com/hayashishungenn/tenderblueprint/commit/b61a90993d6e)、[7dea22a8d215](https://github.com/hayashishungenn/tenderblueprint/commit/7dea22a8d215) | 正式导出/双模式审核、Markdown及wheel资源 |
| [a274640ecd82](https://github.com/hayashishungenn/tenderblueprint/commit/a274640ecd82) | 整改状态与能力边界 |
| [8ec4f5ba86c9](https://github.com/hayashishungenn/tenderblueprint/commit/8ec4f5ba86c9)、[6af5a5557ab4](https://github.com/hayashishungenn/tenderblueprint/commit/6af5a5557ab4) | 宋体五号校准及合并 |
| [980abcc91d5a](https://github.com/hayashishungenn/tenderblueprint/commit/980abcc91d5a)、[768864cd9c93](https://github.com/hayashishungenn/tenderblueprint/commit/768864cd9c93) | 三平台 CI/安全门 |
| [726e7a0d1aca](https://github.com/hayashishungenn/tenderblueprint/commit/726e7a0d1aca)、[237e644dcb91](https://github.com/hayashishungenn/tenderblueprint/commit/237e644dcb91) | 补遗候选追溯 |
| [28cc03956688](https://github.com/hayashishungenn/tenderblueprint/commit/28cc03956688)、[29298da28ca6](https://github.com/hayashishungenn/tenderblueprint/commit/29298da28ca6) | MSPDI XML 最小切片 |

对比 API 的51个文件中，document.py 变更1359行（+1312/-47）、addendum.py +785、mspdi.py +735、export.py 变更716行、install.py 539行；tests/test_export.py 391、test_typography.py 362、test_install.py 325。说明当前热点是排版、交付和新增解析适配，而非基础框架。避免继续往 document.py（当前1731行）叠加无关功能；先完成回归，必要时只在新增任务触及的职责边界拆分可测试纯函数，不大规模重构。AGENTS/README/status仍记录273/3及18命令、Phase11未开始，未及时覆盖T09/T10/T13与最新 CI；需同步，不用旧状态误导 Agent。

## 3. CI 实证与 P0 根因

最新运行 [48485340991](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48485340991) 与此前 [48476117714](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48476117714) 均 failure。两次均为六个操作系统/Python 测试组合失败，安全任务 success。读取最新运行三个 Python3.11 job 的实际日志：

| Job | 结果 | 失败项 |
|---|---|---|
| [Ubuntu 3.11](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48485340991/job/148942698767) | 3 failed, 231 passed, 57 skipped | test_uninstall_symlink_entry_kept_and_outside_untouched；test_install_symlink_destination_replaced_only_with_force；test_safe_project_path |
| [macOS 3.11](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48485340991/job/148942698784) | 3 failed, 231 passed, 57 skipped | 同上 |
| [Windows 3.11](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48485340991/job/148942698954) | 2 failed, 232 passed, 57 skipped | 前两项 |
| 3.14三个组合 | job failure，Run tests 失败 | 本轮只读 job/step摘要，未逐个取日志；执行者复核各自失败列表，不假定完全相同。 |

原因证据：

1. [install.py 181–191](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/scripts/install.py#L181-L191) 在识别末端符号链接前调用 candidate.resolve() containment，导致指向目标目录外的末端链接被判 unsafe，--force 无法仅替换链接本身；[uninstall 433–444](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/scripts/install.py#L433-L444) 同样先 resolve，导致外部链接归 invalid 而不是 keep/symlink。测试 [284–335](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/tests/test_install.py#L284-L335) 规定不跟随末端链接、保留外部文件，且禁止父目录逃逸。不得把所有链接统一放行；区分已校验父目录和末端操作，保护外部目标，考虑目录 symlink/junction、悬空链接、目标根路径、回滚和原子替换。
2. [state.py 78–89](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/workflow/state.py#L78-L89) 用宿主 Path(relative) 判断绝对路径/盘符；POSIX 会把 Windows 盘符字符串视为普通文件名，因此 [test_safe_project_path 79–85](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/tests/test_project_state.py#L79-L85) 未抛异常。跨平台工程项目路径应采用明确统一的相对路径语法，先词法验证 Windows/POSIX 绝对、盘符/UNC及穿越，再解析和约束实际父路径；不为测试改成宿主特判。尚无外部文件被改写的证据，不宣称已发生泄露。
3. [CI 10–12、49–64](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/.github/workflows/ci.yml#L49-L64) 未固定安装 Typst；57项跳过须分类，而非一律认为 Typst 原因。uv sync 带 dev+geometry，但下一步 uv run 未明确保持 locked/extras，需确认实际环境。用相同 extras 的锁定命令或先同步再 --no-sync；不能降校验或忽略失败。保留安全任务现有成功结果，但不宣称未见日志的漏洞/秘密扫描绝对完整。
4. 当前 CI 已存在，T10 后续是修复/扩展到真实编译、wheel/E2E与覆盖率，不再重复新建工作流。

## 4. 前次任务关闭情况、差距与影响矩阵

| 前次 ID | 当前判定 | 下一步 |
|---|---|---|
| T01–T03 | 基础实现已存在 | 复查签审/评分未知、图像暗标、版本绑定与事务一致性；详见 N03/N04。 |
| T04 | 默认格式和校准实现完成，真实页面验收待加强 | 保留已测 17.03pt/21pt 参数，纠正统计测量盲区，完成真实工程正文。 |
| T05 | 支持域和注入转义已实现 | 不重写 Markdown 转换；针对真实章节、支持域、结构及资产补测试。 |
| T06 | wheel资源、仓外构建有项目验证记录 | CI clean wheel 和三系统真实编译仍待。 |
| T07/T08 | 未见完整正式验收 | 图文金标准、真实样本和完整正文仍是优先。 |
| T09 | 补遗候选导入/追溯切片已合并 | 复杂跨页评分表、补遗语义抽取、评分关联失效、BOQ对账仍待验证。 |
| T10 | CI与安全门已合并，测试实际失败 | 修复失败、确保无关键跳过、执行wheel/E2E。 |
| T11 | 安装安全实现已存在，CI回归 | 先修复N01，再原生Harness实测。 |
| T12 | 未完成治理与发布 | 能力文档对齐、beta门、发布说明。 |
| T13 | MSPDI 最小切片已合并 | 修复单位与目标软件验证，其他可选扩展暂缓。 |

### 4.1 新发现与残留高优先问题

| ID/P级 | 现状/固定证据 | 差距、影响及建议 |
|---|---|---|
| B01/P0 | §3 安装两项失败，state路径失败 | 本地通过不等同三平台；先修路径契约，保护用户数据。 |
| B02/P0（发布） | [.github/workflows/ci.yml](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/.github/workflows/ci.yml)；两次CI红、缺Typst；3.11日志57跳过 | 核心PDF功能没有独立CI证明。至少独立编译job真实安装固定Typst、Poppler及合法测试字体；不隐藏skip。 |
| B03/P0（正式交付） | [export 85–163](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/quality/export.py#L85-L163) 验证 blockers、artifact_sha256、unknown_ids 类型；[review 177–219](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/evaluation/review.py#L177-L219) 八个角色任务初始 pending，但 blockers 未考虑任务完成；[E2E 56–98](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/scripts/e2e/run_phase9_demo.py#L56-L98) 合成回填必须拒绝正式 | 实际专家签审不能被视觉回填替代；unknown_ids 需按强制/客观/主观区分，不应只看数组类型。先通过完整导出链复现任务pending/客观缺证据是否仍放行，勿未经测试宣布已被利用。明确合成草稿与真实专业复核状态。 |
| B04/P0（暗标） | [export 506–517](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/quality/export.py#L506-L517) 排除 image_unscanned；状态文档确认图片文字未完成 | 图片/扫描页身份未审却无机器阻塞，可能漏掉Logo、水印、姓名、证件、项目标识；应由绑定同一图像/PDF哈希的视觉检查消除未知，严格暗标不得无凭据豁免。不是已发生泄露。 |
| B05/P0（严格排版） | [document.py 1180–1322](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/typesetting/document.py#L1180-L1322) 根据CJK行框高度推断字号，先按目标±1.5pt过滤行距，再取中位数；段首过滤需满行 | 混合错误排版可能被统计掩盖，词框高度不等于 PDF 文本字号；当前校准参数不必重做，但最终PDF测量必须按语义正文块，检测错误段、实际字体与字号、实际基线和首行缩进，不能挑接近目标的样本作为全篇合规。 |
| B06/P0（仅MSPDI能力） | [mspdi.py 30](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/interchange/mspdi.py#L30) 固定480分钟/日；[349–353](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/interchange/mspdi.py#L349-L353) LinkLag 按分钟写；[612–635](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/interchange/mspdi.py#L612-L635) 按分钟读；[Microsoft 官方 LinkLag](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/linklag-element?view=project-client-2016) 定义单位为0.1分钟 | 一工作日应写4800（480分钟时）；当前480被外部软件解释为48分钟，内部往返相同却错10倍。修复单位、LagFormat、正负时距和日期/日历支持域，官方/第三方样本实测前标实验性。 |
| B07/P1 | [addendum.py](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/requirements/addendum.py) 校验 replace/add/delete 候选、原文定位、版本及冲突；T09最新提交 | 不是自动理解所有补遗或复杂跨页评分表；验证连续补遗、撤销/覆盖、评分规则与索引失效，未核实项阻断。 |
| B08/P1 | [document.py](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/src/tenderblueprint/typesetting/document.py) 已有保真转换及格式；[开发状态](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/docs/development-status.md) 仍缺历史样式深复刻、真实项目/图表/续表 | 当前重点为实用正文而非扩充组件数字。建立真实项目 brief、正文样本、图表与评分、长表续表、Word样式和16:9视觉基准。 |
| B09/P1 | 状态文档与新合并漂移；[E2E 77–105](https://github.com/hayashishungenn/tenderblueprint/blob/29298da28ca695947b54590d12b5d32cd9e9cbfc/scripts/e2e/run_phase9_demo.py#L77-L105) 明确正式合成导出必须失败、草稿成功 | README仍称正式导出通过，需改成历史记录/当前合成流程；维护统一状态、版本发布与支持矩阵。 |
| B10/P2 | 外部商业格式、三维、资源优化尚未全面验证 | 继续按原任务书条件扩展；不阻塞核心Beta，不将MSPDI XML等同MPP读写。 |

### 4.2 工程现状审计边界

架构保留 Agent语义写作、程序化工程计算、Schema/证据、Typst渲染、审核/发布边界。代码质量优先修实证失败；新增长模块需要针对性单测、复用与明确API，不全面重构。测试覆盖率尚未读取独立报告；依赖/秘密/许可任务成功是 CI 元数据，具体告警、扫描范围及第三方素材/字体许可仍待审核。性能保留前次100/300/500页合成历史报告，需在修复后记录混合图表样本、内存及跨平台差异。可观测性记录非敏感 stage/error/耗时/版本/资产哈希，禁止记录真实标书正文与人员证书。公开库不上传客户原件、专有字体和身份资料。无 PR/Issue/Release 社区记录，不虚构社区反馈。发布策略需独立版本/校验和/兼容记录及回滚。

## 5. 外部对标复核（2026-12-10）

沿用原报告已核查的 tender-master、ArchSight、Tender-skills、中文 Typst 续表、Touying、SeaSlides、AntV 等文件级参考；不复制无授权模板、AGPL实现或用户原件。下列为本轮实际搜索所得官方及社区来源；官方A、社区B、项目推断C。全部具体应用仍须锁定版本实测，不以星数判断质量。

| 证据及类别 | 具体应用 |
|---|---|
| [Python pathlib 官方](https://docs.python.org/3.12/library/pathlib.html) A | PureWindowsPath/PurePosixPath识别跨系统输入、resolve解析链接；N01 分开路径词法与实际边界。 |
| [uv GitHub Actions](https://docs.astral.sh/uv/guides/integration/github/)、[locking/syncing](https://docs.astral.sh/uv/concepts/projects/sync/) A | 显式 extras/locked，复核 uv run 同步行为与 CI 环境一致；不改生产依赖掩盖失败。 |
| [Typst paragraph](https://typst.app/docs/reference/model/par/) A | first-line-indent 默认只对连续段落生效，研究锁定0.15.1是否支持全段缩进配置；leading与Word行距区分；现有校准保留，实测每类段落。 |
| [Quarto Typst 模板回归示例](https://github.com/calote/quarto-typst-memoriatfetypst) A（公开仓库检索，未运行） | 按功能保留最小独立PDF样例；结合原报告Typst/Touying视觉金标准，不引入Quarto主链。 |
| [Reddit Typst 倍数行距讨论](https://www.reddit.com/r/typst/comments/1so3smx/onehalft_spacing/)、[跨页表格分组](https://www.reddit.com/r/typst/comments/1gfiibh)、[分页空行](https://www.reddit.com/r/typst/comments/1q8gbyc/pagebreak_why_the_additional_linebreak/) B | 社区实际关心Word观感、分组行断裂、分页空行；只用来设计失败样本，不能当官方规范。 |
| [Microsoft LinkLag](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/linklag-element?view=project-client-2016)、[PredecessorLink](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/predecessorlink-element?view=project-client-2016) A | 明确0.1分钟单位，验证外部独立XML与目标软件，不依赖自身roundtrip。 |
| [Hugging Face Dataset Cards](https://huggingface.co/docs/hub/datasets-cards)、[Model Cards](https://huggingface.co/docs/hub/main/model-cards)、[Kaggle Datasets](https://www.kaggle.com/docs/datasets) A | 本项目不训练模型；借鉴样本版本、来源许可、任务与局限、评测可复现记录；仅使用合法合成/脱敏样本，实际工程文件不上传。 |
| [Cisco Duo Admin Roles](https://duo.com/docs/admin-roles) A | 当前代码不依赖Duo，语境不明确；沿用前次以Cisco Duo最小权限/角色审计作为安全治理参考，非登录/MFA集成任务。若用户指其他Duo平台另确认。 |

Linux生态的实际落点是 POSIX/Windows路径一致性、非root、symlink安全、独立wheel和按实际Harness目录安装；延续原审计 XDG、PyPA wheel 规范。GitHub治理使用已有CI、锁定Action、最小权限、独立失败日志、按issue粒度安排任务、版本/发布说明；不要求为流程创建虚假PR或Issue。

## 6. 整改 WBS（直接转 Issue 的任务）

每项先检查最新 HEAD、AGENTS、README、git status/diff、实际锁定版本与测试；本报告是静态审计快照，执行时若问题已修复，仅复验并记录证据。按最小改动提交，禁止删除/弱化原失败测试、吞异常、隐藏skip、扩大商业依赖。标签建议，非已创建Issue。工时是有效工程/Agent及复核估算，不是日历保证。

| 编号、建议标题 | P级/责任角色/工时/标签 | 具体动作与可验收结果 | 依赖/风险回滚 |
|---|---|---|---|
| N01 fix: repair cross-platform path and symlink contracts | P0；后端+QA；3–6h；bug,security,install | B01。修 scripts/install.py、workflow/state.py；保持现有2个安装及1个路径失败测试。末端链接保留/显式force仅替换链接本身，绝不触及目标；拒绝父链接逃逸、盘符/UNC、混合分隔符/穿越、悬空和junction风险；对用户修改文件保护、备份恢复、dry-run、失败无部分写入新增负例。三系统原测试通过，外部sentinel内容/哈希不变。 | 无；回滚单一提交，失败时禁止安装/发布，不降低校验。 |
| N02 ci: make matrix green and execute real PDF and wheel checks | P0；CI+QA；4–8h；ci,release | B02。先读取两次CI和全部3.14日志；修 .github/workflows/ci.yml，统一 `uv sync --locked --extra dev --extra geometry` 及后续 locked/no-sync 执行；核心矩阵6组全绿；真实编译job固定Typst0.15.1、pdftotext/pypdfium2及有许可CJK字体；按测试实际需求报告 skip，不允许核心编译/排版回归静默跳过。宋体严格验收在用户合法环境跑，不分发商业字体；公共CI可独立测试开源已校准样式并标区别。仓外wheel双模式、合成草稿E2E、依赖/许可/秘密扫描、覆盖率基线与安全报告。 | N01；下载/许可问题明确阻塞；不为了绿移除测试/扫描。 |
| N03 fix: require bound technical review before formal delivery | P0；后端+工程审核；4–8h；delivery,review | B03。复现 review-plan tasks pending、P0/P1 waived/fixed未复核、强制评分未知、签审后编辑正文/评分/issue 等场景。沿用 artifact_sha256、视觉v2和已有fail-closed，不重写export。明确角色评审结果、适用性/审查者/理由/证据/时间/产物版本，未完成角色或客观必需证据不满足阻断；主观估分区间可保留，不虚构专家或强制全部满分。模拟评审不得当真实专家签认；整改后复评、哈希失效、正式与草稿隔离。 | N01；老项目未签认只可草稿；不回退正式门。 |
| N04 fix: close anonymous image review and public artifact boundary | P0；安全+视觉；3–6h；security,anonymity | B04。export.py/anonymity.py/visual_review.py；对image_unscanned要求本地逐图/逐页审查记录绑定相同PDF及资产哈希，严格暗标未核查阻断，不能单凭“有视觉记录”放行；注释/附件/书签/文件名、隐藏文本、图内身份和公开manifest负例。失败不留下新的正式产物；公开/内部日志隔离。无OCR/视觉能力时待人工核查。 | N03契约；不引入云端外发，保持事务发布。 |
| N05 fix: validate actual per-block body typography and strict profiles | P0；Typst+QA；5–9h；typography,document | B05。复用T04 profile与校准常数；在 document.py/相关测试中以语义正文块标识、页码/bbox、实际PDF文字对象或经验证的提取后端检查字体、字号、基线、缩进；区分表格、标题、题注、英文、列表。目标筛选之外的异常不得消失；测试混合正确/错误行距、字号/字体回退、第一段/标题后/跨页/短段、不同页边距与招标固定行距；可证明的正文覆盖率与未核查项均报告，严格正式输出未达要求阻断。默认宋体五号10.5pt、1.25倍Word校准（现记录17.03pt）、两字21pt，保持±0.5pt基线/缩进、±0.1pt字号测量容差；实际Word参照PDF与字体版本记录，不能将中位数等同每段合格。 | N02合法字体/工具；若样本不足，报告未核查并人工签认，不擅改默认。 |
| N06 fix: correct MSPDI LinkLag unit and external interoperability | P0（MSPDI能力）；计划工程+QA；2–4h；bug,interchange | B06。按Microsoft定义，固定8h工作日+1/-1天分别4800/-4800（0.1分钟），0为0；导入反算4800为1天。验证LagFormat、单位、非整数支持域、日历约束，官方结构及独立XML夹具，不能只自产自读；增加ProjectLibre/MS Project或MPXJ独立验证记录（工具授权/版本先确认）。旧试验XML不能无证据自动改倍率，提供版本/迁移提示。 | 无；若目标软件未验，只标实验性/限制；不宣称MPP读写。 |
| N07 feat: build real construction-body visual benchmark | P1；工程总工+正文/视觉Agent；8–16h；content,benchmark | B08，T07/T08。用用户授权历史Word/PPT/PDF内页和当前招标/图纸/BOQ，先做暖通改造，次房建或装修；两种模式从同源事实与评分brief生成连续章节并终审。对20组件、30版式、5主题做有正文内容的金标准及长文本/窄版/表格/图示/黑白负例，优先跨页续表、施工工序、节点图、质量安全、资源、图文层级；不增加装饰版式。五专业各两份合法参考是原任务书目标，真实缺失明确待补。默认A4宋体五号及16:9图册需与历史成品比较，所有评分项登记或阻塞；全部最终页审核。 | N03–N05；真实资料仅本地，合成标注；没有授权样本不宣布真实验收完成。 |
| N08 feat: complete addendum and scoring-table traceability | P1；解析+工程；5–10h；ingest,scoring | B07。沿用 addendum.py/candidates.py/matrix.py；真实结构的跨页续表、合并单元格、重复条款、连续补遗、删除/替换、冲突、评分规则变化与页码追溯；原文位置与单位/BOQ对账；负例需明确错误/待核，不以导入候选冒充自动语义解析。旧内容与评分、评审、交付失效，按当前哈希重新生成。 | N03/N07样本；不得擅裁补遗事实或规范。 |
| N09 docs: reconcile capabilities and release candidate evidence | P1；发布负责人；3–6h；docs,release | B09。同步README/AGENTS/SKILL/development-status/compatibility；明确T09/T13切片、CI真实失败或后续复验、CLI实际命令、E2E草稿通过/正式合成拒绝。验证仓外wheel、至少用户常用ZCode/Codex的原生安装调用及卸载（其他Harness列待验），编制CHANGELOG、贡献和安全报告规范、发布/回滚/许可证清单。只对已验证环境作支持声明。 | N01–N08；未完成核心门不发正式beta，文档与代码一同复核。 |
| N10 research: defer optional engineering-format and BIM expansion | P2；工程集成；另立项；enhancement | 继续原Phase11–15研究，但在核心Beta后按明确业务场景逐项验收；MPP/DWG/RVT等封闭格式独立授权、目标软件和平台验证。不要将仅导入、查看、转换、MSPDI交换等同原生编辑。 | N09；可选后端独立，不强绑核心。 |

每个Issue包含上表证据/复现/改动文件/验收/依赖/风险；负责人为角色不是已指派员工。每项原子提交前审查 diff，保留用户修改，完成后记录真实命令、结果/skip、产物哈希、版本及未验证项。

## 7. 下一阶段目标、里程碑、资源与复盘

**目标：先交付可用且可审核的正式技术标生产工具 Beta，而不是继续累积 PoC。** 不承诺无人专业审核的正式投标、不自动报价报名投标/签字、不训练模型、不扩大所有商业格式。已有A4、16:9、评标/计划等能力保留，先补真实正文、可靠性及安装。

| 里程碑 | 任务 | 工时估算与验收门 |
|---|---|---|
| M0 恢复可验证主线 | N01、N02 | 7–14h；6组CI绿、真实PDF独立测试、核心测试无未解释跳过。 |
| M1 交付/排版/交换正确性 | N03–N06 | 14–27h；P0负例全部阻断；真实PDF正文格式有实际测量；MSPDI单位修正且支持域明确。 |
| M2 实用技术标正文 | N07、N08 | 13–26h；两个工程方向样板和暗标案例、全文实审、证据追溯、图表一致。 |
| M3 Beta发布 | N09 | 3–6h；兼容矩阵、真实安装、版本回滚与发布清单；所有门通过才发布。 |

合计37–73小时有效任务估计，未包含用户资料/商业授权等待、专家审查耗时和未知返工。独立模块可以并行，避免并发修改同一发布记录或模板；CI修复必须先行，正式门缺陷与正文基准并行时以共用契约为准。N10另立项。本轮不以新增提交数预测实际完成率。

### KPI / 验收

- CI 6/6成功；独立真实编译/打包/E2E通过；历史273/3和最新CI的231/57仅作基线，所有新增负例通过，skip说明原因及责任角色。安全检查报告实际状态，未测不写零漏洞。
- 正式交付0个未解决P0/P1；真实技术审核、评分证据、当前页码、机器检查、双模式逐页审查均绑定最终PDF与输入版本；模拟审批只允许草稿。暗标图像未知有明确证据或阻断。
- 正文默认宋体五号10.5pt、Word等效1.25倍、2汉字缩进；以最终PDF实际字体、文字对象、基线及缩进判定，保留校准环境；招标特定格式100%核验或待确认/阻断。禁止把截图、配置和抽样中位数作为全部正文的合规证明。
- 至少一套完整机电/暖通技术标及第二工程方向的代表章节，包含实际连续正文、真实结构评分条款、跨页表格、平面/系统图、施工工序、质量安全、劳动力/进度/验收。A4和16:9同源但不机械逐页对应。若只有合成资料，标为合成并保留真实验收门。
- 20组件/30版式/5主题有可复核语义与视觉回归；按真实内容解决溢出、孤题、续表、异常空白、重复图、字体/暗标、检索文字等，避免满屏装饰。记录100/300/500页真实结构合成性能、峰值内存、编译器/字体版本、失败率和可计量Token。
- MSPDI外部单位正确；至少独立外部XML fixture，目标软件导入/导出待核则保持实验性。其他封闭格式不计入本轮beta。
- 发布文档与CLI/测试/CI一致；至少2个用户常用Harness实际安装/调用/升级/卸载；用户修改不丢失；wheel/sdist资源清单及校验和；允许回滚到上一验证版本。

### 执行验证建议

```bash
git status --short
git branch --show-current
uv sync --locked --extra dev --extra geometry
uv run --no-sync pytest -ra
uv run --no-sync pytest tests/test_install.py tests/test_project_state.py -ra
uv run --no-sync pytest tests/test_typography.py tests/test_export.py tests/test_visual_review.py -ra
uv run --no-sync pytest tests/test_addendum.py tests/test_mspdi.py -ra
uv run --no-sync tenderblueprint doctor
uv run --no-sync python scripts/e2e/run_phase9_demo.py
uv build
```

命令需结合实际 uv 版本、依赖/字体、项目配置和本地 checkout 执行；本轮未运行。CI workflow可采用同等显式locked/extras方案，先验证不会重新同步丢依赖。E2E须明确合成正式导出被拒绝、草稿成功，另设真正已审查的正式案例，不靠批量标reviewed实现绿灯。coverage/依赖漏洞/许可/秘密检查由现有dev或CI工具核实版本执行；本轮无独立扫描结果。

### 风险与协作

真实宋体、Word参考PDF、历史优秀工程标书由用户在本地提供合法版本；缺少则明确验证阻塞。视觉审核可由本地渲染+人工或获授权模型完成，不默认向第三方传输原件。源数据/日历/清单/工序事实冲突由工程负责人裁定，不猜测；个人证书和图纸不提交公开Git。发布负责人统筹哈希/版本和真实签认；AI子代理可分别写正文、设计版面、审查专业内容，单一负责人合稿。每日记录失败、实际工时、修复/复验和仍待核事项；每个里程碑复盘真实正文质量、评分覆盖、版式缺陷、CI与隐私；不得以计划完成比例替代PDF验收。

## 8. 附录与提交纪律

- 前次报告、主任务书、源码固定SHA链接见本文；CI [latest](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48485340991)、[previous](https://github.com/hayashishungenn/tenderblueprint/actions/runs/48476117714)，官方/社区调研见§5。
- 本次仅新增本审计Markdown；不改业务代码、配置、数据、测试、分支保护或既有任务书，不创建实际issue或发布版本。前一审计报告保留历史证据。
- 本轮实际无法 clone/pull --rebase；使用授权 GitHub Contents API 在重新检查main HEAD后原子提交文档，随后核验父提交、diff范围、文件及远端HEAD。如保护拒绝，按用户授权走文档分支PR，不绕过保护或force push。详细保护规则、所有分支专有历史、完整push事件、全部外部链接/二进制逐一访问及本地用户修改未验证。来源以实际读取的固定源码、日志、官方搜索结果为限。
