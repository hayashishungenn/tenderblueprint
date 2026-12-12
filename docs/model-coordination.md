# BIM 多专业协同使用说明与限制（Phase 14）

可选能力，决策见 ADR-0053。基于 Phase 13 IFC 管线（docs/model-ifc.md），
仅 Python API（`tenderblueprint.models`），未注册 CLI 子命令。
无商业软件、无 GPU、无默认物理合并。

## 安装

```powershell
uv sync --extra bim-coordination
```

`bim-coordination` 在 `bim` 之上叠加：

| 包 | 版本 | 许可证（PyPI 元数据） | 用途 |
|---|---|---|---|
| ifcopenshell | 0.9.0.post1 | LGPL-3.0-or-later | IFC 读写/三角化/选择器 |
| trimesh | 5.2.4 | MIT | 网格统计（Phase 13 路径） |
| ifcclash | 0.9.0 | LGPL-3.0-or-later | intersection/collision/clearance 碰撞引擎 |
| ifcdiff | 0.9.0 | LGPL-3.0-or-later | 按 GlobalId 版本差异 |
| ifcpatch | 0.9.0 | LGPL-3.0-or-later | MergeProjects 物理合并 |
| ifc5d | 0.9.0 | LGPL-3.0-or-later | 已评估（quantify 单位混合，未作数值路径，见 ADR-0053） |
| python-fcl | 0.7.0.11 | BSD | 碰撞辅检距离（可选） |
| deepdiff | 9.3.0 | MIT | 差异属性摘要（ifcdiff 内部亦使用） |

不进核心依赖、不进 `all`。只装 `bim` 时协同引擎入口报
`backend_missing`（提示安装 bim-coordination），P13 功能不受影响。

## API 示例

```python
from tenderblueprint.models import (
    check_model_alignment, run_clash_detection, check_net_height,
    compute_quantities, load_boq_mapping, compare_ifc_versions,
    map_4d_activities, render_coordination_svg, merge_ifc_models,
)

# 1) 对齐预检：同源声明单位/坐标系/世界原点才放行（阈值全由调用方给）
alignment = check_model_alignment([
    {"path": "arch.ifc", "discipline": "arch"},
    {"path": "struct.ifc", "discipline": "struct"},
])
# alignment["aligned"] 为 False 时合并/碰撞等入口默认抛 coordinate_misalignment

# 2) 碰撞（a/b 组，不合并文件）：三模式与逐类对白名单
report = run_clash_detection(
    ["arch.ifc"], ["struct.ifc"], mode="collision",
    allowed_pairs=[{"a_class": "IfcWall", "b_class": "IfcSlab",
                    "allow_touching": True, "reason": "墙支承板顶的面接触"}],
    output_path="clashes.json", bcf_path="clashes.bcf",  # BCF 为最小 2.1 子集
)
# clearance 模式看净距（distance 三维最近距）：
run_clash_detection(["arch.ifc"], ["struct.ifc"], mode="clearance", clearance_m=0.05)

# 3) 净高：竖直射线网格（clearance≠净高，预筛只给候选对）
headroom = check_net_height(
    ["arch.ifc", "struct.ifc"],
    region={"x_min_m": 0.75, "x_max_m": 2.25, "y_min_m": 3.05, "y_max_m": 3.35},
    grid_step_m=0.5, min_height_m=1.5,
    floor_global_ids=["<板 GlobalId>"], prescreen_clearance_m=0.15,
)

# 4) 量算与清单映射候选（映射 JSON 由调用方维护；编码为调用方数据）
rules = load_boq_mapping("boq-mapping.json")
quantities = compute_quantities(["arch.ifc", "struct.ifc"], rules)
# 每条记录 is_boq_quantity=False：模型量，清单量须按清单规则复核
```

映射 JSON 形态（示例为合成编码，非 GB 编码表）：

```json
{"rules": [
  {"rule_id": "wall-qto", "ifc_class": "IfcWall",
   "condition": {"name_contains": "WallArch"},
   "quantity": {"kind": "qto", "name": "NetVolume"},
   "boq_code": "SYN-WALL-001", "project_feature": "合成墙体（模型量）", "unit": "m3"},
  {"rule_id": "beam-count", "ifc_class": "IfcBeam",
   "condition": {"selector": "IfcBeam"},
   "quantity": {"kind": "count"},
   "boq_code": "SYN-BEAM-001", "project_feature": "合成梁", "unit": "根"},
  {"rule_id": "column-mesh", "ifc_class": "IfcColumn",
   "condition": {"name_contains": "ColumnStruct"},
   "quantity": {"kind": "mesh_volume"},
   "boq_code": "SYN-COL-001", "project_feature": "合成柱（网格模型量）", "unit": "m3"}
]}
```

quantity.kind：`qto`（须 name 具名量）/ `count`（选择器计数）/
`mesh_volume` / `mesh_area`。condition 支持 name/name_contains/
name_prefix/property（"Pset.属性"）/selector/quantity_present。

```python
# 5) 版本差异：增/删/改 + 按类计数 + Qto 增量 + GlobalId 重生成告警
diff = compare_ifc_versions("arch-v1.ifc", "arch-v2.ifc")

# 6) 4D：外部映射以现有 CPM Activity.id 为键（模式见下）
from tenderblueprint.planning.cpm import Activity, Dependency
activities = [Activity(id="A-slab", duration=3),
              Activity(id="B-wall", duration=2,
                       predecessors=(Dependency("A-slab"),))]
four_d = map_4d_activities(
    activities,
    {"A-slab": {"global_ids": ["<板 gid>"], "mode": "from_start"},
     "B-wall": {"global_ids": ["<墙 gid>"], "mode": "active"}},
    sources=["arch.ifc", "struct.ifc"],   # 校验 GlobalId 已知
)
# four_d["timeline"][t]["visible_global_ids"] 为 t 时刻可见集（整数工作日）

# 7) 轻量化 SVG（顶/正/左正投影，按专业着色、碰撞红色）
svg = render_coordination_svg(
    [{"path": "arch.ifc", "discipline": "arch"},
     {"path": "struct.ifc", "discipline": "struct"}],
    projection="top", clash_global_ids=["<墙 gid>", "<柱 gid>"],
    output_path="coordination-top.svg",
)

# 8) 物理合并（显式才合并）：MergeProjects + GlobalId 来源映射
merged = merge_ifc_models(
    [{"path": "arch.ifc", "discipline": "arch"},
     {"path": "struct.ifc", "discipline": "struct"}],
    output_path="merged.ifc",
)
```

## 口径与限制

| 项 | 口径 |
|---|---|
| 对齐 | 单位倍率/坐标系键/世界原点/网格北向全等容差内；缺声明不猜测。local 双源同原点仅说明布置链重合，不冒充地理配准 |
| 碰撞-穿透 | collision 双跑差集之 False 集；intersection 以 protrusion/pierce 判穿透（其 distance 不是穿透深度）；须 a/b 分组，组内自检不支持（上游同组自检产生正反对重复，实测） |
| 碰撞-贴合 | collision 超集减穿透集；白名单/全局 allow_touching 只豁免贴合，不豁免穿透 |
| 净距 clearance | 三维 mesh 最近点距离（clearance 模式），单位为声明单位换算后（合成例为米） |
| 净高 headroom | 竖直射线自 floor 参考面到首个上方三角面；与 clearance 两种量，不可互换 |
| 量算来源 | qto（换算值）> selector_count > mesh_*（网格）；同 GlobalId 只计一次 |
| BCF | 最小 2.1 子集（zip/XML/GlobalId 可解析），无快照；不承诺查看器认证兼容 |
| SVG | 填充三角面正投影+深度排序，无标注、不冒充施工图；非精确隐藏面剔除 |
| 4D mode | active=[ES,EF)；from_start=t≥ES；until_finish=t<EF（整数工作日，CPM 口径） |
| 未实现 | 见 coordination.NOT_IMPLEMENTED（地理重投影、GB 编码表、5D 计价、认证 BCF 等） |

## 合成夹具与已知数值（tests/test_bim_coordination.py 现场生成）

建筑专业：WallArch、DuctFar（顶 2.3m）、DuctNear（顶 2.399m）、
DuctPen（顶 2.401m）、DuctLow（底 1.2m，x0.5–2.5/y3.0–3.4）；
结构专业：SlabStruct（顶 0.2m）、ColumnStruct（与墙在 x2.8–3.0/
y3.8–4.0/z0.2–2.9 重叠）、BeamFar/BeamNear/BeamPen（梁底 2.4m 分车道）。
已知判定：墙-柱穿透、墙-板面贴合（白名单豁免）、风管穿梁 1mm 穿透、
距梁底 1mm/100mm 两档 clearance、低位风管净高 1.0m、梁车道净高
1.899m（>1.5m 阈值不标红）、墙/板 Qto 1.62/4.8m³、梁计数 3、柱网格
0.48m³、v2 墙移 100mm+属性改+Qto 增量 +0.18m³/删风管/增柱、
4D 两活动时间窗（0–3 板、3–5 墙柱）、负例（站点偏移 5m/缺单位/
GlobalId 重生成/4D 未知活动与未映射）。

## 验证命令

```powershell
uv sync --all-extras
uv run --all-extras pytest -o addopts="" tests/test_bim_coordination.py tests/test_ifc_model.py -q
uv run --all-extras pytest -o addopts="" -q
```
