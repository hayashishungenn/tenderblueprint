# ADR-0024：正式导出默认 fail-closed 与事务发布

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

正式导出是交付前最后一道确定性闸门。
此前导出在部分输入缺失、结构异常或模式不一致时依赖保守默认值放行，存在以下风险：

- 评分结论与产物不一致被静默带入交付；
- 视觉审核证据无法绑定到具体 PDF 页图；
- 暗标/明标模式误判导致身份信息泄露；
- 导出中断留下新旧产物混杂。

需要把正式导出改为默认拒绝并给出明确错误码，
同时保留 `--draft` 作为唯一显式放宽路径。

## 决策

1. 正式导出默认 fail-closed：
   `tenderblueprint export --project <dir>` 任一闸门检查失败即终止发布并返回非零，
   不写交付产物；
   仅 `--draft` 允许未完闸门导出，
   且输出隔离到 draft 路径并标记 `needs_review`。
2. 严格解析五类输入文件：
   `review/review-plan.json`、`review/visual-review.json`、
   评分报告、响应矩阵、页码索引，
   以及 `document_config`（涉及 visual 时含 `visual_config`）。
   文件缺失、JSON 损坏、字段类型不符、条目结构非法
   均按错误码拒绝，不使用缺省值兜底。
3. `review-plan` 一致性检查：`blockers` 与 `blocking_issues` 必须一致。
   `blocking_issues` 非空时禁止导出；
   `blockers=false` 但 `blocking_issues` 非空，
   视为评审结论自相矛盾并拒绝，
   不按任一字段单独放行。
4. 哈希绑定：
   公开交付前对已构建的整文件 PDF 计算 SHA-256 并写入 manifest；
   `review-plan` 的 `artifact_sha256` 绑定当前 document/visual PDF、
   scoring-report、response-matrix、page-index（document/visual 两份）、
   document/visual config 的整文件 SHA-256，
   正式导出时逐项复验，任一不一致即拒绝并报告差异项，
   旧评审结论不得复用；
   scoring-report 与 response-matrix 各自在其 `input_sha256` 中
   绑定其 `data/` 输入文件的 SHA-256
   （scoring-report 绑定 criteria、scoring_rules、evidence、sources；
   response-matrix 绑定 requirements、criteria、evidence、content_blocks、
   conflicts、open_questions、missing_data、boq_items、units），
   输入变更后须重新运行对应命令生成报告。
   任一输入在构建后被修改，
   重新导出时必须重新校验和重建，
   不得复用旧评分或旧页码索引。
5. 视觉审核采用 v2 结构：
   顶层为 `documents.document` 与 `documents.visual` 两份文档记录；
   每份绑定 PDF SHA-256 及逐页 PNG SHA-256；
   每页记录 `reviewer`、状态、时间与 `synthetic` 标记。
   `synthetic=true` 的页面不作为正式人工视觉审核证据，
   正式导出拒绝。
   v1 旧结构（单文件 `pages`）直接拒绝，
   要求按 v2 重新回填。
6. 暗标模式 fail-closed：
   `bid_mode` 仅接受 `bright`/`anonymous`。
   配置缺失该字段、值非法、
   document 与 visual 配置不一致、
   配置 JSON 损坏时，导出拒绝
   （错误码 `bid_mode_missing`/`bid_mode_conflict` 等）。
   不以缺省明标模式代替未知模式。
7. 匿名检查 unknowns 仅一种可豁免：
   `image_unscanned`（图片内文字未扫描）
   为已知机器能力缺失，其余类型 unknowns 一律阻断正式导出，
   须先补充扫描、人工复核或修正数据后重新检查。
8. 事务发布：
   导出先写入 staging 目录，
   校验全部通过后才发布到正式目录；
   发布时同名文件先备份，
   任一步骤失败则回滚备份，恢复发布前状态。
9. 发布后清理：
   仅清理同类受管的旧 PDF（由内部 manifest 登记的托管文件），
   不删除公开目录中非托管文件；
   `public/manifest.json` 只记录可公开信息
   （文件名、页数、整文件哈希），
   `internal/export-record.json` 记录闸门结论、输入哈希与错误摘要。
   两份 manifest 分离，
   不把内部评审细节写入公开清单。
10. draft 隔离：
    `--draft` 产物写入独立 draft 目录，
    并在文件名与记录中标记 DRAFT，
    不进入正式公开目录，
    不被后续正式导出当作已构建产物复用。

## 后果

- 导出前必须已完成 build、score、review 与视觉审核回填；
  任一环节缺失或过期均显式报错并可定位到来源文件与字段。
- 评分、页码索引与配置在构建后被修改时，旧结论失效，
  须重新运行对应命令后再次导出。
- 暗标项目在模式配置错误时无法导出，
  避免以明标模板误发暗标文件；
  明标项目配置缺失同样被阻断，须显式声明 `bid_mode`。
- 未实现边界：不做自动视觉缺陷识别
  （逐页视觉检查仍靠人工审核回填证据）、
  不生成 PDF/A、不识别图片内文字
  （以 `image_unscanned` unknowns 显式标注并阻断至人工处理）、
  不自动遮盖或修改 PDF 内容。
