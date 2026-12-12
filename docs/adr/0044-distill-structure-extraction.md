# ADR-0044：历史资料结构提取（distill 包，S22b 最小切片）

- 状态：已采纳（合成夹具验证；真实历史样本未验证）
- 日期：2026-12-12
- 决策者：TenderBlueprint 开发

## 背景

任务书第 3 节要求公开仓库只交付通用蒸馏工具与合成样例，私有原文留
在本机私有目录；第 4.1 节给出四种格式的提取粒度（DOCX 标题树/段落/
编号/表格/图题/图片关系、PDF 页与文本块、PPTX 页标题与形状、XLSX
工作表/公式/缓存值），第 7 节 S22b 行要求「DOCX、PDF、PPTX、XLSX 各
有合成夹具，能定位正文、表格、图注；不支持格式单列」。

此前只有两类相邻能力，都不满足本批目标：

- `reflib/indexer.py`（S02）是授权根级增量扫描，只登记文件级元数据
  与页数探针，不产出正文/表格/图注的结构块，也不能替代本批定位；
- `ingest/indexer.py` 面向单个招标项目 `input/` 的文本层登记，块粒度
  不满足蒸馏定位需求（无标题树、跨度、图注关系）。

本批只做**结构提取与定位**：产出来源表与统一结构块。不做语义蒸馏、
不归并取舍、不生成正文、不写检索规范副本；那些是 S23 的职责。

## 决策

### 1. 包与入口（只新增，不改既有行为）

- 新增包 `src/tenderblueprint/distill/`，公开 API：
  - `register_source(path, root=None)` / `register_sources(...)` /
    `unsupported_sources(records)`（`sources.py`）；
  - `extract_docx / extract_pdf / extract_pptx / extract_xlsx`；
  - `extract_structure(path, root=None)` 统一分发（`extract.py`）。
- 不改 `ingest/`、`reflib/` 任何行为；不新增 CLI。`reflib/indexer.py`
  的文件级索引（增量扫描、脱敏检索）保持原样，本包只复用其路径安全
  与类型判定思路。
- 新增 schema `schemas/distilled-source.schema.json`（只新增文件，
  未注册进 `schema.py` 的 SCHEMAS 字典，未改既有 schema）。

### 2. 来源登记表

每件登记 `source_id`（`dst-` + 内容 SHA-256 前 12 位，同内容同 ID）、
绝对 `path`、`format` 与复用 Source 字段的 `type`、`sha256`、`size`
（及同值 `size_bytes`）、`mtime`/`mtime_ns`、`status`、
`extractor_version`，不可支持格式另带 `next_step`。记录可 JSON 序列化，
可直接按新 schema 校验。

- 支持格式（pdf/docx/pptx/xlsx）登记为 `registered`；
- 旧 Office（`.doc/.ppt/.xls`）登记为 `needs_conversion`；
- 压缩包、图片与其他格式登记为 `unsupported`；
  三者都附下一步说明，**禁止静默跳过**。`extract_structure` 对未登记
  格式返回空 blocks + `next_step`，不是假成功。

### 3. 路径安全与不可信输入

- 相对路径拒绝（`relative_path_refused`）；给定授权根时解析后必须在
  根内，符号链接/junction 逃逸拒绝（`unsafe_path`）；未给根时文件本身
  为符号链接亦拒绝。文件缺失抛 `source_missing`。
- 输入只读：登记只 stat + 读字节算哈希，提取只打开解析，测试在每种
  格式上断言提取前后哈希与 mtime 不变。
- 不执行宏、嵌入代码、外部链接或文档内指令：DOCX 只取现存 `w:t`
  与关系部件元数据，PPTX 只取形状树文本，PDF 只取文本/图像对象，
  XLSX 只读单元格。文档内 Typst/脚本样式文字按普通文本原样进块
  （任务书 D11 反例已由合成段落覆盖）。图片关系失联标 `missing_image`。
- 源文与后续检索规范副本本批不分离落地：块内 `text` 即源文原样，
  规范化（去页眉页脚、空白归一等）留给 S23，避免本批提前固化口径。

### 4. 统一结构块契约（`blocks.py`）

每块含 `block_id`、`locator`、`kind`、`text`、`conditions`、
`qualifiers`、`flags` 与格式附加键，全部 JSON 安全：

- `kind`：paragraph / heading / list_item / table_row / caption /
  image / formula / cell / page；
- `locator`：DOCX 段落号+样式/表格行号，PDF 实际页+印刷标签+bbox+
  页内顺序，PPTX 幻灯片号+形状 ID+厘米坐标，XLSX 工作表名+坐标；
- `conditions`/`qualifiers`：提取阶段不做语义改写，限定句仍在 `text`
  原样保留；此处只放结构附带信息（样式、数字格式）；
- `flags`：`toc`、`revision_pending`、`missing_image`、
  `no_text_layer`、`order_uncertain`、`chart_candidate`、
  `whole_page_image_pending`、`merged_covered`、`formula_no_cache`。

### 5. 四格式粒度与判断规则

- **DOCX**（python-docx，按 body 顺序遍历）：标题树（样式级别或
  outlineLvl，含段落号与样式名）、自然段、列表项（List 样式或 numPr）、
  表格行/列与合并跨度（gridSpan/vMerge，被覆盖格文本置空）、图题
  （Caption 样式或「图/表+编号」开头）、图片关系与前后段文本。
  目录与正文分开：TOC 样式/TOC 域/标题文本「目录」命中即标 `toc` 并
  排除于 heading_tree。修订痕迹（w:ins/w:del）标 `revision_pending`。
  未渲染时只用段落号定位，不含页码。
- **PDF**（pypdf 核心；pdfplumber 可选增强词框）：实际页与印刷页标签
  （仅可得时填）；文本块按词框聚行为行（bbox + 顺序），无 pdfplumber
  时回退 pypdf visitor 并注明近似；无文本层页单列；有图且图文比失衡
  页标 `chart_candidate`；跨页关系只给候选（非文本页夹心、首尾行疑似
  续接、印刷标签重复）。多栏存疑：中央存在无词穿越空带且两侧同高
  重叠时整页标 `order_uncertain` 并保留页级候选，不强排顺序。
  加密 PDF 显式 `encrypted`，不解密。
- **PPTX**（python-pptx）：画布厘米尺寸与 EMU 原值、页标题、形状
  （类型/文本/坐标/尺寸，组合形状递归展开）、图片、图注（图号开头或
  位于图片正下方并记关联图片形状 ID）、表格行/列。单图覆盖 ≥90%
  画布标 `whole_page_image_pending`（不 OCR、不臆测图中文字）。
  述标演示与图册只按文件名和页面构成给 hint（presentation/album/
  unknown + 依据），分开记录，不认定用途。
- **XLSX**（openpyxl）：复用 `ingest/sheets.py::_extract_sheet`
  （ADR-0031 双次加载语义），不重复实现：公式原式与缓存值分离、无
  缓存为 null 不记 0、合并区域锚点/覆盖、表头候选、单元格上限截断
  标记。映射为块时公式格 kind=formula，数字格式进 qualifiers；
  历史数量只作结构，不继承为当前项目事实，不推断单位语义。

### 6. 失败语义

- 后端（python-docx/python-pptx/openpyxl）缺失：抛 `backend_missing`，
  不返回空结果冒充成功；
- 文件损坏/不可解析：返回 `status=unparseable`、空 blocks 与错误类型
  （不回显文档字节内容）；
- 路径违规、相对路径、文件缺失在登记阶段抛 `DistillError`（批量登记
  整批失败，不部分成功）；
- 单页/单表失败（XLSX sheet_failed、PDF 单页词框异常）显式记录并继续
  其他单元；XLSX 报告以 `partial` 呈现。

## 隐私与分发边界

- 私有内容不入 Git/wheel/日志：本包只处理调用方给定的本机路径，
  代码与测试只用合成文件，不写死任何真实资料根路径；错误信息只报
  类型与受控路径字段，解析失败不回显源文字节。
- 新 schema 随既有 schemas 目录分发（force-include 已覆盖整目录）；
  distill 代码只依赖既有 dev/all extras，不引入新第三方依赖。

## 许可

均为既有 extras 依赖，本批不新增：python-docx 1.2.0（MIT）、
python-pptx 1.0.2（MIT）、openpyxl 3.1.5（MIT）、pypdf 7.3.1
（BSD-3-Clause）、pdfplumber 0.11.11（MIT）。

## 未实现与验收边界

- 语义蒸馏未实现：不归并、不取舍、不参数化、不生成正文与规范副本；
  块的 `conditions` 在本批恒为空（限定语义留原文），S23 据定位回查
  源文后判定。
- 旧 Office 转换、压缩包解压、图片 OCR、PDF 扫描件 OCR 均未实现，
  只登记缺口与 next_step。
- DOCX 不解析页眉页脚内段落与编号定义细节；PPTX 不解析 SmartArt/
  动画/主题色/备注；PDF 图表候选为结构启发，不是图表语义识别；
  XLSX 图表/透视表不抽取（同 ADR-0031）。
- 述标/图册、图表页候选、多栏存疑均为启发式 hint，真实历史样本上
  的准确率未验证；证据限于合成夹具（tests/test_distill_structure.py）。

## 后果（S23 输入契约）

- S23 可按 `block_id`/`locator` 回查源文逐块蒸馏：标题树定章节、
  `toc` flag 排除目录、表格跨度与图注关系组模块、PDF 多栏/无文本与
  PPTX 整页位图走待核队列、XLSX 公式/缓存只作结构参照。
- 来源表 `source_id` 由内容哈希派生，改名/跨根重复天然同 ID，
  与任务书 5.3 的增量维护口径衔接；回查仍走本机私有路径，
  发布包只带匿名来源 ID（S25 职责，本批不做）。
