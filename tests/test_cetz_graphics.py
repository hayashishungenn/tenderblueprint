"""CeTZ 工程图编译与文本可检索性测试。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GRAPHICS = ROOT / "examples" / "poc" / "graphics"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_cetz_diagrams_compile(tmp_path) -> None:
    from pypdf import PdfReader

    cases = {
        "cetz-site-plan.typ": ("施工平面布置示意", "120 m", "汽车吊 30m 半径"),
        "cetz-pipe-schematic.typ": ("冷冻水系统原理示意", "冷水机组", "冷却塔"),
    }
    for filename, expected in cases.items():
        pdf = tmp_path / filename.replace(".typ", ".pdf")
        subprocess.run(
            ["typst", "compile", "--root", str(ROOT), str(GRAPHICS / filename), str(pdf)],
            check=True,
            capture_output=True,
            timeout=120,
        )
        text = PdfReader(str(pdf)).pages[0].extract_text() or ""
        for needle in expected:
            assert needle in text, (filename, needle)
