# 点云使用说明（Phase 15）

点云能力在独立包 `tenderblueprint.pointcloud`（见 ADR-0052）。默认安装不包含点云依赖；核心流程（解析/排版/计划/评分）不依赖本包。安装 pointcloud extra 后可用。

```powershell
uv sync --all-extras   # 或仅启用该组：uv sync --extra pointcloud
```

## 能做什么 / 不能做什么

| 能力 | 状态 | 说明 |
|---|---|---|
| LAS/LAZ 流式读取（scale/offset 还原、Header 对账、分类/回波） | 已实测（合成） | `laspy.chunk_iterator` 分块；点数不一致显式报错 |
| PLY/PCD/XYZ 读取 | 已实测（合成） | Open3D；无 Header 点数/分类字段保证 |
| CRS（VLR/WKT→EPSG） | 部分 | 需环境自备 pyproj 才解析 EPSG；未装时保留 WKT、epsg=None；无 VLR 写 unknown |
| 单位 | 调用方声明 | 默认 unknown 且禁止计量结论；声明仅记录不换算 |
| 包围盒/体素密度/重复点统计 | 已实测（合成） | 体素边长与低密度阈值由调用方传入，本包不内置项目阈值 |
| 体素降采样 | 已实测（合成） | Open3D 质心平均，固定 seed，结果可复现 |
| FPFH+ICP 配准 | 已实测（合成对） | 双全局候选（RANSAC/FGR）选优 + ICP；失败显式报错，禁止单位阵顶替 |
| 覆盖缺口图/JSON | 已实测（合成） | 结论恒为 unknown：无点不等于空间可用（任务书第 21 节红线） |
| 无 GPU 三视图 SVG + JSON/CSV 报告 | 已实测（合成） | 标注 concept_only；PNG 不生成 |
| PDAL / CloudCompare / Potree 链路 | 未实现 | PDAL Python 无 cp314 wheel 只登记外部 CLI 探测；CloudCompare/Potree 只作 oracle，不打包 |
| 真实扫描数据（精度/配准误差/许可） | 未验证 | 全部证据为合成夹具，禁止外推为真实项目结论 |

## API 速览

```python
from tenderblueprint.pointcloud import (
    read_point_cloud, cloud_summary, voxel_down_sample,
    register_clouds, coverage_gaps, write_report,
)

# 1) 流式读取（大文件不整读）；units 未声明时单位为 unknown
data = read_point_cloud("scan.las", chunk_size=1_000_000)
# data.metadata: file_bytes / header_point_count / point_count_measured /
#   point_format / scale / offset / crs / units / classifications...

# 2) 统计：voxel_size 与低密度阈值由调用方给出（无项目内置阈值）
summary = cloud_summary(data, voxel_size=0.10, low_density_max_points=2)
# 单位未知又要计量结论时显式报错：
# summary = cloud_summary(data, require_units=True)  # -> units_unknown

# 3) 降采样（固定 seed，重复运行一致）
down = voxel_down_sample(data, 0.10, seed=0)
down.retention_rate  # 输出点数 / 输入点数

# 4) 配准：把 source 对齐到 target；失败抛 RegistrationError（含诊断值）
result = register_clouds(src, tgt, voxel_size=0.05, seed=0, min_fitness=0.3)
result.to_dict()  # transformation / fitness / inlier_rmse / overlap_fraction / 对应距离

# 5) 覆盖缺口：零密度/低密度区只能标 unknown，不作空间可用性结论
gaps = coverage_gaps(data, voxel_size=0.10, plane="XY", low_density_max_points=2)
gaps["conclusion"]  # 恒为 "unknown"

# 6) 无 GPU 报告：projections.svg + summary.json/csv（concept_only）
write_report(data, "out/pointcloud", voxel_size=0.10, low_density_max_points=2, gap_plane="XY")
```

错误码稳定可断言：`file_not_found` / `empty_file` / `empty_point_cloud` / `truncated_or_corrupt` / `unsupported_format` / `backend_missing` / `units_unknown` / `invalid_voxel_size` / `invalid_plane` / `degenerate_projection`；配准：`no_overlap` / `registration_failed` / `insufficient_points`。

## 合成验收数值（2026-12-13，tests/test_pointcloud.py）

夹具为 6×4×3 m 房间壳体（0.05 m 网格 + 5 mm 噪声、南墙已知门洞），LAS 用 scale=0.001 + 大 offset（500000, 4000000, 500）写出：

- 读取：LAS/LAZ/PLY/PCD/XYZ 点数与源一致；LAS 坐标还原最大误差 ≤0.0015 m；分类/回波字段完整；无 CRS 的 LAS 写 `unknown`。
- 统计（0.1 m 体素，33671 点）：占用 8322/77531 格，调用方阈值 ≤2 点/格时低密度占比 0.0249。
- 降采样：0.1 m 保留率 0.2475；0.25 m 保留率 0.0404；重复运行一致。
- 配准回收（已知变换 + 独立噪声 + 约 20% 离群点 + 乱序）：fitness=1.0、RMSE=0.0035 m、旋转误差 0.0007°、平移误差 0.00003 m。无重叠负例（球壳 vs 平面片）显式失败。
- 缺口（墙面 XZ 投影）：门洞对应 189 个零密度格，结论 `unknown`。
- 报告：SVG 含三视图与 `concept_only`，JSON/CSV 正常落盘。

全部为合成证据；真实扫描的精度、配准公差与许可须以合法样例另行验证，报告数值不得外推。

## 阻塞与后续

1. pyproj 未纳入 pointcloud extra：CRS 的 EPSG 解析取决于用户环境是否自备 pyproj；未装时只保留 WKT。请勿把 `epsg=None` 当作“无坐标系”删除点云，应结合 WKT 与来源说明使用。
2. Open3D 传递依赖（dash/plotly/jupyter 栈）使许可证白名单脚本退出码为 1（51 个包待核实补白名单），见 ADR-0052；打分发包前须处理。
3. 降采样/配准在真实稠密扫描（百万级点）上的耗时与内存未测；合成规模以数万点验证。调用方对大文件应先分块读取或先按块处理，本包不静默截断点数。
4. 缺口判定依赖调用方选择的投影平面与体素边长：单个平面投影的“零密度”可能被其他平面遮挡面填补，结论仅 `unknown`，须结合多平面与扫描站位记录人工复核。
