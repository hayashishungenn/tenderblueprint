"""可选工程文件与模型格式适配（Phase 11+）。

- MSPDI XML 最小交换切片（见 mspdi 模块与 ADR-0027）：只支持 FS/SS/FF/SF
  与整数工作日，Start/Finish 日期等字段显式拒绝；
- XER 最小交换切片（见 xer 模块与 ADR-0038）；
- 原生可编辑输出（ADR-0049）：docx_native（python-docx）、
  pptx_native（python-pptx）、dxf_native（ezdxf）直接复用 MIT 库
  生成可编辑文件并读回对账；目标软件打开验证 pending，
  不得据此宣称与 Word/PowerPoint/AutoCAD/MS Project/P6 互通已验证；
- MPP 只读适配（见 mpp_adapter 模块与 ADR-0050，可选 extra ``mpp``）：
  MPXJ/JPype 或外部 worker 读取，归一化 IR；写回恒 ``not_implemented``；
- DWG->DXF 转换适配（见 dwg_adapter 模块与 ADR-0050）：子进程调用用户自备
  工具（LibreDWG/ODA），审计输出 DXF 后返回摘要；写回恒 ``not_implemented``。

本包不得据此宣称原生支持 .mpp/DWG 可编辑读写、MS Project/P6/AutoCAD
打开验证或 IFC 等商业格式；未验证能力一律显式报错或标记 pending。
"""
