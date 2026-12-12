# 数据与证据链模型

## 1. 实体与最小字段

| 实体 | 文件 | 关键字段 |
|---|---|---|
| Source | `data/sources.json` | source_id、path、type、sha256、version、extraction_method |
| Evidence | `data/evidence.json` | evidence_id、source_id、locator（page/clause/table/bbox）、excerpt/value、confidence、review_status |
| Requirement | `data/requirements.json` | req_id、text、category、mandatory、applicability、evidence_ids、target_section、status |
| Criterion | `data/criteria.json` | criterion_id、rule_text、max_score、kind、group/cap/mutex、parent_id、evidence_ids、chapter_id、pdf_page、score_low/high、status |
| EngineeringFact | `data/engineering_facts.json` | fact_id、value、unit、discipline、status、source_ids/evidence_ids |
| BoQItem | `data/boq_items.json` | item_id、code、description、quantity、unit、drawing_refs、work_package_ids |
| WorkPackage | `data/work_packages.json` | wbs_id、name、boq_item_ids、activity_ids、criterion_ids |
| Activity | `data/activities.json` | id、duration_days、predecessors、calendar_id、milestone |
| ResourceAssignment | `data/resource_assignments.json` | assignment_id、activity_id、resource_kind、quantity、start_day/end_day |
| LayoutFeature | `data/layout_features.json` | feature_id、kind、geometry、coordinate_system、calibrated、stage |
| Person | `data/persons.json` | person_id、role、certificates（name/number/expiry/validity_basis/evidence_id；expiry 为“长期有效/长期/永久”时须有非空 validity_basis 才可判为有效）、availability、sensitive |
| Procedure | `data/procedures.json` | procedure_id、region、matter、applicability、authority、responsible_party、official_source_url、checked_at |
| ContentBlock | `data/content_blocks.json` | block_id、chapter、requirement_ids、criterion_ids、fact_ids、status、output_location |
| Issue | `data/issues.json` | issue_id、priority、description、evidence、criterion_id、status、recheck_result |

完整约束见 `schemas/*.schema.json`（Draft 2020-12）。

## 2. 状态枚举

- 事实：`confirmed / inferred / assumed / conflicting / missing / not_applicable`
- 要求适用性：`applicable / not_applicable / unknown / conditional`
- 证据复核：`unreviewed / verified / rejected / needs_check`
- 内容块：`planned / draft / fact_checked / reviewed / approved / stale`
- 问题：`open / fixing / fixed / verified / waived / blocked`

推断、假设、未知不得写成确认事实；关键承诺（开竣工、品牌、人数、岗位、工法、保修）未经用户确认不得标为企业承诺。

## 3. 引用规则

- ID 稳定、唯一；不得把不存在的 evidence_id 用作引用。
- 双向索引：条款 → 事实 → 工作包 → 内容 → PDF 页码 → 评分项。
- 父评分项与子项不得同时计分；分组封顶/互斥显式声明。
- 图纸、清单、补遗、评分规则版本不得混用；同一份输出只引用一个版本集合。
- 输入文件必须登记 SHA-256；`tenderblueprint validate` 会复核哈希与悬空引用。

## 4. 单位与数值

- 每个数值带单位；长度 m、面积 m²、体积 m³、质量 kg/t、时间 工作日/日历天、金额 元（若涉及）。
- 禁止不同单位直接相加；转换保留原值、原单位与转换记录。
- 日期使用明确格式（YYYY-MM-DD）；工期区分工作日与日历天。
- 空值不当作 0；未知不当作满分或通过。

## 5. 版本与失效

1. 源文件变化时更新 Source 哈希与版本。
2. 仅使受影响 Evidence/Fact/Requirement/Criterion/ContentBlock/图表/页面失效。
3. 输出失效范围、重算项与需人工复核项。
4. 旧评审不得复用到已改变页面；新 PDF 哈希必须与评审记录匹配。

## 6. 校验与人工复核的边界

`validate` 只检查结构、ID 唯一性、引用存在性、输入哈希与部分父项引用。以下必须人工/Agent 复核：

- 评分规则解释与总分口径
- 规范条文现行有效性与适用性
- 图纸/清单量差的技术判断
- 人员证书真实性与授权
- 施工方案可行性、安全与结构结论
- 暗标身份泄露的语义判断
