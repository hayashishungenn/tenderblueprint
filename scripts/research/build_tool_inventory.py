#!/usr/bin/env python3
"""生成 v4.0 要求的全量工具候选清单与格式能力矩阵。

只做登记与分类，不安装、不执行任何候选工具。许可证/能力未核实的明确标注。
输出：
  docs/research/tool-inventory.json
  docs/research/tool-inventory.md
  docs/research/format-capability-matrix.json
  docs/research/format-capability-matrix.md
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research"

# 已知事实覆盖；未列出的默认“未核实”，不得推断许可证或能力。
KNOWN = {
    "Typst": ("Apache-2.0", "P0", "PoC实测", "采用", "文字型/图片型 PDF 直接编译已通过 PoC"),
    "Typst CeTZ": ("LGPL-3.0", "P1", "PoC实测（基础）", "采用（基础）", "施工平面/系统原理图已编译验证"),
    "CeTZ": ("LGPL-3.0", "P1", "PoC实测（基础）", "采用（基础）", "施工平面/系统原理图已编译验证"),
    "Shapely": ("BSD-3-Clause", "P0", "PoC实测", "采用", "平面几何校验，7 项测试通过"),
    "pypdf": ("BSD-3-Clause", "P0", "PoC实测", "采用", "PDF 结构/元数据检查，PoC 验证"),
    "PyMuPDF": ("AGPL-3.0", "P1", "仅开发机", "备选（许可风险）", "AGPL；2.x 附带 pymupdf-layout（PolyForm）不进入默认依赖"),
    "JSON Schema": ("规范", "P0", "PoC实测", "采用", "Draft 2020-12；jsonschema 4.26.0"),
    "python-docx": ("MIT", "P1", "PoC实测（基础读取）", "采用（基础）", "Phase 2 DOCX 文本/表格摘要已测试；不做 PDF 主链路"),
    "python-pptx": ("MIT", "P1", "PoC实测（基础读取）", "采用（基础）", "Phase 2 PPTX 文本摘要已测试"),
    "openpyxl": ("MIT", "P0", "PoC实测（基础读取）", "采用（基础）", "Phase 2 XLSX 工作表/单元格摘要已测试"),
    "ezdxf": ("MIT", "P1", "PoC实测（基础读取）", "采用（基础）", "Phase 2 DXF 实体/图层摘要已测试；DWG 不支持"),
    "IfcOpenShell": ("LGPL-3.0", "P2", "未实测", "待验证", "IFC 语义读取；Phase 13 可选"),
    "OR-Tools": ("Apache-2.0", "P2", "未实测", "备选", "RCPSP/资源优化；非核心依赖"),
    "SeaSlides": ("MIT", "P1", "README核查", "部分采用", "Typst 原生逐页流程；排除 PPT Master/HTML/PPTX 分支"),
    "Touying": ("MIT", "P1", "README核查", "备选", "原生布局足够时不引入"),
    "Fletcher": ("MIT", "P1", "未实测", "备选", "流程/组织图；Phase 4 评估"),
    "Lilaq": ("未核实", "P1", "未实测", "待验证", "统计图；采用前核实许可证"),
    "Timeliney": ("未核实", "P2", "未实测", "待验证", "甘特图渲染；不承担 CPM"),
    "MPXJ": ("LGPL-2.1", "P1", "未实测", "待验证", "Java 库；MPP/MSPDI/XER 适配需独立系统/服务"),
    "Pandoc": ("GPL-2.0-or-later", "P1", "未实测", "参考/外部工具", "文档迁移；不作为库链接"),
    "LibreOffice CLI": ("MPL-2.0", "P1", "未实测", "待验证", "历史 Office 渲染对照；不成为核心依赖"),
    "veraPDF": ("GPL-3.0（待复核）", "P1", "未实测", "待验证", "仅招标要求 PDF/A 时使用"),
    "qpdf": ("Apache-2.0", "P1", "未实测", "待验证", "PDF 结构校验/无损处理"),
    "Ghostscript": ("AGPL-3.0（或商业）", "P2", "未实测", "备选（许可风险）", "渲染/转换；分发前评估"),
    "PaddleOCR": ("Apache-2.0", "P2", "未实测", "待验证", "中文 OCR；Phase 2 按需"),
    "MinerU": ("未核实（NOASSERTION）", "P2", "未实测", "待验证", "扫描 PDF 解析；先核实许可与本地模式"),
    "Docling": ("MIT", "P2", "未实测", "待验证", "文档结构解析候选"),
    "playwright": ("Apache-2.0", "P2", "未实测", "备选", "仅用于渲染对照，不进入核心"),
    "Pydantic": ("MIT", "P1", "未实测", "备选", "可选严格模型校验；当前用 jsonschema"),
    "pytest": ("MIT", "P0", "PoC实测", "采用", "156 项测试"),
    "antvis/Infographic": ("MIT", "P1", "PoC部分通过", "条件采用（可选）", "13 DSL/10 模板/12类；原生 foreignObject 与远程字体不兼容 Typst，需后处理"),
    "Tesseract OCR": ("Apache-2.0", "P1", "PoC实测（可选）", "采用（可选）", "chi_sim+eng；扫描 PDF/图片 OCR 已测试，结果需人工复核"),
    "Poppler": ("GPL-2.0", "P1", "PoC实测（pdftoppm）", "采用（外部工具）", "扫描 PDF 页面渲染；外部进程调用，注意 GPL 分发义务"),
    "pdftoppm": ("GPL-2.0", "P1", "PoC实测（可选）", "采用（外部工具）", "Poppler PDF 渲染工具"),
    "lyw405/infographic-cli": ("未核实", "P2", "未核实", "待评估", "本地 CLI 参考"),
    "TyCoding/langchat-slides": ("未核实", "P2", "未核实", "仅参考", "信息图与幻灯片组合参考"),
    "HellowVirgil/dsh-antv-infographic": ("未核实", "P2", "未核实", "仅参考", "Harness 信息图预览参考"),
    "fxss5201/slidev-addon-infographic": ("未核实", "P2", "未核实", "仅参考", "Slidev 集成参考"),
}


P1_NAMES = {
    "LaTeX", "Pandoc", "Quarto", "python-docx", "docxtpl", "LibreOffice CLI",
    "PptxGenJS", "python-pptx", "Slidev", "Marp", "LibreOffice Impress",
    "XlsxWriter", "Pandas", "Polars", "MPXJ", "NetworkX", "ProjectLibre", "GanttProject",
    "ezdxf", "LibreCAD", "FreeCAD", "Mermaid", "D2", "Graphviz", "PlantUML",
    "Structurizr DSL", "draw.io / diagrams.net", "draw.io CLI", "BPMN.js", "ELK / ELK.js", "Dagre",
    "SVG.js", "svgwrite", "Inkscape CLI", "CairoSVG", "resvg", "Rough.js", "Excalidraw",
    "Vega", "Vega-Lite", "Altair", "Plotly", "Apache ECharts", "Matplotlib", "Bokeh",
    "D3.js", "Observable Plot", "Chart.js", "Pikepdf", "pikepdf", "pdfplumber",
    "pypdfium2", "Poppler", "QPDF", "qpdf", "ReportLab", "Apache PDFBox", "Marker",
    "OCRmyPDF", "Tesseract OCR", "Pillow", "OpenCV", "ImageMagick", "libvips",
    "IfcOpenShell", "Blender Python API", "CadQuery", "build123d", "GeoPandas",
    "Pydantic", "Zod", "Ajv", "Open XML SDK", "Playwright", "LibreOffice Headless",
    "Open XML SDK Validator", "veraPDF", "Hypothesis",
}


def build_entries() -> list[dict]:
    entries: list[dict] = []
    seen: dict[str, dict] = {}

    def add(name: str, category: str, kind: str = "open", url: str = "") -> None:
        key = name.strip()
        if key in seen:
            if category not in seen[key]["categories"]:
                seen[key]["categories"].append(category)
            return
        if key in KNOWN:
            lic, priority, status, decision, note = KNOWN[key]
        else:
            priority = "P1" if key in P1_NAMES else ("P2" if kind in ("commercial",) else "P2")
            note = ""
            if kind == "standard":
                lic, status, decision = "规范", "规范（非软件包）", "纳入设计"
            elif kind == "algorithm":
                lic, status, decision = "算法", "算法（非软件包）", "纳入设计"
            elif kind == "commercial":
                lic, status, decision = "商业授权（未核实）", "未核实", "按需评估"
            else:
                lic, status, decision = "未核实", "未核实", "待评估"
        item = {
            "name": key,
            "categories": [category],
            "kind": kind,
            "url": url,
            "license": lic,
            "priority": priority,
            "status": status,
            "decision": decision,
            "note": note,
        }
        seen[key] = item
        entries.append(item)

    doc = "文档生成与排版"
    for n in ["Typst", "Typst CeTZ", "LaTeX", "Pandoc", "Quarto", "python-docx", "docxtpl", "docx.js", "ReportLab", "LibreOffice CLI", "HTML + CSS", "playwright"]:
        add(n, doc)
    slides = "幻灯片生成与编辑"
    for n in ["PptxGenJS", "python-pptx", "Slidev", "Marp", "LibreOffice Impress", "SeaSlides", "Touying"]:
        add(n, slides)
    sheet = "电子表格与数据处理"
    for n in ["openpyxl", "XlsxWriter", "ExcelJS", "SheetJS", "Pandas", "Polars", "DuckDB", "LibreOffice Calc"]:
        add(n, sheet)
    sched = "工程进度与资源优化"
    for n in ["MPXJ", "OR-Tools", "Pyomo", "PySchedule", "NetworkX", "Microsoft Project COM/VBA API", "Aspose.Tasks", "ProjectLibre", "GanttProject", "Primavera P6", "CPM", "PERT", "RCPSP"]:
        add(n, sched, "commercial" if n in ("Microsoft Project COM/VBA API", "Aspose.Tasks", "Primavera P6") else "algorithm" if n in ("CPM", "PERT", "RCPSP") else "open")
    cad = "工程图纸"
    for n in ["ezdxf", "ODA File Converter", "ODA Drawings SDK", "GNU LibreDWG", "LibreCAD", "FreeCAD", "AutoCAD .NET API", "AutoCAD ObjectARX", "AutoCAD AutoLISP", "AutoCAD COM/ActiveX API", "Aspose.CAD"]:
        add(n, cad, "commercial" if n.startswith(("ODA", "AutoCAD", "Aspose")) else "open")
    flow = "流程、组织与网络图"
    for n in ["Mermaid", "D2", "Graphviz", "PlantUML", "Structurizr DSL", "draw.io / diagrams.net", "draw.io CLI", "BPMN.js", "ELK / ELK.js", "Dagre", "TikZ", "Aspose.Diagram", "Fletcher"]:
        add(n, flow, "commercial" if n == "Aspose.Diagram" else "open")
    vec = "矢量图与工程插图"
    for n in ["SVG", "SVG.js", "svgwrite", "Inkscape CLI", "CairoSVG", "resvg", "Typst CeTZ", "TikZ / PGF", "Rough.js", "Excalidraw", "tldraw", "Skia"]:
        add(n, vec, "standard" if n == "SVG" else "open")
    viz = "数据可视化"
    for n in ["Vega", "Vega-Lite", "Altair", "Plotly", "Apache ECharts", "Matplotlib", "Bokeh", "D3.js", "Observable Plot", "Chart.js", "PGFPlots", "Lilaq", "Timeliney"]:
        add(n, viz)
    pdf = "PDF 读取、解析、生成、编辑及审查"
    for n in ["Typst", "PyMuPDF", "pikepdf", "pypdf", "pdfplumber", "PDF.js", "PDFium", "pypdfium2", "Poppler", "QPDF", "Ghostscript", "ReportLab", "Apache PDFBox", "Docling", "MinerU", "Marker", "OCRmyPDF", "PaddleOCR", "Tesseract OCR", "veraPDF"]:
        add(n, pdf)
    img = "图片处理及转换"
    for n in ["Pillow", "OpenCV", "ImageMagick", "Sharp", "libvips", "Inkscape CLI", "CairoSVG", "resvg", "FFmpeg"]:
        add(n, img)
    bim = "BIM、建筑模型及工程量提取"
    for n in ["IfcOpenShell", "Bonsai BIM", "Blender Python API", "FreeCAD Python API", "CadQuery", "build123d", "OpenSCAD", "OpenCascade", "pythonOCC", "Shapely", "GeoPandas", "QGIS Python API"]:
        add(n, bim)
    fmt = "文件格式与数据校验"
    for n in ["Markdown", "JSON", "JSON Schema", "YAML", "CSV", "XML", "OOXML", "ODF", "MSPDI XML", "XER", "DXF", "DWG", "SVG", "PDF/A", "IFC", "STEP", "OpenAPI", "Pydantic", "Zod", "Ajv", "Open XML SDK"]:
        add(n, fmt, "standard" if n in ("Markdown", "JSON", "YAML", "CSV", "XML", "OOXML", "ODF", "MSPDI XML", "XER", "DXF", "DWG", "SVG", "PDF/A", "IFC", "STEP", "OpenAPI") else "open")
    info = "声明式信息图（v4.1）"
    for n in ["antvis/Infographic", "AntV 官方 Skills", "AntV 官方文档/模板画廊", "lyw405/infographic-cli", "TyCoding/langchat-slides", "HellowVirgil/dsh-antv-infographic", "fxss5201/slidev-addon-infographic"]:
        add(n, info)
    auto = "自动化与质量验证"
    for n in ["Playwright", "LibreOffice Headless", "Open XML SDK Validator", "veraPDF", "pytest", "Vitest", "Hypothesis", "Git"]:
        add(n, auto)

    # 2.9 商业宿主软件与 API
    commercial_groups = {
        "SketchUp": ["SketchUp Ruby API", "SketchUp C API", "SketchUp Desktop SDK", "LayOut Ruby API", "LayOut C API", "SketchUp Importer/Exporter SDK"],
        "3ds Max": ["3ds Max SDK", "3ds Max Python API", "pymxs", "MAXScript", "3ds Max Batch", "Autodesk FBX SDK"],
        "Navisworks": ["Navisworks .NET API", "Navisworks COM API", "Navisworks Automation API", "Navisworks NWCreate API", "Navisworks SDK", "Navisworks Exporter", "ODA BimNv SDK", "NwcIO"],
        "Revit": ["Revit .NET API", "Revit Family API", "Revit SDK", "pyRevit", "RevitPythonShell", "Revit Batch Processor", "RevitLookup", "Dynamo", "DynamoRevit", "Rhino.Inside.Revit", "Autodesk APS Automation API", "Autodesk APS Model Derivative API", "ODA BimRv SDK"],
    }
    for host, tools in commercial_groups.items():
        for n in tools:
            add(n, f"三维建模与协同（{host}）", "commercial", "https://github.com/IOExtend/NwcIO" if n == "NwcIO" else "")
    for n in ["Blender Python API", "Blender CLI", "RhinoCommon", "Rhino3dm", "Grasshopper", "Archicad C++ API", "Archicad Python API", "Tekla Open API", "FreeCAD Python API", "SolidWorks API", "Civil 3D .NET API", "MicroStation SDK", "CATIA CAA", "CATIA Automation API", "Unreal Engine Python API"]:
        add(n, "三维建模与协同（其他专业软件）", "commercial" if n not in ("Blender Python API", "Blender CLI", "Rhino3dm", "FreeCAD Python API") else "open")
    open3d = "开放建模与几何处理"
    for n in ["IfcOpenShell", "Bonsai BIM", "OpenCASCADE", "pythonOCC", "build123d", "CadQuery", "OpenSCAD", "Assimp", "trimesh", "Open3D", "CGAL", "COMPAS", "Shapely", "Gmsh", "VTK", "PyVista", "OpenUSD", "Three.js", "Babylon.js", "web-ifc", "That Open Engine", "xeokit SDK", "glTF Transform", "glTF Validator"]:
        add(n, open3d)
    return entries


FORMATS = [
    # (format, category, priority, note)
    ("PDF", "输出/交付", "P0", "Typst 直接编译；pypdf 结构检查"),
    ("SVG", "输出/交付", "P0", "工程矢量图；PoC 已嵌入 PDF"),
    ("XLSX", "输出/交付", "P0", "清单、矩阵、资源计划；未实现"),
    ("CSV", "输出/交付", "P0", "数据交换；未实现"),
    ("DOCX", "输出/交付", "P1", "原生可编辑；Phase 11"),
    ("PPTX", "输出/交付", "P1", "原生可编辑；Phase 11"),
    ("DXF", "输出/交付", "P1", "可编辑图纸；Phase 11"),
    ("MSPDI XML", "输出/交付", "P1", "进度交换；Phase 11"),
    ("XER", "输出/交付", "P1", "Primavera 交换；Phase 11"),
    ("MPP", "输出/交付", "P2", "需 Microsoft Project 与授权"),
    ("DWG", "输出/交付", "P2", "需 CAD/ODA 授权"),
    ("ODF", "输出/交付", "扩展", "按需评估"),
    ("HTML", "输出/交付", "扩展", "仅预览/交换"),
    ("IFC", "模型/协同", "扩展", "开放 BIM；Phase 13 可选"),
    ("STEP", "模型/协同", "扩展", "精确几何交换"),
    ("RVT", "模型/协同", "P2", "Revit 原生；商业授权"),
    ("RFA", "模型/协同", "P2", "Revit 族"),
    ("RTE", "模型/协同", "P2", "Revit 模板"),
    ("RFT", "模型/协同", "P2", "Revit 族模板"),
    ("SKP", "模型/协同", "P2", "SketchUp"),
    ("LAYOUT", "模型/协同", "P2", "SketchUp LayOut"),
    ("MAX", "模型/协同", "P2", "3ds Max"),
    ("3DS", "模型/协同", "P2", "3ds Max 旧格式"),
    ("PRJ", "模型/协同", "扩展", "歧义扩展名，需核对来源"),
    ("BLEND", "模型/协同", "扩展", "Blender"),
    ("3DM", "模型/协同", "P2", "Rhino"),
    ("PLN", "模型/协同", "P2", "Archicad"),
    ("PLA", "模型/协同", "P2", "Archicad"),
    ("GSM", "模型/协同", "P2", "Archicad 对象"),
    ("FCStd", "模型/协同", "扩展", "FreeCAD"),
    ("NWD", "模型/协同", "P2", "Navisworks"),
    ("NWF", "模型/协同", "P2", "Navisworks"),
    ("NWC", "模型/协同", "P2", "Navisworks 缓存"),
    ("NWL", "模型/协同", "P2", "Navisworks"),
    ("IFCXML", "模型/协同", "扩展", "IFC XML"),
    ("IFCZIP", "模型/协同", "扩展", "IFC 压缩"),
    ("BCF", "模型/协同", "扩展", "问题交换"),
    ("BCFZIP", "模型/协同", "扩展", "问题交换压缩"),
    ("IDS", "模型/协同", "扩展", "信息要求"),
    ("DGN", "模型/协同", "P2", "MicroStation"),
    ("PRP", "模型/协同", "P2", "P6/Project 相关，需核实"),
    ("PRW", "模型/协同", "P2", "同上"),
    ("DWF", "模型/协同", "P2", "Autodesk 发布格式"),
    ("DWFX", "模型/协同", "P2", "Autodesk 发布格式"),
    ("W2D", "模型/协同", "P2", "DWF 组件"),
    ("IPT", "模型/协同", "扩展", "Inventor 零件"),
    ("IAM", "模型/协同", "扩展", "Inventor 装配"),
    ("IPJ", "模型/协同", "扩展", "Inventor 项目"),
    ("SLDPRT", "模型/协同", "扩展", "SolidWorks 零件"),
    ("SLDASM", "模型/协同", "扩展", "SolidWorks 装配"),
    ("SLDDRW", "模型/协同", "扩展", "SolidWorks 工程图"),
    ("CATPart", "模型/协同", "扩展", "CATIA 零件"),
    ("CATProduct", "模型/协同", "扩展", "CATIA 产品"),
    ("CGR", "模型/协同", "扩展", "CATIA 可视化"),
    ("MODEL", "模型/协同", "扩展", "CATIA 相关，需核实"),
    ("SESSION", "模型/协同", "扩展", "CATIA 会话"),
    ("EXP", "模型/协同", "扩展", "CATIA 导出"),
    ("DLV3", "模型/协同", "扩展", "CATIA 3DXML 相关"),
    ("3DXML", "模型/协同", "扩展", "CATIA 交换"),
    ("PRT", "模型/协同", "扩展", "Creo/NX 等歧义格式"),
    ("ASM", "模型/协同", "扩展", "Creo/NX 等歧义格式"),
    ("STP", "模型/协同", "扩展", "STEP 扩展名"),
    ("STPZ", "模型/协同", "扩展", "STEP 压缩"),
    ("STE", "模型/协同", "扩展", "STEP 变体"),
    ("IGS", "模型/协同", "扩展", "IGES 扩展名"),
    ("IGES", "模型/协同", "扩展", "IGES"),
    ("IGE", "模型/协同", "扩展", "IGES 扩展名"),
    ("SAT", "模型/协同", "扩展", "ACIS"),
    ("SAB", "模型/协同", "扩展", "ACIS 二进制"),
    ("SMT", "模型/协同", "扩展", "ACIS/其他，需核实"),
    ("SMB", "模型/协同", "扩展", "ACIS/其他，需核实"),
    ("X_T", "模型/协同", "扩展", "Parasolid 文本"),
    ("X_B", "模型/协同", "扩展", "Parasolid 二进制"),
    ("XMT_TXT", "模型/协同", "扩展", "Parasolid 变体"),
    ("JT", "模型/协同", "扩展", "Siemens 可视化"),
    ("FBX", "模型/协同", "P2", "Autodesk FBX"),
    ("OBJ", "模型/协同", "扩展", "通用网格"),
    ("STL", "模型/协同", "扩展", "三角网格"),
    ("STLA", "模型/协同", "扩展", "STL 文本"),
    ("STLB", "模型/协同", "扩展", "STL 二进制"),
    ("PLY", "模型/协同", "扩展", "点云/网格"),
    ("GLTF", "模型/协同", "扩展", "开放 3D"),
    ("GLB", "模型/协同", "扩展", "glTF 二进制"),
    ("USD", "模型/协同", "扩展", "OpenUSD"),
    ("USDA", "模型/协同", "扩展", "USD 文本"),
    ("USDC", "模型/协同", "扩展", "USD 二进制"),
    ("USDZ", "模型/协同", "扩展", "USD 压缩"),
    ("3MF", "模型/协同", "扩展", "3D 制造格式"),
    ("RVM", "模型/协同", "扩展", "AVEVA"),
    ("VUE", "模型/协同", "扩展", "按需核实"),
    ("DRI", "模型/协同", "扩展", "按需核实"),
    ("G", "模型/协同", "扩展", "歧义扩展名"),
    ("NEU", "模型/协同", "扩展", "按需核实"),
    ("RCS", "点云", "扩展", "Autodesk ReCap"),
    ("RCP", "点云", "扩展", "Autodesk ReCap 项目"),
    ("PTS", "点云", "扩展", "点云文本"),
    ("PTX", "点云", "扩展", "点云文本"),
    ("ASC", "点云", "扩展", "点云文本"),
    ("TXT", "点云", "扩展", "点云文本（歧义）"),
    ("LAS", "点云", "扩展", "LiDAR"),
    ("LAZ", "点云", "扩展", "LiDAR 压缩"),
    ("E57", "点云", "扩展", "点云交换"),
    ("PCD", "点云", "扩展", "PCL 点云"),
]


def build_format_matrix() -> list[dict]:
    rows = []
    verified = {
        "PDF": {"read": "已验证（pypdf 文本层；可选 Tesseract OCR）", "create": "已验证（Typst）", "validate": "部分支持（结构/页数）"},
        "SVG": {"create": "PoC（手写/AntV 后处理，部分模板）", "render": "PoC（Typst 嵌入）"},
        "JSON": {"read": "已验证", "create": "已验证", "validate": "已验证（jsonschema）"},
        "DOCX": {"read": "已验证（基础文本/表格）"},
        "PPTX": {"read": "已验证（基础文本）"},
        "XLSX": {"read": "已验证（基础工作表/单元格）"},
        "DXF": {"read": "已验证（实体/图层摘要）"},
        "TXT": {"read": "已验证（纯文本）"},
        "Markdown": {"read": "已验证（纯文本）"},
        "CSV": {"read": "已验证（按文本读取，未结构化对账）"},
    }
    for fmt, category, priority, note in FORMATS:
        row = {
            "format": fmt,
            "category": category,
            "priority": priority,
            "read": "未验证",
            "create": "未验证",
            "edit": "未验证",
            "convert": "未验证",
            "render": "未验证",
            "validate": "未验证",
            "model_ops": "不适用",
            "license_platform": "未核实",
            "note": note,
        }
        row.update(verified.get(fmt, {}))
        if category in ("模型/协同", "点云"):
            row["model_ops"] = "save/reopen/properties/attributes/geometry/dependency/roundtrip 均未验证"
            row["license_platform"] = "未核实（商业或标准，需逐项核查）"
        rows.append(row)
    return rows


def write_markdown(entries: list[dict], formats: list[dict]) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lines = [
        "# 全量工具候选清单（v4.0/v4.1 Phase 0）",
        "",
        f"- 生成时间（UTC）：{now}",
        "- 范围：任务书 §2.7 全部工具/标准/算法 + §2.9 建筑空间建模与模型协同候选 + §19.1/§19.2 格式。",
        "- 方法：只做登记与初步分类，不安装、不执行；未核实项明确标注，不作为依赖白名单。",
        "- 优先级：P0 核心、P1 可选输出、P2 商业/平台或扩展、扩展=按需评估。",
        "",
        "## 汇总",
        "",
    ]
    counts: dict[str, int] = {}
    for e in entries:
        counts[e["priority"]] = counts.get(e["priority"], 0) + 1
    for k in sorted(counts):
        lines.append(f"- {k}: {counts[k]}")
    lines.append("")
    categories = sorted({c for e in entries for c in e["categories"]})
    for cat in categories:
        lines.append(f"## {cat}")
        lines.append("")
        lines.append("| 工具/候选 | 类型 | 优先级 | 许可证 | 状态 | 结论 | 说明 |")
        lines.append("|---|---|---|---|---|---|---|")
        for e in entries:
            if cat not in e["categories"]:
                continue
            note = e["note"].replace("|", "/")
            lines.append(
                f"| {e['name']} | {e['kind']} | {e['priority']} | {e['license']} | "
                f"{e['status']} | {e['decision']} | {note} |"
            )
        lines.append("")
    lines.extend(
        [
            "## 格式能力矩阵见 `format-capability-matrix.md`",
            "",
            "未验证格式不得写入用户文档为“已支持”；格式能力按 read/create/edit/convert/render/validate 六类分别记录。",
        ]
    )
    (OUT / "tool-inventory.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_format_markdown(rows: list[dict]) -> None:
    lines = [
        "# 格式能力矩阵（v4.0/v4.1 Phase 0）",
        "",
        "- 状态图例：已验证 / 部分支持 / PoC / 未验证 / 不支持 / 授权或环境阻塞。",
        "- 六类能力：read、create、edit、convert、render、validate；模型格式另记 save、reopen、属性、属性保留、几何精度、依赖完整性、语义往返。",
        "- 当前仅 PDF/SVG/JSON 有 PoC 或实测；其余格式未实现，**不得对外宣称支持**。",
        "",
        "| 格式 | 类别 | 优先级 | read | create | edit | convert | render | validate | 模型操作 | 许可/平台 | 说明 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['format']} | {r['category']} | {r['priority']} | {r['read']} | {r['create']} | "
            f"{r['edit']} | {r['convert']} | {r['render']} | {r['validate']} | {r['model_ops']} | "
            f"{r['license_platform']} | {r['note']} |"
        )
    lines.extend(
        [
            "",
            "## 未验证的声明边界",
            "",
            "- 未实现 `read` 的格式不能用于招标资料解析。",
            "- 未实现 `create/edit` 的格式不能作为可编辑交付物。",
            "- 仅转换得到的文件不等于原生读写；如需原生 MPP/DWG，必须单独验证并登记授权、平台与版本。",
            "- 三维格式的能力仅在 Phase 13/14 实际启用并验证后进入发布清单。",
        ]
    )
    (OUT / "format-capability-matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    entries = build_entries()
    formats = build_format_matrix()
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "docs/requirements/tenderblueprint-taskbook.md §2.7/§2.9/§19.1/§19.2",
        "method": "登记与分类；未安装、未执行候选工具；未核实项明确标注。",
        "tool_count": len(entries),
        "format_count": len(formats),
        "entries": entries,
        "formats": formats,
    }
    (OUT / "tool-inventory.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (OUT / "format-capability-matrix.json").write_text(
        json.dumps(formats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_markdown(entries, formats)
    write_format_markdown(formats)
    print(f"tools: {len(entries)}, formats: {len(formats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
