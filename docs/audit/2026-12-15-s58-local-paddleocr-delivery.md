# S58 本地 PaddleOCR-VL 接入交付记录（2026-12-15）

基线提交：`19ec0cd`（S57）。任务书：`docs/requirements/2026-12-15-s58-local-paddleocr-pdf-ingest-taskbook.md`。

## 交付内容

### S58.1 双后端与 pypdfium2 渲染（`src/tenderblueprint/ingest/ocr.py`）

- `pdf_page_to_png`：校验 `page >= 1` 与 `72 <= dpi <= 600`；优先用 `pypdfium2`（`scale = dpi/72.0`）渲染 PNG，无需 Poppler；不可用时回退 `pdftoppm` 子进程；两者皆不可用时返回明确错误（“未找到 PDF 渲染器：请安装 pypdfium2（extra: render）或 pdftoppm（Poppler）”）。
- `pdf_render_available()`：报告渲染可用性（`ok:pypdfium2`/`ok:pdftoppm`）。
- `paddle_ollama` 后端：复用 `distill/book_ocr.py` 的 `OllamaConfig`（强制回环校验，`127.0.0.1`/`localhost`/`::1`）与 `OllamaClient`（禁用重定向、显式超时）；`paddle_ocr_available(base_url, model, transport)` 仅轻量探测 `/api/tags`（`connect_timeout <= 3s`），未运行返回“本地 Ollama 未运行，请先启动 ollama serve…”；`ocr_image_paddle(...)` 返回 `OcrResult(engine=f"paddle_ollama:{model}")`，支持 `transport` 注入。模型默认 `AuditAid/PaddleOCR-VL-1.8-GGUF:latest`，可由参数或 `TENDERBLUEPRINT_OCR_MODEL` 覆盖；`base_url` 默认回环，可由 `TENDERBLUEPRINT_OLLAMA_BASE_URL` 覆盖。
- 统一入口：`ocr_available(..., backend="auto|paddle_ollama|tesseract")` 与 `ocr_image(..., backend=...)`；`auto` 优先回环 paddle，不可用回退 tesseract。旧签名 `ocr_available(lang=..., require_pdftoppm=...)`、`ocr_image(image_path, lang=...)` 保持兼容（`require_pdftoppm=True` 仍表示“须有渲染器”）。
- 循环导入处理：`ingest.ocr` 运行时延迟导入 `distill.book_ocr`（`TYPE_CHECKING` 块 + `_book_ocr()`），无环。

### S58.2 indexer / CLI / doctor / Skill 同步

- `ingest/indexer.py`：`index_inputs(..., ocr=False, ocr_lang=..., ocr_dpi=..., *, run_ocr=None, ocr_backend="auto", ocr_model=None, ocr_base_url=None, ocr_transport=None)` 透传到 `_extract_pdf`/`_extract_image`；OCR 条目写入 `needs_human_review=True`（源级与页级），`ocr_engine` 记录实际引擎（`paddle_ollama:<model>` 或 Tesseract 版本串），`parser` 改为 `pypdf+ocr`/`ocr`，说明文案为“OCR 结果需人工复核，不冒充原生文本层”。旧调用 `index_inputs(project, ocr=True)` 不变。
- `cli.py ingest`：新增 `--ocr-backend`（`auto|paddle_ollama|tesseract`，默认 `auto`）、`--ocr-model`、`--ocr-base-url`、`--ocr-dpi`（默认 200）。
- `doctor`：新增 `optional:ocr:pypdfium2`、`optional:ocr:paddle_ollama` 检查（未运行报 `warn`，不阻断无 OCR 工作流）；保留 `optional:ocr:pdftoppm` 检查名。
- Skill 文档 `skills/tenderblueprint/references/core/tool-usage.md`：说明 `ingest --ocr --ocr-backend paddle_ollama` 与回环安全边界；已同步 `~/.agents/skills/tenderblueprint`（`install --force`，34 文件，`tool-usage.md` 覆盖并备份）。

### S58.3 测试验收（全部离线 mock + 合成文件，无 real_ocr）

新增 `tests/test_ocr.py`（14 例）：pypdfium2 渲染合成空白 PDF 为有效 PNG、页码/DPI 校验、`pdf_render_available` 优先 pypdfium2、paddle mock 识别与 engine 标识、非回环地址被强制拒绝、探测仅 `/api/tags`、未运行清晰错误、`auto` 回退 tesseract、`index_inputs` 端到端（PDF 与图片）标记 `needs_human_review=True` 与 `ocr_engine`、CLI 参数解析、`doctor --json` 字段。

## 验证结果

- `tests/test_ocr.py`：14 passed。
- `tests/test_ingest.py` + `tests/test_cli.py` + `tests/test_skill.py`：31 passed（无回归）。
- `scripts/docs/check_capabilities.py`：PASS（20 命令一致）。
- 全量回归（`-m 'not real_ocr'`）：13 项失败，均为既有环境问题，与本次改动无关：失败用例集中在 `test_typography.py`（11 例）、`test_benchmark_hvac.py`、`test_document_components.py`，共同原因为本机 `pdftotext` 为 Xpdf 4.06（无 `-bbox` 词框输出），`typography_checks` 报 `unverified`；对同一用例回退至未改动代码复跑结果相同（git stash 前后均失败），确认非本次回归。本机 `pdftoppm` 缺失时 S58 的 `pypdfium2` 渲染路径可弥补 OCR 渲染缺口，但排版词框检查仍需 Poppler `pdftotext -bbox`。

真实 Ollama 未在本轮启动（禁止常驻外部进程）；真实招标样本与准确率仍待验证，不冒充已验证。
