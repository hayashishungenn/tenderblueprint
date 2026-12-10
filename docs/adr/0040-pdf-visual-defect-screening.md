# ADR-0040：PDF 自动视觉缺陷机器预筛（最小切片）

- 状态：已采纳（Python API，无新增 CLI，不接入正式导出闸门）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

任务书 §17.3 要求对正式 PDF 做页面尺寸、字号、边距、异常空白、
文本与图片边界、重复页等机器检查，同时明确语义、审美和重叠遮挡
难以可靠自动判断，须交由视觉模型/人工，缺能力时标记必须补审。
ADR-0024 已把正式导出改为默认 fail-closed，逐页视觉审核靠
`review/visual-review.json` 回填证据，本切片只在其前面增加一层
确定性机器预筛，帮助审核人先定位确定性缺陷。

既有模块的分工：`quality/pdf.py` 查结构/字体/文本可检索性，
`quality/render.py` 做逐页渲染与哈希。本切片复用同一
pypdfium2 后端与渲染口径，不新增依赖（`pypdfium2` 已在
`render`/`dev` extra），不新增 CLI，不修改 review/export 流程。

## 决策

1. 新增 `src/tenderblueprint/quality/defects.py`，提供
   `detect_pdf_defects(pdf_path, *, dpi=150, edge_margin_pt=18.0,
   blank_ink_ratio=0.002, tiny_font_pt=4.0, duplicate_pages=True)`
   与 `VisualDefectError`（带 `code`/`details`，与既有质量模块一致）。
   仅供 Python API 与测试调用。
2. 检查项与严重度：

   | code | 判定 | severity |
   |---|---|---|
   | `blank_page` | 逐页渲染墨量占比低于 `blank_ink_ratio` | info（墨量为 0）/ warning（近空白） |
   | `edge_ink` | 距页边 `edge_margin_pt` 的带内墨量占比超过 0.001 | warning |
   | `text_outside_page` | 任一字符框越出页面边界（容差 0.5pt） | error |
   | `tiny_text` | 任一合格字符高度低于 `tiny_font_pt` | warning |
   | `duplicate_page` | 非空白页渲染哈希与更早页完全相同 | warning |
   | `text_box_unavailable` | 文本字符框读取失败，该页越界/字号未检查 | warning |
   | `pdf_empty` | PDF 页数为 0 | error |

   阈值常量写在模块内并进入每条相关问题与报告 `parameters`：
   墨像素为灰度亮度 < 250；页边带占比分母为带内像素总数；
   页边带宽度按 `edge_margin_pt × dpi / 72` 换算，覆盖半页以上时
   整页计入边带。字符框取 pypdfium2 textpage 的
   `get_charbox`（PDF pt，原点左下），旋转 90°/270° 时交换宽高界定。
3. 极小字号的合格字符口径：只统计有实际字形的字符，排除空格、
   控制字符与 Unicode P 类标点。实测正常 10.5pt 中文正文的
   `，`/`。` 字形框高仅约 2.3–2.9pt、空格高约 0pt，纳入判定会
   把正常正文系统性误报为极小字号。合格字符高度取框高
   （上沿减下沿）；字母、数字与汉字在 2pt 字号下实测约
   0.9–1.4pt，判定稳定。阈值 4.0pt 是诊断提示，正文使用
   8pt 一类小字号时亦会触发 warning，由人工复核定性。
4. 报告结构固定为
   `{pdf_sha256, page_count, parameters, pages, issues, summary,
   not_implemented, scope, manual_review_required, reviewed}`。
   每页记录含页面宽高（pt）、`ink_ratio`、`edge_ink_ratio`、
   `edge_ink_pixels`、`text_chars`、渲染 SHA-256 与该页问题码列表。
   报告不含时间戳，同一 PDF 与参数重复运行结果完全一致。
5. 机器预筛边界：
   - `scope` 固定为 `machine_prescreen_only`，
     `manual_review_required=true`、`reviewed=false`；
   - 本结果不写入 `visual-review.json`，不把任何页面标为已审核，
     正式交付仍须人工/视觉模型逐页回填并过 ADR-0024 闸门；
   - warning/info 只作定位提示，不直接判失败；唯一 error 级
     代码为 `text_outside_page` 与 `pdf_empty`。
6. 错误处理（显式报错，不静默跳页）：
   - 文件不存在 → `pdf_not_found`；
   - 依赖缺失（pypdfium2/Pillow）→ `dependency_missing`；
   - 加密 PDF（错误信息含 password/encrypt）→ `pdf_encrypted`，
     其他打不开 → `pdf_unreadable`；
   - 任一页渲染失败 → `render_page_failed` 并中止整份报告；
   - 参数非法 → `invalid_parameter`。
   `text_box_unavailable` 为页级问题：该页仍给出墨量与渲染哈希，
   越界与字号结论留空待补审，不臆测字符位置。
7. 已知误报与盲区（须在人工复核中确认）：
   - 满版出血、整页背景图/浅色底纹会触发 `edge_ink`；
   - 亮度 ≥ 250 的极浅色内容不计入墨量；
   - 图片内文字无字符框，`image_text_logo` 未实现；
   - 仅图片构成的页面 `text_chars` 可为 0，此时以墨量判空白。

## 未实现

报告 `not_implemented` 固定列出：
`overlap_detection`（重叠/遮挡）、`overprint_detection`（叠印）、
`font_substitution`（字体替换诊断）、`image_text_logo`
（图片文字与 Logo/身份元素识别）、`pdfa_validation`（PDF/A
标准验证）。以上均须逐页人工/视觉模型处理；
PDF/A 仅在招标要求时按对应标准另行验证。

## 后果

- 审核人可先用本 API 批量定位空白页、页边内容、越界字符、
  极小字号与重复页，再把精力集中到语义与审美复核；
- Typst `#place` 负坐标的字符框在页外仍可被文本页读到
  （渲染只画页内部分），合成样本实测可稳定命中
  `text_outside_page`，贴边但未越界的内容命中 `edge_ink`，
  两级检查互补；
- 预筛结果与正式视觉审核结论分开存放，后续如需接入
  review/export 闸门须另立 ADR，不在本切片范围。

证据见 `docs/research/visual-defect-poc.md`，
测试见 `tests/test_visual_defects.py`（typst 合成 PDF）。
