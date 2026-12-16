# 招标集成调研：四仓与本仓差距矩阵（2026-12-16）

范围：`railwise-cn/tender-master`、`joychin/tender-writing-suite`、`Hugin-Z/tender-writer-v3`、`LUV803/tender-bid-agent` 融入本仓。方法：`gh api` 只读核实默认分支 HEAD、许可证与文件树，读取 SKILL/README 与脚本清单（不运行上游、不拷贝原文）；复用本仓既有研究（`docs/research/upstream-inventory.json` 102 仓登记、Phase 0 深度核查结论）。本报告只给差距与接口建议，不改实现。

## 固定版本（gh api 实测）

| 仓库 | 默认分支 HEAD | 许可证 | 规模 |
|---|---|---|---|
| railwise-cn/tender-master | `d294415de623e858182d60a1df50e36548e772d9`（master） | MIT | 74 文件；SKILL + 8 脚本 + 双样例 |
| joychin/tender-writing-suite | `41bd2f7136b97e3f136f09a461fb85b8e1827bda`（main） | MIT | 66 文件；六技能套件 + evals |
| Hugin-Z/tender-writer-v3 | `1b9f1f1c17aae40ca03f222141d37b8fb44d1cb1`（main） | MIT | 258 文件；五阶段 + B/C 模式 + 12 测试文件 |
| LUV803/tender-bid-agent | `478eb3170fe0af89d9360a5ef1901976c1e25349`（main） | 无 LICENSE 文件（license 端点 404，多半无许可证） | 133 文件；FastAPI + Celery + Chroma + LangGraph + React/Electron |

许可证结论：前三仓 MIT，可在署名与许可证声明前提下复用设计与代码思路（仍禁止整仓拷贝正文与模板）；LUV803 无许可证文件，默认保留全部权利，只能借鉴接口与评测方法，不得复制代码与提示词，需另行取得授权后才可引入实现。

## 本仓现有对应面（锚点）

- 读标与证据链：`src/tenderblueprint/requirements/`（candidates、matrix、scoring_table、addendum、effective、snapshot）、`ingest` 索引与文本抽取、`req-import` 校验链。
- 组稿与渲染：`distill/compose.py`、`typesetting/delivery.build_visual_pages`、`typesetting/album.render_main_typ/render_page_typ`（已带可选 `profile`）、Typst 双模式（文字型 A4 与图文 16:9）。
- 交付导出：`interchange/visual_pptx.write_visual_pptx` 与 `pptx_native.write_pptx`（S101 已合入），DOCX/PPTX/DXF 可选切片已有，Word 主链仍为 Typst（硬约束不改）。
- 评审与评分：`evaluation/review.py`、`score` 汇总、视觉审核 v2 与机器预筛；证据须 `review_status=verified` 且按 capability_id 关联才计覆盖。
- 跨 harness：共享 Skill `~/.agents/skills/tenderblueprint` 与 `tenderblueprint.exe` 运行时，ZCode/Claude Code/OpenCode 已实测，Codex 受沙箱、Antigravity headless 权限未授权（见 harness 兼容记录）。

## 差距矩阵

### 1. railwise-cn/tender-master（九步流程 + 评分镜像 + 风控隔离）

- 上游固定链接：`https://github.com/railwise-cn/tender-master/blob/master/SKILL.md`、`agents/tender-agent.md`、`scripts/bid_quality_check.py`、`scripts/extract_scoring.py`、`scripts/extract_requirements.py`、`scripts/build_bid_package.py`。
- 本仓实现路径：读标在 `requirements/candidates.py` 与 `req-import` 校验；响应矩阵在 `requirements/matrix.py`；组稿在 `distill/compose.py`；交付在 `export` 闸门与 manifest。
- 确切缺口：上游九步（解析→三份基准表→评分镜像目录→提示词与风控台账→逐章→合并→质检五专家→排版→归档）的步序门与风控/正文物理隔离在本仓只有原则与程序闸门，无独立步序状态机与风控台账文件形态；样例偏监测/测绘，施工组织深度不足（既有研究已标注）。
- 可复用边界：MIT 下可复用流程状态机、镜像目录生成规则与五专家评审卡结构（自研实现)；禁止复制其样例正文、DOCX 产物与监测专用章节模板；Word/docx 输出只作参考，不进入 Typst 主链。
- 优先级：P2（流程骨架增量，非瓶颈）。
- 最小接口：`requirements` 新增步序状态记录（每步产物路径、确认人、驳回原因）与镜像目录生成函数，输入为已校验评分矩阵，输出为带来源锚点的目录树 JSON。
- 正反验收：正例为九步每步产物齐备且确认后推进、驳回不沿用旧版；反例为跳步、风控内容进正文、样例正文直抄须被拦截并降级。

### 2. joychin/tender-writing-suite（六技能套件 + 评审台 + 脱敏）

- 固定链接：`tender-writing-suite/SKILL.md`（v2.8.1）、`tender-analysis/scripts/parse_document.py`、`tender-docx/scripts/docx_toolkit.py`、`tender-review/scripts/build_review.py`、`tender-sanitize/scripts/strip_metadata.py`、`evals/run_evals.py`。
- 本仓实现路径：解析在 `ingest` 与 `requirements`；评审在 `evaluation/review.py` 与视觉审核；脱敏在暗标排查与导出闸门；合册在 Typst 双模式而非 DOCX 合册。
- 确切缺口：上游的评审台（reviews 工作台 HTML 面板）、写后机器校验 `check_writing.py`、材料库入库检索 `material.py` 与元数据清洗 `strip_metadata.py` 在本仓无等价公开接口；其 Word 批注承载待办与正文分离的纪律（承诺数字只出自确认清单、章节编号归合册）在本仓以程序校验与状态枚举实现，缺少批注级输出形态。
- 可复用边界：MIT 下可复用状态门设计、覆盖校验规则与脱敏字段清单（自研实现）；禁止复制其 base-template.docx 与示例正文；DOCX 合册不进入主链，只作可选导出参考；评审台 Web 服务不引入（本仓已有 CLI 评审与 Typst 渲染）。
- 优先级：P1（脱敏与机器校验缺口与交付安全直接相关）。
- 最小接口：`evaluation` 新增写后校验函数（覆盖、承诺数字来源、格式件未改校验）与 `interchange` 元数据清洗清单接口，输入为已发布批次，输出为逐项问题表。
- 正反验收：正例为承诺数字全部可溯、格式件未改、脱敏后工具痕迹清零；反例为无来源数字、擅自改格式件、残留作者与模板路径须被拦截。

### 3. Hugin-Z/tender-writer-v3（五阶段 + B/C 模式 + 合规检查）

- 固定链接：`SKILL.md`、`scripts/parse_tender.py`、`scripts/build_scoring_matrix.py`、`scripts/check_cross_consistency.py`、`scripts/compliance_check.py`、`scripts/b_mode_run.py`、`scripts/c_mode_run.py`、`scripts/tests/`（12 测试文件）。
- 本仓实现路径：评分矩阵在 `requirements/matrix.py` 与 `scoring_table.py`；跨章一致性在 `validate/analyze` 诊断；材料组装在 `distill/compose.py` 与历史库融合；合规在暗标与导出闸门。
- 确切缺口：上游 B 模式材料组装（按 asset_type 与 company_id 检索真实材料、未命中占位加 pending 标记）与 C 模式模板填充（变量缺失显式占位）在本仓无公开适配器；跨章节一致性（成本、工期、人名、交叉引用）本仓只有结构诊断，无语义级跨章核对接口；扫描件 OCR 降级通道（外置 OCR 文本回填）与本仓禁 OCR 约束冲突，须隔离。
- 可复用边界：MIT 下可复用一致性检查规则、B/C 模式契约与测试用例设计（自研实现）；禁止复制其 assets 素材、demo 文档与话术资产；OCR 通道不引入，扫描件维持待核分列。
- 优先级：P1（跨章一致性与材料组装是评分响应质量的直接缺口）。
- 最小接口：`distill` 新增跨章一致性校验（输入为已组稿章节与事实台账，输出为冲突表带定位）与材料适配器（按类型与主体检索、未命中 pending），签名稳定供组稿调用。
- 正反验收：正例为跨章数字与人名一致、无命中时 pending 且不编造；反例为自相矛盾、占位冒充已填、模板命中冒充语义通过须降级。

### 4. LUV803/tender-bid-agent（解析→抽取→检索→多 Agent 写标）

- 固定链接：`src/bidding/cli.py`、`src/bidding/extraction/pipeline.py`、`src/bidding/evaluation.py`、`pyproject.toml`（Python 3.12、FastAPI、Celery、ChromaDB、LangGraph、MinerU、zai-sdk）。
- 本仓实现路径：解析与抽取在 `ingest` 与 `requirements`（无云解析、无向量检索服务）；检索在 `distill/retrieval.py` 本地索引；多 Agent 写标在本仓为单进程确定性管线加模型写作分工，无 LangGraph 编排与常驻服务。
- 确切缺口：上游的云解析（MinerU）、向量嵌入与 Chroma 检索自检、章节 map-reduce 结构化抽取断点续跑、人工标注检索评测（Hit@k/Recall@k/MRR 与 CI 门槛）在本仓均无对应；其单机安全边界（无账号体系、仅回环监听）与本仓本地低负载、私有资料不外发约束方向一致，但服务化形态（FastAPI+Redis+PostgreSQL+MinIO+Electron）与本仓 CLI/Skill 形态不兼容。
- 可复用边界：无许可证，禁止复制代码、提示词与前端；仅可借鉴评测口径（检索命中率、结构化抽取 schema、断点续跑接口形态）自研实现。引入任何实现前须取得授权并单独评审依赖（云服务、向量库与账号体系均超出当前硬约束）。
- 优先级：P3（评测方法可借鉴，服务形态不引入）。
- 最小接口：`distill/retrieval` 补检索评测函数（人工标注集、Hit@k 与 MRR 报告）与结构化抽取断点记录，输入为本地索引与标注集，输出为评测报告 JSON。
- 正反验收：正例为离线标注集命中率可复现且低于门槛时拦截；反例为未标注冒充评测通过、云依赖缺失时静默回退须显式报错。

## 横切结论

- Typst 双模式为硬约束：四仓的 DOCX 合册与 Word 直出只作可选导出参考，核心排版、进度与平面计算仍由本仓 Typst 与 Python 确定性计算承担，不引入 Office 转 PDF 主链。
- 跨 harness：四仓均为 Skill/Agent 形态，本仓共享 Skill 与 `tenderblueprint.exe` 路径已覆盖 ZCode/Claude Code/OpenCode；新增接口须同步更新工具解析与能力台账，不得虚构子命令。
- Windows：四仓脚本多以 python3 与 bash 示例给出，落本仓须用 pwsh7、UTF-8 与进程级编码覆盖（已在仓颉子进程验证）；云解析、常驻服务与 Electron 工作台不引入。
- 防重复造轮子次序：先补 P1 的写后校验、脱敏清单、跨章一致性与材料适配器（均为接口增量），再补 P2 步序状态机；P3 只落评测口径，不引入服务栈。
- 本报告不作合入承诺：任何引入须另立实施任务书，锁定上游 SHA 与许可证声明，逐接口做正反验收与 Windows 回归。
