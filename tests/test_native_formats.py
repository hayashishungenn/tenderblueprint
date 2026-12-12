"""Phase 11 原生格式测试：DOCX/PPTX/DXF 生成→读回对账、模板模式、
畸形输入拒绝、DXF audit 与 measurement_allowed、MSPDI 四类依赖码、XER 往返。

全部为合成数据，不含真实项目名/私有路径。目标软件（Word/PowerPoint/
AutoCAD/MS Project/P6）打开验证未执行，登记为 pending，见 ADR-0049。
"""

from __future__ import annotations

import importlib.util
import struct
import zlib
from pathlib import Path

import pytest

needs_docx = pytest.mark.skipif(importlib.util.find_spec("docx") is None, reason="需要 python-docx（extra: ingest/dev）")
needs_pptx = pytest.mark.skipif(importlib.util.find_spec("pptx") is None, reason="需要 python-pptx（extra: ingest/dev）")
needs_ezdxf = pytest.mark.skipif(importlib.util.find_spec("ezdxf") is None, reason="需要 ezdxf（extra: ingest/dev）")


def _tiny_png_bytes() -> bytes:
    """内存合成 1x1 PNG（不依赖外部图片文件）。"""
    def chunk(tag: bytes, data: bytes) -> bytes:
        out = struct.pack(">I", len(data)) + tag + data
        out += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = b"\x00\xff\x00\x00"
    idat = zlib.compress(raw)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------

DOCX_BLOCKS = [
    {"kind": "heading", "level": 1, "text": "施工组织设计（合成示例）"},
    {"kind": "heading", "level": 2, "text": "工程概况"},
    {"kind": "paragraph", "text": "本示例仅用于格式往返验证，不代表任何真实工程。"},
    {"kind": "heading", "level": 3, "text": "进度安排"},
    {"kind": "list", "style": "bullet", "items": ["第一步：合成准备", "第二步：合成安装"]},
    {"kind": "list", "style": "numbered", "items": ["质检甲", "质检乙"]},
    {
        "kind": "table",
        "header": ["序号", "任务", "工期(天)"],
        "rows": [["1", "准备", "3"], ["2", "安装", "5"]],
        "caption": "表1 进度表（合成）",
    },
    {"kind": "image", "image_bytes": _tiny_png_bytes(), "caption": "图1 示意图（合成）", "width_cm": 5},
]


@needs_docx
def test_docx_generate_inspect_roundtrip(tmp_path: Path) -> None:
    from tenderblueprint.interchange.docx_native import inspect_docx, write_docx

    out = tmp_path / "out.docx"
    report = write_docx(
        DOCX_BLOCKS,
        out,
        options={"header_text": "合成页眉", "footer_text": "合成页脚", "page_number": True},
    )
    assert out.exists()
    assert report["heading_count"] == 3
    assert [h["level"] for h in report["headings"]] == [1, 2, 3]
    assert report["headings"][0]["text"] == "施工组织设计（合成示例）"
    assert report["table_count"] == 1
    table = report["tables"][0]
    assert table["rows"] == 3 and table["cols"] == 3
    assert table["header"] == ["序号", "任务", "工期(天)"]
    assert table["grid"][2] == ["2", "安装", "5"]
    assert report["image_count"] == 1
    # A4
    assert report["sections"][0]["page_width_cm"] == pytest.approx(21.0, abs=0.1)
    assert report["sections"][0]["page_height_cm"] == pytest.approx(29.7, abs=0.1)
    assert report["header_text"] == "合成页眉"
    assert "合成页脚" in report["footer_text"]
    assert report["has_page_number_field"] is True
    texts = [p["text"] for p in report["paragraphs"]]
    assert "图1 示意图（合成）" in texts
    assert "表1 进度表（合成）" in texts

    again = inspect_docx(out)
    assert again["paragraph_count"] == report["paragraph_count"]


@needs_docx
def test_docx_long_table(tmp_path: Path) -> None:
    from tenderblueprint.interchange.docx_native import write_docx

    rows = [[str(i), f"任务{i}"] for i in range(60)]
    out = tmp_path / "long.docx"
    report = write_docx(
        [{"kind": "table", "header": ["序号", "任务"], "rows": rows}], out
    )
    assert report["tables"][0]["rows"] == 61
    assert report["tables"][0]["grid"][-1] == ["59", "任务59"]


@needs_docx
def test_docx_template_mode(tmp_path: Path) -> None:
    from tenderblueprint.interchange.docx_native import DocxNativeError, write_docx

    # 先造一个带页眉的模板底本
    template = tmp_path / "tpl.docx"
    write_docx(
        [{"kind": "paragraph", "text": "模板原有段落"}],
        template,
        options={"header_text": "模板页眉保留"},
    )
    out = tmp_path / "from_tpl.docx"
    report = write_docx(
        [{"kind": "heading", "level": 1, "text": "追加标题"}],
        out,
        template_path=template,
    )
    texts = [p["text"] for p in report["paragraphs"]]
    assert "模板原有段落" in texts
    assert "追加标题" in texts
    assert report["header_text"] == "模板页眉保留"

    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([{"kind": "paragraph", "text": "x"}], tmp_path / "x.docx", template_path=tmp_path / "nope.docx")
    assert excinfo.value.code == "template_missing"

    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([{"kind": "paragraph", "text": "x"}], tmp_path / "x2.docx", template_path=bad)
    assert excinfo.value.code == "template_invalid"


@needs_docx
def test_docx_rejects_malformed(tmp_path: Path) -> None:
    from tenderblueprint.interchange.docx_native import DocxNativeError, write_docx

    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([], tmp_path / "a.docx")
    assert excinfo.value.code == "invalid_blocks"

    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([{"kind": "unknown", "text": "x"}], tmp_path / "a.docx")
    assert excinfo.value.code == "unsupported_block_kind"

    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([{"kind": "heading", "level": 9, "text": "x"}], tmp_path / "a.docx")
    assert excinfo.value.code == "invalid_heading_level"

    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([{"kind": "table", "header": ["a", "b"], "rows": [["1"]]}], tmp_path / "a.docx")
    assert excinfo.value.code == "invalid_table"

    with pytest.raises(DocxNativeError) as excinfo:
        write_docx([{"kind": "image", "path": str(tmp_path / "missing.png")}], tmp_path / "a.docx")
    assert excinfo.value.code == "image_missing"


# ---------------------------------------------------------------------------
# PPTX
# ---------------------------------------------------------------------------

PPTX_SLIDES = [
    {"title": "合成项目汇报", "subtitle": "格式往返示例（合成数据）"},
    {"title": "进度安排", "body": ["第一步：合成准备", "第二步：合成安装"]},
    {
        "title": "资源表",
        "table": {"header": ["序号", "任务"], "rows": [["1", "准备"], ["2", "安装"]]},
    },
    {"title": "示意图", "image_bytes": _tiny_png_bytes(), "image_caption": "示意图（合成）"},
]


@needs_pptx
def test_pptx_generate_inspect_roundtrip(tmp_path: Path) -> None:
    from tenderblueprint.interchange.pptx_native import inspect_pptx, write_pptx

    out = tmp_path / "out.pptx"
    report = write_pptx(PPTX_SLIDES, out)
    assert out.exists()
    assert report["slide_count"] == 4
    # 16:9：宽高比约 16:9
    assert report["slide_width_cm"] / report["slide_height_cm"] == pytest.approx(16 / 9, rel=0.02)
    assert report["image_count"] == 1
    assert report["table_count"] == 1
    all_text = "\n".join(t for s in report["slides"] for t in s["texts"])
    assert "合成项目汇报" in all_text
    assert "第一步：合成准备" in all_text
    assert "1 / 4" in all_text  # 静态页码
    assert report["slides"][2]["tables"][0]["grid"][0] == ["序号", "任务"]
    assert all(s["layout"] for s in report["slides"])

    again = inspect_pptx(out)
    assert again["slide_count"] == 4


@needs_pptx
def test_pptx_template_mode_and_rejects(tmp_path: Path) -> None:
    from tenderblueprint.interchange.pptx_native import PptxNativeError, write_pptx

    template = tmp_path / "tpl.pptx"
    write_pptx([{"title": "模板页", "body": ["原有内容"]}], template)
    out = tmp_path / "from_tpl.pptx"
    report = write_pptx([{"title": "新增页", "body": ["追加内容"]}], out, template_path=template)
    assert report["slide_count"] == 2
    all_text = "\n".join(t for s in report["slides"] for t in s["texts"])
    assert "模板页" in all_text and "新增页" in all_text

    with pytest.raises(PptxNativeError) as excinfo:
        write_pptx([{"title": "x"}], tmp_path / "a.pptx", template_path=tmp_path / "nope.pptx")
    assert excinfo.value.code == "template_missing"

    bad = tmp_path / "bad.pptx"
    bad.write_bytes(b"junk")
    with pytest.raises(PptxNativeError) as excinfo:
        write_pptx([{"title": "x"}], tmp_path / "a.pptx", template_path=bad)
    assert excinfo.value.code == "template_invalid"

    with pytest.raises(PptxNativeError) as excinfo:
        write_pptx([{"title": "x", "image_path": str(tmp_path / "missing.png")}], tmp_path / "a.pptx")
    assert excinfo.value.code == "image_missing"

    with pytest.raises(PptxNativeError) as excinfo:
        write_pptx([{"table": {"header": ["a", "b"], "rows": [["1"]]}}], tmp_path / "a.pptx")
    assert excinfo.value.code == "invalid_table"


# ---------------------------------------------------------------------------
# DXF
# ---------------------------------------------------------------------------

DXF_ENTITIES = [
    {"type": "zone", "rect": [[0, 0], [4000, 3000]], "label": "合成A区", "layer": "ZONES", "color": 2},
    {"type": "line", "start": [0, 0], "end": [4000, 3000], "layer": "WALLS"},
    {"type": "rectangle", "corner1": [500, 500], "corner2": [1500, 1200], "layer": "WALLS"},
    {"type": "circle", "center": [3000, 2000], "radius": 400, "layer": "EQUIPMENT"},
    {"type": "text", "text": "合成示意（勿计量）", "insert": [600, 600], "height": 250, "layer": "TEXT"},
    {"type": "lwpolyline", "points": [[0, 3000], [2000, 3000], [2000, 3500]], "close": False, "layer": "WALLS"},
]


@needs_ezdxf
def test_dxf_generate_inspect_roundtrip(tmp_path: Path) -> None:
    from tenderblueprint.interchange.dxf_native import inspect_dxf, write_dxf

    out = tmp_path / "out.dxf"
    report = write_dxf(
        DXF_ENTITIES,
        out,
        layers=[{"name": "WALLS", "color": 7}, {"name": "ZONES", "color": 2}],
    )
    assert out.exists()
    assert report["units"] == {"code": 4, "name": "mm"}
    assert report["audit_error_count"] == 0
    # zone 展开为 LWPOLYLINE+TEXT：实体总数 = 5 + zone的2 = 7
    assert report["entity_count"] == 7
    assert report["entities_by_type"]["LINE"] == 1
    assert report["entities_by_type"]["CIRCLE"] == 1
    assert "WALLS" in report["layers"] and "ZONES" in report["layers"]
    texts = [e.get("text") for e in report["entities"] if e["type"] == "TEXT"]
    assert "合成A区" in texts and "合成示意（勿计量）" in texts
    # measurement_allowed 语义：示意数据恒 unverified/false
    assert report["scale"]["measurement_allowed"] is False
    assert report["scale"]["status"] == "unverified"

    again = inspect_dxf(out)
    assert again["entity_count"] == report["entity_count"]
    assert again["scale"]["measurement_allowed"] is False


@needs_ezdxf
def test_dxf_measurement_gate_and_rejects(tmp_path: Path) -> None:
    from tenderblueprint.interchange.dxf_native import DxfNativeError, write_dxf

    # 无标定证据不得宣称可计量
    with pytest.raises(DxfNativeError) as excinfo:
        write_dxf(DXF_ENTITIES, tmp_path / "a.dxf", measurement_allowed=True)
    assert excinfo.value.code == "measurement_not_allowed"

    # 给出证据后 writer 报告标记 verified_by_caller_evidence，
    # 但 DXF 文件本身读回仍为 unverified（文件不含标定证据）
    report = write_dxf(
        DXF_ENTITIES, tmp_path / "b.dxf",
        measurement_allowed=True, calibration_evidence="合成测试标定记录（仅测试）",
    )
    assert report["writer_scale"]["measurement_allowed"] is True
    assert report["scale"]["measurement_allowed"] is False

    with pytest.raises(DxfNativeError) as excinfo:
        write_dxf([{"type": "hatch"}], tmp_path / "c.dxf")
    assert excinfo.value.code == "unsupported_entity_type"

    with pytest.raises(DxfNativeError) as excinfo:
        write_dxf([{"type": "line", "start": [0, 0], "end": [float("inf"), 1]}], tmp_path / "d.dxf")
    assert excinfo.value.code == "invalid_entity"

    with pytest.raises(DxfNativeError) as excinfo:
        write_dxf(DXF_ENTITIES, tmp_path / "e.dxf", units="m")
    assert excinfo.value.code == "unsupported_units"

    with pytest.raises(DxfNativeError) as excinfo:
        write_dxf([], tmp_path / "f.dxf")
    assert excinfo.value.code == "invalid_entities"


# ---------------------------------------------------------------------------
# MSPDI 四类依赖码裁决（SF=2、SS=3）+ LinkLag/LagFormat 一致性
# ---------------------------------------------------------------------------

def test_mspdi_dependency_codes_adjudicated() -> None:
    from tenderblueprint.interchange.mspdi import (
        DEPENDENCY_TYPE_CODES,
        activities_to_mspdi,
        mspdi_to_internal,
    )

    # MPXJ RelationType 与 kindoflost/mspdi（MIT）一致：FF=0, FS=1, SF=2, SS=3
    assert DEPENDENCY_TYPE_CODES == {"FF": 0, "FS": 1, "SF": 2, "SS": 3}

    activities = [
        {"id": "A", "name": "甲", "duration_days": 2},
        {
            "id": "B",
            "name": "乙",
            "duration_days": 2,
            "predecessors": [
                {"id": "A", "type": "FS", "lag_days": 1},
                {"id": "A", "type": "SS", "lag_days": 0},
                {"id": "A", "type": "FF", "lag_days": -1},
                {"id": "A", "type": "SF", "lag_days": 2},
            ],
        },
    ]
    xml_text = activities_to_mspdi(activities, [])
    # 原始 Type 码断言（不靠自产自读）：四类各出现一次，SS=3、SF=2
    for code in (0, 1, 2, 3):
        assert f"<Type>{code}</Type>" in xml_text
    # LinkLag 与 LagFormat 一致：1天=4800、-1天=-4800、2天=9600，LagFormat=7（天）
    assert "<LinkLag>4800</LinkLag>" in xml_text
    assert "<LinkLag>-4800</LinkLag>" in xml_text
    assert "<LinkLag>9600</LinkLag>" in xml_text
    assert xml_text.count("<LagFormat>7</LagFormat>") == 4

    parsed = mspdi_to_internal(xml_text)
    deps = {(d["type"], d["lag_days"]) for d in parsed["activities"][1]["predecessors"]}
    assert deps == {("FS", 1), ("SS", 0), ("FF", -1), ("SF", 2)}


def _handwritten_mspdi_dep(type_code: int) -> str:
    """独立手写夹具（不经本模块导出）：B 以给定 Type 码依赖 A。"""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Project xmlns="http://schemas.microsoft.com/project"><Tasks>'
        "<Task><UID>1</UID><Name>甲</Name><Duration>PT8H0M0S</Duration><Milestone>0</Milestone></Task>"
        "<Task><UID>2</UID><Name>乙</Name><Duration>PT8H0M0S</Duration><Milestone>0</Milestone>"
        f"<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>{type_code}</Type>"
        "<LinkLag>0</LinkLag><LagFormat>7</LagFormat></PredecessorLink></Task>"
        "</Tasks><Resources></Resources><Assignments></Assignments></Project>"
    )


@pytest.mark.parametrize(
    ("type_code", "expected"),
    [(0, "FF"), (1, "FS"), (2, "SF"), (3, "SS")],
)
def test_mspdi_import_handwritten_type_codes(type_code: int, expected: str) -> None:
    from tenderblueprint.interchange.mspdi import mspdi_to_internal

    parsed = mspdi_to_internal(_handwritten_mspdi_dep(type_code))
    deps = parsed["activities"][1]["predecessors"]
    assert deps == [{"id": "1", "type": expected, "lag_days": 0}]


# ---------------------------------------------------------------------------
# XER 自往返（与 test_xer.py 既有覆盖互补，本文件只做最小对账）
# ---------------------------------------------------------------------------

def test_xer_self_roundtrip_four_dependency_types() -> None:
    from tenderblueprint.interchange.xer import activities_to_xer, xer_to_internal

    activities = [
        {"id": "A", "name": "甲", "duration_days": 2},
        {
            "id": "B",
            "name": "乙",
            "duration_days": 3,
            "predecessors": [
                {"id": "A", "type": "FS", "lag_days": 1},
                {"id": "A", "type": "SS", "lag_days": 0},
                {"id": "A", "type": "FF", "lag_days": -1},
                {"id": "A", "type": "SF", "lag_days": 2},
            ],
        },
    ]
    text = activities_to_xer(activities, [])
    for token in ("PR_FS", "PR_SS", "PR_FF", "PR_SF"):
        assert token in text
    parsed = xer_to_internal(text)
    by_id = {item["id"]: item for item in parsed["activities"]}
    deps = {(d["id"], d["type"], d["lag_days"]) for d in by_id["B"].get("predecessors", [])}
    assert deps == {
        ("A", "FS", 1), ("A", "SS", 0), ("A", "FF", -1), ("A", "SF", 2),
    }
