# 内容包示例（合成快照）

本目录只提交脱敏后的包清单与报告，不提交模块正文副本（正文在
`../distill-roof/expected/`）。两份快照由同一合成工作区生成，仅
`package_kind` 不同：

| 目录 | `package_kind` | 内容 |
|---|---|---|
| `private-synthetic/` | `private` | 合成私有包的 `manifest.json` 与 `reports/`（构建报告 + 校验报告） |
| `public-synthetic/` | `public_synthetic` | 合成公开包的同构清单与报告 |

`manifest.json` 中的 SHA-256 绑定生成时发布版的 `catalog.json`、
`provenance.json`、各模块三件套与资产字节；校验报告中的发布目录写为
相对占位 `releases/1.0.0`（不含本机绝对路径）。两份快照的
`created_at` 固定为 `2026-12-12T00:00:00Z`，用下述命令可逐字节复现
（`build-report.json` 与 `manifest.json` 确定性一致）。

复现命令（在仓库根执行，输出到被 gitignore 的缓存目录）：

```powershell
uv run python scripts/distill_package.py build `
  --workspace examples/distill-roof/expected `
  --out .research-cache/s25-examples/lib-private `
  --version 1.0.0 --kind private --created-at 2026-12-12T00:00:00Z
uv run python scripts/distill_package.py build `
  --workspace examples/distill-roof/expected `
  --out .research-cache/s25-examples/lib-public `
  --version 1.0.0 --kind public_synthetic --created-at 2026-12-12T00:00:00Z
uv run python scripts/distill_package.py validate `
  --release .research-cache/s25-examples/lib-private/releases/1.0.0
uv run python scripts/distill_package.py export `
  --release .research-cache/s25-examples/lib-private/releases/1.0.0 `
  --out .research-cache/s25-examples/release.zip
uv run python scripts/distill_package.py import `
  --src .research-cache/s25-examples/release.zip `
  --dest .research-cache/s25-examples/lib-imported --expected-kind private
```

包目录契约、撤销与回退语义、校验错误码见 `docs/package-format.md`；
决策记录见 `docs/adr/0047-self-contained-content-package.md`。
自动化回归见 `tests/test_s25_package.py`。
