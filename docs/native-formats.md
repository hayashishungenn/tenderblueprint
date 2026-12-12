# 原生可编辑格式（Phase 11）

DOCX/PPTX/DXF 原生输出与结构读回，底层直接复用 MIT 库
（python-docx 1.2.0 / python-pptx 1.0.2 / ezdxf 1.4.5，均在
`ingest`/`dev` extras）；MSPDI 码裁决与验证边界见
[adr/0049-native-editable-formats.md](adr/0049-native-editable-formats.md)。
目标软件打开验证状态：`target_software_verification=pending`
（Word/PowerPoint/AutoCAD 未做打开冒烟，MS Project/P6 未安装）。

## DOCX（docx_native）

内容模型 blocks：

```python
from tenderblueprint.interchange.docx_native import write_docx, inspect_docx

blocks = [
    {"kind": "heading", "level": 1, "text": "施工组织设计"},
    {"kind": "paragraph", "text": "正文（合成示例）"},
    {"kind": "list", "style": "bullet", "items": ["第一项", "第二项"]},
    {"kind": "table", "header": ["序号", "任务"], "rows": [["1", "准备"]], "caption": "表1"},
    {"kind": "image", "path": "图片.png", "caption": "图1", "width_cm": 12},
    {"kind": "page_break"},
]
report = write_docx(blocks, "输出.docx", options={
    "header_text": "页眉", "footer_text": "页脚", "page_number": True,
    "body_font": "宋体", "line_spacing": 1.25,
})
# 模板模式：既有 .docx 作底本追加，未触及页眉页脚/样式保留
report = write_docx(blocks, "输出.docx", template_path="模板.docx")
inspect = inspect_docx("输出.docx")  # 段落/标题级别/表格网格/图片数/页眉页脚
```

缺省样式：A4、宋体五号正文、黑体标题、首行缩进 2 字符、1.25 倍行距，
可由 `options` 覆盖。模板缺失 `template_missing`、损坏 `template_invalid`。

## PPTX（pptx_native）

```python
from tenderblueprint.interchange.pptx_native import write_pptx, inspect_pptx

slides = [
    {"title": "标题页", "subtitle": "副标题"},
    {"title": "正文页", "body": ["要点一", "要点二"]},
    {"title": "表格页", "table": {"header": ["序号", "任务"], "rows": [["1", "准备"]]}},
    {"title": "图片页", "image_path": "图片.png", "image_caption": "图1", "layout": "blank"},
]
report = write_pptx(slides, "输出.pptx")  # 16:9；slide_numbers=True 写静态页码
report = write_pptx(slides, "输出.pptx", template_path="模板.pptx")  # 母版保留、新增页
inspect = inspect_pptx("输出.pptx")  # 页数/尺寸/版式/文本/表格/图片
```

显式限制：不写动画/转场（库不支持，不伪造）；页码为静态可编辑文本。

## DXF（dxf_native）

```python
from tenderblueprint.interchange.dxf_native import write_dxf, inspect_dxf

entities = [
    {"type": "zone", "rect": [[0, 0], [4000, 3000]], "label": "A区", "layer": "ZONES", "color": 2},
    {"type": "line", "start": [0, 0], "end": [4000, 3000], "layer": "WALLS"},
    {"type": "rectangle", "corner1": [500, 500], "corner2": [1500, 1200], "layer": "WALLS"},
    {"type": "circle", "center": [3000, 2000], "radius": 400, "layer": "EQUIPMENT"},
    {"type": "text", "text": "合成示意", "insert": [600, 600], "height": 250, "layer": "TEXT"},
]
report = write_dxf(entities, "输出.dxf", layers=[{"name": "WALLS", "color": 7}])
inspect = inspect_dxf("输出.dxf")  # 单位(mm)/图层/实体类型数量/坐标/审计错误数
```

单位固定 mm（`$INSUNITS=4`）。审计 fail-closed：建模审计或落盘复审
有错误即 `audit_failed` 拒绝。计量语义：`scale.measurement_allowed=false`
（unverified），无标定证据不得置 true（`measurement_not_allowed`）；
示意坐标不得冒充精确计量。

## MSPDI / XER

- MSPDI 依赖码已裁决修正为 FF=0、FS=1、SF=2、SS=3（原 SS/SF 写反），
  证据（MPXJ RelationType、kindoflost/mspdi）与兼容影响见 ADR-0049；
  `LinkLag = lag_days * 4800`（十分之一分钟）与 `LagFormat=7`（天）一致。
- XER 保持既有最小切片（PR_FS/PR_SS/PR_FF/PR_SF 文本映射），自往返测试覆盖。
- 两者均未以真实 MS Project/P6 打开验证（pending）。

## 限制汇总

- 不写宏/修订/自动目录（DOCX）、动画/转场/SmartArt（PPTX）、
  块/XREF/DIMENSION 写入（DXF）；超界输入以稳定错误码拒绝。
- 后端缺失（未装 extras）显式 `backend_missing`，不降级冒充成功。
