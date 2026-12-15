# 技能脚本

本目录只放薄调用器，核心逻辑在已安装的 `tenderblueprint` 运行时包中。共用定位逻辑在 `_runtime.py`，三个入口脚本均复用它。

- `_runtime.py`：统一运行时定位与 UTF-8 输出配置。定位顺序为环境变量 `TENDERBLUEPRINT_BIN`、PATH 上的 `tenderblueprint` 命令、当前 Python 已安装包、`uv/tools/tenderblueprint/.../site-packages`、`TENDERBLUEPRINT_SRC`。严禁探测当前工作目录下的源码树，避免不可信投标目录劫持代码执行。运行时缺失时统一输出结构化 JSON 错误（`runtime_not_found`，含安装指引）并以退出码 2 结束。
- `run_tenderblueprint.py`：透传全部参数调用运行时 CLI（以 `tenderblueprint` 命令为准）。启动可执行文件失败（`OSError`）时输出清晰错误与退出码 2，不静默失败。
- `intent_entry.py`：一句话意图解析与路由主入口，子命令 `parse` / `route` / `probe`，核心在包内 `tenderblueprint.skill`（无同名 CLI 子命令，禁止虚构以 `skill` 为名的子命令）。
- `s48_entry.py`：兼容转发薄入口，仅转发到 `intent_entry.main()`，保留以避免破坏既有脚本与测试引用。
- `reflib.py`：本地参考库独立入口（子命令 `init-config` / `scan` / `list` / `show` / `select`），运行时定位延迟到 `main()` 内、UTF-8 配置之后执行。

在任意工程目录调用：

```bash
python <已安装Skill目录>/scripts/run_tenderblueprint.py doctor --json
python <已安装Skill目录>/scripts/intent_entry.py parse "按招标文件做江苏住宅项目技术标"
python <已安装Skill目录>/scripts/reflib.py list --json
```

命令清单、依赖、失败状态与产物以 `references/core/tool-usage.md` 为准；只实现 Python 接口的切片经 `derive` 调用，禁止在这里放空转占位脚本。参考库配置、索引位置、字段与隐私边界见 `references/authoring/reference-library.md`，核心逻辑在运行时包的 `tenderblueprint.reflib` 模块，本脚本不复制实现。
