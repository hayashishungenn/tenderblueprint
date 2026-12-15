# S70–S72 融合层交付报告与手动草案（s70-fusion 分支）

任务书：`docs/requirements/2026-12-15-s66-s72-private-engineering-library-taskbook.md` C 组。
写入范围：`distill/fusion_*`、`scripts/fusion_*`、`tests/test_fusion_*`、`docs/s70-fusion.md`。
私有输出根：本机 `%LOCALAPPDATA%\TenderBlueprint\s66-s72\fusion\`（独占，history/books 只读）。
本报告仅脱敏计数，不含真实路径、文件名与原文片段。

## 接口（供 main 接入）

| 函数 | 位置 | 口径 |
|---|---|---|
| `load_batch(batch_dir, *, lane, include_aux=False)` | `distill/fusion_batch.py` | 读已发布批次，manifest 行数+SHA 校验失败显式报错；书籍旧卡 `capability_id` 契约适配为统一卡片；`verified` 仅接受 `reviewer+reviewed_at` 可核查记录；`include_aux=True` 附带书籍校对修订层/待核层（默认关闭，不改 frozen 行为） |
| `detect_aux_layers(batch_dir, *, manifest)` | `distill/fusion_batch.py` | 只读文件名识别 B 校对两类辅助层，默认只认 manifest 已声明文件，未发布文件不当交换层；亦支持 manifest `aux_layers` 显式声明层归属（字典/列表两形态，文件名不受约定限制） |
| `load_aux_layers(batch_dir, *, lane='books', manifest)` | `distill/fusion_batch.py` | 载入修订层（`revisions.jsonl` 等）/待核层（`pending.jsonl` 等）归一行与闸门声明，行级错误记缺口不整批拒收 |
| `normalize_aux_row(raw, *, kind, lane)` / `aux_layer_gate(kind)` | `distill/fusion_batch.py` | 归一辅助层并附闸门：修订层更正文本仅入 `distillation_payload`（仅供蒸馏流程），待核层全部文本转 `withheld_fields`；两类 `body_text_allowed=False` |
| `validate_manifest(manifest, base_dir)` | `distill/fusion_batch.py` | 逐文件核对行数与 SHA-256，路径穿越/绝对路径拒绝 |
| `normalize_source` / `normalize_card` | `distill/fusion_batch.py` | 来源字段 `root_id/source_id/sha256/locator/status/reason`；卡片字段 `card_id/topic/discipline/applicability/exclusions/steps/checks/parameters/evidence/review_status`；缺证据记缺口不臆造 |
| `freeze_holdout(candidates, frozen_at)` | `distill/fusion_batch.py` | 每类按 sha 最小选留验，近重复按同 sha/同族/同标题键排除；无效哈希剔除 |
| `search_cards(cards, query, *, discipline, review_status, revoked_sources)` | `distill/fusion_search.py` | 分词打分+分专业过滤+撤销/失效过滤；复用 S45 分词/别名语义，不改既有行为 |
| `evaluate_cards(cards, queries)` | `distill/fusion_search.py` | 正例命中/禁用误用/缺证据计数（卡片层轻量口径；索引级评测沿用 `retrieval.evaluate_index`） |
| `build_category_report(history_cards, book_cards)` | `distill/fusion_search.py` | 42 类逐类：历史做法/书籍依据/交叉支持/冲突/候选/已审计数；冲突保留双方不拼接；新专题单列 |
| `apply_parameter_replacement(card, replacements)` | `distill/fusion_search.py` | 按 key 替换并记录新旧；缺 key 报错 |
| `rebuild_offline(...)` | `distill/fusion_pack.py` | 离线重建：不读原始根，`resolver=None` 来源标 `unverified`，撤销经 `normalize_revoked` 归一排除 |
| `empty_library_template()` | `distill/fusion_pack.py` | 空库纯模板：42 类全缺口，不编造正文，纯模板入口照常可用 |
| `scripts/fusion_batch.py --frozen-at <ISO>` | `scripts/fusion_batch.py` | 本机批次：只读上游已发布批次与既有清册，写 `fusion-summary.json` 与 `holdout-freeze.json`（脱敏） |

## 两版口径关系（首跑 vs 增量，以增量为准）

| 口径 | 首跑（上游仅清册阶段） | 增量复跑（当前终值） |
|---|---|---|
| 批次 | history-probe + b1-inventory，均仅清册 cards=0 | history 4 批（cards 323）+ books b1-inventory（cards 0）+ b2-proof（校对修订层 5959/待核层 20717 行（s69-proof/2 复跑值），无 sources/cards） |
| candidates / holdout / excluded | 72 / 1 / 71 | 1578 / 1 / 1577 |
| 42 类 | units_with_history 0、candidate 0、conflict 0、verified 0 | units_with_history 36、candidate 323、conflict 0、verified 0 |
| gaps | 1（双批仅清册 + 清册登记路径待适配） | 空（[]） |

首跑是 A/B 仅发布清册、尚未发布卡片时的阶段性脱敏摘要；增量复跑在 A 卡片批次（history-003/004）发布后覆盖首跑终值。后续对外引用一律以增量复跑口径为准，首跑仅作历史留痕，不与终值并列引用。

增量验证（2026-12-15，含 B 校对批次 b2-proof）：候选复现 1578 与冻结一致，留验零漂移（holdout/excluded 集合不变）；b2-proof 两层在冻结留验下 holdout_hit=0、excluded_hit 仅清单留痕；42 类计数与冻结口径一致（planned 42、history 36、candidate 323、verified 0、conflict 0）；待核层载荷行 0、`body_text_allowed` 恒假行数 0。脱敏落盘 `fusion/incremental-verify.json` 经扫描无绝对路径与私有片段键。


> 对账备注（2026-12-15，已由 B 确认）：b2-proof 以 s69-proof/2 为准，v1 计数（修订19330/待核17467/章节2785）已被取代不得再引用；最终 revision 5959、pending 20717、chapters 2784（问题类 typo14533/sentence6477/duplicate5293/table362/formula11），v2 为收紧误报后重新分类；manifest 已补 aux_layers 声明，chapters 不作 aux 层。闸门验证与计数无关，两层 body_text_allowed 恒假。

## 本机批次（脱敏摘要，2026-12-15 增量复跑）

- 批次 lanes：history 共 4 批（history-probe/history-001/history-003/history-004，sources 1678、cards 323）、books 2 批（b1-inventory sources 18822/cards 0 + b2-proof 校对批 aux 修订 5959/待核 20717 行），均已发布并校验通过（manifest 为 `path→{sha256,lines}` 字典形态，`status` 缺失以 `complete` 兜底；b2-proof manifest 用 `rows` 行数键且无 sources/cards，仅含 revision/pending/chapters，loader 支持 rows 键与 aux-only 批次；A 批次含汇总行，loader 登记缺口跳过不整批拒收，均有回归用例）。
- 清册候选：1578（由已校验批次 sources 行内存提取，落盘只哈希 `title_key`）。
- 冻结：candidates 1578 / holdout 1 / excluded 1577；提炼排除口径已发 A/B 两会话（含 holdout_source_id）。
- 留验误伤核查（main 要求）：history-003 的 20 卡 holdout_hit=0、excluded_hit=20，其中 20 中含 6 张类目未命中、14 张进入 42 类；所谓全部命中 excluded 是 freeze 清单把同类其余条目全列排除所致，并非脚本按 excluded 全集误排。脚本实际只按 `holdout_ids` 排除留验族本身（holdout_hit=0 不误伤），近重复 exclusions 仅作清单留痕，不作提炼全集排除。
- 42 类对照：planned 42，units_with_history 36，units_with_books 0，units_cross_supported 0，conflict_pairs 0，candidate_cards 323，verified_cards 0，extra_topic_count 8（B 卡片批次待发布后交叉支持与冲突才可测；留验样本未用于调参）。
- 检索样例：屋面防水卷材/脚手架/混凝土各命中 5（卡片层口径，上限 5）。
- 落盘：`s66-s72/fusion/fusion-summary.json`、`holdout-freeze.json`（仅匿名计数与 source_id）。
- 缺口：无（gaps 空）；既有清册索引登记格式待适配一项已由批次行提取替代闭环，不外扩其他根。

## 验证（合成范围）

- `tests/test_fusion_batch.py` 23 例 + `tests/test_fusion_pack.py` 6 例全过：批次归一、篡改 SHA 拒绝、行数不符拒绝、旧卡 verified 限人工记录、留验冻结、检索正例/禁用/缺证据、分专业与撤销过滤、42 类冲突保留、参数替换、空库不编造、离线 resolver 三态、摘要缺失显式报错，以及修订层/待核层扩展点（默认不改 frozen 行为、仅认 manifest 已声明、`aux_layers` 显式声明、修订层 distillation_only、待核层零正文、闸门未知层报错、按声明载入、B 校对批 rows 键与仅校对层载入）。
- 回归：`tests/test_s45_retrieval.py` + `tests/test_s26_compose.py` 全过（既有语义未改）。
- 真实批次增量：待 A/B 首批已发布批次后复跑 `scripts/fusion_batch.py`，摘要脱敏口径同上；留验族在提炼前已冻结并同步 A/B。

## 书籍校对辅助层扩展点（B OCR 冻结后的接收约定）

main 2026-12-15 转达：B 组按用户最新指令将 S68–S69 的 OCR 全部冻结（不启动不恢复），既有 254 页落库与 2,003 页待续检查点原样保留，留验 16 页继续冻结；B 现只用已有书籍文本逐册逐章校对错漏字、重复、断句、公式单位与表格错位，按页码留依据。明确错误写入「修订层」，歧义写入「待核层」，原文不改。

导入侧已预留扩展点，不改现有 frozen 摘要行为：

- 修订层识别文件名：`revisions.jsonl`/`revision.jsonl`/`revision-layer.jsonl`/`book-revisions.jsonl`/`修订层.jsonl`；待核层：`pending.jsonl`/`pending-layer.jsonl`/`ambiguity.jsonl`/`book-pending.jsonl`/`待核层.jsonl`。`detect_aux_layers` 默认只认 manifest 已声明文件，未发布文件不当交换层。
- 闸门单一事实源 `LAYER_GATES`：`body_text_allowed=False` 对两类恒为假；修订层 `distillation_only=True`，其更正文本只进 `distillation_payload`,仅供既定蒸馏流程据以重生成卡片，不得直接当可引用正文；待核层 `distillation_only=False`，所有文本字段（含疑似更正）一律转 `withheld_fields`，不进正文也不臆造结论。
- `load_batch(..., include_aux=True)` 才加载辅助层，默认关闭；b1-inventory 无这些文件时加载返回空层。仅含校对两层（无 `sources.jsonl`/`cards.jsonl`）的已发布批次在 `include_aux=True` 时可载入，未带该开关仍显式报错。B 已发布 `b2-proof`（`revision.jsonl`/`pending.jsonl`/`chapters.jsonl`，`rows` 行数与 `sha256` 字典形态），增量验证已闭环（见上文增量验证段）。

## 未完成与阻塞

| 项 | 状态 |
|---|---|
| 清册登记格式适配（既有索引真实结构） | 已闭环：候选改由已校验批次 sources 行内存提取（1578），不再依赖预置 JSONL 路径 |
| 上游已发布批次导入（history/books） | 已导 history 4 批 + books 1 批；B 书籍卡片批次待发布后增量复跑交叉支持与冲突（旧批次可回退，不删原件） |
| 双模式 Typst 草稿（A4/16:9 同源） | 沿用 S06 `run_content_slice` 管线口径，待上游卡到位后以本层检索结果驱动；本分支未重写排版链 |
| 人工签认、真实项目验证 | 未做，不冒充正式投标 |

## 手册草案（供 main 并入主 Skill 参考）

1. 导入：上游批次先 `validate_manifest`，行数/SHA 不符直接拒收，不静默补齐；缺 manifest 视为未发布。
2. 留验：先冻结后提炼。总包、改造、机电各一套盲验样本族，近重复按 sha/家族/标题键排除，清单同步 A/B 提炼排除。
3. 检索：按 discipline 分专业过滤，撤销来源与失效版本退出现行；冲突保留双方与适用前提，不拼接第三种做法。
4. 当前招标、补遗、图纸、清单优先于历史做法；参数替换只按登记 key 并留痕，缺 key 报错不猜测。
5. 离线：断开原始根用 `rebuild_offline`；空库用 `empty_library_template` 纯模板，不以合成内容填充真实项目。
