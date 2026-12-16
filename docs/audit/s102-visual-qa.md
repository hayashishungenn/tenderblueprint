# S102 跨格式验收审计（合成范围）

基线：HEAD d886994，`test_s47_layout` 与 `test_native_formats` 全过（1 skipped）。签名缺口与复核支初审一致：`render_main_typ/render_page_typ` 无 `profile` 关键字，`interchange.visual_pptx` 不存在，`pptx_native.write_pptx(slides,output_path,template_path,slide_numbers,sixteen_by_nine)` 无 `profile/asset_root/mode`。S99 `profile.json` 未就位，本支用仓内合成 `examples/s102-visual/profile.json` 与脱敏几何，不读私有原件。

## 实测（仓外 D:/tenderblueprint/out/visual-s99-s102/S102）

- 同源计划 `examples/s102-visual/plan.json`（密集工艺 blocks、节点图纸 figures、横道 schedule 9 行、宽表 materials 8 行、对比/缺陷/总平面）经 `build_visual_pages(paper=16:9, toc_per_page=14)` 得 19 页稳定页序。
- PDF：Typst 编出 19 页，960×540pt，逐页标题与计划一致；PPTX：`pptx_native.write_pptx` 回落生成 19 页、16:9、图片独立对象、表格可编辑，页数/页序一致。形状几何复检（`check_pptx_geometry`）真实报出回落路径缺陷：第5页（节点与索引图）与第15页（总平面图）图注 TEXT_BOX top≈16.00cm、height≈12.45cm，底边≈28.45cm 超页高 19.05cm 约 9.4cm，且与同页 PICTURE 大面积重叠。根因为 `pptx_native` 图注布局按整页高计算图注框，属 S101 `visual_pptx` 范围；S102 只检出定位，不冒充无越界，S101 落盘后切公开适配器复跑应清零。
- 19≠18 定位：`toc_per_page=18/16` 时目录 16 条溢到第 3 页（探针逐页文本证实），收紧到 14 后目录两页、总数 19 页闭合，PDF 与 PPTX 同序。
- SVG 直喂 PPTX 崩溃 `PIL.UnidentifiedImageError` 已复现；改合成 PNG（`node.png/node2.png/site.png`）供 PPTX，SVG 仍供 Typst。不得以 SVG 直喂 `add_picture`。
- 缺图注入：第一项 figures 加 `required=True` 后同时检出 `figure_missing_asset` 与 `figure_number_duplicate`（原断言缺标志时只有重复一项）。
- 页序注入：真调换第 2/3 页后 `check_cross_format` 给出 `title_mismatch` 落页；实名注入检出 `figure_identity_leak`；排程越界在 `validate_bound_plan` 与 `render_page_typ` 双检出。
- profile v1：合法值 ok；缺 `margin/grid` 只进 degraded 不报错；`version≠1`、颜色非 `#RRGGBB`、单位非 pt、负边距报错。`canvas` 缺失同时 errors+degraded，双标已在脚本注释与报告字段说清。
- 150 页压力：串行单实例仅渲染 150 页 Typst 字符串列表 150/150，0 错误，日志在 `qa-report.json` 的 `stress150`（elapsed 为字符串渲染耗时，本机实测约 0.003s 量级）。此为字符串渲染压力，非整本 150 页 Typst 编译压测，不得表述为整本编译。
- 缩略图：`thumbnails/page-001.png` 至 `page-019.png`（pypdfium2）已生成，异常页定位看 `qa-report.json` 的 `cross_format.issues`（当前为空）。

## 待核（不冒充完成）

- S100/S101 落盘后切公开适配器：`render_main_typ/render_page_typ(profile=...)` 与 `interchange.visual_pptx.write_visual_pptx(pages,output_path,profile=None,asset_root=None,mode='bid')`，复跑双格式并补 `mode='presentation'` 述标备注与 bid 分离负例、暗标真实路径/文件名泄漏负例。
- 人工逐页视觉签认 pending 单列，机器预筛不替代人工。
- 遮挡为结构近似（图片张数/表格列数），非像素级遮挡检测；像素级逐页签认待人工。
