# C11–C14 盈建科/PKPM + 探索者结构 + 天正建筑暖通给排水电气交付记录

基线：`e40771e`（全仓 60 计算器）。任务书：`docs/requirements/2026-12-14-yjk-pkpm-tssd-tangent-calc-taskbook.md`。
首轮代码：`853f21d`（26 计算器）。整改轮：独立审核 13 项 P0 + 15 项 P1 逐项修复，金标准按国标公式独立手算重建（禁用旧错值）。

## 交付内容

新增 26 个确定性计算器（全仓 60 → 86），按软件拆分四文件，仅用 Python 标准库，零新增强制依赖：

| 模块 | 文件 | 计算器 |
|---|---|---|
| C11 盈建科/PKPM | `src/tenderblueprint/engineering/calc/structural_rc.py` | `rc_beam_flexure_shear`、`rc_column_eccentric`、`rc_crack_deflection`、`rc_punching_shear`、`masonry_bearing`、`shallow_foundation`、`seismic_base_shear` |
| C12 探索者结构 | `src/tenderblueprint/engineering/calc/structural_tssd.py` | `rebar_anchorage_lap`、`rebar_substitution`、`two_way_slab`、`lintel_canopy`、`stair_slab`、`high_strength_bolt`、`steel_purlin` |
| C13 天正建筑/暖通 | `src/tenderblueprint/engineering/calc/tangent_arch_hvac.py` | `stair_geometry`、`egress_daylighting`、`envelope_u_value`、`psychrometrics`、`smoke_control`、`radiator_floor_heating` |
| C14 天正给排水/电气 | `src/tenderblueprint/engineering/calc/tangent_plumb_elec.py` | `stormwater_runoff`、`roof_rainwater`、`septic_grease_tank`、`hot_water_demand`、`lightning_risk`、`reactive_short_circuit` |

注册与分类：`calc/registry.py` 注册至 86 个；`standards/taxonomy.py` 将 26 个新计算器绑定到 `GB50300-01/02/02-01/02-02/02-03/03/04/05/06/08/09` 等节点 `calc_ids`；删除 `arch.egress_daylighting` 错绑 `GB50300-01`，统一 C13/C14 双向节点绑定与真实 `required_params`；`test_calc_report_cli.py` 注册计数 60→86 同步；`docs/capability-registry.md` 计数同步为安全36/结构17/暖通8/电气7/给排水8/动力3/自动化4/建筑3。

## 独立审核整改（13 P0 + 15 P1 逐项）

- **高强螺栓承压**：N→kN 除 1000、乘 `nf`、螺纹有效面积 Ae、表4.4.6 强度（8.8:250/400、10.9:310/500）、预拉力按直径×等级表（M20 10.9=155kN）。
- **RC梁**：传入实配时增校 `As_prov≥As_req`，杜绝配筋不足判通过。
- **偏压柱**：§6.2.17 对受拉筋取矩 `e=ei+h/2-as`、x<2as' 对受压筋取矩、ea=max(20,h/30)，移除 ei≤h 伪限。
- **冲切**：无箍 0.7βh·ft·η·um·h0、配箍 0.5ft·ηumh0+0.8fyv·Asvu、截面上限 1.2ft·ηumh0、βh 按板厚 h 分段内插（800→1.0、2000→0.9）。
- **地震**：λmin 按烈度/加速度分档（6°0.05g 0.8%、7°0.10g 1.6%、7°0.15g 2.4%、8°0.20g 3.2%、8°0.30g 4.8%、9°0.40g 6.4%），谱补上升段（T<0.1）与直线下降段（5Tg<T≤6.0），区分 GE 与 Geq=0.85GE。
- **双向板**：手册 ν=0.2 五点插值弹性系数表（短向随比单调递增、方板对称），跨厚比 four_fixed 40/four_simple 30，删死参数与覆盖死代码，校 h0<t 且 rebar_grade 字符串合法。
- **锚固搭接**：光圆 α=0.16/带肋 0.14、环氧 1.25、c≥5d×0.7/c=3d×0.8/c<3d×1.0（不再乘 1.1）、la≥max(0.6lab,200)、ll≥300，移除编造上限。
- **过梁雨篷**：增 `width_mm`（缺省墙厚）、校 As_prov≥As_req、删死参数 wall_load；雨篷按 GB50003 §7.4.2-3 Mr=0.8Gr(l2-x0)（墙荷 Gr 输入）+根部受弯双校。
- **楼梯板**：荷载组合 1.3恒+1.5活（移除 ×0.25 与常数+1.5），显式校 h0>0。
- **防雷**：H<100 附录A.0.2（D=√(H(200-H))）、H≥100 A.0.3 分段公式，类别阈值 ordinary/key_public/explosive 分级，恒真 rb≥30 改可选 provided_rolling_ball≤rb。
- **疏散**：出口宽与梯宽分别独立校核禁止相加，仅传入距离/窗面积时追加对应校核。
- **地暖散热**：q=8.92ΔT^1.1（JGJ142 分解同构，支持 room_temp_C）、散热器基准 64.5K、增 provided_count、删死参数 floor_supply。
- **单相短路**：Ik1=U/(√3·|ZT+Zph+ZPE|)（可选 pe_section，缺省 0.5×相线），pf=1.0 不再钳位，删恒真校核。
- **P1**：裂缝区分 ρ/ρte、ftk 标准值、cs 截断 [20,65]、B=Bs/θ；浅基础 b≤6 上限、pz 扣 γmd、独立 weak_eta_d；砌体局压沿墙长 A0 与 η=0.7、几何校验；ρmin 表8.5.1 0.45ft/fy、C55/C60 (0.99,0.79)/(0.98,0.78)；代换 equal_strength/equal_area 两模式、净宽扣 2dsv；檩条强度/挠度分组合、Wy≤0 抛错、拉条 0.25 折减、删 ≤45° 伪校、顶部导入 get_section；防排烟删死参数front、vmin=0.7 基准、禁止风速覆盖、15000 下限；焓湿校 Pb>Pv、干空气质量流量、supply_rh 入分支；楼梯按用途查 h_max/b_min/w_min 删 b≤300；传热 D+=Ri(Siαi)；暴雨 P≥0.5 与因子>0；屋面删死参数并同步覆盖流量口径；化粪池 1.2 系数与 2.0m³ 下限、隔油食用油 2–10min/矿物油 30min、热水 Kh 与双限温校；删恒真 x≥x 构造。

## 红线落实

- 数值校验统一 `base.positive/non_negative/ranged/check_le/check_ge`，整数计数显式校验并拒 `bool`；材料库查询（混凝土/钢材/型钢）统一捕获转 `EngineeringCalcError` 稳定错误码；全部文件 UTF-8 without BOM；未运行 `real_ocr` 测试。
- 无反向 `check_le`（下限一律 `check_ge`）、无白名单死参数、无恒真校核（每项校核均为两独立量比对）；全部 26 计算器均含独立手算 `pytest.approx` 金标准 pass + 超限 fail + 非法输入拒绝，严禁 `or True` 假断言。
- 声明边界：四模块均为单体构件与专业工具箱筛查口径，不替代整楼三维有限元主程序建模分析；假设逐项写入 `assumptions`。

## 公式与边界（筛查口径，正式设计须按规范复核）

- 梁受弯：α1/β1 表4.1.3-1、C55(0.99,0.79)/C60(0.98,0.78)、ξb 解析式、ρmin=max(0.20%,0.45ft/fy) 全截面、截面限制 0.25βc·fc·b·h0、ρsv,min=0.24ft/fyv、间距 min(300,h/4)。
- 偏心柱：ei=e0+ea、§6.2.17 双取矩点、轴压比限值输入（缺省 0.85）、总配筋率下限 max(0.50%,0.45ft/fy) 单侧折半。
- 裂缝挠度：σsq=Mq/(0.87h0As)、ρte=max(As/(0.5bh),0.01)、ψ(ftk) 限[0.2,1.0]、wmax αcr（可调，缺省1.9）、Bs ρ=As/(bh0)、B=Bs/θ θ=2.0、限值 L0/200。
- 冲切：um=2(bc+bd+2h0)、βh 按 h 分段、η 输入、配箍式 §6.5.3。
- 砌体：β=H0/h、φ=1/(1+αβ²)、局压 A0=(b+1.5h)a 与 η=0.7。
- 浅基础：fa 修正（b 限 6m）、基底 pmax≤1.2fa、软弱下卧层 pz 扣除自重应力、独立 weak_eta_d。
- 地震：Tg 表、αmax 四档、谱四段（上升/水平/曲线/直线）、λmin 分档表、GE/Geq 分开。
- 锚固搭接：lab=α(fy/ft)d、ζaE 分级、§8.3.2 三修正、ζl=1.2/1.4/1.6。
- 代换：等强/等面积两模式独立判定、净距≥max(d,25)、中心距≤300。
- 双向板：手册系数五点插值、As≈M/(0.9fyh0)、跨厚比 40/30 分支。
- 过梁雨篷：lintel M=wL²/8+PL/4（width 可调）、canopy Mov 与 Mr=0.8Gr·arm 双校。
- 楼梯板：1.3/1.5 组合、水平投影折算、M=c·q·L²。
- 高强螺栓：摩擦 0.9nfμP 线性叠加；承压剪切 nf·Ae·fv/1.25 与承压取小（kN）、拉剪平方和。
- 檩条：强度 1.3/1.5 与挠度标准值分组合、拉条弱轴跨半 0.25 折减、σ=Mx/Wx+My/Wy。
- 楼梯几何：四用途 (h_max,b_min,w_min) 查表、2h+b∈[600,620]、净高 2.2/2.0、扶手 [0.9,1.1]。
- 疏散采光：出口/梯宽分别独立校 ≥ 所需单项宽、距离与窗地比仅传入时校。
- 围护：R0=Ri+Σdi/(λiαi)+Re（任意层）、K=1/R0、D=ΣRi·Si·αi。
- 焓湿：Magnus 分压、d/h 公式、露点反演、干空气流量盘管 Q 与凝结水（可选送风态）。
- 防排烟：L1=Ak·0.7·3600、L2=0.25L1req、排烟取 60 面积与 15000 下限较大、补风≥50%max。
- 散热地暖：基准 64.5K 幂1.3 片数（可校实配）；地暖 8.92ΔT^1.1、表面温≤28℃、回路≤120m、温差 5~15K。
- 雨水/屋面/化粪/热水：暴雨公式 P≥0.5、曼宁满流；屋面 Q=A·I/60（可覆盖并同步口径）；化粪 V=max(V污+1.2V泥,2.0)、隔油分油种；热水 Qh=qρcΔT/3600 经 Kh、供水温双限。
- 防雷：分段 Ae（A.0.2/A.0.3）、Ng=0.1Td、分级阈值、滚球可选校。
- 无功短路：Qc=P(tanφ1-tanφ2)（pf=1 不钳位）、Ik3 与相-PE 回路 Ik1、灵敏度≥1.3、分断校核。

## 测试

- 四份测试文件按国标公式独立手算重建（`hand_r1` 脚本逐项复算并写入断言）：`test_calc_yjk_pkpm.py`（C11，含梁配筋不足、偏压大偏心非零 As_req=1116.36、冲切 Ast>0、地震上升段）、`test_calc_tssd.py`（C12，含 canopy、bearing、four_fixed、HPB300+环氧）、`test_calc_tangent_arch_hvac.py`（C13，含 floor 分支、provided_count、独立出口/梯宽）、`test_calc_tangent_plumb_elec.py`（C14，含 H≥100、grease 两油种、Kh、pf=1.0、Ik1=6309.97、registry-taxonomy 双向绑定），共 94 例。
- 工程计算全集（既有 10 文件 + 新增 4 文件 + materials/taxonomy）：全绿。
- `scripts/docs/check_capabilities.py`：全部 PASS（20 命令与 parser 一致）。
- 全量 `-m "not real_ocr"`：13 项既有字体环境失败（typography/benchmark/document_components），已用 stash 回退基线复跑确认与本批改动无关（首轮记录见 `853f21d` 交付说明，整改轮未重跑全量字体项）；其余全部通过。
