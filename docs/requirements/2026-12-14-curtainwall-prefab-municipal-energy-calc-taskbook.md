# 2026-12-14 幕墙、装配式、市政顶管、新能源、人防及全集规范封口补全任务书（C20）

前置任务书：C1–C5（33）、C6–C10（+27，累计 60）、C11–C14（+26，累计 86）、C15（+7，累计 93）、C16–C18（+18，累计 111）、C19（+10，累计 121）。本任务书补齐剩余 5 个高频专业 **12 个**工程计算器（全仓累计 **133 个**）并修正补全 `GB 55001–GB 55038` 完整 38 本全文强制规范目录。

## 一、规范目录纠偏与补全（同步更新 `standards/data/standards_catalog.json`）

1. 补全 7 本漏列全文强制通用/项目规范：`GB 55010`（供热工程项目规范）、`GB 55011`（城市道路交通）、`GB 55012`（生活垃圾处理）、`GB 55013`（市容环卫）、`GB 55029`（安全防范工程通用规范）、`GB 55033`（城市轨道交通）、`GB 55035`（城乡历史文化保护利用）；修正 `GB 55025`（宿舍、旅馆建筑项目规范）与 `GB 55028`（特殊设施工程项目规范）。
2. 补录市政/幕墙/人防/新能源专项标准：`CJJ 1`、`CJJ 2`、`GB 50838`、`GB 50332`、`GB/T 21086`、`JGJ 113`、`GB 50134`、`GB 50797`、`GB 50966`、`GB/T 51345`。

## 二、新增 12 个专项计算器（`src/tenderblueprint/engineering/calc/specialty_civil_ext.py`）

1. **`curtainwall.glass_silicone`**（玻璃幕墙板块强度/挠度与硅酮结构胶粘结宽度/厚度，`JGJ 102`）
2. **`curtainwall.mullion_anchor`**（幕墙铝合金/钢立柱与横梁抗弯挠度及预埋件锚筋验算，`JGJ 102` / `JGJ 133`）
3. **`prefab.pc_lifting`**（装配式预制构件起吊动力系数、脱模吸附力与吊点/吊索承载力，`JGJ 1` / `GB/T 51231`）
4. **`prefab.wall_brace_slab`**（预制墙板临时斜支撑抗风抗倾覆与压杆稳定 + 叠合楼板施工阶段支撑跨度挠度，`JGJ 1`）
5. **`municipal.buried_pipe_load`**（埋地给排水管道管顶竖向土压/活载与柔性管环刚度变形验算，`GB 50332`）
6. **`municipal.pipe_jacking`**（顶管总顶力 $F = F_k + \pi D L f_s$ 与工作井后背墙被动土压抗滑移稳定，`GB 50332` / `GB 50268`）
7. **`municipal.road_subgrade`**（市政道路/施工便道轴载换算与路基弯沉/基层拉应力估算，`CJJ 1`）
8. **`energy.rooftop_pv_bracket`**（分布式屋面光伏支架风吸力/风压/雪载组合与屋面恒活荷载复核，`GB 50797` / `GB 50009`）
9. **`energy.ev_charging_load`**（电动汽车充电桩需用系数法负荷计算与配电变压器扩容校核，`GB 50966` / `GB 51348`）
10. **`municipal.sponge_runoff`**（海绵城市年径流总量控制率对应设计降雨量与雨水调蓄池有效容积 $V = 10 H \psi F$，`GB 50400` / `GB/T 51345`）
11. **`civil_defense.ventilation`**（人防地下室战时清洁/滤毒/隔绝通风量、防毒通道换气次数与过滤吸收器数量，`GB 50038`）
12. **`industrial.machine_foundation`**（动力机器基础质量比、地基动力承载力与固有频率避振比校核，`GB 50040`）

## 三、验收红线

- 零新增强制依赖，UTF-8 without BOM，严格 `base.py` 有限数/整数/`bool` 校验与 `check_le`/`check_ge`；
- 全量注册至 `registry.py`（累计 133 个）并绑定 `standards/taxonomy.py`；
- 新增 `tests/test_calc_specialty_civil_ext.py`（12 项独立手算 `pytest.approx` 金标准 pass + fail + 非法输入拒绝，并验证 38 本 `GB 550xx` 完整性），不运行 `real_ocr` 测试；
- 交付记录写入 `docs/audit/2026-12-14-c20-specialty-civil-delivery.md` 并提交。
