# C15 22G101 平法钢筋算量、翻样与定尺下料优化交付记录

基线：`0007c77`（86 计算器）。任务书：`docs/requirements/2026-12-14-rebar-takeoff-22g101-taskbook.md`。

## 交付内容

新增 `src/tenderblueprint/engineering/calc/rebar_takeoff.py`，7 个计算器全部注册到 `calc/registry.py`（总计 93 个），绑定到 `standards/taxonomy.py` 的 `GB50300-02`（`rebar.foundation_takeoff` 兼绑 `GB50300-01`）节点 `calc_ids`；`structural` 学科计数 17→24。

| calc_id | 覆盖口径 |
|---|---|
| `rebar.column_takeoff` | 框架柱纵筋（底层插筋直锚/弯锚判别、中间层、顶层 12d 弯折、搭接/机械连接）与箍筋（加密区 max(Hn/6,hc,500)、外箍+拉筋）、含钢量与配筋率校核 |
| `rebar.beam_takeoff` | 框架梁通长筋、支座负筋一排 Ln/3 与二排 Ln/4、下部筋端锚直锚/弯锚判别、腰筋（构造 15d / 抗扭取 la）、箍筋加密区（1 级 max(2hb,500)，其余 max(1.5hb,500)）与起步 50mm 根数公式 |
| `rebar.slab_takeoff` | 双向底筋（起步 min(s/2,50) 根数公式）、支座负筋（延伸+竖弯段）与分布筋，输出 kg/m² |
| `rebar.shear_wall_takeoff` | 双排竖向/水平分布筋（含可选竖向搭接 llE）、拉筋矩形/梅花布置（梅花为矩形 2 倍） |
| `rebar.foundation_takeoff` | 独立基础/承台/筏板 X/Y 向底板（及可选顶板）筋，独立基础边长≥2.5m 时外侧第一根满长、其余 0.9L 构造选项 |
| `rebar.stair_takeoff` | 板式楼梯斜长与 cosα、下部受力筋（两端 laE 直锚）、上部负筋/通长筋、分布筋 |
| `rebar.cutting_stock` | 1D Cutting Stock：FFD 与 BFD 双策略确定性排样择优，单段超定尺报错拒绝，净重/毛重/损耗率校核 |

## 红线落实

- 锚固/搭接经 `_anchorage` 桥接直接复用 C12 `structural_tssd.rebar_anchorage_lap`（lab/labE/la/laE/ll/llE），本模块不重复硬编码锚固系数。
- 理论重量统一 `w = 0.00617 * d^2` kg/m，直径校验限定标准公称直径 `6,8,10,12,14,16,18,20,22,25,28,32,36,40` mm；135° 抗震弯钩单端 `1.9d+max(10d,75mm)`，180° 单端 `6.25d`，90° 弯按中心线净长口径，均在各计算器 `assumptions` 声明。
- 纯 Python 标准库，零新增强制依赖；UTF-8 without BOM；严格 `base.py` 有限数/整数/`bool` 校验，根数与件数整数校验，`check_le`/`check_ge` 判定单边超限为 fail 不抛异常。
- 每计算器输出按 `diameter_mm/grade/item_name/single_length_mm/count/total_length_m/weight_kg` 分级的 `rebar_schedule`、`total_weight_kg` 与单位含钢量指标；`cutting_stock` 另输出 `bars` 排样方案与 `stock_bar_count`。

## 验证

先以独立手算脚本（公式与实现脱钩）复算 7 项金标准，再写入 `tests/test_calc_rebar_takeoff.py`（31 例）：每项含独立手算 `pytest.approx` pass、用例（含弯锚、梅花+搭接、直锚、通长楼梯、kerf）与构造超限 fail；非法输入覆盖 NaN/Inf/bool/非正、非标准直径、超定尺单段、空 demands 等。`tests/test_calc_report_cli.py` 注册计数 86→93 同步。

- 工程计算全套（11 文件）：270 passed。
- `scripts/docs/check_capabilities.py`：全部 PASS。
- 全量 `-m "not real_ocr"`：2174 passed, 19 skipped, 1 deselected(real_ocr)，13 failed。13 例均为排版环境既有失败（`pdftotext -bbox` 取不到词框导致 `typography_unverified`，`test_typography.py` 11 例 + `test_benchmark_hvac.py` 1 例 + `test_document_components.py` 1 例），已用 `git stash` 回退至基线状态复测同组失败，非本次引入。

## 已知限制

- 柱加密区中间层两端加密、底层/顶层一端加密；梁两端支座等宽；板负筋仅 Y 向两端带；楼梯混凝土体积不计踏步三角，均在 `assumptions` 声明口径。
- 拉筋梅花布置按矩形 2 倍根数近似；基础 0.9 规则仅独立基础边长≥2500mm 方向生效。
- 键入式单体构件算量，不解析平法标注图面；未用真实项目样本验证，正式下料须按 22G101 图集与项目配筋图复核。
