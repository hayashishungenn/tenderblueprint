# 书籍卡片按招标调用（S31，`distill.book_skill`）

本文件是 S31 的调用契约事实源。实现为纯 Python API，**无新 CLI**；主
`SKILL.md` 只加一行路由到 `skills/tenderblueprint/references/authoring/book-cards.md`。
日常调用不启动 OCR、不打开原书；原书、页图、整页 OCR 与私有路径只留在
建库端。

## 1. 输入契约

招标要求（dict 或列表，字段别名见 `normalize_book_requirement`）：

| 字段 | 必填 | 说明 |
|---|---|---|
| `req_id` | 是 | 稳定条款 ID，报告与证据映射的键 |
| `text` | 是 | 招标原文（如「说明屋面防水细部做法及质量控制。」） |
| `chapter` | 否 | 目标章节名，未指定时按要求主题组章 |
| `criterion_id` / `criteria_refs` | 否 | 评分关联，进覆盖与证据表 |
| `location` | 否 | 部位（如「屋面穿出构件」），决定部位定位与排除派生 |
| `material` | 否 | 材料体系（如「卷材体系」）；缺失则派生「材料体系未定」 |
| `conditions` | 否 | 适用条件原样短语（须与卡片 `requires`/`excludes` 对齐） |
| `drawings` | 否 | 已有图纸清单 `[{drawing_id, name}]`；为空派生「节点详图未提供」 |
| `topics` | 否 | 主题词，辅助专业定位 |
| `mandatory` | 否 | 强制要求：缺口时状态为 `mandatory_gap` 且整体 `blocked` |
| `project_conflicts` | 否 | 项目冲突登记（矛盾详图等），进内部冲突表 |
| `parameters`（要求级） | 否 | 本条参数事实，与顶层事实合并绑定 |

顶层 request 另可带 `tender{title,bid_mode,date}`、`mode`
（`document`/`visual`/`both`，默认 `both`）、`parameters`/`project_facts`、
`evidence_online`、`revoked_sources`、`expected_kind`。

卡片来源（二选一）：

- **合成/内存卡片**：S30 方法卡 dict 列表（字段见任务书 S30 卡片契约，
  经 `book_cards.make_card` 构造、`transition_card` 晋级 `reusable`）。
- **私有书籍内容包**：S25a 发布版（库根/`current.json`/发布目录）。
  卡片经 `card_to_module` 入包为模块，读入时按模块重构卡片形状
  （审计字段以建库端卡片为准，包后以模块主题/条件/正文/来源定位为准）。

## 2. 筛选流程（先定位，再筛条件，最后选复用卡）

1. **定位**：按专业/分部/部位/工序/规范术语与别名/触发词对要求文本、
   主题、部位、章节打分（部位精确命中权重最高）；显式 `card_ids` 优先。
2. **筛条件**：`expand_conditions` 由要求派生令牌——材料非空→「材料体系
   已确定」、为空→「材料体系未定」；图纸非空→「节点详图已提供」、为空→
   「节点详图未提供」；部位含「地下室外墙」→「仅地下室外墙」；部位含
   「屋面」→「涉及屋面」（原文含「防水」另加「涉及屋面防水」）。再按卡片
   `requires`（须全满足）/`excludes`（命中即排除）判定；逐卡排除原因、
   缺失条件、命中排除与追问问题保留在覆盖表 `verdicts`。
3. **选复用卡**：只取 `reusable`（已审核）且无未决冲突、证据来源未撤销
   的卡进入正文；`candidate`/`pending` 只登记排除原因，不凑数。
4. **绑定**：以本次项目事实替换正文 `{{参数}}`（复用
   `modules.bind_parameters`）；缺失且 `missing=pending` 时写
   【待核：标签】并进 `pending.json`，`missing=block` 时整卡停绑并登记，
   `missing=exclude` 时剔除受影响块。禁止沿用书内示例值或历史旧值。
5. **冲突**：同部位同图号两卡正文不可合并（数值/否定/工法差异）时两
   来源同进 `internal/conflicts.json`、整卡退出正文，不拼接、不选边；
   要求级 `project_conflicts` 与卡片未决冲突同样登记。含无支撑数值的
   块退出正文并登记。

## 3. 双模式（同源，不重写）

同一选材与同一批绑定正文同时生成：

- **文字型 A4**（`source/document/`）：按要求组章，块以
  `#tb-block("capability_id/block_id")` 锚定，章节顺序即要求顺序。
- **图册型 16:9**（`source/visual/`）：封面/目录/章节页 + 工序拆解页
  （步骤标签由绑定正文提取，每页至多 5 步）+ 节点图页 + 检查清单页
  （条目即绑定正文原文经 Typst 转义，每页至多 3 条）。

块 qualified ID（`能力ID/块ID`）与正文在两模式一致；相同正文只完整
呈现一次（归属第一呈现块，覆盖表可查）。无已响应内容的章节不生成
空标题章，缺口汇总在后置说明与 `internal/gaps.json`。

节点图为**原创 SVG 示意**（`build_node_schematic_svg`）：只表达构造
层次相对关系，不标尺寸，图面与图注标注「非施工详图（尺寸待图纸
核定）」；图题含要求 ID 与块数，完整块号/证据映射在页首注释与
`internal/evidence.json`。禁止以示意冒充已核实工程图；指定图表
未取得时记缺口。

## 4. 证据与项目证据

每个已交付块在 `internal/evidence.json` 映射：`req_id`、卡片版本、
块 ID（能力/块）、来源块 ID 列表、逐项证据（来源 ID/版次/物理页/
区域/`availability`/`lookup_note`）、项目证据（图纸清单、已绑定
事实键、评分关联）。

证据边界：定位只来自卡片/包内登记。本模块不读原书、不联网。
`availability=in_package` 表示包内可定位（**未回看原书**）；
来源撤销（`revoked_sources`）或 `evidence_online=false` 时为
`offline`，注记「未回看原页」，绝不冒充回看成功。来源撤销命中
的卡整卡退出（`verdicts.reasons` 含「已撤销」）。包缺失时只报
`package_missing` 缺口，不以公开样例填充私有项目。

## 5. 缺口

`internal/gaps.json` 逐条含 `req_id`、主题、原文、强制标记、评分
关联、`code`（`no_matching_card`/`no_usable_blocks`/`conflict_blocked`/
`package_missing` 等）、原因、需要资料（含卡片 `missing_questions`
组成的图纸核对问题）、建议下一步。缺卡时纯模板流程可继续：双模式
工程仍生成（缺口说明页/章），不编造正文。

## 6. 私有包、资产白名单与回退

- `build_book_package(cards, library, version, package_kind, assets)`
  把 `reusable` 卡建成 S25a 发布版：正文经 `card_to_module` +
  模块闸门入包；未达 `reusable` 的卡记 `skipped`；正文未引用的
  变量记 `dropped_params` 不入包（悬空参数）；部位写入模块主题，
  证据页/区域/版次写入块定位，供包后重构与定位。
- **资产白名单**：仅允许 `.svg/.png/.jpg/.jpeg/.webp/.typ/.md/.txt/
  .json/.csv` 且路径安全（`assets/` 下、无穿越/绝对路径）；哈希
  与 `manifest` 比对由 S25a `validate_release` 负责，本模块
  `validate_book_assets` 追加后缀与包型口径。未登记资产、哈希
  篡改均检出并阻断。
- **公开合成包**（`public_synthetic`）：拒绝一切随包资产，构建时
  直接报错 `public_asset_forbidden`；期望类型不符
  （如期望 `private` 实得公开样例）只报缺口、返回空卡。
- **回退**：`rollback_book_package(library, version)` 复用 S25a
  `rollback_release`（目标版校验通过才移动指针，库级撤销不因
  回退失效），回退后重新校验并加载即恢复上一版卡片/引用。

断开原始资料根与模型后，包仍可经 `load_cards_from_source` 检索
选材、套用绑定并编译双模式工程；证据一律显示包内登记/离线。

## 7. 首例与反例口径

首例（合成）：招标「说明屋面防水细部做法及质量控制」、部位
「屋面穿出构件」、材料/节点详图/图纸齐备时，屋面卡（B01 图注与
节点、B03 施工顺序与检查）与接口卡（B02/B04 设计接口）、保护卡
入选，A4 含适用范围/准备与交接/工序/检查/成品保护，16:9 同块
含工序、节点示意（非施工详图）、图例说明与检查清单。反例：去
材料体系时屋面/接口/保护卡因「材料体系已确定」缺失与「材料体系
未定」命中退出，缺口返回图纸核对问题（材料体系、详图编号）；
改地下室外墙时派生「仅地下室外墙」命中排除，两模式同步更新；
注入同图号矛盾详图时两来源进内部冲突表、整卡退出。真实书籍
页号命中情况以建库端登记为准，本模块只消费已登记卡片。

## 8. API 速查

```python
from tenderblueprint.distill.book_skill import (
    plan_book_skill,          # 纯计算：选材/绑定/缺口/冲突/证据
    write_book_skill_project, # 写 source/document|visual + internal/*.json
    build_book_skill,         # 便捷：规划+写出
    load_cards_from_source,   # 内存卡片或 S25a 包 → 卡片 + 缺口
    build_book_package,       # reusable 卡 → S25a 私有包（含资产白名单）
    rollback_book_package,    # 回退到指定版本
    validate_book_assets,     # 资产白名单+哈希+包型校验
    expand_conditions, select_cards_for_requirement,
    normalize_book_requirement, build_node_schematic_svg,
)
```

验证命令见交付报告；工程复制到仓外后以 `typst compile main.typ`
编译，页码回填可用内置 `compile_and_backfill` 或仓外编译后用
`compose.index_pdf_text` 按块片段定位。
