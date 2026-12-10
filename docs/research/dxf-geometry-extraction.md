# DXF 图纸几何抽取实测记录

- 日期：2026-12-10
- 结论：以可选后端 ezdxf 实现 `ingest --drawings` 最小生产切片，
  合成样本中基本几何（线/多段线/圆弧/文字/标注/样条）、图层、单位
  与范围、模型/图纸空间布局均稳定抽出；嵌套块只登记、xref 只登记、
  不支持类型只登记、损坏源与后端缺失显式报错、NaN 坐标不写出伪值。
  图纸未标定，不得据此精确计量。详见 ADR-0030。

## 环境与后端

| 项 | 实测值 |
|---|---|
| ezdxf 版本 | 1.4.5（`uv sync --all-extras` 在本机安装版本；`ezdxf.__version__` 输出 `1.4.5`） |
| ezdxf 许可 | MIT License（PyPI 分类器 `License :: OSI Approved :: MIT License`，包内含 `LICENSE` 文件；仓库 `docs/research/third-party-licenses.md` 已登记 1.4.5 / MIT） |
| Python | 3.14.3（`uv sync` 选用解释器） |
| DXF 版本 | 合成样本以 `ezdxf.new(dxfversion="R2010")` 生成，读回 `dxfversion=AC1024` |
| 合成样本生成 | ezdxf 现场生成并 `saveas` 后经 `index_inputs` 索引（非真实图纸） |

## 探查要点（写码前实测）

- `$INSUNITS` 代码与 `doc.units` 对应；`ezdxf.enums.InsertUnits`
  给出全部代码（4=Millimeters、6=Meters 等），映射表按标准符号取。
- ezdxf 保存时会以布局 `dxf.extmin/extmax` 回写 `$EXTMIN/$EXTMAX`；
  且 `Vec3(0,0,0)` 为假值，起点设为零向量时范围会被哨兵值
  （`1e+20/-1e+20`）覆盖。合成样本因此把模型空间范围设为非零起点
  （如 `(-5,-5,0)` 至 `(420,297,0)`），读回头范围正确。
  模块对哨兵量级（≥1e19）的头范围按缺失记 null。
- MTEXT 的字高属性为 `char_height`（无 `height`）；height 由其取得。
- DIMENSION 无 DXF 层面的 `measurement` 属性；
  ezdxf 提供 `get_measurement()`（线性标注返回 10.0）
  与可选 DXF 属性 `actual_measurement`。模块优先前者。
- INSERT 未显式给缩放时 ezdxf 不写 `xscale/yscale/zscale` 标签，
  模块按 DXF 默认 1.0 归一。
- 块的 xref 状态在 `block_record.is_xref`（BLOCK 标志位）；
  布局判断用 `layout.is_modelspace`。
- NaN 坐标可经 ezdxf 写出并读回（文件内字面 `nan`），
  因此防护必须落在抽取与写出层，不能假设输入文件里没有 NaN。

## 合成样本与实测结果

### 1. 基本几何样本（mm）

- 样本：WALLS 图层（color=7、lineweight=35）上 LINE，
  LWPOLYLINE（首点 bulge=0.5、closed）、CIRCLE（r=2.5）、
  ARC（0°–90°、r=5）、TEXT（HELLO、高 2.5、转 15°）、
  拟合样条（3 点）、DOOR 块插入（转 30°、xscale=2）、
  线性 DIMENSION（10mm）、图纸空间 1 条 LINE。
- 结果：报告 `status=ok, errors=0`：
  - 头信息：`units={"code":4,"name":"mm"}`、`measurement=1`、
    `extents.extmin/extmax` 与设定一致（如 `-5/-5` 至 `420/297`），
    `scale={"status":"unverified","units_source":"header",
    "measurement_allowed":false}`；
  - LINE start/end、圆心半径、弧角度、文字内容/插入点/字高/旋转、
    LWPOLYLINE 点列含 bulge 且 closed、样条 degree=3/fit=3/control=0、
    INSERT block/insert/rotation 与 xscale=2.0（yscale/zscale=1.0）、
    DIMENSION dimtype=160 且 measurement=10.0，均与样本输入一致；
  - 图层 WALLS 的 color/linetype/lineweight/frozen/locked/off 正确；
  - 布局 Model 与 Layout1 并存，图纸空间直线按 `layout="Layout1"`
    登记，模型空间实体按 `layout="Model"` 登记；
  - `analysis/drawings/index.json` 的 summary 与返回值一致，
    源摘要不含 `entities`、带 `detail_path`；
    `analysis/drawings/<source_id>.json` 含完整实体明细且 ID 一致。

### 2. 其余支持实体

- 样本：POLYLINE（闭合 3 点）、ELLIPSE（major_axis=(5,0)、ratio=0.5）、
  POINT(1,2,3)、MTEXT（char_height=2、转 10°）、
  HATCH（ANSI31、1 条边界路径）、3DFACE（4 顶点）、
  控制点样条（4 控制点）。
- 结果：各类型字段与输入一致；样条读回后
  `control_point_count=4, fit_point_count=0`（DXF 原始计数），
  HATCH 的 `boundary_path_count=1`，3DFACE 顶点顺序即 vtx0–vtx3。

### 3. 块边界：嵌套、缺块、xref

- 嵌套块：INNER（含 1 圆）被 OUTER（含 1 个 INSERT 与 1 条 LINE）引用。
  结果：OUTER 登记 `entity_count=2`（只计数不展开），
  模型空间明细只有该次 OUTER 插入引用，INNER 的圆不出现在布局实体中。
- 缺块：模型空间插入未定义的 MISSING_BLK。
  结果：实体记 `block_missing=true`，全局错误含
  `code="block_missing"`（带 block/layout/handle/type），
  源 notes 含 `block_missing: MISSING_BLK`，报告 `status=partial`。
- xref 块：定义 XREF1（BLOCK 标志置 xref、xref_path=external.dxf）
  并插入模型空间。结果：块记录 `is_xref=true`、源 `xrefs` 含 XREF1、
  summary.xrefs≥1、INSERT 实体 `is_xref=true`；
  xref 块内直线不进布局明细。

### 4. 不支持类型登记

- 样本：LINE + RAY + XLINE。
- 结果：`unsupported_types={"RAY":1,"XLINE":1}`、
  summary `unsupported_entities=2`；RAY/XLINE 仍保留基记录
  （类型/handle）且 bbox 为 null（无限延伸不可算）；
  LINE 几何完整，报告 `status=ok`（登记不是错误）。

### 5. 单位映射

- `$INSUNITS=6` 时 `units={"code":6,"name":"m"}`；
  `$INSUNITS=0` 时 code=0、name=`unknown`，不猜成默认单位。

### 6. 损坏、缺失后端与确定性

- 损坏 DXF（文本冒充 .dxf）：索引层判 unparseable 后，
  抽取层记 `code="unparseable"` 并跳过，同项目正常 DXF 继续抽出；
  索引后把文件改坏再抽取，读文件阶段同样记 `unparseable`。
- 后端缺失（monkeypatch `drawing_backend_available()` 不可用）：
  抛 `DrawingExtractionError(code="backend_missing")`，
  消息含 `uv sync --extra ingest`，且不写报告；
  CLI `ingest --drawings --json` 返回退出码 1、
  JSON `code="backend_missing"`。
- 索引未生成时抛 `index_missing`，未知 `sources` 过滤器抛
  `unknown_source`，单实体几何失败（monkeypatch 令 CIRCLE 解析抛错）
  记 `entity_failed`（含 handle/type）且同源 LINE 继续抽出。
- 重复运行两次：`entity_id` 列表完全一致且无重复
  （ID 载荷含 source_id/layout/handle/type/index）。
- NaN 坐标：直线起点 x 为 NaN 时，明细中记 null、
  bbox 为 null，写出的两个 JSON 原始文本均不含 `NaN`/`Infinity` 字面。

## 自动化测试覆盖

`tests/test_drawings.py` 共 18 项测试，覆盖：基本几何/单位/范围/图层/
块/布局/产物分离、其余支持实体类型、嵌套块不展开、block_missing、
xref 登记、unsupported 登记、损坏 DXF（索引期与抽取期两种路径）、
后端缺失（API 与 CLI 两路）、索引缺失、未知源过滤、按路径过滤、
公制/unknown 单位、重复运行 ID 稳定、NaN 不写出、单实体失败不中断、
CLI JSON/文本输出、不带 `--drawings` 时行为不变、doctor 的
ezdxf 可选检查登记。样本全部由 ezdxf 现场生成的合成 DXF，
测试文件不含真实图纸。

## 限制

- 仅处理索引中已登记的 DXF；DWG 未实现（索引层登记为不支持，
  需用户导出 DXF/PDF 后再抽取）。
- 未标定：单位只取 `$INSUNITS` 头自述，`scale` 恒为 unverified，
  坐标只作结构索引与相对位置，不得作精确计量或规范合规结论。
- 不展开嵌套块、不加载 xref 外部文件、不解析属性块展开/动态块参数；
  代理对象与三维实体（SOLID/面域/网格等）只登记类型与计数。
- DIMENSION 的 measurement 为文件自带标注量测的结构登记，
  不是本模块的工程计量结果。
- bbox 依赖 ezdxf 的几何求值；无限延伸、字体缺失或求值失败的实体
  bbox 为 null，这属于显式降级信息，消费方不得把 null 当作零范围。
- 块明细排除布局块与匿名块（含尺寸生成的块），文件自带标准命名块
  会如实出现；块计数口径见 ADR-0030。
- 全部证据来自 ezdxf 合成样本；真实图纸的版本差异（R12–R2018）、
  代理对象比例、损坏形态、异常头变量组合尚未验证，
  不宣称已通过真实图纸兼容性验收。
