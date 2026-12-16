# S102 跨格式验收审计（合成范围，联测更新）

基线：HEAD d886994，`test_s47_layout` 与 `test_native_formats` 全过（1 skipped）。

提交链：S102 `84ff4ad`（同源样稿回落路径）→ `a150d09`（几何检出）→ 本轮联测提交（切公开适配器，见下）。

联测基线：S99 `acb5952`、S100 `9a42283`、S101 `422895b`。独立临时整合副本复验（`C:/Users/Hayas/AppData/Local/Temp/s102-integrated3`），未改他组文件于本支提交。

## 实测（仓外 D:/tenderblueprint/out/visual-s99-s102/S102 及整合副本输出）

- 同源计划 `examples/s102-visual/plan.json`（密集工艺 blocks、节点图纸 figures、横道 schedule 9 行、宽表 materials 8 行、对比/缺陷/总平面）经 `build_visual_pages(paper=16:9, toc_per_page=14)` 得 19 页稳定页序。
- PDF：`album.render_main_typ/render_page_typ(profile=...)`（S100 新签名）Typst 编出 19 页，960×540pt，逐页标题与计划一致；PPTX：`interchange.visual_pptx.write_visual_pptx(pages, out, profile=, asset_root=, mode='bid')`（S101 公开适配器）19 页、16:9、图片独立对象、表格可编辑，页数/页序一致。
- 19 页几何清零：`check_pptx_geometry` 对 S101 产物 issues=[]（此前回落路径第5/15页 TEXT_BOX 底边 28.45cm 超页高问题已随切适配器消除；断言改为清零口径，不弱化）。
- 19≠18 定位：`toc_per_page=18/16` 时目录 16 条溢到第 3 页（探针逐页文本证实），收紧到 14 后目录两页、总数 19 页闭合，PDF 与 PPTX 同序。
- SVG：python-pptx 不能直读 SVG（`PIL.UnidentifiedImageError`，S101 `_fit_picture` 同样崩溃已复现）；S102 侧把计划资产引用映射到同名合成 PNG 再喂适配器（Typst 仍用 SVG），资产同源。
- S99 profile：仓外 `S99/profile.json`（version=1、960×540pt、margin/colors/fonts/grid，degraded 含 margin/colors.text/colors.background/grid）脱敏几何已确认；`--s99-profile` 复跑 ok=true。`TB_VISUAL_TEMPLATE_ROOT` 仅 S99 进程级读取，S102 不硬编码本机路径、不读原件。
- 暗标与备注分离：bid 模式无 notesSlide 且不含哨兵；presentation 写入 `notes` 哨兵（`check_notes_separation`）；`identity_leak` 身份字段在 S101 侧拒绝渲染，S102 侧真实路径形态 token 定位到页。
- 缺图注入：第一项 figures 加 `required=True` 后同时检出 `figure_missing_asset` 与 `figure_number_duplicate`。
- 页序注入：真调换第 2/3 页后 `check_cross_format` 给出 `title_mismatch` 落页；实名注入检出 `figure_identity_leak`；排程越界在 `validate_bound_plan` 与 `render_page_typ` 双检出；宽表 20 列由 S101 `table_too_wide` 显式拒绝。
- profile v1：合法值 ok；缺 `margin/grid` 只进 degraded 不报错；`version≠1`、颜色非 `#RRGGBB`、单位非 pt、负边距、4:3 画布报错。`canvas` 缺失同时 errors+degraded，双标已在脚本说明。
- 150 页压力：串行单实例真实 Typst 编译 150 页计划，PdfReader 页数 150，日志在 `qa-report.json` 的 `stress150`（`mode=serial_low_load_single_instance_real_compile`，elapsed 约 0.6s 量级）。此为整本编译页数检查，非字符串渲染列表。
- 缩略图：`thumbnails/page-001.png` 至 `page-019.png`（pypdfium2）已生成，异常页定位看 `qa-report.json` 的 `cross_format.issues`。

## 联测发现（归属他支，不在本支修复）

- S101 `inspect_visual_pptx` 目录回读对账：多目录页时行序重置（`row_idx` 未跨页累计）导致 `toc_page_mismatch` 误报。整合副本内最小修复（全局行计数）后联测全绿；主线修复待 S101 本支提交，S102 不改他组文件。
- S101 `_render_toc` 标题查图分支：`toc_page_map` 键为 page_id，标题查图恒 None 走锚点分支，实际渲染正确；回读行序问题见上。

## 待核（不冒充完成）

- 人工逐页视觉签认 pending 单列，机器预筛不替代人工。
- 遮挡为结构近似（形状越界/图片-文本重叠几何），非像素级遮挡检测；像素级逐页签认待人工。
- S101 目录回读行序修复合入后，仓外默认输出需以修复版适配器复跑确认几何仍清零。
