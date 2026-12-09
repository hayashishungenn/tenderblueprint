# ADR-0002：两种技术标直接以 Typst 编译 PDF

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

任务书要求文字型（Document）与图片型（Visual）技术标直接生成 PDF，不把 DOCX、PPTX 或 Office 转 PDF 作为必经环节；明确排除 PPT Master 及其 SVG→PPTX→PDF 链路。

## 决策

1. Document 模板使用 Typst 连续排版；Visual 模板使用 Typst 固定页面布局。
2. 历史 DOCX/PPTX/XLSX 仅作为输入资料读取，不作为输出主链路。
3. 不引入 PPT Master；SeaSlides 仅参考其 Typst 原生页面规划、逐页评审与编译流程，不引入其 HTML/PPTX/图像生成后端。
4. To uying、CeTZ、Fletcher、Lilaq 等作为可选排版/绘图依赖，按实际需求引入并固定版本；能由原生布局完成时不增加依赖。

## 后果

- 需要维护 Typst 模板与字体策略；跨页表格、目录、固定页面等需回归样例。
- Office 原件的交付需求暂不支持；如招标强制要求，报告当前限制并另行授权扩展。
- 图表源码与数据可复现，PDF 为最终产物；生成 PDF 的哈希与评审记录绑定。

## 备选方案

- python-docx / python-pptx 生成 Office 再转 PDF：链路长、版式不可控，不采用。
- LaTeX：中文与固定页面模板维护成本更高，不采用。
- HTML→PDF：排版确定性与字体嵌入控制较弱，不采用为核心链路。
