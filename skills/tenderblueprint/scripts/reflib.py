#!/usr/bin/env python3
"""TenderBlueprint 本地参考库薄调用脚本（S02）。

独立可运行：不依赖当前工作目录是否为源码仓库。先尝试已安装的
``tenderblueprint`` 包；失败时按脚本相对位置回退到源码树 ``src/``，
也可用环境变量 ``TENDERBLUEPRINT_SRC`` 指定运行时源码目录。

命令：init-config / scan / list / show / select
完整契约见 ``skills/tenderblueprint/references/reference-library.md``。
真实路径与文件名只在操作者本机显式 ``show`` 时输出；list/select 默认脱敏。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _ensure_runtime() -> None:
    try:
        import tenderblueprint.reflib  # noqa: F401

        return
    except ImportError:
        pass
    candidates: list[Path] = []
    env_src = os.environ.get("TENDERBLUEPRINT_SRC")
    if env_src:
        candidates.append(Path(env_src).expanduser())
    here = Path(__file__).resolve()
    # 开发树布局：<repo>/skills/tenderblueprint/scripts/reflib.py -> <repo>/src
    if len(here.parents) > 3:
        candidates.append(here.parents[3] / "src")
    candidates.append(Path.cwd() / "src")
    # uv tool 安装：可执行文件在 PATH，但包在独立工具环境内；从常见位置补充。
    tool_roots: list[Path] = []
    env_tool = os.environ.get("UV_TOOL_DIR")
    if env_tool:
        tool_roots.append(Path(env_tool).expanduser())
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        tool_roots.append(Path(local_app) / "uv" / "tools")
    app_data = os.environ.get("APPDATA")
    if app_data:
        tool_roots.append(Path(app_data) / "uv" / "tools")
    tool_roots.append(Path.home() / ".local" / "share" / "uv" / "tools")
    for root in tool_roots:
        for site in list(root.glob("tenderblueprint/Lib/site-packages")) + list(
            root.glob("tenderblueprint/lib/python*/site-packages")
        ):
            candidates.append(site)
    for cand in candidates:
        if (cand / "tenderblueprint" / "reflib").is_dir():
            sys.path.insert(0, str(cand))
            try:
                import tenderblueprint.reflib  # noqa: F401

                return
            except ImportError:
                continue
    print(
        json.dumps(
            {
                "error": "runtime_not_found",
                "message": (
                    "未找到 tenderblueprint 运行时：请安装本项目（pip/wheel）"
                    "或设置 TENDERBLUEPRINT_SRC 指向含 tenderblueprint/reflib 的 src 目录"
                ),
            },
            ensure_ascii=False,
        ),
        file=sys.stderr,
    )
    raise SystemExit(3)


_ensure_runtime()

from tenderblueprint.reflib import (  # noqa: E402
    ReflibError,
    example_config,
    get_sample,
    index_path_for,
    list_samples,
    load_config,
    load_index,
    save_config,
    scan_library,
    select_samples,
)


def _emit(data: object, as_json: bool, human_lines: list[str] | None = None) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif human_lines is not None:
        for line in human_lines:
            print(line)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _load(config_arg: str | None):
    return load_config(Path(config_arg) if config_arg else None)


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台/CI 默认代码页可能不是 UTF-8，中文 JSON 会 UnicodeEncodeError。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(prog="reflib", description="TenderBlueprint 本地参考库（只读扫描/脱敏检索）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-config", help="生成无真实路径的私有配置模板")
    p_init.add_argument("--config", default=None, help="配置文件路径（默认本机私有目录）")
    p_init.add_argument("--force", action="store_true", help="覆盖已有配置")

    p_scan = sub.add_parser("scan", help="只读扫描参考根并更新私有增量索引")
    p_scan.add_argument("--config", default=None)
    p_scan.add_argument("--full", action="store_true", help="强制全量重哈希（忽略增量复用）")
    p_scan.add_argument("--json", action="store_true")

    p_list = sub.add_parser("list", help="脱敏列出索引样本（不含路径/文件名）")
    p_list.add_argument("--config", default=None)
    p_list.add_argument("--root", default=None)
    p_list.add_argument("--type", dest="file_type", default=None)
    p_list.add_argument("--status", dest="readable_status", default=None)
    p_list.add_argument("--json", action="store_true")

    p_show = sub.add_parser("show", help="本机显式显示单个样本完整条目（含路径，仅供本机精读定位）")
    p_show.add_argument("sample_id")
    p_show.add_argument("--config", default=None)
    p_show.add_argument("--json", action="store_true")

    p_sel = sub.add_parser("select", help="按关键词挑选相关可读历史样本（脱敏）")
    p_sel.add_argument("query", nargs="?", default=None)
    p_sel.add_argument("--config", default=None)
    p_sel.add_argument("--discipline", default=None)
    p_sel.add_argument("--chapter", default=None)
    p_sel.add_argument("--type", dest="file_type", default=None)
    p_sel.add_argument("--bid-mode", dest="bid_mode", default=None)
    p_sel.add_argument("--category", default=None)
    p_sel.add_argument("--limit", type=int, default=5)
    p_sel.add_argument("--show-paths", action="store_true", help="同时输出相对路径（仅本机使用）")
    p_sel.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "init-config":
            from tenderblueprint.reflib import default_config_path

            target = Path(args.config).expanduser() if args.config else default_config_path()
            if target.is_file() and not args.force:
                print(json.dumps({"error": "config_exists", "message": f"配置已存在，未覆盖: {target}（加 --force 覆盖）"}, ensure_ascii=False), file=sys.stderr)
                return 2
            saved = save_config(example_config(), target)
            _emit({"config": str(saved), "note": "模板含占位路径，请按本机实际授权根修改后使用；索引默认写入配置同级 index/ 目录"}, True)
            return 0

        if args.command == "scan":
            cfg, cfg_path = load_config(Path(args.config) if args.config else None)
            summary = scan_library(cfg, cfg_path, full=args.full)
            human = [
                f"扫描完成: files={summary['totals'].get('files')} "
                f"added={summary['totals'].get('added')} updated={summary['totals'].get('updated')} "
                f"unchanged={summary['totals'].get('unchanged')} removed={summary['totals'].get('removed')}",
                f"按类型: {summary['totals'].get('by_type')}",
                f"按可读状态: {summary['totals'].get('by_readable_status')}",
            ]
            _emit(summary, args.json, human)
            return 0

        # list / show / select 共用索引读取
        cfg, cfg_path = _load(args.config)
        index = load_index(index_path_for(cfg, cfg_path))

        if args.command == "list":
            items = list_samples(index, root_id=args.root, file_type=args.file_type, readable_status=args.readable_status)
            human = [
                f"{i['sample_id']} type={i['file_type']} ext={i['ext']} status={i['readable_status']} "
                f"pages={i['page_count']} slides={i['slide_count']} category={i['category_hint']} discipline={i['discipline']}"
                for i in items
            ]
            _emit(items, args.json, human)
            return 0

        if args.command == "show":
            entry = get_sample(index, args.sample_id)
            _emit(entry, args.json)
            return 0

        if args.command == "select":
            hits = select_samples(
                index,
                query=args.query,
                discipline=args.discipline,
                chapter=args.chapter,
                file_type=args.file_type,
                bid_mode=args.bid_mode,
                category=args.category,
                limit=args.limit,
            )
            if args.show_paths:
                by_id = {e.get("sample_id"): e for e in index.get("entries", [])}
                for h in hits:
                    src = by_id.get(h["sample_id"], {})
                    h["rel_path"] = src.get("rel_path")
                    h["path_abs"] = src.get("path_abs")
            human = [
                f"{h['sample_id']} score={h['score']} type={h['file_type']} pages={h['page_count']} "
                f"category={h['category_hint']} discipline={h['discipline']} reasons={','.join(h['reasons'])}"
                + (f" rel_path={h['rel_path']}" if args.show_paths and h.get("rel_path") else "")
                for h in hits
            ]
            _emit(hits, args.json, human)
            return 0

        parser.error(f"未知命令: {args.command}")
        return 2
    except ReflibError as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
