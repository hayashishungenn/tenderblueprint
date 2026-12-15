# 三维空间建模与模型协同（可选扩展）

## 1. 定位

- 服务于工程策划、可施工性分析、技术标图解与交付，不以重造 CAD/BIM 软件为目标。
- 二维主线必须能在没有三维软件和模型时独立运行。
- 概念模型不得冒充经审查的施工深化设计。
- 商业软件默认不安装、不购买、不上传模型；适配器仅在用户授权且环境具备时启用。

## 2. 数据实体

| 实体 | 文件 | 关键字段 |
|---|---|---|
| ModelSource | `data/model_sources.json` | model_id、格式、源文件哈希、专业、单位、坐标系、变换、链接、解析能力、损失 |
| ModelRevision | `data/model_revisions.json` | revision_id、model_id、哈希、版本、状态 |
| ModelElement | `data/model_elements.json` | element_id、model_id/revision_id、native_id/IFC GlobalId、空间层级、类型、属性、几何引用、来源状态 |
| GeometryAsset | `data/geometry_assets.json` | asset_id、来源、精度（b_rep/mesh/point_cloud/concept）、相机、剖切、对象、输出哈希、损失 |
| ModelView | `data/model_views.json` | view_id、模型/版本、相机、剖切、样式、输出与状态 |
| ModelLink | `data/model_links.json` | link_id、构件、目标类型（drawing/boq/wbs/activity/cost/content_block/criterion）、匹配方法、置信度、状态 |
| CoordinationIssue | `data/coordination_issues.json` | issue_id、类型（碰撞/净距/净高/重复/超差/版本）、模型、构件、容差、位置、规则、状态 |

## 3. 坐标与单位

- 每个模型记录坐标参考、局部原点、轴向、单位、楼层、专业、链接与版本。
- 变换矩阵必须可逆或明确适用限制；全局/局部坐标转换保留精度与原始数据。
- 禁止未声明单位换算或自动对齐覆盖真实定位。
- 已知尺寸、单位、旋转与变换需用样本对账；无法确认的模型不得用于精确计算。

## 4. 几何与语义

- 区分参数化语义、精确 B-Rep、显示网格、点云；网格/可视化不得冒充精确几何编辑。
- 空间分析先粗筛（包围盒/空间索引），再按精度做实体/网格精查。
- 区分接触、允许重叠、真实碰撞、近距离、不确定；容差与规则必须单位明确。
- 净高检查明确基准面、有效通行区、设备/管线障碍与计算口径。

## 5. 协同与版本

- 模型修改使用独立副本、可审查对象差异与宿主事务；不直接编辑原始招标模型。
- 模型版本变化使相关清单、方案、进度、平面、渲染、评分证据失效，支持局部复核。
- ModelLink 支持一对多/多对多；禁止仅凭名称相似确认关联。
- 碰撞报告包含对象 ID、模型版本、坐标、视点、规则、优先级、责任专业、整改与复检。
- BCF/IDS 仅作为问题/信息要求交换，不等于完整几何模型。

## 6. 4D/5D 与渲染

- 4D/5D 复用计划的 WBS/日期/资源与清单数据；未映射、冲突、缺失成本显式报告。
- 动画/渲染不替代 CPM、吊装承载力、结构安全等专项计算。
- 视图保留模型版本、相机、剖切、对象来源，可局部重渲染。
- 标书图标记实际模型、示意模型或假设场景；技术标逐页审核涵盖三维图解。

## 7. 当前状态

开放格式可选切片已实现：Phase 13（extra `bim`/`cad`：IFC/STEP 源登记、层级、Pset/Qto、网格、SVG 投影与 2D/3D 一致性）、Phase 14（extra `bim-coordination`：多专业碰撞/允许接触、净高、量算映射、版本差异、轻量 SVG）、Phase 15（extra `pointcloud`：LAS/LAZ/PLY/PCD 点云读取、配准、缺口诊断）、Phase 12（extra `mpp`：MPP 只读）。上述能力均为可选 extra，不进核心默认依赖，缺依赖时显式报 `backend_missing` 并提示对应 extra 名称。商业原生写回（Word/PowerPoint/AutoCAD/MS Project/P6/Revit/Navisworks 打开验收）、ODA 分发、真实 IFC/DWG/点云样本验收仍阻塞，不得宣称未验证兼容；二维示意不得冒充三维模型成果。
