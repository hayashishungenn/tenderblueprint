"""Phase 2 输入索引测试：PDF 文本层、扫描件、Office、DXF、未知格式与幂等。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.ingest.indexer import detect_type, index_inputs, source_id_for
from tenderblueprint.workflow.state import init_project, load_state

needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="索引测试")
    return tmp_path


def make_pdf_with_text(project: Path, text: str = "投标人应提供施工组织设计及进度计划。") -> Path:
    typ = project / "build" / "gen.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(
        '#set page(paper: "a4")\n#set text(font: ("SimSun", "Source Han Sans"), size: 12pt, lang: "zh")\n'
        + text
        + "\n",
        encoding="utf-8",
    )
    out = project / "input" / "tender.pdf"
    subprocess.run(
        ["typst", "compile", str(typ), str(out)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return out


def make_blank_pdf(project: Path) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    out = project / "input" / "scanned.pdf"
    with out.open("wb") as fh:
        writer.write(fh)
    return out


def test_detect_type_and_source_id(tmp_path) -> None:
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    assert detect_type(pdf) == "pdf"
    assert source_id_for("input/a.pdf").startswith("src-")
    assert source_id_for("input/a.pdf") == source_id_for("input/a.pdf")
    assert source_id_for("input/a.pdf") != source_id_for("input/b.pdf")


@needs_typst
def test_pdf_text_layer_and_state(tmp_path) -> None:
    project = make_project(tmp_path)
    make_pdf_with_text(project)
    txt = project / "input" / "notes.txt"
    txt.write_text("补充说明：工期 420 日历天。", encoding="utf-8")

    summary = index_inputs(project)
    assert summary["files"] == 2
    assert summary["by_type"]["pdf"] == 1
    by_path = {item["path"]: item for item in summary["sources"]}
    pdf_entry = by_path["input/tender.pdf"]
    assert pdf_entry["status"] == "text_layer"
    assert pdf_entry["page_count"] == 1
    assert pdf_entry["text_chars"] > 0
    text_file = project / pdf_entry["pages"][0]["text_path"]
    assert text_file.is_file()
    assert "施工组织设计" in text_file.read_text(encoding="utf-8")

    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    assert len(sources) == 2
    assert all(len(s["sha256"]) == 64 for s in sources)
    state = load_state(project)
    assert len(state["inputs"]) == 2
    assert all(item["sha256"] for item in state["inputs"])
    assert state["stages"]["ingest"]["status"] == "completed"
    assert state["status"] == "in_progress"
    assert (project / "analysis" / "index.json").is_file()


def test_blank_pdf_is_not_treated_as_read(tmp_path) -> None:
    project = make_project(tmp_path)
    make_blank_pdf(project)
    summary = index_inputs(project)
    entry = summary["sources"][0]
    assert entry["status"] == "scanned_or_no_text"
    assert entry["text_chars"] == 0
    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    assert sources[0]["status"] == "registered"


def test_docx_xlsx_dxf(tmp_path) -> None:
    pytest.importorskip("docx")
    pytest.importorskip("openpyxl")
    pytest.importorskip("ezdxf")
    project = make_project(tmp_path)

    import docx
    import ezdxf
    import openpyxl

    document = docx.Document()
    document.add_paragraph("技术标施工组织设计")
    document.save(project / "input" / "tender.docx")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["编码", "名称", "数量", "单位"])
    ws.append(["0301", "冷冻水管道", 120.5, "m"])
    wb.save(project / "input" / "boq.xlsx")

    dxf = ezdxf.new("R2010")
    msp = dxf.modelspace()
    msp.add_line((0, 0), (10, 0))
    dxf.saveas(project / "input" / "plan.dxf")

    summary = index_inputs(project)
    by_path = {item["path"]: item for item in summary["sources"]}
    assert by_path["input/tender.docx"]["status"] == "text_layer"
    assert by_path["input/tender.docx"]["text_chars"] > 0
    assert by_path["input/boq.xlsx"]["status"] == "text_layer"
    assert by_path["input/boq.xlsx"]["sheet_count"] == 1
    assert by_path["input/plan.dxf"]["status"] == "parsed"
    assert by_path["input/plan.dxf"]["entity_count"] == 1


def test_unsupported_dwg_is_recorded(tmp_path) -> None:
    project = make_project(tmp_path)
    (project / "input" / "drawing.dwg").write_bytes(b"AC1032 unknown binary")
    summary = index_inputs(project)
    assert summary["unparseable"]
    # S60.3：DWG 登记为自身类型 dwg（不再归 other），默认仍 unsupported；
    # 几何索引须 --drawings --convert-dwg（需本机转换器）。
    assert summary["unparseable"][0]["type"] == "dwg"
    assert summary["unparseable"][0]["status"] == "unsupported"
    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    assert sources[0]["status"] == "unparseable"
    assert sources[0]["type"] == "dwg"


@needs_typst
def test_rerun_is_idempotent(tmp_path) -> None:
    project = make_project(tmp_path)
    make_pdf_with_text(project)
    first = index_inputs(project)
    second = index_inputs(project)
    assert first["sources"][0]["source_id"] == second["sources"][0]["source_id"]
    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    assert len(sources) == 1
    assert len(load_state(project)["inputs"]) == 1


def test_deleted_input_marked_missing(tmp_path) -> None:
    project = make_project(tmp_path)
    txt = project / "input" / "a.txt"
    txt.write_text("内容", encoding="utf-8")
    index_inputs(project)
    txt.unlink()
    summary = index_inputs(project)
    assert summary["files"] == 0
    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    assert sources[0]["status"] == "missing"


def test_pptx_text_extraction(tmp_path) -> None:
    pytest.importorskip("pptx")
    project = make_project(tmp_path)
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "机电安装施工技术图册"
    prs.save(project / "input" / "visual.pptx")

    summary = index_inputs(project)
    entry = summary["sources"][0]
    assert entry["status"] == "text_layer"
    assert entry["slide_count"] == 1
    assert entry["text_chars"] > 0


needs_ocr = pytest.mark.skipif(
    not __import__("tenderblueprint.ingest.ocr", fromlist=["ocr_available"]).ocr_available()[0],
    reason="需要 tesseract(chi_sim) 与 pdftoppm",
)


def make_scan_png(project: Path) -> Path:
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw, ImageFont

    font_path = Path("C:/Windows/Fonts/simhei.ttf")
    if not font_path.exists():
        pytest.skip("缺少 SimHei 字体")
    img = Image.new("RGB", (1000, 300), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(font_path), 64)
    draw.text((40, 40), "机电安装施工组织设计", font=font, fill="black")
    draw.text((40, 150), "计划工期420日历天", font=font, fill="black")
    out = project / "input" / "scan.png"
    img.save(out)
    return out


@needs_ocr
def test_image_ocr(tmp_path) -> None:
    project = make_project(tmp_path)
    make_scan_png(project)
    summary = index_inputs(project, ocr=True)
    assert summary["ocr_items"] == 1
    entry = summary["sources"][0]
    assert entry["status"] == "ocr_text"
    assert entry["text_chars"] > 0
    text = (project / entry["text_path"]).read_text(encoding="utf-8")
    assert "机" in text or "电" in text


@needs_ocr
def test_scanned_pdf_ocr(tmp_path) -> None:
    project = make_project(tmp_path)
    png = make_scan_png(project)
    png_typ = project / "build" / "scan.typ"
    png_typ.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(png, png_typ.parent / "scan.png")
    png_typ.write_text(
        '#set page(paper: "a4", margin: 1.5cm)\n#image("scan.png", width: 100%)\n',
        encoding="utf-8",
    )
    subprocess.run(
        ["typst", "compile", str(png_typ), str(project / "input" / "scan.pdf")],
        check=True,
        capture_output=True,
        timeout=60,
    )
    summary = index_inputs(project, ocr=True)
    assert summary["ocr_pages"] >= 1
    pdf_entry = next(e for e in summary["sources"] if e["type"] == "pdf")
    assert pdf_entry["status"] == "ocr_text"
    assert pdf_entry["text_chars"] > 0
    text = (project / pdf_entry["pages"][0]["text_path"]).read_text(encoding="utf-8")
    assert "机" in text or "电" in text


def test_docx_style_extraction(tmp_path) -> None:
    pytest.importorskip("docx")
    project = make_project(tmp_path)
    import docx
    from docx.shared import Cm, Pt

    document = docx.Document()
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.left_margin = Cm(2.5)
    normal = document.styles["Normal"]
    normal.font.name = "SimSun"
    normal.font.size = Pt(10.5)
    heading = document.styles["Heading 1"]
    heading.font.name = "SimHei"
    heading.font.size = Pt(16)
    heading.font.bold = True
    document.add_heading("工程概况", level=1)
    document.add_paragraph("合成正文")
    document.save(project / "input" / "styled.docx")

    summary = index_inputs(project)
    entry = summary["sources"][0]
    assert "style_path" in entry
    style = json.loads((project / entry["style_path"]).read_text(encoding="utf-8"))
    assert style["sections"][0]["page_width_cm"] == 21.0
    assert style["sections"][0]["margin_top_cm"] == 2.5
    assert style["styles"]["Normal"]["font_name"] == "SimSun"
    assert style["styles"]["Heading 1"]["size_pt"] == 16.0
    assert style["styles"]["Heading 1"]["bold"] is True


def test_pptx_style_extraction(tmp_path) -> None:
    pytest.importorskip("pptx")
    project = make_project(tmp_path)
    from pptx import Presentation
    from pptx.util import Cm, Pt

    prs = Presentation()
    prs.slide_width = Cm(33.867)
    prs.slide_height = Cm(19.05)
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "机电安装图册"
    slide.shapes.title.text_frame.paragraphs[0].runs[0].font.size = Pt(24)
    slide.shapes.title.text_frame.paragraphs[0].runs[0].font.name = "SimHei"
    prs.save(project / "input" / "visual.pptx")

    summary = index_inputs(project)
    entry = summary["sources"][0]
    assert "style_path" in entry
    style = json.loads((project / entry["style_path"]).read_text(encoding="utf-8"))
    assert style["slide_width_cm"] == 33.87
    assert style["slide_height_cm"] == 19.05
    assert style["slides"] == 1
    assert "SimHei|24.0" in style["font_samples"][0]["font_size"]
