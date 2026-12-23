# 投标蓝图本地验收

2026-12-23：Windows GitHub Actions 停用并移除；原云端 test/compile/wheel/security 四类门禁全部转为本机命令。严禁上传投标、客户数据或产物。以下从仓库根目录执行，使用现有 CLI、隔离临时目录与本机真实字体；不擅改例程或锁文件。

## 环境及测试
- 核对 Python 3.11、3.14、uv、Typst 0.15.1、Poppler(pdftotext)及 Noto Serif SC/Noto Sans SC；如实际成品要求 SimSun/SimHei/Source Han Sans，必须用真实字体核验，不能用 Noto 校准结果冒充。
- 分别执行 `uv sync --locked --all-extras --python 3.11` 和 `uv run --no-sync --python 3.11 pytest -ra -m "not real_ocr"`；3.14 同样执行，额外 `--cov=tenderblueprint --cov-report=term-missing --cov-report=xml`。同一 venv 顺序执行，不并发复用。
- 真实编译门禁：`uv run --no-sync --python 3.14 pytest -ra tests/test_document_build.py tests/test_typography.py tests/test_export.py tests/test_review.py tests/test_visual_build.py tests/test_visual_layouts.py tests/test_visual_regressions.py tests/test_tables.py tests/test_draw.py tests/test_benchmark_hvac.py`。缺 Typst、字体、pdftotext、pypdfium2 必须报告阻塞，不将 skip 当成通过。
- `uv run --no-sync --python 3.14 python scripts/docs/check_capabilities.py`。在隔离的本地合成示例工程运行 `scripts/e2e/run_benchmark_hvac.py`、`scripts/e2e/run_phase9_demo.py`，再跑 `tests/test_benchmark_hvac.py -ra`；可按已有示例的真实字体或临时副本 Noto 适配分别验收，不改正式示例。检查生成 PDF 页数、文本、字体名、版式、图表和 report.json。只用本地 OCR；真实 OCR 用例按任务授权另跑。
## Wheel 安装验收
- `uv build --wheel --python 3.14 --out-dir dist`，计算 wheel SHA256。用全新的仓外临时 venv（`uv venv <目录> --python 3.14`）安装本次新生成的 wheel（`uv pip install --python <venv-python> <wheel>`）。从仓外 cwd 运行，不通过 src 注入。
- 核对 `tenderblueprint.__file__` 在 venv site-packages，`resource_root("schemas"/"templates"/"skills")` 含 JSON schemas、document/base.typ、tenderblueprint/SKILL.md。
- 从该 venv 运行 `tenderblueprint doctor --json`；CLI `init --project <新临时合成项目> --name "wheel smoke"`，以无敏感信息的合成章节和本机可用字体填充配置，再 `build --project <临时项目> --mode document`。验收 main.pdf 存在、report.json pages>=2、text_chars>0、blockers=false；输出日志、哈希，绝不覆盖真实投标文件。
## 安全门禁
- `uv export --locked --all-extras --format requirements-txt --no-emit-project --no-hashes > requirements-audit.txt`；`uvx pip-audit@2.10.1 -r requirements-audit.txt`（仅查公开依赖漏洞，不上传客户文档）；`uv run --no-sync --python 3.14 python scripts/ci/check_licenses.py`；本机可信 Gitleaks 8.30.1 或已核实版本执行 `gitleaks git --redact --no-banner .`。有漏洞或密钥信号必须报告，不上传扫描结果。
- 测试/编译/打包/安全各项记录命令、退出码、通过/失败/跳过数、日志位置。当前任务涉及的检查必须实跑；未覆盖的完整矩阵或实机项如实注明，不创建 GitHub 工作流。
