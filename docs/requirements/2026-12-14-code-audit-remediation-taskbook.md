# 2026-12-14 全仓代码审查整改任务书（R1–R3）

基线提交：`a9b2973`（2026-12-14 全仓只读代码审查结果，覆盖 `src/tenderblueprint/` 133 文件、`scripts/`、`templates/`、`schemas/` 与 `skills/` 脚本）。

## 目标与硬约束

1. 按 R1 → R2 → R3 顺序系统修复全仓审查确认的 12 项 P0 严重问题、核心 P1 高危问题及高频 P2 边界缺陷，并为每类缺陷补齐可复现的回归单元测试。
2. 严守项目既有红线：
   - 正式导出保持 fail-closed，禁止弱化暗标、哈希绑定、人工审核或授权门禁。
   - 不得引入任何本机私有路径、真实标书原文或私有文件名到仓库文件、测试或日志中。
   - 源代码、文档与脚本统一使用 UTF-8 without BOM；文本读写均显式指定 `encoding="utf-8"`。
   - 禁止运行 `real_ocr` 标记测试或向外部网络发送真实资料。
   - 不改动未涉及的无关功能，不删除已有测试。
3. 验收基线：每批完成后运行受影响模块单测；全部完成后在仓库根目录运行全量回归：
   `.\.venv\Scripts\python.exe -m pytest -m "not real_ocr"`，并给出通过/跳过计数、改动文件清单与逐项验收证据。

---

## R1 批次：全部 12 项 P0 严重问题与文件系统安全底座（必做，优先）

### R1.0 抽离公共文件系统安全辅助（消除多点漂移）
在 `src/tenderblueprint/workflow/state.py`（或新建轻量 `src/tenderblueprint/_fs_safety.py` 并由各模块复用）中统一提供：
- `is_link_or_junction(path: Path) -> bool`：在未 `.resolve()` 的词法路径上同时检测 `path.is_symlink()` 与 `os.path.isjunction(path)`（兼容 `getattr(path, "is_junction", None)`）。
- `validate_single_name(name: str, *, pattern: re.Pattern | None = None) -> str`：拒绝空串、`/`、`\`、`..`、盘符及控制字符。
- `assert_within(target: Path, parent: Path, *, allow_equal: bool = False) -> Path`：严格校验 `resolve()` 后的包含关系。

### R1.1 Markdown 多反引号行内代码绕过导致 Typst 代码注入
- 位置：`src/tenderblueprint/typesetting/document.py:372-386`、`735-736`
- 问题：`_md_inline` 解析多反引号行内代码（如 `` ``a`#read("/etc/passwd")`` ``）后始终用单反引号输出且 `.replace("\\", "\\\\")`，内部反引号会提前闭合 Typst raw span 导致 `#read`/`#include`/`#image` 执行，且反斜杠替换破坏原代码内容。
- 修复：行内代码改用 `#raw(json.dumps(code, ensure_ascii=False))`（或动态取比内部最长连续反引号多 1 个的定界符且不做反斜杠替换）；围栏代码块同理改为 `#raw(json.dumps(code, ensure_ascii=False), block: true, lang: ...)` 或动态围栏。
- 回归测试：覆盖含反引号、`#read(...)`、反斜杠的行内代码与围栏块，确认编译安全且文本原样保留。

### R1.2 暗标 XMP 元数据排查失效
- 位置：`src/tenderblueprint/quality/anonymity.py:301-307`
- 问题：`metadata_texts.append(str(xmp))` 仅输出 `<pypdf.xmp.XmpInformation object at ...>`，未提取任何 XMP XML 字段，写入 XMP 的投标人/作者信息会绕过暗标门禁。
- 修复：优先读取 `xmp.stream.get_data()` 并按 UTF-8（回退 latin-1）解码，或序列化 `xmp.rdf_root.toxml()` 纳入 `metadata_texts`；若 `xmp` 存在但提取失败，写入 `unknowns` 阻断导出。
- 回归测试：构造带 XMP `dc:creator` 含敏感词的合成 PDF，验证 `scan_anonymity` 命中并阻断。

### R1.3 `style-import` CLI 路径遍历与缺锁
- 位置：`src/tenderblueprint/cli.py:727-741`
- 问题：`args.source` 与 `args.name` 直接拼接路径读写，未校验单组件合法性、未加 `ProjectLock`、未捕获 `json.JSONDecodeError`。
- 修复：使用 `validate_single_name` 校验 `args.source` 与 `args.name`，校验 `resolve()` 落在对应子目录内；加 `ProjectLock`；捕获 `json.JSONDecodeError` 转为 `DocumentBuildError`。
- 回归测试：传入 `--source ../x`、`--name ../../evil`、损坏 JSON，验证显式拒绝且无越界写入。

### R1.4 `guarded_rmtree_quiet` 守卫缺口
- 位置：`src/tenderblueprint/workflow/state.py:795-832`
- 问题：参数 `forbidden_roots` 未使用；未排除 `resolved_target == root`（可能删除允许根自身）；未检查 `resolved_target.rglob("*")` 子树内符号链接/junction。
- 修复：补齐 `forbidden_roots` 校验、拒绝 `resolved_target == root`，并在 `shutil.rmtree` 前对子树做 `rglob("*")` 链接/junction 校验。
- 回归测试：覆盖传入允许根自身、命中 `forbidden_roots`、子树含符号链接/junction 三种反例均返回 `False` 且不删除。

### R1.5 跨单位工程量与生产率/台班产量未换算直接相除
- 位置：`src/tenderblueprint/planning/work_packages.py:305-309`、`331-365`、`704-715`、`789-793`、`1489`
- 问题：`_unit_index` 未保存 `factor_to_base`，`_unit_consistent` 仅判 `dimension`/`base_unit` 一致即返回 `True`，后续直接 `qty / prod_dec` 与 `qty_dec / out_dec`（如 `km` 与 `m/工日·人` 偏差 1000 倍）。
- 修复：`_unit_index` 解析并校验正数 `factor_to_base`（`Decimal`）；计算工日、工期与机械台班前，按 `qty * (qty_factor / exp_factor)` 换算到生产率/台班产量的单位（若缺有效 `factor_to_base` 则仅允许 `symbol` 完全一致，否则报 `unit_mismatch`）。
- 回归测试：构造 `km` 工程量配 `m/工日·人` 生产率与 `m/台班` 机械产量，验证结果与 `m` 口径完全一致。

### R1.6 净高计算竖直射线重心坐标顶点权重错位
- 位置：`src/tenderblueprint/models/coordination.py:1190-1200`
- 问题：公式中 `u, v, w` 分别对应顶点 0、1、2，但第 1199 行写为 `w*z0 + u*z1 + v*z2`，导致所有倾斜构件高程与净高计算错误。
- 修复：改为 `z = u[inside] * tri3[:, 0, 2] + v[inside] * tri3[:, 1, 2] + w[inside] * tri3[:, 2, 2]`。
- 回归测试：构造倾斜三角面（如 `z0=3.0, z1=4.0, z2=5.0`），验证多采样点高程与解析平面方程一致。

### R1.7 STEP HLR SVG `viewBox` 未随 Y 轴翻转取反
- 位置：`src/tenderblueprint/models/step_model.py:242-259`
- 问题：`view_box` 使用 `min_y - pad`，而 `<polyline>` 输出 `-y`，非对称 Y 区间时 SVG 渲染到视口外完全空白。
- 修复：`view_box` Y 起点改为 `{-max_y - pad:.6f}`。
- 回归测试：验证 `y ∈ [10, 20]` 的投影点全部落在 `viewBox` 范围内。

### R1.8 ODA 授权门禁绕过与输入目录未隔离
- 位置：`src/tenderblueprint/interchange/dwg_adapter.py:137-151`、`417-426`
- 问题：`tool="auto"` 配 `tool_path=".../ODAFileConverter.exe"` 会误判为 `_LIBREDWG` 绕过 `commercial_license_confirmed` 检查；ODA 调用直接传 `input_path.resolve().parent` 会转换同目录全部 DWG 且缺少过滤参数。
- 修复：`tool="auto"` 配 `tool_path` 时按文件名识别 ODA（或要求显式指定 `tool`），命中 ODA 必须校验 `commercial_license_confirmed`；ODA 调用前使用 `TemporaryDirectory` 仅放入目标单个 DWG 作为隔离输入目录，并在隔离输出目录转换后原子移至目标路径（清理陈旧输出），`finally` 清理临时目录。
- 回归测试：覆盖 `tool="auto"` + ODA 路径未确认授权被拒、同目录多 DWG 时仅转换目标文件。

### R1.9 OCR 客户端未校验回环地址且默认跟随重定向
- 位置：`src/tenderblueprint/distill/book_ocr.py:343-356`、`397-423`；`src/tenderblueprint/distill/book_cards.py:681`
- 问题：`OllamaConfig` 未限定回环 host；`_urllib_transport` 与 `book_cards.py` 直接调用 `urllib.request.urlopen` 会默认跟随 301/302/307/308 重定向，存在私有图像外泄风险。
- 修复：`OllamaConfig.__post_init__` 强制校验 `urlparse(base_url).hostname in {"127.0.0.1", "localhost", "::1"}`；两处统一构建禁用重定向的 `urllib.request.build_opener`（自定义 `HTTPRedirectHandler` 覆盖 `redirect_request` 直接抛错）。
- 回归测试：验证非回环 `base_url` 被拒、mock 302 重定向响应被拦截不跟随。

### R1.10 ZIP 导入解压 Zip Bomb 内存绕过
- 位置：`src/tenderblueprint/distill/package.py:1447-1482`
- 问题：信任可伪造的 `info.file_size`，且 `zf.read(info)` 全量读入内存后才检查长度，且未累计全局实际解压字节数。
- 修复：改用 `with zf.open(info) as src:` 分块（64 KiB）流式读取并写入目标文件，实时累加单成员与全局实际解压字节数，超限立即中止并删除部分写入文件。
- 回归测试：构造高压缩比超限成员与多成员总计超限 ZIP，验证触发 `archive_member_too_large` / `archive_too_large` 且不留残留文件。

### R1.11 内容包构建/导入链接检查先 `.resolve()` 失效及文件级符号链接漏检
- 位置：`src/tenderblueprint/distill/package.py:614-616`、`639-650`、`688`、`1581-1583`
- 问题：先 `.resolve()` 再查 `_is_link(library)` 恒为 `False`；模块内文件未逐一查 `_is_link`；`assets/` 记录链接错误后未 `continue` 仍执行 `stat()`/`read_bytes()`。
- 修复：在未 `.resolve()` 的词法路径上调用 `is_link_or_junction`；读取 `meta.json`/`body.md`/`visual.json` 前逐个检查非链接；`assets/` 遇链接立即 `continue`。
- 回归测试：覆盖符号链接/junction 输出目录、模块内文件链接、`assets/` 断链均被阻断且不抛未包装 `OSError`。

### R1.12 `write_module_workspace` 无链接/归属保护直接递归删除
- 位置：`src/tenderblueprint/distill/modules.py:1159`、`1254-1270`
- 问题：未检查 `out_root` 是否为链接/junction，也未校验非空目标目录是否为本工具工作区，直接 `rename` + `shutil.rmtree(backup)`。
- 修复：拒绝链接/junction 目标；非空目标目录必须包含合法工作区归属标记（如 `catalog.json` + `modules/` 或显式归属标记文件），否则拒绝覆盖。
- 回归测试：向含无关文件的非空目录调用 `write_module_workspace`，验证拒绝且原文件完好。

---

## R2 批次：核心门禁、业务链路与排版高危缺陷（P1）

按模块逐项修复并补充回归单测：

### R2.1 Core / Quality / Evaluation 门禁闭环
1. `evaluation/review.py:678-697`：`update_role_signoff` 抽取与 `build_review_plan` 一致的必需产物判定，修复纯图册模式（`delivery_mode="visual"`）永久 `blockers=True`。
2. `quality/export.py:1045-1047`：`inspect_pdf` 传入 `anonymous=(mode == "anonymous" or require_anonymity)`。
3. `quality/export.py:872-877`：`scoring_report["input_sha256"]` 包含 `"effective-requirements.json"` 时纳入哈希校验。
4. `evaluation/review.py:156-176`：`_existing_signoffs` 纳入 `scoring_report`、`response_matrix`、`document_config`、`visual_config`、`page_index`、`visual_page_index`、`machine_prescreen` 哈希变更失效判定。
5. `quality/export.py:858-864`：`coverage_path` 为链接时直接抛 `ExportError("export_output_link", ...)`，不跟随读取。

### R2.2 Distill 事务与选材一致性
6. `distill/package.py:1707-1743`：`revoke_module` 检查前置校验结果，并在多文件改写前备份原字节，异常时回滚。
7. `distill/book_skill.py:1803-1834`：`provenance.json` 仅收录实际入包卡片的 `source_id`；`validate_book_assets` 前移至 `build_release` 之前。
8. `distill/retrieval.py:844-870`：`dedupe_hits` 传递合并跳过已淘汰下标（或用并查集），完整迁移 `merged_segment_ids` 与 `provenance_families`。
9. `distill/compose.py:489-496` 与 `distill/album.py:455-462`：`_dedupe_owned` 三方重复块合并后统一回填最终归属者（抽取公共实现）。
10. `distill/package.py:1234-1250`、`:300` 与 `distill/catalog_coverage.py:310`：`_validate_release_dir` 对 `provenance.json` 执行 `_abs_hits`；所有从 `current.json` 读取的 `version` 校验 `_VERSION_RE.fullmatch`。

### R2.3 Requirements / Ingest / Reflib 安全与健壮性
11. `reflib/indexer.py:380-406`（及 `distill/books.py:1883`、`distill/sources.py:124`）：遍历目录使用 `is_link_or_junction` 剪枝并校验 `resolve()` 不越出授权根，修复 Windows NTFS Junction 逃逸。
12. `reflib/indexer.py:251,305,321,340`：探针改为 `open("rb")` 仅读头部 `N` 字节，消除大文件 OOM。
13. `requirements/effective.py:1478-1496`：`allow_needs_check=True` 时允许已提交的 `"needs_check"` 状态，修复核准必败回滚。
14. `requirements/scoring_effect.py:496-515`：`_sync_criteria_locked` 同步删除父评分项时级联删除子项，消除悬空 `parent_id`。
15. `requirements/resume.py:309-317`：非脱敏简历校验 `person_id` 防止路径穿越，并同步长期有效证书逻辑与 `JSONDecodeError` 捕获。
16. `ingest/indexer.py:142,230-235,265-271,299-316`：将延迟遍历纳入 `try/except`（失败返回 `unparseable`）、`try/finally` 关闭 XLSX 句柄、修正 `text_chars` 为字符数、`input/` 链接边界收窄到 `input_dir.resolve()`。
17. `ingest/ocr.py:70-76`：`ocr_image` 补齐 `errors="replace"`，路径统一 `.resolve()`，`lang` 白名单校验防前导 `-` 选项注入。

### R2.4 Planning / Graphics / Engineering 算法与绘图修复
18. `graphics/schedule.py:64`、`graphics/procedures.py:148`、`planning/data_link.py:706`、`graphics/aoa.py:419`：所有 SVG 文本先截断再 `escape()`，属性使用 `quoteattr` 或转义双引号。
19. `planning/work_packages.py:1342-1363`、`1323`、`1431-1479`、`1577-1595`、`1967`：
    - `draw_data.schedule` 补齐 `predecessors` 序列化字段；
    - 多日历 `default_calendar_id` 未被引用时改用 `snap_on_or_after(default_cal, start_date)`；
    - 多日历 `crew_overlap`/`forbidden_overlap` 按实际工作日交集判定；
    - 分工种资源超限归因读取 `by_trade[v_trade]` 并校验当日为该活动工作日；
    - 周/月汇总按数值顺序排序。
20. `graphics/aoa.py:48-53`：入口显式拒绝 `report.get("multi_calendar")`。
21. `planning/rcpsp.py:345-367`：禁止显式 `trade` 错配到其他工种的限额（仅允许匹配同名工种或 `limit.trade == ""` 大类总限额）。
22. `planning/crashing.py:590-653`：退出循环时回滚未能降低总工期的尾部无效压缩步骤。
23. `planning/data_link.py:949-1096`：捕获 `yard_occupancies`/`render_site_plan` 的 `DataLinkError` 返回 `status="blocked"`，校验所需图号存在性。
24. `planning/leveling.py:29-48, 150`：避免混用不同量纲原始峰值，优化里程碑联动。

### R2.5 Typesetting / Templates / Scripts
25. `typesetting/album.py:87-99, 169, 181, 250, 287, 347-348`：注释剥离换行、字符串统一走 `_string()`、`fname` 禁止路径遍历、4 处单元素数组补齐尾逗号。
26. `typesetting/document.py:119-130, 2104-2120` 与 `typesetting/visual.py:64-69, 98-103, 149-155, 414-421`：
    - `style_profile`/`theme` 强制正则 `^[A-Za-z0-9_-]+$` 与路径包含校验；
    - `typst eval` 补传 `"--root", str(root)`；
    - `visual.py` 补全 `_markdown_to_typst` 上下文参数；
    - `document.py` 与 `visual.py` 更新 `state.json` 的 `artifacts` 时按前缀增量替换，互不覆写。
27. `scripts/install.py:600-622`：修复卸载保留非法 manifest 条目时的 `expected_sha256`/`sha256` 键名不匹配。
28. `templates/visual/layouts.typ:145`：`tb-big-number` 先检查 `value.has("text")` 再取 `.text`。

---

## R3 批次：扩展模块高危缺陷与高频边界修复（P1 剩余 + 关键 P2）

1. `models/coordination.py:124, 436, 1582-1600, 1728-1740`：
   - `_require_clash` 先查 `find_spec("ifcclash")` 避免抛原生 `ModuleNotFoundError`；
   - `compute_quantities` 按 `(source_idx, query)` 分别缓存 selector 结果消除串扰，单位未知时不硬编码 `m2`/`m3`；
   - `grid_north_deg` 角度差做 360° 周期归一化。
2. `interchange/mpp_adapter.py:310-320`：优先调用 `getPredecessorTask`，回退 `getTargetTask`，不再把 `getSourceTask` 放首位。
3. `interchange/mspdi.py:318-326, 550-553, 761-771` 与 `interchange/xer.py:168-178, 312-321`：补齐 `math.isfinite` 校验拒绝 `NaN`/`Inf`；`mspdi.py` 解析 XML 前拒绝 `<!DOCTYPE`/`<!ENTITY` 并捕获 `ValueError`/`RecursionError`。
4. `interchange/dxf_native.py:275`：修正 `zone` 标签 Y 坐标取 `max_y` 落于矩形左上角内侧。
5. `models/_common.py:315-326`：解包 `getattr(raw, "wrappedValue", raw)` 修复 IFC 换算单位。
6. `pointcloud/gaps.py:81-125` 与 `pointcloud/io.py:165-223`：`coverage_gaps` 增加 `max_grid_cells` 上限保护；`read_las` 增加 `max_points` 护栏或按 `point_count` 预分配避免峰值翻倍。
7. `standards/selector.py:376-399, 416-427, 619, 769-771` 与 `standards/integration.py:45-53`：修复 `blockers` 写错 `standard_code`、`change_impact` 跨专业全库匹配、`pending` 误置 `selected` 及 JSON 损坏静默 fail-open。
8. `skill/intent.py:160, 216, 227` 与 `skill/drills.py:632-635`：修复页限正则、排除 `bool` 并检查 `target_pages`、`required_modes` 子集校验及跳过 `fresh_install` 时 `overall` 误判 `failed`。
9. `evaluation/scoring.py:281-299` 与 `evaluation/report.py:214-228, 344-345, 364-367`：修复 `empty_group` 死代码、待核项清空上下界前校验超分、`math.isfinite` 校验。
10. `distill/xlsx.py:70-74` 与 `distill/books.py:2103-2118`：修复流式解析跳过 `elem.clear()` 内存泄漏；修复同哈希复用先扫描后丢弃。
11. `requirements/composition_request.py:472` 与 `requirements/scoring_table.py:82-90`：对齐 `verified_only=True` 口径；避免 `TOTAL_ALIASES` 抢占 `"分值（总分100分）"`。

---

## 交付与验收清单

执行完成后请回报以下 4 项硬证据：
1. 改动文件清单（按 R1 / R2 / R3 分组）与 `git diff --stat`。
2. 新增/更新的回归测试用例列表，逐项对应 R1.1–R1.12 及 R2/R3 修复点。
3. 全量回归结果：`.\.venv\Scripts\python.exe -m pytest -m "not real_ocr"` 的完整统计（passed / skipped / failed / 耗时）。
4. 若有某项因环境缺可选依赖（如 `ifcopenshell`/`ortools`/`open3d`/`mpxj`）仅做了纯逻辑单测或存在未竟项，需显式列出原因与验证边界，不得含糊宣称已实测。
