# 格式能力矩阵（v4.0/v4.1 Phase 0）

- 状态图例：已验证 / 部分支持 / PoC / 未验证 / 不支持 / 授权或环境阻塞。
- 六类能力：read、create、edit、convert、render、validate；模型格式另记 save、reopen、属性、属性保留、几何精度、依赖完整性、语义往返。
- 当前仅 PDF/SVG/JSON 有 PoC 或实测；其余格式未实现，**不得对外宣称支持**。

| 格式 | 类别 | 优先级 | read | create | edit | convert | render | validate | 模型操作 | 许可/平台 | 说明 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| PDF | 输出/交付 | P0 | 已验证（pypdf 文本层；可选 Tesseract OCR） | 已验证（Typst） | 未验证 | 未验证 | 未验证 | 部分支持（结构/页数） | 不适用 | 未核实 | Typst 直接编译；pypdf 结构检查 |
| SVG | 输出/交付 | P0 | 未验证 | PoC（手写/AntV 后处理，部分模板） | 未验证 | 未验证 | PoC（Typst 嵌入） | 未验证 | 不适用 | 未核实 | 工程矢量图；PoC 已嵌入 PDF |
| XLSX | 输出/交付 | P0 | 已验证（基础工作表/单元格） | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 清单、矩阵、资源计划；未实现 |
| CSV | 输出/交付 | P0 | 已验证（按文本读取，未结构化对账） | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 数据交换；未实现 |
| DOCX | 输出/交付 | P1 | 已验证（基础文本/表格） | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 原生可编辑；Phase 11 |
| PPTX | 输出/交付 | P1 | 已验证（基础文本） | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 原生可编辑；Phase 11 |
| DXF | 输出/交付 | P1 | 已验证（实体/图层摘要） | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 可编辑图纸；Phase 11 |
| MSPDI XML | 输出/交付 | P1 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 进度交换；Phase 11 |
| XER | 输出/交付 | P1 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | Primavera 交换；Phase 11 |
| MPP | 输出/交付 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 需 Microsoft Project 与授权 |
| DWG | 输出/交付 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 需 CAD/ODA 授权 |
| ODF | 输出/交付 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 按需评估 |
| HTML | 输出/交付 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 不适用 | 未核实 | 仅预览/交换 |
| IFC | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 开放 BIM；Phase 13 可选 |
| STEP | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 精确几何交换 |
| RVT | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Revit 原生；商业授权 |
| RFA | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Revit 族 |
| RTE | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Revit 模板 |
| RFT | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Revit 族模板 |
| SKP | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | SketchUp |
| LAYOUT | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | SketchUp LayOut |
| MAX | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 3ds Max |
| 3DS | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 3ds Max 旧格式 |
| PRJ | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 歧义扩展名，需核对来源 |
| BLEND | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Blender |
| 3DM | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Rhino |
| PLN | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Archicad |
| PLA | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Archicad |
| GSM | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Archicad 对象 |
| FCStd | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | FreeCAD |
| NWD | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Navisworks |
| NWF | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Navisworks |
| NWC | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Navisworks 缓存 |
| NWL | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Navisworks |
| IFCXML | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | IFC XML |
| IFCZIP | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | IFC 压缩 |
| BCF | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 问题交换 |
| BCFZIP | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 问题交换压缩 |
| IDS | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 信息要求 |
| DGN | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | MicroStation |
| PRP | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | P6/Project 相关，需核实 |
| PRW | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 同上 |
| DWF | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Autodesk 发布格式 |
| DWFX | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Autodesk 发布格式 |
| W2D | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | DWF 组件 |
| IPT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Inventor 零件 |
| IAM | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Inventor 装配 |
| IPJ | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Inventor 项目 |
| SLDPRT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | SolidWorks 零件 |
| SLDASM | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | SolidWorks 装配 |
| SLDDRW | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | SolidWorks 工程图 |
| CATPart | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 零件 |
| CATProduct | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 产品 |
| CGR | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 可视化 |
| MODEL | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 相关，需核实 |
| SESSION | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 会话 |
| EXP | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 导出 |
| DLV3 | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 3DXML 相关 |
| 3DXML | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | CATIA 交换 |
| PRT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Creo/NX 等歧义格式 |
| ASM | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Creo/NX 等歧义格式 |
| STP | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | STEP 扩展名 |
| STPZ | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | STEP 压缩 |
| STE | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | STEP 变体 |
| IGS | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | IGES 扩展名 |
| IGES | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | IGES |
| IGE | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | IGES 扩展名 |
| SAT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | ACIS |
| SAB | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | ACIS 二进制 |
| SMT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | ACIS/其他，需核实 |
| SMB | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | ACIS/其他，需核实 |
| X_T | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Parasolid 文本 |
| X_B | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Parasolid 二进制 |
| XMT_TXT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Parasolid 变体 |
| JT | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Siemens 可视化 |
| FBX | 模型/协同 | P2 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Autodesk FBX |
| OBJ | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 通用网格 |
| STL | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 三角网格 |
| STLA | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | STL 文本 |
| STLB | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | STL 二进制 |
| PLY | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 点云/网格 |
| GLTF | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 开放 3D |
| GLB | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | glTF 二进制 |
| USD | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | OpenUSD |
| USDA | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | USD 文本 |
| USDC | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | USD 二进制 |
| USDZ | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | USD 压缩 |
| 3MF | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 3D 制造格式 |
| RVM | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | AVEVA |
| VUE | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 按需核实 |
| DRI | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 按需核实 |
| G | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 歧义扩展名 |
| NEU | 模型/协同 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 按需核实 |
| RCS | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Autodesk ReCap |
| RCP | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | Autodesk ReCap 项目 |
| PTS | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 点云文本 |
| PTX | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 点云文本 |
| ASC | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 点云文本 |
| TXT | 点云 | 扩展 | 已验证（纯文本） | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 点云文本（歧义） |
| LAS | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | LiDAR |
| LAZ | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | LiDAR 压缩 |
| E57 | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | 点云交换 |
| PCD | 点云 | 扩展 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | 未验证 | save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证 | 未核实（商业或标准，需逐项核查） | PCL 点云 |

## 未验证的声明边界

- 未实现 `read` 的格式不能用于招标资料解析。
- 未实现 `create/edit` 的格式不能作为可编辑交付物。
- 仅转换得到的文件不等于原生读写；如需原生 MPP/DWG，必须单独验证并登记授权、平台与版本。
- 三维格式的能力仅在 Phase 13/14 实际启用并验证后进入发布清单。
