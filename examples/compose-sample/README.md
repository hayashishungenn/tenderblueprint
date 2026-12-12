# 按标组稿演示（compose-sample，S26，合成）

一条可复现的全合成链路：`request.json`（新的合成项目要求，不沿用
既有案例名与固定章节）+ `examples/distill-roof/expected` 的 7 模块
工作区 → 文字型与图册型两套 Typst 工程 + 内部覆盖/待核/缺口报告 +
42 类模块覆盖报告。选材与参数绑定在两模式间共用同一批 bound blocks，
图册不重写正文；无匹配模块的要求（钢结构）只出现在缺口清单，不生成
正文或空标题；指定图表（屋面节点大样图）未取得时记部分响应。

## 目录

```text
compose-sample/
├── request.json          # composition request（合成项目，章名顺序任意指定）
├── build_example.py      # 唯一生成脚本入口（不注册 CLI）
├── README.md             # 本文件
└── output/               # 已提交的 sanitized 生成物（无 PDF、无绝对路径）
    ├── source/document/  # 文字型工程（main.typ + chapters/，可仓外编译）
    ├── source/visual/    # 图册型工程（main.typ + pages/，可仓外编译）
    ├── internal/coverage.json          # 要求 → 模块/块/预期页（编译后回填）
    ├── internal/pending.json           # 待核参数（厚度/材料规格/雨季阈值等）
    ├── internal/gaps.json              # 缺口：钢结构无模块、节点大样图缺失
    ├── internal/catalog-coverage.json  # 42 单元覆盖统计（4 可用 / 38 无样本）
    └── catalog-coverage.md             # 同上的人读版
```

## 生成与验收命令

在仓库根执行：

```text
uv run --all-extras python examples/compose-sample/build_example.py
uv run --all-extras pytest -o addopts="" tests/test_s26_compose.py -q
```

仓外编译验收（把对应工程整份复制到仓库外临时目录后执行，记录页数/
尺寸/关键文本，本机 Typst 0.15.1 实测见提交说明）：

```text
typst compile main.typ   # 分别在 output/source/document 与 output/source/visual 内
```

编译后回填实际页码（在仓库根，用已写出的输出目录）：

```python
from tenderblueprint.distill.compose import compile_and_backfill
compile_and_backfill("examples/compose-sample/output")  # 仓内编译并回写 coverage.json
```

注意：`compile_and_backfill` 会在工程目录生成 `main.pdf`，提交前应
删除该 PDF（示例只提交源工程与报告）。无 Typst 时组稿本身仍可运行
（只是页码停留在图册预期页序/文字型未编译状态），回填函数显式报错。

## 请求与输出要点

- 请求字段、别名与校验见 `docs/composition-entry.md`；模块库口径见
  `internal/catalog-coverage.json`（42 单元中仅屋面防水、成品保护、
  质量通病、雨季施工 4 个单元可用，其余 38 个如实标 `no_sample`）。
- 本演示 `REQ-STEEL` 为强制要求但无对应模块，故整体
  `complete=false`、`blocked=true`，不得标为完整响应；补齐钢结构模块
  并复核为 reusable 后重跑即可消除该缺口（本演示不生成占位正文）。
- 参数只绑定了作业区域；防水层厚度、材料规格、雨季降雨量阈值缺失，
  正文以【待核：…】呈现并汇总在 `pending.json`，不沿用历史旧值。

## 与既有入口的关系

- 这是按标组稿的通用 Python API 入口（`distill.compose.compose`），
  **不注册 CLI 命令**；既有 `build`（配置化双模式构建）与 `analyze`
  （要求/证据覆盖诊断）保持不变，组稿结果可再接入其审核/导出闸门。
- 选材（`select_modules`）、绑定（`bind_parameters`）、工作区加载与
  内容包可用清单均复用 S23–S25 既有函数，未改其语义。
