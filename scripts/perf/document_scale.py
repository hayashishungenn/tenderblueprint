#!/usr/bin/env python3
"""文字型长篇性能实测：生成指定页数规模的合成章节并真实编译。"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.typesetting.document import build_document  # noqa: E402
from tenderblueprint.workflow.state import init_project, mark_owned_directory, reset_owned_directory  # noqa: E402


def make_project(base: Path, pages: int) -> Path:
    project = reset_owned_directory(
        base / str(pages),
        allowed_roots=[ROOT / ".research-cache"],
        ownership="marker",
    )
    init_project(project, name=f"性能测试-{pages}页")
    mark_owned_directory(project)
    paragraphs = []
    index = 0
    for _ in range(pages):
        index += 1
        paragraphs.append(f"= 第 {index} 节 合成施工说明")
        for _ in range(10):
            paragraphs.append(
                "本段为合成施工组织设计正文，用于验证长篇编译性能。"
                "内容重复仅用于规模测试，不代表真实方案质量或工程承诺。"
                "施工准备、支吊架、管道安装、设备就位、试压冲洗、调试验收等工序按计划推进。"
            )
    (project / "chapters").mkdir(exist_ok=True)
    (project / "chapters" / "01.typ").write_text("\n\n".join(paragraphs), encoding="utf-8")
    config = {
        "title": "长篇性能测试技术标",
        "subtitle": "合成规模测试",
        "font_body": "SimSun",
        "font_heading": "SimHei",
        "max_pages": None,
        "chapters": [{"id": "ch1", "title": "第 1 节 合成施工说明", "path": "chapters/01.typ"}],
    }
    (project / "data" / "document_config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return project


def main(argv: list[str]) -> int:
    targets = [int(x) for x in argv] or [100, 300, 500]
    base = ROOT / ".research-cache" / "perf"
    results = []
    for pages in targets:
        project = make_project(base, pages)
        started = time.perf_counter()
        report = build_document(project)
        elapsed = time.perf_counter() - started
        pdf = project / "build" / "document" / "main.pdf"
        result = {
            "target_pages": pages,
            "actual_pages": report["pages"],
            "seconds": round(elapsed, 2),
            "pdf_bytes": pdf.stat().st_size,
            "text_chars": report["text_chars"],
            "blockers": report["blockers"],
        }
        results.append(result)
        print(json.dumps(result, ensure_ascii=False))
    (base / "summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
