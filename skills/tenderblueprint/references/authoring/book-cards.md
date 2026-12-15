# 书籍卡片调用（S31，简短路由）

本册内化调用边界（自仓内 `docs/book-skill.md`），仓外可独立使用，不硬依赖仓外文件。无新 CLI，入口是纯 Python API `tenderblueprint.distill.book_skill`，禁止虚构子命令。核心契约：请求须含 `req_id`/原文/章/评分关联/部位/材料体系/适用条件/项目事实；`plan_book_skill(request, cards_or_package)` 只筛已审核 `reusable` 卡，`write_book_skill_project(plan, out_dir)` 同源生成 A4/16:9；私有包经 `load_cards_from_source(package_path, expected_kind="private")` 加载，包缺失/类型不符只报缺口；建包 `build_book_package`（只收已审核卡）/`rollback_book_package`/`validate_book_assets`。

## 路由

| 场景 | 动作 |
|---|---|
| 招标条款要找施工方法（部位/工序/质量控制等） | 整理要求（`req_id`、原文、章、评分关联、部位、材料体系、适用条件、已有图纸清单、项目事实）后调 `plan_book_skill(request, cards_or_package)`；写工程用 `write_book_skill_project(plan, out_dir)` |
| 已有 S25a 私有书籍包 | `load_cards_from_source(package_path, expected_kind="private")` 后同上；包缺失/类型不符只报缺口，禁止用公开样例填充 |
| 建包/回退/资产校验 | `build_book_package`（只收已审核 `reusable` 卡）/`rollback_book_package`/`validate_book_assets` |

## 专业索引入口（前缀按卡片专业/分部登记，下列为合成示例口径）

| 专业/专题 | 卡片能力前缀（示例） | 定位关键词 |
|---|---|---|
| 屋面防水细部与接口 | `book.roof.*` | 屋面穿出构件、防水收头、专业接口 |
| 成品保护 | `book.finish.*` | 成品保护、保护层、巡查复查 |
| 质量通病与纠偏 | `book.quality.*` | 质量通病、渗漏检查、复查记录 |
| 季节性施工 | `book.seasonal.*` | 雨季施工、雨后复工（无已审核卡时只记缺口） |

真实前缀以建库端卡片 `discipline`/`division`/`location`/`triggers`
登记为准；本索引只助定位，不代表真实书籍已命中。

## 边界（每次调用须守）

1. 先筛适用/排除条件，再取已审核可复用卡；缺卡、未审核、条件缺失
   一律进 `internal/gaps.json`（含图纸核对问题），不编造正文或参数。
2. 同一选材同源生成 A4 与 16:9：块 ID 一致、正文不重写；缺尺寸的
   节点图是原创示意，必须标注「非施工详图（尺寸待图纸核定）」。
3. 每段/图题须映射 `req_id`、卡片版本、块 ID、证据页/区域与项目
   证据（见 `internal/evidence.json`）；来源撤销/断源时证据显示
   离线（`availability=offline`、未回看原页），不得伪造回看成功。
4. 矛盾同图号详图、卡片冲突、项目冲突进 `internal/conflicts.json`
   两来源登记，冲突块退出正文，不拼接参数。
5. 私有包只含白名单资产（哈希校验），公开合成包拒绝随包资产；
   原书、页图、整页 OCR 与私有路径不入包、不入日志。断源后仍应
   能从包检索、套用并仓外编译。
