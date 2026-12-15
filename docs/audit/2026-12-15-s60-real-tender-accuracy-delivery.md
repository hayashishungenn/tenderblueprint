# S60 真实招标准确度突破交付记录（脱敏）

- 日期：2026-12-15
- 任务书：`docs/requirements/2026-12-15-s60-real-tender-accuracy-breakthrough-taskbook.md`
- 前置：S58（`43ca211`）、S59（`6bda2f9`）均已在 `main` 且已推送远端（`git branch -vv` 显示 `main [origin/main]`）。

## S60.1 排版几何 pdfplumber 兜底

- `src/tenderblueprint/typesetting/document.py`：新增 `_pdfplumber_bbox_pages()` 与 `_bbox_pages()` 兜底分发。优先路径不变（Poppler `-bbox` 有效词框时行为与版本字符串零漂移）；`pdftotext` 缺失、非零退出、无 `<word` 输出或子进程抛错时自动切 `pdfplumber` 词框，返回版本标识 `pdfplumber <ver> (fallback)`（含 pdftotext 版本时追加可追溯后缀）；双后端均无词框仍返回空，上层维持 `unverified`，字号 ±0.1pt、基线/缩进 ±0.5pt、`font_found=False -> unverified` 口径未放宽。
- `src/tenderblueprint/cli.py`：`_pdftotext_check()` 在 `-bbox` 不可用但 `pdfplumber` 可用时标注 `fallback=pdfplumber` 与兜底说明（warn 保留，不掩盖 Xpdf 缺失）；双缺失仍明示不可用。
- 测试口径：`tests/test_typography.py` 新增 `_bbox_backend_available()`（pdfplumber 或实测 `-bbox` 词框可用）；`test_benchmark_hvac.py`、`test_document_components.py`、`test_content_slice.py`、`test_s20_acceptance.py` 同步为「pdftotext -bbox 或 pdfplumber 兜底可用」；`tests/test_cli.py` 两项 doctor 断言按兜底可用性分支校验。
- 新增 `tests/test_typography_fallback.py`（5 例）：pdfplumber 词框抽取、pdftotext 缺失兜底、Xpdf 无词框兜底、双后端缺失仍 unverified、兜底路径 tool 标注。

实测：本机无 `pdftotext`（`shutil.which` 为 None）、`typst` 可用、`pdfplumber 0.11.11` 可用。`tests/test_typography.py tests/test_document_components.py tests/test_benchmark_hvac.py` 由改前 13 passed/13 skipped（几何用例全 skip）变为全部通过（34 例）；既有私有双模式草稿 PDF 经兜底量测 `tool=pypdf visitor_text + pdfplumber 0.11.11 (fallback)`。Linux/macOS Poppler CI 优先路径未改，行为零漂移（本地未跑 CI，以代码路径不变为据）。

## S60.2 评分表与补遗召回增强

- `src/tenderblueprint/ingest/tables.py`：扩充 `SCORING_KEYWORDS`（评审内容/评审标准/评价指标/权重/满分等）与英文词边界词根（score/weight/criteria/points/evaluation 等）；`_is_scoring_header(header_text, rows=None)` 向后兼容增强：横幅标题行命中、或前两行命中且数据行至少两行含分值模式（数字+分/%/pts）组合判定，普通设备参数表负例不误报。
- `src/tenderblueprint/requirements/scoring_table.py`：扩充 `_ROLE_ALIASES`（中英文：评审内容/评审要素/评价指标/权重/满分/最高分/Item/Criteria/Max Score 等）；`_normalize_header()` 先剥离括号单位（如「分值（分）」「权重(%)」）再小写匹配，输出 `header_text` 保留原文；`needs_review` 与不生成 criteria 契约不变。
- `src/tenderblueprint/requirements/addendum_extract.py`：扩充中文答疑/澄清/变更词与英文词边界关键词（addendum/clarification/amendment/corrigendum/rfi/minutes），`qa`/`q&a` 须带答疑语境模式（避免说明书孤立 QA 误报，复验中实测拦截 1 例）；扫描窗口 4000→8000；纳入 `xlsx` 首表头通道（约定头文本/index sheets/首表前三行）；新增 `match_channel`（filename/text_head/sheet_head）；候选恒 `needs_review=True`，不写登记。

新增 `tests/test_s60_recall_hardening.py`（17 例）：6 类评分表样式（双行表头、括号单位、横幅+次行、中英 EPC、权重百分比、参数表负例）+ 评分列映射（括号单位/英文/权重）+ 5 类补遗样本（答疑纪要、变更通知文件名、英文 Clarification/RFI、xlsx 答疑表、施工方案负例）+ 不写 requirements 断言。

## S60.3 DWG 与 ZIP 安全接入

- `src/tenderblueprint/ingest/drawings.py`：`extract_drawings(convert_dwg=False, dwg_converter=None)` 向后兼容；开启时 dwg 来源经 `interchange.dwg_adapter` 转 DXF 到 `analysis/converted/dwg/<sha256[:16]>/`（缓存复用），合成项走既有几何索引并记录 `converted_from_source_id`/`converter`/`scale.status=unverified`/`measurement_allowed=false`；无转换器显式 `dwg_conversion_unavailable` 跳过计数不崩溃；汇总新增 `dwg_converted`/`dwg_conversion_unavailable`。
- `src/tenderblueprint/ingest/indexer.py`：`detect_type` 对普通 zip 登记 `zip`、DWG 登记 `dwg`（不再归 `other`）；`index_inputs(unpack_zip=False, convert_dwg=False)` 向后兼容；开启 `--unpack-zip` 时第二阶段解包派生成员（`origin=unpacked_zip`/`parent_source_id`/`archive_member`）正常管线登记，`index.json` 与 `sources.json` 均含溯源，摘要含 `zip_unpacked`；未开启时 zip 仅盘点登记。
- 新建 `src/tenderblueprint/ingest/archive.py`：`inspect_zip_archive()` 只读盘点；`unpack_zip_archives()` 显式解包。守卫：Zip-Slip/绝对路径/盘符拒绝、符号链接拒绝、单文件 100MB/单包 500MB/1000 件/100:1 上限（声明预检+流式实计量）、嵌套 zip 只登记 `nested_archive_skipped`、GBK 文件名还原（含误标 UTF-8 位的还原）；被拒条目写入 `analysis/unpacked/archive-report.json` 的 `blocked_entries`。
- `src/tenderblueprint/cli.py`：`ingest` 新增 `--unpack-zip`/`--convert-dwg`/`--dwg-converter` 并透传，文本输出含解包与 DWG 转换计数。
- 文档：`skills/tenderblueprint/references/core/tool-usage.md`（依赖表、命令表、ingest 长段）、`docs/capability-registry.md`（S60.3 能力行）同步。
- `tests/test_ingest.py::test_unsupported_dwg_is_recorded` 口径更新为 `type=dwg` + `unsupported`（S60.3 类型登记变更，解析能力不变）。

新增 `tests/test_s60_dwg_and_zip_ingest.py`（10 例）：DWG mock 转换成功（索引+缓存+measurement_allowed=false）、无转换器登记、未开开关忽略、ZIP 正常中英文解包追溯、未开开关不解包、GBK 名还原、Zip-Slip 阻断、Zip-Bomb 压缩比阻断、嵌套只登记、只读盘点。

## S60.4 私有真实项目脱敏复验（仅计数，不入仓）

复验在本机私有隔离区只读执行 `ingest --convert-legacy --unpack-zip --tables --drawings --convert-dwg`（输入 341 件与 S57 同集：PDF 189、DWG 113、XLS 12、JPG 8、XLSX 7、DOC 5、DOCX 5、LOG 2；ZIP 0 件），`input/` 未改动。S58+S59+S60 全链路逐项对比：

- 可读来源：197/341 → 214/341（`text_layer` 197→214）；构成变化来自 S59 旧版 Office 转换生效（17 件旧版/现代件转可读），S60 新增 ZIP/DWG 通道本轮无新可读件（ZIP 0 件、DWG 无转换器）。
- `unsupported`：132 → 115（按类型：dwg 113、other 2 件 LOG）。DWG 113 件因本机无 LibreDWG/ODA（探测均为 None）维持 unsupported，原因已显式登记转换提示；LOG 2 件无解析器。
- 评分表候选：S57 候选 0；S60 全链路实跑命中 4 张逻辑表 / 92 行结构候选（`scoring_candidates=92`）。列映射结果 92 行全 `incomplete`（`missing_score_column` 92 行、`missing_criterion_column` 23 行，`score_parsed=0`），未自动生成语义（仍待 Agent + req-import）；4 张表头抽样为建筑/暖通说明书类长文本表头，含评分词根子串，存在词根误报可能，如实记录不冒充真实评分表。结构候选 `needs_review` 口径不变。
- 补遗候选：S57 0；S60 全链路实跑归零（`candidates=0`）。新逻辑复核曾命中 1 例说明书 QA 标题，经 `qa` 语境收窄后正确剔除，收窄规则已入源码并回归通过。
- 排版几何：S57 `unverified`（缺 pdftotext）→ S60 经 pdfplumber 兜底实测 `measured`（`font_found=True`，`tool` 标注 fallback，见 S60.1）；私有双模式构建 exit 0；容差与 fail-closed 口径未变。
- 图纸：`--convert-dwg` 实跑登记 113 源全部 `dwg_conversion_unavailable`（`dwg_converted=0`，本机无 LibreDWG/ODA，探测均为 None），实体索引 0；LibreOffice 探测可用（标准路径命中），旧版 Office 转换 17 件生效。ZIP 本轮 0 件（`zip_unpacked` 无派生）。Ollama 未运行（回环不可达），扫描 OCR 抽样如实记为未实测。

私有完整对比报告位于本机 `%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\` 私有区（不入仓）；本交付记录仅含上述脱敏计数。残余：真实评分表/补遗语义仍需 Agent 抽取与人工复核，DWG 几何索引待本机安装转换器后实测，正式交付仍需人工逐页视觉审核与专家签认。

## 验证数字（实测）

- 新增专项：`tests/test_typography_fallback.py` 5 例、`tests/test_s60_recall_hardening.py` 17 例、`tests/test_s60_dwg_and_zip_ingest.py` 10 例，合计 32 例全 PASS。
- 排版三文件：`test_typography.py + test_document_components.py + test_benchmark_hvac.py` 全部通过（34 例，几何用例由 skip 转真实运行）。
- 全量 `-m "not real_ocr"`：**0 failed**（重跑 exit 0；首轮 1 failed 为 `test_unsupported_dwg_is_recorded` 类型口径更新，已修正并复验受影响组全绿）。
- `scripts/docs/check_capabilities.py`：全部 PASS（6 项）。
- 本机 Skill 已同步（`install --force`，tool-usage 覆盖并备份）。
- 零泄漏：改动文件 + 新增行扫描（项目名片段/网盘路径）命中 0；提交信息与交付记录无私有敏感词。
