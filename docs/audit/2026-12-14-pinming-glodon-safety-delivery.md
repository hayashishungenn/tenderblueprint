# C6–C10 品茗云安全 + 广联达全功能施工安全计算矩阵交付记录

基线：`d083d07`。任务书：`docs/requirements/2026-12-14-pinming-glodon-full-safety-calc-taskbook.md`。

## 独立审核整改（13 项 P0 + 19 项 P1）

首轮提交 `2cff507` 经独立代码审核发现 13 项 P0 与 19 项 P1，本节记录逐项修复口径（金标准已用独立手算值重新核准，禁用旧错值）：

- **危大判定（31 号文附件一/二逐项核准）**：钢结构满堂单点 `7.0kN`、落地架 `24m/50m`、悬挑架全部危大且分段 `≥20m` 超危大、爬架提升 `≥150m` 超危大、非常规起重 `≥10kN` 危大/`≥100kN` 超危大、幕墙安装本身危大且 `≥50m` 超危大、钢结构跨度 `≥36m`/网架索膜跨度 `≥60m` 超危大（拆分 `space_frame_span_m`）、暗挖全部超危大、挖孔桩 `≥16m` 超危大、起重安拆不论高度至少危大；消除恒真等级校核。
- **临水**：`q1/q2` 改 `/86.4`、面积 `≥5万` 且 `Qprod≤q5` 时 `Q=q5+0.5·Qprod`、消防引用改 `GB 50720-2011`、拼写 `Hazen-Williams`、恒真项改实配管径/扬程/容积双向校核。
- **挠度与卸料**：围墙立柱与卸料主梁挠度分母去除多余 `×1000`；卸料主梁线荷载改半宽 `q·width/2`。
- **爆破**：萨道夫斯基 `v` 由 `mm/s÷10` 换算为 `cm/s` 代入。
- **十字梁**：精确 `I_x=(B·L³−(L−B)·B³)/12`、`W_x` 与核心区 `W_x/A` 校核偏心。
- **SVG**：`_bars_svg` 去双重引号、利用率有限数清洗（NaN/Inf 归 0）；基础图 `is not None` 取值；CLI 简图异常包 `CalcCliError`。
- **升降机**：缺省 `fak=150`、顶板须显式容量、计基础自重、底座外缘悬臂弯矩、`foundation_load_kPa` 接入叠加。
- **地锚**：查钢丝绳库校核跑绳 `Ks≥6.0`、水平分力改 `F·cos30°`、抗滑独立被动+摩阻计算。
- **排桩**：被动面去坑外土重/超载、主动全桩长积分（扣拉裂深度）并修正梯形重心、圆桩 `Mcap=0.38·As·fy·d_eff`、抗隆起 Prandtl `Nq=Kp·exp(π·tanφ)` 且分子去 `q·Nq`（JGJ 120 §4.2.3）。
- **挡墙**：梯形重心修正 `H·(2·top+bot)/3(top+bot)`、偏心直用 `e=(M_res−M_over)/W`、受拉按全截面弹性负值侧验算。
- **P1**：死参数逐一接入或移出白名单（`ft_MPa` 可选覆盖、`wall_length_m` 入柱数、`flow_m3_h` 入管速、`tower_height_m` 入附着道数、`pouring/column_height` 入侧压、`grouting_radius_m` 入浆体直径、`water_depth_m` 入等效水头）；`pit_level` 先有限后转 int；`vertical_load` 用 `positive`、动载下限 `1.0`；碗扣可选牌号真读 `f/fy`、门架 `N` 不乘 `k` 且 `pbase` 不重复叠加、吊篮挠度补均布项、贝雷 `[Q]=490.5` 与平行移轴 `I`、木方非矩形显式报错、高宽比改 `h/min(梁宽)`、回顶扩散改板中面 `h_s·tan`；边坡扩圆心域按弧交点分条且超载仅平台、土钉仅滑面后有效段、承压水去恒真降深项；桩基 45° 对角、冲切 `π(d+h0)` 与缺省桩径 600、柱边弯矩/单侧剪力/非工作校核、附着单栓由 `Nmax` 导出；防护棚冲击不折半、围墙偏心基底压、泵送弯管 `9.0m/个` 并计垂直摩阻；`taxonomy↔registry` 双向 `calc_ids` 同步。

## 交付内容

新增 27 个确定性计算器（安全计算器 9 → 36，全仓 33 → 60），按子领域拆分六文件，仅用标准库，零新增强制依赖：

| 模块 | 文件 | 计算器 |
|---|---|---|
| C6 | `src/tenderblueprint/engineering/calc/safety_scaffold.py` | `scaffold_bowl`、`scaffold_portal`、`climbing_scaffold`、`suspended_basket`、`unloading_platform` |
| C7 | `src/tenderblueprint/engineering/calc/safety_formwork.py` | `formwork_beam`、`formwork_column`、`formwork_wall`、`basement_roof_reshore`、`bailey_beam` |
| C8 | `src/tenderblueprint/engineering/calc/safety_excavation.py` | `slope_stability`、`cantilever_pile`、`soil_nail_wall`、`gravity_retaining`、`confined_water_heave` |
| C9 | `src/tenderblueprint/engineering/calc/safety_crane.py` | `tower_crane_pile`、`tower_crane_crossbeam`、`tower_crane_attachment`、`hoist_foundation`、`dual_crane_lift`、`ground_anchor_winch` |
| C10 | `src/tenderblueprint/engineering/calc/safety_site.py` | `temp_water_supply`、`protection_shed`、`temp_wall_wind`、`concrete_pumping`、`blasting_safety`、`hazardous_classifier` |
| 简图 | `src/tenderblueprint/engineering/calc/diagram.py` | `render_calc_diagram_svg`（梁类受力简图 / 基础压力分布 / 基坑剖面 / 利用率条形图） |

注册与分类：`registry.py` 注册至 60 个；`standards/taxonomy.py` 将 27 个新计算器绑定到 WD-01～WD-07 节点 `calc_ids`；`cli.py` 新增 `calc --out-svg`（与 `--out-json/--out-md/--out-typ` 共存）。

## 红线落实

- 数值校验统一 `positive/non_negative/ranged/check_le/check_ge`，整数计数显式校验整数并排除 `bool`；材料库查询统一捕获转 `EngineeringCalcError` 稳定错误码。
- 轴压稳定统一 `base.phi_stability`（GB 50017-2017 附录 D 含 `fy` 解析式），双轴取大长细比/小稳定系数；钢丝绳安全系数按工况取下限（吊篮 ≥9.0、卸料平台 ≥8.0、悬挑架 ≥6.0）；角焊缝 `ffw` 按 GB 50017 表 4.4.5（既有口径复用）。
- 无白名单死参数（`reject_unknown` 全量参与计算或校验）、无恒真校核（截断量不与自身阈值比较）；SVG 文本/属性先截断再 `escape`/`quoteattr`。
- 全部文件 UTF-8 without BOM；未运行 `real_ocr` 测试。

## 公式适用边界（筛查口径，正式设计须按规范复核）

- 脚手架类：横杆简支均布、门架高度阶梯系数、爬架单机位利用率 ≤0.80、防坠冲击给定输入比对。
- 模板类：侧压力 `t0=200/(T+15)` 双式取小；主背楞跨度缺省墙高/2（可给 `main_rib_span_m`）；回顶轮压 45° 扩散、冲切 `0.7·beta_h·ft·um·h0`；贝雷组合 `[M]/[Q]/I` 为 321 标准组合筛查值。
- 基坑类：瑞典条分 10 条 + 圆心 5×4 网格搜索；朗肯黏性土 `2c√K` 折减；土钉 `τ` 经验下限；重力墙基底梯形/脱开分布；抗突涌降深反算。
- 起重类：四桩 `N/n ± M/(2s)`、桩式抗弯近似 `Mu` 接口可覆盖（`mu_kNm`）；附着力偶 `M/s`；升降机动载 2.0；双机杠杆分配 `K1=1.1/K2∈[1.0,1.25]`；地锚牵引角 30° 筛查。
- 现场类：临时用水消防下限按场地面积阶梯、泵扬程 Hazem-Williams；围墙风振 1.5、力臂缺省 0.12m（可给 `overturn_arm_m`）；泵送换算系数（弯管×3m 等）；爆破萨道夫斯基 + 飞石/空气波下限；危大判定边界含界值计入上一等级，专家论证仅超危大触发。

## 测试

- 新增三文件：`test_calc_pinming_scaffold_formwork.py`（C6 5 + C7 5）、`test_calc_pinming_excavation_crane.py`（C8 5 + C9 6）、`test_calc_pinming_site_hazardous_svg.py`（C10 6 + 阈值边界矩阵 + SVG 注入/CLI），共 59 例，全部手算 `pytest.approx` 金标准 pass + 超限 fail + 非法输入（NaN/Inf/bool/负数）反例。
- `test_calc_report_cli.py` 注册计数断言同步 33→60、安全 9→36。
- 全量 `-m "not real_ocr"`：2082 tests、0 failures、0 errors、48 skipped（JUnit 实测，退出码 0，含新增升降机最小参数用例 1 例）；`scripts/docs/check_capabilities.py` 全部 PASS。
