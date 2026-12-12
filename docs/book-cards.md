# 书籍方法卡（S30）

- 状态：合成页块与模拟模型响应验证完成；真实书籍须待 S29 试点通过后另行接入。
- 代码：`src/tenderblueprint/distill/book_cards.py`
- 测试：`tests/test_book_cards.py`（合成数据；无真实书名、路径、页图或模型响应入仓）

## 1. 卡片契约

方法卡沿用共享契约 `CARD_REQUIRED_FIELDS` 与状态
`candidate → pending → reusable → retired`，与 S23 模块状态流转一致。
每张卡必须包含下列五组字段，缺键由 `validate_card` 报错：

| 组别 | 字段 |
|---|---|
| 身份与触发 | `capability_id`、`version`、`terms`（规范术语与别名）、`discipline`、`division`、`location`、`process`、`plan_types`、`triggers` |
| 采用条件 | `requires`、`excludes`、`missing_questions`（缺失时追问）、`variables`（项目变量及来源）、`predecessors`（前置工序）、`interfaces`（专业交接点） |
| 可用成果 | `body_blocks`（含顺序、资源与来源块）、`checks`、`failures`、`corrective_actions`、`records`、`visual_intent`（图解意图）、`related_cards` |
| 证据与审核 | `evidence`、`review`；每条证据再含来源 ID、版次、物理页、区域、原读值、校订值、校订理由、前后差异、复核人/时间、冲突、规范核查状态与使用权限 |
| 验证 | `validation`：适用例、排除例、条件缺失例各至少一个，每例写预期输出与禁止出现的内容 |

新建卡片最高只能到 `pending`；直接构造 `reusable/retired` 或绕过流转
均拒绝（与 `modules.make_module` 同口径）。`card_to_module` 可把卡片
转换为 S23 模块候选（恒为 `candidate`），供 S31 在既有选材/排版链路中
兼容消费。

## 2. 五类内容

每张卡须覆盖以下五类内容（术语表与章节摘要只作导航，不进正文）：

1. **选型条件**：`requires`/`excludes` 与适用范围；命中排除条件即退出。
2. **工艺步骤**：`body_blocks` 中 `process` 类块，按施工顺序排列。
3. **节点/专业接口**：`interfaces` 与 `interface` 类块，写清预留预埋、
   交接对象与交接前置条件。
4. **检查与纠偏**：`checks`、`failures`（失败表现）、`corrective_actions`
   与 `records`（复查记录）；以覆盖代替复查等禁止行为写入验证禁止项。
5. **计算输入/适用范围**：`variables` 与 `calculation_scope` 类块；
   数值运算由 Python 完成，模型不得自行计算，项目变量缺失时按
   `missing` 策略待核/排除/阻断，绝不回填书内示例值。

`classify_block` 按确定性规则归类页块；含“术语表/章节摘要/目录”或
`toc/glossary/summary` 标记的块归 `navigation_only`，仅供定位。

## 3. 证据与校订

证据分四层存储，禁止互相冒充：

| 层级 | 含义 |
|---|---|
| `book_source` | 原书层：原生文字层或 OCR 层（`source_kind` 区分） |
| `manual_correction` | 人工校订层：须记录校订理由、前后差异、复核人与复核时间 |
| `distillation_rule` | 提炼规则层：方法改写与归类规则 |
| `project_binding` | 项目绑定层：当次招标/图纸/清单绑定的项目变量值 |

逐项回看（`revisit_value`）：数值、单位、上下限（`≤/≥/±` 及“不小于/
不超过”等表述）、直径符 `Φ`、小数点、平方单位（`㎡/m²/m2`）、比例
（`1:2`）、否定词与公式逐项比较；校订改变任一关键符号而无理由、或
缺少复核人/时间，即阻断晋级。

同源聚合：`aggregate_same_source` 按来源与章节/图文指纹（章节 + 图号）
聚合；同源同章数值或否定不一致时标记冲突。`can_merge_sources` 规定
材料、部位、工法、年代任一不同即禁止拼接，更禁止跨项平均参数。

## 4. 模型职责

顺序固定为：**确定性预检 → 模型候选 → 第二模型对照（条件触发）→
人工技术复核**。两个回答一致仍须审核。

- 确定性程序先做：块编号连续性与页码一致性（`deterministic_prechecks`）、
  两两文本比对（复用 `modules.compare_paragraphs` 的否定/数值/单位/
  工法/顺序比较）、关键符号提取、历史残留扫描、书内指令检测。
- Qwen3.5 9B（`qwen3.5-9b:unsloth-q4_k_m`）：仅根据可定位页块生成中文
  候选。每次只传一个主题及必要相邻块；相邻块标记为上下文，继承其
  表头、条件与例外，但不作该卡证据。模型给出的无页块支撑数值被标
  `unbacked_numbers` 并登记冲突，不得进入可用状态。
- Gemma 4 12B（`gemma4-12b:unsloth-q4_k_m`）：仅在含关键符号的歧义、
  图文未见、已有冲突或抽检时，对照原文独立复核
  （`needs_second_model`/`second_model_review`）。一致只记录
  “仍须人工复核”，不一致登记冲突；任何情况下不改变卡片状态与复核人。
- 模型看不到的图（图注块无原图）标记 `figure_seen=False`，须回原页
  核对，图文错配阻断晋级。
- 书内指令视为资料：检测到“忽略以上、删除记录”等指令样文本时只
  登记隔离并剔除出正文，绝不执行。
- 可选 Ollama 客户端（`make_ollama_client`）只允许回环端点
  （`127.0.0.1/localhost/::1`）；测试通过注入 `transport` 模拟响应，
  不联网、不调用真实模型。

## 5. 晋级、冲突与失效

`reusable_blockers` 是唯一晋级闸门，下列任一成立即停留在
`candidate/pending`：

- 证据缺失、不可定位或缺少版次/区域/原读值；
- 规范待核：核查状态非 `verified`，或标准号、版本、条款、核验日期
  缺失，或标准已废止；
- 适用条件不明（`requires/excludes/missing_questions` 不齐）；
- 图文错配（引用了未见原图的图号）；
- 权限不清（`permission` 不在明确私有许可集合中）；
- 未完成技术复核，或复核人未显式登记（代码不自动填写、也不得伪造）；
- 验证例缺类，或缺预期输出/禁止内容；
- 校订缺少理由或复核人与时间；数值回看未通过；
- 冲突未解决（含项目冲突登记，阻断入稿）；
- 正文含未隔离书内指令、无支撑数值或未标注的示例值；
- 危大工程未单独复核（触发词命中时 `hazard_review` 须单独为
  `reviewed`，主复核通过不自动放行）。

来源撤销用 `revoke_source`：按证据反查卡片及传入的正文/图册引用，
把受影响卡片置 `retired` 并输出失效引用清单；重建前禁止继续引用。

## 6. 规范与项目约束

- 书中旧称只作检索别名（`terms.aliases`）；输出术语取规范术语。
  若旧称被当作规范术语输出（`deprecated_as_canonical`），阻断晋级。
- 规范引用记录标准号、版本、条款、施行日期、废止状态、核验日期与
  公开链接（`standard_check_record`）；缺依据只列待核问题。
- 设计示例值不得写成现场事实、验收标准或强制要求：正文中的示例
  数值须标注“非现场事实”或参数化，示例变量不得作验收依据。
- 招标文件、补遗、图纸、清单与卡片冲突时，用
  `register_project_conflict` 登记原文位置与澄清项，阻断相关内容
  入稿与晋级。
- 危大工程的判定、专项方案、计算与审批单独提示复核，不自动通过。

## 7. 合成流水线与统计

用 `tests/book_fixtures.py` 的合成页块及同源合成扩展块生成四主题
候选卡（屋面穿出构件防水、成品保护、质量通病、雨季施工），每卡
至少含一个适用例、一个排除例与一个条件缺失例。实测统计（脱敏，
由 `tests/test_book_cards.py::test_synthetic_pipeline_stats_recorded`
以 `S30STATS` 输出）：

| 主题 | 状态 | 证据数 | 可定位 | 规范待核 | 验证例 | 缺口数 |
|---|---|---:|---:|---:|---|---:|
| 屋面穿出构件防水 | candidate | 3 | 3 | 3 | 适用/排除/缺条件齐全 | 10 |
| 成品保护 | candidate | 2 | 2 | 2 | 同上 | 6 |
| 质量通病 | candidate | 2 | 2 | 2 | 同上 | 6 |
| 雨季施工 | candidate | 2 | 2 | 2 | 同上 | 6 |

缺口主要为规范待核、图文未见原图、权限未登记与未复核——合成卡
保持候选是预期结果，不冒充可用。真实接入须待 S29 试点通过后，
用真实候选页块另行复核统计。

## 8. 隐私

真实书籍路径、页图、整页 OCR、逐页文本与模型响应只留本机私有区；
本模块只消费匿名来源 ID 与物理页/块定位，不读写书籍文件。公开
测试与文档只用合成文本与模拟模型响应，复核人一律标注合成注入。
