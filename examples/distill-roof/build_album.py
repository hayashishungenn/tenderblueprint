"""S24 图册试点：用合成招标甲从 7 模块工作区生成 16:9 图册工程。

只处理合成数据：读取已提交的 ``expected/`` 模块工作区（7 模块，含条件
分支与互斥声明），以合成招标甲条件/参数（卷材＋成品保护）经
``distill.album`` 选材、绑定、规划并写出 ``album/`` 工程（``main.typ``、
模板逐字副本、``pages/*.typ``、``assets/*.svg``、报告与 README）。
与文字型样稿（``document/``）共用同一模块正文与绑定结果。

用法（在仓库根执行）::

    uv run --all-extras python examples/distill-roof/build_album.py

可选参数 ``--workspace-dir/--album-dir/--tender a|b`` 改输入/输出与合成
项目（测试使用临时目录，不覆盖本目录已提交产物）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from tenderblueprint.distill.album import (  # noqa: E402
    synthetic_project,
    write_album_from_workspace,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S24 合成图册生成（全合成，不读真实资料）")
    parser.add_argument(
        "--workspace-dir",
        default=str(REPO_ROOT / "examples" / "distill-roof" / "expected"),
        help="S23 模块工作区目录",
    )
    parser.add_argument(
        "--album-dir",
        default=str(REPO_ROOT / "examples" / "distill-roof" / "album"),
        help="图册工程输出目录",
    )
    parser.add_argument("--tender", choices=("a", "b"), default="a", help="合成项目（a=招标甲，b=招标乙）")
    args = parser.parse_args(argv)
    report = write_album_from_workspace(
        args.workspace_dir, synthetic_project(args.tender), args.album_dir
    )
    print(f"图册已生成: {args.album_dir}（合成招标{'甲' if args.tender == 'a' else '乙'}）")
    print(f"选用模块: {', '.join(report['selected'])}")
    print(f"页面: {len(report['pages'])} 页；待核参数: {', '.join(p['key'] for p in report['pending']) or '无'}")
    print(f"缺图诊断: {len(report['missing_figures'])} 项（见 album-report.json 与 README.md）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
