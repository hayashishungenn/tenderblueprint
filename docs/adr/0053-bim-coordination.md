# ADR-0053：BIM 多专业协同薄层（Phase 14）

- 状态：已采纳（合成两专业模型全链路验证；真实项目模型未验证）
- 日期：2026-12-13
- 决策者：TenderBlueprint 开发

## 背景

任务书 Phase 14（可选专项）要求在 Phase 13 IFC 管线（ADR-0051）之上实现
多专业聚合、碰撞/允许接触、净高、构件量与清单映射、版本差异、4D、轻量化。
既有约束：不重写几何内核，能复用现成开源方案直接复用；LGPL 只进可选
extra（ADR-0008/0051）；不侵入 CPM 内核（ADR-0005）；无商业软件、无 GPU。
调研已核实：IfcOpenShell 0.9.0 族含 ifcclash（intersection/collision/
clearance、a/b 多文件组）、ifcdiff（按 GlobalId 增删改）、ifcpatch
（MergeProjects）、ifc5d（5D/Qto）；python-fcl 与 trimesh 可辅检。
净高业务判定、清单映射 JSON、4D 映射无现成产品，做薄层自研。

## 决策

### 1. 许可证隔离：新增 bim-coordination extra，不改 bim 语义

- 新增 extra `bim-coordination`（锁定版本）：`ifcopenshell==0.9.0.post1`、
  `trimesh==5.2.4`、`ifcclash==0.9.0`、`ifcdiff==0.9.0`、`ifcpatch==0.9.0`、
  `ifc5d==0.9.0`、`python-fcl==0.7.0.11`、`deepdiff==9.3.0`。
  IfcOpenShell 族为 LGPL-3.0-or-later（PyPI 分类器），python-fcl 为 BSD，
  deepdiff 为 MIT（PyPI 分类器），trimesh 为 MIT。
- 不进核心默认依赖、不进 `all`；P13 的 `bim` extra 语义不变（只装 bim 时
  协同引擎入口报 `backend_missing` 并提示本 extra），避免把协同大件
  强加给只用 P13 管线的用户。
- 以实测模块清单验收安装：见 docs/model-coordination.md 的版本表。
  ifcclash 的 `smart_group_clashes`（需 scikit-learn 的 advanced extra）
  与 ifc5d 的 spreadsheet（odfpy）子集不在本 extra 内，未引入。

### 2. 多源聚合：先对齐预检，默认不物理合并

- `check_model_alignment` 逐源打开提取：声明长度单位与米倍率、坐标系键
  （同为 local 或同名 CRS）、世界原点（MapConversion 派生优先，否则根
  空间布置链平移）、网格北向。全部一致才 `aligned=True`；任一源缺单位、
  倍率/坐标系/原点/北向不一致逐项记 issue。合并、碰撞、净高、量算、SVG
  入口默认 `require_aligned=True`，未对齐抛 `coordinate_misalignment`。
  本地双源同为 local 且原点重合时只登记 loss（不冒充地理配准完成）。
- 默认协同（碰撞/净高/量算）不合并文件：引擎以 a/b 源组工作，GlobalId
  来源由各源文件映射表给出。物理合并仅在显式调用 `merge_ifc_models`
  时经 ifcpatch MergeProjects 执行，合并前先记录 GlobalId→来源映射，
  次项目 GlobalId（被并入主项目后删除）单独列入
  `merged_project_global_ids` 而非静默丢失；MergeProjects 保留重复
  空间层级属上游已知行为，记 loss。

### 3. 碰撞：复用 ifcclash 引擎，两处上游语义实测修正

合成两专业模型上实测（0.9.0.post1 / ifcclash 0.9.0，见测试夹具数值）：

| 引擎模式 | 实测行为 | 本层解读 |
|---|---|---|
| collision, allow_touching=False | 仅报告穿透对（墙-柱、风管穿梁1mm） | 穿透集 |
| collision, allow_touching=True | 报告穿透对 + 贴合对（墙-板面接触） | 超集 |
| intersection, tolerance=0 | 穿透对，type=protrusion | 穿透判定，不读 distance |
| clearance=0.05m | 1mm 间隙对出现、100mm 间隙对不出现，distance 为三维最近距 | 净距候选 |

- 关键修正：上游 collision 的 `allow_touching` 参数方向与参数名直觉相反
  （True=把贴合也报出来）。本层公开参数 `allow_touching`/`allowed_pairs`
  语义定为“贴合是否豁免”，内部以双跑差集实现（True 集 − False 集 =
  贴合对，False 集 = 穿透对，代价为 collision 模式引擎跑两次，已记 loss）。
- `allowed_pairs` 逐类对白名单只豁免贴合；命中白名单但为穿透的类对仍报
  碰撞并记 `allow_touching_whitelist_does_not_cover_penetration`。
- intersection 的 distance 不是穿透深度也不是净距（实测墙-柱 0.2、穿梁
  风管 0.299，均非几何间隙），报告中明示该口径；净距用 clearance 模式。
- 结果逐条含双 GlobalId、双 IFC 类/名、来源标签、type、p1/p2、distance、
  is_touching/is_penetration。JSON 为本层报告落盘；BCF 用自研最小
  2.1 写出（zip：bcf.version/project.bcfp/逐 Topic 的
  markup.bcf+viewpoint.bcfv，Selection 含双 GlobalId，相机指向 p1，
  无快照图）。不用 ifcclash 自带 BCF 导出：其
  `export_bcfxml` 依赖未声明的 `bcf` 模块，PyPI 同名包为无关项目
  （BigClown 固件），无法按名安装对版（见后果）。
- `aux_fcl_verify=True` 时以 python-fcl BVH 对结果点对做辅检距离与
  碰撞标记（源自同口径三角网），仅记录不覆盖主引擎结论；缺失记 loss。

### 4. 净高：clearance 预筛信息 + 竖直射线网格，两种量不可互换

- 净高自研：调用方给出 region、grid_step_m、min_height_m 与 floor 参考面
  （floor_global_ids 的顶面交点或 floor_z_m 标高），逐网格点竖直向上取
  首个上方三角面，headroom = 交点 z − floor z；低于阈值的格元与
  (上覆盖件, floor) 对显式输出。不内置任何规范阈值。
- clearance 仅作可选预筛（跨源三维最近距候选对），不决定格元。合成例：
  风管距梁底 1mm 时 clearance=0.001m，但该车道竖直净高为 1.899m
  （风管底面 2.099 − 板顶 0.2）；低位风管车道净高实测 1.0m。
  报告每个出口都带口径说明与 loss 提醒。

### 5. 构件量与清单映射候选：三路来源，模型量不冒充清单量

- `compute_quantities` 按调用方映射规则（JSON：ifc_class + condition →
  boq_code/project_feature/unit，编码由调用方提供，本层不内置 GB 编码表）
  逐构件取量：具名 Qto（换算值）→ 选择器 COUNT（ifcopenshell
  util.selector 命中计数，逐构件 1）→ 网格体积/面积（Phase 13 三角网
  统计）。优先级由规则 kind 决定并在每条记录标注 quantity_source。
- 同 GlobalId 跨源只计一次（首源为准、重复记 warning）；未命中规则的
  物理构件列入 unmapped；Qto 缺失/不可换算、映射单位与换算单位冲突
  记 unresolved error，不静默用网格量顶替。
- 全部结果 `is_model_quantity=True, is_boq_quantity=False`：清单量须按
  招标清单计量规则复核，本层只给映射候选。
- ifc5d 评估未采用其 quantify 做数值路径：合成板实测同一结果中
  Length=6000（文件单位 mm 口径）而 GrossVolume=4.8（SI m³ 口径），
  单位来源混合无法逐量溯源（见 NOT_IMPLEMENTED 的
  ifc5d_quantify_unit_provenance）；extra 仍按任务清单装入该族。

### 6. 版本差异：ifcdiff 按 GlobalId，薄层补类计数/Qto 增量/重生成告警

- `compare_ifc_versions` 封装 ifcdiff（默认 attributes+geometry+property），
  输出增/删/改集合、按类计数、Qto 换算值逐构件增量与逐类汇总；
  DeepDiff 摘要改动构件 property 的变更路径类别（DeepDiff 同时是
  ifcdiff 的内部依赖）。
- GlobalId 判定陷阱显式化：同名同类的“一删一增”登记
  `possible_global_id_regenerated` 候选告警（只报候选、不下结论），
  提醒按 GlobalId 的增删统计在此情形下不可直接采信。

### 7. 4D：外部映射 + planning.cpm 时间窗，不侵入 CPM 内核

- 映射 `{activity_id: {"global_ids": [...], "mode": ...}}` 直接以现有
  CPM Activity.id 为键；用 `planning.cpm.compute_cpm` 算 ES/EF/LS/LF 后
  在本层解释 mode（active=[ES,EF)、from_start=t≥ES、until_finish=t<EF）
  并逐整数时刻给出可见 GlobalId 集。CPM 异常原样映射为 ModelError。
- 未映射活动、映射指向未知活动、未知 GlobalId、同一 GlobalId 映射多
  活动均显式登记 issues/conflicts，不静默丢弃或去重。

### 8. 轻量化 SVG 与 BCF 边界

- SVG 复用 Phase 13 三角化口径（use-world-coords/weld）逐面填充正投影：
  top=(x,y)、front=(x,z)、left=(y,z)，按面质心深度排序（近似遮挡，
  非精确隐藏面剔除，记 loss）；按专业着色、clash_global_ids 红色覆盖；
  自包含无外部引用、无 GPU、无尺寸标注（不冒充施工图）。

## 后果与未实现项

- 已验证（合成）：对齐通过/原点偏移5m拒绝/缺单位拒绝、MergeProjects
  来源映射与合并后 GlobalId 齐全（缺失 0）、三模式碰撞已知对与距离
  （1mm/100mm）、白名单贴合豁免与全局豁免不豁免穿透、FCL 辅检、
  JSON+最小 BCF 结构解析（Topic 数与 viewpoint 双 GUID）、低净高格元
  （1.0m）与梁底车道未标红、Qto/COUNT/网格三路量（1.62/4.8/3根/0.48m³）、
  重复计数一次、diff 移动/删除/属性改/Qto +0.18 与重生成告警、
  4D 双活动时间窗与冲突负例、三投影 SVG 与着色、P13 回归不破坏。
- 未验证：真实导出器文件（Revit/ArchiCAD 等）与真实大模型性能；
  地理参照重投影与坐标系配准变换；BCF 第三方查看器认证兼容（本层
  只承诺结构子集可解析）；GB/T 清单编码表与清单计量规则复核；
  5D 计价；真隐藏面渲染；ifc5d.quantify 的单位溯源修复后接入。
- 无商业软件：全链路仅 IfcOpenShell 族 + python-fcl + deepdiff 开源
  可选依赖，无账号/许可证/GPU 要求；缺 extra 时协同入口显式
  `backend_missing`，二维主线与 P13 管线不受影响。

## 备选方案

- 自研碰撞内核（BVH/布尔）：工作量与正确性风险不可接受，不采用；
  仅净高射线、BCF 写出、4D 解释等业务薄层自研。
- 直接用 ifcclash 的 BCF 导出：依赖未声明且 PyPI 同名包无关，
  按名安装会装错包，不采用；改为最小子集写出并如实标边界。
- 把协同依赖并入 `bim`：会改变 P13 extra 的安装面与体积承诺，
  改为新增 `bim-coordination` 显式 opt-in。
- 用 ifc5d.quantify 直接生成清单量：单位混合不可溯源，不采用为
  数值路径（评估证据见上）。
