# ADR-0047：自足内容包契约（S25a）

- 状态：已采纳（合成工作区全链路验证；真实私有包未在本机生成验证）
- 日期：2026-12-12
- 决策者：TenderBlueprint 开发

## 背景

S23a/S23b（ADR-0045）把蒸馏结果写为工作区（`modules/<ID>/{meta,body,visual}`
+ `catalog.json` + `provenance.json`），S24（ADR-0046）从同一内容块出
图册。任务书 S25 要求把工作区做成**自足、可版本化的私有内容包**：
支持导入/导出/验证/撤销/版本回退，公开包不含私有材料，离线新环境
仅凭包即可重建目录（任务书第 3 节目录契约、第 5.3 节增量维护、
第 8.2 节 D03/D04/D09/D10）。本批只落 `distill/package.py` 机制与
合成证据，不做真实资料根建库、不做按标组稿（S26/S27）。

## 决策

### 1. 包目录契约（与任务书第 3 节对齐）

```text
<私有库>/
  releases/<版本>/manifest.json | catalog.json | provenance.json
  releases/<版本>/modules/<模块ID>/{meta.json, body.md, visual.json}
  releases/<版本>/assets/  reports/  revocations.json
  current.json               revocations.json（库级累计）
```

- `manifest.json` 登记 `format/format_version`（`1.0` 主版本兼容）、
  `package_version`、兼容范围（`compat_range`、`min_reader_version`）、
  `parent_version`、`created_at`、`package_kind`
  （`private`/`public_synthetic`）、catalog/provenance 哈希、
  每模块三件套 SHA-256 与每资产 SHA-256+大小、构建时已应用的撤销列表。
- `build_release(workspace, out_dir, version, parent=None, package_kind)`
  的 `out_dir` 是**私有库根**（不是单个发布目录）；缺省 `parent` 取
  当前指针版本。返回值与各文件均为机器可读报告，错误用
  `PackageError(code, details)`（稳定机器码，如 `release_exists`）。
- API 入口单文件 `tenderblueprint.distill.package`（`build_release`、
  `validate_release`、`export_release`、`import_release`、
  `revoke_module`、`rollback_release`、`rebuild_catalog`、
  `package_gap_report`）；不新增 CLI 命令、不进 `distill/__init__.py`，
  脚本入口 `scripts/distill_package.py` 复用同一 API（无独立路径逻辑）。
- 完整字段与错误码见 [`docs/package-format.md`](../package-format.md)。

### 2. 白名单构建与自足校验

- 工作区只复制白名单（模块三件套、`assets/`、`provenance.json` 键级
  白名单）；模块目录有额外文件、工作区 catalog 与 `modules/` 集合
  不一致时整批拒绝。`meta.json` 经 `modules._serialize_module` 重写，
  `body.md` 原字节保留，`visual.json` 只写三字段并与 `meta.visual`
  逐一核对。
- 自足四查：绝对路径形正则（盘符/UNC/`/Users|home|private|var/folders/`/
  `file://`）、符号链接/junction（巡查不跟随，`Path.is_junction` 兼容）、
  外部引用（Markdown 图与 `img`/`url()` 必须命中已登记 `assets/`，
  `data:` 内嵌除外；正文中 `#include` 字样等普通文本不误判）、
  资产存在性与哈希。模块校验复用
  `validate_module`/`reusable_blockers`，含占位符↔参数与块集合一致性。
- `validate_release` 同样逐项检查 manifest/schema/哈希/状态/资产/路径/
  链接/外部引用，并返回报告而非抛错，损坏与缺失逐项列明
  （如 `asset_hash_mismatch`、`module_file_missing`、
  `revoked_module_available`）。

### 3. 公开 / 私有隔离（public_synthetic fail-closed）

- 公开合成分支拒绝：非匿名来源 ID（只允许 `dst-<hex>`）、绝对路径、
  私有批注标记、复核批注含「私有」、`provenance.synthetic != true`，
  以及一切随包资产（v1 公开包为纯文本包，杜绝二进制夹带私有图）。
- 同一工作区在两种类型下可分别构建（合成试点两份共用
  `examples/distill-roof/expected`）；公开包植入任一私有要素在构建期
  即被拒，存量公开包被篡改在校验期被拒。
- `package_gap_report(path, expected_kind="private")` 是 D10 的
  机器面：缺私有包或指针类型不符时只报告缺口并返回空可用列表，
  显式标注 `public_sample_not_substitute`；无任何用样例填充的路径。

### 4. 原子发布与失败保留（D09）

- 构建先在库内同级临时目录成套写出并跑完整自校验，通过后
  `rename` 到 `releases/<版本>/`，最后以同目录临时文件 `os.replace`
  原子更新 `current.json`；版本已存在直接拒绝。失败清理临时目录，
  旧发布版、`current.json` 与库级撤销清单均不触碰（测试以损坏
  工作区复现）。
- 导入同理：临时区解压→独立校验→应用库撤销→复校→原子发布，
  不移动当前指针；失败不留半成品（新建空库时只移除空目录）。

### 5. 撤销与回退（D03/D04）

- 撤销清单双写：库级 `revocations.json`（累计、跨版本）与发布版
  快照 `revocations.json`，记录 `{module_id, reason, revoked_at,
  release_version}`，重复登记幂等。撤销后重算该版 catalog 的
  `available_module_ids` 并同步 manifest 的 catalog 哈希，
  写 `reports/revocation-<模块>.json`；模块正文/资产文件保留但退出
  可用目录与检索索引（隔离而非删除，保留追查面）。
- 依赖反查只用包内已有边：`branch_of`（分支依赖主干）与
  `mutually_exclusive_with`（互斥声明），传递展开并标注关系；
  `projects` 锁定清单（dict 或 JSON 路径）中引用被撤销模块、或
  仅锁定了该包版本而未列模块的项目列为受影响项。
- 回退只移动 `current.json` 指针：先把库级累计撤销应用到目标版
  （重写可用清单并复校），校验失败保持指针；`current.json` 的
  非管理字段（旧项目锁定、模板版本锁定）原样保留。因此撤销不会
  因回退复活；恢复被撤销模块必须新发版本。
- 历史发布版被撤销/回退触碰的范围限定为目录元数据
  （catalog 可用清单、manifest catalog 哈希、revocations、reports），
  模块与资产哈希不变，全包校验在隔离后仍成立。

### 6. 归档导入防护

- 支持目录与 `.zip`/`.tar.gz`；默认上限成员 1000、展开总量
  100 MiB、单成员 32 MiB（API/脚本可再收紧）。先预检声明体积，
  再逐成员手工解压：拒绝绝对路径/盘符/反斜杠/`..` 穿越、符号与
  硬链接、非普通文件成员；tar 不用 `extractall`。
- zip 导出固定条目时间戳并按文件名排序，固定 `created_at` 时
  清单逐字节可复现（见 `examples/distill-package/` 快照）。

### 7. 离线重建边界

- `rebuild_catalog` 只读发布版内 `meta/body/visual`（加撤销清单
  定可用性），重算 catalog 条目与检索索引
  （主题/参数键/正文词元），不读原工作区、原始资料根，不联网；
  测试以隐藏工作区目录复现。`write=True` 是唯一回写形态
  （catalog + manifest catalog 哈希），默认纯函数返回。
- 已知边界：检索词元为确定性的拉丁词元 + 主题/参数登记
  （中文分词只登记主题与参数标签，不承诺语义检索质量）；
  资产图片的文字/水印核清不在本批（公开包拒绝资产、私有包按
  既有第 4.2 节人工核清后随包）；签名/防篡改超出哈希清单范围。

## 后果

- 合成证据：`examples/distill-roof/expected`（7 模块）生成
  `private` 与 `public_synthetic` 两份 `1.0.0` 包，
  `examples/distill-package/` 只提交两份脱敏清单/报告快照；
  `tests/test_s25_package.py` 锁构建/校验/导出/导入/回退、
  公开隔离植入拒绝、隐藏工作区离线重建、撤销依赖与回退隔离、
  资产损坏/缺文件/符号链接、原子失败保留、指针锁定保留与
  归档穿越/链接/超限拒绝。归档链接用例用 zip/tar 成员属性
  构造（与真实文件系统无关）；真实符号链接用例在本机无权限时
  跳过（见测试数记录）。
- `modules.py` 既有语义未改（仅复用 `_serialize_module` 等既有
  函数，`package.py` 位于同子包直接导入）；S22d/S22e 守卫与
  提取器、templates、AGENTS.md 均未触碰。
- 后续接口：S26 组稿从发布包 `catalog.available_module_ids` +
  `search_index` 选材（已含撤销排除）；S27 断源盲验以导入后的
  库为输入，不再依赖建库机工作区。
