# 全量工具候选清单（v4.0/v4.1 Phase 0）

- 生成时间（UTC）：2026-12-10T00:03:21+00:00
- 范围：任务书 §2.7 全部工具/标准/算法 + §2.9 建筑空间建模与模型协同候选 + §19.1/§19.2 格式。
- 方法：只做登记与初步分类，不安装、不执行；未核实项明确标注，不作为依赖白名单。
- 优先级：P0 核心、P1 可选输出、P2 商业/平台或扩展、扩展=按需评估。

## 汇总

- P0: 6
- P1: 82
- P2: 133

## BIM、建筑模型及工程量提取

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| IfcOpenShell | open | P2 | LGPL-3.0 | 未实测 | 待验证 | IFC 语义读取；Phase 13 可选 |
| Bonsai BIM | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Blender Python API | open | P1 | 未核实 | 未核实 | 待评估 |  |
| FreeCAD Python API | open | P2 | 未核实 | 未核实 | 待评估 |  |
| CadQuery | open | P1 | 未核实 | 未核实 | 待评估 |  |
| build123d | open | P1 | 未核实 | 未核实 | 待评估 |  |
| OpenSCAD | open | P2 | 未核实 | 未核实 | 待评估 |  |
| OpenCascade | open | P2 | 未核实 | 未核实 | 待评估 |  |
| pythonOCC | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Shapely | open | P0 | BSD-3-Clause | PoC实测 | 采用 | 平面几何校验，7 项测试通过 |
| GeoPandas | open | P1 | 未核实 | 未核实 | 待评估 |  |
| QGIS Python API | open | P2 | 未核实 | 未核实 | 待评估 |  |

## PDF 读取、解析、生成、编辑及审查

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Typst | open | P0 | Apache-2.0 | PoC实测 | 采用 | 文字型/图片型 PDF 直接编译已通过 PoC |
| ReportLab | open | P1 | 未核实 | 未核实 | 待评估 |  |
| PyMuPDF | open | P1 | AGPL-3.0 | 仅开发机 | 备选（许可风险） | AGPL；2.x 附带 pymupdf-layout（PolyForm）不进入默认依赖 |
| pikepdf | open | P1 | 未核实 | 未核实 | 待评估 |  |
| pypdf | open | P0 | BSD-3-Clause | PoC实测 | 采用 | PDF 结构/元数据检查，PoC 验证 |
| pdfplumber | open | P1 | 未核实 | 未核实 | 待评估 |  |
| PDF.js | open | P2 | 未核实 | 未核实 | 待评估 |  |
| PDFium | open | P2 | 未核实 | 未核实 | 待评估 |  |
| pypdfium2 | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Poppler | open | P1 | GPL-2.0 | PoC实测（pdftoppm） | 采用（外部工具） | 扫描 PDF 页面渲染；外部进程调用，注意 GPL 分发义务 |
| QPDF | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Ghostscript | open | P2 | AGPL-3.0（或商业） | 未实测 | 备选（许可风险） | 渲染/转换；分发前评估 |
| Apache PDFBox | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Docling | open | P2 | MIT | 未实测 | 待验证 | 文档结构解析候选 |
| MinerU | open | P2 | 未核实（NOASSERTION） | 未实测 | 待验证 | 扫描 PDF 解析；先核实许可与本地模式 |
| Marker | open | P1 | 未核实 | 未核实 | 待评估 |  |
| OCRmyPDF | open | P1 | 未核实 | 未核实 | 待评估 |  |
| PaddleOCR | open | P2 | Apache-2.0 | 未实测 | 待验证 | 中文 OCR；Phase 2 按需 |
| Tesseract OCR | open | P1 | Apache-2.0 | PoC实测（可选） | 采用（可选） | chi_sim+eng；扫描 PDF/图片 OCR 已测试，结果需人工复核 |
| veraPDF | open | P1 | GPL-3.0（待复核） | 未实测 | 待验证 | 仅招标要求 PDF/A 时使用 |

## 三维建模与协同（3ds Max）

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| 3ds Max SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| 3ds Max Python API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| pymxs | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| MAXScript | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| 3ds Max Batch | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Autodesk FBX SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |

## 三维建模与协同（Navisworks）

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Navisworks .NET API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Navisworks COM API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Navisworks Automation API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Navisworks NWCreate API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Navisworks SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Navisworks Exporter | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| ODA BimNv SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| NwcIO | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |

## 三维建模与协同（Revit）

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Revit .NET API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Revit Family API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Revit SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| pyRevit | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| RevitPythonShell | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Revit Batch Processor | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| RevitLookup | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Dynamo | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| DynamoRevit | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Rhino.Inside.Revit | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Autodesk APS Automation API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Autodesk APS Model Derivative API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| ODA BimRv SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |

## 三维建模与协同（SketchUp）

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| SketchUp Ruby API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| SketchUp C API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| SketchUp Desktop SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| LayOut Ruby API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| LayOut C API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| SketchUp Importer/Exporter SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |

## 三维建模与协同（其他专业软件）

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Blender Python API | open | P1 | 未核实 | 未核实 | 待评估 |  |
| FreeCAD Python API | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Blender CLI | open | P2 | 未核实 | 未核实 | 待评估 |  |
| RhinoCommon | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Rhino3dm | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Grasshopper | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Archicad C++ API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Archicad Python API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Tekla Open API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| SolidWorks API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Civil 3D .NET API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| MicroStation SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| CATIA CAA | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| CATIA Automation API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Unreal Engine Python API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |

## 图片处理及转换

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Inkscape CLI | open | P1 | 未核实 | 未核实 | 待评估 |  |
| CairoSVG | open | P1 | 未核实 | 未核实 | 待评估 |  |
| resvg | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Pillow | open | P1 | 未核实 | 未核实 | 待评估 |  |
| OpenCV | open | P1 | 未核实 | 未核实 | 待评估 |  |
| ImageMagick | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Sharp | open | P2 | 未核实 | 未核实 | 待评估 |  |
| libvips | open | P1 | 未核实 | 未核实 | 待评估 |  |
| FFmpeg | open | P2 | 未核实 | 未核实 | 待评估 |  |

## 声明式信息图（v4.1）

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| antvis/Infographic | open | P1 | MIT | PoC部分通过 | 条件采用（可选） | 13 DSL/10 模板/12类；原生 foreignObject 与远程字体不兼容 Typst，需后处理 |
| AntV 官方 Skills | open | P2 | 未核实 | 未核实 | 待评估 |  |
| AntV 官方文档/模板画廊 | open | P2 | 未核实 | 未核实 | 待评估 |  |
| lyw405/infographic-cli | open | P2 | 未核实 | 未核实 | 待评估 | 本地 CLI 参考 |
| TyCoding/langchat-slides | open | P2 | 未核实 | 未核实 | 仅参考 | 信息图与幻灯片组合参考 |
| HellowVirgil/dsh-antv-infographic | open | P2 | 未核实 | 未核实 | 仅参考 | Harness 信息图预览参考 |
| fxss5201/slidev-addon-infographic | open | P2 | 未核实 | 未核实 | 仅参考 | Slidev 集成参考 |

## 工程图纸

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| ezdxf | open | P1 | MIT | PoC实测（基础读取） | 采用（基础） | Phase 2 DXF 实体/图层摘要已测试；DWG 不支持 |
| ODA File Converter | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| ODA Drawings SDK | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| GNU LibreDWG | open | P2 | 未核实 | 未核实 | 待评估 |  |
| LibreCAD | open | P1 | 未核实 | 未核实 | 待评估 |  |
| FreeCAD | open | P1 | 未核实 | 未核实 | 待评估 |  |
| AutoCAD .NET API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| AutoCAD ObjectARX | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| AutoCAD AutoLISP | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| AutoCAD COM/ActiveX API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Aspose.CAD | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |

## 工程进度与资源优化

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| MPXJ | open | P1 | LGPL-2.1 | 未实测 | 待验证 | Java 库；MPP/MSPDI/XER 适配需独立系统/服务 |
| OR-Tools | open | P2 | Apache-2.0 | 未实测 | 备选 | RCPSP/资源优化；非核心依赖 |
| Pyomo | open | P2 | 未核实 | 未核实 | 待评估 |  |
| PySchedule | open | P2 | 未核实 | 未核实 | 待评估 |  |
| NetworkX | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Microsoft Project COM/VBA API | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Aspose.Tasks | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| ProjectLibre | open | P1 | 未核实 | 未核实 | 待评估 |  |
| GanttProject | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Primavera P6 | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| CPM | algorithm | P2 | 算法 | 算法（非软件包） | 纳入设计 |  |
| PERT | algorithm | P2 | 算法 | 算法（非软件包） | 纳入设计 |  |
| RCPSP | algorithm | P2 | 算法 | 算法（非软件包） | 纳入设计 |  |

## 幻灯片生成与编辑

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| PptxGenJS | open | P1 | 未核实 | 未核实 | 待评估 |  |
| python-pptx | open | P1 | MIT | PoC实测（基础读取） | 采用（基础） | Phase 2 PPTX 文本摘要已测试 |
| Slidev | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Marp | open | P1 | 未核实 | 未核实 | 待评估 |  |
| LibreOffice Impress | open | P1 | 未核实 | 未核实 | 待评估 |  |
| SeaSlides | open | P1 | MIT | README核查 | 部分采用 | Typst 原生逐页流程；排除 PPT Master/HTML/PPTX 分支 |
| Touying | open | P1 | MIT | README核查 | 备选 | 原生布局足够时不引入 |

## 开放建模与几何处理

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| IfcOpenShell | open | P2 | LGPL-3.0 | 未实测 | 待验证 | IFC 语义读取；Phase 13 可选 |
| Bonsai BIM | open | P2 | 未核实 | 未核实 | 待评估 |  |
| CadQuery | open | P1 | 未核实 | 未核实 | 待评估 |  |
| build123d | open | P1 | 未核实 | 未核实 | 待评估 |  |
| OpenSCAD | open | P2 | 未核实 | 未核实 | 待评估 |  |
| pythonOCC | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Shapely | open | P0 | BSD-3-Clause | PoC实测 | 采用 | 平面几何校验，7 项测试通过 |
| OpenCASCADE | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Assimp | open | P2 | 未核实 | 未核实 | 待评估 |  |
| trimesh | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Open3D | open | P2 | 未核实 | 未核实 | 待评估 |  |
| CGAL | open | P2 | 未核实 | 未核实 | 待评估 |  |
| COMPAS | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Gmsh | open | P2 | 未核实 | 未核实 | 待评估 |  |
| VTK | open | P2 | 未核实 | 未核实 | 待评估 |  |
| PyVista | open | P2 | 未核实 | 未核实 | 待评估 |  |
| OpenUSD | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Three.js | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Babylon.js | open | P2 | 未核实 | 未核实 | 待评估 |  |
| web-ifc | open | P2 | 未核实 | 未核实 | 待评估 |  |
| That Open Engine | open | P2 | 未核实 | 未核实 | 待评估 |  |
| xeokit SDK | open | P2 | 未核实 | 未核实 | 待评估 |  |
| glTF Transform | open | P2 | 未核实 | 未核实 | 待评估 |  |
| glTF Validator | open | P2 | 未核实 | 未核实 | 待评估 |  |

## 数据可视化

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Vega | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Vega-Lite | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Altair | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Plotly | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Apache ECharts | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Matplotlib | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Bokeh | open | P1 | 未核实 | 未核实 | 待评估 |  |
| D3.js | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Observable Plot | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Chart.js | open | P1 | 未核实 | 未核实 | 待评估 |  |
| PGFPlots | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Lilaq | open | P1 | 未核实 | 未实测 | 待验证 | 统计图；采用前核实许可证 |
| Timeliney | open | P2 | 未核实 | 未实测 | 待验证 | 甘特图渲染；不承担 CPM |

## 文件格式与数据校验

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| SVG | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| Markdown | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| JSON | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| JSON Schema | open | P0 | 规范 | PoC实测 | 采用 | Draft 2020-12；jsonschema 4.26.0 |
| YAML | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| CSV | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| XML | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| OOXML | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| ODF | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| MSPDI XML | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| XER | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| DXF | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| DWG | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| PDF/A | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| IFC | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| STEP | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| OpenAPI | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| Pydantic | open | P1 | MIT | 未实测 | 备选 | 可选严格模型校验；当前用 jsonschema |
| Zod | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Ajv | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Open XML SDK | open | P1 | 未核实 | 未核实 | 待评估 |  |

## 文档生成与排版

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Typst | open | P0 | Apache-2.0 | PoC实测 | 采用 | 文字型/图片型 PDF 直接编译已通过 PoC |
| Typst CeTZ | open | P1 | LGPL-3.0 | PoC实测（基础） | 采用（基础） | 施工平面/系统原理图已编译验证 |
| LaTeX | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Pandoc | open | P1 | GPL-2.0-or-later | 未实测 | 参考/外部工具 | 文档迁移；不作为库链接 |
| Quarto | open | P1 | 未核实 | 未核实 | 待评估 |  |
| python-docx | open | P1 | MIT | PoC实测（基础读取） | 采用（基础） | Phase 2 DOCX 文本/表格摘要已测试；不做 PDF 主链路 |
| docxtpl | open | P1 | 未核实 | 未核实 | 待评估 |  |
| docx.js | open | P2 | 未核实 | 未核实 | 待评估 |  |
| ReportLab | open | P1 | 未核实 | 未核实 | 待评估 |  |
| LibreOffice CLI | open | P1 | MPL-2.0 | 未实测 | 待验证 | 历史 Office 渲染对照；不成为核心依赖 |
| HTML + CSS | open | P2 | 未核实 | 未核实 | 待评估 |  |
| playwright | open | P2 | Apache-2.0 | 未实测 | 备选 | 仅用于渲染对照，不进入核心 |

## 流程、组织与网络图

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Mermaid | open | P1 | 未核实 | 未核实 | 待评估 |  |
| D2 | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Graphviz | open | P1 | 未核实 | 未核实 | 待评估 |  |
| PlantUML | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Structurizr DSL | open | P1 | 未核实 | 未核实 | 待评估 |  |
| draw.io / diagrams.net | open | P1 | 未核实 | 未核实 | 待评估 |  |
| draw.io CLI | open | P1 | 未核实 | 未核实 | 待评估 |  |
| BPMN.js | open | P1 | 未核实 | 未核实 | 待评估 |  |
| ELK / ELK.js | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Dagre | open | P1 | 未核实 | 未核实 | 待评估 |  |
| TikZ | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Aspose.Diagram | commercial | P2 | 商业授权（未核实） | 未核实 | 按需评估 |  |
| Fletcher | open | P1 | MIT | 未实测 | 备选 | 流程/组织图；Phase 4 评估 |

## 电子表格与数据处理

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| openpyxl | open | P0 | MIT | PoC实测（基础读取） | 采用（基础） | Phase 2 XLSX 工作表/单元格摘要已测试 |
| XlsxWriter | open | P1 | 未核实 | 未核实 | 待评估 |  |
| ExcelJS | open | P2 | 未核实 | 未核实 | 待评估 |  |
| SheetJS | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Pandas | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Polars | open | P1 | 未核实 | 未核实 | 待评估 |  |
| DuckDB | open | P2 | 未核实 | 未核实 | 待评估 |  |
| LibreOffice Calc | open | P2 | 未核实 | 未核实 | 待评估 |  |

## 矢量图与工程插图

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| Typst CeTZ | open | P1 | LGPL-3.0 | PoC实测（基础） | 采用（基础） | 施工平面/系统原理图已编译验证 |
| SVG | standard | P2 | 规范 | 规范（非软件包） | 纳入设计 |  |
| SVG.js | open | P1 | 未核实 | 未核实 | 待评估 |  |
| svgwrite | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Inkscape CLI | open | P1 | 未核实 | 未核实 | 待评估 |  |
| CairoSVG | open | P1 | 未核实 | 未核实 | 待评估 |  |
| resvg | open | P1 | 未核实 | 未核实 | 待评估 |  |
| TikZ / PGF | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Rough.js | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Excalidraw | open | P1 | 未核实 | 未核实 | 待评估 |  |
| tldraw | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Skia | open | P2 | 未核实 | 未核实 | 待评估 |  |

## 自动化与质量验证

| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |
|---|---|---|---|---|---|---|
| veraPDF | open | P1 | GPL-3.0（待复核） | 未实测 | 待验证 | 仅招标要求 PDF/A 时使用 |
| Playwright | open | P1 | 未核实 | 未核实 | 待评估 |  |
| LibreOffice Headless | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Open XML SDK Validator | open | P1 | 未核实 | 未核实 | 待评估 |  |
| pytest | open | P0 | MIT | PoC实测 | 采用 | 187 项测试 |
| Vitest | open | P2 | 未核实 | 未核实 | 待评估 |  |
| Hypothesis | open | P1 | 未核实 | 未核实 | 待评估 |  |
| Git | open | P2 | 未核实 | 未核实 | 待评估 |  |

## 格式能力矩阵见 `format-capability-matrix.md`

未验证格式不得写入用户文档为“已支持”；格式能力按 read/create/edit/convert/render/validate 六类分别记录。
