# 初始登记样例（合成样例）

本目录文件是 `init` 生成的合成样例（synthetic sample），仅演示登记 JSON 的结构与引用写法，帮助用户避免从空文件手写 Schema。

## 样例清单

| 样例文件 | 对应真实登记文件 | Schema 逻辑名 |
|---|---|---|
| `sources.sample.json` | `data/sources.json` | `source` |
| `evidence.sample.json` | `data/evidence.json` | `evidence` |
| `requirements.sample.json` | `data/requirements.json` | `requirement` |
| `criteria.sample.json` | `data/criteria.json` | `criterion` |
| `boq_items.sample.json` | `data/boq_items.json` | `boq_item` |
| `activities.sample.json` | `data/activities.json` | `activity` |
| `calendars.sample.json` | `data/calendars.json` | `calendar` |

引用链示例（全部为合成 ID）：`evidence.source_id` → `src-sample-001`；`requirements.evidence_ids` → `ev-sample-001`；`criteria.evidence_ids` → `ev-sample-002`；`activities[].calendar_id` → `cal-sample-001`，活动间含 FS 与 SS 依赖示例；`boq_items[].unit` 使用默认单位表符号（如 `m`、`m2`）；日历含周一至周五工作日与一个节假日示例。

## 复制方法

样例位于新项目的 `data/samples/` 下，**不**是 `data/` 根目录登记文件。按需复制并改名到 `data/` 后再编辑，例如：

```bash
cp data/samples/sources.sample.json data/sources.json
cp data/samples/evidence.sample.json data/evidence.json
cp data/samples/requirements.sample.json data/requirements.json
cp data/samples/criteria.sample.json data/criteria.json
cp data/samples/boq_items.sample.json data/boq_items.json
cp data/samples/activities.sample.json data/activities.json
cp data/samples/calendars.sample.json data/calendars.json
```

注意：`init` 已在 `data/` 根目录写好空的登记文件（数组 `[]`，`units.json` 为默认单位表）。复制样例会覆盖对应的空文件；已填入真实数据后不要再整文件覆盖，应改为合并条目。复制后如保留合成 ID 前缀（`src-sample-`、`ev-sample-`、`req-sample-`、`crit-sample-`、`boq-sample-`、`act-sample-`、`cal-sample-`），必须同步更新所有引用字段。

## 使用要求

- **必须替换为项目真实资料**：来源路径与 SHA-256、证据定位与摘录、要求原文、评分规则与分值、清单编码/数量/单位、活动工期与逻辑关系、日历节假日等，全部按真实招标文件、补遗、图纸与清单逐条替换并复核。
- 样例中的项目名、条款、数量、日期均为虚构合成内容，不得当作真实企业、人员、项目、业绩或证书信息，不得直接用于真实投标。
- 修改真实登记后运行项目校验（`validate`），确认引用闭合且 Schema 通过；样例自身的校验方式是把单个样例文件按对应 Schema 读取（逻辑名见上表）。

## 边界

- 样例不参与 validate/分析：`data/samples/` 不是 `DATA_FILES` 根文件，`validate` 与各类分析只读取 `data/*.json` 根登记，样例不会被计入登记数量，也不会被当成真实登记数据。
- 新项目 `init` 时根登记仍为空数组（`units.json` 除外）；重复初始化被拒绝，已存在样例文件不覆盖。
- 本样例不自动生成任何真实项目数据；自动填充不在当前能力范围（见 `docs/adr/0032-init-registry-samples.md`）。
