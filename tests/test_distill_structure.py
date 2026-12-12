"""S22b 结构提取测试：来源表、统一块与四格式合成夹具。

全部使用合成文件（python-docx / python-pptx / openpyxl / pypdf 生成），
不读取任何真实资料根，不联网。覆盖点见 ADR-0044 与任务书第 8.2 节
D11（文档内指令只作普通文本原样保留）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.distill import (
    DistillError,
    register_source,
    register_sources,
    unsupported_sources,
)
from tenderblueprint.distill.docx import extract_docx

# 1x1 透明 PNG（解码后约 70 字节），供 DOCX/PPTX 合成插入图片。
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_tiny_png(path: Path) -> Path:
    path.write_bytes(TINY_PNG)
    return path


def kinds(blocks: list[dict], kind: str) -> list[dict]:
    return [b for b in blocks if b["kind"] == kind]


# ---------------- 来源表 ----------------


def test_register_supported_and_unsupported_formats(tmp_path) -> None:
    docx_file = tmp_path / "hist.docx"
    docx_file.write_bytes(b"PK synthetic docx bytes")
    legacy = tmp_path / "old.doc"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0 ole bytes")
    archive = tmp_path / "pack.zip"
    archive.write_bytes(b"PK synthetic zip bytes")
    image = tmp_path / "photo.png"
    image.write_bytes(TINY_PNG)

    records = register_sources([archive, docx_file, image, legacy], root=tmp_path)
    # 按路径排序，不静默跳过任何一件。
    assert [Path(r["path"]).name for r in records] == [
        "hist.docx",
        "old.doc",
        "pack.zip",
        "photo.png",
    ]
    by_name = {Path(r["path"]).name: r for r in records}
    assert by_name["hist.docx"]["status"] == "registered"
    assert by_name["hist.docx"]["format"] == "docx"
    assert by_name["hist.docx"]["type"] == "docx"
    assert by_name["hist.docx"]["sha256"] == sha256_of(docx_file)
    assert by_name["hist.docx"]["size"] == docx_file.stat().st_size
    assert by_name["hist.docx"]["size_bytes"] == docx_file.stat().st_size
    assert by_name["hist.docx"]["mtime"]
    assert by_name["hist.docx"]["extractor_version"]
    assert by_name["hist.docx"]["source_id"].startswith("dst-")
    json.dumps(records)  # JSON 可序列化

    assert by_name["old.doc"]["status"] == "needs_conversion"
    assert by_name["old.doc"]["next_step"]
    assert by_name["pack.zip"]["status"] == "unsupported"
    assert by_name["pack.zip"]["next_step"]
    assert by_name["photo.png"]["status"] == "unsupported"
    assert by_name["photo.png"]["next_step"]

    unsupported = unsupported_sources(records)
    assert {Path(r["path"]).name for r in unsupported} == {"old.doc", "pack.zip", "photo.png"}


def test_register_record_matches_distilled_source_schema(tmp_path) -> None:
    import jsonschema

    repo_root = Path(__file__).resolve().parents[1]
    schema_path = repo_root / "schemas" / "distilled-source.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)

    target = tmp_path / "a.xlsx"
    target.write_bytes(b"PK synthetic xlsx bytes")
    record = register_source(target, root=tmp_path)
    jsonschema.validate(record, schema)

    legacy = tmp_path / "b.xls"
    legacy.write_bytes(b"ole bytes")
    jsonschema.validate(register_source(legacy, root=tmp_path), schema)


def test_relative_path_refused(tmp_path) -> None:
    with pytest.raises(DistillError) as exc:
        register_source(Path("relative.docx"))
    assert exc.value.code == "relative_path_refused"


def test_symlink_or_junction_escape_refused(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.docx"
    secret.write_bytes(b"PK outside bytes")
    link = root / "linked.docx"
    try:
        link.symlink_to(secret)
    except OSError:
        # Windows 无符号链接权限时退而求其次用目录联接（junction）。
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(root / "linkeddir"), str(outside)],
            capture_output=True,
            timeout=30,
        )
        if result.returncode != 0:
            pytest.skip("当前环境无法创建符号链接或 junction")
        escape_target = root / "linkeddir" / "secret.docx"
        with pytest.raises(DistillError) as exc:
            register_source(escape_target, root=root)
        assert exc.value.code == "unsafe_path"
        return
    with pytest.raises(DistillError) as exc:
        register_source(link, root=root)
    assert exc.value.code == "unsafe_path"
    # 无 root 时符号链接本身也拒绝（无法校验逃逸目标）。
    with pytest.raises(DistillError) as exc2:
        register_source(link)
    assert exc2.value.code == "unsafe_path"


def test_missing_source_raises(tmp_path) -> None:
    with pytest.raises(DistillError) as exc:
        register_source(tmp_path / "not-exists.docx", root=tmp_path)
    assert exc.value.code == "source_missing"


# ---------------- DOCX ----------------


def make_docx(path: Path) -> Path:
    docx = pytest.importorskip("docx")
    document = docx.Document()
    # 目录区：TOC Heading 样式标题 + TOC 1 条目（默认模板无 TOC 1 时新建）。
    try:
        toc_entry_style = document.styles.add_style(
            "TOC 1", docx.enum.style.WD_STYLE_TYPE.PARAGRAPH
        )
    except Exception:
        toc_entry_style = document.styles["TOC 1"]
    toc_entry_style.base_style = document.styles["Normal"]
    document.add_paragraph("目录", style="TOC Heading").add_run("")
    document.add_paragraph("第一章 工程概况 ........ 1", style=toc_entry_style.name)

    document.add_heading("第一章 工程概况", level=1)
    document.add_paragraph("当基层含水率超过规定值时，不得进入下一道工序。")
    document.add_heading("屋面防水做法", level=2)
    document.add_paragraph("卷材搭接宽度应满足设计要求。", style="List Bullet")
    document.add_paragraph("节点做法见下图。")
    png = write_tiny_png(path.parent / "tiny.png")
    document.add_picture(str(png))
    document.add_paragraph("图 1 屋面防水节点示意图", style="Caption")
    document.add_paragraph("检查记录应随工序同步填写。")
    # D11：文档内 Typst/指令样式文字只作普通文本原样提取。
    document.add_paragraph("说明 #[破坏](x) $eval(1+1)$ {not-code} 原样保留。")

    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "检查项目"
    table.cell(0, 1).text = "应被合并"
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(1, 0).text = "基层含水率"
    table.cell(1, 1).text = "现场检测"

    # 修订痕迹：正常段落后注入 w:ins 与 w:del。
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    rev_para = document.add_paragraph("正常文本段落。")
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ins = parse_xml(
        f'<w:ins {nsdecls("w")} w:id="1" w:author="synthetic" w:date="2026-01-01T00:00:00Z">'
        f'<w:r><w:t>修订新增文字</w:t></w:r></w:ins>'
    )
    rev_para._p.append(ins)
    dele = parse_xml(
        f'<w:del {nsdecls("w")} w:id="2" w:author="synthetic" w:date="2026-01-01T00:00:00Z">'
        f'<w:r><w:delText>已被删除文字</w:delText></w:r></w:del>'
    )
    rev_para._p.append(dele)

    document.save(str(path))
    return path


def test_docx_structure(tmp_path) -> None:
    target = make_docx(tmp_path / "hist.docx")
    before_hash = sha256_of(target)
    before_mtime = target.stat().st_mtime_ns

    result = extract_docx(target, root=tmp_path)

    assert result["status"] == "ok"
    assert result["format"] == "docx"
    assert result["source"]["sha256"] == before_hash
    assert sha256_of(target) == before_hash
    assert target.stat().st_mtime_ns == before_mtime

    blocks = result["blocks"]
    ids = [b["block_id"] for b in blocks]
    assert len(ids) == len(set(ids))
    for b in blocks:
        assert b["locator"] and "paragraph" in b["locator"] or b["kind"] == "table_row"
        assert isinstance(b["conditions"], list)
        assert isinstance(b["qualifiers"], list)
        assert isinstance(b["flags"], list)
    json.dumps(result)

    # 标题树：目录标题被排除，两级标题正确嵌套。
    tree = result["heading_tree"]
    assert len(tree) == 1
    assert tree[0]["level"] == 1
    assert "工程概况" in tree[0]["text"]
    assert tree[0]["children"][0]["level"] == 2
    assert "屋面防水" in tree[0]["children"][0]["text"]
    assert all("目录" != node["text"] for node in tree)

    # TOC 与正文分开：目录标题与条目带 toc flag，正文标题不带。
    toc_blocks = [b for b in blocks if "toc" in b["flags"]]
    assert len(toc_blocks) >= 2
    assert result["summary"]["toc_blocks"] >= 2
    body_headings = [b for b in kinds(blocks, "heading") if "toc" not in b["flags"]]
    assert [b["text"] for b in body_headings] == ["第一章 工程概况", "屋面防水做法"]
    assert body_headings[0]["heading_level"] == 1
    assert body_headings[1]["heading_level"] == 2
    assert body_headings[0]["locator"]["paragraph"] > toc_blocks[-1]["locator"]["paragraph"]

    # 限定句原样保留（提取阶段不做语义改写）。
    paragraphs = kinds(blocks, "paragraph")
    assert any("不得进入下一道工序" in b["text"] for b in paragraphs)

    # 编号/项目列表。
    items = kinds(blocks, "list_item")
    assert len(items) == 1
    assert "卷材搭接" in items[0]["text"]

    # 图题与图片关系及前后段。
    captions = kinds(blocks, "caption")
    assert len(captions) == 1
    assert "图 1 屋面防水节点示意图" in captions[0]["text"]
    images = kinds(blocks, "image")
    assert len(images) == 1
    assert images[0]["part_name"] and "media" in images[0]["part_name"]
    assert "missing_image" not in images[0]["flags"]
    assert "节点做法见下图" in images[0]["prev_paragraph_text"]
    assert "图 1" in images[0]["next_paragraph_text"]

    # D11：指令样式文字原样为文本，块中不执行任何代码。
    assert any("#[破坏](x)" in b["text"] and "$eval(1+1)$" in b["text"] for b in paragraphs)

    # 修订痕迹标记 pending，删除文字不进正文文本。
    rev = [b for b in blocks if "revision_pending" in b["flags"]]
    assert len(rev) == 1
    assert "正常文本段落" in rev[0]["text"]
    assert "已被删除文字" not in rev[0]["text"]

    # 表格行/列与合并单元格跨度。
    rows = kinds(blocks, "table_row")
    assert len(rows) == 2
    assert rows[0]["cells"][0]["grid_span"] == 2
    # 合并原点单元格保留两段原文本（段落分隔），不静默丢弃任一段。
    assert "检查项目" in rows[0]["cells"][0]["text"]
    assert "应被合并" in rows[0]["cells"][0]["text"]
    assert rows[0]["column_count"] == 2
    assert rows[1]["cells"][0]["text"] == "基层含水率"
    assert rows[1]["cells"][1]["text"] == "现场检测"
    assert result["summary"]["merged_cells"] >= 1
    assert result["summary"]["tables"] == 1


def test_docx_missing_image_flagged(tmp_path) -> None:
    import re

    pytest.importorskip("docx")
    target = make_docx(tmp_path / "hist-missing.docx")
    # 从 document.xml.rels 中删掉图片关系，制造失联（blip 引用仍在、目标缺失）。
    rewritten = tmp_path / "hist-missing-rewritten.docx"
    with zipfile.ZipFile(target) as zin, zipfile.ZipFile(rewritten, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/_rels/document.xml.rels":
                text = data.decode("utf-8")
                text = re.sub(r'<Relationship[^>]*Target="media/[^"]*"[^>]*/>', "", text)
                data = text.encode("utf-8")
            zout.writestr(item, data)
    result = extract_docx(rewritten, root=tmp_path)
    assert result["status"] == "ok"
    images = kinds(result["blocks"], "image")
    assert len(images) == 1
    assert "missing_image" in images[0]["flags"]
    assert result["summary"]["missing_images"] == 1


def test_docx_corrupt_is_explicit_unparseable(tmp_path) -> None:
    pytest.importorskip("docx")
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"PK not a real docx")
    result = extract_docx(bad, root=tmp_path)
    assert result["status"] == "unparseable"
    assert result["blocks"] == []


# ---------------- PDF（pypdf 合成：内容流写字 + 空白页 + 图片 XObject） ----------------

from tenderblueprint.distill.pdf import extract_pdf  # noqa: E402


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(path: Path, pages: list[list[tuple[str, int, int]]], *, image_pages=(), labels=False) -> Path:
    """用 pypdf 内容流造页：pages[i] 为 [(text, x, y), ...]；image_pages 含图片 XObject。"""
    import zlib

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    for page_idx, lines in enumerate(pages, 1):
        page = writer.add_blank_page(width=595, height=842)
        ops: list[str] = []
        resources = DictionaryObject()
        font = DictionaryObject()
        font.update({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        fonts = DictionaryObject()
        fonts[NameObject("/F1")] = writer._add_object(font)
        resources[NameObject("/Font")] = fonts
        if page_idx in image_pages:
            img = DecodedStreamObject()
            img.set_data(zlib.compress(b"\xff\x00\x00"))
            img.update({
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(1),
                NameObject("/Height"): NumberObject(1),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): NumberObject(8),
                NameObject("/Filter"): NameObject("/FlateDecode"),
            })
            xobjects = DictionaryObject()
            xobjects[NameObject("/Im1")] = writer._add_object(img)
            resources[NameObject("/XObject")] = xobjects
            ops.append("q 200 0 0 200 72 500 cm /Im1 Do Q ")
        if lines:
            body = "BT /F1 12 Tf "
            for text, x, y in lines:
                body += f"1 0 0 1 {x} {y} Tm ({_pdf_escape(text)}) Tj "
            body += "ET"
            ops.append(body)
        stream = DecodedStreamObject()
        stream.set_data(" ".join(ops).encode("utf-8"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = resources
    if labels:
        writer.set_page_label(0, len(pages) - 1, style="/D", prefix="P-")
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def test_pdf_text_blocks_printed_labels_and_continuation(tmp_path) -> None:
    target = make_pdf(
        tmp_path / "hist.pdf",
        [
            [("Construction sequence notes", 72, 720), ("first page line without end", 72, 700)],
            [("second page continues here.", 72, 720)],
        ],
        labels=True,
    )
    before = sha256_of(target)
    result = extract_pdf(target, root=tmp_path)
    assert sha256_of(target) == before
    assert result["status"] == "ok"
    assert result["summary"]["pages"] == 2
    assert result["summary"]["printed_labels"] == ["P-1", "P-2"]
    json.dumps(result)

    blocks = result["blocks"]
    p1 = [b for b in blocks if b["locator"].get("page") == 1]
    assert len(p1) == 2
    assert p1[0]["locator"]["printed_page"] == "P-1"
    assert p1[0]["locator"]["bbox"]["x0"] == pytest.approx(72, abs=2)
    assert p1[0]["locator"]["order"] == 0
    assert "Construction sequence" in p1[0]["text"]
    # 第一页末行无终止标点 => 疑似续接候选（仅候选，非结论）。
    assert {"type": "possible_continuation", "pages": [1, 2]} in result["summary"]["cross_page_relations"]


def test_pdf_no_text_page_and_chart_candidate(tmp_path) -> None:
    target = make_pdf(
        tmp_path / "mixed.pdf",
        [
            [("Readable text page.", 72, 720)],
            [],
            [],
        ],
        image_pages={3},
    )
    result = extract_pdf(target, root=tmp_path)
    assert result["status"] == "ok"
    assert result["summary"]["no_text_pages"] == [2, 3]
    assert result["summary"]["chart_candidate_pages"] == [3]
    page_blocks = kinds(result["blocks"], "page")
    by_page = {b["locator"]["page"]: b for b in page_blocks}
    assert "no_text_layer" in by_page[2]["flags"]
    assert "chart_candidate" in by_page[3]["flags"]
    images = [b for b in result["blocks"] if b["kind"] == "image" and b["locator"].get("page") == 3]
    assert len(images) == 1
    assert "chart_candidate" in images[0]["flags"]
    # 无文本页夹在文本页之间（第2页前有文本页，暂无后页时仅第3页同理宽松）——
    # 这里用三页结构断言关系存在性只对夹心关系成立：无后文本页则不产生该关系。
    types = [r["type"] for r in result["summary"]["cross_page_relations"]]
    assert "non_text_page_between_text" not in types


def test_pdf_multicolumn_order_uncertain(tmp_path) -> None:
    target = make_pdf(
        tmp_path / "twocol.pdf",
        [
            [("Single column line one here.", 72, 720), ("Single column line two here.", 72, 700)],
            [
                ("Left column line one", 72, 720),
                ("Left column line two", 72, 700),
                ("Right column line one", 320, 720),
                ("Right column line two", 320, 700),
            ],
        ],
    )
    result = extract_pdf(target, root=tmp_path)
    assert result["summary"]["order_uncertain_pages"] == [2]
    p2 = [b for b in result["blocks"] if b["locator"].get("page") == 2 and b["kind"] == "paragraph"]
    assert p2 and all("order_uncertain" in b["flags"] for b in p2)
    candidates = result["summary"]["page_candidates"]
    assert len(candidates) == 1
    assert candidates[0]["page"] == 2
    assert set(candidates[0]["block_ids"]) == {b["block_id"] for b in p2}
    p1 = [b for b in result["blocks"] if b["locator"].get("page") == 1 and b["kind"] == "paragraph"]
    assert all("order_uncertain" not in b["flags"] for b in p1)


def test_pdf_corrupt_is_explicit(tmp_path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4 not really a pdf")
    result = extract_pdf(bad, root=tmp_path)
    assert result["status"] == "unparseable"
    assert result["blocks"] == []


# ---------------- PPTX ----------------

from tenderblueprint.distill.pptx import extract_pptx  # noqa: E402


def make_pptx(path: Path) -> Path:
    pptx_mod = pytest.importorskip("pptx")
    from pptx.util import Cm

    prs = pptx_mod.Presentation()
    prs.slide_width = Cm(33.867)
    prs.slide_height = Cm(19.05)
    blank = prs.slide_layouts[6]

    slide1 = prs.slides.add_slide(blank)
    title_box = slide1.shapes.add_textbox(Cm(1), Cm(0.5), Cm(20), Cm(1.5))
    title_box.text_frame.text = "屋面防水施工图册"
    # 用标题占位需 layout 支持；blank 布局以文本框作页标题记录测试。
    body = slide1.shapes.add_textbox(Cm(1), Cm(2.5), Cm(15), Cm(2))
    body.text_frame.text = "基层处理应满足含水率要求。"
    png = write_tiny_png(path.parent / "tiny-slide.png")
    picture = slide1.shapes.add_picture(str(png), Cm(2), Cm(5), width=Cm(8), height=Cm(4))
    caption = slide1.shapes.add_textbox(Cm(2), Cm(9.2), Cm(8), Cm(1))
    caption.text_frame.text = "图 1 屋面防水节点示意图"
    frame = slide1.shapes.add_table(2, 2, Cm(18), Cm(5), Cm(12), Cm(3))
    frame.table.cell(0, 0).text = "检查项"
    frame.table.cell(0, 1).text = "要求"
    frame.table.cell(1, 0).text = "搭接宽度"
    frame.table.cell(1, 1).text = "满足设计"

    slide2 = prs.slides.add_slide(blank)
    slide2.shapes.add_picture(str(png), Cm(0), Cm(0), width=Cm(33.867), height=Cm(19.05))

    prs.save(str(path))
    return path, picture.shape_id


def test_pptx_structure(tmp_path) -> None:
    target, picture_id = make_pptx(tmp_path / "述标演示合成.pptx")
    before = sha256_of(target)
    result = extract_pptx(target, root=tmp_path)
    assert sha256_of(target) == before
    assert result["status"] == "ok"
    json.dumps(result)

    summary = result["summary"]
    assert summary["slides"] == 2
    assert summary["canvas_cm"]["width"] == pytest.approx(33.87, abs=0.02)
    assert summary["canvas_cm"]["height"] == pytest.approx(19.05, abs=0.02)
    assert summary["document_role_hint"] == "presentation"
    assert summary["whole_page_image_slides"] == [2]
    assert summary["images"] == 2
    assert summary["tables"] == 1

    blocks = result["blocks"]
    s1 = [b for b in blocks if b["locator"].get("slide") == 1]
    assert any(b["kind"] == "paragraph" and "基层处理" in b["text"] for b in s1)
    images1 = [b for b in s1 if b["kind"] == "image"]
    assert len(images1) == 1
    assert images1[0]["content_type"] == "image/png"
    assert images1[0]["locator"]["bbox_cm"]["left"] == pytest.approx(2.0, abs=0.05)
    assert "whole_page_image_pending" not in images1[0]["flags"]

    captions = [b for b in s1 if b["kind"] == "caption"]
    assert len(captions) == 1
    assert "图 1 屋面防水节点示意图" in captions[0]["text"]
    assert captions[0]["related_picture_shape_id"] == picture_id

    rows = [b for b in s1 if b["kind"] == "table_row"]
    assert len(rows) == 2
    assert rows[0]["cells"][0]["text"] == "检查项"
    assert rows[1]["cells"][1]["text"] == "满足设计"

    s2_images = [b for b in blocks if b["locator"].get("slide") == 2 and b["kind"] == "image"]
    assert len(s2_images) == 1
    assert "whole_page_image_pending" in s2_images[0]["flags"]

    roles = {r["slide"]: r["hint"] for r in summary["slide_roles"]}
    assert roles[2] == "album_page"


def test_pptx_title_placeholder_becomes_heading(tmp_path) -> None:
    pptx_mod = pytest.importorskip("pptx")
    prs = pptx_mod.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "进度计划横道图"
    target = tmp_path / "titled.pptx"
    prs.save(str(target))
    result = extract_pptx(target, root=tmp_path)
    headings = kinds(result["blocks"], "heading")
    assert len(headings) == 1
    assert headings[0]["text"] == "进度计划横道图"
    assert headings[0]["locator"]["slide"] == 1
    assert result["summary"]["slide_roles"][0]["hint"] == "presentation_page"


def test_pptx_corrupt_is_explicit(tmp_path) -> None:
    pytest.importorskip("pptx")
    bad = tmp_path / "bad.pptx"
    bad.write_bytes(b"PK not a real pptx")
    result = extract_pptx(bad, root=tmp_path)
    assert result["status"] == "unparseable"
    assert result["blocks"] == []


# ---------------- XLSX ----------------

from tenderblueprint.distill.xlsx import extract_xlsx  # noqa: E402


def _patch_formula_cache_value(xlsx_path: Path, cached: str = "105.5") -> None:
    """给 sheet1 的公式格补写缓存值 <v>（口径同 tests/test_sheets.py）。"""
    import re

    rewritten = xlsx_path.with_name(xlsx_path.stem + "-cached.xlsx")
    with zipfile.ZipFile(xlsx_path) as zin, zipfile.ZipFile(rewritten, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                text = re.sub(r"(<f>[^<]*</f>)(<v>[^<]*</v>)?", rf"\1<v>{cached}</v>", text, count=1)
                data = text.encode("utf-8")
            zout.writestr(item, data)
    rewritten.replace(xlsx_path)


def make_xlsx(path: Path) -> Path:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "工程量清单"
    ws.merge_cells("A1:D1")
    ws["A1"] = "合成清单标题"
    ws.append(["编码", "名称", "数量", "单位"])  # 第2行（A1 已占首行，append 从第2行起）
    ws.append(["0301", "冷冻水管道", 100.0, "m"])
    ws.append(["0302", "阀门", 5.5, "个"])
    ws["C5"] = "=SUM(C3:C4)"
    ws["C5"].number_format = '0.00"m"'
    ws2 = wb.create_sheet("附表")
    ws2["A1"] = "说明"
    ws2["A2"] = "=1+1"
    wb.save(str(path))
    _patch_formula_cache_value(path, cached="105.5")
    return path


def test_xlsx_structure(tmp_path) -> None:
    target = make_xlsx(tmp_path / "boq.xlsx")
    before = sha256_of(target)
    result = extract_xlsx(target, root=tmp_path)
    assert sha256_of(target) == before
    assert result["status"] == "ok"
    json.dumps(result)

    summary = result["summary"]
    assert summary["sheet_count"] == 2
    assert summary["merged_ranges"] == 1
    first_sheet = summary["sheets"][0]
    assert first_sheet["name"] == "工程量清单"
    assert first_sheet["merged_ranges"][0]["range"] == "A1:D1"
    assert first_sheet["merged_ranges"][0]["anchor"] == "A1"
    # 表头候选（仅候选，不在此认定语义表头）。
    assert any("编码" in row["texts"] for row in first_sheet["header_candidates"])

    blocks = result["blocks"]

    def cell(sheet: str, coord: str) -> dict:
        return next(
            b for b in blocks
            if b["locator"]["sheet"] == sheet and b["locator"]["coordinate"] == coord
        )

    # 公式 + 缓存值并存（注入 <v>105.5</v> 后）。
    formula_block = cell("工程量清单", "C5")
    assert formula_block["kind"] == "formula"
    assert formula_block["formula"] == "=SUM(C3:C4)"
    assert formula_block["cached_value"] == 105.5
    assert formula_block["value"] == 105.5
    assert formula_block["cached_value_null"] is False
    assert any("0.00" in q for q in formula_block["qualifiers"])

    # 有公式无缓存 => null 而非 0。
    no_cache = cell("附表", "A2")
    assert no_cache["kind"] == "formula"
    assert no_cache["cached_value"] is None
    assert no_cache["value"] is None
    assert no_cache["cached_value_null"] is True
    assert "formula_no_cache" in no_cache["flags"]

    # 合并锚点有值、被覆盖格为空且标记，不重复内容。
    anchor = cell("工程量清单", "A1")
    assert anchor["text"] == "合成清单标题"
    covered = cell("工程量清单", "B1")
    assert covered["text"] == ""
    assert covered["value"] is None
    assert covered["covered_by"] == "A1"
    assert "merged_covered" in covered["flags"]

    # 普通数值格保留类型化值（结构层，不继承为项目事实）。
    qty = cell("工程量清单", "C3")
    assert qty["kind"] == "cell"
    assert qty["value"] == 100.0
    assert qty["formula"] is None


def test_xlsx_corrupt_is_explicit(tmp_path) -> None:
    pytest.importorskip("openpyxl")
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"PK not a real xlsx")
    result = extract_xlsx(bad, root=tmp_path)
    assert result["status"] == "unparseable"
    assert result["blocks"] == []


# ---------------- 统一分发与跨格式不变性 ----------------

from tenderblueprint.distill import extract_structure  # noqa: E402


def test_extract_structure_dispatches_supported(tmp_path) -> None:
    target = make_docx(tmp_path / "dispatch.docx")
    result = extract_structure(target, root=tmp_path)
    assert result["status"] == "ok"
    assert result["format"] == "docx"
    assert result["blocks"]


def test_extract_structure_unsupported_is_not_fake_success(tmp_path) -> None:
    legacy = tmp_path / "old.ppt"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0 ole ppt bytes")
    result = extract_structure(legacy, root=tmp_path)
    assert result["status"] == "needs_conversion"
    assert result["blocks"] == []
    assert result["next_step"]

    archive = tmp_path / "bundle.zip"
    archive.write_bytes(b"PK synthetic zip")
    result2 = extract_structure(archive, root=tmp_path)
    assert result2["status"] == "unsupported"
    assert result2["blocks"] == []
    assert result2["next_step"]


def test_all_formats_input_hash_invariant(tmp_path) -> None:
    pytest.importorskip("docx")
    pytest.importorskip("pptx")
    pytest.importorskip("openpyxl")
    files = [
        make_docx(tmp_path / "inv.docx"),
        make_pdf(tmp_path / "inv.pdf", [[("Invariant text line.", 72, 720)]]),
        make_pptx(tmp_path / "inv.pptx")[0],
        make_xlsx(tmp_path / "inv.xlsx"),
    ]
    for target in files:
        before_hash = sha256_of(target)
        before_mtime = target.stat().st_mtime_ns
        result = extract_structure(target, root=tmp_path)
        assert result["status"] == "ok", target
        assert sha256_of(target) == before_hash
        assert target.stat().st_mtime_ns == before_mtime
