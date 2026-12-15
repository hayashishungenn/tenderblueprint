#!/usr/bin/env python3
"""意图薄入口（供已安装 Skill 调用）：只处理参数，核心在包内 tenderblueprint.skill。

子命令：parse（解析一句话）、route（解析+路由）、probe（只读能力探测）。
运行时定位与错误输出见同目录 ``_runtime.py``，定位不到时退出码 2 并
输出结构化 JSON 错误，不假定当前目录为源码仓库。
当前无同名 CLI 子命令注册；需 CLI 暴露时由主代理在 cli.py 落地。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _runtime import configure_stdio_utf8, emit_runtime_error, select_runtime  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    configure_stdio_utf8()
    parser = argparse.ArgumentParser(description="一句话意图解析与路由薄入口")
    sub = parser.add_subparsers(dest="command", required=True)
    p_parse = sub.add_parser("parse", help="解析一句话调用")
    p_parse.add_argument("text")
    p_route = sub.add_parser("route", help="解析并给出入口路由")
    p_route.add_argument("text")
    p_probe = sub.add_parser("probe", help="只读能力探测")
    p_probe.add_argument("--private-library", default=None)
    args = parser.parse_args(argv)

    # S61.2：四入口共用 select_runtime 决策。exec 模式经子进程转发到
    # 选定运行时（其包内 tenderblueprint.skill），禁止在本解释器混包导入；
    # import 模式才在本进程调用。
    selected = select_runtime("tenderblueprint.skill")
    if selected is None:
        emit_runtime_error()
        return 2
    kind, _target, _source = selected
    if kind == "exec":
        # 转发到选定命令的同解释器等价入口不可用时，用 run_tenderblueprint
        # 的意图通道改为子进程直接调用本脚本（同一选定 exec 的解释器环境）。
        # 这里不直接 import 另一套包：以选定 exec 的同级 python 转发。
        import subprocess
        from pathlib import Path as _P

        exec_path = _P(_target)
        # 选定 exec 若为 tenderblueprint 控制台脚本，其解释器即同环境；
        # 用该解释器重跑本入口脚本，参数与标准输出原样透传。
        interpreter = _P(sys.executable)
        # 若选定 exec 与当前解释器可同源（同目录 Scripts），优先用其目录解释器。
        cand_python = exec_path.parent / ("python.exe" if exec_path.suffix.lower() == ".exe" else "python")
        if cand_python.is_file():
            interpreter = cand_python
        script_path = _P(__file__).resolve()
        forward_argv = [str(interpreter), str(script_path), *list(argv if argv is not None else sys.argv[1:])]
        # 避免子进程再次选到 exec 造成递归：子进程置位标记走 import 分支。
        import os as _os

        child_env = dict(_os.environ)
        child_env["TENDERBLUEPRINT_FORCE_IMPORT"] = "1"
        try:
            completed = subprocess.run(forward_argv, check=False, env=child_env)
        except OSError:
            emit_runtime_error()
            return 2
        return completed.returncode
    try:
        from tenderblueprint.skill import parse_intent, probe_capabilities, route_intent
    except Exception:
        emit_runtime_error()
        return 2

    if args.command == "parse":
        print(json.dumps(parse_intent(args.text), ensure_ascii=False, indent=2))
    elif args.command == "route":
        intent = parse_intent(args.text)
        print(json.dumps({"intent": intent, "routing": route_intent(intent)}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(probe_capabilities(args.private_library), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
