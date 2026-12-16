# S103–S107 四仓融合实施任务书

依据 `docs/research/2026-12-16-tender-integration.md` 实施四仓融合。五树并行，每支一名唯一写手加一名只读复核；先报/复现反例后对最终 SHA 验收。主线统一合并与最终回归。仅 Windows pwsh7、UTF-8，本地合成样本，不得提交私料；无云服务、OCR、推送/CI；保留两种 Typst 原生输出（文字型 A4 与图文 16:9）和跨 harness 兼容。Python 模块相对 `src/tenderblueprint/`，复用已有数据模型、工具入口与工作流，禁止重复造轮子。锁定研究中的上游 SHA 与许可，优先自研。提交用 `git -c core.hooksPath=NUL commit` 中文原子提交。本任务书由 main 编制，工作树与代理由总控负责，执行者不得自行创建。

上游固定版本：railwise-cn/tender-master `d294415de623e858182d60a1df50e36548e772d9`（MIT）、joychin/tender-writing-suite `41bd2f7136b97e3f136f09a461fb85b8e1827bda`（MIT）、Hugin-Z/tender-writer-v3 `1b9f1f1c17aae40ca03f222141d37b8fb44d1cb1`（MIT）、LUV803/tender-bid-agent `478eb3170fe0af89d9360a5ef1901976c1e25349`（无许可证，仅行为参考）。

## 接口顺序

1. S105 先行定评分目录与流程状态契约（评分 ID、依据、章序与下游失效规则），S103/S104/S106 均以该契约的矩阵与状态为输入。
2. S103 写后校验与 S104 材料预检并行，均只读消费已发布批次，不回写来源。
3. S106 检索评测与抽取检查点独立推进，兼容既有评测输出格式。
4. S107 最后接线：先合成基线，再与四组约定实际模块接口，待各分支双审提交后在临时整合树联测；不得改动其他组独占文件。

## S103 `s103-writing-audit` 写后校验与跨章承诺一致性

独占：`evaluation/writing_audit.py`、`tests/test_s103*`。

接事实台账和组稿章节，输出章节/块定位、覆盖缺项、未经确认的承诺、单位或工期冲突、补遗旧值残留。用已标注为承诺的值校验，区分一般数字和冲突，缺锚点待核。复用 `requirements/effective.py` 的有效要求与 `evaluation/review.py` 的问题清单结构，不新建平行状态模型。正例：承诺数字全部可溯、无冲突残留；反例：无来源数字、单位混用、工期自相矛盾、补遗旧值残留须逐项定位并拦截，不以模板命中冒充通过。

来源参考：joychin 写后机器校验与承诺清单纪律、Hugin 跨章一致性检查（`check_cross_consistency.py` 仅参考规则，自研实现）。

## S104 `s104-material-fidelity` 材料组装、固定格式件、Office 交付预检

独占：`interchange/tender_materials.py`、`tests/test_s104*`。

按主体、类型、有效期接现有资料索引，缺件 pending，禁止串企业。固定格式件校验哈希及受保护字段，扫描 DOCX/PPTX 元数据、外链及身份泄漏，给报告不静默改原件，Typst 主输出保持。复用 `distill/compose.py` 选材与 `interchange` 既有导出面，可选 DOCX/PPTX 只作预检与参考，不进入 Typst 主链。正例：材料按主体与有效期命中、格式件哈希未变、泄漏项逐项报告；反例：跨企业串材、过期证书计合格、格式件被改、外链或身份残留须拦截。

来源参考：Hugin B 模式材料组装契约、joychin 格式件只拷不改与元数据清洗清单（自研实现，不复制其模板与脚本）。

## S105 `s105-scoring-outline` 评分镜像目录与流程状态

独占：`requirements/scoring_outline.py`、`requirements/authoring_progress.py`、`tests/test_s105*`。

从有效评分与响应矩阵生成带评分 ID、依据与章序的目录，复用现有工作流及确认语义，支持断点、驳回和输入变化使下游失效。覆盖补遗替换删除、重复或失效 ID、无评分项。复用 `requirements/matrix.py`、`requirements/addendum.py`、`requirements/effective.py` 与 `workflow/state` 语义，不另建状态机。正例：每评分项至少一目录节点且带依据、补遗替换后下游失效重算；反例：重复或失效 ID、跳步推进、输入变化不失效须被拦截并标待核。

来源参考：railwise 评分镜像目录与九步步序（`SKILL.md` 与 `agents/tender-agent.md`，自研实现，不复制样例正文）。

## S106 `s106-retrieval-eval` 离线检索评测和抽取检查点

独占：`distill/retrieval.py`、`distill/extraction_checkpoint.py`、`tests/test_s106*`。

扩展既有评测兼容输出，显式 Hit@k、Recall@k、MRR、未标注和阈值，保留来源引用。检查点绑定输入内容、范围、版本，避免重复或错续。LUV803/tender-bid-agent 仅行为参考，自研，禁止复制其任何代码、提示词或资产；不引入云端和常驻服务（无 MinerU、无 Chroma、无 Celery/Redis、无 FastAPI）。正例：离线标注集可复现、未标注显式计数、检查点按内容与版本续跑不重做；反例：未标注冒充通过、检查点错续或重复执行、阈值未达静默放行须显式失败。

来源参考：LUV803 检索评测口径（Hit@k/Recall@k/MRR）与 map-reduce 抽取断点形态，仅借鉴方法。

## S107 `s107-fusion-acceptance` 主路径接入和联测

独占：新增 `scripts/e2e/s107*`、`tests/test_s107*`、`examples/s107*` 与必要的 Skill 路由、能力台账和现有入口接线。

先做合成基线，同时与四组约定实际模块接口，待各分支双审提交后在临时整合树联测。通过正常入口生成 A4 与 16:9，验证补遗、章序、承诺值、缺材料、身份泄漏、检索误召回反例。存在欠缺如实跟踪。不得改动其他组独占文件；接线只走既有入口与 Skill 路由，不新增虚构子命令。正例：双模式同源合成稿页序与承诺值一致、缺件与泄漏反例被定位；反例：补遗未生效、章序错位、旧值残留、误召回未拦截须逐项报告。

## 验收条件

- 每支先报/复现反例（合成用例），再交最终 SHA 供只读复核员独立核对；分歧标待核，不自动签认。
- S103：覆盖缺项、未确认承诺与冲突逐项带章节/块定位，缺锚点待核不放行。
- S104：材料不串企业、过期不计合格、格式件哈希与保护字段未变、元数据与外链泄漏逐项报告且不改原件。
- S105：目录与有效评分逐项对应，补遗替换删除后下游失效，重复/失效 ID 与无评分项有明确处置。
- S106：Hit@k、Recall@k、MRR 与未标注计数显式输出，检查点绑定内容、范围与版本，无云依赖。
- S107：正常入口双模式合成基线与四支联测通过，反例（补遗、章序、承诺值、缺材料、泄漏、误召回）逐项留痕；欠缺如实跟踪。
- main 最终验收：统一合并合格提交，跑受影响测试与 Windows 非 OCR 回归，更新能力台账与开发进度；未达标保持待验，禁止伪完成。
