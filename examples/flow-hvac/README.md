# 暖通拆改合成案例（flow-hvac）

全部数据合成，仅验证 S05 编译链（BoQ → 工作包 → 流水/交接 → CPM/多日历 → 劳动力/机械 → draw 数据），不对应真实项目，不含规范数值承诺。

## 输入（input.json）

- 双施工段 Z1/Z2（一区门诊停诊窗口日历 `clinic`：周一/二/四/五 + 12-19 周六窗口；二区标准日历 `std`），构成多日历排程。
- 16 个 BoQ 项、17 个工作包（含里程碑）：拆除 → 支吊架 → 管道 → 设备运输（flow_excluded 单排）→ 设备安装 → 试压冲洗 → 保温 → 系统调试。
- 班组与生产率按 `person_day`/`crew_day` 双口径登记来源（企业实绩/定额/厂家/假设，假设登记 A-HVAC-P01/P02 见 input `assumptions`）。
- 同班组跨段顺序由显式前置边保证（同 crew_id 双重占用会被编译器阻断）。

## 手算核对点

- 每包工日 = 工程量 ÷ 每人·工日生产率，工期 = ceil(工日 ÷ 班组每工作日人次)；TRN 为 crew_day 口径。
- 名义工日合计 59，排程人日合计 74，劳动力峰值 13（12-15 与 12-18 两日叠加，手算见 tests/test_work_packages.py 注释）。
- 合同截止 2026-12-31；完成日由多日历排程给出，关键链含二区尾链（见 expected.json）。多日历口径下 `project_duration_workdays` 为默认日历口径的最大 EF 索引（与现有 plan 多日历报告一致，里程碑位于边界不额外计入），完成日以 `project_finish_date` 为准。

## 复跑

```text
uv run --no-sync pytest tests/test_work_packages.py -ra
```

或在项目目录用 `write_work_package_plans` 写入四件套后，把 `work-packages.json` 的 activities 登记进 `data/` 再跑 `plan`/`draw`（tests 已覆盖此同源复跑）。
