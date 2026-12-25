"""S42 五组历史草稿重放（只读私有工作区，输出摘要报告）。

用法：``uv run python scripts/s42_replay.py <私有工作区根> --json-out <报告>``。
脚本不写入私有目录以外的内容；报告中只记录分组、计数和断言结果，
不记录私有标题、正文、路径或来源。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tenderblueprint.distill.compose import load_coverage_report, plan_composition
from tenderblueprint.distill.private_modules import build_modules

GROUPS = ("civil", "mep", "decor", "manage", "other")


def _old_pending_keys(group_dir: Path) -> set[str]:
    path = group_dir / "A4 文字版" / "internal" / "pending.json"
    if not path.is_file():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(item.get("key")) for item in data.get("parameters") or []}


def replay(root: Path) -> dict:
    results: list[dict] = []
    total_old_pending = 0
    total_new_pending = 0
    total_titles = 0
    failures: list[str] = []
    for group in GROUPS:
        group_dir = root / f"S40-{group}"
        cards = root / "s40" / f"{group}.json"
        modules, texts, _refs = build_modules(cards, root / "施工素材.sqlite")
        request = json.loads(
            (group_dir / "模拟要求.json").read_text(encoding="utf-8")
        )
        request["draft_workspace"] = True
        plan = plan_composition(request, modules, texts)
        old_coverage = load_coverage_report(
            group_dir / "A4 文字版" / "internal" / "coverage.json"
        )
        old_pending = int(old_coverage.get("summary", {}).get("pending_parameters", 0))
        new_pending = int(plan["summary"]["pending_parameters"])
        old_req_ids = {
            str(item.get("req_id"))
            for item in old_coverage.get("requirements") or []
            if item.get("req_id")
        }
        new_req_ids = {item["req_id"] for item in plan["requirements"]}
        pending_keys_old = _old_pending_keys(group_dir)
        pending_keys_new = {str(item.get("key")) for item in plan["pending"]}
        selected = list(plan["selected"])
        bound = plan["bound_blocks"]
        nonempty_titles = [
            mid
            for mid in selected
            if any(str(text).strip() for text in (texts.get(mid) or {}).values())
        ]
        checks = {
            "draft_only": plan["draft"]["draft_only"] is True,
            "content_ready_false": plan["layers"]["content_ready"] is False,
            "release_ready_false": plan["layers"]["release_ready"] is False,
            "old_requirements_traceable": old_req_ids <= new_req_ids,
            "old_pending_count_same": old_pending == new_pending,
            "old_pending_keys_traceable": pending_keys_old <= pending_keys_new,
            "all_selected_have_body": len(nonempty_titles) == len(selected),
            "needs_migration": old_coverage.get("needs_migration") is True,
        }
        for name, ok in checks.items():
            if not ok:
                failures.append(f"{group}:{name}")
        total_old_pending += old_pending
        total_new_pending += new_pending
        total_titles += len(selected)
        results.append(
            {
                "group": group,
                "modules": len(modules),
                "selected": len(selected),
                "requirements": len(plan["requirements"]),
                "old_pending": old_pending,
                "new_pending": new_pending,
                "gaps": len(plan["gaps"]),
                "conflicts": len(plan["conflicts"]),
                "checks": checks,
            }
        )
    return {
        "format": "tenderblueprint-s42-replay",
        "format_version": "1.0",
        "groups": results,
        "totals": {
            "groups": len(results),
            "modules": sum(item["modules"] for item in results),
            "selected": total_titles,
            "old_pending": total_old_pending,
            "new_pending": total_new_pending,
        },
        "failures": failures,
        "passed": not failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = replay(args.root.expanduser().resolve())
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text, encoding="utf-8", newline="\n")
    sys.stdout.write(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
