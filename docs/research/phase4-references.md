# Phase 4 参考检索记录（gh CLI）

- 日期：2026-12-09
- 方法：`gh search repos` / `gh search code` / `gh api`；只读公开资料，不执行上游代码。

## 检索结果与用途

| 项目 | 链接 | 许可/状态 | 用途 |
|---|---|---|---|
| figure-as-code | https://github.com/m-rui001/figure-as-code | MIT，462 个 CeTZ 图，编译闸门 462/462 | 参考 CeTZ 坐标/图层/标注组织与编译校验方式 |
| typst-cetz-skills | https://github.com/edoardob90/typst-cetz-skills | 无 LICENSE 文件 | 仅参考 CeTZ 0.4.2 API 路由与 gotchas，不复制代码 |
| typst-cetz-skill | https://github.com/statzhero/typst-cetz-skill | CC-BY-4.0（声明） | 参考 CeTZ 技能组织；不复制模板 |
| AntV Infographic | https://github.com/antvis/Infographic | MIT | 模板/DSL/SSR；已做 13 DSL、10 模板实测 |
| AntV markdown/obsidian 渲染器 | liwx2000/infographic-vscode-extension 等 | MIT | 参考浏览器渲染与缓存方式，不引入依赖 |
| basic-typst-resume-template | https://github.com/stuxf/basic-typst-resume-template | Unlicense | 参考简历信息层级与单页密度 |
| Auto_Typst_Resume_Template | https://github.com/NorthSecond/Auto_Typst_Resume_Template | Other | 参考中英双语简历布局，许可需复核 |
| Certificate-OCR 系列 | 多个 <10 star 仓库 | 多为无许可证 | 未采用；现有 Tesseract OCR 足够，证书字段核验仍人工 |

## 结论

- CeTZ 采用 0.4.2，自写施工平面与系统原理图，不复制上游代码。
- AntV 维持“条件采用”：12 类语义样例（10 个模板）中 list-row 失败，安全管理模板仅支持 3 层；不宣称全模板兼容。
- 简历继续使用自研 JSON→Typst 模板；参考开源简历的排版层级，不复制无许可模板。
