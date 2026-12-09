"""AntV 12 类信息图资产与 Typst 兼容性测试（不依赖 Node）。"""

from __future__ import annotations

import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SVG_DIR = ROOT / "examples" / "poc" / "antv" / "svg"
GALLERY = ROOT / "examples" / "poc" / "antv" / "gallery.typ"

ASSETS = [
    "timeline",
    "acceptance",
    "comparison",
    "swot",
    "hierarchy",
    "mindmap",
    "steps",
    "quality",
    "safety",
    "quadrant",
    "resources",
    "machinery",
]


def test_assets_exist_and_are_safe() -> None:
    assert GALLERY.is_file()
    gallery = GALLERY.read_text(encoding="utf-8")
    for name in ASSETS:
        path = SVG_DIR / f"{name}.svg"
        assert path.is_file(), name
        text = path.read_text(encoding="utf-8")
        assert "foreignObject" not in text
        assert "<script" not in text
        assert "onload=" not in text and "onclick=" not in text
        assert "assets.antv.antgroup.com" not in text
        root = ET.fromstring(text)
        assert root.tag.endswith("svg")
        assert f"svg/{name}.svg" in gallery


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_gallery_compiles_and_text_is_searchable(tmp_path) -> None:
    pdf = tmp_path / "gallery.pdf"
    subprocess.run(
        ["typst", "compile", "--root", str(ROOT), str(GALLERY), str(pdf)],
        check=True,
        capture_output=True,
        timeout=120,
    )
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    assert len(reader.pages) == 12
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    for expected in ("施工阶段时间线", "验收与移交节点", "重难点对策矩阵", "主要机械投入计划"):
        assert expected in text
    assert "安全管理层级" in text
