# ADR-0049：原生可编辑格式（DOCX/PPTX/DXF）与 MSPDI 依赖码裁决

- 状态：已采纳（Phase 11 原生输出切片；目标软件打开验证未完成）
- 日期：2026-12-13
- 决策者：TenderBlueprint 开发

## 背景

Phase 11 要求实现 DOCX/PPTX/DXF/MSPDI XML/XER 的原生可编辑输出与
结构往返。任务书 §20 明确“能直接复用 GitHub 现成库的就直接用，不重写”；
MSPDI 侧另发现既有依赖码与公开实现冲突，须本批裁决。

## 决策

### 1. 直接复用库（不重写 OOXML/DXF 底层）

| 格式 | 库 | 版本（pyproject 已在 extras，本批不新增默认依赖） | 许可证 | 用途 |
|---|---|---|---|---|
| DOCX | python-docx | 1.2.0（`docx` 包，extras: ingest/dev） | MIT | 按内容模型生成 A4 可编辑 DOCX、读回对账 |
| PPTX | python-pptx | 1.0.2（`pptx` 包，extras: ingest/dev） | MIT | 16:9 可编辑 PPTX、模板新增页、读回对账 |
| DXF | ezdxf | 1.4.5（extras: ingest/dev/geometry 相关） | MIT | 写 DXF（图层/颜色/mm/文字样式）、`audit()` 把门、读回对账 |

- python-pptx 上游自 2024-08 后停更，已在任务说明中登记；本仓以
  pyproject 的版本范围 pin 现行 1.0.2，不引入未审查的 fork。
- 三个库均由可选 extras 提供，核心流程不强依赖；后端缺失时显式
  `backend_missing`，不返回空结果冒充成功。

### 2. 模块划分

- `tenderblueprint.interchange.docx_native`：内容模型 blocks
  （heading/paragraph/list/table/image/page_break）→ A4 DOCX；
  `inspect_docx` 报告段落序列、标题级别、表格网格、图片数、页眉页脚。
  模板模式加载既有 .docx 追加内容，未触及的页眉页脚/样式保留。
- `tenderblueprint.interchange.pptx_native`：slides 模型
  （title/subtitle/body/table/image）→ 16:9 PPTX；模板模式新增页，
  母版随模板保留；`inspect_pptx` 报告页数/尺寸/版式/文本/表格/图片。
- `tenderblueprint.interchange.dxf_native`：entities 模型
  （line/lwpolyline/rectangle/circle/arc/text/point/zone）→ DXF（mm）；
  `inspect_dxf` 报告单位/图层/实体类型数量/坐标。
  zone 为分区快捷实体，展开为矩形 + 标签文字。
- MSPDI/XER 保留既有自研生成器（ADR-0027/0038），本批只裁决 MSPDI 码。

### 3. 样式与显式限制

- DOCX 缺省中文标书样式：正文宋体五号（10.5pt）、标题黑体、
  首行缩进 2 字符、1.25 倍行距；均可由 `options` 参数覆盖。
  页眉/页脚文本与 PAGE 页码域为可选参数。
- PPTX 缺省 16:9；页码为静态可编辑文本（python-pptx 无页码字段域）。
- 显式不做：PPTX 动画/转场（库不支持，不做 XML 伪造）、SmartArt/图表、
  DOCX 宏/修订/自动目录、DXF 块/XREF/DIMENSION 写入。超界输入显式拒绝。

### 4. DXF 计量语义（沿用 ingest/drawings.py）

- 仅 `$INSUNITS` 头部单位（mm）不足以计量；报告 `scale` 恒为
  `{"status": "unverified", "units_source": "header", "measurement_allowed": false}`，
  与 drawings.py 的 `_SCALE_UNVERIFIED` 同形。
- `write_dxf(measurement_allowed=True)` 必须同时提供非空
  `calibration_evidence`，否则 `measurement_not_allowed` 拒绝；
  即便调用方给出证据，DXF 读回报告仍为 unverified/false
  （文件本身不含标定证据），仅 writer 自身报告标记
  `verified_by_caller_evidence` 并保留证据字符串备查。
- `ezdxf` audit 为 fail-closed：建模后审计、落盘后复审，任一错误
  （`errors` 非空）即 `audit_failed` 拒绝交付，不留半成品文件。

### 5. MSPDI 依赖类型码裁决：SF=2、SS=3（修正原 SS/SF 写反）

既有实现（ADR-0027）为 `{"FF":0, "FS":1, "SS":2, "SF":3}`，本批裁决为：

```python
DEPENDENCY_TYPE_CODES = {"FF": 0, "FS": 1, "SF": 2, "SS": 3}
```

证据来源（两路互相印证，均非本仓自产自读）：

1. MPXJ（github.com/joniles/mpxj）的 `RelationType` 枚举数值码为
   FF=0、FS=1、SF=2、SS=3；该库按 MSPDI 规范读写 `PredecessorLink/Type`。
2. kindoflost/mspdi（MIT，github.com/kindoflost/mspdi）的依赖类型映射
   同样为 SF=2、SS=3。本批仅复用其取值语义/局部设计（模块注释已注明
   来源），不引入该库为运行时依赖，不引入任何 LGPL 依赖。

兼容影响：

- FS=1、FF=0 未变；旧映射导出的 SS/SF 关系在真实 MS Project 中读反
  （SS→SF、SF→SS），旧文件须按新码重新导出，不得静默迁移倍率。
- 本模块自往返（写方读方共用映射）不受影响；`tests/test_mspdi.py`
  既有自往返用例通过。新增测试用原始 XML 文本断言四码、LinkLag
  （1 天 = 4800 十分之一分钟）与 `LagFormat=7` 一致，并用独立手写
  夹具（不经本模块导出）验证 Type 0/1/2/3 → FF/FS/SF/SS。

## 未实现与验证边界（不得粉饰）

- `target_software_verification=pending`：本机存在 Word/PowerPoint/
  AutoCAD 但未做打开验证（授权状态未确认、未执行自动化打开冒烟）；
  MS Project/Primavera P6 未安装。所有“生成→python-docx/python-pptx/
  ezdxf 读回”对账只证明结构自洽，不证明目标软件可正常打开/排程。
- MSPDI 码裁决只保证与上述公开实现一致；真实 MS Project 显示与
  排程结果仍待实机复验，未验证前不宣称互通通过。
- PPTX 动画/转场、DOCX 宏与自动目录、DXF 块定义写入不在本切片；
  长表在 DOCX 中依赖 Word 自身分页（内容完整性已由测试覆盖，
  分页位置未做版面验证）。

## 后果

- 调用方可生成结构可核对的原生可编辑 DOCX/PPTX/DXF 与
  （最小切片的）MSPDI/XER，畸形输入、缺模板、审计错误、非法计量
  声称均以稳定错误码拒绝。
- MSPDI 对外码已与公开实现对齐；真实软件验证完成后续在 ADR-0027
  修订记录中补录证据（软件名/版本/授权可用性/结果）。
