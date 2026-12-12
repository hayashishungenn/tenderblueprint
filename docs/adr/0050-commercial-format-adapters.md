# ADR-0050：MPP/DWG 商业封闭格式适配层（可选子进程/JPype 隔离）

- 状态：已采纳（适配层已实现；真实工具与目标软件均未验证，见验证等级）
- 日期：2026-12-13
- 决策者：TenderBlueprint 开发

## 背景

任务书 Phase 12（条件性扩展）要求：MPP/DWG 等商业封闭格式按实际需求验证；
目标软件/许可证/平台缺失时登记阻塞，不影响核心发布。第 21 节“可编辑格式”
要求已声明支持的操作通过目标软件或兼容验证工具真实编辑并重新打开测试，
同时 MPP/DWG 独立列明许可证、平台、版本、转换损失及未验证能力；
“商业集成隔离”要求无商业软件、账户、许可证的基础环境仍可执行核心流程。

现状（主树已核实）：MSPDI XML（ADR-0027）与 XER（ADR-0038）仅为最小
交换切片且未以 MS Project/P6 打开验证；DXF 几何索引（ADR-0030）以
ezdxf 为可选后端，`measurement_allowed=false`，DWG 仅要求提供 PDF/DXF。

本机环境（2026-12-13 实测）：MS Project、P6、AutoCAD 均未安装；
LibreDWG `dwg2dxf`、ODAFileConverter 未在 PATH 中找到；
Java 21（Temurin 21.0.13）与 dotnet 8 可用但无对应商业授权证据。
存在 AutoCAD 2024 / WINPROJ 相关文件但授权未核实，不得据此标已验证。

## 决策

### 1. 总原则

1. 核心流程不依赖任何商业软件、许可证或第三方二进制；MPP/DWG 适配仅为
   可选 Python API（不新增 CLI），缺失时显式失败（稳定错误码）、不降级冒充。
2. 不捆绑、不自动下载 GPL 或商业二进制；需要第三方工具时只能调用
   用户自备的既有安装（子进程或 JPype classpath），并在返回的
   provenance/工具信息中记录工具名、版本（尽力探测）、路径与授权说明。
3. 适配层只声明已验证的能力等级（见第 5 节）；“能转换”不得宣称
   “原生可编辑读写”；目标软件打开验证字段固定 `null` / `pending`，
   未取得真实样本与授权环境前不得改为已验证。
4. 转换结果强制 `measurement_allowed=false`（沿用 ADR-0030)：DWG 转出
   的 DXF 只作几何索引，不得据此计量；无标定不得宣称尺寸精度。

### 2. MPP 只读：MPXJ 两条路径（二选一，显式指定）

| 路径 | 机制 | 隔离与超时 | 依赖 |
|---|---|---|---|
| `tool="mpxj"`（默认） | JPype 进程内桥接 MPXJ `UniversalProjectReader` 读取，鸭子类型提取对象模型 | 进程内 JVM；`timeout_s` 无法强制中断，仅记录 provenance | 可选 extra `mpp`：`mpxj==16.12.0` + `JPype1==1.8.1`（另需 JRE/JDK） |
| `tool="worker"` | 外部子进程 worker（用户自备 Java 程序/JAR/脚本），stdout 输出 payload JSON | 子进程隔离，`timeout_s` 强制超时 | 用户自备 worker；本项目不提供二进制 |

- MPXJ 许可证：LGPL-2.0-or-later（GitHub joniles/mpxj；PyPI `mpxj` 为其
  Python 封装，自带 jar）。仅作可选依赖（extra `mpp`），不进默认依赖；
  JPype1 为 Apache-2.0。LGPL 动态链接/子进程分发边界由使用者按许可证
  自行合规，本项目不捆绑修改版 jar。
- 不得把 JPype 进程内 JVM 作为唯一方案：需要超时与崩溃隔离时应使用
  worker 路径；两条路径的失败码与 IR 结构一致，不互相静默降级。
- 返回归一化 IR：`project/tasks/resources/assignments/calendars/links`，
  其中任务含 `id/name/duration_hours/duration_days_8h/start/finish/
  milestone/calendar_id/calendar_name/predecessors（type+lag）/
  resource_assignment_ids`，全部 JSON 安全；`provenance` 记录工具、
  版本、输入 SHA256/大小、耗时、退出码与超时设置。
- 时距口径：原始小时数保留为 `lag_hours`，`lag_days_8h`/
  `duration_days_8h` 为按 8 小时工作日的显式派生值（不与日历混算）。
  MPXJ RelationType 枚举名（FINISH_START 等）归一化为 FS/SS/FF/SF，
  无法识别者保留原始字符串不猜测。
- 未被识别的原始字段名按记录登记为 `extra_fields`（转换损失可定位，
  不静默丢弃字段名；字段值不保留在 IR）。

### 3. MPP 写回：恒阻塞

MPXJ 不支持写出 MPP。原生写回需要 Aspose.Tasks 商业授权，本项目无
该授权。`write_mpp` 恒抛 `not_implemented` 并列明所需授权与替代
（MSPDI XML / XER 最小切片），不得以 XML/XER 输出冒充 MPP 写回。
取得 Aspose.Tasks 授权并以真实样本验证往返前，不实现写回。

### 4. DWG 转 DXF：LibreDWG 或 ODA，子进程调用

| 工具 | 许可证 | 调用约定 | 授权门槛 |
|---|---|---|---|
| LibreDWG `dwg2dxf`（0.15 已核实存在，本机未装） | GPL-3.0+ | `dwg2dxf -o <out.dxf> <in.dwg>` | 无（子进程隔离；用户自备，本项目不捆绑、不链接 GPL 代码） |
| ODAFileConverter | 商业授权，禁再分发 | `ODAFileConverter <in_dir> <out_dir> "ACAD2018" "DXF"` | 必须显式 `commercial_license_confirmed=True`，否则启动前阻塞 |

- GPL 隔离方式：仅以子进程调用用户自备的 `dwg2dxf` 可执行文件，
  本项目不分发该二进制、不链接其代码、不自动下载；使用者的分发合规
  义务由使用者承担（本 ADR 不构成法律意见，除许可证事实陈述外）。
- ODA 商业隔离：授权未确认时一律 `blocked_no_license`（自动探测仅发现
  ODA 时同样阻塞并给出已发现路径提示）；确认后仍只调用用户自备二进制。
- 输出 DXF 必须通过 ezdxf 解析与审计（`doc.audit()` 无错误）才返回
  摘要（图层名、单位 `$INSUNITS`、extents、跨布局实体类型计数、
  dxfversion），否则 `dxf_invalid`；缺少 ezdxf 后端时 `tool_missing`。
- 摘要强制 `measurement_allowed=false`、`scale.status=unverified`；
  块实例不展开（与 ADR-0030 口径一致）。

### 5. DWG 写回：恒阻塞（备选路线登记）

无验证写回路线。备选：ACadSharp（MIT，.NET，可读写 ≤R2018，
高版本写回不可靠）、ODA File Converter（商业授权、禁再分发）。
`write_dwg` 恒抛 `not_implemented` 并登记备选与前提。ezdxf 仅能读写
DXF，不构成 DWG 写回能力。取得授权并以真实样本完成写出—重开往返
验证前，不实现写回。

### 6. 失败码（适配层稳定契约）

- MPP：`not_implemented`（可选依赖缺失或写回未实现）、`tool_missing`
  （worker/jar 缺失）、`parse_failed`（输入不可读、worker 失败、
  payload 无效）、`unsupported_version`（MPXJ 报告版本不支持）、
  `timeout`（worker 超时）。
- DWG：`tool_missing`（工具不存在或缺少 ezdxf 校验后端）、
  `blocked_no_license`（ODA 授权未确认）、`conversion_failed`
  （子进程失败/未生成输出/输入不可读）、`dxf_invalid`
  （输出解析或审计失败）、`timeout`（转换超时）；写回恒
  `not_implemented`。

### 7. 验证等级（全项目统一口径）

- L0 未实现/阻塞：只有失败码与说明（MPP 写回、DWG 写回）；
- L1 适配层逻辑已验：假 reader/假 worker/假 `dwg2dxf` 脚本合成测试
  通过（归一化、provenance、失败码、IR 摘要）；
- L2 真实工具已验：真实工具 + 合成或合法样本实测通过（本切片未达到）；
- L3 目标软件已验：MS Project / AutoCAD 打开并复核（本切片未达到，
  字段固定 `null` / `pending`）。

当前等级：MPP 读 = L1（假阅读器/假 worker 已验，真实 JPype+样本未跑）；
DWG 转 DXF = L1（假工具合成 DXF 已验，真实 LibreDWG/ODA 未跑）。
测试中的真实工具集成测验仅当工具与合法样本同时就绪时执行，否则
显式 skip 并记录探测结果，禁止以假工具结果冒充 L2/L3。

## 备选方案（已否决或暂缓）

- 把 JPype 进程内 JVM 作为唯一读取方式：无超时/崩溃隔离，否决为唯一
  方案（保留为可选路径，worker 为隔离优先路径）。
- 捆绑 LibreDWG/ODA 二进制或自动下载：GPL 分发义务与商业禁再分发
  条款冲突，否决。
- 直接链接 GPL 代码或引入 Aspose.Tasks：许可证/成本未经审查，否决。
- 以 ACadSharp 子进程实现 DWG 读写：路线性存在（≤R2018），但需 .NET
  worker、真实样本与版本边界验证，登记为后续备选，不在本切片实现。
- 用 ezdxf 冒充 DWG 读写：ezdxf 不支持 DWG 二进制，否决。

## 后果

- 核心安装与核心流程不受新增可选依赖影响（`mpp` extra 默认不安装）；
- 有 Java 与自备工具的使用者可合法取得 MPP 计划结构或 DWG->DXF 转换，
  但必须接受 L1 等级与“非原生可编辑”边界；
- 后续升级 L2/L3 的前置条件：合法 .mpp/.dwg 样本、真实工具版本记录、
  目标软件打开复核记录；任一缺失都保持显式阻塞，不粉饰。
