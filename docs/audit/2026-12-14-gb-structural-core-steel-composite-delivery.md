# C16–C18 结构计算交付记录（2026-12-14，含独立审核整改）

任务书：`docs/requirements/2026-12-14-gb-structural-core-steel-composite-taskbook.md`。新增 18 个工程计算器，全仓累计 111 个。零新增强制依赖；不运行 `real_ocr`。

独立审核（`67a187a`）3 项 P0 + 14 项 P1 已逐项修复并回填本记录，测试按国标独立手算更新（不固化旧错值）。

## P0 整改（量纲/安全系数）

| 位置 | 旧错 | 修复后（手算真值） |
| --- | --- | --- |
| `structural_steel_adv.py` 节点域 | `(4/3)fv·hb·hc·tw` 虚高 600 倍 | `cap=(4/3)·fv·hc·t_panel/1000`（GB 50017 §12.3.3，hb 消去）；构造限值校核 `t_panel`（含补强板）。用例 1306.67 kN |
| `structural_composite_iso.py` 栓钉 | `Nv2=0.7·Ast·fat` 漏除 1000（单位混用） | 参数改名 `stud_tensile_strength_MPa`（MPa），`Nv2=0.7·Ast·fat/1000.0`。用例 Nv^c=79.388 kN |
| `structural_composite_iso.py` 群桩 | `Ra=Quk` 漏 K=2.0；冲切周长误用承台外轮廓 | `Quk=u·Σqsik·li+qpa·Ap`，`Ra=Quk/K`（K 默认 2.0，可 `safety_factor` 覆盖）；冲切 `um=2(col_b+col_h+2h0)`（`col_b_mm`/`col_h_mm` 默认 600mm），`ft_cap` 由 `concrete_grade`（默认 C30）取。用例 Ra=1154.54 kN |

## P1 整改（规范口径）

### C16 `structural_highrise.py`

- 边缘构件界限改 JGJ 3 表 7.2.14（特一 0.1、一级 0.2、二/三级 0.3，不再用 `0.8·lim`）；高强折减补 C60–C70 降 0.05；修正 C70/C75/C80 的 ft/Ec 为 2.14/2.18/2.22、37000/37500/38000，并补 C65 登记。
- `shear_wall_section`：α1/β1 按 GB 50010 §6.2.6 分档（C50 以下 β1=0.80，不再与 βc 混淆；βc 按 §6.3.1 分档 1.0/0.97/0.94/0.92）；斜截面按 JGJ 3 §7.2.7 计入双排水平筋（2Ah）与轴力项。
- `coupling_beam`：斜筋项改 `sinα=h0/√(ln²+h0²)`（双交叉 ×2），弃发散的 `h0/(ln/2)`。
- `highrise_stability_drift`：`tube_in_tube` 改 1/1000、1/120；接入 `stiffness_weight_limit`（默认 1.4）。
- `load_combination`：地震组合改 GB 55002-2021 §4.3.2 `1.3(Gk+0.5Qk)+1.4Ek+0.2·1.5Wk`；准永久风载 ψq=0 不计（`S_quasi=G+ψq·Q`）；删除死参数 `wind_seismic_direction_note`。
- `highrise_wind_load`：D 类 μz10 改 0.51；按表 8.2.1 下限高度（A 5/B 10/C 15/D 30m）常数段 + 指数律上段分段积分。

### C17 `structural_steel_adv.py`

- `steel_beam_stability`：按 GB 50017 附录 C 实现工字/H 型钢 φb（λy 与 βb 双参数，βb=(l1/πiy)·√(EJ/(AG·iy²))，Perry 型+§6.2.6 修正），不再在柱曲线上二次折减；εk=√(235/fy) 改用屈服强度 fy（Q235B 235/Q355B 355）；`web_stiffener_provided=True` 时限值放宽至 170εk。
- `steel_plate_compactness`：εk 改 fy 口径；S5 翼缘限值 25→20εk；删除死参数 `stress_ratio`/`seismic_plastic_design`。
- `steel_column_base`：受拉锚栓按受拉侧数量 `tension_bolt_count` 或 `max(nb//2,1)`；`e≥Lp/2` 返回有限大应力（1e6 MPa）形成不通过校核项，不抛 `non_finite_check`；`moment_kNm`/`shear_kN` 改 `non_negative`（允许 0）；删除死参数 `section_spec`。
- `portal_frame_rafter`：摇摆柱回转半径改弱轴 `min(Ix,Iy)`；斜梁平面外稳定（附录 C φb 的 σout）纳入 `checks`。
- `space_truss_ball_joint`：压杆取弱轴 `min(Ix,Iy)`；删除死参数 `member_count`；螺栓参数改名 `bolt_tensile_kN`。
- `_section_geom`：补 `Ix>0, Iy>0` 校验，列管/角钢等缺失惯性矩显式报错。

### C18 `structural_composite_iso.py`

- `cfst_column`：按 GB 50936-2014 表 6.1.2 系数——圆管 `B=0.176·fy/213+0.974, C=−0.104·fc/14.4+0.031`，方管 `B=0.131·fy/213+0.723, C=−0.070·fc/14.4+0.026`（fy 为屈服强度）。
- `src_column`：`moment_kNm` 纳入压弯相关 `N/Nu+M/Mu≤1.0` 并加入 `checks`（Mu 为叠加估算，Nu=fcAc+fAa）。
- `prestressed_beam`：可选/可零损失项（收缩徐变、温差、拉应力）改 `non_negative`；σl1 改用钢绞线 `Ep=195000 MPa`；假设中明确张拉长度 Lt 与抗裂口径（σpc,avg≥σt）。
- `seismic_isolation_bearing`：仅传面积时按等效圆径 `D=√(4A/π)` 执行 `min(0.55D, sf·Tr)`；接入 `second_shape_factor≥5.0` 校核（有输入时）。

### 绑定与清理

- `taxonomy.py`：GB50300-01、GB50300-02 补登 `structural.pile_group_settlement`；`registry.py` 中 `load_combination`/`highrise_wind_load` 的 `gb_codes` 补 GB50300-02 与双向登记对齐；`composite_beam_stud` 必填参数改名同步。
- 清理死参数：`correction_factor`（剪力墙）、`hoop_ratio_mm2`（连梁）、`wind_seismic_direction_note`（组合）、`stress_ratio`/`seismic_plastic_design`（S 级）、`section_spec`（柱脚，几何由底板/柱尺寸决定）、`member_count`（网架）；删除死代码 `has_diag`、`_allowable_grade`、群桩沉降重复赋值段。
- 修正条文号引用：节点域 §17→§12.3.3、柱脚 §12.7 保留、剪力墙 §6.3→§7.2.7、连梁 §6.3.2→§7.2.12、组合 §6.5.1 保留、群桩 §5.3/§5.5→§5.3.5/§5.5、边缘构件表 6.4.2→表 7.2.14、地震组合增 GB 55002-2021 §4.3.2。

## 测试（独立手算更新，不固化旧错值）

- 新增/修改：`tests/test_calc_highrise.py`（双向绑定、剪力墙 Vu/ξb、连梁 Vu、组合 Se/S_quasi、风荷载分段积分真值）、`tests/test_calc_steel_adv.py`（φb/βb/εk、S 级控制等级 S2、节点域 1306.67、柱脚大偏心有限不通过、门架弱轴工况）、`tests/test_calc_composite_iso.py`（CFST fsc/N0、SRC 交互、栓钉 79.388、预应力 σl1=78.0、群桩 Ra=1154.54、隔震等效圆径与 S2）。
- 同步计数断言维持 111/structural 42（`tests/test_calc_report_cli.py`、`tests/test_calc_rebar_takeoff.py`）。

## 全量回归

- 工程计算测试（15 个 `test_calc_*` 文件）：全部通过。
- `scripts/docs/check_capabilities.py`：PASS（parser 20 命令一致）。
- 未运行 `real_ocr`；typography/document_components/benchmark 的 12 项基线失败与本次无关（上一轮基线复跑确认），本轮未触碰。
- 筛查口径限制（正式须复核）：剪力墙轴力项封顶、连梁斜筋双交叉近似、SRC 的 Mu 叠加估算、群桩沉降等效式、预应力摩擦简化式、柱脚摩擦 μ=0.4、附录 C φb 的 αb(βb) 工程等价式，均已在各 `assumptions` 声明。
