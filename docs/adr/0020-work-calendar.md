# ADR-0020：单项目日历与日期映射

- 状态：已采纳
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

CPM 以整数工作日输出 ES/EF。投标文件需要实际日历日期，且中国项目存在周末、法定节假日与调休补班。任务书要求 Phase 3 处理日历，同时不得把未实现的多日历能力说成已支持。

## 决策

1. 新增 `data/calendars.json` 与 `calendar.schema.json`，字段包括 `calendar_id`、`workweek`（周一=1）、`holidays`、`extra_workdays`。
2. `plan --start-date YYYY-MM-DD [--calendar ID]` 将工作日索引映射为日期；未给 `--start-date` 时保持原有工作日输出。
3. 未登记日历时使用内置周一至周五日历；登记多个日历且未指定 `--calendar` 时报 `calendar_ambiguous`。
4. 调休补班日优先于节假日与周末；开始日期落在非工作日时顺延并向报告写入 `start_date_adjusted` 警告。
5. 活动级 `calendar_id` 与项目日历不一致时报 `multi_calendar_not_implemented`，不静默套用。
6. 排程报告、CSV 与资源直方图增加 `start_date`/`finish_date`/`date`/`peak_date` 字段；无日历时字段不出现，保持旧输出兼容。
7. 里程碑按 `ES` 当日映射；位于项目末尾的里程碑回退到最后一个工作日。

## 后果

- 日期映射只改变展示与资源日期，不改变 CPM 的工作日网络和时差。
- 多日历、小时级班次、时区、法定节假日数据源自动更新未实现，需项目方提供日历依据。
- 节假日与调休数据必须由用户/项目资料确认，程序不内置全国节假日表。
