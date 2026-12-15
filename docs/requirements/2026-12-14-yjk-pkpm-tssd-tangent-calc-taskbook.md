# 2026-12-14 盈建科 / PKPM / 探索者结构 / 天正 CAD 全专业工具箱计算任务书（C11–C14）

前置任务书：C1–C5（33 计算器）与 C6–C10（品茗云安全 + 广联达 27 计算器，累计 60 计算器）。

## 一、建设目标

补齐国内工程设计与施工深化四大常用工具软件——**盈建科（YJK）、PKPM、探索者结构（TSSD）、天正 CAD（TArch 建筑 / THvac 暖通 / TWT 给排水 / TElec 电气）**——在施工方案复核、图纸深化、变更代换与报审计算书中最常用的 **26 个单体构件与专业工具箱计算器**，使全仓工程计算器总计达到 **86 个**（明确声明：构件级与规范单体工具箱不替代整楼三维有限元主程序建模分析）。

## 二、硬性红线（沿用 C1–C10 审核标准）

1. 零新增强制第三方依赖（纯 Python 标准库），文件统一 UTF-8 without BOM，显式 `encoding="utf-8"`。
2. 所有数值参数使用 `base.py` 有限数校验，禁止 `bool`/`NaN`/`Inf`/除零；全部使用 `check_le`/`check_ge`（禁止反向 `check_le`）；禁止白名单死参数与恒真校核。
3. 所有计算器注册到 `calc/registry.py` 并绑定到 `standards/taxonomy.py` 对应国标节点 `calc_ids`；支持 `report.py`（Markdown/Typst 安全转义）与 `diagram.py`（SVG 简图）及 CLI `calc` 子命令。
4. 每个新计算器均须编写**独立手算数值的 `pytest.approx` 金标准 pass + 超限 fail + 非法输入拒绝**单测（严禁 `or True` 等假断言），不运行 `real_ocr` 测试。

---

## 三、分模块实施清单（C11–C14，共 26 个计算器）

### C11：盈建科（YJK）& PKPM 构件、地基与抗震工具箱（`src/tenderblueprint/engineering/calc/structural_rc.py`，7 个）

1. **`structural.rc_beam_flexure_shear`**（混凝土矩形梁正截面受弯与斜截面受剪，`GB 50010`）
   - 联动混凝土与钢筋强度表，计算相对受压区高度 $\xi \le \xi_b$、所需受拉纵筋面积 $A_s$ 与最小配筋率 $\rho_{min}$、斜截面受剪截面限制条件与箍筋配箍率 $A_{sv}/s$。
2. **`structural.rc_column_eccentric`**（混凝土矩形偏心受压柱，`GB 50010` + `GB 50011`）
   - 判别大小偏心受压（$\xi \le \xi_b$）、计算对称配筋 $A_s = A'_s$ 与最小配筋率、校核抗震轴压比 $\mu_N = N / (f_c b h) \le [\mu_N]$。
3. **`structural.rc_crack_deflection`**（混凝土受弯构件裂缝宽度与长期刚度挠度，`GB 50010`）
   - 按准永久组合计算钢筋应力 $\sigma_{sq}$、裂缝间纵向受拉钢筋应变不均匀系数 $\psi$、最大裂缝宽度 $w_{max} \le [w_{max}]$；计算短期刚度 $B_s$、长期刚度 $B$ 与最大挠度 $f \le L_0 / 200$（或规范限值）。
4. **`structural.rc_punching_shear`**（板柱节点/楼板局部荷载/独基受冲切承载力，`GB 50010`）
   - 计算冲切临界截面周长 $u_m$、有效高度 $h_0$、截面高度影响系数 $\beta_h$，校核 $F_l \le 0.7 \beta_h f_t \eta u_m h_0$（含配置抗冲切箍筋/弯起筋选项）。
5. **`structural.masonry_bearing`**（砌体受压、局压与墙柱高厚比，`GB 50003-2011`）
   - 计算高厚比 $\beta = H_0 / h \le \mu_1 \mu_2 [\beta]$、受压承载力影响系数 $\varphi$ 与受压承载力 $\varphi f A$、梁端局部受压承载力 $\gamma f A_l$。
6. **`structural.shallow_foundation`**（浅基础地基承载力修正与软弱下卧层扩散，`GB 50007-2011`）
   - 计算深度宽度修正后承载力特征值 $f_a = f_{ak} + \eta_b \gamma (b-3) + \eta_d \gamma_m (d-0.5)$、基底最大/平均压力、压力扩散角 $\theta$ 传至软弱下卧层顶面的附加压力 $p_z + p_{cz} \le f_{az}$。
7. **`structural.seismic_base_shear`**（底部剪力法与楼层最小剪重比校核，`GB 50011-2010`）
   - 根据设防烈度（6/7/8/9 度）、设计地震分组与场地类别计算特征周期 $T_g$ 与地震影响系数 $\alpha_1$，计算底部总剪力 $F_{Ek} = \alpha_1 G_{eq}$ 及剪重比 $\lambda = F_{Ek} / G_{eq} \ge \lambda_{min}$。

---

### C12：探索者结构（TSSD）施工深化与钢节点工具箱（`src/tenderblueprint/engineering/calc/structural_tssd.py`，7 个）

8. **`structural.rebar_anchorage_lap`**（钢筋锚固与搭接长度，`22G101-1` / `GB 50010`）
   - 内置 `HPB300 / HRB400 / HRB500` 与 `C20–C60` 标准参数，计算基本锚固 $l_{ab} = \alpha (f_y / f_t) d$、抗震锚固 $l_{abE} = \zeta_{aE} l_{ab}$、修正后锚固 $l_a/l_{aE}$（含直径 $>25$、环氧涂层、保护层厚度修正）及按搭接百分率（25%/50%/100% 对应 $\zeta_l = 1.2/1.4/1.6$）计算的搭接长度 $l_l/l_{lE}$。
9. **`structural.rebar_substitution`**（施工现场钢筋等强/等面积代换校核，`GB 50010`）
   - 计算原配筋与代换配筋面积比与承载力比（等强 $A_{s2} f_{y2} \ge A_{s1} f_{y1}$ / 等面积 $A_{s2} \ge A_{s1}$）、代换后实际配筋率 $\ge \rho_{min}$ 及净距/最大间距校核。
10. **`structural.two_way_slab`**（双向板弹性弯矩与配筋校核，`GB 50010`）
    - 支持四边简支、四边固定、三边固定一边简支等常见支承条件（按长短边比 $l_y/l_x \in [1.0, 2.0]$ 插值弹性弯矩系数），计算跨中与支座弯矩、配筋面积与板厚跨度比校核。
11. **`structural.lintel_canopy`**（门窗过梁与悬挑雨篷计算，`GB 50003` / `GB 50010`）
    - 支持 `mode="lintel"`（过梁墙体+楼面荷载汇集、跨中弯矩与支座剪力及配筋）与 `mode="canopy"`（雨篷根部弯矩、配筋与抗倾覆安全系数 $M_r \ge M_{ov}$）。
12. **`structural.stair_slab`**（板式楼梯斜板内力、配筋与挠度，`GB 50010`）
    - 计算踏步自重折算、水平投影均布荷载、跨中弯矩（$q l_0^2 / 10$ 或简支 $q l_0^2 / 8$）、受拉配筋面积与跨厚比/挠度校核。
13. **`structural.high_strength_bolt`**（钢结构高强度螺栓群连接，`GB 50017-2017`）
    - 支持摩擦型（抗滑移系数 $\mu$、预拉力 $P$，$N_v^b = 0.9 k n_f \mu P$）与承压型（抗剪+孔壁承压取小），校核群栓纯剪或拉剪复合受力（$(N_v/N_v^b) + (N_t/N_t^b)$ 或平方和公式）。
14. **`structural.steel_purlin`**（冷弯薄壁 C/Z 型钢檩条双向受弯与挠度，`GB 50018` / `GB 50017`）
    - 将屋面竖向荷载按屋面坡角 $\alpha$ 分解为垂直屋面 $q_x$ 与平行屋面 $q_y$（含拉条设置折减），校核双向受弯正应力 $\sigma = M_x/W_x + M_y/W_y \le f$ 与垂直屋面挠度 $f \le L/150$（或 $L/200$）。

---

### C13：天正建筑（TArch）& 天正暖通（THvac）工具箱（`src/tenderblueprint/engineering/calc/tangent_arch_hvac.py`，6 个）

15. **`arch.stair_geometry`**（楼梯几何与净空规范校核，`GB 50352-2019`）
    - 校核踏步高 $h$、踏步宽 $b$、舒适度公式 $2h + b \in [600, 620]\text{ mm}$（或容许区间）、梯段最小净宽、梯段与平台净高（$\ge 2.2\text{ m}$ / $\ge 2.0\text{ m}$）及扶手高度。
16. **`arch.egress_daylighting`**（安全疏散净宽、疏散距离与房间窗地比，`GB 50016` / `GB 50352`）
    - 按人数与百人宽度指标计算所需最小疏散总净宽并对比实配门/梯总宽；校核疏散距离与房间窗地面积比（采光下限）。
17. **`arch.envelope_u_value`**（多层复合围护结构传热系数 $K$ 与热惰性指标 $D$，`GB 55015-2021`）
    - 支持任意多层构造列表（厚度 $d_i$、导热系数 $\lambda_i$、修正系数 $\alpha_i$、蓄热系数 $S_i$），计算总热阻 $R_0 = R_i + \sum (d_i / (\lambda_i \alpha_i)) + R_e$、传热系数 $K = 1 / R_0 \le K_{lim}$ 与热惰性指标 $D = \sum R_i S_i$。
18. **`hvac.psychrometrics`**（湿空气焓湿图状态参数与混合/冷负荷计算）
    - 由大气压力 $P_b$、干球温度 $t$、相对湿度 $\varphi$ 计算饱和水蒸气分压 $P_s$（Magnus/Buck 公式）、含湿量 $d$（g/kg）、比焓 $h$（kJ/kg）、露点温度 $t_d$、湿空气密度 $\rho$；可选提供目标送风状态计算盘管全热冷量与凝结水量。
19. **`hvac.smoke_control`**（建筑防排烟系统风量与门洞风速，`GB 51251-2017`）
    - 校核防烟楼梯间/前室机械加压送风量（门洞风速法 $L_1 = A_k v N_1$ + 门缝漏风量 $L_2$，校核门洞风速 $0.7\sim 1.0\text{ m/s}$），以及防烟分区机械排烟量（按面积指标 $\ge 60\text{ m}^3/(\text{h}\cdot\text{m}^2)$ 且不低于规范下限 `15000 m³/h`）与补风量（$\ge 50\%$ 排烟量）。
20. **`hvac.radiator_floor_heating`**（散热器片数与地暖盘管散热量校核，`GB 50736-2012` / `JGJ 142`）
    - 支持散热器片数计算（按传热温差 $\Delta t_m$ 修正单片散热量并计入组装片数/连接方式修正系数）与地暖单位面积散热量校核（地面平均温度限制 $\le 28\sim 32^\circ\text{C}$ 与盘管回路长度 $\le 120\text{ m}$）。

---

### C14：天正给排水（TWT）& 天正电气（TElec）工具箱（`src/tenderblueprint/engineering/calc/tangent_plumb_elec.py`，6 个）

21. **`plumbing.stormwater_runoff`**（室外雨水设计流量与管渠水力，`GB 50014-2021`）
    - 按暴雨强度公式 $q = 167 A_1 (1 + C \lg P) / (t + b)^n$ 与 $Q = q \psi F$ 计算设计雨水流量（L/s），并以曼宁公式校核雨水管径、满流流速（$0.75\sim 5.0\text{ m/s}$）与过流能力。
22. **`plumbing.roof_rainwater`**（屋面重力/虹吸雨水斗与立管排水能力，`GB 50015-2019`）
    - 按屋面汇水面积、重现期降雨强度计算屋面设计雨水流量，校核所配雨水斗总泄流能力与雨水立管最大设计泄流量。
23. **`plumbing.septic_grease_tank`**（化粪池/隔油池有效容积，`GB 50015-2019`）
    - 化粪池按使用人数、定额、污水停留时间（12–24h）与清掏周期计算污水部分+污泥部分总有效容积；隔油池按设计秒流量与停留时间计算有效容积，对比实配池容。
24. **`plumbing.hot_water_demand`**（建筑生活热水耗热量、耗水量与储热容积，`GB 50015-2019`）
    - 计算设计小时耗热量 $Q_h$（kW）、设计小时热水量 $q_{rh}$（L/h）、所需换热器换热量与储热水箱有效容积对比。
25. **`electrical.lightning_risk`**（年预计雷击次数与防雷类别判定，`GB 50057-2010`）
    - 计算建筑物等效截收面积 $A_e$（含 $H < 100\text{ m}$ 与 $H \ge 100\text{ m}$ 分段公式）、年平均雷暴日 $T_d$ 折算雷击大地年平均密度 $N_g = 0.1 T_d$、年预计雷击次数 $N = k N_g A_e$，按建筑性质自动判定一/二/三类防雷与滚球半径（30/45/60m）。
26. **`electrical.reactive_short_circuit`**（低压无功功率补偿与末端短路电流校验，`GB 50054-2011`）
    - 计算功率因数由 $\cos\varphi_1$ 提高至 $\cos\varphi_2$ 所需补偿容量 $Q_c = P_j (\tan\varphi_1 - \tan\varphi_2)$ 及补偿后视在功率/电流降幅；按变压器与线路阻抗估算低压末端三相短路电流 $I_{k3}$ 与单相接地故障电流 $I_{k1}$，校核断路器极限分断能力与瞬动脱扣灵敏度（$I_{k1} / I_{set} \ge 1.3$）。

---

## 四、测试与交付标准

- 新增 4 份金标准测试文件：
  - `tests/test_calc_yjk_pkpm.py`（C11 7 项）
  - `tests/test_calc_tssd.py`（C12 7 项）
  - `tests/test_calc_tangent_arch_hvac.py`（C13 6 项）
  - `tests/test_calc_tangent_plumb_elec.py`（C14 6 项）
- 全量注册 86 个计算器并更新 `standards/taxonomy.py`、`docs/audit/2026-12-14-yjk-pkpm-tssd-tangent-delivery.md`，运行全部工程计算测试与 `scripts/docs/check_capabilities.py` 全绿后提交。
