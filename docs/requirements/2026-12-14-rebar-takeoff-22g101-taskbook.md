# 2026-12-14 22G101 平法钢筋算量、翻样与定尺下料优化任务书（C15）

前置任务书：C1–C5（33 计算器）、C6–C10（品茗/广联达 27 计算器）、C11–C14（盈建科/PKPM/探索者/天正 26 计算器，累计 86 计算器）。

## 一、建设目标

严格依据国家建筑标准设计图集 **`22G101-1`（柱/剪力墙/梁/板）、`22G101-2`（楼梯）、`22G101-3`（独立基础/承台/筏板）** 与 `GB/T 1499.2`（钢筋理论重量），实现纯 Python 零外部重依赖的**平法钢筋算量、翻样下料长度计算与定尺优化排样引擎（C15）**，共新增 **7 个计算器**（使全仓工程计算器总计达到 **93 个**），可一键输出钢筋配料单（JSON / Markdown / Typst / SVG 汇总）并接入 `tenderblueprint calc`。

## 二、核心平法规则与硬性约束

1. **理论重量与弯曲/弯钩口径**（`GB/T 1499.2` + `22G101`）：
   - 钢筋理论线重：$w = 0.0061654 \cdot d^2$（或国标常用表值 `0.00617 * d^2` kg/m，统一在 `assumptions` 声明并校验 `d` 为标准公称直径 `6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40` mm）。
   - 弯钩增长值：180° 弯钩 `6.25d`（HPB300）；135° 抗震箍筋/拉筋弯钩单端 `1.9d + max(10d, 75mm)`（两端乘 2）；90° 弯折按外包扣除弯曲调整值或中心线净长口径并在 `assumptions` 明确声明。
   - 锚固与搭接长度：直接复用 C12 `structural.rebar_anchorage_lap` 的 `22G101-1` 锚固/搭接函数（$l_{ab}, l_{abE}, l_a, l_{aE}, l_l, l_{lE}$），严禁重复硬编码不一致的锚固系数。
2. **代码与测试红线**：
   - 全部放在 `src/tenderblueprint/engineering/calc/rebar_takeoff.py`，零新增强制依赖，UTF-8 without BOM，严格 `base.py` 有限数/整数/`bool` 校验。
   - 每个计算器输出按直径分级的 `rebar_schedule`（`diameter_mm`, `grade`, `item_name`, `single_length_mm`, `count`, `total_length_m`, `weight_kg`）以及总重量 `total_weight_kg` 与单位指标（如含钢量 `kg/m³` 或 `kg/m²`）。
   - 注册到 `registry.py`（总计 93 个计算器）并绑定到 `standards/taxonomy.py` 对应节点 `calc_ids`。
   - 新增 `tests/test_calc_rebar_takeoff.py`：全部 7 个计算器均含**独立手算数值 `pytest.approx` 金标准 pass + 构造超限/高损耗率 fail + 非法输入拒绝**测试。

---

## 三、7 个钢筋算量与翻样计算器明细

1. **`rebar.column_takeoff`**（框架柱 KZ 平法钢筋算量，`22G101-1`）
   - 纵筋：支持底层（含基础插筋直锚/弯锚判别）、中间层、顶层，考虑搭接连接/机械连接与楼层净高 $H_n$。
   - 箍筋：加密区长度 $L_{enc} = \max(H_n/6, h_c, 500\text{ mm})$，加密区与非加密区根数、多肢箍（外箍 + 内箍/拉筋）单根长度（含 135° 抗震弯钩）与总重量，校核含钢量与最小配筋率。
2. **`rebar.beam_takeoff`**（框架梁 KL/WKL 平法钢筋算量，`22G101-1`）
   - 纵筋：上部通长筋、左右支座负筋（第一排 $L_n/3$、第二排 $L_n/4$）、下部纵筋（直锚 $\ge l_{aE}$ vs 弯锚 $b_c - c + 15d$ 自动判别）、侧面构造/抗扭腰筋（G/N）。
   - 箍筋：加密区长度（一级抗震 $\max(2h_b, 500)$，二～四级 $\max(1.5h_b, 500)$）、起步 `50mm` 根数公式、单根长度（含 135° 弯钩）及总配料重量与含钢量。
3. **`rebar.slab_takeoff`**（现浇楼板 LB 平法钢筋算量，`22G101-1`）
   - 双向底筋/面筋（按起步 `min(s/2, 50mm)` 计算根数 `ceil((net - 2*start)/s) + 1`）、支座负筋（含板内延伸 + 弯折高度）及垂直分布筋长度与根数，输出每平方米含钢量 `kg/m²`。
4. **`rebar.shear_wall_takeoff`**（剪力墙 Q 平法钢筋算量，`22G101-1`）
   - 双排水平分布筋、双排竖向分布筋（含搭接/锚固）、拉筋（支持 `rectangular` 矩形布置与 `plum_blossom` 梅花布置，梅花布置根数为矩形 2 倍口径），汇总各直径重量与墙体含钢量。
5. **`rebar.foundation_takeoff`**（独立基础 DJ / 承台 CT / 筏板平法钢筋算量，`22G101-3`）
   - X/Y 向底板（及可选顶板）受力筋，支持 `22G101-3` 独立基础边长 $\ge 2.5\text{ m}$ 时外侧第一根满长、其余按 `0.9 * L` 缩减的构造选项，汇总配料重量与每立方米含钢量。
6. **`rebar.stair_takeoff`**（板式楼梯 AT/BT 平法钢筋算量，`22G101-2`）
   - 按水平净跨与层高计算斜板倾角 $\cos\alpha$ 与斜长，计算梯板下部受力筋、上部支座负筋/通长筋、分布筋的长度、根数与总重量。
7. **`rebar.cutting_stock`**（钢筋定尺优化下料 / 1D Cutting Stock 排样）
   - 输入需求清单 `demands: [{length_mm, count, label?}]`、直径 `diameter_mm`、定尺长度 `stock_length_mm`（默认 `12000` 或 `9000`）、单次切口/余量 `kerf_mm`（默认 `0`）、允许最大损耗率 `max_waste_percent`（默认 `5.0%`）；
   - 实现确定性 First-Fit Decreasing（FFD）与 Best-Fit Decreasing（BFD）双策略择优排样（拒绝单段长度超过 `stock_length_mm` 并显式报错或提示需接长），输出每根定尺的切割方案、余料长度、所需原料总根数、净重、毛重与综合损耗率，并校核 `waste_percent <= max_waste_percent`。

---

## 四、验收标准

- 新增 `tests/test_calc_rebar_takeoff.py`，全量 7 项含独立手算 `pytest.approx` 金标准 pass + fail + 非法输入拒绝测试；
- 同步更新 `docs/audit/2026-12-14-rebar-takeoff-delivery.md`，运行全部工程计算测试（覆盖全部 93 个计算器）与 `scripts/docs/check_capabilities.py` 全部 PASS 后提交。
