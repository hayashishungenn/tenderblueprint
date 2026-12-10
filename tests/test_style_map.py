"""历史样式映射与 style-import 测试。"""

from __future__ import annotations

import json
from pathlib import Path

from tenderblueprint.cli import main
from tenderblueprint.typesetting.style_map import map_docx_style, map_pptx_style
from tenderblueprint.workflow.state import init_project


def test_map_docx() -> None:
    profile = map_docx_style(
        {
            "sections": [{"page_width_cm": 21, "page_height_cm": 29.7, "margin_left_cm": 2.2, "margin_top_cm": 2.4}],
            "styles": {
                "Normal": {"font_name": "SimSun", "size_pt": 10.5},
                "Heading 1": {"font_name": "SimHei", "size_pt": 16},
            },
        },
        name="hist",
    )
    assert profile["font_body"] == "SimSun"
    assert profile["font_heading"] == "SimHei"
    assert profile["margin_x_cm"] == 2.2
    assert profile["paper"] == "a4"


def test_map_pptx() -> None:
    profile = map_pptx_style(
        {"slide_width_cm": 33.867, "slide_height_cm": 19.05, "font_samples": [{"font_size": "SimHei|24.0"}]},
        name="deck",
    )
    assert profile["width_cm"] == 33.867
    assert profile["height_cm"] == 19.05
    assert profile["font_family"] == "SimHei"


def test_style_import_cli(tmp_path, capsys) -> None:
    init_project(tmp_path, name="样式导入")
    style = tmp_path / "analysis" / "text" / "src-1" / "style.json"
    style.parent.mkdir(parents=True)
    style.write_text(
        json.dumps(
            {
                "sections": [{"page_width_cm": 21, "page_height_cm": 29.7}],
                "styles": {"Normal": {"font_name": "SimSun", "size_pt": 10.5}},
            }
        ),
        encoding="utf-8",
    )
    assert main(["style-import", "--project", str(tmp_path), "--source", "src-1", "--mode", "document", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["profile"]["font_body"] == "SimSun"
    assert Path(data["path"]).is_file()
