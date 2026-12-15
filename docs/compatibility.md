# 兼容性与版本矩阵

- 更新日期：2026-12-11
- 状态图例：**已验证**=本仓库实际运行通过；**仅文档**=按官方规范编写但未在本机实测；**未验证**=尚未测试。

## 环境

| 项目 | 版本/平台 | 状态 | 说明 |
|---|---|---|---|
| Windows 11 x64（10.0.26300） | 当前开发机 | 已验证 | 开发、测试、Typst 编译、CLI 均在此环境运行 |
| Windows GitHub runner | windows-latest | 已验证 | CI compile/wheel job：Typst 0.15.1 + Noto Serif/Sans SC（下载固定 release）+ Poppler v26.09.0-0；六组矩阵 Python 3.11/3.14 通过 |
| macOS | GitHub runner 3.11/3.14 | 已验证（仅测试矩阵） | 矩阵测试通过；不作为核心 PDF 编译证据 |
| Linux | GitHub runner ubuntu 3.11/3.14 | 已验证（仅测试矩阵） | 矩阵测试通过；不作为核心 PDF 编译证据 |
| Python | 3.14.3 | 已验证 | `requires-python >= 3.11`；3.11–3.13 未实测 |
| Typst CLI | 0.15.1 | 已验证 | 本机与 Windows CI 编译通过；其他版本未验证 |
| uv | 0.13.13 | 已验证 | 依赖安装与测试；CI 固定 0.13.13 |
| Node.js | 26.14.0 | 仅环境存在 | 核心不依赖 Node |

## Harness / Agent 平台

实测明细、配置路径、命令与阻塞见 [`docs/harness-compatibility.md`](harness-compatibility.md)（2026-12-11）。

| Harness | 实测版本 | Skill 发现 | 非交互执行 | 结论与限制 |
|---|---|---|---|---|
| ZCode（主力） | 4.0.0-50 | 已验证：`~/.zcode/skills/tenderblueprint` 指向共享副本，`Skill` 工具加载 | 当前会话完成合成项目双模式流水线 | 完整业务验收（合成）；GUI 无独立 CLI；真实项目/人工签认未做 |
| Claude Code | 2.1.341 | 已验证：`~/.claude/skills/tenderblueprint` 自动发现 | `claude -p` 执行 doctor/derive 成功 | 后续调用遇外部模型 403，跨项目 status 未完成；原生安装可用 |
| OpenCode | v0.0.0-dev-1370 | 已验证：`~/.config/opencode/skills/tenderblueprint` 自动发现 | `opencode run --model opencode-go/step-5 --auto` 执行 doctor/derive/status/validate/reflib 成功 | 默认模型 `hungerg-free` 已弃用，需显式指定 `step-5` |
| Codex | 0.177.0 | 部分：`~/.codex/skills/tenderblueprint` 文件可读，未进入会话技能清单 | `codex exec` 读取 Skill 与路由成功；运行时启动被沙箱阻断 | `uv trampoline failed to canonicalize script path`、权限 `os error 5`；未完成 PDF 构建 |
| Antigravity CLI | 1.5.17 | 已验证：`agy.exe -p` 可见并正确路由 | headless 命令权限未授权 | 需在 `settings.json` 配置 `command` allow-rule 或交互授权；未完成 PDF 构建 |
| Gemini CLI | 未安装 | 未验收 | — | `gemini` 不在 PATH；不得宣称支持 |
| Cursor / WorkBuddy / Command Code / OpenClaw / Hermes / DeepSeek Harness | 未验证 | 未验证 | 未验证 | 不宣称原生支持 |

基础模式要求宿主具备文件读取与命令执行能力；`SKILL.md` 与 CLI 不依赖某个模型 SDK。所有已测 Harness 共用 `~/.agents/skills/tenderblueprint` 与 `~/.local/bin/tenderblueprint.exe`。

## 字体

| 字体 | 本机 | 用途 | 许可提示 |
|---|---|---|---|
| SimSun / NSimSun | 有 | 文字型正文（PoC） | 微软/商业字体，公开分发前核查嵌入许可 |
| SimHei / Microsoft YaHei | 有 | 标题、图片型文字（备选） | 同上 |
| Source Han Sans | 有 | 图片型与标题（PoC） | SIL OFL 1.1，优先用于公开分发 |
| Source Han Serif SC | 仅有 Heavy 900 | 不用于正文 | 字重不全；模板需检查实际可用字重 |
| FangSong / KaiTi / STFangsong / STKaiti | 有 | 招标指定字体时的候选 | 商业字体，按项目授权处理 |

模板不得静默替换招标规定字体；缺失时报告并请求用户提供字体文件或授权。

## 安装与卸载

| 能力 | 状态 | 说明 |
|---|---|---|
| 通用 Skill 目录安装 | 已验证 | `scripts/install.py install --target <dir>`，dry-run、不覆盖、manifest sha256 校验、路径/符号链接防护、`--force` 先备份 |
| 卸载 | 已验证 | 只删除清单内未修改文件，保留已修改文件与目标目录其他文件（修改文件保留） |
| wheel 资源打包 | 已验证 | force-include schemas/templates/skills；`resources.resource_root` 包内优先/源码回退；仓外 venv 双模式构建验证 |
| 正式导出闸门 | 已验证（fail-closed） | 正式 `export` 默认强制视觉审核 v2 通过；`draft` 隔离，事务发布，public/internal manifest 分离 |
| 视觉审核 v2 | 已验证（基础） | document+visual、PDF SHA 绑定、逐页 PNG、`reviewer` 必填、synthetic 拒绝；自动视觉缺陷识别未实现 |
| 各 Harness 原生路径 | 未验证 | 需按对应版本实际测试，不得宣称自动支持 |

## PDF 工具

| 工具 | 版本 | 状态 | 许可 |
|---|---|---|---|
| pypdf | 7.3.1 | 已验证（页数、尺寸、元数据、文本） | BSD-3-Clause |
| pdfplumber | 0.11.11 | 可选后端已验证（合成 PDF 表格结构、跨页续表、合并单元格；真实招标样本未验证） | MIT |
| PyMuPDF | 2.2 | 仅开发机验证（字体、图片、渲染预览） | AGPL-3.0；2.x 附带 pymupdf-layout（PolyForm Noncommercial） |
| qpdf / veraPDF | — | 未安装、未验证 | 后续按需评估 |
| Poppler pdftotext | 26.09.0（CI 固定；本机 26.10.0） | 已验证（doctor 词框冒烟） | `doctor` 检查项 `optional:pdftotext:bbox` 实跑 `-bbox` 校验 `<word>` 输出；Xpdf 4.06 式无词框输出为 warn |

## Typst 包

| 包 | 版本 | 状态 |
|---|---|---|
| 原生 Typst | 0.15.1 | 已验证（PoC 仅使用原生功能） |
| CeTZ | 未安装 | 未验证；LGPL-3.0 |
| Touying | 未安装 | 未验证；MIT |
| Fletcher / Lilaq / Timeliney | 未安装 | 未验证 |

## 进度与资源

| 能力 | 状态 | 说明 |
|---|---|---|
| CPM（整数工作日） | 已验证 | FS/SS/FF/SF、时距、循环检测、关键路径、总/自由时差 |
| 资源日投入与峰值 | 已验证 | 按种类/工种统计，支持管理/作业/设备/材料 |
| 资源限额 | 已验证 | `data/resource_limits.json`；`plan --strict` 超限返回 1 |
| 日历日期/多日历 | 已验证（多日历基础） | `--start-date/--calendar`；周末、节假日、调休补班；T21 活动级多日历日期排程；班次/时区/小时级日历未实现 |
| 资源平衡/赶工 | 已验证（基础） | `--level-resources` 总时差内局部搜索；T22 OR-Tools CP-SAT RCPSP（extra `solver`）；T23 贪婪赶工；均不保证全局最优 |
| Gantt/网络图 | 已验证（基础） | `draw` 输出 SVG 横道图与单代号网络图；双代号支持 FS 零时距与正时距等待虚工作（T25）；SS/FF/SF、负时距仍不转换 |
| 施工平面 SVG | 已验证（基础） | `draw` 读取 layout_features.json；默认概念图，标定需坐标系/单位；支持 mm→m；越界/交叠/道路碰撞；拒绝洞/多边界 |
| OR-Tools（RCPSP） | 已验证（合成） | extra `solver`，9.15.6755，Apache-2.0；多日历/资源日历未实现 |

## 人员与手续

| 能力 | 状态 | 说明 |
|---|---|---|
| 人员资格矩阵 | 已验证（基础） | 岗位人数、必需证书、基准日有效期、证据登记；`personnel --strict` |
| 暗标脱敏矩阵 | 已验证（基础） | `--anonymize` 输出人员 ID 哈希版本；正式 PDF 脱敏仍待排版/审核 |
| 政府手续检查 | 已验证（基础） | 适用性字段、官方来源、依赖、逾期；时间轴/流程图 SVG；不自动判断地方政策 |
| 组织架构图 | 已验证（基础） | `personnel` 输出 plans/org-chart.svg；按 reports_to 分层 |
| 人员简历 | 已验证（基础） | `resume` 内部简历与 `deliverables/public/personnel` 暗标公开版分离；一 人一 PDF，未做整册/人物卡 |

## OCR

| 项目 | 版本 | 状态 | 说明 |
|---|---|---|---|
| Tesseract | 5.5.3 | 已验证（可选） | 语言包 chi_sim、eng；图片与扫描 PDF OCR 测试通过 |
| Poppler pdftoppm | 26.10.0 | 已验证（可选） | 扫描 PDF 逐页渲染；外部进程调用 |

OCR 结果标记“需人工复核”，不保证字符准确率；复杂表格、旋转页、低清扫描未验证。

## 声明式信息图

| 项目 | 版本 | 状态 | 说明 |
|---|---|---|---|
| AntV Infographic | 0.2.20（npm） | 条件验证 | 13 DSL/10 模板、12 类语义样例；后处理后 9/10 模板可视通过，list-row 失败，safety 仅 3 层 |
| Alibaba PuHuiTi 远程字体 | 未采用 | 不采用 | 原始 SSR 注入 AntV CDN 样式表；改用本地 SimSun/Source Han |
| 后处理器 | `scripts/research/antv_foreignobject_to_text.py` | PoC | 近似换行/对齐；非生产适配器 |
| CeTZ | 0.4.2 | 已验证（基础） | 施工平面与冷冻水系统原理图；坐标/标注/文字可检索；LGPL-3.0 |

## 工程文件格式

| 格式 | 状态 | 说明 |
|---|---|---|
| PDF（Typst） | 已验证 | 双模式 PoC 编译、字体嵌入、跨页表头 |
| PDF（读取） | 已验证（基础） | pypdf 文本层逐页提取；扫描/混合/加密登记；可选 Tesseract OCR；`ingest --tables` 用 pdfplumber 抽取表格结构、跨页续表与合并单元格（OCR 表格未实现） |
| SVG | 部分验证 | 手写 SVG 嵌入 Typst；未实现 SVG 解析/编辑 |
| JSON / JSON Schema | 已验证 | 33 个 Schema 与引用校验 |
| DOCX / PPTX | 已验证（基础读取） | 文本与表格/幻灯片摘要；DOCX/PPTX 样式参数可映射为项目 Typst profile；复杂继承与自动视觉对照未实现 |
| XLSX | 已验证（结构抽取） | 单元格值/类型/日期、公式与缓存值分离、合并区域锚点/覆盖、表头候选（`ingest/sheets.py`）；语义列映射、单位推断、图表与透视表未实现 |
| DXF | 已验证（几何索引） | `ingest --drawings`：图层、`$INSUNITS`/`$MEASUREMENT`、extents、块/xref 登记、15 类实体几何；未标定，`measurement_allowed=false`，无精确计量 |
| TXT / Markdown / CSV | 已验证（文本） | UTF-8/GB18030 回退；CSV 未结构化对账 |
| 图片 | OCR 可选 | `ingest --ocr` 使用 Tesseract chi_sim+eng；无版面/视觉理解 |
| DWG | 不支持 | 明确要求提供 PDF/DXF |
| MSPDI XML / XER | 部分验证 | T13 MSPDI 与 T24 XER 最小切片：整数工作日/8 小时、FS/SS/FF/SF、自往返；未以 MS Project/P6 打开验证，MPP 未实现 |
| MPP / 商业 CAD | 未验证 | 需商业授权与目标软件，Phase 12 |
| IFC / STEP / 点云 / 三维格式 | 未实现 | Phase 13–15 可选 |

完整能力矩阵：`docs/research/format-capability-matrix.md`（103 种格式）。未验证能力不得声称支持。

## 已知限制

- OCR 依赖本机 Tesseract/Poppler，未随项目分发；复杂表格结构还原与图纸几何提取未实现。
- 招标要求语义抽取不在 Python 核心内：`req-import` 只接收 Agent/Harness 结构化候选并做字面证据校验；跨页评分表、补遗自动比对未实现。
- 单日历/多日历日期映射、局部资源平衡、RCPSP、赶工、FS 正时距双代号图已实现；班次、时区、资源日历与 MPP 未实现（Phase 3 后续）。
- 30 种既有图片型版式、5 套主题及 S19 新增评审问题版式（共 31 种）已实现（见 `skills/tenderblueprint/references/authoring/page-types.md`）；A3/4:3/自定义尺寸、旧 PPTX 母版与主题色深复刻未实现（Phase 6），A3 禁止静默缩放单列需求。
- 版式残余限制（S19）：长表续页题行与首页同文无续字；图册目录页码由调用方按构建 page-index 实际 PDF 页填入并复核，模板不自动回填；文字型图题手工编号，不提供自动交叉引用；标题孤行自动绑定未实现，须渲染逐页检查。
- 历史 DOCX 基础样式可提取并映射为 Typst profile；复杂样式继承、编号、跨节与逐页视觉对照未实现（Phase 5）。
- 视觉审核 v2 支持人工逐页回填 reviewed/rejected（document+visual、PDF SHA 绑定、逐页 PNG、`reviewer` 必填、synthetic 拒绝），正式导出默认 fail-closed、`draft` 隔离、事务发布与 public/internal manifest 分离；`anonymity` 检查 PDF 文本/元数据/注释/附件/书签/文件名中的已知身份术语（`bid_mode` 强制校验，`unknowns` 仅 `image_unscanned` 豁免）；自动视觉缺陷识别、Logo/照片/扫描图内文字排查、真实工程专家签认、PDF/A 验证未实现（Phase 7/8）。
- Markdown 仅支持域内结构，域外内容显式拒绝；构建后有结构对账与 Typst 注入转义。T04 已完成：`traditional` 默认 A4 纵向、宋体五号 10.5pt、Word 等效 1.25 倍行距、首行缩进 2 字符；Typst `leading` 0.9383em 对应实测基线距 17.03pt、缩进 21.0pt（容差 ±0.5pt，字号 ±0.1pt），PDF 几何检查写入 build report `typography_checks`；未校准字体使用 `word_multiple` 时显式报错。
- 未实现 DOCX/PPTX/XLSX/DXF 可编辑输出与 MPP（Phase 11）；MSPDI/XER 仅最小交换切片，未经目标软件验证。
- 未实现 MPP/DWG 原生读写（Phase 12）。
- 未实现 IFC/BIM/STEP/点云、碰撞/净高、4D/5D、模型渲染（Phase 13–15）。
- AntV 12 类语义样例已完成，但长文本、窄版 A4、16:9、黑白暗标与非法 DSL 验证未完成。
- 安装/卸载脚本已提供并支持 dry-run、manifest sha256、修改文件保留、路径/符号链接防护与 `--force` 备份；wheel 已 force-include schemas/templates/skills 并经仓外 venv 验证；跨 Harness/跨平台实测与正式发布包未完成（Phase 10）。JSON Schema 仍为 33 个。

### Windows 子进程数据交换（2026-12-13）

书籍清册脚本通过 UTF-8 输出 JSON。MPP 外部 worker 的标准输出也须为 UTF-8 JSON。调用 Python worker 时仅在子进程设置 PYTHONIOENCODING。非法字节返回 parse_failed，错误详情记录输出长度，避免泄漏项目原文。MPP 只读适配已通过合成 worker 测试，原生写回和真实商业软件验证仍待完成。
