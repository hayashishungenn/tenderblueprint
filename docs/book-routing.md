# 书籍来源清册与页路由（S28）

2026-12-13 · 基线 `91c5aec` · 代码 `src/tenderblueprint/distill/books.py`、
`scripts/book_ingest.py`（不注册 CLI）、`tests/test_book_routing.py`。
共享契约见 `distill/book_contracts.py`（本批未修改）。

## 1. 范围与隐私边界

- 只访问私有配置 `load_config("<私有配置>")`（默认
  `%LOCALAPPDATA%\TenderBlueprint\reference-library-books.json`）列出的启用根，
  不依赖 PATH/环境变量猜测路径；根内相对路径、文件名、逐页文本、页图
  只写本机私有工作区 `%LOCALAPPDATA%\TenderBlueprint\book-workspace\s28\`
  （`inventory.json` / `routing.json` / `sample.json`）。
- 仓库只提交公开脱敏汇总口径与合成测试；`public_inventory_summary`
  白名单输出聚合计数，永不含路径、文件名、书名、目录标题与正文。
- 脚本输出目录若落在仓库内默认拒绝（exit 2），可用 `--allow-repo-out`
  显式放行。所有 JSON 均为 UTF-8（无 BOM）原子写入。
- 枚举筛查顺序：云占位（文件名后缀链或 Windows 离线属性，不触发下载、
  不哈希）→ 超限（stat 大于 256 MiB 沿用守卫，不读全文）→ 空文件 →
  加密（pypdf 探针，不解密）→ 损坏（打开/页数失败）→ 可读扫描。
  符号链接/junction 解析后越出根只登记 `symlink_escape`，不读取内容；
  符号链接目录不跟随（junction 目录即使被遍历，根内文件仍逐件
  做解析后包含校验，越界者只登记不读取）。
- 来源 ID：按原件 SHA-256 经 `book_source_id` 派生（`dst-` + 前 12 位），
  改名不改 ID，换版保留旧引用（旧清册 diff 可见）。

## 2. 清册字段

### 2.1 书记录（私有 `inventory.json` 的 `books[]`，节选）

| 字段 | 说明 |
|---|---|
| `root_id` / `rel_path` / `file_name` | 根内相对位置（仅私有） |
| `source_id` / `sha256` | 稳定来源身份；占位/超限/逃逸未哈希时为 `null` |
| `size_bytes` / `mtime_ns` | 增量复用键 |
| `category` | `readable` / `placeholder` / `too_large` / `empty` / `encrypted` / `corrupt` / `symlink_escape` |
| `page_count` | 该文件页数（逐件计；重复文件页清单去重见 §2.3） |
| `title` / `title_candidates` | 封面（第1页近最大字号行）> 版权 > 元数据 > 文件名提示（仅 hint） |
| `edition` / `edition_candidates` | 版权页（第2–4页）`第X版`/`修订版` |
| `year` / `year_candidates` | 版权页年份 |
| `conflicts` | 同字段多值（如封面题名与元数据题名不一致）并列保存 |
| `disciplines` | 书名+目录关键词命中的专业候选（分部分项对照补专业） |
| `chapter_scope` / `toc_entries` | 目录条目标题与印刷页/物理页（仅私有） |
| `suspicions` | 缺目录/版次/年份、卷册号不连续等疑点（只记实际缺失） |
| `exact_duplicate_group` / `near_duplicate_group` / `duplicate_kind` | 精确重复（同哈希）与版本候选（同归一化名异哈希） |

元数据（Title/Author 等）只作候选来源存私有清册；公开面只报
`toc_books` / `conflict_books` 计数。

### 2.2 页记录（私有 `pages[]`）

| 字段 | 说明 |
|---|---|
| `page_id` | `<source_id>#p<物理页>`，物理页从 1 起 |
| `printed_page` | 页面可见页码：页眉/页脚孤立号码行（数字或罗马数字）；未见为 `null` |
| `pdf_label` | PDF 页面标签（pypdfium2 `get_page_label`，空则 `null`）；与印刷页分列、不互冒 |
| `status` / `status_reasons` / `flags` | 契约状态、处置原因码、保留的原生判断标记（见 §3） |
| `rotation` | 页面旋转（归一化 0/90/180/270） |
| `page_size` | 显示宽高与 mediabox 宽高（pt） |
| `text_chars` / `alnum_chars` | 文本长度与 Unicode 字母数字数（基线盘点同口径） |
| `image_count` / `image_area_ratio` / `low_res_image` | 图像对象数、面积占比、低清候选（像素宽<800 或高<600） |
| `title` | 首个标题块文本，无则首行（私有） |
| `blocks[]` | 见下 |
| `cross_page_refs[]` | 图/表引用定义页、续接候选、续表候选 |
| `routing` | 专业/分部分项/部位/工序 + 章节 + 证据来源（见 §4） |
| `crop_transform_template` | 坐标空间、默认 200 dpi 尺度与旋转，供裁剪图变换 |

块字段：`block_id`（契约 `<page_id>#b<页内序号两位>`）、`kind`
（paragraph/heading/caption/table_row/formula/image）、`text`（仅私有）、
`bbox {x0, top, x1, bottom}`（显示坐标：左上原点、pt、已应用旋转）、
`rotation`、`reading_order`、`figure_no`、`table_no`、`font_size_est`、
`flags`。无坐标回退后端（pypdf visitor）另标 `bbox_approx: true`。

坐标变换：`crop_transform(page_size_pt, rotation, crop_bbox, dpi)` 给出
显示 pt → 裁剪像素矩阵 `[scale,0,0,scale,-x0*scale,-top*scale]`，
`scale = dpi/72`，及逆矩阵；渲染器须先按页面旋转生成显示方向页面
再裁剪。`page_point_to_crop_pixel` / `crop_pixel_to_page_point` 可互算。

### 2.3 总页数口径

精确重复文件共享同一来源页，页清单按 `page_id` 去重（书记录仍逐件
计 `page_count`）；`summary.totals.pages` 与公开汇总根页数均按唯一
来源页计。基线四根哈希互异时与逐件求和一致。状态合计由
`validate_inventory_totals` 硬校验（未知状态、重复 page_id、合计不符
直接报错）。

## 3. 页状态规则（互斥，优先级自上而下）

| 状态 | 条件 | 典型 reasons |
|---|---|---|
| `failed` | 单页提取异常 | `extract_failed` |
| `review_required` | 上游显式复核信号（S28 扫描默认不置位） | `upstream_review_signal` |
| `ocr_pending` | 无字有图像（`no_text_with_images`，扫描正文/图版未识别前不冒充） | `no_text_with_images` |
| `blank` | 无文本且无图像对象（疑似空白，判据保留待抽查） | `suspected_blank:no_text_no_image` |
| `ocr_pending` | 原生层乱码（替换/控制字符占比判据） | `garbled_text_layer` + `local_pending:*` |
| `ocr_pending` | 有图、无图注行却引用图号 | `missing_caption` + `local_pending:caption_region` |
| `ocr_pending` | 多栏阅读次序存疑（中央空带+左右重叠，片段或行级判据） | `order_uncertain_multicolumn` + `local_pending:layout` |
| `image_plate` | 短文本 + 图像面积占比 ≥0.35 且有图注 | `chart_with_caption` |
| `ocr_pending` | 短文本图重无图注 | `mixed_text_image_no_caption` |
| `native_ok` | 其余有文本页（<80 字仅记 `short_text`，不自动降级） | — |

`flags` 另存 `no_text_layer` / `chart_candidate` / `order_uncertain`
原判断，与状态分列。`skipped` 为契约保留状态：S28 全量清册默认不置位
（无跳过页可对账时计数为 0，如实报告，不虚构）。

## 4. 路由规则

证据优先级：目录物理页范围（大纲或目录页解析后经印刷页/标签映射）
> 页标题（章节标题起始后续页继承）> 页内关键词 > 邻页传播。
字段：`discipline`（专业）、`division`（分部分项）、`location`（部位）、
`process`（工序）、`chapter`、`evidence_keywords`（私有）、
`source` ∈ `toc` / `toc+heading` / `heading` / `keywords` / `neighbor` / `none`。
无文本页无目录范围时只从最近已路由邻页传播，距离上限 25 页；
超出保持 `none` 未路由，不猜测。关键词表含中英文别名
（如 `roof waterproofing`），只作路由候选，不认定语义。

## 5. 抽样规则（K02 清单口径）

`build_sample(inventory, per_root_target=12)`：每根 12 页、至少两册
（候选按册交错）、类别轮转（每轮每类至多一页新页，稀有类优先）：
正文（`native_ok` 且字母数字 ≥80）、双栏（`order_uncertain`）、
图注（`caption` 或图号）、表格（`table_row` 或表号）、
公式（公式符号启发）、低清（图像像素阈值）、空白（`blank` 状态；
无真空白时用零文本图像页，条目类别标 `blank_candidate_unverified`，
不冒充真空白）。无候选或目标先满的类别记 `unfilled_categories`。
条目只含 page/source/root/页号/状态/类别，不含文本路径。

## 6. 脚本

```text
uv run --all-extras python scripts/book_ingest.py [--config <私有配置>] [--out <私有工作区>] inventory [--previous <旧inventory.json>] [--full] [--expected-files N] [--expected-pages M]
uv run --all-extras python scripts/book_ingest.py routing [--inventory <私有inventory.json>]
uv run --all-extras python scripts/book_ingest.py sample [--per-root 12]
```

- `inventory`：默认读取输出目录上一份 `inventory.json` 增量复用
  （同根同相对路径 size+mtime 未变，或同 SHA 已扫过），只重算变化
  文件；stdout 输出公开汇总 + `diff_summary`（增删改/重命名计数）
  + 可选 `k01_reconciliation`（基线由参数传入，代码不硬编码数量）。
- `routing`：以当前关键词表重算路由，写回私有清册并输出
  `routing.json`（页级路由投影，无文本）。
- `sample`：写 `sample.json`，stdout 为脱敏抽样清单。
- 错误以机器码 JSON 写 stderr 并 exit 2；成功 stdout 只含脱敏 JSON。

## 7. K01 对账口径与结果

口径：四根全量复点 = 文件数（逐件，含异常类）+ 唯一来源页数
（状态合计）+ 异常分类计数 + 重复/版本分组计数；与任务书基线
42 件 / 18,822 页的差值经 `--expected-*` 参数输出，不硬编码进代码；
与上一份私有清册的增删改由 `diff_summary` 输出。

实测（首次全量运行，脱敏计数；原始公开汇总由脚本 stdout 输出）：

| 根 | 文件 | 唯一来源页 |
|---|---:|---:|
| B01 | 11 | 2,942 |
| B02 | 8 | 3,699 |
| B03 | 6 | 7,899 |
| B04 | 17 | 4,282 |
| 合计 | **42** | **18,822** |

- K01 对账：`expected 42/18822 → actual 42/18822，delta 0/0，reconciled=true`。
- 异常分类（文件级）：readable 42；placeholder/encrypted/corrupt/too_large/
  symlink_escape/empty 均为 0。
- 重复与换版：精确重复组 0；版本候选组 1（5 件，同一归一化名族内异哈希，
  属同系列分册/版本关系，明细只存私有清册）。
- 页状态合计（=18,822）：`native_ok` 5,071、`ocr_pending` 13,736、
  `image_plate` 14、`blank` 1、`ocr_ok`/`review_required`/`failed`/`skipped` 均为 0。
  绝大多数扫描页无文本层有图像，按规则入 `ocr_pending` 等 S29 识别；
  真空白仅 1 页（其余疑似空白为整页图像，抽样以未验证候选单列）。
- 目录解析：37/42 册得到目录条目；书目冲突册数 0。
- 路由：已路由 18,093 页、未路由 729 页（邻距超上限或无证据，如实保留）。
- 抽样（48 页）：每根 12 页、覆盖 3–5 册（≥2 册满足）；
  B01/B02 缺 `caption` 类、B03 缺 `formula`/`two_column` 类（扫描页
  无文本层时无从检出），均记入 `unfilled_categories`，未虚构填充。
- 增量复用实测：第二次 `inventory` 复用 42 件、重扫 0 件，
  `diff_summary` 增删改/重命名均为 0、unchanged 42。

## 8. 验收命令与结果

```text
uv run --all-extras pytest -o addopts="" tests/test_book_routing.py tests/test_book_contracts.py -q
uv run --all-extras pytest -o addopts="" -q
```

实测原始结果（2026-12-13 本机）：

```text
$ uv run --all-extras pytest -o addopts="" tests/test_book_routing.py tests/test_book_contracts.py -q
22 passed, 1 skipped in 16.19s

$ uv run --all-extras pytest -o addopts="" -q
1022 passed, 13 skipped in 326.36s (0:05:26)
```

- 新增 S28 测试 20 例：19 passed、1 skipped（Windows 符号链接文件
  创建权限不足而显式跳过；junction 目录逃逸另有对应用例通过）。
- 全量相对任务下达时基准（957 passed, 9 skipped）增量含基线提交
  91c5aec 后续合并的既有测试；S28 本身只新增上述 20 例，未改既有断言。
- 真实配置只读冒烟含于上行 targeted 结果内（21 例合成/契约 + 真实
  计数与哈希冒烟 1 例通过）。

## 9. 未完成与风险

- OCR 本身不在 S28：`ocr_pending` 只登记待识别（含局部 `local_pending:*`），
  扫描图版与扫描正文的区分、`blank` 疑似判据的真伪，均待 S29 识别/抽查闭环。
- 多栏页块阅读序仍按几何排序并标 `order_uncertain`，版面重排属 S29；
  乱码判据（替换/控制字符占比）未经真实标注集校准。
- 印刷页提取与目录文本解析为启发式，扫描版目录需 OCR 后补充；
  纸面页码风格异常时以 `pdf_label` 分列保留，不强行对齐。
- 图像像素尺寸取自 pdfium 元数据接口，个别对象取不到时低清类如实未填。
- pypdfium2 不可用时回退路径坐标为近似值（`bbox_approx`），精度低于主后端。
- 本批不做 git 提交/推送；真实 48 页抽样仅生成清单，未执行 OCR 或人工对照（S29/K02）。
