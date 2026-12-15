# Windows CI 与历史跳过项

2026-12-15 起项目只验收 Windows。GitHub Actions 的 Windows CI 仅手动运行，推送及拉取请求均不触发。工作流位于 `.github/workflows/windows.yml`，覆盖 Python 3.11 与 3.14、Typst 编译、仓外 wheel 和安全检查。下文三平台数据为历史记录。

- 更新日期：2026-12-11
- 依据：审计 §3 的远端 CI 实证（旧 main 六组矩阵每组 404/405 passed、2–3 failed、96 skipped）与
  `.github/workflows/ci.yml` 现行配置。CI 每个 job 把 `pytest -ra` 的 SKIPPED 行写入
  GitHub Step Summary，本文分类须与实际输出一致；实测计数以当次运行的
  `gh run view <id> --json jobs` 与 job 日志为准，本文只记录分类与原因，不预填通过数。

## 旧基线（未装 Typst 时，96 skipped/组）

| 类别 | 数量 | 原因原文 | 涉及文件（示例） |
|---|---:|---|---|
| 需要 typst | 89 | `需要 typst` | test_export（整文件）、test_visual_regressions（整文件）、test_document_build、test_visual_build、test_visual_layouts、test_document_components、test_benchmark_hvac、test_tables、test_draw、test_ingest、test_addendum_candidates、test_visual_defects、test_resume、test_cetz_graphics、test_antv_gallery、test_review（运行时 skip） |
| 需要 typst 与 pdftotext | 5 | `需要 typst 与 pdftotext(Poppler) 做 PDF 几何复核` | test_typography 的 5 个 PDF 几何用例 |
| 需要 tesseract 与 pdftoppm | 2 | `需要 tesseract(chi_sim) 与 pdftoppm` | test_ingest 的 test_image_ocr、test_scanned_pdf_ocr |

## R3-02 后各 job 的环境与预期 skip

CI 现行环境：六组矩阵（ubuntu/windows/macos × py3.11/3.14）均安装 Typst 0.15.1
（setup-typst 固定 SHA fbac17edf51dfb2f55acc53e0519c58fc4c9f597，v5.3.3）；
Ubuntu 额外安装 `fonts-noto-cjk poppler-utils tesseract-ocr tesseract-ocr-chi-sim`；
Windows/macOS 在 job 内下载开源 Noto Serif SC（Serif2.003）与 Noto Sans SC
（Sans2.004），经 `TYPST_FONT_PATHS` 供 Typst 回退口径（仅结构/文本断言，
不产生宋体校准结论）；真实编译门禁 compile/wheel 在 windows-latest 上运行
并额外下载 Poppler v26.09.0-0 入 PATH；
依赖统一 `uv sync --locked --all-extras` + `uv run --no-sync`。因此旧基线的
「需要 typst」89 项在 CI 不再 skip，转为真实运行（下述字体门禁除外）。

| 类别 | 原因原文（pytest -ra） | 测试 | 在哪些 job skip | 为何仍 skip / 不 skip |
|---|---|---|---|---|
| 宋体校准度量 | `需要真实 SimSun 字体做宋体校准复核（CI 开源替代字体不冒充宋体度量）` | test_typography::test_pdf_traditional_typography_passes、test_exact_mode_pdf_pitch | Ubuntu（有 pdftotext、无 SimSun）；Windows/macOS 先因缺 pdftotext 触发下行原因 | 两用例断言字号/基线距/缩进容差，期望值来自 SimSun 校准常数；Noto Serif CJK SC 同参数基线距 17.5066pt 与 SimSun 17.0299pt 之差已达容差边缘，不能冒充宋体通过 |
| typst+pdftotext 几何复核 | `需要 typst 与 pdftotext(Poppler) 做 PDF 几何复核` | test_typography 其余 PDF 用例（表格/题注/列表、紧行距、unverified 阻断等结构断言） | 缺 pdftotext 的 runner 时 skip；Ubuntu（apt poppler-utils）、windows runner（自带）与 compile job（job 内下载 Poppler v26.09.0-0）真实运行 | 几何复核依赖 `pdftotext -bbox`；缺工具时业务代码记 unverified，测试层显式 skip |
| SimSun+SimHei 无阻断断言 | `需要 SimSun 与 SimHei 字体且字形完整（该用例断言无字体阻断/标题可抽取）` | test_document_build 的 5 个用例（test_build_document_pdf、test_anonymous_build_hides_tenderer、test_markdown_rich_structures、test_markdown_typst_injection_is_escaped、test_markdown_identifiers_with_underscore_and_star） | Ubuntu、macOS 缺字体时；GitHub Windows runner（`GITHUB_ACTIONS=true`，字体字形/ToUnicode 不完整、抽取为 NUL）恒定 skip | 这些用例配置 SimSun/SimHei 且断言 `blockers is False`、状态 `in_progress` 或标题文本可完整抽取；缺字体时业务代码报 font_missing 错误阻断或回退字形缺失，断言必然不成立，故前置字体可用性与完整性判断，不删断言；本机 Windows 完整字体环境真实运行 |
| 标题字体前置（运行时） | `缺少授权字体 SimHei，宋体几何断言待授权环境` 或 `GitHub Windows runner 字体字形/ToUnicode 不完整，文本抽取不可靠，宋体几何断言显式跳过（不冒充通过）`（`require_simsun()`） | test_typography::test_no_cover_no_toc、test_strict_unverified_blocks（含同文件其余 `require_simsun()` 用例） | 缺 SimSun 或 SimHei 的 runner；GitHub Windows runner 恒定 skip | 两用例涉及 traditional 配置的标题文本抽取与逐块排版判定；标题字体缺失或 GitHub Windows 字形不完整时标题抽取为 NUL、标题块被误归 body 误判字号，故前置完整字体对与平台完整性判断（与同文件其余 `require_simsun()` 用例同一口径）；本机 Windows 真实运行 |
| 长文回归字体前置 | `需要真实 SimSun 与 SimHei 字体且字形完整（长文用例断言基于宋体度量，替代字体不冒充）` | test_visual_regressions::test_document_long_text_and_continuous_chapters | Ubuntu、Windows、macOS 缺任一校准字体的 runner；GitHub Windows runner 恒定 skip | 长文用例为 traditional 配置：缺 SimSun 时回退字体度量不同致长 token 重叠误判；仅 SimSun 在场缺 SimHei 时构建被 font_missing 阻断、页索引为空；GitHub Windows 字形不完整时文本抽取不可靠。均显式 skip，本地完整字体环境真实运行 |
| Source Han Sans 无阻断断言 | `需要 Source Han Sans 字体（该用例断言无字体阻断）` | test_visual_build::test_build_visual_pdf、test_visual_layouts 的 2 个用例 | 全部 CI runner（Ubuntu 只有 Noto Sans CJK SC，族名不同；Windows/macOS 未预装 Source Han Sans） | 图片型默认字体为 Source Han Sans；同上，缺字体触发 font_missing 阻断。视觉编译本身由 test_visual_regressions 等不带无阻断断言的用例在回退字体下真实运行并做结构检查 |
| benchmark 示例字体 | `需要示例配置字体（SimSun/SimHei/Source Han Sans 或 CI 适配的 Noto CJK）` | test_benchmark_hvac::test_benchmark_dual_mode_build | 原仓库配置在全部 CI runner skip | 示例工程配置 SimSun/SimHei/Source Han Sans 且双模式断言无阻断。compile job（windows）在 git archive 临时副本中仅把示例字体适配为 Noto Serif SC/Noto Sans SC 后运行该测试与两个 e2e 脚本，原仓库配置不变（见下） |
| OCR 扫描件 | `缺少 SimHei 字体`（运行时 skip）；工具缺失时为 `需要 tesseract(chi_sim) 与 pdftoppm` | test_ingest::test_image_ocr、test_scanned_pdf_ocr | Ubuntu：工具齐全但扫描样本生成硬编码 `C:/Windows/Fonts/simhei.ttf`，运行时 skip；Windows/macOS：按工具可用性判定 | OCR 链路需 Tesseract chi_sim + pdftoppm + 可用 CJK 字体渲染样本；任一缺失显式 skip，不生成假样本 |
| 符号链接创建失败 | `当前环境无法创建符号链接（Windows 需开发者模式/提权）` | test_install 的链接用例（条件触发） | 仅当 runner 不能创建符号链接时 | 环境能力不足时显式 skip；正常 CI runner 可创建链接，实际运行 |

## 非 skip 的环境适配（不产生宋体校准结论）

- Ubuntu CI 用开源 Noto CJK 做结构性编译：配置了 SimSun 的用例在回退字体下编译，
  断言限于文本可检索、页数/尺寸、结构对账、渲染非空等与具体字体度量无关的内容。
- `Noto Serif CJK SC` 与 `Noto Serif SC` 在 `FONT_TYPOGRAPHY_CALIBRATION` 中
  仅有 Typst 自然行高（0.7290em，2026-12-10 Typst 0.15.1 实测基线距
  7.654pt@10.5pt），供 `typst_leading` 模式推导目标基线距（10.5pt 时
  0.9383em leading 对应 17.51pt）；其 Word 单倍行距未测，`word_multiple`
  模式对其显式报错。该校准不宣称与宋体 Word 等效行距等价。
- 配置正文字体未出现在 PDF 文字对象中（`font_found=False`，即静默回退到
  替代字体）时，`_typography_verdict` 直接判 `unverified`，不进入逐块数值
  判定——回退字体的实测值与期望字体校准目标不可比。
- compile job（windows-latest）的临时副本适配：document 字体改
  `Noto Serif SC`/`Noto Sans SC`、行距改 `typst_leading` 且 leading 值保持
  0.9383em，visual 字体改 `Noto Sans SC`。此适配只证明双模式真实编译与
  结构校验，宋体排版校准仍以真实 SimSun 环境的本地用例为准。
- wheel job（windows-latest）的最小烟测使用 `Noto Serif SC`/`Noto Sans SC`
  命名配置（typst_leading），只验证包内资源与真实 PDF 生成，不涉及宋体校准。

## 不再 skip 的旧类别（R3-02 起真实运行）

- 可选依赖类：pdfplumber（tables）、ezdxf、openpyxl、pypdfium2、shapely、
  ortools 等由 `--all-extras` 统一安装，原 `needs_pdfplumber` 等导入门禁在
  CI 全部通过、真实运行。
- test_visual_regressions 内的 pypdfium2 渲染检查、test_review 的逐页渲染
  用例：extras 齐全后真实运行。
