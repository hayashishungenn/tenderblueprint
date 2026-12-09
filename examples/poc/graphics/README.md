# CeTZ 工程图 PoC

公开合成数据，验证 CeTZ 0.4.2 的坐标、道路/吊装半径、尺寸标注与系统框图。

- `cetz-site-plan.typ`：120m×90m 场地、建筑、办公、堆场、6m 临时道路、30m 吊装半径、指北针、尺寸与图例。
- `cetz-pipe-schematic.typ`：冷水机组—冷冻水泵—空调机组—冷却塔供回水示意。

## 编译

```bash
typst compile --root . examples/poc/graphics/cetz-site-plan.typ examples/poc/graphics/out/cetz-site-plan.pdf
typst compile --root . examples/poc/graphics/cetz-pipe-schematic.typ examples/poc/graphics/out/cetz-pipe-schematic.pdf
```

首次编译会从 Typst Universe 下载 `@preview/cetz:0.4.2`；离线环境需预先缓存。CeTZ 为 LGPL-3.0，保留许可信息。

## 边界

- 概念图：未标定底图不得用于精确放样；吊装半径/设备参数需专项验算与设计图纸核实。
- 文字为 Typst 原生文本，PDF 中可检索。
