# S99 视觉样式 profile（PPTX 模板取样与样式提取）

本文件是 S99 交付契约：下游 S100（Typst 16:9 编排）与 S101（可编辑 PPTX）
以 profile v1 为唯一上游样式参数，无 profile 时走既有 31 版式与 5 主题默认
路径。本文件不含任何真实模板文件名、正文、图片或路径。

## 范围与文件

| 文件 | 作用 |
|---|---|
| `src/tenderblueprint/ingest/visual_profile.py` | profile v1 纯契约：校验、归一化、降级规则 |
| `src/tenderblueprint/ingest/pptx_style.py` | 逐页流式脱敏统计；旧 `extract_pptx_style` 入口保留 |
| `scripts/visual_profile.py` | 全量扫描 CLI（进程环境变量读输入根） |
| `tests/test_s99_visual_profile.py` | 合成负例与契约测试 |

## 输入与隔离

- 输入根只从进程环境变量 `TB_VISUAL_TEMPLATE_ROOT` 读取。缺失时脚本报错
  退出（exit 2），不猜测路径、不回退任何硬编码位置。
- 仅 Windows pwsh7、UTF-8。脚本递归枚举 `.pptx`，跳过重解析点
  （junction/symlink）与云端占位文件（offline 属性）；跳过计数列入台账。
- 只读源文件，不改源、不下载、不 OCR、不触发 Office 宏或外链；不读取
  备注/演讲者笔记正文与图片像素。
- 输出限 `D:/tenderblueprint/out/visual-s99-s102/S99/` 下的
  `ledger.json`（匿名台账）与 `profile.json`（样式参数）。仓库内不存放
  私有扫描产物；合成样例只在测试与文档中出现。

## profile v1 契约

单位统一为 pt，颜色为 `#RRGGBB`。

```json
{
  "version": 1,
  "canvas": {"unit": "pt", "width": 960.0, "height": 540.0},
  "margin": {"top": 34.0, "right": 34.0, "bottom": 34.0, "left": 34.0},
  "colors": {"primary": "#12304A", "text": "#3D4B5A", "background": "#FFFFFF"},
  "fonts": {
    "title": ["Source Han Sans", "Noto Sans SC", "SimHei"],
    "body": ["Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans"]
  },
  "grid": {"columns": 12, "gutter": 14.0}
}
```

字段口径：

- `version` 必为 1；缺失降级标注后按 1 处理，其它值报错。
- `canvas`：`unit` 仅 `pt`，`width/height` 为正数 pt。契约画布
  960×540；与 16:9 之差在 ±1pt 内视为契约画布（`33.867cm` 换算为
  960.009pt 在容差内）。非 16:9 不得拉伸成 960×540，上层须据
  `aspect` 降级或报错。
- `margin` 四边 pt，非负；缺失标 `margin.*.missing->default`。
- `colors.primary/text/background` 为 `#RRGGBB`；缺失标降级。
- `fonts.title/body` 为字体名数组（回退链）。主题占位
  （`+mn-lt/+mj-lt` 等）不得当真实字体写入，归一化时剥离并标注。
- `grid.columns` 正整数，`grid.gutter` 非负 pt；缺失标降级，不猜值。

校验分级：结构非法（负边距、非 `#RRGGBB`、`columns<=0`、非 pt 单位等）
抛 `ProfileError`，不静默修正；缺项按默认降级并在返回的 `degraded`
清单中逐项标注。`validate_profile` 只报不改，供调用方区分“未传样式”
与“空对象”。

## 统计口径（脱敏台账）

每份文件按扫描顺序匿名 ID（`anon-0001`…）追溯，台账只含以下枚举与
数值：画布 pt/cm、宽高比归类、总页数、声明版式与用过的版式、母版总数
与用过的母版数、主题色（已应用变换的显式标注）、直写字体/字号计数、
按角色×来源层级（direct / placeholder_inherited）的字体明细、形状/
图片/图表/表格计数与面积占比、占位符计数、几何指纹。

无法解析项单列：空文件、截断 zip、缺 `presentation.xml`、主题缺失等
按 `error_class` 分类，错误文本脱敏（不含盘符、文件名与 URL）。

主题色：读取 `clrScheme` 的 `srgbClr` 并对 tint/shade/lumMod/lumOff/
satMod 做确定性变换（alpha 不改变显示色）；`sysClr` 无映射时仅
`window/windowText` 给出黑白近似并标注 `sysClr_unmapped`；未知变换标
`transform_unverified`，不断言精确等值。

同源重复：几何指纹（宽高比、画布、母版数、对象计数与面积比）分组，
只用于“同源枚举”，不合并匿名 ID；不使用正文 hash。

## 下游入口契约（S100 / S101）

页面单计划为真相源：`typesetting.delivery.build_visual_pages` 产出的
`list[dict]` 以稳定页序供两条链路共用。样式为可选参数：

```python
# Typst（S100 typesetting/album.py）
render_main_typ(pages, *, profile=None, ...)   # profile=None 走既有默认
render_page_typ(page, *, profile=None)

# 可编辑 PPTX（S101 interchange/visual_pptx.py）
write_visual_pptx(pages, output_path, *, profile=None, asset_root=None, mode="bid")
# 述标为 mode="presentation"，与投标版备注分离
```

S99 只定义参数与值域，不改动上述入口实现（分工边界）。

## 运行

```powershell
$env:TB_VISUAL_TEMPLATE_ROOT = "<本机模板根>"
uv run python scripts/visual_profile.py --output D:/tenderblueprint/out/visual-s99-s102/S99
uv run pytest tests/test_s99_visual_profile.py -q
```

## 已知限制

- SmartArt、动画、转场未解析；外链关系仅计数不回显目标。
- 页边距/网格无 PPTX 直接观测字段时按降级默认标注，不冒充实测。
- 主题字体占位（`+mn-lt` 等）保留在统计明细中标注来源层级，
  profile 候选链中剥离；真实字体展开需下游按主题字体表处理。
- 非 16:9 样本只计数与标注，不进入候选样式。
