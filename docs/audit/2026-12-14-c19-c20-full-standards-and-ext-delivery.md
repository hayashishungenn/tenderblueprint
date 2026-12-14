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

### 独立审核整改（275223c 终审 7 项 P0 + 10 项 P1）

- P0 量纲/规范修复：幕墙立柱弯矩去除多余 ×1000、预制叠合板挠度去除多余 ×1000、埋地柔性管改 Spangler 分母 `8·SN+0.061·Kp·E'` 并删除伪校核 `SN≥q`、玻璃挠度补 `12(1−ν²)` 且结构胶改 JGJ 102 式 `1.4·wk·a/(2f1)` 并增 ≥7mm 最小构造、气体灭火按剂种改 GB 50370 式 3.3.14/3.4.2（S 随 T、IG541 对数式）去除 KT、回弹法改 JGJ/T 23 附录 A 统一测强曲线 `0.0345·Rm^1.94·10^(−0.0176d)` 且上限 56.0、GB 55022 更正为既有建筑维护与改造通用规范并修复 4 条非法 taxonomy_codes 与 J111 discipline（同步改构建脚本后重建 JSON）。
- P1 修复：灭火器 U=50/75/100、轻危保护距离 25m、K 可选分档 1.0/0.9/0.7/0.5/0.3；屋面光伏改 GB 55001 组合 1.3G+1.5max 并入 standard_refs、预留用 positive 防除零；人防分工况每人新风量 5/2/0、接入 Q/Vlock 换气计算并删 protected_area；吊装夹角下限 45°；斜撑稳定传入 fy、死参数接入计算（wall_weight、outer_diameter 声明）、海绵删恒真校核、机器基础共振改开区间且质量比上限可配置默认 15.0、压力管道环向按有效壁厚 t−C、隔声量改 non_negative、充电桩改总负荷校核、catalog 深拷贝与大小写不敏感、CLI --standards 组合取交集并校验 --id、CFRP 补 GB50300-02 对称。
- 测试拆分：C19 十项仅保留于 `test_calc_specialty_ext.py`，C20 十二项独立拆回 `test_calc_specialty_civil_ext.py`；全部 22 正例显式 `assert ok.passed is True` 并按新规范式独立手算更新 approx 真值；`test_standards_catalog_full.py` 新增 403 条 taxonomy_codes 全合法与 133 项 registry↔taxonomy 完全对称硬断言，wheel 路径缺失时 skip。历史 34+19 处双向欠账已同步补齐 taxonomy 登记。

## 三、红线审查要点（前四轮经验防范）

- 全部有限数/整数/`bool` 经 `base.py` 校验，`check_le`/`check_ge` 正向使用，无反向校核、无恒真校核、无死参数（`_expect_invalid` 覆盖 NaN/Inf/True/负数）。
- N↔kN 与 MPa 换算显式（玻璃板系数、锚筋复合、埋地管变形比 Spangler 口径）；
- 构建脚本 `scripts/build_c19c20_catalog.py` 保留供复现后比对。
- 玻璃校核强度筛查按四边支承 SSSS 方板系数实现，正式须按 JGJ 102 强度公式复核。

## 四、验证

- 新增 `tests/test_calc_specialty_ext.py`（C19 十项独立手算 approx pass/fail/非法拒绝）、`tests/test_calc_specialty_civil_ext.py`（C20 十二项独立拆分）、`tests/test_standards_catalog_full.py`（38 本完整性、图集构成、联动 API 与双向对称硬断言）。
- 同步计数断言：`test_calc_report_cli.py`（133/structural 43）、`test_calc_rebar_takeoff.py`（133/43）、`test_calc_highrise.py`（133）。
- `scripts/docs/check_capabilities.py` 与 wheel 打包核验见提交前复验记录。

## 五、未完成/阻塞

真实项目与专家签认、逐页视觉审核未做；本轮计算器均为规范筛查模型，正式设计须按条文复核。协调者后续独立代码审核待反馈。
