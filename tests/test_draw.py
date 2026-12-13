"""进度图生成测试：横道图、网络图与 Typst 嵌入。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.graphics.draw import GraphicsError, draw_all, draw_schedule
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
        '#image("plans/gantt.svg", width: 95%)\n#pagebreak()\n#image("plans/network.svg", width: 95%)\n'
        '#pagebreak()\n#image("plans/network-aoa.svg", width: 95%)\n',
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
    assert "双代号网络计划" in text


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


def make_site_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="平面绘图测试")
    write_json(
        tmp_path / "data" / "layout_features.json",
        [
            {
                "feature_id": "site",
                "kind": "site_boundary",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [100, 0], [100, 80], [0, 80], [0, 0]]],
                },
                "coordinate_system": "local-m",
                "calibrated": True,
            },
            {
                "feature_id": "office",
                "kind": "office",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[5, 5], [25, 5], [25, 20], [5, 20], [5, 5]]],
                },
            },
            {
                "feature_id": "store",
                "kind": "facility",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[20, 15], [35, 15], [35, 30], [20, 30], [20, 15]]],
                },
            },
            {
                "feature_id": "road",
                "kind": "route",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[0, 40], [100, 40]],
                },
                "width_m": 4,
            },
        ],
    )
    return tmp_path


def test_draw_site_layout(tmp_path) -> None:
    project = make_site_project(tmp_path)
    result = draw_all(project)
    assert Path(result["svg"]).is_file()
    svg = (project / "plans" / "site-layout.svg").read_text(encoding="utf-8")
    assert "施工平面布置示意" in svg
    assert "office" in svg and "road" in svg
    checks = json.loads((project / "plans" / "site-checks.json").read_text(encoding="utf-8"))
    codes = {i["code"] for i in checks["issues"]}
    assert "feature_overlap" in codes
    assert load_state(project)["stages"]["graphics"]["status"] == "needs_review"


def test_route_without_width_rejected(tmp_path) -> None:
    project = make_site_project(tmp_path)
    data = json.loads((project / "data" / "layout_features.json").read_text(encoding="utf-8"))
    next(item for item in data if item["feature_id"] == "road").pop("width_m")
    write_json(project / "data" / "layout_features.json", data)
    with pytest.raises(GraphicsError) as exc:
        draw_all(project)
    assert exc.value.code == "route_width_missing"


def test_nothing_to_draw(tmp_path) -> None:
    init_project(tmp_path)
    with pytest.raises(GraphicsError) as exc:
        draw_all(tmp_path)
    assert exc.value.code == "nothing_to_draw"


def test_uncalibrated_defaults_to_concept(tmp_path) -> None:
    project = make_site_project(tmp_path)
    data = json.loads((project / "data" / "layout_features.json").read_text(encoding="utf-8"))
    boundary = next(i for i in data if i["feature_id"] == "site")
    boundary.pop("calibrated")
    write_json(project / "data" / "layout_features.json", data)
    result = draw_all(project)
    assert result["concept_only"] is True
    checks = json.loads((project / "plans" / "site-checks.json").read_text(encoding="utf-8"))
    assert checks["calibrated"] is False
    assert "概念性" in (project / "plans" / "site-layout.svg").read_text(encoding="utf-8")


def test_calibrated_without_unit_rejected(tmp_path) -> None:
    project = make_site_project(tmp_path)
    data = json.loads((project / "data" / "layout_features.json").read_text(encoding="utf-8"))
    boundary = next(i for i in data if i["feature_id"] == "site")
    boundary.pop("coordinate_system")
    write_json(project / "data" / "layout_features.json", data)
    with pytest.raises(GraphicsError) as exc:
        draw_all(project)
    assert exc.value.code == "calibration_unit_missing"


def test_multiple_boundaries_rejected(tmp_path) -> None:
    project = make_site_project(tmp_path)
    data = json.loads((project / "data" / "layout_features.json").read_text(encoding="utf-8"))
    data.append(
        {
            "feature_id": "site-2",
            "kind": "site_boundary",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [50, 0], [50, 50], [0, 50], [0, 0]]],
            },
            "calibrated": True,
            "coordinate_system": "local-m",
        }
    )
    write_json(project / "data" / "layout_features.json", data)
    with pytest.raises(GraphicsError) as exc:
        draw_all(project)
    assert exc.value.code == "multiple_boundaries"


def test_polygon_holes_rejected(tmp_path) -> None:
    project = make_site_project(tmp_path)
    data = json.loads((project / "data" / "layout_features.json").read_text(encoding="utf-8"))
    office = next(i for i in data if i["feature_id"] == "office")
    office["geometry"]["coordinates"] = [
        [[5, 5], [25, 5], [25, 20], [5, 20], [5, 5]],
        [[10, 10], [12, 10], [12, 12], [10, 12], [10, 10]],
    ]
    write_json(project / "data" / "layout_features.json", data)
    with pytest.raises(GraphicsError) as exc:
        draw_all(project)
    assert exc.value.code == "polygon_holes_unsupported"


def test_non_finite_coordinate_rejected(tmp_path) -> None:
    project = make_site_project(tmp_path)
    data = json.loads((project / "data" / "layout_features.json").read_text(encoding="utf-8"))
    office = next(i for i in data if i["feature_id"] == "office")
    office["geometry"]["coordinates"][0][0][0] = float("inf")
    write_json(project / "data" / "layout_features.json", data)
    with pytest.raises(GraphicsError) as exc:
        draw_all(project)
    assert exc.value.code == "non_finite_coordinate"


def test_mm_coordinates_converted_to_metres(tmp_path) -> None:
    init_project(tmp_path, name="毫米坐标")
    write_json(
        tmp_path / "data" / "layout_features.json",
        [
            {
                "feature_id": "site",
                "kind": "site_boundary",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[0, 0], [120000, 0], [120000, 90000], [0, 90000], [0, 0]]
                    ],
                },
                "calibrated": True,
                "coordinate_system": "local-mm",
                "unit": "mm",
            }
        ],
    )
    result = draw_all(tmp_path)
    assert result["calibrated"] is True
    checks = json.loads((tmp_path / "plans" / "site-checks.json").read_text(encoding="utf-8"))
    assert checks["boundary_area_m2"] == 10800


def test_aoa_generated_for_fs_network(tmp_path) -> None:
    project = make_project(tmp_path)
    result = draw_schedule(project)
    aoa = result["aoa"]
    assert aoa["status"] == "generated"
    assert aoa["events"] == 8
    assert aoa["dummies"] == 4
    assert Path(aoa["svg"]).is_file() and Path(aoa["json"]).is_file()
    svg = (project / "plans" / "network-aoa.svg").read_text(encoding="utf-8")
    assert "双代号网络计划" in svg and "施工准备" in svg and "虚" in svg
    model = json.loads((project / "plans" / "network-aoa.json").read_text("utf-8"))
    assert model["event_count"] == 8
    numbers = sorted(event["number"] for event in model["events"])
    assert numbers == list(range(1, 9))
    assert model["project_duration"] == 6
    assert all(
        edge["from"] in numbers and edge["to"] in numbers
        for edge in model["edges"]
    )
    assert sum(1 for edge in model["edges"] if edge["critical"]) == 3


def test_aoa_rejects_non_fs_dependency(tmp_path) -> None:
    init_project(tmp_path, name="双代号限制测试")
    write_json(
        tmp_path / "data" / "activities.json",
        [
            {"id": "A", "duration_days": 3},
            {
                "id": "B",
                "duration_days": 2,
                "predecessors": [{"id": "A", "type": "SS"}],
            },
        ],
    )
    build_plan(tmp_path)
    result = draw_schedule(tmp_path)
    assert result["aoa"]["status"] == "unsupported"
    assert result["aoa"]["code"] == "aoa_unsupported_dependency"
    assert not (tmp_path / "plans" / "network-aoa.svg").exists()
    with pytest.raises(GraphicsError) as exc:
        draw_schedule(tmp_path, require_aoa=True)
    assert exc.value.code == "aoa_unsupported_dependency"
    assert main(["draw", "--project", str(tmp_path), "--aoa", "--json"]) == 1


@pytest.mark.parametrize("boundary_unit", ["m", "mm"])
def test_calibrated_coordinates_use_individual_units(tmp_path, boundary_unit) -> None:
    project = make_site_project(tmp_path)
    path = project / "data" / "layout_features.json"
    site, office, store, road = json.loads(path.read_text(encoding="utf-8"))
    site["coordinate_system"] = "local-" + boundary_unit
    if boundary_unit == "mm":
        site["geometry"]["coordinates"][0] = [
            [1000 * x, 1000 * y] for x, y in site["geometry"]["coordinates"][0]
        ]
    office["unit"] = "m"
    store["coordinate_system"] = "mm"
    store["geometry"]["coordinates"][0] = [
        [1000 * x, 1000 * y] for x, y in store["geometry"]["coordinates"][0]
    ]
    road["unit"] = "mm"
    road["geometry"]["coordinates"] = [[10000, 40000], [90000, 40000]]
    write_json(path, [site, office, store, road])
    draw_all(project)
    checks = json.loads((project / "plans" / "site-checks.json").read_text(encoding="utf-8"))
    assert checks["boundary_area_m2"] == 8000
    assert checks["features"]["office"]["area_m2"] == 300
    assert checks["features"]["store"]["area_m2"] == 225
    assert checks["routes"]["road"]["length_m"] == 80
    assert checks["routes"]["road"]["width_m"] == 4
    assert any(i["code"] == "feature_overlap" for i in checks["issues"])


@pytest.mark.parametrize(
    ("feature", "code"),
    [
        ({"unit": "mm"}, "calibration_unit_missing"),
        ({"coordinate_system": "local-mm", "unit": "m"}, "unit_mismatch"),
        ({"coordinate_system": "unknown"}, "unsupported_coordinate_system"),
    ],
)
def test_ambiguous_calibrated_coordinates_rejected(tmp_path, feature, code) -> None:
    project = make_site_project(tmp_path)
    path = project / "data" / "layout_features.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    items[1].update(feature)
    write_json(path, items)
    with pytest.raises(GraphicsError) as exc:
        draw_all(project)
    assert exc.value.code == code
    assert not (project / "plans" / "site-checks.json").exists()
