# S20 独立样本验证与反例验收记录

对应任务书 `docs/requirements/2026-12-12-historical-bid-deepening-taskbook.md` S20。
本批为**仓内合成样本**验收：三套合成案例覆盖房建总包、装修改造、机电暖通，
每套基线（a）+变体（b）双模式共 12 份草稿 PDF。私有历史预留样本的封面级比对
不在本文件范围内（见未覆盖项），不得以本文件冒充真实项目独立样本结论。

## 案例与专项映射

| 案例 | 专业 | bid_mode | S20 专项 |
|---|---|---|---|
| `examples/flow-building-general` | 房建总包（三施工区×五过程等节拍流水） | `bright` | 资格与商务资料核对表 `qualification-commercial.json`（人员矩阵走真实 `personnel` 路径；商务清单含 1 项合成缺件 QC-C04，显式列示） |
| `examples/flow-hvac` | 机电暖通拆改（双区多日历） | `bright` | 补遗 `replace`/`delete`：`s20-addendum.json` 经 `requirements/addendum.py` 真实校验路径提交 |
| `examples/flow-building-renovation` | 装修改造（三楼层在用限制） | `anonymous` | 暗标：双模式配置均登记 `anonymous`；缺失 `bid_mode` 正式导出 `bid_mode_missing` fail-closed；测试标识多位置植入排查 |

每套案例的金标准为同目录 `s20-golden.json`（强制项 3、否决项 2、评分项 4，
分区/基线数值与 `input.json`/`expected.json` 交叉登记）。

## 12 份草稿清单（本次实测）

生成脚本：`scripts/e2e/run_content_slice.py --case <case> --variant <a|b> --pipeline`，
物化目标目录不入仓；下表路径为目标目录下的相对逻辑路径
（`<dest>/<case>-<variant>/project/...`），草稿交付文件位于
`deliverables/draft/`，文件名含内容哈希前缀与 `-DRAFT` 后缀，
由 draft manifest 的 sha256 绑定（测试逐份复核哈希与页数）。

| 案例 | 变体 | 模式 | A4 页数 | 16:9 页数 | 完成日 | 峰值(人) | 正文/图册输出 |
|---|---|---|---|---|---|---|---|
| flow-hvac | a | bright | 13 | 12 | 2026-12-31 | 13 | `build/document/main.pdf`、`build/visual/main.pdf` |
| flow-hvac | b | bright | 14 | 12 | 2027-01-05 | 14 | 同上（变体目录） |
| flow-building-renovation | a | anonymous | 14 | 12 | 2026-12-30 | 7 | 同上 |
| flow-building-renovation | b | anonymous | 14 | 12 | 2026-12-31 | 8 | 同上 |
| flow-building-general | a | bright | 14 | 12 | 2026-12-31 | 16 | 同上 |
| flow-building-general | b | bright | 14 | 12 | 2027-01-04 | 16 | 同上 |

每行含 2 份 PDF，合计 12 份；全部 `synthetic=true, draft=true, formal_delivery=false`。

## 追溯口径

金标准逐条检查（`_trace_failures`，失败返回定位到字段与文件/页清单）：

- 强制/否决项：登记为 `addressed` + `review_status=verified` 证据后，
  响应矩阵行须 `covered=true`、`evidence_complete=true`，`content_blocks` 与
  金标准章节一致，`pdf_pages` 与块页码索引派生页集合全等（保留全部页）；
  每条金标准关键词须出现在所登记章节正文，且每章至少命中一条关键词；
  证据来源须在 `data/sources.json` 登记且非 missing/unparseable；
  被补遗替代（`superseded_by`）或删除（`missing_source`）即失败。
- 评分项：框架须以有效权重与 `criteria.json`、`response-matrix` 逐项一致，
  名称与「N 分」须分别出现在正文与图册源文本，矩阵页码与内容块派生一致；
  合成草稿无真实评分证据，4 项必须显式列入 `criteria_without_evidence`，
  不得声称已覆盖或可计分。
- 一致性：分区名/工作包数量/交接边编号、完成日/截止日/工期/峰值/人日
  逐项比对正文与图册；故意注入错误（criteria 权重 +1、矩阵页码追加 999、
  正文第1章分区名改写）后，`verify`/追溯检查均定位到具体字段、文件与
  期望页码集合（含块页码）。

## 测试映射（`tests/test_s20_acceptance.py`）

| 测试 | 验收点 |
|---|---|
| `test_s20_golden_structure_all_cases` | 金标准结构、分区/基线数值与双案例文件交叉一致 |
| `test_s20_addendum_fixture_shape` | 补遗夹具 replace/delete、摘录字面命中来源页 |
| `test_s20_qualification_commercial_checklist_and_personnel_plan` | 商务清单缺项显式列示；人员矩阵真实路径（合格/过期证书阻断/公开版脱敏） |
| `test_s20_addendum_change_invalidates_old_matrix` | 补遗提交后旧矩阵 input_sha 失效；替换链、删除审计、重建矩阵新要求未关联块不继承覆盖 |
| `test_s20_evidence_rejection_and_source_deletion_invalidate` | 证据驳回后覆盖下降且分列；来源删除后旧评分 sources 哈希失效、追溯指出来源缺失、重生成评分报告 |
| `test_s20_twelve_drafts_traceability_and_draft_hashes` | 12 份草稿页数/尺寸/双模式配置与 draft manifest 哈希逐份复核；六组金标准追溯零失败；变体完成日随动 |
| `test_s20_consistency_injections_locate_field_and_page` | 三类注入错误定位字段与输出页，恢复后复核通过 |
| `test_s20_privacy_planted_identity_all_locations` | 测试标识命中正文/页眉/页脚（页面文本）、元数据、附件名与附件内容、文件名；图片页列 `image_unscanned` 待审；干净样例零命中 |
| `test_s20_anonymous_case_bid_mode_enforced` | 暗标案例双配置 `anonymous`；删除 `bid_mode` 后正式导出 `bid_mode_missing` |
| `test_s20_delivery_draft_hash_formal_failclosed_and_pdf_change` | 草稿哈希可复核；缺签认正式导出失败且 `deliverables/public` 原样不变、无 staging 残留；PDF 改动后旧预筛哈希失效、重跑 review 绑定新 SHA |

另扩展既有 `tests/test_content_slice.py` 两处参数化（简况完整性、变体字段隔离）
至三案例，未改动 R01/R05 既有断言语义。

## 失败 / 跳过

- 双模式构建类测试需 Typst、pdftotext(Poppler) 与 SimSun/SimHei 字体，
  缺任一项整组 `NEEDS_BUILD` 跳过（本地实测环境见下）。
- PDF 改动后预筛重生成子段需 pypdfium2；缺失时该测试在正式导出失败断言
  之后 `importorskip` 跳过后段，前段结论仍有效。
- 本地实测：Python 3.14.3、Typst 0.15.1、pdftotext 26.10.0（Poppler），
  全量 `uv run --all-extras pytest -o addopts="" -q` 全绿（数见开发状态）。

## 未覆盖项

- 评分证据覆盖：合成草稿无真实证据/评分，评分项仅验证定位、分值一致与
  无证据显式列示；`scoreable`/正式得分须真实证据与评审，不得由此推断。
- 资格商务真实性：商务清单为合成占位登记结构核对，真实资质、银行、税务
  文件有效性与签章未核实；QC-C04 为合成缺件演示。
- 补遗抽取：仅结构化条目真实校验路径；PDF 自动补遗抽取与 OCR 补遗仍
  `not_implemented`（既有边界）。
- 暗标图片：图片内文字、Logo、水印、二维码内容机器不识别，统一列
  `image_unscanned` 待逐页视觉审核；机器未命中不证明暗标合规。
  草稿导出路径下 `bid_mode` 不进入 draft 判定（既有语义），强制检查在
  正式导出与配置登记层完成。
- 正式导出成功路径：合成项目无真实逐页签认（synthetic 签认被正式门禁
  拒绝），本批只验证失败关闭与目录完整性；成功路径回归由既有
  `tests/test_export.py` 覆盖。
- 私有历史独立样本：预留项目族的封面级独立比对属本机私有报告，
  未入仓、未在本批执行；S21 汇总时单列。
- S19 页型规范属另一并行分支，本批未触碰。
