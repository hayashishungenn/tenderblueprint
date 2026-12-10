# ADR-0032：`init` 生成可校验的合成登记样例

- 状态：已采纳（模板资源 + `data/samples/` 隔离）
- 日期：2026-12-10
- 决策者：TenderBlueprint 开发

## 背景

新项目 `init` 只写空数组登记文件（`data/*.json` 为 `[]`，`units.json` 除外）。
用户要填第一条来源、证据、要求、评分项、清单、活动或日历时，
必须先手写满足各 Schema 必填字段与引用关系的 JSON，容易把
`evidence_ids`、`source_id` 等引用写错，也容易把占位内容误当真实资料。
Phase 1 已有 `load_registry_data(path, schema)` 的受控校验，
但没有现成的、可直接抄改的最小登记链样例。

## 决策

1. 模板资源：
   新增 `templates/project-samples/`，含 7 个 JSON 样例与一个中文 `README.md`：
   - `sources.sample.json`、`evidence.sample.json`、
     `requirements.sample.json`、`criteria.sample.json`、
     `boq_items.sample.json`、`activities.sample.json`、
     `calendars.sample.json`、`README.md`。
   `templates/` 已由 wheel 的 `force-include` 打包（`templates` →
   `tenderblueprint/templates`），源码运行经
   `resource_root("templates") / "project-samples"` 定位，
   打包后经包内同名路径定位，不新增打包配置。
2. 隔离位置：`init_project` 把样例复制到新项目
   `data/samples/`，不写入 `data/` 根目录。
   `data/samples/` 不是 `DATA_FILES` 根文件，`validate_project` 与
   各类分析不读取该目录，样例不计入登记数量；
   `data/*.json` 根登记仍初始化为空数组（`units.json` 为默认单位表），
   不修改 CLI 参数与 `PROJECT_DIRS` 语义（`data` 已存在）。
3. 检查与写入：
   - 模板目录或任一样例文件缺失时，先于创建项目文件抛
     `ProjectError("samples_missing", ...)`，不静默跳过、不写半套样例；
   - 复制前完整读取全部样例，再逐个 UTF-8 原子写入；
   - 目标文件已存在时不覆盖（与 `init` 既有不覆盖语义一致），
     可通过 `copy_project_samples(root)` helper 重复调用验证；
   - 复制函数为 `tenderblueprint.workflow.state.copy_project_samples`，
     并提供 `copy_init_samples` 别名。
4. 合成内容与替换要求：
   - 全部为明确虚构的合成数据（示例项目、条款、数量、日期），
     每个文件含“合成样例 / synthetic sample”标签；
   - ID 统一用合成前缀：`src-sample-`、`ev-sample-`、`req-sample-`、
     `crit-sample-`、`boq-sample-`、`act-sample-`、`cal-sample-`；
   - 不含真实企业、人员、项目、业绩或证书信息；
   - 最常用的登记链保持引用闭合：证据指向来源，
     要求与评分项指向证据，BoQ 含来源引用，活动指向日历；
   - BoQ 单位使用 `units.json` 默认单位符号（如 `m`、`m2`）；
     日历含周一至周五工作日与一个合成节假日示例；
     活动含 FS 与 SS 依赖示例；
   - 每个 JSON 可被 `load_registry_data(path, <对应 schema>)` 校验通过。
5. 使用方式（见样例 `README.md`）：
   用户把 `data/samples/*.sample.json` 复制为 `data/*.json`
   对应根登记（或合并条目），随即**必须替换为项目真实资料**
   并重新校验；保留合成 ID 时须同步全部引用字段。
   样例README：`templates/project-samples/README.md` 随 `init` 一并复制。

## 未实现

- 不自动填充真实项目数据：不从招标文件、图纸或清单自动生成登记内容，
  不代填真实来源哈希、证据摘录、评分规则或工程量；
- 不把样例登记进项目状态、输入索引或分析结果，也不提供样例与真实登记的合并工具；
- 不修改 `DATA_FILES`、`PROJECT_DIRS`、CLI 参数或既有根登记格式；
- 样例仅覆盖来源→证据→要求→评分项与 BoQ/活动/日历的常用链，
  其他实体（人员、手续、模型、工作包等）仍按各自 Schema 与说明填写。

## 后果

- 新项目初始化后即有可校验、可抄改的最小登记链，
  手写空 Schema 的门槛降低；
- 样例与真实登记物理隔离，误把合成数据当真实登记的风险被
  目录语义、`validate` 不读取、合成标签与 ID 前缀三重约束；
- 模板打包缺失属于硬错误（`samples_missing`），
  源码与 wheel 两种运行方式都必须带齐 `templates/project-samples/`，
  否则 `init` 显式失败而非生成残缺项目。
