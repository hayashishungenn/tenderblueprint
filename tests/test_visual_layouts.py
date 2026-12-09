"""16:9 版式组件编译测试。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.typesetting.visual import build_visual
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_visual_layouts_compile(tmp_path) -> None:
    init_project(tmp_path, name="版式测试")
    pages = [
        "#import \"../layouts.typ\": *\n#tb-cover([01 / 封面], [机电安装工程], [施工技术图册], [合成示例])",
        "#import \"../layouts.typ\": *\n#tb-kpi([02 / 指标], [关键指标], ((\"28,600 m²\", \"建筑面积\"), (\"420 天\", \"工期\")))",
        "#import \"../layouts.typ\": *\n#tb-image-text([03 / 图文], [施工部署], [按四个作业面组织施工。], visual: [工程图占位])",
        "#import \"../layouts.typ\": *\n#tb-process([04 / 工序], [主工序], ([预留预埋], [主干管], [调试验收]))",
        "#import \"../layouts.typ\": *\n#tb-compare([05 / 对比], [方案对比], [方案甲], [工期短], [方案乙], [成本低])",
        "#import \"../layouts.typ\": *\n#tb-table-page([06 / 参数], [主要参数], ([参数], [数值]), (([面积], [28,600]), ([工期], [420])))",
    ]
    (tmp_path / "pages").mkdir(exist_ok=True)
    for i, text in enumerate(pages, 1):
        (tmp_path / "pages" / f"{i:02d}.typ").write_text(text, encoding="utf-8")
    config = {
        "title": "版式测试",
        "pages": [
            {"id": str(i), "title": ["封面", "指标", "成果", "工序", "对比", "参数"][i - 1], "path": f"pages/{i:02d}.typ"}
            for i in range(1, 7)
        ],
        "max_pages": 6,
        "theme": "green",
    }
    write_json(tmp_path / "data" / "visual_config.json", config)
    report = build_visual(tmp_path)
    assert report["pages"] == 6
    assert report["theme"] == "green"
    assert report["blockers"] is False
    assert "#3D8B55" in (tmp_path / "typesetting" / "visual" / "theme.typ").read_text(encoding="utf-8")
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(tmp_path / "build" / "visual" / "main.pdf")).pages)
    for needle in ("机电安装工程", "28,600", "按四个作业面", "预留预埋", "方案甲", "主要参数"):
        assert needle in text
