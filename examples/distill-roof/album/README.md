# 图册型工程（合成招标甲屋面防水图册，S24 合成）

由 `distill.album` 从 S23 模块工作区（`../expected/`，7 模块）与同一项目条件生成：选材、参数绑定与去重与文字型（`../document/`）共用同一模块正文；本目录整份复制到仓库外，只需 Typst 与系统字体编译。

## 生成与验收命令

在仓库根执行：

```text
uv run --all-extras python examples/distill-roof/build_album.py
typst compile main.typ   # 在本目录（仓外复制件）执行
```

Python API（无新增 CLI）：`load_module_workspace` + `synthetic_project("a")` + `write_album_project`；页数/尺寸/关键文本与目录页码核对见 `tests/test_s24_album.py`。

## 页型映射（预期 PDF 页码，编译后以目录自动页码复核）

| 预期页 | 标题 | 组件 | 模块 | 块 |
|---|---|---|---|---|
| 1 | 合成招标甲屋面防水图册 | tb-cover | — | — |
| 2 | 内容目录 | tb-toc-page | — | — |
| 3 | 屋面防水施工方法 | tb-section-divider | — | — |
| 4 | 卷材防水工序拆解 | tb-process | roof.waterproof | b01、b02、b03 |
| 5 | 节点与过程检查清单 | tb-checklist | roof.waterproof | b01、b02、b03 |
| 6 | 交接与记录清单 | tb-checklist | roof.waterproof | b04、b06、b07 |
| 7 | 成品保护检查清单 | tb-checklist | finish.protection | b01、b02、b03、b04、b05 |
| 8 | 进度与待核指标 | tb-kpi | — | — |
| 9 | 进度横道图（合成项目） | tb-bigimage | — | — |
| 10 | 施工平面示意（非施工图） | tb-bigimage | — | — |

## 缺图诊断

- `FIG-NODE-ROOF-WATERPROOF` 视图：屋面节点大样图（管道根部、变形缝、阴阳角平面与剖面）；图位：工序拆解页主图区与节点检查页图位（预留图号，当前无已核实工程图）；标注：搭接宽度（待图纸核定）、封边范围、附加层范围、收口位置；影响页：roof-waterproof-process、roof-waterproof-node-checklist；状态：missing_verified_drawing。不得以示意占位冒充已核实工程图；取得节点大样并核实标注后按预留图号补入。
- `FIG-SITE` 施工平面示意（合成绘制，非施工图）；待核：场地边界尺寸与坐标系、各分区尺寸与站位、运输路线宽度与转弯半径。缺场地尺寸时只作示意，尺寸、坐标及站位待现场复核后另行精确复核。

## 待核参数

- 防水层厚度（`thickness_mm`）：模块 roof.waterproof，影响块 b02，所需依据类型 drawing。
- 材料规格（`material_spec`）：模块 roof.waterproof，影响块 b02，所需依据类型 tender。

## 已知缺口

- 节点大样等已核实工程图未取得（见缺图诊断），不得以示意冒充已核实工程图。
- 平面示意无比例、尺寸及站位待核实，不作面积与净距结论。
- 字体为回退列表（Source Han Sans、Noto Sans SC、SimHei、DejaVu Sans），正式工程以指定字体逐页复核回退。
- 机器编译与结构检查通过不等于人工逐页视觉签认，签认状态待补。
