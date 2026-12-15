# S59 交付记录：旧版 Office 隔离转换接入（2026-12-15）

## 1. 交付内容

### 1.1 `src/tenderblueprint/ingest/legacy_office.py`（新增）

- 探测：`find_soffice()` 按 `TENDERBLUEPRINT_SOFFICE_BIN` → `soffice`/`libreoffice` (PATH) → Windows 标准路径顺序定位 `soffice`；环境变量指向不存在路径时回退后续查找；`legacy_office_available()` 返回 `(bool, str)`。
- 转换：`convert_legacy_office(src, out_dir, *, soffice_bin=None, timeout=120)` 支持 `.doc`→`docx`、`.ppt`→`pptx`、`.xls`→`xlsx`，其余扩展名显式拒绝；产物按源文件 SHA-256 前 16 位分页至 `<out_dir>/<sha256[:16]>/<stem>.<ext>`，非空命中直接复用；每次调用在独立临时目录下预建 `<tmp>/profile/user` 并以三斜杠 `file:///` URL 传入 `-env:UserInstallation`（加 `--invisible --norestore`，防与已打开实例冲突/首次启动挂起），全部路径 `resolve()` 防前导 `-` 注入，`subprocess.run(..., timeout, encoding="utf-8", errors="replace")`；校验产物非空后同目录 `.part` 暂存 + `os.replace` 原子落盘，`finally` 清理临时目录；超时/非零退出/产物为空/进程启动失败均返回 `ConvertResult(path=None, error=..., converter="libreoffice")`，源文件只读不改动。

### 1.2 索引与工作表链路

- `ingest/indexer.py`：`index_inputs(..., convert_legacy=False)` 新增开关；开启且命中 `.doc`/`.ppt`/`.xls`（`detect_type` 为 `other`）时调 `convert_legacy_office` 转至 `analysis/converted/`，成功复用 `_extract_docx`/`_extract_pptx`/`_extract_xlsx` 并在索引项与 `data/sources.json` 记录附加 `converted_from`、`converted_path`（项目相对路径）、`converter="libreoffice"`；失败/无 soffice 时维持 `unsupported` 并记录具体原因。
- `ingest/sheets.py`：源记录含 `.xls` + `converted_path`（`.xlsx`）时纳入工作表抽取，直接对转换后 `.xlsx` 抽取结构与公式，报告保留转换溯源字段；`unsafe_path`/`source_missing` 检查改走实际抽取路径并明确报错。

### 1.3 CLI 与 doctor

- `cli.py ingest` 新增 `--convert-legacy`（透传至 `index_inputs`）。
- `doctor` 新增 `optional:legacy_office:soffice` 项（`required=false`）：可用时 `ok:<路径>`，缺失时 `warn` 并提示安装/LibreOffice 依赖（不阻断核心工作流）。

### 1.4 文档与能力台账

- `skills/tenderblueprint/references/core/tool-usage.md`：依赖表、命令表与 `ingest` 长段补充 `--convert-legacy` 说明与隔离/缓存/降级语义。
- `docs/capability-registry.md`：资料索引条目与“已实现”新增 S59 条目，文档解析深度口径同步。

## 2. 测试结果

- 新增 `tests/test_legacy_office.py`（14 例）：映射校验、不支持扩展名拒绝、缺 soffice 降级、环境变量失效回退/命中、`UserInstallation` 隔离与超时参数、非零退出/超时结构化错误、同哈希缓存复用、`index_inputs(convert_legacy=True)` 端到端 mock（状态/`converted_from`/`converted_path`/源字节不变）、默认未开开关降级、转换失败降级、`.xls`→`extract_sheets` 链路、CLI `--convert-legacy`、doctor 检查项。
- 本机真实冒烟（临时目录脚本，未入库）：openpyxl 合成种子 `xlsx` → LibreOffice 原生转 `.xls` → `convert_legacy_office` 转回 `.xlsx`，工作表名与单元格值往返一致，二次调用命中缓存。
- 回归（均以 `uv run pytest -q -p no:cacheprovider`，`-m "not real_ocr"` 排除真实 OCR，未运行 `real_ocr`）：
  - `tests/test_legacy_office.py` + `tests/test_ingest.py` + `tests/test_skill.py` + `tests/test_cli.py` 合跑：exit 0（45 点）。
  - `tests/test_ocr.py -m "not real_ocr"`：exit 0（14 点）。
  - 另含 `tests/test_ingest*.py` 通配收集与单独复跑，均 exit 0。
- `scripts/docs/check_capabilities.py`：PASS（20 命令口径一致，含新增 doctor 检查不影响命令数）。

## 3. 本机同步与边界

- 已执行 `python scripts/install.py install --target ~/.agents/skills/tenderblueprint --force`：34 个 Skill 文件同步，`tool-usage.md` 哈希与仓库一致（旧版备份至 `.tenderblueprint-backups/20261215T030254Z/`）。
- 零新增强制依赖；未修改 `input/` 语义（产物只写 `analysis/converted/`）；未引入任何本机私有路径或真实标书内容（测试种子均为合成字节）；源码 UTF-8 without BOM。
- 限制：依赖本机 LibreOffice，真实旧版标书样本未验证；转换仅做格式桥接，版式/样式保真度取决于 LibreOffice，不冒充原生解析层；`.doc` 旧版二进制直接转换失败时按 `unsupported` 降级并提示改提供现代 OOXML 导出件。
