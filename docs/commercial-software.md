# 商业软件适配说明（Phase 15）

商业宿主（Autodesk Revit、SketchUp、3ds Max、Autodesk Navisworks 等）是宿主内 API：没有独立 Python 库能直接读写 RVT/SKP/MAX/NWD。TenderBlueprint 在本阶段只做两件诚实的事：探针（只读探测本机是否装有宿主）与开放格式导出（PLY/XYZ，并标注生成方）。原生格式写入、宿主内自动化、许可证验证全部登记为阻塞，不假装支持（ADR-0052、ADR-0007、ADR-0008）。

## 探针契约

```python
from tenderblueprint.interchange.commercial_adapters import probe_host, probe_all_hosts

probe_host("revit")          # 亦可别名：3dsmax / 3DS Max / SketchUp / Navisworks
probe_all_hosts()            # revit, sketchup, 3ds_max, navisworks 四个
# -> {"status": ..., "host_version": ..., "evidence": [...], "checked_at": ...}
```

状态语义（探针只读，不启动宿主、不联网、不验授权，因此永不写 `available`）：

| 状态 | 含义 |
|---|---|
| `not_installed` | 默认安装根（Program Files，有限深度）与注册表产品根均无证据 |
| `installed_unverified` | 找到安装证据（目录/可执行文件/注册表根），但许可证与版本兼容性未核实 |
| `version_mismatch` | 调用方给出期望版本且与探测版本线索不一致 |
| `license_unverified` | 状态枚举保留项；探针当前以 `license_status=unverified` 字段标注，不单独以此作主状态 |
| `available` | 本模块从不写出（须宿主内 API 实际验证后另行登记） |
| `not_implemented` | 未知宿主名，超出本适配器支持域 |

版本线索来自安装目录名/注册表键名中的数字（如 `Revit 2025` → `2025`），仅作证据记录，不等同于宿主对插件/API 的兼容承诺。

本机实测（2026-12-13，默认探测路径）：revit、sketchup、3ds_max、navisworks 四者均为 `not_installed` 且证据为空。该结论只对这台机器与默认搜索范围成立；CI 或其他机器须各自运行探针取得当次证据。

## 开放格式导出

```python
from tenderblueprint.interchange.commercial_adapters import export_open_format

report = export_open_format(points, "out/cloud.ply")
# {"generated_by": "TenderBlueprint", "is_native_source_format": False,
#  "native_compatibility_claimed": False, "host_required": False, ...}
```

| 申请格式 | 结果 |
|---|---|
| `.ply` / `.xyz` | Open3D 写出（需 pointcloud extra），报告标注 TenderBlueprint 生成、非原生格式 |
| `.rvt` / `.skp` / `.max` / `.nwd` / `.dwg` | `native_format_not_supported`，不落盘、不改扩展名冒充 |
| `.ifc` / `.glb` / `.gltf` / `.step` | `not_implemented`（IFC 需 Phase 13 模型管线，GLB 需网格化），不生成空文件冒充 |
| 扩展名与请求 format 不一致 | `unsupported_format`，不落盘 |

把开放格式文件改名交到商业软件里打开 ≠ 原生兼容；任何对外交付须保留报告中的生成方标注与本页界限说明。

## Navisworks

`navisworks_plugin_contract()` 只维护契约：按 Navisworks 大版本在 .NET 环境自编译插件 → 宿主内执行碰撞测试 → 仅导出结果表回 TenderBlueprint 对账 → 失败整体回滚（不写半成品 NWD）。Python 层不生成、不伪造插件二进制，状态恒为 `not_implemented`，直至在授权宿主环境完成真实验证。

## 明确不做（未实现/阻塞清单）

- 不打包、不分发任何商业软件本体；不购买/绕过许可证；不上传项目资料到外部服务。
- pyRevit（GPL-3.0）仅可在宿主内外部使用，不打包、不复制其代码；其存在不构成 Revit 原生支持证据。
- CloudCompare（GPL）如作 oracle/cross-check 也只外部运行，不打包进本项目。
- Revit/SketchUp/3ds Max 的宿主内脚本（Dynamo/Ruby/MaxScript/.NET）未实现；接入须以目标宿主版本、授权与合法样例单独验收并登记。
- AutoCAD/DWG、MS Project/P6 原生互通沿用既有阶段结论（Phase 11/12），本页不扩大宣称。

## 后续启用条件

取得合法授权的宿主安装环境与脱敏样例后，按宿主逐个补：探针证据（真实安装根/注册表/版本）→ 宿主内最小脚本往返（读属性/写开放格式/结果对账）→ 能力矩阵登记（read/create/edit/convert 分开）。在此之前，探针继续返回 `not_installed`/`installed_unverified`，核心流程不受影响（ADR-0008 第 1 条）。
