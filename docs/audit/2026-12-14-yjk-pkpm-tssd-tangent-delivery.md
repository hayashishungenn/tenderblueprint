# C11–C14 盈建科/PKPM + 探索者结构 + 天正建筑暖通给排水电气交付记录

基线：`e40771e`（全仓 60 计算器）。任务书：`docs/requirements/2026-12-14-yjk-pkpm-tssd-tangent-calc-taskbook.md`。

## 交付内容

新增 26 个确定性计算器（全仓 60 → 86），按软件拆分四文件，仅用 Python 标准库，零新增强制依赖：

| 模块 | 文件 | 计算器 |
|---|---|---|
| C11 盈建科/PKPM | `src/tenderblueprint/engineering/calc/structural_rc.py` | `rc_beam_flexure_shear`、`rc_column_eccentric`、`rc_crack_deflection`、`rc_punching_shear`、`masonry_bearing`、`shallow_foundation`、`seismic_base_shear` |
| C12 探索者结构 | `src/tenderblueprint/engineering/calc/structural_tssd.py` | `rebar_anchorage_lap`、`rebar_substitution`、`two_way_slab`、`lintel_canopy`、`stair_slab`、`high_strength_bolt`、`steel_purlin` |
| C13 天正建筑/暖通 | `src/tenderblueprint/engineering/calc/tangent_arch_hvac.py` | `stair_geometry`、`egress_daylighting`、`envelope_u_value`、`psychrometrics`、`smoke_control`、`radiator_floor_heating` |
| C14 天正给排水/电气 | `src/tenderblueprint/engineering/calc/tangent_plumb_elec.py` | `stormwater_runoff`、`roof_rainwater`、`septic_grease_tank`、`hot_water_demand`、`lightning_risk`、`reactive_short_circuit` |

注册与分类：`calc/registry.py` 注册至 86 个；`standards/taxonomy.py` 将 26 个新计算器绑定到 `GB50300-01/02/02-01/02-02/02-03/03/05/06/08/09` 等节点 `calc_ids`（taxonomy↔registry 双向无孤儿，探针核验）；`test_calc_report_cli.py` 注册计数 60→86 同步；`docs/capability-registry.md` 计数同步为安全36/结构17/暖通8/电气7/给排水8/动力3/自动化4/建筑3。

## 红线落实

- 数值校验统一 `base.positive/non_negative/ranged/check_le/check_ge`，整数计数显式校验并拒 `bool`；材料库查询（混凝土/钢材）统一捕获转 `EngineeringCalcError` 稳定错误码；全部文件 UTF-8 without BOM；未运行 `real_ocr` 测试。
- 无反向 `check_le`（下限一律 `check_ge`）、无白名单死参数（`reject_unknown` 全量参与计算或校验）、无恒真校核（每项校核均为两独立量比对，探针复算通过）。
- 声明边界：四模块均为单体构件与专业工具箱筛查口径，不替代整楼三维有限元主程序建模分析；假设逐项写入 `assumptions`。

## 公式与边界（筛查口径，正式设计须按规范复核）

- 梁受弯：α1/β1 按强度等级（≤C50 取 1.0/0.8）、ξb 解析式、ρmin=max(0.20%, 0.26ft/fy)、截面限制 0.25βc·fc·b·h0、ρsv,min=0.24ft/fyv。
- 偏心柱：ei=e0+20、ξ=N/(α1fc·b·h0) 判大小偏心、小偏心须全截面复核、轴压比限值由输入（缺省 0.85 筛查）。
- 裂缝挠度：σsq=Mq/(0.87h0As)、ψ 限 [0.2,1.0]、wmax αcr=1.9、Bs 按 GB 50010 7.2.3、θ=2.0 长期刚度、限值 L0/200。
- 冲切：um=2(bc+bd+2h0)、βh h0>800 折减下限 0.6、η 输入（内部柱 1.0）、箍筋附加 1.2fyv·Ast。
- 砌体：β=H0/h、φ=1/(1+αβ²)、局压 γ=1+0.35√(A0/Al-1) 限 1.5。
- 浅基础：fa 修正（b/d 不足按 3m/0.5m）、基底 pmax≤1.2fa、软弱下卧层扩散角输入（缺省 23°）。
- 地震：Tg 表（烈度组×场地）、αmax 6/7/8/9=0.04/0.08/0.16/0.32、T>Tg 衰减幂 γ 输入（缺省 0.9）、λmin 框架表 5.2.5 基线可覆盖。
- 锚固搭接：lab=0.14(fy/ft)d、ζaE 一二级 1.15/三级 1.05、四级 1.0、d>25/环氧/保护层<3d 修正叠加上限筛查、ζl=1.2/1.4/1.6。
- 代换：等强与等面积双判（偏严筛查）、净距≥max(d,25)、中心距≤300。
- 双向板：长短边比 [1.0,2.0] 插值弹性系数锚点表（三支承条件）、As≈M/(0.9fyh0)、跨厚比上限 30/35。
- 过梁雨篷：lintel M=wL²/8+PL/4、canopy Mov=wL²/2 与 Mr≥1.5Mov、悬挑长厚比≤12。
- 楼梯板：水平投影荷载折算（斜板自重 γc=25、踏步三角）、M=c·q·L²（简支 1/8、一固一铰 1/10、双固 1/12）。
- 高强螺栓：摩擦型 Nv=0.9·nf·μ·P、Nt=0.8P 线性叠加；承压型剪+承压取小、拉剪平方和。
- 檩条：q 向分解 cos/sin、拉条 qy 折减 0.5、σ=Mx/Wx+My/Wy、挠度限 L/150（可调 200）。
- 楼梯几何：踏步高 [100,175]、宽 [260,300]、2h+b∈[600,620] 双侧、净高 2.2/2.0、扶手 [0.9,1.1]。
- 疏散采光：所需总净宽=人数×百人指标/100、窗地比下限输入（缺省 0.05）。
- 围护：R0=Ri+Σdi/(λiαi)+Re（任意层数列表）、K=1/R0、D=ΣRiSi（S 未给按 0）。
- 焓湿：Magnus 饱和分压、d=621.98Pv/(Pb-Pv)、h 公式、露点反演、盘管冷量与凝结水（可选送风态）。
- 防排烟：门洞风速法 L1=Ak·v·3600（v=0.85）、门缝 L2=0.25L1、排烟量取面积 60 与 15000 下限较大、补风≥50%。
- 散热地暖：散热器 Δtm 幂 1.3 修正片数上取整；地暖表面温 ≤28℃、回路 ≤120m、q=9.28(T-18)^1.308。
- 雨水：暴雨强度 q 公式、曼宁满流校核（0.75~5.0m/s）；屋面 Q=A·I/60；化粪池停留 12–24h+污泥、隔油 V=Q·t；热水 Qh=qρcΔT/3600、储热 50% 筛查。
- 防雷：H<100/H≥100 分段 Ae、Ng=0.1Td、性质判类（爆炸一类 30m、重点二类 45m、其余按 N 判定）。
- 无功短路：Qc=P(tanφ1-tanφ2)、变压器+线路阻抗估 Ik3/Ik1、灵敏度 Ik1/Iset≥1.3、分断能力校核（筛查估算）。

## 测试

- 新增四文件：`tests/test_calc_yjk_pkpm.py`（C11 7 项 × pass/fail/非法）、`tests/test_calc_tssd.py`（C12 7 项）、`tests/test_calc_tangent_arch_hvac.py`（C13 6 项）、`tests/test_calc_tangent_plumb_elec.py`（C14 6 项），共 78 例，全部手算 `pytest.approx` 金标准（独立手算脚本逐项复算：ξ/As/V限、σsq/wmax/挠度、um/Fl、φ/局压、fa/pz、α1/FEk、lab/ll、代换比、双向板系数、Mn、q折算、Nv/Nt、qx/σ/挠度、2h+b、净宽、R0/K/D、Ps/d/h/冷量、L1/排烟、片数、q/Q/V、Q/D斗、V分量、Qh、Ng/Ae/N、Qc/Ik3）。
- 工程计算全集（既有 10 文件 + 新增 4 文件 + materials/taxonomy）：215 例通过。
- `scripts/docs/check_capabilities.py`：全部 PASS（20 命令与 parser 一致）。
- 全量 `-m "not real_ocr"`：2082+78=2160 例中 13 项失败，均为既有字体环境问题（`test_typography*` 11 项 + `test_benchmark_hvac` 双模式 + `test_document_components` 长表），已用 `git stash` 回退至基线 `e40771e` 复跑确认同失败（`test_pdf_traditional_typography_passes` 基线同样 `unverified`），与本批改动无关；其余全部通过。
