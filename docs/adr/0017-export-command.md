# ADR-0017：export 正式交付闸门与哈希归档

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 决策

1. `tenderblueprint export --project <目录> [--include-visual] [--draft] [--json]`。
2. 正式导出要求：`review/review-plan.json` 无 blockers；评分报告、响应矩阵、页码索引存在；document PDF 可读。
3. 输出到 `deliverables/public/`，文件名含内容哈希前 8 位，避免覆盖；同时写 `deliverables/internal/export-record.json`。
4. `deliverables/public/manifest.json` 记录 PDF 页数/尺寸/SHA-256、评审、评分、响应矩阵哈希。
5. `--draft` 允许未完闸门导出，文件名附 `-DRAFT`，delivery 阶段 `needs_review`。
6. 不自动上传、不发送外部；正式目录只放实际交付 PDF。

## 后果

- 导出前必须已完成 build/score/review；缺失显式报错。
- 视觉 PDF 仅在 `--include-visual` 且存在时导出。
- 正式交付仍需人工逐页审核与专业签认。
