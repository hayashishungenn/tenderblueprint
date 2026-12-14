# C15 22G101 平法钢筋算量、翻样与定尺下料优化交付记录

基线：`0007c77`（86 计算器）。任务书：`docs/requirements/2026-12-14-rebar-takeoff-22g101-taskbook.md`。首轮提交 `31cdcfe` 后经独立代码审核（2 项 P0、8 项 P1 及若干 P2），本轮逐项整改并重新手算更新测试。

## 交付内容

新增 `src/tenderblueprint/engineering/calc/rebar_takeoff.py`，7 个计算器全部注册到 `calc/registry.py`（总计 93 个），绑定到 `standards/taxonomy.py` 的 `GB50300-02`（`rebar.foundation_takeoff` 兼绑 `GB50300-01`）节点 `calc_ids`；`structural` 学科计数 17→24。

| calc_id | 覆盖口径 |
|---|---|
| `rebar.column_takeoff` | 框架柱纵筋（底层插筋直锚/弯锚判别、中间层、顶层 12d 弯折、搭接/机械连接）与箍筋（两端加密：bottom 下端 max(Hn/3,hc,500)、其余 max(Hn/6,hc,500)；外箍+拉筋）、全截面配筋率（GB 50011 表 6.3.7-1）与含钢量校核 |
| `rebar.beam_takeoff` | 框架梁通长筋、支座负筋一排 Ln/3 与二排 Ln/4、下部筋端锚直锚/弯锚判别（直段须≥0.4laE）、腰筋（构造 15d / 抗扭复用支座锚固判别）、箍筋加密区（1 级 max(2hb,500)，其余 max(1.5hb,500)）与起步 50mm 根数公式，上下纵筋配筋率分别校核 |
| `rebar.slab_takeoff` | 双向底筋（起步 min(s/2,50) 根数公式）、支座负筋（Y 向两端延伸+竖弯段 t-2c，两端延伸带不重叠）与分布筋（dist_spacing 可配），输出 kg/m² |
| `rebar.shear_wall_takeoff` | 双排竖向/水平分布筋（配筋率乘双排 2.0，ρmin 按 GB 50011 §6.4.3 分抗震等级）、拉筋矩形/梅花布置（梅花为矩形 2 倍） |
| `rebar.foundation_takeoff` | 独立基础/承台/筏板 X/Y 向底板（及可选顶板）筋，独立基础边长≥2.5m 时两侧最外侧 2 根满长、其余 0.9*全边长；顶板固定全满长；X/Y 向配筋率分别校核 |
| `rebar.stair_takeoff` | 板式楼梯斜长与 cosα、下部受力筋（斜长+两端 laE 直锚）、上部负筋/通长筋、分布筋 |
| `rebar.cutting_stock` | 1D Cutting Stock：FFD 与 BFD 双策略确定性排样择优，横切锯缝口径（k 件 Σlen+(k−1)*kerf≤stock，余料扣 k 个 kerf），整根 length==stock 允许直用，净重/毛重/损耗率校核，展开前 10000 件上限防 OOM |

## 红线落实

- 锚固/搭接经 `_anchorage` 桥接直接复用 C12 `structural_tssd.rebar_anchorage_lap`（lab/labE/la/laE/ll/llE），本模块不重复硬编码锚固系数。
- 理论重量统一 `w = 0.00617 * d^2` kg/m，直径校验限定标准公称直径 `6,8,10,12,14,16,18,20,22,25,28,32,36,40` mm；135° 抗震弯钩单端 `1.9d+max(10d,75mm)`，180° 单端 `6.25d`，90° 弯按中心线净长口径，均在各计算器 `assumptions` 声明。
- 纯 Python 标准库，零新增强制依赖；UTF-8 without BOM；严格 `base.py` 有限数/整数/`bool` 校验，根数与件数整数校验，`check_le`/`check_ge` 判定单边超限为 fail 不抛异常；`max_waste=0` 直接构造 `CheckItem` 避免畸形利用率。
- `required_params` 与真实必填项一致（5 计算器补齐必填间距项），仅传必填项可跑通；每计算器输出按直径分级的 `rebar_schedule`、`total_weight_kg` 与单位含钢量指标。

## 验证

先以独立手算脚本（公式与实现脱钩，GB 50011/22G101 口径）逐项复算整改后金标准，再写入 `tests/test_calc_rebar_takeoff.py`（42 例）：每项含独立手算 `pytest.approx` pass、用例（柱弯锚/机械连接、梁抗扭腰筋/一级抗震加密、板分布筋间距、墙梅花+搭接、基础 include_top、楼梯通长、下料整根直用/kerf 横切/零损耗）与构造超限 fail；非法输入覆盖 NaN/Inf/bool/非正、非标准直径（如 d=15）、超定尺单段、空 demands、大 count 防 OOM 与 `required_params` 最小集契约。`tests/test_calc_report_cli.py` 注册计数 86→93 同步。

- 工程计算全套（11 文件）：279 passed。
- `scripts/docs/check_capabilities.py`：全部 PASS。
- 全量 `-m "not real_ocr"`（首轮）：2174 passed, 19 skipped, 1 deselected(real_ocr)，13 failed。13 例均为排版环境既有失败（`pdftotext -bbox` 取不到词框导致 `typography_unverified`），已用 `git stash` 回退至基线状态复测同组失败，非本次引入。

## 已知限制

- 梁两端支座等宽；板负筋仅 Y 向两端带；楼梯混凝土体积不计踏步三角，均在 `assumptions` 声明口径。
- 拉筋梅花布置按矩形 2 倍根数近似；基础 0.9 规则仅独立基础边长≥2500mm 方向底板生效。
- 键入式单体构件算量，不解析平法标注图面；未用真实项目样本验证，正式下料须按 22G101 图集与项目配筋图复核。
