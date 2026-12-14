# 2026-12-14 全行业标准与国标图集知识库及专项补充计算任务书（C19）

前置任务书：C1–C5（33）、C6–C10（+27，累计 60）、C11–C14（+26，累计 86）、C15（+7，累计 93）、C16–C18（+18，累计 111）。本任务书完成全行业标准/图集结构化内置库并补齐 **10 个**专项高频计算器，完成后全仓工程计算器总计达到 **121 个**。

## 一、建设目标

1. **内置全行业规范、国标图集与行业标准结构化目录库（`src/tenderblueprint/standards/catalog_full.py` + `src/tenderblueprint/standards/data/standards_catalog.json`）**：
   - 全量收录并去重结构化以下四大类权威依据（每条含 `code`, `name`, `kind` [`mandatory_general`/`gb_standard`/`industry_standard`/`atlas`/`handbook`/`tsg_regulation`], `discipline`, `stage`, `is_mandatory`, `scope`, `taxonomy_codes`, `calc_ids`）：
     1. **31 本全文强制性工程建设通用规范**（`GB 55001`–`GB 55038` 全集）；
     2. **全专业设计/施工/验收国标与行标**（建筑/人防/绿建/洁净 29 本、消防专项 17 本、结构/岩土/抗震/加固 23 本、给排水 12 本、暖通/动力/工业管道 21 本、电气/防雷/智能化 23 本、土建施工验收 22 本、检测监测测量 10 本、施工安全 15 本、项目管理/造价/BIM 11 本）；
     3. **制图与设计深度、工业厂房及特种设备增量规范**（制图与出图深度 13 本：`GB/T 50001`, `GB/T 50103`–`50106`, `GB/T 50786`, `GB/T 14689`, `GB/T 14691`, `GB/T 50353`, `建质[2016]247号`；动力与压力容器增量：`CJJ 34`, `GB 50031`, `GB 50494`, `GB 50156`, `GB 50072`, `GB/T 150`, `GB/T 151`, `GB/T 4272`, `GB/T 8175`, `GB/T 17116`, `GB 50764`；工业总图/防腐/动力机器基础/构筑物/石化储罐：`GB 50187`, `GB 50489`, `GB/T 3836`, `GB 50046`, `GB 50040`, `GB 50191`, `GB 50051`, `GB 50077`, `GB 50160`, `GB 50074`, `GB/T 50493`, `GB 50650`, `GB 50351`；工业设备/防腐/热网燃气/高压变流电气验收：`GB 50276`–`50278`, `GB 50517`, `GB 50212`, `GB 50224`, `CJJ 28`, `CJJ 33`, `CJJ 94`, `GB 50229`, `GB 50147`–`50149`, `GB 50254`–`50256`）；
     4. **86 本高频国标图集**（动力 R 系列 16 本、暖通 K 系列 11 本、给排水消防 S 系列 12 本、电气智能化 D/X 系列 12 本、建筑构造防火 J 系列 11 本、结构平法/钢结构/人防/管廊 G/F/GL 系列 15 本等）；
     5. **52 本工业与动力高频行业标准及特种设备规程**（`HG/T` 化工 16 本、`SH/T` 石化 11 本、`DL/T` 电力、`NB/T` 承压设备、`JB/T` 机械、`TSG 11`/`TSG D0001`/`TSG 21` 特种设备安全技术监察规程）与 **12 本经典设计手册**（合并去重总计约 360+ 条权威条目）。
   - 提供查询 API：`search_catalog(query=..., kind=..., discipline=..., mandatory_only=False)`、`get_catalog_entry(code)`、`recommend_standards_for_taxonomy(gb_code)`、`recommend_standards_for_calc(calc_id)`；确保 `pyproject.toml` 将 `src/tenderblueprint/standards/data/*.json` 打包进 wheel；接入 `cli.py calc --standards`（或复用 `--taxonomy` 扩展查询）。

2. **补齐 10 个专项高频工程计算器（`src/tenderblueprint/engineering/calc/specialty_ext.py`）**：
   对照上述全集标准查漏补缺，补齐消防专项、机电抗震、洁净室、工业压力管道、燃气、结构加固、实体检测与声学环境 10 个计算器：
   1. **`fire.sprinkler_hydraulics`**（自动喷水灭火系统作用面积设计流量、喷头工作压力与末端试水校核，`GB 50084` + `GB 55036`）
   2. **`fire.extinguisher_config`**（建筑灭火器配置最小需配灭火级别 $Q = K \cdot S / U$、单具最小级别、设置点数量与保护距离校核，`GB 50140`）
   3. **`fire.gas_suppression`**（七氟丙烷 HFC-227ea / IG541 气体灭火系统设计用量 $W$、储瓶数量与防护区泄压口面积计算，`GB 50370`）
   4. **`mep.seismic_bracing`**（建筑机电抗震支吊架水平地震作用标准值 $F = \gamma \eta \zeta_1 \zeta_2 \alpha_{\max} G$、斜撑受压稳定与膨胀/化学锚栓抗拉剪校核，`GB 50981`）
   5. **`hvac.cleanroom_airflow`**（ISO 1–9 级洁净室换气次数/送风量、房间正压差渗漏补风量与高效过滤器 HEPA 数量校核，`GB 50073` / `GB 50591`）
   6. **`power.industrial_pipe_wall`**（工业金属压力管道内压设计壁厚 $t = P D_0 / (2 [\sigma]^t E_j + 2 P Y) + C$、公称壁厚校核与水压试验压力 `1.5 P`，`GB 50316` / `GB/T 20801`）
   7. **`power.gas_pipe_hydraulics`**（低压/中压燃气管道沿程压降与经济流速校核，`GB 50028` / `GB 55009`）
   8. **`structural.rc_strengthening_cfrp`**（既有混凝土梁粘贴碳纤维布 CFRP / 粘钢加固受弯承载力增量与剥离控制校核，`GB 50367` + `GB 55021`）
   9. **`inspection.rebound_strength`**（回弹法检测混凝土抗压强度：16 个测点去 3 高 3 低求均值 $R_m$、碳化深度修正、测区换算值与构件强度推定，`JGJ/T 23`）
   10. **`arch.acoustics_reverberation`**（室内混响时间赛宾/艾润公式 $T_{60} = 0.161 V / \bar{\alpha} S$ 与分户墙/楼板隔声量限值校核，`GB 50118` / `GB 55016`）

## 二、硬性红线与验收

- 零新增强制依赖，UTF-8 without BOM，`pyproject.toml` 打包 `standards/data/*.json` 与 `engineering/data/*.json`；
- 全部使用 `base.py` 有限数/整数/`bool` 校验与 `check_le`/`check_ge`，禁止反向 `check_le`、死参数、恒真校核；
- 全部 10 个计算器注册到 `registry.py`（累计 121 个）并绑定到 `standards/taxonomy.py`；
- 新增 `tests/test_standards_catalog_full.py` 与 `tests/test_calc_specialty_ext.py`（全量 10 项手算 `pytest.approx` 金标准 pass + fail + 非法输入拒绝，以及 31 本全文强制通用规范与 R/K/S/D/J/G 图集检索校验）；
- 写入 `docs/audit/2026-12-14-standards-atlas-and-specialty-delivery.md`，跑通全部工程计算与标准库测试及 `scripts/docs/check_capabilities.py` 后提交。
