# ADR-0014：图片型技术标 build 管线（16:9 页面 → Typst → PDF）

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

v4.3 要求同一工程数据能产出 A4 文字型与 16:9 图片型。此前 visual 仅有硬编码 6 页 PoC，无项目化配置、页面组装、统一尺寸校验与失败诊断。

## 决策

1. `tenderblueprint build --mode visual` 读取 `data/visual_config.json`：
   - 页面尺寸（默认 33.867×19.05 cm = 16:9）
   - 字体、字号、页边距、主题、页码、页数上限
   - 页面文件清单（`.typ` 或受限 `.md`）
2. 页面文件只提供页面内容，统一由模板 `tb-visual-page` 包装页面尺寸与编号；页面文件出现 `#set page` 视为破坏统一尺寸，列为阻塞。
3. 输出：
   - `typesetting/visual/main.typ`、`base.typ`、`visual.json`、`pages/`
   - `build/visual/main.pdf`、`build/visual/report.json`
4. 校验：页数、页面尺寸（容差 1pt）、可检索文本、字体、页数上限；失败清理旧产物。
5. 与 document 模式共用受限 Markdown 转换、字体检查与状态/失败契约。
6. 页面文件可导入 `base.typ` 的 `tb-kicker/tb-title/tb-card` 组件；后续在统一接口上扩展 30 版式与主题。

## 后果

- 当前仅实现项目化页面组装与校验，不包含 30 版式、5 套主题、历史 PPTX 样式提取、图片资产与逐页视觉审核。
- 页面内容仍由 Agent/设计者编写；模板不自动生成工程图。
- A4 与 16:9 使用同一项目数据时，事实一致性由数据源与后续评审保证。

## 备选方案

- 继续用静态 visual.typ 示例：无法项目化与校验，不采用。
- 通过 PPTX 中间格式：违背直接 Typst 路线，不采用。
