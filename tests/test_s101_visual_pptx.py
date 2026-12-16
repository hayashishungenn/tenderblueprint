"""S101 可编辑 PPTX 测试：图册页计划 → 16:9 PPTX 的全页型、profile、
模板隔离、暗标与备注分离、越界与负例。

全部合成数据。复核员 CE1–CE15 的口径在此固定：模板哨兵隔离（旧页/
备注/图片哈希/身份/外链）、非 16:9 模板纠正、profile 非法/降级、
ea 中文字体、备注分离、禁止整页截图、页序与未知页型、表格真可编辑、
越界、旧 API 回归、目录真实页码、空/坏输入。
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

needs_pptx = pytest.mark.skipif(importlib.util.find_spec("pptx") is None, reason="需要 python-pptx（extra: ingest/dev）")


def _png(w: int = 2, h: int = 2) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        out = struct.pack(">I", len(data)) + tag + data
        out += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    row = b"\x00" + b"\xff\x00\x00" * w
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(row * h)) + chunk(b"IEND", b"")


def _asset_root(tmp_path: Path) -> Path:
    root = tmp_path / "assets"
    (root / "assets").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "node.png").write_bytes(_png(3, 2))
    (root / "assets" / "site.png").write_bytes(_png(4, 2))
    return root


def _plan(**overrides) -> dict:
    plan = {
        "title": "合成项目技术标",
        "basis_version": "req-v1",
        "bid_mode": "bright",
        "paper": "16:9",
        "chapters": [
            {
                "chapter_id": "ch1",
                "title": "施工部署",
                "render_blocks": [
                    {"qualified_id": "M1/B1", "block_id": "B1", "text": "先施工后装饰，雨季不得在低于5度时作业。"},
                    {"qualified_id": "M1/B2", "block_id": "B2", "text": "材料进场须复检，合格后方可使用。"},
                ],
            }
        ],
        "figures": [
            {"figure_id": "F1", "number": "图3-1", "kind": "drawing", "block_id": "M1/B1",
             "caption": "节点图", "asset": "assets/node.png", "basis_version": "req-v1"}
        ],
        "steps": ["放线", "安装", "调试"],
        "step_ids": ["s1", "s2", "s3"],
        "relations": [{"from": "s1", "to": "s2"}, {"from": "s2", "to": "s3"}],
        "schedule": [
            {"label": "放线", "start": 0, "duration": 3},
            {"label": "安装", "start": 3, "duration": 5},
        ],
        "total_days": 30,
        "materials": [["泵", "DN100", "2台", "清单B-01"]],
        "defects": [
            {"title": "空鼓", "defect": "瓷砖空鼓", "cause": "基层不洁", "correction": "铲除重贴", "prevention": "基层验收"}
        ],
        "comparisons": [
            {"title": "两窗口对比", "left_title": "左", "left_body": "甲做法", "right_title": "右", "right_body": "乙做法"}
        ],
        "site_plan": {"title": "总平面", "asset": "assets/site.png", "missing": [], "legend": ["办公室"]},
    }
    plan.update(overrides)
    return plan


def _visual_pages(plan: dict | None = None):
    from tenderblueprint.typesetting.delivery import build_visual_pages
    return build_visual_pages(plan or _plan())


def _zip_all_bytes(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(str(path)) as z:
        return {name: z.read(name) for name in z.namelist()}


def _make_template(tmp_path: Path, *, width_in: float = 13.333, height_in: float = 7.5) -> Path:
    """带哨兵旧页/备注/图片/身份/外链的合成模板（CE1/CE2/CE3 用）。"""
    from pptx import Presentation
    from pptx.oxml.ns import qn
    from pptx.util import Inches

    prs = Presentation()
    prs.slide_width = Inches(width_in)
    prs.slide_height = Inches(height_in)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tb = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
    tb.text_frame.paragraphs[0].text = "哨兵旧页正文 SENTINEL_OLD_TEXT_101"
    slide.shapes.add_picture(io.BytesIO(_png(2, 2)), Inches(1), Inches(2), width=Inches(1))
    ns = slide.notes_slide
    ns.notes_text_frame.text = "哨兵备注 SENTINEL_NOTES_101"
    # 外部超链接 rel（file:// 绝对路径）
    run = tb.text_frame.paragraphs[0].add_run()
    run.text = "外链哨兵"
    r_id = slide.part.relate_to(
        "file:///C:/secret/sentinel.pptx",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    r_pr = run._r.get_or_add_rPr()
    hlink = r_pr.makeelement(qn("a:hlinkClick"), {})
    hlink.set(qn("r:id"), r_id)
    r_pr.append(hlink)
    cp = prs.core_properties
    cp.author = "哨兵作者 SENTINEL_AUTHOR_101"
    cp.last_modified_by = "哨兵改者 SENTINEL_LMB_101"
    cp.title = "哨兵标题 SENTINEL_TITLE_101"
    out = tmp_path / "tpl-sentinel.pptx"
    prs.save(str(out))
    return out


# ---------------------------------------------------------------------------
# 全页型回读对账 + 页序（CE8/CE10/CE14）
# ---------------------------------------------------------------------------

@needs_pptx
def test_visual_pages_full_roundtrip_order_toc(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import inspect_visual_pptx, write_visual_pptx

    pages = _visual_pages()
    expected_ids = [p["page_id"] for p in pages]
    out = tmp_path / "visual.pptx"
    report = write_visual_pptx(pages, out, asset_root=_asset_root(tmp_path), mode="bid")
    assert out.exists()
    assert report["is_16x9"] is True
    assert report["slide_count"] == len(pages)
    assert report["page_ids"] == expected_ids
    assert report["page_order_ok"] is True
    # 每页至少一个真文本形状，禁止整页截图（CE8）
    for slide_rep in report["slides"]:
        assert slide_rep["texts"], slide_rep["page_id"]
        assert slide_rep["text_shape_count"] >= 2, slide_rep["page_id"]
    # TOC 页码指向 PPTX 实际页序（CE14，封面为第 1 页）
    assert report["toc_checks"], "无目录核对项"
    assert all(c["ok"] for c in report["toc_checks"]), report["toc_checks"]
    # 16:9 尺寸 pt
    assert report["slide_width_pt"] == pytest.approx(960, abs=1)
    assert report["slide_height_pt"] == pytest.approx(540, abs=1)
    # 再回读独立核对
    again = inspect_visual_pptx(out, expected_page_ids=expected_ids)
    assert again["ok"] is True
    assert again["page_ids"] == expected_ids


@needs_pptx
def test_visual_direct_kinds_bigimage_kpi_table_process(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    root = _asset_root(tmp_path)
    pages = [
        {"page_id": "p-cover", "kind": "cover", "kicker": "技术标", "title": "合成封面", "subtitle": "副题合成", "meta": "req-v1"},
        {"page_id": "p-proc", "kind": "process", "kicker": "工序拆解", "title": "工序合成", "steps": ["第一步", "第二步"]},
        {"page_id": "p-kpi", "kind": "kpi", "kicker": "关键指标", "title": "指标合成", "items": [("30", "总工期(日)"), ("12", "峰值人数")]},
        {"page_id": "p-table", "kind": "table", "kicker": "参数与检查", "title": "参数表合成", "header": ["项目", "数值"], "rows": [["混凝土", "C30"]]},
        {"page_id": "p-big", "kind": "bigimage", "kicker": "现场平面", "title": "总平面合成", "asset": "assets/site.png", "caption": "图1 总平面（合成）", "note": "示意无比例待核"},
    ]
    out = tmp_path / "direct.pptx"
    report = write_visual_pptx(pages, out, asset_root=root, mode="bid")
    assert report["page_ids"] == [p["page_id"] for p in pages]
    by_id = {s["page_id"]: s for s in report["slides"]}
    # bigimage：图与图注分离（CE8）
    big = by_id["p-big"]
    assert big["image_count"] == 1
    assert any("图1 总平面" in t for t in big["texts"])
    # kpi 有真文本
    assert any("30" in t for t in by_id["p-kpi"]["texts"])
    # table 真表格网格（CE11）
    assert by_id["p-table"]["table_count"] == 1
    assert by_id["p-table"]["tables"][0]["grid"] == [["项目", "数值"], ["混凝土", "C30"]]


# ---------------------------------------------------------------------------
# profile（CE5/CE6）
# ---------------------------------------------------------------------------

PROFILE_OK = {
    "version": 1,
    "canvas": {"unit": "pt", "width": 960, "height": 540},
    "margin": {"top": 34, "right": 34, "bottom": 34, "left": 34},
    "colors": {"primary": "#12304A", "text": "#3D4B5A", "background": "#FFFFFF"},
    "fonts": {"title": ["Noto Serif SC", "SimHei"], "body": ["Source Han Sans", "Noto Sans SC"]},
    "grid": {"columns": 12, "gutter": 12},
}


@needs_pptx
def test_profile_degraded_and_ea_font(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx
    from pptx import Presentation
    from pptx.oxml.ns import qn

    # 缺 margin/colors：降级并在报告 degraded 显式列出，不猜值静默生效（CE5）
    partial = {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540},
               "fonts": {"title": ["Noto Serif SC"], "body": ["Source Han Sans"]}}
    out = tmp_path / "prof.pptx"
    pages = [{"page_id": "c1", "kind": "cover", "kicker": "技术标", "title": "合成标题", "subtitle": "", "meta": ""}]
    report = write_visual_pptx(pages, out, profile=partial, mode="bid")
    assert "margin" in report["profile"]["degraded"] or any(d.startswith("margin") for d in report["profile"]["degraded"])
    assert "colors" in report["profile"]["degraded"] or any(d.startswith("colors") for d in report["profile"]["degraded"])
    # ea typeface 命中的是中文字体名（CE6）
    prs = Presentation(str(out))
    found_ea = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False) or not shape.has_text_frame:
                continue
            for para in shape.text_frame.paragraphs:
                for run in para.runs:
                    r_pr = run._r.find(qn("a:rPr"))
                    if r_pr is None:
                        continue
                    ea = r_pr.find(qn("a:ea"))
                    lat = r_pr.find(qn("a:latin"))
                    if ea is not None:
                        found_ea.append((ea.get("typeface"), lat.get("typeface") if lat is not None else None))
    assert found_ea, "无 ea 字体"
    assert any(ea == "Noto Serif SC" or ea == "Source Han Sans" for ea, _synth in found_ea)


@pytest.mark.parametrize("bad_profile", [
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "colors": {"primary": "red", "text": "#3D4B5A", "background": "#FFFFFF"}},
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "colors": {"primary": "#FFF", "text": "#3D4B5A", "background": "#FFFFFF"}},
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "colors": {"primary": "#GGGGGG", "text": "#3D4B5A", "background": "#FFFFFF"}},
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "margin": {"top": -1, "right": 0, "bottom": 0, "left": 0}},
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "margin": {"top": 0, "right": 480, "bottom": 0, "left": 480}},
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "grid": {"columns": 0, "gutter": 12}},
    {"version": 1, "canvas": {"unit": "pt", "width": 960, "height": 540}, "grid": {"columns": 12, "gutter": -1}},
    {"version": 1, "canvas": {"unit": "pt", "width": "960", "height": 540}},
    {"version": 1, "canvas": {"unit": "cm", "width": 33.867, "height": 19.05}},
    {"version": 2, "canvas": {"unit": "pt", "width": 960, "height": 540}},
    {"version": 1, "canvas": {"unit": "pt", "width": 720, "height": 540}},  # 4:3 画布，S101 须 16:9
])
def test_profile_invalid_values_rejected(tmp_path: Path, bad_profile: dict) -> None:
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx

    pages = [{"page_id": "c1", "kind": "cover", "kicker": "技术标", "title": "合成", "subtitle": "", "meta": ""}]
    out = tmp_path / "bad.pptx"
    with pytest.raises(VisualPptxError) as excinfo:
        write_visual_pptx(pages, out, profile=bad_profile, mode="bid")
    assert excinfo.value.code == "profile_invalid"
    assert not out.exists()


# ---------------------------------------------------------------------------
# 模板隔离（CE1/CE2/CE3/CE4）
# ---------------------------------------------------------------------------

@needs_pptx
def test_template_isolation_sentinels_removed(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    tpl = _make_template(tmp_path)
    pages = _visual_pages()
    out = tmp_path / "isolated.pptx"
    report = write_visual_pptx(pages, out, asset_root=_asset_root(tmp_path), mode="bid", template_path=tpl)
    assert report["isolation"]["old_slides_removed"] >= 1
    assert report["is_16x9"] is True
    assert report["slide_count"] == len(pages)
    parts = _zip_all_bytes(out)
    blob = b"\n".join(parts.values())
    for token in (b"SENTINEL_OLD_TEXT_101", b"SENTINEL_NOTES_101", b"SENTINEL_AUTHOR_101",
                  b"SENTINEL_LMB_101", b"SENTINEL_TITLE_101", b"/C:/secret"):
        assert token not in blob, token
    # 外部关系清零 + 绝对路径清零
    assert report["zip_scan"]["external_rels"] == 0
    assert report["zip_scan"]["absolute_targets"] == 0
    assert report["zip_scan"]["notes_parts"] == []
    # 模板图片哈希不得残留（哨兵图片字节 = 本地 png，非新页图片）
    sentinel_hash = hashlib.sha256(_png(2, 2)).hexdigest()
    for name, data in parts.items():
        if "media/" in name:
            assert hashlib.sha256(data).hexdigest() != sentinel_hash, name


@needs_pptx
def test_template_4x3_canvas_corrected(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    tpl = _make_template(tmp_path, width_in=10.0, height_in=7.5)  # 4:3
    pages = [{"page_id": "c1", "kind": "cover", "kicker": "技术标", "title": "合成", "subtitle": "", "meta": ""}]
    out = tmp_path / "corrected.pptx"
    report = write_visual_pptx(pages, out, mode="bid", template_path=tpl)
    assert report["is_16x9"] is True
    assert report["slide_width_pt"] == pytest.approx(960, abs=1)


# ---------------------------------------------------------------------------
# 暗标与备注分离（CE7 + Q5）
# ---------------------------------------------------------------------------

@needs_pptx
def test_notes_modes_bid_vs_presentation(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import inspect_visual_pptx, write_visual_pptx

    pages = [
        {"page_id": "s1", "kind": "section", "kicker": "章节", "title": "合成章节", "subtitle": "", "notes": "述标备注哨兵 NOTES_SENTINEL_101"},
        {"page_id": "s2", "kind": "section", "kicker": "章节", "title": "合成章节二", "subtitle": "副题", "notes": "第二页备注 NOTES2_SENTINEL_101"},
    ]
    bid_out = tmp_path / "bid.pptx"
    write_visual_pptx(pages, bid_out, mode="bid")
    blob = b"\n".join(_zip_all_bytes(bid_out).values())
    assert b"NOTES_SENTINEL_101" not in blob
    assert b"notesSlides/slide" not in blob
    assert inspect_visual_pptx(bid_out)["zip_scan"]["notes_parts"] == []

    pres_out = tmp_path / "pres.pptx"
    rep = write_visual_pptx(pages, pres_out, mode="presentation")
    assert rep["slides"][0]["notes_text"] == "述标备注哨兵 NOTES_SENTINEL_101"
    assert rep["slides"][1]["notes_text"] == "第二页备注 NOTES2_SENTINEL_101"
    assert rep["zip_scan"]["notes_parts"], "presentation 应有 notesSlide 部件"


@needs_pptx
def test_identity_field_rejected_in_bid(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx

    pages = [{"page_id": "c1", "kind": "cover", "kicker": "技术标", "title": "合成", "subtitle": "", "meta": "", "tenderer": "哨兵投标人"}]
    out = tmp_path / "id.pptx"
    with pytest.raises(VisualPptxError) as excinfo:
        write_visual_pptx(pages, out, mode="bid")
    assert excinfo.value.code == "identity_leak"
    assert not out.exists()


# ---------------------------------------------------------------------------
# 缺图/路径/越界/表格（CE9/CE11/CE12）
# ---------------------------------------------------------------------------

@needs_pptx
def test_missing_and_traversal_assets_rejected(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx

    root = _asset_root(tmp_path)
    for asset, label in [("assets/missing.png", "missing"), ("../escape.png", "traversal"), ("C:/secret/x.png", "drive")]:
        pages = [{"page_id": "big", "kind": "bigimage", "kicker": "平面", "title": "合成", "asset": asset, "caption": "图注"}]
        out = tmp_path / f"{label}.pptx"
        with pytest.raises(VisualPptxError):
            write_visual_pptx(pages, out, asset_root=root, mode="bid")
        assert not out.exists(), label
    # asset_root=None 拒绝带图页（Q4）
    pages = [{"page_id": "big", "kind": "bigimage", "kicker": "平面", "title": "合成", "asset": "assets/site.png", "caption": "图注"}]
    with pytest.raises(VisualPptxError) as excinfo:
        write_visual_pptx(pages, tmp_path / "noroot.pptx", asset_root=None, mode="bid")
    assert excinfo.value.code == "asset_root_missing"


@needs_pptx
def test_site_plan_missing_declaration(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    pages = [{"page_id": "sp", "kind": "site_plan", "kicker": "现场平面", "title": "总平面",
              "asset": "", "missing_assets": ["总平面图（授权原图）"], "legend": [], "note": "未核尺寸不推算"}]
    out = tmp_path / "sp-missing.pptx"
    report = write_visual_pptx(pages, out, mode="bid")
    assert report["slides"][0]["image_count"] == 0
    assert any("缺图清单" in t for t in report["slides"][0]["texts"])


@needs_pptx
def test_equipment_table_editable_and_schedule_bounds(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx
    from pptx import Presentation

    pages = _visual_pages()
    out = tmp_path / "eq.pptx"
    report = write_visual_pptx(pages, out, asset_root=_asset_root(tmp_path), mode="bid")
    by_id = {s["page_id"]: s for s in report["slides"]}
    eq = by_id["equipment-material"]
    assert eq["table_count"] == 1
    assert eq["tables"][0]["grid"][0] == ["设备/材料", "规格", "数量", "依据"]
    assert eq["tables"][0]["grid"][1] == ["泵", "DN100", "2台", "清单B-01"]
    # 表头加粗抽查
    prs = Presentation(str(out))
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_table", False) and shape.has_table:
                grid0 = [[c.text for c in row.cells] for row in shape.table.rows]
                if grid0 and grid0[0][0] == "设备/材料":
                    cell = shape.table.cell(0, 0)
                    bold_flags = [r.font.bold for p in cell.text_frame.paragraphs for r in p.runs]
                    assert True in bold_flags
    # 排程越界拒绝（CE11）
    bad = [{"page_id": "sch", "kind": "schedule_resource", "kicker": "进度资源", "title": "进度资源",
            "rows": [("越界行", 25, 10)], "total_days": 30, "resources": []}]
    with pytest.raises(VisualPptxError) as excinfo:
        write_visual_pptx(bad, tmp_path / "sch-bad.pptx", mode="bid")
    assert excinfo.value.code == "schedule_out_of_range"


@needs_pptx
def test_too_wide_table_rejected(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx

    # 40 列：单列宽约 22pt < 24pt 下限（CE12）
    header = [f"列{c}" for c in range(40)]
    row = [f"值{c}" for c in range(40)]
    pages = [{"page_id": "wide", "kind": "table", "kicker": "宽表", "title": "宽表合成", "header": header, "rows": [row]}]
    with pytest.raises(VisualPptxError) as excinfo:
        write_visual_pptx(pages, tmp_path / "wide.pptx", mode="bid")
    assert excinfo.value.code == "table_too_wide"


# ---------------------------------------------------------------------------
# 空/坏输入与页序乱序（CE10/CE15）
# ---------------------------------------------------------------------------

@needs_pptx
def test_invalid_inputs(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx

    out = tmp_path / "bad.pptx"
    with pytest.raises(VisualPptxError) as e1:
        write_visual_pptx([], out, mode="bid")
    assert e1.value.code == "invalid_pages"
    with pytest.raises(VisualPptxError) as e2:
        write_visual_pptx([{"page_id": "x", "kind": "不存在的页型", "title": "合成"}], out, mode="bid")
    assert e2.value.code == "unsupported_page_kind"
    assert not out.exists()
    with pytest.raises(VisualPptxError) as e3:
        write_visual_pptx([{"page_id": "c", "kind": "cover", "title": "合成"}], out, mode="bright")
    assert e3.value.code == "invalid_mode"
    with pytest.raises(VisualPptxError) as e4:
        write_visual_pptx([{"page_id": "c", "kind": "cover", "title": "合成"}], out, profile=123, mode="bid")
    assert e4.value.code == "profile_invalid"
    with pytest.raises(VisualPptxError) as e5:
        write_visual_pptx([{"page_id": "c", "kind": "cover", "title": "合成"}], out, profile=str(tmp_path / "nope.json"), mode="bid")
    assert e5.value.code == "profile_file_missing"
    assert not out.exists()


@needs_pptx
def test_page_order_preserved(tmp_path: Path) -> None:
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    pages = [
        {"page_id": "z-last", "kind": "section", "kicker": "章节", "title": "尾页合成", "subtitle": ""},
        {"page_id": "a-first", "kind": "section", "kicker": "章节", "title": "首页合成", "subtitle": ""},
    ]
    out = tmp_path / "order.pptx"
    report = write_visual_pptx(pages, out, mode="bid")
    assert report["page_ids"] == ["z-last", "a-first"]


def test_profile_json_string_still_works(tmp_path: Path) -> None:
    """profile 走 JSON 文件路径（Q3 固定口径）。"""
    from tenderblueprint.interchange.visual_pptx import write_visual_pptx

    pf = tmp_path / "profile.json"
    pf.write_text(json.dumps(PROFILE_OK, ensure_ascii=False), encoding="utf-8")
    pages = [{"page_id": "c1", "kind": "cover", "kicker": "技术标", "title": "合成", "subtitle": "", "meta": ""}]
    out = tmp_path / "fromjson.pptx"
    report = write_visual_pptx(pages, out, profile=str(pf), mode="bid")
    assert report["profile"]["degraded"] == []
    assert report["is_16x9"] is True


@needs_pptx
def test_svg_assets_embedded_as_independent_pictures(tmp_path: Path) -> None:
    """S102 SVG 直喂：本地 .svg 经受限光栅化为独立 Picture（无外链），真实计划同源。

    SVG 子集仅 rect/text；含 http/file 外链的 SVG 显式拒绝且不产出文件。
    """
    from tenderblueprint.interchange.visual_pptx import VisualPptxError, write_visual_pptx
    from pptx import Presentation
    from pptx.util import Emu

    root = tmp_path / "svgroot"
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "node.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60">'
        '<rect width="100" height="60" fill="#12304A"/>'
        '<text x="6" y="34" fill="#FFFFFF" font-size="10">基础节点合成示意</text></svg>',
        encoding="utf-8",
    )
    (root / "assets" / "site.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="120">'
        '<rect width="200" height="120" fill="#E8EEF2"/>'
        '<rect x="10" y="10" width="60" height="30" fill="#12304A"/>'
        '<text x="14" y="90" fill="#12304A" font-size="9">总平面合成示意 无比例</text></svg>',
        encoding="utf-8",
    )
    pages = [
        {"page_id": "n1", "kind": "node_index", "kicker": "节点", "title": "节点合成",
         "assets": ["assets/node.svg"], "missing_assets": []},
        {"page_id": "sp", "kind": "site_plan", "kicker": "现场平面", "title": "总平面",
         "asset": "assets/site.svg", "missing_assets": [], "legend": ["办公室"], "note": "未核尺寸不推算"},
    ]
    out = tmp_path / "svg.pptx"
    report = write_visual_pptx(pages, out, asset_root=root, mode="bid")
    assert report["ok"] is True and report["slide_count"] == 2
    assert report["zip_scan"]["external_rels"] == 0
    assert report["zip_scan"]["absolute_targets"] == 0
    prs = Presentation(str(out))
    page_h = float(Emu(prs.slide_height).cm)
    pic_count = 0
    for slide in prs.slides:
        for shape in slide.shapes:
            if str(shape.shape_type) == "PICTURE (13)":
                pic_count += 1
                assert float(Emu(shape.top).cm + Emu(shape.height).cm) <= page_h + 0.05
    assert pic_count == 2
    # 外链 SVG 拒绝且不产出
    (root / "assets" / "evil.svg").write_bytes(
        b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        b'<image href="https://example.invalid/x.png"/></svg>'
    )
    bad_out = tmp_path / "evil.pptx"
    with pytest.raises(VisualPptxError) as excinfo:
        write_visual_pptx(
            [{"page_id": "b", "kind": "bigimage", "kicker": "K", "title": "T", "asset": "assets/evil.svg", "caption": "图注"}],
            bad_out, asset_root=root, mode="bid",
        )
    assert excinfo.value.code == "svg_external_ref"
    assert not bad_out.exists()


@needs_pptx
def test_write_pptx_caption_in_bounds_no_overlap(tmp_path: Path) -> None:
    """S102 第5/15页回归：旧 write_pptx 图注框须落页内且不与图大面积重叠。

    复现源：19 页样稿 node_index（仅图注）与 site_plan（图文同页图例+图注），
    旧实现图注按整页高计算（底边 28.45cm 超 19.05cm）且图文重叠。
    """
    from pptx import Presentation
    from pptx.util import Emu
    from tenderblueprint.interchange.pptx_native import write_pptx

    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "node.png").write_bytes(_png(4, 2))
    (assets / "tall.png").write_bytes(_png(2, 10))
    slides = [
        {"title": "节点图合成", "image_path": str(assets / "node.png"), "image_caption": "图注合成甲"},
        {"title": "平面合成", "body": ["办公室", "材料堆场"], "image_path": str(assets / "node.png"), "image_caption": "未核尺寸不推算"},
        {"title": "高图合成", "image_path": str(assets / "tall.png"), "image_caption": "高图图注合成"},
    ]
    out = tmp_path / "cap.pptx"
    write_pptx(slides, out)
    prs = Presentation(str(out))
    page_h = float(Emu(prs.slide_height).cm)
    page_w = float(Emu(prs.slide_width).cm)
    assert page_h == pytest.approx(19.05, abs=0.1)
    for idx, slide in enumerate(prs.slides, 1):
        pics, texts = [], []
        for shape in slide.shapes:
            left = float(Emu(shape.left).cm) if shape.left is not None else 0.0
            top = float(Emu(shape.top).cm) if shape.top is not None else 0.0
            w = float(Emu(shape.width).cm) if shape.width else 0.0
            h = float(Emu(shape.height).cm) if shape.height else 0.0
            assert left >= -0.05 and top >= -0.05, (idx, shape.name)
            assert left + w <= page_w + 0.05, (idx, shape.name, left + w)
            assert top + h <= page_h + 0.05, (idx, shape.name, top + h)
            if str(shape.shape_type) == "PICTURE (13)":
                pics.append((left, top, w, h))
            elif getattr(shape, "has_text_frame", False) and shape.has_text_frame and shape.text_frame.text.strip():
                texts.append((left, top, w, h))
        for pl, pt, pw, ph in pics:
            for tl, tt, tw, th in texts:
                ox = max(0.0, min(pl + pw, tl + tw) - max(pl, tl))
                oy = max(0.0, min(pt + ph, tt + th) - max(pt, tt))
                assert not (ox > 0.5 and oy > 0.5), (idx, f"重叠 {ox:.2f}x{oy:.2f}")
    # 图注文本仍可回读
    all_text = "\n".join(
        shape.text_frame.text for slide in prs.slides for shape in slide.shapes
        if getattr(shape, "has_text_frame", False) and shape.has_text_frame
    )
    assert "图注合成甲" in all_text and "未核尺寸不推算" in all_text and "高图图注合成" in all_text


@needs_pptx
def test_old_api_unchanged(tmp_path: Path) -> None:
    """CE13：旧 write_pptx 保留模板旧页行为，inspect 键不变。"""
    from tenderblueprint.interchange.pptx_native import write_pptx

    template = tmp_path / "tpl.pptx"
    write_pptx([{"title": "模板页合成", "body": ["原有内容"]}], template)
    out = tmp_path / "from_tpl.pptx"
    report = write_pptx([{"title": "新增页合成", "body": ["追加内容"]}], out, template_path=template)
    assert report["slide_count"] == 2
    all_text = "\n".join(t for s in report["slides"] for t in s["texts"])
    assert "模板页合成" in all_text and "新增页合成" in all_text
