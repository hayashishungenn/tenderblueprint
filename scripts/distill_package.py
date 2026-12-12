#!/usr/bin/env python3
"""自足内容包脚本入口（S25a）：构建 / 校验 / 导出 / 导入 / 撤销 / 回退。

本脚本不注册为 CLI 命令（``pyproject.toml`` 的 ``[project.scripts]`` 不变），
仅供维护者与验收手动复现，全部路径校验与原子发布复用
``tenderblueprint.distill.package``。每个子命令都向 stdout 输出机器可读
JSON 报告；退出码：0 成功，1 校验/操作失败（报告中含 ``ok: false`` 与
稳定错误码），2 参数错误（argparse 默认）。

示例（合成工作区）：

    uv run python scripts/distill_package.py build \
      --workspace examples/distill-roof/expected \
      --out .research-cache/s25-demo/lib --version 1.0.0 --kind private
    uv run python scripts/distill_package.py validate \
      --release .research-cache/s25-demo/lib/releases/1.0.0
    uv run python scripts/distill_package.py export \
      --release .research-cache/s25-demo/lib/releases/1.0.0 \
      --out .research-cache/s25-demo/release.zip
    uv run python scripts/distill_package.py import \
      --src .research-cache/s25-demo/release.zip \
      --dest .research-cache/s25-demo/lib2 --expected-kind private
    uv run python scripts/distill_package.py rollback \
      --library .research-cache/s25-demo/lib --target-version 1.0.0
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.distill.package import (  # noqa: E402
    PackageError,
    build_release,
    export_release,
    import_release,
    package_gap_report,
    rebuild_catalog,
    revoke_module,
    rollback_release,
    validate_release,
)


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _fail(exc: PackageError) -> int:
    _print_json({"ok": False, "error": exc.code, "message": str(exc), "details": exc.details})
    print(f"内容包操作失败（{exc.code}）: {exc}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="自足内容包（构建/校验/导出/导入/撤销/回退）")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("build", help="从模块工作区构建发布版到库 releases/<版本>/")
    p.add_argument("--workspace", required=True, help="模块工作区目录（含 modules/<ID>/ 三件套）")
    p.add_argument("--out", required=True, help="私有库根目录（不存在时新建）")
    p.add_argument("--version", required=True, help="发布版本，如 1.0.0")
    p.add_argument("--parent", default=None, help="父版本号（缺省取当前指针版本）")
    p.add_argument("--kind", default="private", choices=["private", "public_synthetic"])
    p.add_argument("--created-at", default=None, help="固定创建时间（ISO8601，复现示例时使用）")

    p = sub.add_parser("validate", help="校验发布版（或库根经当前指针）")
    p.add_argument("--release", required=True, help="发布目录或私有库根")

    p = sub.add_parser("rebuild", help="仅凭包内 meta/body/visual 离线重建目录与检索索引")
    p.add_argument("--release", required=True, help="发布目录或私有库根")
    p.add_argument("--write", action="store_true", help="把重算目录写回 catalog.json 并同步 manifest 哈希")

    p = sub.add_parser("export", help="导出发布版（目录、.zip 或 .tar.gz，按目标后缀）")
    p.add_argument("--release", required=True, help="发布目录或私有库根")
    p.add_argument("--out", required=True, help="导出目标（已存在时拒绝）")
    p.add_argument("--format", default=None, choices=["zip", "tar", "directory"])

    p = sub.add_parser("import", help="导入发布版到目标库（校验通过后原子发布，不移动当前指针）")
    p.add_argument("--src", required=True, help="发布目录或 .zip/.tar.gz 归档")
    p.add_argument("--dest", required=True, help="目标私有库根目录")
    p.add_argument("--expected-kind", default=None, choices=["private", "public_synthetic"])
    p.add_argument("--max-members", type=int, default=None, help="归档成员数上限（缺省用包模块默认）")
    p.add_argument("--max-total-bytes", type=int, default=None, help="归档展开体积上限（字节）")
    p.add_argument("--max-member-bytes", type=int, default=None, help="归档单成员体积上限（字节）")

    p = sub.add_parser("revoke", help="撤销一个模块并登记原因与依赖影响")
    p.add_argument("--release", required=True, help="发布目录或私有库根")
    p.add_argument("--module", required=True, help="被撤销的模块 ID")
    p.add_argument("--reason", required=True, help="撤销原因（必填，登记进撤销清单）")
    p.add_argument("--project", action="append", default=[], help="项目锁定 JSON 路径（可重复）")
    p.add_argument("--revoked-at", default=None, help="固定撤销时间（ISO8601）")

    p = sub.add_parser("rollback", help="回退当前指针到目标版本并应用撤销清单")
    p.add_argument("--library", required=True, help="私有库根或 current.json 路径")
    p.add_argument("--target-version", required=True, help="目标发布版本")
    p.add_argument("--project", action="append", default=[], help="项目锁定 JSON 路径（可重复）")

    p = sub.add_parser("gap", help="报告期望类型包的缺口（不以公开样例填充）")
    p.add_argument("--path", required=True, help="私有库根、current.json 或发布目录")
    p.add_argument("--expected-kind", default="private", choices=["private", "public_synthetic"])

    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            result = build_release(
                Path(args.workspace), Path(args.out), args.version,
                parent=args.parent, package_kind=args.kind, created_at=args.created_at,
            )
            _print_json(result)
            return 0 if result.get("ok") else 1
        if args.command == "validate":
            result = validate_release(Path(args.release))
            _print_json(result)
            return 0 if result["ok"] else 1
        if args.command == "rebuild":
            result = rebuild_catalog(Path(args.release), write=args.write)
            _print_json(result)
            return 0
        if args.command == "export":
            result = export_release(Path(args.release), Path(args.out), archive_format=args.format)
            _print_json(result)
            return 0 if result.get("ok") else 1
        if args.command == "import":
            kwargs = {}
            if args.max_members is not None:
                kwargs["max_members"] = args.max_members
            if args.max_total_bytes is not None:
                kwargs["max_total_bytes"] = args.max_total_bytes
            if args.max_member_bytes is not None:
                kwargs["max_member_bytes"] = args.max_member_bytes
            result = import_release(
                Path(args.src), Path(args.dest), expected_kind=args.expected_kind, **kwargs
            )
            _print_json(result)
            return 0 if result.get("ok") else 1
        if args.command == "revoke":
            result = revoke_module(
                Path(args.release), args.module, args.reason,
                projects=args.project or None, revoked_at=args.revoked_at,
            )
            _print_json(result)
            return 0 if result.get("ok") else 1
        if args.command == "rollback":
            result = rollback_release(
                Path(args.library), args.target_version, projects=args.project or None
            )
            _print_json(result)
            return 0 if result.get("ok") else 1
        if args.command == "gap":
            result = package_gap_report(Path(args.path), args.expected_kind)
            _print_json(result)
            return 0 if result["ok"] else 1
    except PackageError as exc:
        return _fail(exc)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
