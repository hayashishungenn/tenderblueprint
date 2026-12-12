# 第三方项目与依赖台账（Phase 11–15、S28–S32）

本文件记录直接复用或作为外部工具调用的 GitHub/PyPI 项目。原则：能直接依赖的
不重写；MIT/BSD/Apache 可进可选依赖；LGPL 只进 optional extra 并随附许可；
GPL/商业软件只作外部工具或仅登记，不打包、不随核心分发。版本为本机实测固定值，
升级前须重跑对应测试与 `scripts/ci/check_licenses.py`。

## 直接依赖（optional extras）

| 项目 | 固定版本 | 许可证 | 用途 | 入口/边界 |
|---|---|---|---|---|
| [python-openxml/python-docx](https://github.com/python-openxml/python-docx) | 1.2.0 | MIT | DOCX 可编辑输出与读回对账 | `interchange/docx_native.py`；目标 Word 打开未验证 |
| [scanny/python-pptx](https://github.com/scanny/python-pptx) | 1.0.2 | MIT | PPTX 16:9 可编辑输出与模板新增页 | `interchange/pptx_native.py`；上游 2024-08 后停更，已 pin |
| [mozman/ezdxf](https://github.com/mozman/ezdxf) | 1.4.5 | MIT | DXF 写出、audit、读回 | `interchange/dxf_native.py`、`ingest/drawings.py` |
| [joniles/mpxj](https://github.com/joniles/mpxj) | 16.12.0 | LGPL-2.1（PyPI 写 LGPL-2.0-or-later，按仓内 LICENSE 复核） | MPP 只读、归一化 IR | 仅 `mpp` extra；写回 `not_implemented` |
| [jpype-project/jpype](https://github.com/jpype-project/jpype) | 1.8.1 | Apache-2.0 | MPXJ 的 Python 桥接 | 仅 `mpp` extra；进程内 JVM 无强制超时，worker 可替代 |
| [IfcOpenShell/IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) | 0.9.0.post1 | LGPL-3.0-or-later | IFC 读写、层级、Pset/Qto、几何、draw SVG | 仅 `bim` extra；不复制源码进核心 |
| [IfcOpenShell/ifcclash](https://github.com/IfcOpenShell/IfcOpenShell/tree/master/src/ifcclash) | 0.9.0 | LGPL-3.0-or-later | 多专业碰撞/净距 | 仅 `bim-coordination` extra |
| [IfcOpenShell/ifcdiff](https://github.com/IfcOpenShell/IfcOpenShell/tree/master/src/ifcdiff) | 0.9.0 | LGPL-3.0-or-later | IFC 版本差异 | 仅 `bim-coordination` extra |
| [IfcOpenShell/ifcpatch](https://github.com/IfcOpenShell/IfcOpenShell/tree/master/src/ifcpatch) | 0.9.0 | LGPL-3.0-or-later | MergeProjects 显式合并 | 仅 `bim-coordination` extra |
| [IfcOpenShell/ifc5d](https://github.com/IfcOpenShell/IfcOpenShell/tree/master/src/ifc5d) | 0.9.0 | LGPL-3.0-or-later | Qto/CSV 评估；单位混合未采用数值路径 | 仅 `bim-coordination` extra |
| [mikedh/trimesh](https://github.com/mikedh/trimesh) | 5.2.4 | MIT | 网格统计、体积、辅检 | `bim`/`pointcloud` extra |
| [BerkeleyAutomation/python-fcl](https://github.com/BerkeleyAutomation/python-fcl) | 0.7.0.11 | BSD-3-Clause | FCL 碰撞辅检 | 仅 `bim-coordination` extra |
| [qiyang-deng/deepdiff](https://github.com/qiyang-deng/deepdiff)（PyPI `deepdiff`） | 9.3.0 | MIT | 版本差异底层 | 仅 `bim-coordination` extra |
| [CadQuery/OCP](https://github.com/CadQuery/OCP)（`cadquery-ocp-novtk`） | 8.0.1.1.0 | Apache-2.0 wrapper；内含 OCCT LGPL-2.1 | STEP 读取、B-Rep、HLR | 仅 `cad` extra；按更严 LGPL 处理 |
| [isl-org/Open3D](https://github.com/isl-org/Open3D) | 0.20.0 | MIT | PLY/PCD、体素降采样、FPFH+ICP | 仅 `pointcloud` extra；传递依赖已入白名单 |
| [laspy/laspy](https://github.com/laspy/laspy) | 2.7.0 | BSD-2-Clause | LAS/LAZ 流式读取、scale/offset、CRS | 仅 `pointcloud` extra |
| lazrs（PyPI） | 0.9.0 | MIT | LAZ 编解码后端 | 仅 `pointcloud` extra |

## 外部工具/预言机（不打包、不随核心分发）

| 项目 | 版本/入口 | 许可证 | 用途 | 边界 |
|---|---|---|---|---|
| [LibreDWG/libredwg](https://github.com/LibreDWG/libredwg) | 0.15 `dwg2dxf` | GPL-3.0-or-later | DWG→DXF 子进程转换 | 用户自备，不捆绑；`measurement_allowed=false` |
| ODA File Converter | 用户自备 | 商业授权，禁再分发 | DWG↔DXF 高保真转换 | 未确认授权恒 `blocked_no_license` |
| [DomCR/ACadSharp](https://github.com/DomCR/ACadSharp) | v3.8.67（备选） | MIT | .NET DWG 读写（≤R2018） | 未集成；需 .NET worker 与语料定级 |
| [pyrevitlabs/pyRevit](https://github.com/pyrevitlabs/pyRevit) | 7.1.0.26319 | GPL-3.0 | Revit 宿主扩展参考 | 不打包；无 Revit 即 `not_installed` |
| SketchUp Ruby API | 宿主内置 | 随 SketchUp | SKP 读写只能在宿主内 | 无独立 SKP 解析库 |
| 3ds Max `pymxs` | 宿主内置 | 随 3ds Max | `.max` 仅宿主内 | 无独立 `.max` 解析库 |
| Navisworks .NET API | 宿主内置 | 随 Navisworks | 插件须按大版本编译 | 本仓只维护契约，未提供插件 |
| [CloudCompare/CloudCompare](https://github.com/CloudCompare/CloudCompare) | 2.14.beta4 | GPL-2.0-or-later | 点云交叉核对 oracle | 不打包、不嵌入 |
| [PDAL/PDAL](https://github.com/PDAL/PDAL) | 2.10.2 | BSD | 点云外部 CLI 转换/核对 | Python 绑定无 3.14 wheel，仅外部可选 |
| [potree/PotreeConverter](https://github.com/potree/PotreeConverter) | 2.1.5 | BSD-2-Clause | 大点云网页查看（可选） | 默认不采用 |
| [jgm/pandoc](https://github.com/jgm/pandoc) | 3.13 | GPL-2.0 | 文档转换对照 | 外部进程，不链接 |
| Ollama + `AuditAid/PaddleOCR-VL-1.8-GGUF:latest` | 本机模型 | 按模型卡/上游许可 | 书籍页 OCR | 只走本机回环，不上传；不随包分发 |
| `qwen3.5-9b` / `gemma4-12b` 本地量化模型 | 本机 | 按模型卡 | 书籍卡片候选/对照 | 只走本机回环，不随包分发 |

## 未采用/已剔除

- `python-plyfile`（GPL-3.0）、`xeokit-sdk`（AGPL-3.0）、`BIMserver`（AGPL-3.0）、
  `louistrue/ifcclash`（AGPL-3.0）不进入 MIT 分发。
- `netDxf`（已归档）、`pythonocc-core`（无 pip wheel）、`steputils`（2022 停更）、
  `meshio`（停更且 classifiers 不含 3.13/3.14）不采用。
- `cad2x-converter` 许可标注与上游冲突，未核实前不采用。
- `go-cad`、`Alterion-mpp-parser` 等新仓/自述验证项目仅观察，不作基线依赖。

## 验证与许可门禁

- `uv run python scripts/ci/check_licenses.py` 必须 exit 0；新增传递依赖须先核实
  许可证再入白名单。
- LGPL 依赖仅出现在 optional extras；核心安装不引入。
- 目标软件（Word/PowerPoint/AutoCAD/MS Project/P6/Revit/Navisworks）未验证前，
  能力台账与报告只写 pending/not_installed，不写“已验证兼容”。
