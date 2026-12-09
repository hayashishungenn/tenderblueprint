# ADR-0012：新增 resume 命令生成人员简历

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

任务书 §11 要求人员简历、证书与业绩索引，并能生成文字标简历表或图册人物卡。§18 命令清单未包含简历命令；按新增命令规则，以 ADR 确定名称并先实现、测试后发布。

## 决策

1. 新增 `tenderblueprint resume --project <目录> --base-date YYYY-MM-DD [--anonymize] [--no-pdf] [--strict]`。
2. 数据源：`data/persons.json`、`data/evidence.json`。简历仅呈现已登记的学历、专业、职称、年限、注册类别、证书、工作经历、业绩与证据 ID；缺失项写“未提供”，不生成不存在的信息。
3. 输出：
   - `plans/resumes/<person_id>/person.json`
   - `plans/resumes/<person_id>/resume.typ`
   - `plans/resumes/<person_id>/resume.pdf`（默认编译，`--no-pdf` 可关闭）
   - `plans/resumes/index.json`
4. 每个简历的 Typst 源从同一 JSON 渲染；A4 纵向、中文宋体/思源黑体、证书与经历表格。
5. `--anonymize` 将姓名、证书编号、证据 ID 替换为 `***`，用于暗标预览；正式 PDF 的页面级暗标检查仍由 Phase 7/8 完成。
6. 证书有效期以用户提供的招标基准日判断；过期、缺证据列为阻塞项，`--strict` 返回 1。
7. 不伪造照片、学历、证书编号、业绩；不自动抓取证书信息；不做证书 OCR。

## 后果

- 当前一人一 PDF，尚未生成整本人员简历册或图册人物卡；后续按招标格式组合。
- 简历 PDF 需人工核对照片/签章/暗标要求；程序只保证数据来源与版式。
- Typst 缺失时只能 `--no-pdf` 生成源文件。

## 备选方案

- 直接生成 DOCX 简历：偏离 Typst 主线，不采用。
- 由模型自由撰写简历：存在编造风险，不采用。
