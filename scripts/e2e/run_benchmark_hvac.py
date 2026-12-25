#!/usr/bin/env python3
"""T08 合成暖通基准：物化 benchmark-hvac → plan/draw → 双模式 build → 校验。

复用 examples/phase5-demo 的共享数据与 SVG 资产（物化时复制，不在基准目录
重复入库），模板由 build 命令从包内模板注入。正式 export 不在本脚本
范围内：无人工逐页视觉审核，不冒充正式交付。

S22d：全程在同级暂存目录物化+构建+校验，摘要在发布前按最终目标路径
生成，成功后经备份+交换原子发布；任一步失败保留上一个成功版本与
手工文件、保留暂存副本，不直接覆写目标目录。
"""

from __future__ import annotations

import argparse
import json
import re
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

BENCH = ROOT / "examples" / "benchmark-hvac"
PHASE5 = ROOT / "examples" / "phase5-demo"

SHARED_DATA = [
    "units.json",
    "requirements.json",
    "criteria.json",
    "resource_assignments.json",
    "resource_limits.json",
]
SHARED_ASSETS = ["timeline.svg", "quadrant.svg", "hierarchy.svg",
                 "quality.svg", "swot.svg", "steps.svg"]


def _cache_roots() -> list[Path]:
    """显式声明的固定缓存根：禁止根豁免只认这里（不认目标父目录）。"""
    return [ROOT / ".research-cache", Path.home() / ".cache" / "tenderblueprint"]


def _cleanup_roots(dest: Path) -> tuple[list[Path], list[Path]]:
    """允许根（固定缓存 + 目标父目录，仅供仓库外输出）与禁止根。"""
    allowed = [ROOT / ".research-cache", Path.home() / ".cache" / "tenderblueprint", dest.resolve().parent]
    forbidden = [ROOT.resolve(), BENCH.resolve(), PHASE5.resolve()]
    return allowed, forbidden


def materialize_project(dest: Path) -> Path:
    allowed, forbidden = _cleanup_roots(dest)
    try:
        reset_owned_directory(
            dest,
            allowed_roots=allowed,
            ownership="marker",
            forbidden_roots=forbidden,
            cache_roots=_cache_roots(),
        )
    except ProjectError as exc:
        raise ValueError(f"[{exc.code}] {exc}") from exc
    dest = dest.expanduser().resolve()
    mark_owned_directory(dest)
    ignore = shutil.ignore_patterns(
        "project-state.json", ".tenderblueprint.lock", "build", "plans",
        "analysis", "typesetting", "deliverables", "review", "__pycache__",
    )
    shutil.copytree(BENCH, dest, ignore=ignore, dirs_exist_ok=True)
    for name in SHARED_DATA:
        shutil.copyfile(PHASE5 / "data" / name, dest / "data" / name)
    for name in SHARED_ASSETS:
        target = dest / "assets" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PHASE5 / "assets" / name, target)
    return dest


def _discard_staging(staging: Path) -> None:
    """构建阶段失败时清理暂存半成品（守卫失败只吞错误，不删除内容）。

    发布阶段失败不得调用本函数——暂存是新版唯一副本（S22d P1-1）。
    """
    try:
        allowed, forbidden = _cleanup_roots(staging)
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
    """原子发布暂存产物（S22d）：备份旧目标、交换、删备份，失败恢复旧版。

    与内容切片同一原语：先校验目标位置与旧目标归属证明（含逐组件
    链接检查），旧目标改名为 ``<dest>.bak-<uuid>`` 后把暂存改名为
    目标，成功后经守卫删备份；任一步失败尝试恢复备份并保留暂存。
    """
    allowed, forbidden = _cleanup_roots(dest)
    cache_roots = _cache_roots()
    lexical_dest = _lexical_absolute_no_resolve(dest)
    dest_resolved = dest.expanduser().resolve()
    try:
        _validate_cleanup_target(
            lexical_dest, allowed, forbidden_roots=forbidden, cache_roots=cache_roots
        )
    except ProjectError as exc:
        raise ValueError(f"[{exc.code}] {exc}") from exc
    dest_exists = lexical_dest.exists() or lexical_dest.is_symlink()
    if dest_exists:
        if _is_link_component(lexical_dest) or dest_resolved.is_file():
            raise ValueError(
                f"[unsafe_cleanup] 拒绝发布覆盖非目录/链接目标: {dest_resolved}"
            )
        if not (_has_ownership_marker(dest_resolved) or _has_project_state(dest_resolved)):
            raise ValueError(
                f"[unsafe_cleanup] 拒绝发布覆盖无归属证明的旧目标: {dest_resolved}"
                "（缺 .tenderblueprint-owned 或有效 project-state.json）"
            )
        for child in dest_resolved.rglob("*"):
            if _is_link_component(child):
                raise ValueError(
                    f"[unsafe_cleanup] 拒绝发布覆盖含符号链接/junction 的旧目标: {dest_resolved}（链接: {child}）"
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


def _normalize(text: str) -> str:
    return re.sub(r"[\s,，]+", "", text)


def _pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def verify_project(project: Path, final_project: Path | None = None) -> dict:
    """在暂存目录内校验产物并生成摘要；摘要路径按最终目标生成（S22d）。

    ``final_project`` 缺省时摘要中的 project 即校验目录本身（兼容
    直接物化的旧调用）；暂存发布流程传入最终目标，使发布前写进
    暂存的摘要不含暂存路径。
    """
    project = project.expanduser().resolve()
    published_project = (
        final_project.expanduser().resolve() if final_project is not None else project
    )
    doc_report = json.loads(
        (project / "build" / "document" / "report.json").read_text(encoding="utf-8"))
    vis_report = json.loads(
        (project / "build" / "visual" / "report.json").read_text(encoding="utf-8"))
    doc_index = json.loads(
        (project / "build" / "document" / "page-index.json").read_text(encoding="utf-8"))
    block_index = json.loads(
        (project / "build" / "document" / "block-page-index.json").read_text(encoding="utf-8"))
    vis_index = json.loads(
        (project / "build" / "visual" / "page-index.json").read_text(encoding="utf-8"))
    vis_config = json.loads(
        (project / "data" / "visual_config.json").read_text(encoding="utf-8"))

    assert doc_report["blockers"] is False, doc_report["issues"]
    assert vis_report["blockers"] is False, vis_report["issues"]
    assert 12 <= doc_report["pages"] <= 20, doc_report["pages"]
    assert doc_report["page_size_pt"] == [595.28, 841.89], doc_report["page_size_pt"]
    assert 10 <= vis_report["pages"] <= 15, vis_report["pages"]
    assert vis_report["pages"] == len(vis_config["pages"]), vis_report["pages"]
    w, h = vis_report["page_size_pt"]
    assert abs(w - 960.0) < 1.0 and abs(h - 540.0) < 1.0, vis_report["page_size_pt"]

    ch1 = next(e for e in doc_index if e["chapter_id"] == "ch1")
    block1 = next(e for e in block_index if e["block_id"] == "block-1")
    assert ch1["start_page"] is not None, doc_index
    assert block1["page"] == ch1["start_page"], (block_index, doc_index)
    assert 1 <= block1["page"] <= doc_report["pages"]
    assert [e["pdf_page"] for e in vis_index] == list(range(1, vis_report["pages"] + 1))
    assert all(e["title_found"] for e in vis_index), vis_index

    for name in SHARED_ASSETS:
        svg = project / "assets" / name
        assert svg.is_file() and svg.stat().st_size > 500, name
    for name in ("gantt.svg", "network.svg"):
        svg = project / "plans" / name
        assert svg.is_file() and svg.stat().st_size > 500, name
    schedule = json.loads((project / "plans" / "schedule.json").read_text(encoding="utf-8"))
    assert len(schedule["activities"]) == 8, schedule["activities"]

    doc_text = _normalize(_pdf_text(project / "build" / "document" / "main.pdf"))
    for needle in ("暖通空调改造", "21600", "280日历天", "482", "风机盘管186台",
                   "工程概况与改造范围", "合成基准", "冷冻水"):
        assert needle in doc_text, needle
    vis_text = _normalize(_pdf_text(project / "build" / "visual" / "main.pdf"))
    for needle in ("暖通空调改造", "21600", "280天", "195天",
                   "改造范围与专业界面", "现场调查与拆除保护", "合成基准"):
        assert needle in vis_text, needle

    return {
        "project": str(published_project),
        "document": {
            "pages": doc_report["pages"],
            "page_size_pt": doc_report["page_size_pt"],
            "text_chars": doc_report["text_chars"],
            "blockers": doc_report["blockers"],
        },
        "visual": {
            "pages": vis_report["pages"],
            "page_size_pt": vis_report["page_size_pt"],
            "text_chars": vis_report["text_chars"],
            "blockers": vis_report["blockers"],
        },
        "document_page_index": doc_index,
        "block_page_index": block_index,
        "visual_page_index": vis_index,
        "synthetic": True,
        "formal_export": "not_run（无人工逐页视觉审核，不冒充正式交付）",
    }


def run(args: list[str]) -> int:
    print("\n$ tenderblueprint", " ".join(args))
    code = main(args)
    print("exit:", code)
    return code


def main_entry(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T08 合成暖通基准物化与双模式构建校验")
    parser.add_argument(
        "--dest",
        default=str(ROOT / ".research-cache" / "benchmark-hvac" / "project"),
        help="物化目标目录（默认 .research-cache/benchmark-hvac/project）",
    )
    args = parser.parse_args(argv)
    dest = Path(args.dest).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    # S22d：暂存构建后同一发布原语发布，失败保留旧版与手工文件，
    # 不再直接物化/覆写目标；暂存就在目标同级目录便于原子交换。
    staging = dest.parent / f".{dest.name}.staging-{uuid.uuid4().hex[:12]}"
    try:
        project = materialize_project(staging)
        steps = [
            ["init", "--project", str(project), "--name", "T08 合成暖通基准"],
            ["plan", "--project", str(project)],
            ["draw", "--project", str(project)],
            ["build", "--project", str(project), "--mode", "document"],
        ]
        for step in steps:
            code = run(step)
            if code != 0:
                raise SystemExit(f"步骤失败: {step} exit={code}")
        from tenderblueprint.typesetting.visual import build_visual
        build_visual(project)
        summary = verify_project(project, final_project=dest)
        # 摘要发布前按最终目标路径写进暂存，发布后不做字符串改写。
        atomic_write_json(project / "summary.json", summary)
    except BaseException:
        # 构建/校验阶段失败：清理半成品暂存，旧目标原样保留。
        _discard_staging(staging)
        raise
    # 发布阶段失败不清理暂存（新版唯一副本），旧版已由原语恢复。
    published = _publish_staging(staging, dest)
    summary_path = dest.parent / "summary.json"
    atomic_write_json(summary_path, summary)
    print("\nBenchmark summary:", json.dumps(summary, ensure_ascii=False))
    print("summary file:", summary_path)
    assert published == dest
    return 0


if __name__ == "__main__":
    raise SystemExit(main_entry())
