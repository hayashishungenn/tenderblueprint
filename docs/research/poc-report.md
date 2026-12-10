# Phase 0 最小验证报告（PoC）

- 日期：2026-12-09
- 环境：Windows 11 10.0.26300 x64；Python 3.14.3；Typst 0.15.1；Node 26.14.0（未用于核心）；uv 0.13.13
- 字体：SimSun、SimHei、FangSong、KaiTi、Microsoft YaHei、Source Han Sans、Source Han Serif SC（本机 407 个字体族）
- 依赖：jsonschema 4.26.0、Shapely 2.2.0、pypdf 7.3.1、PyMuPDF 2.2（仅验证脚本，未声明为依赖）

## 1. 结论

| 验证项 | 结果 | 证据 |
|---|---|---|
| 中文连续排版 | 通过 | 8 页 A4，5,918 个中文字符，目录、标题编号、图表题注正常 |
| 跨页表格表头重复 | 通过 | 140 行表格跨 4 页，表头在第 3–6 页重复出现 |
| 图片/矢量图嵌入 | 通过 | SVG 施工总平面图嵌入文档与图片型页面，文字可检索 |
| 固定页面排版 | 通过 | 6 页 16:9（960.01×540 pt），KPI、左图右文、工序、进度、组织架构版式 |
| 字体嵌入 | 通过 | 两份 PDF 的字体均为嵌入子集 |
| CPM 计算 | 通过 | 15 项测试：FS/SS/FF/SF、时距、负时距、里程碑、循环、重复依赖、自由时差 |
| 几何校验 | 通过 | 7 项测试：越界、交叠、道路碰撞、净距、未标定提示、缺阈值不判通过 |
| 评分汇总 | 通过 | 13 项测试：未知项区间、封顶、互斥、父子不重复、总分不一致阻塞、舍入 |
| 项目状态与 Schema | 通过 | 9 项状态测试 + 11 项 Schema/引用测试 + 5 项 CLI 测试 |
| 全量测试 | 通过 | `uv run pytest`：273 passed, 3 skipped（含 OCR 测试；2026-12-10 本次复跑更新，最新计数见 `docs/development-status.md`） |
| OCR | 通过（可选） | Tesseract 5.5.3 + chi_sim、pdftoppm 26.10；图片与扫描 PDF OCR 测试通过，结果标记需人工复核 |
| AntV 信息图候选 | 条件通过 | 5 模板；原生 SVG 丢字；后处理后 4/5 可视与文本检索通过，详见 `antv-infographic.md` |

> v4.0+ 新增的多格式原生编辑、历史 Office 样式复刻、IFC/BIM、碰撞/净高、4D/5D 与商业软件适配未在本 PoC 范围内，均标记未实现/未验证。

## 2. 产物数据

| 文件 | 页数 | 页面尺寸 | 大小 | SHA-256（前 16 位） | 字体 |
|---|---|---|---|---|---|
| `examples/poc/out/document.pdf` | 8 | 595.28×841.89 pt（A4） | 291,551 B | `110020dccf5edf8f` | SimSun；Source Han Sans Regular/Bold，均嵌入 |
| `examples/poc/out/visual.pdf` | 6 | 960.01×540.00 pt（16:9） | 77,788 B | `7126643f03aa4d76` | Source Han Sans Regular/Bold，均嵌入 |

编译耗时（本机，冷启动单次）：Document 约 0.73 s；Visual 约 0.69 s。未做 100/300/500 页性能测试，不宣称长篇性能指标。

## 3. 验证中发现并修复的缺陷

1. **长表被 `figure` 包裹后压入单页、行间重叠。** 140 行表格在 figure 内不可跨页，Typst 挤压行高，文本重叠。修复：长表使用顶层 `table`，表题单独排版；复测表头在第 3–6 页重复。
2. **图片型 KPI 页标题被卡片遮挡。** 绝对定位的标题与从页面顶部流入的 grid 重叠。修复：改为统一内边距的流式布局；复测标题与卡片不重叠。
3. **正文误用 Heavy 字重。** 本机 `Source Han Serif SC` 仅安装 Heavy 900 字重。修复：正文优先 SimSun，标题使用 Source Han Sans；后续模板将显式检查字体字重并提示替换。

这些问题说明：仅检查“PDF 能编译”不足以验收，必须做页面渲染与结构抽检。`examples/poc/verify_pdf.py` 已记录页数、尺寸、字体嵌入、中文文本、跨页表头与预览图。

## 4. 未验证/限制

- 未测试 A3、4:3、自定义页面尺寸；未达到 30 种图片型版式（当前 6 种）。
- 未测试 100/300/500 页长篇、复杂跨页表格、公式、多栏、脚注、参考文献。
- CPM 仅整数工作日，无日历日期、多日历、资源平衡、工期压缩；不得宣称支持 MS Project/P6。
- 几何校验仅二维静态多边形/道路，不含 IFC/BIM、吊装能力、结构荷载。
- 未接入 DOCX/PDF/OCR 解析；Phase 2 实施前不得宣称可读标。
- 未做暗标身份泄露、PDF/A、字体许可的自动检查。
- PyMuPDF 仅用于本机检查，AGPL/PolyForm 许可问题未解决，不进入默认分发链路。

## 5. 复现命令

```bash
uv sync --extra dev --extra geometry --extra pdf
uv run pytest
mkdir -p examples/poc/out
typst compile --root . examples/poc/document/document.typ examples/poc/out/document.pdf
typst compile --root . examples/poc/visual/visual.typ examples/poc/out/visual.pdf
uv run python examples/poc/verify_pdf.py examples/poc/out/document.pdf examples/poc/out/visual.pdf
```

`examples/poc/verify_pdf.py` 需要本机另行安装 PyMuPDF（未列入默认依赖）；缺少时请仅使用 pypdf 做基础检查。
