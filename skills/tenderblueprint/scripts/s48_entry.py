#!/usr/bin/env python3
"""S48 薄入口（供已安装 Skill 调用）：只处理参数，核心在 tenderblueprint.skill 包。

子命令：parse（解析一句话）、route（解析+路由）、probe（只读能力探测）。
运行时定位不到时退出码 2 并打印安装办法，不假定当前目录为源码仓库。
当前无同名 CLI 子命令注册；需 CLI 暴露时由主代理在 cli.py 落地。
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S48 一句话调用薄入口")
    sub = parser.add_subparsers(dest="command", required=True)
    p_parse = sub.add_parser("parse", help="解析一句话调用")
    p_parse.add_argument("text")
    p_route = sub.add_parser("route", help="解析并给出入口路由")
    p_route.add_argument("text")
    p_probe = sub.add_parser("probe", help="只读能力探测")
    p_probe.add_argument("--private-library", default=None)
    args = parser.parse_args(argv)

    try:
        from tenderblueprint.skill import parse_intent, probe_capabilities, route_intent
    except Exception:
        print(
            "未找到 TenderBlueprint 运行时（tenderblueprint.skill）。请先安装 wheel，"
            "或用 Skill 目录的 scripts/run_tenderblueprint.py 定位运行时后重试。",
            file=sys.stderr,
        )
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
