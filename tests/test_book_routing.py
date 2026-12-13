"""S28 书籍清册/页路由测试（合成夹具 + 真实配置只读冒烟）。

合成部分全部在 tmp_path 下生成，不含真实路径/文件名/正文；
真实冒烟只做计数与哈希复算，真实路径与文本不进断言消息。
无真实配置时显式 skip。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

from tenderblueprint.distill.book_contracts import PAGE_STATUSES, page_status_counts
from tenderblueprint.distill.books import (
    BookRoutingError,
    analyze_book_relations,
    annotate_cross_page_refs,
    build_inventory,
    build_sample,
    classify_page_signals,
    crop_pixel_to_page_point,
    crop_transform,
    diff_inventories,
    extract_book_identity,
    extract_printed_page,
    page_point_to_crop_pixel,
    page_sample_categories,
    parse_toc_lines,
    public_inventory_summary,
    reconcile_expected,
    route_pages,
    validate_inventory_totals,
)
from tenderblueprint.reflib.config import LibraryConfig, ReferenceRoot, save_config

REPO_ROOT = Path(__file__).resolve().parents[1]
PDFIUM_AVAILABLE = importlib.util.find_spec("pypdfium2") is not None


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(
    path: Path,
    pages: list[list[tuple[str, int, int]]],
    *,
    image_pages: tuple[int, ...] = (),
    image_size: tuple[int, int] = (200, 200),
    labels: bool = False,
) -> Path:
    """pypdf 内容流造页：pages[i] = [(text, x, y), ...]，y 为 PDF 底原点。"""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    for page_idx, lines in enumerate(pages, 1):
        page = writer.add_blank_page(width=595, height=842)
        ops: list[str] = []
        resources = DictionaryObject()
        font = DictionaryObject()
        font.update(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        fonts = DictionaryObject()
        fonts[NameObject("/F1")] = writer._add_object(font)
        resources[NameObject("/Font")] = fonts
        if page_idx in image_pages:
            img = DecodedStreamObject()
            img.set_data(zlib.compress(b"\xff\x00\x00"))
            img.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Image"),
                    NameObject("/Width"): NumberObject(1),
                    NameObject("/Height"): NumberObject(1),
                    NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                    NameObject("/Filter"): NameObject("/FlateDecode"),
                }
            )
            xobjects = DictionaryObject()
            xobjects[NameObject("/Im1")] = writer._add_object(img)
            resources[NameObject("/XObject")] = xobjects
            img_w, img_h = image_size
            ops.append(f"q {img_w} 0 0 {img_h} 72 420 cm /Im1 Do Q ")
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
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


LONG_LINE = (
    "roof waterproofing construction sequence and inspection notes "
    "for synthetic routing with enough alphanumeric characters here"
)


def _cfg(root_map: dict[str, Path]) -> LibraryConfig:
    return LibraryConfig(
        roots=[
            ReferenceRoot(id=rid, path=str(path), allowed_formats=("pdf",))
            for rid, path in root_map.items()
        ]
    )


def _bbox(x0=72, top=100, x1=300, bottom=112):
    return {"x0": x0, "top": top, "x1": x1, "bottom": bottom}


def _pure_page(page_no, *, printed=None, label=None, title=None, blocks=None, status="native_ok"):
    return {
        "page_no": page_no,
        "printed_page": printed,
        "pdf_label": label,
        "title": title,
        "status": status,
        "blocks": blocks or [],
    }


def _block(text, kind="paragraph", **extra):
    block = {"text": text, "kind": kind, "bbox": _bbox(), "flags": []}
    block.update(extra)
    return block


# ---------------------------------------------------------------------------
# 纯函数：分类、变换、印刷页、目录/身份、路由、跨页引用
# ---------------------------------------------------------------------------

def test_classify_page_signals_matrix():
    base = dict(
        alnum_chars=100,
        text_chars=200,
        garbled=False,
        extract_failed=False,
        image_count=0,
        image_area_ratio=0.0,
        order_uncertain=False,
        chart_candidate=False,
        has_caption=False,
        has_figure_ref=False,
    )
    assert classify_page_signals(**base)[0] == "native_ok"
    assert classify_page_signals(**{**base, "alnum_chars": 10})[0] == "native_ok"
    assert classify_page_signals(**{**base, "extract_failed": True})[0] == "failed"
    assert classify_page_signals(**{**base, "needs_review": True})[0] == "review_required"
    # 无字有墨迹 -> ocr_pending，且 flags 保留 no_text_layer 原判断
    status, reasons, flags = classify_page_signals(
        **{**base, "alnum_chars": 0, "text_chars": 0, "image_count": 1, "image_area_ratio": 0.9, "chart_candidate": True}
    )
    assert status == "ocr_pending" and "no_text_with_images" in reasons
    assert "no_text_layer" in flags and "chart_candidate" in flags
    # 无字无图 -> 疑似空白（判据留在 reasons）
    status, reasons, _flags = classify_page_signals(**{**base, "alnum_chars": 0, "text_chars": 0})
    assert status == "blank" and any(r.startswith("suspected_blank") for r in reasons)
    # 乱码层
    assert classify_page_signals(**{**base, "garbled": True})[0] == "ocr_pending"
    # 缺图注（有图且引用图号但无图注行）
    status, reasons, _f = classify_page_signals(
        **{**base, "image_count": 1, "image_area_ratio": 0.3, "has_figure_ref": True}
    )
    assert status == "ocr_pending" and "missing_caption" in reasons
    # 混排多栏
    status, reasons, flags = classify_page_signals(**{**base, "order_uncertain": True})
    assert status == "ocr_pending" and "order_uncertain_multicolumn" in reasons
    assert "order_uncertain" in flags
    # 图重短文本带图注 -> 图版
    status, _r, _f = classify_page_signals(
        **{**base, "alnum_chars": 20, "image_count": 1, "image_area_ratio": 0.6, "has_caption": True, "chart_candidate": True}
    )
    assert status == "image_plate"
    # 图重短文本无图注 -> 待识别而非图版
    status, _r, _f = classify_page_signals(
        **{**base, "alnum_chars": 20, "image_count": 1, "image_area_ratio": 0.6, "chart_candidate": True}
    )
    assert status == "ocr_pending"


def test_crop_transform_roundtrip_and_rotation():
    transform = crop_transform((595, 842), 90, _bbox(72, 100, 272, 300), dpi=200)
    assert transform["rotation"] == 90
    assert abs(transform["scale"] - 200 / 72) < 1e-9
    pixel = page_point_to_crop_pixel((172, 200), transform)
    assert pixel == pytest.approx(((172 - 72) * 200 / 72, (200 - 100) * 200 / 72))
    assert crop_pixel_to_page_point(pixel, transform) == pytest.approx((172, 200))
    assert transform["crop_width_px"] == pytest.approx(200 * 200 / 72, abs=0.01)
    assert transform["crop_height_px"] == pytest.approx(200 * 200 / 72, abs=0.01)


def test_printed_page_extraction():
    bottom = [(f"line {i}", _bbox(top=100 + i * 20, bottom=112 + i * 20)) for i in range(5)]
    bottom.append(("12", _bbox(top=810, bottom=822)))
    assert extract_printed_page(bottom, 842) == "12"
    # 文中孤立数字不在页边不算印刷页码
    middle = [("body text here", _bbox(top=400, bottom=412)), ("12", _bbox(top=420, bottom=432))]
    middle.append(("more body text follows here", _bbox(top=440, bottom=452)))
    assert extract_printed_page(middle, 842) is None
    # 罗马数字页眉
    roman = [("vii", _bbox(top=20, bottom=32)), ("body text here", _bbox(top=100, bottom=112))]
    assert extract_printed_page(roman, 842) == "vii"


def test_parse_toc_lines_and_identity_conflicts_parallel():
    page_texts = {
        5: "目录\n第一章 屋面防水 ............ 1\n第二节 基层处理 ............ 23\n附录 常用材料 45\n",
        6: "续前页\n第三节 防水层施工  67\n",
    }
    entries = parse_toc_lines(page_texts)
    titles = [e["title"] for e in entries]
    assert titles == ["第一章 屋面防水", "第二节 基层处理", "附录 常用材料", "第三节 防水层施工"]
    assert entries[0]["printed_page"] == "1" and entries[0]["physical_page"] is None

    pages_blocks = {
        1: [_block("合成施工手册（封面题名）", font_size_est=28.0), _block("出版单位", font_size_est=12.0)],
        2: [_block("第3版 2021年 出版", font_size_est=12.0)],
        3: [_block("2020年 印刷", font_size_est=12.0)],
    }
    identity = extract_book_identity(
        pages_blocks, {"Title": "元数据题名冲突版"}, "合成施工手册-第1册.pdf", entries
    )
    # 封面与元数据冲突并列保存，不强行选一进 conflicts
    conflict_fields = {c["field"]: c["values"] for c in identity["conflicts"]}
    assert "合成施工手册（封面题名）" in conflict_fields["title"]
    assert "元数据题名冲突版" in conflict_fields["title"]
    assert identity["edition"] == "第3版"
    assert set(conflict_fields.get("year", [])) == {"2021", "2020"}
    assert identity["chapter_scope"] == titles
    assert identity["disciplines"]  # 目录关键词至少命中专业候选

    empty_identity = extract_book_identity({1: []}, {}, "无信息.pdf", [])
    assert empty_identity["title"] == "无信息"
    assert empty_identity["suspicions"]


def test_route_pages_toc_printed_mapping_heading_and_neighbor():
    toc = [
        {"title": "第一章 屋面防水工程", "printed_page": "1", "physical_page": None, "source": "toc_text"},
        {"title": "第二章 地下室外墙", "printed_page": "10", "physical_page": None, "source": "toc_text"},
    ]
    pages = [
        _pure_page(1, printed="1", title="第一章 屋面防水工程", blocks=[
            _block("第一章 屋面防水工程", kind="heading"),
            _block("屋面防水层施工应在基层处理后进行，附加层宽度按设计要求。"),
        ]),
        _pure_page(2, printed="2", status="ocr_pending", blocks=[]),
        _pure_page(3, printed="3", blocks=[_block("混凝土浇筑后应及时养护，钢筋绑扎须检查验收。")]),
        _pure_page(10, printed="10", blocks=[_block("地下室外墙防水卷材铺贴应注意预留预埋。")]),
    ]
    route_pages(pages, toc)
    p1, p2, p3, p10 = pages
    assert p1["routing"]["chapter"] == "第一章 屋面防水工程"
    assert "屋面工程分部" in p1["routing"]["division"]
    assert "屋面" in p1["routing"]["location"]
    assert "防水施工" in p1["routing"]["process"]
    assert p1["routing"]["source"] in ("toc+heading", "toc", "heading")
    # 无文本页由目录范围归类
    assert p2["routing"]["chapter"] == "第一章 屋面防水工程"
    # 正文页在第一章范围内的工序来自页内关键词
    assert "混凝土施工" in p3["routing"]["process"]
    # 印刷页 10 映射到第二章后，外墙部位与屋面分部不再混入该页章节
    assert p10["routing"]["chapter"] == "第二章 地下室外墙"
    assert "地下室" in p10["routing"]["location"]

    # 无目录时邻页传播限距离：远页保持未路由
    far_pages = [
        _pure_page(1, blocks=[_block("屋面防水层施工与基层处理")]),
        _pure_page(2, status="blank", blocks=[]),
        _pure_page(60, status="blank", blocks=[]),
    ]
    route_pages(far_pages, [])
    assert far_pages[1]["routing"]["source"] == "neighbor"
    assert far_pages[2]["routing"]["source"] == "none"


def test_annotate_cross_page_refs():
    pages = [
        _pure_page(1, blocks=[
            _block("做法详见图3及表2，基层应平整", figure_no=None, table_no=None),
            _block("本页末行没有终止标点尚未说完"),
        ]),
        _pure_page(
            2,
            blocks=[
                _block("图 3 屋面穿出管节点做法", kind="caption", figure_no="3"),
                _block("表 2 质量检查表", kind="caption", table_no="2"),
            ],
        ),
    ]
    for page in pages:
        page["page_no"] = page["page_no"]
    annotate_cross_page_refs(pages)
    refs1 = pages[0]["cross_page_refs"]
    fig_refs = [r for r in refs1 if r["type"] == "figure_reference"]
    assert fig_refs and fig_refs[0]["no"] == "3" and fig_refs[0]["target_pages"] == [2]
    assert any(r["type"] == "possible_continuation" and r["target_pages"] == [2] for r in refs1)
    table_refs = [r for r in refs1 if r["type"] == "table_reference"]
    assert table_refs and table_refs[0]["target_pages"] == [2]


def test_validate_totals_rejects_unknown_status_and_mismatch():
    inventory = {
        "pages": [{"page_id": "dst-x#p1", "status": "native_ok"}],
        "summary": {"totals": {"pages": 1}},
    }
    assert validate_inventory_totals(inventory) == page_status_counts(["native_ok"])
    bad = copy.deepcopy(inventory)
    bad["pages"][0]["status"] = "unknown_status"
    with pytest.raises((ValueError, BookRoutingError)):
        validate_inventory_totals(bad)
    mismatch = copy.deepcopy(inventory)
    mismatch["summary"]["totals"]["pages"] = 2
    with pytest.raises(BookRoutingError):
        validate_inventory_totals(mismatch)


def test_reconcile_expected_is_parameter_driven():
    summary = {"totals": {"files": 3, "pages": 10}}
    result = reconcile_expected(summary, 3, 9)
    assert result["files_delta"] == 0 and result["pages_delta"] == 1 and result["reconciled"] is False
    assert reconcile_expected(summary, None, None)["reconciled"] is False


# ---------------------------------------------------------------------------
# 集成：四根清册、状态合计、页/块 ID、负例、增量、抽样、脚本
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def synthetic_inventory(tmp_path_factory):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    base = tmp_path_factory.mktemp("book-roots")
    root_map: dict[str, Path] = {}
    for rid in ("b01", "b02", "b03", "b04"):
        root = base / rid
        root.mkdir()
        root_map[rid] = root
        make_pdf(
            root / f"{rid}-alpha.pdf",
            [
                [(f"{rid} {LONG_LINE}", 72, 720), ("7", 280, 40)],
                [],
                [(f"Figure 3 roof node detail {rid}", 72, 720)],
            ],
            image_pages=(3,),
            labels=True,
        )
        make_pdf(
            root / f"{rid}-beta.pdf",
            [
                [(f"{rid} alpha | beta | gamma synthetic table row", 72, 720)],
                [(f"Q = 3.14 x 10-2 + 2 for synthetic formula check {rid}", 72, 720)],
                [],
            ],
            image_pages=(3,),
            labels=True,
        )
    inventory = build_inventory(_cfg(root_map))
    return base, root_map, inventory


def test_inventory_four_roots_status_totals_and_ids(synthetic_inventory):
    _base, _roots, inventory = synthetic_inventory
    pages = inventory["pages"]
    books = inventory["books"]
    assert len(books) == 8
    assert sum(b["page_count"] for b in books) == len(pages) == 24
    counts = page_status_counts([p["status"] for p in pages])
    assert sum(counts.values()) == 24
    assert counts == inventory["summary"]["totals"]["page_status_counts"]
    assert counts["blank"] >= 4  # 每根 alpha 第2页 + beta 第3页无字无图
    assert counts["ocr_pending"] >= 4  # beta 第3页无字有图（image_pages 含 3）

    for book in books:
        assert book["category"] == "readable"
        assert book["source_id"] and book["source_id"].startswith("dst-")
        assert book["page_count"] == 3
    for page in pages:
        assert page["page_id"] == f"{page['source_id']}#p{page['page_no']}"
        assert page["rotation"] in (0, 90, 180, 270)
        assert page["crop_transform_template"]["space"] == "display_pt_top_left"
        for ordinal, block in enumerate(page["blocks"], start=1):
            assert block["block_id"] == f"{page['page_id']}#b{ordinal:02d}"
            assert block["reading_order"] == ordinal
            assert block["bbox"] is None or {"x0", "top", "x1", "bottom"} <= set(block["bbox"])
    # 印刷页与 PDF 标签分列：alpha 第1页页脚 “7” 与标签 P-1 并存且不互冒
    alpha_books = [b for b in books if b["file_name"].endswith("-alpha.pdf")]
    first_pages = [
        p for p in pages if p["page_no"] == 1 and p["source_id"] in {b["source_id"] for b in alpha_books}
    ]
    assert first_pages
    assert all(p["printed_page"] == "7" for p in first_pages)
    assert all(p["pdf_label"] == "P-1" for p in first_pages)
    # 图注块带图号
    caption_blocks = [b for p in pages for b in p["blocks"] if b["kind"] == "caption"]
    assert caption_blocks and all(b["figure_no"] == "3" for b in caption_blocks)
    # 路由：alpha 第1页英文别名命中屋面/防水
    routed = [p for p in first_pages if "屋面工程分部" in (p.get("routing") or {}).get("division", [])]
    assert routed


def test_public_summary_has_no_private_leak(synthetic_inventory):
    base, _roots, inventory = synthetic_inventory
    summary = public_inventory_summary(inventory)
    blob = json.dumps(summary, ensure_ascii=False)
    assert str(base) not in blob
    assert "alpha.pdf" not in blob and "beta.pdf" not in blob
    assert "roof waterproofing construction sequence" not in blob
    assert summary["totals"]["files"] == 8
    assert summary["totals"]["pages"] == 24


def test_inventory_anomalies(tmp_path, monkeypatch):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    root = tmp_path / "b01"
    root.mkdir()
    make_pdf(root / "ok.pdf", [[(LONG_LINE, 72, 720)]])
    # 云占位：后缀链含 baiduyun，不读取内容、不建来源 ID
    (root / "cloud.pdf.baiduyun").write_bytes(b"%PDF placeholder bytes")
    # 损坏
    (root / "corrupt.pdf").write_bytes(b"%PDF not a real pdf at all")
    # 空文件
    (root / "empty.pdf").write_bytes(b"")
    # 加密
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    encrypted_path = root / "encrypted.pdf"
    with encrypted_path.open("wb") as fh:
        writer.encrypt("secret")
        writer.write(fh)

    cfg = _cfg({"b01": root})
    inventory = build_inventory(cfg)
    by_name = {b["file_name"]: b for b in inventory["books"]}
    assert by_name["cloud.pdf.baiduyun"]["category"] == "placeholder"
    assert by_name["cloud.pdf.baiduyun"]["sha256"] is None
    assert by_name["corrupt.pdf"]["category"] == "corrupt"
    assert by_name["empty.pdf"]["category"] == "empty"
    assert by_name["encrypted.pdf"]["category"] == "encrypted"
    assert by_name["encrypted.pdf"]["page_count"] == 0
    assert by_name["ok.pdf"]["category"] == "readable"
    assert inventory["summary"]["totals"]["pages"] == 1

    # 超限：monkeypatch 模块上限到极小（stat 后拒绝，沿用 256MiB 守卫路径）
    import tenderblueprint.distill.books as books_module

    monkeypatch.setattr(books_module, "MAX_BOOK_SIZE_BYTES", 10)
    oversized = build_inventory(cfg)
    by_name2 = {b["file_name"]: b for b in oversized["books"]}
    assert by_name2["ok.pdf"]["category"] == "too_large"
    assert by_name2["ok.pdf"]["sha256"] is None


def test_symlink_escape_is_registered_without_reading(tmp_path):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    outside = tmp_path / "outside"
    outside.mkdir()
    make_pdf(outside / "outside.pdf", [[(LONG_LINE, 72, 720)]])
    root = tmp_path / "b01"
    root.mkdir()
    make_pdf(root / "inside.pdf", [[(LONG_LINE, 72, 720)]])
    link = root / "escape.pdf"
    try:
        os.symlink(outside / "outside.pdf", link)
    except OSError:
        pytest.skip("当前环境无符号链接创建权限")
    inventory = build_inventory(_cfg({"b01": root}))
    by_name = {b["file_name"]: b for b in inventory["books"]}
    if "escape.pdf" in by_name:
        assert by_name["escape.pdf"]["category"] == "symlink_escape"
        assert by_name["escape.pdf"]["sha256"] is None
    else:
        pytest.skip("符号链接未被枚举（平台差异），逃逸登记路径未覆盖")


def test_junction_dir_escape_is_not_followed(tmp_path):
    """Windows junction 目录逃逸：链接目录不跟随，外部 PDF 不入清册。"""
    if not PDFIUM_AVAILABLE or os.name != "nt":
        pytest.skip("需要 Windows 与 pypdfium2")
    outside = tmp_path / "outside-junction"
    outside.mkdir()
    make_pdf(outside / "outside.pdf", [[(f"{LONG_LINE} outside junction content", 72, 720)]])
    root = tmp_path / "b01"
    root.mkdir()
    make_pdf(root / "inside.pdf", [[(LONG_LINE, 72, 720)]])
    junction = root / "linked-dir"
    created = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if created.returncode != 0 or not junction.exists():
        pytest.skip("当前环境无法创建 junction")
    try:
        inventory = build_inventory(_cfg({"b01": root}))
        by_name = {b["file_name"]: b for b in inventory["books"]}
        assert by_name["inside.pdf"]["category"] == "readable"
        # junction 下文件解析后越出根：只登记逃逸类别，不读取、不建来源
        if "outside.pdf" in by_name:
            assert by_name["outside.pdf"]["category"] == "symlink_escape"
            assert by_name["outside.pdf"]["sha256"] is None
            assert by_name["outside.pdf"]["page_count"] == 0
        assert inventory["summary"]["totals"]["pages"] == 1
    finally:
        subprocess.run(
            ["cmd", "/c", "rmdir", str(junction)], capture_output=True, timeout=30, check=False
        )


def test_duplicate_version_and_missing_volume(tmp_path):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    root = tmp_path / "b03"
    root.mkdir()
    src = make_pdf(root / "手册-第1册.pdf", [[(LONG_LINE, 72, 720)]])
    # 精确重复：同字节复制、改名
    (root / "手册-第1册-副本.pdf").write_bytes(src.read_bytes())
    # 同族异哈希：第3册（与第1册同归一化名）-> 版本候选 + 缺第2册疑点
    make_pdf(root / "手册-第3册.pdf", [[("different synthetic body text for volume three contents only", 72, 720)]])

    inventory = build_inventory(_cfg({"b03": root}))
    books = inventory["books"]
    # 精确重复两件共享唯一来源页：页清单去重为 2 页，书记录仍逐件保留
    assert len(inventory["pages"]) == 2
    assert inventory["summary"]["totals"]["pages"] == 2
    by_name = {b["file_name"]: b for b in books}
    assert by_name["手册-第1册.pdf"]["source_id"] == by_name["手册-第1册-副本.pdf"]["source_id"]
    assert by_name["手册-第1册.pdf"]["duplicate_kind"] == "exact_hash"
    assert by_name["手册-第1册.pdf"]["exact_duplicate_group"]
    # 版本候选：同名异哈希（第1册副本同哈希除外，第3册与第1册不同哈希同归一化名）
    assert by_name["手册-第3册.pdf"]["duplicate_kind"] in ("near_name_version", "exact_hash", "")
    suspicions = "\n".join(s for b in books for s in b.get("suspicions", []))
    assert "疑缺第 2 册" in suspicions


def test_incremental_reuse_modify_and_rename(tmp_path):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    root = tmp_path / "b01"
    root.mkdir()
    make_pdf(root / "a.pdf", [[(LONG_LINE, 72, 720)]])
    make_pdf(root / "b.pdf", [[("another synthetic body line with enough text characters here to read", 72, 720)]])
    cfg = _cfg({"b01": root})

    first = build_inventory(cfg)
    assert first["summary"]["rescanned_files"] == 2
    second = build_inventory(cfg, previous=first)
    assert second["summary"]["reused_files"] == 2
    assert second["summary"]["rescanned_files"] == 0
    assert [p["page_id"] for p in second["pages"]] == [p["page_id"] for p in first["pages"]]

    # 修改 a.pdf（增页）-> 只重算变化文件，diff 记 modified
    make_pdf(root / "a.pdf", [[(LONG_LINE, 72, 720)], [("extra page synthetic text", 72, 720)]])
    third = build_inventory(cfg, previous=second)
    assert third["summary"]["rescanned_files"] >= 1
    assert third["summary"]["reused_files"] >= 1
    diff = diff_inventories(second, third)
    assert diff["modified"]["count"] == 1
    assert diff["modified"]["items"][0]["rel_path"] == "a.pdf"

    # 改名 b.pdf -> b-renamed.pdf（内容不变）-> 同来源 ID，diff 记 renamed
    (root / "b.pdf").rename(root / "b-renamed.pdf")
    fourth = build_inventory(cfg, previous=third)
    diff2 = diff_inventories(third, fourth)
    assert diff2["renamed"]["count"] == 1
    assert diff2["renamed"]["items"][0]["new_rel_path"] == "b-renamed.pdf"
    renamed_book = [b for b in fourth["books"] if b["file_name"] == "b-renamed.pdf"][0]
    old_b = [b for b in third["books"] if b["file_name"] == "b.pdf"][0]
    assert renamed_book["source_id"] == old_b["source_id"]


def test_root_unavailable_partial_and_all(tmp_path):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    ok_root = tmp_path / "ok"
    ok_root.mkdir()
    make_pdf(ok_root / "a.pdf", [[(LONG_LINE, 72, 720)]])
    missing = tmp_path / "missing-root"
    inventory = build_inventory(_cfg({"b01": missing, "b02": ok_root}))
    statuses = {r["root_id"]: r["status"] for r in inventory["roots"]}
    assert statuses["b01"] == "book_root_unavailable"
    assert statuses["b02"] == "ok"
    with pytest.raises(BookRoutingError) as exc_info:
        build_inventory(_cfg({"b01": missing}))
    assert exc_info.value.code == "book_root_unavailable"


def test_sample_from_pure_pages_categories_and_two_books():
    def page(root_id, source_id, page_no, *, status="native_ok", alnum=200, blocks=None, flags=None, low_res=False):
        return {
            "page_id": f"{source_id}#p{page_no}",
            "source_id": source_id,
            "root_id": root_id,
            "page_no": page_no,
            "status": status,
            "alnum_chars": alnum,
            "low_res_image": low_res,
            "flags": flags or [],
            "blocks": blocks or [],
        }

    pages: list[dict] = []
    for root_id in ("b01", "b02"):
        for suffix, source_id in (("x", "dst-aaaaaaaaaaaa"), ("y", "dst-bbbbbbbbbbbb")):
            pages.append(page(root_id, source_id, 1, alnum=200, blocks=[_block("正文内容 " * 20)]))
            pages.append(page(root_id, source_id, 2, alnum=30, blocks=[_block("双栏正文片段")], flags=["order_uncertain"]))
            pages.append(page(root_id, source_id, 3, alnum=40, blocks=[_block("检查项目 | 控制要求 | 检查方法", kind="table_row")]))
            pages.append(page(root_id, source_id, 4, alnum=30, blocks=[_block("Q = 3.14 x 10-2 + 2", kind="formula")]))
            pages.append(page(root_id, source_id, 5, status="ocr_pending", alnum=0, low_res=True))
            pages.append(page(root_id, source_id, 6, status="blank", alnum=0))
            pages.append(page(root_id, source_id, 7, alnum=30, blocks=[_block("图 1 节点做法", kind="caption", figure_no="1")]))
    # b03 只有疑似空白候选、没有真空白
    pages.append(page("b03", "dst-cccccccccccc", 1, status="ocr_pending", alnum=0))
    pages.append(page("b03", "dst-dddddddddddd", 1, blocks=[_block("正文内容 " * 20)]))

    inventory = {"pages": pages, "books": [], "summary": {"totals": {"pages": len(pages)}}}
    sample = build_sample(inventory, per_root_target=12)
    assert sample["total_selected"] == sum(r["selected_count"] for r in sample["roots"].values())
    for root_id in ("b01", "b02"):
        info = sample["roots"][root_id]
        assert info["books_covered"] >= 2
        assert info["meets_two_books"] is True
        covered = {item["category"] for item in info["selected"]}
        assert {"body", "two_column", "caption", "table", "formula", "low_res", "blank"} <= covered
    b03_selected = sample["roots"]["b03"]["selected"]
    assert any(item["category"] == "blank_candidate_unverified" for item in b03_selected)
    # 无真空白时该页只能标候选，不得冒充 blank 类别
    assert all(item["category"] != "blank" for item in b03_selected)
    # 脱敏：抽样条目不含正文
    blob = json.dumps(sample, ensure_ascii=False)
    assert "正文内容" not in blob
    # category 探测函数直接可验
    assert "two_column" in page_sample_categories(pages[1])


def test_rotation_is_recorded(tmp_path):
    if not PDFIUM_AVAILABLE:
        pytest.skip("需要 pypdfium2（dev/render extras）")
    from pypdf import PdfReader, PdfWriter

    root = tmp_path / "b01"
    root.mkdir()
    src = make_pdf(tmp_path / "src.pdf", [[(LONG_LINE, 72, 720)]])
    reader = PdfReader(str(src))
    writer = PdfWriter()
    page = writer.add_page(reader.pages[0])
    page.rotation = 90
    target = root / "rotated.pdf"
    with target.open("wb") as fh:
        writer.write(fh)
    inventory = build_inventory(_cfg({"b01": root}))
    assert inventory["pages"][0]["rotation"] == 90
    assert inventory["pages"][0]["blocks"]
    bbox = inventory["pages"][0]["blocks"][0]["bbox"]
    assert {"x0", "top", "x1", "bottom"} <= set(bbox)


def _write_books_config(tmp_path: Path, roots: dict[str, Path]) -> Path:
    cfg = _cfg(roots)
    cfg_path = tmp_path / "reference-library-books.json"
    save_config(cfg, cfg_path)
    return cfg_path


def test_script_inventory_routing_sample(tmp_path):
    root = tmp_path / "b01"
    root.mkdir()
    make_pdf(root / "script-a.pdf", [[(LONG_LINE, 72, 720)], []])
    make_pdf(root / "script-b.pdf", [[("Figure 9 synthetic detail caption", 72, 720)]], image_pages=(1,))
    config_path = _write_books_config(tmp_path, {"b01": root})
    private_out = tmp_path / "private-workspace"
    script = REPO_ROOT / "scripts" / "book_ingest.py"

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(script), "--config", str(config_path), "--out", str(private_out), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(REPO_ROOT),
            env={**os.environ, "PYTHONIOENCODING": "gbk"},
            timeout=180,
        )

    first = run("inventory")
    assert first.returncode == 0, first.stderr
    summary = json.loads(first.stdout)
    assert summary["totals"]["files"] == 2 and summary["totals"]["pages"] == 3
    # stdout 脱敏：无临时路径、无文件名、无合成正文长句
    assert str(tmp_path) not in first.stdout
    assert "script-a.pdf" not in first.stdout
    assert LONG_LINE[:40] not in first.stdout
    assert (private_out / "inventory.json").is_file()
    private_text = (private_out / "inventory.json").read_text(encoding="utf-8")
    assert "script-a.pdf" in private_text  # 私有清册含相对路径（只许在私有区）

    second = run("inventory")
    assert second.returncode == 0, second.stderr
    summary2 = json.loads(second.stdout)
    assert summary2["totals"]["reused_files"] == 2
    assert summary2["diff_summary"]["unchanged_files"] == 2

    routing = run("routing")
    assert routing.returncode == 0, routing.stderr
    routing_summary = json.loads(routing.stdout)
    assert "routed_pages" in routing_summary
    assert (private_out / "routing.json").is_file()

    sample = run("sample")
    assert sample.returncode == 0, sample.stderr
    sample_data = json.loads(sample.stdout)
    assert sample_data["roots"]["b01"]["selected_count"] >= 1
    assert (private_out / "sample.json").is_file()

    # 仓库内输出默认拒绝
    repo_out = REPO_ROOT / "book-private-test-out"
    refused = subprocess.run(
        [
            sys.executable,
            str(script),
            "--config",
            str(config_path),
            "--out",
            str(repo_out),
            "inventory",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(REPO_ROOT),
        timeout=60,
    )
    assert refused.returncode != 0
    assert not repo_out.exists()


# ---------------------------------------------------------------------------
# 真实配置只读冒烟（无配置显式 skip；计数不一致只报计数，不报路径）
# ---------------------------------------------------------------------------

def _real_books_config_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "TenderBlueprint" / "reference-library-books.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "TenderBlueprint" / "reference-library-books.json"


@pytest.mark.skipif(
    not _real_books_config_path().is_file(),
    reason="无真实书籍私有配置，跳过只读冒烟",
)
def test_real_config_readonly_smoke_counts_and_hash():
    from tenderblueprint.distill.books import _iter_root_files, _probe_with_pypdf
    from tenderblueprint.ingest.indexer import sha256_file
    from tenderblueprint.reflib.config import load_config

    cfg, _path = load_config(_real_books_config_path())
    enabled = cfg.enabled_roots()
    assert enabled, "真实书籍配置没有启用根"
    total_files = 0
    total_pages = 0
    smallest_by_root: list[Path] = []
    for root in enabled:
        files, _summary = _iter_root_files(root, (".pdf",))
        assert files, f"根 {root.id} 未枚举到 PDF"
        total_files += len(files)
        readable_sizes: list[tuple[int, Path]] = []
        for path, _rel, special in files:
            assert special != "symlink_escape", f"根 {root.id} 存在越界链接条目（计数见失败信息）"
            probe = _probe_with_pypdf(path)
            assert probe["category"] == "readable", (
                f"K01 复点根 {root.id} 出现非 readable 条目: {probe['category']}"
            )
            total_pages += int(probe["page_count"])
            readable_sizes.append((path.stat().st_size, path))
        if readable_sizes:
            smallest_by_root.append(min(readable_sizes)[1])

    # 基线 42 件 / 18822 页：不一致时只报计数差异，不报路径/文本
    assert total_files == 42, f"K01 文件数差异: 实测 {total_files}，基线 42"
    assert total_pages == 18822, f"K01 页数差异: 实测 {total_pages}，基线 18822"

    # 哈希冒烟：每根最小文件复算两次来源 ID 稳定（不输出路径）
    from tenderblueprint.distill.book_contracts import book_source_id

    for path in smallest_by_root:
        digest1 = sha256_file(path)
        digest2 = sha256_file(path)
        assert digest1 == digest2
        assert book_source_id(digest1).startswith("dst-")
