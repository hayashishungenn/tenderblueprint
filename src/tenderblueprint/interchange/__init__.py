"""可选工程文件与模型格式适配（Phase 11+）。

MSPDI XML 最小交换切片（mspdi 模块与 ADR-0027）与 XER 最小切片
（xer 模块与 ADR-0038）：只支持 FS/SS/FF/SF 与整数工作日，
Start/Finish 日期等字段显式拒绝。

原生可编辑输出（ADR-0049）：docx_native（python-docx）、
pptx_native（python-pptx）、dxf_native（ezdxf）直接复用 MIT 库
生成可编辑文件并读回对账；目标软件打开验证 pending，
不得据此宣称与 Word/PowerPoint/AutoCAD/MS Project/P6 互通已验证。
"""
