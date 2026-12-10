# 技能脚本

本目录只放薄调用器，核心逻辑在已安装的 `tenderblueprint` 运行时包中。

- `run_tenderblueprint.py`：透传参数调用运行时。定位顺序：环境变量 `TENDERBLUEPRINT_BIN`、PATH 上的 `tenderblueprint` 命令、当前 Python 可导入的 `tenderblueprint.cli`；都找不到时退出码 2 并提示安装办法。
- 在任意工程目录调用：`python <已安装Skill目录>/scripts/run_tenderblueprint.py doctor --json`
- 命令清单、依赖、失败状态与产物以 `references/tool-usage.md` 为准；只实现 Python 接口的切片经 `derive` 调用，禁止在这里放空转占位脚本。
