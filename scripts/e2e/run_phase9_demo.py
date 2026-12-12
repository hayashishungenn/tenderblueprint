#!/usr/bin/env python3
"""Phase 9 合成端到端：ingest → analyze → plan → draw → build → score → review → export。

S22a/S22d：默认输出只写仓库 .research-cache；项目在同级暂存目录构建，
成功后经备份+交换原子发布到目标，失败恢复并保留上一个成功版本与
手工文件，并保留暂存副本；examples/phase5-demo 只读，不清理用户
目录。旧缓存（无归属标记但含通过校验的 project-state.json）经守卫的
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
    _has_ownership_marker,
    _has_project_state,
    _is_link_component,
    _lexical_absolute_no_resolve,
    _validate_cleanup_target,
    atomic_write_json,
    guarded_rmtree,
    mark_owned_directory,
    reset_owned_directory,
)


def run(args: list[str]) -> int:
    print("\n$ tenderblueprint", " ".join(args))
    code = main(args)
    print("exit:", code)
    return code


def _cache_roots() -> list[Path]:
    """显式声明的固定缓存根：禁止根豁免只认这里（S22d）。"""
    return [ROOT / ".research-cache"]


def _cleanup_roots() -> tuple[list[Path], list[Path]]:
    """允许根 .research-cache（可位于仓库禁止根内部）与禁止根（仓库/示例源）。"""
    allowed = [ROOT / ".research-cache"]
    forbidden = [ROOT.resolve(), (ROOT / "examples" / "phase5-demo").resolve()]
    return allowed, forbidden


def _discard_staging(staging: Path) -> None:
    """构建失败后尽力清理暂存半成品（守卫失败只吞清理错误，不删除内容）。

    发布阶段失败不得调用本函数——暂存是新版唯一副本，删掉会同时
    丢失新版与可重试现场（S22d P1-1）。
    """
    try:
        allowed, forbidden = _cleanup_roots()
        guarded_rmtree(
            staging,
            allowed_roots=allowed,
            ownership="marker",
            forbidden_roots=forbidden,
            cache_roots=_cache_roots(),
        )
    except Exception:
        pass


def _publish_staging(staging: Path, dest: Path) -> Path:
    """原子发布暂存成功产物（S22d）：备份旧目标、交换、删备份，失败恢复。

    先校验目标位置与旧目标归属证明（不过不删任何内容），旧目标改名为
    ``<dest>.bak-<uuid>`` 后再把暂存改名为目标；成功后经守卫删除备份。
    任一步失败尝试把备份改名回目标并保留暂存（由调用方保留现场），
    上抛失败——move 失败不会同时丢失旧版与新版。
    """
    allowed, forbidden = _cleanup_roots()
    cache_roots = _cache_roots()
    lexical_dest = _lexical_absolute_no_resolve(dest)
    dest_resolved = dest.expanduser().resolve()
    try:
        _validate_cleanup_target(
            lexical_dest, allowed, forbidden_roots=forbidden, cache_roots=cache_roots
        )
    except ProjectError as exc:
        raise SystemExit(f"拒绝发布覆盖旧目标 [{exc.code}] {exc}") from exc
    dest_exists = lexical_dest.exists() or lexical_dest.is_symlink()
    if dest_exists:
        if _is_link_component(lexical_dest) or dest_resolved.is_file():
            raise SystemExit(
                f"拒绝发布覆盖非目录/链接目标 [unsafe_cleanup]: {dest_resolved}"
            )
        if not (_has_ownership_marker(dest_resolved) or _has_project_state(dest_resolved)):
            raise SystemExit(
                f"拒绝发布覆盖无归属证明的旧目标 [unsafe_cleanup]: {dest_resolved}"
            )
        for child in dest_resolved.rglob("*"):
            if _is_link_component(child):
                raise SystemExit(
                    f"拒绝发布覆盖含符号链接/junction 的旧目标 [unsafe_cleanup]: {dest_resolved}（链接: {child}）"
                )
    dest_resolved.parent.mkdir(parents=True, exist_ok=True)
    staging_resolved = staging.expanduser().resolve()
    backup = dest_resolved.parent / f"{dest_resolved.name}.bak-{uuid.uuid4().hex[:12]}"
    moved_old = False
    try:
        if dest_exists:
            shutil.move(str(dest_resolved), str(backup))
            moved_old = True
        shutil.move(str(staging_resolved), str(dest_resolved))
    except BaseException:
        if moved_old and backup.exists():
            if dest_resolved.exists() or dest_resolved.is_symlink():
                if _is_link_component(dest_resolved):
                    dest_resolved.unlink()
                elif dest_resolved.is_dir():
                    shutil.rmtree(dest_resolved, ignore_errors=True)
                else:
                    dest_resolved.unlink(missing_ok=True)
            try:
                shutil.move(str(backup), str(dest_resolved))
            except Exception:
                pass  # 恢复失败时备份仍在同目录，旧版副本不丢失
        raise
    if moved_old and backup.exists():
        try:
            guarded_rmtree(
                backup,
                allowed_roots=allowed,
                ownership="marker",
                forbidden_roots=forbidden,
                cache_roots=cache_roots,
            )
        except Exception:
            shutil.rmtree(backup, ignore_errors=True)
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
        cache_roots=_cache_roots(),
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
        # 构建阶段失败：清理半成品暂存，旧目标原样保留。
        _discard_staging(project)
        raise
    # 分别由最终目标路径生成摘要并在发布前写进暂存（摘要落盘在
    # published/../summary.json 与旧实现同位置，但内容先在暂存内
    # 按最终路径成文；发布失败时暂存保留、旧版不变）。
    manifest = json.loads(
        (project / "deliverables" / "draft" / "manifest.json").read_text(encoding="utf-8")
    )
    summary = {
        "project": str(dest),
        "files": manifest["files"],
        "draft": manifest["draft"],
        "visual_review": manifest["visual_review"],
    }
    atomic_write_json(project / "summary.json", summary)
    # 发布阶段失败：不清理暂存（新版唯一副本），旧版已由发布原语恢复。
    published = _publish_staging(project, dest)

    atomic_write_json(base / "summary.json", summary)
    assert published == dest
    print("\nE2E summary:", json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_entry())
