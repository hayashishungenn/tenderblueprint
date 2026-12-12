# 自足内容包格式（S25a）

实现：`src/tenderblueprint/distill/package.py`（Python API，无新增 CLI 命令）；
脚本入口：`scripts/distill_package.py`（不注册到 `[project.scripts]`）。
决策记录：`docs/adr/0047-self-contained-content-package.md`。

## 1. 目录契约

```text
<私有库>/
  releases/<版本>/
    manifest.json            包版本、兼容范围、模块/资产哈希、父版本、package_kind
    catalog.json             模块目录条目 + available_module_ids + revoked_module_ids
    modules/<模块ID>/
      meta.json              条件、变量、匿名来源定位、依赖（branch_of）、审核状态
      body.md                纯正文与 tb:block 稳定内容块标识
      visual.json            选用的内容块、版式意图（module_id/layout/blocks）
    assets/                  随包发布的去标识化资产（private 包）
    provenance.json          匿名来源编号、哈希、页段范围、取舍记录
    revocations.json         本发布版已应用的撤销快照
    reports/                 build-report.json、revocation-<模块>.json 等
  current.json               当前版本指针（与 releases/ 同级，原子替换）
  revocations.json           库级累计撤销清单（跨版本生效）
```

- 发布版目录名必须等于 `manifest.package_version`。
- `manifest.json` 字段：`format`（固定 `tenderblueprint-content-package`）、
  `format_version`（当前 `1.0`，读取端只接受主版本 `1.x`）、
  `package_version`/`version`（双写兼容）、`package_kind`
  （`private`/`public_synthetic`）、`parent_version`、`created_at`、
  `compat_range`（`>=1.0.0,<2.0.0`）、`min_reader_version`、
  `catalog_sha256`、`provenance_sha256`、
  `modules{<ID>:{version,status,meta/body/visual_sha256}}`、
  `assets{<相对路径>:{sha256,size}}`、`revoked_modules`。
- `catalog.json` 条目与工作区 `catalog.json` 同构
  （`module_id/version/status/topics/requires/excludes/parameter_keys/block_count`
  及可选 `branch_of`/`mutually_exclusive_with`），另有
  `available_module_ids`（`status=reusable` 且未撤销）与
  `revoked_module_ids`。检索索引不落盘，由包内三件套随时重建（见第 5 节）。
- `current.json` 字段：`format_version`、`version`/`package_version`、
  `release`（`releases/<版本>`）、`package_kind`、`parent_version`、
  `previous_version`、`updated_at`、`applied_revocations`，回退时另有
  `rolled_back_from`。非管理字段（旧项目锁定列表、模板版本锁定等）
  在构建切换与回退时原样保留，不被覆盖。

## 2. 构建（build_release）

`build_release(workspace, out_dir, version, parent=None, package_kind="private", created_at=None)`：

- `out_dir` 是私有库根；工作区只复制白名单：`modules/<ID>/{meta,body,visual}`、
  `assets/`、`provenance.json`（键级白名单）。模块目录出现白名单外文件、
  工作区 `catalog.json` 与 `modules/` 集合不一致时直接拒绝。
- 自足校验：文本无绝对路径形（盘符/UNC/`/Users|home|private|.../`/`file://`）、
  无符号链接/junction、图片引用（Markdown 图、`img src`、`url()`）必须已
  随包登记在 `assets/`（内嵌 `data:` 除外）、`body/meta/visual` 三者一致
  （块集合、占位符↔参数、`visual.blocks`）、模块结构与 `reusable` 闸门
  复用 `distill.modules.validate_module`、资产存在且非可执行类、单资产
  不超过 64 MiB。
- 构建时重算 `catalog.json`（不信任工作区自报目录），计算 manifest 哈希；
  库级已有撤销先行应用到新版可用目录。
- 先在库内临时目录（`.build-<版本>-*`）成套构建并跑完整自校验，通过后
  原子 rename 到 `releases/<版本>/`，再原子替换 `current.json`。
  任何失败（工作区不合法、版本已存在、自校验不过）都删除临时目录并
  保留旧发布版与当前指针。
- `parent` 缺省取当前指针版本；`created_at` 缺省取当前 UTC 时间，
  复现示例时显式固定以获得逐字节确定的清单。

`package_kind=public_synthetic` 额外 fail-closed：来源 ID 必须匹配
`dst-<hex>`、禁止绝对路径、私有批注标记（`私有批注`/`私有备注`/
`内部专用`/`PRIVATE_NOTE`/`private-note`/`未脱敏`，及复核批注含「私有」）、
`provenance.synthetic` 必须为 `true`，且 v1 拒绝一切随包资产
（`public_asset_forbidden`）。

## 3. 校验（validate_release）

返回机器报告 `{ok, package_version, package_kind, errors[], warnings[],
modules{}, assets{}, available_module_ids, revoked_module_ids,
parent_version, created_at}`，损坏/缺失逐项列在 `errors`（不抛异常、
不静默）：`manifest_missing/invalid`、`incompatible_format`、
`catalog_missing/mismatch`、`hash_mismatch`、`module_missing/unlisted`、
`module_file_missing`、`schema_invalid`（`distill-module.schema.json`，
Schema 不可用时降级为警告）、`module_invalid/module_not_reusable`、
`visual_mismatch`、`asset_missing/hash_mismatch/size_mismatch/unlisted`、
`abs_path_forbidden`、`external_reference`、`symlink_forbidden`、
`public_private_source_id/public_private_marker/public_asset_forbidden/
public_provenance_not_synthetic`、`revoked_module_available`。
路径可为发布目录或库根（经 `current.json`）。

## 4. 导出 / 导入（export_release / import_release）

- `export_release(source, out, archive_format=None)`：先完整校验源包；
  按后缀输出目录拷贝、`.zip`（条目时间戳固定、文件名排序）或
  `.tar.gz`；目标已存在拒绝覆盖。
- `import_release(source, dest, expected_kind=None, max_members=1000,
  max_total_bytes=100MiB, max_member_bytes=32MiB)`：源可为发布目录、
  库根（经当前指针）或归档。归档先按声明的成员数/体积预检，再逐成员
  手工解压：拒绝绝对路径、盘符、反斜杠、`..` 穿越、符号/硬链接与
  非普通文件成员。候选包校验（含哈希复核）通过后应用库级撤销清单，
  再次校验才原子发布到 `<dest>/releases/<版本>`；类型不符
  （`kind_mismatch`）、版本重复（`release_exists`）或校验失败时库
  内容不变。导入不移动 `current.json`。

## 5. 撤销、回退与离线重建

- `revoke_module(release, module_id, reason, projects=None, revoked_at=None)`：
  原因必填且不得含绝对路径。记录追加到库级与发布版
  `revocations.json`（`{module_id, reason, revoked_at, release_version}`，
  重复撤销幂等），并重算该版 `catalog.json` 可用清单 + 同步 manifest
  的 catalog 哈希（正文/资产哈希不变）；`reports/revocation-<模块>.json`
  登记依赖影响。依赖边：`branch_of` 反查（分支依赖主干）与
  `mutually_exclusive_with`，传递展开；`projects`（锁定 dict 或 JSON
  路径列表）中引用了该模块、或仅锁定该包版本的项目一并列出。
  已撤销模块仍保留在包内文件区，但退出可用目录与检索索引。
- `rollback_release(current, target_version, projects=None)`：只移动
  `current.json` 指针。先把库级累计撤销应用到目标版目录并完整校验，
  校验失败保持指针不变；回退报告含 `applied_revocations` 与
  目标版可用清单——撤销材料不会因回退重新启用。旧项目在
  `current.json` 中留下的锁定字段原样保留。
- `rebuild_catalog(release, write=False)`：只读包内
  `meta/body/visual` 重建 `catalog` 条目与 `search_index`
  （主题、参数键、正文拉丁词元），不读原工作区、不联网；
  `write=True` 时写回 `catalog.json` 并同步 manifest 哈希。
- `package_gap_report(path, expected_kind="private")`：找不到期望类型
  的包（或当前指针类型不符）时只报告缺口（`available_module_ids`
  为空），并显式注明「公共样例不得填充真实私有项目」
  （`public_sample_not_substitute`）；绝不返回公开样例冒充私有内容。

## 6. 命令示例

```powershell
# 构建（私有合成包）→ 校验 → 导出 zip → 导入新库 → 撤销 → 回退
uv run python scripts/distill_package.py build --workspace examples/distill-roof/expected --out .research-cache/s25-demo/lib --version 1.0.0 --kind private --created-at 2026-12-12T00:00:00Z
uv run python scripts/distill_package.py build --workspace examples/distill-roof/expected --out .research-cache/s25-demo/lib --version 1.1.0 --kind private --created-at 2026-12-12T00:00:00Z
uv run python scripts/distill_package.py validate --release .research-cache/s25-demo/lib/releases/1.1.0
uv run python scripts/distill_package.py export --release .research-cache/s25-demo/lib/releases/1.1.0 --out .research-cache/s25-demo/release.zip
uv run python scripts/distill_package.py import --src .research-cache/s25-demo/release.zip --dest .research-cache/s25-demo/lib2 --expected-kind private
uv run python scripts/distill_package.py revoke --release .research-cache/s25-demo/lib --module seasonal.rainy --reason "合成来源授权撤销" --revoked-at 2026-12-12T00:00:00Z
uv run python scripts/distill_package.py rollback --library .research-cache/s25-demo/lib --target-version 1.0.0
uv run python scripts/distill_package.py gap --path .research-cache/s25-demo/lib --expected-kind private
```

Python API：`from tenderblueprint.distill.package import build_release,
validate_release, export_release, import_release, revoke_module,
rollback_release, rebuild_catalog, package_gap_report`。

## 7. 边界

- 不读取真实资料根、不联网、不新增第三方依赖（仅标准库
  `zipfile`/`tarfile`/`hashlib` 与既有 `jsonschema` 校验）。
- 不修改 `distill.modules` 既有语义，不注册 CLI 命令，不导出到
  `distill/__init__.py`（直接导入 `tenderblueprint.distill.package`）。
- 撤销/回退对历史发布版只改目录可用性元数据（catalog 可用清单、
  manifest catalog 哈希、revocations 与 reports），不改任何模块文件，
  因此全包哈希复核在隔离后仍成立；需要恢复已撤销模块必须新建版本，
  不能靠回退实现。
