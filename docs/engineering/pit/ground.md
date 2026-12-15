# S89–S90 pit_ground 基坑地层与边坡稳定（筛查级）

模块：`src/tenderblueprint/engineering/calc/pit_ground.py`，`PIT_CALCS` 12 项，`calc_id=safety.pit_ground_*`，`discipline=safety`，函数签名 `func(params:dict)->CalcResult`（`base.py` 契约）。注册与 taxonomy 双向登记由 I 路（S95）统一处理，本路不改 `registry.py`/`taxonomy.py`。

既有坑类 ID 不占用：`safety.slope_stability/cantilever_pile/soil_nail_wall/gravity_retaining/confined_water_heave/excavation_dewatering/hazardous_classifier` 语义不变，旧断言（`tests/test_calc_pinming_excavation_crane.py`、`tests/test_calc_pinming_site_hazardous_svg.py`）保留不动。

## 口径（全模块统一）

- 深度自地表向下为正（m）；高程不混填。分层输入有序层表统一字段 `[{thickness_m, unit_weight_kN_m3, cohesion_kPa, friction_deg, saturated_unit_weight_kN_m3|gamma_submerged_kN_m3}]`（S86 契约，与 pit_support 同名）；兼容别名映射 `gamma_kN_m3→unit_weight_kN_m3`、`gamma_sat_kN_m3→saturated_unit_weight_kN_m3`（同给二义拒绝，手册声明映射，禁止静默双轨）。层界自 0 累计单调递增，逐层取 Ka/c/γ；水位 `water_depth_m` 为地表下水位埋深，超层表总厚或超工况深度阻断不外推。
- γw=9.81 kN/m³（全部水压/折算同值，假设明示）。未给 `gamma_sat_kN_m3` 时以天然重度代饱和重度并声明，γ′ 非正阻断。
- 水土口径 `water_soil_mode`：`split` 分算（Ka·σv′ 与 γw·h_water 分开列示，超载 q 仅进 σ′ 一次，禁止 σv·Ka+全水压重复计压）；`combined` 合算（Ka·σv，静水压不单列）。拉裂深度以上负压截零（`layer_trace.tension_crack_m`），不得全高积分。
- 限值/安全系数全部入参且防放水封底：有效限值 = max(输入, 筛查下限)（slope/土钉 1.25、隆起 1.60、重力抗倾覆 1.30/抗滑移 1.20、岩锚/预应力 1.50、挖孔桩承载 1.0），输入 0.5 等更小值不得降低下限（adf G1 复现锁定）。筛查默认值在 `assumptions` 明示为筛查默认非条文。关键待核（锁定力、承载、变形核实）抛错阻断；非恒假：cement 宽度判据缺失仅 `width_ratio_pending` 标志而不以恒假 check 冒充失败（G2）。本模块全部输出为筛查/比选级，不构成正式设计、安全签认或施工图。

## 计算项与适用域

| calc_id | 口径 | 适用域/限制 |
|---|---|---|
| `pit_ground_layered_pressure` | 分层朗肯 pa(z)、Ea 分/合算、逐工况 `cases` 与逐层 `layer_trace`（σ′ 界面双侧、拉裂深） | 水平面朗肯筛查；条文号 JGJ 120-2012 待核，正式设计须弹性地基梁复核 |
| `pit_ground_slope_planar` | 平面楔体（滑面过坡脚、80 竖条积分），滑面角搜索 25–80° 步长 1° 或入参给定角；孔压 ru 独立入参 u=ru·γz 沿滑面积分 U=∫u ds 与 N′=Wcosδ−U | <25° 浅层无限边坡须另以条分校核；有限楔体与无限边坡基准不得混用（见下对照表）；gwf 折减仅无水位/无 ru 时且明示非条文 |
| `pit_ground_slope_foldline` | 任意折线滑面 10 等宽竖条瑞典条分，超载位置 `crest/slope/all/none` 分列 | 柱顶地表平整口径（地表线须由滑面折线起点深度体现，正式设计以实际地表线复核）；条间力忽略 |
| `pit_ground_slope_circular` | 圆弧条分网格搜索：cx∈[−0.5H,1.5H]、cy∈[−0.5H,2H]，R 两档，极角步长 `search_step_deg`（2–45，≤10 推荐） | 网格过粗可能漏检浅层小弧（本基准 step 45 与 2 差约 1.5%，低敏感例见测试）；无有效弧 `non_convergent` 失败 |
| `pit_ground_pit_heave` | Prandtl Kb=(γDNq+cNc)/(q+γbH)，φ=0 时 Nq=1/Nc=5.14 特例保留 | 分母覆土以持力层 γ 估 σv（单层近似声明，须分层 σv 复核）；D/H≥0.30 为筛查构造口径非条文值 |
| `pit_ground_gravity_stability` | 分层土压积分+梯形墙形心抗倾覆/抗滑移/基底偏心；`include_base_cohesion` 开关（缺省不计） | 形心多边形复合（背矩形+趾三角，shoelace 双算一致 1.2222 例）；e_m 偏距幅值、e_signed_m/to_toe_m/pmax_side 明示符号口径；趾被动缺省 0 |
| `pit_ground_cement_soil_wall` | 水泥土墙宽高比+墙身压应力 σ=(W+Ea·tanφ底)/B 筛查 | 宽度比判据缺失标待核 `passed=False`，不硬编经验宽深比；与既有重力墙分工见模块假设 |
| `pit_ground_soil_nail_composite` | 单根抗拔 Tu=πdgLτ（全长/滑后有效段双列，τ 入参不硬编），方向折减入参 | 仅单根筛查，整体稳定须条分另核（假设声明）；L 未穿滑面（L≤span）阻断 `bond_length_insufficient`，不虚拟最小锚固 |
| `pit_ground_rock_anchor_shotcrete` | 岩石锚固 Tu=πdLbτr·km、喷面承压与厚度筛查 | τr/km 入参待核（岩石分类待核）；间距仅记录非通过判据，与关键待核区分 |
| `pit_ground_prestressed_anchor` | 抗拔 Tu 与截面 Nu 取小、锁定力比校核 | 锁定力缺失关键待核 `passed=False`（raise 或失败项，与变形接口口径统一）；自由+锚固=总长须一致 |
| `pit_ground_manual_dug_pile` | 纯混凝土截面 σ + 分层侧摩端承 Q=Σπd·h·qs+qp·A端（或已核实外部接口） | 外部 `existing_capacity` 须 `capacity_source`+`verified=True` 否则阻断；未给承载路径待核 `passed=False`；深度阈值入参与危大路由口径一致；qs≥0、负摩阻须单独工况 |
| `pit_ground_deformation_interface` | 量测值（_mm/_m 二选一）≤限值比对 | 只校核不预测：缺限值/缺来源/`verified≠True` 均 `missing_param/unverified_result` 阻断；Peck 高斯 20/12.131/2.707 仅数值锚点例，代码不以经验槽模型冒充预测 |

## 手算锚点（独立推导，复核复算）

- A 干朗肯：Ea=131.518、za=1.5868、pa(3−)=12.472/pa(6)=57.682。
- B 分算（γw=9.81）：Ea_total≈344.92（Ea_earth 222.29+Ea_water 122.63），界面总压两层不得双算至 61.18。
- C 有限楔体 given30° 干 Fs≈1.4857、ru=0.2 Fs≈1.3176；无限斜面竖深基准（β30 z3 γ18 c10 φ20 干 1.0581、ru0.2→0.9320；ru 口径 u=ruγzcos²β）与有限楔体口径不同，并列登记禁止混用。
- D Prandtl Kb=2.9588（Nq6.3994/Nc14.8347），φ=0 Kb=0.6828 不通过。
- E 重力墙：形心 1.2222、Kov=1.6176、Ks(c=0)=0.9783、含 c 1.3043、e 0.5333 脱开 pmax=171.43/pmin=0、pmax_side=toe。
- F 土钉：全长 47.12、有效 1.8m 14.14、钢筋 59.31； span 口径 L_eff=L−span。
- G 挖孔桩：Q=1696.46（侧 1068.14+端 628.32）。
- H 接口：12.131mm≤20mm 仅比对，verified 闭锁。

## 未覆盖/待核

- 条文号与经验系数表（土压修正、锚抗拔、宽深比）未逐条核原文，全部标待核；地方标准与地勘参数由项目入参给出，本专项只用合成脱敏数据。
- 弹性地基梁/有限元内力、三维渗流、降水耦合沉降、动力地震、监测反馈不在本模块（阻断或接口），见任务书 S86–S95 §8–9。
- foldline 柱顶地表平整与 circular 柱顶口径差异、circular 低敏感算例的浅弧漏检专项算例待复核补充（step 对照已在测试如实记录）。
