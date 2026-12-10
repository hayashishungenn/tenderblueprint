# PDF 视觉缺陷机器预筛 PoC 记录

- 日期：2026-12-10
- 范围：`tenderblueprint.quality.defects.detect_pdf_defects`
  （ADR-0040），Python API，无 CLI
- 结论：合成样本上五项确定性检查全部命中预期；结果只作机器
  预筛，不替代逐页人工/视觉模型审核。

## 方法

- 后端：pypdfium2 逐页渲染（150 dpi）算墨量与渲染哈希，
  textpage `get_charbox` 取字符框（pt，原点左下）。
- 样本：typst 0.15.1 现场编译的合成 PDF，A4、2cm 边距、
  10.5pt 正文（SimSun/Source Han Sans），pdfplumber/pypdf 不参与检测。
- 墨像素口径：灰度亮度 < 250；页边带宽默认 18pt。

采样初探发现：单行正文在 A4 页面的墨量占比约 0.0015，
低于默认空白阈值 0.002。因此正常/重复页样本使用足量正文段落
（16 句重复），墨量占比约 0.034。

## 合成样本结果（实测）

| 样本 | 页数 | ink_ratio | 命中问题 |
|---|---|---|---|
| 正常正文页 | 1 | 0.034214 | 无（issues 为空，error=0） |
| 空白页 | 1 | 0.0 | `blank_page`（info） |
| `#place` 贴边（dx/dy −1.8cm，字符框未越界） | 1 | 0.034491 | `edge_ink`（edge_ink_ratio 0.002714，602 px，warning） |
| `#place` 越界（dx −2.5cm） | 1 | 0.034458 | `text_outside_page`（error，3 个字符框负坐标，如 `O` 框左沿 −13.81pt） |
| 2pt 文本「Tiny tiny text 1234567890」 | 1 | 0.000062 | `tiny_text`（warning，22 个合格字符全部低于 4.0pt，min 0.888pt）；同时因墨量低附带近空白 `blank_page`（warning） |
| 两页完全相同正文 | 2 | 0.034214/页 | 第 2 页 `duplicate_page`（warning，`duplicate_of=1`，summary `duplicate_groups=[[1, 2]]`）；`duplicate_pages=False` 时不报 |
| 空文档加 `#pagebreak()` | 2 | 0.0 | 两页各报 `blank_page`（info），不报 `duplicate_page`（空白页排除在重复判定外） |
| 非 PDF 字节文件 | — | — | `VisualDefectError`，code=`pdf_unreadable` |
| pypdf 加密 PDF（user password） | — | — | `VisualDefectError`，code=`pdf_encrypted` |
| 不存在的文件 | — | — | `VisualDefectError`，code=`pdf_not_found` |

补充实测要点：

- typst `#place` 负坐标时，文本页仍返回页外字符框坐标，
  渲染位图只含页内部分；因此越界页同时有少量页边墨迹，
  越界样本的 `edge_ink_ratio` 为 0.000974，低于 0.001 阈值，
  只命中越界项。贴边未越界样本则只命中 `edge_ink`。
- 正常 10.5pt 中文正文的标点字形框高约 2.3–2.9pt、空格约 0pt，
  故极小字号判定排除空格/控制字符/标点，只看字母、数字、汉字；
  正常样本实测无 `tiny_text` 误报。
- 同一 PDF 连跑两次报告 dict 完全相等（报告无时间戳）。
- 加密样本由 pypdf `PdfWriter.encrypt` 生成，pypdfium2 打开时
  报 Incorrect password，组件映射为 `pdf_encrypted`。

## 边界

- 本 PoC 只覆盖 typst 生成的合成 PDF，未在真实招标/投标文件上验证。
- 满版背景、出血设计预计触发 `edge_ink`，须人工确认（见 ADR-0040）。
- 重叠遮挡、叠印、字体替换、图片内文字/Logo、PDF/A 验证未实现，
  报告以 `not_implemented` 列明，仍须逐页人工/视觉模型复核。
- 复现方式：`uv run pytest tests/test_visual_defects.py -q`。
