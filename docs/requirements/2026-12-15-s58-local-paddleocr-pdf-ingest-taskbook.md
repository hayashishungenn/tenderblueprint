# 2026-12-15 S58 本地 PaddleOCR-VL 接入扫描版 PDF 解析任务书

基线提交：`19ec0cd`。

## 一、建设目标

打通 `ingest` 阶段对扫描版/无文本层 PDF 与图片的本地高精度 OCR 识别能力：
1. 在 `src/tenderblueprint/ingest/ocr.py` 中新增 **`paddle_ollama`（本地 Ollama PaddleOCR-VL）** 后端，直接复用 `distill/book_ocr.py` 已加固的回环校验与禁用重定向客户端，严禁外发任何真实招采资料。
2. 升级 `pdf_page_to_png`，支持优先使用 `.venv` 已安装的 **`pypdfium2`** 渲染 PDF 页面为 PNG（不可用时回退 `pdftoppm`），消除 Windows 环境缺失 `pdftoppm`（Poppler）导致的 OCR 阻断。
3. 在 `ingest/indexer.py`、`cli.py ingest` 与 `doctor` 中完整透传 `--ocr-backend auto|paddle_ollama|tesseract`、`--ocr-model`、`--ocr-base-url`、`--ocr-dpi`，所有 OCR 产物继续标记需人工复核（不冒充原生文本层）。

---

## 二、分项实施清单

### S58.1 `ingest/ocr.py` 双后端与 `pypdfium2` 渲染
1. **PDF 渲染升级（`pdf_page_to_png`）**：
   - 校验 `page >= 1`、`72 <= dpi <= 600`；
   - 优先使用 `pypdfium2`（纯本地渲染，`scale = dpi / 72.0`，保存为 PNG）——不再因缺少 `pdftoppm` 阻断；
   - 若环境未安装 `pypdfium2`，自动回退现有 `pdftoppm` 子进程逻辑；两者皆不可用时返回明确错误。
2. **新增 `paddle_ollama` 后端**：
   - 复用 `tenderblueprint.distill.book_ocr` 的 `OllamaConfig`（强制校验回环地址 `127.0.0.1`/`localhost`/`::1`，非回环立即报错拒绝）、`OllamaClient`（禁用 HTTP 重定向，显式 connect/read 超时）与 `DEFAULT_MODEL`（默认 `PaddleOCR-VL` 系列，允许通过 `model` 参数或 `TENDERBLUEPRINT_OCR_MODEL` 覆盖）；
   - 新增 `paddle_ocr_available(base_url=..., model=...) -> tuple[bool, str]`：仅发轻量 `/api/tags` 回环探测（短超时 `connect_timeout <= 3s`），不发推理请求；服务未启动时返回清晰提示（如 `本地 Ollama 未运行，请先启动 ollama serve`）；
   - 新增 `ocr_image_paddle(image_path, *, base_url=..., model=..., transport=None) -> OcrResult`（支持依赖注入 `transport` 便于离线单测），返回 `OcrResult(text=..., engine=f"paddle_ollama:{model}")`。
3. **统一入口 `ocr_available` 与 `ocr_image`**：
   - 支持 `backend: str = "auto"`（允许 `"auto"`, `"paddle_ollama"`, `"tesseract"`，非法值显式返回错误）；
   - `auto` 策略：优先检查本地回环 `paddle_ollama`，可用则走 `paddle_ollama`；否则回退 `tesseract`（需 `pypdfium2` 或 `pdftoppm` 之一可用）；
   - 保持对旧调用签名 `ocr_available(lang=..., require_pdftoppm=...)` 与 `ocr_image(image_path, lang=...)` 的 100% 向后兼容。

### S58.2 `ingest/indexer.py`、`cli.py`、`doctor` 与 Skill 文档同步
1. `src/tenderblueprint/ingest/indexer.py`：`index_inputs(..., run_ocr=False, ocr_backend="auto", ocr_model=None, ocr_base_url=None, ocr_dpi=200)` 透传参数到 `ocr_available` / `ocr_image` / `pdf_page_to_png`，记录实际使用的 `ocr_engine`，OCR 文本继续写入 `needs_human_review=True` 与独立说明，不冒充原生文本层。
2. `src/tenderblueprint/cli.py`：
   - `ingest` 子命令新增 `--ocr-backend`（`auto`/`paddle_ollama`/`tesseract`，默认 `auto`）、`--ocr-model`、`--ocr-base-url`、`--ocr-dpi`；
   - `doctor` 检查中补充报告 `pypdfium2` 渲染可用性与本地回环 Ollama PaddleOCR 状态（未启动报 `warn` 而非 `error`，不阻断无 OCR 工作流）。
3. 同步更新 `skills/tenderblueprint/references/core/tool-usage.md`（说明 `ingest --ocr --ocr-backend paddle_ollama` 与回环安全边界），并同步刷新本机 `~/.agents/skills/tenderblueprint`。

### S58.3 测试与验收
1. 新增/扩展 `tests/test_ocr.py`（全部离线 mock + 合成 PDF，禁止标记为 `real_ocr` 且不依赖真实 Ollama 进程）：
   - `pypdfium2` 渲染合成 PDF 页面为有效 PNG（验证无 `pdftoppm` 也可渲染）；
   - `paddle_ollama` 正常识别（mock `transport` 返回中文文本）与 `engine` 标识；
   - 非回环 `base_url`（如 `http://example.com:11434`）被强制拒绝；
   - 本地 Ollama 未启动/连接拒绝时返回清晰错误，且 `backend="auto"` 正确回退到 `tesseract`（或报明确双后端不可用原因）；
   - `index_inputs(..., run_ocr=True, ocr_backend="paddle_ollama")` 对无文本层合成 PDF 跑通端到端识别并标记 `needs_human_review=True`；
   - `cli.py ingest --ocr --ocr-backend` 参数解析与 `doctor --json` 字段检查。
2. 跑通 `tests/test_ocr.py`、`tests/test_ingest*.py`、`tests/test_skill.py`、`scripts/docs/check_capabilities.py`，写入交付记录 `docs/audit/2026-12-15-s58-local-paddleocr-delivery.md` 后提交。
