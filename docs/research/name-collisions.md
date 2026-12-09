# 重名项目与补充检索核查

- 日期：2026-12-09
- 方法：`gh api search/repositories`，重名查询 `in:name`，关键词查询 `in:name,description` 与 topic；结果原始数据见 `name-collisions.json`、`github-search-samples.json`。
- 结论：**没有因名称相似直接采用任何项目**；仅 `pjagielski/tenderkit` 属于招投标相关工具，但与技术标编制无直接关系，登记为 C 级参考。

## 1. 重名候选

| 查询 | 主要候选 | 相关性判断 | 处理 |
|---|---|---|---|
| TenderAtlas | domagoj212/tenderatlas（0★，无许可证） | 无描述、无维护证据，无法确认是标书软件 | 不登记为依赖 |
| TenderMatrix | amzar1st/TenderMatrix-Decentralized-Procurement-Evaluation（0★，MIT） | 名称指向去中心化采购评审，非中国工程技术标 | 不登记 |
| TenderCraft | 5 个同名仓库，均 0★，无描述或仅测试项目 | 无产品/流程证据 | 不登记 |
| TenderStudio | kumarvj5/TenderStudio（Angular + .NET，2020）、发布页仓库 | 通用应用，未见标书能力 | 不登记 |
| TenderKit | pjagielski/tenderkit（2★，Apache-2.0）；tenderkit/doc；tenderkite | 波兰公共采购公告、文档工具与 MCP Server；与招标信息聚合相关，非技术标编制 | 登记为 C 级（section 2.7），不采用 |

任务书提到的 TenderAtlas、TenderMatrix、TenderCraft、TenderStudio、TenderKit 均未发现可直接复用的技术标项目。名称相似不等于功能相关，GitHub 搜索也不能证明覆盖全部同名项目。

## 2. 补充检索新增登记

关键词初检受 GitHub 相关性排序影响，出现大量无关高分仓库（如通用面试资料、公共 API 列表）。收紧为 `in:name,description` 与 topic 查询后，以下项目与招投标/标书相关，加入登记表 section 2.7（C 级，仅参考）：

| 仓库 | 相关性 | 采用判断 |
|---|---|---|
| guangshu100/BidMaster-Pro | 全流程招投标 Agent，AGPL-3.0 | 仅参考功能边界；不复制代码 |
| Kitty04031994/bid-writing-skill | evidence-based technical bid writing（MIT） | 参考证据化写作接口 |
| NeoMei/SuperWriter | multi-host bid/proposal skill | 参考跨 Harness 技能组织 |
| Jkcode8/toubiao-assistant | 技术标编制 Agent Skill | 参考阶段划分 |
| hjbjltnc/word-format-checker | 暗标/技术标 DOCX 格式检查 | 参考格式检查规则，Phase 5 前复核 |
| xinsuifan-web/Tender-Assistant-V2.5 | 招标/投标文档 Agent 原型 | 参考文档工作流 |
| 46387278/BidFlow-OSS | 纯 Python 标准库招投标工作台 | 参考轻依赖实现 |
| pjagielski/tenderkit | 波兰采购公告与 MCP | 仅名称相关，不采用 |
| hanbon-labs/wenbiao | 评分点拆解与分章草稿 | 参考评分点模板 |
| longsky21/dsh-bidding | 行业无关投标工作台 | 参考流程 |
| Maxbase91/procurement-skills | 采购合同红线等 Skills | 参考合同风险分类 |

## 3. 检索局限

- GitHub 搜索 API 最多返回前 1000 条，不等于全量普查。
- 中文关键词会匹配 README 中的泛化内容；已改用名称/描述与 topic 收紧。
- 未对 2.7 新登记项目做源码级审计；不采用其代码。
- Star 数仅作维护活跃度参考，不作为能力证据。
