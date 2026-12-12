#!/usr/bin/env python3
"""Phase 9 合成端到端：ingest → analyze → plan → draw → build → score → review → export。"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.cli import main  # noqa: E402
from tenderblueprint.workflow.state import mark_owned_directory, reset_owned_directory  # noqa: E402


def run(args: list[str]) -> int:
    print("\n$ tenderblueprint", " ".join(args))
    code = main(args)
    print("exit:", code)
    return code


def main_entry() -> int:
    base = ROOT / ".research-cache" / "e2e"
    project = reset_owned_directory(
        base / "project",
        allowed_roots=[ROOT / ".research-cache"],
        ownership="marker",
    )
    mark_owned_directory(project)
    ignore = shutil.ignore_patterns(
        "project-state.json", "build", "plans", "analysis", "typesetting",
        "deliverables", "review", ".tenderblueprint.lock",
    )
    shutil.copytree(ROOT / "examples" / "phase5-demo", project, ignore=ignore, dirs_exist_ok=True)
    (project / "input").mkdir(exist_ok=True)
    (project / "input" / "tender.txt").write_text(
        "合成招标文件：工期 420 日历天，质量合格，技术标按评分办法响应。\n",
        encoding="utf-8",
    )

    steps = [
        (["init", "--project", str(project), "--name", "Phase9 E2E"], 0),
        (["ingest", "--project", str(project)], 0),
        (["analyze", "--project", str(project)], 0),
        (["plan", "--project", str(project)], 0),
        (["draw", "--project", str(project)], 0),
        (["build", "--project", str(project), "--mode", "document"], 0),
        (["build", "--project", str(project), "--mode", "visual"], 0),
        (["score", "--project", str(project)], 0),
        (["review", "--project", str(project)], 0),
    ]
    for args, expected in steps:
        code = run(args)
        if code != expected:
            raise SystemExit(f"步骤失败: {args} exit={code}")

    review = json.loads((project / "review" / "visual-review.json").read_text(encoding="utf-8"))
    for page in review.get("pages") or []:
        code = run(
            [
                "review",
                "--project",
                str(project),
                "--mark-page",
                str(page["page"]),
                "--page-status",
                "reviewed",
                "--reviewer",
                "synthetic-e2e",
                "--synthetic",
                "--note",
                "合成样板逐页检查，仅验证流程，不冒充人工审核",
            ]
        )
        if code != 0:
            raise SystemExit("视觉审核回填失败")

    code = run(
        [
            "export",
            "--project",
            str(project),
            "--include-visual",
        ]
    )
    if code == 0:
        raise SystemExit("合成回填不应通过正式导出")
    code = run(
        [
            "export",
            "--project",
            str(project),
            "--include-visual",
            "--draft",
        ]
    )
    if code != 0:
        raise SystemExit("草稿导出失败")

    manifest = json.loads(
        (project / "deliverables" / "draft" / "manifest.json").read_text(encoding="utf-8")
    )
    summary = {
        "project": str(project),
        "files": manifest["files"],
        "draft": manifest["draft"],
        "visual_review": manifest["visual_review"],
    }
    (base / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nE2E summary:", json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_entry())
