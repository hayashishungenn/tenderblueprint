#!/usr/bin/env python3
"""Phase 9 合成端到端：ingest → analyze → plan → draw → build → score → review → export。

S22a：默认输出只写仓库 .research-cache；项目在同级暂存目录构建，成功后
经清理守卫发布到目标，失败保留上一个成功版本；examples/phase5-demo 只读，
不清理用户目录。旧缓存（无归属标记但含 project-state.json）经守卫的
旧缓存迁移证明重置并重新标记。
"""

from __future__ import annotations

import json
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.cli import main  # noqa: E402
from tenderblueprint.workflow.state import (  # noqa: E402
    ProjectError,
    guarded_rmtree,
    mark_owned_directory,
    reset_owned_directory,
)


def run(args: list[str]) -> int:
    print("\n$ tenderblueprint", " ".join(args))
    code = main(args)
    print("exit:", code)
    return code


def _cleanup_roots() -> tuple[list[Path], list[Path]]:
    """允许根 .research-cache（可位于仓库禁止根内部）与禁止根（仓库/示例源）。"""
    allowed = [ROOT / ".research-cache"]
    forbidden = [ROOT.resolve(), (ROOT / "examples" / "phase5-demo").resolve()]
    return allowed, forbidden


def _discard_staging(staging: Path) -> None:
    """失败后尽力清理暂存目录（守卫失败只吞清理错误，不删除任何内容）。"""
    try:
        allowed, forbidden = _cleanup_roots()
        guarded_rmtree(
            staging,
            allowed_roots=allowed,
            ownership="marker",
            forbidden_roots=forbidden,
        )
    except Exception:
        pass


def _publish_staging(staging: Path, dest: Path) -> Path:
    """发布暂存成功产物：守卫清理旧目标（须有归属证明）后同目录改名。"""
    allowed, forbidden = _cleanup_roots()
    dest_resolved = dest.expanduser().resolve()
    if dest_resolved.exists() or dest_resolved.is_symlink():
        try:
            guarded_rmtree(
                dest_resolved,
                allowed_roots=allowed,
                ownership="marker",
                forbidden_roots=forbidden,
            )
        except ProjectError as exc:
            raise SystemExit(f"拒绝发布覆盖旧目标 [{exc.code}] {exc}") from exc
    dest_resolved.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staging), str(dest_resolved))
    return dest_resolved


def main_entry() -> int:
    base = ROOT / ".research-cache" / "e2e"
    dest = (base / "project").expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)
    staging = base / f".project.staging-{uuid.uuid4().hex[:12]}"
    project = reset_owned_directory(
        staging,
        allowed_roots=[ROOT / ".research-cache"],
        ownership="marker",
        forbidden_roots=[ROOT.resolve()],
    )
    try:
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
    except BaseException:
        _discard_staging(project)
        raise
    try:
        published = _publish_staging(project, dest)
    except BaseException:
        _discard_staging(project)
        raise

    manifest = json.loads(
        (published / "deliverables" / "draft" / "manifest.json").read_text(encoding="utf-8")
    )
    summary = {
        "project": str(published),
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
