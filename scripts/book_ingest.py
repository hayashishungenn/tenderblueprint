"""书籍清册脚本入口（S28，不注册 CLI）。

子命令：
- ``inventory``：按私有配置四根清册（筛查/哈希/逐页扫描/路由），
  全量私有清册写私有工作区，stdout 只输出脱敏聚合 JSON；
- ``routing``：用当前关键词表重算私有清册的页路由并落盘；
- ``sample``：生成每根 12 页确定性抽样清单。

默认私有工作区：配置文件同级 ``book-workspace/s28/``（即
``%LOCALAPPDATA%\\TenderBlueprint\\book-workspace\\s28\\``）。
输出目录若落在仓库内默认拒绝（``--allow-repo-out`` 才放行），
避免把真实路径/逐页文本写进仓库。断点复用：``inventory`` 默认读取
同目录上一份 ``inventory.json``，同路径同 size/mtime 或同哈希的
文件复用页记录，只重算变化文件；``--full`` 强制全量。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

# 允许以源码布局直接运行：scripts/ 的父级即仓库根，src 加入路径
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.distill.books import (  # noqa: E402
    BookRoutingError,
    build_inventory,
    build_sample,
    diff_inventories,
    public_inventory_summary,
    reconcile_expected,
    route_pages,
    validate_inventory_totals,
)
from tenderblueprint.reflib.config import ReflibError, load_config  # noqa: E402


def _default_config_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "TenderBlueprint" / "reference-library-books.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "TenderBlueprint" / "reference-library-books.json"


def _default_out_dir(config_path: Path) -> Path:
    return config_path.resolve().parent / "book-workspace" / "s28"


def _atomic_write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    tmp.replace(path)


def _load_json_file(path: Path, *, missing_ok: bool = False) -> dict | None:
    if not path.is_file():
        if missing_ok:
            return None
        raise BookRoutingError(
            "book_source_missing",
            f"私有文件不存在: {path}；请先运行 inventory 子命令生成清册",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise BookRoutingError(
            "book_inventory_invalid", f"私有清册不可读: {path}（{type(exc).__name__}）"
        ) from exc
    if not isinstance(data, dict):
        raise BookRoutingError("book_inventory_invalid", f"私有清册顶层必须是 JSON 对象: {path}")
    return data


def _check_out_dir(out_dir: Path, allow_repo_out: bool) -> None:
    if allow_repo_out:
        return
    resolved = out_dir.resolve()
    try:
        resolved.relative_to(_REPO_ROOT.resolve())
    except ValueError:
        return
    raise BookRoutingError(
        "book_inventory_invalid",
        "输出目录位于仓库内，拒绝写入私有清册（真实路径/逐页文本不得入仓）；"
        "请改到私有工作区，或确认后加 --allow-repo-out",
    )


def _cmd_inventory(args: argparse.Namespace) -> dict:
    config_path = Path(args.config).expanduser() if args.config else _default_config_path()
    out_dir = Path(args.out).expanduser() if args.out else _default_out_dir(config_path)
    _check_out_dir(out_dir, args.allow_repo_out)
    cfg, _resolved = load_config(config_path)

    previous: dict | None = None
    previous_path: Path | None = None
    if args.previous:
        previous_path = Path(args.previous).expanduser()
    elif not args.full:
        candidate = out_dir / "inventory.json"
        if candidate.is_file():
            previous_path = candidate
    if previous_path is not None:
        previous = _load_json_file(previous_path, missing_ok=not args.previous)

    inventory = build_inventory(cfg, previous=previous, reuse_unchanged=not args.full)
    _atomic_write_json(out_dir / "inventory.json", inventory)

    summary = public_inventory_summary(inventory)
    if previous is not None:
        diff = diff_inventories(previous, inventory)
        summary["diff_summary"] = {
            "added_files": diff["added"]["count"],
            "removed_files": diff["removed"]["count"],
            "modified_files": diff["modified"]["count"],
            "renamed_files": diff["renamed"]["count"],
            "unchanged_files": diff["unchanged"],
            "exact_duplicate_groups": diff["exact_duplicate_groups"],
            "exact_duplicate_files": diff["exact_duplicate_files"],
            "version_candidate_groups": diff["version_candidate_groups"],
            "version_candidate_files": diff["version_candidate_files"],
            "by_category": diff["current_categories"],
        }
    if args.expected_files is not None or args.expected_pages is not None:
        summary["k01_reconciliation"] = reconcile_expected(
            {"totals": summary["totals"]},
            args.expected_files,
            args.expected_pages,
        )
    return summary


def _load_inventory_for_routing(args: argparse.Namespace, out_dir: Path) -> dict:
    if args.inventory:
        path = Path(args.inventory).expanduser()
    else:
        path = out_dir / "inventory.json"
    inventory = _load_json_file(path)
    validate_inventory_totals(inventory)
    return inventory


def _cmd_routing(args: argparse.Namespace) -> dict:
    config_path = Path(args.config).expanduser() if args.config else _default_config_path()
    out_dir = Path(args.out).expanduser() if args.out else _default_out_dir(config_path)
    _check_out_dir(out_dir, args.allow_repo_out)
    inventory = _load_inventory_for_routing(args, out_dir)

    pages_by_source: dict[str, list[dict]] = defaultdict(list)
    for page in inventory.get("pages") or []:
        pages_by_source[str(page.get("source_id") or "")].append(page)
    book_by_source = {
        str(b.get("source_id")): b for b in inventory.get("books") or [] if b.get("source_id")
    }
    for source_id, book_pages in pages_by_source.items():
        route_pages(book_pages, (book_by_source.get(source_id) or {}).get("toc_entries") or [])

    _atomic_write_json(out_dir / "inventory.json", inventory)
    projection = {
        "version": inventory.get("version"),
        "contract_version": inventory.get("contract_version"),
        "pages": [
            {
                "page_id": p.get("page_id"),
                "source_id": p.get("source_id"),
                "root_id": p.get("root_id"),
                "page_no": p.get("page_no"),
                "routing": p.get("routing"),
            }
            for p in inventory.get("pages") or []
        ],
        "summary": public_inventory_summary(inventory)["routing"],
    }
    _atomic_write_json(out_dir / "routing.json", projection)
    return projection["summary"]


def _cmd_sample(args: argparse.Namespace) -> dict:
    config_path = Path(args.config).expanduser() if args.config else _default_config_path()
    out_dir = Path(args.out).expanduser() if args.out else _default_out_dir(config_path)
    _check_out_dir(out_dir, args.allow_repo_out)
    inventory = _load_inventory_for_routing(args, out_dir)
    sample = build_sample(inventory, per_root_target=args.per_root)
    _atomic_write_json(out_dir / "sample.json", sample)
    return sample


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="book_ingest",
        description="书籍清册/路由/抽样（S28，私有工作区，不注册 CLI）",
    )
    parser.add_argument("--config", default=None, help="私有书籍配置路径（默认本机 TenderBlueprint 目录）")
    parser.add_argument("--out", default=None, help="私有工作区目录（默认配置同级 book-workspace/s28）")
    parser.add_argument("--allow-repo-out", action="store_true", help="允许输出到仓库内目录（默认拒绝）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="四根清册全量/增量扫描")
    p_inv.add_argument("--previous", default=None, help="上一份私有 inventory.json（默认同输出目录）")
    p_inv.add_argument("--full", action="store_true", help="强制全量重扫，忽略上一份清册复用")
    p_inv.add_argument("--expected-files", type=int, default=None, help="K01 基线文件数（仅对账，不硬编码）")
    p_inv.add_argument("--expected-pages", type=int, default=None, help="K01 基线页数（仅对账，不硬编码）")
    p_inv.set_defaults(func=_cmd_inventory)

    p_route = sub.add_parser("routing", help="按当前关键词表重算页路由")
    p_route.add_argument("--inventory", default=None, help="私有 inventory.json 路径（默认输出目录内）")
    p_route.set_defaults(func=_cmd_routing)

    p_sample = sub.add_parser("sample", help="生成确定性抽样清单")
    p_sample.add_argument("--inventory", default=None, help="私有 inventory.json 路径（默认输出目录内）")
    p_sample.add_argument("--per-root", type=int, default=12, help="每根目标页数（默认 12）")
    p_sample.set_defaults(func=_cmd_sample)
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    # S29 OCR 子命令由同目录 book_ocr_ingest.py 承接（整合分支合并时拆分，
    # 保持 S28 清册与 S29 OCR 各自独立维护；对外入口仍是本脚本）。
    if args_list and args_list[0] in {"ocr-page", "ocr-sample", "status", "resume"}:
        import book_ocr_ingest  # scripts/ 在同目录，脚本方式运行时可直接导入

        return book_ocr_ingest.main(args_list)
    args = build_parser().parse_args(args_list)
    try:
        result = args.func(args)
    except (BookRoutingError, ReflibError) as exc:
        code = getattr(exc, "code", "book_inventory_invalid")
        print(json.dumps({"error_code": code, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    # JSON 管道固定 UTF-8，避免 Windows 重定向时退回系统代码页。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
