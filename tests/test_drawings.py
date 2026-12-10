"""DXF 图纸几何索引测试：基本几何/单位/图层/块、嵌套与 xref、
unsupported 登记、损坏源、后端缺失、稳定 ID、NaN 防护与 CLI 集成。
样本全部由 ezdxf 现场生成的合成 DXF（非真实图纸）。"""

from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import pytest

from tenderblueprint.cli import OPTIONAL_MODULES, main, run_doctor
from tenderblueprint.ingest import drawings as drawings_module
from tenderblueprint.ingest.drawings import DrawingExtractionError, extract_drawings
from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.workflow.state import init_project

needs_ezdxf = pytest.mark.skipif(
    importlib.util.find_spec("ezdxf") is None,
    reason="需要 ezdxf（extra: ingest）",
)


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="图纸测试")
    return tmp_path


def make_dxf(project: Path, filename: str = "plan.dxf", build=None, units: int = 4):
    """用 ezdxf 现场生成合成 DXF 并写入 input/，返回路径。

    extents 通过模型空间 layout 的 extmin/extmax 设置（非零起点），
    否则 ezdxf 保存时会以哨兵值覆盖 $EXTMIN/$EXTMAX。
    """
    import ezdxf

    doc = ezdxf.new(dxfversion="R2010", setup=True)
    doc.header["$INSUNITS"] = units
    msp = doc.modelspace()
    msp.dxf.extmin = (-5, -5, 0)
    msp.dxf.extmax = (420, 297, 0)
    if build is not None:
        build(doc, msp)
    out = project / "input" / filename
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out))
    return out


def basic_build(doc, msp) -> None:
    doc.layers.add("WALLS", color=7, linetype="Continuous", lineweight=35)
    msp.add_line((0, 0), (10, 20), dxfattribs={"layer": "WALLS"})
    msp.add_lwpolyline([(0, 0, 0.5), (5, 0, 0), (5, 5, 0)], format="xyb", close=True)
    msp.add_circle((3, 4), radius=2.5)
    msp.add_arc((0, 0), radius=5, start_angle=0, end_angle=90)
    msp.add_text("HELLO", dxfattribs={"insert": (1, 2, 0), "height": 2.5, "rotation": 15})
    msp.add_spline([(0, 0), (1, 2), (3, 2)])
    block = doc.blocks.new(name="DOOR")
    block.add_circle((0, 0), radius=1)
    msp.add_blockref("DOOR", (10, 10, 0), dxfattribs={"rotation": 30.0, "xscale": 2.0})
    dim = msp.add_linear_dim(base=(0, 0), p1=(0, 0), p2=(10, 0), location=(5, -3))
    dim.render()
    paper = doc.paperspace()
    paper.add_line((100, 100), (110, 110))


def detail_of(report: dict, path: str | None = None) -> dict:
    if path is None:
        return report["sources"][0]
    return next(s for s in report["sources"] if s["path"] == path)


def entities_of_type(detail: dict, entity_type: str) -> list[dict]:
    return [e for e in detail["entities"] if e["type"] == entity_type]


@needs_ezdxf
def test_basic_geometry_units_extents_layers_blocks(tmp_path) -> None:
    project = make_project(tmp_path)
    make_dxf(project, build=basic_build)
    index_inputs(project)

    report = extract_drawings(project)

    assert report["status"] == "ok"
    assert report["errors"] == []
    assert report["backend_version"]
    summary = report["summary"]
    assert summary["sources"] == 1
    assert summary["unsupported_entities"] == 0
    assert summary["errors"] == 0
    assert summary["entities"] >= 9
    assert summary["layers"] >= 3

    detail = report["sources"][0]
    assert detail["status"] == "ok"
    # 单位头：mm + 标定未验证边界
    assert detail["units"] == {"code": 4, "name": "mm"}
    assert detail["units_code"] == 4
    assert detail["units_name"] == "mm"
    assert detail["measurement"] == 1
    assert detail["scale"] == {
        "status": "unverified",
        "units_source": "header",
        "measurement_allowed": False,
    }
    extents = detail["extents"]
    assert extents["extmin"] == {"x": -5.0, "y": -5.0, "z": 0.0}
    assert extents["extmax"] == {"x": 420.0, "y": 297.0, "z": 0.0}
    assert extents["min"] == extents["extmin"]
    assert extents["max"] == extents["extmax"]
    assert detail["dxfversion"]

    # 图层
    walls = next(layer for layer in detail["layers"] if layer["name"] == "WALLS")
    assert walls["color"] == 7
    assert walls["linetype"] == "Continuous"
    assert walls["lineweight"] == 35
    assert walls["frozen"] is False
    assert walls["locked"] is False
    assert walls["off"] is False

    # 直线
    line = entities_of_type(detail, "LINE")[0]
    assert line["layer"] == "WALLS"
    assert line["layout"] == "Model"
    assert line["handle"]
    assert line["start"] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert line["end"] == {"x": 10.0, "y": 20.0, "z": 0.0}
    assert line["bbox"]["xmin"] == 0.0
    assert line["bbox"]["xmax"] == 10.0
    assert line["bbox"]["min"] == {"x": 0.0, "y": 0.0, "z": 0.0}

    # 多段线（含 bulge 与 closed）
    lw = entities_of_type(detail, "LWPOLYLINE")[0]
    assert lw["closed"] is True
    assert lw["points"] == [
        {"x": 0.0, "y": 0.0, "bulge": 0.5},
        {"x": 5.0, "y": 0.0, "bulge": 0.0},
        {"x": 5.0, "y": 5.0, "bulge": 0.0},
    ]

    # 圆与圆弧
    circle = entities_of_type(detail, "CIRCLE")[0]
    assert circle["center"] == {"x": 3.0, "y": 4.0, "z": 0.0}
    assert circle["radius"] == 2.5
    arc = entities_of_type(detail, "ARC")[0]
    assert arc["center"] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert arc["radius"] == 5.0
    assert arc["start_angle"] == 0.0
    assert arc["end_angle"] == 90.0

    # 文字
    text = entities_of_type(detail, "TEXT")[0]
    assert text["text"] == "HELLO"
    assert text["insert"] == {"x": 1.0, "y": 2.0, "z": 0.0}
    assert text["height"] == 2.5
    assert text["rotation"] == 15.0

    # 样条（拟合点样条）
    spline = entities_of_type(detail, "SPLINE")[0]
    assert spline["degree"] == 3
    assert spline["fit_point_count"] == 3
    assert spline["control_point_count"] == 0

    # 块插入与块定义
    insert = entities_of_type(detail, "INSERT")[0]
    assert insert["block"] == "DOOR"
    assert insert["insert"] == {"x": 10.0, "y": 10.0, "z": 0.0}
    assert insert["rotation"] == 30.0
    assert insert["xscale"] == 2.0
    assert insert["yscale"] == 1.0
    assert insert["zscale"] == 1.0
    assert insert["scales"] == {"x": 2.0, "y": 1.0, "z": 1.0}
    door = next(b for b in detail["blocks"] if b["name"] == "DOOR")
    assert door["entity_count"] == 1
    assert door["base_point"] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert door["is_xref"] is False

    # 尺寸标注：线性量测 10
    dimension = entities_of_type(detail, "DIMENSION")[0]
    assert dimension["dimtype"] == 160
    assert dimension["measurement"] == 10.0
    assert dimension["text"] == "<>"
    assert dimension["defpoint"] == {"x": 0.0, "y": 0.0, "z": 0.0}

    # 布局：模型空间与图纸空间，图纸空间实体按 layout 登记
    layouts = {item["name"]: item for item in detail["layouts"]}
    assert layouts["Model"]["kind"] == "modelspace"
    assert layouts["Model"]["is_modelspace"] is True
    assert layouts["Layout1"]["kind"] == "paperspace"
    assert layouts["Layout1"]["is_paperspace"] is True
    paper_lines = [e for e in entities_of_type(detail, "LINE") if e["layout"] == "Layout1"]
    assert len(paper_lines) == 1
    assert paper_lines[0]["start"] == {"x": 100.0, "y": 100.0, "z": 0.0}

    # 产物文件：index 为摘要（不含实体明细），每源文件含实体明细
    written_index = json.loads(
        (project / "analysis" / "drawings" / "index.json").read_text(encoding="utf-8")
    )
    assert written_index["summary"] == summary
    assert "entities" not in written_index["sources"][0]
    assert written_index["sources"][0]["entity_count"] == detail["entity_count"]
    detail_path = project / "analysis" / "drawings" / f"{detail['source_id']}.json"
    assert detail_path.is_file()
    written_detail = json.loads(detail_path.read_text(encoding="utf-8"))
    assert [e["entity_id"] for e in written_detail["entities"]] == [
        e["entity_id"] for e in detail["entities"]
    ]
    assert written_detail["units"] == {"code": 4, "name": "mm"}


@needs_ezdxf
def test_additional_entity_types(tmp_path) -> None:
    project = make_project(tmp_path)

    def build(doc, msp) -> None:
        msp.add_polyline2d([(0, 0), (1, 1), (2, 0)], close=True)
        msp.add_ellipse(center=(0, 0), major_axis=(5, 0), ratio=0.5, start_param=0, end_param=3.14159)
        msp.add_point((1, 2, 3))
        msp.add_mtext(
            "MTEXT hello",
            dxfattribs={"insert": (2, 3, 0), "char_height": 2.0, "rotation": 10},
        )
        hatch = msp.add_hatch(color=3)
        hatch.set_pattern_fill("ANSI31", scale=1.0)
        hatch.paths.add_polyline_path([(0, 0), (10, 0), (10, 10)], is_closed=True)
        msp.add_3dface([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)])
        msp.add_spline_control_frame([(0, 0), (1, 2), (3, 2), (4, 0)])

    make_dxf(project, build=build)
    index_inputs(project)
    report = extract_drawings(project)
    detail = report["sources"][0]
    assert report["errors"] == []

    polyline = entities_of_type(detail, "POLYLINE")[0]
    assert polyline["closed"] is True
    assert polyline["points"] == [
        {"x": 0.0, "y": 0.0, "z": 0.0},
        {"x": 1.0, "y": 1.0, "z": 0.0},
        {"x": 2.0, "y": 0.0, "z": 0.0},
    ]

    ellipse = entities_of_type(detail, "ELLIPSE")[0]
    assert ellipse["center"] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert ellipse["major_axis"] == {"x": 5.0, "y": 0.0, "z": 0.0}
    assert ellipse["ratio"] == 0.5
    assert ellipse["start"] == 0.0
    assert ellipse["end"] == pytest.approx(3.14159)

    point = entities_of_type(detail, "POINT")[0]
    assert point["location"] == {"x": 1.0, "y": 2.0, "z": 3.0}

    mtext = entities_of_type(detail, "MTEXT")[0]
    assert mtext["plain_text"] == "MTEXT hello"
    assert mtext["insert"] == {"x": 2.0, "y": 3.0, "z": 0.0}
    assert mtext["height"] == 2.0
    assert mtext["rotation"] == 10.0

    hatch = entities_of_type(detail, "HATCH")[0]
    assert hatch["pattern_name"] == "ANSI31"
    assert hatch["boundary_path_count"] == 1

    face = entities_of_type(detail, "3DFACE")[0]
    assert len(face["vertices"]) == 4
    assert face["vertices"][0] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert face["vertices"][2] == {"x": 1.0, "y": 1.0, "z": 0.0}

    spline = entities_of_type(detail, "SPLINE")[0]
    assert spline["degree"] == 3
    assert spline["control_point_count"] == 4
    assert spline["fit_point_count"] == 0


@needs_ezdxf
def test_nested_blocks_not_expanded_and_block_missing(tmp_path) -> None:
    project = make_project(tmp_path)

    def build(doc, msp) -> None:
        inner = doc.blocks.new(name="INNER")
        inner.add_circle((0, 0), radius=1)
        outer = doc.blocks.new(name="OUTER")
        outer.add_blockref("INNER", (0, 0, 0))
        outer.add_line((0, 0), (2, 2))
        msp.add_blockref("OUTER", (5, 5, 0))
        msp.add_blockref("MISSING_BLK", (9, 9, 0))

    make_dxf(project, build=build)
    index_inputs(project)
    report = extract_drawings(project)
    detail = report["sources"][0]

    blocks = {b["name"]: b for b in detail["blocks"]}
    assert blocks["INNER"]["entity_count"] == 1
    # OUTER 含 1 个 INSERT(INNER) + 1 条 LINE，只登记不展开
    assert blocks["OUTER"]["entity_count"] == 2

    inserts = entities_of_type(detail, "INSERT")
    assert [e["block"] for e in inserts] == ["OUTER", "MISSING_BLK"]
    # 模型空间只有两次 INSERT 引用，嵌套块内的圆没有被展开进实体明细
    assert entities_of_type(detail, "CIRCLE") == []
    assert detail["entity_count"] == 2

    missing_errors = [e for e in report["errors"] if e["code"] == "block_missing"]
    assert len(missing_errors) == 1
    assert missing_errors[0]["block"] == "MISSING_BLK"
    assert missing_errors[0]["handle"]
    missing_insert = inserts[1]
    assert missing_insert["block_missing"] is True
    assert any("block_missing" in note and "MISSING_BLK" in note for note in detail["notes"])
    assert report["status"] == "partial"


@needs_ezdxf
def test_xref_block_registered_not_expanded(tmp_path) -> None:
    project = make_project(tmp_path)

    def build(doc, msp) -> None:
        xref = doc.blocks.new(name="XREF1")
        xref.add_line((0, 0), (3, 3))
        block_entity = xref.block_record.block
        current = block_entity.dxf.get("flags") if block_entity.dxf.hasattr("flags") else 0
        block_entity.dxf.flags = (current or 0) | 8
        try:
            block_entity.dxf.xref_path = "external.dxf"
        except Exception:
            pass
        msp.add_blockref("XREF1", (7, 7, 0))

    make_dxf(project, build=build)
    index_inputs(project)
    report = extract_drawings(project)
    detail = report["sources"][0]

    xref_block = next(b for b in detail["blocks"] if b["name"] == "XREF1")
    assert xref_block["is_xref"] is True
    assert xref_block["entity_count"] == 1
    assert "XREF1" in detail["xrefs"]
    assert report["summary"]["xrefs"] >= 1
    assert any("xref" in note.lower() and "XREF1" in note for note in detail["notes"])

    insert = entities_of_type(detail, "INSERT")[0]
    assert insert["block"] == "XREF1"
    assert insert["is_xref"] is True
    # xref 块内的直线不展开到模型空间实体明细
    assert entities_of_type(detail, "LINE") == []


@needs_ezdxf
def test_unsupported_entities_registered_others_kept(tmp_path) -> None:
    project = make_project(tmp_path)

    def build(doc, msp) -> None:
        msp.add_line((0, 0), (4, 4))
        msp.add_ray((0, 0), (1, 0))
        msp.add_xline((0, 0), (0, 1))

    make_dxf(project, build=build)
    index_inputs(project)
    report = extract_drawings(project)
    detail = report["sources"][0]

    assert detail["unsupported_types"] == {"RAY": 1, "XLINE": 1}
    assert report["summary"]["unsupported_entities"] == 2
    types = [e["type"] for e in detail["entities"]]
    assert "LINE" in types
    assert "RAY" in types
    assert "XLINE" in types
    assert any("RAY" in note for note in detail["notes"])
    assert any("XLINE" in note for note in detail["notes"])
    # unsupported 只登记，不是错误
    assert report["errors"] == []
    assert report["status"] == "ok"
    line = entities_of_type(detail, "LINE")[0]
    assert line["end"] == {"x": 4.0, "y": 4.0, "z": 0.0}


@needs_ezdxf
def test_corrupt_dxf_recorded_others_continue(tmp_path) -> None:
    project = make_project(tmp_path)
    make_dxf(project, filename="good.dxf", build=lambda doc, msp: msp.add_line((0, 0), (1, 1)))
    bad = project / "input" / "bad.dxf"
    bad.write_text("this is not a dxf file\n", encoding="utf-8")
    index_inputs(project)

    report = extract_drawings(project)

    assert report["summary"]["sources"] == 2
    assert report["summary"]["entities"] >= 1
    assert report["status"] == "partial"
    unparseable = [e for e in report["errors"] if e["code"] == "unparseable"]
    assert len(unparseable) == 1
    assert unparseable[0]["path"] == "input/bad.dxf"
    bad_detail = detail_of(report, "input/bad.dxf")
    assert bad_detail["status"] == "error"
    assert bad_detail["entities"] == []
    good_detail = detail_of(report, "input/good.dxf")
    assert good_detail["status"] == "ok"
    assert entities_of_type(good_detail, "LINE")


@needs_ezdxf
def test_corrupt_after_indexing_recorded_unparseable(tmp_path) -> None:
    project = make_project(tmp_path)
    out = make_dxf(project, build=lambda doc, msp: msp.add_line((0, 0), (1, 1)))
    index_inputs(project)
    out.write_text("corrupted after indexing\n", encoding="utf-8")

    report = extract_drawings(project)

    assert report["summary"]["errors"] >= 1
    assert any(e["code"] == "unparseable" for e in report["errors"])


def test_backend_missing_is_explicit_error(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    monkeypatch.setattr(
        drawings_module,
        "drawing_backend_available",
        lambda: (False, "未安装 ezdxf: simulated missing"),
    )

    with pytest.raises(DrawingExtractionError) as excinfo:
        extract_drawings(project)

    assert excinfo.value.code == "backend_missing"
    assert "uv sync --extra ingest" in str(excinfo.value)
    assert not (project / "analysis" / "drawings" / "index.json").exists()


@needs_ezdxf
def test_index_missing_and_unknown_source(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(DrawingExtractionError) as excinfo:
        extract_drawings(project)
    assert excinfo.value.code == "index_missing"

    make_dxf(project, build=lambda doc, msp: msp.add_line((0, 0), (1, 1)))
    index_inputs(project)
    with pytest.raises(DrawingExtractionError) as excinfo:
        extract_drawings(project, sources=["input/nope.dxf"])
    assert excinfo.value.code == "unknown_source"


@needs_ezdxf
def test_sources_filter_by_path(tmp_path) -> None:
    project = make_project(tmp_path)
    make_dxf(project, filename="a.dxf", build=lambda doc, msp: msp.add_line((0, 0), (1, 1)))
    make_dxf(project, filename="b.dxf", build=lambda doc, msp: msp.add_circle((0, 0), radius=2))
    index_inputs(project)

    report = extract_drawings(project, sources=["input/b.dxf"])

    assert report["summary"]["sources"] == 1
    detail = report["sources"][0]
    assert detail["path"] == "input/b.dxf"
    assert entities_of_type(detail, "CIRCLE")


@needs_ezdxf
def test_units_metres_and_unknown(tmp_path) -> None:
    project = make_project(tmp_path)
    make_dxf(project, filename="m.dxf", units=6, build=lambda doc, msp: msp.add_line((0, 0), (1, 1)))
    make_dxf(project, filename="u.dxf", units=0, build=lambda doc, msp: msp.add_line((0, 0), (1, 1)))
    index_inputs(project)

    report = extract_drawings(project)

    metre = detail_of(report, "input/m.dxf")
    assert metre["units"] == {"code": 6, "name": "m"}
    unknown = detail_of(report, "input/u.dxf")
    assert unknown["units"]["name"] == "unknown"


@needs_ezdxf
def test_repeat_run_ids_stable(tmp_path) -> None:
    project = make_project(tmp_path)
    make_dxf(project, build=basic_build)
    index_inputs(project)

    first = extract_drawings(project)
    second = extract_drawings(project)

    first_ids = [e["entity_id"] for e in first["sources"][0]["entities"]]
    second_ids = [e["entity_id"] for e in second["sources"][0]["entities"]]
    assert first_ids == second_ids
    assert len(set(first_ids)) == len(first_ids)


@needs_ezdxf
def test_nan_coordinate_not_written_to_json(tmp_path) -> None:
    project = make_project(tmp_path)
    make_dxf(
        project,
        build=lambda doc, msp: msp.add_line((math.nan, 0), (1, 1)),
    )
    index_inputs(project)

    report = extract_drawings(project)
    detail = report["sources"][0]
    line = entities_of_type(detail, "LINE")[0]
    assert line["start"]["x"] is None
    assert line["start"]["y"] == 0.0
    assert line["bbox"] is None

    for rel in (f"{detail['source_id']}.json", "index.json"):
        raw = (project / "analysis" / "drawings" / rel).read_text(encoding="utf-8")
        assert "NaN" not in raw
        assert "Infinity" not in raw
        json.loads(raw)


@needs_ezdxf
def test_entity_failed_recorded_not_fatal(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)

    def build(doc, msp) -> None:
        msp.add_line((0, 0), (1, 1))
        msp.add_circle((0, 0), radius=2)

    make_dxf(project, build=build)
    index_inputs(project)

    original = drawings_module._entity_geometry

    def failing_geometry(entity, entity_type):
        if entity_type == "CIRCLE":
            raise ValueError("simulated geometry failure")
        return original(entity, entity_type)

    monkeypatch.setattr(drawings_module, "_entity_geometry", failing_geometry)
    report = extract_drawings(project)
    detail = report["sources"][0]

    failed = [e for e in report["errors"] if e["code"] == "entity_failed"]
    assert len(failed) == 1
    assert failed[0]["type"] == "CIRCLE"
    assert failed[0]["handle"]
    assert entities_of_type(detail, "LINE")
    circle = entities_of_type(detail, "CIRCLE")[0]
    assert "radius" not in circle
    assert report["status"] == "partial"


@needs_ezdxf
def test_cli_ingest_drawings_json_and_text(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    make_dxf(project, build=basic_build)

    rc = main(["ingest", "--project", str(project), "--drawings", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    assert data["drawings"]["sources"] == 1
    assert data["drawings"]["entities"] >= 9
    assert data["drawings"]["layers"] >= 3
    assert data["drawings"]["unsupported_entities"] == 0
    assert data["drawings"]["errors"] == 0
    assert (project / "analysis" / "drawings" / "index.json").is_file()

    rc = main(["ingest", "--project", str(project), "--drawings"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "图纸源 1 个" in out
    assert "实体" in out
    assert "图层" in out
    assert "unsupported 0 个" in out
    assert "错误 0 个" in out
    assert "analysis/drawings/index.json" in out


def test_cli_ingest_without_drawings_unchanged(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    (project / "input" / "notes.txt").write_text("补充说明：工期 420 日历天。", encoding="utf-8")

    rc = main(["ingest", "--project", str(project), "--json"])
    out = capsys.readouterr().out

    assert rc == 0
    data = json.loads(out)
    assert "drawings" not in data
    assert not (project / "analysis" / "drawings" / "index.json").exists()


def test_cli_backend_missing_returns_1(tmp_path, capsys, monkeypatch) -> None:
    project = make_project(tmp_path)
    (project / "input" / "notes.txt").write_text("补充说明。", encoding="utf-8")
    monkeypatch.setattr(
        drawings_module,
        "drawing_backend_available",
        lambda: (False, "未安装 ezdxf: simulated missing"),
    )

    rc = main(["ingest", "--project", str(project), "--drawings", "--json"])
    out = capsys.readouterr().out

    assert rc == 1
    payload = json.loads(out)
    assert payload["ok"] is False
    assert payload["code"] == "backend_missing"
    assert "uv sync --extra ingest" in payload["message"]


def test_doctor_lists_ezdxf_optional() -> None:
    assert OPTIONAL_MODULES["ezdxf"] == "DXF 读取（extra: ingest）"
    report = run_doctor()
    checks = {c["name"]: c for c in report["checks"]}
    assert "optional:ezdxf" in checks
    item = checks["optional:ezdxf"]
    assert item["required"] is False
    assert item["status"] in ("ok", "warn")
