#!/usr/bin/env python3
"""S48 交接演练薄脚本：只处理参数，核心逻辑在 tenderblueprint.skill.drills。

用法：
  uv run python scripts/s48_handover_drill.py --work-dir <目录> [--skip-fresh-install] [--out <报告.json>]

退出码：0 全部演练通过；2 存在 blocked（环境限制，如 wheel 构建/安装失败）；
1 存在 failed。完整结果写入 --out（默认 <work-dir>/s48-drill-report.json）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.skill.drills import run_all_drills  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S48 六类交接演练（合成数据）")
    parser.add_argument("--work-dir", required=True, help="演练输出工作目录（仓外临时目录）")
    parser.add_argument("--skip-fresh-install", action="store_true", help="跳过全新安装演练（结果记 skipped）")
    parser.add_argument("--out", default=None, help="完整报告 JSON 路径")
    args = parser.parse_args(argv)

    workdir = Path(args.work_dir)
    result = run_all_drills(workdir, include_fresh_install=not args.skip_fresh_install)
    out_path = Path(args.out) if args.out else workdir / "s48-drill-report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, drill in result["drills"].items():
        print(f"{name}: {drill.get('status')}" + (f" ({drill.get('reason')})" if drill.get("reason") else ""))
    print(f"overall: {result['status']}")
    print(f"report: {out_path}")
    return {"passed": 0, "blocked": 2}.get(str(result["status"]), 1)


if __name__ == "__main__":
    raise SystemExit(main())
