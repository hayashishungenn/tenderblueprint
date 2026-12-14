# 2026-12-14 全仓代码审查整改交付记录（R1–R3）

基线：`a9b2973`。整改提交：`9a82dfe`（67 文件，+2724/-417）+ `40b13f4`（预筛内容哈希修正）。

## 改动文件（按批次）

### R1（P0 与安全底座）
- `workflow/state.py`、`workflow/__init__.py`：`is_link_or_junction`/`validate_single_name`/`assert_within`；`guarded_rmtree_quiet` 补 forbidden/根自身/子树链接。
- `typesetting/document.py`：行内/围栏代码 `#raw(json.dumps(...))`。
- `quality/anonymity.py`：XMP 流解码 + rdf 序列化，失败记 unknowns。
- `cli.py`：style-import 单名校验、包含校验、ProjectLock、JSON 错误包装。
- `planning/work_packages.py`：`factor_to_base` 换算（km→m）与缺因子拒绝。
- `models/coordination.py`：净高重心权重顺序；`models/step_model.py`：viewBox Y 取 `-max_y-pad`。
- `interchange/dwg_adapter.py`：auto+ODA 文件名识别授权、隔离输入/输出。
- `distill/book_ocr.py`、`distill/book_cards.py`：回环校验、禁重定向 opener。
- `distill/package.py`：ZIP 流式解压限额；词法链接检查（build/import）、assets 断链 continue、模块文件逐查。
- `distill/modules.py`：工作区链接拒绝与归属标记（catalog.json+modules/）。

### R2（P1 核心门禁与排版）
- `evaluation/review.py`：`_required_present` 共用（纯图册）、签审失效扩展至评分/矩阵/配置/页码/预筛内容哈希。
- `quality/export.py`：`inspect_pdf(anonymous=...)` 含 require_anonymity；coverage 链接拒绝；effective-requirements 哈希纳入。
- `distill/package.py`：revoke 校验前置+多文件备份回滚、provenance 绝对路径扫描、current version fullmatch（catalog_coverage 同步）。
- `distill/book_skill.py`：provenance 仅入包卡片、工作区资产白名单预检前移（发布后仍全量校验）。
- `distill/retrieval.py`：传递合并跳过已淘汰下标；`distill/_dedupe.py`（新）+ compose/album 三方回填公共实现。
- `reflib/indexer.py`、`distill/books.py`、`distill/sources.py`：junction 剪枝+resolve 包含校验；探针 `_read_head`。
- `requirements/effective.py`：allow_needs_check 放行已提交 needs_check。
- `requirements/scoring_effect.py`：删父级联删子项。
- `requirements/resume.py`：person_id 校验、长期有效口径、JSONDecodeError 包装。
- `ingest/indexer.py`：遍历 try、XLSX finally 关闭+字符数、input 边界收窄；`ingest/ocr.py`：errors=replace、resolve、lang 白名单。
- `graphics/*`、`planning/data_link.py`：SVG 先截断后 escape、quoteattr。
- `planning/work_packages.py`：draw predecessors、多日历锚点 snap、工作日交集重叠、by_trade 归因、周月数值排序。
- `graphics/aoa.py`：显式拒绝 multi_calendar。
- `planning/rcpsp.py`：trade 错配禁入其他工种限额；`planning/crashing.py`：尾部无效步回滚；`planning/data_link.py`：DataLinkError→blocked + 图号存在性校验；`planning/leveling.py`：峰值按限额比口径。
- `typesetting/album.py`：注释换行剥离、_string 统一、fname/asset 遍历拒绝、单元素尾逗号。
- `typesetting/document.py`、`typesetting/visual.py`：profile/theme 正则+包含、eval --root、visual markdown 上下文、state artifacts 前缀增量。
- `scripts/install.py`：保留清单键名修复；`templates/visual/layouts.typ` + 两份示例副本：`value.has("text")` 守卫。

### R3（扩展高危与边界）
- `models/coordination.py`：find_spec 先查顶层、selector 按 (源,query) 缓存、未知单位不硬编码、北向 360° 归一。
- `interchange/mpp_adapter.py`：getPredecessorTask 优先、回退 getTargetTask。
- `interchange/mspdi.py`、`interchange/xer.py`：`math.isfinite`；MSPDI 拒 DOCTYPE/ENTITY 并捕 ValueError/RecursionError。
- `interchange/dxf_native.py`：zone 标签 Y 取 max_y；`models/_common.py`：wrappedValue 解包。
- `pointcloud/gaps.py`：`max_grid_cells`；`pointcloud/io.py`：`max_points` 预检+流式上限。
- `standards/selector.py`：blockers 写 standard_code、change_impact 按 profile 范围、pending 不冒充 selected；`standards/integration.py`：JSON 损坏显式阻断（不再 fail-open）。
- `skill/intent.py`：页限正则收紧、bool 排除、required_modes 子集；`skill/drills.py`：skipped 不聚合为 failed。
- `evaluation/scoring.py`：empty_group 按声明校验；`evaluation/report.py`：finite 校验、待核区间先验。
- `distill/xlsx.py`：非目标元素 elem.clear()；`distill/books.py`：同哈希先算哈希再复用。
- `requirements/composition_request.py`：verified_only=True 对齐；`requirements/scoring_table.py`：total 不抢占含角色别名的评分列。

## 回归测试
- 新增 `tests/test_audit_r1.py`（R1.0–R1.12，含 XMP 合成 PDF、ZIP 流式、km 换算、净高解析平面、STEP 点阵包含、ODA auto 拒绝由既有 commercial 用例覆盖、OCR 回环/重定向、symlink 拒绝、style-import 遍历/坏 JSON）。
- 新增 `tests/test_audit_r2.py`（图册必需判定、SVG 转义、三方归属、dedupe_hits 传递、OCR lang 注入、简历穿越、样式穿越、album 遍历、predecessors 序列化、RCPSP 工种、评分级联、needs_check 谓词、安装键名、big-number 守卫）。
- 新增 `tests/test_audit_r3.py`（北向归一、clash 后端探测、NaN/Inf、XXE、DXF Y、wrappedValue、格数上限、页限正则、bool/子集、drills 聚合、total 抢占、empty_group、MPP 优先级、xlsx clear、standard_code）。
- 更新夹具：`tests/test_export.py`/`test_fix_export.py`（strip_creator_metadata，R2.1.2 收紧后的预期阻断）、`tests/test_commercial_formats.py`（假关系补 getPredecessorTask）、`tests/test_reflib.py`（junction 剪枝后断言）、`tests/test_document_components.py`（pdftotext 缺失显式 skip）。

## 全量回归
- 命令：`.\.venv\Scripts\python.exe -m pytest -m "not real_ocr"`，最终 exit 0（0 failed）。
- 受影响模块分批与全量均复跑通过；新增三文件合计 59 例（含参数化展开）全绿。

## 验证边界
- 本机可选依赖齐备：OCP、ifcopenshell、ifcclash、ortools、open3d、laspy、pypdf、numpy、ezdxf、openpyxl 均可用；STEP/DWG/MPP/点云相关用例为合成夹具/假阅读器路径，非真实商业软件（AutoCAD/MS Project/P6/Revit）打开验证，仍按既有 ADR 边界声明 pending。
- `test_long_table_repeated_header_and_figure_caption_kept` 因本机缺 pdftotext 显式 skip（typography 门禁未弱化）。
- junction 目录剪枝改变 reflib 登记口径（联接内文件不登记而非 symlink_escape 条目），测试已同步；更安全且符合 R2.3.11。
- require_anonymity 后 Typst 默认 Creator 元数据触发暗标阻断，属 R2.1.2 预期收紧；导出夹具已在签认前去元数据。
