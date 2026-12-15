#!/usr/bin/env python3
"""TenderBlueprint 运行时薄调用器（供已安装 Skill 在任意工程目录调用）。

定位顺序与错误输出见同目录 ``_runtime.py``：``TENDERBLUEPRINT_BIN``
-> PATH 上的 ``tenderblueprint`` -> 当前 Python 已安装包
-> ``uv/tools/tenderblueprint/.../site-packages`` -> ``TENDERBLUEPRINT_SRC``。
全部定位不到时退出码 2 并输出结构化 JSON 错误，禁止假定当前目录为
源码仓库。
参数与退出码原样透传；命令清单见 ``references/core/tool-usage.md``。
S48 一句话入口走同目录 ``s48_entry.py``（核心在 ``tenderblueprint.skill`` 包，
无同名 CLI 子命令），本调用器不处理 S48 参数。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _runtime import INSTALL_GUIDANCE, configure_stdio_utf8, emit_runtime_error, resolve_runtime  # noqa: E402

GUIDANCE = INSTALL_GUIDANCE


def locate_runtime() -> tuple[str, str] | None:
    """返回 ('exec', 可执行文件路径) 或 ('import', 模块名)，定位不到返回 None。"""
    return resolve_runtime()


def main(argv: list[str] | None = None) -> int:
    configure_stdio_utf8()
    args = list(sys.argv[1:] if argv is None else argv)
    located = locate_runtime()
    if located is None:
        emit_runtime_error()
        return 2
    kind, target = located
    if kind == "exec":
        try:
            completed = subprocess.run([target, *args], check=False)
        except OSError as exc:
            print(f"无法启动 TenderBlueprint 运行时: {target}: {exc}", file=sys.stderr)
            print(INSTALL_GUIDANCE, file=sys.stderr)
            return 2
        return completed.returncode
    from tenderblueprint.cli import main as cli_main

    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
