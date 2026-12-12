# 文字型样稿（document/，合成试点）

由 `../build_corpus.py` 用屋面防水模块、成品保护模块＋合成招标甲输入生成：
封面与目录参数在 `main.typ`，正文在 `chapters/01-roof-waterproof.typ`（屋面）
与 `chapters/02-finish-protection.typ`（成品保护，招标甲要求成品保护时选入；
雨季模块仅在雨季条件成立时选入，本样稿不选）；
`base.typ`、`components.typ` 是 `templates/document/` 下同名文件的
逐字副本（与 S22c 最小工程同一做法），无其他资源依赖。

## 编译

把本目录整份复制到仓库外，在目录内执行：

```text
typst compile main.typ
```

- Typst：0.15.1（仓库已验证版本）；字体用回退列表（SimSun/SimHei 优先），
  缺失字体自动跳过，观感与分页可能略有差异。
- 本样稿为合成试点草稿，缺失参数在正文以待核标记呈现并汇总于
  「待核清单」章节，不填历史旧值；页数不得超过招标甲页限，验收见
  `../README.md`、`tests/test_s23_roof_pilot.py` 与
  `tests/test_s23_three_pilots.py`。

## 与 build --mode document 的关系

章节文件用相对路径 `#import "../components.typ"`，与
`build --mode document` 物化后的 `typesetting/document/chapters/`
布局一致；本目录本身是独立 Typst 工程（不读 `document_config.json`），
从本示例升级到带配置的构建工程时，参数对应见
`docs/templates/minimal-examples.md`。
