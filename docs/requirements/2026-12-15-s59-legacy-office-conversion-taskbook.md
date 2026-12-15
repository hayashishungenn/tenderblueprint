# 2026-12-15 S59 旧版 Office（.doc / .ppt / .xls）自动转换接入任务书

前置任务书：S58（本地 PaddleOCR-VL 接入扫描版 PDF 解析）。

## 一、建设目标

解决真实招采文件与历史标书库中旧版二进制 Office 文件（`.doc`、`.ppt`、`.xls`）被标为 `unsupported` 的解析盲区：
1. 新增 `src/tenderblueprint/ingest/legacy_office.py`，通过本机 **LibreOffice Headless（`soffice`）** 将 `.doc` → `.docx`、`.ppt` → `.pptx`、`.xls` → `.xlsx` 转换至独立缓存目录（绝对保持原 `input/` 目录只读不改动）。
2. 无缝接入 `ingest/indexer.py`、`ingest/sheets.py`、`cli.py ingest --convert-legacy` 与 `doctor --json`，转换产物标注 `converted_from` 与 `converter`，缺失 LibreOffice 时清晰降级而不崩溃。

---

## 二、分项实施清单

### S59.1 `src/tenderblueprint/ingest/legacy_office.py` 转换引擎
1. **工具探测（`find_soffice` / `legacy_office_available`）**：
   - 查找顺序：`TENDERBLUEPRINT_SOFFICE_BIN` 环境变量 → `shutil.which("soffice")` / `shutil.which("libreoffice")` → Windows 标准路径 `C:\Program Files\LibreOffice\program\soffice.exe` 与 `C:\Program Files (x86)\LibreOffice\program\soffice.exe`；
   - 返回 `(bool, str)` 与可执行路径，不自动下载、不联网。
2. **隔离安全转换（`convert_legacy_office(src_path, out_dir, *, soffice_bin=None, timeout=120)`）**：
   - 支持映射：`{".doc": "docx", ".ppt": "pptx", ".xls": "xlsx"}`（其余扩展名显式拒绝）；
   - 按源文件 SHA-256 命名缓存子目录（`<out_dir>/<sha256[:16]>/<stem>.<target_ext>`），命中已有非空产物直接复用；
   - 每次调用创建独立临时目录作为 `-env:UserInstallation=file:///...`（防止与用户已打开的 LibreOffice 冲突）和隔离输出目录，使用 `subprocess.run(..., timeout=timeout, encoding="utf-8", errors="replace")`，路径全部 `.resolve()` 防前导 `-` 选项注入；
   - 校验目标文件生成且非空后原子替换到缓存目录，`finally` 清理临时目录；异常/超时/非零退出均返回结构化 `ConvertResult(path=None, error=..., converter="libreoffice")`，绝不修改源文件。

### S59.2 接入 `ingest/indexer.py`、`ingest/sheets.py`、`cli.py`、`doctor` 与 Skill 文档
1. `ingest/indexer.py`：
   - `index_inputs(..., convert_legacy: bool = False)`：当 `convert_legacy=True` 且遇到 `.doc`/`.ppt`/`.xls` 时，调用 `convert_legacy_office` 转换至 `analysis/converted/`，成功后直接复用 `_extract_docx`/`_extract_pptx`/`_extract_xlsx` 提取文本与页/表统计，并在源记录中附加 `converted_from`、`converted_path`（项目相对路径）、`converter="libreoffice"`；转换失败或未装 LibreOffice 时维持 `status="unsupported"` 并记录具体原因。
2. `ingest/sheets.py`：当源记录包含已转换的 `converted_path`（`.xlsx`）时，支持直接对转换后的 `.xlsx` 抽取工作表结构与公式。
3. `cli.py`：
   - `ingest` 子命令新增 `--convert-legacy` 开关；
   - `doctor` 检查报告本机 LibreOffice（`soffice`）可用状态（缺失报 `warn` 而非 `error`）。
4. 更新 `skills/tenderblueprint/references/core/tool-usage.md` 说明 `ingest --convert-legacy` 与本机 LibreOffice 依赖，同步刷新 `~/.agents/skills/tenderblueprint`。

### S59.3 测试与验收
1. 新增 `tests/test_legacy_office.py`：
   - 映射校验、不支持扩展名拒绝、缺 LibreOffice 降级、超时与非零退出处理、`UserInstallation` 参数隔离、同哈希缓存复用、原文件只读不改动；
   - `index_inputs(..., convert_legacy=True)` 端到端 mock 转换与文本提取、状态与 `converted_from` 字段验证；
   - `cli.py ingest --convert-legacy` 与 `doctor --json` 检查。
2. 跑通 `tests/test_legacy_office.py`、`tests/test_ingest*.py`、`tests/test_ocr.py`、`tests/test_skill.py` 与 `scripts/docs/check_capabilities.py`，写入交付记录 `docs/audit/2026-12-15-s59-legacy-office-delivery.md` 并提交。
