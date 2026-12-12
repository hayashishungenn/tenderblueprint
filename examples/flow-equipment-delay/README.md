# 设备进场延期合成案例（flow-equipment-delay，S18）

全部数据合成，仅验证「正文、表格、进度和平面使用同一份数据」链路，不对应真实项目，不含规范数值承诺。入口实现：`src/tenderblueprint/planning/data_link.py`（纯函数 + 写文件 fail-closed），计算复用 S05 编译器 `planning/work_packages.py` 与既有 `plan`/`draw`（横道/网络 SVG 由 `graphics.schedule` 渲染），不改动 `flow-hvac` / `flow-building-renovation` 的既有断言。

## 数据来源与假设

- 工程量取自本项目清单 `input.json` 的 `boq_items`（10 项，单位 `m`/`台`/`系统`，已登记于 `units`）；每个工作包以 `boq_item_id` 追溯清单项。缺登记单位、零/负工程量由编译器阻断，S18 再次逐项核对（`unknown_unit`）。
- 生产率与班组逐包登记 `source_type` 与来源：管道预制为合成假设 `A-EQ-P01`（20 m/人·工日，乐观 25 / 保守 16，D 类，真实编制须以定额/企业实绩回填）；卸货/搬运/就位/调试为合成厂家配合口径（`vendor`，参数待核实），班组构成见各工作包 `crew`（运输班组 6 人跨区顺序、安装/调试各 2 人）。Python 按 `Q÷p`、`ceil(工日÷每工作日人次)` 计算工期（口径与 S05 一致，取整差额显式留痕）。
- 到货日期为合成登记基线 2026-12-14（假设 `A-EQ-D01`，厂家真实到货日待核实）；依赖、资源峰值（限额：劳动力 ≤12 人、设备 ≤2 台）与日期均由编译结果生成，计算失败保留 `blocked`/`infeasible`/`unknown` 状态，不静默替换。
- 日历：单日历 `std`（周一至周五，2026-12-25 合成停工），合同期 2026-12-14 起、截止 2026-12-31。

## ID 映射（`data/ids.json`）

统一登记：分区 `ZA`/`ZB`（堆场 `YARD-ZA`/`YARD-ZB`）、到货门 `ARR-ZA`/`ARR-ZB`、工作包兼活动 `PIP/UNL/MOV/PLC/COM-ZA|ZB` 与里程碑、班组资源 `CREW-*` 与机械资源 `EQ-*`、图表 `FIG-01`～`FIG-07`、评分项 `SC-01`～`SC-04`。当前编译器以 `work_package_id` 作为活动 ID，映射中显式登记 `activity_id` 便于编译器变更时同步校验。每张图表在 `ids.json` 登记数据来源、单位与正文引用位置，构建时再回填时间范围（项目期）。

## 延期演练（`variant.json`）

基线：A 区设备到货门 `ARR-ZA`（FS 0）→ 卸货 `UNL-ZA`，到货与开工同日 2026-12-14；B 区到货不变，运输班组顺序为卸货→搬运（A 区）→卸货→搬运（B 区）。变体：A 区到货推迟 **2 个工作日**（`apply_equipment_delay` 增加门边时距 2、材料到货日按 `std` 日历推进至 2026-12-16），重新编译后：

- 顺延：`UNL-ZA`/`MOV-ZA`/`UNL-ZB`/`MOV-ZB` 各 +2 工作日，`PLC-ZA`/`COM-ZA` 各 +1；`PIP-ZA`/`PIP-ZB`/`PLC-ZB`/`COM-ZB`/完成里程碑不变。
- 总工期不变（8 工作日，完成日 2026-12-23）：基线运输链总时差 2 日被恰好消耗，决定关键活动 `PLC-ZB` 开工的未顺延前置为 `PIP-ZB`（见差异报告解释，差额为工作日口径逐项列明，不以自然日混算）。
- 堆场占用：A 区 2026-12-16 到货 → 12-17 搬运完成（2 工作日，窗口平移）；B 区到货不变但占用拉长（至 12-21 搬运完成，6 工作日）。
- 劳动力峰值仍为 11 人（日期由 12-17 移至 12-18/12-21），运输设备仍单台顺序使用；工序交接日期随重排更新（`FIG-02`）。

手算核对点见 `expected.json`（基线/变体工期、峰值、人日、顺移与不变活动、堆场窗口）。

## 场地尺寸与平面图（`data/site.json`）

`dimension_status` 为 `missing`、无坐标：阶段平面图（`FIG-06`）只输出示意图与待核项（边界坐标、堆场尺寸、路线宽度/转弯半径、设备尺寸与吊点），不生成面积、净距等精确量。人工回填已标定坐标（`dimension_status=provided` + `calibrated=true` + 边界/设施多边形 + 路线 `width_m`）后，模块才经 `engineering.geometry.check_layout` 做精确越界/碰撞/净距复核；尺寸声明齐全但几何无效时 fail-closed，不降级冒充通过。

## 输出清单（`write_data_link_outputs` 写入目标目录）

- `report.json`：状态、问题清单、基线/变体摘要、差异、七图元数据、平面状态与堆场占用；失败时只写此报告并抛错（旧图件清除）。
- `variant/FIG-01-zone-flow.json` 分区流水表、`FIG-02-handover.json` 工序交接表、`FIG-03-labor-curve.json` 劳动力曲线、`FIG-04-equipment-usage.json` 设备使用表、`FIG-05-gantt.svg` + `FIG-05-network.svg` 进度图（横道/网络）、`FIG-06-site-plan.svg` 阶段平面图、`FIG-07-diff-report.json` 差异报告、`body.md` 正文摘录（逐图引用位置与逐活动变体日期同源）。
- 每张图表带数据来源、单位、时间范围（变体项目期）与正文引用位置；重建后自动检查旧日期残留、失效引用、未映射评分项与未声明假设，任一失败写入报告并阻断，不静默通过。

## 运行命令

```text
uv run --all-extras pytest tests/test_data_link.py -q -o addopts=""
uv run --all-extras pytest -o addopts="" -q
```

Python 调用示例：`from tenderblueprint.planning.data_link import write_data_link_outputs`，按上三文件加载 `input.json`、`data/ids.json`、`data/site.json` 与 `variant.json` 后写入目标目录即可复现七图与正文摘录（合成草稿，不冒充正式交付）。
