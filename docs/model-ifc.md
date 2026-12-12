# 开放模型（IFC/STEP）使用说明与限制（Phase 13）

可选能力，决策见 ADR-0051。二维主线不依赖本包；缺依赖时显式报错。
本批仅 Python API（`tenderblueprint.models`），未注册 CLI 子命令。

## 安装

```powershell
uv sync --extra bim    # IFC：ifcopenshell==0.9.0.post1 + trimesh==5.2.4（LGPL-3.0，见 ADR-0051）
uv sync --extra cad    # STEP：cadquery-ocp-novtk==8.0.1.1.0（OCP/OCCT，无 VTK/GPU）
```

`all` 不含 bim/cad，须按需显式安装。本机 Python 3.14.3 已验证可装锁定版本。

## IFC 管线（独立文件模式）

```python
from tenderblueprint.models import (
    register_ifc_source, extract_ifc_elements, extract_ifc_geometry,
    render_ifc_view, check_consistency, build_synthetic_ifc,
)

build_synthetic_ifc("synthetic.ifc")          # 仅演示：生成合成文件
source = register_ifc_source("synthetic.ifc")
elements = extract_ifc_elements("synthetic.ifc")
geometry = extract_ifc_geometry("synthetic.ifc", elements=elements["elements"])
view = render_ifc_view("synthetic.ifc", projection="floorplan")  # 无 GPU 的 SVG 线图
report = check_consistency(
    elements,
    two_dimensional=[...],        # layout-feature 兼容结构（带 ifc_global_id 与 unit）
    mesh_summary=geometry,
    model_source=source,
    thresholds={                  # 阈值必须由调用方给出，本包不内置规范数值
        "envelope_tolerance_m": 0.01,
        "area_relative_tolerance": 0.01,
        "scope_global_ids": [...],  # 限定集合一致性的 GlobalId 范围（可选）
    },
)
```

## 项目模式（写入登记与报告）

源文件须位于项目 `input/` 下；各函数持项目锁并 upsert 登记，保证
`validate_project` 引用完整性（source→revision→elements/assets/views）：

```python
from tenderblueprint.models import (
    register_ifc_source_in_project, extract_ifc_elements_in_project,
    extract_ifc_geometry_in_project, render_ifc_view_in_project,
    check_consistency_in_project,
)

register_ifc_source_in_project(project_dir, "input/model.ifc")
extract_ifc_elements_in_project(project_dir, "input/model.ifc")   # -> data/model_elements.json, analysis/model/elements.json
extract_ifc_geometry_in_project(project_dir, "input/model.ifc")   # -> data/geometry_assets.json, analysis/model/geometry.json
render_ifc_view_in_project(project_dir, "input/model.ifc", projection="section")
#   -> assets/model/view-*.svg, data/model_views.json（记录 output_sha256，篡改可由 verify_output_sha256 检出）
check_consistency_in_project(project_dir, elements, ...)          # -> analysis/model-consistency.json
```

## STEP（cad extra）

```python
from tenderblueprint.models import register_step_source, read_step_model

source = register_step_source("box.step")   # 声明单位以 FileUnits 为准换算
report = read_step_model("box.step", svg_projection="top")  # HLR SVG、b_rep 与 mesh 双资产
```

缺 cad 时上述函数报 `not_implemented`（含安装提示），不静默。

## 口径与限制

- 单位：只认文件声明。IFC 无 LENGTHUNIT 时登记 `unknown`，坐标/数量不按米猜测
  （数量自带单位时仍可按自身单位换算，记录中 `unit_source` 区分来源）；
  Qto 原值永不被换算值覆盖。STEP 以 `FileUnits()` 声明为准
  （`SystemLengthUnit()` 实测恒为 1.0，不用于换算，仅记录）。
- 精确/网格：IFC 只产网格（`precision="mesh"`，可能有三角化误差，
  不得用于精确计量验收）；STEP 的 B-Rep 体积/面积为 OCCT 积分结果，
  Bnd_Box 包络含 gap（记录中注明），三角化统计单列为 mesh 资产。
- 视图：SVG 是正投影线图（无尺寸/标高标注，不冒充施工图）。
  IFC 自定义剖切高度未实现（`clipping.height_m` 只记录不生效，见 losses）；
  draw 的 cells 合并关闭（上游在本机版本报错）。洞口虚设体默认不参与绘图/网格统计。
- 一致性：数值阈值全由调用方传入；未传阈值记 `checks_skipped` 且状态为
  `partial`（不冒充通过）；缺单位/坐标系在 require_* 默认规则下为 error。
  Qto 与二维面积对比仅对特征声明的可比数量执行（特征 `area_quantity`
  或阈值 `area_quantity_names`），避免口径错位的误报。
- 合成夹具：门洞墙以三盒体拼装 + 独立洞口构件表示（布尔切除墙在 OCCT
  三角化有实测缺陷，见 ADR-0051）；全部验证基于合成文件，真实导出器文件
  （Revit 等）、IFC2X3/IFC4X3、IFCZIP、地理参照重投影、
  STEP 产品结构解析均未实现或未验证，不得据此宣称支持。
  多专业聚合、碰撞/净高、量算映射、版本差异与 4D 已由 Phase 14 在
  `models.coordination` 实现（见 ADR-0053 与 docs/model-coordination.md，
  extra 为 `bim-coordination`）。
  doctor 的可选模块清单尚未登记 bim/cad（已登记缺口）。
