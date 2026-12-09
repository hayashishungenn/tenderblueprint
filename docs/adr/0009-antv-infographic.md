# ADR-0009：AntV Infographic 作为可选信息图后端

- 状态：条件采纳（Phase 4 完成 12 类验证后定稿）
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

v4.1 要求优先验证 AntV Infographic 的声明式 DSL、模板、主题与 SSR SVG，用于施工工序、阶段、对比、职责、WBS 等信息图的视觉概括。实测发现原生 SSR SVG 使用 `foreignObject` 承载标题与数据标签，Typst 不渲染，直接嵌入会丢失中文内容；同时注入 AntV CDN 字体样式表，离线不成立。

## 决策

1. AntV 作为**可选**信息图后端，不进入 Python 核心依赖，不默认安装，不阻塞 Typst 双模式核心。
2. 标准链路：结构化图解 brief → 选择已登记模板 → DSL → SSR → 强制 `foreignObject→<text>` 后处理 → 本地字体与资源本地化 → 外部 URL/脚本/事件扫描 → Typst 嵌入 → PDF 文本提取与逐页视觉审核。
3. 未经后处理与检查的原始 SSR SVG 禁止进入正式 PDF。
4. 模板使用 allowlist；只有通过渲染、中文文本可检索、暗标与视觉检查的模板才可登记。Phase 4 至少覆盖 12 类工程语义、窄版 A4、16:9、黑白暗标与长文本。
5. 后处理是近似换行/对齐，不承诺与浏览器逐像素一致；版式失败时回退到 SVG/CeTZ 或调整 brief，不缩小字号掩盖。
6. Node/npm 为可选环境；调用通过受控子进程，不启动常驻服务，不上传工程数据。版本、模板、字体、DSL、SVG 哈希与检查结果写入 `InfographicAsset`。
7. 原始 SSR 的 XML stylesheet、远程字体、资源嵌入与脚本风险按不可信输入处理；适配器必须白名单清洗。

## 后果

- 5 个抽样模板中 4 个通过；list 模板失败。当前只能声明“条件可用”，不得宣传全模板支持。
- 需要在 Phase 4 建立 12 类模板样例、主题 token 与回归基准。
- 未安装 Node/npm 时信息图功能显式报 `not_implemented`/`blocked`，不影响核心 PDF。

## 备选方案

- 直接使用原生 SSR SVG：Typst 丢字，不采用。
- 浏览器截图 PNG：文字不可检索且需额外运行时，仅作为后处理失败的备选，不默认。
- 全部手写 SVG/CeTZ：可控但成本高，作为回退路径保留。
