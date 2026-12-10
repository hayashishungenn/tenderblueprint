# 补遗候选来源识别 PoC 实测记录

- 日期：2026-12-10
- 结论：以索引关键词扫描实现补遗来源候选识别最小生产切片，
  typst 合成 PDF、python-docx 合成 DOCX/TXT、扫描件的无文本页/
  已有 OCR 文本两路均已实测；候选状态恒为 `candidate`，
  不生成补遗条目、不判定优先级。详见 ADR-0033。

## 环境

| 项 | 实测值 |
|---|---|
| typst 版本 | 0.15.1（`typst --version` 输出 `typst 0.15.1 (9dfd3a08)`） |
| Python | 3.14.3（`uv run python`，工作树 `.venv`） |
| python-docx | 1.2.0（合成 DOCX 生成） |
| pypdf | 7.3.1（indexer 文本层抽取，核心依赖） |
| 合成样本生成 | typst CLI 现场编译 PDF；python-docx 现场生成 DOCX；ingest 索引或按 indexer 登记形态手工写 `analysis/index.json` |

## 合成样本与实测结果

### 1. typst 合成 PDF：首段文本命中与普通招标 PDF 不命中

- 样本 A：文件名 `input/notice.pdf`，正文首句为“补遗：将原文件
  第3.2.1条改为施工总平面动态管理，其余内容不变。”
- 样本 B：文件名 `input/tender.pdf`，正文为普通招标文件正文
  （工期、质量目标），无关键词。
- 结果：同项目一次 ingest 后运行识别，
  `summary={indexed_sources:2, candidates:1, text_unavailable:0, errors:0}`；
  仅样本 A 入选，`matched_terms=["补遗"]`、`match_locations=["text"]`、
  `evidence_pages=[{"page":1, "text_path": <索引登记值>}]`，
  `sha256`/`page_count`/`text_chars` 与索引逐项一致，
  `status="candidate"`、`needs_review=true`，note 含 Agent 与 T09；
  样本 B 不出现在 `sources` 中。
- 报告 `analysis/addendum-sources.json` 与返回值一致；
  `data/requirements.json` 前后字节不变（本模块不写登记）。

### 2. DOCX/TXT 文本源：文件名与正文双路命中

- 样本：python-docx 生成 `input/答疑记录.docx`（正文为答疑句）；
  `input/补充通知.txt`（文件名与首句均为“补充通知：……”）；
  `input/变更公告.txt`（仅文件名命中，正文为普通说明文字）。
- 结果：3 条全部入选。DOCX 候选 `matched_terms=["答疑"]`、
  `match_locations=["filename","text"]`，`evidence_pages` 指向
  indexer 约定文件 `…/document.txt`（该文件含“答疑”原文）；
  TXT 候选指向 `…/source.txt`；仅文件名命中的源
  `match_locations=["filename"]` 且 `text_unavailable=false`。
- 说明：indexer 对 docx/pptx/txt 只写约定文本文件、索引条目不带
  `text_path`（与 ADR-0033 处理域一致），本模块按约定文件回填。

### 3. 扫描 PDF：无文本页与已有 OCR 文本

- 无文本页样本：按 indexer 对扫描 PDF 的登记形态手工写索引
  （`pages` 两页 `chars=0`、无 `text_path`），文件名
  `input/补遗扫描.pdf`。
  结果：入选，`matched_terms=["补遗"]`、
  `match_locations=["filename"]`、`text_unavailable=true`、
  `needs_ocr=true`、`evidence_pages=[]`、`first_page_excerpt=""`、
  `ocr_pages=[]`，`summary.text_unavailable=1`，无错误记录。
- 已有 OCR 文本样本：索引 `pages[0]` 指向 `.ocr.txt` 且页标记
  `ocr=true`、`ocr_pages=[1]`，正文为“补遗：OCR 识别文本……”，
  文件名不含关键词。
  结果：按正常文本源入选，`match_locations=["text"]`、
  `text_unavailable=false`、`needs_ocr=false`、`ocr_pages=[1]`，
  `evidence_pages` 正确指向 OCR 文本文件。

### 4. 失败语义、确定性与旧文件清理

- 索引缺失：抛 `AddendumExtractError(code="index_missing")`。
- 索引损坏（非法 JSON、缺 `sources` 数组、顶层非对象）：
  抛 `AddendumExtractError(code="index_invalid")`。
- 单源字段缺失：索引含 1 条合法候选与 2 条缺字段条目时，
  `summary.errors=2`、顶层 `errors` 两条均为
  `source_fields_missing`，合法候选照常输出。
- 重复运行：预置旧报告 `{"stale": …}` 后运行，旧内容被清理并由
  本次报告替换；连续两次运行的 `summary`/`sources`/`errors`/
  `not_implemented` 逐项一致（除 `generated_at`）。
- `write_report=False`：返回值照常给出，预置的旧文件保持不变，
  不触碰落盘。
- 超长摘录：首段文本 2000 余字样本的 `first_page_excerpt`
  长度被截断至 500 字符，仍以“补遗：”开头。

## 自动化测试覆盖

`tests/test_addendum_candidates.py` 共 9 项测试，覆盖：typst PDF
首段文本命中与普通 PDF 不命中、DOCX/TXT 文本源命中（含仅文件名
命中）、扫描 PDF 无文本需 OCR、扫描 PDF 已有 OCR 文本正常、
索引缺失/损坏/结构错误、单源字段缺失记错误、重复运行确定性与
旧报告清理、`write_report=False` 不落盘、摘录截断。
专项测试命令：`uv run pytest tests/test_addendum_candidates.py -q`，
全部通过；全量 `uv run pytest` 在提交前另行实测（数字以提交报告为准）。

## 限制

- 只按关键词做来源级筛选：只扫描路径/文件名与首段文本
  （分页源第一段有文本页、单文件源文档开头 4000 字符），
  标题不在首段或正文深层才出现关键词的补遗文件可能漏检，
  须由 Agent/人工复核并补报；招标正文引用补遗流程的段落
  不会因此被列为候选（按首段规则）。
- 语义条目抽取、两版文件优先级判定、未索引页 OCR 均未实现，
  报告以 `not_implemented` 显式列出；候选文件须经 Agent 阅读
  `evidence_pages` 后按 T09 输入格式产出条目并通过校验，
  本模块不生成 `data/requirements` 登记。
- `matched_terms` 记录全部命中词：如“补遗书”同时记“补遗”与
  “补遗书”，“招标文件澄清”同时记“澄清”与“招标文件澄清”。
- 全部证据来自合成样本与手工合法索引；真实补遗/答疑文件的
  命名习惯、扫描质量与标题位置尚未验证，不宣称对真实样本的
  检出率结论。
