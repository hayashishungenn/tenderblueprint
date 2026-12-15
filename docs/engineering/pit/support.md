# S87–S88 基坑围护结构与支撑体系手册（pit_support）

定位：S87 围护结构适用边界与基本校核、S88 支撑体系校核。全部为筛查级计算，不构成正式设计、施工图或安全签认；围护弹性地基梁内力求解、有限元分析等需专项分析，入参未明确提供设计作用时一律阻断，不自求内力冒充。

## 1. 注册清单（PIT_CALCS，七元组）

模块 `src/tenderblueprint/engineering/calc/pit_support.py`，`discipline=safety`，`gb_codes` 沿用旧坑类已登记节点 `WD-01`/`GB50300-01`（合并时待 I 确认与新 pit 节点映射并双向登记，子分支不引入未登记代码）。

| calc_id | 标题 | refs |
|---|---|---|
| `safety.pit_support_section_capacity` | 板桩/型钢/排桩/SMW/地连墙截面校核 | JGJ 120-2012、GB 50017-2017、GB 50010-2010 |
| `safety.pit_support_embedment` | 嵌固深度与抗倾覆校核 | JGJ 120-2012 |
| `safety.pit_support_anchor` | 桩锚锚索轴力与自由段校核 | JGJ 120-2012、GB 50017-2017 |
| `safety.pit_support_steel_strut` | 钢支撑轴心受压稳定校核 | JGJ 120-2012、GB 50017-2017 |
| `safety.pit_support_brace_rc` | 混凝土支撑轴压与受弯筛查 | JGJ 120-2012、GB 50010-2010 |
| `safety.pit_support_corner_brace` | 斜撑与角撑轴力及双面稳定校核 | JGJ 120-2012、GB 50017-2017 |
| `safety.pit_support_column` | 立柱与格构柱稳定校核 | JGJ 120-2012、GB 50017-2017、GB 50010-2010 |
| `safety.pit_support_strut_assembly` | 围檩冠梁截面及支撑装拆工况校核 | JGJ 120-2012、GB 50017-2017、GB 50010-2010 |
| `safety.pit_support_stacked` | 双排桩与咬合桩适用边界筛查 | JGJ 120-2012、GB 50010-2010 |

与旧 ID 分工：旧 `safety.cantilever_pile`（单层干土朗肯筛查，无地下水输入）保留；本模块新 `embedment` 承担分层与水土分算口径，不占用、不改义旧 ID。霹雳对标类目说明：网站公开清单仅作功能类目对照，本实现独立编写，未复制商业代码/文案/系数表。

## 2. 标准与待核登记

- 引用版本以既有注册表为准：JGJ 120-2012、GB 50017-2017、GB 50010-2010。**具体条文号未逐项核到原文页码者一律标待核**，下表逐项登记：
- 筛查限值（待核）：嵌固抗倾覆 `Kov` 下限 1.20（输入只能上调，封底 `max(输入, 1.20)` 防放水）；悬臂 `D/H≥0.8` 构造筛查；钢支撑/角撑长细比上限 150；格构柱整体长细比上限 150、分肢 40；混凝土支撑长细比上限 100（可经 `max_slenderness` 覆盖，覆盖值仍须为正有限）；静水重度 γw=9.81 kN/m³；温度全约束系数 α=1.2e-5/℃。以上数值正式设计须按对应规范条文复核后替换。
- 材料库取值（待核来源）：Q235B/Q355B 厚度分组设计强度取自 `engineering/data/construction_materials.json`（厚度分组字段源自 GB 50017-2017 附表口径，逐格页码待核）；I32a（tw=9.5mm）取 215 MPa 分组、I28a 同理——分组边界条文待核，登记于此以备 I 侧核页码后销项。混凝土强度取材料库（C30 fc=14.3、C40 fc=19.1 MPa 等，GB 50010 口径）。
- 材料库覆盖范围：型钢规格须为材料库已收录项（工字钢至 HW/HM 等 74 项，含 I28a/I32a/I36a、HW300x300 等），库外规格（如 HW400x400）抛 `section_not_found` 拒绝，禁止在本模块硬编截面表；扩库走 I 登记。

## 3. 共用约定

- 单位：深度 `_m`（向下为正，自地表计量，禁止深度与高程混填）、压力/强度 `_kPa`/`_MPa`、重度 `_kN_m3`、力 `_kN`、力矩 `_kNm`、长度 `_mm`、角度 `_deg`。量纲错位由范围检查拒绝（如桩距填 mm 数值当 m）。
- 水土口径：`water_mode` 三选一显式声明——`dry`（明确无地下水，须项目声明）、`hydrostatic`（水位以上 γ、以下 γ'=γsat-γw，有效应力 σv' 与静水压 u 分开叠加，禁止饱和重度与 u 双计）、`undrained_total`（总应力不排水：pa=σv+q-2cu，φ/c 不参与，不得与有效应力混用）。`hydrostatic` 必须给出 `groundwater_depth_m` 且水位下层须给饱和重度，缺失阻断，不默认干土通过。
- 坑内水位：`pit_water_mode=dewatered_below_pit_bottom` 为已疏干至坑底假定（被动侧孔压取 0）；`not_dewatered`（坑内未疏干/坑外承压水）本筛查无模型，显式 `pending_verification` 阻断。
- 边界容差：沿用 `base.check_le/check_ge` 的 1e-9 相对 eps 判过语义，界值恰等计通过（如板桩 Mcap=430 时 M=430 判过），已在测试中显式断言。
- 设计作用透传：`section_capacity` 的 `design_moment_*`、`anchor` 的 `design_pressure_kPa` 与滑裂面距离、`stacked` 的前后排弯矩/连梁作用、装拆的 `line_load_kN_m` 与连续梁系数均须外部给定，缺项阻断；自求内力路径（滑裂面、弹性地基梁、框架分析）不在本模块，阻断为需专项分析。
- `passed` 统一语义（与 I 侧 contract 一致，S95 手册保留）：`passed=True` 仅指已给校核项全部通过，不含 `pending_items` 待核项。机读覆盖四项：`anchor` 缺抗拔/锁定力（`bonded_pullout_capacity`/`lock_off_force`）、`column` 格构柱缺缀板剪力或柱脚偏心（`batten_shear`/`base_eccentricity`）、`steel_strut` 缺温度力/预加力（`temperature_force`/`prestress_force`）、`brace_rc` 压弯相关面（`pm_interaction_curve`，恒列示）；调用方与端到端必须连读该字段，不得以 `passed=True` 冒充缀板/柱脚已校核。

## 4. 逐项模型与手算基准（合成数据）

1. **section_capacity**：每延米口径 `Mcap=W·f/1000`（W=2000 cm³/m×215 MPa=430 kN·m/m；混入 `pile_spacing_m` 抛 `param_conflict`）；型钢按单根截面；SMW 按 `W/s` 折算（强度只计型钢）；灌注排桩/地连墙按 GB 50010 等效矩形应力图 `Mcap=fy·As·(h0-x/2)`，I 侧锚点 b300/h600/h0=540/fc14.3/fy360/As1000 → x=83.916mm、Mu=179.295 kN·m，超筋按 ξb 封顶并置 `over_reinforced`。桩距折算只许「单桩÷距」，反向混乘拒绝。
2. **embedment**：分层朗肯水土压力绕桩底支点取矩。干土 phi30/c0/γ18/H5：坑底 pa=30.0 kPa，Kov=1.461（D=6）；phi0/c0：pa=90、Kov=0.162 不通过。超载 q 全程参与主动侧。`system_type=cantilever` 另设 D/H≥0.8；`anchored/strutted` 不设该比（绕桩底倾覆对有支撑体系不具控制意义，仅构造筛查，控制工况须外部分析给出）。有效限值 `Kreq=max(输入, 1.20)`。
3. **anchor**：`Nh=e·sh·sv`、`T=Nh/cosθ`（100×2×3/cos15°=621.166 kN）。缺 `slip_surface_distance_m` → `pending_verification`；自由段未穿滑裂面 → `not_applicable`。抗拔承载力、锁定力只许透传校核，无入参时明示待核，不自算抗拔后判通过。
4. **steel_strut**：`N=e·sh·sv`；长细比按实际侧向支点间距 L0（整跨与系梁分段不得混用），稳定系数走 `base.phi_stability`（b 类曲线近似）。温度全约束筛查 `ΔN=αEAΔT`、预加力透传，均缺即待核不静默计零。
5. **brace_rc**：轴压上限 `A·fc`（800×800/C40=12224 kN，非承载力设计值）与纯弯上限分项筛查；缺 `design_moment_kNm` 阻断（偏心弯矩缺项不得只按轴压假通过）；压弯相关作用面未复核明示待核。
6. **corner_brace**：`N=F/(cosα·cosβ)`（45° 时 1.414 倍）；平面内/外长细比双面取小 φ 控制（单取平面内被拒绝）。围檩角部扭转无模型待核。
7. **column**：格构柱组合回转半径 `i=√(I/A)`（4 分肢方形布置 I=Σ(Ii+A·(s/2)²)），整体与分肢长细比双控；单角钢 i 代替整体被拒绝。缀板抗剪与柱脚偏心成对透传校核（成对缺一阻断、双缺明示待核）。
8. **strut_assembly**：简支跨中 `M=wL²/8`（40×8²/8=320 为下限基准）；连续梁系数须外部给定（`support_moment_factor`/`span_moment_factor` 乘 wL²），禁一律按简支。装拆工况 `stages` 逐项追溯：深度严格单调递增、状态单调（未装→已装→拆除），超挖未装、未浇底板拆撑、强度未达拆撑逐项计数并列示 reasons。
9. **stacked**：双排桩为空间框架，前后排与连梁的设计作用/承载力全透传，缺项 `pending_verification`，禁止两排悬臂承载力简单相加冒充整体抗倾覆；咬合桩按单桩分摊宽度=s 筛查（s≥d 不成立抛 `not_applicable`），水止（接头水压/止水承载）与受力分开校核，缺水止阻断套刚度。

## 5. 不适用与待核清单（显式阻断，不静默通过）

- 坑内未疏干/承压水顶托、坑外水位高于坑底的承压工况：`not_dewatered` 阻断。
- 弹性地基梁/有限元内力求解、整体稳定与滑裂面搜索、空间框架分析、压弯相关作用面、围檩角部扭转、格构柱缀板焊缝与柱脚锚固细节、板桩锁口与腐蚀折减、水泥土抗弯贡献与止水、槽段接头：均待核或需专项分析。
- `anchored/strutted` 的 `embedment` 绕桩底 Kov 仅构造筛查（R3），不得读作「安全通过」。
- 稳定/承载力条文号、限值与厚度分组页码未核者见 §2，核定后销项。

## 6. 验证记录

- 命令：`uv run --extra dev python -m pytest tests/test_pit_support.py -q -p no:cacheprovider`（20 passed 注：首版计数以提交时实测为准）。
- 测试覆盖矩阵：每项含通过/失败/边界恰等/缺参/量纲类型（NaN/Inf/bool/字符串/负值）/异常值/单变量扰动方向/不适用阻断；旧坑类断言保留不变。
