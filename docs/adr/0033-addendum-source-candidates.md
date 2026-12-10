# ADR-0033：补遗来源候选识别（Python API，无新增 CLI）

- 状态：已采纳（最小生产切片；真实招标文件样本未验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

T09（`requirements/addendum.py`）只校验 Agent 提供的结构化补遗条目：
它要求条目已给出 `source_id`、页码定位与原文摘录，并校验摘录是否
在对应页原文中字面存在。T09 明确不从 PDF 自动生成条目
（`not_implemented` 含 `pdf_auto_addendum_extraction`）。

由此缺一个来源级环节：已索引资料里哪些文件可能是补遗/答疑/澄清
文件？任务书 §5.2 要求答疑、补遗、图纸、清单、合同之间的优先级
依据招标约定，不固定假设清单或图纸永远优先；v4.2 §D 要求补遗/
答疑纳入结构化登记与人工金标准，但不能用几个正则替代完整招标
语义分析。本切片只解决“找候选来源并给出页码文本引用”，语义
条目抽取仍由 Agent 完成并交 T09 校验。

## 决策

1. 范围与入口：
   新增 `tenderblueprint.requirements.addendum_extract.extract_addendum_candidates(project_dir, write_report=True)`，
   纯 Python API，无新增 CLI。读取既有 `analysis/index.json`
   （`ingest/indexer.py` 产物），不重新解析原文件
   （PDF/DOCX/PPTX/TXT 等原文件内容不由本模块读取），
   文本一律经索引登记的页文本/单文件文本（`text_path`）读取。
2. 处理域：
   索引 `type` 为 `pdf`、`docx`、`pptx`、`txt`、`markdown`/`md`、
   `csv`、`image` 的源（类型不在处理域但带有 `pages`/`text_path`
   引用的源也按文本处理）。其他类型只计入 `summary.indexed_sources`。
   非分页源（docx/pptx/txt/markdown/csv/OCR 图片）索引条目没有
   `text_path` 时，按 indexer 约定在
   `analysis/text/<source_id>/` 下依次查找类型对应的约定文本文件
   （`document.txt`、`slides.txt`、`source.txt`、`image.ocr.txt`）。
   索引 `text_path` 做项目根内路径校验：相对路径拒绝 `..` 越界，
   绝对路径仅接受位于项目根内者（indexer 实际写入绝对路径）。
3. 候选判定（关键词宁多勿漏，再由 Agent 定性）：
   关键词固定为：补遗、答疑、澄清、修改通知、补充通知、变更公告、
   招标文件澄清、补遗书。扫描对象只有两个：
   - 路径/文件名（索引 `path` 全文）；
   - 首段文本：分页源取页码最小的有文本页文本，单文件源取文档
     开头文本；扫描时截取前 4000 字符。
   命中至少一个即候选。`matched_terms` 按关键词表顺序输出全部
   命中词（如“补遗书”同时记“补遗”与“补遗书”），
   `match_locations` 取值 `filename`/`text`，按该顺序排列。
   首段之外的正文命中不计入，避免招标正文引用补遗流程的段落
   被误列为补遗文件；该取舍使“标题不在第一页”的补遗文件可能
   漏检，须由 Agent/人工补报（见未实现边界）。
4. 候选记录：
   每条含 `source_id`、`path`、`type`、`sha256`（索引缺失时为空串）、
   `page_count`（索引值，缺失时按文本页推算）、`text_chars`
   （索引值，缺失时按已读文本计）、`matched_terms`、
   `match_locations`、`evidence_pages`（全部有文本页的
   `page`+索引登记的 `text_path` 原值）、`first_page_excerpt`
   （第一段有文本页/文档开头文本截取前 500 字符，无文本为空串）、
   `ocr_pages`（索引 `ocr_pages` 或页 `ocr` 标记推导，无则 `[]`）、
   `text_unavailable`、`needs_ocr`、`status`、`needs_review`、`note`。
   `status` 恒为 `candidate`，`needs_review` 恒为 `true`，note 明示：
   候选仅供 Agent 抽取语义条目后交 T09 `addendum.py` 校验，
   本模块不生成 `requirements` 条目、不判定优先级，
   命中不代表已确认补遗。非候选源不写入 `sources`，仅在
   summary 计数。
5. 无文本与扫描件：
   没有任何可读文本页时，若路径/文件名命中关键词，仍列候选，
   `text_unavailable=true`、`needs_ocr=true`、
   `evidence_pages=[]`、`first_page_excerpt=""`；
   若路径未命中则不列候选（无文本可核对，不猜测）。
   索引中已有 OCR 文本页（`text_path` 指向 `.ocr.txt` 或页标记
   `ocr`）的扫描源按正常文本源处理：`text_unavailable=false`，
   `needs_ocr=false`，并回填 `ocr_pages`。
6. 报告：
   `analysis/addendum-sources.json`，含 `generated_at`、
   `summary{indexed_sources, candidates, text_unavailable, errors}`
   （errors 为错误条数）、`sources`（候选，按 `path`、`source_id`
   确定性排序）、`errors`（逐条错误，含 `source_id`/`path`/`code`/
   `message`）、`not_implemented`。全程 `ProjectLock`，
   写入前清理旧报告文件并原子写入；`write_report=False` 时只返回
   报告对象、不触碰旧文件。重复运行除 `generated_at` 外结果一致。
7. 与 T09 的分工：
   本模块输出候选来源清单（`analysis/addendum-sources.json`，
   不属于 `data/` 登记；`sources` 仅指候选清单，不是来源登记）；
   Agent 阅读 `evidence_pages`/`first_page_excerpt` 后按 T09
   `apply_addendums` 的输入格式产出 `replace`/`add`/`delete` 条目
   （来源、页码、摘录、动作、新文本），再由 T09 做字面摘录、
   页码范围、目标存在性等确定性校验，`commit=True` 时才写入
   `data/requirements` 等登记。本模块不替代该校验，
   不预判优先级或版本替代关系。

## 失败语义

- 索引缺失：抛 `AddendumExtractError(code="index_missing")`，整单失败，
  不写报告（与 tables 切片“先运行 ingest”的前置条件一致）。
- 索引损坏/结构错误（JSON 解析失败、顶层非对象、缺少 `sources`
  数组）：抛 `AddendumExtractError(code="index_invalid")`。
- 单源字段缺失：条目非对象，或缺少 `source_id`/`path`/`type`
  必填字段时，记 `source_fields_missing`（或 `source_invalid`）
  错误并跳过该源，其他源照常处理，`summary.errors` 计数、
  顶层 `errors` 列出逐条记录。
- 单页文本不可读（`text_path` 越界、文件不存在、读取失败、`pages`
  条目缺少合法页码等）：记 `text_unreadable`/`source_page_invalid`
  错误并跳过该页，继续处理其他页/源；若该源因此无文本，
  按上第 5 条以文件名命中与否决定是否列候选。
- 扫描页（索引 `pages` 条目无 `text_path`）是 indexer 的正常形态，
  不记错误。
- `sha256`/`page_count`/`text_chars` 缺失不拦截：`sha256` 输出空串，
  其余按已索引文本推算，避免人工小型索引因非关键字段缺失被整源跳过。

## 未实现与验证边界

报告 `not_implemented` 固定为：

- `semantic_entry_extraction`：不从候选文本自动生成补遗条目，
  不做语义理解；条目只能由 Agent 结合原文产出并经 T09 校验。
- `automatic_priority_resolution`：不判定补遗/答疑与原招标文件、
  图纸、清单之间的优先级，不生成 `supersedes`/`superseded_by`
  结论；无法判定须按任务书 §5.2 保留冲突待确认。
- `ocr_of_unindexed_pages`：不为无文本页执行 OCR，不读取索引外
  的图像/PDF 页面补文本；仅消费索引中已有（含既往 ingest OCR）的文本。

其他边界：

- 只扫描首段文本（分页源第一段有文本页；单文件源文档开头
  4000 字符），深层正文中的关键词命中不列候选，可能漏检
  标题不在首段的补遗文件；路径扫描覆盖完整相对路径，
  目录名命中亦计入 `filename` 定位。
- `first_page_excerpt` 截断至 500 字符，仅供 Agent 快速定性，
  完整引用须回 `evidence_pages` 指向的文本文件逐页核对。
- 无新增 CLI（不触碰 `cli.py`、`pyproject.toml`、`uv.lock`）。
- 尚未用真实招标文件样本验证：证据为 typst 合成 PDF、
  python-docx 合成 DOCX 与手工合法索引的自动化测试；
  真实补遗文件的命名习惯、首段形态仍需后续切片验证。

## 后果

- Agent 从本报告即可得到“哪些已索引文件值得当补遗读、去哪一页读”
  的确定性清单，阅读范围从全量输入收窄到候选页文本；
  误报的普通文件只需 Agent 定性排除，漏检风险由首段规则
  的取舍与人工补报承担（`needs_review` 恒为真，不自动确认）。
- T09 校验链不变：候选不进 `data/` 登记，
  未经 T09 校验的关键词命中不能冒充已登记补遗条目。
- 索引缺失/损坏显式失败，单源问题只记错误不掩盖，
  报告写入清理旧文件并原子替换，失败时不残留冒充本次结果的旧报告。
