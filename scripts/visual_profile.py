"""S99 一次性扫描入口：全量枚举本机模板根下的 PPTX，输出脱敏台账。

用法（Windows pwsh7）：
  $env:TB_VISUAL_TEMPLATE_ROOT = "<本机模板根路径>"
  uv run python scripts/visual_profile.py --output D:/tenderblueprint/out/visual-s99-s102/S99

约束：
- 输入根只从进程环境变量 TB_VISUAL_TEMPLATE_ROOT 读取；缺失即报错退出，
  不猜测路径、不写死任何盘符或目录名字面量。
- 逐文件流式统计；总结输出只含匿名 ID 与几何/色值/字体名统计，
  不打印源文件名、路径、正文或图片。
- 跳过重解析点（junction/symlink）与云端占位文件（offline 标记）。
- 输出目录必须位于仓库外或显式 --output 指定；profile.json 仅匿名几何。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# 允许以源码布局直接运行（与 pyproject pythonpath=src 一致）。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tenderblueprint.ingest.pptx_style import (  # noqa: E402
    build_profile_candidate,
    fingerprint_geometry,
    summarize_pptx,
)
from tenderblueprint.ingest.visual_profile import make_contract_profile, normalize_profile  # noqa: E402

ENV_ROOT = "TB_VISUAL_TEMPLATE_ROOT"


def _is_reparse_point(p: Path) -> bool:
    try:
        return bool(p.is_symlink()) or (getattr(p, "is_junction", lambda: False)())
    except OSError:
        return True


def _is_offline_placeholder(p: Path) -> bool:
    """云占位粗筛：Windows offline 标记（FILE_ATTRIBUTE_OFFLINE=0x1000）。"""
    try:
        attrs = p.stat().st_file_attributes  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        return False
    return bool(attrs & 0x1000)


def enumerate_pptx(root: Path) -> tuple[list[Path], int, int]:
    """递归枚举 .pptx；返回 (文件, 跳过重解析点数, 跳过占位数)。"""
    files: list[Path] = []
    skipped_reparse = 0
    skipped_offline = 0
    stack = [root]
    visited_dirs: set[Path] = set()
    while stack:
        current = stack.pop()
        if current in visited_dirs:
            continue
        visited_dirs.add(current)
        if _is_reparse_point(current):
            skipped_reparse += 1
            continue
        if not current.is_dir():
            continue
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            if _is_reparse_point(child):
                skipped_reparse += 1
                continue
            if child.is_dir():
                stack.append(child)
            elif child.suffix.lower() == ".pptx" and not child.name.startswith("~$"):
                if _is_offline_placeholder(child):
                    skipped_offline += 1
                    continue
                files.append(child)
    files.sort(key=lambda p: str(p))
    return files, skipped_reparse, skipped_offline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S99 PPTX 模板脱敏几何统计（不输出文件名/路径/正文）")
    parser.add_argument("--output", required=True, help="输出目录（台账与 profile.json 落点）")
    parser.add_argument("--root", default=None, help="模板根；缺省读环境变量 TB_VISUAL_TEMPLATE_ROOT")
    args = parser.parse_args(argv)

    root_text = args.root or os.environ.get(ENV_ROOT, "")
    if not root_text.strip():
        print(f"缺少输入根：请设置进程环境变量 {ENV_ROOT}", file=sys.stderr)
        return 2
    root = Path(root_text)
    if not root.is_dir():
        print("输入根不可用（不存在或不可读）", file=sys.stderr)
        return 2

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    files, skipped_reparse, skipped_offline = enumerate_pptx(root)
    summaries: list[dict] = []
    unparseable: list[dict] = []
    for index, fpath in enumerate(files, 1):
        anon = f"anon-{index:04d}"
        summary = summarize_pptx(fpath, anonymous_id=anon)
        summary["geometry_fingerprint"] = fingerprint_geometry(summary)
        summaries.append(summary)
        if summary.get("status") != "ok":
            unparseable.append({
                "anonymous_id": anon,
                "error_class": summary.get("error_class") or summary.get("error") or "unparseable",
            })

    ok_summaries = [s for s in summaries if s.get("status") == "ok"]
    canvas_dist: dict[str, int] = {}
    for s in ok_summaries:
        canvas_dist[str(s.get("aspect") or "unknown")] = canvas_dist.get(str(s.get("aspect") or "unknown"), 0) + 1
    total_slides = sum(int(s.get("slide_count") or 0) for s in ok_summaries)

    # 同源重复键：同指纹多文件组（几何指纹，不合并匿名 ID）。
    fp_groups: dict[str, list[str]] = {}
    for s in summaries:
        fp_groups.setdefault(str(s.get("geometry_fingerprint") or ""), []).append(str(s.get("anonymous_id")))
    duplicate_groups = [sorted(v) for v in fp_groups.values() if len(v) > 1]

    ledger = {
        "profile": "s99-anonymous-ledger-v1",
        "generated_from": "local-template-scan",
        "file_count": len(files),
        "parsed_count": len(ok_summaries),
        "unparseable_count": len(unparseable),
        "total_slides_parsed": total_slides,
        "canvas_distribution": canvas_dist,
        "skipped_reparse_points": skipped_reparse,
        "skipped_offline_placeholders": skipped_offline,
        "duplicate_geometry_groups": duplicate_groups,
        "unparseable": unparseable,
        "files": [
            {
                "anonymous_id": s.get("anonymous_id"),
                "status": s.get("status"),
                "aspect": s.get("aspect"),
                "canvas_pt": s.get("canvas_pt"),
                "slide_count": s.get("slide_count"),
                "masters_total": s.get("masters_total"),
                "masters_used": s.get("masters_used"),
                "layouts_used": s.get("layouts_used"),
                "theme_colors": s.get("theme_colors"),
                "theme_notes": s.get("theme_notes"),
                "font_detail": s.get("font_detail"),
                "geometry": s.get("geometry"),
                "geometry_fingerprint": s.get("geometry_fingerprint"),
            }
            for s in summaries
        ],
    }
    (out / "ledger.json").write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    if ok_summaries:
        profile = build_profile_candidate(ok_summaries)
    else:
        profile = normalize_profile(make_contract_profile())
    (out / "profile.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"扫描完成: 文件 {len(files)} 解析 {len(ok_summaries)} 无法解析 {len(unparseable)} 已解析页 {total_slides}")
    print(f"台账: {out / 'ledger.json'}")
    print(f"样式: {out / 'profile.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
