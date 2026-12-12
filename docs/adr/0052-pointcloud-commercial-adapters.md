# ADR-0052：点云最小真实管线与商业宿主探针契约（Phase 15）

- 状态：已采纳（实现切片；商业宿主原生能力仍阻塞）
- 日期：2026-12-13
- 决策者：TenderBlueprint 开发

## 背景

任务书第 20 节 Phase 15（商业软件、工业格式与点云适配，条件性扩展）与第 21 节三维专项验收要求：点云须有已知坐标、单位、采样与配准误差可验证，且“不能将不可见区域当作无障碍空间”；商业集成须做到“无商业软件、账户、许可证和 GPU 的基础环境仍可执行核心流程”。ADR-0008 将三维/商业适配定为可选，ADR-0007 要求每种格式按能力分别登记、未实测不得标记支持，ADR-0004 要求依赖许可先核实再引入。

调研已核实的约束：Revit/SketchUp/3ds Max/Navisworks 都是宿主内 API，没有可在 Python 层独立调用的 RVT/SKP/MAX/NWD 解析库；pyRevit 为 GPL-3.0，只能在宿主内外部使用、不打包；Navisworks 插件须按大版本在 .NET 环境自编译。点云侧可用成熟库直接复用，但须守住坐标/单位/缺口红线。

## 决策

### 1. 点云依赖（optional extra，默认依赖不变）

`pyproject.toml` 增加：

```toml
pointcloud = [
  "laspy==2.7.0",
  "lazrs==0.9.0",
  "open3d==0.20.0",
]
```

2026-12-13 在本机 Python 3.14.3 以 `uv sync --all-extras` 实际安装成功（该 extra 三个包均含 cp314 wheel；laspy 为纯 Python）。许可证在引入前按已安装分发原文核实（`*.dist-info/licenses/LICENSE.txt` 与元数据），结果：

| 包 | 版本 | 许可证（原文核实） | 用途 |
|---|---|---|---|
| laspy | 2.7.0 | BSD-2-Clause（`License-Expression: BSD-2-Clause`，LICENSE.txt 标题行及版权行为准） | LAS/LAZ 流式分块读取、Header/scale/offset/VLR |
| lazrs | 0.9.0 | MIT（`License-Expression: MIT`，LICENSE.txt 为 MIT 全文，版权 Thomas Montaigu） | LAZ 解压后端（laspy 调用） |
| open3d | 0.20.0 | MIT（`License: MIT` 及 OSI MIT classifier） | PLY/PCD/XYZ 读取、体素降采样、FPFH+ICP 配准、开放格式导出 |
| numpy | 2.5.5（传递依赖） | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0（已在既有白名单） | float64 坐标数组 |

注：此前调研称 lazrs 的 License 未在 PyPI 声明，本次实测其 0.9.0 元数据已声明 MIT 且附 LICENSE.txt，以本次原文为准。PDAL 的 Python 绑定无 cp314 wheel，不纳入 extra，仅登记为可选外部 CLI（未实现）；CloudCompare/Potree 只作 oracle/可选外部工具，不打包。

**已知门禁阻塞（不在本切片文件范围内，交主代理处理）**：`scripts/ci/check_licenses.py` 的离线白名单尚未包含本次新增的直接/传递包，实测退出码 1、白名单外 51 个包（open3d 传递的 dash/plotly/flask/jupyter 栈等），须逐包核实许可证原文后补白名单，CI 许可门禁在此之前不得宣称通过。本切片按分工未改该脚本。

### 2. 点云管线（`src/tenderblueprint/pointcloud/`，独立包）

- `io.py`：LAS/LAZ 用 `laspy.open().chunk_iterator` 流式读取（禁止整读），坐标由 ScaledArrayView 按 scale/offset 还原为 float64；记录文件字节、Header 点数、实测点数（不一致即 `truncated_or_corrupt`）、点格式、分类/回波/强度。PLY/PCD/XYZ 用 Open3D 读取（无 Header 点数则记 `None`）。CRS 取 LAS VLR/WKT：装有 pyproj 时解析 EPSG，未装（pyproj 不在 extra 内，由用户环境自备）时保留 WKT 原文、epsg=None；无 VLR 时 `status=unknown`，不臆测。单位未声明写 `unknown` 且 `measurement_allowed=False`；大坐标全程 float64。
- `stats.py`：包围盒/轴跨度/体素占用/每体素点数直方图/低密度格占比/重复点统计。体素边长与低密度阈值全部由调用方传入，未传时低密度字段为 `None` 并标 `requires_caller_threshold`——本包不内置任何项目阈值。
- `process.py`：`voxel_down_sample`（Open3D 体素质心，seed 固定记录、结果确定性）；`register_clouds` 用 FPFH 双全局候选（RANSAC 高迭代 + FGR，按 fitness 选优）→ ICP 精配准，返回 fitness / inlier RMSE / 对应距离统计 / 变换矩阵 / 重叠占比 / 候选诊断。实测教训：RANSAC 400 迭代在平面壳体上落入 90° 对称错解（fitness 0.393 仍能通过弱门限），故必须双候选 + 高迭代 + 在原始点云上以正确变换评估。无重叠/失败显式抛 `RegistrationError`，禁止单位阵顶替；Open3D 不报告实际迭代轮数，报告中 `backend_iterations` 恒为 `None`、只报 `iteration_limit` 上限，不冒充实测。
- `gaps.py`：投影平面（XY/XZ/YZ 由调用方选）规则格 + 二维凸包，输出包内零密度格、低密度格（调用方阈值）、包外格数与格范围。结论字段恒为 `unknown`，输出不出现“无障碍/可通行”一类结论词——零密度只说明没有回波点，不说明空间可用性。
- `report.py`：无 GPU 三视图正交投影 SVG（模块自绘，不依赖 matplotlib/Open3D 离屏），标注 `concept_only` 与工具链版本；数值表 JSON/CSV。PNG 不生成（离屏渲染不可靠时只出 SVG）。

### 3. 商业宿主探针与开放格式导出（`src/tenderblueprint/interchange/commercial_adapters.py`）

- `probe_host(host)` 只读探测本机安装证据（默认 Program Files 根的有限深度目录搜索 + Autodesk/Trimble 注册表产品根枚举），不启动宿主、不联网、不验证授权。状态语义：`not_installed`（无证据）/ `installed_unverified`（有安装证据但授权未核实——本模块永远不会据此写 `available`）/ `version_mismatch`（调用方给出期望版本且不一致）/ `not_implemented`（未知宿主）。本机实测（2026-12-13，默认探测）：revit/sketchup/3ds_max/navisworks 四者均为 `not_installed`、evidence 为空；该结论仅限本机默认搜索范围，不证明其他机器状态。
- `export_open_format(...)` 只写 PLY/XYZ 开放格式，报告恒含 `generated_by=TenderBlueprint`、`is_native_source_format=false`、`native_compatibility_claimed=false`。申请 `.rvt/.skp/.max/.nwd/.dwg` 直接拒绝且不落盘；IFC/GLB 点云导出显式 `not_implemented`（IFC 需 Phase 13 模型管线、GLB 需网格化），不以空文件或改扩展名冒充。
- Navisworks 只维护插件事务契约（版本门、resolve→clash_test→export_results→cleanup 回滚），状态 `not_implemented`；不在 Python 层伪造 .NET 插件。

### 4. 点云红线（验收硬约束）

1. 不可见/未扫区域结论只能 `unknown`，禁止“无障碍/可通行”类结论（任务书第 21 节）。
2. 单位不明时禁止计量结论：`cloud_summary(..., require_units=True)` 在单位 `unknown` 时显式报错。
3. 配准失败禁止单位阵顶替；fitness 必须以实测变换在原始点云上评估。
4. 商业原生格式不得以开放格式替代宣称原生读写；探针不得假装授权或写 `available`。
5. 网格/可视化（SVG 三视图）标注 `concept_only`，不得冒充精确计量。

### 5. 合成实测数值（测试夹具，种子固定，非真实项目样本）

夹具：6×4×3 m 房间壳体（墙/地 0.05 m 网格 + 5 mm 噪声、南墙门洞 x∈[2.5,3.4]、z<=2.1 不生成点、内部非对称柱面+台面）；LAS 以 scale=0.001、offset=(500000, 4000000, 500) 写出。原始结果（`tests/test_pointcloud.py` 全绿下复测）：

| 项 | 结果 |
|---|---|
| LAS 读取 | 测试夹具（含柱面/台面）34463 点，Header=实测；坐标还原最大误差 ≤0.0015 m（scale 量化容差内）；分类 {1,2}、回波全 1 |
| LAZ 读取 | 同源点数一致（验收探针：LAS 1145375 字节 → LAZ 64653 字节） |
| PLY/PCD/XYZ | 各与源点数一致读回（验收探针 33671 点版），包围盒跨度约 6.04×4.04×3.04 m |
| 体素密度（0.1 m，验收探针 33671 点版） | 格维 61×41×31=77531，占用 8322，占用率 0.1073，均值 4.05 点/占用格；调用方阈值 ≤2 点时低密度占比 0.0249（207 格） |
| 降采样（同 33671 点版） | 0.1 m 保留率 0.2475，0.25 m 保留率 0.0404，同参数重复运行数组逐点一致 |
| 配准回收（已知 R= Rz5°·Rx2°、t=(0.35,-0.20,0.12)，目标加独立 2mm 噪声 + 约 20% 离群点 + 乱序） | fitness=1.0，inlier RMSE=0.0035 m，重叠占比 1.0，旋转误差 0.0007°，平移误差 0.00003 m；对应距离 p95=0.0056 m |
| 无重叠负例 | 球壳 vs 远处平面片：`no_overlap`（fitness=0.0），不返回变换。注：稠密点团会被平面插入造成伪高 fitness（实测 0.62），故负例不用点团 |
| 覆盖缺口（墙面 XZ 投影，0.1 m 格） | 包内 1800 格，占用 1611，零密度缺口 189 格（恰为门洞），结论 `unknown` |

商业探针合成验证：空搜索根下四宿主 `not_installed`；临时假安装目录（`Autodesk/Revit 2025/Revit.exe` 空文件）下 revit 为 `installed_unverified`（版本线索 2025），期望 2024 时为 `version_mismatch`；均从不写 `available`。

## 后果

- 无 pointcloud extra 时核心流程不受影响：`tenderblueprint.pointcloud` 懒加载，具体调用才报 `backend_missing`。
- open3d 传递依赖体积大（dash/plotly/jupyter 栈）且触发许可证白名单阻塞；若后续判定体积不可接受，应另行评估以 open3d 仅作可选外部工具、核心管线改用 laspy+numpy 自研降采样/配准的替代方案（本切片未做）。
- Phase 13（IFC/模型管线）与 Phase 14（BIM 协同）未在此实现；IFC/GLB 导出、Navisworks .NET 插件、PDAL/CloudCompare 外部链路均登记为未实现，后续须以真实授权环境与合法样例单独验收。

## 备选方案

- 全量引入 PDAL Python 绑定：无 cp314 wheel，放弃，仅登记外部 CLI。
- 用 trimesh 做 GLB 网格导出：不在本次 extra 清单内，点云→GLB 显式未实现，不以改名 PLY 冒充。
- 单一 RANSAC 全局配准：平面壳体错解实测（90°）已证伪，改为双候选选优。
