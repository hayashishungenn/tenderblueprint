# S74 仓颉工程书籍 Markdown 蒸馏交付记录（B 组）

任务书：`docs/requirements/2026-12-15-s73-s79-cangjie-markdown-taskbook.md` B 组。分支 `s74-cj-books`，由 main 会话统一合并。真实文件名、正文、片段、图表与含真实数据的评测、卡片、编译包只在本机离线脚本处理；仓内只含脱敏代码、合成测试与本记录。

## 边界与守卫

- 语料根：主工作树 `out/私有资料库/工程书籍`（Markdown，pdf-page 标记切分物理页），私有输出 `out/仓颉蒸馏/books`。两根均被 Git 忽略、无目录重定向（已复核）。禁止 OCR、重跑原始 DOCX/PDF、改原文、联网。
- 留验 16 页跳过，隔离 2,257 页不进有效能力；清单源（PDF source_id）按册 stem + 物理页号重映射到 Markdown 页 ID 后排除，计数见下。
- b2-proof（s69-proof/2）：修订 5,959、待核 20,717，均保留待核状态，不自动采信；按 (root,page,ordinal) 与可用块对齐。
- 仓颉 2.5.0：doctor PASS；Bundle 结构由原生编译器在合成夹具上实编验证（single 原子发布成功）。

## 对账结果（脱敏计数）

| 根 | 册数 | 页数 |
|---|---|---|
| b01 建筑工程细部节点做法与施工工艺图解丛书 | 11 | 2,942 |
| b02 建筑设计资料集第三版 | 8 | 3,699 |
| b03 建筑施工手册 | 6 | 7,899 |
| b04 全国民用建筑工程设计技术措施 | 17 | 4,282 |
| 合计 | 42 | 18,822（delta 0，reconciled） |

每册 pdf-page 物理页连续（42/42）。留验 16、隔离 2,257 重映射后全部命中页清单。

## 提取与三重验证（首批 b-books-001，私有落盘）

- 五路候选：framework 97,180、principle 68,755、case 28,138、counter-example 13,552、glossary 7,050，合计 214,675。
- 三重验证：verified 0、reference 48,740、needs_review 165,935、rejected 0。
- 判定口径：信号只支撑 V1 定位；语义充分性与可执行性不足一律 needs_review/reference，不用关键词模板冒充通过。合成 walkthrough 标记仅测试用，真实批次不传。
- Bundle：capabilities 0（空结果交付，原因 `no_verified_candidates`），不编造可用卡；verified.yaml/cards/destinations/book 占位齐全，结构已由原生编译器在合成 1 卡上验证。

## 代码交付（本分支写入范围）

| 文件 | 作用 |
|---|---|
| `src/tenderblueprint/distill/cj_books.py` | 对账、覆盖、五路确定性提取、三重验证、晋级门、proof 对齐（纯函数，不读真实路径） |
| `src/tenderblueprint/distill/cj_books_bundle.py` | RIA 六段卡渲染与 verified.yaml Bundle 构建 |
| `scripts/cj_books_run.py` | 本机实跑驱动：枚举 Markdown→切页→提取→验证→Bundle→原子发布，仅回脱敏统计 |
| `tests/test_cj_books.py`（8 例） | 合成对账、留验/隔离排除、五路信号、验证分流、Bundle 六段、proof 对齐 |
| `tests/test_cj_books_run.py`（2 例） | 驱动合成批次：发布、manifest、复跑幂等 |

## 阻塞与人工待办

- 首批四个任务（屋面防水、脚手架、暖通调试、进度资源）的语义验证需本地离线环境人工/授权模型逐条核验原文；信号层不能替代，当前如实报 0 verified。
- 人工逐页视觉签认、专家复核、真实项目盲验未做；知识验证与工程人工签认分开记录。
- 续跑：`uv run --extra dev python scripts/cj_books_run.py --batch b-books-001`（断点为同名批次目录的 manifest 与 PIPELINE_STATE.md）。
