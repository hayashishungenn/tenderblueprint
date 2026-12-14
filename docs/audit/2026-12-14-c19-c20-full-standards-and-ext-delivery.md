# C19+C20 全行业标准知识库与专项扩展计算器交付记录

任务书：`docs/requirements/2026-12-14-full-standards-atlas-and-specialty-calc-taskbook.md`（C19）+ `docs/requirements/2026-12-14-curtainwall-prefab-municipal-energy-calc-taskbook.md`（C20）。
新增 22 个工程计算器，全仓累计 133 个。零新增强制依赖（纯标准库）；不运行 `real_ocr` 测试。

## 一、标准与图集知识库（`standards/catalog_full.py` + `standards/data/standards_catalog.json`）

合并去重共 **403 条**（GB 550xx 年份变体按基准号归一去重）：

| kind | 数量 | 说明 |
|---|---:|---|
| `mandatory_general` | 38 | GB 55001–GB 55038 全文强制工程建设通用/项目规范全集，采用 C20 纠偏：GB 55010 供热、GB 55011 城市道路交通、GB 55012 生活垃圾、GB 55013 市容环卫、GB 55025 宿舍旅馆、GB 55028 特殊设施、GB 55029 安全防范、GB 55033 城市轨道交通、GB 55035 城乡历史文化保护利用 |
| `gb_standard` | 215 | 全专业设计/施工/验收国标（含建筑/人防/绿建/洁净、消防、结构、给排水、暖通动力、电气智能化、施工验收、检测测量、施工安全、项目管理造价 BIM、制图深度与工业增量） |
| `atlas` | 86 | R/K/S/D/X/J/G/F/GL 高频国标图集 |
| `industry_standard` | 49 | HG/T、SH/T、DL/T、NB/T、JB/T 工业与动力行标 |
| `tsg_regulation` | 3 | TSG 11、TSG D0001、TSG 21 特种设备安全技术监察规程 |
| `handbook` | 12 | 经典设计手册 |

每条含 `code/name/kind/discipline/stage/is_mandatory/scope/taxonomy_codes/calc_ids`。
API：`search_catalog(query/kind/discipline/mandatory_only)`、`get_catalog_entry(code)`（未知抛 KeyError）、`recommend_standards_for_taxonomy(gb_code)`（未知节点透传 taxonomy KeyError）、`recommend_standards_for_calc(calc_id)`；`cli.py calc --standards` 接入（`--standard-query/--standard-kind/--standard-code/--mandatory/--id` 反查）。`pyproject.toml` wheel artifacts 增加 `src/tenderblueprint/standards/data/*.json`。

## 二、22 个专项计算器

C19（`engineering/calc/specialty_ext.py`，10 项）：`fire.sprinkler_hydraulics`、`fire.extinguisher_config`、`fire.gas_suppression`、`mep.seismic_bracing`、`hvac.cleanroom_airflow`、`power.industrial_pipe_wall`、`power.gas_pipe_hydraulics`、`structural.rc_strengthening_cfrp`、`inspection.rebound_strength`、`arch.acoustics_reverberation`。

C20（`engineering/calc/specialty_civil_ext.py`，12 项）：`curtainwall.glass_silicone`、`curtainwall.mullion_anchor`、`prefab.pc_lifting`、`prefab.wall_brace_slab`、`municipal.buried_pipe_load`、`municipal.pipe_jacking`、`municipal.road_subgrade`、`energy.rooftop_pv_bracket`、`energy.ev_charging_load`、`municipal.sponge_runoff`、`civil_defense.ventilation`、`industrial.machine_foundation`。

全部注册于 `registry.py`（累计 133）并与 `standards/taxonomy.py` 双向绑定一致（测试逐项校验 gb_codes→节点反向登记与注册表覆盖）。

## 三、红线审查要点（前四轮经验防范）

- 全部有限数/整数/`bool` 经 `base.py` 校验，`check_le`/`check_ge` 正向使用，无反向校核、无恒真校核、无死参数（`_expect_invalid` 覆盖 NaN/Inf/True/负数）。
- N↔kN 与 MPa 换算显式（玻璃板系数、锚筋复合、埋地管变形比 Spangler 口径）；
- 构建脚本 `scripts/build_c19c20_catalog.py` 保留供复现后比对。
- 玻璃校核强度筛查按四边支承 SSSS 方板系数实现，正式须按 JGJ 102 强度公式复核。

## 四、验证

- 新增 `tests/test_calc_specialty_ext.py`（22 项独立手算 approx pass/fail/非法拒绝）、`tests/test_calc_specialty_civil_ext.py`（C20 入口复用）、`tests/test_standards_catalog_full.py`（38 本完整性、图集构成、联动 API）。
- 同步计数断言：`test_calc_report_cli.py`（133/structural 43）、`test_calc_rebar_takeoff.py`（133/43）、`test_calc_highrise.py`（133）。
- `scripts/docs/check_capabilities.py` 与 wheel 打包核验见提交前复验记录。

## 五、未完成/阻塞

真实项目与专家签认、逐页视觉审核未做；本轮计算器均为规范筛查模型，正式设计须按条文复核。协调者后续独立代码审核待反馈。
