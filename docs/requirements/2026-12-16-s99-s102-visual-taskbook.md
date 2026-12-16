# S99–S102 16:9 图文完善任务书

Claude Code 并行执行。4 工作树各两名 CC：一写一读互相复核。先基线再跨支联测，main 最终验收。本任务书由 main 编制并单独提交，四棵工作树从该本地提交以 `--base-branch main` 创建，不启动会话，由总控派发。仅 Windows pwsh7、UTF-8。禁止外传私料、OCR、下载、推送、触发 CI、强删、动 S96–S98 与蒸馏主线。执行者仅提交脱敏代码、文档和合成用例，提交用 `git -c core.hooksPath=NUL commit` 中文原子提交。不得继续派生。

## 输入与隔离

- 本机输入根（只读）由环境变量 `TB_VISUAL_TEMPLATE_ROOT` 指向（实际地址不写入任务书、代码或日志，仅 S99 本机脚本在进程级读取），已查 257 文件含 18 份 16:9 PPTX 共 3865 页（单份 37 至 442 页）。本地脚本只输出脱敏几何统计，不展示原文、文件名、图像；不改源、不下载、不 OCR、不触发 Office 宏或外链；跳过云占位与重解析点。
- 私有资料严禁进入 API、日志、仓库或示例。私有输出限 `D:/tenderblueprint/out/visual-s99-s102/` 各自编号目录。低负载串行渲染。PDF 仅作版式交叉参考，不重解析原文。
- 样式为可选：无样式参数时走既有 31 版式与 5 主题默认路径，不得把旧 PPT 整包当无泄露模板分发。

## 共享契约

- 样式 profile v1 用 JSON 定义，必备字段：`version=1`、`canvas={unit:pt,width:960,height:540}`、`margin={top,right,bottom,left}`（均为 pt）、`colors={primary,text,background}`（均为 `#RRGGBB`）、`fonts={title,body}`（为字体名数组）、`grid={columns,gutter}`。长度单位 pt；缺项显式降级并标注，非法值（色值格式、非正数尺寸、字体非数组等）报错，不猜值。
- 页面复用现有计划：以主工作树 `out/visual-s99-s102` 为四支共享根（各支子目录自管，禁交叉写）；`S99/profile.json` 仅含匿名几何样式参数。复用 `typesetting.delivery.build_visual_pages` 的 `list[dict]` 与稳定页序为单一事实源，PPTX 适配器与 Typst 编排读同一计划，不各自定义页序。
- 入口约定（模块相对 `src/tenderblueprint/`）：`typesetting.album.render_main_typ` 与 `render_page_typ` 增加可选关键字 `profile=None`；`interchange.visual_pptx.write_visual_pptx(pages, output_path, *, profile=None, asset_root=None, mode='bid')`，述标用 `mode='presentation'`。S101 入口供 S102 调用（公开可调用适配器，签名稳定，S102 不直调 S99 私有文件）。
- 仅 S99 读取参考原件，其他组先用合成数据，再用脱敏 profile；禁止把旧 PPT 整包当模板分发。
- 暗标与隔离：选用模板版式时隔离旧页与私有备注、外链与身份信息；述标备注与投标版分离；公开产物不得含真实路径、文件名与原文片段。

## 分工（不交叉文件）

### S99 `s99-visual-profile` 模板取样与样式提取

独占：`src/tenderblueprint/ingest/pptx_style.py`、`ingest/visual_profile*.py`、`scripts/visual_profile*.py`、`tests/test_s99*`、`docs/components/visual-profile.md`。

以本机 18 份 PPTX 为主，逐页流式统计画布、母版/版式继承、主题色、字号、页眉页脚、留白网格、图表占比和同源重复，按匿名 ID 追溯，记录无法解析项。产出可供 S100/101 直接用的无正文无标识样式参数和合成样例。测试覆盖多母版、占位符、异常包、外链、非 16:9。

### S100 `s100-visual-layout` Typst 16:9 图文编排

独占：`templates/visual/**`、`examples/template-visual-min/**`、`src/tenderblueprint/typesetting/{album,visual}.py`、`tests/test_s100*`、`docs/components/visual.md`、`skills/tenderblueprint/references/authoring/typst-visual.md`。

接入样式参数，保留 31 版式 5 主题兼容，核修 R-V1 至 V6 与 V8：宽表续页、图像适配与裁切焦点、图注来源、长中文与多图网格、工序/节点详图、进度平面大图可读性；消除硬编码与越界静默修正。复用原入口与示例，给实际编译前后对照。

### S101 `s101-visual-pptx` 可编辑 PPTX

独占：`src/tenderblueprint/interchange/pptx_native.py`、`interchange/visual*.py`、`tests/test_s101*`、`docs/components/visual-pptx.md`。

复用现有图册页计划与样式参数，提供公开可调用适配器。封面、目录、章节、图文、工序、表格、指标、大图页齐备；标题、正文、表格可编辑，图片独立，保留 16:9。选用模板版式时隔离旧页与私有备注、外链与身份信息，暗标检查，述标备注与投标版分离。保留旧 API；回读尺寸、对象、页序、文字、图表与负例，禁整页截图冒充可编辑。

### S102 `s102-visual-qa` 跨格式验收

独占：`scripts/e2e/s102*`、`examples/s102-visual/**`、`tests/test_s102*`、`docs/audit/s102*.md`。

构建同源合成工程样稿不少于 12 页，含密集施工工艺、图纸、横道、宽表；检查 PDF 与 PPTX 内容与页序、16:9、缺图、越界、遮挡、重复、图文错配、暗标泄漏及错误注入；跑 150 页低负载压力测试。输出仓外双格式样稿、逐页缩略图与异常页定位。先基线后在独立临时整合副本复验，不修改他组文件，人工签认单列。

## 双人复核要求

- 每支执行者手工核对复核员给出的反例（异常包、外链、非 16:9、越界、缺图、错配、泄漏与错误注入）；复核员只读独立核对最终提交与合成渲染页，不写执行文件、不用自动签认。
- 双方分歧标待核：执行者复现实证、修正后再请复核；禁止以模板命中、关键词通过或合成自填冒充实测。复核按新批唤醒，working 不重复唤醒。

## 验收条件

- 每支先基线（既有入口与示例回归）后增量；跨支联测在独立临时整合副本进行，冲突逐项核，不直接改他组文件。
- S99：18 份 PPTX 全量脱敏统计台账（匿名 ID、页数、画布分布、无法解析项单列）与 profile v1 JSON 及合成样例，测试覆盖多母版/占位符/异常包/外链/非 16:9。
- S100：样式参数接入后 31 版式与 5 主题回归全过，R-V1 至 V6 与 V8 逐项有编译前后对照，硬编码与越界静默修正清零或显式报错。
- S101：回读验证尺寸 16:9、对象可编辑、页序与计划一致、图片独立、文字与图表可读；隔离与暗标负例通过；禁整页截图。
- S102：同源样稿双格式页数与页序一致，缺图/越界/遮挡/重复/错配/泄漏/错误注入逐项定位到页，150 页压力在低负载单实例下完成并留日志。
- main 最终验收：合并四支合格提交，跑受影响测试与 Windows 非 OCR 回归，核样式可选降级与无泄露边界，更新开发进度。未达标保持待验，禁止伪完成。
