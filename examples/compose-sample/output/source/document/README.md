# 文字型组稿工程（合成组稿演示项目技术标，S26 compose）

由 `distill.compose` 按 composition request 与同一批绑定正文生成；把本目录整份复制到仓库外，只需 Typst 与系统字体编译：`typst compile main.typ`。

## 覆盖摘要

- 要求 5 条：已响应 3，部分响应 1，缺口 1；强制未响应 REQ-STEEL。
- 待核参数 3 项（见内部 pending.json）；缺口 2 项（见内部 gaps.json）。
- 正文中【待核：…】为缺失参数的显式标记，不填历史旧值；只有标题的章节不生成。

## 缺口（不编造正文）

- `REQ-ROOF`（屋面防水，missing_figure）：要求指定图表尚未取得：屋面节点大样图，不得以示意冒充已核实工程图 建议：取得并核对标注后按预留图号补入；未补入前该要求只记部分响应。
- `REQ-STEEL`（钢结构，no_matching_module）：无条件适用且主题匹配的可复用模块 建议：从授权历史资料蒸馏该主题模块并复核为 reusable 后重跑组稿；本轮只记缺口，不生成正文或空标题。

