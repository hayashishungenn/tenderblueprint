# C16–C18 结构计算交付记录（2026-12-14）

任务书：`docs/requirements/2026-12-14-gb-structural-core-steel-composite-taskbook.md`。本轮新增 18 个工程计算器，全仓累计 111 个。零新增强制依赖，纯 Python 标准库；不运行 `real_ocr`。

## 模块与计算器

| calc_id | 模块 | GB 依据（要点） | 筛查口径 |
| --- | --- | --- | --- |
| `structural.core_wall_axial_edge` | `structural_highrise.py` | JGJ 3-2010 表 6.4.2、§6.4.5；GB 55008 | μN=N/(fc·Aw)；特一 0.3/一 0.4/二 0.5/三 0.6，C75–C80 降 0.10、C85–C90 降 0.20（材料库外 C70–C90 由本模块按 GB 50010 表 4.1.4 扩展）；>0.8·lim 或核心筒角部判约束边缘，角部加强区 max(lw/4, hw/4) |
| `structural.shear_wall_section` | 同上 | JGJ 3 §6.3 | 剪压比 V≤(1/γRE)·ηvw·βc·fc·bw·hw0（λ=H/2hw0≤2.5 取 0.15）；水平分布筋 Vu=(0.42ft·bw·hw0+fyv·Ah·hw0/s)/γRE；偏压对受拉筋取矩，ea=max(20,lw/30)，γRE=0.85 |
| `structural.coupling_beam` | 同上 | JGJ 3 §6.3.2 | ln/h≤2.5 取 ηvb=0.15、>2.5 取 0.20；抗剪含箍筋与对角斜筋；ln/h≤1.0 交叉暗撑/≤2.0 对角斜筋判定，缺配不通过 |
| `structural.highrise_stability_drift` | 同上 | JGJ 3 表 4.2.3、§5.4.4 | H/B 按体系 5/6/7/8；EJd/(G·H²) <1.4 失稳、1.4–2.7 计 P-Δ、≥2.7 可不计（EJd 以 MN·m² 输入×1000 与 kN·m² 对应）；弹性 1/550、1/800、1/900、1/1000，弹塑性 1/50、1/100、1/110、1/120 |
| `structural.load_combination` | 同上 | GB 55001-2021 §3.2 | 基本组合 1.3G+1.5Q/1.5ψcW（双主导+永久有利 1.0G 工况），地震组合 1.2G+1.3E+1.5ψc(Q+W)，标准/准永久组合，控制包络与 `design_capacity_kN` 比对 |
| `structural.highrise_wind_load` | 同上 | GB 50009-2012 §7.2.1；GB 55001 | μz=μz10·(z/10)^(2α)（A 1.28/0.12、B 1.0/0.15、C 0.65/0.22、D 0.32/0.30 筛查）；沿高度积分得总风剪力与基底倾覆弯矩，顶端 wk=βz·μs·μz·w0 |
| `structural.steel_beam_stability` | `structural_steel_adv.py` | GB 50017-2017 §6.2–6.3 | λy=L1/iy；φb 由附录 D b 类曲线（`base.phi_stability`）等效，>0.6 按 φ′b=1.07−0.282/φb≤1.0 修正；Mx/(φb·Wx)≤f；h0/tw≤80εk 判加劲肋 |
| `structural.steel_plate_compactness` | 同上 | GB 50017 表 3.5.2 | εk=√(235/f)；翼缘 b1/tf 9/11/13/15/25εk、腹板 h0/tw 65/72/80/125/250εk → S1–S5/超限，与目标等级比对 |
| `structural.steel_panel_zone` | 同上 | GB 50017 §17 | Vpz=(Mb1+Mb2)/hb−Vc；(4/3)fv·hb·hc·tw 经 ψ 折减；tw≥(hb+hc)/90 |
| `structural.steel_column_base` | 同上 | GB 50017 §12.7 | 偏心梯形/三角形承压 σmax≤β·fc；悬臂 c=(Lp−hc)/2 反算 tp,req；锚栓拉力与摩擦抗剪 μ=0.4 筛查；埋入式埋深≥2.5hc（格构柱≥3.0hc，假设中声明） |
| `structural.space_truss_ball_joint` | 同上 | JGJ 7-2010 §6.2 | 管截面 λ≤180（压）/300（拉）；焊接球 Nc=(0.29+0.54d/D)π·t·d·f·ηc；螺栓球以高强螺栓抗拉设计值 |
| `structural.portal_frame_rafter` | 同上 | GB 51022-2015 §5.2–5.3 | 斜梁 σ=M/(1.05Wx)、τ≈1.5V/(h0·tw)；平面外 λout 与摇摆柱 λc≤220、φc 轴压稳定；挠度 L/divisor（默认 L/240） |
| `structural.cfst_column` | `structural_composite_iso.py` | GB 50936-2014 §6.1 | αsc=As/Ac、θ=αsc·f/fc、fsc=(1.212+Bθ+Cθ²)fc（B=0.20、C=0.02 为本模块工程声明筛查口径，非规范条文系数）；N0=Asc·fsc，λ 与 φl 折减；αsc 区间 0.02–0.15 |
| `structural.src_column` | 同上 | JGJ 138-2016 §6.3 | 型钢截面取 `get_section` 面积或显式输入；α 区间 4%–15%；μN=N/(fcAc+fAa)；Nsc 叠加估算（稳定性系数 1.0 筛查上限） |
| `structural.composite_beam_stud` | 同上 | JGJ 138 §6.5.1 | Nv^c=min(0.43As√(Ec·fc), 0.7As·fat)；Vs=min(As·f, be·hc·fc)；nf=⌈Vs/Nv^c⌉ 与实配比对；栓钉高≥4d |
| `structural.prestressed_beam` | 同上 | GB 50010 §10.5 | σl1=滑移·Es/Lt、σl2 摩擦 σcon(1−e^{−(μθ+kx)})、σl3 温差输入、σl4 松弛 0.03/0.05·σcon、σl5 收缩徐变输入；σpc 与平均预压 σpc·Ap/Aeff；抗裂 σpc,avg≥σt（有 σt 输入时）；Mu≈σpc·Ap·0.85h0 估算 |
| `structural.pile_group_settlement` | 同上 | JGJ 94-2008 §5.3、§5.5 | Ra=u·Σqsik·li+qpa·Ap；群桩 ηg 折减后总承载；承台冲切 0.7·ft·um·h0（ft=1.43 筛查、周长近似）；等效作用沉降 s≈Q/(Es√A)（分层总和法筛查口径） |
| `structural.seismic_isolation_bearing` | 同上 | GB/T 51408-2021 §6 | 长期面压 甲 10/乙 12/丙 15 MPa；罕遇 σmax≤30 MPa、拉应力≤1.0 MPa；剪应变 γ=dx/Tr≤min(0.55D, k·Tr)/Tr（k 默认 3.0） |

## 注册与绑定

- `registry.py`：导入三模块，注册 18 条 `_reg`（`discipline="structural"`、`gb_codes` 以 GB50300-02-01/02-03/02-04/02-05/01 为主节点并含 GB50300-02 兜底），累计 111。
- `standards/taxonomy.py`：GB50300-02 追加 17 个（组合梁栓钉归钢结构口径）、GB50300-02-01 追加 8 个、GB50300-02-03 追加 7 个（含组合梁）、GB50300-02-04 追加 `cfst_column`、GB50300-02-05 追加 `src_column`。

## 口径声明与已知近似（正式设计须复核）

- 钢梁 φb 以附录 D 轴压曲线等效代替 §6.2.2 双参数 φb（λy 与 βb），结果声明为筛查；超 0.6 修正式为规范式。
- GB 50936 fsc 系数 B/C 为工程声明口径（本机无规范原文逐项核对），已在 assumptions 明示；正式须按 §6.1.2 原式与压弯相关。
- 柱脚摩擦抗剪、承台冲切 ft/周长、群桩沉降、预应力摩擦简化项均为筛查口径，已在各 assumptions 标注。
- 高强混凝土 C70–C90 的 fc/ft/Ec 为 GB 50010 表 4.1.4 数值扩展，材料库本身仅到 C60。

## 测试

- 新增 `tests/test_calc_highrise.py`（20 例）、`tests/test_calc_steel_adv.py`（19 例）、`tests/test_calc_composite_iso.py`（18 例）：每项 pass/fail/非法输入（NaN/Inf/bool/负值/未知等级/未知型钢），手算金标准用 `pytest.approx`。
- 同步计数断言：`tests/test_calc_report_cli.py`（111/structural 42）、`tests/test_calc_rebar_takeoff.py`（111/structural 42）。
- 五文件合计 105 通过（新增 57 + 修改文件 48）。

## 全量回归

- `uv run pytest -m "not real_ocr"`（含不运行 real_ocr）：基线（收起本次 registry/taxonomy 改动）失败 12 项，含本次改动失败 16 项，差值 4 项为计数断言，已同步修复（见上）。既存 12 项失败与本次无关：`test_typography.py` 10 项、`test_document_components.py` 1 项、`test_benchmark_hvac.py` 1 项，基线复跑同样失败（疑似本机字体校准环境问题，未在本轮处理）。
- `scripts/docs/check_capabilities.py`：PASS（README/AGENTS/SKILL/capability-registry 与 parser 20 命令一致）。
- 未运行 `real_ocr`；未验证真实项目、目标软件兼容与专家签认。
