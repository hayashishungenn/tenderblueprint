# 工具使用：实际入口、依赖、失败状态与产物

工具权威来源是已安装运行时的 `--help`、`doctor --json` 与 `derive --list --json`。本文件与运行时不一致时以运行时输出为准，并按维护流程修正本文件。

## 1. 入口定位（安装后）

按顺序定位，定位成功后全程使用同一种入口：

1. PATH 上的控制台命令 `tenderblueprint`（wheel 安装 `tenderblueprint` 包时生成）。
2. Skill 目录内的薄调用器 `scripts/run_tenderblueprint.py`：依次尝试环境变量 `TENDERBLUEPRINT_BIN` 指向的可执行文件、PATH 上的 `tenderblueprint`、当前 Python 可导入的 `tenderblueprint.cli:main`；都定位不到时退出码 2 并打印安装办法。
3. 源码仓库内开发：用仓库的虚拟环境入口（`uv run tenderblueprint …`），仅当当前工作树确为本仓库时使用。

运行要求：Python ≥ 3.11；核心依赖 `jsonschema`、`pypdf` 随 wheel 自动安装。Typst 可执行文件（兼容记录版本见仓库 `docs/compatibility.md`，当前 0.15.1）与中文字体是 PDF 构建的外部依赖，由 `doctor` 检查，不随包分发。

资源定位契约（`tenderblueprint.resources`）：

- `resource_root("schemas")`、`resource_root("templates")`、`resource_root("skills")`、`resource_root("scripts")` 返回资源根目录，包内优先、源码回退，与当前工作目录无关。
- `skill_root()` 返回 Skill 目录（含 `SKILL.md` 与 `references/`）：wheel 内为包内 `skills/tenderblueprint`，源码内为仓库 `skills/tenderblueprint`，两者内容一致。
- wheel 内置 `scripts/install.py`（包内 `tenderblueprint/scripts/install.py`），可直接把 Skill 安装到任意 Harness 目录；源码运行同一脚本经 `--skill-dir` 或环境变量 `TENDERBLUEPRINT_SKILL_DIR` 指定源 Skill 目录，缺省按脚本位置自动定位。

仓外验证（新工程目录、与源码仓库无关的工作区适用）：

```bash
tenderblueprint doctor --json
tenderblueprint derive --list --json
python <已安装Skill目录>/scripts/run_tenderblueprint.py doctor --json
```

三条都能输出即证明运行时与 Skill 均已正确定位；任一失败按第 4 节状态处理。

## 1.1 意图包内入口（Python API，无同名 CLI）

一句话调用、分步状态与能力探测的核心位于可安装包 `tenderblueprint.skill`，Skill 脚本只转发参数：

```bash
python <已安装Skill目录>/scripts/intent_entry.py parse "按本次招标文件、清单和图纸做江苏项目的 A4 技术标，沿用本机屋面防水做法，同时给我一套图册。"
python <已安装Skill目录>/scripts/intent_entry.py probe
python <已安装Skill目录>/scripts/intent_entry.py probe --private-library <本机私有库根>
```

- `parse_intent` / `route_intent`：解析字段与七路由（纯模板/单方案/整本施工组织设计/修改续编/审核/导出/缺项草稿），未提供招标文件时不生成伪招标要求；无同名 CLI 子命令，`derive --list` 不列意图入口，禁止虚构以 `skill` 为名的子命令。
- `probe_capabilities`：经 `tenderblueprint.resources` 定位 templates/schemas/skills（包内优先、源码回退），显式报告 Skill 版本与运行时版本一致性（`skill_root.consistent`），只读探测本机私有库，恒报低负载默认（无 OCR/GPU/本地模型/外部上传/静默下载）；缺库时纯模板仍可用。演示入口须 `explicit_demo=True`，真实入口拒绝候选模块反向构造要求。
- 分步状态（输入登记→有效要求→标准核查→素材选择→目录与篇幅→正文与图表→编译复核→交付记录）与局部失效、三方冲突见 `references/core/routing-and-state.md`。
- 仓库验收脚本 `scripts/s48_handover_drill.py`（源码根目录）只转发参数，六类交接演练逻辑在 `tenderblueprint.skill.drills`；仓外 wheel 环境下演练因缺源码仓返回 `blocked`，不伪造通过。

## 1.2 Harness 安装位置（2026-12-11 实测）

所有 Harness 共用同一份 Skill 副本与同一运行时，禁止分别维护核心实现。实测版本、命令与限制详见仓库 `docs/harness-compatibility.md`。

| Harness | Skill 目录 | 非交互入口 | 当前实测 |
|---|---|---|---|
| ZCode | `~/.zcode/skills/tenderblueprint` | 会话 `Skill` 工具 | 已加载并完成合成双模式流水线 |
| Claude Code | `~/.claude/skills/tenderblueprint` | `claude -p` | 自动发现；doctor/derive 成功；后续外部模型 403 |
| OpenCode | `~/.config/opencode/skills/tenderblueprint` | `opencode run --model opencode-go/step-5 --auto` | 自动发现；doctor/derive/status/validate/reflib 成功 |
| Codex | `~/.codex/skills/tenderblueprint` | `codex exec` | Skill 可读；运行时被沙箱阻断 |
| Antigravity | `~/.gemini/antigravity-cli/skills/tenderblueprint`（官方 CLI 目录） | `agy.exe -p` | Skill 可见并正确路由；headless 命令权限未授权 |
| Gemini CLI | 未安装 | — | 未验收 |

共享安装：

```bash
python scripts/install.py install --target ~/.agents/skills/tenderblueprint --force
uv build --wheel --out-dir dist
uv tool install --force dist/tenderblueprint-*.whl
```

`reflib.py` 会从 PATH 的 uv tool 运行时（`%APPDATA%\uv\tools` 或 `~/.local/share/uv/tools`）定位包；真实参考库配置与索引仍只在本机。

## 2. 依赖（按需，禁止装入用户项目开发依赖）

| 能力 | 依赖 | 来源 |
|---|---|---|
| 核心校验、PDF 文本读取 | `jsonschema`、`pypdf`（wheel 默认依赖） | wheel 安装时自动 |
| PDF 表格结构抽取（`ingest --tables`） | `pdfplumber` | extra `tables` |
| 几何校验（平面净距等） | `shapely` | extra `geometry` |
| PDF 页面渲染检查 | `pypdfium2` | extra `render` |
| DOCX/PPTX/XLSX/DXF 读取 | `python-docx`、`python-pptx`、`openpyxl`、`ezdxf` | extra `ingest` |
| IFC 读取/三角化/平面 SVG（Phase 13） | `ifcopenshell`、`trimesh` | extra `bim`（LGPL-3.0，不进 `all`） |
| BIM 协同碰撞/差异/合并/5D 选择器（Phase 14） | `ifcclash`、`ifcdiff` 等 + `python-fcl`、`deepdiff` | extra `bim-coordination`（不进 `all`） |
| STEP 精确几何（Phase 13） | `cadquery-ocp-novtk`（OCCT 绑定） | extra `cad` |
| MPP 只读读取（Phase 12） | `mpxj`、`JPype1` | extra `mpp`（LGPL，仅可选） |
| 点云读写/配准（Phase 15） | `laspy`、`lazrs`、`open3d` | extra `pointcloud` |
| 全部可选开放格式能力（不含 `bim`/`cad`/`mpp`/`pointcloud`/`render`） | shapely、ingest 全家桶、pdfplumber、ortools | extra `all`（`bim`/`bim-coordination`/`cad`/`mpp`/`pointcloud`/`render` 须按需显式安装） |
| RCPSP 资源受限排程（derive `rcpsp`） | `ortools` | extra `solver` |
| Typst 编译 PDF | 系统 `typst` 可执行文件 + 中文字体 | 系统安装，doctor 检查 |
| OCR（`ingest --ocr`） | 系统 `tesseract`（含 `chi_sim` 语言包），或本机回环 Ollama PaddleOCR-VL；PDF 渲染优先 `pypdfium2`（extra `render`），回退 `pdftoppm` | 系统安装 / 本机常驻服务，doctor 检查（`optional:ocr:tesseract`、`optional:ocr:pypdfium2`、`optional:ocr:pdftoppm`、`optional:ocr:paddle_ollama`） |
| 旧版 Office 转换（`ingest --convert-legacy`） | 本机 LibreOffice Headless（`soffice`）：环境变量 `TENDERBLUEPRINT_SOFFICE_BIN` → PATH → Windows 标准路径；零新增强制依赖，不自动下载 | 系统安装，doctor 检查（`optional:legacy_office:soffice`，缺失报 warn） |
| DWG→DXF 转换（`ingest --drawings --convert-dwg`） | 本机 LibreDWG `dwg2dxf`（GPL，用户自备）或 ODAFileConverter（商业，用户自备且须显式确认授权）；`--dwg-converter <路径>` 指定 | 系统安装，许可门禁在 `interchange/dwg_adapter.py`；无转换器显式登记 `dwg_conversion_unavailable` |
| ZIP 安全解包（`ingest --unpack-zip`） | 标准库 `zipfile`（零新增依赖） | 内置；单文件 100MB/单包 500MB/1000 件/100:1 上限，嵌套 zip 只登记不展开 |

开发依赖（pytest 等，extra `dev`）只供仓库贡献者使用，不在用户项目中安装。依赖首次安装属于外部安装，须先取得用户授权并说明来源（见 workflow 停机条件）。

## 3. 命令清单与产物

参数细节以各子命令 `--help` 为准；所有命令支持 `--json` 输出结构化结果。

| 命令 | 用途 | 主要产物（项目内相对路径） |
|---|---|---|
| `doctor` | 环境、依赖与 derive 能力检查 | stdout 报告；退出码见第 4 节 |
| `init --project` | 初始化项目目录与状态 | 项目目录骨架、`project-state.json`、`data/samples/` 合成样例 |
| `status --project` | 查看项目状态与阶段 | stdout 摘要 |
| `validate --project` | 校验登记、引用完整性、输入哈希 | stdout 结果；不通过退出码 1 |
| `ingest --project` | 索引 `input/` 并提取文本层 | `analysis/index.json`；`--tables` 另写 `analysis/tables/`，`--drawings` 另写 `analysis/drawings/`，`--convert-legacy` 另写 `analysis/converted/`（旧版 `.doc`/`.ppt`/`.xls` 隔离转换产物），`--unpack-zip` 另写 `analysis/unpacked/archive-report.json`（ZIP 安全解包派生），`--convert-dwg`（配合 `--drawings`）另写 `analysis/converted/dwg/`（DWG 转 DXF 几何索引） |
| `req-import --project --file` | 校验 Agent 产出的要求候选并可入库 | `analysis/requirement-import.json`；`--commit` 后写 `data/requirements.json` 等登记 |
| `style-import --project --source --mode` | 历史 DOCX/PPTX 样式映射为 Typst profile | `data/style_profiles/` 或 `data/visual_profiles/` |
| `analyze --project` | 响应矩阵与覆盖诊断 | `analysis/response-matrix.json` / `.csv`、`analysis/coverage.json` |
| `plan --project` | CPM、关键路径、资源峰值 | `plans/schedule.json` / `.csv`、`plans/resource-plan.json`、`plans/resource-histogram.csv` |
| `derive --list / --module` | Python 接口切片统一入口（boq/sheets/rcpsp/crashing） | `analysis/derive/<module>.json`（仅 ok/infeasible/unknown 写文件） |
| `draw --project` | 进度图与施工平面图 | 以 JSON 输出中的路径字段为准；平面附几何检查报告 |
| `personnel --project --base-date` | 人员资格矩阵与证书有效期 | `plans/personnel-matrix.json` / `.csv` |
| `resume --project --base-date` | 人员简历 JSON/Typst/PDF | `plans/resumes/`（`--no-pdf` 只出 JSON/Typst） |
| `procedures --project` | 政府手续适用性与时限 | `plans/procedure-plan.json` / `.csv` |
| `build --project --mode document\|visual` | Typst 编译技术标 PDF | `typesetting/<mode>/main.typ`、`build/<mode>/main.pdf` 与构建报告；`--no-pdf` 只生成源文件 |
| `score --project` | 按登记的评分规则汇总模拟分 | `review/scoring-report.json` |
| `review --project` | 评审任务、视觉审核回填、整改状态 | `review/review-plan.json`；回填经 `--mark-page` / `--issue-id` 子模式 |
| `anonymity --project` | 排查 PDF 身份信息 | 报告，路径见 JSON 输出 |
| `export --project` | 交付闸门与发布清单 | `deliverables/public/manifest.json`；`--draft` 时为草稿隔离目录清单 |
| `calc --list/--sections/--taxonomy/--standards/--hazardous/--id --input` | 17 专业工程计算（168 计算器：安全 71 含基坑集成/围护支撑/地层边坡/降排水 35 项与危大判定器、结构 43 含 YJK/PKPM/TSSD/核心筒/钢结构/组合/隔震/22G101 钢筋算量、暖通 9、给排水 8、电气 7、动力 5、建筑/自控/市政各 4、消防 3、幕墙/新能源/装配式各 2、人防/工业/检测/机电抗震各 1）、403 条全行业标准图集、94 节点国标分类树、74 种型钢库；分组与边界见 `references/engineering/engineering-calculations.md` | stdout JSON/文本；`--batch` 批量与 `--out-json/--out-md/--out-typ/--out-svg` 写计算书/SVG 简图文件（UTF-8） |

`ingest` 默认不做 OCR：扫描件标记状态后按需加 `--ocr`、`--tables`、`--drawings`。加 `--ocr` 后可选 `--ocr-backend auto|paddle_ollama|tesseract`（默认 `auto`：优先本机回环 Ollama PaddleOCR-VL，不可用时回退 Tesseract）、`--ocr-model`（默认 PaddleOCR-VL 或环境变量 `TENDERBLUEPRINT_OCR_MODEL`）、`--ocr-base-url`（默认 `http://127.0.0.1:11434`，仅回环，环境变量 `TENDERBLUEPRINT_OLLAMA_BASE_URL`）、`--ocr-dpi`（72..600，默认 200）。本地回环安全边界：非回环地址（如 `http://example.com:11434`）被强制拒绝，不跟随重定向，严禁外发真实资料；Ollama 未运行或模型缺失时显式报错并按 `auto` 回退，不假装已识别。双模式文案中 `ingest --ocr --ocr-backend paddle_ollama` 即走 Paddle 链路。`req-import` 默认 dry-run，加 `--commit` 才写登记。`build` 模式：`document` 为文字型 A4，`visual` 为图文 16:9。

旧版二进制 Office（`.doc`/`.ppt`/`.xls`）默认登记为 `other`/`unsupported`；加 `--convert-legacy` 后经本机 LibreOffice Headless（`soffice`）隔离转换到 `analysis/converted/<源SHA-256前16位>/`（每次调用用独立临时 `-env:UserInstallation` 环境与显式超时，不碰用户已打开的 LibreOffice），成功后复用 DOCX/PPTX/XLSX 提取器并在源记录写入 `converted_from`、`converted_path`（项目相对路径）、`converter="libreoffice"`；`.xls` 转换后的工作表结构（含公式与缓存值）可继续经 `extract_sheets`/`derive --module sheets` 抽取（其索引项保留转换溯源字段）。未安装 LibreOffice、超时或转换失败时维持 `unsupported` 并记录具体原因，`input/` 原文件只读不改动；`doctor` 以 `optional:legacy_office:soffice` 报告（缺失为 warn）。

DWG 图纸默认登记为 `dwg`/`unsupported`（不假装可读）；加 `--drawings --convert-dwg` 后经本机转换器（`--dwg-converter` 指定路径，或 PATH 中 `dwg2dxf`/ODAFileConverter）转 DXF 到 `analysis/converted/dwg/<源SHA-256前16位>/` 并做几何索引（图层/块/实体，`measurement_allowed=false`、比例未标定不变；报告记录 `converted_from_source_id`/`converter`）。ODA 商业授权须显式确认，未确认恒 `blocked_no_license`；无可用转换器显式登记 `dwg_conversion_unavailable` 跳过计数，不崩溃、不静默丢弃。ZIP 标包默认只登记盘点（`type=zip`）；加 `--unpack-zip` 后安全解包到 `analysis/unpacked/<压缩包SHA-256前16位>/`（Zip-Slip/符号链接拒绝、单文件 100MB/单包 500MB/1000 件/100:1 上限、GBK 文件名还原、嵌套 zip 只登记 `nested_archive_skipped` 不递归），派生成员以 `origin="unpacked_zip"`/`parent_source_id`/`archive_member` 登记并参与正常文本/表格/图纸管线，被拒条目写入 `analysis/unpacked/archive-report.json` 的 `blocked_entries`。排版词框检查在 Poppler `pdftotext -bbox` 缺失时自动走 `pdfplumber` 兜底（`doctor` 的 `optional:pdftotext:bbox` 标注 `fallback=pdfplumber`），双后端均缺失仍 `unverified`（容差不放宽）。

## 4. 失败状态与退出码

- 统一错误信封：带 `--json` 的命令失败时 stdout 输出 `{"ok": false, "code": …, "message": …, "details": …}` 并以退出码 1 结束；无 `--json` 时错误打到 stderr。先按 `code` 归类再处理。
- `doctor`：必需检查（Python、jsonschema、Typst、中文字体）任一 `fail` 时总体 `fail`、退出码 1；只有可选依赖 `warn` 时退出码 0。生成 PDF 前 Typst 与字体必须通过。
- `derive`：状态 `blocked`（缺输入或组合不支持）、`failed`（结构或计算错误）、`not_available`（缺 openpyxl/ortools）不写结果文件且退出码 1，旧结果清理；`--strict` 时 `ok` 但含数据错误也退出码 1。
- 带 `--strict` 的命令（analyze/plan/personnel/resume/score/review/build）：存在 blockers 时退出码 1，报告仍输出供定位。
- `project_locked`：项目被其他任务占用，先确认锁归属（见 workflow 第 7 节），禁止强行覆盖。
- `backend_missing` 一类错误：对应可选后端未安装，按第 2 节 extra 安装或降级为空操作并显式报告，禁止把空结果当成功。
- 子命令参数以其 `--help` 为准；本文件未列出的参数视为未实现入口，运行时会拒绝。

## 5. Skill 安装、升级、卸载

安装脚本为 `scripts/install.py`（源码根目录或 wheel 包内），用法：

```bash
python scripts/install.py install --target <Harness的Skill目录> [--force] [--dry-run]
python scripts/install.py uninstall --target <Harness的Skill目录> [--dry-run]
```

- 安装清单 `.tenderblueprint-install.json` 记录每个文件的 sha256；源与分发内容一致性与清单一起校验（仓外测试覆盖）。
- 升级经 `--force` 覆盖，覆盖前把被改文件与旧清单备份到目标下 `.tenderblueprint-backups/<时间戳>/`，输出明确报告；内容未变的文件不产生内容备份。
- 卸载逐文件复验哈希：未改动的删除；用户修改过的、符号链接、非普通文件一律保留并在报告中列明原因，清单改写为仅剩保留条目；目标内的无关文件与目录不删。
- 路径安全：清单与目标路径中的绝对路径、盘符/UNC、`..` 穿越、链接逃逸整体拒绝，预检失败不产生部分写入；清单损坏时卸载退出码 1 且不删除任何文件。
- 重复卸载幂等：从未安装或已卸载时退出码 0、不动任何文件。本地参考根配置与项目文件不在安装清单内，升级卸载互不影响。

## 6. 一致性约束

- `templates/` 是版式唯一维护源，Skill 内不复制模板；wheel 构建期把 `schemas/`、`templates/`、`skills/` 与 `scripts/install.py` 打包进运行时，源码与分发内容由哈希对比测试守护。
- Skill 安装只复制 `skills/tenderblueprint/` 目录内容（SKILL.md、references、scripts、assets），templates 与 schemas 由运行时包提供，Skill 目录独立可读、运行时独立可运行。
