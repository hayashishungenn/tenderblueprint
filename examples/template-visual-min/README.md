# 图册型最小工程示例（template-visual-min）

16:9 图册型技术标的独立可复制工程：不依赖 Python、Office、网络或本仓库其他目录，
字体与 Typst 就绪后，在本目录直接编译即可得到 `main.pdf`。

## 编译命令

在本目录执行（示例在仓库外临时目录的复制件上验证通过）：

```text
typst compile main.typ
```

- Typst 版本：0.15.1（`docs/compatibility.md` 已验证版本；其他版本未在本示例上验证）。
- 输出：同目录 `main.pdf`，共 7 页（默认入口），每页 960×540pt（33.867cm×19.05cm）；第八页 profile 对照页在 `main.typ` 末尾默认注释，取消注释后共 8 页。

## 字体与主题

- 字体：`main.typ` 以回退列表设置（Source Han Sans、Noto Sans SC、SimHei、
  DejaVu Sans，按序回退）；列表中第一个可用字体承担正文。build 默认单字体
  为 Source Han Sans，正式工程如招标指定字体，同样以指定字体为准并逐页复核回退。
- 主题：`theme.typ` 是 `templates/visual/themes/engineering.typ` 的逐字副本
  （四个颜色变量 accent、navy、light、muted）。替换主题：把仓库中对应主题文件
  （blue、green、warm、anonymous）整文件内容覆盖 `theme.typ` 后重新编译即可，
  页面文件无需改动；也可直接改四个颜色值，但不得改变量名。

## 目录结构

```text
template-visual-min/
├── main.typ          # 入口：逐页包装（画布/边距/页码）、字体、页面锚点
├── base.typ          # 与 templates/visual/base.typ 逐字一致（import 同目录 theme.typ）
├── theme.typ         # engineering 主题副本（accent/navy/light/muted）
├── layouts.typ       # 与 templates/visual/layouts.typ 逐字一致
├── pages/
│   ├── 01-cover.typ      # 封面（tb-cover）
│   ├── 02-toc.typ        # 目录页（tb-toc-page，页码自动取数）
│   ├── 03-section.typ    # 章节页（tb-section-divider）
│   ├── 04-process.typ    # 工序拆解（tb-process）
│   ├── 05-kpi.typ        # 指标页（tb-kpi）
│   ├── 06-table.typ      # 表格页（tb-table-page）
│   ├── 07-bigimage.typ   # 整页大图（合成 SVG + 图注）
│   └── 08-profile.typ    # 样式 profile v1 对照页（合成）
├── assets/
│   └── site-overview.svg # 合成示意图（非施工图）
└── README.md
```

## 内容覆盖

- 封面、目录/章节页：封面 `tb-cover`、章节页 `tb-section-divider` 共用主题色；
  目录页 `tb-toc-page` 的页码由页面锚点自动取数（见下）。
- 工序拆解页：`tb-process` 四步拆解。
- 表格/指标页：指标页 `tb-kpi` 与参数表页 `tb-table-page` 各一页。
- 整页大图：合成 SVG 按内容区宽度等比完整显示，不拉伸；图题写在图片下方同页。
- 图注与页码：每页由 `tb-visual-page` 统一给出页码（右下/底部编号），图片页有图注行。

## 目录页码自动更新

`main.typ` 在每个页面包装处放一个 metadata 锚点（如 `#metadata("process") <pg-process>`），
目录页 `pages/02-toc.typ` 用 Typst `query` 取锚点的实际物理页。Typst 编译会多遍解析
收敛，因此：

- 替换主题：只换 `theme.typ`，页数不变，目录页码不变；
- 增加页面：在 `pages/` 新建页面文件，在 `main.typ` 按现有写法增加一个
  `tb-visual-page` 包装并给新页起一个锚点 label，再在 `pages/02-toc.typ` 的目录表
  增加一行 `(标题, page-of(<锚点>))`，重新编译后页码自动更新；
- 删除页面：删除对应包装与目录行，重新编译后其后各页页码自动前移。

注意：这是最小工程的目录做法，现有 `build --mode visual` 使用调用方按
`page-index.json` 手工填入的 `(标题, 页码)` 二元组（`tb-toc-page` 既有接口），
两种方式的对应关系见 `docs/templates/minimal-examples.md`。

## 可替换位置

| 替换对象 | 位置 | 说明 |
|---|---|---|
| 主题色 | `theme.typ`（整文件） | 四个颜色变量不得改名；页面只引用变量不写死色值 |
| 页面内容 | `pages/*.typ` | 每页一个文件，版式均来自 `layouts.typ`/`base.typ` 组件 |
| 画布、边距、页码、字体 | `main.typ` 顶部固定值 | 与 `visual_config.json` 默认值一致，改值后须逐页复查溢出 |
| 图片 | `assets/site-overview.svg` 与页面中的 `image(...)` 路径 | 保持本目录相对路径；工程图默认完整显示，照片裁剪须显式说明 |
| 模板组件 | `base.typ`、`layouts.typ`、`theme.typ` | 与仓库 `templates/visual/` 对应文件逐字一致；升级时整文件重新复制，不得只改一侧 |

## 已知限制

- 每页内容必须在一页内放下：超量会溢出成本页之外的隐含页并打乱页码，
  须按 `tests/test_min_templates.py` 的页数断言复核；本示例各页内容已按一页设计。
- 目录锚点 label 名称由人工在 `main.typ` 与目录页两侧对应维护，
  删除页面时两侧须同步删除，不会自动清理悬空引用。
- 本示例参数为固定值，不读取 `visual_config.json`。从本示例升级到带配置的
  `build --mode visual` 工程时，参数对应关系见 `docs/templates/minimal-examples.md`。
