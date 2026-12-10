# ADR-0030：DXF 图纸几何索引（可选 ezdxf 后端）

- 状态：已采纳（最小生产切片；真实图纸样本未验证）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

Phase 2 输入索引（`ingest/indexer.py:_extract_dxf`）当前用 ezdxf 只登记
DXF 的版本、单位码、模型空间实体数、图层名与实体类型集合，丢失图层属性、
块定义、布局分布与逐实体几何。任务书 §6.1 与 v4.2 §D 第 1 条要求在现有
ingest 上扩展来源定位与图纸几何，供图纸分析与施工平面后续切片消费，
并明确：没有标定依据时只能形成相对位置概念，不能虚构精确尺寸。

本切片在「已索引」之上新增几何索引层 `ingest/drawings.py`：
把每个已登记 DXF 的图层、单位、范围、块、布局与实体几何抽取为可追溯
JSON 结构（稳定 `entity_id` + source/layout/handle 定位），不做标定、
精确计量或规范合规判断。

## 决策

1. 范围：
   新增 `tenderblueprint.ingest.drawings.extract_drawings(project_dir, sources=None, write_report=True)`，
   仅处理索引中 `type=="dxf"` 且已登记（`source_status=="registered"` 或
   `status=="parsed"`）的源；两个状态字段都缺失时视为可尝试抽取，
   任一字段明确为非登记状态时跳过并记录错误。
   通过 `ingest --drawings` 暴露为 CLI 可选动作，索引完成后调用；
   不带 `--drawings` 时 ingest 行为完全不变。
2. 后端：
   ezdxf 作为 optional extra `ingest` 发布（同时纳入 `dev` 与 `all`，
   pyproject 既有声明，本切片不新增依赖声明）。未安装时显式抛
   `DrawingExtractionError(code="backend_missing")`，消息包含
   `uv sync --extra ingest`，CLI 以退出码 1 与 JSON 错误返回，
   不返回空结果冒充成功。沿用 T14（ADR-0028）的报告/错误/CLI 模式：
   `ProjectLock("extract-drawings")`、原子写入、写前清理旧目录、
   `drawing_backend_available() -> (bool, 版本或原因)`。
3. 产物：
   - `analysis/drawings/index.json`：报告头（状态、生成时间、
     后端版本）+ `summary` + 每源摘要（头信息、图层、块、布局、
     `unsupported_types`、notes、errors、计数，不含实体明细）+ 全局错误；
     每源摘要带 `detail_path` 指向其明细文件。
   - `analysis/drawings/<source_id>.json`：每源完整明细，含 `entities`
     逐实体记录（含 `layout`）。
   - 函数返回值与每源文件一致（含完整 `entities`），`index.json` 由返回值
     去除各源 `entities` 后写出。重复运行不残留旧源文件。
   - `summary` 字段：`sources/entities/layers/blocks/xrefs/unsupported_entities/errors`，
     分别为入选 DXF 源数、实体记录总数、图层记录总数（跨源求和）、
     块定义记录总数（过滤口径见下）、xref 块定义数、unsupported 实体总数、
     全局错误数。

## 报告头、单位与标定边界

每源明细头包含：

- `dxfversion`：ezdxf 文档版本码原文（如 `AC1024`）。
- `units`：`{"code": $INSUNITS 原始码, "name": 名称}`，并平铺
  `units_code`/`units_name`。映射采用 DXF `$INSUNITS` 标准符号
  （1=in、2=ft、4=mm、5=cm、6=m、7=km、10=yd 等）；
  代码为 0、缺失或不在映射表内时记 `unknown`，不猜测。
- `measurement`：`$MEASUREMENT` 头变量整数值（0=英制/1=公制约定），缺失为 null。
- `extents`：`$EXTMIN`/`$EXTMAX`，同时以 `extmin`/`extmax` 与 `min`/`max`
  两种键给出点 `{x,y,z}`；两端都缺失时整体记 null。
  ezdxf 对未设置范围写出的哨兵值（量级 ≥1e19，如 `1e20/-1e20`）按缺失处理，
  不当作真实坐标输出。仅对 `$EXTMIN/$EXTMAX` 本身判缺失，
  不以布局范围代替头变量范围。
- `scale` 固定为 `{"status": "unverified", "units_source": "header",
  "measurement_allowed": false}`，notes 同步声明该边界。

单位只来自文件头自述，没有图框比例、已知尺寸标注或控制点等标定证据时，
坐标只能作相对位置与结构索引，禁止据此声称已标定、可精确计量或符合规范。
后续切片取得标定证据后，才可另行置 `measurement_allowed=true` 并记录依据；
本切片任何路径都不会置真。

## 支持实体与几何字段

每个布局（模型空间与各图纸空间）逐实体抽取。实体基记录固定包含
`entity_id`、`source_id`、`layout`（布局名）、`layout_type`
（`modelspace`/`paperspace`）、`type`、`layer`、`handle`（无则 null）、
`index`（布局内序号）与 `bbox`。

- `entity_id`：`ent-` + SHA-256 前 16 位，载荷为
  `source_id|layout|handle|type|index`，重复运行与文件重存下保持稳定。
- `bbox`：ezdxf `bbox.extents([entity], fast=False)` 可计算时输出
  `{min:{x,y,z}, max:{x,y,z}, xmin,ymin,zmin,xmax,ymax,zmax}`；
  无法计算（无限延伸实体、非有限坐标等）记 null，不让 bbox 失败中断整源。
- 坐标统一为浮点；非有限值（NaN/Infinity）在字段层记 null，
  写出前再递归净化，JSON 中不出现 `NaN`/`Infinity` 字面。

支持类型（15 种）及几何字段：

| 类型 | 字段 |
|---|---|
| LINE | `start`、`end`（点 `{x,y,z}`） |
| LWPOLYLINE | `points`（`{x,y,bulge}` 列表）、`closed` |
| POLYLINE | `points`（点列表）、`closed` |
| CIRCLE | `center`、`radius` |
| ARC | `center`、`radius`、`start_angle`、`end_angle` |
| ELLIPSE | `center`、`major_axis`、`ratio`、`start`/`end`（同 `start_param`/`end_param`） |
| TEXT | `text`、`insert`、`height`、`rotation` |
| MTEXT | `plain_text`（同 `text`）、`insert`、`height`（取 `char_height`）、`rotation` |
| INSERT | `block`（同 `block_name`）、`insert`、`rotation`、`xscale`/`yscale`/`zscale`（缺失按 DXF 默认 1.0）、`scales{x,y,z}` |
| DIMENSION | `dimtype`、`measurement`（优先 ezdxf `get_measurement()`，回退 `actual_measurement` 头字段，同名别名并存）、`text`、`defpoint` |
| POINT | `location` |
| SPLINE | `degree`、`control_point_count`、`fit_point_count`（取 DXF 原始计数，缺失时按点列表计） |
| HATCH | `pattern_name`、`boundary_path_count` |
| 3DFACE | `vertices`（vtx0–vtx3 点列表） |

几何失败的实体保留基记录（类型/图层/handle/bbox）并记 `error`，
同时产生 `entity_failed` 错误（见失败语义），不中断整源。

## 图层、布局、块与 xref 边界

- 图层：逐层记录 `name/color/linetype/lineweight/frozen/locked/off`，
  按 ezdxf 层对象的属性与状态方法（`is_frozen/is_locked/is_off`）取值。
- 布局：`layouts` 列表逐布局记录 `name/entity_count/kind`
  （`modelspace`/`paperspace`）及 `is_modelspace/is_paperspace`。
- 块定义：`blocks` 逐块记录 `name/base_point/entity_count/is_xref/xref_path`，
  按定义内实体计数；**不展开嵌套块**——块内实体的 INSERT 只作为块定义
  的计数成分出现，实体明细只来自布局，不递归进入块定义。
  块明细排除布局块（`*Model_Space`/`*Paper_Space`）与匿名块
  （名称以 `*` 开头，如尺寸生成的 `*D…`、填充生成的匿名块）；
  文件自带的标准命名块（如 `_ARCHTICK` 等）如实登记。
  INSERT 引用校验的已知块名集合包含全部块（含被排除的布局/匿名块），
  避免把合法引用误报为缺失。
- `block_missing`：INSERT 引用的块名不在已知块集合时，
  在该实体记录 `block_missing=true`，并产生全局错误
  `code="block_missing"`（含 block/layout/handle/type）与源 notes，
  报告整体记 `partial`。
- XREF：块定义 `is_xref`（BLOCK 标志位 8/4）为真时登记入源 `xrefs`
  名单与块记录的 `xref_path`，INSERT 引用该块时实体记 `is_xref=true`，
  notes 明示「已登记、不展开」；xref 块内实体不进入明细。
  summary 的 `xrefs` 按 xref 块定义数计。代理对象（PROXY 类）与任何
  不在支持列表的实体只登记基记录并计入 `unsupported_types`，不解析几何。

## 失败语义

- 后端缺失：`backend_missing`（消息含 `uv sync --extra ingest`），整单失败退出码 1，不写报告。
- 索引缺失：`index_missing`；索引不可读/缺 `sources`：`index_invalid`；
  未知 `sources` 过滤器：`unknown_source`。均整单失败并给出稳定错误码。
- 源文件不存在/路径越出项目：`source_missing`/`unsafe_path`，记源级错误并跳过该源。
- 源状态非登记/非 parsed：按索引状态记 `unparseable`（无法解析类）或
  `source_unparseable` 错误并跳过，其他源继续，报告 `partial`。
- DXF 读取失败（损坏文件、索引后被改坏等）：记 `unparseable` 错误并继续其他源。
- 单实体几何解析失败：记 `entity_failed`（含 source/layout/handle/type），
  该实体保留基记录并跳过几何字段，其他实体与后续源继续。
- 不支持实体类型：计入源 `unsupported_types`（类型→数量）与 notes，
  实体基记录保留在明细中，不记错误、不静默丢弃。
- 报告状态：无错误为 `ok`，有错误为 `partial`；
  错误源的明细状态为 `error`，实体级失败源为 `partial`。

## 许可

- **ezdxf**：MIT License（PyPI 分类器 `License :: OSI Approved :: MIT License`，
  仓库 `docs/research/third-party-licenses.md` 已登记实测版本 1.4.5，
  本切片 `uv sync --all-extras` 实际安装亦为 1.4.5）。
  可随本项目分发，须在第三方声明中保留其许可与版权信息（见研究文档）。
- 不引入 DWG 或任何商业依赖；DWG 仍由索引层登记为不支持并要求提供 DXF/PDF。

## 未实现与验证边界

- DWG 未实现：没有 DWG 读取/转换链路，需先由用户导出 DXF/PDF。
- 三维实体解释未实现：3DFACE 只登记四个顶点，不解释实体面法向、
  展开曲面与实体求积；3DSOLID、面域、网格等归入 `unsupported_types` 只登记。
- 精确计量未实现：不输出长度/面积/体积等计量结论；
  DIMENSION 的 `measurement` 是 DXF 自身的标注量测值（结构登记），
  与 `scale.measurement_allowed=false` 不冲突，不得据此作工程计量。
- 标定未实现：无图框识别、已知尺寸标定、控制点拟合与比例核验；
  单位仅取 `$INSUNITS` 头自述。
- 块语义未实现：不做嵌套展开、属性块（ATTRIB）展开、动态块参数解释、
  xref 路径解析与外部文件加载。
- 尚未用真实图纸样本验证：本切片证据为 ezdxf 现场生成的合成 DXF
  与自动化测试，真实图纸的图层习惯、代理对象、损坏程度、版本差异
  （R12–R2018）仍需后续切片用真实/脱敏样本验证后方可宣称生产可用。

## 后果

- `ingest --drawings` 后形成图层/块/布局/实体四层可追溯索引，
  定位键为 `source_id + layout + handle`，供图纸分析、施工平面底图与
  后续对账切片消费；确定性抽取由本模块完成，不由模型自由改写。
- 后端缺失、损坏、缺块、单实体失败均为显式错误登记，不静默吞没；
  核心 ingest 不带 `--drawings` 时不受 ezdxf 影响（索引层既有摘要不变）。
- 计量与标定须另行切片取得证据后才可放开，不得由本 ADR 的存在推断已支持。
