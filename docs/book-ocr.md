# S29 本地书籍 OCR（book-ocr）

本地回环 Ollama 视觉模型驱动的书籍页识别适配层。只服务四套指定书籍的
建库试点（每根 1 页调试集），不做 48 页全量（K02 留 S32 验收批）。
真实路径、页图与识别文本只存本机私有区（见「隐私」）。

## 模型与 API

- 模型：`AuditAid/PaddleOCR-VL-1.8-GGUF:latest`（只用本机回环
  `http://127.0.0.1:11434`；不自动下载、不切换模型、不上传外网）。
- 探测：`GET /api/tags` 确认模型存在，`POST /api/show` 读取
  `capabilities`；缺失或无 `vision` → `ocr_model_unavailable`。
- 生成：`POST /api/generate`（默认）或 `/api/chat`（`--api-style chat`），
  图像以 base64 的 `images` 字段发送，`stream: false`。
- 超时显式：探测用 `--connect-timeout`（默认 5s），生成用
  `--read-timeout`（默认 300s，真实试点用 900s）。底层 urllib 的
  timeout 为 socket 超时，同时覆盖连接与读空闲等待，报告记录实际值。
- 错误归类（契约错误码）：超时 `ocr_timeout`；HTTP/连接失败
  `ocr_request_failed`；空响应/响应形状非法 `ocr_response_invalid`；
  缓存/状态损坏 `ocr_resume_state_invalid`。
- 模型摘要只记脱敏字段：名称、摘要前缀（digest 前 16 位）、大小、
  修改时间、`capabilities`、模板哈希、家族与参数规模（不落模板原文）。

### 实际观察到的输出能力

- 正文任务 4 页试点：模型 9 个裁切块响应全部为纯文本（`plain`），
  无 JSON、无 Markdown 标题。本实现仍兼容 JSON 块与 Markdown 表格
  解析，但**表格/公式任务的真实输出格式尚未实测**（本批未跑表格页、
  公式页），不得宣称已验证支持；补测留待 K02 样本批。
- 模型未给出置信度：块 `confidence` 一律留空（`None`），不编造。

## 渲染与分块

- 正文 200 dpi 起步；图注、表格、公式等细小标注任务局部 300 dpi
  （`RenderParams.dpi/detail_dpi`，渲染器 `book-ocr-render/1`，
  `pypdfium2` + Pillow；缺依赖显式报错 `book_page_unreadable`）。
- 像素预算分块：默认上限约 419 万像素（2048×2048），超出按纵带+横向
  对半切分，块间重叠 8%；块坐标即渲染像素裁切框（可复现的已验证
  坐标系），页旋转角记录在块 `locator.rotation` 并规范朝向。
- 版式覆盖（合成件测试）：旋转 90°、双页跨版（宽图）、双栏、竖排
  （高图）、折页长图；页眉页脚作为普通行转录不剥离。
- 任务模板（`book-ocr-prompt/1`）：正文、图注、表格、公式分别提示，
  未知任务直接报错，不回退套用。

## 表格、图注与待核规则

- 表格任务按 Markdown `|` 行解析为 `table_row`（保留 `cells`），
  表下注释（注/备注）保留为脚注行，不丢弃；模型 JSON 给出的
  `rowspan/colspan` 原样保留。
- 跨页续表：`link_cross_page_tables` 只在**表头+单位+上下文三者匹配**
  时连接；任一不匹配两页表格分开保留并给出原因。数值不改写。
- 引线、剖切、标高、尺寸线等无法辨认内容命中即标待核：
  模型原文出现【待核】/□ 或上述类别关键词，块加 `needs_review`
  标记，页状态置 `review_required`。**禁止按像素反推实际尺寸**，
  块内不出现任何物理尺寸推导字段。

## 队列、缓存与断点

- 单页串行：页内按裁切块顺序调用；批间可调 `release_model()`
  （`keep_alive=0`）释放显式分批加载，释放失败只记录不覆盖结果。
- 缓存键（SHA-256）：文件哈希、页号、区域、渲染参数、模型、提示版本、
  任务类型。改任一维度即新键，不复用旧结果。
- 原子落盘：同目录临时文件写入+fsync+`os.replace`；写入前校验页状态
  与缓存版本。落盘遇磁盘不足（`ENOSPC`）：整批暂停，页保持
  `ocr_pending`（`disk_full` 分类），已完成页不重跑。
- 断点恢复：状态文件（`state.json`）+逐页缓存；已通过页（`ocr_ok`/
  `review_required`，缓存命中即算）恢复时零模型调用，见试点复跑证据。
  损坏缓存/状态报 `ocr_resume_state_invalid` 并隔离该页，不静默重跑；
  取消（构造注入 `cancel_check`）在页间生效，剩余页保持 `ocr_pending`。
- 重试：单页失败最多重试 2 次（共 3 次尝试），持续失败置 `failed`
  并隔离（同根其余页继续），错误码与分类类别（如 `empty_response`）
  写入逐页记录。

## 页状态与质量报告

- 每页处置只写共享契约状态：`ocr_ok` / `ocr_pending` /
  `review_required` / `failed` / `skipped`（跳过须写原因）；
  批次报告用 `page_status_counts` 对账，未知状态直接报错不写盘。
- 报告含：逐页尝试/重试次数、耗时；耗时中位数与 P95；当前进程 RSS
  峰值（psutil 可用时实测，否则记 `null` 并注明不可得，不编造）；
  失败分类计数、总重试、模型调用次数、缓存总字节。

## 建库脚本

`scripts/book_ingest.py`（不注册 CLI，路径/模型/参数全部显式；
stdout 只输出脱敏 JSON：来源 ID、页号、状态、耗时、字符数、错误码）：

```powershell
# 单页（显式 PDF + 物理页）
uv run --all-extras python scripts/book_ingest.py ocr-page `
  --pdf "<PDF 绝对路径>" --page 2 --work-dir "<私有工作区>" --task body
# 每根 1 页试点（调试集；书籍配置显式路径）
uv run --all-extras python scripts/book_ingest.py ocr-sample `
  --config "<reference-library-books.json 绝对路径>" --work-dir "<私有工作区>"
# 状态 / 续跑（已通过页零调用）
uv run --all-extras python scripts/book_ingest.py status --work-dir "<私有工作区>"
uv run --all-extras python scripts/book_ingest.py resume --work-dir "<私有工作区>"
```

退出码：0 完成，1 存在失败页/模型不可用，2 已暂停（取消/磁盘不足）。
`ocr-sample` 每根选第一个正文页（字母数字 ≥80 字，与任务书盘点口径
一致，扫描上限 `--max-scan-pages`，默认 80 页/册），并把任务清单写
私有 `plan.json` 供续跑；真实路径只出现在私有 plan/缓存中。

## 真实试点结果（脱敏，2026-12-13 本机实跑）

- 模型证据：`/api/tags` 命中 `AuditAid/PaddleOCR-VL-1.8-GGUF:latest`，
  `capabilities` 含 `vision`；`/api/show` 家族 `paddleocr`、466.65M、
  BF16。生成请求 9 次（4 页共 9 个裁切块），无下载、无切换。
- 四根各 1 页（物理页分别为 2、4、2、2，全部来自调试集）：

  | 页 | 状态 | 尝试 | 字符数 | 耗时 (s) | 裁切块 | 输出格式 |
  | --- | --- | ---: | ---: | ---: | ---: | --- |
  | dst-…#p2（B01 首选页） | ocr_ok | 1 | 190 | 19.7 | 1 | plain |
  | dst-…#p4（B02 首选页） | ocr_ok | 1 | 440 | 7.4 | 1 | plain |
  | dst-…#p2（B03 首选页） | ocr_ok | 1 | 188 | 19.9 | 2 | plain |
  | dst-…#p2（B04 首选页） | ocr_ok | 1 | 635 | 53.0 | 5 | plain |

  来源 ID 为哈希派生的 `dst-` 前缀（全量见私有报告），不含真实文件名。
- 质量汇总：4/4 `ocr_ok`、0 失败、0 重试；耗时中位数 19.8s、P95 48.0s；
  峰值内存不可得（本机环境未装 psutil，报告记 `null`，未编造）；
  缓存 33,913 字节。
- 断点证据：`resume` 复跑同批任务 `model_call_count=0`、4 页全
  `resumed=true`。`test_book_ocr.py` 的真实用例（标记 `real_ocr`，
  配置+模型可达时执行）同样实跑通过（70.0s，1 passed），再次运行
  因缓存命中 2.7s 内完成（缓存复用逻辑同批验证）。
- 样本局限：四页均为正文优先页，未覆盖表格页、公式页、图版页与
  低清页；CER/配对正确率须 K02 留验集人工对照后另报，本批不预支结论。
- 测试：双文件验收 `tests/test_book_ocr.py tests/test_book_contracts.py`
  23 passed（含真实用例缓存命中复跑）；其中无真实用例时 22 passed,
  1 deselected。全量 `uv run --all-extras pytest -o addopts="" -q`：
  **1023 passed, 12 skipped**（本批新增 20 例：19 mock/合成 + 1 真实；
  与给定基准 957/9 的差额含基线提交间既有新增用例，已按收集数对账：
  本批前 1015 例 + 本批 20 例 = 1035 例）。

## 隐私

真实绝对路径、文件名、页图与逐页识别文本只存
`%LOCALAPPDATA%\TenderBlueprint\book-workspace\s29\`（缓存、状态、
plan 与每页结果）；stdout 与仓库文档、测试断言只含脱敏统计
（状态/耗时/字符数/错误码）。测试文件中的真实用例只断言结构与计数，
不把真实文本写入断言、快照或日志。

## 已知限制与未测项

- 表格、公式、图注任务的真实输出格式未实测（仅解析层合成测试）；
  竖排、折页、双栏真实页未跑（仅合成尺寸件与整页分块逻辑测试）。
- urllib 超时为 socket 级（连接+读空闲共用一个值，配置中仍分开记录）；
  显存占用未测（无 GPU 读数来源），峰值内存仅进程 RSS 或不可得。
- 48 页 K02 抽样、CER 与表格单元格正确率属 S32 验收批，不在本批范围。
- `real_ocr` 标记在当前 `pyproject.toml` 未注册，pytest 会报
  `PytestUnknownMarkWarning`（不影响执行；注册需改共享配置，不在本批）。
