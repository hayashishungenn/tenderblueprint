# T21 多日历排程手算样本与实测

- 日期：2026-12-10
- 范围：`src/tenderblueprint/planning/multi_calendar.py`、`plan.py` 集成（无新增 CLI 参数）
- 锚点日历周：2026-12-07 周一、11 日周五、12 日周六、13 日周日、14 日周一

## 手算样本：五天周 A → 六天周 B → 五天周 C（FS 链）

| 活动 | 日历 | 工期 | 逻辑 | 手算 |
|---|---|---|---|---|
| A | five（周一至周五） | 3 | — | 12-07 开始，工作日 07、08、09，完成 12-09 |
| B | six（周一至周六） | 2 | FS A+0 | 后继历六天周中严格晚于 09 日的第一工作日 = 12-10 开始，完成 12-11 |
| C | five（未标注、默认 five） | 1 | FS B+0 | 五天周中严格晚于 11 日的第一工作日 = 12-14 开始并完成 |

后推手算：项目完成 12-14。C 最迟 12-14（总时差 0）。
B 的完成上界：C 最迟开始 14 日在五天周回退 1 步到 12 日（六天周对齐），故 B 最迟完成 12-12、
最迟开始 12-11；B 在六天周 ES(10 日)→LS(11 日) 的步数为 1，总时差 1（B 可滑到周六完成，
C 仍可在周一开始）。
A 的完成上界 = B 最迟开始 11 日经六天周回退到 10 日（五天周对齐），按五天周反推 3 个工期得
最迟开始 12-08；A 在五天周 ES(07 日)→LS(08 日) 步数为 1，总时差 1（A 单独后滑 1 日至 08→10，
B 仍可 11 日开始、项目完成日不变——跨历时 B 的周六工作日吸收了该 1 日）。
只有 C 总时差为 0。A 自由时差 0（紧后 B 最早开始 10 日不允许 A 后滑）。

实测（`tests/test_multi_calendar.py::test_fs_chain_five_six_five_and_backward_float`
与 `test_plan_multi_calendar_output`）：活动日期 07→09、10→11、14→14，
A、B `total_float_days` 均为 1，B `late_start_date=2026-12-11`、`late_finish_date=2026-12-12`，
关键活动 {C}，均与手算一致。

## 手算样本：节假日与调休补班逐历生效

five 历：12-09 节假日、12-12 调休补班（工作）。链 A(five,3) → B(six,1, FS) → C(five,1, FS)。

- A 工作日 07、08、10（跳过 09 日假），完成 12-10。
- B（六天周）严格晚于 10 日 = 12-11。
- C（五天周含补班）严格晚于 11 日 = 12-12（补班日）。

实测 `test_holiday_and_extra_workday_in_own_calendar` 结果 07→10、11→11、12→12，一致。

## 时距类型样本（单元级实测）

| 关系 | 样本 | 结果 |
|---|---|---|
| FS lag+1 | A(five,3) 07→09，B(six,2) FS+1 | B 12-11→12（六历移 +1 到 10 日，严格晚于 10 日的第一工作日 11 日开始，六历 11、12 日） |
| FS lag−1 | 同上 FS−1 | B 12-09→10 |
| SS lag+1 | P(five,4) 始 07，S(six,2) SS+1 | S 12-08→09 |
| SS lag−2 | P 经前置于 10 日始，S(six,2) SS−2 | S 12-08→09 |
| FF lag+1 | P(five,3) 07→09，S(six,3) FF+1 | S 最早完成 10 日，反推 12-08→10 |
| SF lag+2 | P(five,3) 始 07，S(six,2) SF+2 | 最早完成 09 日，反推 12-08→09 |
| SF lag−1 | P 始 09 日，S(six,2) SF−1 | 最早完成 08 日，反推 12-07→08 |

## 里程碑、独立活动与开始日顺延

- 里程碑：A(five,2) 07→08，M(six,0) FS A → 12-09 开始并完成，B(five,1) FS M → 12-10。
- 独立活动：A(five,4) 07→10 为项目完成日；X(six,1) 独立 07→07，
  其最迟开始对齐项目完成日 10 日，六天周步数差 3，总时差 3。
- 请求日周六 12-12：five 历顺延至周一 12-14 并告警，six 历当日开始。

以上均由 `tests/test_multi_calendar.py` 对应单测覆盖（持续时间、时距、时差数值逐项断言）。

## plan 集成实测要点

- `--calendar five` 为默认历：未标注活动（C）用 five，标注 six 的 B 用 six；
  `calendar_info` 为两历列表，`calendar` 汇总对象仍为默认历（CLI 兼容）。
- 无默认（两历被引用、无 `--calendar`、无 id=`default` 日历）→ `calendar_required`；
  存在 id=`default` 日历时自动为默认；活动引用 `ghost` → `calendar_not_found`。
- 资源：A(five,3 日×5 人) 与 B(six, SS+2，3 日×3 人) 在 12-09 重叠，
  自然日期峰值 8 人、日峰值日 12-09，工日 24（`resource_calendar_scope=calendar_date`）。
- 重复运行确定性：两次 `build_plan` 的 activities/calendar/calendar_info 完全一致。
- 单日历回归：`tests/test_plan.py` 原单日历用例（日期、资源峰值、平衡、CLI）保持通过；
  仅原「multi_calendar_not_implemented」断言改为多日历成功断言（std+night 同构日历日期不变）。

## 未实现边界

班次、时区、小时级工作日历、多日历资源平衡（显式报错）、多日历 AOA 图形渲染——见 ADR-0035。
