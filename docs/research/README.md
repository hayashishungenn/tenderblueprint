# 上游调研资料说明

| 文件 | 内容 |
|---|---|
| `upstream-inventory.json` | 102 个 GitHub 仓库元数据（默认分支、commit SHA、Star、许可证、文件树特征、README 快照摘要）+ 6 个非 GitHub 条目；查询时间 2026-12-09 |
| `upstream-inventory.md` | 便于阅读的分组登记表 |
| `assessments.json` | 25 个仓库/项目的深度核查结论（README/SKILL.md/源码树，未执行代码） |
| `assessments-part1/2/3.json` | 分批核查原始结果 |
| `name-collisions.json` | TenderAtlas/TenderMatrix/TenderCraft/TenderStudio/TenderKit 重名检索 |
| `name-collisions.md` | 重名与补充检索结论 |
| `github-search-samples.json` | 中英文关键词与 topic 检索样本 |
| `poc-report.md` | Typst/CPM/几何/评分最小验证与缺陷记录 |
| `selection-matrix.md` | 技术选型与采用结论（含多格式、三维扩展） |
| `tool-inventory.json` / `.md` | 221 个工具/API/标准/算法候选登记与 P0/P1/P2 分类 |
| `format-capability-matrix.json` / `.md` | 103 种格式的 read/create/edit/convert/render/validate 能力登记 |
| `antv-infographic.md` | AntV SSR、foreignObject 后处理与 Typst 兼容性实测 |
| `third-party-licenses.md` | 依赖、字体、研究参考的许可清单 |

## 方法

- 元数据通过 `gh` CLI / GitHub REST API 只读获取；README 快照保存于 `.research-cache/`（不入库）。
- 深度核查仅阅读公开 README、SKILL.md、文件树与少量关键源码/测试；未 clone、未安装、未执行上游代码。
- 能力结论区分“README 声称”与“源码可见实现”；未实测项明确标注。
- 不把 Star 数当作质量或适用性证据。

## 复现

```bash
python scripts/research/fetch_upstream.py --skip-search   # 元数据、README、文件树
python scripts/research/gh_search.py                      # 重名与关键词检索（gh CLI）
python scripts/research/merge_assessments.py              # 合并人工核查并刷新登记表
python scripts/research/build_tool_inventory.py           # 生成 v4 工具清单与格式能力矩阵
```
