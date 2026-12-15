# 任务书：S60 真实招标准确度突破（排版几何跨平台兜底、评分表/补遗召回增强、DWG 与 ZIP 安全接入、双轮盲测对比）

- **日期**：2026-12-15
- **范围**：针对 S57 真实工程盲测与 S58/C1–C20 回归中暴露的四大准确度与环境短板，做可验证的通用工程化加固：
  1. **S60.1 排版几何测量 `pdfplumber` 词框兜底**：解决 Windows/Xpdf 4.06 缺少 Poppler `pdftotext -bbox` 导致的 13 项既有基线测试失败与真实项目 `typography_checks: unverified` 问题；
  2. **S60.2 真实招标评分表与补遗候选召回增强**：解决 S57 真实盲测中 1,562 张 PDF 表格命中评分表 0 张、补遗候选 0 条的召回短板，同时严守「只做结构/候选、不自动生成语义、保留 `needs_review=True`」红线；
  3. **S60.3 可选 DWG→DXF 图纸索引打通与安全 ZIP 压缩包解包接入**：将 `interchange/dwg_adapter.py` 接入 `ingest --drawings --convert-dwg`，并新增 `ingest --unpack-zip` 安全只读解包至 `analysis/unpacked/`（复用 Zip-Slip/Zip-Bomb 防护），消除真实标包中大批量 DWG 与 ZIP 只能标记 `unsupported` 的缺口；
  4. **S60.4 本机私有真实项目 S57 vs S58+S59+S60 前后对比复验 + 脱敏回归测试 + 零泄漏扫描**。
- **前置依赖**：必须在 S59（旧版 Office `.doc`/`.ppt`/`.xls` 转换）合并落盘后执行，避免并发修改 `ingest/indexer.py` 与 `cli.py`。

---

## 0. 全局红线（不可违反）

1. **严格脱敏与零泄漏**：任何私有授权项目的真实名称、建设单位、人名、网盘路径、招标原文或文件名一律不得写入 Git 跟踪文件、代码、测试、交付记录或提交信息。真实项目复验报告仅写入本机 `%LOCALAPPDATA%\TenderBlueprint\` 私有工作区。
2. **输入目录严格只读**：`input/` 目录下任何文件不得原地修改、原地解压或原地覆盖；转换/解包产物只允许写入项目输出区 `analysis/converted/` 与 `analysis/unpacked/`。
3. **Fail-Closed 门禁不得弱化**：
   - 排版几何检查的字号容差（±0.1pt）、基线距/缩进容差（±0.5pt）和 `font_found=False -> unverified` 规则不得放宽；当 `pdftotext` 与 `pdfplumber` 均不可用或无词框输出时，仍必须返回 `unverified`。
   - 评分表与补遗增强只提升「结构/来源候选召回」，绝不自动生成 `criteria.json` 或自动应用补遗覆盖，所有候选必须保留 `needs_review=True` 并接受 `req-import` / `addendum` 校验。
   - DWG 转换继续遵守 `interchange/dwg_adapter.py` 的许可门禁与显式 opt-in；转换后的 DXF 仍保持 `scale.status="unverified"` 与 `measurement_allowed=false`。
   - ZIP 解包必须显式 `--unpack-zip` 开启，严禁静默递归解压嵌套炸弹或写出目标目录之外。
4. **测试边界**：不跑 `-m real_ocr`；不触发外部网络请求；全量 `-m "not real_ocr"` 目标为 **0 failed**（消除既有 13 项 Xpdf `-bbox` 失败）。

---

## S60.1 排版几何测量 `pdfplumber` 词框兜底（消除 13 项基线失败）

### 背景与根因
- 现有 `src/tenderblueprint/typesetting/document.py` 的 `_bbox_pages(pdf_path)`（约第 1072–1121 行）仅调用外部命令 `pdftotext -bbox`。
- 在 Windows 环境若安装的是 Xpdf 4.06 而非 Poppler，`pdftotext` 不支持 `-bbox` XML 词框输出，导致 `_bbox_pages()` 返回 `([], [], version)`，进而引发：
  - 12–13 项 `test_typography.py` / `test_document_components.py` / `test_benchmark_hvac.py` 测试在 Windows 下稳定失败；
  - 真实项目双模式 PDF 编译后 `typography_checks` 恒为 `unverified`。

### 改造要求
1. **在 `src/tenderblueprint/typesetting/document.py` 的 `_bbox_pages(pdf_path)` 中增加 `pdfplumber` 词框兜底**：
   - 优先路径不变：若 `pdftotext` 存在且 `-bbox` 返回有效 `<word ...>` XML，保持原结果与原版本字符串不变（确保 Linux/macOS Poppler CI 行为零漂移）。
   - 兜底触发条件：当 `pdftotext` 缺失，或 `pdftotext -bbox` 返回非零退出码 / 输出不含 `<word` 时，尝试导入 `pdfplumber` 读取逐页宽高与词框：
     - 每页调用 `page.extract_words(use_text_flow=True, keep_blank_chars=False)`（或按需调校 `x_tolerance`/`y_tolerance` 使中英文词框切分与 Poppler 坐标口径一致），映射为与 Poppler 同构的字典列表：`{"xMin": float(w["x0"]), "yMin": float(w["top"]), "xMax": float(w["x1"]), "yMax": float(w["bottom"]), "text": w["text"], "order": idx}`；
     - 页面尺寸列表 `sizes` 写入 `(float(page.width), float(page.height))`；
     - 返回工具标识字符串 `f"pdfplumber {ver} (fallback)"`（若同时存在 Xpdf 版本，可记为 `f"pdfplumber {ver} (fallback; pdftotext={version})"`，确保审计数源可追溯）。
   - 失败保持 fail-closed：若 `pdfplumber` 未安装、打开失败或词框为空，仍返回 `([], [], version)`，上层 `_measure_typography()` 维持 `status="unverified"`。
2. **核查并兼容既有 `unverified` 负例测试**：
   - 检查 `tests/test_typography.py` 及 `tests/test_doctor.py` 中通过 monkeypatch `shutil.which("pdftotext")` 为 `None` 来验证 `unverified` 的测试用例：
     - 将 `pdfplumber` 词框提取封装为独立内部辅助函数 `_pdfplumber_bbox_pages(pdf_path)`，方便精确单测与 monkeypatch；
     - 对确实旨在测试「全部词框后端缺失时返回 `unverified`」的既有测试，按需同步或补充双后端缺失测试，严禁删减 `unverified` 门禁测试。
3. **同步 `doctor` 诊断口径**：
   - 在 `src/tenderblueprint/cli.py`（或对应 `doctor` 检查函数）的 `pdftotext` 词框冒烟项中，若 `pdftotext -bbox` 不可用但 `pdfplumber` 可用，给出明确状态说明（例如标注 `fallback=pdfplumber`），既不掩盖 Xpdf 缺失，也准确反映本机排版几何测量可用。

### 验收标准
- 本机运行 `.venv\Scripts\python.exe -m pytest tests/test_typography.py tests/test_document_components.py tests/test_benchmark_hvac.py` 全部通过（0 failed）。
- 全量 `.venv\Scripts\python.exe -m pytest -m "not real_ocr"` **0 failed**。
- 新增 `tests/test_typography_fallback.py`（或在 `tests/test_typography.py` 追加）：覆盖 Poppler 缺失自动切 `pdfplumber` 测量通过、Xpdf 非 `-bbox` 输出自动切 `pdfplumber`、双后端均缺失仍返回 `unverified` 三条路径。

---

## S60.2 真实招标评分表与补遗候选召回增强

### 背景与根因
- S57 真实工程盲测从 189 份 PDF 中抽出了 1,562 张表格，但 `scoring_table` 命中 **0 张**、`addendum_extract` 命中 **0 条**。
- 根因定位：
  1. `src/tenderblueprint/ingest/tables.py`（第 43–51 行 `SCORING_KEYWORDS` 与第 131–133 行 `_is_scoring_header`）仅检查 7 个中文词且只扫表头行；真实 EPC/工业/外资/总包招标的评分表常见表头包括 `评审内容`、`评审标准`、`评审办法`、`评价因素`、`评价指标`、`打分标准`、`权重`、`最高分`、`满分`、`技术标`、`商务标`、`Score`、`Weight`、`Criteria`、`Points`、`Evaluation`，且部分表格在首行/合并标题行或前两行数据中出现分值列（如 `10分`、`15%`）。
  2. `src/tenderblueprint/requirements/scoring_table.py`（第 53–58 行 `_ROLE_ALIASES`）别名偏窄，缺少 `评审内容`/`评审要素`/`评价指标`/`技术要求`/`权重`/`满分`/`最高分`/`分值权重`/`评分细则`/`评审标准`/`打分标准`/`Item`/`Criteria`/`Weight`/`Score`/`Max Score`/`Points`/`Standard` 等常见中英文列头；此外当 `header_text` 含换行、全角括号或单位后缀（如 `分值（分）`、`权重(%)`）时需先做规范化匹配。
  3. `src/tenderblueprint/requirements/addendum_extract.py`（第 39–48 行关键词与 `ELIGIBLE_TYPES`）仅含 8 个中文词，缺少 `答疑纪要`、`澄清函`、`技术澄清`、`招标补充`、`变更通知`、`更正公告`、`问题回复`、`Q&A`、`QA`、`Addendum`、`Clarification`、`RFI`、`Amendment`、`Corrigendum`、`Minutes`；同时扫描文本前缀窗口 `FIRST_TEXT_CHARS=4000` 对含长封面/目录的文件偏短，且需纳入 `.xlsx` 及 S59 转换后可读产物（经由已建立的提取文本/来源索引，绝不读未授权路径）。

### 改造要求
1. **`src/tenderblueprint/ingest/tables.py`**：
   - 扩充 `SCORING_KEYWORDS`（覆盖上述中文与英文大小写无关词根，英文按词边界或小写匹配避免误命中普通英文单词）。
   - 增强 `_is_scoring_header(header_text, rows=None)`（保持向后兼容，第二参数可选）：
     - 先查规范化后的 `header_text`；
     - 若首行表头未命中，再检查合并标题行（row 0 全跨列横幅）或次行表头（最多前 2 行），并结合「存在分值/权重列头或至少两行含分值模式（如 `\d+(\.\d+)?\s*(分|%)`）」的组合条件，降低纯技术参数表的误报。
2. **`src/tenderblueprint/requirements/scoring_table.py`**：
   - 扩充 `_ROLE_ALIASES`（`index` / `item` / `score` / `criteria`）覆盖中英文真实招标列头；
   - 增加列头规范化清洗（去空白、去括号内单位如 `（分）`/`(%)`/`(pts)`、小写化），但输出 `header_text` 仍保留原表头文本；
   - 保留 `needs_review=True`、`Decimal` 分值解析、与「不自动产出 `criteria.json`」的既有契约。
3. **`src/tenderblueprint/requirements/addendum_extract.py`**：
   - 扩充文件名与正文关键词列表（中英文答疑/澄清/补遗/变更/RFI/Q&A，英文使用词边界正则 `\b(rfi|q&a|addendum|clarification|amendment|corrigendum)\b` 防止子串误报）；
   - 将正文首段扫描窗口从 4000 字符提升至 8000 字符（或前 3 页文本），并支持扫描已入库的 `.xlsx` 表头/首表文本及 S59 转换后的 `.docx`/`.xlsx`/`.pptx` 文本；
   - 输出候选结构保持原有 Schema，新增 `match_channel`（`filename` / `text_head` / `sheet_head`）以便人工复核定位。

### 验收标准
- 新增 `tests/test_s60_recall_hardening.py`：
  - 覆盖 6 类真实脱敏合成评分表样式（中式工程量/技术标双行表头、括号带单位表头、横幅标题+次行表头、中英双语 EPC 评分表、权重百分比表、普通设备参数表负例不误报）；
  - 覆盖 6 类脱敏合成补遗/澄清样本（中文答疑纪要、变更通知、英文 Clarification/RFI/Addendum、`xlsx` 答疑汇总表、普通施工方案负例不误报）；
  - 确认所有候选均带 `needs_review=True`，不生成或修改 `criteria.json`。

---

## S60.3 可选 DWG→DXF 图纸索引打通与安全 ZIP 压缩包解包

### 背景与根因
- S57 真实盲测中 132 个 `unsupported` 文件绝大多数为 `.dwg`（约 113 个）、旧 Office（已由 S59 覆盖）及 `.zip` 压缩包。
- `src/tenderblueprint/interchange/dwg_adapter.py` 已实现受控的 DWG→DXF 转换适配器，但尚未接入 `ingest/drawings.py` 与 `cli.py`。
- `.zip` 标包目前直接标记 `unsupported`，用户必须手工解压到 `input/` 外再复制，既易误污染 `input/` 也丢弃来源追溯。

### 改造要求
1. **DWG→DXF 接入 `ingest --drawings --convert-dwg`**：
   - 在 `src/tenderblueprint/ingest/drawings.py` 的 `extract_drawings()` 中新增可选参数 `convert_dwg: bool = False`、`dwg_converter: str | None = None`（默认值保持现有行为 100% 兼容）；
   - 当 `convert_dwg=True` 时，对 `sources.json` 中 `file_type == "dwg"` 的来源，调用 `interchange.dwg_adapter`（复用其许可检查与外部转换器探测）将 `.dwg` 转换到 `analysis/converted/dwg/<sha256[:16]>/<stem>.dxf`（基于源文件 SHA-256 缓存复用，绝不写入 `input/`）；
   - 对转换成功的 DXF 按既有 `ezdxf` 几何索引管线入库，并在图纸报告中记录 `converted_from_source_id`、`converter`、`scale.status="unverified"`、`measurement_allowed=false`；
   - 若本机无可用 DWG 转换器（无 LibreDWG / ODA），不崩溃、不静默丢弃：在 `drawings` 汇总报告中显式记录 `dwg_conversion_unavailable` 与跳过计数，退出码与既有部分跳过语义一致。
   - `cli.py` 的 `ingest` 子命令增加 `--convert-dwg` 开关并透传。
2. **安全 ZIP 压缩包解包接入 `ingest --unpack-zip`**：
   - 新建 `src/tenderblueprint/ingest/archive.py`：
     - 默认只读盘点：即使未传 `--unpack-zip`，若调用 `inspect_zip_archive()` 可列出压缩包内文件数与扩展名分布；
     - 当 `ingest --unpack-zip` 显式开启时，对 `input/` 中的 `.zip` 文件安全解包至 `analysis/unpacked/<sha256[:16]>/`（基于压缩包 SHA-256 缓存，不修改 `input/`）；
     - 强制安全防护（复用或对齐 `distill/package.py` 的红线）：
       - 拒绝绝对路径、`..` 路径穿越（Zip-Slip）、符号链接条目；
       - 单文件解压上限（默认 100 MB）、单压缩包总解压上限（默认 500 MB）、最大文件数（默认 1000）、最大压缩比（默认 100:1，防 Zip-Bomb）；
       - 仅解包一层（遇到嵌套 `.zip` 只登记 `nested_archive_skipped`，不递归展开）；
       - 中文文件名编码兜底（UTF-8 flag 未置位时按 `gbk`/`cp936` 安全解码，解码失败回退安全占位名并记录 warning）；
     - 解包后的文件作为派生来源登记进 `sources.json`（标明 `origin="unpacked_zip"`、`parent_source_id`、`archive_member`），随后正常参与文本抽取、表格抽取、S58 OCR、S59 旧 Office 转换或图纸索引；
     - 任何被安全守卫拒绝的条目必须写入 `analysis/unpacked/archive-report.json` 并标记 `blocked_entries`，不得静默吞掉。
   - `cli.py` 的 `ingest` 子命令增加 `--unpack-zip` 开关并透传，同步更新 `skills/tenderblueprint/references/core/tool-usage.md` 与 `docs/capability-registry.md`。

### 验收标准
- 新增 `tests/test_s60_dwg_and_zip_ingest.py`：
  - DWG 转换：mock 转换器成功路径（生成 DXF 索引 + SHA 缓存复用 + `measurement_allowed=false`）、无转换器路径（显式登记 `dwg_conversion_unavailable` 不崩溃）；
  - ZIP 解包：正常中英文文件解包并进入 `sources.json` 追溯、GBK 编码文件名正确还原、Zip-Slip（`../evil.txt`）被阻断、Zip-Bomb 超限被阻断、嵌套 ZIP 仅登记不递归展开、未传 `--unpack-zip` 时不解包。

---

## S60.4 私有真实项目前后对比复验、文档同步与最终核验

1. **私有真实项目二次盲测（仅在本机 `%LOCALAPPDATA%\TenderBlueprint\real-trial-2026-12-15\` 执行，严禁入仓）**：
   - 在私有隔离工作区以 S58 + S59 + S60 全链路重跑真实项目 `ingest`（含 `--convert-legacy --unpack-zip --tables --drawings --convert-dwg`，若本机 Ollama 运行则抽样实测 `--ocr-backend paddle_ollama`，未运行则如实记录）、`requirements` 评分表/补遗候选抽取、双模式 PDF 编译与排版几何核验；
   - 在私有目录输出 `trial-accuracy-delta-s57-vs-s60.md`，量化对比以下 6 项核心指标的前后变化：
     - 可读来源占比（对比 S57 `197 / 341`）；
     - `unsupported` 剩余数量与构成（对比 S57 `132`）；
     - 评分表候选命中数（对比 S57 `0`）；
     - 补遗/澄清候选命中数（对比 S57 `0`）；
     - 排版几何检查状态（对比 S57 `unverified` -> 期望 `verified` / `pass`）；
     - 仍剩余的客观瓶颈（如无本地 DWG 转换器、Ollama 服务状态、需人工签认项）。
   - 若复验中发现新的通用边界缺陷，在源码修复并补脱敏回归测试。
2. **文档、Skill 与打包同步**：
   - 更新 `skills/tenderblueprint/references/core/tool-usage.md`、`docs/capability-registry.md`；
   - 重新同步本机 `~/.agents/skills/tenderblueprint`（`install --force`）；
   - 运行 `python scripts/docs/check_capabilities.py` 确认全部 PASS；
   - 检查 `git status` 与远程推送状态（确保 S58 `43ca211`、S59 及 S60 均已推送到远端）。
3. **强制零泄漏扫描**：
   - 对本次全部改动文件、交付记录与最近提交日志执行关键词扫描，确认私有项目名称、建设单位、网盘路径命中数为 **0**。
4. **交付记录**：
   - 写入 `docs/audit/2026-12-15-s60-real-tender-accuracy-delivery.md`（仅含脱敏统计与验证证据，不含任何私有项目敏感词），单次规范提交并推送。
