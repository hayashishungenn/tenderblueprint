# ADR-0013：文字型技术标 build 管线（配置 + 章节 → Typst → PDF）

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

v4.3 要求先落地一个完整可阅读章节的 A4 文字型产出，而非继续堆 PoC 页面。现有 `examples/poc/document/document.typ` 为硬编码样例，缺少项目化配置、章节合并、字体/页数校验与失败诊断。

## 决策

1. 新增 `tenderblueprint build --mode document [--no-pdf] [--strict]`。
2. 输入：
   - `data/document_config.json`：标题、副标题、投标人、日期、明暗标、纸张/方向、页边距、字体、字号、行距、首行缩进、页眉、页码、页数上限、章节清单。
   - 章节路径支持 `.typ` 与受限 `.md`；Markdown 仅转换标题、段落、列表与粗体，表格/图片/代码块显式警告，不静默假装转换。
3. 输出：
   - `typesetting/document/main.typ`、`base.typ`、`document.json`、`chapters/`
   - `build/document/main.pdf`、`build/document/report.json`
4. 构建前清理同次旧产物；编译失败抛出 `pdf_build_failed`，不把旧 PDF 当成功。
5. 校验：PDF 页数、A4 尺寸、可检索文本、字体是否安装、页数上限。字体缺失、无文本、超页为阻塞项；`--strict` 返回 1。
6. 暗标模式通过 `bid_mode=anonymous` 隐藏投标人与页眉；公开/内部数据隔离仍由各自数据投影负责，模板不做遮盖式脱敏。
7. 模板只负责版式与组件，不硬编码项目事实；后续章节组件、图片、表格续表、页码映射在同一管线扩展。

## 后果

- 当前只实现 document 模式；`--mode visual` 显式报未实现。
- 未实现历史 DOCX 样式提取、图片/图表资产、证据页码映射、100/300/500 页性能。
- Markdown 表格/图片未结构化转换；复杂章节需使用 `.typ` 或后续组件。
- 字体检查依赖本机 `typst fonts`，不自动下载字体。

## 备选方案

- 直接拼接 Typst 字符串模板：难校验、易注入，不采用。
- 先做 DOCX 再转 PDF：偏离直接 Typst 路线，不采用。
