# V6.0 施工安全书图试算验收

2026-12-25，在 main 基线 `ffdbc951` 上验证[任务书 1.1.0](../requirements/2026-12-25-品茗云安全逐项对标开发任务书.md)的本地合成试算与输出功能。同版品茗参数、过程、数值和图纸均待实测。保留工程专业签认要求，全部整包的 construction_use_allowed 均为 false。

## 验收范围

|范围|合成入口|计算书页数|A3 图数|输入字段数|检查项|超限样例|
|---|---:|---:|---:|---:|---:|---:|
|脚手架|56|181|84|531|220|3|
|模板支撑|64|210|108|604|286|2|
|基坑围护|11|35|24|133|38|3|
|降排水|4|13|4|36|17|0|
|合计|135|439|220|1,304|561|8|

135 个目录号分别运行 1 份合成输入。共用算法分支按实际模型标为局部试算。参数数按展开后的叶字段累计。工程警示与软件执行状态分开统计。

|目录号|样例触发项|计算值|输入或模型限值|
|---|---|---:|---:|
|PM01-003|箍筋间距|200 mm|150 mm|
|PM01-004|水平杆抗弯应力|259.506 MPa|205 MPa|
|PM01-050|锚固拉力|9.6 kN|8 kN|
|PM02-002|梁弯矩幅值|80 kN·m|60 kN·m|
|PM02-051|底部锚固拉力|94.5 kN|32 kN|
|PM05-003|第三步挡板弯矩|2.703 kN·m|2 kN·m|
|PM05-004|最小安全系数|0.616945|1.25|
|PM05-008|最小安全系数|1.024615|1.25|

PM05-004、007、008 的既有专业阻断继续有效。圆弧与折线条分涉及滑动方向、分层取值与离散方式，平面滑面涉及地下水折减。其余 132 项为待核。任务书其余 152 项尚未接入整包。未验证地区默认值、完整节点承载及卸荷、整体稳定、楼盖冲切、被动土区与坑底稳定、任意井位降深等值线、DWG 编辑和方案联动。图纸为参数化试算图，部分只表达单构件或计算简图。

## 本机验证

- Python 3.14.3，uv 0.13.14，Typst 0.15.1，ezdxf 1.4.5，pypdfium2 5.15.2。离线构建 wheel，SHA-256 为 `aedfc8d4bc0fe5c680fa71e001da9444580085e359deb6e4ebd2bd621fb91161`。备份旧安装后，使用 uv tool 将当前用户的 tenderblueprint 0.1.0 原位更新至同版本本次构建，包含 safety-bundle。
- `python scripts/safety_parity/verify.py --scope core --synthetic --generate --out out/parity/v6-final-core` 对 135 组逐包校验指针、输入摘要、状态、图纸构件编号、DXF 坐标、页码及预览。另用 PDFium 逐页渲染 439 页 A4 和 220 页 A3，检查图幅、空白页、边缘墨迹及报告警示。抽查封面、立面、横剖、节点和内力图。未逐页人工签认。
- `python scripts/safety_parity/accept_cli.py --out out/parity/v6-final-holdout` 需指定新目录。从临时工作目录调用已安装程序，独立按手算值复核，7 次成功出图和 1 次预期拒绝。地基改楼板，拉结 9 处改 18 处，支点反力 9.3 kN。三跨共柱总反力 40.23 kN，分柱按偏心力矩平衡核对。均质干坑固端弯矩 768 kN·m，变水位后合力 148 kN，桩长保持 11 m。错误桩长使本次指针失效，历史包保留，修正后可重建。另从安装入口确认栏杆锚固超限。
- AutoCAD 2024 Core Console 24.3.61.0 对 220 张合成 DXF 和 14 张留验 DXF 的副本逐张读取，LINE 数与模型相符，均有原生 DIMENSION，INSUNITS 为 4。未进行纸质打印和客户图框验收。
- 对隔离副本分别改动审核值、SVG 构件号、DXF 坐标、报告索引页、施工许可、PDF 摘要、发布状态，7 类破坏均被拒绝。缺少参考根运行 `--scope all` 返回 1，135 项缺实测、152 项未接入，均未标记匹配。
- 独立验收采用隔离 CLI、手算基准与不同读回工具，未另派人员或代理。完整验收数据留在本机 `out/parity/`，包括 `书图逐项验收.csv`、`cad-all/synthetic.csv`、`final-holdout.log`、`negative.log` 和 `final-tests.xml`。未安装或启动品茗。

## 回归记录

专项 `python -m pytest tests/safety_parity -q -o addopts=` 166 项通过。设置 `S48_RUN_FRESH_INSTALL=1` 和 `UV_OFFLINE=1` 另跑 `tests/test_s48_wheel_install.py`，包内容与仓外全新安装演练 2 项通过，单独计数。

```powershell
.venv/Scripts/python.exe -m pytest -m "not real_ocr" --deselect=tests/test_book_routing.py::test_real_config_readonly_smoke_counts_and_hash -o addopts= -q -rsf --tb=short --junitxml=out/parity/final-tests.xml --durations=8
```

最终全仓回归收集口径 3,157 项，3,147 通过，0 失败，8 跳过，2 项按任务书排除。专项 166 项全部执行。跳过项涉及 PyYAML 及隔离环境、已装 MPXJ 的缺依赖分支、缺真实 MPP 和 DWG 样例、外部 PPTX、长篇压力样例和默认关闭的全新安装演练。真实 OCR 与私有目录固定计数检查保持暂停。

两项既有目录联接测试出现 Windows 子进程输出 UTF-8 解码警告。另用 `python -m pytest tests/test_install.py -q -o addopts= -W error::pytest.PytestUnhandledThreadExceptionWarning` 复跑 55 项通过，未重现警告。未改动既有安装测试。

本次通过本地试算及书图软件验收。品茗逐式一致性、完整专业验算和正式交付均待核。
