#!/usr/bin/env python3
"""T08 合成暖通基准：物化 benchmark-hvac → plan/draw → 双模式 build → 校验。

复用 examples/phase5-demo 的共享数据与 SVG 资产（物化时复制，不在基准目录
重复入库），模板由 build 命令从包内 templates 注入。正式 export 不在本脚本
范围内：无人工逐页视觉审核，不冒充正式交付。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.cli import main  # noqa: E402
from tenderblueprint.workflow.state import (  # noqa: E402
    ProjectError,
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


def materialize_project(dest: Path) -> Path:
    try:
        reset_owned_directory(
            dest,
            allowed_roots=[ROOT / ".research-cache", Path.home() / ".cache" / "tenderblueprint", dest.resolve().parent],
            ownership="marker",
            forbidden_roots=[ROOT.resolve(), BENCH.resolve(), PHASE5.resolve()],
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


def _normalize(text: str) -> str:
    return re.sub(r"[\s,，]+", "", text)


def _pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def verify_project(project: Path) -> dict:
    project = project.expanduser().resolve()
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
        "project": str(project),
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
    project = materialize_project(Path(args.dest))

    steps = [
        ["init", "--project", str(project), "--name", "T08 合成暖通基准"],
        ["plan", "--project", str(project)],
        ["draw", "--project", str(project)],
        ["build", "--project", str(project), "--mode", "document"],
        ["build", "--project", str(project), "--mode", "visual"],
    ]
    for step in steps:
        code = run(step)
        if code != 0:
            raise SystemExit(f"步骤失败: {step} exit={code}")

    summary = verify_project(project)
    summary_path = project.parent / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nBenchmark summary:", json.dumps(summary, ensure_ascii=False))
    print("summary file:", summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main_entry())
