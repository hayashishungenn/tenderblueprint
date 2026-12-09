"""进度图生成测试：横道图、网络图与 Typst 嵌入。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.graphics.draw import GraphicsError, draw_schedule
from tenderblueprint.planning.plan import build_plan
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="绘图测试")
    write_json(
        tmp_path / "data" / "activities.json",
        [
            {"id": "A", "name": "施工准备", "duration_days": 3},
            {
                "id": "B",
                "name": "主干管安装",
                "duration_days": 2,
                "predecessors": [{"id": "A"}],
            },
            {
                "id": "C",
                "name": "调试验收",
                "duration_days": 1,
                "predecessors": [{"id": "B"}],
            },
        ],
    )
    build_plan(tmp_path)
    return tmp_path


def test_draw_outputs_svg(tmp_path) -> None:
    project = make_project(tmp_path)
    result = draw_schedule(project)
    assert Path(result["gantt"]).is_file()
    assert Path(result["network"]).is_file()
    gantt = (project / "plans" / "gantt.svg").read_text(encoding="utf-8")
    network = (project / "plans" / "network.svg").read_text(encoding="utf-8")
    assert "施工进度横道图" in gantt and "施工准备" in gantt
    assert "单代号网络计划" in network and "主干管安装" in network
    assert "<path" in network
    state = load_state(project)
    assert state["stages"]["graphics"]["status"] == "in_progress"


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_draw_svg_embeds_in_typst(tmp_path) -> None:
    project = make_project(tmp_path)
    draw_schedule(project)
    typ = project / "draw.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(
        '#set page(paper: "a4")\n#set text(font: ("SimSun", "Source Han Sans"), size: 10pt, lang: "zh")\n'
        '#image("plans/gantt.svg", width: 95%)\n#pagebreak()\n#image("plans/network.svg", width: 95%)\n',
        encoding="utf-8",
    )
    pdf = project / "build" / "draw.pdf"
    subprocess.run(
        ["typst", "compile", "--root", str(project), str(typ), str(pdf)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(pdf)).pages)
    assert "施工准备" in text
    assert "单代号网络计划" in text
    assert "调试验收" in text


def test_missing_schedule_rejected(tmp_path) -> None:
    init_project(tmp_path)
    with pytest.raises(GraphicsError) as exc:
        draw_schedule(tmp_path)
    assert exc.value.code == "schedule_missing"


def test_draw_cli(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    assert main(["draw", "--project", str(project), "--json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["activities"] == 3
