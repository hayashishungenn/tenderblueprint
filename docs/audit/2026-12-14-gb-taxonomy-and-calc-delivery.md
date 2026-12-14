# C1–C5 国标分类与工程计算交付记录（2026-12-14）

基线：`f931208`。任务书：`docs/requirements/2026-12-14-gb-taxonomy-and-engineering-calc-taskbook.md`。

## 交付内容

### C1 国标专业分类（`standards/taxonomy.py` + `schemas/gb-taxonomy.schema.json`）

- 节点 76 个：GB/T 50502-2009 施工组织设计（ORG + ORG-01～08）、GB 50300-2013 十大分部及全部子分部（01 地基与基础～10 电梯）、工业补充（IND-POWER/IND-AUTO）、危大工程 8 类（WD-01～08）。
- 每节点含 `code/name/level/parent_code/standard_ref/discipline/is_hazardous/calc_ids/legacy_units/aliases`；`schema.py` 注册 `gb_taxonomy`。
- API：`get_taxonomy_tree/get_node/list_nodes(discipline, hazardous_only)/map_legacy_unit_to_gb/classify_topics_gb/build_gb_coverage_report`。42 类旧单元 100% 映射（测试遍历 `distill/catalog_coverage.UNIT_DEFS` 全量核验）。

### C2 型钢与材料库（`engineering/materials.py` + `engineering/data/*.json`）

- `steel_sections.json`：74 规格。工字钢 I10～I40a（13）、槽钢 [8～[32a（11）、等边角钢 L40x4～L125x10（10）、H 型钢 HW/HM/HN（14）、脚手架/盘扣管 P48.3x3.6 等（5）、流体钢管 DN15～DN400（14）、方矩形管 RHS（7）。
- `construction_materials.json`：Q235B/Q355B 厚度分组（GB 50017-2017）、C15～C60（GB 50010）、40x90/50x100 木方与 12/15/18mm 胶合板、M12～M20 对拉螺栓、6x19W/6x37 钢丝绳（10～32mm、1770MPa）、YJV/VV 铜/铝电缆 1.5～240mm²。
- API：`get_section/list_sections/select_min_section/get_steel_grade/get_concrete_grade/get_timber/get_tie_bolt/get_wire_rope/get_cable_spec`。
- `pyproject.toml` 以 `artifacts = ["src/tenderblueprint/engineering/data/*.json"]` 打包进 wheel；已构建 wheel 并核验两 JSON 及两 Schema 均在包内。

### C3 七大专业 33 计算器（`engineering/calc/`）

统一框架 `base.py`：`EngineeringCalcError`（稳定 code）、有限数校验（拒 NaN/Inf/bool/非正/除零）、`CheckItem(name, actual, limit, unit, utilization, passed)`、`CalcResult(standard_refs, assumptions, params, results, checks, passed)`、`to_dict()`。

| 专业 | 数量 | 计算器 |
|---|---|---|
| 施工安全与临时结构 | 9 | `safety.scaffold_fastener`、`safety.scaffold_disklock`、`safety.cantilever_scaffold`、`safety.formwork`、`safety.tower_crane_foundation`、`safety.excavation_dewatering`、`safety.mass_concrete_thermal`、`safety.winter_concrete_thermal`、`safety.hoisting_rigging` |
| 结构施工力学 | 3 | `structural.steel_member`、`structural.anchor_bolt`、`structural.steel_bracket` |
| 暖通 | 5 | `hvac.duct_hydraulics`、`hvac.water_hydraulics`、`hvac.load_airflow`、`hvac.insulation_anticondensation`、`hvac.duct_leakage` |
| 电气 | 5 | `electrical.temp_power`、`electrical.cable_sizing`、`electrical.grounding`、`electrical.lighting`、`electrical.tray_fill` |
| 给排水 | 4 | `plumbing.water_supply`、`plumbing.drainage`、`plumbing.fire_water`、`plumbing.pressure_test` |
| 动力 | 3 | `power.steam_expansion`、`power.compressed_air`、`power.pipe_support_span` |
| 自动化 | 4 | `automation.valve_cv`、`automation.control_loop`、`automation.ups_battery`、`automation.ddc_io` |

### C4 注册表、计算书与 CLI

- `calc/registry.py`：统一注册 33 项（`calc_id/discipline/gb_codes/standard_refs/title/required_params`），`list_calculators/get_calculator/run_calculation/run_calculation_batch`（批量单项失败回收行不中断）。
- `calc/report.py`：`render_calc_markdown`（参数表/假设/结果表/结论）、`render_calc_typst`（原生 Typst 表格块）；所有文本经 `distill.modules.escape_typst_literal` 转义，含 `# $ [ ] //` 注入反例测试。
- `schemas/engineering-calc-result.schema.json` 注册为 `engineering_calc_result`，结果 `to_dict()` 可通过校验。
- CLI 新增 `calc` 子命令（第 20 命令）：`--list/--sections/--taxonomy/--id --input [--out-json/--out-md/--out-typ]/--batch`，错误统一信封 `CalcCliError`。README/AGENTS/tool-usage/capability-registry 已同步至 20 命令，`scripts/docs/check_capabilities.py` 全 PASS。

## 验证

- 新增测试 5 文件：`test_gb_taxonomy.py`（7）、`test_engineering_materials.py`（6）、`test_calc_safety_structural.py`（24）、`test_calc_mep_power_auto.py`（42）、`test_calc_report_cli.py`（6），共 85 例；每计算器含 1 pass + 1 fail + 非法输入（NaN/Inf/bool/负数或越界）拒绝；型钢全量几何一致性（`weight≈0.785A`、`Wx≈Ix/(h/2)`、`ix≈√(Ix/A)`）。
- 新增测试单独运行：85 passed。
- 全量 `.\.venv\Scripts\python.exe -m pytest -m "not real_ocr"`：junitxml 核验 `tests=2004, passed=1972, failures=13, errors=0, skipped=19`（退出码非 0 源于 13 项失败）。
- 13 项失败均为基线既有失败（typography 10、benchmark_hvac 1、document_components 1 及同类共 13），已在 `git stash` 回退至 `f931208` 状态下复现同组失败，非本次引入；本次新增 85 例全部通过，既有 42 类覆盖与 CLI 命令未破坏。

## 公式适用边界

33 计算器均为规范条文的确定性筛查模型，每项 `assumptions` 逐条声明简化口径与正式复核路径，典型边界：稳定系数为 GB 50017 b 类曲线近似；塔吊基底压力为线弹性公式、不含冲切配筋设计；大井法涌水为无压完整井近似；电缆载流量为常用工程近似值；气体 Cv 为 ISA 简化式。正式投标引用须按项目参数与规范条文由注册工程师复核，本交付不替代施工图设计与专家签认。

## 红线核对

- 零新增强制依赖：仅标准库（`math/json/dataclasses/pathlib/functools`）；`dependencies` 未改。
- 数值严格校验：`base.req_finite/positive/ranged` 拒 NaN/Inf/bool；型钢 JSON 经几何一致性测试全量复验。
- Typst 转义复用既有 `escape_typst_literal`；UTF-8 without BOM；未运行 `real_ocr`；无本机私有路径与真实标书内容；既有 19 命令与 42 类覆盖测试保持。

## 独立审核整改（7fc7082 复审后）

复审发现型钢标称值失真、公式量纲错误、除零崩溃与 Typst 注入缺口，已逐项修复并补金标准回归：

- 型钢按 GB/T 706-2016 / GB/T 11263-2017 原表重录（工字/槽钢 Ix/Wx/Iy、角钢 A/Ix/Wx（按 h-z0）/Iy、HW/HM/HN 全量）；[16a 按审查真值（Wx 136.25、Iy 78.7）、[32a Ix=7110；P48.3x3.6 内径 41.1。对拉螺栓按 Q235 ft^b=170MPa、Q355B 按 GB 50017 表 4.4.1（40~63:290、63~80:280、80~100:270）、铝芯 R0 对齐 GB/T 3956。
- 新增 `check_ge` 消反向 `check_le` 与临界除零；稳定系数改 GB 50017 附录 D 含 fy 解析式，双轴取小、受压长细比限 150。
- 模板 t0=200/(T+15) 且 T>-15、面板挠度线荷载 /1e3、`pouring_height_m` 参数化；冬期出机温度补水比热 4.2；悬挑 La≥1.25L、锚筋按 M/La 且拉环 50MPa、绳安全系数≥6、腹板抗剪 h·tw；吊装安全系数默认 6 且计动载 1.1 与不均衡系数。
- 锚栓纯剪允许 0、剪力改单颗口径、锥体除 1.5 并标群锚折减；角焊缝 ffw 按牌号（160/200）、受力方向与 βf 叠加式校核。
- 防结露 Rreq 分子分母更正且 Tamb≤Tdew 直接判不通过；漏风按 GB 50243 §4.2.5 coef·P^0.65；风管沿程用当量流速 ve；阀门 Kv/Cv=1.156 且气体 ΔP<P1+温度修正；4-20mA 双线往返并扣负载电阻；消防泵扬程/静压分离且水池 0 直接不通过；DDC 支持 0 点、无容量以 999 利用率不通过。
- 脚手架量纲分离与连墙 Nlw+3≤8、盘扣 μ=1.5 且长细比限 150；塔吊计 H·d、e>B/6 三角形分布按短边；基坑改校未截断降深比；给水单式 hf+Pmin≤Pav、排水二分上界 0.938、试压由流量反算流速；电气 phases 拒 bool 且单相默认 220V、计数整数校验、接地利用系数按 a/l 与 n 插值；蒸汽按固定支架间距且去虚构管径、压空统一标况、支吊架双控取小。
- Typst 全部单元格（含数值）经转义、标题折行、`_fmt` 拒非有限；材料库拒非正/非有限厚度，registry 统一转 `EngineeringCalcError`，CLI 写出捕获 OSError、读 JSON 用 utf-8-sig、batch 支持 --out-json，Schema `results` 加入 required。
- 测试整改：33 计算器补独立手算数值 `pytest.approx` 金标准断言，新增 `test_calc_remediation.py` 覆盖纯剪/弱轴/高湿防结露/GB 50243/回路双线/气体 Cv/DDC 0 点/T=-10 等分支，材料库补标称值金标准（I16/I20a/[16a/[32a/L40x4/L125x10/HW200x200/HN400x200/M16/Q355B），Typst 补数值单元格与多行标题注入反例并删除假断言。

整改后验证：新增与受影响测试全绿；全量 `-m "not real_ocr"` junitxml 核验 `tests=2024, passed=1992, failures=13, errors=0, skipped=19`，13 项失败与基线清单完全一致（typography 10、benchmark_hvac 1、document_components 1 及同类），无新增失败。
