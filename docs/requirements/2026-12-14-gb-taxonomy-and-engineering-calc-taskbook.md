# 2026-12-14 国标专业分类体系与七大专业施工工程计算引擎任务书（C1–C5）

基线提交：`f931208`。

## 一、背景与建设目标

现有方案模块覆盖体系仅采用临时 5 类 42 单元划分，且方案内容缺少确定性的工程计算支撑（仅具备进度排程、平面几何与清单单位换算）。本任务书旨在完成两项核心能力升级：

1. **按现行国家标准建立统一的施工组织设计与专业专项方案分类体系（C1）**：以《建筑工程施工质量验收统一标准》GB 50300-2013 附录 B、《建筑施工组织设计规范》GB/T 50502-2009、住建部 37 号令/建办质〔2018〕31 号危大工程清单，以及工业管道/锅炉/自动化仪表国标（GB 50235、GB 50273、GB 50093）为事实源，建立机器可读的专业分类树，并兼容映射既有 42 类单元。
2. **参照品茗/广联达安全计算及各机电专业施工方案计算需求，建立内置国标型钢/材料库与七大专业工程计算引擎（C2–C4）**：覆盖**施工安全与临时结构、结构施工力学、暖通、电气、给排水、动力、自动化**共 7 大专业（明确排除工程量算量），所有计算均输出可溯源的验算过程、限值判定、Markdown/Typst 专项计算书片段，并接入 CLI 与 Schema 校验。

## 二、硬性约束

1. **零新增强制第三方依赖**：所有型钢/材料数据与工程计算使用 Python 标准库（`math`、`decimal`、`json`、`dataclasses`）实现；确保 `pyproject.toml` 将 `src/tenderblueprint/engineering/data/*.json` 正确打包进 wheel。
2. **规范与数值严谨性**：
   - 严禁静默容忍 `NaN`/`Inf`/`bool`/非正尺寸/除零；统一使用有限数校验并抛出带稳定错误码的 `EngineeringCalcError`。
   - 每个计算结果必须显式携带 `standard_refs`（引用的现行规范号）、`assumptions`（计算假设与适用边界）、逐项 `checks`（含 `name`, `actual`, `limit`, `unit`, `utilization`, `passed`）及总判定 `passed: bool`。
   - 规范版本核准：采用现行有效版本（`JGJ/T 46-2024` 替代 JGJ 46-2005、`JGJ/T 187-2019` 替代 JGJ 187-2009、`GB 55023-2022`、`GB 55034-2022`、`JGJ/T 231-2021`、`JGJ 130-2011`、`JGJ 162-2008`、`GB 50496-2018`、`GB 50017-2017`、`GB 50736-2012`、`GB 50243-2016`、`GB 50015-2019`、`GB 50974-2014`、`GB 50235-2010`、`GB 50093-2013`）。
   - 型钢数据不得凭空乱填：内置 JSON 必须通过几何物理一致性校验测试（如单重 `weight ≈ 0.785 * A`、`Wx ≈ Ix / (h/2)`、`ix ≈ sqrt(Ix / A)`）。
3. **安全与向后兼容**：
   - 不破坏既有 `distill/catalog_coverage.py` 的 42 类覆盖测试与既有 CLI 命令。
   - Typst 计算书输出必须做好字符串/内容转义，严防 Typst 代码注入。
   - 所有文件使用 UTF-8 without BOM，文本读写显式指定 `encoding="utf-8"`。
   - 禁止运行 `real_ocr` 测试，禁止引入本机私有路径或真实标书内容。

---

## 三、分批次实施任务（C1–C5）

### C1：国家标准专业分类体系

新增 `src/tenderblueprint/standards/taxonomy.py` 与 `schemas/gb-taxonomy.schema.json`（并在 `schema.py` 注册）：

1. **分类树结构**（每节点含 `code`, `name`, `level`, `parent_code`, `standard_ref`, `discipline`, `is_hazardous`, `calc_ids`, `legacy_units`, `aliases`）：
   - **施工组织设计大类（`GB/T 50502-2009`）**：`ORG-01` 工程概况、`ORG-02` 施工部署（总体部署/区段流水/专业交接）、`ORG-03` 施工进度计划及保障、`ORG-04` 施工准备与资源配置计划、`ORG-05` 施工现场平面布置、`ORG-06` 主要施工管理计划（质量/安全文明/绿色环保/成品保护/样板/通病）、`ORG-07` 季节性施工与应急管理（冬期/雨季/防台防汛/防暑防寒/防疫/应急）、`ORG-08` 竣工验收与移交保修。
   - **GB 50300-2013 十大分部及全部子分部**：
     - `GB50300-01` 地基与基础（地基、基础、基坑支护、地下水控制、土方、边坡、地下防水）
     - `GB50300-02` 主体结构（混凝土结构、砌体结构、钢结构、钢管混凝土结构、型钢混凝土结构、铝合金结构）
     - `GB50300-03` 建筑装饰装修（地面、抹灰、门窗、吊顶、轻质隔墙、饰面板、饰面砖、幕墙、涂饰、裱糊与软包、细部、装修改造）
     - `GB50300-04` 建筑屋面（基层与保护层、保温与隔热、防水与密封、瓦面与板面、细部构造）
     - `GB50300-05` 建筑给水排水及供暖（室内给水、室内排水、室内热水、建筑中水与泳池、室内采暖、室外给排水及供热管道、饮用水、消防给水）
     - `GB50300-06` 建筑电气（室外电气、变配电室、供电电源及低压配电、电力照明、备用和不间断电源、防雷及接地）
     - `GB50300-07` 智能建筑（通信网络、信息安全、信息化应用、建筑设备管理系统 BA/DDC、公共安全、机房工程、综合布线、防雷接地）
     - `GB50300-08` 通风与空调（送排风、防排烟、除尘、空调系统、净化空调、空调水系统、制冷设备及系统、系统调试）
     - `GB50300-09` 建筑节能（围护结构节能、暖通空调及冷热源节能、配电照明节能、监测控制）
     - `GB50300-10` 电梯（曳引/强制电梯、液压电梯、自动扶梯与自动人行道）
   - **工业与动力/自动化补充大类**：
     - `IND-POWER` 动力工程（`GB 50235-2010` 工业金属管道、`GB 50273-2022` 锅炉及换热站、`GB 50029` 压缩空气站、蒸汽与供热管网）
     - `IND-AUTO` 自动化仪表与控制工程（`GB 50093-2013` 取源部件、控制阀与执行机构、仪表管线、DCS/PLC 控制系统调试）
   - **危大工程安全专项大类（住建部 37 号令 / 建办质〔2018〕31 号 + `GB 55023-2022` + `GB 55034-2022`）**：
     - `WD-01` 基坑工程、`WD-02` 模板工程及支撑体系、`WD-03` 起重吊装及起重机械安装拆卸工程、`WD-04` 脚手架工程、`WD-05` 拆除工程、`WD-06` 暗挖工程、`WD-07` 其他危大工程（幕墙、钢结构、人工挖孔桩等）、`WD-08` 施工现场临时用电（`JGJ/T 46-2024`）。
2. **核心 API**：
   - `get_taxonomy_tree()` / `get_node(code)` / `list_nodes(discipline=..., hazardous_only=...)`
   - `map_legacy_unit_to_gb(unit_name)`：确保既有 42 类单元全部有确定性的国标节点归属（无遗漏）。
   - `classify_topics_gb(topics)`：按主题关键词归类到国标节点。
   - `build_gb_coverage_report(modules)`：按国标分部/大类统计模块覆盖率与关联计算器覆盖情况。

---

### C2：国标型钢、管材与常用工程材料标准库

新增 `src/tenderblueprint/engineering/materials.py` 及内置数据文件 `src/tenderblueprint/engineering/data/`：

1. **`steel_sections.json`**（单位统一标注：`mm`, `cm2`, `kg/m`, `cm4`, `cm3`, `cm`）：
   - 热轧工字钢（`GB/T 706-2016`）：至少覆盖 `I10, I12.6, I14, I16, I18, I20a, I20b, I22a, I25a, I28a, I32a, I36a, I40a`（施工悬挑、卸料平台、主梁常用全系列）。
   - 热轧槽钢（`GB/T 706-2016`）：至少覆盖 `[8, [10, [12.6, [14a, [16a, [18a, [20a, [22a, [25a, [28a, [32a`。
   - 热轧等边角钢（`GB/T 706-2016`）：至少覆盖 `L40x4, L50x5, L63x6, L75x6, L75x8, L80x8, L90x8, L100x8, L100x10, L125x10`。
   - 热轧 H 型钢（`GB/T 11263-2017`）：至少覆盖 `HW100x100, HW150x150, HW200x200, HW250x250, HW300x300, HM150x100, HM200x150, HM250x175, HM300x200, HN150x75, HN200x100, HN250x125, HN300x150, HN400x200`。
   - 常用圆钢管与方矩形管（`GB/T 3091` / `GB/T 8163` / `GB/T 6728` / `JGJ 130` / `JGJ/T 231-2021`）：
     - 脚手架/盘扣管：`P48.3x3.6`, `P48.3x3.2`, `P48.3x3.0`, `P60.3x3.2`, `P42x2.5`；
     - 流体钢管（DN15–DN400 常用外径、壁厚、内径、线重）；
     - 常用方矩形管：`RHS40x40x2.5`, `RHS50x50x3.0`, `RHS60x40x3.0`, `RHS80x40x3.0`, `RHS80x80x4.0`, `RHS100x50x4.0`, `RHS100x100x4.0`。
2. **`construction_materials.json`**：
   - 钢材牌号设计值（`Q235B`, `Q355B`，按 `GB 50017-2017` 厚度分组，含 `f`, `fv`, `E`, `density`）。
   - 混凝土等级（`C15`–`C60`，按 `GB 50010` 含 `fc`, `ft`, `Ec`, `density`）。
   - 模板木方与胶合板参数（40×90、50×100 木方，12/15/18mm 胶合板 `fm`, `fv`, `E`）。
   - 对拉螺栓（`M12`, `M14`, `M16`, `M18`, `M20` 有效截面与抗拉设计值）。
   - 钢丝绳（`GB/T 20118` 6×19W / 6×37 直径 10–32mm 公称抗拉强度 1770 MPa 最小破断拉力）。
   - 常用铜芯/铝芯电力电缆（YJV / VV，截面 1.5–240 mm² 载流量、电阻 $R_0$、电抗 $X_0$）。
3. **查询与选型 API**：
   - `get_section(spec)`、`list_sections(family=None)`、`select_min_section(family, *, min_wx=None, min_ix=None, min_area=None)`（按最轻线重自动推荐最小达标型钢）。
   - `get_steel_grade(grade, thickness_mm=16.0)`、`get_concrete_grade(grade)`、`get_wire_rope(diameter_mm, construction="6x19W")`、`get_cable_spec(section_mm2, conductor="Cu")`。

---

### C3：七大专业工程计算引擎（`src/tenderblueprint/engineering/calc/`）

建立统一基础框架 `calc/base.py`（`EngineeringCalcError`、`CheckItem`、`CalcResult`、有限数校验辅助、`to_dict()`），并实现以下 7 个专业模块（共 **28 个确定性计算器**）：

1. **`calc/safety.py`（施工安全与临时结构，9 个计算器）**：
   - `safety.scaffold_fastener`：扣件式落地脚手架（`JGJ 130-2011` + `GB 55023-2022`）——小横杆/大横杆抗弯与挠度、扣件抗滑移、立杆轴力/长细比/稳定承载力、连墙件与地基承载力。
   - `safety.scaffold_disklock`：盘扣式支撑架/脚手架（`JGJ/T 231-2021` + `GB 55023-2022`）——自动查 `P48.3x3.2` / `P60.3x3.2` 截面，验算立杆稳定性、可调托撑、高宽比与抗倾覆。
   - `safety.cantilever_scaffold`：型钢悬挑脚手架/悬挑卸料平台（`JGJ 130-2011` + `GB 50017-2017`）——查型钢库与钢丝绳库，验算悬挑梁抗弯/抗剪/挠度、钢丝绳斜拉安全系数、锚环抗拉与楼板局部承压。
   - `safety.formwork`：楼板/梁/墙柱模板体系（`JGJ 162-2008`）——新浇混凝土侧压力、面板/次楞/主楞抗弯抗剪与挠度、对拉螺栓拉力。
   - `safety.tower_crane_foundation`：塔吊天然地基矩形基础（`JGJ/T 187-2019`）——工作与非工作工况基底最大/最小压力、偏心距、抗倾覆安全系数、冲切与基础弯矩估算。
   - `safety.excavation_dewatering`：基坑土压力与井点降水（`JGJ 120-2012`）——朗肯主动/被动土压力、无压完整井大井法基坑总涌水量、单井出水量与所需井数。
   - `safety.mass_concrete_thermal`：大体积混凝土温控（`GB 50496-2018`）——绝热温升、中心最高温度、里表温差（≤25℃）、降温速率及最小保温层厚度估算。
   - `safety.winter_concrete_thermal`：冬期施工混凝土热工计算（`JGJ/T 104-2011`）——拌合物理论出机温度、入模温度（≥5℃）与综合蓄热法保温层热阻估算。
   - `safety.hoisting_rigging`：起重吊装索具与地基验算（`JGJ 276` / `GB/T 20118`）——多肢吊索角度放大与安全系数、吊耳承压/剪切、汽车吊支腿接地比压与路基板面积。

2. **`calc/structural.py`（结构施工力学，3 个计算器）**：
   - `structural.steel_member`：受弯/轴心受压/压弯型钢构件承载力与挠度验算（`GB 50017-2017`，联动 `materials.py` 型钢库）。
   - `structural.anchor_bolt`：预埋件锚筋/化学锚栓拉剪复合受力验算（`GB 50010` / `JGJ 145`）。
   - `structural.steel_bracket`：施工用型钢牛腿/三角支架内力与角焊缝强度验算（`GB 50017-2017`）。

3. **`calc/hvac.py`（暖通工程，5 个计算器）**：
   - `hvac.duct_hydraulics`：风管水力计算（矩形当量圆径、沿程摩擦阻力、局部阻力、风速校核与风机全压裕量，`GB 50736-2012`）。
   - `hvac.water_hydraulics`：空调冷冻/冷却水管水力与水泵扬程、轴功率/电机功率、`NPSHa` 校核。
   - `hvac.load_airflow`：冷热负荷、送风量、换气次数、冷冻水流量与风口风速校核。
   - `hvac.insulation_anticondensation`：管道/风管防结露最小保温层厚度计算（`GB 50264` / `GB 50736`）。
   - `hvac.duct_leakage`：低压/中压/高压风管严密性允许漏风量与实测达标判定（`GB 50243-2016`）。

4. **`calc/electrical.py`（电气工程，5 个计算器）**：
   - `electrical.temp_power`：施工现场临时用电负荷汇总（需要系数法 $P_j, Q_j, S_j, I_j$）与变压器容量选型（`JGJ/T 46-2024`）。
   - `electrical.cable_sizing`：电缆截面积三控校核（载流量校正、三相/单相电压降 $\Delta U\%$、热稳定最小截面，`GB 50054` / `JGJ/T 46-2024`，联动电缆库）。
   - `electrical.grounding`：人工垂直接地体与复合接地网接地电阻计算与限值判定（`JGJ/T 46-2024` / `GB 50057`）。
   - `electrical.lighting`：利用系数法照度与灯具数量校核（`GB 50034`）。
   - `electrical.tray_fill`：电缆桥架与穿线管填充率、均布荷载校验（`GB 50303-2015`）。

5. **`calc/plumbing.py`（给排水工程，4 个计算器）**：
   - `plumbing.water_supply`：建筑给水设计秒流量（平方根法/概率法近似）、经济流速管径与海曾-威廉水头损失（`GB 50015-2019`）。
   - `plumbing.drainage`：重力排水管曼宁公式流速、充满度与坡度校核（`GB 50015-2019`）。
   - `plumbing.fire_water`：消火栓/喷淋系统水泵扬程、最不利点静/动压与消防水池有效容积校验（`GB 50974-2014`）。
   - `plumbing.pressure_test`：管道水压试验压力与冲洗最小流速/流量校验（`GB 50242`）。

6. **`calc/power.py`（动力工程，3 个计算器）**：
   - `power.steam_expansion`：蒸汽/高温热水管道热膨胀伸长量、补偿器补偿量裕度与固定支架推力（`GB 50235-2010`）。
   - `power.compressed_air`：压缩空气管道流速、管径与沿程压降校验（`GB 50029`）。
   - `power.pipe_support_span`：金属管道水平支吊架最大允许跨距（强度+刚度双控）及含介质/保温/试压水荷载汇总。

7. **`calc/automation.py`（自动化与智能化工程，4 个计算器）**：
   - `automation.valve_cv`：液体/气体调节阀流通能力 $C_v$ / $K_v$ 计算与选型阀权度/开度校核（`IEC 60534` / `GB/T 17213`）。
   - `automation.control_loop`：4–20mA 回路电阻、DC24V 供电电缆压降与仪表盘总电源功率校核（`GB 50093-2013`）。
   - `automation.ups_battery`：机房/自控系统 UPS 视在容量与蓄电池后备安时（Ah）计算（`GB 50174`）。
   - `automation.ddc_io`：BA/DDC 点表分类统计与控制器 I/O 裕量校验（AI/AO/DI/DO ≥ 设定裕量）。

*(注：以上合计 9+3+5+5+4+3+4 = **33 个工程计算器**。)*

---

### C4：计算注册表、计算书渲染（JSON/Markdown/Typst）与 CLI 集成

1. `src/tenderblueprint/engineering/calc/registry.py`：
   - 统一注册全部 33 个计算器，绑定 `calc_id`、`discipline`、`gb_codes`、`standard_refs`、`title`、`required_params`；
   - 提供 `list_calculators(discipline=None, gb_code=None)`、`run_calculation(calc_id, params)`、`run_calculation_batch(items)`。
2. `src/tenderblueprint/engineering/calc/report.py`：
   - `render_calc_markdown(result)`：生成可直接嵌入 A4 施工方案的规范计算书章节（含参数表、引用规范、验算结果表、应力比与结论）。
   - `render_calc_typst(result)`：生成原生 Typst 计算书块（所有字符串/标签严格转义，防止 Typst 代码注入），可用于文字型与图册型排版。
3. `schemas/engineering-calc-result.schema.json`：定义计算结果 JSON Schema 并在 `schema.py` 注册。
4. `src/tenderblueprint/cli.py`：新增 `calc` 子命令：
   - `tenderblueprint calc --list [--discipline <d>] [--json]`
   - `tenderblueprint calc --sections [--family <f>] [--spec <s>] [--json]`
   - `tenderblueprint calc --taxonomy [--discipline <d>] [--hazardous] [--json]`
   - `tenderblueprint calc --id <calc_id> --input <params.json> [--out-json <p>] [--out-md <p>] [--out-typ <p>] [--json]`
   - 注意：CLI 仅接受合法路径并做好错误码封装，同时更新 `scripts/docs/check_capabilities.py`（如需）保持能力清单一致。

---

### C5：验证与交付标准

1. **单元测试覆盖**：
   - `tests/test_gb_taxonomy.py`：国标分类树完整性、42 类旧单元 100% 无遗漏映射、国标覆盖报告、危大工程筛选。
   - `tests/test_engineering_materials.py`：全量型钢物理一致性校验（`weight ≈ 0.785 * A`、`Wx ≈ Ix / (h/2)`、`ix ≈ sqrt(Ix / A)`）、自动选型、各类材料查询与非法输入拒绝。
   - `tests/test_calc_safety_structural.py`：安全 9 项 + 结构 3 项，每项至少 1 个手算金标准 pass + 1 个超限 fail + 非法输入（NaN/Inf/bool/负数）拒绝。
   - `tests/test_calc_mep_power_auto.py`：暖通 5 项 + 电气 5 项 + 给排水 4 项 + 动力 3 项 + 自动化 4 项，每项至少 1 个手算金标准 pass + 1 个超限 fail + 边界反例。
   - `tests/test_calc_report_cli.py`：计算书 Markdown/Typst 渲染（含 Typst 注入字符反例）、JSON Schema 校验、`tenderblueprint calc` CLI 子命令与批量计算。
2. **打包与全量回归**：
   - 更新 `pyproject.toml` 确保 `engineering/data/*.json` 打包进 wheel。
   - 运行 `.\.venv\Scripts\python.exe -m pytest -m "not real_ocr"` 全量通过（0 failed）。
   - 交付记录写入 `docs/audit/2026-12-14-gb-taxonomy-and-calc-delivery.md`，并回报提交哈希、改动统计、测试计数与任何公式适用边界。
