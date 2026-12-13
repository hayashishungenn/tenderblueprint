#!/usr/bin/env python3
"""TenderBlueprint 运行时薄调用器（供已安装 Skill 在任意工程目录调用）。

定位顺序：环境变量 ``TENDERBLUEPRINT_BIN``、PATH 上的 ``tenderblueprint``
命令、当前 Python 可导入的 ``tenderblueprint.cli:main``。
全部定位不到时退出码 2 并打印安装办法，禁止假定当前目录为源码仓库。
参数与退出码原样透传；命令清单见 ``references/tool-usage.md``。
S48 一句话入口走同目录 ``s48_entry.py``（核心在 ``tenderblueprint.skill`` 包，
无同名 CLI 子命令），本调用器不处理 S48 参数。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

GUIDANCE = """未找到 TenderBlueprint 运行时。安装办法（二选一）：
1. 安装 wheel：pip install tenderblueprint（或从项目构建 dist/*.whl 后 pip install 该文件），
   安装完成后 PATH 上会出现 tenderblueprint 命令；
2. 在源码仓库内使用仓库虚拟环境入口运行同一命令。
安装后可用 tenderblueprint doctor --json 验证。"""


def locate_runtime() -> tuple[str, str] | None:
    """返回 ('exec', 可执行文件路径) 或 ('import', 模块名)，定位不到返回 None。"""
    env_bin = os.environ.get("TENDERBLUEPRINT_BIN")
    if env_bin:
        candidate = Path(env_bin).expanduser()
        if candidate.is_file():
            return ("exec", str(candidate))
        found = shutil.which(env_bin)
        if found:
            return ("exec", found)
    found = shutil.which("tenderblueprint")
    if found:
        return ("exec", found)
    try:
        import tenderblueprint.cli  # noqa: F401
    except Exception:
        return None
    return ("import", "tenderblueprint.cli")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    located = locate_runtime()
    if located is None:
        print(GUIDANCE, file=sys.stderr)
        return 2
    kind, target = located
    if kind == "exec":
        completed = subprocess.run([target, *args], check=False)
        return completed.returncode
    from tenderblueprint.cli import main as cli_main

    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
