# 发布前检查清单

本清单适用于 TenderBlueprint 正式发布（Alpha 转 Beta 及之后版本）。全部勾选并留有证据（测试输出、构建日志、哈希）后填写 `CHANGELOG.md` 的发布日期与校验和，再打 tag 与发布。未通过的项不得跳过或删改对应文档掩盖。

当前版本：0.1.0 Alpha（`pyproject.toml`，分类 `Development Status :: 3 - Alpha`），尚未正式发布。

## 1. 测试与 skip 报告

- [ ] `uv sync --extra dev --extra all` 后 `uv run pytest -q -rs` 通过，单独记录 passed / skipped / failed 计数；不得删除断言或吞异常换取通过。
- [ ] skip 逐项说明原因（如 `tests/test_install.py` 符号链接用例在当前 Windows 环境无法创建符号链接），skip 不算通过；发布说明中如实列出。
- [ ] `uv run tenderblueprint doctor` 核心项（python、jsonschema、typst、fonts）通过；Typst 为固定版本 0.15.1。
- [ ] `uv run python scripts/e2e/run_phase9_demo.py` 双模式合成链路通过（12 页 A4 + 10 页 16:9），且自动回填仅作 synthetic，不冒充真实人工审核。
- [ ] 覆盖率： `uv run pytest --cov=tenderblueprint --cov-report=term-missing` 留档计数；T10 建立基线前只记录不设门，基线建立后设不回退门。

## 2. wheel 仓外安装

- [ ] `uv build` 生成 wheel 与 sdist，检查 wheel 清单包含 schemas、templates 与 skills 资源（force-include）。
- [ ] 在仓库之外新建独立 venv，仅安装 wheel（不带 editable、`PYTHONPATH` 或源码树），运行 `tenderblueprint doctor`、`init`、`validate` 与 document/visual 双模式 `build`，全部在仓外通过。
- [ ] 校验包内资源定位：`resources.resource_root` 包内优先、源码回退均可用；安装包内不写入项目绝对路径。

## 3. 双模式构建与文档一致性

- [ ] document 模式：配置化模板、5 套 profile 与 T04 排版校准（宋体五号 10.5 pt、Word 等效 1.25 倍行距、首行缩进 2 字符，容差 ±0.5 pt、字号 ±0.1 pt；PDF 几何检查 `typography_checks`）在无字体时明确报错，不静默回退。
- [ ] visual 模式：16:9 页面组装、30 类版式、5 套主题构建通过，尺寸与页数校验通过。
- [ ] Markdown 支持域外内容显式拒绝，构建后结构对账通过，Typst 注入转义对恶意输入有效。
- [ ] `python scripts/docs/check_capabilities.py` 通过：README、AGENTS 与主 SKILL 中的 CLI 数量与命令清单与实际 parser 一致（当前 18 个命令）。
- [ ] `docs/capability-registry.md` 与代码及 CLI 现状一致；`CHANGELOG.md` 已记录本版新增、变更、已知限制。

## 4. 字体与许可证

- [ ] 字体策略确认：SimSun 等商业字体不随包分发，公开分发优先 Source Han（SIL OFL 1.1）；模板缺字体时报告，不静默替换招标规定字体。
- [ ] 第三方许可清单（`docs/research/third-party-licenses.md`）与实际依赖一致；PyMuPDF 仅本地验证，不进入默认发行；变量字体、图标与示例素材逐项核查授权。
- [ ] 主项目 LICENSE（MIT）未变更或已记录变更理由。

## 5. 哈希与完整性

- [ ] 生成 wheel 的 sha256 与 RECORD 校验，记录在发布说明中；发布时再补签名（如适用），未签名不得声称已签名。
- [ ] 安装脚本 manifest sha256 校验、已修改文件保留、路径与符号链接防护通过测试；`--force` 覆盖前先备份。
- [ ] 正式导出 manifest：public 与 internal 分离，public 不含内部诊断字段、项目名等私密信息；PDF 文件哈希与审核记录绑定一致。

## 6. 安全闸门

- [ ] 正式 `export` fail-closed：无逐页视觉审核 v2 通过时拒绝正式发布（`--draft` 隔离并标记 DRAFT）。
- [ ] 暗标：`bid_mode` 强制校验，`unknowns` 仅 `image_unscanned` 豁免；`anonymity` 排查文本、元数据、注释、附件、书签与文件名。
- [ ] 依赖漏洞与秘密扫描（T10 完成后接入 CI；在此之前人工执行等效检查并留档）。高危未解决不得发布，例外须说明、设到期日并签认。
- [ ] 仓库内无真实投标资料、人员隐私、证书编号、密钥或大体积生成物（`git status` / `git diff` 复核）。

## 7. 版本与回滚

- [ ] 记录上一已验证版本及其提交哈希与 wheel 校验和；本版发布失败时按该版本回滚，不在坏版本上打补丁冒充发布。
- [ ] 回滚步骤演练：恢复上一版 wheel、切回对应 tag、重新校验 manifest 与哈希，不改写已发布历史。
- [ ] 本版 `CHANGELOG.md`、`pyproject.toml` 版本与 tag 一致；发布日期在此刻由维护者填入，不预填。

## 8. 人工签认

- [ ] 维护者人工确认：测试计数与 skip 说明、wheel 仓外安装记录、双模式构建截图或 PDF 几何检查、字体与许可清单、哈希清单、回滚版本、已知限制表述。
- [ ] 签认人、日期与结论记录在发布说明中；专业内容（工程方案、计算与签认）仍由专业工程师与投标负责人最终确认，模拟评分不能替代真实评委或专业审核。

## 9. v5 Skills 优先重构实际验证（2026-12-11）

- [x] main CI run 48621255828：六组矩阵（ubuntu/windows/macos × 3.11/3.14）+ Windows compile（Typst 0.15.1 + Noto Serif/Sans SC + Poppler）+ Windows wheel 仓外安装 + pip-audit/许可/gitleaks 全部 success。
- [x] 全量测试：`uv run --no-sync pytest -ra` → 694 passed, 8 skipped；8 skip 均为 Windows 符号链接权限（`tests/test_install.py` 7 项、`tests/test_reflib.py` 1 项），未删除断言。
- [x] S02 本地参考库实读：两个授权根 250 条索引；真实路径/文件名/摘录只存 `%LOCALAPPDATA%\TenderBlueprint`，仓库内无真实资料。
- [x] S03 安装契约：wheel 仓外 venv 安装、`doctor --json` 退出 0、`resource_root`/`skill_root` 指向 site-packages、最小 A4 构建 blockers=false；安装/卸载保留用户修改。
- [x] S05 工作包案例：flow-hvac 与 flow-building-renovation 手算/负例通过；S06 flow-hvac A4 13 页/16:9 12 页，变参 b A4 14 页。
- [x] 跨 Harness 实测（2026-12-11，详见 `docs/harness-compatibility.md`）：ZCode 4.0.0-50 完成合成双模式/评分/评审/草稿导出；Claude Code 2.1.341 自动发现并执行 doctor/derive；OpenCode dev-1370 自动发现并执行 doctor/derive/status/validate/reflib，并接续 ZCode 项目重新构建 A4（3 页、blockers=false）；Antigravity 1.5.17 Skill 可见并正确路由；Codex 0.177.0 Skill 可读。
- [ ] 跨 Harness 未完成：Codex 沙箱内 Python 运行时被拒；Antigravity headless 命令权限未授权；Claude 同项目接续遇外部模型 403；Gemini CLI 未安装；原生一键起跑未验证。发布说明不得宣称全平台支持。
- [ ] 真实项目、真实历史标书入仓、专家/人工逐页签认、MPP/DWG、真实 MS Project/P6、PDF/A、OCR 补遗/表格、班次/时区、商业软件与三维扩展：按用户决定冻结，未完成。

未完成上述项前，不宣称正式 Beta、不创建正式 Release/tag。

## 未完成前不得发布的内容

- T07（逐版式视觉金标准）、T08（真实授权工程章节基准）、T10（跨平台 CI）完成前，不得宣称视觉或真实工程验收完成。
- 代码或文档与 `CHANGELOG.md`、`docs/capability-registry.md` 不一致时，先同步文档再发布。
- 本清单所有项未全过，不打正式 tag、不建 GitHub Release。
