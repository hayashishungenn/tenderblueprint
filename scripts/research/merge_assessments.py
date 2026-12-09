#!/usr/bin/env python3
"""合并人工/AI 核查结果到 assessments.json，并刷新 inventory JSON/Markdown。

只读取 assessments-part*.json，不访问网络。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "docs" / "research"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parts = sorted(RESEARCH.glob("assessments-part*.json"))
    if not parts:
        raise SystemExit("未找到 assessments-part*.json")
    merged: dict[str, dict] = {}
    for part in parts:
        data = json.loads(part.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise SystemExit(f"{part} 顶层必须是对象")
        for repo, assessment in data.items():
            if repo in merged:
                print(f"警告: {repo} 在后批次中重复，以后者为准")
            merged[repo] = assessment
    (RESEARCH / "assessments.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"assessments: {len(merged)} 条 -> {RESEARCH / 'assessments.json'}")

    inventory_path = RESEARCH / "upstream-inventory.json"
    if not inventory_path.exists():
        print("inventory 不存在，跳过刷新")
        return 0
    inv = json.loads(inventory_path.read_text(encoding="utf-8"))
    for rec in inv.get("records", []):
        rec.update(merged.get(rec["name"], {}))
        if "adoption" not in rec:
            rec["adoption"] = "待核查"
    for rec in inv.get("external", []):
        rec.update(merged.get(rec["name"], {}))
    inv["assessments_merged_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    inventory_path.write_text(
        json.dumps(inv, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    sys.path.insert(0, str(ROOT / "scripts" / "research"))
    import fetch_upstream as f

    f.write_md(inv)
    print(f"inventory 已刷新: {RESEARCH / 'upstream-inventory.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
