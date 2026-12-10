"""可选工程文件与模型格式适配（Phase 11+）。

当前仅实现 MSPDI XML 最小交换切片（见 mspdi 模块与 ADR-0027）：
只支持 FS/SS/FF/SF 与整数工作日，Start/Finish 日期等字段显式拒绝。
不得据此宣称支持 .mpp、XER、DWG、IFC 等商业格式。
"""
