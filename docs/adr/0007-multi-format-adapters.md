# ADR-0007：多格式工程文件适配器与能力声明

- 状态：已采纳
- 日期：2026-12-09
- 决策者：TenderBlueprint 开发

## 背景

v4.0 任务书把 DOCX、PPTX、XLSX、MPP、XER、MSPDI XML、DWG、DXF、SVG 等作为按需工程交付/交换格式纳入规划，同时要求核心 PDF 不经过 Office/CAD 中间链路。不同格式的读取、创建、编辑、转换、渲染和校验能力必须分别验证，不得以转换成功推断原生编辑能力。

## 决策

1. 核心（P0）保持：统一 JSON 数据、Typst 双模式 PDF、SVG 工程图、CSV/XLSX 数据交换、必要解析与审核。
2. 增加 `src/tenderblueprint/interchange/` 作为可选适配器目录；每个适配器独立发现版本/授权、声明输入输出、执行单项操作并返回结构化诊断。
3. 每个格式按 `read / create / edit / convert / render / validate` 六类能力分别登记；模型格式另记 `save / reopen / query_properties / preserve_attributes / geometry_accuracy / dependency_integrity / semantic_roundtrip`。
4. 格式能力状态只允许：`未核实 / 仅文档 / 实测支持 / 部分支持（列损失） / 不支持 / 授权或环境阻塞`。未实测不得标记支持。
5. 仅能转换得到的文件不得宣称原生读写；仅能读取/预览不得宣称可编辑。MPP、DWG 等商业格式默认不安装、不购买、不上传项目资料，须用户授权且在目标软件/版本验证。
6. 同一数据快照驱动所有已实现格式；跨格式核对数量、WBS、日期、资源、人员、手续、图表编号与评分证据，关键差异阻止该文件标记正式版。
7. Office/CAD/VR 软件不得成为核心 Typst 生产的强制依赖；缺少适配器时显式报错或输出用户认可的交换格式，并说明不等于原生格式交付。

## 后果

- 新增格式必须先补格式能力矩阵、样本与测试，再写入用户文档。
- Phase 11 起按需实现 P1；Phase 12 商业格式仅在有授权环境时验证。
- 转换损失必须可定位到字段/对象，并写入构建记录。

## 备选方案

- 用 LibreOffice/Office COM 统一转换所有格式：不可控、平台依赖强、无法保证编辑语义，不采用为核心。
- 为每个格式维护独立数据模型：重复且易矛盾，不采用。
