# S21 交接与验收记录

对应任务书 `docs/requirements/2026-12-12-historical-bid-deepening-taskbook.md` S21「交接与验收」。
本批状态：**机械验收部分完成，冻结/人工项仍待办**（见「未解决事项」）。下述命令均于
2026-12-12 在独立 worktree `D:/tenderblueprint-wt/s21-acceptance`
（分支 `feat/s21-acceptance`，基线 `c49bcfa`）实测；仓外产物（venv/草稿 PDF/wheel 安装验证）
位于仓库外临时目录，未提交入仓。

## 环境版本

| 项 | 版本 |
|---|---|
| Python | 3.14.3 |
| uv | 0.13.14 (4cfccfead 2026-12-10 x86_64-pc-windows-msvc) |
| Typst | 0.15.1 (9dfd3a08) |
| Poppler（pdftotext / pdfinfo） | 26.10.0 |
| tenderblueprint（wheel） | 0.1.0 |
| 基线提交 | `c49bcfa784be5ac54f80da1fb1ff5875692279e2`（文档：S20 验收记录与能力台账更新） |

补充：仓外 venv 的 `doctor --json` 另报可选 OCR 工具 tesseract `v5.5.3.20260724`、
语言包 `chi_sim, eng`（`optional:ocr:*` 为 ok），非核心依赖。

## 1. 全量测试

命令（前台运行，设超时，无后台）：

```bash
uv run --all-extras pytest -o addopts="" -q
```

结果：**778 passed, 8 skipped**，pytest 自报耗时 422.93s（墙钟含首次建 `.venv` 约 436s），退出码 0。
收集数复核为 786 tests（778+8）。

与既有记录的差异（已解释）：S20 记录 776 passed 为其分支合入 S19 前的计数；S21 分支
rebase 后包含 S19 新增的 2 例，故本轮 778 = S20 的 776 + S19 的 2 例，无未解释差异。
8 例跳过已单独复核原因：
在 `tests/test_install.py`（7 例）+ `tests/test_reflib.py`（1 例）子集以 `-rs` 复跑为
65 passed, 8 skipped，跳过原因均为 Windows 符号链接权限不足
（`test_install.py:45`、`test_reflib.py:245`），与既有台账归因一致。

## 2. 能力清单检查

脚本：`scripts/docs/check_capabilities.py`（以 `cli.build_parser()` 的 19 个子命令为准，
对照 README / AGENTS / SKILL+tool-usage / capability-registry）。

```bash
uv run python scripts/docs/check_capabilities.py
```

结果：退出码 0，全部 PASS——parser 19 个命令
（doctor, init, status, validate, style-import, req-import, anonymity, export, review,
score, build, analyze, plan, derive, draw, resume, personnel, procedures, ingest）；
README 中文/英文命令数、AGENTS 命令数、SKILL+tool-usage 清单、registry 覆盖均一致。

另注（未修改）：多处文档 Phase 1 行声称「33 个 JSON Schema」，但 `schemas/*.json` 实测
35 个文件（`schema.py` 的 `SCHEMAS` 注册表亦为 35 项，含后续加入的 `work-package`、
`derive-result` 等），见「一致性复核」。

## 3. wheel 构建与仓外安装

构建方式沿用 CI 既有命令（`.github/workflows/ci.yml` 的 Windows wheel job）：
`uv build --wheel --python 3.14 --out-dir dist`。本轮以 `UV_OFFLINE=1` 离线复跑，未联网下载依赖。

| 项 | 结果 |
|---|---|
| wheel 文件名 | `tenderblueprint-0.1.0-py3-none-any.whl` |
| 大小 | 572057 bytes |
| sha256 | `21759479db6b9b7d73de74762157e6315aec9d8e88cddcaa12871c31ce7939cb` |
| 构建结果 | 成功，`Successfully built dist\tenderblueprint-0.1.0-py3-none-any.whl` |

仓外验证（临时目录 `…/Temp/opencode/s21-acceptance/`，全新 venv，离线安装）：

```bash
uv venv <tmp>/venv --python 3.14
UV_OFFLINE=1 uv pip install --python <tmp>/venv/Scripts/python.exe <repo>/dist/tenderblueprint-0.1.0-py3-none-any.whl
```

安装结果：成功，自 uv 缓存离线安装 7 个包（attrs、jsonschema、
jsonschema-specifications、pypdf、referencing、rpds-py、tenderblueprint 0.1.0），未联网。

在临时目录（仓外 cwd）运行 CLI：

| 命令 | 结果 |
|---|---|
| `tenderblueprint --help` | 退出码 0，列出 19 个子命令；`--version` 输出 `tenderblueprint 0.1.0` |
| `tenderblueprint doctor --json` | 退出码 0，总体 `status=warn`（仅可选 extras 未装：shapely、fitz/PyMuPDF、docx、pptx、openpyxl、ezdxf、pdfplumber、ortools 为 warn；python/jsonschema/typst/字体/pypdf 为 ok，`pdftotext -bbox` 冒烟过） |
| `tenderblueprint init --project <tmp>/smoke/project --name "S21 wheel smoke" --json` | 退出码 0，`ok=true`，并生成 `data/samples/` 7 个合成样例文件 + README（包内 templates 可定位） |
| `tenderblueprint validate --project <tmp>/smoke/project --json` | 退出码 0，`{"valid": true, "errors": [], "warnings": []}` |
| `tenderblueprint derive --list --json` | 退出码 0，列出 boq（available）、sheets（缺 openpyxl 不可用）、rcpsp（缺 ortools 不可用）、crashing（available）——与 clean venv 仅核心依赖的口径一致 |

包内资源定位（在仓外 cwd 以 venv Python `-I` 运行，断言模块位于 venv site-packages）：

- `tenderblueprint.__file__` 指向仓外 venv 的 `Lib/site-packages/tenderblueprint/__init__.py`；
- `resource_root("schemas"|"templates"|"skills")` 均在包内且存在；
  schemas 下 `*.json` 共 35 个、`templates/document/base.typ` 存在、
  `skills/tenderblueprint/SKILL.md` 存在，断言全部通过（`RESOURCE_OK`）。

## 4. 双模式草稿复核（12 份）

命令沿用 S20：对每个案例×变体运行
`uv run python scripts/e2e/run_content_slice.py --case <case> --variant <a|b> --pipeline --project-dir <tmp>/drafts/<case>-<variant>/project`
（6 次运行，墙钟 41s，全部退出码 0，pipeline 四步 exit 均为 0）。物化目标在仓外临时目录，
PDF 未提交入仓。下表为草稿交付文件 `deliverables/draft/*-DRAFT.pdf`（与同项目
`build/document/main.pdf`、`build/visual/main.pdf` 字节哈希一致），
页数以 Poppler `pdfinfo` 复核，draft manifest 存在且 sha256 页数与 manifest 逐份一致。

| 案例 | 变体 | bid_mode | 模式 | 页数 | 页面尺寸 | draft manifest | PDF sha256 前缀（12） |
|---|---|---|---|---|---|---|---|
| flow-hvac | a | bright | document (A4) | 13 | 595.276 × 841.89 pts (A4) | 存在 | `88f0026e22b6` |
| flow-hvac | a | bright | visual (16:9) | 12 | 960.009 × 540 pts | 存在 | `5c6a4ec2fe70` |
| flow-hvac | b | bright | document (A4) | 14 | 595.276 × 841.89 pts (A4) | 存在 | `97784b828e1e` |
| flow-hvac | b | bright | visual (16:9) | 12 | 960.009 × 540 pts | 存在 | `bddda120f137` |
| flow-building-renovation | a | anonymous | document (A4) | 14 | 595.276 × 841.89 pts (A4) | 存在 | `9f9e597e7071` |
| flow-building-renovation | a | anonymous | visual (16:9) | 12 | 960.009 × 540 pts | 存在 | `ea78c275f1c3` |
| flow-building-renovation | b | anonymous | document (A4) | 14 | 595.276 × 841.89 pts (A4) | 存在 | `a25bb859dd52` |
| flow-building-renovation | b | anonymous | visual (16:9) | 12 | 960.009 × 540 pts | 存在 | `648787efa575` |
| flow-building-general | a | bright | document (A4) | 14 | 595.276 × 841.89 pts (A4) | 存在 | `18687ff14234` |
| flow-building-general | a | bright | visual (16:9) | 12 | 960.009 × 540 pts | 存在 | `a00baa4f9176` |
| flow-building-general | b | bright | document (A4) | 14 | 595.276 × 841.89 pts (A4) | 存在 | `c0ce67bfbfd7` |
| flow-building-general | b | bright | visual (16:9) | 12 | 960.009 × 540 pts | 存在 | `93cf1b096f31` |

与 S20 记录对照：三案例基线+变体完成日/峰值与页数全部一致（hvac a 13/12、b 14/12；
renovation a 14/12、b 14/12；general a 14/12、b 14/12）。PDF 为本轮重新生成，
sha 前缀为本轮实测值（Typst 输出含时间相关信息，不要求与历史生成逐字节相同；
本轮内 draft 与 build 副本哈希一致、manifest 绑定一致）。

## 5. 能力台账与文档一致性（S14–S20）

逐项对照 `AGENTS.md`、`docs/development-status.md`、`docs/capability-registry.md`：

| 批次 | 三处登记情况 | 一致性结论 |
|---|---|---|
| S14 | AGENTS、development-status 均有行（含 R01–R06、doctor pdftotext -bbox、752/8）；registry 无独立 S14 行（修复内容分散落入各能力行，doctor 行未提 `-bbox` 冒烟） | 数字一致；registry doctor 行描述略旧，本轮只在验收记录登记，不改既有能力行 |
| S15 | AGENTS、development-status 均有行（24,155 条、重复 1,066 组等，三根数字相互一致）；registry 无独立行（私有台账非代码能力，真实路径不入 Git） | 一致，无需在 registry 建能力行 |
| S16 | AGENTS、development-status 均有行（分值条款阻塞、C01 0/5/2/1、A 15 个候选、C 18 条/32 类冲突一致）；registry 无独立行（复盘流程非代码能力） | 一致 |
| S17 | AGENTS、development-status 均有行（14 条工作包、9 两族/5 单例、752/8）；registry 由 S04 手册行覆盖，无独立 S17 行，`discipline-index.md` 更新细节未在 registry 复述 | 数字一致 |
| S18 | 三处均有行（765/8、总工期 8 日不变、堆场 4→6、13 例）；状态措辞 AGENTS 作「完成并合并」、development-status 作「完成（本批）」，实质一致 | 一致 |
| S19 | 三处均有行（767/8、12 页型、31 版式、长表/图题/目录/评审块已实现、人工签认待） | 一致 |
| S20 | development-status、registry 均有行（776/8、12 草稿、金标准追溯）；**AGENTS 缺 S20 行**（进度表止于 S19） | **不一致，本轮已修：AGENTS 补 S20 行** |

本轮只修正与验收相关的行：

- `AGENTS.md`：补缺 S20 行；新增 S21 行。
- `docs/development-status.md`：新增 S21 行；页首更新时间与当前测试计数更新为本轮实测
  （778 passed, 8 skipped）。文中 Phase 表内 500/3 等为各阶段历史快照行，按既有口径保留。
- `docs/capability-registry.md`：页首当前测试计数由 S20 记录的 776 更新为本轮实测 778
  并注明差值来源；新增 S21 交接验收记录行。
- 观察未改（如实登记）：Phase 1 行的「33 个 JSON Schema」与实测 35 个文件不符
  （README 同句亦然），该计数不属 S14–S20 记录范围，本轮不扩改、单列待后续修正；
  另 S20 记录 776 与本轮实测 778 的 +2 差同列待追。

## 5.1 私有独立样本比对

- 从 C 根未用于 S16 的独立项目族选 2 套预留样本（DOCX 1、PDF 1），先独立列结构预期，再对照 S17 手册。
- 比较 44 项：新方案遗漏 10、历史方案遗漏 3、合理差异 21、依据不足 10。
- 5 项优先补证：装配式混凝土结构施工（单例，须补第二例）、测量工程、钢结构深化与加工组织、临时用电施工组织、季节性施工独立章。
- 历史成稿不作为标准答案；两套均无配套可读招标文件，结论限于结构与做法，不判响应完整性、不推断得分。
- 报告仅存本机私有目录，未入 Git。

## 6. 成功 / 失败 / 跳过清单

成功：

- 全量测试 778 passed（退出码 0）；收集 786。
- `scripts/docs/check_capabilities.py` 全部 PASS（19 命令）。
- wheel 离线构建成功；仓外全新 venv 离线安装成功；
  `--help`/`doctor --json`（exit 0）/`init`/`validate`/`derive --list` 均通过，
  包内 schemas(35)/templates/skills 可定位。
- 12 份双模式草稿重新生成成功，页数、尺寸、draft manifest 与 sha256 绑定逐份复核通过，
  与 S20 页数表一致。

失败：无（本轮命令均退出码 0）。

跳过/受限（如实列示）：

- 8 例测试跳过：Windows 符号链接权限（test_install 7 + test_reflib 1，`-rs` 复核）。
- 仓外 clean venv 仅装 wheel 核心依赖（jsonschema、pypdf）：doctor 总体 `warn`，
  可选 extras（shapely、fitz、docx、pptx、openpyxl、ezdxf、pdfplumber、ortools）未装，
  故 `derive` 的 sheets/rcpsp 在该 venv 不可用（显式报告缺依赖，未假装成功）；
  全量测试环境（`--all-extras`）中这些路径已由 pytest 覆盖。

## 未解决事项（含冻结与人工待办）

1. 分值型条款试点阻塞：S16 已确认 B 根七组均无「可读评标办法 + 工期/资源分值项」，
   分值型条款试点因缺可读评分表而阻塞，未完成。
2. OCR 冻结：OCR 补遗抽取、OCR 表格仍按既有决定冻结/未实现（`not_implemented`），未推进。
3. 人工签认待办：人工逐页视觉签认、真实专家签认与整改复评、正式交付签认均未完成，
   S19/S20 的机器预筛与合成草稿不替代人工签认。
4. 私有历史独立样本比对已完成但不入仓：2 套预留样本、44 项比较（10 新方案遗漏、
   3 历史遗漏、21 合理差异、10 依据不足）；报告仅存本机私有目录，未入 Git。
5. 文档计数偏差：「33 个 JSON Schema」文档计数 vs 实测 35 个文件，待后续修正。
6. 8 例符号链接测试在当前 Windows 环境跳过（需开发者模式/提权方可实跑），
   非本轮失败，不放宽门禁。
7. 正式 Release/tag/签名、GitHub Actions 实跑、真实项目验证仍按既有状态未完成
   （见 `docs/capability-registry.md` 未实现项）。

## 证据索引

- 全量测试：`uv run --all-extras pytest -o addopts="" -q` → 778 passed, 8 skipped in 422.93s；
  子集复核：`uv run --all-extras pytest -o addopts="" -q -rs tests/test_install.py tests/test_cleanup_guard.py tests/test_reflib.py` → 65 passed, 8 skipped（原因见上）。
- 能力检查：`uv run python scripts/docs/check_capabilities.py` → PASS（19 命令）。
- wheel：`UV_OFFLINE=1 uv build --wheel --python 3.14 --out-dir dist` →
  `tenderblueprint-0.1.0-py3-none-any.whl`，572057 bytes，
  sha256 `21759479db6b9b7d73de74762157e6315aec9d8e88cddcaa12871c31ce7939cb`。
- 仓外安装与冒烟：临时 venv 离线装 wheel（缓存 7 包）后
  `tenderblueprint --help` / `doctor --json` / `init` / `validate` / `derive --list` 均 exit 0，
  资源定位断言通过（schemas 35 个 JSON）。
- 草稿：`scripts/e2e/run_content_slice.py --case <case> --variant <a|b> --pipeline`
  三案例×两变体共 6 次，生成 12 份 PDF，页数/manifest/sha256 前缀见第 4 节表；
  产物仅存仓外临时目录，未入仓。
