"""S26 compose-sample 生成脚本：request.json + 7 模块工作区 → 双模式工程。

只处理合成数据：读取本目录 ``request.json``（合成项目，不沿用既有案例名
与固定章节），调用 ``tenderblueprint.distill.compose.compose`` 生成
``output/source/document`` 与 ``output/source/visual`` 及
``output/internal/{coverage,pending,gaps}.json``，另写 42 类覆盖报告
``output/internal/catalog-coverage.json``。不编译 PDF（仓外编译见
README.md）；不写绝对路径与时间戳，输出可逐字节复现比对。

用法（在仓库根执行）::

    uv run --all-extras python examples/compose-sample/build_example.py
    uv run --all-extras python examples/compose-sample/build_example.py --out-dir <目录>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from tenderblueprint.distill.catalog_coverage import (  # noqa: E402
    coverage_from_workspace,
    render_coverage_markdown,
)
from tenderblueprint.distill.compose import compose  # noqa: E402


def build_example(out_dir: Path | str, request_path: Path | str | None = None) -> dict:
    """生成示例输出并返回报告（内部 coverage/gaps/pending + 42 类覆盖）。"""
    here = Path(__file__).resolve().parent
    request_file = Path(request_path).expanduser().resolve() if request_path else here / "request.json"
    out = Path(out_dir).expanduser().resolve()
    report = compose(request_file, out)

    request = json.loads(request_file.read_text(encoding="utf-8"))
    workspace_rel = request["source"]["workspace"]
    workspace = (request_file.parent / workspace_rel).resolve()
    coverage42 = coverage_from_workspace(workspace)
    internal = out / "internal"
    internal.mkdir(parents=True, exist_ok=True)
    (internal / "catalog-coverage.json").write_text(
        json.dumps(coverage42, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (out / "catalog-coverage.md").write_text(
        render_coverage_markdown(coverage42), encoding="utf-8", newline="\n"
    )
    return {"compose": report, "catalog42": coverage42, "out_dir": out}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S26 组稿演示生成（全合成，不读真实资料）")
    parser.add_argument(
        "--out-dir",
        default=str(Path(__file__).resolve().parent / "output"),
        help="输出目录（默认 examples/compose-sample/output）",
    )
    parser.add_argument("--request", default=None, help="composition request JSON（默认本目录 request.json）")
    args = parser.parse_args(argv)
    result = build_example(args.out_dir, args.request)
    summary = result["compose"]["summary"]
    print(
        f"组稿完成：要求 {summary['requirements']} 条，已响应 {summary['responded']}，"
        f"部分响应 {summary['partial']}，缺口 {summary['gap']}；"
        f"完整响应={result['compose']['complete']}，强制阻断={result['compose']['blocked']}"
    )
    print(f"选用模块：{', '.join(result['compose']['selected'])}")
    s42 = result["catalog42"]["summary"]
    print(
        f"42 类覆盖：可用单元 {s42['available_units']}/{s42['planned_units']}，"
        f"无样本 {s42['no_sample_units']}（类别任一可用 {s42['categories_with_any_available']}/{s42['category_count']}）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
