# 商业封闭格式适配说明：MPP（只读）与 DWG -> DXF 转换

- 状态：适配层已实现（假工具合成验证 L1 级）；真实工具、真实样本与
  目标软件打开验证均未完成（L2/L3 未达到，字段固定 `null` / `pending`）
- 决策：[ADR-0050](adr/0050-commercial-format-adapters.md)
- 适用模块：`tenderblueprint.interchange.mpp_adapter`、
  `tenderblueprint.interchange.dwg_adapter`（Python API，无新增 CLI）

> 重要边界：本适配层“参考”现成开源/商业工具完成读取或转换，
> **不等于原生兼容，不得宣称可编辑读写 MPP/DWG**，不得宣称已用
> MS Project、Primavera P6 或 AutoCAD 打开验证。未实现的能力恒以
> 稳定失败码显式报错，不静默降级。

## 能力矩阵

| 能力 | 状态 | 路线 | 阻塞/未验证点 |
|---|---|---|---|
| MPP 读取（归一化 IR） | L1 已验（假工具） | MPXJ+JPype（进程内）或外部 Java worker（子进程） | 真实 JPype 读取与真实 `.mpp` 样本未跑（L2）；MS Project 打开验证 `null`/`pending`（L3） |
| MPP 写回 | L0 阻塞（恒 `not_implemented`） | 无（MPXJ 不支持写 MPP） | 需 Aspose.Tasks 商业授权 + 真实样本往返验证 |
| DWG -> DXF 转换 + IR 摘要 | L1 已验（假工具） | LibreDWG `dwg2dxf`（GPL）或 ODAFileConverter（商业）子进程 | 真实工具转换未跑（L2，本机未安装）；AutoCAD 打开验证 `null`/`pending`（L3） |
| DWG 写回 | L0 阻塞（恒 `not_implemented`） | 无验证路线 | 备选 ACadSharp（≤R2018）/ ODA 均需授权与真实往返验证 |
| DWG 精确计量 | 不支持 | — | 转换摘要强制 `measurement_allowed=false`，无标定不计量 |

验证等级口径见 ADR-0050 第 7 节（L0 阻塞 / L1 假工具已验 /
L2 真实工具已验 / L3 目标软件已验）。

## 依赖与许可证

| 组件 | 用途 | 许可证 | 获取方式 |
|---|---|---|---|
| MPXJ 16.12.0（PyPI `mpxj`，自带 jar） | 读取 MPP（JPype 路径调用其 `UniversalProjectReader`） | LGPL-2.0-or-later | 可选 extra `mpp`，不进默认依赖 |
| JPype1 1.8.1 | Python↔JVM 桥接 | Apache-2.0 | 可选 extra `mpp` |
| JRE/JDK（本机实测 Temurin 21） | 运行 MPXJ jar / Java worker | 厂商许可（使用者自备） | 系统已装的 Java；无 Java 时 JPype 路径不可用（worker 路径同理需 `java`） |
| LibreDWG `dwg2dxf` 0.15 | DWG 转 DXF | GPL-3.0+ | 用户自备可执行文件；本项目不捆绑、不自动下载、仅子进程调用 |
| ODAFileConverter | DWG 转 DXF（备选） | 商业授权，禁再分发 | 用户自备并自证授权；未确认授权时适配层阻塞 |
| ezdxf（既有可选依赖） | 输出 DXF 解析/审计/摘要 | MIT | extra `ingest` / `dev` / `--all-extras` |

安全隔离要点：GPL/商业工具只以子进程边界调用（或 JPype classpath
加载用户指定的 jar），既不把 GPL 代码链接进本项目分发物，
也不随本项目分发任何第三方二进制。使用者对所用工具的许可证合规
（尤其 GPL 再分发与 ODA 禁再分发条款）自行负责。

## 安装

```powershell
# MPP 只读（JPype 路径）：仅可选 extra，默认依赖不变
uv sync --extra mpp

# DWG 转换的 DXF 校验后端（已常在 --extra dev/ingest 中）
uv sync --extra ingest

# DWG 转换工具（二选一，用户自备，本项目不提供下载）
# - LibreDWG dwg2dxf：自行安装 LibreDWG 0.15 后加入 PATH，或在调用时传 tool_path
# - ODAFileConverter：自行取得 ODA 授权后加入 PATH，或传 tool_path 并确认授权
```

无商业软件、账户、许可证与 GPU 的基础环境可正常执行核心流程；
未装可选件时调用适配层会得到显式失败码（见下表），不影响其他模块。

## MPP 读取调用

```python
from tenderblueprint.interchange.mpp_adapter import read_mpp, write_mpp

# 路径一（默认）：MPXJ + JPype 进程内读取（需 --extra mpp 与 JRE/JDK）。
# timeout_s 在此路径无法强制中断（仅记录于 provenance），需超时隔离请用 worker。
ir = read_mpp("plan.mpp")  # tool="mpxj"；tool_path 若给出须为 MPXJ jar 路径

# 路径二：外部 Java worker 子进程（用户自备；支持 timeout_s 强制超时）。
# tool_path 可为可执行文件、.jar（自动经 java -jar）或 .py（自动经当前解释器）。
ir = read_mpp("plan.mpp", tool="worker", tool_path="path/to/mpxj-worker.jar",
              timeout_s=120.0)
```

返回 IR（全部 JSON 安全）：

- `project`：`{name, start_date, file_version}`；
- `tasks[]`：`{id, name, duration_hours, duration_days_8h, start, finish,
  milestone, calendar_id, calendar_name, predecessors[], 
  resource_assignment_ids[], extra_fields[]}`；
  其中 `predecessors[] = {id, type(FS/SS/FF/SF 或原始枚举名), lag_hours,
  lag_days_8h}`；`*_days_8h` 为按 8 小时工作日的显式派生值；
- `resources[]`：`{id, name, type}`；
- `assignments[]`：`{id, task_id, resource_id, units}`（原始 `id` 缺失时
  按序生成 `mpp-<n>`，与 MSPDI/XER 切片的重生成惯例一致）；
- `calendars[]`：`{id, name}`；
- `links[]`：由全部前置关系展平的 `{task_id, predecessor_id, type,
  lag_hours, lag_days_8h}`；
- `provenance`：`{tool, tool_path, input_sha256, input_size_bytes,
  elapsed_s, exit_code, timeout_s, jpype_version/mpxj_version/mpxj_jar
  （JPype 路径）或 worker_elapsed_s（worker 路径）}`；
- `target_software_validation`：恒为
  `{"ms_project_open_verified": null, "status": "pending"}`。

外部 worker 契约：以输入文件绝对路径为最后一个参数运行，
stdout 必须输出原始 payload 的 JSON（顶层对象，字段与上文 IR 的
同名键对应、允许 `duration_days`/`lag_days` 等价输入，
`predecessors[].type` 可为 FS/SS/FF/SF 或 MPXJ 枚举名如
`FINISH_START`）。worker 非零退出或输出非 JSON 一律 `parse_failed`。

### MPP 写回（恒阻塞）

```python
write_mpp(ir, "out.mpp")  # 恒抛 MppAdapterError(code="not_implemented")
```

原因：MPXJ 不支持写出 MPP；原生写回需要 Aspose.Tasks 商业授权。
错误 details 含 `required_license="Aspose.Tasks commercial license"` 与
替代方案（MSPDI XML / XER 最小切片），替代输出不得冒充 MPP 写回结果。

## DWG 转 DXF 调用

```python
from tenderblueprint.interchange.dwg_adapter import (
    convert_dwg_to_dxf, probe_tools, write_dwg,
)

probe_tools()  # -> {"dwg2dxf": 路径或 None, "odafileconverter": 路径或 None}

# 自动路线：优先 PATH 中的 dwg2dxf；仅有 ODA 时须先确认商业授权
summary = convert_dwg_to_dxf("plan.dwg", "output/dxf")

# 显式指定用户自备工具（LibreDWG 兼容的 -o 约定）
summary = convert_dwg_to_dxf("plan.dwg", "output/dxf",
                             tool_path="path/to/dwg2dxf", timeout_s=120.0)

# ODA 路线（商业授权）：必须显式确认，未确认在启动前阻塞
summary = convert_dwg_to_dxf("plan.dwg", "output/dxf", tool="oda",
                             tool_path="path/to/ODAFileConverter",
                             commercial_license_confirmed=True)
```

调用约定：LibreDWG 按 `dwg2dxf -o <out_dir>/<主名>.dxf <in.dwg>`；
ODAFileConverter 按 `<in_dir> <out_dir> "ACAD2018" "DXF"`。
显式 `tool_path` 且 `tool="oda"` 时同样先核授权再核路径。

返回摘要：`dxf_path`、`source_sha256`、`dxf_sha256`、`tool`（名称/种类/
版本尽力探测/路径/许可说明）、`dxfversion`、`units`（`$INSUNITS` 代码
与名称）、`extents`（头变量范围，哨兵值按缺失）、`layers`（图层名清单）、
`entity_count` 与 `entity_type_counts`（跨布局实体类型计数，块实例不
展开）、`scale`（恒 `unverified`）、`measurement_allowed=false`（恒定）、
`provenance`（退出码/耗时/超时）与
`target_software_validation={"auto_cad_open_verified": null, "status": "pending"}`。

写回恒阻塞：`write_dwg(...)` 恒抛 `not_implemented`（备选 ACadSharp
（MIT，.NET，仅 ≤R2018 读写可靠）与 ODA（商业、禁再分发）需授权与
真实往返验证后另行决策；ezdxf 只读写 DXF，不构成 DWG 写回能力）。

## 失败码总表

| 码 | MPP | DWG |
|---|---|---|
| `not_implemented` | 可选依赖 JPype1/mpxj 未安装；`write_mpp` 恒此码；未知 `tool` 参数 | `write_dwg` 恒此码 |
| `tool_missing` | worker 路径未给/不存在；MPXJ jar 路径不存在；worker 无法启动 | 未找到/指定的转换工具不存在；缺少 ezdxf 校验后端 |
| `blocked_no_license` | — | ODA 商业授权未显式确认（启动前阻塞） |
| `parse_failed` | 输入不可读；worker 非零退出/输出非 JSON；payload 结构无效 | — |
| `conversion_failed` | — | 子进程非零退出、未生成输出 DXF、输入不可读 |
| `dxf_invalid` | — | 输出 DXF 无法解析或 ezdxf 审计有错误 |
| `unsupported_version` | MPXJ 阅读器报告文件版本不受支持 | — |
| `timeout` | worker 超时（`timeout_s`） | 转换子进程超时 |

所有错误均为对应模块的异常类（`MppAdapterError` / `DwgAdapterError`，
继承 `RuntimeError`），携带稳定 `.code` 与 `.details`。

## 已验证与未验证项

已验证（L1，合成）：假 MPXJ 阅读器与假 worker 的 IR 归一化、
MPXJ 枚举名映射、provenance（哈希/退出码）、超时/非零退出/坏 JSON
失败码、JPype 依赖缺失码、MPP 写回恒阻塞；假 `dwg2dxf`/ODA 脚本
输出合成 DXF 的成功路径（子进程调用、ezdxf 审计、IR 摘要）、
输出无效、非零退出、超时、工具缺失与 ODA 授权阻塞。测试见
`tests/test_commercial_formats.py`（全部合成数据、无私有路径）。

未验证（不得声称已验）：

- 本机 JPype1+mpxj 对真实 `.mpp` 的读取（无合法 `example.mpp` 样本；
  取得 MPXJ 自带样本或设置 `TENDERBLUEPRINT_TEST_MPP_SAMPLE` 后，
  `test_mpp_real_sample_integration_if_legally_available` 才会执行）；
- 本机 LibreDWG `dwg2dxf` / ODAFileConverter 对真实 `.dwg` 的转换
  （本机未安装且无样本；设置 `TENDERBLUEPRINT_TEST_DWG_SAMPLE` 后
  `test_dwg_real_tool_integration_if_available` 才会执行，
  并在 skip 原因中记录探测到的工具路径）；
- MS Project / AutoCAD 打开与字段复核（两软件均未安装，
  相关字段固定 `null` / `pending`）；
- 高版本 DWG（>R2018）写回、MPP 原生写回（均需商业授权与往返验证）；
- DWG 转 DXF 的图层/实体无损保真（转换损失需真实样本逐项对账，
  本切片不作保真承诺）。

## 与既有切片的关系

- 进度交换优先用 MSPDI XML（ADR-0027）/ XER 最小切片（ADR-0038）；
  本适配只补充 MPP 只读结构与 DWG 转换入口，不改变既有切片口径，
  也不新增 CLI 命令；
- DXF 几何索引与标定边界见 `ingest/drawings.py` 与 ADR-0030，
  本适配转换出的 DXF 可再走该索引流程，但计量状态仍为未标定。
