# ADR-0051：IFC/STEP 开放模型最小真实管线（Phase 13）

- 状态：已采纳（合成模型全链路验证；真实项目模型未验证）
- 日期：2026-12-13
- 决策者：TenderBlueprint 开发

## 背景

任务书 Phase 13（可选专项）要求开放模型、空间建模及图解：IFC/STEP 选定格式、
场地/建筑模型、坐标与属性、精确几何与网格区分、模型视图渲染、二维三维一致性。
既有约束：三维不得阻塞二维主线（ADR-0008）；依赖最小化与许可证隔离
（ADR-0004）；不重写几何内核，能复用成熟开源方案直接复用。调研结论已核实：
IfcOpenShell 提供 IFC 读写、空间层级、pset/Qto、单位换算、三角化与平面 SVG；
trimesh 做网格统计；OCCT（经 cadquery-ocp-novtk 的 OCP 绑定）提供 STEP 精确几何。
本机实测 Python 3.14.3 可直接安装上述锁定版本（无需 3.13 回退）。

## 决策

### 1. 许可证隔离：LGPL 只进可选 extra，不进核心与 all

- 新增 extras：`bim = ["ifcopenshell==0.9.0.post1", "trimesh==5.2.4"]`、
  `cad = ["cadquery-ocp-novtk==8.0.1.1.0"]`。版本按调研结论锁定，不浮动升级。
- IfcOpenShell（LGPL-3.0）与 OCCT（经 OCP 绑定，LGPL 义务按更严者处理）
  的源码不复制进本仓库（MIT 核心）；不引入 pythonocc（pip 不可装）、
  PyVista/vedo/web-ifc/xBIM/Bonsai。
- `all` 不纳入 bim/cad（与 render 的 pypdfium2 同样显式排除）：`all` 是宽松
  许可依赖的便利集合，LGPL 大型二进制（OCP 约 46MiB）须用户显式 opt-in。
- 核心默认依赖（jsonschema、pypdf）不变；缺 extra 时 IFC 功能报
  `backend_missing`、STEP 报 `not_implemented`，均不静默、不影响二维流程。
- 本批不改 `cli.OPTIONAL_MODULES`（超出分配文件范围）：doctor 不会列出 bim/cad，
  此缺口登记在 NOT_IMPLEMENTED，待后续补登。

### 2. 管线分工（只新增 models/ 包，Python API，不注册新 CLI）

- `models/ifc_source.py`：源登记——sha256、IFC schema、项目名、声明长度单位、
  地理参照有无、losses，产出 model-source 兼容记录；路径安全与大小上限复用
  既有约定（项目内相对路径校验、100MiB 上限可覆盖、输出只存相对路径/文件名）。
  单位只认文件自身声明：无声明登记 `unknown`，绝不默认按米处理
  （注意 ifcopenshell 的 calculate_unit_scale 无单位时返回 1，本模块先查声明）。
- `models/ifc_elements.py`：遍历 Project→Site→Building→Storey→Space，构件经
  ContainedInSpatialStructure（标准 get_parent 链）回溯空间链；读实例 pset、
  类型 pset（分开登记不覆盖）、Qto（原值+原单位+米制换算，换算依据数量自身
  单位，缺失时按项目声明单位并如实标注 unit_source，不得静默改写）。
- `models/ifc_geometry.py`：`geom.iterator(use-world-coords)` 世界坐标三角化 +
  trimesh 统计（体积/面积/封闭性）。`geometry-asset.precision` 固定 `mesh`，
  记录三角化设置与 losses；洞口虚设体（IfcOpeningElement）排除出网格统计。
- `models/ifc_view.py`：`ifcopenshell.draw` 生成平面/剖面/立面 SVG（CPU HLR，
  无 GPU）；include 集合显式（实例经 iterator 过滤），剖切设置写入
  model-view.clipping。SVG 是线图，不是带标注施工图。
- `models/consistency.py`：GlobalId 集合、单位/坐标系声明、空间层级、mesh 包络
  （shapely）与二维轮廓、Qto 面积/体积对比；全部数值阈值由调用方传入，
  不内置规范值；未提供阈值记 skipped（状态 partial），缺单位/坐标系按
  require_* 规则 fail-closed。项目版写 `analysis/model-consistency.json`。
- `models/step_model.py`：OCP `STEPControl_Reader` 读取（OCP 8 接口为
  ReadFile/FileUnits），按 FileUnits 声明单位换算；BRepGProp/Bnd_Box 为
  `b_rep` 资产，BRepMesh 三角化为 `mesh` 资产；HLRBRep 投影 SVG（无 GPU）。

### 3. 精确几何与网格区分

- IFC 侧只产出网格（mesh），精确 B-Rep 只在 STEP 分支用 OCCT B-RepAPI 结果
  （precision=b_rep），且 Bnd_Box 包络含 gap、须记录，不得冒充严格紧界。
- geom.iterator 输出口径实测（0.9.0.post1）：项目声明单位时输出已为 SI 米
  （6000mm 板输出 6.0），未声明时为文件原始数值并标 unit=unknown，
  不对后者作米制解读。
- 夹具门洞墙弃用布尔切除改三盒体拼装：实测 OCCT 对布尔切洞墙的正面
  三角化不完整（面积缺失约 1.89m²、体积 0.864 而非 1.242m³）。真实文件若出现
  同类缺陷，可用一致性检查的 mesh 体积 vs Qto 体积对比（调用方阈值）检出；
  夹具简化仅影响夹具自身，洞口构件仍独立存在并关联墙体。

### 4. 无 GPU 视图

- IFC 用 ifcopenshell.draw（cells=False；cells=True 合并路径在本机版本对
  合成文件触发上游 AttributeError，已记录 loss 并登记未实现）。
- 自定义剖切高度（clipping.height_m）无法传递给 draw.main：如实记录
  `custom_height_applied=false` 并记 loss，不假装生效；用户可传投影类型
  （floorplan/section/elevation，storey 派生剖面）满足最小剖面需求。
- STEP 用 OCCT HLRBRep_Algo/HLRToShape（CPU），可见边实线、隐藏边虚线。

## 后果与未实现项

- 已验证（合成）：源登记、层级/pset/Qto/单位换算、世界坐标（含 45° 旋转、
  Space 嵌套放置）、mesh 体积对账、平面/剖面/立面 SVG 与哈希、一致性通过与
  不一致定位、负例（缺单位/GlobalId 重复/悬空/缺 GlobalId）fail-closed、
  项目登记后 validate_project 通过、STEP 米/毫米声明盒体与 HLR SVG。
- 未验证：真实导出器文件（Revit/ArchiCAD 等）、IFC2X3/IFC4X3、IFCZIP、
  地理参照重投影、跨文件多专业聚合、碰撞/净高（Phase 14）、版本对比、
  STEP 产品结构与名称（XCAF）、B-Rep 编辑与往返写回。
- 验收仍按任务书三维专项：未验证能力不得标记支持；网格结果不得用于精确计量验收。

## 备选方案

- 自研 IFC/STEP 解析与几何内核：工作量与错误风险不可接受，不采用。
- 引入 VTK/PyVista 做三维渲染：需要 GPU/GL 链路且重，违背无 GPU 验收，不采用。
- 把 bim/cad 纳入 all 便利安装：LGPL 与体积问题，改为显式 extra opt-in。
