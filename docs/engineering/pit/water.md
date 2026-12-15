# 基坑降排水计算手册（S91–S92 water）

模块：`src/tenderblueprint/engineering/calc/pit_water.py`，导出 `PIT_CALCS`（11 项，七元组契约）。注册与 taxonomy 双向登记归 I 路（S95），本分支仅交付模块、领域测试与本手册。全部为筛查级计算，不构成正式设计或安全签认。

统一口径：SI 单位、深度自地面向下为正；流量 m3/d、导水系数 T=k·b（m2/d）不得混填；承压水头以含水层顶为基准面（水柱高 = 含水层顶深 − 水位深），不沿用旧 Hw+dw 叠加式；分层参数须逐层给出，阶段土柱按厚度加权平均重度等效（assumptions 声明）。大井法唯一口径为等价圆半径 r=√(L·W/π) 与 ln(R/r)，调用方禁用 0.29(L+W) 与 ln((R+r)/r) 混用；影响半径未给定时用 Sichardt 经验式（条文待核）。条件必填：large_well 潜水支须给 saturated_thickness_m（或 aquifer_layers）、承压支须给 confined_thickness_m；heave 水柱高三选一（confined_head_height_m，或 water_table_depth_m+aquifer_top_depth_m，或兼容 confined_head_m）；wellpoint boundary_type 非 infinite 时显式阻断。required 清单与函数必填已逐项对齐（wellpoint 十四项、curtain 含 allowable_leakage、settlement 含 allowable、theis 含 target、recharge 含 radius 均为必填抛 missing_param）。

## 计算项清单

| calc_id | 模型 | 关键输入 | 阻断/失败支 |
|---|---|---|---|
| safety.pit_water_sump_inflow | 汇水 Q=iA+Manning 梯形断面（明渠均匀流） | catchment_area、channel_* | 断面利用率>0.85 或能力<Qreq 失败；n 越筛查域拒绝 |
| safety.pit_water_sump_volume | q_s=Q/24、Vmax=L·W·hmax、净抽水 qp−q_s | inflow、pump_capacity、sump_* | qp<=q_s 抛 infeasible_pumping；容积<q_s·间隔失败 |
| safety.pit_water_curtain_seepage | 绕流梯度 i=Δh/(2L+t)，icr=(Gs−1)/(1+e) | head_diff、curtain_*、Gs、e | K<Kreq 失败；允许渗漏缺省显式不通过 |
| safety.pit_water_large_well_yield | Dupuit（潜水）/Thiem（承压）大井，Sichardt 经验 R | aquifer_type、k、厚度、drawdown、pit 长宽 | s>=厚度或承压转无压阻断；R<=r 阻断；井数上限失败 |
| safety.pit_water_wellpoint_spacing | 大井 Q + 周长双控井数 + 管路扬程 hf=(fL/D+K)v²/2g | k、m、s_req、pit 长宽、管路五项 | 泵流量/扬程、管路参数缺项显式不通过；间距给定值>smax 失败 |
| safety.pit_water_confined_depressurization | 承压稳定流 Q=2πTs/ln(R/r) | confined_head、厚度、k、pit 长宽 | s>=厚度阻断；单井能力缺省显式不通过 |
| safety.pit_water_heave_staged | K=Σγh/(γw·Hw)，逐阶段剩余土柱，Hw_allow 反算 | soil_layers、承压水头、stages | Kreq<1.0 拒绝；阶段覆盖>总厚拒绝；任一阶段 K 不足失败 |
| safety.pit_water_dewatering_settlement | 分层线弹性 S=ΣΔσ'h_i/E_i，Δσ'=γw·s | soil_layers（含 E、below_water_table） | 缺 E 阻断；非布尔水下标记拒绝；超允许沉降失败 |
| safety.pit_water_recharge_recovery | dh=Qr/(2πT)·ln(Rr/d) | Qr、T、S、d、s0 | 缺 Qr 阻断；Rr<=d 拒绝；抬升不足失败 |
| safety.pit_water_theis_drawdown | Cooper-Jacob/W(u) 级数，u=r²S/4Tt | Q、T、S、r、t | u>2 阻断；s 非正拒绝；未达目标降深失败 |
| safety.pit_water_piping_gradient | icr=(Gs−1)/(1+e)，K=icr/i | i、Gs、e | K<Kreq 失败 |

## 与旧接口分工

旧 `safety.excavation_dewatering`、`safety.confined_water_heave` 保留原断言不变。新模块不继承两处已实测缺陷：旧大井以 ceil 井数定义能力校核（恒真）、qw 缺省 500 硬编、降深截断后算 Q、无含水层类型；旧突涌回退以坑深充当隔水层厚且重度硬编 18、Hw_eff=Hw+dw 口径未定义。新模块以含水层类型、井数上限、管路扬程独立计算、水柱高统一基准面分别对应，旧断言全部保留（tests/test_calc_pinming_excavation_crane.py 不变）。

## 独立手算基准对账（复核员 A-G）

- A 潜水 Dupuit：H0=8、hw=3.5、k=15、R=80、r=√(600/π)=13.8198 → Q=1388.817 m3/d，与实现一致。
- B 承压 Thiem：k=20、b=5、s=2.5、R=100 → Q=2πkb·s/ln(R/r)；r=15 时 828.0、r=√(600/π)=13.8198 时 793.704，实现以等价圆半径复算（唯一口径见上）。
- C 抗突涌：σ=66.25 kPa；水位深 3.0（水柱 6.5）K=1.0390 不通过，水位深 5.0（水柱 4.5）K=1.5007 通过，Hw_allow=6.1394 m，与实现逐项一致。
- D 排水沟矩形：b=0.4、y=0.3、n=0.015、S=0.002 → Rh=0.12、V=0.7253 m/s、Qcap=7520 m3/d。
- E 管涌：γsat=19.5、γw=9.81 → icr=0.9878；i=5/11 时 K=2.173 通过，i=1.25 时 K=0.7902 不通过（实现以 Gs/e 等价口径对账）。
- F 泵扬程：Q=60 m3/h、D=0.1、L=50、f=0.025、K=5 → v=2.122 m/s、hf=4.017 m、静扬程 9 m 总需 13.017 m（总管口径）；模块按单井分摊流量 q_per_well=Q/n 计算管路损失并双向比对，正式选型总管另行校核，数值不同但公式同源。
- G 井数：Q=1388.8、Qd=Q×1.15=1597.1、qw=180 → n=9（8 口 1440 不足）；缺省不含储备时 n=8 并在 assumptions 声明。

## 经验半径口径声明（与 adf5ddcc 锚点对照）

复核员 adf5ddcc 锚点（H0=6、s=2.5、k=10、L=20、W=10）以 R=2s√(k·H0)=38.730 m、r=0.29(L+W)=8.7 m 得 Q=439.953 m3/d（对数用 ln((R+r)/r)，与旧 excavation_dewatering 同口径）。本模块以 Sichardt R=3000·s·√(k/86400)=80.687 m、r=√(LW/π)=7.979 m 得 Q=322.471 m3/d（对数用规范大井 ln(R/r)）。独立复算确认：同 R=38.730、r=8.7 时 adf 式 439.95、本模块式 499.65，差值仅源于对数口径与半径定义，两式均为经验近似、条文未逐项核对者标待核，测试中双式并列对账。正式设计须以抽水试验反演的 T、S 与边界条件复核，不以任一经验半径定案。

## 待核与缺口

- Sichardt 经验影响半径、排水沟断面利用率上限 0.85、管路流速上限 3.0 m/s、井数上限 60 口均为筛查口径、条文未逐项核对原文者标待核，正式设计须按现行规范与抽水试验复核。
- 群井干扰逐井叠加、部分穿透、定水头/定流量边界修正、三维渗流与降水耦合沉降、止水帷幕施工质量（搭接、缺陷）不在本模块，缺专业输入时阻断或输出待核接口。
- refs 统一 JGJ 120-2012；地方标准与地勘参数由项目入参给出，本手册仅合成脱敏数据。
