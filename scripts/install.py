#!/usr/bin/env python3
"""TenderBlueprint Skill 安装/卸载。

- 默认 dry-run，只打印将写入的文件
- 不覆盖已有文件，除非显式 --force
- 写安装清单，卸载只删除清单内文件
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "tenderblueprint"
MANIFEST = ".tenderblueprint-install.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect() -> list[Path]:
    if not (SKILL_DIR / "SKILL.md").is_file():
        raise SystemExit("skills/tenderblueprint/SKILL.md 不存在")
    return sorted(p.relative_to(SKILL_DIR) for p in SKILL_DIR.rglob("*") if p.is_file())


def install(target: Path, dry_run: bool, force: bool) -> int:
    target = target.expanduser().resolve()
    if target == ROOT or ROOT in target.parents and target != ROOT:
        pass
    files = collect()
    conflicts = [str(rel) for rel in files if (target / rel).exists()]
    if conflicts and not force:
        print("目标已存在以下文件，拒绝覆盖：", file=sys.stderr)
        for rel in conflicts:
            print(f"  - {rel}", file=sys.stderr)
        return 2
    plan = {
        "action": "install",
        "dry_run": dry_run,
        "source": str(SKILL_DIR),
        "target": str(target),
        "files": [str(p).replace("\\", "/") for p in files],
        "conflicts": conflicts,
    }
    if dry_run:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    target.mkdir(parents=True, exist_ok=True)
    for rel in files:
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SKILL_DIR / rel, dst)
    manifest = {
        "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": str(SKILL_DIR),
        "target": str(target),
        "files": [
            {"path": str(rel).replace("\\", "/"), "sha256": sha256(target / rel)}
            for rel in files
        ],
    }
    (target / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"action": "installed", "target": str(target), "count": len(files)}, ensure_ascii=False, indent=2))
    return 0


def uninstall(target: Path, dry_run: bool) -> int:
    target = target.expanduser().resolve()
    manifest_path = target / MANIFEST
    if not manifest_path.is_file():
        print(f"未找到安装清单: {manifest_path}", file=sys.stderr)
        return 1
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"安装清单解析失败: {exc}", file=sys.stderr)
        return 1
    files = [item["path"] for item in manifest.get("files", []) if item.get("path")]
    plan = {"action": "uninstall", "dry_run": dry_run, "target": str(target), "files": files}
    if dry_run:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    removed = 0
    for rel in files:
        path = (target / rel).resolve()
        try:
            path.relative_to(target)
        except ValueError:
            continue
        if path.is_file():
            path.unlink()
            removed += 1
    manifest_path.unlink()
    for directory in sorted({(target / f).parent for f in files}, reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    print(json.dumps({"action": "uninstalled", "target": str(target), "removed": removed}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "uninstall"):
        p = sub.add_parser(name)
        p.add_argument("--target", required=True, help="目标目录")
        p.add_argument("--dry-run", action="store_true", help="只打印计划")
        if name == "install":
            p.add_argument("--force", action="store_true", help="允许覆盖已有文件")
    args = parser.parse_args()
    if args.command == "install":
        return install(Path(args.target), args.dry_run, args.force)
    return uninstall(Path(args.target), args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
