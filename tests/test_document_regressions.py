"""T07/A07 可复核视觉与长文本回归（结构性检查，非人工视觉签认）。

覆盖范围：
- 文字型 20 组件（templates/document/components.typ）；
- 内容类别：普通内容、超长中文、连字符英文型号与不可断长 token、
  空值/零值/极值、缺图（Markdown 相对路径缺图、Typst 引用缺图、
  视觉版式无图占位）、缺字体（显式报告，不静默通过）、窄幅 A4、
  暗标（投标人canary 不入 PDF/元数据）、连续章节；
- 逐页渲染检查：固定 pypdfium2 渲染 DPI（150）与各构建的固定字体配置，
  逐页核对 PDF 页数、页面尺寸、文本存在、无空白页、文本字符框不越出页面、
  跨行文本不重叠、非满版式页面右边缘无溢出墨迹。

性质边界：本文件只做可重复的结构性断言（页数/尺寸/文本/bbox/像素非空与
边缘墨迹）。不建立人工视觉金标准，不声称任何页面已经人工核准；
版式美观、色彩感受、图文语义是否贴切仍需人工逐页审查。
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

from tenderblueprint.resources import resource_root
from tenderblueprint.typesetting.document import DocumentBuildError, build_document
from tenderblueprint.workflow.state import init_project

pytestmark = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    try:
        proc = subprocess.run(
            [exe, "fonts"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except Exception:
        return False
    return proc.returncode == 0 and family in (proc.stdout or "")


# 长文用例使用 traditional 配置（SimSun 正文 + SimHei 标题）：缺任一校准字体时
# 回退字体的字形框度量不同（长 token 重叠判定不可靠；仅 SimSun 在场、SimHei
# 缺失时构建被 font_missing 阻断、页索引为空），显式 skip（S01），不冒充通过。
# GitHub Windows runner 字体字形/ToUnicode 不完整（抽取为 \x00）时同样显式
# skip；本机 Windows 完整字体环境真实运行。
NEEDS_SIMSUN_SIMHEI = pytest.mark.skipif(
    not (_typst_has_font("SimSun") and _typst_has_font("SimHei"))
    or (sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"),
    reason="需要真实 SimSun 与 SimHei 字体且字形完整（长文用例断言基于宋体度量，替代字体不冒充）",
)

RENDER_DPI = 150
RENDER_SCALE = RENDER_DPI / 72.0
ZWSP = "\u200b"
A4_PORTRAIT_PT = (595.28, 841.89)
A4_LANDSCAPE_PT = (841.89, 595.28)
SIZE_TOL_PT = 1.5

LONG_CN = "施工部署应结合现场条件分区分段组织，严格落实三检制与旁站值守，确保各工序衔接有序。"
MODEL = "KXRF-4500-EC-AT-PLUS-TITANIUM-SERIES-2026"
TOKEN = "AHUPLUS" * 10  # 无分隔符不可断长 token（70 字符）

DOCUMENT_COMPONENTS = {
    "tb-param-table", "tb-steps-table", "tb-check-table", "tb-risk-table",
    "tb-people-table", "tb-evidence-table", "tb-long-table", "tb-note",
    "tb-metric-grid", "tb-image-pair", "tb-numbered-steps", "tb-appendix",
    "tb-signature-block", "tb-landscape-page", "tb-image-caption",
    "tb-image-triplet", "tb-formula-block", "tb-toc",
    "tb-attachment-index", "tb-revision-table",
}

def _norm(text: str) -> str:
    """归一化：去掉空白与零宽断行点后比对（模板可能插入 U+200B）。"""
    return re.sub(r"[\s\u200b]+", "", text or "")


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_png(path: Path, width: int = 64, height: int = 48, rgb=(190, 215, 235)) -> None:
    """临时生成的纯色 PNG（测试内生成，不新增外部依赖/资产文件）。"""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _write_svg(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="48" '
        'viewBox="0 0 64 48"><rect width="64" height="48" fill="#BFD9C8"/></svg>',
        encoding="utf-8",
    )


def _find_overlaps(boxes: list[tuple[str, tuple[float, float, float, float]]]):
    """检出跨行重叠与同行深重叠（字符框，PDF 坐标原点左下）。

    同行相邻字形的轻微框交叠属字体度量；深交叠（>50% 窄字形宽度）或
    跨行交叠（块溢出压到下一行/下一格）才算版式重叠。
    """
    hits = []
    ordered = sorted(boxes, key=lambda item: (item[1][1], item[1][0]))
    for a in range(len(ordered)):
        ca, ba = ordered[a]
        ya0, ya1 = ba[1], ba[3]
        yca = (ya0 + ya1) / 2
        wa = ba[2] - ba[0]
        for b in range(a + 1, len(ordered)):
            cb, bb = ordered[b]
            if bb[1] > ya1 + 2:
                break
            ix = min(ba[2], bb[2]) - max(ba[0], bb[0])
            if ix <= 2:
                continue
            iy = min(ya1, bb[3]) - max(ya0, bb[1])
            if iy <= 2:
                continue
            ycb = (bb[1] + bb[3]) / 2
            wb = bb[2] - bb[0]
            if abs(yca - ycb) <= 3:
                if ix <= 0.5 * min(wa, wb):
                    continue
            hits.append((ca, cb, round(ix, 1), round(iy, 1)))
            if len(hits) >= 10:
                return hits
    return hits


def _render_check(
    pdf_path: Path,
    *,
    expected_pages: int | None,
    allowed_sizes_pt: tuple[tuple[float, float], ...],
    edge_exempt_pages: tuple[int, ...] = (),
) -> list[dict]:
    """固定 DPI 逐页渲染结构性检查，返回逐页记录（文本/尺寸/像素块）。

    断言：页数、页尺寸集合、文本非空（或有墨迹）、非空白页、
    字符框不越出页面、跨行/深重叠为零、像素尺寸与 DPI 一致、
    非豁免满版式页面右边缘 1.5% 条带无墨迹。
    """
    pdfium = pytest.importorskip("pypdfium2", reason="需要 pypdfium2（dev extra）")
    document = pdfium.PdfDocument(str(pdf_path))
    records: list[dict] = []
    try:
        for index in range(len(document)):
            page = document[index]
            width_pt, height_pt = page.get_size()
            textpage = page.get_textpage()
            boxes = []
            for ci in range(textpage.count_chars()):
                box = textpage.get_charbox(ci)
                if box is None:
                    continue
                ch = textpage.get_text_range(ci, 1)
                if not ch.strip() and ch != ZWSP:
                    continue
                boxes.append((ch, tuple(float(v) for v in box)))
            overflow = [
                (ch, tuple(round(v, 1) for v in box))
                for ch, box in boxes
                if box[2] > width_pt + 1.0 or box[0] < -1.0 or box[1] < -1.0 or box[3] > height_pt + 1.0
            ]
            raw_text = textpage.get_text_bounded() or ""
            png_sha = None
            pixel_size = None
            blank_pixel = True
            edge_ink = False
            try:
                bitmap = page.render(scale=RENDER_SCALE)
                image = bitmap.to_pil()
            except Exception:
                image = None
            if image is not None:
                try:
                    pixel_size = (image.width, image.height)
                    extrema = image.convert("RGB").getextrema()
                    blank_pixel = all(mx == 255 for _mn, mx in extrema)
                    strip_w = max(3, int(image.width * 0.015))
                    strip = image.crop((image.width - strip_w, 0, image.width, image.height)).convert("RGB")
                    edge_ink = any(mx < 255 for _mn, mx in strip.getextrema())
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    png_sha = hashlib.sha256(buffer.getvalue()).hexdigest()
                finally:
                    image.close()
            records.append(
                {
                    "page": index + 1,
                    "size_pt": (width_pt, height_pt),
                    "text": raw_text,
                    "norm": _norm(raw_text),
                    "boxes": boxes,
                    "overflow": overflow,
                    "overlaps": _find_overlaps([b for b in boxes if b[0] != ZWSP]),
                    "pixels": pixel_size,
                    "blank_pixel": blank_pixel,
                    "edge_ink": edge_ink,
                    "png_sha256": png_sha,
                }
            )
    finally:
        document.close()

    if expected_pages is not None:
        assert len(records) == expected_pages, f"页数 {len(records)} != 期望 {expected_pages}"
    for record in records:
        w, h = record["size_pt"]
        assert any(
            abs(w - aw) <= SIZE_TOL_PT and abs(h - ah) <= SIZE_TOL_PT
            for aw, ah in allowed_sizes_pt
        ), f"第 {record['page']} 页尺寸 {(round(w,1), round(h,1))} 不在允许集合 {allowed_sizes_pt}"
        assert not record["overflow"], (
            f"第 {record['page']} 页有 {len(record['overflow'])} 个字符越出页面: {record['overflow'][:5]}"
        )
        assert not record["overlaps"], (
            f"第 {record['page']} 页有文本重叠: {record['overlaps'][:5]}"
        )
        assert record["norm"] or not record["blank_pixel"], f"第 {record['page']} 页为空白页"
        if record["pixels"]:
            pw, ph = record["pixels"]
            assert abs(pw - round(w * RENDER_SCALE)) <= 2, f"第 {record['page']} 页像素宽 {pw} 与 DPI 不符"
            assert abs(ph - round(h * RENDER_SCALE)) <= 2, f"第 {record['page']} 页像素高 {ph} 与 DPI 不符"
        if record["page"] not in edge_exempt_pages:
            assert not record["edge_ink"], f"第 {record['page']} 页右边缘有溢出墨迹（疑似条块越出轨道/页外）"
    return records


def _make_document_project(base: Path, chapters: list[str], config: dict) -> Path:
    init_project(base, name="回归测试")
    cfg = {"title": "回归测试技术标", "subtitle": "施工组织设计", "style_profile": "traditional"}
    cfg.update(config)
    titles = []
    for text in chapters:
        match = re.search(r"^=\s+(.+)$", text, re.M)
        titles.append(match.group(1).strip() if match else "")
    cfg["chapters"] = [
        {
            "id": f"ch{i}",
            "title": titles[i - 1] or f"第{i}章回归章",
            "path": f"chapters/{i:02d}.typ",
        }
        for i in range(1, len(chapters) + 1)
    ]
    _write_json(base / "data" / "document_config.json", cfg)
    (base / "chapters").mkdir(exist_ok=True)
    for i, text in enumerate(chapters, 1):
        (base / "chapters" / f"{i:02d}.typ").write_text(text, encoding="utf-8")
    return base


def test_document_component_inventory() -> None:
    doc_lets = set(re.findall(r"#let (tb-[a-z0-9-]+)\(", (resource_root("templates") / "document" / "components.typ").read_text(encoding="utf-8")))
    assert DOCUMENT_COMPONENTS <= doc_lets, f"组件缺失: {sorted(DOCUMENT_COMPONENTS - doc_lets)}"


@NEEDS_SIMSUN_SIMHEI
def test_document_long_text_and_continuous_chapters(tmp_path) -> None:
    """20 组件一遍：普通/超长中文/连字符型号/不可断token/空值极值/真实图片/连续三章。"""
    _write_png(tmp_path / "assets" / "plan.png")
    _write_svg(tmp_path / "assets" / "plan.svg")
    long6 = LONG_CN * 6
    ch1 = """#import "../components.typ": *

= 第一章长文本

__LONG6__章末标记TAILONE。

设备选用 __MODEL__，请与清单核对。
#tb-param-table((([设备型号], [__MODEL__], [台], [合成]), ([空值项], [], [ ], [合成]), ([极值面积], [999,999,999.99], [m²], [合成]), ([零值], [0], [项], [合成])), caption: [型号参数表])
#tb-metric-grid((("__TOKEN__", "不可断型号标签"), ("__MODEL__", "连字符型号"), ("0", "零值"), ("999,999", "极值")))
#tb-note[__LONG2__]
""".replace("__LONG6__", long6).replace("__LONG2__", LONG_CN * 2).replace("__MODEL__", MODEL).replace("__TOKEN__", TOKEN)
    ch2 = f"""#import "../components.typ": *

= 第二章表格组件

#tb-steps-table((([1], [预留预埋超长工序名称与定位放线复核确认], [套管与预留洞口复核]), ([2], [ ], [坡向与阀门])), caption: [工序表])
#tb-check-table((([试压], [{LONG_CN * 2}], [试压记录]),), caption: [检查表])
#tb-risk-table((([高处作业], [临边防护], [班前检查]),), caption: [风险表])
#tb-people-table((([项目经理], [1], [一级建造师]),), caption: [人员表])
#tb-evidence-table((([ev-1], [招标文件], [第 2 章], [工期]),), caption: [证据表])
#tb-numbered-steps(([施工准备与现场临设搭设复核], [预留预埋], [主干管安装]))
#tb-image-pair(image("../../../assets/plan.png", width: 100%), image("../../../assets/plan.svg", width: 100%), caption: [双图合成示例])
#tb-signature-block((([建设单位], [项目经理], [签字日期]),))
"""
    ch3 = """#import "../components.typ": *

= 第三章长表与图件

#tb-long-table(([序号], [名称], [说明]), range(1, 46).map(i => ([#i], [合成项 #i], [说明 #i])), caption: [长表])
#tb-image-triplet(image("../../../assets/plan.png", width: 100%), image("../../../assets/plan.png", width: 100%), image("../../../assets/plan.svg", width: 100%), caption: [三图合成示例])
#tb-image-caption(image("../../../assets/plan.png", width: 55%), caption: [单图题注合成示例])
#tb-formula-block($ Q = p times n $, caption: [公式合成示例])
#tb-attachment-index((([1], [合成附件一], [附件 A]),), caption: [附件索引回归])
#tb-revision-table((([V1], [2026-12-01], [初稿], [编制人]),), caption: [修订记录回归])
#tb-toc()
#tb-appendix([附录回归标题], [附录正文标记APPENDIXONE])
#tb-landscape-page[横向页回归标记LANDSCAPEONE]
"""
    project = _make_document_project(tmp_path, [ch1, ch2, ch3], {})
    joined = ch1 + ch2 + ch3
    for name in sorted(DOCUMENT_COMPONENTS - {"tb-landscape-page"}):
        assert f"#{name}(" in joined or f"#{name}[" in joined or f"#{name}()" in joined, f"组件未使用: {name}"
    assert "#tb-landscape-page[" in ch3

    report = build_document(project)
    pdf = project / "build" / "document" / "main.pdf"
    records = _render_check(
        pdf,
        expected_pages=report["pages"],
        allowed_sizes_pt=(A4_PORTRAIT_PT, A4_LANDSCAPE_PT),
    )
    assert report["pages"] >= 6
    full_norm = "".join(rec["norm"] for rec in records)
    for needle in (
        "章末标记TAILONE", MODEL, TOKEN, "999,999,999.99", "合成项45",
        "双图合成示例", "三图合成示例", "单图题注合成示例", "公式合成示例",
        "附件索引回归", "修订记录回归", "APPENDIXONE", "LANDSCAPEONE",
        "工序表", "检查表", "风险表", "人员表", "证据表",
    ):
        assert _norm(needle) in full_norm, f"缺失文本: {needle}"
    # 连续章节：三章标记依次出现且页索引递增（无插页打乱顺序）。
    # 前置图表目录也会列出题注，取最后一次出现判断正文顺序。
    positions = [full_norm.rindex(m) for m in ("TAILONE", "附件索引回归", "LANDSCAPEONE")]
    assert positions == sorted(positions)
    starts = [entry["start_page"] for entry in report["page_index"] if entry["start_page"]]
    assert len(starts) == 3 and starts == sorted(starts), starts


def test_document_narrow_anonymous(tmp_path) -> None:
    """窄幅 A4（左右边距 4.2cm）+ 暗标：投标人/页眉 canary 不入 PDF 与元数据。"""
    tenderer_canary = "T07CANARY投标人有限公司"
    header_canary = "T07CANARY页眉"
    chapter = f"""#import "../components.typ": *

= 窄幅暗标章

{LONG_CN * 6}章末标记NARROWONE。

设备选用 {MODEL}，请与清单核对。
#tb-param-table((([设备型号], [{MODEL}], [台], [合成])), caption: [窄幅参数表])
"""
    project = _make_document_project(
        tmp_path,
        [chapter],
        {
            "title": "窄幅暗标技术标",
            "bid_mode": "anonymous",
            "tenderer": tenderer_canary,
            "header_text": header_canary,
            "margin_x_cm": 4.2,
            "margin_y_cm": 2.0,
        },
    )
    report = build_document(project)
    assert report["anonymous"] is True
    pdf = project / "build" / "document" / "main.pdf"
    records = _render_check(pdf, expected_pages=report["pages"], allowed_sizes_pt=(A4_PORTRAIT_PT,))
    full_norm = "".join(rec["norm"] for rec in records)
    assert "T07CANARY" not in full_norm
    assert "NARROWONE" in full_norm and _norm(MODEL) in full_norm
    from pypdf import PdfReader

    author = (PdfReader(str(pdf)).metadata or {}).author
    assert author in (None, "")
    # 窄幅边距：所有字符框须落在左右边距内（页码居中亦在内）
    margin_pt = 4.2 * 72.0 / 2.54
    for record in records:
        w = record["size_pt"][0]
        for _ch, box in record["boxes"]:
            assert box[0] >= margin_pt - 2.5, f"第 {record['page']} 页字符越过左窄边距: {box}"
            assert box[2] <= w - margin_pt + 2.5, f"第 {record['page']} 页字符越过右窄边距: {box}"


def test_document_missing_font_reported(tmp_path) -> None:
    """缺字体须显式报告 font_missing 并阻断（blockers），不静默当作通过。"""
    project = _make_document_project(
        tmp_path,
        ["= 缺字体章\n\n正文合成段落。\n"],
        {
            "font_body": "T07MissingFontXYZ",
            "font_heading": "T07MissingFontXYZ",
            "strict_format": False,
            "line_spacing_mode": "typst_leading",
            "typst_leading_em": 0.9,
        },
    )
    report = build_document(project)
    codes = [issue.get("code") for issue in report["issues"]]
    assert "font_missing" in codes, report["issues"]
    assert report["blockers"] is True
    assert report["text_chars"] > 0


def test_document_missing_image_markdown_rejected(tmp_path) -> None:
    """Markdown 章节引用不存在的本地图片：转换期显式报错，不静默缺图。"""
    init_project(tmp_path, name="缺图测试")
    _write_json(
        tmp_path / "data" / "document_config.json",
        {
            "title": "缺图技术标",
            "chapters": [{"id": "ch1", "title": "缺图章", "path": "chapters/01.md"}],
        },
    )
    (tmp_path / "chapters").mkdir(exist_ok=True)
    (tmp_path / "chapters" / "01.md").write_text("# 缺图章\n\n![合成图](assets/missing.png)\n", encoding="utf-8")
    with pytest.raises(DocumentBuildError) as exc:
        build_document(tmp_path)
    assert exc.value.code == "markdown_image_missing"


def test_document_missing_image_typ_rejected(tmp_path) -> None:
    """Typst 章节引用不存在图片：编译失败显式报错（pdf_build_failed）。"""
    project = _make_document_project(
        tmp_path,
        ['= 缺图章\n\n#image("../../../assets/nope-t07.png")\n'],
        {},
    )
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == "pdf_build_failed"
